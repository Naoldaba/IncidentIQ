"""Phase 7 response & reporting schemas (FR-26/27/28/29/32, §10)."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.response import VALID_NOTE_KINDS


class RemediationPlanResponse(BaseModel):
    """Remediation recommendation from the Remediation Agent (FR-26, §10)."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    incident_id: uuid.UUID
    investigation_id: uuid.UUID
    title: str
    description: str
    expected_benefit: str | None
    risk_assessment: str | None
    prerequisites: list[str] | None
    verification_steps: list[str] | None
    rollback_considerations: str | None
    rank: int
    confidence: float | None
    status: str
    produced_by_task_id: uuid.UUID | None
    created_at: datetime


class ActionLogResponse(BaseModel):
    """Approval-controlled action record (FR-27, FR-28, §12, §10)."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    incident_id: uuid.UUID
    investigation_id: uuid.UUID | None
    action_type: str
    action_details: dict
    decision: str
    decided_by_user_id: uuid.UUID | None
    decided_at: datetime | None
    decision_rationale: str | None
    execution_outcome: str
    execution_error: str | None
    external_reference: str | None
    external_url: str | None
    created_at: datetime


class ActionApprovalRequest(BaseModel):
    """Approve or reject an action (FR-27)."""

    rationale: str | None = None


class ActionProposalRequest(BaseModel):
    """Propose a new action requiring approval (FR-27)."""

    incident_id: uuid.UUID
    investigation_id: uuid.UUID | None = None
    action_type: str
    action_details: dict = Field(default_factory=dict)


class IncidentNoteResponse(BaseModel):
    """User-authored note, correction, or resolution evidence (FR-32, §10)."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    incident_id: uuid.UUID
    author_id: uuid.UUID
    kind: str
    content: str
    is_resolution_evidence: bool
    created_at: datetime
    updated_at: datetime


class IncidentNoteCreate(BaseModel):
    """Create a note, correction, or resolution entry (FR-32, §4.4)."""

    kind: str = Field(default="note")
    content: str = Field(min_length=1, max_length=5000)
    is_resolution_evidence: bool = False

    @field_validator("kind")
    @classmethod
    def _valid_kind(cls, v: str) -> str:
        v = v.strip().lower()
        if v not in VALID_NOTE_KINDS:
            raise ValueError(f"kind must be one of {VALID_NOTE_KINDS}")
        return v


class InvestigationReportResponse(BaseModel):
    """Structured investigation report from the Reporting Agent (FR-29, §6.6)."""

    report_title: str
    executive_summary: str
    sections: list[dict]
    timeline_summary: str
    severity: str
    risk_score: int | None
    risk_priority: str | None
    affected_services: list[str]
    related_incident_count: int
    hypothesis_count: int
    recommendation_count: int
    uncertainty_explanation: str
    execution_summary: str
    is_postmortem: bool
    evidence_refs: list[str]
