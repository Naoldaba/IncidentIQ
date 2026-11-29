"""Payload normalization (FR-04, FR-05, §4.1, §4.3).

Turns the two accepted inputs — a Sentry webhook payload and a manual submission
— into one ``NormalizedEvent`` shape so the rest of the pipeline (persistence,
grouping) is source-agnostic. Validation failures (missing required fields,
unsupported event types, oversized payloads) raise ``PayloadValidationError`` and
surface to the client as a useful 4xx (AC-3).

Secret-looking values in free-text fields are redacted here (§9.2) before they
reach storage; the untouched payload is retained separately as the raw reference.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone

from app.intake.redaction import redact
from app.models.event import (
    EVENT_TYPE_ERROR,
    EVENT_TYPE_ISSUE_ALERT,
    EVENT_TYPE_MANUAL,
    SOURCE_MANUAL,
    SOURCE_SENTRY,
)
from app.models.incident import (
    SEVERITY_CRITICAL,
    SEVERITY_HIGH,
    SEVERITY_LOW,
    SEVERITY_MEDIUM,
)

# Reject absurdly large payloads before parsing/persisting (FR-04 "payload size").
MAX_PAYLOAD_BYTES = 512 * 1024  # 512 KiB

# Sentry event level -> our incident severity default. Triage (Phase 4, FR-14/15)
# refines this; users may override. Unknown levels default to medium.
_LEVEL_TO_SEVERITY = {
    "fatal": SEVERITY_CRITICAL,
    "critical": SEVERITY_CRITICAL,
    "error": SEVERITY_HIGH,
    "warning": SEVERITY_MEDIUM,
    "info": SEVERITY_LOW,
    "debug": SEVERITY_LOW,
}


class PayloadValidationError(ValueError):
    """Raised when an inbound payload is malformed or unsupported (FR-04, AC-3)."""


@dataclass(frozen=True)
class NormalizedEvent:
    """Source-agnostic, redacted representation of an accepted event (FR-05)."""

    source: str
    event_type: str
    dedup_key: str
    external_id: str | None
    title: str
    level: str | None
    culprit: str | None
    service_name: str
    environment: str | None
    release: str | None
    platform: str | None
    error_type: str | None
    error_message: str | None
    stack_trace: str | None
    fingerprint: str
    trace_id: str | None
    occurred_at: datetime
    severity: str


def severity_for_level(level: str | None) -> str:
    if not level:
        return SEVERITY_MEDIUM
    return _LEVEL_TO_SEVERITY.get(level.strip().lower(), SEVERITY_MEDIUM)


def _parse_timestamp(value) -> datetime:
    """Parse a Sentry/manual timestamp into a tz-aware UTC datetime.

    Accepts epoch seconds (int/float), ISO 8601 strings (with or without a
    trailing ``Z``), and falls back to *now* when absent or unparseable so a
    usable event is never dropped over a timestamp quirk.
    """
    if value is None or value == "":
        return datetime.now(tz=timezone.utc)
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(float(value), tz=timezone.utc)
    if isinstance(value, str):
        text = value.strip()
        try:
            # Support a trailing Z (UTC) which fromisoformat rejects < 3.11.
            dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            try:
                return datetime.fromtimestamp(float(text), tz=timezone.utc)
            except ValueError:
                return datetime.now(tz=timezone.utc)
    return datetime.now(tz=timezone.utc)


def _content_hash(obj) -> str:
    """Stable hash of a payload, used as a dedup key when no provider id exists."""
    encoded = json.dumps(obj, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _derive_fingerprint(
    explicit: str | None, *, error_type: str | None, culprit: str | None, title: str
) -> str:
    """Pick the most stable available grouping signal (FR-07)."""
    if explicit:
        return explicit
    for candidate in (culprit, error_type, title):
        if candidate and candidate.strip():
            return candidate.strip()
    return "unknown"


def _build_stack_trace(exception_value: dict) -> str | None:
    """Render a compact, newline-joined stack-trace summary from Sentry frames."""
    stacktrace = exception_value.get("stacktrace") or {}
    frames = stacktrace.get("frames") or []
    lines: list[str] = []
    for frame in frames:
        if not isinstance(frame, dict):
            continue
        filename = frame.get("filename") or frame.get("abs_path") or "?"
        function = frame.get("function") or "?"
        lineno = frame.get("lineno")
        suffix = f":{lineno}" if lineno is not None else ""
        lines.append(f"  at {function} ({filename}{suffix})")
    return "\n".join(lines) if lines else None


def normalize_sentry(payload: dict) -> NormalizedEvent:
    """Normalize a Sentry webhook payload (direct event or issue-alert wrapper)."""
    if not isinstance(payload, dict):
        raise PayloadValidationError("Webhook payload must be a JSON object.")

    # Sentry webhooks come in several shapes:
    #   - Issue-alert: data.event holds the error event
    #   - Issue webhook: data.issue holds issue metadata (no raw event)
    #   - Direct error: event fields at top level
    event_type = EVENT_TYPE_ERROR
    event = payload
    data = payload.get("data")
    if isinstance(data, dict):
        if isinstance(data.get("event"), dict):
            event = data["event"]
            event_type = EVENT_TYPE_ISSUE_ALERT
        elif isinstance(data.get("issue"), dict):
            event = data["issue"]
            event_type = EVENT_TYPE_ISSUE_ALERT

    ev_project = event.get("project")
    # Sentry sends project as a string slug, integer ID, or dict — prefer the
    # human-readable slug over a numeric ID so incidents group by name.
    if isinstance(ev_project, dict):
        raw_project = ev_project.get("slug") or ev_project.get("name") or ""
    elif isinstance(ev_project, str):
        raw_project = ev_project
    else:
        raw_project = ""

    if not raw_project:
        raw_project = (
            event.get("project_slug")
            or event.get("project_name")
            or payload.get("project_name")
            or payload.get("project_slug")
            or (str(ev_project) if ev_project is not None else "")
        )
    service_name = str(raw_project).strip()
    if not service_name:
        raise PayloadValidationError(
            "Webhook payload is missing a project/service identifier."
        )

    external_id = event.get("event_id") or event.get("id")
    # Idempotency key (FR-06): prefer the provider event id; otherwise a stable
    # hash of the event content so retries still collapse.
    # For issue webhooks (data.issue), the "id" field is the stable issue ID —
    # the same for every occurrence — so using it as dedup_key would silently
    # drop repeat events. Detect this by checking whether we unwrapped from
    # data.issue (event_type is issue_alert and event came from data.issue) and
    # the id looks stable (no event_id field). In that case, include the
    # action + timestamp to allow each webhook delivery through while still
    # collapsing exact retries of the same delivery.
    if external_id and event.get("event_id"):
        dedup_key = f"sentry:{external_id}"
    elif external_id:
        # Issue-level id — combine with action + timestamp for uniqueness.
        action = payload.get("action", "")
        ts = event.get("lastSeen") or event.get("dateCreated") or ""
        dedup_key = f"sentry:{external_id}:{action}:{ts}" if (action or ts) else f"sentry:{_content_hash(event)}"
    else:
        dedup_key = f"sentry:{_content_hash(event)}"

    # First exception value carries type / message / stack trace.
    error_type = None
    error_message = None
    stack_trace = None
    exception = event.get("exception") or {}
    values = exception.get("values") if isinstance(exception, dict) else None
    if isinstance(values, list) and values and isinstance(values[0], dict):
        first = values[0]
        error_type = first.get("type")
        error_message = first.get("value")
        stack_trace = _build_stack_trace(first)

    trace_id = None
    contexts = event.get("contexts")
    if isinstance(contexts, dict):
        trace = contexts.get("trace")
        if isinstance(trace, dict):
            trace_id = trace.get("trace_id")

    # Sentry fingerprint is a list; join into one stable string.
    raw_fp = event.get("fingerprint")
    explicit_fp = "|".join(str(x) for x in raw_fp) if isinstance(raw_fp, list) and raw_fp else None

    raw_title = event.get("title") or event.get("metadata", {}).get("value") or error_type or "Sentry event"
    title = str(raw_title).strip()
    culprit = event.get("culprit")
    level = event.get("level") or event.get("metadata", {}).get("level")

    return NormalizedEvent(
        source=SOURCE_SENTRY,
        event_type=event_type,
        dedup_key=dedup_key,
        external_id=external_id,
        title=redact(title) or title,
        level=level,
        culprit=redact(culprit),
        service_name=service_name,
        environment=(event.get("environment") or None),
        release=event.get("release"),
        platform=event.get("platform"),
        error_type=error_type,
        error_message=redact(error_message),
        stack_trace=redact(stack_trace),
        fingerprint=_derive_fingerprint(
            explicit_fp, error_type=error_type, culprit=culprit, title=title
        ),
        trace_id=trace_id,
        occurred_at=_parse_timestamp(event.get("timestamp")),
        severity=severity_for_level(level),
    )


def normalize_manual(
    *,
    title: str,
    service: str,
    environment: str | None,
    level: str | None,
    description: str | None,
    error_type: str | None,
    error_message: str | None,
    fingerprint: str | None,
    trace_id: str | None,
    occurred_at: datetime | None,
    dedup_key: str | None,
) -> NormalizedEvent:
    """Normalize a manual submission through the same pipeline as webhooks (§4.3).

    Manual events are distinct by default (each submission is its own event); an
    optional ``dedup_key`` lets a client make a submission idempotent.
    """
    service_name = service.strip()
    clean_title = title.strip()
    if not service_name or not clean_title:
        raise PayloadValidationError("Manual events require a title and a service.")

    key = dedup_key.strip() if dedup_key else _content_hash(
        {
            "t": clean_title,
            "s": service_name,
            "e": environment,
            "m": error_message,
            "f": fingerprint,
            "o": occurred_at.isoformat() if occurred_at else None,
        }
    )

    return NormalizedEvent(
        source=SOURCE_MANUAL,
        event_type=EVENT_TYPE_MANUAL,
        dedup_key=f"manual:{key}",
        external_id=None,
        title=redact(clean_title) or clean_title,
        level=level,
        culprit=None,
        service_name=service_name,
        environment=(environment.strip() if environment else None),
        release=None,
        platform=None,
        error_type=error_type,
        error_message=redact(error_message),
        # A manual description is captured as the stack-trace/context reference.
        stack_trace=redact(description),
        fingerprint=_derive_fingerprint(
            fingerprint, error_type=error_type, culprit=None, title=clean_title
        ),
        trace_id=trace_id,
        occurred_at=occurred_at or datetime.now(tz=timezone.utc),
        severity=severity_for_level(level),
    )
