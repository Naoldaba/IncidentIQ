"""Per-investigation execution budgets and enforcement (FR-13, §6.7/§6.8, NFR-13).

Every investigation is bounded in iterations, model calls, tool calls, and
wall-clock duration so a run can never loop or spend unboundedly (FR-13). The
limits are copied onto the ``Investigation`` row at creation and the live
counters on that row make enforcement *measurable* in the trace (AC-12).

This module is pure/deterministic: it reads the counters and limits and reports
what (if anything) is exhausted. The orchestrator checks the budget *before*
scheduling another iteration; the runner records consumption *after* a task runs.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from app.models.investigation import Investigation

class BudgetExceeded(RuntimeError):
    """Raised when running a task would exceed an investigation budget (FR-13)."""

    def __init__(self, dimension: str, message: str) -> None:
        self.dimension = dimension
        super().__init__(message)


# Budget dimensions (used as stable identifiers in audit metadata and the trace).
BUDGET_ITERATIONS = "iterations"
BUDGET_MODEL_CALLS = "model_calls"
BUDGET_TOOL_CALLS = "tool_calls"
BUDGET_DURATION = "duration_seconds"


@dataclass(frozen=True)
class BudgetStatus:
    """Snapshot of an investigation's budget consumption (explainability)."""

    exhausted: bool
    exceeded_dimensions: tuple[str, ...]
    usage: dict[str, dict[str, int]]

    @property
    def reason(self) -> str | None:
        if not self.exhausted:
            return None
        return "Execution budget exhausted: " + ", ".join(self.exceeded_dimensions)


def _elapsed_seconds(investigation: Investigation, *, now: datetime | None = None) -> int:
    if investigation.started_at is None:
        return 0
    now = now or datetime.now(timezone.utc)
    started = investigation.started_at
    # Guard against naive timestamps coming back from SQLite (no tz) so the
    # subtraction never raises; treat a naive value as UTC.
    if started.tzinfo is None:
        started = started.replace(tzinfo=timezone.utc)
    return max(0, int((now - started).total_seconds()))


def evaluate_budget(
    investigation: Investigation, *, now: datetime | None = None
) -> BudgetStatus:
    """Report which budget dimensions (if any) the investigation has reached.

    A dimension is *exhausted* when usage has reached or exceeded its limit. The
    duration dimension compares elapsed wall-clock against ``max_duration_seconds``.
    """
    elapsed = _elapsed_seconds(investigation, now=now)
    # Coalesce counters to 0: column defaults are applied by the DB at INSERT, so
    # a not-yet-persisted Investigation can carry ``None`` here.
    usage = {
        BUDGET_ITERATIONS: {
            "used": investigation.iterations_used or 0,
            "limit": investigation.max_iterations,
        },
        BUDGET_MODEL_CALLS: {
            "used": investigation.model_calls_used or 0,
            "limit": investigation.max_model_calls,
        },
        BUDGET_TOOL_CALLS: {
            "used": investigation.tool_calls_used or 0,
            "limit": investigation.max_tool_calls,
        },
        BUDGET_DURATION: {
            "used": elapsed,
            "limit": investigation.max_duration_seconds,
        },
    }
    exceeded = tuple(dim for dim, v in usage.items() if v["used"] >= v["limit"])
    return BudgetStatus(
        exhausted=bool(exceeded), exceeded_dimensions=exceeded, usage=usage
    )


def has_iteration_budget(
    investigation: Investigation, *, now: datetime | None = None
) -> bool:
    """True if another agent iteration may still be scheduled (FR-13).

    Checks every dimension except model/tool calls incremented *during* the next
    task — those are enforced inside the runner. Iterations and duration gate
    whether to start the next task at all.
    """
    status = evaluate_budget(investigation, now=now)
    blocking = {BUDGET_ITERATIONS, BUDGET_DURATION}
    return not (set(status.exceeded_dimensions) & blocking)
