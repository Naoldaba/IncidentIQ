"""Notification routing service (FR-33, FR-42, FR-43, NFR-16).

Routes notifications to Slack and/or email per workspace preferences, records
delivery attempts and outcomes, and applies bounded retries that **never block**
event intake or investigation processing.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.logging_config import get_logger
from app.models.notification import (
    CHANNEL_EMAIL,
    CHANNEL_IN_APP,
    CHANNEL_SLACK,
    DELIVERY_DELIVERED,
    DELIVERY_FAILED,
    DELIVERY_PENDING,
    DELIVERY_SENT,
    Notification,
)
from app.notifications.email import EmailDeliveryError, send_email
from app.notifications.slack import SlackDeliveryError, send_slack_message

logger = get_logger("incidentiq.notifications.service")

MAX_RETRIES = 3


def create_notification(
    db: Session,
    *,
    workspace_id: uuid.UUID,
    channel: str,
    kind: str,
    recipient: str,
    body: str,
    subject: str | None = None,
    incident_id: uuid.UUID | None = None,
    investigation_id: uuid.UUID | None = None,
    action_id: uuid.UUID | None = None,
    max_retries: int = MAX_RETRIES,
    commit: bool = True,
) -> Notification:
    """Create a notification record and attempt first delivery."""
    notif = Notification(
        workspace_id=workspace_id,
        incident_id=incident_id,
        investigation_id=investigation_id,
        action_id=action_id,
        channel=channel,
        kind=kind,
        recipient=recipient,
        subject=subject,
        body=body,
        delivery_status=DELIVERY_PENDING,
        max_retries=max_retries,
    )
    db.add(notif)
    if commit:
        db.commit()
        db.refresh(notif)
    return notif


def deliver_notification(db: Session, notif: Notification, *, commit: bool = True) -> Notification:
    """Attempt to deliver a notification via its channel.

    On success: marks delivered and records provider message ID.
    On failure: increments retry count, records error, marks failed after
    max retries (NFR-16).
    """
    try:
        if notif.channel == CHANNEL_SLACK:
            data = send_slack_message(channel=notif.recipient, text=notif.body)
            notif.provider_message_id = data.get("ts")
            notif.delivery_status = DELIVERY_DELIVERED
            notif.sent_at = datetime.now(timezone.utc)

        elif notif.channel == CHANNEL_EMAIL:
            msg_id = send_email(
                to=notif.recipient,
                subject=notif.subject or "IncidentIQ Notification",
                body=notif.body,
            )
            notif.provider_message_id = msg_id
            notif.delivery_status = DELIVERY_DELIVERED
            notif.sent_at = datetime.now(timezone.utc)

        elif notif.channel == CHANNEL_IN_APP:
            notif.delivery_status = DELIVERY_DELIVERED
            notif.sent_at = datetime.now(timezone.utc)

        else:
            notif.delivery_status = DELIVERY_FAILED
            notif.delivery_error = f"Unsupported channel: {notif.channel}"

    except (SlackDeliveryError, EmailDeliveryError) as exc:
        notif.retry_count += 1
        notif.delivery_error = str(exc)
        if notif.retry_count >= notif.max_retries:
            notif.delivery_status = DELIVERY_FAILED
            logger.warning(
                "Notification %s failed after %d retries: %s",
                notif.id, notif.retry_count, exc,
            )
        else:
            notif.delivery_status = DELIVERY_PENDING
            logger.info(
                "Notification %s delivery attempt %d failed, will retry: %s",
                notif.id, notif.retry_count, exc,
            )

    if commit:
        db.commit()
        db.refresh(notif)
    return notif


def retry_pending_notifications(db: Session) -> list[Notification]:
    """Retry all pending notifications that haven't exhausted retries (NFR-16)."""
    stmt = select(Notification).where(
        Notification.delivery_status == DELIVERY_PENDING,
        Notification.retry_count < Notification.max_retries,
    )
    pending = list(db.scalars(stmt))
    results = []
    for notif in pending:
        results.append(deliver_notification(db, notif))
    return results


def list_notifications(
    db: Session,
    workspace_id: uuid.UUID,
    *,
    incident_id: uuid.UUID | None = None,
    channel: str | None = None,
    delivery_status: str | None = None,
    limit: int = 50,
) -> Sequence[Notification]:
    """List notifications for a workspace, most recent first."""
    stmt = select(Notification).where(
        Notification.workspace_id == workspace_id,
    )
    if incident_id:
        stmt = stmt.where(Notification.incident_id == incident_id)
    if channel:
        stmt = stmt.where(Notification.channel == channel)
    if delivery_status:
        stmt = stmt.where(Notification.delivery_status == delivery_status)
    stmt = stmt.order_by(Notification.created_at.desc()).limit(limit)
    return db.scalars(stmt).all()


def send_incident_notification(
    db: Session,
    *,
    workspace_id: uuid.UUID,
    incident_id: uuid.UUID,
    kind: str,
    title: str,
    severity: str,
    status: str,
    service: str,
    detail: str | None = None,
    slack_channel: str | None = None,
    email_recipients: list[str] | None = None,
) -> list[Notification]:
    """Convenience: send incident notifications to configured channels."""
    from app.notifications.slack import format_incident_notification

    body_text = f"[{severity.upper()}] {title}\nService: {service} | Status: {status}"
    if detail:
        body_text += f"\n{detail}"

    notifications: list[Notification] = []

    if slack_channel:
        text, blocks = format_incident_notification(
            title=title,
            severity=severity,
            status=status,
            service=service,
            incident_id=str(incident_id),
            detail=detail,
        )
        notif = create_notification(
            db,
            workspace_id=workspace_id,
            channel=CHANNEL_SLACK,
            kind=kind,
            recipient=slack_channel,
            body=text,
            incident_id=incident_id,
        )
        notif = deliver_notification(db, notif)
        notifications.append(notif)

    if email_recipients:
        for addr in email_recipients:
            notif = create_notification(
                db,
                workspace_id=workspace_id,
                channel=CHANNEL_EMAIL,
                kind=kind,
                recipient=addr,
                subject=f"[IncidentIQ] [{severity.upper()}] {title}",
                body=body_text,
                incident_id=incident_id,
            )
            notif = deliver_notification(db, notif)
            notifications.append(notif)

    in_app = create_notification(
        db,
        workspace_id=workspace_id,
        channel=CHANNEL_IN_APP,
        kind=kind,
        recipient="dashboard",
        body=body_text,
        incident_id=incident_id,
    )
    in_app = deliver_notification(db, in_app)
    notifications.append(in_app)

    return notifications
