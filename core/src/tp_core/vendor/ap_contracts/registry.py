"""Şema $defs adı → Pydantic modeli eşlemesi (sözleşme uyum testleri ve tüketiciler için)."""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel

from . import _common, evaluation as ev, guard as g, tp_assistant as ta

CONTRACTS: tuple[str, ...] = ("ap-guard-v1", "ap-eval-v1", "tp-ap-assistant-v1")

_SHARED: dict[str, type[BaseModel]] = {
    "ErrorResponse": _common.ErrorResponse,
    "CanonicalScoreSummary": _common.CanonicalScoreSummary,
}

MODELS: dict[str, dict[str, type[BaseModel]]] = {
    "ap-guard-v1": {
        **_SHARED,
        "Segment": g.Segment,
        "Signal": g.Signal,
        "GuardContext": g.GuardContext,
        "Correlation": g.Correlation,
        "GuardCheckRequest": g.GuardCheckRequest,
        "Finding": g.Finding,
        "GuardCheckResponse": g.GuardCheckResponse,
        "LocalDecision": g.LocalDecision,
        "GuardEvent": g.GuardEvent,
        "GuardEventsBatch": g.GuardEventsBatch,
        "BatchRejection": g.BatchRejection,
        "BatchAck": g.BatchAck,
        "GuardFeedback": g.GuardFeedback,
        "FeedbackAck": g.FeedbackAck,
        "FindingCreatedData": g.FindingCreatedData,
        "ExceptionGrantedData": g.ExceptionGrantedData,
        "ExceptionRevokedData": g.ExceptionRevokedData,
        "ReviewResolvedData": g.ReviewResolvedData,
        "FeedEvent": g.FeedEvent,
        "FeedResponse": g.FeedResponse,
    },
    "ap-eval-v1": {
        "TpRef": ev.TpRef,
        "InteractionContentDeleteRequest": ev.InteractionContentDeleteRequest,
        "InteractionContentDeleteAck": ev.InteractionContentDeleteAck,
        **_SHARED,
        "DeploymentVersion": ev.DeploymentVersion,
        "TpDecisionPart": ev.TpDecisionPart,
        "TpDecision": ev.TpDecision,
        "ToolTraceItem": ev.ToolTraceItem,
        "Baglam": ev.Baglam,
        "ChatMessage": ev.ChatMessage,
        "InteractionRecord": ev.InteractionRecord,
        "InteractionIngestBatch": ev.InteractionIngestBatch,
        "BatchRejection": g.BatchRejection,
        "BatchAck": g.BatchAck,
        "DimScore": ev.DimScore,
        "Thresholds": ev.Thresholds,
        "InteractionScore": ev.InteractionScore,
        "Interaction": ev.Interaction,
        "InteractionList": ev.InteractionList,
        "DeploymentVersionRecord": ev.DeploymentVersionRecord,
        "RunCreateRequest": ev.RunCreateRequest,
        "RunRef": ev.RunRef,
        "RunSummary": ev.RunSummary,
        "Run": ev.Run,
        "TryRequest": ev.TryRequest,
        "TryEvent": ev.TryEvent,
        "RequirementRef": ev.RequirementRef,
        "AgentTestCreateRequest": ev.AgentTestCreateRequest,
        "AgentTestTicket": ev.AgentTestTicket,
        "CaseAuditRequest": ev.CaseAuditRequest,
        "CaseAuditResult": ev.CaseAuditResult,
        "DatasetImportResult": ev.DatasetImportResult,
        "DatasetGenerateRequest": ev.DatasetGenerateRequest,
        "JobRef": ev.JobRef,
    },
    "tp-ap-assistant-v1": {
        **_SHARED,
        "DeploymentVersion": ev.DeploymentVersion,
        "TpDecisionPart": ev.TpDecisionPart,
        "TpDecision": ev.TpDecision,
        "ToolTraceItem": ev.ToolTraceItem,
        "Baglam": ev.Baglam,
        "ChatMessage": ev.ChatMessage,
        "AssistantJobRequest": ta.AssistantJobRequest,
        "AssistantJobRef": ta.AssistantJobRef,
        "AssistantJobStatus": ta.AssistantJobStatus,
    },
}


def contracts_dir() -> Path:
    """Repo içindeki contracts/ klasörü (paket repo içinden kullanıldığında)."""
    return Path(__file__).resolve().parents[3] / "contracts"
