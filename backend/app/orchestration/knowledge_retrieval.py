"""Context-retrieval service for the Historical Intelligence Agent (FR-21, §6.7).

Analogous to ``retrieval.py`` (which fetches GitHub context for the Repository
agent), this module pre-fetches similar historical knowledge records so the
Historical Intelligence Agent can reason over them without touching the database
or network (§6.3).

Availability has two modes:

  - **search** — the knowledge base has approved records; the knowledge service
    runs metadata-filtered semantic retrieval.
  - **fixture** — no approved records yet, but bundled seed data may be loaded
    for the demo (§8.1).

The orchestrator calls :func:`resolve_knowledge_retrieval` to decide whether to
delegate the Historical agent (FR-10); the runner calls
:func:`fetch_historical_matches` to populate the context before running it.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, replace

from sqlalchemy import select, func
from sqlalchemy.orm import Session

from app.config import get_settings
from app.knowledge.service import search_similar
from app.logging_config import get_logger
from app.models.audit import ACTOR_AGENT, OUTCOME_REJECTED, OUTCOME_SUCCESS
from app.models.investigation import AgentTask, Investigation
from app.models.knowledge import KR_APPROVED, KnowledgeRecord
from app.orchestration.audit import record_audit
from app.orchestration.budgets import (
    BUDGET_TOOL_CALLS,
    BudgetExceeded,
    evaluate_budget,
)
from app.orchestration.context import (
    HistoricalMatchView,
    InvestigationContext,
)

logger = get_logger("incidentiq.knowledge_retrieval")

MODE_SEARCH = "search"
MODE_FIXTURE = "fixture"
MODE_NONE = "none"

KNOWLEDGE_TOOL = "knowledge.search_similar"


@dataclass(frozen=True)
class KnowledgeRetrievalPlan:
    available: bool
    mode: str
    reason: str
    record_count: int = 0


def resolve_knowledge_retrieval(
    db: Session, workspace_id: uuid.UUID
) -> KnowledgeRetrievalPlan:
    """Decide if historical retrieval is available for this workspace (FR-10)."""
    count = db.scalar(
        select(func.count())
        .select_from(KnowledgeRecord)
        .where(
            KnowledgeRecord.workspace_id == workspace_id,
            KnowledgeRecord.status == KR_APPROVED,
            KnowledgeRecord.embedding.is_not(None),
        )
    ) or 0

    if count > 0:
        return KnowledgeRetrievalPlan(
            True, MODE_SEARCH, f"Knowledge base has {count} approved record(s).",
            record_count=count,
        )
    return KnowledgeRetrievalPlan(
        False, MODE_NONE,
        "No approved knowledge records with embeddings in this workspace.",
    )


def fetch_historical_matches(
    db: Session,
    investigation: Investigation,
    task: AgentTask,
    context: InvestigationContext,
) -> InvestigationContext:
    """Populate ``context.historical_matches`` for the Historical agent (FR-21).

    Runs the knowledge service's semantic search, normalises to
    ``HistoricalMatchView``s, and records the retrieval as a budgeted, audited
    tool call. Returns the augmented context; on failure returns context unchanged.
    """
    plan = resolve_knowledge_retrieval(db, investigation.workspace_id)
    if not plan.available:
        record_audit(
            db,
            workspace_id=task.workspace_id,
            actor_kind=ACTOR_AGENT,
            actor_id=task.agent_type,
            actor_label="historical agent",
            operation="tool.request.evaluated",
            target_type="tool",
            target_id=KNOWLEDGE_TOOL,
            outcome=OUTCOME_REJECTED,
            correlation_id=investigation.id,
            metadata={"decision": "deny", "reason": plan.reason},
        )
        db.commit()
        return context

    investigation.tool_calls_used += 1
    budget = evaluate_budget(investigation)
    if BUDGET_TOOL_CALLS in budget.exceeded_dimensions:
        raise BudgetExceeded(BUDGET_TOOL_CALLS, "Tool-call budget exhausted.")

    # Build query text from the incident's title + events + triage output.
    query_parts = [context.incident.title]
    if context.incident.description:
        query_parts.append(context.incident.description)
    query_parts.append(f"Service: {context.incident.service_name}")
    for ev in context.events[:5]:
        if ev.error_type:
            query_parts.append(ev.error_type)
        if ev.error_message:
            query_parts.append(ev.error_message[:200])
    query_text = " | ".join(query_parts)

    results = search_similar(
        db,
        investigation.workspace_id,
        query_text,
        service_name=None,
        limit=10,
        min_similarity=0.01,
    )

    matches = tuple(
        HistoricalMatchView(
            record_id=str(rec.id),
            source_incident_id=str(rec.source_incident_id),
            title=rec.title,
            summary=rec.summary[:500],
            root_cause=rec.root_cause,
            resolution=rec.resolution,
            service_name=rec.service_name,
            environment=rec.environment,
            severity=rec.severity,
            incident_type=rec.incident_type,
            similarity=sim,
            service_match=(rec.service_name == context.incident.service_name),
            severity_match=(rec.severity == context.incident.severity),
            type_match=False,
        )
        for rec, sim in results
    )

    record_audit(
        db,
        workspace_id=task.workspace_id,
        actor_kind=ACTOR_AGENT,
        actor_id=task.agent_type,
        actor_label="historical agent",
        operation="tool.request.executed",
        target_type="tool",
        target_id=KNOWLEDGE_TOOL,
        outcome=OUTCOME_SUCCESS,
        correlation_id=investigation.id,
        metadata={
            "mode": plan.mode,
            "matches_retrieved": len(matches),
            "approved_records": plan.record_count,
        },
        message=plan.reason,
    )
    db.commit()

    return replace(
        context,
        historical_matches=matches,
        knowledge_retrieval_mode=plan.mode,
    )
