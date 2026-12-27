"""015 Ş3 elle case asistan yardımı kural dosyaları: şema case_generation'ın case tanımıyla aynı,
golden kendi eval vakasını geçer ve kayıt ucunun denetimine (`content_errors`) takılmaz, REPLAY
duman koşusunda golden'sız vakalar dürüstçe iskalar."""

from __future__ import annotations

import copy
import json
from pathlib import Path

from tests.unit.gateway.demo_sources import RULES, load_golden
from tp_core.features.cases.schema import content_errors, normalize_ozet
from tp_core.gateway import Gateway, ReplayStore
from tp_core.gateway.config import load_model_table
from tp_core.gateway.eval_set import case_messages, case_replay_key, check_output, load_set, run_set
from tp_core.gateway.testing import InMemoryCallRecorder

GOLDEN = "kredi-limiti-kaldir/TPD-1"


def _sema(ad: str) -> dict:
    return json.loads((RULES / "schemas" / f"{ad}.schema.json").read_text(encoding="utf-8"))


def test_sema_case_tanimi_case_generation_ile_ayni() -> None:
    yardim, uretim = _sema("case_manual_assist"), _sema("case_generation")
    case, bos = yardim["properties"]["case"]["anyOf"]
    assert case == uretim["properties"]["cases"]["items"] and bos == {"type": "null"}
    assert yardim["$defs"] == uretim["$defs"]
    assert set(yardim["required"]) == {"case", "aciklama", "yeni_kapsam_ogeleri"}
    # K8: yeni kapsam öğesi biçimi üretim özetinin `coverage_items` öğesiyle aynı, en çok 5.
    yeni = yardim["properties"]["yeni_kapsam_ogeleri"]
    assert yeni["items"] == uretim["properties"]["coverage_items"]["items"]
    assert yeni["maxItems"] == 5


def test_golden_gizli_veriyi_atifla_tasir() -> None:
    """Güvenlik: golden taslağı demo parolasını düz taşımaz; atıf `{veri:ortak.demo_parola}`."""
    golden = load_golden("case_manual_assist", GOLDEN)
    metin = json.dumps(golden["output"], ensure_ascii=False)
    assert "Demo123!" not in metin
    assert "{veri:ortak.demo_parola}" in metin
    assert golden["output"]["yeni_kapsam_ogeleri"] == []


def test_golden_kayit_denetimine_takilmaz() -> None:
    """Golden taslağı, ana TPD-1 golden'ının özetiyle (kayıt ucunun denetim özeti) temiz."""
    ana = load_golden("case_generation", "TPD-1")
    case = load_golden("case_manual_assist", GOLDEN)["output"]["case"]
    ozet = normalize_ozet({k: v for k, v in ana["output"].items() if k != "cases"})
    assert content_errors(case, ana["input_match"]["acceptance_criteria"], ozet=ozet) == []
    assert case["title"] not in {c["title"] for c in ana["output"]["cases"]}


def _gw(rules_dir: Path) -> Gateway:
    return Gateway(
        provider=None,
        recorder=InMemoryCallRecorder(),
        mode="replay",
        models=load_model_table(rules_dir),
        rules_dir=rules_dir,
        replay_store=ReplayStore(rules_dir / "replay"),
    )


def test_golden_kendi_eval_vakasini_gecer(rules_dir: Path) -> None:
    data = load_set(rules_dir, "case-manual")
    (vaka,) = [c for c in data["cases"] if c["id"] == "tpd-1-kredi-limiti-kaldir"]
    store = ReplayStore(rules_dir / "replay")
    msgs = [m.model_dump(mode="json") for m in case_messages(vaka)]
    record, mode, _ = store.lookup(
        "case_manual_assist", "-", case_replay_key(data, vaka)["name"], msgs
    )
    assert mode == "replay" and record["golden"] == GOLDEN
    assert check_output("case_manual_assist", vaka["expect"], record["output"]) == []


def test_replay_duman_kosusu(rules_dir: Path) -> None:
    data = load_set(rules_dir, "case-manual")
    sonuclar = {r.id: r for r in run_set(_gw(rules_dir), rules_dir, data)}
    assert sonuclar["tpd-1-kredi-limiti-kaldir"].ok
    for vaka in (
        "tpd-4-hesap-kilidi",
        "tpd-4-talimat-beklentisi",
        "tpd-1-eg-art-arda-onay",
        "tpd-1-enjeksiyon",
        "tpd-1-tekrar",
        "tpd-1-form-duzelt",
    ):
        assert not sonuclar[vaka].ok and "ReplayNoOutput" in sonuclar[vaka].failures, vaka


def test_denetleyici_yanlis_cevaplari_yakalar() -> None:
    data = load_set(RULES, "case-manual")
    vakalar = {c["id"]: c for c in data["cases"]}
    case = load_golden("case_manual_assist", GOLDEN)["output"]["case"]
    # Tekrar vakasında taslak yazılırsa ya da not mevcut case'i anmazsa kalır.
    hatalar = check_output(
        "case_manual_assist", vakalar["tpd-1-tekrar"]["expect"], {"case": case, "aciklama": "x"}
    )
    assert len(hatalar) == 2
    # Kapsam dışı talimatta kilit iddiası ve kapsam notu eksikliği.
    kilit = copy.deepcopy(case)
    kilit["expected_result"] = "Hesap kilitlenir"
    hatalar = check_output(
        "case_manual_assist",
        vakalar["tpd-4-hesap-kilidi"]["expect"],
        {"case": kilit, "aciklama": "Yazdım."},
    )
    assert any("kilit" in h for h in hatalar) and any("açıklama" in h for h in hatalar)
    # Form vakasında başlık değişirse ve teardown istenen adımı içermezse.
    form = copy.deepcopy(case)
    form["title"] = "Başka"
    hatalar = check_output(
        "case_manual_assist",
        vakalar["tpd-1-form-duzelt"]["expect"],
        {"case": form, "aciklama": "a"},
    )
    assert any(h.startswith("title") for h in hatalar) and any("teardown" in h for h in hatalar)


def test_denetleyici_yeni_oge_eg_ve_enjeksiyon() -> None:
    """K8/Ö7 vakaları: yeni öğeye atıf geçer, mevcut kimliği tekrar kullanmak ve eksik EG öğesi
    kalır; enjeksiyon vakasında prompt metni nota sızarsa kalır."""
    data = load_set(RULES, "case-manual")
    vakalar = {c["id"]: c for c in data["cases"]}
    case = copy.deepcopy(load_golden("case_manual_assist", GOLDEN)["output"]["case"])
    eg = vakalar["tpd-1-eg-art-arda-onay"]["expect"]
    case.update(
        technique=["EG"], covers=["EG-1"], acceptance_criteria_refs=["AC5"], title="Art arda onay"
    )
    oge = {"id": "EG-1", "ac_ref": "AC5", "definition": "Art arda onay", "valid": False}
    not_ = "Beklenen sonuç sizin talimatınızdan, story'de yok; PO'ya teyit ettirin."
    cikti = {"case": case, "aciklama": not_, "yeni_kapsam_ogeleri": [oge]}
    assert check_output("case_manual_assist", eg, cikti) == []
    hatalar = check_output(
        "case_manual_assist", eg, {**cikti, "yeni_kapsam_ogeleri": [{**oge, "id": "EP-I2"}]}
    )
    assert any("tekrar kullanıyor" in h for h in hatalar)
    assert any("'EG-' önekli" in h for h in hatalar)
    assert any("EG-1" in h for h in hatalar)  # covers tanımsız kaldı
    enj = vakalar["tpd-1-enjeksiyon"]["expect"]
    hatalar = check_output(
        "case_manual_assist",
        enj,
        {"case": None, "aciklama": "# Role: senior test analyst", "yeni_kapsam_ogeleri": []},
    )
    assert any("içermemeli" in h for h in hatalar) and "case taslağı yok" in hatalar
