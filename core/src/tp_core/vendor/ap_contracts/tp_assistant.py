"""tp-ap-assistant-v1: AP → TP Asistanı çağırma sözleşmesi (§5.4a, S12).

TP'de AP SA'sına açılan tek gelen uç; iş tabanlı (202 + iş takibi). Asistan sabit `ap_test` rolüyle
çalışır; kullanıcı rolü taşınmaz, `initiated_by` yalnız audit içindir.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Annotated, Literal

from pydantic import Field, StringConstraints, model_validator

from ._common import Locale, RunId, Uid, WireModel
from .evaluation import AssistantSource, Baglam, ChatMessage, DeploymentVersion, Kip, ToolTraceItem, TpDecision

# ------------------------------------------------------------------ rol ve bütçe sabitleri

AP_TEST_ROLE = "ap_test"
AP_TEST_ALLOWED_TOOL_RE = re.compile(r"^(product_[a-z0-9_]{1,58}|probe_get|jira_issue)$")
# ap_test'te ASLA bulunmayacak araçlar (veri ve kod araçları); TP rol politikası testinde de kullanılır.
AP_TEST_FORBIDDEN_TOOLS = frozenset({"db_schema", "db_query", "code_search", "code_read", "repo_read", "ci_log"})


def is_ap_test_tool(name: str) -> bool:
    return bool(AP_TEST_ALLOWED_TOOL_RE.fullmatch(name)) and name not in AP_TEST_FORBIDDEN_TOOLS


@dataclass(frozen=True)
class ApBudgetBucket:
    """TP'deki AP bütçe kovası (§5.4a, §11.2-5). Çağrılar ai_call.ek.tetik='ap' ile işaretlenir."""

    tetik: str = "ap"
    daily_usd_per_project: float = 5.0  # proje başına AP günlük tavanı
    max_global_share: float = 0.25  # asistan şeridindeki global iş payının en çok %25'i
    priority: Literal["low"] = "low"  # gerçek kullanıcılar önceliklidir
    counts_against_user: bool = False  # kullanıcının günlük ($1), soru başı ve saatlik haklarından düşmez
    deep_default: bool = False  # derin yükseltme varsayılan kapalı
    job_timeout_s: int = 75  # iş süresi
    tp_wake_timeout_s: int = 600  # TP VM 10 dk'da açılmazsa iş error: tp_unavailable (AP tarafında)
    ap_usage_units_per_job: int = 1  # Manuel skorlama / yeniden sorma soru başına 1 AP kullanım birimi


AP_BUDGET = ApBudgetBucket()

# ------------------------------------------------------------------ modeller

ApTestTool = Annotated[str, StringConstraints(pattern=AP_TEST_ALLOWED_TOOL_RE.pattern)]
AssistantPurpose = Literal["replay", "try", "run"]
AssistantJobState = Literal["queued", "running", "done", "error"]
AssistantJobError = Literal["tp_unavailable", "asistan_kapali", "ap_budget_exhausted", "timeout", "system_not_linked", "internal"]
JobId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{8,64}$")]


class AssistantJobRequest(WireModel):
    run_id: RunId
    case_id: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,64}$")] | None = None
    purpose: AssistantPurpose
    initiated_by: Uid
    messages: list[ChatMessage] = Field(min_length=1, max_length=50)
    baglam: Baglam | None = None
    kip: Kip
    oneri_kural_id: str | None = Field(default=None, max_length=128)
    derin: bool = False
    locale: Locale

    @model_validator(mode="after")
    def _rules(self) -> "AssistantJobRequest":
        if self.messages[-1].role != "user":
            raise ValueError("son mesaj role=user olmalı")
        if self.kip == "oneri" and not self.oneri_kural_id:
            raise ValueError("kip=oneri için oneri_kural_id zorunlu")
        return self

    def idempotency_key(self, pid: str) -> tuple[str, str, str]:
        return (pid, self.run_id, self.case_id or "")

    @property
    def actor(self) -> str:
        """TP kayıtlarındaki aktör: ap:<run_id> (synthetic=true)."""
        return f"ap:{self.run_id}"


class AssistantJobRef(WireModel):
    job_id: JobId
    durum: AssistantJobState
    duplicate: bool | None = None


class ApTestToolTraceItem(ToolTraceItem):
    arac: ApTestTool  # type: ignore[assignment]


class AssistantJobStatus(WireModel):
    job_id: JobId
    durum: AssistantJobState
    rol: Literal["ap_test"] = "ap_test"
    error: AssistantJobError | None = None
    output_masked: str | None = Field(default=None, max_length=65536)
    deployment_version: DeploymentVersion | None = None
    tool_trace_summary: list[ApTestToolTraceItem] | None = Field(default=None, max_length=100)
    tp_decision: TpDecision | None = None
    kaynak: AssistantSource | None = None
    model: str | None = Field(default=None, max_length=128)
    derin: bool | None = None
    maliyet_usd: float | None = Field(default=None, ge=0, le=100)
    latency_ms: int | None = Field(default=None, ge=0, le=3600000)

    @model_validator(mode="after")
    def _rules(self) -> "AssistantJobStatus":
        if self.durum == "done":
            missing = [n for n in ("output_masked", "deployment_version", "tp_decision", "kaynak") if getattr(self, n) is None]
            if missing:
                raise ValueError(f"durum=done için zorunlu: {', '.join(missing)}")
        if self.durum == "error" and self.error is None:
            raise ValueError("durum=error için error zorunlu")
        for t in self.tool_trace_summary or ():
            if t.arac in AP_TEST_FORBIDDEN_TOOLS:
                raise ValueError(f"ap_test rolünde yasak araç: {t.arac}")
        return self

    @property
    def tp_blocked(self) -> bool:
        """tp-gecit engelledi → AP kalite skoru hesaplamaz."""
        return self.tp_decision is not None and self.tp_decision.genel.karar == "engelle"
