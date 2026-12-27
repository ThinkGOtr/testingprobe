"""QA-08 (E2E 2026-12-26 tur 1): ortak TCKN test vektörleri.

`tests/fixtures/tckn-vektorleri.json` AP ve Bayi demo-app testlerindeki dosyanın birebir
kopyasıdır. TP'nin üç maskeleme yolu (asistan mesaj oturumu, kalıcı `zorunlu_maskele`, AP yükü
oturumu) her vakada aynı sonucu vermelidir."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from tp_core.features.assistant.maskeleme import mesaj_oturumu, zorunlu_maskele
from tp_core.gateway.masking import PiiMasker

_DOSYA = Path(__file__).resolve().parents[3] / "fixtures" / "tckn-vektorleri.json"
VAKALAR: list[dict[str, Any]] = json.loads(_DOSYA.read_text(encoding="utf-8"))["vakalar"]


def _oturum_bayrak_kapali(metin: str) -> str:
    return mesaj_oturumu(PiiMasker(enabled=False, allowlist=frozenset())).mask_text(metin)[0]


def _zorunlu(metin: str) -> str:
    return zorunlu_maskele(metin, PiiMasker(enabled=False, allowlist=frozenset()))[0]


def _ap_yuku(metin: str) -> str:
    from tp_core.integrations.agent_probe.guard.hazirla import _ApOturumu

    return _ApOturumu(enabled=True, allowlist=frozenset()).mask_text(metin)[0]


YOLLAR = {"oturum": _oturum_bayrak_kapali, "zorunlu": _zorunlu, "ap_yuku": _ap_yuku}


@pytest.mark.parametrize("yol", sorted(YOLLAR))
@pytest.mark.parametrize("vaka", VAKALAR, ids=[v["id"] for v in VAKALAR])
def test_ortak_tckn_vektorleri(vaka: dict[str, Any], yol: str) -> None:
    cikti = YOLLAR[yol](vaka["metin"])
    for deger in vaka["maskelenmeli"]:
        assert deger not in cikti, (yol, cikti)
    korunmali = vaka["korunmali"]
    if yol == "ap_yuku" and vaka["id"] == "telefon-sifir":
        # AP yükü telefonu da (PII_PHONE) maskeler; vaka yalnız "TCKN sayılmaz"ı sınar.
        assert "TCKN" not in cikti, cikti
        return
    for deger in korunmali:
        assert deger in cikti, (yol, cikti)
