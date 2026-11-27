"""Deterministic correlation engine (SRS §7.2, FR-16).

Pure logic that decides whether another incident is related to the one under
investigation, using the deterministic signals the SRS names (§5, §7.2):

  * **shared error signature** — identical fingerprints;
  * **trace / correlation id** — overlapping trace ids;
  * **dependency relationship** — the candidate's service is an upstream
    dependency or a downstream dependent of the incident's service;
  * **temporal proximity** — the candidate occurred close in time (a supporting
    signal, strong only alongside another).

It never calls a model and never touches the database — it is handed the scoped
candidate incidents from the investigation context (FR-12) and returns findings
the Correlation Agent emits and the runner persists as ``IncidentRelation`` rows.
Confidence is **indicative only** (§2.3, §6.6). A pure time overlap on its own is
*not* enough to assert a relation — that would flood the graph with noise — so a
finding requires at least one structural signal (fingerprint, trace, dependency,
or same-service + tight time).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from app.models.findings import (
    REL_DOWNSTREAM,
    REL_DUPLICATE,
    REL_RELATED,
    REL_UPSTREAM,
)
from app.orchestration.context import CandidateIncidentView

# Signal labels recorded on each relation for the trace/UI (explainability).
SIGNAL_FINGERPRINT = "shared_fingerprint"
SIGNAL_TRACE = "shared_trace"
SIGNAL_DEPENDENCY = "dependency"
SIGNAL_TIME = "time_proximity"
SIGNAL_SAME_SERVICE = "same_service"

# A tight window in which temporal proximity meaningfully reinforces a relation.
_TIGHT_WINDOW = timedelta(hours=1)


@dataclass(frozen=True)
class CorrelationFinding:
    related_incident_id: str
    relation_type: str
    confidence: float  # indicative only (§2.3)
    signals: tuple[str, ...]
    rationale: str


def _as_utc(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def correlate(
    *,
    incident_fingerprint: str | None,
    incident_trace_ids: set[str],
    incident_service: str,
    incident_environment: str | None,
    incident_last_seen: str | None,
    dependency_services: set[str],
    dependent_services: set[str],
    candidates: Iterable[CandidateIncidentView],
) -> list[CorrelationFinding]:
    """Return correlation findings, most confident first (FR-16)."""
    incident_at = _as_utc(incident_last_seen)
    findings: list[CorrelationFinding] = []

    for cand in candidates:
        signals: list[str] = []

        shared_fingerprint = bool(
            incident_fingerprint and cand.fingerprint == incident_fingerprint
        )
        if shared_fingerprint:
            signals.append(SIGNAL_FINGERPRINT)

        shared_trace = bool(incident_trace_ids & set(cand.trace_ids))
        if shared_trace:
            signals.append(SIGNAL_TRACE)

        same_service = cand.service_name == incident_service and (
            incident_environment is None
            or cand.environment is None
            or cand.environment == incident_environment
        )
        if same_service:
            signals.append(SIGNAL_SAME_SERVICE)

        is_upstream = cand.service_name in dependency_services
        is_downstream = cand.service_name in dependent_services
        if is_upstream or is_downstream:
            signals.append(SIGNAL_DEPENDENCY)

        cand_at = _as_utc(cand.last_seen_at)
        tight_time = bool(
            incident_at and cand_at and abs(incident_at - cand_at) <= _TIGHT_WINDOW
        )
        if tight_time:
            signals.append(SIGNAL_TIME)

        # Require a structural signal — not time alone (noise control).
        structural = (
            shared_fingerprint
            or shared_trace
            or is_upstream
            or is_downstream
            or (same_service and tight_time)
        )
        if not structural:
            continue

        # --- Relation type + indicative confidence ---------------------------
        if shared_fingerprint and same_service:
            relation_type = REL_DUPLICATE
            confidence = 0.9
        elif is_upstream:
            relation_type = REL_UPSTREAM
            confidence = 0.65
        elif is_downstream:
            relation_type = REL_DOWNSTREAM
            confidence = 0.65
        else:
            relation_type = REL_RELATED
            confidence = 0.5

        # Reinforcing signals raise indicative confidence (bounded).
        if shared_trace:
            confidence = max(confidence, 0.75)
        if shared_fingerprint and relation_type != REL_DUPLICATE:
            confidence = max(confidence, 0.7)
        if tight_time:
            confidence = min(0.95, confidence + 0.05)

        rationale = _rationale(relation_type, signals, cand)
        findings.append(
            CorrelationFinding(
                related_incident_id=cand.id,
                relation_type=relation_type,
                confidence=round(confidence, 2),
                signals=tuple(signals),
                rationale=rationale,
            )
        )

    findings.sort(key=lambda f: f.confidence, reverse=True)
    return findings


def _rationale(relation_type: str, signals: list[str], cand: CandidateIncidentView) -> str:
    human = {
        SIGNAL_FINGERPRINT: "identical error fingerprint",
        SIGNAL_TRACE: "shared trace/correlation id",
        SIGNAL_DEPENDENCY: "dependency relationship",
        SIGNAL_TIME: "close in time",
        SIGNAL_SAME_SERVICE: "same service",
    }
    reasons = ", ".join(human[s] for s in signals if s in human)
    return (
        f"Linked to '{cand.title}' ({cand.service_name}) as {relation_type}: {reasons}. "
        "Correlation is a signal, not proof of a shared cause."
    )
