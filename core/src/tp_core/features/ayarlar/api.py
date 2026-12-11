"""Portal Ayarlar uçları (AP-ÜRÜNLEŞTİRME §8.0.4 G7, L3; CONTRACT v1.8).

| Yöntem | Yol | İzin |
|---|---|---|
| GET | `/settings` | `dashboard.read` — TP grupları + "Projenin ortak ayarları" (salt okunur) |
| PUT | `/settings` | `settings.manage` — `{values: {tam anahtar: değer|null}, secrets?}` |

- Değerin TEK kaynağı Home registry'sidir: okuma etkin config'in `values`'ından, yazma Home
  `PATCH /v1/config` ile ve **kullanıcı adına** (`X-Aiprobe-User-Token`, oturumdaki `ctx_seed` →
  `POST /v1/ctx-token`). TP kendi deposuna ayar yazmaz; ürün SA'sıyla kullanıcı token'sız yazma yok.
- Yalnız şemada `editable_in_product: true` olan `tp.*` anahtarları düzenlenir. Ortak gruplar (Jira
  projesi, repolar, ortamlar, uygulamalar, bağlantılar, veri politikası …) salt okunur kartta,
  her grubun yanında "AI Probe'da düzenle →" bağlantısı (`home_links[home_section]`).
- Sır değeri hiçbir yanıtta dönmez: yalnız `sir_tanimli`.
- "Yeniden başlatma bekleyen değişiklik" bandı: `home_config.durum` `bekleyen` listesi (varsayılan
  proje; sırlar ve diğer konteynerlerin okuduğu değerler TP yeniden başlatılınca gelir).
- Home hataları kullanıcıya anlaşılır metinle iletilir: `surface_home`, `forbidden_key`,
  `invalid_values` (+ `alanlar`), oturum hataları (401 → yeniden giriş).
- `CONFIG_SOURCE=env` (geliştirici kipi): ekran salt okunur bilgi verir, yazma 409.
- TP ucu `PUT` (portal istemcisi PATCH taşımaz); Home'a giden çağrı `PATCH /v1/config`'tir.
"""

from __future__ import annotations

import logging
import os
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from tp_core.api.errors import KodluHata
from tp_core.audit.session import audit_on_commit
from tp_core.auth.deps import DbSession, session_codec
from tp_core.auth.sessions import cookie_name
from tp_core.auth.yetki import izin, izinli
from tp_core.home_config import durum, urun_ayari
from tp_core.home_config import yukleyici as y
from tp_core.models import Oturum
from tp_core.workflow.service import Principal

log = logging.getLogger(__name__)

router = APIRouter(tags=["ayarlar"])

Okur = Annotated[Principal, Depends(izin("dashboard.read"))]
Yazar = Annotated[Principal, Depends(izin("settings.manage"))]

# Home `home_links` bölümü → kart başlığı ("Projenin ortak ayarları").
BOLUM_ETIKETLERI: dict[str, str] = {
    "resources": "Jira projesi ve kod depoları",
    "environments": "Test ortamları",
    "apps": "Test edilen uygulamalar",
    "ai_systems": "AI sistemleri",
    "connections": "Bağlantılar",
    "data_policy": "Veri politikası",
    "members": "Üyeler",
    "products": "Ürünler",
    "org_settings": "Organizasyon ayarları",
    "project": "Proje",
}
BOLUM_SIRASI = list(BOLUM_ETIKETLERI)


class AyarYazimi(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
    secrets: dict[str, str | None] = Field(default_factory=dict)


def _etiket(k: dict[str, Any]) -> str:
    lab = k.get("label")
    if isinstance(lab, dict):
        return str(lab.get("tr") or lab.get("en") or k.get("full_key"))
    return str(lab or k.get("full_key"))


def _yardim(k: dict[str, Any]) -> str | None:
    h = k.get("help")
    if isinstance(h, dict):
        return str(h.get("tr") or h.get("en") or "") or None
    return str(h) if isinstance(h, str) and h else None


def _sir_mi(k: dict[str, Any]) -> bool:
    return k.get("type") == "secret" or k.get("secret") is True


def _alan(k: dict[str, Any], values: dict[str, Any], secrets: dict[str, Any], *,
          duzenlenebilir: bool) -> dict[str, Any]:  # fmt: skip
    tam = str(k.get("full_key"))
    out: dict[str, Any] = {
        "anahtar": tam,
        "etiket": _etiket(k),
        "tur": str(k.get("type") or "string"),
        "duzenlenebilir": duzenlenebilir,
        "gelismis": k.get("advanced") is True,
    }
    yardim = _yardim(k)
    if yardim:
        out["yardim"] = yardim
    if isinstance(k.get("enum"), list):
        out["secenekler"] = [str(x) for x in k["enum"]]
    # Çoklu seçim listesi (Home `items_enum`, ör. diller, Sauce tetikleri): onay kutuları.
    if out["tur"] == "list" and isinstance(k.get("items_enum"), list) and k["items_enum"]:
        out["coklu_secenekler"] = [str(x) for x in k["items_enum"]]
    etiketler = k.get("enum_labels")
    if isinstance(etiketler, dict) and etiketler:
        out["secenek_etiketleri"] = {
            str(d): str(e.get("tr") or e.get("en") or d) if isinstance(e, dict) else str(e)
            for d, e in etiketler.items()
        }
    if _sir_mi(k):
        out["sir"] = True
        out["sir_tanimli"] = tam in secrets  # değer ASLA dönmez
    else:
        out["deger"] = values.get(tam, k.get("default"))
    return out


def _varsayilan_proje_mi(pid: str) -> bool:
    v = y.ayar(os.environ, y.PROJE_ENV)
    return not v or v == pid


def _oturum(request: Request, session: Any) -> Oturum | None:
    raw = request.cookies.get(cookie_name())
    try:
        veri = session_codec().loads(raw) if raw else None
    except Exception:
        return None
    if veri is None:
        return None
    return session.scalar(
        select(Oturum).where(
            Oturum.id == veri.sid, Oturum.user_id == veri.user_id, Oturum.iptal_zamani.is_(None)
        )
    )


def _oturum_baglami(o: Oturum | None) -> urun_ayari.OturumBaglami | None:
    if o is None or not o.external_uid or not o.ctx_seed or not o.session_epoch_ms:
        return None
    return urun_ayari.OturumBaglami(
        sid=str(o.id), uid=o.external_uid, session_epoch_ms=int(o.session_epoch_ms),
        auth_time=int(o.auth_time or 0), acr=str(o.acr or "1"), ctx_seed=o.ctx_seed,
    )  # fmt: skip


def _kodlu(h: urun_ayari.HomeAyarHatasi) -> KodluHata:
    if h.durum >= 500:
        return KodluHata(503, "home_unavailable", urun_ayari.HATA_METINLERI["home_unavailable"])
    ek: dict[str, Any] = {}
    if h.alanlar:
        ek["alanlar"] = h.alanlar
        ek["alan_aciklamalari"] = {
            a: urun_ayari.ALAN_METINLERI.get(c, c) for a, c in h.alanlar.items()
        }
    if h.anahtarlar:
        ek["anahtarlar"] = h.anahtarlar
    return KodluHata(h.durum, h.kod, h.mesaj, ek=ek)


def ayarlar_govdesi(user: Principal, o: Oturum | None) -> dict[str, Any]:
    pid = user.project_id or ""
    if y.kaynak() != "home":
        return {
            "kaynak": "env",
            "proje": {"pid": pid or None, "ad": None},
            "duzenlenebilir": False,
            "yeniden_giris_gerekli": False,
            "mesaj": "Geliştirici kipi (CONFIG_SOURCE=env): ayarlar ortam dosyasından okunur; "
            "AI Probe'a bağlı kurulumda bu ekrandan düzenlenir.",
            "gruplar": [],
            "ortak": [],
            "home_links": {},
            "bekleyen": [],
            "bakim": None,
        }
    cfg = durum.etkin(pid or None)
    try:
        s = urun_ayari.sema(pid)
    except urun_ayari.HomeAyarHatasi as h:
        raise _kodlu(h) from h
    values = dict((cfg.ham.get("values") if cfg else None) or {})
    secrets = dict((cfg.ham.get("secrets") if cfg else None) or {})
    links_ham = s.get("home_links") if isinstance(s.get("home_links"), dict) else None
    home_links = dict(links_ham or (cfg.home_links if cfg else {}))
    grup_tanimlari = s.get("groups") if isinstance(s.get("groups"), dict) else {}

    tp_gruplar: dict[str, list[dict[str, Any]]] = {}
    ortak: dict[str, list[dict[str, Any]]] = {}
    for k in s.get("keys") or []:
        if not isinstance(k, dict) or not isinstance(k.get("full_key"), str):
            continue
        tam = k["full_key"]
        bolum = k.get("home_section")
        if k.get("hidden") is True and not urun_ayari.duzenlenebilir_mi(k):
            # Kayıtta gizli (ör. Home'un türettiği `tp.jira.mentions.*` accountId listeleri):
            # ekranda gösterilmez (canlı duman 2 K-10: ham Jira accountId görünüyordu).
            continue
        if urun_ayari.duzenlenebilir_mi(k):
            tp_gruplar.setdefault(str(k.get("group") or "diger"), []).append(
                _alan(k, values, secrets, duzenlenebilir=True)
            )
        elif isinstance(bolum, str) and bolum:
            ortak.setdefault(bolum, []).append(_alan(k, values, secrets, duzenlenebilir=False))
        elif tam.startswith(urun_ayari.URUN_ONEKI):
            tp_gruplar.setdefault(str(k.get("group") or "diger"), []).append(
                _alan(k, values, secrets, duzenlenebilir=False)
            )

    def _grup_sirasi(g: str) -> tuple[int, str]:
        t = grup_tanimlari.get(g) if isinstance(grup_tanimlari, dict) else None
        sira = t.get("order") if isinstance(t, dict) else None
        return (sira if isinstance(sira, int) else 10_000, g)

    def _grup_etiketi(g: str) -> str:
        t = grup_tanimlari.get(g) if isinstance(grup_tanimlari, dict) else None
        lab = t.get("label") if isinstance(t, dict) else None
        if isinstance(lab, dict):
            return str(lab.get("tr") or lab.get("en") or g)
        return g

    bakim = durum.bakim_nedeni()
    yetkili = izinli(user.rol, "settings.manage")
    baglam = _oturum_baglami(o)
    return {
        "kaynak": "home",
        "proje": {
            "pid": pid,
            "ad": (cfg.proje.get("name") if cfg else None),
        },
        "duzenlenebilir": bool(yetkili and bakim is None and baglam is not None),
        "yetkili": yetkili,
        "yeniden_giris_gerekli": bool(yetkili and baglam is None),
        "gruplar": [
            {"grup": g, "etiket": _grup_etiketi(g), "alanlar": tp_gruplar[g]}
            for g in sorted(tp_gruplar, key=_grup_sirasi)
        ],
        "ortak": [
            {
                "bolum": b,
                "etiket": BOLUM_ETIKETLERI.get(b, b),
                "baglanti": home_links.get(b),
                "alanlar": ortak[b],
            }
            for b in sorted(
                ortak, key=lambda b: (BOLUM_SIRASI.index(b) if b in BOLUM_SIRASI else 99, b)
            )
        ],
        "home_links": home_links,
        "bekleyen": list(durum.ozet().get("bekleyen") or []) if _varsayilan_proje_mi(pid) else [],
        "bakim": bakim,
    }


@router.get("/settings")
def ayarlar(request: Request, session: DbSession, user: Okur) -> dict[str, Any]:
    return ayarlar_govdesi(user, _oturum(request, session))


@router.put("/settings")
def ayar_yaz(body: AyarYazimi, request: Request, session: DbSession, user: Yazar) -> dict[str, Any]:
    if y.kaynak() != "home":
        raise KodluHata(
            409, "home_config_yok",
            "Geliştirici kipinde (CONFIG_SOURCE=env) ayarlar bu ekrandan yazılmaz.",
        )  # fmt: skip
    pid = user.project_id or ""
    o = _oturum(request, session)
    try:
        sonuc = urun_ayari.yaz(pid, _oturum_baglami(o), body.values, body.secrets)
    except urun_ayari.HomeAyarHatasi as h:
        log.warning("ayar yazımı reddedildi: %s %s", h.durum, h.kod)
        raise _kodlu(h) from h
    audit_on_commit(
        session, user.kullanici_adi, "settings.home_write", f"proje:{pid}",
        {"anahtarlar": sorted([*body.values, *body.secrets]), "degisen": sonuc["degisen"],
         "via": "aiprobe-home"},
    )  # fmt: skip
    try:  # çalışma anında etkili anahtarlar beklemeden (≤60 sn yerine hemen) gelsin
        if _varsayilan_proje_mi(pid):
            durum.yenile()
        else:
            durum.yenile_proje(pid)
    except Exception:
        log.warning("ayar yazımı sonrası config yenilenemedi", exc_info=True)
    return {**sonuc, "ayarlar": ayarlar_govdesi(user, o)}
