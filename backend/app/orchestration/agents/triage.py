"""Stub Triage Agent (SRS §6.2, FR-14, FR-15) — proves the async loop (Phase 3).

The Triage Agent classifies the incident, identifies the likely affected service
and an initial severity *recommendation*, and flags context gaps and which
specialists to consider next (§6.4). Phase 3 implements it **deterministically**
(no model call) for two reasons: the core demo must not require a paid API plan
(§8.1), and a deterministic agent makes the end-to-end orchestration loop — queue,
claim, run, validate, persist, audit, finalize — testable without a provider.
Phase 4 upgrades reasoning via Gemini behind the same contract (NFR-12).

It consumes only the scoped context (FR-12), grounds its severity recommendation
in the incident's events as evidence (FR-25), and emits indicative confidence
only (§2.3).
"""

from __future__ import annotations

from app.models.incident import (
    SEVERITY_CRITICAL,
    SEVERITY_HIGH,
    SEVERITY_LOW,
    SEVERITY_MEDIUM,
)
from app.models.investigation import (
    AGENT_CORRELATION,
    AGENT_RCA,
    AGENT_REPOSITORY,
    AGENT_TRIAGE,
)
from app.orchestration.agents.base import (
    AgentRunResult,
    EvidenceDraft,
    FollowUpSuggestion,
)
from app.orchestration.agents.schemas import SCHEMA_VERSION, TriageOutput
from app.orchestration.context import InvestigationContext

# Map an event level (observed symptom) to a recommended severity. Deterministic
# and documented so the recommendation is explainable (§6.6).
_LEVEL_SEVERITY = {
    "fatal": SEVERITY_CRITICAL,
    "critical": SEVERITY_CRITICAL,
    "error": SEVERITY_HIGH,
    "warning": SEVERITY_MEDIUM,
    "info": SEVERITY_LOW,
    "debug": SEVERITY_LOW,
}
_SEVERITY_RANK = {SEVERITY_LOW: 1, SEVERITY_MEDIUM: 2, SEVERITY_HIGH: 3, SEVERITY_CRITICAL: 4}


class TriageAgent:
    """Deterministic triage over the scoped investigation context."""

    agent_type = AGENT_TRIAGE
    schema_version = SCHEMA_VERSION
    output_model = TriageOutput

    def run(self, context: InvestigationContext) -> AgentRunResult:
        incident = context.incident
        events = context.events

        # --- Severity recommendation from the most severe observed event -----
        recommended = SEVERITY_MEDIUM
        driving_level: str | None = None
        for event in events:
            level = (event.level or "").lower()
            candidate = _LEVEL_SEVERITY.get(level)
            if candidate and _SEVERITY_RANK[candidate] >= _SEVERITY_RANK[recommended]:
                recommended = candidate
                driving_level = level

        # --- Classification (observed) ---------------------------------------
        has_error_type = any(e.error_type for e in events)
        classification = "application_error" if has_error_type else "unknown"

        # --- Context gaps (what the next agents still need) ------------------
        gaps: list[str] = []
        if not incident.service_registered:
            gaps.append(
                f"Service '{incident.service_name}' is not registered; dependency "
                "and repository context are unavailable."
            )
        if not any(e.fingerprint for e in events):
            gaps.append("No stable fingerprint present; correlation confidence is reduced.")
        if not has_error_type:
            gaps.append("No structured error type on any event; classification is tentative.")

        # --- Suggested specialists (advisory; orchestrator decides, §6.4) ----
        suggested: list[str] = []
        if incident.event_count > 1 or any(e.trace_id for e in events):
            suggested.append(AGENT_CORRELATION)
        if incident.service_registered:
            suggested.append(AGENT_REPOSITORY)
        suggested.append(AGENT_RCA)

        # --- Evidence: cite each event the recommendation rests on (FR-25) ---
        evidence = tuple(
            EvidenceDraft(
                source_type="event",
                source_reference=event.id,
                content_summary=(
                    f"{event.title} (level={event.level}, service={event.service_name})"
                ),
                relevance_rationale="Observed symptom informing classification and severity.",
                redaction_status="inherited",  # event fields were redacted at intake
            )
            for event in events
        )

        rationale = (
            f"Most severe observed event level is '{driving_level or 'unknown'}', "
            f"mapped to '{recommended}'."
            if driving_level
            else "No event level available; defaulted to medium pending more evidence."
        )

        output = TriageOutput(
            classification=classification,
            affected_service=incident.service_name,
            service_registered=incident.service_registered,
            severity_recommendation=recommended,
            severity_rationale=rationale,
            confidence_indicative=0.5 if classification == "unknown" else 0.7,
            context_gaps=gaps,
            suggested_agents=suggested,
            # Evidence ids are assigned by the runner on persistence; it fills
            # evidence_refs in from the drafts it writes. We leave it empty here.
            evidence_refs=[],
        )

        follow_up = tuple(
            FollowUpSuggestion(agent_type=a, reason="Suggested by triage classification.")
            for a in suggested
        )

        return AgentRunResult(
            output=output.model_dump(),
            evidence=evidence,
            follow_up=follow_up,
            tool_requests=(),
            model_calls=0,  # deterministic stub — no provider call (§8.1)
            summary=(
                f"Triaged as '{classification}', recommended severity "
                f"'{recommended}' from {len(events)} event(s)."
            ),
        )
