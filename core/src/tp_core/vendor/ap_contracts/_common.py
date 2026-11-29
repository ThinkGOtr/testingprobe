"""Ortak tipler ve taban model.

Kurallar (docs/contracts/*.md):
- Tüketici bilinmeyen alanı yok sayar (extra="ignore"). Tek istisna gizlilik gereği ToolTraceItem'dır.
- Tel biçimi `to_wire()` ile üretilir: None alanlar atılır; şemada "zorunlu ve null olabilir" olan
  alanlar (KEEP_NULL) korunur. Böylece üretilen JSON şemaya uyar.
"""

from __future__ import annotations

import os
import time
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Any, ClassVar, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, model_serializer, model_validator

# ------------------------------------------------------------------ desenler (şemayla birebir)

ULID_BODY = "[0-9A-HJKMNP-TV-Z]{26}"
P_SCHEMA_VERSION = r"^1\.[0-9]{1,3}$"
P_HEX12 = r"^[0-9a-f]{12}$"
P_UID = r"^[A-Za-z0-9_-]{1,128}$"
P_LOCALE = r"^[a-z]{2}(-[A-Z]{2})?$"
P_CHECK_CODE = r"^[a-z][a-z0-9_]{0,63}(:[a-z0-9_-]{1,64})?$"
P_ERROR_CODE = r"^[a-z][a-z0-9_]{1,63}$"
P_SYSTEM_ID = r"^(tp|ai)\.[a-z0-9][a-z0-9_-]{0,62}(\.[a-z0-9][a-z0-9_-]{0,62}){0,2}$"
P_AI_SYSTEM_ID = r"^[a-z0-9][a-z0-9-]{0,62}$"
P_ITEM_ID = r"^[A-Za-z0-9_-]{8,64}$"
P_CONTENT_HASH = r"^[A-Za-z0-9:_-]{8,160}$"
P_FINGERPRINT = r"^sha256:[0-9a-f]{64}$"
P_POLICY_VERSION = r"^p-[0-9]{1,9}$"
P_SCORER_VERSION = r"^s-[0-9A-Za-z._-]{1,32}$"
P_JUDGE_MODEL = r"^(claude-[a-z0-9.-]{1,60}|none)$"
P_ROLE = r"^[a-z][a-z0-9_]{0,31}$"
P_SLUG64 = r"^[a-z][a-z0-9_]{0,63}$"

SchemaVersion = Annotated[str, StringConstraints(pattern=P_SCHEMA_VERSION)]
ProjectId = Annotated[str, StringConstraints(pattern=P_HEX12)]
OrgId = Annotated[str, StringConstraints(pattern=P_HEX12)]
Uid = Annotated[str, StringConstraints(pattern=P_UID)]
Locale = Annotated[str, StringConstraints(pattern=P_LOCALE)]
CheckCode = Annotated[str, StringConstraints(pattern=P_CHECK_CODE)]
ErrorCode = Annotated[str, StringConstraints(pattern=P_ERROR_CODE)]
SystemId = Annotated[str, StringConstraints(pattern=P_SYSTEM_ID)]
AiSystemId = Annotated[str, StringConstraints(pattern=P_AI_SYSTEM_ID)]
ItemId = Annotated[str, StringConstraints(pattern=P_ITEM_ID)]
ContentHash = Annotated[str, StringConstraints(pattern=P_CONTENT_HASH)]
Fingerprint = Annotated[str, StringConstraints(pattern=P_FINGERPRINT)]
PolicyVersion = Annotated[str, StringConstraints(pattern=P_POLICY_VERSION)]
ScorerVersion = Annotated[str, StringConstraints(pattern=P_SCORER_VERSION)]
JudgeModel = Annotated[str, StringConstraints(pattern=P_JUDGE_MODEL)]
RoleCode = Annotated[str, StringConstraints(pattern=P_ROLE)]
Slug64 = Annotated[str, StringConstraints(pattern=P_SLUG64)]


def prefixed_id(prefix: str) -> Any:
    return Annotated[str, StringConstraints(pattern=rf"^{prefix}-{ULID_BODY}$")]


CheckId = prefixed_id("APG")  # Guard kararı
ScoreId = prefixed_id("APS")  # etkileşim skoru satırı
RunId = prefixed_id("APR")  # değerlendirme koşusu
FeedbackId = prefixed_id("APF")  # İnceleme iste
ExceptionId = prefixed_id("APX")  # istisna
TicketId = prefixed_id("APT")  # ajan testi bileti
CaseAuditId = prefixed_id("APC")  # case denetimi

GuardMode = Literal["shadow", "enforce"]
ScoreDecision = Literal["pass", "warn", "fail", "blocked"]
ScoreStatus = Literal[
    "scoring", "scored", "not_sampled", "judge_error", "tp_blocked", "tp_check_failed", "unchecked", "content_expired"
]

# ------------------------------------------------------------------ yuvarlama


def round_half_up(value: Decimal | float | int) -> int:
    """Kanonik tamsayı yuvarlaması: ondalık yarım yukarı (72.5 → 73). Python round() (banker's) KULLANILMAZ."""
    return int(Decimal(str(value)).quantize(Decimal(1), rounding=ROUND_HALF_UP))


# ------------------------------------------------------------------ ULID


_CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


def new_ulid(ts_ms: int | None = None) -> str:
    """26 karakterlik ULID (48 bit zaman + 80 bit rastgele), Crockford base32."""
    ms = int(time.time() * 1000) if ts_ms is None else ts_ms
    if not 0 <= ms < (1 << 48):
        raise ValueError("ULID zamanı aralık dışı")
    n = (ms << 80) | int.from_bytes(os.urandom(10), "big")
    out = []
    for _ in range(26):
        out.append(_CROCKFORD[n & 31])
        n >>= 5
    return "".join(reversed(out))


def new_id(prefix: Literal["APG", "APS", "APR", "APF", "APX", "APT", "APC"]) -> str:
    return f"{prefix}-{new_ulid()}"


# ------------------------------------------------------------------ taban model


class WireModel(BaseModel):
    """Tüm sözleşme modellerinin tabanı."""

    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    # Şemada zorunlu + null olabilir alanlar (tel adıyla). None olsa da yazılır.
    KEEP_NULL: ClassVar[frozenset[str]] = frozenset()

    @model_serializer(mode="wrap")
    def _drop_none(self, handler: Any) -> Any:
        data = handler(self)
        if isinstance(data, dict):
            keep = self.KEEP_NULL
            return {k: v for k, v in data.items() if v is not None or k in keep}
        return data


def to_wire(model: BaseModel) -> dict[str, Any]:
    """Modeli şemaya uygun JSON sözlüğüne çevirir."""
    return model.model_dump(mode="json", by_alias=True)


class ErrorResponse(WireModel):
    error: ErrorCode
    detail: str | None = Field(default=None, max_length=2000)
    request_id: str | None = Field(default=None, max_length=128)
    retry_after_s: int | None = Field(default=None, ge=0, le=86400)


class CanonicalScoreSummary(WireModel):
    """Kanonik etkileşim skoru özeti. TP overall değerini AYNEN gösterir."""

    KEEP_NULL: ClassVar[frozenset[str]] = frozenset({"overall", "decision"})

    interaction_id: ItemId
    score_id: ScoreId | None = None
    status: ScoreStatus
    overall: int | None = Field(ge=0, le=100)
    decision: ScoreDecision | None
    mode: GuardMode | None = None
    scored_at: AwareDatetime | None = None

    @model_validator(mode="after")
    def _status_rules(self) -> "CanonicalScoreSummary":
        if self.status in ("scored", "tp_check_failed") and (self.overall is None or self.decision is None):
            raise ValueError(f"status={self.status} için overall ve decision dolu olmalı")
        if self.status in ("scoring", "unchecked", "tp_blocked", "judge_error", "not_sampled") and self.overall is not None:
            raise ValueError(f"status={self.status} için overall null olmalı")
        if self.status in ("scoring", "unchecked", "tp_blocked") and self.decision is not None:
            raise ValueError(f"status={self.status} için decision null olmalı")
        return self
