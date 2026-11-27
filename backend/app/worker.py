"""Background worker process — independently startable (SRS §7.3, §7.4).

Start with:   python -m app.worker        (run from ./backend)

Processing model (SRS §7.3): the API durably persists accepted events and then
enqueues async work; this worker consumes the DB-backed task queue (§4.6) and
drives orchestration — planning queued investigations and running agent tasks —
through ``app.orchestration.engine``. Investigation state lives in PostgreSQL, so
the worker is stateless and horizontally scalable (§7.4); the atomic claim in the
queue prevents two workers running the same task twice (NFR-14).

The loop is intentionally resilient: a transient database outage is logged and
retried rather than crashing the process (§7.4), and SIGINT/SIGTERM trigger a
clean shutdown. Each poll drains all currently available work, then sleeps.
"""

from __future__ import annotations

import os
import signal
import socket
import threading

from app.config import get_settings
from app.db import check_database, get_session
from app.logging_config import configure_logging, get_logger
from app.orchestration.engine import drain

configure_logging()
logger = get_logger("incidentiq.worker")

_shutdown = threading.Event()


def _handle_signal(signum, _frame) -> None:
    logger.info("Received signal %s — shutting down worker.", signum)
    _shutdown.set()


def _resolve_worker_id() -> str:
    """Stable per-process identity recorded on claimed tasks (FR-34, NFR-14)."""
    settings = get_settings()
    if settings.worker_id:
        return settings.worker_id
    return f"{socket.gethostname()}:{os.getpid()}"


def _poll_once(worker_id: str) -> None:
    """One poll cycle: drain available work if the database is reachable."""
    if not check_database():
        logger.warning("Worker heartbeat: database unreachable, will retry.")
        return
    session = get_session()
    try:
        processed = drain(session, worker_id)
        if processed:
            logger.info("Worker processed %s orchestration unit(s).", processed)
        else:
            logger.debug("Worker heartbeat: database reachable, no work queued.")
    finally:
        session.close()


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

    worker_id = _resolve_worker_id()
    interval = settings.worker_poll_interval_seconds
    logger.info(
        "IncidentIQ worker started (env=%s, id=%s). Polling every %.1fs.",
        settings.app_env,
        worker_id,
        interval,
    )

    while not _shutdown.is_set():
        try:
            _poll_once(worker_id)
        except Exception:  # noqa: BLE001 — a bad cycle must not kill the worker
            logger.exception("Worker poll cycle failed; will retry.")
        _shutdown.wait(interval)

    logger.info("IncidentIQ worker stopped.")


if __name__ == "__main__":
    run()
