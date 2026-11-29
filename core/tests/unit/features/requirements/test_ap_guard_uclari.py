"""Gereksinim Guard uçları: İnceleme iste (AP feedback) ve Yeniden kontrol (Şerit T-A2)."""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from tp_core.integrations.agent_probe import ap_kurulum as k
from tp_core.integrations.agent_probe.guard import depo
from tp_core.integrations.agent_probe.guard import istemci as ist
from tp_core.ports import GuardDecision

from .conftest import login

CHECK = "APG-01JF8Q0000000000000000ABCD"
HASH = "c" * 64


@pytest.fixture
def ap_sahte() -> Iterator[list[dict[str, Any]]]:
    istekler: list[dict[str, Any]] = []

    def h(req: httpx.Request) -> httpx.Response:
        istekler.append(
            {
                "yol": req.url.path,
                "govde": json.loads(req.content),
                "pid": req.headers.get("x-aiprobe-project"),
            }
        )
        return httpx.Response(200, json={"feedback_id": "APF-01JF8Q0000000000000000ABCD"})

    ist.istemci_ayarla(
        ist.HttpAgentProbe(
            token=lambda a: "t", transport=httpx.MockTransport(h), devre_acildi=lambda p: None
        )
    )
    yield istekler
    ist.istemci_ayarla(None)
    k.kaynak_ayarla(None)


def _gereksinim(engine: Engine, pid: str, durum: str = "failed") -> uuid.UUID:
    rid = uuid.uuid4()
    with engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO requirement (id, project_id, kaynak, jira_key, baslik, aciklama, "
                "kaynak_hash, durum) VALUES (:i, :p, 'jira', 'TPD-77', 'B', 'A', :h, :d)"
            ),
            {"i": rid, "p": pid, "h": HASH, "d": durum},
        )
    return rid


def test_inceleme_iste_ap_ye_geri_bildirim_gonderir(
    api: TestClient, make_user: Any, engine: Engine, proje: Any, ap_sahte: list
) -> None:
    pid = proje.pid
    rid = _gereksinim(engine, pid)
    k.kaynak_ayarla(
        k.SabitApKurulumKaynagi(
            {
                pid: k.ApKurulum(
                    pid=pid,
                    state="enforce",
                    onay=True,
                    ap_url="https://ap.test",
                    org_id="0123456789ab",
                )
            }
        )
    )
    login(api, make_user("analyst"))
    r = api.post(f"/requirements/{rid}/guard/inceleme-iste", json={"not": "alıntı metin"})
    assert r.status_code == 409  # AP olay kaydı yok
    with engine.begin() as c:
        depo.karar_yaz(
            c,
            pid,
            requirement_id=rid,
            kaynak_hash=HASH,
            system="tp.requirement_review",
            karar=GuardDecision(decision="block", kaynak="ap", mode="enforce", check_id=CHECK),
        )
    r = api.post(f"/requirements/{rid}/guard/inceleme-iste", json={"not": "alıntı metin"})
    assert r.status_code == 200, r.text
    assert r.json()["check_id"] == CHECK
    g = ap_sahte[0]
    assert g["yol"] == "/v1/guard/feedback" and g["pid"] == pid
    assert g["govde"]["kind"] == "review_request" and g["govde"]["content_hash"] == HASH
    assert g["govde"]["idempotency_key"].startswith("fb-")
    with engine.connect() as c:
        assert (
            c.execute(
                text("SELECT count(*) FROM audit_event WHERE eylem = 'guard.inceleme_istegi'")
            ).scalar_one()
            == 1
        )


def test_inceleme_iste_yetkisiz_rol(
    api: TestClient, make_user: Any, engine: Engine, proje: Any, ap_sahte: list
) -> None:
    rid = _gereksinim(engine, proje.pid)
    login(api, make_user("viewer"))
    assert api.post(f"/requirements/{rid}/guard/inceleme-iste", json={}).status_code == 403
    assert ap_sahte == []


def test_yeniden_kontrol_incelemeyi_baslatir(
    api: TestClient, make_user: Any, engine: Engine, proje: Any
) -> None:
    rid = _gereksinim(engine, proje.pid)
    login(api, make_user("analyst"))
    r = api.post(f"/requirements/{rid}/guard/yeniden-kontrol")
    assert r.status_code == 202, r.text
    assert api.post(f"/requirements/{rid}/guard/yeniden-kontrol").status_code == 409


def test_denetci_salt_okunur_guard_gorunumu(
    api: TestClient, make_user: Any, engine: Engine, proje: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Entegrasyon (koordinatör kararı): denetçi `requirement.read` almaz ama `guard.observe` ile
    gözlem bilgi satırının verisini görür; yanıtta gereksinim içeriği yoktur."""
    monkeypatch.setattr("tp_core.workflow.service.content_hash_of", lambda r: HASH)
    pid = proje.pid
    rid = _gereksinim(engine, pid)
    with engine.begin() as c:
        depo.karar_yaz(
            c,
            pid,
            requirement_id=rid,
            kaynak_hash=HASH,
            system="tp.requirement_review",
            karar=None,
            decision="warn",
            mode="shadow",
        )
    login(api, make_user("auditor"))
    assert api.get(f"/requirements/{rid}").status_code == 403
    r = api.get(f"/requirements/{rid}/guard")
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["jira_key"] == "TPD-77" and v["guard"]["durum"] == "gozlem"
    assert v["guard"]["gozlem_olay_sayisi"] == 1
    assert not {"baslik", "aciklama", "kabul_kriterleri"} & set(v)
    login(api, make_user("analyst"))
    assert api.get(f"/requirements/{rid}/guard").status_code == 403
