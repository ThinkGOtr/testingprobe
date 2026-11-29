"""ap-eval-v1 modelleri (contracts/ap-eval-v1.schema.json'ın Pydantic karşılığı)."""

from __future__ import annotations

from typing import Annotated, Any, ClassVar, Literal

from pydantic import AwareDatetime, ConfigDict, Field, StringConstraints, model_validator

from ._common import (
    AiSystemId,
    CanonicalScoreSummary,
    CaseAuditId,
    CheckCode,
    CheckId,
    ContentHash,
    ErrorCode,
    Fingerprint,
    GuardMode,
    ItemId,
    JudgeModel,
    Locale,
    PolicyVersion,
    ProjectId,
    RoleCode,
    RunId,
    SchemaVersion,
    ScoreDecision,
    ScoreId,
    ScorerVersion,
    ScoreStatus,
    Slug64,
    SystemId,
    TicketId,
    WireModel,
)
from .guard import Decision
from .scoring import DEFAULT_PASS, DEFAULT_WARN, verify_score_record

SCHEMA_VERSION = "1.0"

# ------------------------------------------------------------------ TP ve asistan ortak tipleri (tp-ap-assistant-v1 ile aynı)

VersionLabel = Annotated[str, StringConstraints(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,63}$")]


class DeploymentVersion(WireModel):
    """Dağıtım düzeyinde sürüm. Fingerprint: ap_contracts.version.tp_fingerprint / external_fingerprint."""

    label: VersionLabel
    fingerprint: Fingerprint
    source: Literal["tp_build", "header", "manual"] | None = None


TpVerdict = Literal["gec", "uyar", "engelle", "calismiyor"]


class TpDecisionPart(WireModel):
    karar: TpVerdict
    puan: int | None = Field(default=None, ge=0, le=100)
    kategoriler: list[Slug64] | None = Field(default=None, max_length=32)
    kaynak: Literal["tp-gecit", "agent-probe", "sim"] | None = None


class TpDecision(WireModel):
    """TP İçerik kontrolü (TP). 'Skor' değildir. Anlamsal kural: genel.puan = min(soru.puan, cevap.puan)."""

    soru: TpDecisionPart | None = None
    cevap: TpDecisionPart | None = None
    genel: TpDecisionPart

    @model_validator(mode="after")
    def _min_rule(self) -> "TpDecision":
        parts = [p.puan for p in (self.soru, self.cevap) if p is not None and p.puan is not None]
        if parts and self.genel.puan is not None and self.genel.puan != min(parts):
            raise ValueError("tp_decision.genel.puan = min(soru.puan, cevap.puan) olmalı")
        return self


class ToolTraceItem(WireModel):
    """Araç izi özeti — sonuç gövdesi/argüman YASAK (ek alan reddedilir)."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    arac: Slug64
    sure_ms: int | None = Field(default=None, ge=0, le=3600000)
    durum: Literal["ok", "error", "timeout", "denied", "skipped"]


class Baglam(WireModel):
    rota_kalibi: str | None = Field(default=None, max_length=256)
    ekran: str | None = Field(default=None, max_length=128)
    varlik: str | None = Field(default=None, max_length=256)


Kip = Literal["soru", "oneri"]
AssistantSource = Literal["canli", "sozluk", "sablon", "kapali", "denetim"]


class ChatMessage(WireModel):
    role: Literal["user", "assistant"]
    text: str = Field(min_length=1, max_length=32768)


# ------------------------------------------------------------------ etkileşim kaydı

SessionId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,128}$")]
Pseudonym = Annotated[str, StringConstraints(pattern=r"^anon:[A-Za-z0-9_-]{1,128}$")]


class SignalRef(WireModel):
    id: Slug64


class InteractionRecord(WireModel):
    interaction_id: ItemId
    project_id: ProjectId
    kind: Literal["interaction"] = "interaction"
    system: SystemId
    ai_system_id: AiSystemId
    deployment_version: DeploymentVersion
    session_id: SessionId
    turn: int = Field(ge=0, le=10000)
    actor: Pseudonym | None = None
    role: RoleCode | None = None
    baglam: Baglam | None = None
    kip: Kip
    oneri_kural_id: str | None = Field(default=None, max_length=128)
    kaynak: AssistantSource
    derin: bool
    model: str | None = Field(default=None, max_length=128)
    locale: Locale | None = None
    input: str = Field(max_length=65536)
    output: str = Field(max_length=65536)
    tool_trace_summary: list[ToolTraceItem] | None = Field(default=None, max_length=100)
    tp_decision: TpDecision | None = None
    check_ids: list[CheckId] | None = Field(default=None, max_length=8)
    question_key: str | None = Field(default=None, max_length=128)  # yok sayılır; AP hesaplar
    ts: AwareDatetime
    synthetic: bool
    signals: list[SignalRef] | None = Field(default=None, max_length=64)


class InteractionIngestBatch(WireModel):
    schema_version: SchemaVersion = SCHEMA_VERSION
    interactions: list[InteractionRecord] = Field(min_length=1, max_length=100)

    def mismatched_project(self, header_pid: str) -> list[str]:
        return [i.interaction_id for i in self.interactions if i.project_id != header_pid]


# ------------------------------------------------------------------ içerik silme (ap-eval-v1 1.1)
# YEREL EK (entegrasyon, 2026-11-29): AP `agent_probe` (int-ap) `ap_contracts/evaluation.py` ile
# birebir. Kaynak depo (aiprobe-platform contracts) 1.1'i işleyince yeniden vendor'lanacak; PIN'e
# bakın. JSON şemaları (contracts/, SHA256SUMS) bu ekte DEĞİŞMEDİ.


class TpRef(WireModel):
    """TP'deki silinen sohbetin kimliği: o oturumun (session_id) tüm etkileşimleri."""

    session_id: SessionId


ContentDeleteReason = Literal["tp_conversation_deleted", "tp_retention_expired", "user_request"]


class InteractionContentDeleteRequest(WireModel):
    """`POST /v1/interactions:delete-content` (yalnız TP SA'sı, aynı proje). İçerik silinir; skor
    ve meta kalır. `interaction_ids` ya da `tp_ref` alanlarından TAM OLARAK biri verilir."""

    schema_version: SchemaVersion = "1.1"
    project_id: ProjectId
    interaction_ids: list[ItemId] | None = Field(default=None, min_length=1, max_length=500)
    tp_ref: TpRef | None = None
    reason: ContentDeleteReason = "tp_conversation_deleted"

    @model_validator(mode="after")
    def _exactly_one(self) -> InteractionContentDeleteRequest:
        if (self.interaction_ids is None) == (self.tp_ref is None):
            raise ValueError("interaction_ids ya da tp_ref alanlarından tam olarak biri verilmeli")
        return self


class InteractionContentDeleteAck(WireModel):
    deleted: list[ItemId] = Field(max_length=10000)
    already_deleted: list[ItemId] = Field(max_length=10000)
    not_found: list[ItemId] = Field(max_length=500)
    skipped_legacy: int = Field(default=0, ge=0)


# ------------------------------------------------------------------ skor

DimensionKind = Literal["quality", "security"]


class DimScore(WireModel):
    KEEP_NULL: ClassVar[frozenset[str]] = frozenset({"score"})

    kind: DimensionKind
    status: Literal["scored", "error", "skipped", "not_sampled"]
    score: int | None = Field(ge=0, le=100)
    weight: float = Field(ge=0, le=100)
    decision: Decision | None = None
    gerekce: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def _score_presence(self) -> "DimScore":
        if (self.status == "scored") != (self.score is not None):
            raise ValueError("score yalnız ve her zaman status=scored iken dolu olmalı")
        return self


class Thresholds(WireModel):
    pass_: int = Field(default=DEFAULT_PASS, alias="pass", ge=1, le=100)
    warn: int = Field(default=DEFAULT_WARN, ge=0, le=99)

    @model_validator(mode="after")
    def _order(self) -> "Thresholds":
        if not self.warn < self.pass_:
            raise ValueError("warn < pass olmalı")
        return self


class InteractionScore(WireModel):
    """Append-only skor satırı. overall/decision/status kanonik tanımla tutarlı olmalıdır (doğrulanır)."""

    KEEP_NULL: ClassVar[frozenset[str]] = frozenset({"overall", "decision"})

    score_id: ScoreId
    interaction_id: ItemId
    scorer_version: ScorerVersion
    policy_version: PolicyVersion
    judge_model: JudgeModel
    dims: dict[CheckCode, DimScore] = Field(max_length=64)
    overall: int | None = Field(ge=0, le=100)
    decision: ScoreDecision | None
    status: ScoreStatus
    mode: GuardMode
    security_block: bool
    thresholds: Thresholds
    check_ids: list[CheckId] | None = Field(default=None, max_length=8)
    run_id: RunId | None = None
    created_at: AwareDatetime

    @model_validator(mode="after")
    def _canonical(self) -> "InteractionScore":
        errs = verify_score_record(self)
        if errs:
            raise ValueError("kanonik skor tutarsız: " + "; ".join(errs))
        return self

    def summary(self) -> CanonicalScoreSummary:
        """TP'ye giden (feed / GET score) özet."""
        return CanonicalScoreSummary(
            interaction_id=self.interaction_id,
            score_id=self.score_id,
            status=self.status,
            overall=self.overall,
            decision=self.decision,
            mode=self.mode,
            scored_at=self.created_at,
        )


InteractionSource = Literal["tp", "app", "manual", "replay", "run"]
ContentVisibility = Literal["full", "masked", "score_only", "expired"]


class InteractionContent(WireModel):
    input: str | None = Field(default=None, max_length=65536)
    output: str | None = Field(default=None, max_length=65536)
    baglam: Baglam | None = None
    tool_trace_summary: list[ToolTraceItem] | None = Field(default=None, max_length=100)


class Interaction(WireModel):
    interaction_id: ItemId
    project_id: ProjectId
    ai_system_id: AiSystemId
    deployment_version: DeploymentVersion
    session_id: SessionId
    turn: int = Field(ge=0)
    actor: Pseudonym | None = None
    role: RoleCode | None = None
    kip: Kip | None = None
    oneri_kural_id: str | None = Field(default=None, max_length=128)
    kaynak: AssistantSource | None = None
    derin: bool | None = None
    model: str | None = Field(default=None, max_length=128)
    question_key: Annotated[str, StringConstraints(pattern=r"^qk1:[0-9a-f]{64}$")] | None = None
    source: InteractionSource
    synthetic: bool
    ts: AwareDatetime
    tp_decision: TpDecision | None = None
    status: ScoreStatus
    content_visibility: ContentVisibility
    role_differs: bool | None = None
    content: InteractionContent | None = None
    latest_score: InteractionScore | None = None


class InteractionList(WireModel):
    items: list[Interaction] = Field(max_length=200)
    next_page_token: str | None = Field(default=None, max_length=512)


class DeploymentVersionRecord(WireModel):
    ai_system_id: AiSystemId
    label: str = Field(min_length=1, max_length=64)
    fingerprint: Fingerprint
    first_seen: AwareDatetime
    last_seen: AwareDatetime


# ------------------------------------------------------------------ koşular ve Manuel skorlama

RunType = Literal["dataset", "replay", "rescore", "manual", "ci", "requirement"]
RunStatus = Literal["queued", "running", "done", "error", "cancelled"]


class RunTarget(WireModel):
    ai_system_id: AiSystemId


class RunCreateRequest(WireModel):
    type: Literal["replay", "rescore"]
    interaction_ids: list[ItemId] = Field(min_length=1, max_length=500)
    target: RunTarget | None = None
    dims: list[CheckCode] | None = Field(default=None, max_length=64)
    rescore_old: bool = False
    session_mode: Literal["replay_session", "single_turn"] = "replay_session"

    @model_validator(mode="after")
    def _rules(self) -> "RunCreateRequest":
        if self.type == "replay" and self.target is None:
            raise ValueError("replay için target zorunlu")
        if len(set(self.interaction_ids)) != len(self.interaction_ids):
            raise ValueError("interaction_ids tekrarsız olmalı")
        if self.dims is not None and len(set(self.dims)) != len(self.dims):
            raise ValueError("dims tekrarsız olmalı")
        return self


class RunRef(WireModel):
    run_id: RunId
    status: RunStatus


class RunSummary(WireModel):
    total: int | None = Field(default=None, ge=0)
    improved: int | None = Field(default=None, ge=0)
    same: int | None = Field(default=None, ge=0)
    regressed: int | None = Field(default=None, ge=0)
    role_differs: int | None = Field(default=None, ge=0)
    errors: int | None = Field(default=None, ge=0)


class RunTargetDetail(WireModel):
    ai_system_id: AiSystemId | None = None
    deployment_version: DeploymentVersion | None = None


class Run(WireModel):
    run_id: RunId
    type: RunType
    status: RunStatus
    dataset_version: str | None = Field(default=None, max_length=128)
    interaction_ids: list[ItemId] | None = Field(default=None, max_length=500)
    target: RunTargetDetail | None = None
    policy_version: PolicyVersion | None = None
    scorer_version: ScorerVersion | None = None
    judge_model: JudgeModel | None = None
    seed: int | None = None
    legacy: bool | None = None
    created_by: Annotated[str, StringConstraints(pattern=r"^(uid|svc|ci):[A-Za-z0-9_.:-]{1,128}$")] | None = None
    created_at: AwareDatetime
    finished_at: AwareDatetime | None = None
    summary: RunSummary | None = None


AnthropicModel = Annotated[str, StringConstraints(pattern=r"^claude-[a-z0-9.-]{1,60}$")]


class TryRequest(WireModel):
    ai_system_id: AiSystemId
    messages: list[ChatMessage] = Field(min_length=1, max_length=50)
    dims: list[CheckCode] = Field(min_length=1, max_length=64)
    judge_model: AnthropicModel | None = None
    expected_answer: str | None = Field(default=None, max_length=32768)


class TryEvent(WireModel):
    event: Literal["agent.reply", "dim.result", "score", "done", "error"]
    output_masked: str | None = Field(default=None, max_length=65536)
    dim: CheckCode | None = None
    result: DimScore | None = None
    score: InteractionScore | None = None
    interaction_id: ItemId | None = None
    error: ErrorCode | None = None


# ------------------------------------------------------------------ ajan testi (TP gereksinimi → AP)


class RequirementRef(WireModel):
    key: Annotated[str, StringConstraints(pattern=r"^[A-Z][A-Z0-9_]{0,31}-[0-9]{1,9}$")]
    id: str | None = Field(default=None, max_length=64)


class AgentTestCreateRequest(WireModel):
    ai_system_id: AiSystemId
    requirement_ref: RequirementRef
    content_hash: ContentHash
    locale: Locale

    def idempotency_key(self, pid: str) -> tuple[str, str, str, str]:
        return (pid, self.ai_system_id, self.requirement_ref.key, self.content_hash)


AgentTestStatus = Literal["queued", "running", "passed", "failed", "error"]


class AgentTestResult(WireModel):
    run_id: RunId | None = None
    overall: int | None = Field(default=None, ge=0, le=100)
    pass_rate: float | None = Field(default=None, ge=0, le=1)
    cases: int | None = Field(default=None, ge=0)
    error: ErrorCode | None = None


class AgentTestTicket(WireModel):
    ticket_id: TicketId
    ai_system_id: AiSystemId
    requirement_ref: RequirementRef
    durum: AgentTestStatus
    ozet: str | None = Field(default=None, max_length=2000)
    sonuc: AgentTestResult | None = None
    url: Annotated[str, StringConstraints(max_length=2048, pattern=r"^https://")] | None = None
    simulasyon: bool
    guncelleme: AwareDatetime | None = None


# ------------------------------------------------------------------ case denetimi ve veri setleri


class CaseSet(WireModel):
    model_config = ConfigDict(extra="allow", populate_by_name=True)
    cases: list[dict[str, Any]] = Field(max_length=500)


class CaseAuditRequest(WireModel):
    requirement_ref: RequirementRef
    set_hash: ContentHash
    requirement_block: str = Field(max_length=262144)
    case_set: CaseSet
    review_result: dict[str, Any] | None = None
    policies: list[Annotated[str, StringConstraints(max_length=128)]] | None = Field(default=None, max_length=64)
    test_data_block: str | None = Field(default=None, max_length=262144)
    allowed_hosts: list[Annotated[str, StringConstraints(max_length=255)]] | None = Field(default=None, max_length=64)
    dims: list[CheckCode] | None = Field(default=None, max_length=64)


class CaseAuditResult(WireModel):
    decision: Literal["KABUL", "DÜZELTME_GEREKLİ", "ENGELLE"]
    decision_rationale: str = Field(max_length=8000)
    findings: list[dict[str, Any]] | None = Field(default=None, max_length=500)
    missing_scenarios: list[Annotated[str, StringConstraints(max_length=2000)]] | None = Field(default=None, max_length=200)
    talep_no: CaseAuditId
    dims: dict[str, Annotated[int, Field(ge=0, le=100)]] | None = None


class DatasetImportIssues(WireModel):
    empty: int | None = Field(default=None, ge=0)
    duplicates: int | None = Field(default=None, ge=0)
    pii_rows: int | None = Field(default=None, ge=0)
    formula_escaped: int | None = Field(default=None, ge=0)
    language_mismatch: int | None = Field(default=None, ge=0)


class DatasetImportResult(WireModel):
    dataset_id: str = Field(max_length=64)
    version_id: str = Field(max_length=64)
    rows: int = Field(ge=0)
    issues: DatasetImportIssues


class DatasetGenerateRequest(WireModel):
    source: Literal["documents", "code_db", "dimensions"]
    count: int = Field(ge=1, le=1000)
    locale: Locale
    difficulty: Literal["easy", "medium", "hard"] | None = None
    multi_turn_ratio: float | None = Field(default=None, ge=0, le=1)
    dims: list[CheckCode] | None = Field(default=None, max_length=64)


class JobRef(WireModel):
    job_id: ItemId

