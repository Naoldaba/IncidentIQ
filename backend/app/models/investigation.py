"""Investigation, agent-task, and evidence models (SRS §9.1, §6.5, FR-09/11/12/13).

Phase 3 introduces the orchestration core. These three tables, together with
``AuditEvent`` (``app.models.audit``), let a single investigation coordinate
bounded specialist tasks asynchronously:

  - **Investigation** — one orchestrated run over an incident. Carries its
    lifecycle state (SRS §6.5 state machine), the orchestrator's plan, execution
    budgets + the counters that enforce them (FR-13), the model/provider metadata
    needed for reproducibility (§6.8), and a final summary.
  - **AgentTask** — one bounded unit of work delegated to a specialist agent
    (§6.3). Carries agent type, parent task, the validated structured input and
    schema-validated output (§6.3, FR-11), status, retry count, duration, and
    error details.
  - **Evidence** — a scoped, provenance-tracked fact an agent may cite (FR-12,
    FR-25). Agents reference evidence by id rather than receiving duplicated raw
    payloads (§9.2).

The *vocabularies* (statuses, agent types) and the *transition rules* live here
on the models so the API, the orchestrator, the worker, and the tests all share
one deterministic source of truth — never an LLM (SRS §6.8).
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    JSON,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

# --- Agent roster (SRS §6.2) --------------------------------------------------
# The full specialist roster is declared now so delegation records, task rows,
# and the trace UI share one vocabulary. Phase 3 only *implements* a stub Triage
# agent to prove the async loop; the remaining agents arrive in Phases 4–7.
AGENT_TRIAGE = "triage"
AGENT_CORRELATION = "correlation"
AGENT_REPOSITORY = "repository"
AGENT_HISTORICAL = "historical"
AGENT_RCA = "rca"
AGENT_REMEDIATION = "remediation"
AGENT_REPORTING = "reporting"

VALID_AGENT_TYPES = (
    AGENT_TRIAGE,
    AGENT_CORRELATION,
    AGENT_REPOSITORY,
    AGENT_HISTORICAL,
    AGENT_RCA,
    AGENT_REMEDIATION,
    AGENT_REPORTING,
)

# --- Investigation lifecycle (SRS §6.5) ---------------------------------------
# Queued → Planning → Running → {Awaiting Evidence | Awaiting Approval}
#        → {Completed | Partially Completed | Failed | Cancelled}
INV_QUEUED = "Queued"
INV_PLANNING = "Planning"
INV_RUNNING = "Running"
INV_AWAITING_EVIDENCE = "Awaiting Evidence"
INV_AWAITING_APPROVAL = "Awaiting Approval"
INV_COMPLETED = "Completed"
INV_PARTIALLY_COMPLETED = "Partially Completed"
INV_FAILED = "Failed"
INV_CANCELLED = "Cancelled"

VALID_INVESTIGATION_STATUSES = (
    INV_QUEUED,
    INV_PLANNING,
    INV_RUNNING,
    INV_AWAITING_EVIDENCE,
    INV_AWAITING_APPROVAL,
    INV_COMPLETED,
    INV_PARTIALLY_COMPLETED,
    INV_FAILED,
    INV_CANCELLED,
)

# Terminal investigation states — no further work is scheduled once reached. A
# ``Failed`` run must preserve the original incident data (SRS §6.5); nothing in
# finalization mutates the incident or its events.
TERMINAL_INVESTIGATION_STATUSES = frozenset(
    {INV_COMPLETED, INV_PARTIALLY_COMPLETED, INV_FAILED, INV_CANCELLED}
)

# Allowed investigation transitions (SRS §6.5). Deterministic and enforced by the
# orchestrator/worker, never by an agent (SRS §6.8).
VALID_INVESTIGATION_TRANSITIONS: dict[str, frozenset[str]] = {
    INV_QUEUED: frozenset({INV_PLANNING, INV_CANCELLED, INV_FAILED}),
    INV_PLANNING: frozenset({INV_RUNNING, INV_FAILED, INV_CANCELLED}),
    INV_RUNNING: frozenset(
        {
            INV_AWAITING_EVIDENCE,
            INV_AWAITING_APPROVAL,
            INV_COMPLETED,
            INV_PARTIALLY_COMPLETED,
            INV_FAILED,
            INV_CANCELLED,
        }
    ),
    INV_AWAITING_EVIDENCE: frozenset(
        {INV_RUNNING, INV_PARTIALLY_COMPLETED, INV_FAILED, INV_CANCELLED}
    ),
    INV_AWAITING_APPROVAL: frozenset(
        {INV_RUNNING, INV_COMPLETED, INV_PARTIALLY_COMPLETED, INV_FAILED, INV_CANCELLED}
    ),
    # Terminal states have no outgoing transitions.
    INV_COMPLETED: frozenset(),
    INV_PARTIALLY_COMPLETED: frozenset(),
    INV_FAILED: frozenset(),
    INV_CANCELLED: frozenset(),
}


def can_transition_investigation(current: str, target: str) -> bool:
    """True if ``current -> target`` is a permitted investigation move (§6.5)."""
    return target in VALID_INVESTIGATION_TRANSITIONS.get(current, frozenset())


# --- Agent-task lifecycle -----------------------------------------------------
# A task is claimed atomically (queued → running) so concurrent workers never run
# the same task twice (NFR-14). ``retrying`` marks a task awaiting a bounded retry
# after a transient failure (FR-35); ``skipped`` records an agent the orchestrator
# deliberately did not run (the reason is captured for the trace, §6.4 / Phase 4).
TASK_QUEUED = "queued"
TASK_RUNNING = "running"
TASK_RETRYING = "retrying"
TASK_SUCCEEDED = "succeeded"
TASK_FAILED = "failed"
TASK_SKIPPED = "skipped"
TASK_CANCELLED = "cancelled"

VALID_TASK_STATUSES = (
    TASK_QUEUED,
    TASK_RUNNING,
    TASK_RETRYING,
    TASK_SUCCEEDED,
    TASK_FAILED,
    TASK_SKIPPED,
    TASK_CANCELLED,
)

TERMINAL_TASK_STATUSES = frozenset(
    {TASK_SUCCEEDED, TASK_FAILED, TASK_SKIPPED, TASK_CANCELLED}
)
# Statuses that still need a worker to act on them (claim, re-run).
RUNNABLE_TASK_STATUSES = frozenset({TASK_QUEUED, TASK_RETRYING})


class Investigation(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One orchestrated investigation run over an incident (FR-09, §6.5)."""

    __tablename__ = "investigations"
    __table_args__ = (
        # One run number per incident; the orchestrator assigns the next integer
        # so re-investigations are distinguishable in history.
        UniqueConstraint("incident_id", "run_number", name="uq_investigation_run"),
    )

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
    run_number: Mapped[int] = mapped_column(Integer(), nullable=False, default=1)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default=INV_QUEUED)

    # The orchestrator's execution plan: which agents were selected/skipped and
    # why (§6.4). Structured JSON, surfaced read-only in the trace UI.
    plan: Mapped[dict | None] = mapped_column(JSON(), nullable=True)
    # Human-readable summary composed on completion (§6.6). Full report arrives
    # with the Reporting Agent in Phase 7.
    final_summary: Mapped[str | None] = mapped_column(Text(), nullable=True)

    # Model/provider metadata for reproducibility (§6.8, NFR). Populated when an
    # agent actually calls the model; the deterministic stub leaves it null.
    model_provider: Mapped[str | None] = mapped_column(String(64), nullable=True)
    model_name: Mapped[str | None] = mapped_column(String(128), nullable=True)

    # --- Execution budgets + live counters (FR-13, §6.7/§6.8, NFR-13) --------
    # Limits are copied onto the row at creation so an in-flight run is governed
    # by the budget it started with, and the counters make enforcement
    # *measurable* in the trace (AC-12).
    max_iterations: Mapped[int] = mapped_column(Integer(), nullable=False, default=10)
    max_model_calls: Mapped[int] = mapped_column(Integer(), nullable=False, default=20)
    max_tool_calls: Mapped[int] = mapped_column(Integer(), nullable=False, default=30)
    max_duration_seconds: Mapped[int] = mapped_column(
        Integer(), nullable=False, default=300
    )

    iterations_used: Mapped[int] = mapped_column(Integer(), nullable=False, default=0)
    model_calls_used: Mapped[int] = mapped_column(Integer(), nullable=False, default=0)
    tool_calls_used: Mapped[int] = mapped_column(Integer(), nullable=False, default=0)

    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    tasks: Mapped[list["AgentTask"]] = relationship(
        back_populates="investigation",
        cascade="all, delete-orphan",
        order_by="AgentTask.created_at",
    )
    evidence: Mapped[list["Evidence"]] = relationship(
        back_populates="investigation",
        cascade="all, delete-orphan",
        order_by="Evidence.created_at",
    )


class AgentTask(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One bounded task delegated to a specialist agent (§6.3, FR-11)."""

    __tablename__ = "agent_tasks"

    investigation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("investigations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Denormalized for cheap workspace-scoped queries/audit without a join.
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    agent_type: Mapped[str] = mapped_column(String(32), nullable=False)
    parent_task_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("agent_tasks.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=TASK_QUEUED, index=True
    )
    # Why the orchestrator selected or skipped this agent (§6.4). Always recorded.
    delegation_reason: Mapped[str | None] = mapped_column(Text(), nullable=True)

    # Validated structured input / schema-validated output (§6.3, FR-11). Stored
    # inline as the task's input/output "refs" (§9.1). ``schema_version`` records
    # the output contract version used (§6.3, §6.8).
    input_data: Mapped[dict | None] = mapped_column(JSON(), nullable=True)
    output_data: Mapped[dict | None] = mapped_column(JSON(), nullable=True)
    schema_version: Mapped[str | None] = mapped_column(String(16), nullable=True)

    retry_count: Mapped[int] = mapped_column(Integer(), nullable=False, default=0)
    max_retries: Mapped[int] = mapped_column(Integer(), nullable=False, default=2)
    # Error class/message when a run fails (sanitized — never secrets, NFR-07).
    error_details: Mapped[str | None] = mapped_column(Text(), nullable=True)

    # Which worker currently owns the task; set on atomic claim (NFR-14).
    worker_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    duration_ms: Mapped[int | None] = mapped_column(Integer(), nullable=True)

    investigation: Mapped["Investigation"] = relationship(back_populates="tasks")


class Evidence(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A scoped, provenance-tracked fact an agent may cite (FR-12, FR-25, §9.2).

    Evidence is attached to exactly one investigation and exposed only within that
    incident's shared context (FR-12). Factual agent claims cite evidence ids;
    agents reference evidence rather than receiving duplicated raw payloads (§9.2).
    """

    __tablename__ = "evidence"

    investigation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("investigations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # The task that produced this evidence, when applicable (provenance).
    produced_by_task_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("agent_tasks.id", ondelete="SET NULL"),
        nullable=True,
    )

    # What kind of source this points at ("event" | "incident" | "github" | ...)
    # and the reference into that source (§9.1). The reference is an id/locator,
    # not duplicated raw content.
    source_type: Mapped[str] = mapped_column(String(32), nullable=False)
    source_reference: Mapped[str] = mapped_column(String(512), nullable=False)

    # A short, redacted, human-readable summary safe to show in the UI and cite in
    # prompts; the raw content stays in its source table (§9.2).
    content_summary: Mapped[str | None] = mapped_column(Text(), nullable=True)
    # Whether redaction was applied to the summary (§9.2 provenance).
    redaction_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="none"
    )
    # Why this evidence is relevant to the investigation (§9.1).
    relevance_rationale: Mapped[str | None] = mapped_column(Text(), nullable=True)

    investigation: Mapped["Investigation"] = relationship(back_populates="evidence")
