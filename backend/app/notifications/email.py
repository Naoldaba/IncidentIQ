"""Email / SMTP notification adapter (FR-43, §8.2).

Configurable incident, approval, and completion notifications. Retains
provider message IDs and delivery status. Credentials are server-side only
(§8.2, NFR-01).
"""

from __future__ import annotations

import smtplib
from email.message import EmailMessage

from app.config import get_settings
from app.logging_config import get_logger

logger = get_logger("incidentiq.notifications.email")


class EmailDeliveryError(Exception):
    """Raised when an email cannot be delivered."""


def send_email(
    *,
    to: str,
    subject: str,
    body: str,
) -> str | None:
    """Send a plain-text email via SMTP (FR-43).

    Returns the provider message ID on success, or raises
    ``EmailDeliveryError`` on failure.
    """
    settings = get_settings()
    if not settings.smtp_configured:
        raise EmailDeliveryError("SMTP is not configured.")

    msg = EmailMessage()
    msg["From"] = settings.smtp_from_address or f"noreply@incidentiq.local"
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)

    try:
        port = int(settings.smtp_port) if settings.smtp_port else 587
        with smtplib.SMTP(settings.smtp_host, port, timeout=15) as server:
            server.ehlo()
            if port != 25:
                server.starttls()
                server.ehlo()
            if settings.smtp_username:
                server.login(settings.smtp_username, settings.smtp_password)
            result = server.send_message(msg)
            message_id = msg["Message-ID"]
            logger.info("Email sent to %s (Message-ID: %s)", to, message_id)
            return message_id
    except smtplib.SMTPException as exc:
        raise EmailDeliveryError(f"SMTP error: {exc}") from exc
    except OSError as exc:
        raise EmailDeliveryError(f"Connection error: {exc}") from exc
