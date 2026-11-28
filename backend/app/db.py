"""Database engine and session management (SRS §7.1, §9).

PostgreSQL is authoritative for all domain and investigation state. This module
owns the SQLAlchemy engine, session factory, and a request-scoped session
dependency. ORM models live under ``app.models`` and share the declarative
``Base`` defined there; schema changes are applied via Alembic migrations.
"""

from __future__ import annotations

from collections.abc import Iterator

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings

_engine: Engine | None = None
_SessionLocal: sessionmaker[Session] | None = None


def get_engine() -> Engine:
    """Lazily create a shared SQLAlchemy engine.

    `pool_pre_ping` recycles dead connections so transient DB restarts do not
    poison the pool (aligns with the resilience expectations of §7.4).
    """
    global _engine, _SessionLocal
    if _engine is None:
        settings = get_settings()
        _engine = create_engine(
            settings.effective_database_url,
            pool_pre_ping=True,
            future=True,
        )
        _SessionLocal = sessionmaker(bind=_engine, autoflush=False, expire_on_commit=False)
    return _engine


def get_session() -> Session:
    """Return a new ORM session (caller is responsible for closing it)."""
    if _SessionLocal is None:
        get_engine()
    assert _SessionLocal is not None
    return _SessionLocal()


def get_db() -> Iterator[Session]:
    """FastAPI dependency yielding a request-scoped session.

    Commits are explicit in the route handlers; this dependency guarantees the
    session is always closed and rolls back if an unhandled exception escapes.
    """
    session = get_session()
    try:
        yield session
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def check_database() -> bool:
    """Return True if a trivial query succeeds against the configured database."""
    try:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception:
        return False
