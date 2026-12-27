"""B26b (E2E 2026-12-24 tur 3): serbest metin case'inde parola atfı `test_data[].value`'da.

Jira case'i (TPD-134 C1) parolayı adım verisinde taşıdığı için geçti; aynı içerikteki serbest
metin case'i (FT #1) parolayı v3 adlandırılmış test verisinde (`test_data[].value`) taşıyordu
(adım veriye adıyla atıf yapar). K22 gizli değeri tüm metin alanlarında atfa çevirir, ama çözüm
(`atif.case_coz`) yalnız adım/ön koşul/beklenen alanlarına bakıyordu:

- doğrulama ajanı atfı ham metin olarak (`{veri:ortak.demo_parola}`) parola alanına yazdı, giriş
  sessizce başarısız oldu;
- kod üretimi denetimi "LoginPage.login girdisi '{veri:ortak.demo_parola}' onaylı case metninde
  yok" diye durdu (denetim `test_data` değerlerini case metni saymıyordu).

Düzeltme: çözüm + atıf toplama `test_data[].value` / `teardown[]`'u kapsar; denetim bu alanları
girdi kaynağı sayar; argümanda kalan çözülmemiş atıf ayrı ve açık bir bulgudur; ajan atıf metnini
yazamaz (araç hatası).
"""

from __future__ import annotations

import copy
from typing import Any

import pytest
from sqlalchemy import Engine

from tests.unit.features.codegen.test_browser import FakeSession
from tests.unit.features.codegen.test_checks import golden_case, golden_mapping, symbols
from tp_core.features.codegen import checks
from tp_core.features.codegen.browser import AgentBrowser, BrowserError
from tp_core.features.testveri import atif, service
from tp_core.models import session_scope

from .conftest import DEMO_PAROLA

PAROLA_ATFI = "{veri:ortak.demo_parola}"


def _serbest_metin_case() -> dict[str, Any]:
    """TPD-1 C1'in serbest metin biçimi: adım parolayı adıyla anar, değer `test_data`'da."""
    case = copy.deepcopy(golden_case(1))
    case["steps"][1]["data"] = "bayi kullanıcısı verisi"
    case["test_data"][0]["value"] = f"bayi1 / {PAROLA_ATFI}"
    return case


# ------------------------------------------------------------------------- saf atıf çözümü


def test_case_coz_test_data_ve_teardown_atiflarini_cozer() -> None:
    case = _serbest_metin_case()
    case["teardown"] = [f"{PAROLA_ATFI} ile oturumu kapat"]
    assert atif.case_atiflari(case) == ["ortak.demo_parola"]
    cozulmus = atif.case_coz(case, {"ortak.demo_parola": DEMO_PAROLA})
    assert cozulmus["test_data"][0]["value"] == f"bayi1 / {DEMO_PAROLA}"
    assert cozulmus["teardown"] == [f"{DEMO_PAROLA} ile oturumu kapat"]
    # Diğer test verisi alanları ve kayıtları olduğu gibi kalır.
    assert cozulmus["test_data"][0]["name"] == case["test_data"][0]["name"]
    assert cozulmus["test_data"][1] == case["test_data"][1]
    # Bilinmeyen anahtar test verisinde de yakalanır (elle kayıt / düzeltme 422; kod üretimi engel).
    case["test_data"][1]["value"] = "{veri:ortak.yok}"
    assert atif.bilinmeyen_atiflar(case, ["ortak.demo_parola"]) == ["ortak.yok"]
    with pytest.raises(KeyError):
        atif.case_coz(case, {"ortak.demo_parola": DEMO_PAROLA})


def test_case_esle_test_data_alanina_genisletilmedi() -> None:
    """Eşleme (saklanan içerik/hash) değişmez; yalnız çözüm genişledi. Değişmez korunur."""
    case = copy.deepcopy(golden_case(1))
    kat = {"bayi.bayi1.kullanici_adi": "bayi1"}
    esli = atif.case_esle(case, kat)
    assert esli["test_data"] == case["test_data"]
    assert atif.case_coz(esli, kat) == case


# ------------------------------------------------------------------------- servis (DB)


def test_servis_case_coz_gizli_test_verisini_cozer(engine: Engine, katalog: int) -> None:
    case = _serbest_metin_case()
    with session_scope() as s:
        cozulmus, iz = service.case_coz(s, case)
    assert cozulmus["test_data"][0]["value"] == f"bayi1 / {DEMO_PAROLA}"
    assert PAROLA_ATFI not in str(cozulmus)
    assert set(iz) == {"ortak.demo_parola"}  # veri izi (K10 uyarısı) test verisini de izler


# ------------------------------------------------------------------------- kod üretimi denetimi


def test_serbest_metin_case_test_verisindeki_parola_girdi_kaynagidir() -> None:
    """Çözülmüş serbest metin case'inde `login("bayi1", "<parola>")` kaynaklıdır (Jira ile aynı)."""
    case = atif.case_coz(_serbest_metin_case(), {"ortak.demo_parola": DEMO_PAROLA})
    sonuc = checks.check_mapping(golden_mapping(1), case, symbols())
    assert sonuc.ok, sonuc.ozet()


def test_test_verisi_beklenen_deger_kaynagi_sayilmaz() -> None:
    case = atif.case_coz(_serbest_metin_case(), {"ortak.demo_parola": DEMO_PAROLA})
    m = copy.deepcopy(golden_mapping(1))
    m["expects"] = [{"po": "LoginPage", "method": "expectLoginError", "args": [DEMO_PAROLA]}]
    assert checks.check_mapping(m, case, symbols()).engel_turu == "unsourced_value"


def test_cozulmemis_atif_argumani_acik_bulgudur() -> None:
    case = atif.case_coz(_serbest_metin_case(), {"ortak.demo_parola": DEMO_PAROLA})
    m = copy.deepcopy(golden_mapping(1))
    m["step_mapping"][1]["args"] = ["bayi1", PAROLA_ATFI]
    sonuc = checks.check_mapping(m, case, symbols())
    assert sonuc.engel_turu == "unsourced_value"
    assert f"çözülmemiş test verisi atfı içeriyor ({PAROLA_ATFI})" in sonuc.ozet()
    # Atfın case metninde ham durması onu kaynaklı yapmaz (şablon atfı literal basardı).
    sonuc = checks.check_mapping(m, _serbest_metin_case(), symbols())
    assert "çözülmemiş test verisi atfı" in sonuc.ozet()


# ------------------------------------------------------------------------- doğrulama ajanı


def test_ajan_atif_metnini_yazamaz() -> None:
    s = FakeSession()
    agent = AgentBrowser(s)
    with pytest.raises(BrowserError, match="çözülmemiş test verisi atfı"):
        agent("browser_type", {"element": "Parola", "target": "#p", "text": PAROLA_ATFI})
    with pytest.raises(BrowserError):
        agent("browser_type", {"element": "Not", "target": "#n", "text": f"x {PAROLA_ATFI}"})
    assert s.calls == []  # sayfaya hiçbir şey yazılmadı
    # Gerçek (çözülmüş) değer yazılır; kayıtta maskelenir.
    agent("browser_type", {"element": "Parola", "target": "#p", "text": DEMO_PAROLA})
    assert s.calls[0][1]["text"] == DEMO_PAROLA
    assert DEMO_PAROLA not in agent.redact(f"yazıldı: {DEMO_PAROLA}")
