"""Structured prompt templates for LLM-powered agents (SRS §6.2, §6.7, §6.8).

Each function builds a bounded, redacted prompt from the scoped investigation
context (FR-12). Prompts contain **evidence references, not raw payloads**
(§9.2) and carry no secrets (§8.2). The prompt-template version is recorded
for reproducibility (§6.8).

Agents that use these prompts:
  - Triage (FR-14/15)
  - Repository Intelligence (FR-19/20)
  - Historical Intelligence (FR-21)
  - Root Cause Analysis (FR-23/24)
  - Remediation (FR-26)
  - Reporting (FR-29)

Deterministic agents (Correlation, Risk Assessment) do NOT use prompts.
"""

from __future__ import annotations

from app.models.investigation import (
    AGENT_HISTORICAL,
    AGENT_RCA,
    AGENT_REMEDIATION,
    AGENT_REPORTING,
    AGENT_REPOSITORY,
    AGENT_TRIAGE,
)
from app.orchestration.context import InvestigationContext

PROMPT_VERSION = "1"

LLM_AGENT_TYPES = frozenset({
    AGENT_TRIAGE,
    AGENT_REPOSITORY,
    AGENT_HISTORICAL,
    AGENT_RCA,
    AGENT_REMEDIATION,
    AGENT_REPORTING,
})


def _format_incident(ctx: InvestigationContext) -> str:
    inc = ctx.incident
    lines = [
        f"Title: {inc.title}",
        f"Service: {inc.service_name}",
    ]
    if inc.environment:
        lines.append(f"Environment: {inc.environment}")
    lines.append(f"Severity: {inc.severity}")
    lines.append(f"Status: {inc.status}")
    lines.append(f"Event count: {inc.event_count}")
    if inc.description:
        lines.append(f"Description: {inc.description}")
    if inc.fingerprint:
        lines.append(f"Fingerprint: {inc.fingerprint}")
    return "\n".join(lines)


def _format_events(ctx: InvestigationContext, limit: int = 10) -> str:
    events = ctx.events[:limit]
    if not events:
        return "(no events)"
    parts = []
    for i, ev in enumerate(events, 1):
        lines = [f"Event {i}: {ev.title}"]
        if ev.level:
            lines.append(f"  Level: {ev.level}")
        if ev.error_type:
            lines.append(f"  Error type: {ev.error_type}")
        if ev.error_message:
            msg = ev.error_message[:300]
            lines.append(f"  Message: {msg}")
        if ev.fingerprint:
            lines.append(f"  Fingerprint: {ev.fingerprint}")
        lines.append(f"  Occurred: {ev.occurred_at}")
        lines.append(f"  Service: {ev.service_name}")
        parts.append("\n".join(lines))
    result = "\n\n".join(parts)
    if len(ctx.events) > limit:
        result += f"\n\n(... {len(ctx.events) - limit} more events omitted)"
    return result


def _format_prior_result(ctx: InvestigationContext, agent_type: str) -> str | None:
    for r in ctx.prior_results:
        if r.agent_type == agent_type and r.output_data:
            import json

            return json.dumps(r.output_data, indent=2, default=str)[:2000]
    return None


def _format_dependencies(ctx: InvestigationContext) -> str:
    if not ctx.dependencies:
        return "(no dependency information available)"
    deps = ctx.dependencies
    lines = []
    for d in deps.dependencies:
        lines.append(f"  Depends on: {d.service_name} ({d.dependency_type})")
    for d in deps.dependents:
        lines.append(f"  Depended on by: {d.service_name} ({d.dependency_type})")
    if not lines:
        return "(no direct dependencies registered)"
    return "\n".join(lines)


def build_triage_prompt(ctx: InvestigationContext) -> str:
    return f"""You are the Triage Agent for IncidentIQ, an incident intelligence platform.
Analyze the following incident and its events to classify the incident and recommend a severity.

## Incident
{_format_incident(ctx)}

## Events
{_format_events(ctx)}

## Service Dependencies
{_format_dependencies(ctx)}

## Your Task
1. Classify this incident into one of: runtime_error, dependency_failure, configuration_error, resource_exhaustion, security_issue, data_integrity, performance_degradation, infrastructure_error, or unknown
2. Recommend a severity: "critical", "high", "medium", or "low"
3. Explain your severity rationale grounded in the observed symptoms
4. Identify context gaps (what information is missing that would help)
5. Suggest which specialist agents should investigate: "correlation", "repository", "historical", "rca"

IMPORTANT:
- Base your analysis only on the evidence provided
- Your severity recommendation is advisory only, not a decision
- Your confidence score is indicative only, NOT a calibrated probability
- Distinguish observed facts from inferences

Respond in JSON:
{{
  "classification": "string",
  "severity_recommendation": "critical|high|medium|low",
  "severity_rationale": "string explaining why based on observed symptoms",
  "error_rate_severity": "critical|high|medium|low (how severe is the rate of errors)",
  "availability_assessment": "total_outage|major_degradation|partial_degradation|minor_impact|no_impact",
  "confidence": 0.0 to 1.0,
  "context_gaps": ["list of missing information"],
  "suggested_agents": ["list of agent type strings"]
}}"""


def build_repository_prompt(ctx: InvestigationContext) -> str:
    changes_text = "(no changes retrieved)"
    if ctx.repo_changes:
        parts = []
        for i, ch in enumerate(ctx.repo_changes[:15], 1):
            lines = [f"Change {i}: [{ch.change_type}] {ch.external_id}"]
            if ch.title:
                lines.append(f"  Title: {ch.title}")
            if ch.author:
                lines.append(f"  Author: {ch.author}")
            if ch.changed_at:
                lines.append(f"  Date: {ch.changed_at}")
            if ch.changed_files:
                files = [f.get("filename", "?") for f in ch.changed_files[:10]]
                lines.append(f"  Files: {', '.join(files)}")
            parts.append("\n".join(lines))
        changes_text = "\n\n".join(parts)

    return f"""You are the Repository Intelligence Agent for IncidentIQ.
Analyze recent code changes in the repository to identify potential regression links to the incident.

## Incident
{_format_incident(ctx)}

## Events
{_format_events(ctx, limit=5)}

## Repository: {ctx.repo_full_name or 'unknown'}
## Recent Changes
{changes_text}

## Your Task
1. Identify which changes are potentially relevant to this incident
2. For each relevant change, explain the temporal and technical correlation
3. Rate your overall confidence in a code-change regression link

IMPORTANT:
- Temporal proximity is a SIGNAL, never proof of causation (§13.3)
- Explain limitations of your correlation explicitly
- Do not present correlation as confirmed causation

Respond in JSON:
{{
  "relevant_changes": [
    {{
      "external_id": "commit sha or PR number",
      "relevance": "why this change might be related",
      "confidence": 0.0 to 1.0,
      "signals": ["preceded_incident", "file_overlap", etc.]
    }}
  ],
  "overall_assessment": "summary of change-impact analysis",
  "limitations": "why this is not proof of causation",
  "confidence": 0.0 to 1.0
}}"""


def build_historical_prompt(ctx: InvestigationContext) -> str:
    matches_text = "(no historical matches)"
    if ctx.historical_matches:
        parts = []
        for i, m in enumerate(ctx.historical_matches[:10], 1):
            lines = [f"Match {i}: {m.title} (similarity: {m.similarity:.2f})"]
            lines.append(f"  Service: {m.service_name}, Severity: {m.severity}")
            if m.root_cause:
                lines.append(f"  Root cause: {m.root_cause[:200]}")
            if m.resolution:
                lines.append(f"  Resolution: {m.resolution[:200]}")
            if m.summary:
                lines.append(f"  Summary: {m.summary[:200]}")
            parts.append("\n".join(lines))
        matches_text = "\n\n".join(parts)

    return f"""You are the Historical Intelligence Agent for IncidentIQ.
Analyze similar past incidents to find relevant patterns, resolutions, and lessons learned.

## Current Incident
{_format_incident(ctx)}

## Events
{_format_events(ctx, limit=5)}

## Historical Matches
{matches_text}

## Your Task
1. Assess which historical matches are most relevant and why
2. Identify any resolution guidance that could apply to the current incident
3. Note similarities and differences between past incidents and this one
4. Rate the overall usefulness of historical context

Respond in JSON:
{{
  "analysis": "overall assessment of historical relevance",
  "relevant_matches": [
    {{
      "title": "match title",
      "relevance": "why this match is relevant",
      "applicable_resolution": "resolution guidance if any, or null",
      "similarity_rationale": "what signals contributed to the match"
    }}
  ],
  "has_actionable_guidance": true or false,
  "confidence": 0.0 to 1.0
}}"""


def build_rca_prompt(ctx: InvestigationContext) -> str:
    triage_text = _format_prior_result(ctx, AGENT_TRIAGE) or "(not available)"
    correlation_text = _format_prior_result(ctx, "correlation") or "(not available)"
    repo_text = _format_prior_result(ctx, AGENT_REPOSITORY) or "(not available)"
    historical_text = _format_prior_result(ctx, AGENT_HISTORICAL) or "(not available)"

    return f"""You are the Root Cause Analysis Agent for IncidentIQ.
Construct and rank competing hypotheses for the root cause of this incident based on all gathered evidence.

## Incident
{_format_incident(ctx)}

## Events
{_format_events(ctx)}

## Prior Agent Findings
### Triage
{triage_text}

### Correlation
{correlation_text}

### Repository Intelligence
{repo_text}

### Historical Intelligence
{historical_text}

## Your Task
Produce ranked competing hypotheses. For each hypothesis:
1. State the suspected cause clearly
2. List supporting evidence (reference evidence by description)
3. List contradicting evidence
4. List missing information needed to confirm or rule out
5. Assign indicative confidence (NOT calibrated)

IMPORTANT:
- These are CANDIDATE explanations, never confirmed root causes
- Explicitly state uncertainty and what remains unknown
- Never present a suspected cause as confirmed without verification evidence
- Distinguish observed facts from inferences
- If evidence supports multiple explanations, present them as competing hypotheses

Respond in JSON:
{{
  "hypotheses": [
    {{
      "rank": 1,
      "statement": "clear statement of the suspected cause",
      "rationale": "reasoning for this hypothesis",
      "supporting_evidence": ["list of supporting evidence"],
      "contradicting_evidence": ["list of contradicting evidence"],
      "missing_information": ["what's needed to confirm"],
      "confidence": 0.0 to 1.0
    }}
  ],
  "uncertainty": "explicit statement of what remains unknown",
  "has_competing": true if multiple hypotheses have meaningful support
}}"""


def build_remediation_prompt(ctx: InvestigationContext) -> str:
    rca_text = _format_prior_result(ctx, AGENT_RCA) or "(not available)"
    repo_text = _format_prior_result(ctx, AGENT_REPOSITORY) or "(not available)"
    historical_text = _format_prior_result(ctx, AGENT_HISTORICAL) or "(not available)"

    return f"""You are the Remediation Agent for IncidentIQ.
Propose actionable remediation recommendations based on the investigation findings.

## Incident
{_format_incident(ctx)}

## Root Cause Analysis
{rca_text}

## Repository Intelligence
{repo_text}

## Historical Intelligence
{historical_text}

## Your Task
Propose safe, actionable remediation steps. For each recommendation:
1. Title and description of the action
2. Expected benefit
3. Risk assessment of taking this action
4. Prerequisites
5. Verification steps to confirm the fix works
6. Rollback considerations

IMPORTANT:
- Production-changing actions (deployments, rollbacks, restarts, infrastructure changes) are OUT OF SCOPE
- Recommend investigation, code review, testing, and monitoring actions
- If a GitHub issue should be created to track follow-up, note that (requires human approval)
- Each recommendation needs clear verification steps

Respond in JSON:
{{
  "recommendations": [
    {{
      "rank": 1,
      "title": "short action title",
      "description": "what to do and why",
      "expected_benefit": "what improvement is expected",
      "risk_assessment": "risk of taking this action",
      "prerequisites": ["list"],
      "verification_steps": ["list"],
      "rollback_considerations": "how to undo if it fails",
      "confidence": 0.0 to 1.0
    }}
  ],
  "should_create_github_issue": true or false,
  "github_issue_summary": "proposed issue summary if applicable, or null",
  "limitations": "what these recommendations cannot address"
}}"""


def build_reporting_prompt(ctx: InvestigationContext) -> str:
    triage_text = _format_prior_result(ctx, AGENT_TRIAGE) or "(not available)"
    rca_text = _format_prior_result(ctx, AGENT_RCA) or "(not available)"
    remediation_text = _format_prior_result(ctx, AGENT_REMEDIATION) or "(not available)"

    agent_results = {r.agent_type: bool(r.output_data) for r in ctx.prior_results}
    ran_agents = [k for k, v in agent_results.items() if v]

    events_sorted = sorted(ctx.events, key=lambda e: e.occurred_at)
    timeline_events = []
    for ev in events_sorted[:20]:
        timeline_events.append(f"  {ev.occurred_at}: {ev.title} (level={ev.level})")
    timeline_text = "\n".join(timeline_events) if timeline_events else "(no events)"

    return f"""You are the Reporting Agent for IncidentIQ.
Generate a structured investigation report from all gathered evidence and agent findings.

## Incident
{_format_incident(ctx)}

## Event Timeline
{timeline_text}

## Triage Classification
{triage_text}

## Root Cause Analysis
{rca_text}

## Remediation Recommendations
{remediation_text}

## Agents That Contributed
{', '.join(ran_agents) if ran_agents else 'none'}

## Your Task
Produce a structured investigation report with:
1. An executive summary (1-3 sentences)
2. Report sections covering: incident overview (fact), triage (fact), root cause hypotheses (hypothesis), recommendations (recommendation)
3. A chronological timeline narrative
4. An explicit uncertainty explanation
5. An execution summary of which agents contributed

IMPORTANT:
- Visually distinguish facts, hypotheses, recommendations, and notes
- Never expose internal prompts or chain-of-thought
- State uncertainty explicitly
- Reference evidence, don't duplicate raw data

Respond in JSON:
{{
  "executive_summary": "1-3 sentence overview",
  "sections": [
    {{
      "heading": "section title",
      "content": "section content",
      "kind": "fact|hypothesis|recommendation|note"
    }}
  ],
  "timeline_summary": "chronological narrative",
  "uncertainty_explanation": "what remains unknown",
  "execution_summary": "which agents ran and what they found"
}}"""


PROMPT_BUILDERS: dict[str, callable] = {
    AGENT_TRIAGE: build_triage_prompt,
    AGENT_REPOSITORY: build_repository_prompt,
    AGENT_HISTORICAL: build_historical_prompt,
    AGENT_RCA: build_rca_prompt,
    AGENT_REMEDIATION: build_remediation_prompt,
    AGENT_REPORTING: build_reporting_prompt,
}


def build_prompt(agent_type: str, ctx: InvestigationContext) -> str | None:
    """Build the LLM prompt for an agent, or None if the agent is deterministic."""
    builder = PROMPT_BUILDERS.get(agent_type)
    if builder is None:
        return None
    return builder(ctx)


# ---------------------------------------------------------------------------
# Orchestrator prompts (hybrid planning, §6.1, §6.4)
# ---------------------------------------------------------------------------

def build_orchestrator_plan_prompt(ctx: InvestigationContext) -> str:
    """Prompt for initial investigation planning (§6.4)."""
    return f"""You are the Investigation Orchestrator for IncidentIQ.
Given the following incident, produce an investigation strategy and suggest which specialist agents should run first.

## Incident
{_format_incident(ctx)}

## Events
{_format_events(ctx)}

## Service Dependencies
{_format_dependencies(ctx)}

## Available Agents
- triage: classify incident type, severity, identify gaps (always runs first)
- correlation: find duplicate/related incidents, dependency cascades
- repository: analyze recent code changes for regression links (requires mapped repo)
- historical: retrieve similar past incidents and resolutions (requires knowledge base or recurrence pattern)
- rca: construct competing root cause hypotheses (runs after evidence gathering)
- remediation: propose safe remediation steps (runs after RCA)
- reporting: generate investigation report (runs last)

## Your Task
1. Assess the incident's characteristics and urgency
2. Suggest an investigation strategy narrative (1-3 sentences)
3. Identify which specialist agents (beyond triage) are most valuable and why
4. Flag any evidence gaps visible from the initial data

IMPORTANT:
- Triage always runs first; you are advising on the overall strategy
- State transitions, task execution, and authorization remain deterministic
- Your suggestions enrich the plan but do not override availability constraints

Respond in JSON:
{{
  "strategy_narrative": "1-3 sentence investigation approach",
  "priority_agents": ["ordered list of agent types most valuable for this incident"],
  "reasoning": "why these agents in this order",
  "initial_gaps": ["evidence gaps visible from the incident data"],
  "urgency_assessment": "low|medium|high|critical"
}}"""


def build_orchestrator_delegation_prompt(
    ctx: InvestigationContext,
    triage_output: dict,
    available_specialists: list[str],
    unavailable_specialists: dict[str, str],
) -> str:
    """Prompt for specialist selection after triage (§6.4, FR-10)."""
    import json

    triage_text = json.dumps(triage_output, indent=2, default=str)[:2000]
    available_text = ", ".join(available_specialists) if available_specialists else "(none)"
    unavail_parts = []
    for agent, reason in unavailable_specialists.items():
        unavail_parts.append(f"  - {agent}: {reason}")
    unavail_text = "\n".join(unavail_parts) if unavail_parts else "  (none)"

    return f"""You are the Investigation Orchestrator for IncidentIQ.
Triage has completed. Based on its findings and the available integrations, advise which specialist agents should run and why.

## Incident
{_format_incident(ctx)}

## Triage Result
{triage_text}

## Service Dependencies
{_format_dependencies(ctx)}

## Available Specialists (integration/data requirements met)
{available_text}

## Unavailable Specialists (and why)
{unavail_text}

## Your Task
1. For each available specialist, assess whether it should run and provide a delegation reason
2. Suggest a priority ordering for the selected specialists
3. Identify what evidence each selected specialist should focus on
4. Note any investigation gaps that the available specialists cannot address

IMPORTANT:
- You can only select from AVAILABLE specialists — unavailable ones lack required integrations/data
- Correlation always runs (determining "nothing related" is itself valuable)
- Your delegation reasons are recorded in the audit trail (§6.4)
- State transitions and task execution remain deterministic

Respond in JSON:
{{
  "specialist_decisions": [
    {{
      "agent_type": "agent name",
      "should_run": true or false,
      "delegation_reason": "why this agent should or should not run",
      "focus": "what this agent should look for given the triage findings",
      "priority": 1 to N (1 = highest)
    }}
  ],
  "investigation_gaps": ["gaps the available specialists cannot cover"],
  "overall_assessment": "1-2 sentence assessment of the investigation path"
}}"""


def build_orchestrator_summary_prompt(
    ctx: InvestigationContext,
    task_counts: dict[str, int],
    task_outputs: dict[str, dict | None],
) -> str:
    """Prompt for composing the final investigation summary (§6.6)."""
    import json

    outputs_text = []
    for agent_type, output in task_outputs.items():
        if output:
            outputs_text.append(
                f"### {agent_type}\n{json.dumps(output, indent=2, default=str)[:1500]}"
            )
    outputs_joined = "\n\n".join(outputs_text) if outputs_text else "(no agent outputs)"

    counts_text = ", ".join(f"{n} {status}" for status, n in sorted(task_counts.items()))

    risk_text = "(not available)"
    # Risk info may be in the incident view
    inc = ctx.incident

    return f"""You are the Investigation Orchestrator for IncidentIQ.
The investigation has completed. Compose a coherent final summary from all agent findings.

## Incident
{_format_incident(ctx)}

## Task Outcomes
{counts_text}

## Agent Outputs
{outputs_joined}

## Your Task
Produce a concise, coherent final investigation summary (3-6 sentences) that:
1. States the incident classification and severity
2. Summarizes the leading hypothesis (if any) with appropriate uncertainty
3. Notes key evidence: correlated incidents, relevant code changes, historical matches
4. Mentions recommendations and their status
5. Flags any unresolved evidence gaps

IMPORTANT:
- Distinguish facts from hypotheses — never present a hypothesis as confirmed
- Reference agent findings by name, not raw data
- Keep it concise — this is a summary, not a report
- State uncertainty explicitly

Respond in JSON:
{{
  "summary": "3-6 sentence coherent investigation summary",
  "key_findings": ["list of the most important findings"],
  "unresolved_gaps": ["evidence gaps that remain"]
}}"""
