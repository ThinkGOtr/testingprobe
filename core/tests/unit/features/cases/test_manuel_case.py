"""015 elle case ekleme: `POST /requirements/{id}/cases` (specs/015-manuel-case §4.1, §4.3).

İzin (`case.create`, yalnız Test Uzmanı), 201 yolu, 422 (AC atfı yok / bilinmeyen AC), 409 durumları
(aynı içerik, uygun olmayan gereksinim, süren üretim / derinleştirme, bayat PO onayı), `done`
gereksinime ekleme (K6), yeniden üretimde koruma, yardım çağrısı bağı, karar akışı (K2), yayın
modu ve metrikler. Gerçek Postgres; model çağrısı FakeProvider.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select, text

from tp_core.auth import yetki
from tp_core.features.cases import manuel
from tp_core.features.publish import service as publish
from tp_core.gateway.testing import text_response
from tp_core.models import (
    AiCall,
    CaseUretim,
    Requirement,
    TestCase,
    WorkflowInstance,
    case_id,
    session_scope,
)
from tp_core.workflow.service import SYSTEM, Principal, transition

from .helpers import (
    case_icerik,
    karar_ver,
    latest_cases,
    login,
    onayla,
    rol_ol,
    run_jobs,
    uretim_cikti,
)

MakeUser = Callable[..., Principal]
ELLE = case_icerik(title="Elle: hatalı parolada uyarı", ref="AC2")


def _req(s: Any, rid: uuid.UUID) -> Requirement:
    req = s.get(Requirement, rid)
    assert req is not None
    return req


def _tc(s: Any, cid: uuid.UUID) -> TestCase:
    tc = s.get(TestCase, cid)
    assert tc is not None
    return tc


def _uretim_cikti() -> dict[str, Any]:
    return uretim_cikti([case_icerik()])


@pytest.fixture
def hazir(
    api: TestClient, engine: Engine, make_user: MakeUser, make_requirement: Any, fake_gateway: Any
) -> dict[str, Any]:
    """Tek AI case'li (üretim 1) `cases_ready` gereksinim; Test Uzmanı oturumu açık. Senaryoda
    ikinci üretim için de yanıt vardır (yeniden üretim testi)."""
    fake_gateway([text_response(_uretim_cikti()), text_response(_uretim_cikti())])
    rid = make_requirement()
    testci = make_user("tester")
    login(api, testci)
    assert api.post(f"/requirements/{rid}/generate-cases").status_code == 202
    run_jobs(engine)
    with session_scope() as s:
        assert _req(s, rid).durum == "cases_ready"
    return {"rid": rid, "testci": testci}


def _ekle(api: TestClient, rid: uuid.UUID, icerik: Any = None, **govde: Any) -> Any:
    return api.post(
        f"/requirements/{rid}/cases", json={"icerik": ELLE if icerik is None else icerik, **govde}
    )


def _denetim(engine: Engine, eylem: str) -> list[Any]:
    with engine.connect() as c:
        return list(
            c.execute(
                text(
                    "SELECT aktor, nesne, ozet FROM audit_event WHERE audit_event.project_id = "
                    "'test-a' AND eylem = :e ORDER BY id"
                ),
                {"e": eylem},
            ).all()
        )


# ------------------------------------------------------------------ izin


def test_izin_yalniz_test_uzmani(api: TestClient, hazir: dict, make_user: MakeUser) -> None:
    assert yetki.roller_icin("case.create") == {"tester"}
    for rol in ("analyst", "po", "engineer", "developer", "admin"):
        rol_ol(api, make_user(rol))
        r = _ekle(api, hazir["rid"])
        assert r.status_code == 403 and r.json()["kod"] == "yetki_yok", (rol, r.text)


# ------------------------------------------------------------------ 201


def test_elle_case_taslak_olarak_eklenir(
    api: TestClient, hazir: dict, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    rid = hazir["rid"]
    olaylar: list[tuple[str, dict]] = []
    monkeypatch.setattr(manuel, "publish_tx", lambda _c, ad, veri: olaylar.append((ad, veri)))
    sahte = str(uuid.uuid4())
    r = _ekle(api, rid, {**ELLE, "case_id": sahte})  # istemcinin kimliği yok sayılır
    assert r.status_code == 201, r.text
    c = r.json()
    with session_scope() as s:
        req = _req(s, rid)
        beklenen_id = case_id(req, 2, 1)  # güncel üretim (1), sıradaki boş sıra no (2)
        tc = _tc(s, beklenen_id)
        assert (tc.kanal, tc.durum, tc.ai_generated, tc.ai_call_id, tc.uretim_modu) == (
            "manuel",
            "draft",
            False,
            None,
            None,
        )
        assert "case_id" not in tc.icerik
        # Elle case üretim satırı yazmaz.
        assert s.scalar(select(func.count()).where(CaseUretim.requirement_id == rid)) == 1
    assert c["id"] == str(beklenen_id) != sahte
    assert (c["kanal"], c["durum"], c["ai_generated"], c["mode"]) == (
        "manuel",
        "draft",
        False,
        None,
    )
    assert (c["uretim_no"], c["sira_no"]) == (1, 2)
    assert c["icerik"]["title"] == ELLE["title"] and c["uyarilar"] == []
    assert c["onay_engeli"] is None  # Test Uzmanı kabul edebilir (tutarlı, hazır)
    assert olaylar == [
        (
            "case.generated",
            {
                "id": beklenen_id,
                "requirement_id": rid,
                "title": ELLE["title"],
                "kanal": "manuel",
                "mode": None,
            },
        )
    ]
    [(aktor, nesne, ozet)] = _denetim(engine, "case.manual_created")
    assert aktor == hazir["testci"].kullanici_adi and nesne == f"test_case:{beklenen_id}"
    assert ozet["requirement_id"] == str(rid) and ozet["icerik_hash"] == c["icerik_hash"]
    assert ozet["yardim_call_id"] is None and ozet["yardim_reddi"] is None
    # Listede görünür; AI metrikleri elle case'i saymaz.
    assert {x["kanal"] for x in latest_cases(api, rid)} == {"portal", "manuel"}
    m = api.get(f"/requirements/{rid}/case-metrics").json()
    assert m["uretilen"] == 1 and m["kanallar"] == {"portal": 1}


def test_ikinci_elle_case_sira_numarasini_ilerletir(api: TestClient, hazir: dict) -> None:
    assert _ekle(api, hazir["rid"]).status_code == 201
    r = _ekle(api, hazir["rid"], case_icerik(title="Elle: ikinci", ref="AC2"))
    assert r.status_code == 201, r.text
    assert (r.json()["uretim_no"], r.json()["sira_no"]) == (1, 3)


# ------------------------------------------------------------------ 422


@pytest.mark.parametrize(
    ("degisiklik", "alan"),
    [
        ({"acceptance_criteria_refs": []}, "acceptance_criteria_refs"),  # K7: AC atfı zorunlu
        ({"acceptance_criteria_refs": ["AC9"]}, "acceptance_criteria_refs"),  # gereksinimde yok
        ({"title": None}, "title"),  # şema
        ({"bilinmeyen_alan": 1}, ""),  # şema: ek alan yok
        ({"open_question_refs": ["Q7"], "readiness": "blocked"}, "open_question_refs"),
    ],
)
def test_gecersiz_icerik_422_alan_bazli_hata(
    api: TestClient, hazir: dict, degisiklik: dict, alan: str
) -> None:
    r = _ekle(api, hazir["rid"], {**ELLE, **degisiklik})
    assert r.status_code == 422, r.text
    govde = r.json()
    assert govde["kod"] == "case_gecersiz" and govde["detail"]
    assert govde["hatalar"] and all(isinstance(h, str) for h in govde["hatalar"])
    assert any(alan in h for h in govde["hatalar"]), govde["hatalar"]
    with session_scope() as s:
        assert s.scalar(select(func.count()).where(TestCase.kanal == "manuel")) == 0


# ------------------------------------------------------------------ 409


def test_ayni_icerik_409(api: TestClient, hazir: dict) -> None:
    r = _ekle(api, hazir["rid"], case_icerik())  # AI case'iyle aynı içerik
    assert r.status_code == 409 and r.json()["kod"] == "ayni_icerik", r.text
    assert _ekle(api, hazir["rid"]).status_code == 201
    r = _ekle(api, hazir["rid"])  # aynı elle case ikinci kez
    assert r.status_code == 409 and r.json()["kod"] == "ayni_icerik"


def test_case_hazir_olmayan_gereksinim_409(
    api: TestClient, make_user: MakeUser, make_requirement: Any
) -> None:
    rid = make_requirement(jira_key="TPD-9")  # PO onaylı, case üretilmemiş
    login(api, make_user("tester"))
    r = _ekle(api, rid)
    assert r.status_code == 409, r.text
    assert "durum: po_approved" in r.json()["detail"]
    assert _ekle(api, uuid.uuid4()).status_code == 404


def test_bayat_po_onayi_409(api: TestClient, hazir: dict) -> None:
    with session_scope() as s:
        _req(s, hazir["rid"]).aciklama += " (değişti)"
    r = _ekle(api, hazir["rid"])
    assert r.status_code == 409 and "PO onayından sonra" in r.json()["detail"], r.text


def test_suren_uretim_ve_derinlestirme_409(
    api: TestClient, hazir: dict, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    rid = hazir["rid"]
    monkeypatch.setattr(manuel.deepen, "running", lambda _s, _r: True)
    r = _ekle(api, rid)
    assert r.status_code == 409 and "derinleştirme" in r.json()["detail"], r.text
    monkeypatch.undo()
    assert api.post(f"/requirements/{rid}/generate-cases").status_code == 202  # generating
    r = _ekle(api, rid)
    assert r.status_code == 409 and r.json()["kod"] == "uretim_suruyor", r.text
    run_jobs(engine)


def test_ajan_urunu_engeli_409(
    api: TestClient, hazir: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tp_core.features.agent_probe import service as ap_service

    monkeypatch.setattr(ap_service, "baglanti", lambda _s, _r: object())
    r = _ekle(api, hazir["rid"])
    assert r.status_code == 409 and r.json()["kod"] == "ajan_urunu", r.text


# ------------------------------------------------------------------ K6: done


def test_done_gereksinime_eklenir_ve_durum_degismez(api: TestClient, hazir: dict) -> None:
    with session_scope() as s:
        transition(s, _req(s, hazir["rid"]), "done", SYSTEM, "cases_ready")
    r = _ekle(api, hazir["rid"])
    assert r.status_code == 201, r.text
    with session_scope() as s:
        assert _req(s, hazir["rid"]).durum == "done"


# ------------------------------------------------------------------ yeniden üretim


def test_yeniden_uretim_elle_taslagi_korur(api: TestClient, hazir: dict, engine: Engine) -> None:
    rid = hazir["rid"]
    elle = _ekle(api, rid).json()
    ai_ilk = next(c for c in latest_cases(api, rid) if c["kanal"] == "portal")
    assert api.post(f"/requirements/{rid}/generate-cases").status_code == 202
    (is_,) = run_jobs(engine)
    assert is_.deger["korunan_manuel_taslak"] == 1 and is_.deger["korunan_ide_taslak"] == 0
    assert is_.deger["superseded"] == 1
    assert any("elle yazdığı 1 taslak korundu" in u for u in is_.deger["uyarilar"])
    durum = {c["id"]: (c["kanal"], c["durum"]) for c in latest_cases(api, rid)}
    assert durum[elle["id"]] == ("manuel", "draft")
    assert durum[ai_ilk["id"]] == ("portal", "superseded")
    # Yeni üretimden sonra eklenen elle case yeni üretimin numarasını alır.
    r = _ekle(api, rid, case_icerik(title="Elle: üretim 2", ref="AC2"))
    assert r.status_code == 201 and r.json()["uretim_no"] == 2, r.text


def test_korunan_taslak_kurali() -> None:
    from tp_core.features.cases.service import korunan_taslak

    def tc(kanal: str, durum: str) -> TestCase:
        return TestCase(kanal=kanal, durum=durum)

    assert korunan_taslak(tc("manuel", "draft")) and korunan_taslak(tc("ide", "draft"))
    assert not korunan_taslak(tc("portal", "draft"))
    assert not korunan_taslak(tc("manuel", "rejected"))


# ------------------------------------------------------------------ yardım çağrısı bağı


def _yardim_cagrisi(
    rid: uuid.UUID, baslatan: str, amac: str = manuel.YARDIM_AMACI, maliyet: float | None = None
) -> uuid.UUID:
    with session_scope() as s:
        wf = WorkflowInstance(
            tur="case_manual_assist", baslatan=baslatan, nesne_turu="requirement", nesne_id=rid
        )
        s.add(wf)
        s.flush()
        call = AiCall(
            workflow_id=wf.id,
            amac=amac,
            saglayici="fake",
            model="fake-model",
            mod="replay",
            maliyet=maliyet,
        )
        s.add(call)
        s.flush()
        return call.id


def test_yardim_cagrisi_yalniz_sahibinin_ve_gereksinimin_ise_baglanir(
    api: TestClient, hazir: dict, engine: Engine, make_user: MakeUser, make_requirement: Any
) -> None:
    rid, testci = hazir["rid"], hazir["testci"]
    baska_req = make_requirement(jira_key="TPD-8")
    gecerli = _yardim_cagrisi(rid, testci.kullanici_adi)
    baskasinin = _yardim_cagrisi(rid, make_user("tester").kullanici_adi)
    baska_gereksinim = _yardim_cagrisi(baska_req, testci.kullanici_adi)
    baska_amac = _yardim_cagrisi(rid, testci.kullanici_adi, amac="case_generation")

    def ekle(call_id: uuid.UUID, baslik: str) -> uuid.UUID | None:
        r = _ekle(api, rid, case_icerik(title=baslik, ref="AC2"), yardim_call_id=str(call_id))
        assert r.status_code == 201, r.text
        with session_scope() as s:
            return _tc(s, uuid.UUID(r.json()["id"])).ai_call_id

    assert ekle(gecerli, "Elle: yardımlı") == gecerli
    assert ekle(baskasinin, "Elle: başkasının yardımı") is None
    assert ekle(baska_gereksinim, "Elle: başka gereksinim") is None
    assert ekle(baska_amac, "Elle: başka amaç") is None
    assert ekle(uuid.uuid4(), "Elle: olmayan çağrı") is None
    nedenler = [o["yardim_reddi"] for _a, _n, o in _denetim(engine, "case.manual_created")]
    assert nedenler[0] is None
    assert [n["neden"] for n in nedenler[1:]] == [
        "yardım çağrısı başka bir kullanıcıya ait",
        "yardım çağrısı başka bir gereksinime ait",
        "çağrı elle case yardımı değil (amaç: case_generation)",
        "yardım çağrısı bulunamadı",
    ]
    # Yardımlı elle case de AI metriğine girmez (ai_generated=False; çağrının maliyeti sayılmaz).
    m = api.get(f"/requirements/{rid}/case-metrics").json()
    assert m["uretilen"] == 1


# ------------------------------------------------------------------ karar akışı (K2) ve yayın modu


def test_elle_case_kabul_ve_son_onaydan_gecer(
    api: TestClient, hazir: dict, make_user: MakeUser
) -> None:
    c = _ekle(api, hazir["rid"]).json()
    onaylanan = onayla(api, c, hazir["testci"], make_user("analyst"))
    assert onaylanan["durum"] == "approved" and onaylanan["kanal"] == "manuel"
    with session_scope() as s:
        tc = _tc(s, uuid.UUID(c["id"]))
        assert publish.mode_of(tc) == "manuel"
        assert publish.mode_label(publish.mode_of(tc)) == "tp-mod-manuel"
        assert publish.case_mapping(s, tc)["uretim_modu"] == "Elle yazıldı (Test Uzmanı)"


def test_ai_etiketi_kayitta_cikarilir_ve_istenmez(api: TestClient, hazir: dict) -> None:
    """Elle case `AI-generated` taşımaz: gelirse sessizce çıkarılır, yoksa şema istemez."""
    assert ELLE["tags"] == ["AI-generated"]
    r = _ekle(api, hazir["rid"], {**ELLE, "tags": ["ai-generated ", "smoke", "AI-generated"]})
    assert r.status_code == 201, r.text
    assert r.json()["icerik"]["tags"] == ["smoke"]
    r = _ekle(api, hazir["rid"], {**ELLE, "title": "Elle: etiketsiz", "tags": []})
    assert r.status_code == 201, r.text
    assert r.json()["icerik"]["tags"] == []
    with session_scope() as s:
        elle = s.scalars(select(TestCase).where(TestCase.kanal == "manuel"))
        etiketler = [tc.icerik["tags"] for tc in elle]
    assert sorted(etiketler) == [[], ["smoke"]]


def test_ai_case_ile_yalniz_ai_etiketiyle_ayrilan_icerik_tekrar(
    api: TestClient, hazir: dict
) -> None:
    r = _ekle(api, hazir["rid"], {**case_icerik(), "tags": []})
    assert r.status_code == 409 and r.json()["kod"] == "ayni_icerik", r.text


def test_elle_case_duzeltmesinde_ai_etiketi_istenmez(
    api: TestClient, hazir: dict, make_user: MakeUser
) -> None:
    c = _ekle(api, hazir["rid"]).json()
    duzeltilmis = {**c["icerik"], "title": "Elle: düzeltilmiş başlık", "tags": ["regression"]}
    onaylanan = onayla(api, c, hazir["testci"], make_user("analyst"), icerik=duzeltilmis)
    assert onaylanan["icerik"]["tags"] == ["regression"]
    # Düzeltmede gelen `AI-generated` de çıkarılır (elle case AI çıktısı değildir).
    c2 = _ekle(api, hazir["rid"], {**ELLE, "title": "Elle: ikinci"}).json()
    r = karar_ver(
        api,
        c2,
        karar="edit",
        icerik={**c2["icerik"], "title": "Elle: ikinci, düzeltilmiş", "tags": ["AI-generated"]},
    )
    assert r.status_code == 200, r.text
    assert r.json()["icerik"]["tags"] == []


def test_elle_case_yayinda_ai_generated_etiketi_ve_metni_tasimaz(
    api: TestClient, hazir: dict, make_user: MakeUser
) -> None:
    """Yayın önizlemesi (Jira hedefi) ve adaptör gövdesi: köken etiketi `tp-mod-manuel` (mod
    etiketiyle aynı ad, bir kez), açıklamada "AI tarafından üretildi" yok; AI case'i değişmez."""
    from tp_core.integrations.testmgmt import (
        AI_LABEL,
        MANUAL_LABEL,
        CaseContent,
        case_description_text,
        case_labels,
    )
    from tp_core.integrations.xray import XrayTestManagement

    rid = hazir["rid"]
    c = _ekle(api, rid).json()
    analist = make_user("analyst")
    onayla(api, c, hazir["testci"], analist)
    ai = next(x for x in latest_cases(api, rid) if x["kanal"] != "manuel")
    onayla(api, ai, hazir["testci"], analist)
    on = api.get("/publish/preview", params={"requirement_id": str(rid)}).json()
    kalem = {k["case_id"]: k for k in on["kalemler"]}
    elle, ai_kalem = kalem[c["id"]], kalem[ai["id"]]
    assert elle["labels"][0] == MANUAL_LABEL == "tp-mod-manuel"
    assert AI_LABEL not in elle["labels"] and elle["labels"].count(MANUAL_LABEL) == 1
    assert elle["labels"][1] == f"tp-{c['id']}"
    gonderilen = elle["payload"]["jira_issue"]["fields"]
    assert AI_LABEL not in gonderilen["labels"] and MANUAL_LABEL in gonderilen["labels"]
    assert "AI tarafından" not in str(gonderilen["description"])
    assert "Test Uzmanı tarafından elle yazıldı" in str(gonderilen["description"])
    assert ai_kalem["labels"][0] == AI_LABEL and MANUAL_LABEL not in ai_kalem["labels"]
    assert "AI tarafından üretildi" in str(ai_kalem["payload"]["jira_issue"]["fields"])
    # Xray gövdesi aynı `case_labels` / açıklamadan.
    with session_scope() as s:
        content = CaseContent.from_mapping(publish.case_mapping(s, _tc(s, uuid.UUID(c["id"]))))
    assert content.is_manual and case_labels(content)[0] == MANUAL_LABEL
    xray = XrayTestManagement(None, None, "TPD")  # type: ignore[arg-type]
    govde = xray._payload(content, "TPD-1")
    assert AI_LABEL not in govde["fields"]["labels"]
    assert "AI tarafından" not in govde["fields"]["description"]
    assert "elle yazıldı" in case_description_text(content, "TPD-1")


def test_mode_of_kanallari() -> None:
    def tc(kanal: str, mod: str | None) -> TestCase:
        return TestCase(kanal=kanal, uretim_modu=mod)

    assert publish.mode_of(tc("manuel", None)) == "manuel"
    assert publish.mode_of(tc("ide", None)) == "ide"
    assert publish.mode_of(tc("portal", "replay_miss")) == "replay_miss"
    assert publish.mode_of(tc("portal", None)) == "bilinmiyor"
    assert publish.mode_comment("manuel").endswith("Elle yazıldı (Test Uzmanı)")
    # Elle case'in Jira köken etiketi mod etiketiyle aynı addır (çiftlenmez).
    from tp_core.integrations.testmgmt import MANUAL_LABEL

    assert publish.mode_label("manuel") == MANUAL_LABEL


# ------------------------------------------------------------------ 015 review turu (§4.4)


def test_409_kodlari(
    api: TestClient,
    hazir: dict,
    make_user: MakeUser,
    make_requirement: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """§4.4: durum/PO `cakisma`, süren derinleştirme `uretim_suruyor`, Jira PO etiketi
    `kapi_kapali` (süren üretim ve `ajan_urunu`, `ayni_icerik` yukarıda)."""
    rid = hazir["rid"]
    monkeypatch.setattr(manuel.deepen, "running", lambda _s, _r: True)
    r = _ekle(api, rid)
    assert r.status_code == 409 and r.json()["kod"] == "uretim_suruyor", r.text
    monkeypatch.undo()
    from tp_core.features.requirements import flow as req_flow

    with session_scope() as s:
        _req(s, rid).po_onay_kaynagi = "jira_label"
    monkeypatch.setattr(req_flow, "po_label_current", lambda _r: False)
    r = _ekle(api, rid)
    assert r.status_code == 409 and r.json()["kod"] == "kapi_kapali", r.text
    monkeypatch.undo()
    with session_scope() as s:
        _req(s, rid).aciklama += " (değişti)"
    r = _ekle(api, rid)
    assert r.status_code == 409 and r.json()["kod"] == "cakisma", r.text
    diger = make_requirement(jira_key="TPD-9")  # PO onaylı, case üretilmemiş
    r = _ekle(api, diger)
    assert r.status_code == 409 and r.json()["kod"] == "cakisma", r.text


def test_derinlestirme_hata_kodu_kendi_ucunda_degismez() -> None:
    from tp_core.features.cases import deepen

    assert deepen.DeepeningConflict("x").kod is None  # genel `cakisma`
    assert deepen.DeepeningConflict.suruyor("x").kod == "uretim_suruyor"


def _ozet_ogeleri(rid: uuid.UUID, uretim_no: int = 1) -> list[dict]:
    with session_scope() as s:
        satir = s.scalars(
            select(CaseUretim).where(
                CaseUretim.requirement_id == rid, CaseUretim.uretim_no == uretim_no
            )
        ).one()
        return list((satir.ozet or {}).get("coverage_items") or [])


def test_derinlestirme_sonrasi_temel_kimlikli_elle_case_ve_kayit_ozeti(
    api: TestClient, engine: Engine, make_user: MakeUser, make_requirement: Any, fake_gateway: Any
) -> None:
    """Review Ö1: derinleştirme üretimi sonrası güncel üretimin kendi özeti yalnız yeni öğeleri
    taşır; kayıt birleşik özetle doğrular. Temel üretimin öğesini (`EP-I1`) kapsayan elle case
    kabul edilir ve `case-summary` `kayit_ozeti` temel öğeleri içerir."""
    ilk = [
        case_icerik(),
        case_icerik(
            title="Hatalı parola", ref="AC2", covers=["EP-I1"], type="negative", technique=["EP"]
        ),
    ]
    temel = {
        "coverage_items": [
            {"id": "UC-MF", "ac_ref": "AC1", "definition": "Ana akış", "valid": True},
            {"id": "EP-I1", "ac_ref": "AC2", "definition": "Hatalı parola", "valid": False},
        ],
        "negative_coverage": [{"item": "EP-I1", "decision": "tested", "rationale": "AC2"}],
    }
    derin = case_icerik(
        title="Boş parola ile giriş denenir",
        ref="AC2",
        type="negative",
        technique=["EP"],
        covers=["EP-I2"],
    )
    fake_gateway(
        [
            text_response(uretim_cikti(ilk, **temel)),
            text_response(
                uretim_cikti(
                    [derin],
                    coverage_items=[
                        {"id": "EP-I2", "ac_ref": "AC2", "definition": "Boş parola", "valid": False}
                    ],
                    negative_coverage=[{"item": "EP-I2", "decision": "tested", "rationale": "N2"}],
                )
            ),
        ]
    )
    rid = make_requirement()
    login(api, make_user("tester"))
    assert api.post(f"/requirements/{rid}/generate-cases").status_code == 202
    run_jobs(engine)
    r = api.post(f"/requirements/{rid}/deepen", json={"tur": "negatif"})
    assert r.status_code == 202 and r.json()["uretim_no"] == 2, r.text
    (is_,) = run_jobs(engine)
    assert is_.durum == "done", is_
    ozet = api.get(f"/requirements/{rid}/case-summary").json()
    # Son üretim satırının kendi özeti temel öğeyi taşımaz (portalın eski hatası buydu).
    assert {o["id"] for o in ozet["uretimler"][-1]["coverage_items"]} == {"EP-I2"}
    assert {o["id"] for o in ozet["kayit_ozeti"]["coverage_items"]} == {"UC-MF", "EP-I1", "EP-I2"}
    assert set(ozet["kayit_ozeti"]) >= {"open_questions", "assumptions", "config_matrix"}
    with session_scope() as s:
        assert ozet["kayit_ozeti"] == manuel.kayit_ozeti(s, _req(s, rid))
    elle = case_icerik(
        title="Elle: hatalı parola üç kez",
        ref="AC2",
        type="negative",
        technique=["EP"],
        covers=["EP-I1"],
    )
    r = _ekle(api, rid, elle)
    assert r.status_code == 201, r.text
    assert r.json()["uretim_no"] == 2 and r.json()["uyarilar"] == []


def _yeni_oge(**over: Any) -> dict[str, Any]:
    oge = {"id": "EG-1", "ac_ref": "AC2", "definition": "Parolada SQL enjeksiyonu", "valid": False}
    oge.update(over)
    return oge


ELLE_EG = case_icerik(
    title="Elle: parola alanında SQL enjeksiyonu",
    ref="AC2",
    type="negative",
    technique=["EG"],
    covers=["EG-1"],
)


def test_yeni_kapsam_ogesi_ozete_eklenir_ve_matriste_gorunur(
    api: TestClient, hazir: dict, engine: Engine
) -> None:
    """K8: öğe güncel üretimin özetine `kaynak: "manuel"` ile eklenir; case `covers` ile anar;
    kapsam matrisi, `kayit_ozeti` ve denetim kaydı öğeyi gösterir."""
    rid = hazir["rid"]
    # Öğe tanımlanmadan atıf yapılamaz (tanımsız kapsam öğesi).
    r = _ekle(api, rid, ELLE_EG)
    assert r.status_code == 422 and any("EG-1" in h for h in r.json()["hatalar"]), r.text
    r = _ekle(api, rid, ELLE_EG, yeni_kapsam_ogeleri=[_yeni_oge()])
    assert r.status_code == 201, r.text
    c = r.json()
    assert c["uyarilar"] == [] and c["onay_engeli"] is None
    ogeler = {o["id"]: o for o in _ozet_ogeleri(rid)}
    assert ogeler["EG-1"] == {**_yeni_oge(), "kaynak": "manuel"}
    assert "kaynak" not in ogeler["UC-MF"]
    ozet = api.get(f"/requirements/{rid}/case-summary").json()
    satir = {s["item"]: s for s in ozet["kapsam_matrisi"]}
    assert satir["EG-1"]["kaynak"] == "manuel" and satir["EG-1"]["covered_by"] == [c["sira_no"]]
    assert "kaynak" not in satir["UC-MF"]
    assert ozet["oranlar"]["oge_kapsami"]["toplam"] == 2
    assert "EG-1" in {o["id"] for o in ozet["kayit_ozeti"]["coverage_items"]}
    [(_a, _n, kayit)] = _denetim(engine, "case.manual_created")
    assert kayit["yeni_kapsam_ogeleri"] == ["EG-1"]
    # Sonraki elle case aynı öğeyi yeniden tanımlayamaz ama anabilir.
    r = _ekle(api, rid, {**ELLE_EG, "title": "Elle: ikinci"}, yeni_kapsam_ogeleri=[_yeni_oge()])
    assert r.status_code == 422 and r.json()["hatalar"] == [
        "yeni_kapsam_ogeleri[0].id: mevcut kapsam öğesiyle çakışıyor: EG-1"
    ]
    assert _ekle(api, rid, {**ELLE_EG, "title": "Elle: ikinci"}).status_code == 201


@pytest.mark.parametrize(
    ("ogeler", "beklenen"),
    [
        ([_yeni_oge(id="UC-MF")], "yeni_kapsam_ogeleri[0].id: mevcut kapsam öğesiyle çakışıyor"),
        ([_yeni_oge(id="XX-1")], "yeni_kapsam_ogeleri[0].id: geçersiz kimlik deseni"),
        ([_yeni_oge(id="EG1")], "yeni_kapsam_ogeleri[0].id: geçersiz kimlik deseni"),
        ([_yeni_oge(ac_ref="AC9")], "yeni_kapsam_ogeleri[0].ac_ref: gereksinimde olmayan"),
        ([_yeni_oge(), _yeni_oge()], "yeni_kapsam_ogeleri[1].id: mevcut kapsam öğesiyle"),
        ([_yeni_oge(definition="")], "yeni_kapsam_ogeleri[0].definition:"),
        ([{"id": "EG-1"}], "yeni_kapsam_ogeleri[0]: 'ac_ref' is a required property"),
        ([_yeni_oge(fazla=1)], "yeni_kapsam_ogeleri[0]: Additional properties"),
        ([_yeni_oge(kaynak="manuel")], "yeni_kapsam_ogeleri[0]: Additional properties"),
        (["EG-1"], "yeni_kapsam_ogeleri[0]: 'EG-1' is not of type 'object'"),
        ([_yeni_oge(id=f"EG-{i}") for i in range(1, 7)], "yeni_kapsam_ogeleri: en çok 5"),
    ],
)
def test_yeni_kapsam_ogesi_422(api: TestClient, hazir: dict, ogeler: list, beklenen: str) -> None:
    r = _ekle(api, hazir["rid"], ELLE_EG, yeni_kapsam_ogeleri=ogeler)
    assert r.status_code == 422, r.text
    govde = r.json()
    assert govde["kod"] == "case_gecersiz" and govde["detail"]
    assert any(h.startswith(beklenen) for h in govde["hatalar"]), govde["hatalar"]
    assert {o["id"] for o in _ozet_ogeleri(hazir["rid"])} == {"UC-MF"}
    with session_scope() as s:
        assert s.scalar(select(func.count()).where(TestCase.kanal == "manuel")) == 0


def test_ozetsiz_uretime_kapsam_ogesi_eklenemez(api: TestClient, hazir: dict) -> None:
    rid = hazir["rid"]
    with session_scope() as s:
        s.scalars(select(CaseUretim).where(CaseUretim.requirement_id == rid)).one().ozet = {}
    r = _ekle(api, rid, ELLE_EG, yeni_kapsam_ogeleri=[_yeni_oge()])
    assert r.status_code == 422 and "kayıtlı özeti yok" in r.json()["hatalar"][0], r.text
    assert api.get(f"/requirements/{rid}/case-summary").json()["kayit_ozeti"] is None
    # Özetsiz üretimde kapsam öğesi denetimi yok: öğesiz kayıt geçer.
    assert _ekle(api, rid, ELLE_EG).status_code == 201


def test_yardim_ile_serilestirmede(api: TestClient, hazir: dict) -> None:
    rid, testci = hazir["rid"], hazir["testci"]
    yardim = _yardim_cagrisi(rid, testci.kullanici_adi, maliyet=0.02)
    r = _ekle(api, rid, case_icerik(title="Elle: yardımlı", ref="AC2"), yardim_call_id=str(yardim))
    assert r.status_code == 201 and r.json()["yardim_ile"] is True, r.text
    r2 = _ekle(api, rid, case_icerik(title="Elle: yardımsız", ref="AC2"))
    assert r2.json()["yardim_ile"] is False
    durum = {c["id"]: c for c in latest_cases(api, rid)}
    assert durum[r.json()["id"]]["yardim_ile"] is True
    # Kartta yardım çağrısının kendi maliyeti (bölünmez); AI case'i yardım çağrısı değil.
    assert durum[r.json()["id"]]["maliyet_usd"] == 0.02
    assert not any(c["yardim_ile"] for c in durum.values() if c["kanal"] == "portal")


# ------------------------------------------------------------------ test verisi kuralları


@pytest.fixture
def katalog(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> int:
    from tests.unit.features.testveri.conftest import DEMO_PAROLA, seed_sorgu
    from tp_core.features.testveri import service as testveri

    monkeypatch.setenv(testveri.DEMO_PAROLA_SIRRI, DEMO_PAROLA)
    with session_scope() as s:
        return testveri.tohumla(s, seed_sorgu)


PAROLA_ATFI = "{veri:ortak.demo_parola}"
BAYI1_ATFI = "{veri:bayi.bayi1.kullanici_adi}"
URUN_ADI = "Portakal Gazozu 1L"


def _adim_verisi(veri: str, title: str = "Elle: veri") -> dict[str, Any]:
    icerik = case_icerik(title=title, ref="AC2")
    icerik["steps"][1]["data"] = veri
    return icerik


@pytest.mark.parametrize(
    ("veri", "beklenen"),
    [
        ("{veri:bayi.yok.ad}", "test_data: katalogda olmayan anahtar: bayi.yok.ad"),
        ("bayi1 / •••", "Gizli değer maskeli görünüyor"),
        ("bayi1 / Demo123!x", "Gizli değer düz yazılmış ve atfa çevrilemedi"),
    ],
)
def test_test_verisi_kurallari_422(
    api: TestClient, hazir: dict, engine: Engine, katalog: int, veri: str, beklenen: str
) -> None:
    r = _ekle(api, hazir["rid"], _adim_verisi(veri))
    assert r.status_code == 422, r.text
    assert r.json()["kod"] == "case_gecersiz"
    assert any(h.startswith(beklenen) for h in r.json()["hatalar"]), r.json()
    # Atfa çevrilemeyen düz gizli değerin reddi ayrı işlemde denetlenir (frene sayılır).
    izler = _denetim(engine, "testveri.gizli_duzeltme")
    assert len(izler) == (1 if "Demo123!x" in veri else 0)


def test_duz_gizli_deger_atfa_cevrilir_ve_kayitla_denetlenir(
    api: TestClient, hazir: dict, engine: Engine, katalog: int
) -> None:
    r = _ekle(api, hazir["rid"], _adim_verisi("bayi1 / Demo123!"))
    assert r.status_code == 201, r.text
    with session_scope() as s:
        tc = _tc(s, uuid.UUID(r.json()["id"]))
        # Gizli değer atfa (denetimli), katalogdaki düz değer de atfa (013 K9; denetimsiz).
        assert tc.icerik["steps"][1]["data"] == f"{BAYI1_ATFI} / {PAROLA_ATFI}"
        assert "Demo123!" not in str(tc.icerik)
    [(aktor, nesne, ozet)] = _denetim(engine, "testveri.gizli_duzeltme")
    assert aktor == hazir["testci"].kullanici_adi and nesne == f"test_case:{r.json()['id']}"
    assert ozet["anahtar"] == ["ortak.demo_parola"]
    # Katalogdaki atıf doğrudan kabul edilir (dönüşüm yok, iz yok).
    r = _ekle(api, hazir["rid"], _adim_verisi(f"bayi2 / {PAROLA_ATFI}", "Elle: atıflı"))
    assert r.status_code == 201, r.text
    assert len(_denetim(engine, "testveri.gizli_duzeltme")) == 1


def test_409_ile_biten_kayitta_gizli_duzeltme_izi_kalmaz(
    api: TestClient, hazir: dict, engine: Engine, katalog: int
) -> None:
    """Güvenlik review K4: tekrar (409) ile biten kayıt dönüşüm denetim kaydı bırakmaz."""
    icerik = _adim_verisi("bayi1 / Demo123!")
    assert _ekle(api, hazir["rid"], icerik).status_code == 201
    assert len(_denetim(engine, "testveri.gizli_duzeltme")) == 1
    r = _ekle(api, hazir["rid"], icerik)  # atfa çevrilince ilkiyle aynı içerik
    assert r.status_code == 409 and r.json()["kod"] == "ayni_icerik", r.text
    assert len(_denetim(engine, "testveri.gizli_duzeltme")) == 1


# ------------------------------------------------------------------ oracle


def test_gecerli_karar_tablosu_varken_oracle_isi_manuel_nedenle_acilir(
    api: TestClient, hazir: dict, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tp_core.features.oracle import service as oracle_service
    from tp_core.models import Job

    rid = hazir["rid"]
    assert _ekle(api, rid).status_code == 201  # tablo yok: iş açılmaz
    [(_a, _n, ilk)] = _denetim(engine, "case.manual_created")
    assert ilk["oracle_job_id"] is None
    monkeypatch.setattr(oracle_service, "gecerli_tablolar", lambda _s, _r, *_a: ["tablo"])
    r = _ekle(api, rid, case_icerik(title="Elle: tablolu", ref="AC2"))
    assert r.status_code == 201, r.text
    ikinci = _denetim(engine, "case.manual_created")[-1][2]
    with session_scope() as s:
        is_ = s.get(Job, uuid.UUID(ikinci["oracle_job_id"]))
        assert is_ is not None and is_.tur == "oracle.check_requirement"
        assert is_.yuk == {"requirement_id": str(rid), "neden": "manuel"}


# ------------------------------------------------------------------ katalog eşlemesi (013 K9)


def test_duz_katalog_degeri_atfa_cevrilerek_saklanir(
    api: TestClient, hazir: dict, engine: Engine, katalog: int
) -> None:
    """Elle case de AI / IDE case'i gibi katalog eşlemesinden geçer; hash eşlenmiş içerikten."""
    r = _ekle(api, hazir["rid"], _adim_verisi(f"bayi2 sepetine {URUN_ADI}"))
    assert r.status_code == 201, r.text
    with session_scope() as s:
        tc = _tc(s, uuid.UUID(r.json()["id"]))
        veri = tc.icerik["steps"][1]["data"]
        assert veri == "{veri:bayi.bayi2.kullanici_adi} sepetine {veri:urun.p_001.ad}", veri
        assert URUN_ADI not in str(tc.icerik["steps"])
        from tp_core.audit import content_hash

        assert tc.icerik_hash == content_hash(tc.icerik) == r.json()["icerik_hash"]
    # Düz gizli değer yoktu: dönüşüm denetimi yazılmaz (katalog eşlemesi denetimsiz, store_cases).
    assert _denetim(engine, "testveri.gizli_duzeltme") == []


def test_ayni_icerikli_ai_case_varken_duz_katalog_degerli_elle_case_409(
    api: TestClient,
    engine: Engine,
    katalog: int,
    make_user: MakeUser,
    make_requirement: Any,
    fake_gateway: Any,
) -> None:
    """AI case'i katalog atfına çevrilerek saklanır; aynı içeriği düz değerle yazan elle case
    tekrar sayılır (tekrar denetimi eşlenmiş içerikle)."""
    ai = _adim_verisi(f"bayi1 sepetine {URUN_ADI}", "Geçerli bilgilerle giriş")
    ai["acceptance_criteria_refs"] = ["AC1"]
    fake_gateway([text_response(uretim_cikti([ai]))])
    rid = make_requirement()
    login(api, make_user("tester"))
    assert api.post(f"/requirements/{rid}/generate-cases").status_code == 202
    run_jobs(engine)
    with session_scope() as s:
        [tc] = s.scalars(select(TestCase).where(TestCase.requirement_id == rid)).all()
        assert "{veri:urun.p_001.ad}" in tc.icerik["steps"][1]["data"]
        esli_adimlar = [dict(x) for x in tc.icerik["steps"]]
    r = _ekle(api, rid, ai)
    assert r.status_code == 409 and r.json()["kod"] == "ayni_icerik", r.text
    # Eşlenmiş (atıflı) yazım da aynı içeriktir.
    r = _ekle(api, rid, {**ai, "steps": esli_adimlar})
    assert r.status_code == 409 and r.json()["kod"] == "ayni_icerik", r.text
