"""Investigation, agent-task, evidence, and audit response schemas (§10, FR-34).

These back the Investigation Trace UI (SRS §10): agent tasks, status, delegation
rationale, outputs, evidence references, errors, retries, and run status — plus the
audit trail (FR-34, AC-16). Nothing here exposes secrets, raw payloads, or hidden
chain-of-thought (NFR-01, §10): only normalized, already-redacted fields and
concise task summaries are serialized.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class AgentTaskResponse(BaseModel):
    """One delegated agent task in the trace (§6.3, §10)."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    agent_type: str
    parent_task_id: uuid.UUID | None
    status: str
    delegation_reason: str | None
    schema_version: str | None
    retry_count: int
    max_retries: int
    error_details: str | None
    duration_ms: int | None
    input_data: dict | None
    output_data: dict | None
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime


class EvidenceResponse(BaseModel):
    """A scoped evidence record an agent cited (FR-25, §9.2)."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    source_type: str
    source_reference: str
    content_summary: str | None
    relevance_rationale: str | None
    redaction_status: str
    produced_by_task_id: uuid.UUID | None
    created_at: datetime


class RelatedIncidentResponse(BaseModel):
    """A correlation link plus the related incident's summary (FR-16, §10)."""

    id: uuid.UUID  # the IncidentRelation id
    related_incident_id: uuid.UUID
    related_incident_title: str | None
    related_incident_service: str | None
    related_incident_severity: str | None
    related_incident_status: str | None
    relation_type: str
    confidence: float | None
    signals: list[str] | None
    rationale: str | None
    produced_by_task_id: uuid.UUID | None
    created_at: datetime


class ChangeReferenceResponse(BaseModel):
    """A code change linked to the incident — never proof (FR-19/20, §10)."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    repo_full_name: str
    change_type: str
    external_id: str
    title: str | None
    author: str | None
    url: str | None
    changed_files: list | None
    changed_at: datetime | None
    confidence: float | None
    signals: list[str] | None
    correlation_rationale: str | None
    is_proof: bool
    produced_by_task_id: uuid.UUID | None
    created_at: datetime


class HypothesisResponse(BaseModel):
    """A ranked competing root-cause hypothesis (FR-23/24, §10)."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    rank: int
    statement: str
    rationale: str | None
    supporting_evidence: list[str] | None
    contradicting_evidence: list[str] | None
    missing_information: list[str] | None
    confidence: float | None
    status: str
    produced_by_task_id: uuid.UUID | None
    created_at: datetime


class BudgetDimension(BaseModel):
    """Used vs. limit for one budget dimension (explainability, FR-13)."""

    used: int
    limit: int


class InvestigationResponse(BaseModel):
    """Investigation summary row (§6.5, §6.6)."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    incident_id: uuid.UUID
    run_number: int
    status: str
    final_summary: str | None
    model_provider: str | None
    model_name: str | None
    plan: dict | None
    iterations_used: int
    model_calls_used: int
    tool_calls_used: int
    max_iterations: int
    max_model_calls: int
    max_tool_calls: int
    max_duration_seconds: int
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime


class HistoricalMatchResponse(BaseModel):
    """A similar historical incident surfaced in the investigation (FR-21, §10)."""

    record_id: uuid.UUID
    source_incident_id: uuid.UUID
    title: str
    summary: str
    root_cause: str | None
    resolution: str | None
    service_name: str
    environment: str | None
    severity: str
    incident_type: str | None
    similarity: float
    has_embedding: bool = True


class InvestigationFindings(BaseModel):
    """The investigation findings surfaced in the trace + incident detail (§10)."""

    related_incidents: list[RelatedIncidentResponse] = []
    change_references: list[ChangeReferenceResponse] = []
    hypotheses: list[HypothesisResponse] = []
    historical_matches: list[HistoricalMatchResponse] = []


class InvestigationTraceResponse(InvestigationResponse):
    """Full investigation trace: the run plus its tasks, evidence, and findings (§10)."""

    tasks: list[AgentTaskResponse]
    evidence: list[EvidenceResponse]
    related_incidents: list[RelatedIncidentResponse] = []
    change_references: list[ChangeReferenceResponse] = []
    hypotheses: list[HypothesisResponse] = []
    historical_matches: list[HistoricalMatchResponse] = []


class AuditEventResponse(BaseModel):
    """One append-only audit row (FR-34, NFR-17, AC-16)."""

    id: uuid.UUID
    actor_kind: str
    actor_id: str | None
    actor_label: str | None
    operation: str
    target_type: str | None
    target_id: str | None
    outcome: str
    correlation_id: str | None
    metadata: dict | None
    message: str | None
    created_at: datetime
