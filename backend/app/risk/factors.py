"""Factor normalization for the risk assessment engine (§4.7).

Each risk factor is normalized to a documented 0–100 scale. This module
gathers factor values from incident, service, and investigation data and
normalizes them. When a factor's input is unavailable, it returns ``None``
so the engine can apply the configured missing-data policy.

Normalization scales (documented per §4.7):

  service_criticality — from Service.criticality tier:
      critical=100, high=75, medium=50, low=25, unset=None

  user_impact — from incident event count relative to thresholds:
      0=0, 1–5=25, 6–20=50, 21–100=75, >100=100

  error_rate — from triage output error_rate_severity or event frequency:
      Maps triage-recommended severity → score, or None if unavailable.

  availability_impact — from triage output availability_assessment:
      "total_outage"=100, "major_degradation"=75, "partial_degradation"=50,
      "minor_impact"=25, unset=None

  incident_duration — minutes since first_seen_at:
      0–5=10, 6–15=30, 16–60=50, 61–240=75, >240=100

  dependency_impact — from service dependency graph:
      No deps registered=None, 0 dependents=10, 1–2=40, 3–5=65, >5=90
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.models.incident import Incident
from app.models.investigation import AgentTask, AGENT_TRIAGE, TASK_SUCCEEDED, Investigation
from app.models.risk import (
    FACTOR_AVAILABILITY_IMPACT,
    FACTOR_DEPENDENCY_IMPACT,
    FACTOR_ERROR_RATE,
    FACTOR_INCIDENT_DURATION,
    FACTOR_SERVICE_CRITICALITY,
    FACTOR_USER_IMPACT,
)
from app.models.service import Service


# --- Individual factor normalizers -------------------------------------------

CRITICALITY_SCORES = {
    "critical": 100.0,
    "high": 75.0,
    "medium": 50.0,
    "low": 25.0,
}


def normalize_service_criticality(service: Service | None) -> float | None:
    if service is None or not service.criticality:
        return None
    return CRITICALITY_SCORES.get(service.criticality.lower())


def normalize_user_impact(event_count: int) -> float:
    if event_count <= 0:
        return 0.0
    if event_count <= 5:
        return 25.0
    if event_count <= 20:
        return 50.0
    if event_count <= 100:
        return 75.0
    return 100.0


SEVERITY_ERROR_RATE_SCORES = {
    "critical": 100.0,
    "high": 75.0,
    "medium": 50.0,
    "low": 25.0,
}


def normalize_error_rate(triage_output: dict | None, incident_severity: str) -> float | None:
    if triage_output and triage_output.get("error_rate_severity"):
        return SEVERITY_ERROR_RATE_SCORES.get(
            triage_output["error_rate_severity"].lower()
        )
    return SEVERITY_ERROR_RATE_SCORES.get(incident_severity.lower())


AVAILABILITY_SCORES = {
    "total_outage": 100.0,
    "major_degradation": 75.0,
    "partial_degradation": 50.0,
    "minor_impact": 25.0,
    "no_impact": 0.0,
}


def normalize_availability_impact(triage_output: dict | None) -> float | None:
    if not triage_output:
        return None
    assessment = triage_output.get("availability_assessment")
    if not assessment:
        return None
    return AVAILABILITY_SCORES.get(assessment.lower())


def normalize_incident_duration(first_seen_at: datetime) -> float:
    now = datetime.now(timezone.utc)
    first = first_seen_at
    if first.tzinfo is None:
        first = first.replace(tzinfo=timezone.utc)
    minutes = max(0.0, (now - first).total_seconds() / 60.0)
    if minutes <= 5:
        return 10.0
    if minutes <= 15:
        return 30.0
    if minutes <= 60:
        return 50.0
    if minutes <= 240:
        return 75.0
    return 100.0


def normalize_dependency_impact(
    db: Session, service: Service | None, workspace_id: uuid.UUID
) -> float | None:
    """Score based on how many other services depend on this one."""
    if service is None:
        return None
    from app.orchestration.dependency_graph import load_workspace_graph, neighborhood

    graph = load_workspace_graph(db, workspace_id)
    hood = neighborhood(graph, str(service.id))
    if not hood.direct_dependents and not hood.transitive_dependents:
        # Service has no recorded dependencies — unknown per §13 (manual entry).
        from app.models.service import ServiceDependency
        from sqlalchemy import select, func

        has_any_deps = db.scalar(
            select(func.count()).select_from(ServiceDependency).where(
                ServiceDependency.workspace_id == workspace_id,
            )
        )
        if not has_any_deps:
            return None  # No dependencies defined in the workspace at all
        return 10.0  # Service exists in a workspace with deps but has none

    n_dependents = len(hood.transitive_dependents)
    if n_dependents == 0:
        return 10.0
    if n_dependents <= 2:
        return 40.0
    if n_dependents <= 5:
        return 65.0
    return 90.0


# --- Gather all factors for an incident --------------------------------------

def _get_triage_output(db: Session, investigation_id: uuid.UUID | None) -> dict | None:
    """Get the triage agent's output for the investigation, if available."""
    if investigation_id is None:
        return None
    from sqlalchemy import select

    task = db.scalar(
        select(AgentTask).where(
            AgentTask.investigation_id == investigation_id,
            AgentTask.agent_type == AGENT_TRIAGE,
            AgentTask.status == TASK_SUCCEEDED,
        )
    )
    return task.output_data if task else None


def gather_factors(
    db: Session,
    incident: Incident,
    investigation_id: uuid.UUID | None = None,
) -> dict[str, float | None]:
    """Collect and normalize all risk factors for an incident (§4.7).

    Returns a dict of factor_name → normalized value (0–100) or None if the
    factor is unavailable.
    """
    service: Service | None = None
    if incident.service_id:
        service = db.get(Service, incident.service_id)

    triage_output = _get_triage_output(db, investigation_id)

    return {
        FACTOR_SERVICE_CRITICALITY: normalize_service_criticality(service),
        FACTOR_USER_IMPACT: normalize_user_impact(incident.event_count),
        FACTOR_ERROR_RATE: normalize_error_rate(triage_output, incident.severity),
        FACTOR_AVAILABILITY_IMPACT: normalize_availability_impact(triage_output),
        FACTOR_INCIDENT_DURATION: normalize_incident_duration(incident.first_seen_at),
        FACTOR_DEPENDENCY_IMPACT: normalize_dependency_impact(
            db, service, incident.workspace_id
        ),
    }
