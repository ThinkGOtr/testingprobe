"""Üst çubuk bildirim zili (UX Ö16): `GET /notifications`, `POST /notifications/{id}/read`.

Sahte aiprobe-home (`test_aiprobe_sso`) `/v1/inbox` uçlarıyla genişletilir: uid oturumdan gelir
(istemciden alınmaz), TP SA token'ı taşınır; Home ulaşılamazsa zil boş döner (hata değil).
"""

# ruff: noqa: F811  (fikstürler test_aiprobe_sso'dan içe aktarılır)
from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from tests.unit.platform.test_aiprobe_sso import (  # noqa: F401  (fikstürler)
    TP_SA_TOKEN,
    UID,
    SahteHome,
    _giris,
    client,
    home,
)
from tp_core.auth import aiprobe

IID = "0123456789abcdef01234567"
ALANLAR = (
    "id", "template_key", "params", "deep_link", "severity", "mandatory", "created_at", "read_at",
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
        **ek,
    }


@pytest.fixture
def inbox(home: SahteHome) -> dict[str, Any]:
    durum: dict[str, Any] = {"ogeler": [_oge()], "okunan": [], "istekler": [], "kapali": False}
    eski = home.handler

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path.startswith("/v1/inbox"):
            if durum["kapali"]:
                raise httpx.ConnectError("home kapalı", request=req)
            durum["istekler"].append((req.method, req.url.path, dict(req.url.params)))
            if req.headers.get("authorization") != f"Bearer {TP_SA_TOKEN}":
                return httpx.Response(401, json={"error": "invalid_caller"})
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
    assert _giris(client, home, ["tester"]).status_code == 302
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
    _giris(client, home, ["tester"])
    v = client.get("/notifications").json()
    assert len(v["ogeler"]) == 1
    assert v["ogeler"][0]["severity"] == "info" and v["ogeler"][0]["params"] == {}


def test_home_ulasilamazsa_bos_ve_kullanilamaz(
    client: TestClient, home: SahteHome, inbox: dict[str, Any]
) -> None:
    _giris(client, home, ["tester"])
    inbox["kapali"] = True
    r = client.get("/notifications")
    assert r.status_code == 200
    assert r.json() == {"kullanilabilir": False, "okunmamis": 0, "ogeler": []}


def test_okundu_home_a_uid_ile_iletilir(
    client: TestClient, home: SahteHome, inbox: dict[str, Any]
) -> None:
    _giris(client, home, ["tester"])
    r = client.post(f"/notifications/{IID}/read")
    assert r.status_code == 200, r.text
    assert inbox["okunan"] == [(f"/v1/inbox/{IID}/read", {"uid": UID})]
    assert client.post(f"/notifications/{'f' * 24}/read").status_code == 404
    assert client.post("/notifications/gecersiz/read").status_code == 400


def test_okundu_home_ulasilamazsa_503(
    client: TestClient, home: SahteHome, inbox: dict[str, Any]
) -> None:
    _giris(client, home, ["tester"])
    inbox["kapali"] = True
    assert client.post(f"/notifications/{IID}/read").status_code == 503
