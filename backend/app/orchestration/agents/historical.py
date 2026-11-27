"""Historical Intelligence Agent (SRS §6.2, FR-21, FR-25).

Retrieves similar prior incidents via **metadata filters + semantic similarity**
from the knowledge base (FR-21). For each match it outputs:

  - ranked similarity score (indicative only, §2.3)
  - similarity rationale (which signals contributed)
  - known resolutions from the matched record
  - source references (the knowledge record and its source incident)

Deterministic (no model call) so the slice is reproducible and free-tier-safe
(§8.1). The knowledge context (approved records + similarity scores) is
pre-fetched by the runner and placed on the investigation context — the agent
itself never touches the database or network (§6.3, §6.7).
"""

from __future__ import annotations

from app.models.investigation import AGENT_HISTORICAL
from app.orchestration.agents.base import (
    AgentRunResult,
    EvidenceDraft,
    FollowUpSuggestion,
)
from app.orchestration.agents.schemas import HistoricalOutput
from app.orchestration.context import InvestigationContext


class HistoricalIntelligenceAgent:
    """Deterministic retrieval of similar historical incidents."""

    agent_type = AGENT_HISTORICAL
    schema_version = "1"
    output_model = HistoricalOutput

    def run(self, context: InvestigationContext) -> AgentRunResult:
        incident = context.incident
        matches = context.historical_matches or ()

        if not matches:
            output = HistoricalOutput(
                match_count=0,
                top_match_title=None,
                top_match_similarity=None,
                matched_record_ids=[],
                has_resolution_guidance=False,
                retrieval_mode=context.knowledge_retrieval_mode or "none",
                rationale="No approved historical records matched this incident.",
                confidence_indicative=0.0,
                evidence_refs=[],
            )
            return AgentRunResult(
                output=output.model_dump(),
                model_calls=0,
                summary="No historical matches found.",
            )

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

            evidence_drafts.append(
                EvidenceDraft(
                    source_type="knowledge_record",
                    source_reference=match.record_id,
                    content_summary=(
                        f"Historical match: {match.title} "
                        f"(similarity {match.similarity:.2f}, "
                        f"service={match.service_name})"
                    ),
                    relevance_rationale=(
                        f"Matched on: {', '.join(signals)}. "
                        + (f"Resolution: {match.resolution[:200]}" if match.resolution else "No resolution recorded.")
                    ),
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

        output = HistoricalOutput(
            match_count=len(matches),
            top_match_title=top.title,
            top_match_similarity=round(top.similarity, 4),
            matched_record_ids=matched_ids,
            has_resolution_guidance=has_resolution,
            retrieval_mode=context.knowledge_retrieval_mode or "search",
            rationale=" ".join(rationale_parts),
            confidence_indicative=round(min(0.95, top.similarity), 2),
            evidence_refs=[],
        )

        follow_up: list[FollowUpSuggestion] = []
        if has_resolution:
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
                + (" with resolution guidance." if has_resolution else ".")
            ),
        )
