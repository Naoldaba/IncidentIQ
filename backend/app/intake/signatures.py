"""Sentry webhook signature verification (FR-18, SRS §8.2).

Sentry signs each webhook with an HMAC-SHA256 of the **raw request body** keyed
by the integration's client secret, delivered in the ``Sentry-Hook-Signature``
header (newer integrations) or ``Sentry-Hook-Signature-v2``. We verify against
the configured ``SENTRY_WEBHOOK_SECRET`` using a constant-time comparison so a
tampered or forged payload is rejected (§8.2: "validate signatures and reject
invalid or replayed requests").

Replay of a *valid* event is handled separately by idempotency (FR-06): the event
dedup key collapses repeated deliveries onto one record and prevents duplicate
downstream actions.

Signature verification is only enforced when a secret is configured. With no
secret (the zero-config local/mock mode, SRS §8.1) the webhook endpoint still
works for demos via the manual path and fixtures; callers decide whether an
unsigned webhook is acceptable for the current environment.
"""

from __future__ import annotations

import hashlib
import hmac

# Header names Sentry uses for the webhook HMAC signature.
SIGNATURE_HEADERS = ("sentry-hook-signature", "sentry-hook-signature-v2")


def compute_signature(secret: str, body: bytes) -> str:
    """Return the hex HMAC-SHA256 of ``body`` under ``secret`` (test + verify helper)."""
    return hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


def verify_signature(secret: str, body: bytes, provided: str | None) -> bool:
    """True if ``provided`` matches the HMAC-SHA256 of ``body`` under ``secret``.

    Uses ``hmac.compare_digest`` for a constant-time comparison (avoids leaking
    the signature via timing). A missing/empty signature is always invalid.
    """
    if not provided:
        return False
    expected = compute_signature(secret, body)
    # Some senders prefix the scheme ("sha256="); accept either form.
    candidate = provided.split("=", 1)[1] if provided.startswith("sha256=") else provided
    return hmac.compare_digest(expected, candidate.strip())
