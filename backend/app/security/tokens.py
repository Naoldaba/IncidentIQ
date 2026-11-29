"""Stateless session tokens (JWT, HS256) for dashboard auth (FR-01).

Tokens are signed with a key derived from ``APP_SECRET`` and carry the user id,
workspace id, and an expiry. They contain no secrets and no PII beyond the ids
needed to authorize requests. Verification failures (bad signature, expiry,
malformed) all surface as ``InvalidToken`` so callers return 401 uniformly.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import jwt

from app.config import get_settings

_ALGORITHM = "HS256"


class InvalidToken(Exception):
    """Raised when a token is missing, expired, tampered with, or malformed."""


@dataclass(frozen=True)
class TokenClaims:
    user_id: uuid.UUID
    workspace_id: uuid.UUID


def _signing_key() -> str:
    return get_settings().effective_secret


def create_access_token(user_id: uuid.UUID, workspace_id: uuid.UUID) -> str:
    settings = get_settings()
    now = datetime.now(tz=timezone.utc)
    expire = now + timedelta(minutes=settings.access_token_expire_minutes)
    payload = {
        "sub": str(user_id),
        "ws": str(workspace_id),
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
    }
    return jwt.encode(payload, _signing_key(), algorithm=_ALGORITHM)


def decode_access_token(token: str) -> TokenClaims:
    try:
        payload = jwt.decode(token, _signing_key(), algorithms=[_ALGORITHM])
        return TokenClaims(
            user_id=uuid.UUID(payload["sub"]),
            workspace_id=uuid.UUID(payload["ws"]),
        )
    except (jwt.PyJWTError, KeyError, ValueError) as exc:
        raise InvalidToken(str(exc)) from exc


PURPOSE_PASSWORD_RESET = "password_reset"
PURPOSE_EMAIL_VERIFY = "email_verify"


def create_purpose_token(user_id: uuid.UUID, purpose: str, expire_minutes: int) -> str:
    now = datetime.now(tz=timezone.utc)
    expire = now + timedelta(minutes=expire_minutes)
    payload = {
        "sub": str(user_id),
        "purpose": purpose,
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
    }
    return jwt.encode(payload, _signing_key(), algorithm=_ALGORITHM)


def decode_purpose_token(token: str, expected_purpose: str) -> uuid.UUID:
    try:
        payload = jwt.decode(token, _signing_key(), algorithms=[_ALGORITHM])
        if payload.get("purpose") != expected_purpose:
            raise InvalidToken("Token purpose mismatch.")
        return uuid.UUID(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError) as exc:
        raise InvalidToken(str(exc)) from exc
