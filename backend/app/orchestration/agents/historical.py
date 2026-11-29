"""Historical Intelligence Agent (SRS §6.2, FR-21, FR-25).

Retrieves similar prior incidents via **metadata filters + semantic similarity**
from the knowledge base (FR-21). When Gemini is configured, the runner pre-fetches
an LLM analysis; the agent uses it to produce richer rationale and relevance
assessment while the core retrieval stays deterministic.

The knowledge context (approved records + similarity scores) is pre-fetched by
the runner and placed on the investigation context — the agent itself never
touches the database or network (§6.3, §6.7).
"""

from __future__ import annotations

from app.models.investigation import AGENT_HISTORICAL
from app.orchestration.agents.base import (
    AgentRunResult,
    EvidenceDraft,
    FollowUpSuggestion,
)
from app.orchestration.agents.schemas import SCHEMA_VERSION, HistoricalOutput
from app.orchestration.context import InvestigationContext


class HistoricalIntelligenceAgent:
    """Historical incident retrieval, enriched by LLM when available."""

    agent_type = AGENT_HISTORICAL
    schema_version = SCHEMA_VERSION
    output_model = HistoricalOutput

    def run(self, context: InvestigationContext) -> AgentRunResult:
        incident = context.incident
        matches = context.historical_matches or ()
        llm = context.llm_analysis
        used_llm = bool(llm)

        if not matches:
            output = HistoricalOutput(
                match_count=0,
                top_match_title=None,
                top_match_similarity=None,
                matched_record_ids=[],
                has_resolution_guidance=False,
                retrieval_mode=context.knowledge_retrieval_mode or "none",
                rationale=(
                    llm.get("analysis", "No approved historical records matched this incident.")
                    if llm and isinstance(llm.get("analysis"), str)
                    else "No approved historical records matched this incident."
                ),
                confidence_indicative=0.0,
                evidence_refs=[],
            )
            return AgentRunResult(
                output=output.model_dump(),
                model_calls=0,
                summary="No historical matches found.",
            )

        # Build LLM relevance lookup
        llm_match_info: dict[str, dict] = {}
        if llm:
            for rm in (llm.get("relevant_matches") or []):
                if isinstance(rm, dict) and rm.get("title"):
                    llm_match_info[rm["title"]] = rm

        evidence_drafts: list[EvidenceDraft] = []
        matched_ids: list[str] = []
        has_resolution = False

        for match in matches:
            matched_ids.append(match.record_id)
            if match.resolution:
                has_resolution = True

            signals = []
            if match.service_match:
                signals.append("same_service")
            if match.severity_match:
                signals.append("same_severity")
            if match.type_match:
                signals.append("same_incident_type")
            signals.append(f"semantic_similarity={match.similarity:.2f}")

            # Enrich rationale from LLM
            llm_info = llm_match_info.get(match.title, {})
            relevance_text = (
                f"Matched on: {', '.join(signals)}. "
                + (f"Resolution: {match.resolution[:200]}" if match.resolution else "No resolution recorded.")
            )
            if llm_info.get("relevance"):
                relevance_text = f"{llm_info['relevance']} Signals: {', '.join(signals)}."

            evidence_drafts.append(
                EvidenceDraft(
                    source_type="knowledge_record",
                    source_reference=match.record_id,
                    content_summary=(
                        f"Historical match: {match.title} "
                        f"(similarity {match.similarity:.2f}, "
                        f"service={match.service_name})"
                    ),
                    relevance_rationale=relevance_text,
                )
            )

        top = matches[0]
        rationale_parts = [
            f"Found {len(matches)} similar historical incident(s).",
            f"Top match: '{top.title}' (similarity {top.similarity:.2f}).",
        ]
        if has_resolution:
            rationale_parts.append("At least one match has a known resolution.")
        else:
            rationale_parts.append("No matched records have a recorded resolution.")

        rationale = " ".join(rationale_parts)
        if llm and isinstance(llm.get("analysis"), str) and llm["analysis"]:
            rationale = llm["analysis"]

        # LLM may flag actionable guidance even if deterministic check missed it
        has_actionable = has_resolution
        if llm and isinstance(llm.get("has_actionable_guidance"), bool):
            has_actionable = has_actionable or llm["has_actionable_guidance"]

        output = HistoricalOutput(
            match_count=len(matches),
            top_match_title=top.title,
            top_match_similarity=round(top.similarity, 4),
            matched_record_ids=matched_ids,
            has_resolution_guidance=has_actionable,
            retrieval_mode=context.knowledge_retrieval_mode or "search",
            rationale=rationale,
            confidence_indicative=round(min(0.95, top.similarity), 2),
            evidence_refs=[],
        )

        follow_up: list[FollowUpSuggestion] = []
        if has_actionable:
            follow_up.append(
                FollowUpSuggestion(
                    agent_type="remediation",
                    reason="Historical match has a known resolution that may inform remediation.",
                )
            )

        return AgentRunResult(
            output=output.model_dump(),
            evidence=tuple(evidence_drafts),
            follow_up=tuple(follow_up),
            model_calls=0,
            summary=(
                f"Retrieved {len(matches)} historical match(es); "
                f"top similarity {top.similarity:.2f}"
                + (" with resolution guidance" if has_actionable else "")
                + (" (LLM-enriched)." if used_llm else ".")
            ),
        )
