"""Symmetric encryption for integration credential references (§8.2).

Integration credentials are persisted only as ciphertext (``Integration``
.encrypted_credential_reference). The Fernet key is derived deterministically
from ``APP_SECRET`` so the same server process can decrypt what it stored, while
the key never touches the database or the browser (NFR-01).

> Note: deriving the key from ``APP_SECRET`` means rotating the secret
> invalidates stored ciphertext. That trade-off is acceptable for the local
> prototype; a production deployment would use a dedicated, rotatable data key.
"""

from __future__ import annotations

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken as FernetInvalidToken

from app.config import get_settings


class DecryptionError(Exception):
    """Raised when a stored credential reference cannot be decrypted."""


def _fernet() -> Fernet:
    # Fernet requires a 32-byte urlsafe-base64 key. Derive it from the app secret
    # via SHA-256 so any-length secret yields a valid key.
    digest = hashlib.sha256(get_settings().effective_secret.encode("utf-8")).digest()
    key = base64.urlsafe_b64encode(digest)
    return Fernet(key)


def encrypt_secret(plaintext: str) -> str:
    """Encrypt a credential reference for storage. Returns urlsafe ciphertext."""
    return _fernet().encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt_secret(ciphertext: str) -> str:
    """Decrypt a stored credential reference. Raises DecryptionError on failure
    (e.g. after the signing secret was rotated)."""
    try:
        return _fernet().decrypt(ciphertext.encode("utf-8")).decode("utf-8")
    except FernetInvalidToken as exc:
        raise DecryptionError("Could not decrypt credential reference.") from exc
