"""Slack integration adapter (FR-42, §8.2, §12).

Outbound: post incident, status, and approval notifications to a configured
Slack channel. Inbound: validate Slack request signatures so incoming events
are authenticated (§8.2). Credentials are always server-side (§12).
"""

from __future__ import annotations

import hashlib
import hmac
import time

import httpx

from app.config import get_settings
from app.logging_config import get_logger

logger = get_logger("incidentiq.notifications.slack")

SLACK_POST_URL = "https://slack.com/api/chat.postMessage"
SLACK_SIGNATURE_VERSION = "v0"
SLACK_TIMESTAMP_TOLERANCE = 300  # 5 minutes


def verify_slack_signature(
    *,
    signing_secret: str,
    timestamp: str,
    body: bytes,
    signature: str,
) -> bool:
    """Validate a Slack request signature (§8.2).

    Returns False for missing/stale timestamps or mismatched HMACs.
    """
    if not timestamp or not signature:
        return False
    try:
        ts = int(timestamp)
    except ValueError:
        return False
    if abs(time.time() - ts) > SLACK_TIMESTAMP_TOLERANCE:
        return False
    sig_basestring = f"{SLACK_SIGNATURE_VERSION}:{timestamp}:{body.decode('utf-8')}"
    expected = (
        f"{SLACK_SIGNATURE_VERSION}="
        + hmac.new(
            signing_secret.encode("utf-8"),
            sig_basestring.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
    )
    return hmac.compare_digest(expected, signature)


def send_slack_message(
    *,
    channel: str,
    text: str,
    blocks: list[dict] | None = None,
) -> dict:
    """Post a message to Slack (FR-42). Returns the Slack API response.

    Raises ``SlackDeliveryError`` on HTTP or API failures so the caller can
    record the error and retry.
    """
    settings = get_settings()
    if not settings.slack_configured:
        raise SlackDeliveryError("Slack is not configured.")

    headers = {
        "Authorization": f"Bearer {settings.slack_bot_token}",
        "Content-Type": "application/json",
    }
    payload: dict = {"channel": channel, "text": text}
    if blocks:
        payload["blocks"] = blocks

    try:
        with httpx.Client(timeout=10.0) as client:
            resp = client.post(SLACK_POST_URL, json=payload, headers=headers)
            resp.raise_for_status()
            data = resp.json()
    except httpx.HTTPError as exc:
        raise SlackDeliveryError(f"Slack HTTP error: {exc}") from exc

    if not data.get("ok"):
        raise SlackDeliveryError(f"Slack API error: {data.get('error', 'unknown')}")

    return data


def format_incident_notification(
    *,
    title: str,
    severity: str,
    status: str,
    service: str,
    incident_id: str,
    detail: str | None = None,
) -> tuple[str, list[dict]]:
    """Build Slack blocks for an incident notification."""
    sev_emoji = {
        "critical": ":red_circle:",
        "high": ":large_orange_circle:",
        "medium": ":large_yellow_circle:",
        "low": ":large_blue_circle:",
    }.get(severity.lower(), ":white_circle:")

    text = f"{sev_emoji} *{title}*\nService: {service} | Severity: {severity} | Status: {status}"
    blocks: list[dict] = [
        {
            "type": "section",
            "text": {"type": "mrkdwn", "text": text},
        },
    ]
    if detail:
        blocks.append({
            "type": "section",
            "text": {"type": "mrkdwn", "text": detail},
        })
    return text, blocks


class SlackDeliveryError(Exception):
    """Raised when a Slack message cannot be delivered."""
