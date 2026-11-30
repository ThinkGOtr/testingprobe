"""AP'nin asistanı çağırması uçtan uca (akış): `ap_test` rolü, AP bütçe kovası, gizli sahip,
etkileşim kaydının gönderilmemesi, maskeli durum çıktısı (v4.1 §5.4a, S12)."""

from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from tests.unit.features.assistant import test_asistan_api as _api
from tests.unit.features.assistant import test_flow as _f
from tests.unit.features.assistant.test_asistan_api import kalp_atisi
from tp_core.features.ap_entegrasyon import asistan_isi
from tp_core.features.assistant import budget, flow
from tp_core.integrations.agent_probe import ap_kurulum as k
from tp_core.models import new_session
from tp_core.vendor.ap_contracts.tp_assistant import AssistantJobRequest

veri = _f.veri  # fikstür (TPD-3)
client = _api.client


@pytest.fixture
def ap_golge() -> Any:
    k.kaynak_ayarla(
        k.SabitApKurulumKaynagi(
            {
                "test-a": k.ApKurulum(
                    pid="test-a",
                    state="shadow",
                    onay=True,
                    ap_url="https://ap.test",
                    org_id="0123456789ab",
                    tp_assistant_bagli=True,
                )
            }
        )
    )
    yield
    k.kaynak_ayarla(None)


def _istek(**kw: Any) -> AssistantJobRequest:
    g = {
        "run_id": "APR-01JF8Q0000000000000000ABCD",
        "case_id": "c1",
        "purpose": "replay",
        "initiated_by": "uid-9",
        "messages": [{"role": "user", "text": "TPD-3 için PO ne istemiş? ali@ornek.com"}],
        "kip": "soru",
        "locale": "tr",
    }
    g.update(kw)
    return AssistantJobRequest.model_validate(g)


def test_ap_cagrisi_ap_test_rolu_ap_kovasi_ve_maskeli_durum(
    client: TestClient, engine: Engine, veri, ap_golge
) -> None:
    kalp_atisi(engine, mod="live", model_hazir=True)
    with new_session() as s:
        job_id, tekrar = asistan_isi.olustur(s, _istek())
        s.commit()
    assert not tekrar
    with engine.connect() as c:
        mid = c.execute(
            text("SELECT mesaj_id FROM ap_asistan_isi WHERE id = :i"), {"i": job_id}
        ).scalar_one()
    gecit = _f.Gecit(
        engine,
        [
            _f.tool_response(("probe_get", {"tur": "requirement", "id_or_key": "TPD-3"})),
            _f.bitir(
                cevap_bloklari=[
                    {
                        "tur": "paragraf",
                        "metin": "PO onayı bekleniyor; iletişim ali@ornek.com",
                        "maddeler": [],
                    }
                ]
            ),
        ],
    )
    assert _f.cevapla(engine, str(mid), gecit) == "done"
    assert isinstance(gecit.butce, budget.ApBudget)
    istek0 = gecit.saglayici.requests[0]
    assert {t.name for t in istek0.tools} - {_f.FINAL_TOOL} == {
        "product_search",
        "product_read",
        "probe_get",
        "jira_issue",
    }
    assert "Kullanıcının rolü: Agent Probe testi" in json.dumps(istek0.messages, ensure_ascii=False)
    with engine.connect() as c:
        ekler = [
            e
            for (e,) in c.execute(
                text("SELECT ek FROM ai_call WHERE ai_call.project_id = 'test-a'")
            )
        ]
        outbox = c.execute(
            text("SELECT count(*) FROM guard_outbox WHERE guard_outbox.project_id = 'test-a'")
        ).scalar()
    assert ekler and all(e.get("tetik") == "ap" for e in ekler)
    assert outbox == 0  # synthetic: etkileşim kaydı gönderilmez
    with new_session() as s:
        d = asistan_isi.durum(s, job_id)
    assert d is not None and d.durum == "done" and d.rol == "ap_test"
    assert "ali@ornek.com" not in d.output_masked and "<<PII_EMAIL_" in d.output_masked
    assert [t.arac for t in d.tool_trace_summary or []] == ["probe_get"]
    assert d.kaynak == "canli" and d.derin is False and d.deployment_version is not None


def test_ap_harcamasi_kullanici_ve_asistan_gunluk_payina_sayilmaz(engine: Engine) -> None:
    with engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO ai_call (project_id, amac, saglayici, model, mod, maliyet, ek) VALUES "
                "('test-a', 'assistant', 'f', 'm', 'live', 2.0, "
                '\'{"tetik": "ap", "kullanici_id": "5a3c1e2f-0a7b-4d0e-9a1c-a00000000001"}\')'
            )
        )
    with engine.connect() as c:
        assert budget.asistan_gunluk_usd(c) == 0
        assert budget.ap_proje_gunluk_usd(c) == 2


def test_kullanici_mesaji_golgede_etkilesim_outboxa_yazilir(
    client: TestClient, make_user, engine: Engine, ap_golge
) -> None:
    u = make_user("analyst")
    _api.giris(client, u)
    kalp_atisi(engine, mod="off", model_hazir=False)
    _, mid = _f.soru_gonder(client, engine, "Bugün ne yapmalıyım?", model_hazir=False)
    assert _f.cevapla(engine, mid) == "done"
    with engine.connect() as c:
        r = c.execute(
            text(
                "SELECT tur, kaynak_tablo, kaynak_id FROM guard_outbox "
                "WHERE guard_outbox.project_id = 'test-a'"
            )
        ).all()
    assert [(t, kt, str(ki)) for t, kt, ki in r] == [("interaction", "asistan_mesaj", mid)]


def test_gizli_sohbet_kullanici_listesinde_yok(client: TestClient, make_user, engine) -> None:
    u = make_user("analyst")
    _api.giris(client, u)
    with engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO asistan_sohbet (project_id, kullanici_id, gizli, baslik) "
                "VALUES ('test-a', :u, true, 'gizli')"
            ),
            {"u": u.id},
        )
    assert all(s["baslik"] != "gizli" for s in client.get("/assistant/conversations").json())


def test_ap_mesajinda_rol_ap_test(engine: Engine, ap_golge) -> None:
    kalp_atisi(engine, mod="live", model_hazir=True)
    with new_session() as s:
        job_id, _ = asistan_isi.olustur(s, _istek(case_id="r"))
        s.commit()
        mid = s.execute(
            text("SELECT mesaj_id FROM ap_asistan_isi WHERE id = :i"), {"i": job_id}
        ).scalar_one()
    with engine.connect() as c:
        m = flow._mesaj_oku(c, mid)
    assert m.rol == "ap_test" and m.tetik == "ap"
