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
from app.models.service import Service
from app.orchestration.dependency_graph import load_workspace_graph, neighborhood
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
class CandidateIncidentView:
    """A scoped, read-only view of another incident the Correlation Agent may link.

    Bounded to the same workspace and a time window around the incident under
    investigation (§12, §6.7). Carries only the deterministic matching signals the
    correlation engine compares — fingerprint, trace id, service — never raw
    payloads (§9.2).
    """

    id: str
    title: str
    service_name: str
    environment: str | None
    severity: str
    status: str
    fingerprint: str | None
    # Distinct trace ids seen on this candidate's events (bounded).
    trace_ids: tuple[str, ...]
    first_seen_at: str
    last_seen_at: str
    event_count: int


@dataclass(frozen=True)
class RepoChangeView:
    """A read-only view of one retrieved code change (commit/PR) for the incident.

    Fetched by the backend GitHub client (never by the agent — the token stays
    server-side, §8.2) and size-limited/redacted before it reaches the agent
    (§6.7). ``changed_at`` is an ISO timestamp string.
    """

    change_type: str  # "commit" | "pull_request"
    external_id: str  # sha or PR number
    title: str | None
    author: str | None
    url: str | None
    changed_at: str | None
    changed_files: tuple[dict, ...]
    repo_full_name: str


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
    fingerprint: str | None = None


@dataclass(frozen=True)
class DependencyRelation:
    """One directed dependency edge touching the incident's service (FR-17)."""

    service_name: str
    environment: str | None
    dependency_type: str
    # "depends_on"      → the incident service relies on ``service_name``
    #                     (a candidate upstream cause);
    # "depended_on_by"  → ``service_name`` relies on the incident service
    #                     (a candidate blast-radius target).
    direction: str


DIRECTION_DEPENDS_ON = "depends_on"
DIRECTION_DEPENDED_ON_BY = "depended_on_by"


@dataclass(frozen=True)
class DependencyContext:
    """Scoped dependency relationships of the incident's registered service.

    Exposed to the orchestrator's shared context (FR-12) so the Phase 4 Correlation
    Agent can reason over dependency relationships (FR-16) and the Phase 5 risk
    engine can derive its dependency-impact factor (§4.7). Direct relationships are
    listed by name; transitive reach is summarised as counts to keep the context
    bounded (§6.7). ``None`` on the context when the incident's service is not
    registered (there is then no node to traverse from).
    """

    service_id: str
    # Services the incident's service relies on (direct successors).
    dependencies: tuple[DependencyRelation, ...]
    # Services that rely on the incident's service (direct predecessors).
    dependents: tuple[DependencyRelation, ...]
    # Full transitive reach (includes direct), for blast-radius / cause scope.
    transitive_dependency_count: int
    transitive_dependent_count: int


@dataclass(frozen=True)
class HistoricalMatchView:
    """A read-only view of one similar historical incident (FR-21).

    Pre-fetched by the runner from the knowledge service so the Historical
    Intelligence Agent can reason over matches without DB access (§6.3).
    """

    record_id: str
    source_incident_id: str
    title: str
    summary: str
    root_cause: str | None
    resolution: str | None
    service_name: str
    environment: str | None
    severity: str
    incident_type: str | None
    similarity: float
    service_match: bool
    severity_match: bool
    type_match: bool


@dataclass(frozen=True)
class InvestigationContext:
    """Immutable, scoped snapshot handed to an agent (FR-12)."""

    investigation_id: str
    workspace_id: str
    incident: IncidentView
    events: tuple[EventView, ...]
    evidence: tuple[EvidenceView, ...]
    prior_results: tuple[TaskResultView, ...]
    dependencies: DependencyContext | None = None
    # Other incidents the Correlation Agent may relate this one to (FR-16).
    candidate_incidents: tuple[CandidateIncidentView, ...] = ()
    # Code changes retrieved for the Repository Intelligence Agent (FR-19/20).
    # Populated by the runner's policy-gated retrieval only for that agent's task;
    # empty for every other agent.
    repo_changes: tuple[RepoChangeView, ...] = ()
    # How ``repo_changes`` were retrieved: "live", "fixture", or None.
    repo_retrieval_mode: str | None = None
    # Repository mapped to the incident's service, if any (FR-02) — lets the
    # orchestrator decide whether to delegate Repository Intelligence (FR-10).
    repo_full_name: str | None = None
    # Historical matches retrieved for the Historical Intelligence Agent (FR-21).
    # Populated by the runner's knowledge retrieval only for that agent's task.
    historical_matches: tuple[HistoricalMatchView, ...] = ()
    knowledge_retrieval_mode: str | None = None
    # LLM analysis injected by the runner when Gemini is configured (§7.1).
    # Agents use this to enrich their deterministic output; None when unavailable.
    llm_analysis: dict | None = None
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


def _build_dependency_context(
    db: Session, workspace_id: uuid.UUID, service_id: uuid.UUID
) -> DependencyContext:
    """Resolve the incident service's dependency relationships by name (FR-17).

    Builds the workspace dependency graph (NetworkX), traverses the neighbourhood of
    ``service_id``, and maps the neighbouring node ids back to service names/types.
    Scoped to the workspace throughout (§12).
    """
    graph = load_workspace_graph(db, workspace_id)
    hood = neighborhood(graph, str(service_id))

    # Name/environment lookup for every service in the workspace (one query).
    services = db.scalars(select(Service).where(Service.workspace_id == workspace_id)).all()
    by_id = {str(s.id): s for s in services}

    def _relation(neighbor_id: str, direction: str) -> DependencyRelation | None:
        svc = by_id.get(neighbor_id)
        if svc is None:
            return None
        if direction == DIRECTION_DEPENDS_ON:
            dep_type = graph.get_edge_data(str(service_id), neighbor_id)
        else:
            dep_type = graph.get_edge_data(neighbor_id, str(service_id))
        return DependencyRelation(
            service_name=svc.name,
            environment=svc.environment,
            dependency_type=(dep_type or {}).get("dependency_type", "depends-on"),
            direction=direction,
        )

    dependencies = tuple(
        rel
        for nid in hood.direct_dependencies
        if (rel := _relation(nid, DIRECTION_DEPENDS_ON)) is not None
    )
    dependents = tuple(
        rel
        for nid in hood.direct_dependents
        if (rel := _relation(nid, DIRECTION_DEPENDED_ON_BY)) is not None
    )
    return DependencyContext(
        service_id=str(service_id),
        dependencies=dependencies,
        dependents=dependents,
        transitive_dependency_count=len(hood.transitive_dependencies),
        transitive_dependent_count=len(hood.transitive_dependents),
    )


# Time window (days) around the incident within which another incident is a
# correlation candidate. Bounded so the candidate set stays small (§6.7).
_CANDIDATE_WINDOW_DAYS = 7
_CANDIDATE_LIMIT = 50
_CANDIDATE_TRACE_LIMIT = 10


def _build_candidate_incidents(
    db: Session, investigation: Investigation, incident: Incident
) -> tuple[CandidateIncidentView, ...]:
    """Other incidents in the workspace near this one in time (FR-16, §12).

    Scoped to the workspace and a time window around the incident; excludes the
    incident itself. Each candidate carries only the deterministic signals the
    correlation engine compares (fingerprint, trace ids, service).
    """
    from datetime import timedelta

    window = timedelta(days=_CANDIDATE_WINDOW_DAYS)
    lower = incident.first_seen_at - window
    upper = incident.last_seen_at + window

    rows = db.scalars(
        select(Incident)
        .where(
            Incident.workspace_id == investigation.workspace_id,
            Incident.id != incident.id,
            Incident.last_seen_at >= lower,
            Incident.first_seen_at <= upper,
        )
        .order_by(Incident.last_seen_at.desc())
        .limit(_CANDIDATE_LIMIT)
    ).all()

    candidates: list[CandidateIncidentView] = []
    for row in rows:
        trace_ids = tuple(
            t
            for t in db.scalars(
                select(Event.trace_id)
                .where(Event.incident_id == row.id, Event.trace_id.is_not(None))
                .distinct()
                .limit(_CANDIDATE_TRACE_LIMIT)
            ).all()
            if t
        )
        candidates.append(
            CandidateIncidentView(
                id=str(row.id),
                title=row.title,
                service_name=row.service_name,
                environment=row.environment,
                severity=row.severity,
                status=row.status,
                fingerprint=row.fingerprint,
                trace_ids=trace_ids,
                first_seen_at=row.first_seen_at.isoformat() if row.first_seen_at else "",
                last_seen_at=row.last_seen_at.isoformat() if row.last_seen_at else "",
                event_count=row.event_count,
            )
        )
    return tuple(candidates)


def build_context(db: Session, investigation: Investigation) -> InvestigationContext:
    """Assemble the scoped shared context for ``investigation`` (FR-12)."""
    incident = db.get(Incident, investigation.incident_id)
    assert incident is not None  # investigation FK guarantees the incident exists

    # Dependency relationships are available only when the incident is attributed
    # to a registered service (there is otherwise no node to traverse from).
    dependencies: DependencyContext | None = None
    repo_full_name: str | None = None
    if incident.service_id is not None:
        dependencies = _build_dependency_context(
            db, investigation.workspace_id, incident.service_id
        )
        service = db.get(Service, incident.service_id)
        repo_full_name = service.repo_full_name if service else None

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
            fingerprint=incident.fingerprint,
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
        dependencies=dependencies,
        candidate_incidents=_build_candidate_incidents(db, investigation, incident),
        repo_full_name=repo_full_name,
        policy=load_workspace_policy(db, investigation.workspace_id),
    )
