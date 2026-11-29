"""Repository Intelligence Agent (SRS §6.2, FR-19/20).

Correlates incident timing and symptoms with recent code changes (commits/PRs)
retrieved by the backend GitHub client and handed in through the context
(``repo_changes``) — the agent never fetches anything itself or holds a token
(§8.2). When Gemini is configured, the runner pre-fetches an LLM analysis;
the agent uses it to enrich its confidence and rationale for each change.

It **explains supporting evidence and limitations and never presents correlation
as proof** (FR-20, §13.3): a change close in time to the incident is a *signal*,
weighed by temporal proximity (and file overlap when available), with the
limitation stated explicitly.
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
from app.orchestration.agents.schemas import SCHEMA_VERSION, RepositoryOutput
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


def _extract_symbols(context: InvestigationContext) -> set[str]:
    """Extract file/module/symbol hints from the incident's events (FR-20 depth).

    Looks at error types, culprit paths, and stack-trace fragments to find
    tokens that might match changed filenames — a **signal**, not proof.
    """
    symbols: set[str] = set()
    for ev in context.events:
        if ev.error_type:
            parts = ev.error_type.rsplit(".", 1)
            for p in parts:
                cleaned = p.strip().lower()
                if cleaned and len(cleaned) > 2:
                    symbols.add(cleaned)
    return symbols


def _file_overlap_signals(
    change: RepoChangeView, symbols: set[str]
) -> tuple[list[str], list[str]]:
    """Check whether any changed file names overlap with incident symbols (FR-20).

    Returns ``(affected_files, signals)`` where ``affected_files`` lists the
    filenames that matched and ``signals`` has the signal tags to record.
    """
    affected: list[str] = []
    signals: list[str] = []
    if not change.changed_files or not symbols:
        return affected, signals
    for f in change.changed_files:
        fname = (f.get("filename") or "").lower()
        if not fname:
            continue
        # Match against module names / error symbols extracted from events.
        base = fname.rsplit("/", 1)[-1].rsplit(".", 1)[0]
        if any(sym in fname or sym in base for sym in symbols):
            affected.append(f.get("filename") or fname)
    if affected:
        signals.append("file_symbol_overlap")
    return affected, signals


def _score_change(
    change: RepoChangeView,
    incident_start: datetime | None,
    symbols: set[str] | None = None,
) -> tuple[float, list[str], str, list[str]]:
    """Indicative relevance score + signals + rationale + affected files (FR-20).

    Phase 6 depth: also checks whether changed filenames overlap with error
    symbols from the incident's events ("file_symbol_overlap" signal). This is
    a **signal, not proof** (§13.3).
    """
    signals: list[str] = []
    affected_files: list[str] = []
    confidence = 0.3  # a retrieved change is weakly relevant by default
    changed_at = _as_utc(change.changed_at)

    if changed_at and incident_start:
        delta = incident_start - changed_at
        if timedelta(0) <= delta <= _PRE_INCIDENT_WINDOW:
            signals.append("preceded_incident")
            closeness = 1.0 - (delta / _PRE_INCIDENT_WINDOW)
            confidence = max(confidence, 0.5 + 0.4 * closeness)
        elif delta < timedelta(0):
            signals.append("after_incident")
            confidence = 0.1
    else:
        signals.append("undated_change")

    if change.changed_files:
        signals.append("changed_files_available")
        confidence = min(0.95, confidence + 0.05)

    if symbols:
        af, fs = _file_overlap_signals(change, symbols)
        affected_files = af
        signals.extend(fs)
        if affected_files:
            confidence = min(0.95, confidence + 0.1 * min(len(affected_files), 3))

    rationale_parts = [
        f"{change.change_type} {change.external_id} "
        + (
            "landed shortly before the incident window"
            if "preceded_incident" in signals
            else "is a recent change in the mapped repository"
        ),
    ]
    if affected_files:
        rationale_parts.append(
            f"Changed file(s) overlapping with incident symbols: "
            f"{', '.join(affected_files[:5])}"
        )
    rationale_parts.append(_LIMITATION)
    rationale = ". ".join(rationale_parts)

    return round(confidence, 2), signals, rationale, affected_files


class RepositoryIntelligenceAgent:
    """Change-impact correlation over retrieved repo changes, enriched by LLM."""

    agent_type = AGENT_REPOSITORY
    schema_version = SCHEMA_VERSION
    output_model = RepositoryOutput

    def run(self, context: InvestigationContext) -> AgentRunResult:
        mode = context.repo_retrieval_mode or "none"
        changes = context.repo_changes

        incident_start = min(
            (_as_utc(e.occurred_at) for e in context.events if e.occurred_at),
            default=None,
            key=lambda d: d or datetime.max.replace(tzinfo=timezone.utc),
        )

        symbols = _extract_symbols(context)

        # Build LLM relevance lookup from the analysis when available.
        llm = context.llm_analysis
        used_llm = False
        llm_relevance: dict[str, dict] = {}
        if llm:
            used_llm = True
            for rc in (llm.get("relevant_changes") or []):
                if isinstance(rc, dict) and rc.get("external_id"):
                    llm_relevance[str(rc["external_id"])] = rc

        change_refs: list[ChangeRefDraft] = []
        evidence: list[EvidenceDraft] = []
        relevant_ids: list[str] = []
        top_conf = 0.0

        for change in changes:
            confidence, signals, rationale, affected = _score_change(
                change, incident_start, symbols,
            )
            if "after_incident" in signals and confidence <= 0.1:
                continue

            # Enrich from LLM analysis
            llm_match = llm_relevance.get(change.external_id)
            if llm_match:
                llm_conf = llm_match.get("confidence")
                if isinstance(llm_conf, (int, float)) and 0.0 <= llm_conf <= 1.0:
                    confidence = max(confidence, llm_conf)
                llm_rat = llm_match.get("relevance", "")
                if llm_rat:
                    rationale = f"{llm_rat} {_LIMITATION}"
                llm_sigs = llm_match.get("signals", [])
                if isinstance(llm_sigs, list):
                    for s in llm_sigs:
                        if isinstance(s, str) and s not in signals:
                            signals.append(s)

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
            affected_note = (
                f" (affected: {', '.join(affected[:3])})" if affected else ""
            )
            evidence.append(
                EvidenceDraft(
                    source_type="github",
                    source_reference=f"{change.repo_full_name}#{change.external_id}",
                    content_summary=(
                        f"{label} {change.external_id}: {change.title or ''}{affected_note}"
                    ).strip(),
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

        if llm and isinstance(llm.get("limitations"), str) and llm["limitations"]:
            limitations = llm["limitations"] + " " + _LIMITATION

        output = RepositoryOutput(
            repo_full_name=context.repo_full_name,
            retrieval_mode=mode,
            changes_examined=len(changes),
            relevant_change_count=len(change_refs),
            relevant_external_ids=relevant_ids,
            limitations=limitations,
            confidence_indicative=round(top_conf, 2),
            evidence_refs=[],
        )

        return AgentRunResult(
            output=output.model_dump(),
            evidence=tuple(evidence),
            change_refs=tuple(change_refs),
            model_calls=0,
            summary=(
                f"Examined {len(changes)} change(s) from {context.repo_full_name or 'no repo'} "
                f"({mode}); {len(change_refs)} potentially relevant"
                + (" (LLM-enriched)" if used_llm else "")
                + ". Not proof of cause."
            ),
        )
