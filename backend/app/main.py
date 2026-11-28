"""FastAPI application entrypoint — the API process (SRS §7.2, §7.3).

Start with:   uvicorn app.main:app --reload --port 8000   (run from ./backend)

Phase 1 scope: health/status endpoints plus authentication, service catalog CRUD,
and service-dependency CRUD. Phase 2 adds event intake (Sentry webhook + manual
submission), incident grouping, and the incident lifecycle. Phase 3 adds the
read-only investigation trace + audit endpoints; investigations are created by
intake and advanced asynchronously by the worker. The API and worker are
independently startable (SRS §7.4) — this module does not import or start the worker.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app import __version__
from app.api import actions as actions_router
from app.api import alerts as alerts_router
from app.api import analytics as analytics_router
from app.api import anomaly as anomaly_router
from app.api import auth as auth_router
from app.api import dependencies as dependencies_router
from app.api import events as events_router
from app.api import feedback as feedback_router
from app.api import incidents as incidents_router
from app.api import integrations as integrations_router
from app.api import investigations as investigations_router
from app.api import knowledge as knowledge_router
from app.api import notes as notes_router
from app.api import notifications as notifications_router
from app.api import reports as reports_router
from app.api import risk as risk_router
from app.api import services as services_router
from app.api import webhooks as webhooks_router
from app.config import get_settings
from app.db import check_database
from app.logging_config import configure_logging, get_logger

configure_logging()
logger = get_logger("incidentiq.api")


@asynccontextmanager
async def lifespan(_: FastAPI):
    settings = get_settings()
    problems = settings.validate_required()
    if problems:
        # Fail loudly but do not print secret values (NFR-01).
        for p in problems:
            logger.error("Configuration error: %s", p)
        raise RuntimeError("Invalid configuration: " + "; ".join(problems))

    configured = [name for name, ok in settings.provider_status().items() if ok]
    logger.info(
        "IncidentIQ API starting (env=%s). Providers configured: %s",
        settings.app_env,
        ", ".join(configured) if configured else "none (mock/manual mode)",
    )

    import os
    import threading
    from app.worker import _poll_once, _resolve_worker_id

    _worker_stop = threading.Event()

    def _worker_loop():
        worker_id = _resolve_worker_id()
        interval = settings.worker_poll_interval_seconds
        logger.info("Embedded worker started (id=%s).", worker_id)
        while not _worker_stop.is_set():
            try:
                _poll_once(worker_id)
            except Exception:
                logger.exception("Worker poll cycle failed; will retry.")
            _worker_stop.wait(interval)
        logger.info("Embedded worker stopped.")

    if os.environ.get("DISABLE_EMBEDDED_WORKER") != "1":
        t = threading.Thread(target=_worker_loop, daemon=True)
        t.start()

    yield

    _worker_stop.set()
    logger.info("IncidentIQ API shutting down.")


app = FastAPI(
    title="IncidentIQ API",
    version=__version__,
    summary="Autonomous incident intelligence platform (SRS v2.0)",
    lifespan=lifespan,
)

_settings = get_settings()
app.add_middleware(
    CORSMiddleware,
    allow_origins=_settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


app.include_router(auth_router.router)
app.include_router(services_router.router)
app.include_router(dependencies_router.router)
app.include_router(webhooks_router.router)
app.include_router(events_router.router)
app.include_router(incidents_router.router)
app.include_router(integrations_router.router)
app.include_router(investigations_router.router)
app.include_router(risk_router.router)
app.include_router(knowledge_router.router)
app.include_router(actions_router.router)
app.include_router(notes_router.router)
app.include_router(reports_router.router)
app.include_router(notifications_router.router)
app.include_router(notifications_router.slack_router)
app.include_router(alerts_router.router)
app.include_router(feedback_router.router)
app.include_router(anomaly_router.router)
app.include_router(analytics_router.router)

_uploads_dir = Path(__file__).resolve().parents[1] / "uploads"
_uploads_dir.mkdir(exist_ok=True)
app.mount("/uploads", StaticFiles(directory=str(_uploads_dir)), name="uploads")


@app.get("/", tags=["meta"])
def root() -> dict:
    return {
        "name": "IncidentIQ API",
        "version": __version__,
        "status": "ok",
        "docs": "/docs",
    }


@app.get("/health", tags=["meta"])
def health() -> dict:
    """Liveness probe — does not touch the database."""
    return {"status": "ok"}


@app.get("/health/db", tags=["meta"])
def health_db() -> dict:
    """Readiness probe — verifies database connectivity."""
    ok = check_database()
    return {"database": "ok" if ok else "unavailable"}


@app.get("/api/status", tags=["meta"])
def api_status() -> dict:
    """Aggregate status for the dashboard shell.

    Returns provider *configuration booleans only* — never secret values
    (NFR-01). The frontend uses this to show which integrations are live.
    """
    settings = get_settings()
    return {
        "api": "ok",
        "env": settings.app_env,
        "database": "ok" if check_database() else "unavailable",
        "providers": settings.provider_status(),
        "version": __version__,
    }
