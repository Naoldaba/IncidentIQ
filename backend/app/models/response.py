"""Phase 7 response & reporting models (SRS §9.1, FR-26/27/28/29/32).

Three new tables support the response workflow:

  - **RemediationPlan** — actionable recommendations the Remediation Agent
    produces, with expected benefit, risk, prerequisites, and rollback
    considerations (FR-26). Each plan is tied to an investigation run and
    persisted by the runner on the agent's behalf (agents never write to the
    DB, §6.3).
  - **ActionLog** — records every approval-controlled external action: the
    action proposed, who approved/rejected it, the execution result, and the
    external reference (FR-27, FR-28, §12). Production-changing actions are
    **excluded** (§3.3).
  - **IncidentNote** — user-authored notes, corrections, and resolution
    evidence attached to an incident (FR-32, §4.4). The UI distinguishes
    notes from AI-generated findings (§10).
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

# --- Remediation plan statuses ------------------------------------------------
PLAN_DRAFT = "draft"
PLAN_APPROVED = "approved"
PLAN_REJECTED = "rejected"
PLAN_EXECUTED = "executed"
VALID_PLAN_STATUSES = (PLAN_DRAFT, PLAN_APPROVED, PLAN_REJECTED, PLAN_EXECUTED)

# --- Action types (FR-27, FR-28, §12) ----------------------------------------
ACTION_GITHUB_ISSUE = "github_issue_creation"
ACTION_NOTIFICATION = "notification"
VALID_ACTION_TYPES = (ACTION_GITHUB_ISSUE, ACTION_NOTIFICATION)

# --- Action decision (FR-27) -------------------------------------------------
DECISION_PENDING = "pending"
DECISION_APPROVED = "approved"
DECISION_REJECTED = "rejected"
VALID_DECISIONS = (DECISION_PENDING, DECISION_APPROVED, DECISION_REJECTED)

# --- Action execution outcomes ------------------------------------------------
EXEC_PENDING = "pending"
EXEC_SUCCESS = "success"
EXEC_FAILED = "failed"
EXEC_SKIPPED = "skipped"
VALID_EXEC_OUTCOMES = (EXEC_PENDING, EXEC_SUCCESS, EXEC_FAILED, EXEC_SKIPPED)

# --- Note kinds (FR-32, §10) -------------------------------------------------
NOTE_USER = "note"
NOTE_CORRECTION = "correction"
NOTE_RESOLUTION = "resolution"
VALID_NOTE_KINDS = (NOTE_USER, NOTE_CORRECTION, NOTE_RESOLUTION)


class RemediationPlan(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Actionable remediation recommendation from the Remediation Agent (FR-26)."""

    __tablename__ = "remediation_plans"

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    incident_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    investigation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("investigations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    produced_by_task_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("agent_tasks.id", ondelete="SET NULL"),
        nullable=True,
    )

    title: Mapped[str] = mapped_column(String(500), nullable=False)
    description: Mapped[str] = mapped_column(Text(), nullable=False)
    expected_benefit: Mapped[str | None] = mapped_column(Text(), nullable=True)
    risk_assessment: Mapped[str | None] = mapped_column(Text(), nullable=True)
    prerequisites: Mapped[list | None] = mapped_column(JSON(), nullable=True)
    verification_steps: Mapped[list | None] = mapped_column(JSON(), nullable=True)
    rollback_considerations: Mapped[str | None] = mapped_column(Text(), nullable=True)

    rank: Mapped[int] = mapped_column(Integer(), nullable=False, default=1)
    confidence: Mapped[float | None] = mapped_column(
        nullable=True,
    )
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=PLAN_DRAFT,
    )


class ActionLog(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Approval-controlled external action record (FR-27, FR-28, §12).

    Every approval-gated action is recorded here before execution. The approver,
    decision, and execution result are captured so the audit trail is complete
    (NFR-17). Production-changing actions are **excluded** (§3.3, §12).
    """

    __tablename__ = "action_logs"

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    incident_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    investigation_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("investigations.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    action_type: Mapped[str] = mapped_column(String(64), nullable=False)
    action_details: Mapped[dict] = mapped_column(JSON(), nullable=False)

    # --- Approval (FR-27, §12) ------------------------------------------------
    decision: Mapped[str] = mapped_column(
        String(16), nullable=False, default=DECISION_PENDING,
    )
    decided_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    decided_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )
    decision_rationale: Mapped[str | None] = mapped_column(Text(), nullable=True)

    # --- Execution result (§12) -----------------------------------------------
    execution_outcome: Mapped[str] = mapped_column(
        String(16), nullable=False, default=EXEC_PENDING,
    )
    execution_error: Mapped[str | None] = mapped_column(Text(), nullable=True)
    external_reference: Mapped[str | None] = mapped_column(
        String(500), nullable=True,
    )
    external_url: Mapped[str | None] = mapped_column(String(500), nullable=True)


class IncidentNote(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """User-authored note, correction, or resolution evidence (FR-32, §4.4)."""

    __tablename__ = "incident_notes"

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    incident_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    author_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=False,
    )

    kind: Mapped[str] = mapped_column(String(16), nullable=False, default=NOTE_USER)
    content: Mapped[str] = mapped_column(Text(), nullable=False)
    is_resolution_evidence: Mapped[bool] = mapped_column(
        Boolean(), nullable=False, default=False,
    )
