"""Reporting Agent (SRS §6.2, FR-29, §6.6).

Produces a structured investigation report + timeline, and a postmortem draft
after resolution. When Gemini is configured, the runner pre-fetches an LLM
analysis; the agent uses it to produce a richer executive summary and sections.

The UI distinguishes facts, hypotheses, recommendations, notes, and confirmed
resolutions (§10).
"""

from __future__ import annotations

from app.models.incident import STATUS_RESOLVED, STATUS_CLOSED
from app.models.investigation import (
    AGENT_CORRELATION,
    AGENT_HISTORICAL,
    AGENT_RCA,
    AGENT_REMEDIATION,
    AGENT_REPORTING,
    AGENT_REPOSITORY,
    AGENT_TRIAGE,
)
from app.orchestration.agents.base import AgentRunResult
from app.orchestration.agents.schemas import SCHEMA_VERSION, ReportingOutput, ReportSection
from app.orchestration.context import InvestigationContext


def _prior(context: InvestigationContext, agent_type: str) -> dict | None:
    for r in context.prior_results:
        if r.agent_type == agent_type and r.output_data:
            return r.output_data
    return None


def _all_evidence_ids(context: InvestigationContext) -> list[str]:
    return [e.id for e in context.evidence]


_VALID_KINDS = {"fact", "hypothesis", "recommendation", "note", "resolution"}


class ReportingAgent:
    """Structured investigation report, enriched by LLM when available."""

    agent_type = AGENT_REPORTING
    schema_version = SCHEMA_VERSION
    output_model = ReportingOutput

    def run(self, context: InvestigationContext) -> AgentRunResult:
        incident = context.incident
        triage = _prior(context, AGENT_TRIAGE)
        correlation = _prior(context, AGENT_CORRELATION)
        repository = _prior(context, AGENT_REPOSITORY)
        historical = _prior(context, AGENT_HISTORICAL)
        rca = _prior(context, AGENT_RCA)
        remediation = _prior(context, AGENT_REMEDIATION)

        is_postmortem = incident.status in (STATUS_RESOLVED, STATUS_CLOSED)

        llm = context.llm_analysis
        used_llm = False

        # --- Build report sections (§6.6, §10) --------------------------------
        sections: list[ReportSection] = []

        # Try LLM sections first
        if llm:
            used_llm = True
            llm_sections = llm.get("sections", [])
            if isinstance(llm_sections, list):
                for s in llm_sections:
                    if not isinstance(s, dict):
                        continue
                    heading = s.get("heading", "")
                    content = s.get("content", "")
                    kind = s.get("kind", "note")
                    if not heading or not content:
                        continue
                    if kind not in _VALID_KINDS:
                        kind = "note"
                    sections.append(ReportSection(
                        heading=heading,
                        content=content,
                        kind=kind,
                    ))

        # Deterministic sections as fallback or supplement
        det_sections = _build_deterministic_sections(
            incident, triage, correlation, repository, historical, rca, remediation,
        )
        if not sections:
            sections = det_sections
        else:
            det_headings = {s.heading for s in det_sections}
            llm_headings = {s.heading for s in sections}
            for s in det_sections:
                if s.heading not in llm_headings:
                    sections.append(s)

        # --- Execution summary -------------------------------------------------
        ran = [r.agent_type for r in context.prior_results if r.output_data]
        exec_summary = f"Agents that contributed: {', '.join(ran) if ran else 'none'}."

        # --- Timeline summary --------------------------------------------------
        events_sorted = sorted(context.events, key=lambda e: e.occurred_at)
        if events_sorted:
            first = events_sorted[0]
            last = events_sorted[-1]
            det_timeline = (
                f"First event at {first.occurred_at}; latest at {last.occurred_at}. "
                f"{len(events_sorted)} event(s) in total across the incident window."
            )
        else:
            det_timeline = "No events recorded in the investigation window."

        timeline_summary = det_timeline
        if llm and isinstance(llm.get("timeline_summary"), str) and llm["timeline_summary"]:
            timeline_summary = llm["timeline_summary"]

        # --- Uncertainty -------------------------------------------------------
        uncertainty = (rca or {}).get("uncertainty", "")
        if llm and isinstance(llm.get("uncertainty_explanation"), str) and llm["uncertainty_explanation"]:
            uncertainty = llm["uncertainty_explanation"]
        if not uncertainty:
            uncertainty = (
                "The investigation gathered available evidence but some information "
                "gaps remain. Conclusions are candidate explanations, not confirmed "
                "root causes."
            )

        if llm and isinstance(llm.get("execution_summary"), str) and llm["execution_summary"]:
            exec_summary = llm["execution_summary"]

        # --- Title and summary -------------------------------------------------
        title_prefix = "Postmortem:" if is_postmortem else "Investigation Report:"
        report_title = f"{title_prefix} {incident.title}"

        top_hypothesis = (rca or {}).get("top_hypothesis", "")
        exec_summary_line = (
            f"Leading hypothesis: {top_hypothesis}" if top_hypothesis
            else "No leading hypothesis identified."
        )
        executive_summary = (
            f"{incident.title} — {incident.severity} severity incident on "
            f"{incident.service_name}. {exec_summary_line}"
        )
        if llm and isinstance(llm.get("executive_summary"), str) and llm["executive_summary"]:
            executive_summary = llm["executive_summary"]

        affected_services = [incident.service_name]
        related_count = (correlation or {}).get("related_count", 0)
        hyp_count = (rca or {}).get("hypothesis_count", 0)
        rec_count = (remediation or {}).get("recommendation_count", 0)

        output = ReportingOutput(
            report_title=report_title,
            executive_summary=executive_summary,
            sections=sections,
            timeline_summary=timeline_summary,
            severity=incident.severity,
            risk_score=None,
            risk_priority=None,
            affected_services=affected_services,
            related_incident_count=related_count,
            hypothesis_count=hyp_count,
            recommendation_count=rec_count,
            uncertainty_explanation=uncertainty,
            execution_summary=exec_summary,
            is_postmortem=is_postmortem,
            confidence_indicative=0.7,
            evidence_refs=_all_evidence_ids(context),
        )

        return AgentRunResult(
            output=output.model_dump(),
            model_calls=0,
            summary=(
                f"Generated {'postmortem' if is_postmortem else 'investigation report'} "
                f"with {len(sections)} section(s)"
                + (" (LLM-enriched)." if used_llm else ".")
            ),
        )


def _build_deterministic_sections(
    incident, triage, correlation, repository, historical, rca, remediation,
) -> list[ReportSection]:
    sections: list[ReportSection] = []

    sections.append(ReportSection(
        heading="Incident Overview",
        content=(
            f"Title: {incident.title}\n"
            f"Service: {incident.service_name}"
            + (f" ({incident.environment})" if incident.environment else "")
            + f"\nSeverity: {incident.severity}\n"
            f"Status: {incident.status}\n"
            f"Event count: {incident.event_count}\n"
            + (f"Description: {incident.description}" if incident.description else "")
        ),
        kind="fact",
    ))

    if triage:
        classification = triage.get("classification", "unknown")
        sev_rec = triage.get("severity_recommendation", "—")
        sections.append(ReportSection(
            heading="Triage Classification",
            content=(
                f"Classified as '{classification}' with recommended severity "
                f"'{sev_rec}'. {triage.get('severity_rationale', '')}"
            ),
            kind="fact",
        ))

    if correlation:
        related_count = correlation.get("related_count", 0)
        cascade = correlation.get("cascade_detected", False)
        sections.append(ReportSection(
            heading="Correlation Analysis",
            content=(
                f"Found {related_count} related incident(s). "
                + ("A dependency cascade was detected. " if cascade else "")
                + f"Signals used: {', '.join(correlation.get('signals_used', []))}. "
                + (correlation.get("rationale", "") or "")
            ),
            kind="fact",
        ))

    if repository and repository.get("relevant_change_count", 0) > 0:
        sections.append(ReportSection(
            heading="Change Analysis",
            content=(
                f"Examined {repository.get('changes_examined', 0)} change(s); "
                f"{repository['relevant_change_count']} potentially relevant. "
                f"Retrieval mode: {repository.get('retrieval_mode', 'unknown')}. "
                + (repository.get("limitations", "") or "")
            ),
            kind="fact",
        ))

    if historical and historical.get("match_count", 0) > 0:
        sections.append(ReportSection(
            heading="Historical Matches",
            content=(
                f"Found {historical['match_count']} similar past incident(s). "
                f"Top match: '{historical.get('top_match_title', 'unknown')}'. "
                + ("Resolution guidance is available. " if historical.get("has_resolution_guidance") else "")
                + (historical.get("rationale", "") or "")
            ),
            kind="fact",
        ))

    if rca:
        hyp_count = rca.get("hypothesis_count", 0)
        ranked = rca.get("ranked_statements", [])
        hyp_text = f"{hyp_count} hypothesis(es) produced."
        if ranked:
            hyp_text += " Ranked:\n" + "\n".join(
                f"  {i+1}. {s}" for i, s in enumerate(ranked)
            )
        hyp_text += "\n" + (rca.get("uncertainty", "") or "")
        sections.append(ReportSection(
            heading="Root Cause Hypotheses",
            content=hyp_text,
            kind="hypothesis",
        ))

    if remediation:
        rec_count = remediation.get("recommendation_count", 0)
        recs = remediation.get("recommendations", [])
        rec_text = f"{rec_count} recommendation(s)."
        for rec in recs:
            rec_text += (
                f"\n\n{rec.get('rank', '?')}. {rec.get('title', '')}\n"
                f"   {rec.get('description', '')}\n"
                f"   Risk: {rec.get('risk_assessment', 'unknown')}\n"
                f"   Verification: {', '.join(rec.get('verification_steps', []))}"
            )
        sections.append(ReportSection(
            heading="Recommended Actions",
            content=rec_text,
            kind="recommendation",
        ))

    return sections
