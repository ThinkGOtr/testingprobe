"""Dağıtım sürümü parmak izi ve `GET /surum` (v4.1 §4A.5, §8.3a)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from tp_core.features.assistant import surum
from tp_core.gateway.config import find_rules_dir


@pytest.fixture
def kurallar(tmp_path: Path) -> Path:
    hedef = tmp_path / "rules"
    shutil.copytree(find_rules_dir(), hedef)
    return hedef


def test_parmak_izi_deterministik_ve_etikete_bagli(kurallar, monkeypatch) -> None:
    monkeypatch.setenv("TP_BUILD_LABEL", "v2026.11.3")
    a = surum.dagitim_surumu(None, rules_dir=kurallar)
    b = surum.dagitim_surumu(None, rules_dir=kurallar)
    assert a == b and a.label == "v2026.11.3" and a.fingerprint.startswith("sha256:")
    monkeypatch.setenv("TP_BUILD_LABEL", "v2026.11.4")
    assert surum.dagitim_surumu(None, rules_dir=kurallar).fingerprint != a.fingerprint


def test_kural_paketi_degisince_yeni_surum(kurallar, monkeypatch) -> None:
    monkeypatch.setenv("TP_BUILD_LABEL", "v1")
    a = surum.dagitim_surumu(None, rules_dir=kurallar).fingerprint
    (kurallar / "assistant" / "yeni.md").write_text("ek kural\n")
    assert surum.dagitim_surumu(None, rules_dir=kurallar).fingerprint != a


def test_gecersiz_etiket_dev(monkeypatch) -> None:
    monkeypatch.setenv("TP_BUILD_LABEL", "kötü etiket!")
    assert surum.build_etiketi() == "dev"


def test_tp_fingerprint_ile_ayni_hesap(kurallar, monkeypatch) -> None:
    from tp_core.vendor.ap_contracts.version import tp_fingerprint, tree_hash

    monkeypatch.setenv("TP_BUILD_LABEL", "v9")
    oz = surum.surum_ozeti(None, rules_dir=kurallar)
    assert oz["fingerprint"] == tp_fingerprint(
        "v9",
        tree_hash(kurallar / "assistant"),
        "paket-yok",
        oz["assistant_model"],
        oz["assistant_deep_model"],
    )
    assert set(oz) == {
        "label",
        "fingerprint",
        "rules_hash",
        "manifest_commit",
        "assistant_model",
        "assistant_deep_model",
    }
