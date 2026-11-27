"""Declarative base and shared column mixins.

Design choices:
  - **UUID primary keys** (``sa.Uuid``) — stable, non-enumerable identifiers that
    are safe to expose in URLs and references across services.
  - **Dialect-portable types only** — ``sa.Uuid`` and ``sa.JSON`` render natively
    on PostgreSQL and degrade cleanly on SQLite, so the unit tests run without a
    database server while production uses Postgres (SRS §7.1).
  - **UTC timestamps** with DB-side defaults for ``created_at`` and an
    application-maintained ``updated_at``.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, Uuid, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Shared declarative base for all ORM models."""


class UUIDPrimaryKeyMixin:
    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(),
        primary_key=True,
        default=uuid.uuid4,
    )


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
