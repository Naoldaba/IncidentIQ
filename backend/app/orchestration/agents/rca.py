"""Root Cause Analysis Agent (SRS §6.2, FR-23/24, FR-25).

Constructs and ranks **competing** explanations for the incident from the
evidence gathered by triage, correlation, and repository intelligence (read from
the scoped context's prior task results and evidence, §6.3, FR-12). When Gemini
is configured, the runner pre-fetches an LLM analysis; the agent merges its
hypotheses with the deterministic candidates and re-ranks them.

A hypothesis is a **candidate**, never a confirmed cause: the agent states its
uncertainty explicitly and never presents a suspected cause as confirmed without
verification (§6.6, §6.8).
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
from app.orchestration.agents.schemas import SCHEMA_VERSION, RCAOutput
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


def _build_deterministic_candidates(
    context: InvestigationContext,
) -> list[_Candidate]:
    """Build the deterministic hypothesis candidates from gathered evidence."""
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
                missing=["A direct link from the stack trace/symptom to the changed code."],
                score=0.6 + 0.1 * min(relevant_changes, 3),
            )
        )

    cascade = bool((correlation or {}).get("cascade_detected"))
    has_deps = bool(context.dependencies and context.dependencies.dependencies)
    if cascade or has_deps:
        candidates.append(
            _Candidate(
                statement="An upstream dependency failure is cascading into this service.",
                rationale=(
                    "Correlation linked this incident to activity on a service it depends on."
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
                missing=["Confirmation the upstream failure precedes and explains this one."],
                score=0.7 if cascade else 0.35,
            )
        )

    classification = (triage or {}).get("classification", "unknown")
    if error_types:
        stmt = (
            f"An application error in {incident.service_name} "
            f"({', '.join(error_types[:3])}) is the direct cause."
        )
        missing = ["Whether the error is triggered by input, state, or a dependency."]
        score = 0.55
    else:
        stmt = f"An unclassified error in {incident.service_name} is the direct cause."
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

    hist_matches = int((historical or {}).get("match_count", 0) or 0)
    has_hist_resolution = bool((historical or {}).get("has_resolution_guidance"))
    if hist_matches > 0:
        hist_title = (historical or {}).get("top_match_title", "unknown")
        candidates.append(
            _Candidate(
                statement=f"This incident matches a known historical pattern ('{hist_title}').",
                rationale=(
                    f"Historical intelligence found {hist_matches} similar past incident(s)"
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
                    [] if has_hist_resolution else ["No confirmed resolution from past matches."]
                ),
                missing=["Confirmation that the historical root cause applies here."],
                score=0.65 if has_hist_resolution else 0.4,
            )
        )

    candidates.append(
        _Candidate(
            statement="A transient or infrastructure condition caused the errors.",
            rationale=(
                "Considered as an alternative: load spikes, resource exhaustion, or a "
                "downstream timeout can produce similar symptoms."
            ),
            supporting=["incident symptom pattern"],
            contradicting=(
                ["A specific error type was observed."] if error_types else []
            ),
            missing=["Resource/latency metrics around the incident window (FR-41)."],
            score=0.3 if error_types else 0.45,
        )
    )

    return candidates


def _merge_llm_hypotheses(
    candidates: list[_Candidate],
    llm: dict,
) -> list[_Candidate]:
    """Merge LLM-generated hypotheses into the deterministic candidates."""
    llm_hyps = llm.get("hypotheses", [])
    if not isinstance(llm_hyps, list):
        return candidates

    existing_statements = {c.statement.lower() for c in candidates}

    for hyp in llm_hyps:
        if not isinstance(hyp, dict):
            continue
        statement = hyp.get("statement", "")
        if not statement or not isinstance(statement, str):
            continue
        if statement.lower() in existing_statements:
            for c in candidates:
                if c.statement.lower() == statement.lower():
                    llm_rationale = hyp.get("rationale", "")
                    if llm_rationale:
                        c.rationale = llm_rationale
                    llm_conf = hyp.get("confidence")
                    if isinstance(llm_conf, (int, float)) and 0.0 <= llm_conf <= 1.0:
                        c.score = max(c.score, llm_conf)
                    break
            continue

        conf = hyp.get("confidence", 0.5)
        if not isinstance(conf, (int, float)):
            conf = 0.5
        conf = max(0.0, min(1.0, conf))

        candidates.append(
            _Candidate(
                statement=statement,
                rationale=hyp.get("rationale", "LLM-generated hypothesis."),
                supporting=_safe_str_list(hyp.get("supporting_evidence", [])),
                contradicting=_safe_str_list(hyp.get("contradicting_evidence", [])),
                missing=_safe_str_list(hyp.get("missing_information", [])),
                score=conf,
            )
        )
        existing_statements.add(statement.lower())

    return candidates


def _safe_str_list(val) -> list[str]:
    if not isinstance(val, list):
        return []
    return [str(v) for v in val if v]


class RootCauseAnalysisAgent:
    """Competing-hypothesis construction, enriched by LLM when available."""

    agent_type = AGENT_RCA
    schema_version = SCHEMA_VERSION
    output_model = RCAOutput

    def run(self, context: InvestigationContext) -> AgentRunResult:
        event_evidence = _evidence_ids(context, "event")
        github_evidence = _evidence_ids(context, "github")
        incident_evidence = _evidence_ids(context, "incident")
        knowledge_evidence = _evidence_ids(context, "knowledge_record")

        candidates = _build_deterministic_candidates(context)

        used_llm = False
        llm = context.llm_analysis
        if llm:
            used_llm = True
            candidates = _merge_llm_hypotheses(candidates, llm)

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

        meaningful = [c for c in candidates if c.score >= 0.3]
        has_competing = len(meaningful) >= 2

        all_evidence_ids = sorted(set(
            event_evidence + github_evidence + incident_evidence + knowledge_evidence
        ))

        llm_uncertainty = ""
        if llm and isinstance(llm.get("uncertainty"), str):
            llm_uncertainty = llm["uncertainty"]

        uncertainty = llm_uncertainty or (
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
                + (" with competing explanations" if has_competing else "")
                + (" (LLM-enriched)." if used_llm else ".")
            ),
        )
