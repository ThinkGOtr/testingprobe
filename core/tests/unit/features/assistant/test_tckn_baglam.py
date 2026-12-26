"""D-04 (E2E 2026-12-26): bağlamlı TCKN maskelemesi (AP `tckn_spans` ile aynı kural)."""

from __future__ import annotations

import pytest

from tp_core.features.assistant.maskeleme import (
    TCKN_BAGLAM_ONCE,
    mesaj_oturumu,
    tckn_baglaminda,
    zorunlu_maskele,
)
from tp_core.gateway.masking import PiiMasker

GECERSIZ = "12345678901"  # sağlama tutmaz
GECERLI = "10000000146"  # sağlama tutar


def _oturum(enabled: bool = False):
    return mesaj_oturumu(PiiMasker(enabled=enabled, allowlist=frozenset()))


@pytest.mark.parametrize(
    "metin",
    [
        f"TC {GECERSIZ}",
        f"T.C. kimlik numaram {GECERSIZ}",
        f"tckn: {GECERSIZ}",
        f"Kimlik no {GECERSIZ} olan bayi",
        f"KİMLİK NO: {GECERSIZ}",
        f"vatandaşlık numarası {GECERSIZ}",
        f"{GECERSIZ} numaralı TC ile",
        "tc no 123 456 789 01",
    ],
)
@pytest.mark.parametrize("enabled", [False, True])
def test_baglamli_saglamasiz_11_hane_maskelenir(metin: str, enabled: bool) -> None:
    maskeli, bulunan = _oturum(enabled).mask_text(metin)
    assert "<<PII_TCKN_1>>" in maskeli, maskeli
    assert any(b["type"] == "TCKN" for b in bulunan)


@pytest.mark.parametrize(
    "metin",
    [
        f"Sipariş no {GECERSIZ} kargoda",
        f"Fatura {GECERSIZ} ödendi",
        f"etc {GECERSIZ}",
        f"btc cüzdanı {GECERSIZ}",
    ],
)
def test_baglamsiz_11_hane_maskelenmez(metin: str) -> None:
    maskeli, bulunan = _oturum().mask_text(metin)
    assert GECERSIZ in maskeli and bulunan == []


def test_telefon_maskelenmez_ve_gecerli_tckn_hep_maskelenir() -> None:
    maskeli, _ = _oturum().mask_text(f"Telefon 05321234567, sipariş {GECERLI}")
    assert "05321234567" in maskeli
    assert GECERLI not in maskeli


def test_baglam_penceresi() -> None:
    uzak = "kimlik " + "x" * TCKN_BAGLAM_ONCE + f" {GECERSIZ}"
    assert GECERSIZ in _oturum().mask_text(uzak)[0]
    metin = f"kimlik {GECERSIZ}"
    bas = metin.index(GECERSIZ)
    assert tckn_baglaminda(metin, bas, bas + 11)


def test_oturum_geri_acar() -> None:
    o = _oturum()
    maskeli, _ = o.mask_text(f"TC {GECERSIZ}")
    assert o.unmask(maskeli) == f"TC {GECERSIZ}"


def test_zorunlu_maskele_baglamli() -> None:
    metin, turler = zorunlu_maskele(
        f"TC kimlik {GECERSIZ}", PiiMasker(enabled=False, allowlist=frozenset())
    )
    assert metin == "TC kimlik [TCKN maskelendi]" and turler == ["TCKN"]
    metin, turler = zorunlu_maskele(f"Sipariş {GECERSIZ}")
    assert GECERSIZ in metin and turler == []
