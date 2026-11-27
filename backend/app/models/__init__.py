"""SQLAlchemy ORM models (SRS §9.1).

PostgreSQL is authoritative for all domain and investigation state. Models are
kept dialect-portable (``sa.Uuid``, ``sa.JSON``) so the same definitions back the
Postgres deployment and the in-memory SQLite used by the unit tests.

Phase 1 introduces the foundation entities: ``Workspace``, ``User``, ``Service``,
``ServiceDependency``, and ``Integration``. Phase 2 adds the event/incident core:
``RawPayload``, ``Event``, and ``Incident``. Later phases add investigations,
evidence, risk assessments, and audit records.

Importing this package registers every model on ``Base.metadata`` so Alembic and
``create_all`` see the full schema.
"""

from __future__ import annotations

from app.models.base import Base
from app.models.event import Event, RawPayload
from app.models.incident import Incident
from app.models.integration import Integration
from app.models.service import Service, ServiceDependency
from app.models.workspace import User, Workspace

__all__ = [
    "Base",
    "Workspace",
    "User",
    "Service",
    "ServiceDependency",
    "Integration",
    "RawPayload",
    "Event",
    "Incident",
]
