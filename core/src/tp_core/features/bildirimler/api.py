"""Üst çubuk bildirim zili (UX Ö16) — Home bildirim merkezi vekili (CONTRACT v1.7, K15).

| Yöntem | Yol | İzin |
|---|---|---|
| GET | `/notifications` | `dashboard.read` (tüm roller) — kişinin TP'ye ait (ya da `also` ile TP'ye de gösterilen) bildirimleri |
| POST | `/notifications/{item_id}/read` | `dashboard.read` — bildirimi okundu say |

Home'un ürün ucu (`GET /v1/inbox?uid=`, `POST /v1/inbox/{id}/read {uid}`) ürün SA kimliği ister:
tarayıcı Home'a doğrudan gidemez, core TP'nin servis kimliğiyle (`aiprobe.home()`) çağırır. `uid`
oturumun AI Probe kimliğidir (`external_uid`); istemciden alınmaz.

Kullanıcı token'ı (Home şeridi isteği): her istekte `X-Aiprobe-User-Token` başlığıyla kişinin
kısa ömürlü ctx token'ı gider (oturumdaki `ctx_seed` → `POST /v1/ctx-token`,
`urun_ayari.kullanici_tokeni`; (oturum, proje) başına önbellekli). Home bu token'daki uid'i
`uid` ile ve ürünle doğrular. Token alınamazsa (tohum yok, Home reddetti/ulaşılamaz) Home'a
istek GÖNDERİLMEZ: `GET` boş ve `kullanilabilir: false` döner (zil sayısı gizlenir), okundu
işaretleme `409 bildirim_yok`. Token hiçbir log satırına yazılmaz.

`GET` yanıtı: `{kullanilabilir, okunmamis, ogeler: [{id, template_key, params, deep_link, severity,
mandatory, created_at, read_at, resolved_at}]}` (`resolved_at`: sağlık bildirimi düzeldi; Home
şeridi duman Ö-6). Yerel kip, AI Probe kimliği olmayan oturum ya da Home'a
ulaşılamaması `kullanilabilir: false` ve boş liste döner (portal sayıyı gizler; hata vermez).
"""  # noqa: E501

from __future__ import annotations

import logging
import re
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request

from tp_core.api.errors import KodluHata
from tp_core.auth.deps import DbSession
from tp_core.auth.yetki import izin
from tp_core.workflow.service import Principal

log = logging.getLogger(__name__)

router = APIRouter(tags=["bildirimler"])
# Kişinin kendi bildirimleri: her rol (`dashboard.read` = tüm roller); veri Home'da uid ile süzülür.
Okur = Annotated[Principal, Depends(izin("dashboard.read"))]

LIMIT = 30
UID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
ITEM_ID_RE = re.compile(r"^[0-9a-f]{24}$")
SEVERITIES = frozenset({"info", "warning", "critical"})
_ALANLAR = (
    "id", "template_key", "params", "deep_link", "severity", "mandatory", "created_at", "read_at",
    "resolved_at",
)  # fmt: skip


def _bos() -> dict[str, Any]:
    return {"kullanilabilir": False, "okunmamis": 0, "ogeler": []}


def _uid(request: Request) -> str | None:
    """Oturumun AI Probe kimliği; AI Probe kipi kapalıysa ya da Home tanımlı değilse None."""
    from tp_core.auth.sessions import aiprobe_acik
    from tp_core.config import get_settings

    if not aiprobe_acik() or not get_settings().aiprobe_home_run_url:
        return None
    uid = getattr(request.state, "oturum_external_uid", None)
    return uid if isinstance(uid, str) and UID_RE.match(uid) else None


KULLANICI_TOKENI_BASLIGI = "X-Aiprobe-User-Token"


def _kullanici_basligi(request: Request, session: Any, user: Principal) -> dict[str, str] | None:
    """Kişinin ctx token'ı başlığı; alınamazsa None (çağıran Home'a istek göndermez)."""
    from tp_core.features.ayarlar.api import _oturum, _oturum_baglami
    from tp_core.home_config import urun_ayari

    pid = user.project_id or ""
    if not pid:
        return None
    try:
        o = _oturum_baglami(_oturum(request, session))
        if o is None:
            return None
        return {KULLANICI_TOKENI_BASLIGI: urun_ayari.kullanici_tokeni(o, pid)}
    except Exception as exc:  # HomeAyarHatasi / ağ: token yok → istek yok
        log.info("bildirim için kullanıcı token'ı alınamadı (%s)", type(exc).__name__)
        return None


def _oge(ham: Any) -> dict[str, Any] | None:
    if not isinstance(ham, dict) or not isinstance(ham.get("id"), str):
        return None
    o = {k: ham.get(k) for k in _ALANLAR}
    if not isinstance(o["params"], dict):
        o["params"] = {}
    if o["severity"] not in SEVERITIES:
        o["severity"] = "info"
    o["mandatory"] = bool(o["mandatory"])
    return o


@router.get("/notifications")
def bildirimler(request: Request, session: DbSession, user: Okur) -> dict[str, Any]:
    uid = _uid(request)
    if uid is None:
        return _bos()
    baslik = _kullanici_basligi(request, session, user)
    if baslik is None:
        return _bos()
    from tp_core.auth import aiprobe

    try:
        r = aiprobe.home()._get("/v1/inbox", {"uid": uid, "limit": LIMIT}, baslik)
        if r.status_code != 200:
            log.warning("Home bildirimleri reddetti: %s", r.status_code)
            return _bos()
        v = r.json()
        ogeler = [o for o in map(_oge, v.get("items") or []) if o is not None]
        okunmamis = v.get("unread")
        return {
            "kullanilabilir": True,
            "okunmamis": okunmamis if isinstance(okunmamis, int) and okunmamis >= 0 else 0,
            "ogeler": ogeler,
        }
    except Exception as exc:  # Home ulaşılamaz / yanıt bozuk → zil sayısız (portal kırılmaz)
        log.info("Home bildirimleri alınamadı (%s)", type(exc).__name__)
        return _bos()


@router.post("/notifications/{item_id}/read")
def okundu(item_id: str, request: Request, session: DbSession, user: Okur) -> dict[str, Any]:
    if not ITEM_ID_RE.match(item_id):
        raise KodluHata(400, "gecersiz_kimlik", "Geçersiz bildirim kimliği")
    uid = _uid(request)
    if uid is None:
        raise KodluHata(409, "bildirim_yok", "Bildirim merkezi bu oturumda kullanılamıyor")
    baslik = _kullanici_basligi(request, session, user)
    if baslik is None:
        raise KodluHata(409, "bildirim_yok", "Bildirim merkezi bu oturumda kullanılamıyor")
    from tp_core.auth import aiprobe

    try:
        r = aiprobe.home()._post(f"/v1/inbox/{item_id}/read", {"uid": uid}, baslik)
    except aiprobe.HomeUlasilamaz:
        raise KodluHata(503, "home_ulasilamaz", "Bildirim merkezine ulaşılamadı") from None
    if r.status_code == 404:
        raise KodluHata(404, "bildirim_bulunamadi", "Bildirim bulunamadı")
    if r.status_code != 200:
        log.warning("Home okundu işaretini reddetti: %s", r.status_code)
        raise KodluHata(502, "home_reddetti", "Bildirim merkezi isteği reddetti")
    return {"ok": True}
