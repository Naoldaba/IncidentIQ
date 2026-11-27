"""Append-only audit recording (FR-34, NFR-17, §9.1).

A single helper the orchestrator, runner, and API use to write ``AuditEvent``
rows. The trail is append-only by convention — we only ever insert — so agent
runs, delegated tasks, tool decisions, results, errors, approvals, and user
actions form a faithful, timestamped history (FR-34).

Callers pass only sanitized metadata: never secrets, raw payloads, or credentials
(NFR-01, NFR-07). The function does not commit — it adds to the caller's session
so the audit row shares the transaction of the operation it records.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.models.audit import (
    ACTOR_SYSTEM,
    OUTCOME_SUCCESS,
    AuditEvent,
)


def record_audit(
    db: Session,
    *,
    workspace_id: uuid.UUID,
    operation: str,
    actor_kind: str = ACTOR_SYSTEM,
    actor_id: str | None = None,
    actor_label: str | None = None,
    target_type: str | None = None,
    target_id: str | uuid.UUID | None = None,
    outcome: str = OUTCOME_SUCCESS,
    correlation_id: str | uuid.UUID | None = None,
    metadata: dict[str, Any] | None = None,
    message: str | None = None,
) -> AuditEvent:
    """Add one audit row to ``db`` (not committed here) and return it (FR-34)."""
    event = AuditEvent(
        workspace_id=workspace_id,
        actor_kind=actor_kind,
        actor_id=actor_id,
        actor_label=actor_label,
        operation=operation,
        target_type=target_type,
        target_id=str(target_id) if target_id is not None else None,
        outcome=outcome,
        correlation_id=str(correlation_id) if correlation_id is not None else None,
        event_metadata=metadata,
        message=message,
    )
    db.add(event)
    return event
