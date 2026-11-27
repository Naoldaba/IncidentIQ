"""Notification API endpoints (FR-33, FR-42, FR-43, §10, §12).

All endpoints are authenticated and workspace-scoped. Notifications are
displayed in-app (FR-33) and routed to Slack/email per workspace preferences.
Delivery retries never block event intake (NFR-16).
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, Query, Request, status

from app.api.deps import CurrentUser, DbSession
from app.config import get_settings
from app.models.notification import Notification
from app.notifications.service import (
    create_notification,
    deliver_notification,
    list_notifications,
    retry_pending_notifications,
)
from app.notifications.slack import verify_slack_signature
from app.schemas.notification import (
    NotificationResponse,
    NotificationSendRequest,
)

router = APIRouter(prefix="/api/notifications", tags=["notifications"])


@router.get("", response_model=list[NotificationResponse])
def list_all(
    current_user: CurrentUser,
    db: DbSession,
    incident_id: uuid.UUID | None = Query(default=None),
    channel: str | None = Query(default=None),
    delivery_status: str | None = Query(default=None),
    limit: int = Query(default=50, le=200),
) -> list[Notification]:
    """List notifications for the workspace (FR-33, §10)."""
    return list(
        list_notifications(
            db,
            current_user.workspace_id,
            incident_id=incident_id,
            channel=channel,
            delivery_status=delivery_status,
            limit=limit,
        )
    )


@router.post("", response_model=NotificationResponse, status_code=status.HTTP_201_CREATED)
def send_notification(
    payload: NotificationSendRequest,
    current_user: CurrentUser,
    db: DbSession,
) -> Notification:
    """Manually send a notification (FR-33)."""
    notif = create_notification(
        db,
        workspace_id=current_user.workspace_id,
        channel=payload.channel,
        kind=payload.kind,
        recipient=payload.recipient,
        body=payload.body,
        subject=payload.subject,
        incident_id=payload.incident_id,
        investigation_id=payload.investigation_id,
        action_id=payload.action_id,
    )
    notif = deliver_notification(db, notif)
    return notif


@router.get("/{notification_id}", response_model=NotificationResponse)
def get_notification(
    notification_id: uuid.UUID,
    current_user: CurrentUser,
    db: DbSession,
) -> Notification:
    notif = db.get(Notification, notification_id)
    if notif is None or notif.workspace_id != current_user.workspace_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Notification not found.",
        )
    return notif


@router.post("/{notification_id}/retry", response_model=NotificationResponse)
def retry_notification(
    notification_id: uuid.UUID,
    current_user: CurrentUser,
    db: DbSession,
) -> Notification:
    """Retry a failed notification delivery (NFR-16)."""
    notif = db.get(Notification, notification_id)
    if notif is None or notif.workspace_id != current_user.workspace_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Notification not found.",
        )
    notif.retry_count = max(0, notif.retry_count - 1)
    notif = deliver_notification(db, notif)
    return notif


@router.post("/retry-pending", response_model=list[NotificationResponse])
def retry_all_pending(
    current_user: CurrentUser,
    db: DbSession,
) -> list[Notification]:
    """Retry all pending notifications (NFR-16)."""
    return list(retry_pending_notifications(db))


# --- Slack inbound webhook (FR-42, §8.2) ------------------------------------

slack_router = APIRouter(prefix="/api/integrations/slack", tags=["slack"])


@slack_router.post("/events")
async def slack_events(request: Request, db: DbSession) -> dict:
    """Handle inbound Slack events (FR-42).

    Validates the request signature (§8.2) and handles URL verification
    challenges. Event processing is intentionally minimal in the prototype;
    expand with workspace mapping for production use.
    """
    settings = get_settings()
    if not settings.slack_configured:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Slack integration not configured.",
        )

    body = await request.body()
    timestamp = request.headers.get("X-Slack-Request-Timestamp", "")
    signature = request.headers.get("X-Slack-Signature", "")

    if not verify_slack_signature(
        signing_secret=settings.slack_signing_secret,
        timestamp=timestamp,
        body=body,
        signature=signature,
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid Slack signature.",
        )

    data = await request.json()

    # Slack URL verification challenge.
    if data.get("type") == "url_verification":
        return {"challenge": data.get("challenge")}

    # Log the event for now — workspace-mapped action dispatch is future work.
    return {"ok": True}
