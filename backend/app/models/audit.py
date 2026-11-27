"""Immutable-style audit event model (SRS §9.1, FR-34, NFR-17).

Every agent run, delegated task, tool call, result, error, approval, and user
action is recorded here with a timestamp (FR-34). Audit rows are **append-only**
by convention — the application only ever inserts — so the trail stays a faithful
history (NFR-17). Metadata is sanitized before storage: never secrets, never raw
credentials (NFR-01, NFR-07).

The ``correlation_id`` ties related audit rows together (e.g. every row emitted
while processing one investigation run) so the trace UI and failure analysis can
reconstruct a single workflow.
"""

from __future__ import annotations

import uuid

from sqlalchemy import JSON, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

# Actor kinds. Deterministic backend operations and agent runs are both audited;
# the kind distinguishes a human action from an automated one (§12, §6.8).
ACTOR_USER = "user"
ACTOR_AGENT = "agent"
ACTOR_ORCHESTRATOR = "orchestrator"
ACTOR_SYSTEM = "system"
VALID_ACTOR_KINDS = (ACTOR_USER, ACTOR_AGENT, ACTOR_ORCHESTRATOR, ACTOR_SYSTEM)

# Outcomes of an audited operation.
OUTCOME_SUCCESS = "success"
OUTCOME_FAILURE = "failure"
OUTCOME_REJECTED = "rejected"
OUTCOME_PENDING = "pending"
VALID_OUTCOMES = (OUTCOME_SUCCESS, OUTCOME_FAILURE, OUTCOME_REJECTED, OUTCOME_PENDING)


class AuditEvent(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "audit_events"

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # Who/what performed the operation (§9.1). ``actor_kind`` is one of
    # VALID_ACTOR_KINDS; ``actor_id`` is a user id for human actions, or an agent
    # type / component name for automated ones, and ``actor_label`` is a
    # display-friendly name.
    actor_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    actor_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    actor_label: Mapped[str | None] = mapped_column(String(200), nullable=True)

    # The operation performed and the target it acted on (§9.1).
    operation: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    target_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    target_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)

    outcome: Mapped[str] = mapped_column(String(16), nullable=False, default=OUTCOME_SUCCESS)

    # Ties related audit rows into one workflow (e.g. an investigation run id).
    correlation_id: Mapped[str | None] = mapped_column(
        String(128), nullable=True, index=True
    )

    # Sanitized structured context (§9.1) — never secrets or raw payloads (NFR-01).
    event_metadata: Mapped[dict | None] = mapped_column("metadata", JSON(), nullable=True)
    message: Mapped[str | None] = mapped_column(Text(), nullable=True)
