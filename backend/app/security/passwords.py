"""Password hashing with bcrypt (FR-01, NFR-01).

Only bcrypt hashes are persisted; plaintext passwords are never stored, logged,
or returned to the browser. bcrypt applies a per-hash random salt automatically.
"""

from __future__ import annotations

import bcrypt

# bcrypt operates on at most 72 bytes of input and silently ignores the rest.
# We reject over-long inputs explicitly so two different long passwords can never
# collide on their truncated prefix.
_BCRYPT_MAX_BYTES = 72


def hash_password(password: str) -> str:
    if not password:
        raise ValueError("Password must not be empty.")
    pw_bytes = password.encode("utf-8")
    if len(pw_bytes) > _BCRYPT_MAX_BYTES:
        raise ValueError("Password must be at most 72 bytes.")
    return bcrypt.hashpw(pw_bytes, bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, hashed: str) -> bool:
    """Constant-time verification. Returns False on any malformed input rather
    than raising, so callers can treat it as a plain boolean check."""
    if not password or not hashed:
        return False
    try:
        pw_bytes = password.encode("utf-8")
        if len(pw_bytes) > _BCRYPT_MAX_BYTES:
            return False
        return bcrypt.checkpw(pw_bytes, hashed.encode("utf-8"))
    except (ValueError, TypeError):
        return False
