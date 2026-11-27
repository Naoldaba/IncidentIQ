"""Scoped shared investigation context (SRS §6.3, FR-12, §12).

Agents access a **shared investigation context scoped to a single incident**,
containing only evidence authorized for that incident (FR-12). This module builds
that context as a read-only snapshot of safe, redacted data:

  - the incident and its normalized events (never raw payloads — those stay
    referenced by id, §9.2);
  - evidence records already gathered in this investigation;
  - the structured outputs of completed sibling tasks (§6.3 — agents collaborate
    through persisted task results, not uncontrolled agent-to-agent calls).

What agents **never** get: integration secrets, DB credentials, another incident's
data, or another workspace's anything (§6.7, §12). The context carries a
``WorkspacePolicy`` so an agent's *proposed* tool request can be evaluated by the
backend policy layer (``policy.evaluate_tool_request``) — the agent itself holds
no authority.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.event import Event
from app.models.incident import Incident
from app.models.integration import Integration, STATUS_CONNECTED
from app.models.investigation import (
    AgentTask,
    Evidence,
    Investigation,
    TASK_SUCCEEDED,
)
from app.orchestration.policy import WorkspacePolicy


@dataclass(frozen=True)
class EventView:
    """A redacted, read-only view of one event (safe for prompts/UI)."""

    id: str
    title: str
    level: str | None
    service_name: str
    environment: str | None
    error_type: str | None
    error_message: str | None
    fingerprint: str | None
    trace_id: str | None
    occurred_at: str


@dataclass(frozen=True)
class EvidenceView:
    id: str
    source_type: str
    source_reference: str
    content_summary: str | None
    relevance_rationale: str | None


@dataclass(frozen=True)
class TaskResultView:
    task_id: str
    agent_type: str
    output_data: dict | None


@dataclass(frozen=True)
class IncidentView:
    id: str
    title: str
    description: str | None
    severity: str
    status: str
    service_name: str
    environment: str | None
    service_registered: bool
    event_count: int


@dataclass(frozen=True)
class InvestigationContext:
    """Immutable, scoped snapshot handed to an agent (FR-12)."""

    investigation_id: str
    workspace_id: str
    incident: IncidentView
    events: tuple[EventView, ...]
    evidence: tuple[EvidenceView, ...]
    prior_results: tuple[TaskResultView, ...]
    policy: WorkspacePolicy = field(default_factory=WorkspacePolicy)


def load_workspace_policy(db: Session, workspace_id: uuid.UUID) -> WorkspacePolicy:
    """Build the tool-authorization policy from connected integrations (§6.7)."""
    rows = db.scalars(
        select(Integration).where(
            Integration.workspace_id == workspace_id,
            Integration.connection_status == STATUS_CONNECTED,
        )
    )
    connected = frozenset(r.provider for r in rows)
    return WorkspacePolicy(connected_integrations=connected)


def _event_view(event: Event) -> EventView:
    return EventView(
        id=str(event.id),
        title=event.title,
        level=event.level,
        service_name=event.service_name,
        environment=event.environment,
        error_type=event.error_type,
        error_message=event.error_message,  # already redacted at intake (§9.2)
        fingerprint=event.fingerprint,
        trace_id=event.trace_id,
        occurred_at=event.occurred_at.isoformat() if event.occurred_at else "",
    )


def build_context(db: Session, investigation: Investigation) -> InvestigationContext:
    """Assemble the scoped shared context for ``investigation`` (FR-12)."""
    incident = db.get(Incident, investigation.incident_id)
    assert incident is not None  # investigation FK guarantees the incident exists

    events = db.scalars(
        select(Event)
        .where(Event.incident_id == incident.id)
        .order_by(Event.occurred_at)
    ).all()

    evidence = db.scalars(
        select(Evidence)
        .where(Evidence.investigation_id == investigation.id)
        .order_by(Evidence.created_at)
    ).all()

    results = db.scalars(
        select(AgentTask)
        .where(
            AgentTask.investigation_id == investigation.id,
            AgentTask.status == TASK_SUCCEEDED,
        )
        .order_by(AgentTask.finished_at)
    ).all()

    return InvestigationContext(
        investigation_id=str(investigation.id),
        workspace_id=str(investigation.workspace_id),
        incident=IncidentView(
            id=str(incident.id),
            title=incident.title,
            description=incident.description,
            severity=incident.severity,
            status=incident.status,
            service_name=incident.service_name,
            environment=incident.environment,
            service_registered=incident.service_id is not None,
            event_count=incident.event_count,
        ),
        events=tuple(_event_view(e) for e in events),
        evidence=tuple(
            EvidenceView(
                id=str(ev.id),
                source_type=ev.source_type,
                source_reference=ev.source_reference,
                content_summary=ev.content_summary,
                relevance_rationale=ev.relevance_rationale,
            )
            for ev in evidence
        ),
        prior_results=tuple(
            TaskResultView(
                task_id=str(t.id),
                agent_type=t.agent_type,
                output_data=t.output_data,
            )
            for t in results
        ),
        policy=load_workspace_policy(db, investigation.workspace_id),
    )
