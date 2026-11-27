"""Root Cause Analysis Agent (SRS §6.2, FR-23/24, FR-25).

Constructs and ranks **competing** explanations for the incident from the
evidence gathered by triage, correlation, and repository intelligence (read from
the scoped context's prior task results and evidence, §6.3, FR-12). For each
hypothesis it records supporting evidence, contradicting evidence, and missing
information (FR-24), and ranks them deterministically. It emits
``HypothesisDraft``s the runner persists as ``Hypothesis`` rows.

A hypothesis is a **candidate**, never a confirmed cause: the agent states its
uncertainty explicitly and never presents a suspected cause as confirmed without
verification (§6.6, §6.8). Deterministic (no model call) so the slice is
reproducible and free-tier-safe (§8.1).
"""

from __future__ import annotations

from dataclasses import dataclass

from app.models.investigation import (
    AGENT_CORRELATION,
    AGENT_HISTORICAL,
    AGENT_REPOSITORY,
    AGENT_RCA,
    AGENT_TRIAGE,
)
from app.orchestration.agents.base import AgentRunResult, HypothesisDraft
from app.orchestration.agents.schemas import RCAOutput
from app.orchestration.context import InvestigationContext


@dataclass
class _Candidate:
    statement: str
    rationale: str
    supporting: list[str]
    contradicting: list[str]
    missing: list[str]
    score: float


def _prior(context: InvestigationContext, agent_type: str) -> dict | None:
    for r in context.prior_results:
        if r.agent_type == agent_type and r.output_data:
            return r.output_data
    return None


def _evidence_ids(context: InvestigationContext, source_type: str) -> list[str]:
    return [e.id for e in context.evidence if e.source_type == source_type]


class RootCauseAnalysisAgent:
    """Deterministic competing-hypothesis construction over gathered evidence."""

    agent_type = AGENT_RCA
    schema_version = "1"
    output_model = RCAOutput

    def run(self, context: InvestigationContext) -> AgentRunResult:
        incident = context.incident
        triage = _prior(context, AGENT_TRIAGE)
        correlation = _prior(context, AGENT_CORRELATION)
        repository = _prior(context, AGENT_REPOSITORY)
        historical = _prior(context, AGENT_HISTORICAL)

        error_types = sorted({e.error_type for e in context.events if e.error_type})
        event_evidence = _evidence_ids(context, "event")
        github_evidence = _evidence_ids(context, "github")
        incident_evidence = _evidence_ids(context, "incident")
        knowledge_evidence = _evidence_ids(context, "knowledge_record")

        candidates: list[_Candidate] = []

        # --- (1) Recent code change regression -------------------------------
        relevant_changes = int((repository or {}).get("relevant_change_count", 0) or 0)
        if relevant_changes > 0:
            ids = (repository or {}).get("relevant_external_ids", []) or []
            candidates.append(
                _Candidate(
                    statement="A recent code change introduced a regression.",
                    rationale=(
                        f"{relevant_changes} change(s) ({', '.join(map(str, ids[:5]))}) "
                        "landed in the mapped repository before the incident window."
                    ),
                    supporting=(["repository change analysis"] + github_evidence) or [],
                    contradicting=[],
                    missing=[
                        "A direct link from the stack trace/symptom to the changed code.",
                    ],
                    score=0.6 + 0.1 * min(relevant_changes, 3),
                )
            )

        # --- (2) Upstream dependency cascade ---------------------------------
        cascade = bool((correlation or {}).get("cascade_detected"))
        has_deps = bool(
            context.dependencies and context.dependencies.dependencies
        )
        if cascade or has_deps:
            candidates.append(
                _Candidate(
                    statement="An upstream dependency failure is cascading into this service.",
                    rationale=(
                        "Correlation linked this incident to activity on a service it "
                        "depends on."
                        if cascade
                        else "This service has upstream dependencies that could be failing."
                    ),
                    supporting=(
                        (["dependency-directed correlation"] + incident_evidence)
                        if cascade
                        else ["service dependency graph"]
                    ),
                    contradicting=(
                        [] if cascade else ["No correlated upstream incident was found."]
                    ),
                    missing=[
                        "Confirmation the upstream failure precedes and explains this one.",
                    ],
                    score=0.7 if cascade else 0.35,
                )
            )

        # --- (3) Application-level defect in this service --------------------
        classification = (triage or {}).get("classification", "unknown")
        if error_types:
            stmt = (
                f"An application error in {incident.service_name} "
                f"({', '.join(error_types[:3])}) is the direct cause."
            )
            missing = ["Whether the error is triggered by input, state, or a dependency."]
            score = 0.55
        else:
            stmt = (
                f"An unclassified error in {incident.service_name} is the direct cause."
            )
            missing = ["A structured error type/stack trace to classify the failure."]
            score = 0.4
        candidates.append(
            _Candidate(
                statement=stmt,
                rationale=f"Triage classified the incident as '{classification}'.",
                supporting=(["observed error events"] + event_evidence) or [],
                contradicting=(
                    ["A preceding code change may be the underlying trigger."]
                    if relevant_changes > 0
                    else []
                ),
                missing=missing,
                score=score,
            )
        )

        # --- (4) Known pattern from historical incidents (Phase 6, FR-21) -----
        hist_matches = int((historical or {}).get("match_count", 0) or 0)
        has_hist_resolution = bool((historical or {}).get("has_resolution_guidance"))
        if hist_matches > 0:
            hist_title = (historical or {}).get("top_match_title", "unknown")
            candidates.append(
                _Candidate(
                    statement=(
                        f"This incident matches a known historical pattern "
                        f"('{hist_title}')."
                    ),
                    rationale=(
                        f"Historical intelligence found {hist_matches} similar past "
                        f"incident(s)"
                        + (
                            " with resolution guidance available."
                            if has_hist_resolution
                            else "; no resolution was recorded for the matches."
                        )
                    ),
                    supporting=(
                        (["historical similarity match"] + knowledge_evidence)
                        if knowledge_evidence
                        else ["historical similarity match"]
                    ),
                    contradicting=(
                        []
                        if has_hist_resolution
                        else ["No confirmed resolution from past matches."]
                    ),
                    missing=[
                        "Confirmation that the historical root cause applies here.",
                    ],
                    score=0.65 if has_hist_resolution else 0.4,
                )
            )

        # --- (5) Transient / infrastructure condition (genuine alternative) --
        candidates.append(
            _Candidate(
                statement="A transient or infrastructure condition caused the errors.",
                rationale=(
                    "Considered as an alternative: load spikes, resource exhaustion, or a "
                    "downstream timeout can produce similar symptoms."
                ),
                supporting=["incident symptom pattern"],
                contradicting=(
                    ["A specific error type was observed." ] if error_types else []
                ),
                missing=["Resource/latency metrics around the incident window (FR-41)."],
                score=0.3 if error_types else 0.45,
            )
        )

        # Rank by indicative score (desc), deterministic tie-break by statement.
        candidates.sort(key=lambda c: (-c.score, c.statement))

        hypotheses = tuple(
            HypothesisDraft(
                rank=i + 1,
                statement=c.statement,
                rationale=c.rationale,
                supporting_evidence=tuple(c.supporting),
                contradicting_evidence=tuple(c.contradicting),
                missing_information=tuple(c.missing),
                confidence=round(min(0.95, c.score), 2),
            )
            for i, c in enumerate(candidates)
        )

        # Competing when ≥2 hypotheses carry meaningful (≥0.3) indicative support.
        meaningful = [c for c in candidates if c.score >= 0.3]
        has_competing = len(meaningful) >= 2

        all_evidence_ids = sorted(set(
            event_evidence + github_evidence + incident_evidence + knowledge_evidence
        ))

        uncertainty = (
            "These are ranked candidate explanations, not a confirmed root cause. "
            + (
                "Evidence supports more than one explanation; "
                if has_competing
                else "Evidence is limited; "
            )
            + "confirmation requires the missing information listed per hypothesis."
        )

        output = RCAOutput(
            hypothesis_count=len(hypotheses),
            has_competing_hypotheses=has_competing,
            top_hypothesis=hypotheses[0].statement if hypotheses else None,
            ranked_statements=[h.statement for h in hypotheses],
            uncertainty=uncertainty,
            confidence_indicative=hypotheses[0].confidence if hypotheses else 0.0,
            evidence_refs=all_evidence_ids,
        )

        return AgentRunResult(
            output=output.model_dump(),
            hypotheses=hypotheses,
            model_calls=0,
            summary=(
                f"Produced {len(hypotheses)} ranked hypothesis(es)"
                + (" with competing explanations." if has_competing else ".")
            ),
        )
