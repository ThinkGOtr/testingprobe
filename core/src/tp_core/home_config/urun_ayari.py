"""TP ürün ayarlarının Home'da kullanıcı adına okunması/yazılması (AP-ÜRÜNLEŞTİRME G7, L3).

- Şema: `GET {home}/v1/config/schema?project=` (ürün SA'sı) → `{groups, keys[{…,
  editable_in_product,
  home_section?}], aliases, home_links}`. 60 sn önbellek (proje başına).
- Kullanıcı token'ı: redeem `ctx_seed` oturumda saklanır; yazmadan önce
  `POST {home}/v1/ctx-token {uid, session_epoch_ms, auth_time, acr, ctx_seed, project}` →
  `{token, expires_at}` (5 dk). (oturum, proje) başına `expires_at - 30 sn`'ye kadar önbellek.
- Yazma: `PATCH {home}/v1/config {project, values, secrets?}` + `X-Aiprobe-User-Token`.
  Yetki Home'da
  kullanıcının rolleriyle (`editable_by`); denetimde aktör kullanıcıdır (`via: product:tp`).

Güvenlik: TP **kullanıcı token'ı olmadan yazma isteği göndermez** (ürün SA'sı tek başına yazamaz;
confused deputy). İstek Home'a gitmeden önce yerelde de süzülür: yalnız `tp.` önekli ve şemada
`editable_in_product: true` olan anahtarlar; ortak (`common.*`, `project.*`, bağlantı, `surface:
home`) anahtar → yerel `surface_home` (Home da her durumda `403 surface_home` döner — derinlemesine
savunma). Token ve tohum hiçbir log satırına yazılmaz.
"""

from __future__ import annotations

import json
import os
import threading
import time
import urllib.parse
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from tp_core.home_config import yukleyici as y

SEMA_TTL_S = 60.0
TOKEN_PAYI_S = 30.0
URUN_ONEKI = "tp."


class HomeAyarHatasi(Exception):
    """Home ayar ucunun hatası (kullanıcıya iletilecek biçimde).

    `durum`: TP'nin döneceği HTTP durumu; `kod`: Home `error` kodu (ya da yerel kod); `alanlar`:
    `invalid_values` alan → hata kodu eşlemesi."""

    def __init__(
        self,
        durum: int,
        kod: str,
        mesaj: str,
        alanlar: Mapping[str, str] | None = None,
        anahtarlar: list[str] | None = None,
    ) -> None:
        super().__init__(f"{durum} {kod}")
        self.durum = durum
        self.kod = kod
        self.mesaj = mesaj
        self.alanlar = dict(alanlar or {})
        self.anahtarlar = list(anahtarlar or [])


# Home hata kodu → kullanıcıya gösterilecek Türkçe metin (TP sözlüğü; Home metni yedektir).
HATA_METINLERI: dict[str, str] = {
    "surface_home": "Bu ayar projenin ortak ayarıdır; yalnız AI Probe'da düzenlenir.",
    "other_product": "Bu ayar Testing Probe'a ait değil; yalnız kendi ürününde düzenlenir.",
    "forbidden_key": "Bu ayarı değiştirme yetkiniz yok (AI Probe'daki rolünüz yetmiyor).",
    "invalid_values": "Bazı ayarlar kaydedilemedi; işaretli alanları düzeltin.",
    "user_token_required": "Bu işlem sizin adınıza yapılır; yeniden giriş yapın.",
    "invalid_ctx_token": "Oturum doğrulaması geçersiz; yeniden giriş yapın.",
    "user_token_mismatch": (
        "Oturumunuz bu proje için değil; projeyi yeniden seçin ya da giriş yapın."
    ),
    "invalid_session": "AI Probe oturumunuz doğrulanamadı; yeniden giriş yapın.",
    "not_org_member": "Bu organizasyonun üyesi değilsiniz.",
    "not_configured": (
        "AI Probe kullanıcı adına yazma için yapılandırılmamış; yöneticinize başvurun."
    ),
    "home_unavailable": (
        "AI Probe'a şu an ulaşılamıyor; değişiklik kaydedilmedi. Biraz sonra yeniden deneyin."
    ),
    "yeniden_giris": "Ayar değiştirmek için AI Probe ile yeniden giriş yapın (oturum eski).",
}
# Alan hata kodu (`invalid_values.fields`) → metin.
ALAN_METINLERI: dict[str, str] = {
    "unknown_key": "Bilinmeyen ayar",
    "store_product": "Bu ayar Testing Probe'un kendi ekranında tutulur",
    "readonly": "Salt okunur",
    "secret_key": "Gizli değer olarak gönderilmeli",
    "not_secret": "Gizli değer değil",
}


@dataclass
class _Yapi:
    http: y.Http | None = None
    id_token: Callable[[str], str] | None = None
    saat: Callable[[], float] = time.time


_YAPI = _Yapi()
_KILIT = threading.Lock()
_SEMA: dict[str, tuple[float, dict[str, Any]]] = {}
_TOKEN: dict[tuple[str, str], tuple[float, str]] = {}


def configure(*, http: y.Http | None = None, id_token: Callable[[str], str] | None = None,
              saat: Callable[[], float] | None = None) -> None:  # fmt: skip
    """Testler: sahte Home taşıyıcısı, ID token sağlayıcı, saat."""
    if http is not None:
        _YAPI.http = http
    if id_token is not None:
        _YAPI.id_token = id_token
    if saat is not None:
        _YAPI.saat = saat


def reset() -> None:
    global _YAPI
    with _KILIT:
        _YAPI = _Yapi()
        _SEMA.clear()
        _TOKEN.clear()


def _id_token(audience: str) -> str:
    if _YAPI.id_token is not None:
        return _YAPI.id_token(audience)
    from tp_core.auth import aiprobe

    try:
        return aiprobe.token_saglayici()(audience)
    except aiprobe.HomeUlasilamaz as exc:
        raise y.Ulasilamaz("servis kimliği alınamadı") from exc


def _adres() -> tuple[str, str]:
    url, audience = y.home_adresi(os.environ)
    if not url:
        raise HomeAyarHatasi(503, "home_unavailable", HATA_METINLERI["home_unavailable"])
    return url.rstrip("/"), (audience or url).rstrip("/")


def _istek(
    yontem: str, yol: str, govde: Mapping[str, Any] | None = None,
    ek_basliklar: Mapping[str, str] | None = None,
) -> y.HttpYanit:  # fmt: skip
    url, audience = _adres()
    try:
        basliklar = {
            "Authorization": f"Bearer {_id_token(audience)}",
            "Accept": "application/json",
            **(dict(ek_basliklar or {})),
        }
        veri = None
        if govde is not None:
            basliklar["Content-Type"] = "application/json"
            veri = json.dumps(dict(govde), ensure_ascii=False).encode("utf-8")
        r = (_YAPI.http or y.urllib_http)(yontem, url + yol, basliklar, veri, y.ZAMAN_ASIMI_S)
    except y.Ulasilamaz as exc:
        raise HomeAyarHatasi(503, "home_unavailable", HATA_METINLERI["home_unavailable"]) from exc
    if r.durum >= 500 or r.durum in y.GECICI:
        raise HomeAyarHatasi(503, "home_unavailable", HATA_METINLERI["home_unavailable"])
    return r


def _home_hatasi(r: y.HttpYanit) -> HomeAyarHatasi:
    try:
        v = r.json()
    except y.SozlesmeHatasi:
        v = {}
    v = v if isinstance(v, Mapping) else {}
    kod = str(v.get("error") or "home_hatasi")
    metin = HATA_METINLERI.get(kod) or str(v.get("message") or "AI Probe isteği reddetti.")
    alanlar_ham = v.get("fields")
    alanlar = (
        {str(k)[:120]: str(c)[:60] for k, c in alanlar_ham.items()}
        if isinstance(alanlar_ham, Mapping)
        else {}
    )
    anahtarlar: list[str] = []
    if isinstance(v.get("key"), str):
        anahtarlar.append(v["key"][:120])
    if isinstance(v.get("keys"), list):
        anahtarlar += [str(x)[:120] for x in v["keys"] if isinstance(x, str)]
    # 401 (oturum/token) kullanıcıya "yeniden giriş" olarak; 5xx yok (_istek'te 503'e çevrildi).
    durum = 401 if r.durum == 401 else (r.durum if 400 <= r.durum < 500 else 502)
    return HomeAyarHatasi(durum, kod, metin, alanlar, anahtarlar)


# ------------------------------------------------------------------ şema


def sema(pid: str, *, taze: bool = False) -> dict[str, Any]:
    """`GET /v1/config/schema?project=` (60 sn önbellek)."""
    simdi = _YAPI.saat()
    with _KILIT:
        k = _SEMA.get(pid)
        if k is not None and not taze and simdi - k[0] < SEMA_TTL_S:
            return k[1]
    r = _istek("GET", "/v1/config/schema?" + urllib.parse.urlencode({"project": pid}))
    if r.durum != 200:
        raise _home_hatasi(r)
    try:
        v = r.json()
    except y.SozlesmeHatasi as exc:
        raise HomeAyarHatasi(502, "home_hatasi", "AI Probe yanıtı okunamadı.") from exc
    if not isinstance(v, Mapping) or not isinstance(v.get("keys"), list):
        raise HomeAyarHatasi(502, "home_hatasi", "AI Probe yanıtı okunamadı.")
    sonuc = dict(v)
    with _KILIT:
        _SEMA[pid] = (simdi, sonuc)
    return sonuc


def duzenlenebilir_mi(anahtar: Mapping[str, Any]) -> bool:
    """TP ekranında düzenlenebilir: şemada `editable_in_product` VE `tp.` önekli tam anahtar."""
    tam = str(anahtar.get("full_key") or "")
    return anahtar.get("editable_in_product") is True and tam.startswith(URUN_ONEKI)


def duzenlenebilir_anahtarlar(s: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    return {
        str(k["full_key"]): k
        for k in s.get("keys") or []
        if isinstance(k, Mapping) and duzenlenebilir_mi(k)
    }


# ------------------------------------------------------------------ kullanıcı token'ı


@dataclass(frozen=True)
class OturumBaglami:
    """Oturum satırından ctx token isteğine giden alanlar (tohum repr'de görünmez)."""

    sid: str
    uid: str
    session_epoch_ms: int
    auth_time: int
    acr: str
    ctx_seed: str = field(repr=False)


def kullanici_tokeni(o: OturumBaglami, pid: str) -> str:
    """`POST /v1/ctx-token` → kısa ömürlü kullanıcı token'ı ((oturum, proje) başına önbellekli)."""
    simdi = _YAPI.saat()
    anahtar = (o.sid, pid)
    with _KILIT:
        k = _TOKEN.get(anahtar)
        if k is not None and simdi < k[0]:
            return k[1]
    r = _istek(
        "POST",
        "/v1/ctx-token",
        {
            "uid": o.uid,
            "session_epoch_ms": o.session_epoch_ms,
            "auth_time": o.auth_time,
            "acr": o.acr,
            "ctx_seed": o.ctx_seed,
            "project": pid,
        },
    )
    if r.durum != 200:
        raise _home_hatasi(r)
    try:
        v = r.json()
        token, bitis = str(v["token"]), float(v["expires_at"])
    except (KeyError, TypeError, ValueError, y.SozlesmeHatasi) as exc:
        raise HomeAyarHatasi(502, "home_hatasi", "AI Probe yanıtı okunamadı.") from exc
    if not token:
        raise HomeAyarHatasi(502, "home_hatasi", "AI Probe yanıtı okunamadı.")
    with _KILIT:
        _TOKEN[anahtar] = (bitis - TOKEN_PAYI_S, token)
    return token


def token_unut(sid: str, pid: str) -> None:
    with _KILIT:
        _TOKEN.pop((sid, pid), None)


# ------------------------------------------------------------------ yazma


def yerel_suz(s: Mapping[str, Any], values: Mapping[str, Any], secrets: Mapping[str, Any]) -> None:
    """Home'a gitmeden önce: yalnız düzenlenebilir `tp.*` anahtarları. Ortak/başka ürün anahtarı →
    403 `surface_home` (istek bütünüyle reddedilir, Home'a hiçbir şey gönderilmez)."""
    izinli = duzenlenebilir_anahtarlar(s)
    bilinen = {str(k.get("full_key")): k for k in s.get("keys") or [] if isinstance(k, Mapping)}
    ortak: list[str] = []
    bilinmeyen: dict[str, str] = {}
    for tam in [*values, *secrets]:
        if tam in izinli:
            continue
        if not tam.startswith(URUN_ONEKI) or (tam in bilinen and bilinen[tam].get("home_section")):
            ortak.append(tam)
        elif tam in bilinen:
            bilinmeyen[tam] = "readonly"
        else:
            bilinmeyen[tam] = "unknown_key"
    if ortak:
        raise HomeAyarHatasi(403, "surface_home", HATA_METINLERI["surface_home"],
                             anahtarlar=sorted(ortak))  # fmt: skip
    if bilinmeyen:
        raise HomeAyarHatasi(400, "invalid_values", HATA_METINLERI["invalid_values"], bilinmeyen)


def yaz(
    pid: str,
    o: OturumBaglami | None,
    values: Mapping[str, Any],
    secrets: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Kullanıcı adına `PATCH /v1/config`. Oturumda tohum yoksa yazma yok (yeniden giriş)."""
    secrets = dict(secrets or {})
    if not values and not secrets:
        raise HomeAyarHatasi(400, "degisiklik_yok", "Kaydedilecek değişiklik yok.")
    s = sema(pid)
    yerel_suz(s, values, secrets)
    if o is None:
        raise HomeAyarHatasi(401, "yeniden_giris", HATA_METINLERI["yeniden_giris"])
    token = kullanici_tokeni(o, pid)
    govde: dict[str, Any] = {"project": pid, "values": dict(values)}
    if secrets:
        govde["secrets"] = secrets
    r = _istek("PATCH", "/v1/config", govde, {"X-Aiprobe-User-Token": token})
    if r.durum == 401:
        token_unut(o.sid, pid)  # süresi dolmuş/geçersiz token bir sonraki denemede yenilenir
    if r.durum != 200:
        raise _home_hatasi(r)
    try:
        v = r.json()
    except y.SozlesmeHatasi:
        v = {}
    v = v if isinstance(v, Mapping) else {}
    degisen = [str(x) for x in v.get("changed") or [] if isinstance(x, str)]
    uyarilar = [w for w in v.get("warnings") or [] if isinstance(w, Mapping)]
    return {"degisen": degisen, "uyarilar": uyarilar}
