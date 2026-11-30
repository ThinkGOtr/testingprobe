"""`GUARD_KAPSAMI` izin listesi statik testi (§5.4, §8.3-11.8)."""

from __future__ import annotations

from tp_core.gateway.config import find_rules_dir, load_model_table
from tp_core.integrations.agent_probe.guard import kapsam


def test_izin_listesi_sabit() -> None:
    # Yeni amaç varsayılan olarak kapsam DIŞIDIR; liste değişikliği bilinçli olmalı.
    assert frozenset(
        {"case_review", "case_facts", "triage", "bug_draft", "dup_rank"}
    ) == kapsam.GUARD_KAPSAMI


def test_oz_yineleme_ve_port_amaclari_kapsam_disi() -> None:
    assert not (kapsam.GUARD_KAPSAMI & kapsam.KAPSAM_DISI_SABIT)
    assert not (kapsam.GUARD_KAPSAMI & kapsam.GEREKSINIM_TUKETICILERI)


def test_kapsamdaki_amaclar_models_yaml_da_var() -> None:
    tablo = load_model_table(find_rules_dir())
    for amac in kapsam.GUARD_KAPSAMI | kapsam.GEREKSINIM_TUKETICILERI:
        tablo.purpose(amac)  # bilinmeyen amaç hata verir
