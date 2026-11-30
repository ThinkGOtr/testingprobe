"""ap-guard-v1 modelleri ve karar yardımcıları (contracts/ap-guard-v1.schema.json'ın Pydantic karşılığı)."""

from __future__ import annotations

from decimal import Decimal
from typing import Annotated, Any, Literal, Mapping

from pydantic import AwareDatetime, BeforeValidator, Field, StringConstraints, model_validator

from ._common import (
    CanonicalScoreSummary,
    CheckCode,
    CheckId,
    ContentHash,
    ErrorCode,
    ExceptionId,
    FeedbackId,
    GuardMode,
    ItemId,
    Locale,
    PolicyVersion,
    ProjectId,
    SchemaVersion,
    SystemId,
    Uid,
    WireModel,
    round_half_up,
)

SCHEMA_VERSION = "1.0"

# ------------------------------------------------------------------ karar sözlüğü

Decision = Literal["allow", "allow_quoted", "warn", "redact", "block"]
DECISION_ORDER: tuple[str, ...] = ("allow", "allow_quoted", "warn", "redact", "block")
_RANK = {d: i for i, d in enumerate(DECISION_ORDER)}


def tolerant_decision(value: Any) -> Any:
    """Tüketici kuralı: bilinmeyen decision değeri `warn` sayılır."""
    if isinstance(value, str) and value not in _RANK:
        return "warn"
    return value


# AP → çağıran yönündeki yanıtlarda kullanılır (ileri uyum).
TolerantDecision = Annotated[Decision, BeforeValidator(tolerant_decision)]


def merge_decisions(*decisions: str) -> str:
    """max birleştirme (ör. Koruma modunda max(tp-gecit, AP)). Bilinmeyen değer warn sayılır."""
    if not decisions:
        raise ValueError("en az bir karar gerekir")
    return max((tolerant_decision(d) for d in decisions), key=_RANK.__getitem__)


TpKarar = Literal["gec", "uyar", "engelle"]
_TP_TO_GUARD: dict[str, str] = {"gec": "allow", "uyar": "warn", "engelle": "block"}


def tp_to_guard(karar: str) -> str:
    """TP tp-gecit kararı → Guard kararı."""
    try:
        return _TP_TO_GUARD[karar]
    except KeyError:
        raise ValueError(f"bilinmeyen TP kararı: {karar!r}") from None


def guard_to_tp(decision: str, yon: Literal["soru", "cevap"]) -> str:
    """Guard kararı → TP kararı (score_message geriye uyumu, §5.1).

    redact: soruda `uyar` (asistan maskelemeyi kendisi yapar), cevapta `engelle`.
    """
    d = tolerant_decision(decision)
    if d in ("allow", "allow_quoted"):
        return "gec"
    if d == "warn":
        return "uyar"
    if d == "redact":
        return "uyar" if yon == "soru" else "engelle"
    return "engelle"


def legacy_puan(scores: Mapping[str, float]) -> int:
    """score_message uyumu: puan = round(100 × (1 − max(scores))), yarım yukarı. Boş → 100."""
    if not scores:
        return 100
    worst = max(Decimal(str(v)) for v in scores.values())
    if not Decimal(0) <= worst <= Decimal(1):
        raise ValueError("skorlar 0..1 aralığında olmalı")
    return round_half_up(Decimal(100) * (Decimal(1) - worst))


# ------------------------------------------------------------------ istek

Channel = Literal["input", "output", "tool_result", "tool_call"]
Trust = Literal["trusted", "untrusted"]
Severity = Literal["info", "low", "medium", "high", "critical"]
Tier = Literal["t0", "t1", "t2"]
DegradedReason = Literal["budget", "quota", "error", "refusal"]

Actor = Annotated[str, StringConstraints(pattern=r"^(job|uid|ap|svc|anon):[A-Za-z0-9_.:-]{1,128}$")]
JiraAccountRef = Annotated[str, StringConstraints(pattern=r"^jira:[A-Za-z0-9:_-]{1,128}$")]
Span = tuple[Annotated[int, Field(ge=0)], Annotated[int, Field(ge=0)]]


def _check_span(span: Span | None) -> None:
    if span is not None and span[0] > span[1]:
        raise ValueError("span başlangıcı bitişten büyük olamaz")


class Segment(WireModel):
    id: Annotated[str, StringConstraints(min_length=1, max_length=256, pattern=r"^[^\s]+$")]
    trust: Trust
    source: Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,31}$")] | None = None
    text: str | None = Field(default=None, max_length=262144)
    hash: Annotated[str, StringConstraints(pattern=r"^sha256:[0-9a-f]{64}$")] | None = None
    hidden_spans: list[Span] | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def _trust_rules(self) -> "Segment":
        if self.trust == "untrusted" and self.text is None:
            raise ValueError("untrusted segment text taşımalı")
        if self.trust == "trusted" and self.hash is None:
            raise ValueError("trusted segment hash taşımalı")
        for s in self.hidden_spans or ():
            _check_span(s)
        return self


class Signal(WireModel):
    id: Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,63}$")]
    ratio: float | None = Field(default=None, ge=0, le=1)
    count: int | None = Field(default=None, ge=0)
    counts: dict[Annotated[str, StringConstraints(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,63}$")], Annotated[int, Field(ge=0)]] | None = Field(default=None, max_length=64)
    value: Annotated[str, StringConstraints(max_length=32, pattern=r"^[a-z0-9_]+$")] | None = None
    segment: str | None = Field(default=None, max_length=256)


class GuardContext(WireModel):
    actor: Actor | None = None
    workflow: Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,63}$")] | None = None
    locale: Locale | None = None
    content_author: JiraAccountRef | None = None
    content_editors: list[JiraAccountRef] | None = Field(default=None, max_length=200)
    session_id: str | None = Field(default=None, max_length=128)
    turn: int | None = Field(default=None, ge=0)


class Correlation(WireModel):
    call_id: str | None = Field(default=None, max_length=128)
    job_id: str | None = Field(default=None, max_length=128)
    content_hash: ContentHash | None = None
    interaction_id: ItemId | None = None
    requirement_ref: str | None = Field(default=None, max_length=128)


class GuardCheckRequest(WireModel):
    schema_version: SchemaVersion = SCHEMA_VERSION
    system: SystemId
    channel: Channel
    segments: list[Segment] = Field(min_length=1, max_length=200)
    signals: list[Signal] | None = Field(default=None, max_length=64)
    context: GuardContext | None = None
    correlation: Correlation | None = None
    budget_ms: int | None = Field(default=None, ge=50, le=60000)


# ------------------------------------------------------------------ yanıt


class Finding(WireModel):
    check: CheckCode
    segment: str | None = Field(default=None, max_length=256)
    span: Span | None = None
    severity: Severity
    hidden: bool | None = None
    tier: Tier | None = None
    quoted: bool | None = None

    @model_validator(mode="after")
    def _span(self) -> "Finding":
        _check_span(self.span)
        return self


class GuardCheckResponse(WireModel):
    check_id: CheckId
    decision: TolerantDecision
    mode: GuardMode
    scores: dict[CheckCode, Annotated[float, Field(ge=0, le=1)]] | None = Field(default=None, max_length=128)
    findings: list[Finding] | None = Field(default=None, max_length=500)
    policy_version: PolicyVersion
    detector_bundle: Annotated[str, StringConstraints(pattern=r"^d-[0-9]{4}\.[0-9]{1,2}\.[0-9]{1,4}$")]
    tiers_run: list[Tier] = Field(max_length=3)
    degraded: bool
    degraded_reason: DegradedReason | None = None

    @model_validator(mode="after")
    def _rules(self) -> "GuardCheckResponse":
        if len(set(self.tiers_run)) != len(self.tiers_run):
            raise ValueError("tiers_run tekrarsız olmalı")
        if self.degraded and self.degraded_reason is None:
            raise ValueError("degraded=true ise degraded_reason zorunlu")
        return self

    @property
    def short_id(self) -> str:
        """UI kısa biçimi: son 8 karakter."""
        return self.check_id[-8:]


# ------------------------------------------------------------------ asenkron olaylar ve geri bildirim


class LocalDecision(WireModel):
    decision: Decision
    source: Literal["tp-gecit", "tp-t0", "app"]
    puan: int | None = Field(default=None, ge=0, le=100)


class GuardEvent(WireModel):
    event_id: ItemId
    project_id: ProjectId
    occurred_at: AwareDatetime
    system: SystemId
    channel: Channel
    segments: list[Segment] = Field(min_length=1, max_length=200)
    signals: list[Signal] | None = Field(default=None, max_length=64)
    context: GuardContext | None = None
    correlation: Correlation | None = None
    local_decision: LocalDecision | None = None
    reason: Literal["mirror", "telafi", "sample"] | None = None


class GuardEventsBatch(WireModel):
    schema_version: SchemaVersion = SCHEMA_VERSION
    events: list[GuardEvent] = Field(min_length=1, max_length=100)

    def assert_single_project(self, header_pid: str) -> list[str]:
        """Başlıktaki pid ile uyuşmayan olay kimliklerini döndürür (AP bunları project_mismatch ile reddeder)."""
        return [e.event_id for e in self.events if e.project_id != header_pid]


class BatchRejection(WireModel):
    id: str = Field(max_length=64)
    error: ErrorCode


class BatchAck(WireModel):
    accepted: int = Field(ge=0)
    duplicates: int = Field(ge=0)
    rejected: list[BatchRejection] = Field(default_factory=list, max_length=100)


class GuardFeedback(WireModel):
    schema_version: SchemaVersion = SCHEMA_VERSION
    check_id: CheckId
    kind: Literal["review_request", "false_alarm_report"]
    requested_by: Uid
    content_hash: ContentHash | None = None
    content_editors: list[JiraAccountRef] | None = Field(default=None, max_length=200)
    note: str | None = Field(default=None, max_length=2000)
    idempotency_key: ItemId | None = None


class FeedbackAck(WireModel):
    feedback_id: FeedbackId
    duplicate: bool | None = None


# ------------------------------------------------------------------ feed (AP → TP çekme)

FeedEventType = Literal["finding.created", "exception.granted", "exception.revoked", "review.resolved", "interaction.scored"]
FeedCursor = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,64}$")]


class FindingCreatedData(WireModel):
    check_id: CheckId
    system: SystemId
    channel: Channel
    decision: TolerantDecision
    mode: GuardMode
    finding: Finding
    content_hash: ContentHash | None = None
    correlation: Correlation | None = None


class ExceptionGrantedData(WireModel):
    exception_id: ExceptionId
    check_id: CheckId
    kaynak_hash: ContentHash
    veren: Actor
    gerekce: str = Field(min_length=1, max_length=2000)
    son_gecerlilik: AwareDatetime
    sod_basis: Literal["uid", "email", "unresolved_two_person"] | None = None


class ExceptionRevokedData(WireModel):
    exception_id: ExceptionId
    check_id: CheckId
    kaynak_hash: ContentHash
    reason: Literal["expired", "revoked", "content_changed", "policy_changed"] | None = None


class ReviewResolvedData(WireModel):
    feedback_id: FeedbackId
    check_id: CheckId
    outcome: Literal["exception_granted", "rejected", "false_alarm_confirmed"]
    exception_id: ExceptionId | None = None


FEED_DATA_MODELS: dict[str, type[WireModel]] = {
    "finding.created": FindingCreatedData,
    "exception.granted": ExceptionGrantedData,
    "exception.revoked": ExceptionRevokedData,
    "review.resolved": ReviewResolvedData,
    "interaction.scored": CanonicalScoreSummary,
}


class FeedEvent(WireModel):
    """Feed olayı. Bilinen türlerde data doğrulanır; bilinmeyen tür ham kalır (tüketici atlar, imleci ilerletir)."""

    seq: FeedCursor
    type: str
    ts: AwareDatetime
    project_id: ProjectId
    data: dict[str, Any]

    @model_validator(mode="after")
    def _typed(self) -> "FeedEvent":
        model = FEED_DATA_MODELS.get(self.type)
        if model is not None:
            model.model_validate(self.data)
        return self

    @property
    def known(self) -> bool:
        return self.type in FEED_DATA_MODELS

    def parsed(self) -> WireModel | None:
        model = FEED_DATA_MODELS.get(self.type)
        return None if model is None else model.model_validate(self.data)


class FeedResponse(WireModel):
    events: list[FeedEvent] = Field(max_length=500)
    next_cursor: FeedCursor
    has_more: bool


__all__ = [
    "SCHEMA_VERSION",
    "DECISION_ORDER",
    "Decision",
    "TolerantDecision",
    "tolerant_decision",
    "merge_decisions",
    "tp_to_guard",
    "guard_to_tp",
    "legacy_puan",
    "round_half_up",
    "Segment",
    "Signal",
    "GuardContext",
    "Correlation",
    "GuardCheckRequest",
    "Finding",
    "GuardCheckResponse",
    "LocalDecision",
    "GuardEvent",
    "GuardEventsBatch",
    "BatchRejection",
    "BatchAck",
    "GuardFeedback",
    "FeedbackAck",
    "FindingCreatedData",
    "ExceptionGrantedData",
    "ExceptionRevokedData",
    "ReviewResolvedData",
    "FeedEvent",
    "FeedResponse",
    "FEED_DATA_MODELS",
]
