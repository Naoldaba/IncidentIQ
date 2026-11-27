"""Repository Intelligence Agent (SRS §6.2, FR-19/20).

Correlates incident timing and symptoms with recent code changes (commits/PRs)
retrieved by the backend GitHub client and handed in through the context
(``repo_changes``) — the agent never fetches anything itself or holds a token
(§8.2). It emits ``ChangeRefDraft``s the runner persists as ``ChangeReference``
rows, plus evidence (FR-25).

It **explains supporting evidence and limitations and never presents correlation
as proof** (FR-20, §13.3): a change close in time to the incident is a *signal*,
weighed by temporal proximity (and file overlap when available), with the
limitation stated explicitly. Deterministic (no model call) for a reproducible,
free-tier-safe slice (§8.1, §6.8).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.models.findings import CHANGE_COMMIT, CHANGE_PULL_REQUEST
from app.models.investigation import AGENT_REPOSITORY
from app.orchestration.agents.base import (
    AgentRunResult,
    ChangeRefDraft,
    EvidenceDraft,
)
from app.orchestration.agents.schemas import RepositoryOutput
from app.orchestration.context import InvestigationContext, RepoChangeView

# A change within this window *before* the incident is the strongest signal.
_PRE_INCIDENT_WINDOW = timedelta(days=3)
_LIMITATION = (
    "Temporal and technical proximity indicate a possible regression link only; "
    "this is not proof of causation and must be confirmed against the failure."
)


def _as_utc(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _score_change(
    change: RepoChangeView, incident_start: datetime | None
) -> tuple[float, list[str], str]:
    """Indicative relevance score + signals + rationale for one change (FR-20)."""
    signals: list[str] = []
    confidence = 0.3  # a retrieved change is weakly relevant by default
    changed_at = _as_utc(change.changed_at)

    if changed_at and incident_start:
        delta = incident_start - changed_at
        if timedelta(0) <= delta <= _PRE_INCIDENT_WINDOW:
            signals.append("preceded_incident")
            # Closer to the incident → higher indicative confidence.
            closeness = 1.0 - (delta / _PRE_INCIDENT_WINDOW)
            confidence = max(confidence, 0.5 + 0.4 * closeness)
        elif delta < timedelta(0):
            signals.append("after_incident")
            confidence = 0.1  # landed after the incident began — unlikely cause
    else:
        signals.append("undated_change")

    if change.changed_files:
        signals.append("changed_files_available")
        confidence = min(0.95, confidence + 0.05)

    rationale = (
        f"{change.change_type} {change.external_id} "
        + (
            "landed shortly before the incident window"
            if "preceded_incident" in signals
            else "is a recent change in the mapped repository"
        )
        + f". {_LIMITATION}"
    )
    return round(confidence, 2), signals, rationale


class RepositoryIntelligenceAgent:
    """Deterministic change-impact correlation over retrieved repo changes."""

    agent_type = AGENT_REPOSITORY
    schema_version = "1"
    output_model = RepositoryOutput

    def run(self, context: InvestigationContext) -> AgentRunResult:
        mode = context.repo_retrieval_mode or "none"
        changes = context.repo_changes

        incident_start = min(
            (_as_utc(e.occurred_at) for e in context.events if e.occurred_at),
            default=None,
            key=lambda d: d or datetime.max.replace(tzinfo=timezone.utc),
        )

        change_refs: list[ChangeRefDraft] = []
        evidence: list[EvidenceDraft] = []
        relevant_ids: list[str] = []
        top_conf = 0.0

        for change in changes:
            confidence, signals, rationale = _score_change(change, incident_start)
            # Keep changes that are at least weakly relevant; drop clear post-incident noise.
            if "after_incident" in signals and confidence <= 0.1:
                continue
            relevant_ids.append(change.external_id)
            top_conf = max(top_conf, confidence)
            change_refs.append(
                ChangeRefDraft(
                    repo_full_name=change.repo_full_name,
                    change_type=change.change_type,
                    external_id=change.external_id,
                    title=change.title,
                    author=change.author,
                    url=change.url,
                    changed_files=change.changed_files,
                    changed_at=change.changed_at,
                    confidence=confidence,
                    signals=tuple(signals),
                    correlation_rationale=rationale,
                )
            )
            label = "commit" if change.change_type == CHANGE_COMMIT else "PR"
            evidence.append(
                EvidenceDraft(
                    source_type="github",
                    source_reference=f"{change.repo_full_name}#{change.external_id}",
                    content_summary=f"{label} {change.external_id}: {change.title or ''}".strip(),
                    relevance_rationale=rationale,
                    redaction_status="none",
                )
            )

        if not context.repo_full_name:
            limitations = "No repository is mapped to the incident's service (FR-02)."
        elif not changes:
            limitations = (
                "No changes were retrieved for the mapped repository in the incident "
                "window; a change-based regression cannot be assessed. " + _LIMITATION
            )
        else:
            limitations = _LIMITATION

        output = RepositoryOutput(
            repo_full_name=context.repo_full_name,
            retrieval_mode=mode,
            changes_examined=len(changes),
            relevant_change_count=len(change_refs),
            relevant_external_ids=relevant_ids,
            limitations=limitations,
            confidence_indicative=round(top_conf, 2),
            evidence_refs=[],  # backfilled by the runner
        )

        return AgentRunResult(
            output=output.model_dump(),
            evidence=tuple(evidence),
            change_refs=tuple(change_refs),
            model_calls=0,
            summary=(
                f"Examined {len(changes)} change(s) from {context.repo_full_name or 'no repo'} "
                f"({mode}); {len(change_refs)} potentially relevant. Not proof of cause."
            ),
        )
