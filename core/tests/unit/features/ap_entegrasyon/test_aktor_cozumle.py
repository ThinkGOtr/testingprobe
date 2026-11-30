"""Kişi başvurusu uçları (CONTRACT v1.10 (7), veri-KVKK Y-Ö5, AP-2): Home `person-actors` /
`person-delete` (yalnız Home SA), AP `privacy/actor` (yalnız AP SA + proje), ortak takma ad
fonksiyonu, anahtar geçişinde eski takma ad, TP örneğinin kendi audience'ı."""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from tp_core.config import get_settings
from tp_core.features.assistant import etkilesim

from .test_asistan_isi_api import OID, PID
from .test_asistan_isi_api import client as client

AKTOR = "/internal/privacy/person-actors"
SIL = "/internal/privacy/person-delete"
AP_AKTOR = "/ap/v1/privacy/actor"


def _bagla(engine: Engine, uid: str) -> uuid.UUID:
    hesap = uuid.uuid4()
    with engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO app_user (id, kullanici_adi, rol, parola_hash, ad_soyad) "
                "VALUES (:i, :k, 'analyst', 'x', 'Ayşe Yılmaz')"
            ),
            {"i": hesap, "k": f"ayse-{hesap.hex[:6]}@ornek.com"},
        )
        c.execute(
            text("INSERT INTO kimlik_bagi (external_uid, app_user_id) VALUES (:u, :i)"),
            {"u": uid, "i": hesap},
        )
    return hesap


def _b(token: str = "home") -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _g(uid: str = "uid-ayse") -> dict[str, str]:
    return {"uid": uid, "request_id": "PR-1"}


def test_home_uclari_yalniz_home_sa(client: TestClient) -> None:
    for yol in (AKTOR, SIL):
        assert client.post(yol, json=_g(), headers=_b("ap")).status_code == 403
        assert client.post(yol, json=_g(), headers=_b("yok")).status_code == 401
        assert client.post(yol, json={"uid": "x"}, headers=_b()).status_code == 400


def test_person_actors_etkilesim_aktoruyle_ayni(client: TestClient, engine: Engine) -> None:
    hesap = _bagla(engine, "uid-ayse")
    r = client.post(AKTOR, json=_g(), headers=_b())
    assert r.status_code == 200, r.text
    assert r.json() == {"actors": [etkilesim._aktor(hesap)]}
    assert client.post(AKTOR, json=_g("uid-yok"), headers=_b()).json() == {"actors": []}


def test_ap_ucu_yalniz_ap_sa_ve_proje_bagli(client: TestClient, engine: Engine) -> None:
    hesap = _bagla(engine, "uid-ayse")
    h = {**_b("ap"), "X-Aiprobe-Project": PID, "X-Aiprobe-Org": OID}
    r = client.post(AP_AKTOR, json={"uid": "uid-ayse"}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["actor"] == etkilesim._aktor(hesap)
    # Home ucu ile aynı fonksiyon
    assert r.json()["actors"] == client.post(AKTOR, json=_g(), headers=_b()).json()["actors"]
    assert client.post(AP_AKTOR, json={"uid": "u"}, headers={**h, **_b("home")}).status_code == 403
    assert (
        client.post(
            AP_AKTOR, json={"uid": "u"}, headers={**h, "X-Aiprobe-Org": "ffffffffffff"}
        ).status_code
        == 403
    )
    assert (
        client.post(
            AP_AKTOR, json={"uid": "u"}, headers={**h, "X-Aiprobe-Project": "bbbbbbbbbbbb"}
        ).status_code
        == 403
    )
    assert client.post(AP_AKTOR, json={"uid": "u"}, headers=_b("ap")).status_code == 400


def test_anahtar_gecisinde_eski_takma_ad_da_doner(
    client: TestClient, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    hesap = _bagla(engine, "uid-mehmet")
    eski = etkilesim._aktor(hesap)
    monkeypatch.setenv("TP_AP_ACTOR_KEY", "ayri-ve-sabit-aktor-anahtari")
    get_settings.cache_clear()
    yeni = etkilesim._aktor(hesap)
    assert yeni != eski
    assert client.post(AKTOR, json=_g("uid-mehmet"), headers=_b()).json()["actors"] == [
        yeni,
        eski,
    ]
    get_settings.cache_clear()


def test_person_delete_sohbet_siler_hesabi_anonimlestirir_idempotent(
    client: TestClient, engine: Engine
) -> None:
    hesap = _bagla(engine, "uid-ayse")
    with engine.begin() as c:
        c.execute(
            text("INSERT INTO asistan_sohbet (project_id, kullanici_id) VALUES (:p, :u)"),
            {"p": PID, "u": hesap},
        )
    r = client.post(SIL, json=_g(), headers=_b())
    assert r.status_code == 200, r.text
    g = r.json()
    assert g["status"] == "done" and g["deleted"]["asistan_sohbet"] == 1
    assert "audit_event" in g["kept"]
    with engine.connect() as c:
        u = c.execute(
            text("SELECT kullanici_adi, ad_soyad, auth_epoch FROM app_user WHERE id = :i"),
            {"i": hesap},
        ).one()
        assert u.ad_soyad is None and "@" not in u.kullanici_adi and u.auth_epoch == 1
        assert c.execute(text("SELECT count(*) FROM kimlik_bagi")).scalar_one() == 0
        ozet = c.execute(
            text("SELECT ozet FROM audit_event WHERE eylem = 'privacy.person_deleted'")
        ).scalar_one()
        assert "uid-ayse" not in str(ozet)
    r2 = client.post(SIL, json=_g(), headers=_b())
    assert r2.json()["status"] == "done"
    assert client.post(AKTOR, json=_g(), headers=_b()).json() == {"actors": []}


def test_kendi_audienceini_dogrular(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """CONTRACT v1.10 (2): org TP örneği yalnız kendi audience'ına kesilen token'ı kabul eder."""
    monkeypatch.setenv("AIPROBE_TP_AUDIENCE", "https://tp-b.example")
    get_settings.cache_clear()
    try:
        assert client.post(AKTOR, json=_g(), headers=_b()).status_code == 401
    finally:
        monkeypatch.delenv("AIPROBE_TP_AUDIENCE")
        get_settings.cache_clear()
