"""Üst çubuk bildirim zili (UX Ö16): `GET /notifications`, `POST /notifications/{id}/read`.

Sahte aiprobe-home (`test_aiprobe_sso`) `/v1/inbox` uçlarıyla genişletilir: uid oturumdan gelir
(istemciden alınmaz), TP SA token'ı ve kişinin ctx token'ı (`X-Aiprobe-User-Token`) taşınır;
Home ulaşılamazsa ya da kullanıcı token'ı alınamazsa zil boş döner (hata değil).
"""

# ruff: noqa: F811  (fikstürler test_aiprobe_sso'dan içe aktarılır)
from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from tests.unit.platform.test_aiprobe_sso import (  # noqa: F401  (fikstürler)
    TOHUM,
    TP_SA_TOKEN,
    UID,
    SahteHome,
    _giris,
    client,
    home,
)
from tp_core.auth import aiprobe
from tp_core.home_config import urun_ayari

IID = "0123456789abcdef01234567"
ALANLAR = (
    "id", "template_key", "params", "deep_link", "severity", "mandatory", "created_at", "read_at",
    "resolved_at",
)  # fmt: skip


def _oge(**ek: Any) -> dict[str, Any]:
    return {
        "id": IID,
        "product": "tp",
        "template_key": "tp.ap_guard.misconfigured",
        "params": {"durum": 401},
        "deep_link": "/ayarlar",
        "severity": "critical",
        "mandatory": True,
        "created_at": 1_764_500_000,
        "read_at": None,
        "resolved_at": None,
        **ek,
    }


KUL_TOKEN = "kullanici-ctx-tokeni"


def _gir(client: TestClient, home: SahteHome, roles: list[str] | None = None, **ek: Any) -> Any:
    """Giriş (redeem `ctx_seed` ile: kullanıcı token'ı alınabilir)."""
    return _giris(client, home, roles or ["tester"], ctx_seed=TOHUM, **ek)


@pytest.fixture
def inbox(home: SahteHome, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    durum: dict[str, Any] = {
        "ogeler": [_oge()],
        "okunan": [],
        "istekler": [],
        "kapali": False,
        "tokenlar": [],
        "token_hatasi": False,
    }
    eski = home.handler

    def kullanici_tokeni(o: urun_ayari.OturumBaglami, pid: str) -> str:
        durum["tokenlar"].append((o.uid, o.ctx_seed == TOHUM, pid))
        if durum["token_hatasi"]:
            raise urun_ayari.HomeAyarHatasi(401, "invalid_ctx_token", "x")
        return KUL_TOKEN

    monkeypatch.setattr(urun_ayari, "kullanici_tokeni", kullanici_tokeni)

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path.startswith("/v1/inbox"):
            if durum["kapali"]:
                raise httpx.ConnectError("home kapalı", request=req)
            durum["istekler"].append((req.method, req.url.path, dict(req.url.params)))
            if req.headers.get("authorization") != f"Bearer {TP_SA_TOKEN}":
                return httpx.Response(401, json={"error": "invalid_caller"})
            if req.headers.get("x-aiprobe-user-token") != KUL_TOKEN:
                return httpx.Response(401, json={"error": "invalid_user_token"})
            if req.method == "GET":
                return httpx.Response(200, json={"items": durum["ogeler"], "unread": 1})
            govde = json.loads(req.content or b"{}")
            durum["okunan"].append((req.url.path, govde))
            if IID not in req.url.path:
                return httpx.Response(404, json={"error": "not_found"})
            return httpx.Response(200, json={"ok": True})
        return eski(req)

    aiprobe.configure(transport=httpx.MockTransport(handler))
    return durum


def test_oturumsuz_401(client: TestClient) -> None:
    assert client.get("/notifications").status_code == 401


def test_bildirimler_oturum_uid_ile_home_dan(
    client: TestClient, home: SahteHome, inbox: dict[str, Any]
) -> None:
    assert _gir(client, home).status_code == 302
    r = client.get("/notifications", params={"uid": "baskasi"})
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["kullanilabilir"] is True and v["okunmamis"] == 1
    assert v["ogeler"] == [{k: _oge()[k] for k in ALANLAR}]
    # uid istemciden değil oturumdan (AI Probe kimliği).
    assert inbox["istekler"][-1] == ("GET", "/v1/inbox", {"uid": UID, "limit": "30"})


def test_bozuk_oge_ayiklanir_bilinmeyen_onem_info(
    client: TestClient, home: SahteHome, inbox: dict[str, Any]
) -> None:
    inbox["ogeler"] = [_oge(severity="felaket", params="x"), "bozuk", {"id": 5}]
    _gir(client, home)
    v = client.get("/notifications").json()
    assert len(v["ogeler"]) == 1
    assert v["ogeler"][0]["severity"] == "info" and v["ogeler"][0]["params"] == {}


def test_home_ulasilamazsa_bos_ve_kullanilamaz(
    client: TestClient, home: SahteHome, inbox: dict[str, Any]
) -> None:
    _gir(client, home)
    inbox["kapali"] = True
    r = client.get("/notifications")
    assert r.status_code == 200
    assert r.json() == {"kullanilabilir": False, "okunmamis": 0, "ogeler": []}


def test_okundu_home_a_uid_ile_iletilir(
    client: TestClient, home: SahteHome, inbox: dict[str, Any]
) -> None:
    _gir(client, home)
    r = client.post(f"/notifications/{IID}/read")
    assert r.status_code == 200, r.text
    assert inbox["okunan"] == [(f"/v1/inbox/{IID}/read", {"uid": UID})]
    assert client.post(f"/notifications/{'f' * 24}/read").status_code == 404
    assert client.post("/notifications/gecersiz/read").status_code == 400


def test_okundu_home_ulasilamazsa_503(
    client: TestClient, home: SahteHome, inbox: dict[str, Any]
) -> None:
    _gir(client, home)
    inbox["kapali"] = True
    assert client.post(f"/notifications/{IID}/read").status_code == 503


# ------------------------------------------------------------------ kullanıcı token'ı (Home şeridi)


def test_kullanici_tokeni_her_istekte_oturumdan(
    client: TestClient, home: SahteHome, inbox: dict[str, Any]
) -> None:
    _gir(client, home)
    assert client.get("/notifications").json()["kullanilabilir"] is True
    assert client.post(f"/notifications/{IID}/read").status_code == 200
    # Token oturumun uid'i + ctx_seed'iyle, projeye bağlı istenir (her Home isteğinden önce).
    assert len(inbox["tokenlar"]) == 2
    assert all(t[0] == UID and t[1] and t[2] for t in inbox["tokenlar"])


def test_tohumsuz_oturumda_istek_gitmez_zil_gizlenir(
    client: TestClient, home: SahteHome, inbox: dict[str, Any]
) -> None:
    _giris(client, home, ["tester"])  # redeem ctx_seed yok
    r = client.get("/notifications")
    assert r.status_code == 200
    assert r.json() == {"kullanilabilir": False, "okunmamis": 0, "ogeler": []}
    assert client.post(f"/notifications/{IID}/read").status_code == 409
    assert inbox["istekler"] == [] and inbox["tokenlar"] == []


def test_token_alinamazsa_istek_gitmez(
    client: TestClient, home: SahteHome, inbox: dict[str, Any]
) -> None:
    _gir(client, home)
    inbox["token_hatasi"] = True
    assert client.get("/notifications").json() == {
        "kullanilabilir": False,
        "okunmamis": 0,
        "ogeler": [],
    }
    assert client.post(f"/notifications/{IID}/read").status_code == 409
    assert inbox["istekler"] == [] and len(inbox["tokenlar"]) == 2
