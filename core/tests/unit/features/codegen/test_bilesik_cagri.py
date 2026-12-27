"""B24 (E2E 2026-12-24): bileşik metoda eşlenen ardışık adımlar metodu bir kez çağırır.

PR #85: S2 (kullanıcı adı gir), S3 (parola gir), S4 (Giriş yap) üçü de `LoginPage.login(u, p)`'ye
eşlendi; şablon her adım için ayrı satır bastı (3 kez giriş). Kural (`render.adim_gruplari`):
ardışık adımlar aynı çağrıya (po + metot + argümanlar) eşlenmiş ve adımlar argümanları topluyor
(ya da son adım verisiz tetik) ise çağrı bir kez basılır, etiket `S2–S4 — …` olur. Kendi verisiyle
aynı argümanı yineleyen adım (bilinçli tekrar) ayrı çağrıdır. Kural tüm hedef dillerde aynıdır;
eşleme hash'i grupları değil eşleme satırlarını kullanır.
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


def _m(sid: str, met: str, *args: Any) -> dict[str, Any]:
    return {"step_id": sid, "po": "P", "method": met, "args": list(args)}


def _grupla(eslemeler: list[dict[str, Any]], adimlar: dict[str, dict[str, Any]]) -> list:
    g = render.adim_gruplari(eslemeler, adimlar, (), lambda i: (i["method"], tuple(i["args"])))
    return [(x["label"], x["calls"]) for x in g]


def test_tpd134_c4_ince_adimlar_tek_giris() -> None:
    """TPD-134-C4: kullanıcı adı gir (kullanıcı adı), parola gir (parola), Giriş yap'a bas
    (verisiz) → `login(u, p)` TEK çağrı; sonraki ikinci "Giriş yap'a bas" ayrı çağrıdır."""
    adimlar = {
        "S2": {"action": "Kullanıcı adını gir", "data": "bayi1"},
        "S3": {"action": "Parolayı gir", "data": "Demo123!"},
        "S4": {"action": "Giriş yap'a bas", "data": None},
        "S5": {"action": "Giriş yap'a bas", "data": None},
    }
    es = [_m(s, "login", "bayi1", "Demo123!") for s in ("S2", "S3", "S4")]
    assert _grupla(es, adimlar) == [
        (
            "S2–S4 — Kullanıcı adını gir; Parolayı gir; Giriş yap'a bas",
            [("login", ("bayi1", "Demo123!"))],
        )
    ]
    gruplar = _grupla([*es, _m("S5", "login", "bayi1", "Demo123!")], adimlar)
    assert [label.split(" — ")[0] for label, _ in gruplar] == ["S2–S4", "S5"]


def test_farkli_yazilmis_bilincli_tekrar_ayri_kalir() -> None:
    """Kendi verisi olup aynı argümanı yineleyen adım ve tek adımda tamamlanmış çağrıdan sonra
    verisiz tekrar: ikisi de ayrı çağrı (review tur 1 Ö1)."""
    sepet = {
        "S3": {"action": "Sepete ekle", "data": "P-004 × 1"},
        "S4": {"action": "Bir adet daha ekle", "data": "P-004 × 1"},
    }
    es = [_m("S3", "addToCart", "P-004", 1), _m("S4", "addToCart", "P-004", 1)]
    assert len(_grupla(es, sepet)) == 2
    giris = {
        "S2": {"action": "Giriş yap", "data": "bayi1 / Demo123!"},
        "S3": {"action": "Tekrar giriş yap", "data": None},
    }
    es = [_m("S2", "login", "bayi1", "Demo123!"), _m("S3", "login", "bayi1", "Demo123!")]
    assert len(_grupla(es, giris)) == 2
    # Argümansız ardışık çağrılar (toplanacak veri yok) birleşmez.
    bos = {"S1": {"action": "Aç"}, "S2": {"action": "Yine aç"}}
    assert len(_grupla([_m("S1", "goto"), _m("S2", "goto")], bos)) == 2
    # Farklı argümanlı ardışık çağrılar birleşmez.
    iki = {"S1": {"action": "a", "data": "x"}, "S2": {"action": "b", "data": "y"}}
    assert len(_grupla([_m("S1", "f", "x"), _m("S2", "f", "y")], iki)) == 2


def test_aralik_etiketi() -> None:
    assert render._aralik(["S2"]) == "S2"
    assert render._aralik(["S2", "S3", "S4"]) == "S2–S4"
    assert render._aralik(["S2", "S5"]) == "S2, S5"


def test_etiket_gizli_degeri_maskeler() -> None:
    adimlar = {
        "S1": {"action": "Kullanıcı bayi1", "data": "bayi1"},
        "S2": {"action": "Parola Gizli123! gir", "data": "Gizli123!"},
    }
    m = lambda sid: _m(sid, "login", "bayi1", "Gizli123!")  # noqa: E731
    g = render.adim_gruplari([m("S1"), m("S2")], adimlar, ("Gizli123!",), lambda i: i)
    assert len(g) == 1
    assert "Gizli123!" not in g[0]["label"]


# --------------------------------------------------------------------------- B32
# E2E 2026-12-28 Tur 4: serbest metin (v3) FT #1 — S2 kullanıcı adı, S3 parola, S4 Giriş yap üçü
# de `LoginPage.login("bayi1", <parola>)`'ya eşlendi; v3 case değeri adımda değil `test_data`'da
# taşıdığı (adım veriye ADIYLA atıf yaptığı) için B24 kuralı adımların argüman topladığını
# göremedi, giriş üç kez yapıldı.

V3_TEST_VERISI = [
    {"name": "kullanici_adi", "value": "bayi1", "class": None},
    {"name": "parola", "value": "Demo123!", "class": None},
]


def _grupla_v3(
    eslemeler: list[dict[str, Any]], adimlar: dict[str, dict[str, Any]], td: Any = V3_TEST_VERISI
) -> list:
    g = render.adim_gruplari(eslemeler, adimlar, (), lambda i: (i["method"], tuple(i["args"])), td)
    return [(x["label"].split(" — ")[0], x["calls"]) for x in g]


def _login(sid: str) -> dict[str, Any]:
    return {"step_id": sid, "po": "LoginPage", "method": "login", "args": ["bayi1", "Demo123!"]}


def test_b32_v3_adla_atif_tek_giris() -> None:
    """Adım verisi test verisinin adı (`kullanici_adi`, `parola`), S4 verisiz → tek çağrı."""
    adimlar = {
        "S2": {"action": "Kullanıcı adı alanına yaz", "data": "kullanici_adi"},
        "S3": {"action": "Parola alanına yaz", "data": "parola"},
        "S4": {"action": '"Giriş yap" düğmesine tıkla', "data": None},
    }
    es = [_login(s) for s in ("S2", "S3", "S4")]
    assert _grupla_v3(es, adimlar) == [("S2–S4", [("login", ("bayi1", "Demo123!"))])]
    # Sonraki ikinci "Giriş yap" (tetiklenmiş grup) ayrı çağrıdır.
    adimlar["S5"] = dict(adimlar["S4"])
    assert [s for s, _ in _grupla_v3([*es, _login("S5")], adimlar)] == ["S2–S4", "S5"]


def test_b32_v3_eylemde_ad_tek_giris() -> None:
    """Veri boş; eylem test verisinin adını Türkçe ekle anıyor ("kullanıcı adını", "parolayı")."""
    adimlar = {
        "S2": {"action": "Kullanıcı adı alanına kullanıcı adını yaz", "data": None},
        "S3": {"action": "Parola alanına parolayı yaz", "data": ""},
        "S4": {"action": "Giriş yap'a tıkla", "data": None},
    }
    es = [_login(s) for s in ("S2", "S3", "S4")]
    assert [s for s, _ in _grupla_v3(es, adimlar)] == ["S2–S4"]


def test_b32_kaynagi_gorunmeyen_zincir_birlesir() -> None:
    """Hiçbir adım argümanın kaynağını göstermiyor (test verisine çözülemeyen ad): farklı eylemli
    ardışık adımlar tek bileşik çağrıdır."""
    adimlar = {
        "S2": {"action": "Bayi hesabının kimliğini gir", "data": "bayi hesabı"},
        "S3": {"action": "Gizli bilgiyi gir", "data": None},
        "S4": {"action": "Oturumu başlat", "data": None},
    }
    es = [_login(s) for s in ("S2", "S3", "S4")]
    assert [s for s, _ in _grupla_v3(es, adimlar, td=None)] == ["S2–S4"]


def test_b32_ayni_eylem_tekrari_ayri_kalir() -> None:
    """Kilitlenme testi: üç kez aynı eylem ("Hatalı parolayla giriş yap") → üç ayrı çağrı."""
    adimlar = {f"S{i}": {"action": "Hatalı parolayla giriş yap", "data": None} for i in (2, 3, 4)}
    es = [_login(s) for s in ("S2", "S3", "S4")]
    assert len(_grupla_v3(es, adimlar, td=None)) == 3


def test_b32_v3_render_tek_giris() -> None:
    """Uçtan uca (ts): v3 biçimli ince adımlar tek adımlı testle aynı kod satırlarını üretir."""
    kaynak_case, kaynak_esleme = golden_case(2), golden_mapping(2)
    case, mapping = uc_adima_bol(kaynak_case, kaynak_esleme)
    login = next(m for m in mapping["step_mapping"] if m["step_id"] == "S2")
    u, p = login["args"][:2]
    case["test_data"] = [{"name": "kullanici_adi", "value": u}, {"name": "parola", "value": p}]
    for a in case["steps"]:
        if a["id"] == "S2":
            a.update(action="Kullanıcı adı alanına yaz", data="kullanici_adi")
        elif a["id"] == "S3":
            a.update(action="Parola alanına yaz", data="parola")
    bolunmus = _uret("ts", "web", case, mapping)
    tek = _uret("ts", "web", kaynak_case, kaynak_esleme)
    assert _kod_satirlari(bolunmus.content) == _kod_satirlari(tek.content)
    assert "S2–S4 — Kullanıcı adı alanına yaz; Parola alanına yaz" in bolunmus.content


def _denetim(case: dict, mapping: dict) -> list[dict[str, Any]]:
    from tp_core.features.codegen import checks

    from .test_checks import symbols

    return [b.as_dict() for b in checks.check_mapping(mapping, case, symbols()).bulgular]


def _ince_v3(veriler: tuple[Any, Any, Any], eylemler: tuple[str, str, str] | None = None):
    case, mapping = uc_adima_bol(golden_case(2), golden_mapping(2))
    login = next(m for m in mapping["step_mapping"] if m["step_id"] == "S2")
    u, p = login["args"][:2]
    case["test_data"] = [{"name": "kullanici_adi", "value": u}, {"name": "parola", "value": p}]
    for i, a in enumerate(x for x in case["steps"] if x["id"] in ("S2", "S3", "S4")):
        a["data"] = veriler[i]
        if eylemler:
            a["action"] = eylemler[i]
    return case, mapping


def test_b32_denetim_birlesen_kosu_bulgusuz() -> None:
    case, mapping = _ince_v3(("kullanici_adi", "parola", None))
    assert not [b for b in _denetim(case, mapping) if "ardışık" in b["mesaj"]]


def test_b32_denetim_birlesemeyen_bilesik_tekrar_bulgu() -> None:
    """S2 iki argümanı da verdi (çağrı tek adımda tamam); S3/S4 verisiz farklı eylemler →
    şablon birleştiremez, test girişi tekrarlardı → kod üretilmeden açık bulgu."""
    case, mapping = uc_adima_bol(golden_case(2), golden_mapping(2))
    login = next(m for m in mapping["step_mapping"] if m["step_id"] == "S2")
    u, p = login["args"][:2]
    for a in case["steps"]:
        if a["id"] == "S2":
            a.update(action="Giriş bilgilerini gir", data=f"{u} / {p}")
        elif a["id"] == "S3":
            a.update(action="Bilgileri kontrol et", data=None)
    bulgular = [b for b in _denetim(case, mapping) if "ardışık" in b["mesaj"]]
    assert len(bulgular) == 1
    assert bulgular[0]["tur"] == "unverified_step"
    assert bulgular[0]["step_id"] == "S2"
    assert bulgular[0]["mesaj"].startswith(
        "S2–S4: LoginPage.login aynı argümanlarla ardışık 3 adımda tekrar çağrılıyor"
    )


def test_b32_denetim_bilincli_tekrar_bulgusuz() -> None:
    """Kendi verisiyle aynı argümanı yineleyen adım (aynı ürünü iki kez ekle) bulgu değildir."""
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
    assert not [b for b in _denetim(case, mapping) if "ardışık" in b["mesaj"]]
