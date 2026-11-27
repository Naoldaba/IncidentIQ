"""Security primitive tests: password hashing, session tokens, credential crypto.

These guard the NFR-01 / §8.2 contract: passwords are only ever stored as hashes,
tokens fail closed, and integration credentials are never persisted in clear text.
"""

from __future__ import annotations

import uuid

import pytest

from app.security.crypto import DecryptionError, decrypt_secret, encrypt_secret
from app.security.passwords import hash_password, verify_password
from app.security.tokens import InvalidToken, create_access_token, decode_access_token


def test_password_hash_roundtrip_and_salting():
    h1 = hash_password("correct horse battery")
    h2 = hash_password("correct horse battery")
    assert h1 != "correct horse battery"  # never stored as plaintext
    assert h1 != h2  # per-hash random salt
    assert verify_password("correct horse battery", h1)
    assert not verify_password("wrong", h1)


def test_password_rejects_empty_and_overlong():
    with pytest.raises(ValueError):
        hash_password("")
    with pytest.raises(ValueError):
        hash_password("x" * 73)
    assert verify_password("x" * 73, hash_password("x" * 72)) is False


def test_token_roundtrip():
    user_id = uuid.uuid4()
    workspace_id = uuid.uuid4()
    token = create_access_token(user_id, workspace_id)
    claims = decode_access_token(token)
    assert claims.user_id == user_id
    assert claims.workspace_id == workspace_id


def test_tampered_token_rejected():
    token = create_access_token(uuid.uuid4(), uuid.uuid4())
    with pytest.raises(InvalidToken):
        decode_access_token(token + "tamper")
    with pytest.raises(InvalidToken):
        decode_access_token("garbage")


def test_credential_encryption_roundtrip_hides_plaintext():
    secret = "ghp_super_secret_github_token"
    ciphertext = encrypt_secret(secret)
    assert secret not in ciphertext  # not recoverable by inspection
    assert decrypt_secret(ciphertext) == secret


def test_decrypt_rejects_tampered_ciphertext():
    with pytest.raises(DecryptionError):
        decrypt_secret("not-valid-fernet-ciphertext")
