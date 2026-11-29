"""AP → TP asistan çağırma ucu (tp-ap-assistant-v1; §5.4a, S12): kimlik, proje, iş, durum."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from tp_core.auth import aiprobe
from tp_core.config import get_settings
from tp_core.features.ap_entegrasyon.asistan_isi import AP_KULLANICI
from tp_core.integrations.agent_probe import ap_kurulum as k
from tp_core.proje import proje_kaydet

from ...conftest import Db

PID = "abcdef012345"
OID = "0123456789ab"
HOME_SA = "home-run@aiprobe-platform.iam.gserviceaccount.com"
AP_SA = "ap-run@aiprobe-platform.iam.gserviceaccount.com"
AUD = "https://testing.aiprobe.antreklabs.com"
URL = "/ap/v1/agents/assistant/jobs"


def dogrulayici(token: str, audience: str) -> dict[str, Any]:
    if audience != AUD:
        raise ValueError("aud")
    tablo = {
        "ap": {"email": AP_SA, "email_verified": True},
        "home": {"email": HOME_SA, "email_verified": True},
        "baska": {"email": "kotu@x.iam.gserviceaccount.com", "email_verified": True},
    }
    if token not in tablo:
        raise ValueError("imza")
    return tablo[token]


def _gorunum(**kw: Any) -> k.ApKurulum:
    temel = dict(
        pid=PID,
        state="shadow",
        onay=True,
        ap_url="https://ap.test",
        org_id=OID,
        tp_assistant_bagli=True,
    )
    temel.update(kw)
    return k.ApKurulum(**temel)


@pytest.fixture
def client(db: Db, engine: Engine, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    from tp_core.api.main import create_app

    monkeypatch.setenv("TP_AUTH_MODE", "aiprobe")
    monkeypatch.setenv("AIPROBE_HOME_RUN_URL", "https://home.test")
    monkeypatch.setenv("AIPROBE_ID_ORIGIN", "https://id.test")
    monkeypatch.setenv("AIPROBE_ALLOWED_ORGS", "cci")
    monkeypatch.setenv("AIPROBE_HOME_SA", HOME_SA)
    monkeypatch.delenv("AIPROBE_TP_AUDIENCE", raising=False)
    get_settings.cache_clear()
    aiprobe.reset()
    aiprobe.configure(dogrulayici=dogrulayici)
    with engine.begin() as c:
        proje_kaydet(c, PID, kod="HEX", ad="Hex", kaynak="env")
        c.execute(
            text(
                "INSERT INTO asistan_durum (project_id, mod, model_hazir, maskeleme, "
                "musteri_verisi, kalp_atisi) VALUES (:p, 'live', true, false, false, now())"
            ),
            {"p": PID},
        )
    k.kaynak_ayarla(k.SabitApKurulumKaynagi({PID: _gorunum()}))
    with TestClient(create_app()) as c:
        yield c
    k.kaynak_ayarla(None)
    aiprobe.reset()
    get_settings.cache_clear()


def _basliklar(token: str = "ap", pid: str = PID, oid: str = OID) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}", "X-Aiprobe-Project": pid, "X-Aiprobe-Org": oid}


def _govde(**kw: Any) -> dict[str, Any]:
    g = {
        "run_id": "APR-01JF8Q0000000000000000ABCD",
        "case_id": "c1",
        "purpose": "try",
        "initiated_by": "uid-1",
        "messages": [{"role": "user", "text": "TPD-1 neden bekliyor?"}],
        "kip": "soru",
        "locale": "tr",
        "rol": "admin",
    }
    g.update(kw)
    return g


def test_is_olusur_idempotent_ve_gizli_sahiple(client: TestClient, engine: Engine) -> None:
    r = client.post(URL, json=_govde(), headers=_basliklar())
    assert r.status_code == 202, r.text
    jid = r.json()["job_id"]
    assert r.json()["durum"] == "queued"
    r2 = client.post(URL, json=_govde(), headers=_basliklar())
    assert r2.status_code == 200 and r2.json() == {
        "job_id": jid,
        "durum": "queued",
        "duplicate": True,
    }
    with engine.connect() as c:
        mesaj = c.execute(
            text(
                "SELECT m.tetik, m.durum, s.gizli, u.kullanici_adi, u.parola_hash "
                "FROM asistan_mesaj m JOIN asistan_sohbet s ON s.id = m.sohbet_id "
                "JOIN app_user u ON u.id = m.kullanici_id WHERE m.rol = 'assistant'"
            )
        ).one()
        is_yuk = c.execute(text("SELECT yuk FROM job WHERE tur = 'assistant.answer'")).scalar_one()
        audit = c.execute(
            text("SELECT aktor, ozet FROM audit_event WHERE eylem = 'asistan.ap_cagrisi'")
        ).one()
    assert (mesaj.tetik, mesaj.durum, mesaj.gizli, mesaj.kullanici_adi) == (
        "ap",
        "pending",
        True,
        AP_KULLANICI,
    )
    assert mesaj.parola_hash == "!"
    assert is_yuk["tetik"] == "ap"
    assert audit.aktor.startswith("ap:APR-") and audit.ozet["rol"] == "ap_test"
    assert audit.ozet["initiated_by"] == "uid-1"
    d = client.get(f"{URL}/{jid}", headers=_basliklar())
    assert d.status_code == 200 and d.json()["durum"] == "queued" and d.json()["rol"] == "ap_test"


def test_home_sa_da_kabul_baska_sa_ve_aud_red(client: TestClient) -> None:
    assert client.post(URL, json=_govde(case_id="h"), headers=_basliklar("home")).status_code == 202
    r = client.post(URL, json=_govde(case_id="x"), headers=_basliklar("baska"))
    assert r.status_code == 403 and r.json()["error"] == "yasak"
    assert client.post(URL, json=_govde(), headers=_basliklar("yok")).status_code == 401


def test_ap_sa_baska_servis_ucuna_giremez(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AIPROBE_TP_AUDIENCE", AUD)  # admin ucu aud'u açıkça ister (değişmedi)
    get_settings.cache_clear()
    r = client.get("/admin/kimlik-bagi/hesaplar", headers={"Authorization": "Bearer ap"})
    assert r.status_code == 403
    r = client.get("/admin/kimlik-bagi/hesaplar", headers={"Authorization": "Bearer home"})
    assert r.status_code == 200
    assert AP_KULLANICI not in {h["kullanici_adi"] for h in r.json()["hesaplar"]}


def test_proje_kontrolleri(client: TestClient, engine: Engine) -> None:
    r = client.post(URL, json=_govde(), headers=_basliklar(oid="ffffffffffff"))
    assert r.status_code == 403 and r.json()["error"] == "cross_org"
    k.kaynak_ayarla(k.SabitApKurulumKaynagi({PID: _gorunum(tp_assistant_bagli=False)}))
    r = client.post(URL, json=_govde(), headers=_basliklar())
    assert r.status_code == 403 and r.json()["error"] == "system_not_linked"
    k.kaynak_ayarla(k.SabitApKurulumKaynagi({PID: _gorunum(onay=False)}))
    assert client.post(URL, json=_govde(), headers=_basliklar()).json()["error"] == (
        "not_installed"
    )
    assert (
        client.post(URL, json=_govde(), headers=_basliklar(pid="bbbbbbbbbbbb")).json()["error"]
        == "not_installed"
    )
    with engine.connect() as c:
        assert (
            c.execute(
                text("SELECT count(*) FROM audit_event WHERE eylem = 'agent_probe.cross_org'")
            ).scalar()
            == 1
        )


def test_baska_projenin_isi_404(client: TestClient, engine: Engine) -> None:
    jid = client.post(URL, json=_govde(), headers=_basliklar()).json()["job_id"]
    diger = "bbbbbbbbbbbb"
    with engine.begin() as c:
        proje_kaydet(c, diger, kod="B", ad="B", kaynak="env")
    k.kaynak_ayarla(k.SabitApKurulumKaynagi({PID: _gorunum(), diger: _gorunum(pid=diger)}))
    r = client.get(f"{URL}/{jid}", headers=_basliklar(pid=diger))
    assert r.status_code == 404 and r.json()["error"] == "unknown_job"
    assert client.get(f"{URL}/{uuid.uuid4().hex}", headers=_basliklar()).status_code == 404


def test_asistan_kapali_503_ve_butce_429(client: TestClient, engine: Engine) -> None:
    with engine.begin() as c:
        c.execute(
            text("UPDATE asistan_durum SET model_hazir = false WHERE project_id = :p"), {"p": PID}
        )
    r = client.post(URL, json=_govde(), headers=_basliklar())
    assert r.status_code == 503 and r.json()["error"] == "asistan_kapali"
    with engine.begin() as c:
        c.execute(
            text("UPDATE asistan_durum SET model_hazir = true WHERE project_id = :p"), {"p": PID}
        )
        c.execute(
            text(
                "INSERT INTO ai_call (project_id, amac, saglayici, model, mod, maliyet, ek) VALUES "
                "(:p, 'assistant', 'fake', 'm', 'live', 5.5, '{\"tetik\": \"ap\"}')"
            ),
            {"p": PID},
        )
    r = client.post(URL, json=_govde(), headers=_basliklar())
    assert r.status_code == 429 and r.json()["error"] == "ap_budget_exhausted"
    assert int(r.headers["Retry-After"]) > 0


def test_ap_global_payi_429(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from tp_core.features.assistant import budget

    monkeypatch.setattr(budget, "ap_global_pay", lambda: 1)
    assert client.post(URL, json=_govde(case_id="a"), headers=_basliklar()).status_code == 202
    r = client.post(URL, json=_govde(case_id="b"), headers=_basliklar())
    assert r.status_code == 429 and r.json()["error"] == "rate_limited"


def test_gecersiz_istek_400(client: TestClient) -> None:
    g = _govde(messages=[{"role": "assistant", "text": "x"}])
    assert client.post(URL, json=g, headers=_basliklar()).json()["error"] == "bad_request"


def test_surum_ucu_kimliksiz(client: TestClient) -> None:
    r = client.get("/surum")
    assert r.status_code == 200 and r.json()["fingerprint"].startswith("sha256:")
    assert client.get(f"/surum?project={PID}").json()["label"]
