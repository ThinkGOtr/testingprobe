"""Vendor'lanan ap-contracts paketi: SHA256SUMS sabitlemesi ve PIN (Şerit C sözleşmeleri)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import jsonschema

import tp_core.vendor.ap_contracts as apc
from tp_core.vendor.ap_contracts import registry

KOK = Path(apc.__file__).resolve().parent
SOZ = KOK / "contracts"


def test_sozlesme_dosyalari_sha256sums_ile_ayni() -> None:
    satirlar = [s.split() for s in (SOZ / "SHA256SUMS").read_text().splitlines() if s.strip()]
    assert len(satirlar) == 6
    for ozet, ad in satirlar:
        assert hashlib.sha256((SOZ / ad).read_bytes()).hexdigest() == ozet, ad


def test_pin_tam_git_sha_tasir() -> None:
    pin = (KOK / "PIN").read_text()
    sha = next(s.split(":", 1)[1].strip() for s in pin.splitlines() if s.startswith("sha:"))
    assert len(sha) == 40 and all(c in "0123456789abcdef" for c in sha)


def test_modeller_sema_tanimlariyla_eslesir() -> None:
    """Pydantic eşlemesindeki her model, sabitlenen şemada `$defs` olarak tanımlı."""
    for sozlesme in registry.CONTRACTS:
        sema = json.loads((SOZ / f"{sozlesme}.schema.json").read_text())
        assert set(registry.MODELS[sozlesme]) <= set(sema.get("$defs", {})), sozlesme
        jsonschema.Draft202012Validator.check_schema(sema)


# Kaynak: aiprobe-platform `contracts/SHA256SUMS` @ d4528b8 fix/apu-k1-s (ap-contracts 1.2.0). int-ap
# `src/ap_contracts/VENDORED_FROM` ve int-home ile aynı dosya; üç repo bu özetle karşılaştırılır.
KAYNAK_SUMS_OZETI = "a4faea30b83009f058ad2336f28407ff4f325490454019bff318a0a719c9a34b"


def test_sha256sums_kaynak_depo_ile_ayni() -> None:
    assert hashlib.sha256((SOZ / "SHA256SUMS").read_bytes()).hexdigest() == KAYNAK_SUMS_OZETI


def test_pin_elle_ek_tasimaz_ve_surum_1_2() -> None:
    pin = (KOK / "PIN").read_text()
    assert "yerel_ek:" not in pin and "(1.2.0)" in pin
    assert apc.__version__ == "1.2.0"
    assert apc.CONTRACT_VERSIONS["ap-eval-v1"] == "1.2"


def test_silme_modelleri_kaynak_paketten() -> None:
    from tp_core.vendor.ap_contracts import evaluation as ev

    kaynak = (KOK / "evaluation.py").read_text()
    assert "YEREL EK" not in kaynak
    assert {"InteractionContentDeleteRequest", "InteractionContentDeleteAck"} <= set(
        registry.MODELS["ap-eval-v1"]
    )
    assert "skipped_legacy" in ev.InteractionContentDeleteAck.model_fields
