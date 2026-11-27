"""Worker-facing orchestration driver (SRS §7.3, §4.6).

Workers execute orchestration and agent tasks asynchronously (§7.3). This module
is the single step/drain entry point the worker loop calls: it claims the next
unit of available work — an investigation to plan, or a runnable agent task — and
processes exactly one, returning whether it did anything. ``drain`` repeats until
the queue is empty or a step bound is hit, so one poll cycle makes as much progress
as is available without starving the loop.

Keeping this thin and synchronous also lets the tests drive a whole
event→investigation→triage→finalize cycle deterministically in-process.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.orchestration.orchestrator import plan_investigation
from app.orchestration.queue import (
    claim_next_investigation_for_planning,
    claim_next_task,
)
from app.orchestration.runner import run_task
from app.logging_config import get_logger

logger = get_logger("incidentiq.engine")

# Upper bound on units processed in one drain so a pathological backlog (or a bug)
# can never spin forever inside a single poll cycle.
DEFAULT_MAX_STEPS = 100


def tick(db: Session, worker_id: str) -> bool:
    """Process at most one unit of work. Returns True if work was done.

    Planning is drained before task execution so a freshly queued investigation
    gets its first task created promptly.
    """
    investigation = claim_next_investigation_for_planning(db)
    if investigation is not None:
        plan_investigation(db, investigation)
        return True

    task = claim_next_task(db, worker_id)
    if task is not None:
        run_task(db, task, worker_id)
        return True

    return False


def drain(db: Session, worker_id: str, *, max_steps: int = DEFAULT_MAX_STEPS) -> int:
    """Process available work until the queue is empty or ``max_steps`` is reached.

    Returns the number of units processed. A transient failure inside a single unit
    is contained by the runner (bounded retry / audit); it does not abort the drain.
    """
    steps = 0
    while steps < max_steps:
        try:
            did_work = tick(db, worker_id)
        except Exception:  # noqa: BLE001 — never let one unit kill the worker loop
            logger.exception("Unexpected error while processing a work unit.")
            db.rollback()
            break
        if not did_work:
            break
        steps += 1
    if steps >= max_steps:
        logger.warning("drain hit max_steps=%s; more work may remain queued.", max_steps)
    return steps
