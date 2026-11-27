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


class InvestigationTraceResponse(InvestigationResponse):
    """Full investigation trace: the run plus its tasks and evidence (§10)."""

    tasks: list[AgentTaskResponse]
    evidence: list[EvidenceResponse]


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
