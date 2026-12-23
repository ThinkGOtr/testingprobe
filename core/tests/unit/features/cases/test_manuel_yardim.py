"""015 Ş3: elle case formu asistan yardımı (`POST/GET /requirements/{id}/case-draft-assist`) —
gerçek Postgres, gerçek iş kuyruğu, FakeProvider ya da REPLAY golden'ı. Yardım HİÇBİR şey
kaydetmez: case ve üretim özeti sayıları değişmez."""

from __future__ import annotations

import json
import uuid
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select, update

from tests.unit.gateway.demo_sources import load_golden
from tp_core.features.cases import manuel_yardim
from tp_core.gateway.testing import text_response
from tp_core.models import (
    AiCall,
    AuditEvent,
    CaseUretim,
    Requirement,
    TestCase,
    WorkflowInstance,
    session_scope,
)

from .helpers import case_icerik, login, rol_ol, run_jobs, uretim_cikti

SAHTE_SIR = "gh" + "p_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4"
TALIMAT = "Hatalı paroladan sonra doğru parolayla girişin başarılı olduğunu test et."


def _yol(rid: uuid.UUID, job_id: str | None = None) -> str:
    yol = f"/requirements/{rid}/case-draft-assist"
    return f"{yol}/{job_id}" if job_id else yol


def _taslak(**over: Any) -> dict[str, Any]:
    """TPD-4 setine yeni (tekrar olmayan) case: mevcut UC-MF öğesi, AC1."""
    return case_icerik(**{"title": "Hatalı paroladan sonra doğru parolayla giriş yapılır", **over})


def _cikti(case: dict[str, Any] | None, aciklama: str = "AC1'e bağlı yeni case yazdım.") -> dict:
    return {"case": case, "aciklama": aciklama}


def _sayilar() -> tuple[int, int]:
    with session_scope() as s:
        return (
            int(s.scalar(select(func.count()).select_from(TestCase)) or 0),
            int(s.scalar(select(func.count()).select_from(CaseUretim)) or 0),
        )


@pytest.fixture
def hazir(api: TestClient, engine: Engine, make_user, make_requirement, fake_gateway):
    """TPD-4: ilk üretim (2 case) → `cases_ready`; sonra yardım yanıtları sırayla."""

    def _kur(*yanitlar: Any):
        ilk = [
            case_icerik(),
            case_icerik(
                title="Hatalı parola",
                ref="AC2",
                covers=["EP-I1"],
                type="negative",
                technique=["EP"],
            ),
        ]
        provider = fake_gateway(
            [text_response(uretim_cikti(ilk)), *(text_response(y) for y in yanitlar)]
        )
        rid = make_requirement()
        testci = make_user("tester")
        login(api, testci)
        r = api.post(f"/requirements/{rid}/generate-cases")
        assert r.status_code == 202, r.text
        (is_,) = run_jobs(engine)
        assert is_.durum == "done", is_
        return rid, provider, testci

    return _kur


# ------------------------------------------------------------------ başarı


def test_taslak_doner_hicbir_sey_kaydetmez(api: TestClient, engine: Engine, hazir) -> None:
    rid, provider, testci = hazir(_cikti(_taslak()))
    once = _sayilar()
    r = api.post(_yol(rid), json={"talimat": TALIMAT})
    assert r.status_code == 202, r.text
    govde = r.json()
    assert set(govde) == {"job_id", "durum"} and govde["durum"] == "started"
    assert api.get(_yol(rid, govde["job_id"])).json() == {
        "durum": "running",
        "taslak": None,
        "aciklama": None,
        "uyarilar": [],
        "ai_call_id": None,
        "hata": None,
    }
    (is_,) = run_jobs(engine)
    assert is_.durum == "done", is_
    sonuc = api.get(_yol(rid, govde["job_id"])).json()
    assert sonuc["durum"] == "done" and sonuc["hata"] is None
    assert sonuc["uyarilar"] == []
    assert sonuc["aciklama"] == "AC1'e bağlı yeni case yazdım."
    # Model şeması `AI-generated` ister; elle case taşımaz: forma dönen taslaktan ayıklanır.
    assert _taslak()["tags"] == ["AI-generated"]
    assert sonuc["taslak"] == {**_taslak(), "tags": []}
    # Girdi: story + mevcut set + talimat güvenilmeyen bloklarda; system prompt case-manual.
    istek = provider.requests[-1]
    girdi = istek.messages[0]["content"]
    assert 'source="jira:TPD-4:talimat"' in girdi and TALIMAT in girdi
    assert 'source="jira:TPD-4:mevcut-set"' in girdi and "U1-2" in girdi
    assert 'source="jira:TPD-4:form"' not in girdi
    assert "Test Specialist" in istek.system and "<untrusted" in istek.system
    assert _sayilar() == once  # hiçbir case / özet yazılmadı
    with session_scope() as s:
        # Çekirdek kaydın `yardim_call_id` bağı: amaç, iş akışı → gereksinim, başlatan.
        call = s.get(AiCall, uuid.UUID(sonuc["ai_call_id"]))
        assert call is not None and call.amac == manuel_yardim.PURPOSE
        wf = s.get(WorkflowInstance, call.workflow_id)
        assert wf is not None and wf.nesne_id == rid and wf.baslatan == testci.kullanici_adi
        assert wf.durum == "done"
        assert s.get(Requirement, rid).durum == "cases_ready"
        eylemler = {
            e.eylem
            for e in s.scalars(
                select(AuditEvent).where(AuditEvent.eylem.like("case.manual_assist%"))
            )
        }
        assert eylemler == {"case.manual_assist_started", "case.manual_assist_done"}


def test_form_hali_girdiye_gider(api: TestClient, engine: Engine, hazir) -> None:
    form = _taslak(expected_result="Katalog açılır")
    rid, provider, _ = hazir(_cikti(_taslak(teardown=["Oturumu kapat"])))
    r = api.post(_yol(rid), json={"talimat": "Temizliğe oturumu kapat ekle", "mevcut_icerik": form})
    assert r.status_code == 202, r.text
    run_jobs(engine)
    girdi = provider.requests[-1].messages[0]["content"]
    assert 'source="jira:TPD-4:form"' in girdi and "Katalog açılır" in girdi
    taslak = api.get(_yol(rid, r.json()["job_id"])).json()["taslak"]
    assert taslak["teardown"] == ["Oturumu kapat"]


def test_kural_ihlali_modelden_duzeltme_istenir(
    api: TestClient, engine: Engine, hazir, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Gereksinimde olmayan AC atfı: geçit (output_check) aynı çağrıda düzeltme ister."""
    rid, provider, _ = hazir(_cikti(_taslak(acceptance_criteria_refs=["AC9"])), _cikti(_taslak()))
    monkeypatch.setenv("TP_KURAL_YENIDEN_ISTEME", "on")  # birim testlerinde varsayılan kapalı
    r = api.post(_yol(rid), json={"talimat": TALIMAT})
    (is_,) = run_jobs(engine)
    assert is_.durum == "done", is_
    sonuc = api.get(_yol(rid, r.json()["job_id"])).json()
    assert sonuc["uyarilar"] == [] and sonuc["taslak"]["acceptance_criteria_refs"] == ["AC1"]
    assert len(provider.requests) == 3  # üretim + yardım + düzeltme
    assert "AC9" in json.dumps(provider.requests[-1].messages, ensure_ascii=False)


def test_uyarilar_taslakla_birlikte_doner(
    api: TestClient, engine: Engine, hazir, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Setin özetinde olmayan kapsam öğesi düzeltme istenmez, uyarıdır; mevcut başlık uyarıdır."""
    yeni = _taslak(title="Hatalı parola", technique=["EP"], covers=["EP-V9"])
    rid, provider, _ = hazir(_cikti(yeni, "EP-V9 set özetinde yok; eklenmeli."))
    monkeypatch.setenv("TP_KURAL_YENIDEN_ISTEME", "on")
    r = api.post(_yol(rid), json={"talimat": TALIMAT})
    (is_,) = run_jobs(engine)
    assert is_.durum == "done", is_
    sonuc = api.get(_yol(rid, r.json()["job_id"])).json()
    assert sonuc["taslak"]["covers"] == ["EP-V9"]
    uyarilar = sonuc["uyarilar"]
    assert any(u.startswith("covers: tanımlı olmayan kapsam öğesi: EP-V9") for u in uyarilar)
    assert any(u.startswith("title: mevcut U1-2") for u in uyarilar)
    assert len(provider.requests) == 2  # düzeltme istenmedi


def test_null_taslak_kapsam_disi(api: TestClient, engine: Engine, hazir) -> None:
    rid, _, _ = hazir(_cikti(None, "Talimat story kapsamı dışında: hesap kilidi tanımlı değil."))
    r = api.post(_yol(rid), json={"talimat": "Hesap kilitlensin"})
    run_jobs(engine)
    sonuc = api.get(_yol(rid, r.json()["job_id"])).json()
    assert sonuc["durum"] == "done" and sonuc["taslak"] is None and sonuc["uyarilar"] == []
    assert sonuc["aciklama"].startswith("Talimat story kapsamı dışında")


def test_done_gereksinimde_de_calisir(api: TestClient, engine: Engine, hazir) -> None:
    """K6: gereksinim `done` iken de ek case açılabilir (yardım da)."""
    rid, _, _ = hazir(_cikti(_taslak()))
    with session_scope() as s:
        s.execute(update(Requirement).where(Requirement.id == rid).values(durum="done"))
    assert api.post(_yol(rid), json={"talimat": TALIMAT}).status_code == 202


# ------------------------------------------------------------------ hata yolları


def test_sema_ihlali_is_failed(api: TestClient, engine: Engine, hazir) -> None:
    bozuk = {"case": {"title": "eksik"}, "aciklama": "x"}
    rid, _, _ = hazir(*[bozuk] * 6)
    once = _sayilar()
    r = api.post(_yol(rid), json={"talimat": TALIMAT})
    assert [s.durum for s in run_jobs(engine)] == ["failed"]
    durum = api.get(_yol(rid, r.json()["job_id"])).json()
    assert durum["durum"] == "failed" and durum["taslak"] is None
    assert durum["hata"] == manuel_yardim.HATALAR["sema"]
    assert _sayilar() == once
    with session_scope() as s:
        assert s.scalars(
            select(AuditEvent).where(AuditEvent.eylem == "case.manual_assist_failed")
        ).one()


def test_baska_kullanici_ve_yanlis_yol_404(
    api: TestClient, engine: Engine, hazir, make_user
) -> None:
    rid, _, _ = hazir(_cikti(_taslak()))
    job_id = api.post(_yol(rid), json={"talimat": TALIMAT}).json()["job_id"]
    run_jobs(engine)
    assert api.get(_yol(rid, job_id)).status_code == 200
    assert api.get(_yol(uuid.uuid4(), job_id)).status_code == 404
    assert api.get(_yol(rid, str(uuid.uuid4()))).status_code == 404
    rol_ol(api, make_user("tester"))  # aynı rol, başka kullanıcı
    r = api.get(_yol(rid, job_id))
    assert r.status_code == 404 and "taslak" not in r.text


def test_yalniz_test_uzmani(api: TestClient, hazir, make_user) -> None:
    rid, _, _ = hazir()
    for rol in ("analyst", "po", "engineer", "admin"):
        rol_ol(api, make_user(rol))
        assert api.post(_yol(rid), json={"talimat": TALIMAT}).status_code == 403, rol
        assert api.get(_yol(rid, str(uuid.uuid4()))).status_code == 403, rol


def test_gereksinim_uygun_degilse_409(api: TestClient, hazir, make_requirement) -> None:
    rid, _, _ = hazir()
    taze = make_requirement(jira_key="TPD-3")  # PO onaylı ama case'leri hazır değil
    r = api.post(_yol(taze), json={"talimat": TALIMAT})
    assert r.status_code == 409 and "po_approved" in r.text
    with session_scope() as s:  # PO onayından sonra içerik değişti
        s.execute(update(Requirement).where(Requirement.id == rid).values(aciklama="değişti"))
    r = api.post(_yol(rid), json={"talimat": TALIMAT})
    assert r.status_code == 409 and "değişmiş" in r.text
    assert api.post(_yol(uuid.uuid4()), json={"talimat": TALIMAT}).status_code == 404


def test_talimat_dogrulama_422(api: TestClient, hazir) -> None:
    rid, _, _ = hazir()
    for govde in (
        {"talimat": ""},
        {"talimat": "   "},
        {"talimat": "x" * (manuel_yardim.MAX_TALIMAT + 1)},
        {"talimat": TALIMAT, "fazla": 1},
        {"mevcut_icerik": {}},
    ):
        assert api.post(_yol(rid), json=govde).status_code == 422, govde
    for govde in (
        {"talimat": f"şu token ile dene {SAHTE_SIR}"},
        {"talimat": TALIMAT, "mevcut_icerik": {"preconditions": [f"token {SAHTE_SIR}"]}},
    ):
        r = api.post(_yol(rid), json=govde)
        assert r.status_code == 422 and r.json()["kod"] == "sir_icerik", r.text
        assert SAHTE_SIR not in r.text
    assert api.post(_yol(rid), json={"talimat": "x" * manuel_yardim.MAX_TALIMAT}).status_code == 202


def test_hiz_siniri_429(api: TestClient, hazir, monkeypatch: pytest.MonkeyPatch) -> None:
    rid, _, _ = hazir()
    monkeypatch.setattr(manuel_yardim, "HIZ_SINIRI", 1)
    assert api.post(_yol(rid), json={"talimat": TALIMAT}).status_code == 202
    r = api.post(_yol(rid), json={"talimat": TALIMAT})
    assert r.status_code == 429 and r.json()["kod"] == "hiz_siniri"


# ------------------------------------------------------------------ REPLAY golden'ı


def test_golden_replay_ve_replay_miss(
    api: TestClient, engine: Engine, make_user, make_requirement, replay_gateway
) -> None:
    """TPD-1 ana case_generation golden'ı mevcut settir; talimat golden'ın beyanına uyarsa REPLAY,
    uymazsa dürüst REPLAY-MISS (iş failed, hiçbir şey yazılmaz)."""
    golden = load_golden("case_manual_assist", "kredi-limiti-kaldir/TPD-1")
    beyan = golden["input_match"]
    paragraf, talimat = beyan["contains"]
    rid = make_requirement(
        jira_key="TPD-1",
        baslik="Sepet ve sipariş",
        aciklama=paragraf,
        acs=beyan["acceptance_criteria"],
    )
    login(api, make_user("tester"))
    assert api.post(f"/requirements/{rid}/generate-cases").status_code == 202
    (uretim,) = run_jobs(engine)
    assert uretim.durum == "done" and uretim.deger["mode"] == "replay", uretim
    once = _sayilar()

    job_id = api.post(_yol(rid), json={"talimat": talimat}).json()["job_id"]
    (is_,) = run_jobs(engine)
    assert is_.durum == "done" and is_.deger["mode"] == "replay", is_
    sonuc = api.get(_yol(rid, job_id)).json()
    model_taslagi = golden["output"]["case"]
    assert "AI-generated" in model_taslagi["tags"]  # model şeması ister; forma ayıklanmış döner
    assert sonuc["taslak"] == {
        **model_taslagi,
        "tags": [t for t in model_taslagi["tags"] if t != "AI-generated"],
    }
    assert sonuc["uyarilar"] == []  # kayıt özetindeki EP-I2 / EP-V6, AC4; tekrar yok
    assert "AC4" in sonuc["aciklama"]

    job2 = api.post(_yol(rid), json={"talimat": "Kampanyalı üründe 18 adetle dene."}).json()
    (is2,) = run_jobs(engine)
    assert is2.durum == "failed"
    durum = api.get(_yol(rid, job2["job_id"])).json()
    assert durum["durum"] == "failed" and durum["hata"].startswith("REPLAY-MISS")
    assert _sayilar() == once


# ------------------------------------------------------------------ girdi (DB'siz)


def test_mesaj_kurucusu_bloklari() -> None:
    req = SimpleNamespace(
        id=uuid.uuid4(),
        jira_key=None,
        baslik="Bayi girişi",
        aciklama="Bayi giriş yapar.",
        kabul_kriterleri=["AC1: Giriş yapılır."],
        po_cevaplari=[],
    )
    with pytest.raises(ValueError):
        manuel_yardim.assist_messages(req, [], [], {}, talimat="  ")
    (m,) = manuel_yardim.assist_messages(
        req, [], [], {"coverage_items": [{"id": "UC-MF"}]}, talimat="t", mevcut_icerik={"a": 1}
    )
    kaynak = f"serbest:{req.id}"
    for ek in ("", ":mevcut-set", ":talimat", ":form"):
        assert f'source="{kaynak}{ek}"' in m.content
    assert m.content.index(":talimat") > m.content.index(":mevcut-set")
    assert "Test seviyesi: SYSTEM" in m.content
