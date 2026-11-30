"""AP sözleşmeleri (ap-guard-v1, ap-eval-v1, tp-ap-assistant-v1) için paylaşılan Pydantic tipleri.

Tek kaynak JSON Schema'dır (aiprobe-platform/contracts/*.schema.json); bu paket onun Pydantic karşılığı
ve kanonik hesaplamalardır (etkileşim skoru, sürüm parmak izi, soru kimliği). Ürünler (AP, TP) paketi
vendor'lar ya da git sha'sıyla sabitler; contracts/SHA256SUMS sabitlenen şema sürümünü kanıtlar.
"""

from ._common import CanonicalScoreSummary, ErrorResponse, new_id, new_ulid, round_half_up, to_wire
from .scoring import ScoreOutcome, compute_interaction_score, verify_score_record

__version__ = "1.2.0"
CONTRACT_VERSIONS = {"ap-guard-v1": "1.0", "ap-eval-v1": "1.2", "tp-ap-assistant-v1": "1.0"}

__all__ = [
    "CONTRACT_VERSIONS",
    "CanonicalScoreSummary",
    "ErrorResponse",
    "ScoreOutcome",
    "compute_interaction_score",
    "new_id",
    "new_ulid",
    "round_half_up",
    "to_wire",
    "verify_score_record",
]
