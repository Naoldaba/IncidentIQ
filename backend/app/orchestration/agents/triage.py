"""Triage Agent (SRS §6.2, FR-14, FR-15).

The Triage Agent classifies the incident, identifies the likely affected service
and an initial severity *recommendation*, and flags context gaps and which
specialists to consider next (§6.4). When Gemini is configured, the runner
pre-fetches an LLM analysis and injects it into the context; the agent uses it
to produce richer classification and rationale while falling back to deterministic
heuristics when unavailable (§8.1, NFR-12).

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
    VALID_SEVERITIES,
)
from app.models.investigation import (
    AGENT_CORRELATION,
    AGENT_HISTORICAL,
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

_LEVEL_SEVERITY = {
    "fatal": SEVERITY_CRITICAL,
    "critical": SEVERITY_CRITICAL,
    "error": SEVERITY_HIGH,
    "warning": SEVERITY_MEDIUM,
    "info": SEVERITY_LOW,
    "debug": SEVERITY_LOW,
}
_SEVERITY_RANK = {SEVERITY_LOW: 1, SEVERITY_MEDIUM: 2, SEVERITY_HIGH: 3, SEVERITY_CRITICAL: 4}

_VALID_AGENTS = {AGENT_CORRELATION, AGENT_REPOSITORY, AGENT_HISTORICAL, AGENT_RCA}

_SEVERITY_TO_ERROR_RATE = {
    SEVERITY_CRITICAL: "critical",
    SEVERITY_HIGH: "high",
    SEVERITY_MEDIUM: "medium",
    SEVERITY_LOW: "low",
}

_LEVEL_AVAILABILITY = {
    "fatal": "major_degradation",
    "critical": "major_degradation",
    "error": "partial_degradation",
    "warning": "minor_impact",
    "info": "no_impact",
    "debug": "no_impact",
}

VALID_AVAILABILITY_ASSESSMENTS = {
    "total_outage", "major_degradation", "partial_degradation",
    "minor_impact", "no_impact",
}

_AVAIL_RANK = {
    "no_impact": 0, "minor_impact": 1, "partial_degradation": 2,
    "major_degradation": 3, "total_outage": 4,
}


class TriageAgent:
    """Triage over the scoped investigation context, enriched by LLM when available."""

    agent_type = AGENT_TRIAGE
    schema_version = SCHEMA_VERSION
    output_model = TriageOutput

    def run(self, context: InvestigationContext) -> AgentRunResult:
        incident = context.incident
        events = context.events

        # --- Deterministic severity from the most severe observed event ---------
        det_severity = SEVERITY_MEDIUM
        driving_level: str | None = None
        for event in events:
            level = (event.level or "").lower()
            candidate = _LEVEL_SEVERITY.get(level)
            if candidate and _SEVERITY_RANK[candidate] >= _SEVERITY_RANK[det_severity]:
                det_severity = candidate
                driving_level = level

        has_error_type = any(e.error_type for e in events)
        det_classification = "application_error" if has_error_type else "unknown"

        # --- Deterministic error-rate and availability assessment ---------------
        det_error_rate_sev = _SEVERITY_TO_ERROR_RATE.get(det_severity, "medium")
        if incident.event_count > 100:
            det_error_rate_sev = "critical"
        elif incident.event_count > 20 and _SEVERITY_RANK.get(det_severity, 0) < _SEVERITY_RANK[SEVERITY_HIGH]:
            det_error_rate_sev = "high"

        det_availability = "minor_impact"
        for event in events:
            level = (event.level or "").lower()
            candidate = _LEVEL_AVAILABILITY.get(level)
            if candidate and _AVAIL_RANK.get(candidate, 0) > _AVAIL_RANK.get(det_availability, 0):
                det_availability = candidate

        # --- Deterministic context gaps ----------------------------------------
        det_gaps: list[str] = []
        if not incident.service_registered:
            det_gaps.append(
                f"Service '{incident.service_name}' is not registered; dependency "
                "and repository context are unavailable."
            )
        if not any(e.fingerprint for e in events):
            det_gaps.append("No stable fingerprint present; correlation confidence is reduced.")
        if not has_error_type:
            det_gaps.append("No structured error type on any event; classification is tentative.")

        # --- Deterministic suggested specialists -------------------------------
        det_suggested: list[str] = []
        if incident.event_count > 1 or any(e.trace_id for e in events):
            det_suggested.append(AGENT_CORRELATION)
        if incident.service_registered:
            det_suggested.append(AGENT_REPOSITORY)
        det_suggested.append(AGENT_RCA)

        det_rationale = (
            f"Most severe observed event level is '{driving_level or 'unknown'}', "
            f"mapped to '{det_severity}'."
            if driving_level
            else "No event level available; defaulted to medium pending more evidence."
        )

        # --- Enrich with LLM analysis when available ---------------------------
        llm = context.llm_analysis
        classification = det_classification
        recommended = det_severity
        rationale = det_rationale
        gaps = det_gaps
        suggested = det_suggested
        error_rate_sev = det_error_rate_sev
        availability = det_availability
        confidence = 0.5 if det_classification == "unknown" else 0.7
        used_llm = False

        if llm:
            used_llm = True
            llm_class = llm.get("classification", "")
            if llm_class and isinstance(llm_class, str):
                classification = llm_class

            llm_sev = llm.get("severity_recommendation", "")
            if llm_sev in VALID_SEVERITIES:
                recommended = llm_sev

            llm_rationale = llm.get("severity_rationale", "")
            if llm_rationale:
                rationale = llm_rationale

            llm_gaps = llm.get("context_gaps", [])
            if isinstance(llm_gaps, list) and llm_gaps:
                merged = list(det_gaps)
                for g in llm_gaps:
                    if isinstance(g, str) and g not in merged:
                        merged.append(g)
                gaps = merged

            llm_agents = llm.get("suggested_agents", [])
            if isinstance(llm_agents, list) and llm_agents:
                merged = list(det_suggested)
                for a in llm_agents:
                    if isinstance(a, str) and a in _VALID_AGENTS and a not in merged:
                        merged.append(a)
                suggested = merged

            llm_conf = llm.get("confidence")
            if isinstance(llm_conf, (int, float)) and 0.0 <= llm_conf <= 1.0:
                confidence = llm_conf

            llm_err_rate = llm.get("error_rate_severity", "")
            if isinstance(llm_err_rate, str) and llm_err_rate.lower() in _SEVERITY_TO_ERROR_RATE.values():
                error_rate_sev = llm_err_rate.lower()

            llm_avail = llm.get("availability_assessment", "")
            if isinstance(llm_avail, str) and llm_avail.lower() in VALID_AVAILABILITY_ASSESSMENTS:
                availability = llm_avail.lower()

        # --- Evidence: cite each event the recommendation rests on (FR-25) -----
        evidence = tuple(
            EvidenceDraft(
                source_type="event",
                source_reference=event.id,
                content_summary=(
                    f"{event.title} (level={event.level}, service={event.service_name})"
                ),
                relevance_rationale="Observed symptom informing classification and severity.",
                redaction_status="inherited",
            )
            for event in events
        )

        output = TriageOutput(
            classification=classification,
            affected_service=incident.service_name,
            service_registered=incident.service_registered,
            severity_recommendation=recommended,
            severity_rationale=rationale,
            confidence_indicative=confidence,
            error_rate_severity=error_rate_sev,
            availability_assessment=availability,
            context_gaps=gaps,
            suggested_agents=suggested,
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
            model_calls=0,
            summary=(
                f"Triaged as '{classification}', recommended severity "
                f"'{recommended}' from {len(events)} event(s)"
                + (" (LLM-enriched)." if used_llm else ".")
            ),
        )
