"""DB-backed task queue with atomic claim (SRS §4.6, §7.3, NFR-14).

The initial prototype uses a database-backed task queue rather than Redis/Celery
(§4.6). The claim is a **guarded conditional UPDATE**: a worker flips a row from a
waiting state to ``running`` only if it is still in that waiting state, and checks
the affected row count. This is dialect-portable (works on Postgres and the SQLite
test DB) and guarantees concurrent workers never run the same task or plan the
same investigation twice (NFR-14) — the loser of a race simply sees ``rowcount == 0``
and moves on. On Postgres this pairs naturally with row-level locking; the guard is
the correctness backstop either way.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models.investigation import (
    INV_PLANNING,
    INV_QUEUED,
    RUNNABLE_TASK_STATUSES,
    TASK_RUNNING,
    AgentTask,
    Investigation,
)


def claim_next_investigation_for_planning(db: Session) -> Investigation | None:
    """Atomically move the oldest ``Queued`` investigation to ``Planning``.

    Returns the claimed investigation, or ``None`` if there is nothing to plan or
    another worker won the race.
    """
    candidate = db.scalar(
        select(Investigation)
        .where(Investigation.status == INV_QUEUED)
        .order_by(Investigation.created_at)
        .limit(1)
    )
    if candidate is None:
        return None

    result = db.execute(
        update(Investigation)
        .where(
            Investigation.id == candidate.id,
            Investigation.status == INV_QUEUED,
        )
        .values(status=INV_PLANNING)
    )
    db.commit()
    if result.rowcount != 1:
        # Lost the race — another worker claimed it first (NFR-14).
        return None
    db.refresh(candidate)
    return candidate


def claim_next_task(db: Session, worker_id: str) -> AgentTask | None:
    """Atomically claim the oldest runnable (queued/retrying) task (NFR-14).

    Sets the task to ``running`` and stamps the owning worker + start time. Returns
    the claimed task, or ``None`` if the queue is empty or the race was lost.
    """
    candidate = db.scalar(
        select(AgentTask)
        .where(AgentTask.status.in_(RUNNABLE_TASK_STATUSES))
        .order_by(AgentTask.created_at)
        .limit(1)
    )
    if candidate is None:
        return None

    now = datetime.now(timezone.utc)
    result = db.execute(
        update(AgentTask)
        .where(
            AgentTask.id == candidate.id,
            AgentTask.status.in_(RUNNABLE_TASK_STATUSES),
        )
        .values(status=TASK_RUNNING, worker_id=worker_id, started_at=now)
    )
    db.commit()
    if result.rowcount != 1:
        return None
    db.refresh(candidate)
    return candidate
