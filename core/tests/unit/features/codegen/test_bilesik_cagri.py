"""B24 (E2E 2026-12-24): bileşik metoda eşlenen ardışık adımlar metodu bir kez çağırır.

PR #85: S2 (kullanıcı adı gir), S3 (parola gir), S4 (Giriş yap) üçü de `LoginPage.login(u, p)`'ye
eşlendi; şablon her adım için ayrı satır bastı (3 kez giriş). Kural (`render.adim_gruplari`):
ardışık adımlar aynı çağrıya (po + metot + argümanlar) eşlenmişse çağrı bir kez basılır, etiket
`S2–S4 — …` olur. Eylem + veri metni aynı olan adımlar (bilinçli tekrar) iki kez basılır. Kural
tüm hedef dillerde aynıdır; eşleme hash'i ham eşlemeden hesaplanır.
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any

import pytest

from tp_core.features.codegen import render

from .test_checks import RULES, golden_case, golden_mapping
from .test_render_dil import girdi as web_girdi
from .test_render_dil import java_web_eslemesi

HERE = Path(__file__).resolve().parent
APP_GOLDEN = json.loads(
    (RULES / "replay/verify_and_map_app/golden/TPD-1-C2-android.json").read_text("utf-8")
)
SEMBOLLER = {
    "ts": json.loads((HERE / "symbols.json").read_text("utf-8")),
    "swift": json.loads((HERE / "symbols-swift.json").read_text("utf-8")),
}
INCE_ADIMLAR = (
    ("Kullanıcı adını gir", "bayi1"),
    ("Parolayı gir", "Demo123!"),
    ("Giriş yap düğmesine bas", None),
)


def _sid_kaydir(sid: str, sinir: int, fark: int) -> str:
    n = int(sid[1:])
    return f"S{n + fark}" if n > sinir else sid


def uc_adima_bol(case: dict[str, Any], mapping: dict[str, Any]) -> tuple[dict, dict]:
    """Case'in S2 (giriş) adımını üç ince adıma böler; eşlemede üçü de aynı giriş çağrısıdır."""
    case, mapping = copy.deepcopy(case), copy.deepcopy(mapping)
    adimlar = []
    for a in case["steps"]:
        if a["id"] == "S2":
            for i, (eylem, veri) in enumerate(INCE_ADIMLAR):
                adimlar.append(
                    {**a, "id": f"S{2 + i}", "action": eylem, "data": veri}
                    if i < 2
                    else {**a, "id": "S4", "action": eylem, "data": veri}
                )
        else:
            adimlar.append({**a, "id": _sid_kaydir(a["id"], 2, 2)})
    case["steps"] = adimlar
    eslemeler = []
    for m in mapping["step_mapping"]:
        if m["step_id"] == "S2":
            eslemeler += [{**m, "step_id": sid} for sid in ("S2", "S3", "S4")]
        else:
            eslemeler.append({**m, "step_id": _sid_kaydir(m["step_id"], 2, 2)})
    mapping["step_mapping"] = eslemeler
    return case, mapping


def _kod_satirlari(icerik: str) -> list[str]:
    """Yorum / başlık dışı satırlar (adım etiketleri ve hash'ler yorumdadır)."""
    out = []
    for s in icerik.splitlines():
        t = s.strip()
        if not t or t.startswith(("//", "#", "*", "/*", "///")):
            continue
        out.append(t)
    return out


def _uret(dil: str, platform: str, case: dict, mapping: dict) -> render.Rendered:
    app = platform != "web"
    if dil == "java" and not app:
        mapping = java_web_eslemesi(mapping)
    inp = web_girdi(2, case=case, mapping=mapping)
    tablo = SEMBOLLER["swift"] if dil == "swift" else None
    referans = None
    if app:
        referans = "swift" if dil == "swift" else "java"
    elif dil in ("csharp", "python"):
        referans = "ts"
        tablo = SEMBOLLER["ts"]
    return render.render_dil(
        inp, dil=dil, platform=platform, rules=RULES, referans_dil=referans, sembol_tablosu=tablo
    )


CIFTLER = [
    ("ts", "web"),
    ("java", "web"),
    ("csharp", "web"),
    ("python", "web"),
    ("java", "android"),
    ("kotlin", "android"),
    ("python", "android"),
    ("csharp", "windows"),
    ("swift", "ios"),
]


@pytest.mark.parametrize(("dil", "platform"), CIFTLER)
def test_ardisik_ayni_cagri_tek_satir(dil: str, platform: str) -> None:
    app = platform != "web"
    kaynak_case = golden_case(2)
    kaynak_esleme = copy.deepcopy(APP_GOLDEN["output"]) if app else golden_mapping(2)
    case, mapping = uc_adima_bol(kaynak_case, kaynak_esleme)
    bolunmus = _uret(dil, platform, case, mapping)
    tek = _uret(dil, platform, kaynak_case, kaynak_esleme)
    # Kod satırları adım bölünmeden önceki (tek giriş adımlı) testle birebir aynı: giriş bir kez.
    assert _kod_satirlari(bolunmus.content) == _kod_satirlari(tek.content)
    # Etiket aralığı ve üç adımın eylemi tek yorumda.
    assert re.search(r"S2–S4 — Kullanıcı adını gir; Parolayı gir; Giriş yap", bolunmus.content)
    # Eşleme hash'i ham eşlemeden (üç satır) hesaplanır: tek adımlı eşlemenin hash'inden farklı.
    ham = java_web_eslemesi(mapping) if (dil, platform) == ("java", "web") else mapping
    assert bolunmus.mapping_hash == render.mapping_hash(ham)
    assert bolunmus.mapping_hash != tek.mapping_hash


def test_bilincli_tekrar_iki_kez_basilir() -> None:
    """Eylem + veri metni aynı iki adım (aynı ürünü iki kez sepete ekle) iki çağrıdır."""
    case = copy.deepcopy(golden_case(2))
    mapping = copy.deepcopy(golden_mapping(2))
    s3 = next(a for a in case["steps"] if a["id"] == "S3")
    case["steps"] = [
        *[a for a in case["steps"] if a["id"] in ("S1", "S2", "S3")],
        {**s3, "id": "S4"},
        *[{**a, "id": "S5"} for a in case["steps"] if a["id"] == "S4"],
    ]
    m3 = next(m for m in mapping["step_mapping"] if m["step_id"] == "S3")
    m4 = next(m for m in mapping["step_mapping"] if m["step_id"] == "S4")
    mapping["step_mapping"] = [
        *[m for m in mapping["step_mapping"] if m["step_id"] in ("S1", "S2", "S3")],
        {**m3, "step_id": "S4"},
        {**m4, "step_id": "S5"},
    ]
    c = render.render_dil(
        web_girdi(2, case=case, mapping=mapping), dil="ts", platform="web", rules=RULES
    ).content
    assert c.count('await catalogPage.addToCart("P-001", 7);') == 2
    assert "S3–S4" not in c


def test_adim_gruplari_kurallari() -> None:
    adimlar = {
        "S1": {"action": "A"},
        "S2": {"action": "B"},
        "S3": {"action": "C"},
        "S4": {"action": "C"},
    }
    m = lambda sid, met, *a: {"step_id": sid, "po": "P", "method": met, "args": list(a)}  # noqa: E731
    gruplar = render.adim_gruplari(
        [m("S1", "x", 1), m("S2", "x", 1), m("S3", "x", 2), m("S4", "x", 2)],
        adimlar,
        (),
        lambda item: (item["method"], tuple(item["args"])),
    )
    # S1–S2 aynı çağrı + farklı eylem → tek; S3 farklı argüman → yeni; S4 aynı eylem → tekrar.
    assert [(g["label"], g["calls"]) for g in gruplar] == [
        ("S1–S2 — A; B", [("x", (1,))]),
        ("S3 — C", [("x", (2,))]),
        ("S4 — C", [("x", (2,))]),
    ]
    # Farklı argümanlı ardışık çağrılar birleşmez.
    gruplar = render.adim_gruplari(
        [m("S1", "x", 1), m("S2", "x", 9)], adimlar, (), lambda item: item["args"]
    )
    assert len(gruplar) == 2


def test_etiket_gizli_degeri_maskeler() -> None:
    adimlar = {"S1": {"action": "Kullanıcı bayi1"}, "S2": {"action": "Parola Gizli123! gir"}}
    m = lambda sid: {"step_id": sid, "po": "P", "method": "login", "args": ["a", "b"]}  # noqa: E731
    g = render.adim_gruplari([m("S1"), m("S2")], adimlar, ("Gizli123!",), lambda i: i)
    assert len(g) == 1
    assert "Gizli123!" not in g[0]["label"]
