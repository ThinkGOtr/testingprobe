"""AI Probe ortak girişi (TEKNIK-TASARIM §8.14, CONTRACT v1 "Ürün tarafı").

Yalnız `TP_AUTH_MODE=aiprobe|both`; `local` kipte bütün uçlar 404 (rota yok gibi).

- `GET  /auth/aiprobe/login?continue=` → `state` çerezi + 302 `{AIPROBE_ID_ORIGIN}/login`.
  State çerezi İSTEK BAŞINA anahtarlıdır (`__Host-aiprobe_state_<sha256(state)[:16]>`): aynı
  tarayıcıda eşzamanlı iki giriş akışı (ör. iki sekme aynı anda yeniden girişe düştü) birbirinin
  çerezini ezmez. Doğrulama gevşemez: callback'teki `state` için adlandırılmış çerez bulunmalı ve
  içindeki state sabit zamanlı karşılaştırmayla eşit olmalıdır (çerezi yalnız bizim köken
  yazabilir).
- `GET  /auth/aiprobe/callback?code=&state=` → state eşleşmesi → sunucudan takas → JIT → oturum
  (302 `continue`) ya da rol seçici (302 `/rol-sec?continue=`).
- `GET  /auth/aiprobe/hesaplar` → rol seçici / "Rol değiştir" listesi.
- `POST /auth/aiprobe/rol-sec {app_user_id}` → seçim çereziyle oturum.
- `POST /auth/aiprobe/rol-degistir {app_user_id}` → bağ + rol taze kontrolle doğrulanır, yeni sid.

Çerezler hep `__Host-` önekli (Secure, Path=/, alan adı yok); tek istisna CONTRACT'a göre yerel
geliştirme: düz `http://localhost` isteğinde state çerezi Secure'suz `aiprobe_state` adıyla
yazılır. Hata gövdesi `{"detail", "kod"}`;
`login` ve `callback` tarayıcı gezintisidir: istek `Accept: text/html` taşıyorsa aynı durum kodu
Türkçe bir hata sayfasıyla döner ("Tekrar dene" → yeniden giriş; JSON gösterilmez).
State uyuşmazlığında tarayıcı gezintisi önce SESSİZCE bir kez yeniden girişe yönlenir (kısa ömürlü
`aiprobe_yeniden` çereziyle döngü kilidi); ikinci uyuşmazlıkta hata sayfası gösterilir.
"""

from __future__ import annotations

import hashlib
import hmac
import html
import logging
import secrets
import uuid
from dataclasses import replace
from typing import Annotated, Any
from urllib.parse import quote, unquote, urlencode

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from pydantic import BaseModel
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from tp_core.api.errors import KodluHata, proje_rolu_yok
from tp_core.api.routers.auth import me_of, set_session_cookie
from tp_core.audit import audit_on_commit
from tp_core.auth import aiprobe
from tp_core.auth.deps import Codec, CurrentUser, DbSession
from tp_core.auth.display import display_name, kaynakli_ad
from tp_core.auth.sessions import (
    SessionCodec,
    aiprobe_acik,
    cookie_name,
    open_session,
    revoke_session,
)
from tp_core.config import get_settings
from tp_core.models import AppUser, KimlikBagi, Oturum

router = APIRouter(prefix="/auth/aiprobe", tags=["auth"])
log = logging.getLogger(__name__)

STATE_COOKIE = "__Host-aiprobe_state"
# CONTRACT "Ürün tarafı": yerel http'de (yalnız localhost) Secure'suz ad.
STATE_COOKIE_YEREL = "aiprobe_state"
YEREL_HOSTLAR = frozenset({"localhost", "127.0.0.1", "::1"})
STATE_MAX_AGE_S = 600
# State uyuşmazlığında tek seferlik sessiz yeniden giriş kilidi (döngü olmasın).
YENIDEN_COOKIE = "__Host-aiprobe_yeniden"
YENIDEN_COOKIE_YEREL = "aiprobe_yeniden"
YENIDEN_MAX_AGE_S = 120
SECIM_COOKIE = "__Host-tp_rol_secimi"
SECIM_SALT = "tp-rol-secimi-v1"
SECIM_MAX_AGE_S = 600
ROL_SEC_SAYFASI = "/rol-sec"


def _acik() -> None:
    if not aiprobe_acik():
        raise KodluHata(404, "bulunamadi", "Not Found")


router.dependencies.append(Depends(_acik))


def _yapilandirma_eksik() -> bool:
    ayar = get_settings()
    return not ayar.aiprobe_home_run_url or not ayar.aiprobe_id_origin


YAPILANDIRMA_YOK = "AI Probe girişi yapılandırılmamış (AIPROBE_* eksik)"


def _guvenli_cerez(ad: str) -> bool:
    # Secure'suz yalnız yerel http adları (`aiprobe_state_…`, `aiprobe_yeniden`); geri kalan hepsi
    # `__Host-` önekli.
    return ad.startswith("__Host-")


def _cerez(yanit: Response, ad: str, deger: str, max_age: int) -> None:
    yanit.set_cookie(
        ad,
        deger,
        max_age=max_age,
        httponly=True,
        samesite="lax",
        secure=_guvenli_cerez(ad),
        path="/",
    )


def _cerez_sil(yanit: Response, ad: str) -> None:
    yanit.delete_cookie(ad, path="/", httponly=True, samesite="lax", secure=_guvenli_cerez(ad))


def _yerel_http(request: Request) -> bool:
    return request.url.scheme == "http" and request.url.hostname in YEREL_HOSTLAR


def _state_cerezi(request: Request, state: str | None = None) -> str:
    """İsteğin kanalına göre state çerezinin adı: düz http + localhost → Secure'suz yerel ad.

    `state` verilince ad istek başına anahtarlıdır (`<önek>_<sha256(state)[:16]>`): eşzamanlı
    akışların çerezleri ayrı kalır. `state=None` → eski tek çerez adı (geçiş: dağıtım anında süren
    akışlar için yalnız okunur/silinir).

    Okuma da aynı kuralla yapılır: https'de Secure'suz (araya girilerek yazılabilen) çerez kabul
    edilmez.
    """
    onek = STATE_COOKIE_YEREL if _yerel_http(request) else STATE_COOKIE
    if state is None:
        return onek
    return f"{onek}_{hashlib.sha256(state.encode()).hexdigest()[:16]}"


def _yeniden_cerezi(request: Request) -> str:
    return YENIDEN_COOKIE_YEREL if _yerel_http(request) else YENIDEN_COOKIE


def _onceki_oturumu_kapat(request: Request, session: Session, codec: SessionCodec) -> bool:
    """Tarayıcıda önceki bir oturum çerezi varsa o `oturum` satırı iptal edilir (yeni girişte eski
    sid kopyası geçerli kalmasın). İptal edildiyse True."""
    raw = request.cookies.get(cookie_name())
    veri = codec.loads(raw) if raw else None
    return veri is not None and revoke_session(session, veri)


def _hata(status: int, kod: str, detail: str, *sil: str) -> JSONResponse:
    """İstisna değil yanıt: denetim kaydı commit edilir, tek kullanımlık çerezler silinir."""
    yanit = JSONResponse({"detail": detail, "kod": kod}, status_code=status)
    for ad in sil:
        _cerez_sil(yanit, ad)
    return yanit


HATA_BASLIGI = {
    "durum_uyusmuyor": "Giriş isteği doğrulanamadı",
    "giris_kodu_gecersiz": "Giriş bağlantısının süresi doldu",
    "kimlik_servisi_yok": "AI Probe kimlik servisine ulaşılamıyor",
    "org_reddi": "Kuruluşunuzun erişimi yok",
    "rol_yok": "Testing Probe'da rolünüz yok",
}


def _html_ister(request: Request) -> bool:
    return "text/html" in request.headers.get("accept", "").lower()


def _hata_sayfasi(
    request: Request, status: int, kod: str, detail: str, devam: str, *sil: str
) -> Response:
    """Tarayıcı gezintisinde Türkçe hata sayfası (aynı durum kodu); API istemcisine JSON.

    "Tekrar dene" göreli bağlantıdır (`login?continue=`): sayfa `…/auth/aiprobe/callback`
    (portal önekiyle `/api/auth/aiprobe/callback`) altında sunulduğu için önekten bağımsız olarak
    aynı dizindeki giriş ucuna gider. Betik yok (portal CSP'si `script-src 'self'`).
    """
    if not _html_ister(request):
        return _hata(status, kod, detail, *sil)
    baslik = html.escape(HATA_BASLIGI.get(kod, "Giriş yapılamadı"))
    tekrar = html.escape("login?" + urlencode({"continue": aiprobe.guvenli_continue(devam)}))
    govde = f"""<!doctype html>
<html lang="tr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<title>{baslik} · Testing Probe</title>
<style>
:root {{ color-scheme: light dark; --zemin: #f6f7fb; --kart: #fff; --metin: #0b0b14;
  --soluk: #4b5263; --kenar: #d9dbea; --vurgu: #4338ca; --vurgu-metin: #fff; }}
@media (prefers-color-scheme: dark) {{ :root {{ --zemin: #07070f; --kart: #0f0f1c; --metin: #f0f0ff;
  --soluk: #a3acbf; --kenar: #2e2e58; --vurgu: #6366f1; --vurgu-metin: #fff; }} }}
* {{ box-sizing: border-box; }}
body {{ margin: 0; min-height: 100vh; display: grid; place-items: center; padding: 16px;
  background: var(--zemin); color: var(--metin); font: 16px/1.5 system-ui, sans-serif; }}
main {{ width: min(460px, 100%); background: var(--kart); border: 1px solid var(--kenar);
  border-radius: 14px; padding: 28px 24px; }}
h1 {{ margin: 0 0 8px; font-size: 1.35rem; }}
p {{ margin: 0 0 12px; }}
.kod {{ color: var(--soluk); font-size: .875rem; }}
.eylemler {{ display: flex; gap: 12px; align-items: center; flex-wrap: wrap; margin-top: 20px; }}
.dugme {{ display: inline-block; padding: 10px 18px; border-radius: 10px; background: var(--vurgu);
  color: var(--vurgu-metin); text-decoration: none; font-weight: 600; }}
a {{ color: inherit; }}
a:focus-visible {{ outline: 2px solid var(--vurgu); outline-offset: 2px; }}
</style>
</head>
<body>
<main>
<h1>{baslik}</h1>
<p>{html.escape(detail)}.</p>
<p class="kod">Hata kodu: <code>{html.escape(kod)}</code></p>
<div class="eylemler">
<a class="dugme" href="{tekrar}">Tekrar dene</a>
<a href="/">Ana sayfa</a>
</div>
</main>
</body>
</html>
"""
    yanit = HTMLResponse(govde, status_code=status, headers={"Cache-Control": "no-store"})
    for ad in sil:
        _cerez_sil(yanit, ad)
    return yanit


# ------------------------------------------------------------------ giriş


@router.get("/login")
def login(
    request: Request, continue_: Annotated[str | None, Query(alias="continue")] = None
) -> Response:
    ayar = get_settings()
    devam = aiprobe.guvenli_continue(continue_)
    if _yapilandirma_eksik():
        return _hata_sayfasi(request, 503, "kimlik_servisi_yok", YAPILANDIRMA_YOK, devam)
    state = secrets.token_urlsafe(32)
    hedef = f"{ayar.aiprobe_id_origin.rstrip('/')}/login?" + urlencode(
        {"product": ayar.aiprobe_product_id, "state": state, "continue": devam}
    )
    yanit = RedirectResponse(hedef, status_code=302)
    _cerez(
        yanit, _state_cerezi(request, state), f"{state}|{quote(devam, safe='')}", STATE_MAX_AGE_S
    )
    return yanit


def _oturum_ac(
    session: Session,
    codec: SessionCodec,
    user: AppUser,
    devir_uid: str,
    kimlik: aiprobe.OturumKimligi,
    urunler: dict[str, list[str]] | None,
    yanit: Response,
    *,
    eylem: str = "auth.login",
    ozet: dict[str, Any] | None = None,
    org_id: str | None = None,
    project_id: str | None = None,
    ctx_seed: str | None = None,
) -> None:
    sid = open_session(
        session,
        user.id,
        codec.max_age_s,
        external_uid=devir_uid,
        auth_time=kimlik.auth_time,
        acr=kimlik.acr,
        session_epoch_ms=kimlik.session_epoch_ms,
        urunler=urunler,
        org_id=org_id,
        project_id=project_id,
        ctx_seed=ctx_seed,
    )
    audit_on_commit(
        session,
        user.kullanici_adi,
        eylem,
        f"app_user:{user.id}",
        {"kanal": "aiprobe", "sid": sid, **(ozet or {})},
    )
    set_session_cookie(yanit, codec, user, sid)


def _akis_cerezlerini_sil(request: Request, yanit: Response, *adlar: str) -> None:
    """Başarılı akışın tek kullanımlık çerezleri (yalnız istekte olanlar; diğer sekmelerin süren
    akışlarının anahtarlı çerezlerine dokunulmaz)."""
    for ad in dict.fromkeys(adlar):
        if ad in request.cookies:
            _cerez_sil(yanit, ad)


@router.get("/callback")
def callback(
    request: Request,
    session: DbSession,
    codec: Codec,
    code: Annotated[str, Query(max_length=512)] = "",
    state: Annotated[str, Query(max_length=256)] = "",
) -> Response:
    state_adi = _state_cerezi(request, state)
    raw = request.cookies.get(state_adi) or ""
    eski_adi = _state_cerezi(request)  # geçiş: tek çerezli eski akış
    if not raw:
        raw = request.cookies.get(eski_adi) or ""
    cerez_state, _, cerez_devam = raw.partition("|")
    devam = aiprobe.guvenli_continue(unquote(cerez_devam) or "/")
    yeniden_adi = _yeniden_cerezi(request)

    def hata(status: int, kod: str, detail: str) -> Response:
        return _hata_sayfasi(request, status, kod, detail, devam, state_adi, yeniden_adi)

    if _yapilandirma_eksik():
        return hata(503, "kimlik_servisi_yok", YAPILANDIRMA_YOK)
    if not cerez_state or not state or not hmac.compare_digest(cerez_state, state):
        log.warning("AI Probe girişi: state uyuşmadı (login CSRF ya da süresi dolmuş çerez)")
        audit_on_commit(session, aiprobe.AKTOR, "auth.aiprobe_rejected", None, {"neden": "state"})
        if _html_ister(request) and not request.cookies.get(yeniden_adi):
            # Tarayıcı gezintisi: bir kez sessizce yeni bir giriş akışı (takas YAPILMAZ; yeni state
            # ile baştan). Kilit çerezi ikinci uyuşmazlıkta döngü yerine hata sayfası gösterir.
            yanit_ = RedirectResponse("login?" + urlencode({"continue": devam}), status_code=302)
            _cerez(yanit_, yeniden_adi, "1", YENIDEN_MAX_AGE_S)
            yanit_.headers["Cache-Control"] = "no-store"
            return yanit_
        return hata(400, "durum_uyusmuyor", "Giriş isteği doğrulanamadı; yeniden deneyin")
    try:
        devir = aiprobe.home().redeem(code)
    except aiprobe.GecersizKod:
        audit_on_commit(session, aiprobe.AKTOR, "auth.aiprobe_rejected", None, {"neden": "kod"})
        return hata(400, "giris_kodu_gecersiz", "Giriş kodu geçersiz veya süresi dolmuş")
    except aiprobe.HomeUlasilamaz:
        return hata(503, "kimlik_servisi_yok", "AI Probe kimlik servisine ulaşılamıyor")
    if not hmac.compare_digest(devir.state, state):
        audit_on_commit(session, aiprobe.AKTOR, "auth.aiprobe_rejected", None, {"neden": "state"})
        return hata(400, "durum_uyusmuyor", "Giriş isteği doğrulanamadı; yeniden deneyin")
    if not aiprobe.izinli_org(devir.org, devir.org_status, devir.org_products_allowed):
        audit_on_commit(
            session, aiprobe.AKTOR, "auth.aiprobe_rejected", f"kimlik:{devir.uid}", {"neden": "org"}
        )
        return hata(403, "org_reddi", "Bu kuruluşun Testing Probe erişimi yok")
    # Oturumun projesi: proje kipinde seçilen giriş projesi (§6.1), değilse devirdeki proje
    # (yalnız başlık bağlamı).
    proje_id = devir.project_id
    if aiprobe.proje_kipi():
        # Çok proje: roller seçilen giriş projesindeki üyelikten (claim birleşimi yok sayılır).
        try:
            projeler = aiprobe.kullanici_projeleri(devir.uid, taze=True)
        except aiprobe.HomeUlasilamaz:
            return hata(503, "kimlik_servisi_yok", "AI Probe kimlik servisine ulaşılamıyor")
        secim_ = aiprobe.giris_projesi(session, devir, projeler)
        if secim_ is not None:
            proje_id = secim_[0]
            ozet_ = next(p for p in projeler if p.pid == proje_id)
            devir = aiprobe.devri_rollerle_suz(devir, ozet_.roller)
        else:
            devir = replace(devir, roles=())
    roller = aiprobe.tp_rolleri(devir.roles, devir.acr)
    if not roller:
        audit_on_commit(
            session, aiprobe.AKTOR, "auth.aiprobe_rejected", f"kimlik:{devir.uid}", {"neden": "rol"}
        )
        return hata(403, "rol_yok", "Testing Probe'da rolünüz yok")

    aiprobe.jit_hesaplar(session, devir, roller)
    adaylar = [h for h in aiprobe.bagli_hesaplar(session, devir.uid) if h.rol in roller]
    kimlik = aiprobe.OturumKimligi(devir.auth_time, devir.acr, devir.session_epoch_ms)
    onceki_kapandi = _onceki_oturumu_kapat(request, session, codec)
    if len(adaylar) == 1:
        yanit: Response = RedirectResponse(devam, status_code=302)
        _oturum_ac(session, codec, adaylar[0], devir.uid, kimlik, devir.products, yanit,
                   ozet={"acr": devir.acr}, org_id=devir.org_id,
                   project_id=proje_id, ctx_seed=devir.ctx_seed)  # fmt: skip
        _secimi_kaydet(session, devir.uid, proje_id)
        _akis_cerezlerini_sil(request, yanit, state_adi, eski_adi, yeniden_adi)
        return yanit
    secim = {
        "x": devir.uid,
        "t": devir.auth_time,
        "r": list(roller),
        "h": [str(h.id) for h in adaylar],
        "c": devam,
        "a": devir.acr,
        "e": devir.session_epoch_ms,
        "p": devir.products,
        "o": devir.org_id,
        "j": proje_id,
        # Rol seçimine kadar (≤10 dk, imzalı çerez) Home ctx tohumu; oturum açılınca satıra geçer.
        "s": devir.ctx_seed,
    }
    yanit = RedirectResponse(f"{ROL_SEC_SAYFASI}?continue={quote(devam, safe='')}", 302)
    _cerez(yanit, SECIM_COOKIE, codec.dumps_signed(SECIM_SALT, secim), SECIM_MAX_AGE_S)
    _akis_cerezlerini_sil(request, yanit, state_adi, eski_adi, yeniden_adi)
    if onceki_kapandi:
        _cerez_sil(yanit, cookie_name())
    return yanit


# ------------------------------------------------------------------ rol seçici / rol değiştir


class Hesap(BaseModel):
    id: uuid.UUID
    kullanici_adi: str
    rol: str
    gorunen_ad: str


class Hesaplar(BaseModel):
    hesaplar: list[Hesap]
    aktif_id: uuid.UUID | None = None


class HesapSec(BaseModel):
    app_user_id: uuid.UUID


def _secim(request: Request, codec: SessionCodec) -> dict[str, Any] | None:
    raw = request.cookies.get(SECIM_COOKIE)
    veri = codec.loads_signed(SECIM_SALT, raw, SECIM_MAX_AGE_S) if raw else None
    if not isinstance(veri, dict) or not {"x", "t", "r", "h", "c"} <= veri.keys():
        return None
    return veri


def _hesap(u: AppUser) -> Hesap:
    ad_soyad = kaynakli_ad(u.ad_soyad, u.ad_kaynak)
    ad = {u.kullanici_adi.lower(): ad_soyad} if ad_soyad else None
    return Hesap(
        id=u.id,
        kullanici_adi=u.kullanici_adi,
        rol=u.rol,
        gorunen_ad=display_name(u.kullanici_adi, u.rol, ad),
    )


def _oturum_satiri(request: Request, session: Session, codec: SessionCodec) -> Oturum | None:
    raw = request.cookies.get(cookie_name())
    veri = codec.loads(raw) if raw else None
    if veri is None:
        return None
    return session.scalar(
        select(Oturum).where(
            Oturum.id == veri.sid,
            Oturum.user_id == veri.user_id,
            Oturum.iptal_zamani.is_(None),
            Oturum.external_uid.is_not(None),
        )
    )


@router.get("/hesaplar", response_model=Hesaplar)
def hesaplar(request: Request, session: DbSession, codec: Codec) -> JSONResponse:
    secim = _secim(request, codec)
    if secim is not None:
        izinli = set(secim["h"])
        liste = [
            _hesap(h)
            for h in aiprobe.bagli_hesaplar(session, secim["x"])
            if str(h.id) in izinli and h.rol in secim["r"]
        ]
        govde = Hesaplar(hesaplar=liste).model_dump(mode="json")
        return JSONResponse(govde | {"continue": aiprobe.guvenli_continue(secim["c"])})
    # Etkin AI Probe oturumu: "Rol değiştir" menüsü (oturumun kendisi current_user ile doğrulanır).
    from tp_core.auth.deps import current_user

    p = current_user(request, Response(), session, codec)
    o = _oturum_satiri(request, session, codec)
    if o is None or o.external_uid is None:
        raise KodluHata(403, "yasak", "Yalnız AI Probe oturumunda kullanılabilir")
    # Proje kipinde yalnız seçili projedeki roller (sunucuda süzülür; §6.3).
    try:
        roller: frozenset[str] | None = aiprobe.kontrol_et(
            o.external_uid, aiprobe.OturumKimligi.of(o), pid=p.project_id if
            aiprobe.proje_kipi() else None,
        ).roles  # fmt: skip
    except aiprobe.ProjeRolleriYok:
        roller = frozenset()
    except aiprobe.HomeUlasilamaz:
        roller = None if not aiprobe.proje_kipi() else p.roller
    liste = [
        _hesap(h)
        for h in aiprobe.bagli_hesaplar(session, o.external_uid)
        if roller is None or h.rol in roller
    ]
    return JSONResponse(Hesaplar(hesaplar=liste, aktif_id=p.id).model_dump(mode="json"))


@router.post("/rol-sec")
def rol_sec(body: HesapSec, request: Request, session: DbSession, codec: Codec) -> JSONResponse:
    secim = _secim(request, codec)
    if secim is None:
        raise KodluHata(401, "yetkisiz", "Rol seçiminin süresi doldu; yeniden giriş yapın")
    hedef = session.get(AppUser, body.app_user_id)
    bag = session.scalar(
        select(KimlikBagi.external_uid).where(KimlikBagi.app_user_id == body.app_user_id)
    )
    if (
        hedef is None
        or str(hedef.id) not in secim["h"]
        or bag != secim["x"]
        or hedef.rol not in secim["r"]
    ):
        raise KodluHata(403, "yasak", "Bu rol hesabı size bağlı değil")
    kimlik = aiprobe.OturumKimligi(
        int(secim["t"]), str(secim.get("a") or "1"), int(secim["e"]) if secim.get("e") else None
    )
    # Seçim çerezi 10 dk geçerli: bu arada AI Probe'da iptal/rol kaldırma olmuş olabilir; oturum
    # açmadan önce taze kontrol.
    try:
        sonuc = aiprobe.kontrol_et(secim["x"], kimlik, taze=True)
    except aiprobe.HomeUlasilamaz as exc:
        raise KodluHata(
            503, "kimlik_servisi_yok", "AI Probe kimlik servisine ulaşılamıyor"
        ) from exc
    if not sonuc.valid:
        aiprobe.iptal_et(secim["x"], None, sonuc.reason or "gecersiz", kimlik=kimlik)
        return _hata(401, "yetkisiz", "Oturumunuz sonlandırıldı; yeniden giriş yapın", SECIM_COOKIE)
    if hedef.rol not in aiprobe.tp_rolleri(sonuc.roles, kimlik.acr):
        raise KodluHata(403, "yasak", "Bu rol AI Probe hesabınızda tanımlı değil")
    proje_id = secim.get("j")
    if aiprobe.proje_kipi() and proje_id:
        _proje_rolu_gerekli(secim["x"], str(proje_id), kimlik, hedef.rol)
    _onceki_oturumu_kapat(request, session, codec)
    yanit = JSONResponse(
        me_of(session, hedef.id, hedef.kullanici_adi, hedef.rol).model_dump(mode="json")
        | {"continue": aiprobe.guvenli_continue(secim["c"])}
    )
    _oturum_ac(session, codec, hedef, secim["x"], kimlik, sonuc.products or secim.get("p"), yanit,
               ozet={"acr": kimlik.acr, "secim": True}, org_id=secim.get("o"),
               project_id=proje_id,
               ctx_seed=secim.get("s") if isinstance(secim.get("s"), str) else None)  # fmt: skip
    _secimi_kaydet(session, secim["x"], proje_id)
    _cerez_sil(yanit, SECIM_COOKIE)
    return yanit


@router.post("/rol-degistir")
def rol_degistir(
    body: HesapSec, request: Request, session: DbSession, codec: Codec, user: CurrentUser
) -> JSONResponse:
    o = _oturum_satiri(request, session, codec)
    if o is None or o.external_uid is None:
        raise KodluHata(403, "yasak", "Rol değiştirme yalnız AI Probe oturumunda kullanılabilir")
    uid, kimlik = o.external_uid, aiprobe.OturumKimligi.of(o)
    hedef = session.get(AppUser, body.app_user_id)
    bag = session.scalar(
        select(KimlikBagi.external_uid).where(KimlikBagi.app_user_id == body.app_user_id)
    )
    if hedef is None or bag != uid:
        raise KodluHata(403, "yasak", "Bu rol hesabı size bağlı değil")
    try:
        sonuc = aiprobe.kontrol_et(uid, kimlik, taze=True)
    except aiprobe.HomeUlasilamaz as exc:
        raise KodluHata(
            503, "kimlik_servisi_yok", "AI Probe kimlik servisine ulaşılamıyor"
        ) from exc
    if not sonuc.valid:
        # Bu isteğin işlemi oturum satırını kilitlemiş olabilir: iptal aynı işlemde yazılır ve
        # yanıt istisna değil (commit edilir).
        ids = [h.id for h in aiprobe.bagli_hesaplar(session, uid)]
        neden = sonuc.reason or "gecersiz"
        ozet: dict[str, Any] = {"neden": neden}
        if aiprobe.kapsamli_iptal_mi(neden, None, kimlik):
            # `revoked` bu oturuma özgü: başka cihazda sonradan açılmış oturum kapanmaz.
            assert kimlik.session_epoch_ms is not None
            ozet["kapsam"] = "bu_ve_onceki_oturumlar"
            ozet["oturum"] = aiprobe.eski_oturumlari_iptal_et(session, ids, kimlik.session_epoch_ms)
        else:
            aiprobe.epoch_artir(session, ids)
        audit_on_commit(session, aiprobe.AKTOR, "auth.aiprobe_revoked", f"kimlik:{uid}", ozet)
        aiprobe.ONBELLEK.unut(uid)
        yanit = _hata(401, "yetkisiz", "Oturumunuz sonlandırıldı; yeniden giriş yapın")
        yanit.delete_cookie(cookie_name(), path="/", httponly=True, samesite="lax", secure=True)
        return yanit
    if hedef.rol not in aiprobe.tp_rolleri(sonuc.roles, kimlik.acr):
        raise KodluHata(403, "yasak", "Bu rol AI Probe hesabınızda tanımlı değil")
    if aiprobe.proje_kipi() and user.project_id:
        # Rol değişimi projeyi değiştirmez: hedef rol seçili projede olmalı.
        _proje_rolu_gerekli(uid, user.project_id, kimlik, hedef.rol)
    veri = codec.loads(request.cookies.get(cookie_name(), ""))
    if veri is not None:
        revoke_session(session, veri)
    yanit = JSONResponse(
        me_of(session, hedef.id, hedef.kullanici_adi, hedef.rol).model_dump(mode="json")
    )
    _oturum_ac(session, codec, hedef, uid, kimlik, sonuc.products or o.urunler, yanit,
               eylem="auth.role_switch", ozet={"onceki": user.kullanici_adi},
               org_id=o.org_id,
               project_id=user.project_id if aiprobe.proje_kipi() else o.project_id,
               ctx_seed=o.ctx_seed)  # fmt: skip
    return yanit


def _proje_rolu_gerekli(uid: str, pid: str, kimlik: aiprobe.OturumKimligi, rol: str) -> None:
    """Hedef rol hesabının rolü projede (taze) yoksa 403 `proje_rolu_yok`."""
    try:
        ham = aiprobe.proje_rolleri(uid, pid, taze=True)
    except aiprobe.HomeUlasilamaz as exc:
        raise KodluHata(
            503, "kimlik_servisi_yok", "AI Probe kimlik servisine ulaşılamıyor"
        ) from exc
    if ham is not None and rol not in aiprobe.tp_rolleri(ham, kimlik.acr):
        raise proje_rolu_yok()


def _secimi_kaydet(session: Session, uid: str, pid: Any) -> None:
    """Proje kipinde giriş projesi kişinin tüm bağlı hesaplarına seçim olarak yazılır (§6.1)."""
    if not aiprobe.proje_kipi() or not isinstance(pid, str) or not pid:
        return
    ids = [h.id for h in aiprobe.bagli_hesaplar(session, uid)]
    if ids:
        session.execute(update(AppUser).where(AppUser.id.in_(ids)).values(secili_proje=pid))
