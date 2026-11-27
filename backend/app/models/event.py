"""Event and raw-payload models (SRS §9.1, §9.2, FR-05).

An **Event** is a normalized monitoring signal — from a Sentry webhook or a
manual submission — persisted before any asynchronous processing (NFR-02). Its
fields follow §9.1: service, source, event type, timestamp, environment, error
details, stack-trace reference, fingerprint, trace/correlation id, and a raw
payload reference.

Data-handling rules (§9.2) shape the split between two tables:
  - **Event** holds the *normalized, redacted* fields safe to show in the UI and
    to reference from agent prompts. Secret-looking substrings are redacted
    before storage.
  - **RawPayload** holds the *unmodified* provider/manual payload, stored
    separately so access can be restricted and so agents reference it by id
    rather than receiving duplicated raw content.

Idempotency (FR-06, NFR-14): ``(workspace_id, dedup_key)`` is unique, so repeated
delivery of the same event — a Sentry retry, a double-posted manual event — never
creates a duplicate record or a duplicate downstream action.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    JSON,
    DateTime,
    ForeignKey,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

# Event sources (FR-03): authenticated Sentry webhooks and manual submissions.
SOURCE_SENTRY = "sentry"
SOURCE_MANUAL = "manual"
VALID_SOURCES = (SOURCE_SENTRY, SOURCE_MANUAL)

# Supported event types (FR-04). Kept deliberately small; unsupported types are
# rejected at intake so we never persist signals we cannot interpret.
EVENT_TYPE_ERROR = "error"
EVENT_TYPE_ISSUE_ALERT = "issue_alert"
EVENT_TYPE_MANUAL = "manual"
SUPPORTED_EVENT_TYPES = (EVENT_TYPE_ERROR, EVENT_TYPE_ISSUE_ALERT, EVENT_TYPE_MANUAL)


class RawPayload(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Unmodified inbound payload, stored apart from normalized fields (§9.2).

    Access is restricted (never serialized to the browser by the Phase 2 API);
    agents reference evidence by id rather than receiving the raw content.
    """

    __tablename__ = "raw_payloads"

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    # The exact payload as received. On Postgres this is JSONB-portable JSON; on
    # the SQLite test database it degrades to a JSON-encoded text column.
    content: Mapped[dict] = mapped_column(JSON(), nullable=False)


class Event(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "events"
    __table_args__ = (
        # Idempotency key (FR-06): one logical event per workspace. A Sentry
        # retry or a re-posted manual event collapses onto the same row.
        UniqueConstraint("workspace_id", "dedup_key", name="uq_event_dedup"),
    )

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Assigned by grouping (FR-07). Nullable only transiently during intake.
    incident_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    # Matched registered service, when the event's service name is in the
    # catalog. Null for events about not-yet-registered services.
    service_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("services.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    source: Mapped[str] = mapped_column(String(32), nullable=False)
    event_type: Mapped[str] = mapped_column(String(32), nullable=False)

    # Stable idempotency key derived from the provider event id (Sentry) or a
    # content hash (manual). Unique per workspace (see __table_args__).
    dedup_key: Mapped[str] = mapped_column(String(255), nullable=False)
    # The provider's own event identifier, when present (non-unique on its own).
    external_id: Mapped[str | None] = mapped_column(String(255), nullable=True)

    title: Mapped[str] = mapped_column(String(500), nullable=False)
    # Sentry level (fatal/error/warning/info/debug) or manual level.
    level: Mapped[str | None] = mapped_column(String(32), nullable=True)
    culprit: Mapped[str | None] = mapped_column(String(500), nullable=True)

    # Denormalized service label from the payload (grouping works even when the
    # service is not registered).
    service_name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    environment: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    release: Mapped[str | None] = mapped_column(String(255), nullable=True)
    platform: Mapped[str | None] = mapped_column(String(64), nullable=True)

    error_type: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Redacted before storage (§9.2).
    error_message: Mapped[str | None] = mapped_column(Text(), nullable=True)
    # Redacted, normalized stack-trace summary — the §9.1 "stack trace reference".
    stack_trace: Mapped[str | None] = mapped_column(Text(), nullable=True)

    fingerprint: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    trace_id: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)

    # Reference to the separately stored raw payload (§9.2).
    raw_payload_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("raw_payloads.id", ondelete="SET NULL"),
        nullable=True,
    )

    # When the event actually occurred (from the payload), vs. created_at which
    # is when we received/persisted it.
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    incident: Mapped["Incident | None"] = relationship(  # noqa: F821
        back_populates="events",
    )
