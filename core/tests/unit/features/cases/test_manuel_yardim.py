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


def _cikti(
    case: dict[str, Any] | None,
    aciklama: str = "AC1'e bağlı yeni case yazdım.",
    yeni: list[dict[str, Any]] | None = None,
) -> dict:
    return {"case": case, "aciklama": aciklama, "yeni_kapsam_ogeleri": yeni or []}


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
        "yeni_kapsam_ogeleri": [],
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


YENI_OGE = {"id": "EP-V9", "ac_ref": "AC1", "definition": "Doğru parola", "valid": True}


def test_uyarilar_taslakla_birlikte_doner(api: TestClient, engine: Engine, hazir) -> None:
    """K8: cevapta tanımlanan yeni kapsam öğesine atıf uyarı değildir ve öğe döner; özetteki
    kimliği tekrar kullanan öğe ve mevcut başlık uyarıdır (taslak yine döner)."""
    yeni = _taslak(title="Hatalı parola", technique=["EP"], covers=["EP-V9"])
    cakisan = {**YENI_OGE, "id": "EP-I1"}
    rid, _, _ = hazir(_cikti(yeni, "EP-V9 yeni kapsam öğesi önerildi.", [YENI_OGE, cakisan]))
    r = api.post(_yol(rid), json={"talimat": TALIMAT})
    (is_,) = run_jobs(engine)
    assert is_.durum == "done", is_
    sonuc = api.get(_yol(rid, r.json()["job_id"])).json()
    assert sonuc["taslak"]["covers"] == ["EP-V9"]
    assert sonuc["yeni_kapsam_ogeleri"] == [YENI_OGE, cakisan]
    uyarilar = sonuc["uyarilar"]
    assert not any(u.startswith("covers:") for u in uyarilar), uyarilar
    assert "yeni_kapsam_ogeleri[1].id: mevcut kapsam öğesiyle çakışıyor: EP-I1" in uyarilar
    assert any(u.startswith("title: mevcut U1-2") for u in uyarilar)


def test_tanimsiz_kapsam_ogesi_duzeltme_ister(
    api: TestClient, engine: Engine, hazir, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Yeni öğe cevapta tanımlanabildiği için (K8) tanımsız `covers` modelden düzeltme ister."""
    yeni = _taslak(title="Doğru parola", technique=["EP"], covers=["EP-V9"])
    rid, provider, _ = hazir(_cikti(yeni), _cikti(yeni, "Yeni öğe önerildi.", [YENI_OGE]))
    monkeypatch.setenv("TP_KURAL_YENIDEN_ISTEME", "on")
    r = api.post(_yol(rid), json={"talimat": TALIMAT})
    (is_,) = run_jobs(engine)
    assert is_.durum == "done", is_
    sonuc = api.get(_yol(rid, r.json()["job_id"])).json()
    assert sonuc["uyarilar"] == [] and sonuc["yeni_kapsam_ogeleri"] == [YENI_OGE]
    assert len(provider.requests) == 3  # üretim + yardım + düzeltme
    assert "EP-V9" in json.dumps(provider.requests[-1].messages, ensure_ascii=False)


def _ozetsiz(rid: uuid.UUID) -> None:
    """Güncel üretimin kayıtlı özeti yok (özetsiz IDE üretimi gibi): `kayit_ozeti` None."""
    with session_scope() as s:
        s.scalars(select(CaseUretim).where(CaseUretim.requirement_id == rid)).one().ozet = {}


def test_ozetsiz_uretimde_yeni_oge_donmez_uyari_kalir(
    api: TestClient, engine: Engine, hazir
) -> None:
    """Ö1: kayıt özeti yoksa kayıt yeni öğeyi 422 ile reddeder; yardım öğeyi forma taşımaz,
    uyarı kalır ve modele yeni öğe tanımlamaması söylenir."""
    yeni = _taslak(title="Doğru parola", technique=["EP"], covers=["EP-V9"])
    rid, provider, _ = hazir(_cikti(yeni, "Yeni öğe önerildi.", [YENI_OGE]))
    _ozetsiz(rid)
    r = api.post(_yol(rid), json={"talimat": TALIMAT})
    assert r.status_code == 202, r.text
    (is_,) = run_jobs(engine)
    assert is_.durum == "done", is_
    sonuc = api.get(_yol(rid, r.json()["job_id"])).json()
    assert sonuc["yeni_kapsam_ogeleri"] == []
    assert any(
        u.startswith("yeni_kapsam_ogeleri: güncel üretimin kayıtlı özeti yok")
        for u in sonuc["uyarilar"]
    ), sonuc["uyarilar"]
    girdi = provider.requests[-1].messages[0]["content"]
    assert "kayıtlı kapsam özeti yok: yeni kapsam öğesi tanımlama" in girdi


def test_ozetsiz_uretimde_form_ogesi_422(api: TestClient, hazir) -> None:
    rid, _, _ = hazir()
    _ozetsiz(rid)
    r = api.post(
        _yol(rid),
        json={"talimat": TALIMAT, "mevcut_icerik": _taslak(), "yeni_kapsam_ogeleri": [YENI_OGE]},
    )
    assert r.status_code == 422, r.text
    govde = r.json()
    assert govde["kod"] == "yardim_gecersiz"
    assert govde["hatalar"][0].startswith("yeni_kapsam_ogeleri: güncel üretimin kayıtlı özeti yok")


@pytest.mark.parametrize(
    ("ogeler", "beklenen"),
    [
        ([{**YENI_OGE, "id": "EP-I1"}], "yeni_kapsam_ogeleri[0].id: mevcut kapsam öğesiyle"),
        ([{**YENI_OGE, "id": "XX-1"}], "yeni_kapsam_ogeleri[0].id: geçersiz kimlik deseni"),
        ([{**YENI_OGE, "ac_ref": "AC9"}], "yeni_kapsam_ogeleri[0].ac_ref: gereksinimde olmayan"),
        ([YENI_OGE, YENI_OGE], "yeni_kapsam_ogeleri[1].id: mevcut kapsam öğesiyle"),
        ([{**YENI_OGE, "kaynak": "manuel"}], "yeni_kapsam_ogeleri[0]: Additional properties"),
    ],
)
def test_form_ogeleri_kayitla_ayni_denetim_422(
    api: TestClient, hazir, ogeler: list, beklenen: str
) -> None:
    rid, _, _ = hazir()
    r = api.post(
        _yol(rid),
        json={"talimat": TALIMAT, "mevcut_icerik": _taslak(), "yeni_kapsam_ogeleri": ogeler},
    )
    assert r.status_code == 422, r.text
    govde = r.json()
    assert govde["kod"] == "yardim_gecersiz" and govde["detail"]
    assert any(h.startswith(beklenen) for h in govde["hatalar"]), govde["hatalar"]


def test_ikinci_turda_form_ogeleri_modele_gider_ve_ciftlenmez(
    api: TestClient, engine: Engine, hazir, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ö2: formdaki yeni öğeler modele form bloğunda gider, denetimde tanımlı sayılır; model aynı
    kimliği yeniden önerirse çiftlenmez (formdaki tanım kalır) ve düzeltme istenmez."""
    form_oge = {**YENI_OGE, "definition": "Doğru parola (kullanıcı tanımı)"}
    ikinci = {"id": "EP-V10", "ac_ref": "AC1", "definition": "Büyük harfli parola", "valid": True}
    taslak = _taslak(title="Doğru parola", technique=["EP"], covers=["EP-V9", "EP-V10"])
    rid, provider, _ = hazir(_cikti(taslak, "EP-V10 önerildi.", [YENI_OGE, ikinci]))
    monkeypatch.setenv("TP_KURAL_YENIDEN_ISTEME", "on")
    form = _taslak(title="Doğru parola", technique=["EP"], covers=["EP-V9"])
    r = api.post(
        _yol(rid),
        json={
            "talimat": "Büyük harf varyantı ekle",
            "mevcut_icerik": form,
            "yeni_kapsam_ogeleri": [form_oge],
        },
    )
    assert r.status_code == 202, r.text
    (is_,) = run_jobs(engine)
    assert is_.durum == "done", is_
    sonuc = api.get(_yol(rid, r.json()["job_id"])).json()
    assert sonuc["uyarilar"] == [], sonuc["uyarilar"]
    assert sonuc["yeni_kapsam_ogeleri"] == [ikinci]
    assert len(provider.requests) == 2  # üretim + yardım; düzeltme istenmedi
    girdi = provider.requests[-1].messages[0]["content"]
    assert "Bu formda tanımlanan yeni kapsam öğeleri" in girdi
    blok = girdi[girdi.index("Bu formda tanımlanan") :]
    assert 'source="jira:TPD-4:form"' in blok and "kullanıcı tanımı" in blok
    assert _sayilar()[1] == 1  # özet yazılmadı


def test_ikinci_turda_tanimsiz_covers_form_ogesiyle_tanimli(
    api: TestClient, engine: Engine, hazir
) -> None:
    """Form öğesine atıf (model yeni öğe döndürmese de) tanımlı sayılır; form öğesi olmadan
    aynı atıf uyarıdır."""
    taslak = _taslak(title="Doğru parola", technique=["EP"], covers=["EP-V9"])
    rid, _, _ = hazir(_cikti(taslak), _cikti(taslak))
    govde = {"talimat": "Adımı netleştir", "mevcut_icerik": taslak}
    r1 = api.post(_yol(rid), json={**govde, "yeni_kapsam_ogeleri": [YENI_OGE]})
    run_jobs(engine)
    assert api.get(_yol(rid, r1.json()["job_id"])).json()["uyarilar"] == []
    r2 = api.post(_yol(rid), json=govde)
    run_jobs(engine)
    uyarilar = api.get(_yol(rid, r2.json()["job_id"])).json()["uyarilar"]
    assert any(u.startswith("covers:") and "EP-V9" in u for u in uyarilar), uyarilar


def test_tekrar_icerik_hashiyle_bulunur(api: TestClient, engine: Engine, hazir) -> None:
    """Mevcut case'in aynısı (model `AI-generated` ile döndürür): içerik hash'iyle tekrar."""
    rid, _, _ = hazir(_cikti(case_icerik()))
    r = api.post(_yol(rid), json={"talimat": TALIMAT})
    run_jobs(engine)
    uyarilar = api.get(_yol(rid, r.json()["job_id"])).json()["uyarilar"]
    assert uyarilar == ["(kök): mevcut U1-1 case'iyle aynı içerik; kaydedilemez"]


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
    assert api.post(_yol(rid), json={"talimat": TALIMAT, "fazla": 1}).status_code == 422
    # Sözleşme §4.4: 422 gövdesi `{detail, kod, hatalar: [...]}` (kayıt ucuyla aynı biçim).
    for govde, hata in (
        ({"talimat": ""}, "talimat: boş"),
        ({"talimat": "   "}, "talimat: boş"),
        ({"mevcut_icerik": {}}, "talimat: boş"),
        ({"talimat": "x" * (manuel_yardim.MAX_TALIMAT + 1)}, "talimat: en çok 2000 karakter"),
        (
            {"talimat": TALIMAT, "mevcut_icerik": {"x": "y" * manuel_yardim.MAX_FORM_JSON}},
            f"mevcut_icerik: en çok {manuel_yardim.MAX_FORM_JSON} karakter",
        ),
    ):
        r = api.post(_yol(rid), json=govde)
        assert r.status_code == 422, govde
        assert set(r.json()) == {"detail", "kod", "hatalar"}, r.text
        assert r.json()["kod"] == "yardim_gecersiz" and r.json()["hatalar"] == [hata]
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


# ------------------------------------------------------------------ güvenlik (gizli / kişisel veri)

PAROLA = "Demo123!"
ATIF = "{veri:ortak.demo_parola}"


def _gizli_parola_kaydi() -> None:
    """Katalogdaki gibi: `ortak.demo_parola` gizli kaydı (sabit demo parolası takması etkin)."""
    from tp_core.features.testveri import service as tv
    from tp_core.models.otomasyon_feature import TestVerisi

    with session_scope() as s:
        s.add(
            TestVerisi(
                anahtar=tv.DEMO_PAROLA_ANAHTARI,
                grup="ortak",
                gizli=True,
                sir_adi=tv.DEMO_PAROLA_SIRRI,
                guncelleyen="test",
            )
        )


def test_gizli_test_verisi_saklanmaz_ve_donmez(
    api: TestClient, engine: Engine, hazir, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Model taslağı parolayı düz yazsa da `job.sonuc`'a ve istemciye atıf (atfa dönmeyen bitişik
    geçiş `•••` + uyarı) gider; not ve uyarılar maskelenir. Model girdisinde parola yoktur.
    İkinci tur (form = taslak + talimat) sır taramasına takılmaz."""
    monkeypatch.delenv("TP_TESTVERI_DEMO_PAROLA", raising=False)
    duz = _taslak(
        test_data=[
            {
                "name": "bayi kullanıcısı",
                "value": f"bayi1 / {PAROLA}",
                "class": None,
                "synthetic": True,
                "is_attack_payload": False,
            }
        ],
        preconditions=[f"Eski parola {PAROLA}2024 değil"],
    )
    duz["steps"][0]["data"] = f"bayi1 / {PAROLA}"
    rid, provider, _ = hazir(
        _cikti(duz, f"bayi1 / {PAROLA} ile giriş yazdım."), _cikti(_taslak(title="İkinci tur"))
    )
    _gizli_parola_kaydi()
    r = api.post(_yol(rid), json={"talimat": TALIMAT})
    (is_,) = run_jobs(engine)
    assert is_.durum == "done", is_
    assert PAROLA not in json.dumps(provider.requests[-1].messages, ensure_ascii=False)
    with session_scope() as s:
        from tp_core.models.system import Job

        sonuc_db = s.get(Job, uuid.UUID(r.json()["job_id"])).sonuc
    assert PAROLA not in json.dumps(sonuc_db, ensure_ascii=False)
    yanit = api.get(_yol(rid, r.json()["job_id"]))
    assert PAROLA not in yanit.text
    sonuc = yanit.json()
    taslak = sonuc["taslak"]
    assert taslak["test_data"][0]["value"] == f"bayi1 / {ATIF}"
    assert taslak["steps"][0]["data"] == f"bayi1 / {ATIF}"
    assert taslak["preconditions"] == ["Eski parola •••2024 değil"]
    assert manuel_yardim.MASKELI_TASLAK_UYARISI in sonuc["uyarilar"]
    assert sonuc["aciklama"] == "bayi1 / ••• ile giriş yazdım."
    # İkinci tur: çalışma anı sır değeri ortamda tanımlı olsa da form atıf taşır → 202.
    monkeypatch.setenv("TP_RUN_DEALER_PASSWORDS", json.dumps({"bayi1": PAROLA}))
    r2 = api.post(_yol(rid), json={"talimat": "Başlığı kısalt", "mevcut_icerik": taslak})
    assert r2.status_code == 202, r2.text
    # Düz parolalı form ise reddedilir (sır taraması; kontrol).
    r3 = api.post(_yol(rid), json={"talimat": "Başlığı kısalt", "mevcut_icerik": duz})
    assert r3.status_code == 422 and r3.json()["kod"] == "sir_icerik"


def test_eski_sonuc_okurken_de_maskelenir(api: TestClient, engine: Engine, hazir) -> None:
    """Savunma derinliği: düzeltmeden önce düz yazılmış `job.sonuc` istemciye düz dönmez."""
    from tp_core.models.system import Job

    rid, _, _ = hazir(_cikti(_taslak()))
    r = api.post(_yol(rid), json={"talimat": TALIMAT})
    run_jobs(engine)
    _gizli_parola_kaydi()
    with session_scope() as s:
        j = s.get(Job, uuid.UUID(r.json()["job_id"]))
        eski = dict(j.sonuc)
        eski["taslak"] = {**eski["taslak"], "preconditions": [f"bayi1 / {PAROLA}"]}
        eski["aciklama"] = f"parola {PAROLA}"
        j.sonuc = eski
    yanit = api.get(_yol(rid, r.json()["job_id"]))
    assert PAROLA not in yanit.text
    assert yanit.json()["taslak"]["preconditions"] == [f"bayi1 / {ATIF}"]


def test_kart_numarasi_422_kisisel_veri(api: TestClient, hazir) -> None:
    rid, _, _ = hazir()
    kart = "4539 1488 0343 6467"
    for govde in (
        {"talimat": f"Ödemeyi {kart} kart numarasıyla dene"},
        {"talimat": TALIMAT, "mevcut_icerik": {"preconditions": [f"Kart numarası {kart}"]}},
    ):
        r = api.post(_yol(rid), json=govde)
        assert r.status_code == 422 and r.json()["kod"] == "kisisel_veri", r.text
        assert kart not in r.text
    with session_scope() as s:
        from sqlalchemy import text

        assert (
            s.execute(
                text("SELECT count(*) FROM asistan_guvenlik_olay WHERE tur = 'kisisel_veri'")
            ).scalar_one()
            == 2
        )


def test_tckn_iban_talimatta_maskelenir(api: TestClient, engine: Engine, hazir) -> None:
    from tp_core.models.system import Job

    rid, provider, _ = hazir(_cikti(_taslak()))
    tckn, iban = "10000000146", "TR33 0006 1005 1978 6457 8413 26"
    r = api.post(_yol(rid), json={"talimat": f"{TALIMAT} TCKN {tckn}, IBAN {iban}"})
    assert r.status_code == 202, r.text
    with session_scope() as s:
        yuk = s.get(Job, uuid.UUID(r.json()["job_id"])).yuk
    assert tckn not in yuk["talimat"] and "[TCKN maskelendi]" in yuk["talimat"]
    assert "[IBAN maskelendi]" in yuk["talimat"]
    run_jobs(engine)
    girdi = json.dumps(provider.requests[-1].messages, ensure_ascii=False)
    assert tckn not in girdi and "6457" not in girdi


def test_onkosullar_kayit_ucuyla_ayni(
    api: TestClient, engine: Engine, hazir, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tp_core.features.agent_probe import service as ap_service
    from tp_core.features.cases import deepen

    rid, _, _ = hazir()
    with monkeypatch.context() as m:
        m.setattr(ap_service, "baglanti", lambda _s, _r: object())
        r = api.post(_yol(rid), json={"talimat": TALIMAT})
        assert r.status_code == 409 and r.json()["kod"] == "ajan_urunu", r.text
    with monkeypatch.context() as m:
        m.setattr(deepen, "running", lambda _s, _r: True)
        r = api.post(_yol(rid), json={"talimat": TALIMAT})
        assert r.status_code == 409 and r.json()["kod"] == "uretim_suruyor", r.text
        assert "derinleştirme" in r.json()["detail"]
    with session_scope() as s:
        s.execute(update(Requirement).where(Requirement.id == rid).values(durum="generating"))
    r = api.post(_yol(rid), json={"talimat": TALIMAT})
    assert r.status_code == 409 and r.json()["kod"] == "uretim_suruyor", r.text


def test_jira_po_etiketi_kalkmissa_409(
    api: TestClient, hazir, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tp_core.features.requirements import flow as req_flow

    rid, _, _ = hazir()
    with session_scope() as s:
        s.execute(
            update(Requirement).where(Requirement.id == rid).values(po_onay_kaynagi="jira_label")
        )
    monkeypatch.setattr(req_flow, "po_label_current", lambda _r: False)
    r = api.post(_yol(rid), json={"talimat": TALIMAT})
    assert r.status_code == 409 and r.json()["kod"] == "kapi_kapali", r.text


def test_akis_butcesi_asiminda_kullanici_metni_ve_akis_failed(
    api: TestClient, engine: Engine, hazir
) -> None:
    from decimal import Decimal

    from tp_core.features.cases import service as cases_service
    from tp_core.workflow.budget import BudgetExceeded, BudgetStatus

    class ButceGecidi:
        rules_dir = None

        def call(self, *_a: Any, **_k: Any) -> Any:
            raise BudgetExceeded(
                BudgetStatus(
                    Decimal(0), Decimal(10), Decimal(2), Decimal(1), "iş akışı AI bütçesi aşıldı"
                )
            )

    rid, _, _ = hazir()
    cases_service.set_gateway_factory(lambda _e: ButceGecidi())
    r = api.post(_yol(rid), json={"talimat": TALIMAT})
    (is_,) = run_jobs(engine)
    assert is_.durum == "failed", is_
    durum = api.get(_yol(rid, r.json()["job_id"])).json()
    assert durum["durum"] == "failed" and durum["hata"] == manuel_yardim.HATALAR["butce"]
    with session_scope() as s:
        (wf,) = s.scalars(
            select(WorkflowInstance).where(WorkflowInstance.tur == manuel_yardim.WORKFLOW_TUR)
        ).all()
        assert wf.durum == "failed"


def test_durum_sahipligi_kullanici_adiyla(api: TestClient, engine: Engine, hazir) -> None:
    """Sahiplik kimliği kayıt ucunun yardım bağıyla aynı: `workflow_instance.baslatan`
    (kullanici_adi); iş yükündeki başlatan aynı değeri taşır."""
    rid, _, testci = hazir(_cikti(_taslak()))
    job_id = api.post(_yol(rid), json={"talimat": TALIMAT}).json()["job_id"]
    run_jobs(engine)
    with session_scope() as s:
        from tp_core.models.system import Job

        j = s.get(Job, uuid.UUID(job_id))
        wf = s.get(WorkflowInstance, j.workflow_id)
        assert j.yuk["baslatan"]["kullanici_adi"] == wf.baslatan == testci.kullanici_adi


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


def test_mesajda_ozet_kaynak_alani_gitmez() -> None:
    """Elle eklenen öğenin `kaynak` işareti model şemasında yok: modele gitmez (derinleştirme
    gibi); form öğeleri ayrı form bloğunda, özet yoksa yeni öğe yasağı satırı."""
    req = SimpleNamespace(
        id=uuid.uuid4(),
        jira_key=None,
        baslik="Bayi girişi",
        aciklama="Bayi giriş yapar.",
        kabul_kriterleri=["AC1: Giriş yapılır."],
        po_cevaplari=[],
    )
    ozet = {"coverage_items": [{"id": "EG-1", "definition": "elle", "kaynak": "manuel"}]}
    (m,) = manuel_yardim.assist_messages(req, [], [], ozet, talimat="t")
    assert "EG-1" in m.content and '"kaynak"' not in m.content
    assert "Bu formda tanımlanan" not in m.content and "kayıtlı kapsam özeti yok" not in m.content
    (m2,) = manuel_yardim.assist_messages(
        req, [], [], ozet, talimat="t", form_yeni_ogeler=[YENI_OGE], kayit_ozeti_var=False
    )
    assert "Bu formda tanımlanan" in m2.content and "Doğru parola" in m2.content
    assert "kayıtlı kapsam özeti yok" in m2.content
