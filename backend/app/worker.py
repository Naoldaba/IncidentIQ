"""Background worker process — independently startable (SRS §7.3, §7.4).

Start with:   python -m app.worker        (run from ./backend)

Processing model (SRS §7.3): the API durably persists accepted events and then
enqueues async work; workers consume a DB-backed task queue and execute
orchestration/agent tasks. This Phase 0 version is a heartbeat loop that only
proves the worker starts on its own and can reach the database — the task table,
queue semantics, orchestrator, and agents are built in Phase 3.

The loop is intentionally resilient: a transient database outage is logged and
retried rather than crashing the process (§7.4), and SIGINT/SIGTERM trigger a
clean shutdown.
"""

from __future__ import annotations

import signal
import threading

from app.config import get_settings
from app.db import check_database
from app.logging_config import configure_logging, get_logger

configure_logging()
logger = get_logger("incidentiq.worker")

_shutdown = threading.Event()


def _handle_signal(signum, _frame) -> None:
    logger.info("Received signal %s — shutting down worker.", signum)
    _shutdown.set()


def run() -> None:
    settings = get_settings()
    problems = settings.validate_required()
    if problems:
        for p in problems:
            logger.error("Configuration error: %s", p)
        raise RuntimeError("Invalid configuration: " + "; ".join(problems))

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, _handle_signal)
        except (ValueError, OSError):
            # Signal handlers can only be set in the main thread on some OSes.
            pass

    interval = settings.worker_poll_interval_seconds
    logger.info(
        "IncidentIQ worker started (env=%s). Polling every %.1fs.",
        settings.app_env,
        interval,
    )

    while not _shutdown.is_set():
        if check_database():
            # Phase 3 replaces this with: claim next queued AgentTask, run it,
            # persist status/retries, honor execution budgets (FR-13).
            logger.debug("Worker heartbeat: database reachable, no tasks yet.")
        else:
            logger.warning("Worker heartbeat: database unreachable, will retry.")
        _shutdown.wait(interval)

    logger.info("IncidentIQ worker stopped.")


if __name__ == "__main__":
    run()
