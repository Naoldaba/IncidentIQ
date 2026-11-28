"""Context-retrieval service for external agent inputs (SRS §7.2, §6.7, §8.2).

Agents are pure and never touch the network (§6.3); the backend fetches external
context on their behalf and hands it in through the scoped investigation context.
This module does that for the **Repository Intelligence Agent**: it resolves
whether repository retrieval is available for an incident's service, runs the
fetch through the backend GitHub client, and records the read as a policy-gated,
budgeted, audited tool call (§6.7, FR-13, FR-34).

Availability has two modes:

  - **live** — a connected GitHub integration permits ``github.get_commits`` via
    the tool policy; the configured server-side token is used (§8.2).
  - **fixture** — no live credentials, but the bundled example fixtures let the
    core demo retrieve representative changes without a paid plan (§8.1). Used only
    outside production.

The orchestrator calls :func:`resolve_repo_retrieval` to decide whether to
*delegate* the Repository agent (FR-10); the runner calls :func:`fetch_repo_changes`
to populate the context before running it.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, replace
from pathlib import Path

from sqlalchemy.orm import Session

from app.config import get_settings
from app.integrations.credentials import resolve_github_token
from app.integrations.github import (
    FixtureGitHubClient,
    GitHubClient,
    HttpGitHubClient,
)
from app.logging_config import get_logger
from app.models.audit import ACTOR_AGENT, OUTCOME_REJECTED, OUTCOME_SUCCESS
from app.models.investigation import AgentTask, Investigation
from app.orchestration.audit import record_audit
from app.orchestration.budgets import (
    BUDGET_TOOL_CALLS,
    BudgetExceeded,
    evaluate_budget,
)
from app.orchestration.context import InvestigationContext, RepoChangeView
from app.orchestration.policy import evaluate_tool_request

logger = get_logger("incidentiq.retrieval")

_FIXTURES_GITHUB_DIR = Path(__file__).resolve().parents[3] / "fixtures" / "github"

GITHUB_TOOL = "github.get_commits"

MODE_LIVE = "live"
MODE_FIXTURE = "fixture"
MODE_NONE = "none"


@dataclass(frozen=True)
class RepoRetrievalPlan:
    """Whether (and how) repository context can be retrieved for a service."""

    available: bool
    mode: str
    reason: str
    token: str | None = None


def _github_client(mode: str, token: str | None = None) -> GitHubClient | None:
    if mode == MODE_LIVE and token:
        return HttpGitHubClient(token)
    if mode == MODE_FIXTURE and _FIXTURES_GITHUB_DIR.exists():
        return FixtureGitHubClient(_FIXTURES_GITHUB_DIR)
    return None


def resolve_repo_retrieval(
    repo_full_name: str | None,
    context: InvestigationContext,
    *,
    github_token: str | None = None,
) -> RepoRetrievalPlan:
    """Decide if repository retrieval is available for the incident (FR-10, §6.7).

    Pure/deterministic given the context's policy. The tool policy decides the live
    path; a fixtures fallback keeps the demo working outside production (§8.1).
    ``github_token`` is resolved from the workspace Integration by the caller.
    """
    if not repo_full_name:
        return RepoRetrievalPlan(
            False, MODE_NONE, "No repository is mapped to the incident's service (FR-02)."
        )

    settings = get_settings()
    decision = evaluate_tool_request(GITHUB_TOOL, context.policy)
    if decision.allowed and github_token:
        return RepoRetrievalPlan(
            True, MODE_LIVE, f"GitHub connected; retrieving changes for {repo_full_name}.",
            token=github_token,
        )

    if not settings.is_production and _FIXTURES_GITHUB_DIR.exists():
        return RepoRetrievalPlan(
            True,
            MODE_FIXTURE,
            f"GitHub not connected; using bundled demo fixtures for {repo_full_name}.",
        )

    return RepoRetrievalPlan(False, MODE_NONE, decision.reason)


# Overridable seam so tests can inject a deterministic client without network I/O.
def _client_for(plan: RepoRetrievalPlan) -> GitHubClient | None:
    return _github_client(plan.mode, plan.token)


def fetch_repo_changes(
    db: Session, investigation: Investigation, task: AgentTask, context: InvestigationContext
) -> InvestigationContext:
    """Populate ``context.repo_changes`` for the Repository agent (FR-19, §6.7).

    Resolves availability, runs the backend GitHub client, normalizes to
    ``RepoChangeView``, and records the retrieval as a budgeted, audited tool call.
    Returns the (possibly) augmented context; on any failure it returns the context
    unchanged so the agent can still report honestly (NFR-03).
    """
    token = resolve_github_token(db, task.workspace_id)
    plan = resolve_repo_retrieval(context.repo_full_name, context, github_token=token)
    if not plan.available:
        record_audit(
            db,
            workspace_id=task.workspace_id,
            actor_kind=ACTOR_AGENT,
            actor_id=task.agent_type,
            actor_label="repository agent",
            operation="tool.request.evaluated",
            target_type="tool",
            target_id=GITHUB_TOOL,
            outcome=OUTCOME_REJECTED,
            correlation_id=investigation.id,
            metadata={"decision": "deny", "reason": plan.reason},
        )
        db.commit()
        return context

    client = _client_for(plan)
    if client is None:
        return context

    # Retrieval is a read-only tool call: it counts against the tool budget and is
    # audited (§6.7, FR-13, FR-34).
    investigation.tool_calls_used += 1
    budget = evaluate_budget(investigation)
    if BUDGET_TOOL_CALLS in budget.exceeded_dimensions:
        raise BudgetExceeded(BUDGET_TOOL_CALLS, "Tool-call budget exhausted.")

    # Window the fetch to around the incident so results are relevant (§6.7).
    from datetime import datetime, timedelta, timezone

    since = until = None
    if context.events:
        times: list[datetime] = []
        for e in context.events:
            if not e.occurred_at:
                continue
            try:
                dt = datetime.fromisoformat(e.occurred_at)
            except ValueError:
                continue
            # Coerce naive (SQLite) timestamps to UTC so comparisons never raise.
            times.append(dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc))
        if times:
            since = min(times) - timedelta(days=14)
            until = max(times) + timedelta(hours=6)

    changes = client.list_recent_changes(
        context.repo_full_name, since=since, until=until
    )
    views = tuple(
        RepoChangeView(
            change_type=c.change_type,
            external_id=c.external_id,
            title=c.title,
            author=c.author,
            url=c.url,
            changed_at=c.changed_at.isoformat() if c.changed_at else None,
            changed_files=c.changed_files,
            repo_full_name=c.repo_full_name,
        )
        for c in changes
    )

    record_audit(
        db,
        workspace_id=task.workspace_id,
        actor_kind=ACTOR_AGENT,
        actor_id=task.agent_type,
        actor_label="repository agent",
        operation="tool.request.executed",
        target_type="tool",
        target_id=GITHUB_TOOL,
        outcome=OUTCOME_SUCCESS,
        correlation_id=investigation.id,
        metadata={
            "mode": plan.mode,
            "repo": context.repo_full_name,
            "changes_retrieved": len(views),
        },
        message=plan.reason,
    )
    db.commit()

    return replace(context, repo_changes=views, repo_retrieval_mode=plan.mode)
