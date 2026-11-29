"""Remediation Agent (SRS §6.2, FR-26).

Proposes actionable remediation recommendations based on the investigation
findings: RCA hypotheses, correlated incidents, change analysis, and historical
resolutions. When Gemini is configured, the runner pre-fetches an LLM analysis;
the agent merges its recommendations with the deterministic ones.

Production-changing actions (deployments, rollbacks, restarts, infrastructure
changes) are **excluded** (§3.3, §12). The agent may recommend creating a
GitHub issue to track the follow-up (FR-28); the actual creation requires
human approval via the approval workflow (FR-27).
"""

from __future__ import annotations

from app.models.investigation import (
    AGENT_CORRELATION,
    AGENT_HISTORICAL,
    AGENT_RCA,
    AGENT_REMEDIATION,
    AGENT_REPORTING,
    AGENT_REPOSITORY,
    AGENT_TRIAGE,
)
from app.orchestration.agents.base import (
    AgentRunResult,
    FollowUpSuggestion,
    RemediationDraft,
)
from app.orchestration.agents.schemas import SCHEMA_VERSION, RemediationOutput, RemediationStep
from app.orchestration.context import InvestigationContext


def _prior(context: InvestigationContext, agent_type: str) -> dict | None:
    for r in context.prior_results:
        if r.agent_type == agent_type and r.output_data:
            return r.output_data
    return None


def _evidence_ids(context: InvestigationContext) -> list[str]:
    return [e.id for e in context.evidence]


def _step_and_draft(step: RemediationStep) -> tuple[RemediationStep, RemediationDraft]:
    draft = RemediationDraft(
        title=step.title,
        description=step.description,
        expected_benefit=step.expected_benefit,
        risk_assessment=step.risk_assessment,
        prerequisites=tuple(step.prerequisites),
        verification_steps=tuple(step.verification_steps),
        rollback_considerations=step.rollback_considerations,
        rank=step.rank,
        confidence=step.confidence_indicative,
    )
    return step, draft


class RemediationAgent:
    """Remediation recommendations from investigation evidence, enriched by LLM."""

    agent_type = AGENT_REMEDIATION
    schema_version = SCHEMA_VERSION
    output_model = RemediationOutput

    def run(self, context: InvestigationContext) -> AgentRunResult:
        incident = context.incident
        triage = _prior(context, AGENT_TRIAGE)
        rca = _prior(context, AGENT_RCA)
        correlation = _prior(context, AGENT_CORRELATION)
        repository = _prior(context, AGENT_REPOSITORY)
        historical = _prior(context, AGENT_HISTORICAL)

        steps: list[RemediationStep] = []
        drafts: list[RemediationDraft] = []
        rank = 0

        top_hypothesis = (rca or {}).get("top_hypothesis", "")
        has_competing = bool((rca or {}).get("has_competing_hypotheses"))
        relevant_changes = int((repository or {}).get("relevant_change_count", 0) or 0)
        has_hist_resolution = bool((historical or {}).get("has_resolution_guidance"))
        cascade = bool((correlation or {}).get("cascade_detected"))

        used_llm = False
        llm = context.llm_analysis

        # --- LLM-generated recommendations when available ----------------------
        if llm:
            used_llm = True
            llm_recs = llm.get("recommendations", [])
            if isinstance(llm_recs, list):
                for rec in llm_recs:
                    if not isinstance(rec, dict):
                        continue
                    title = rec.get("title", "")
                    desc = rec.get("description", "")
                    if not title or not desc:
                        continue
                    rank += 1
                    conf = rec.get("confidence", 0.6)
                    if not isinstance(conf, (int, float)):
                        conf = 0.6
                    conf = max(0.0, min(1.0, conf))
                    step = RemediationStep(
                        title=title,
                        description=desc,
                        expected_benefit=rec.get("expected_benefit", "See description."),
                        risk_assessment=rec.get("risk_assessment", "Risk not assessed."),
                        prerequisites=_safe_str_list(rec.get("prerequisites", [])),
                        verification_steps=_safe_str_list(rec.get("verification_steps", [])),
                        rollback_considerations=rec.get("rollback_considerations", "Review before applying."),
                        rank=rank,
                        confidence_indicative=conf,
                    )
                    s, d = _step_and_draft(step)
                    steps.append(s)
                    drafts.append(d)

        # --- Deterministic fallbacks (only if LLM didn't produce enough) -------
        if not steps:
            if relevant_changes > 0 and "code change" in (top_hypothesis or "").lower():
                rank += 1
                step = RemediationStep(
                    title="Review and revert the suspect code change",
                    description=(
                        f"The leading hypothesis is a recent code change regression. "
                        f"Review the {relevant_changes} flagged change(s) and determine "
                        f"whether a revert or hotfix is appropriate."
                    ),
                    expected_benefit="Directly addresses the suspected root cause.",
                    risk_assessment=(
                        "A revert may undo unrelated improvements; a targeted hotfix "
                        "limits blast radius but takes longer."
                    ),
                    prerequisites=["Confirm the suspect change is linked to the symptoms."],
                    verification_steps=[
                        "Deploy the fix to a staging environment.",
                        "Confirm the error rate returns to baseline.",
                        "Monitor for 30 minutes after production deployment.",
                    ],
                    rollback_considerations="If the fix introduces new errors, revert it and escalate.",
                    rank=rank,
                    confidence_indicative=0.7 if not has_competing else 0.5,
                )
                s, d = _step_and_draft(step)
                steps.append(s)
                drafts.append(d)

            if cascade:
                rank += 1
                step = RemediationStep(
                    title="Investigate upstream dependency failure",
                    description=(
                        "A dependency cascade was detected. Investigate the upstream "
                        "service(s) that this incident depends on."
                    ),
                    expected_benefit="Resolving the upstream failure should clear cascading errors.",
                    risk_assessment=(
                        "If the upstream issue is external/third-party, mitigation may "
                        "require a workaround (circuit breaker, fallback)."
                    ),
                    prerequisites=["Identify which upstream service is failing."],
                    verification_steps=[
                        "Confirm the upstream service recovers.",
                        "Verify this service's error rate drops after upstream recovery.",
                    ],
                    rollback_considerations="If a workaround was applied, remove it once the upstream recovers.",
                    rank=rank,
                    confidence_indicative=0.65,
                )
                s, d = _step_and_draft(step)
                steps.append(s)
                drafts.append(d)

            if has_hist_resolution:
                hist_title = (historical or {}).get("top_match_title", "a past incident")
                rank += 1
                step = RemediationStep(
                    title="Apply resolution from similar historical incident",
                    description=(
                        f"A similar past incident ('{hist_title}') has a recorded "
                        f"resolution. Review and adapt it for this incident."
                    ),
                    expected_benefit="Leverages a proven fix from a similar failure.",
                    risk_assessment="The historical context may not exactly match; verify before applying.",
                    prerequisites=["Review the historical resolution details."],
                    verification_steps=[
                        "Confirm the resolution addresses the current symptoms.",
                        "Test in a non-production environment if applicable.",
                    ],
                    rollback_considerations="Revert the applied fix if symptoms persist or worsen.",
                    rank=rank,
                    confidence_indicative=0.6,
                )
                s, d = _step_and_draft(step)
                steps.append(s)
                drafts.append(d)

            if not steps:
                rank += 1
                classification = (triage or {}).get("classification", "unknown")
                step = RemediationStep(
                    title="Investigate further and gather more evidence",
                    description=(
                        f"The incident is classified as '{classification}' but the "
                        f"available evidence is insufficient for a specific fix. "
                        f"Gather logs, metrics, and traces around the incident window."
                    ),
                    expected_benefit="More data will narrow the root cause hypothesis.",
                    risk_assessment="Delay in remediation while evidence is gathered.",
                    prerequisites=[],
                    verification_steps=["Review new evidence and re-run the investigation."],
                    rollback_considerations="N/A — investigation does not change production state.",
                    rank=rank,
                    confidence_indicative=0.4,
                )
                s, d = _step_and_draft(step)
                steps.append(s)
                drafts.append(d)

        # --- GitHub issue recommendation (FR-28) --------------------------------
        has_github_rec = False
        github_summary = None
        if llm:
            has_github_rec = bool(llm.get("should_create_github_issue"))
            if has_github_rec:
                github_summary = llm.get("github_issue_summary")
        if not has_github_rec:
            has_github_rec = bool(
                context.incident.service_registered
                and (relevant_changes > 0 or top_hypothesis)
            )
        if has_github_rec and not github_summary:
            github_summary = (
                f"[IncidentIQ] {incident.title}\n\n"
                f"Severity: {incident.severity}\n"
                f"Service: {incident.service_name}\n"
            )
            if top_hypothesis:
                github_summary += f"Leading hypothesis: {top_hypothesis}\n"
            if steps:
                github_summary += f"Recommended action: {steps[0].title}\n"

        all_evidence = _evidence_ids(context)
        overall_confidence = steps[0].confidence_indicative if steps else 0.3

        limitations = (
            "These recommendations cannot execute production-changing actions "
            "(deployments, rollbacks, restarts, infrastructure changes) — those "
            "require manual execution by an authorized engineer (§3.3)."
        )
        if llm and isinstance(llm.get("limitations"), str) and llm["limitations"]:
            limitations = llm["limitations"]

        output = RemediationOutput(
            recommendation_count=len(steps),
            recommendations=steps,
            has_github_issue_recommendation=has_github_rec,
            github_issue_summary=github_summary,
            limitations=limitations,
            confidence_indicative=overall_confidence,
            evidence_refs=all_evidence,
        )

        follow_up = (
            FollowUpSuggestion(
                agent_type=AGENT_REPORTING,
                reason="Generate investigation report and postmortem draft.",
            ),
        )

        return AgentRunResult(
            output=output.model_dump(),
            remediations=tuple(drafts),
            follow_up=follow_up,
            model_calls=0,
            summary=(
                f"Produced {len(steps)} remediation recommendation(s)"
                + (" with GitHub issue suggestion" if has_github_rec else "")
                + (" (LLM-enriched)." if used_llm else ".")
            ),
        )


def _safe_str_list(val) -> list[str]:
    if not isinstance(val, list):
        return []
    return [str(v) for v in val if v]
