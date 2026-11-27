"""Authentication & authorization tests (FR-01, §12, AC-1).

Covers registration, login, the authenticated ``/me`` endpoint, and rejection of
unauthenticated/invalid requests on protected routes.
"""

from __future__ import annotations

from tests.conftest import auth_header, register


def test_register_returns_token_and_signs_in(client):
    token = register(client, email="sre@acme.example.com")
    resp = client.get("/api/auth/me", headers=auth_header(token))
    assert resp.status_code == 200
    body = resp.json()
    assert body["email"] == "sre@acme.example.com"
    assert body["role"] == "owner"
    assert "workspace_id" in body
    # The password/hash must never be present in any auth response (NFR-01).
    assert "password" not in body
    assert "hashed_password" not in body


def test_register_duplicate_email_rejected(client):
    register(client, email="dupe@acme.example.com")
    resp = client.post(
        "/api/auth/register",
        json={
            "email": "dupe@acme.example.com",
            "password": "anotherpass1",
            "name": "Someone",
            "workspace_name": "Other",
        },
    )
    assert resp.status_code == 409


def test_login_success_and_wrong_password(client):
    register(client, email="login@acme.example.com")

    ok = client.post(
        "/api/auth/login",
        json={"email": "login@acme.example.com", "password": "sup3rsecret!"},
    )
    assert ok.status_code == 200
    assert ok.json()["token_type"] == "bearer"

    bad = client.post(
        "/api/auth/login",
        json={"email": "login@acme.example.com", "password": "wrong-password"},
    )
    assert bad.status_code == 401


def test_login_unknown_email_rejected(client):
    resp = client.post(
        "/api/auth/login",
        json={"email": "ghost@acme.example.com", "password": "whatever12"},
    )
    assert resp.status_code == 401


def test_email_is_case_insensitive(client):
    register(client, email="Mixed@Acme.Example.com")
    resp = client.post(
        "/api/auth/login",
        json={"email": "mixed@acme.example.com", "password": "sup3rsecret!"},
    )
    assert resp.status_code == 200


def test_protected_route_requires_auth(client):
    # No Authorization header → 401 (FR-01, §12).
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/services").status_code == 401


def test_malformed_token_rejected(client):
    resp = client.get("/api/auth/me", headers=auth_header("not-a-real-token"))
    assert resp.status_code == 401


def test_short_password_rejected(client):
    resp = client.post(
        "/api/auth/register",
        json={
            "email": "weak@acme.example.com",
            "password": "short",
            "name": "Weak",
            "workspace_name": "Weak WS",
        },
    )
    assert resp.status_code == 422  # schema validation (min_length=8)
