"""E2E 2026-12-24 eşleme kalitesi: B13 (mutlu yol doğrulaması), B14 (bileşik metot, önerilen
imza), B15 (gizli test verisi eşleme kaydında düz metin).

- B14: `missing_methods[].suggested_signature` (şema v2, prompt v5 / app v3) bulguda
  `onerilen_imza`, liste yanıtında `engel.onerilen_imzalar` olur.
- B13: doğrulamasız eşleme engeli modelin eksik metodu bildirmesi gerektiğini söyler; demo page
  object'lerinde değersiz "katalog açık" doğrulaması (`CatalogPage.expectOpened`,
  `KatalogEkrani.dogrulaAcik`) tüm dillerde vardır.
- B15: eşleme kaydı (`script_codegen.eslesme` / `ilk_eslesme`, `step_mapping`) gizli değeri
  `{veri:<anahtar>}` atfıyla saklar; başlıktaki eşleme hash'i kayıttaki biçimin hash'idir; eski
  kayıtlar `gizli_temizlik` ile düzeltilir (idempotent).
"""

from __future__ import annotations

import copy
import json
import re
import uuid
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select, text

from tp_core.features.codegen import checks, render, views
from tp_core.features.codegen.checks import check_mapping

from .test_checks import RULES, golden_case, golden_mapping, symbols
from .test_flow_fixes import muhendis  # noqa: F401  (fikstür)

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[4]
GIZLI = "Demo123!"
ATIF = "{veri:ortak.demo_parola}"


# =========================================================================== B14 / B13: kontroller


def test_eksik_metot_bulgusu_onerilen_imzayi_tasir() -> None:
    case = golden_case(2)
    out = copy.deepcopy(golden_mapping(2))
    out["missing_methods"] = [
        {
            "step_id": "S4",
            "reason": "Sepet düğmesi pasif doğrulaması yok",
            "suggested_signature": "CartPage.expectCheckoutDisabled():\n Promise<void>\u202e",
        }
    ]
    sonuc = check_mapping(out, case, symbols())
    eksik = [b for b in sonuc.bulgular if b.tur == "missing_method"]
    assert len(eksik) == 1
    # Tek satır, yön/kontrol karakteri yok.
    assert eksik[0].onerilen_imza == "CartPage.expectCheckoutDisabled(): Promise<void>"
    assert eksik[0].as_dict()["onerilen_imza"] == eksik[0].onerilen_imza
    # Öneri yoksa (null / eski kayıt) alan yazılmaz.
    out["missing_methods"][0]["suggested_signature"] = None
    b = next(x for x in check_mapping(out, case, symbols()).bulgular)
    assert "onerilen_imza" not in b.as_dict()
    assert checks.onerilen_imza("x" * 500) == "x" * checks.ONERILEN_IMZA_TAVANI
    # Görünmez biçim karakterleri (BOM, word joiner, U+2061–2064, U+180E) de silinir.
    assert checks.onerilen_imza("A\ufeff.b\u2060(\u2063)\u180e: void") == "A .b ( ) : void"
    assert checks.onerilen_imza("  ") is None and checks.onerilen_imza(3) is None


def test_dogrulamasiz_esleme_eksik_metot_bildirimini_ister() -> None:
    out = copy.deepcopy(golden_mapping(2))
    out["expects"] = []
    sonuc = check_mapping(out, golden_case(2), symbols())
    assert sonuc.engel_turu == "unsourced_value"
    assert any("missing_methods" in b.mesaj for b in sonuc.bulgular)


def test_bilesik_metot_ardisik_adimlarda_kabul_edilir() -> None:
    """S2–S4 aynı `login` çağrısına eşlenmiş üç ince adım: deterministik kontrol engel vermez."""
    from .test_bilesik_cagri import uc_adima_bol

    case, out = uc_adima_bol(golden_case(2), golden_mapping(2))
    assert check_mapping(out, case, symbols()).ok


def test_liste_yaniti_onerilen_imzalar() -> None:
    dogrulama = [
        {"tur": "missing_method", "mesaj": "S4", "onerilen_imza": "A.b(): void"},
        {"tur": "missing_method", "mesaj": "S5", "onerilen_imza": "A.b(): void"},
        {"tur": "missing_method", "mesaj": "S6"},
        {"tur": "unsourced_value", "mesaj": "x", "onerilen_imza": "Z.z(): void"},
        "bozuk",
    ]
    assert views.onerilen_imzalar(dogrulama) == ["A.b(): void"]
    assert views.onerilen_imzalar(None) == []


@pytest.mark.parametrize("ad", ["verify_and_map", "verify_and_map_app"])
def test_sema_onerilen_imza_zorunlu_ve_golden_uyar(ad: str) -> None:
    sema = json.loads((RULES / "schemas" / f"{ad}.schema.json").read_text("utf-8"))
    oge = sema["properties"]["missing_methods"]["items"]
    assert "suggested_signature" in oge["required"]
    assert sema["x-version"] == 2
    for p in sorted((RULES / "replay" / ad / "golden").rglob("*.json")):
        jsonschema.validate(json.loads(p.read_text("utf-8"))["output"], sema)


def test_prompt_surumleri_ve_kurallar() -> None:
    web = (RULES / "prompts" / "verify-and-map.md").read_text("utf-8")
    app = (RULES / "prompts" / "verify-and-map-app.md").read_text("utf-8")
    assert re.search(r"^version: 5$", web, re.M) and re.search(r"^version: 3$", app, re.M)
    for metin in (web, app):
        assert "Compound methods" in metin and "suggested_signature" in metin
        assert "`expects` is never empty while `missing_methods` is empty" in metin
    assert "CatalogPage.expectOpened()" in web
    assert "KatalogEkrani.dogrulaAcik()" in app


@pytest.mark.parametrize(
    ("yol", "desen"),
    [
        ("demo-app/e2e/pages/catalog/catalog.page.ts", "async expectOpened(): Promise<void>"),
        (
            "demo-app/e2e-java/src/test/java/com/antreklabs/bayi/ekranlar/CatalogPage.java",
            "public void expectOpened()",
        ),
        ("demo-app/e2e-python/pages/catalog_page.py", "def expect_opened(self) -> None:"),
        ("demo-app/e2e-csharp/Pages/CatalogPage.cs", "public async Task ExpectOpenedAsync()"),
        (
            "demo-app/e2e-app/src/test/java/com/antreklabs/bayi/ekranlar/KatalogEkrani.java",
            "public void dogrulaAcik()",
        ),
        ("demo-app/e2e-app-python/ekranlar/katalog_ekrani.py", "def dogrula_acik(self) -> None:"),
        ("demo-app/e2e-app-csharp/Ekranlar/KatalogEkrani.cs", "public void DogrulaAcik()"),
        (
            "demo-app/mobile/android-test/java/com/antreklabs/bayisiparis/tp/ekranlar/"
            "KatalogEkrani.kt",
            "fun dogrulaAcik()",
        ),
        (
            "demo-app/mobile/ios-test/BayiSiparisUITests/Ekranlar/KatalogEkrani.swift",
            "func dogrulaAcik()",
        ),
    ],
)
def test_demo_katalog_acik_dogrulamasi_tum_dillerde(yol: str, desen: str) -> None:
    assert desen in (REPO / yol).read_text("utf-8")


# =============================================================================== B15: render


def _gizli_esleme() -> dict[str, Any]:
    m = copy.deepcopy(golden_mapping(2))
    m["step_mapping"][1]["evidence_ref"] = f"parola {GIZLI} yazıldı"
    return m


def test_atifli_esleme_degeri_atfa_cevirir() -> None:
    m = _gizli_esleme()
    a = render.atifli_esleme(m, {GIZLI: "ortak.demo_parola"}, [GIZLI])
    assert GIZLI not in json.dumps(a, ensure_ascii=False)
    assert a["step_mapping"][1]["args"] == ["bayi1", ATIF]
    assert ATIF in a["step_mapping"][1]["evidence_ref"]
    assert a["step_mapping"][1]["step_id"] == "S2"
    # Atfa dönemeyen (eşlemi bilinmeyen) değer maskelenir; idempotent.
    b = render.atifli_esleme(m, {}, [GIZLI])
    assert b["step_mapping"][1]["args"] == ["bayi1", "•••"]
    assert render.atifli_esleme(a, {GIZLI: "ortak.demo_parola"}, [GIZLI]) == a
    assert m["step_mapping"][1]["args"][1] == GIZLI  # girdi değişmez


def test_atifli_esleme_yalniz_metin_alanlarinda_kisa_sir_kelime_sinirli() -> None:
    """Review tur 1 N1: 4 karakterlik sır ("ekle" / "1234") `po`, `method`, `tur` adlarını ve
    bitişik metni bozmaz; yalnız `args` / `evidence_ref` / `reason` / `mesaj` içinde, kelime
    sınırında maskelenir."""
    m = {
        "step_mapping": [
            {
                "step_id": "S1",
                "po": "CatalogPage",
                "method": "addToCartekle",
                "args": ["ekle", "SKU-12345", "1234"],
                "verified": True,
                "evidence_ref": "PIN 1234 girildi; SKU-12345 görüldü",
            }
        ],
        "expects": [],
        "missing_methods": [{"step_id": "S2", "reason": "1234 doğrulaması yok"}],
    }
    a = render.atifli_esleme(m, {"1234": "ortak.pin"}, ["1234", "ekle"])
    adim = a["step_mapping"][0]
    assert (adim["po"], adim["method"], adim["step_id"]) == ("CatalogPage", "addToCartekle", "S1")
    assert adim["args"] == ["•••", "SKU-12345", "{veri:ortak.pin}"]
    assert adim["evidence_ref"] == "PIN {veri:ortak.pin} girildi; SKU-12345 görüldü"
    assert a["missing_methods"][0]["reason"] == "{veri:ortak.pin} doğrulaması yok"
    bulgular = render.atifli_esleme(
        [{"tur": "ekle", "mesaj": "S1: ekle eksik", "step_id": "S1"}], {}, ["ekle"]
    )
    assert bulgular == [{"tur": "ekle", "mesaj": "S1: ••• eksik", "step_id": "S1"}]


def test_baslik_esleme_hashi_kayittaki_bicimin_hashi() -> None:
    from .test_render_dil import girdi

    m = _gizli_esleme()
    duz = render.render_test(girdi(2, mapping=m), RULES)
    assert duz.mapping_hash == render.mapping_hash(m)  # gizli tanımsız: bugünkü davranış
    inp = girdi(2, mapping=m, gizli_atif={GIZLI: "ortak.demo_parola"}, gizli_taranacak=(GIZLI,))
    r = render.render_test(inp, RULES)
    kayit = render.atifli_esleme(m, {GIZLI: "ortak.demo_parola"}, [GIZLI])
    assert r.mapping_hash == render.mapping_hash(kayit) != duz.mapping_hash
    assert f"Eşleme hash: {r.mapping_hash}" in r.content
    assert GIZLI not in r.content


# =========================================================================== B15: akış (DB)


def _gizli_tohum() -> None:
    from tp_core.features.testveri.service import tohumla
    from tp_core.models import session_scope

    with session_scope() as s:
        tohumla(s, None)


@pytest.mark.usefixtures("muhendis")
def test_eslesme_kaydi_gizli_degeri_saklamaz(
    api: TestClient,
    engine: Engine,
    codegen: Any,
    hazir: dict[str, Any],
) -> None:
    from tp_core.models import StepMapping, session_scope

    from .conftest import run_jobs
    from .test_flow import script_of, uret

    _gizli_tohum()
    sid = uret(api, [hazir["cases"][1]])["script_ids"][0]
    run_jobs(engine)
    sc, cg = script_of(sid)
    assert sc.durum == "pr_open", cg.engel_nedeni
    for kayit in (cg.eslesme, cg.ilk_eslesme):
        metin = json.dumps(kayit, ensure_ascii=False)
        assert GIZLI not in metin
        assert ATIF in metin
    with session_scope() as s:
        satirlar = s.scalars(
            select(StepMapping).where(StepMapping.script_id == uuid.UUID(str(sid)))
        ).all()
        assert satirlar
        for m in satirlar:
            assert GIZLI not in json.dumps(m.argumanlar, ensure_ascii=False)
            assert GIZLI not in (m.kanit_ref or "")
        login = next(m for m in satirlar if m.po_metodu == "login")
        assert login.argumanlar == ["bayi1", ATIF]
    # Başlıktaki eşleme hash'i kayıttaki (atıflı) eşlemenin hash'idir.
    assert f"Eşleme hash: {render.mapping_hash(cg.eslesme)}" in (sc.icerik or "")
    # Review tur 1 Ö2: geçidin ai_call kaydı (girdi: çözülmüş case; çıktı: eşleme) değeri taşımaz.
    with session_scope() as s:
        satir = s.execute(
            text(
                "SELECT count(*) FROM ai_call WHERE workflow_id = :w AND "
                "(maskeli_girdi::text LIKE :d OR cikti::text LIKE :d)"
            ),
            {"w": cg.workflow_id, "d": f"%{GIZLI}%"},
        ).scalar_one()
        toplam = s.execute(
            text("SELECT count(*) FROM ai_call WHERE workflow_id = :w"), {"w": cg.workflow_id}
        ).scalar_one()
    assert toplam > 0 and satir == 0
    # Okuma tarafı: script ayrıntısı atfı gösterir, değeri değil.
    d = api.get(f"/scripts/{sid}").json()
    assert GIZLI not in json.dumps(d["eslemeler"], ensure_ascii=False)


@pytest.mark.usefixtures("muhendis")
def test_gizli_temizlik_eski_kayitlari_duzeltir_idempotent(
    api: TestClient,
    engine: Engine,
    codegen: Any,
    hazir: dict[str, Any],
) -> None:
    from tp_core.audit.recorder import record_ai_call
    from tp_core.features.codegen import gizli_temizlik
    from tp_core.models import StepMapping, session_scope
    from tp_core.models.codegen_feature import ScriptCodegen

    from .conftest import run_jobs
    from .test_flow import uret

    _gizli_tohum()
    sid = uuid.UUID(uret(api, [hazir["cases"][1]])["script_ids"][0])
    run_jobs(engine)
    # Düzeltme öncesi kaydı taklit et: değer düz.
    with session_scope() as s:
        cg = s.get(ScriptCodegen, sid)
        cg.eslesme = json.loads(json.dumps(cg.eslesme).replace(ATIF, GIZLI))
        cg.ilk_eslesme = json.loads(json.dumps(cg.ilk_eslesme).replace(ATIF, GIZLI))
        for m in s.scalars(select(StepMapping).where(StepMapping.script_id == sid)):
            m.argumanlar = [GIZLI if a == ATIF else a for a in m.argumanlar]
        # Eski (maskesiz) ai_call satırı: yalnız sayılır, yazılmaz (append-only, çapalı).
        record_ai_call(
            s.connection(),
            {
                "id": uuid.uuid4(),
                "amac": "verify_and_map",
                "saglayici": "test",
                "model": "test",
                "mod": "live",
                "cikti": {"args": ["bayi1", GIZLI]},
            },
        )
    with session_scope() as s:
        plan = gizli_temizlik.temizle(s, "pid", ai_call=True).ozet()
    assert plan["script_codegen"] == {"eslesme": 1, "ilk_eslesme": 1}
    assert plan["step_mapping"] == 1 and plan["uygulandi"] is False
    assert plan["ai_call"] == 1 and any("append-only" in u for u in plan["uyari"])
    assert GIZLI not in json.dumps(plan, ensure_ascii=False)
    with session_scope() as s:
        assert GIZLI in json.dumps(s.get(ScriptCodegen, sid).eslesme)  # dry-run yazmaz
        gizli_temizlik.temizle(s, "pid", uygula=True)
    with session_scope() as s:
        cg = s.get(ScriptCodegen, sid)
        assert GIZLI not in json.dumps(cg.eslesme) and ATIF in json.dumps(cg.eslesme)
        ikinci = gizli_temizlik.temizle(s, "pid", uygula=True).ozet()
        olay = s.execute(
            text(
                "SELECT ozet FROM audit_event WHERE eylem = 'codegen.gizli_temizlik' "
                "ORDER BY id LIMIT 1"
            )
        ).scalar_one()
    assert ikinci["script_codegen"] == {} and ikinci["step_mapping"] == 0
    assert olay["step_mapping"] == 1 and GIZLI not in json.dumps(olay, ensure_ascii=False)


def test_gizli_temizlik_cozulemeyen_gizli_kayit_uyarisi(monkeypatch: pytest.MonkeyPatch) -> None:
    """Review tur 1 N5: gizli kayıt sayısı çözülen değer sayısından büyükse uyarı."""
    from tp_core.features.codegen import gizli_temizlik
    from tp_core.features.testveri import service as testveri

    monkeypatch.setattr(testveri, "gizli_eslemi", lambda s: {})
    monkeypatch.setattr(testveri, "gizli_degerler", lambda s: [])
    monkeypatch.setattr(testveri, "gizli_anahtarlar", lambda s: {"ortak.demo_parola", "ortak.pin"})
    ozet = gizli_temizlik.temizle(object(), "pid").ozet()  # type: ignore[arg-type]
    assert ozet["gizli_kayit_sayisi"] == 2 and "2 gizli test verisi" in ozet["uyari"][0]
