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
- İstisna, otomasyon ayarları (B26): Home kaydındaki `tp.automation.auto_codegen` ve
  `tp.jira.trigger_*` TP'de okunmaz; etkili değer `otomasyon_ayari` tablosudur
  (`/automation-settings`, Otomasyon ekranı). `GET /settings` bu alanları etkili değerle, salt
  okunur ve `kaynak: "otomasyon"`, `yonetim_yolu: "/otomasyon"` ile döner; `PUT /settings` bunları
  409 `otomasyon_ekrani` ile reddeder.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from collections.abc import Callable
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from tp_core.api.errors import KodluHata
from tp_core.audit.session import audit_on_commit
from tp_core.auth.deps import DbSession, session_codec
from tp_core.auth.sessions import cookie_name
from tp_core.auth.yetki import izin, izinli
from tp_core.features.otomasyon import ayarlar as otomasyon_ayarlar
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

# Jira kişi alanları (Home `ui.control: person|person_multi`, `options.source: jira_users`): değer
# ham accountId'dir; ekranda Jira görünen adı gösterilir (canlı duman 3 K-10). Şemada `ui` yoksa
# bilinen anahtarlar yedektir.
KISI_ANAHTARLARI = frozenset({"project.jira.po_account_ids"})
KISI_SINIRI = 50  # Home `max_items`
_KISI_TTL_S = 3600.0  # çözülen ad
_KISI_HATA_TTL_S = 300.0  # bulunamayan / Jira'ya ulaşılamayan
_kisi_onbellegi: dict[tuple[str, str], tuple[str | None, float]] = {}
_kisi_kilidi = threading.Lock()


def _jira_ad_cozucu(pid: str) -> Callable[[str], str | None]:
    """Projenin Jira istemcisiyle accountId → görünen ad (kısa bütçe: 3 sn, yeniden deneme yok)."""
    from tp_core.integrations.jira import JiraSettings, get_jira

    j = get_jira(JiraSettings.proje_icin(pid or None), timeout_s=3.0, max_retries=0)
    return j.kullanici_adi


# Testler bu fabrikayı değiştirir (gerçek Jira'ya çıkılmaz).
ad_cozucu_fabrikasi: Callable[[str], Callable[[str], str | None]] = _jira_ad_cozucu


def _kayitli_adlar(pid: str, kimlikler: list[str], s: Session | None) -> dict[str, str]:
    """Worker'ın Jira'dan çözüp yazdığı adlar (`jira_kisi_adi`). OAuth kipinde core-api Jira'ya
    çıkamaz (token yalnız core-worker'da); ad yalnız buradan gelir."""
    from tp_core.features.ayarlar import jira_kisi

    if s is not None:
        with s.begin_nested():  # okuma hatası isteğin işlemini bozmasın
            return jira_kisi.kayitli_adlar(s, pid, kimlikler)
    from tp_core.models import session_scope

    with session_scope() as yeni:
        return jira_kisi.kayitli_adlar(yeni, pid, kimlikler)


# Testler değiştirebilir (veritabanısız birim testleri).
kayitli_ad_okuyucu: Callable[[str, list[str], Session | None], dict[str, str]] = _kayitli_adlar


def kisi_adlari(pid: str, kimlikler: list[str], s: Session | None = None) -> dict[str, str | None]:
    """accountId → Jira görünen adı; çözülemeyen None. Yalnız gösterim.

    Sıra: süreç içi önbellek (yalnız bulunan adlar) → `jira_kisi_adi` tablosu (worker doldurur;
    her istekte bakılır, worker yazar yazmaz görünür) → doğrudan Jira (`GET /user`; token kipinde
    ya da worker'da çalışır, OAuth'ta core-api'de kurulamaz). Doğrudan Jira'nın başarısızlığı 5 dk
    hatırlanır. Jira'ya ulaşılamazsa (ya da istemci kurulamazsa) kalan kimlikler denenmez.
    """
    simdi = time.monotonic()
    sonuc: dict[str, str | None] = {}
    eksik: list[str] = []
    with _kisi_kilidi:
        for k in kimlikler:
            kayit = _kisi_onbellegi.get((pid, k))
            if kayit and kayit[0] and kayit[1] > simdi:
                sonuc[k] = kayit[0]
            else:
                eksik.append(k)
    if not eksik:
        return sonuc
    try:
        kayitli = kayitli_ad_okuyucu(pid, eksik, s)
    except Exception:
        log.info("Kayıtlı Jira adları okunamadı (pid=%s)", pid, exc_info=True)
        kayitli = {}
    canli: list[str] = []
    with _kisi_kilidi:
        for k in eksik:
            if kayitli.get(k):
                sonuc[k] = kayitli[k]
                _kisi_onbellegi[(pid, k)] = (kayitli[k], simdi + _KISI_TTL_S)
                continue
            kayit = _kisi_onbellegi.get((pid, k))
            if kayit and kayit[1] > simdi:  # yakın zamanda doğrudan Jira'da bulunamadı
                sonuc[k] = None
            else:
                canli.append(k)
    if not canli:
        return sonuc
    try:
        coz: Callable[[str], str | None] | None = ad_cozucu_fabrikasi(pid)
    except Exception:
        log.info("Jira ad çözümü kurulamadı (pid=%s)", pid, exc_info=True)
        coz = None
    for k in canli:
        ad: str | None = None
        if coz is not None:
            try:
                ad = coz(k)
            except Exception:
                log.info("Jira ad çözümü başarısız (pid=%s)", pid, exc_info=True)
                coz = None  # kalanlar denenmez
        sonuc[k] = ad
        with _kisi_kilidi:
            _kisi_onbellegi[(pid, k)] = (ad, simdi + (_KISI_TTL_S if ad else _KISI_HATA_TTL_S))
    return sonuc


def kisi_onbellegini_temizle() -> None:
    with _kisi_kilidi:
        _kisi_onbellegi.clear()


def _kisi_alani_mi(k: dict[str, Any]) -> bool:
    ui = k.get("ui") if isinstance(k.get("ui"), dict) else {}
    secenek = ui.get("options") if isinstance(ui.get("options"), dict) else {}
    return (
        ui.get("control") in ("person", "person_multi")
        or secenek.get("source") == "jira_users"
        or k.get("full_key") in KISI_ANAHTARLARI
    )


def _kimlikler(deger: Any) -> list[str]:
    if isinstance(deger, str):
        parcalar: list[Any] = deger.split(",")
    elif isinstance(deger, list):
        parcalar = deger
    else:
        return []
    out: list[str] = []
    for p in parcalar:
        if isinstance(p, str) and p.strip() and p.strip() not in out:
            out.append(p.strip())
    return out[:KISI_SINIRI]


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


OTOMASYON_YARDIMI = (
    "Etkili değer Otomasyon ekranındaki ayardır; burada salt okunur gösterilir ve "
    "Otomasyon ekranından değiştirilir. AI Probe'daki aynı adlı kayıt Testing Probe "
    "tarafından kullanılmaz."
)


def _otomasyon_alani(k: dict[str, Any], etkili: dict[str, Any]) -> dict[str, Any]:
    """B26: otomasyon ayarının Home karşılığı → etkili değerle salt okunur alan + yönlendirme."""
    alan = _alan(k, {}, {}, duzenlenebilir=False)
    alan.pop("sir", None)
    alan.pop("sir_tanimli", None)
    alan["deger"] = etkili.get(str(k["full_key"]))
    alan["kaynak"] = "otomasyon"
    alan["yonetim_yolu"] = otomasyon_ayarlar.OTOMASYON_EKRANI
    alan["yardim"] = OTOMASYON_YARDIMI
    return alan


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


def ayarlar_govdesi(user: Principal, o: Oturum | None, db: Session | None = None) -> dict[str, Any]:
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
    etkili: dict[str, Any] | None = None  # otomasyon ayarlarının etkili değeri (B26), tembel
    for k in s.get("keys") or []:
        if not isinstance(k, dict) or not isinstance(k.get("full_key"), str):
            continue
        tam = k["full_key"]
        if tam in otomasyon_ayarlar.HOME_ANAHTARLARI:
            # B26: Home'daki karşılık etkisiz; etkili değer `otomasyon_ayari`. Ayarlar ekranı onu
            # salt okunur gösterir, düzenleme Otomasyon ekranında (`automation.manage`).
            if etkili is None:
                etkili = otomasyon_ayarlar.home_karsiliklari(db) if db is not None else {}
            tp_gruplar.setdefault(str(k.get("group") or "diger"), []).append(
                _otomasyon_alani(k, etkili)
            )
            continue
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
            alan = _alan(k, values, secrets, duzenlenebilir=False)
            if _kisi_alani_mi(k) and not alan.get("sir"):
                ids = _kimlikler(alan.get("deger"))
                adlar = kisi_adlari(pid, ids, db) if ids else {}
                alan["kisiler"] = [{"id": i, "ad": adlar.get(i)} for i in ids]
            ortak.setdefault(bolum, []).append(alan)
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
    return ayarlar_govdesi(user, _oturum(request, session), session)


@router.put("/settings")
def ayar_yaz(body: AyarYazimi, request: Request, session: DbSession, user: Yazar) -> dict[str, Any]:
    if y.kaynak() != "home":
        raise KodluHata(
            409, "home_config_yok",
            "Geliştirici kipinde (CONFIG_SOURCE=env) ayarlar bu ekrandan yazılmaz.",
        )  # fmt: skip
    otomasyon = sorted(
        a for a in [*body.values, *body.secrets] if a in otomasyon_ayarlar.HOME_ANAHTARLARI
    )
    if otomasyon:
        # B26: Home'a yazılan değer etkisizdir (worker `otomasyon_ayari`nı okur); sessizce yanlış
        # yere yazmak yerine Otomasyon ekranına yönlendir.
        raise KodluHata(
            409, "otomasyon_ekrani",
            "Otomasyon ayarları Otomasyon ekranından değiştirilir.",
            ek={"anahtarlar": otomasyon, "yonetim_yolu": otomasyon_ayarlar.OTOMASYON_EKRANI},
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
    return {**sonuc, "ayarlar": ayarlar_govdesi(user, o, session)}
