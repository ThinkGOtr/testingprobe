"""Gateway ön kontrolünün izin listesi (§5.4 "Kanca yerleşimi").

Gateway ön kancası **yalnız** bu amaçlarda çalışır; yeni amaç varsayılan olarak kapsam dışıdır.
Gereksinim içeriğini tüketen amaçlar (`consistency_check`, `design_model`, `case_generation`,
`case_deepening`, `case_manual_assist`, `decision_table_draft`) `guard_karar` satırını okur
(özellik katmanı kancası);
asistan (`assistant*`) ve case denetimi (`case_audit`) port üzerinden denetlenir — bu, öz-yinelemeyi
de önler. Liste statik testle korunur (`test_guard_kapsami.py`).
"""

from __future__ import annotations

from typing import Final

GUARD_KAPSAMI: Final[frozenset[str]] = frozenset(
    {"case_review", "case_facts", "triage", "bug_draft", "dup_rank"}
)

# Gereksinim girdisi kararını (`guard_karar`) okuyan, AP'ye yeniden gitmeyen amaçlar.
GEREKSINIM_TUKETICILERI: Final[frozenset[str]] = frozenset(
    {
        "requirement_review",
        "consistency_check",
        "design_model",
        "case_generation",
        "case_deepening",
        "case_manual_assist",  # 015 elle case asistan yardımı (story + kullanıcı talimatı)
        "decision_table_draft",
    }
)

# Gateway ön kancasının ASLA çalışmayacağı amaçlar (port üzerinden denetlenir / öz-yineleme).
KAPSAM_DISI_SABIT: Final[frozenset[str]] = frozenset(
    {"assistant", "assistant_deep", "assistant_guard", "case_audit"}
)


def kapsamda(amac: str) -> bool:
    return amac in GUARD_KAPSAMI
