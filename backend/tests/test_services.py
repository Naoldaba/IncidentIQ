"""Service catalog CRUD + workspace isolation tests (FR-02, §12, AC-1)."""

from __future__ import annotations

from tests.conftest import auth_header, register


def _create(client, token, **overrides):
    payload = {
        "name": "checkout",
        "environment": "production",
        "description": "Checkout API",
        "repo_full_name": "acme/checkout",
        "criticality": "high",
    }
    payload.update(overrides)
    return client.post("/api/services", json=payload, headers=auth_header(token))


def test_create_and_list_service_with_repo_mapping(client):
    # AC-1: an authorized user registers a monitored service with a repo mapping.
    token = register(client, email="svc@acme.example.com")
    resp = _create(client, token)
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["name"] == "checkout"
    assert body["repo_full_name"] == "acme/checkout"
    assert body["criticality"] == "high"

    listed = client.get("/api/services", headers=auth_header(token))
    assert listed.status_code == 200
    assert len(listed.json()) == 1


def test_create_requires_auth(client):
    resp = client.post("/api/services", json={"name": "x", "environment": "production"})
    assert resp.status_code == 401


def test_duplicate_name_env_rejected(client):
    token = register(client, email="dup-svc@acme.example.com")
    assert _create(client, token).status_code == 201
    dup = _create(client, token)
    assert dup.status_code == 409
    # Same name in a different environment is allowed.
    other_env = _create(client, token, environment="staging")
    assert other_env.status_code == 201


def test_invalid_criticality_rejected(client):
    token = register(client, email="crit@acme.example.com")
    resp = _create(client, token, criticality="catastrophic")
    assert resp.status_code == 422


def test_update_service(client):
    token = register(client, email="upd@acme.example.com")
    service_id = _create(client, token).json()["id"]
    resp = client.patch(
        f"/api/services/{service_id}",
        json={"description": "Updated", "criticality": "critical"},
        headers=auth_header(token),
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["description"] == "Updated"
    assert body["criticality"] == "critical"
    # Untouched field is preserved.
    assert body["name"] == "checkout"


def test_delete_service(client):
    token = register(client, email="del@acme.example.com")
    service_id = _create(client, token).json()["id"]
    assert client.delete(f"/api/services/{service_id}", headers=auth_header(token)).status_code == 204
    assert client.get(f"/api/services/{service_id}", headers=auth_header(token)).status_code == 404


def test_workspace_isolation(client):
    # Two workspaces; one must never see or mutate the other's services (§12).
    token_a = register(client, email="a@acme.example.com", workspace="A")
    token_b = register(client, email="b@beta.example.com", workspace="B")

    service_id = _create(client, token_a).json()["id"]

    # B cannot read A's service — reported as 404 (no existence leak).
    assert client.get(f"/api/services/{service_id}", headers=auth_header(token_b)).status_code == 404
    # B cannot update or delete it either.
    assert (
        client.patch(
            f"/api/services/{service_id}",
            json={"description": "hijack"},
            headers=auth_header(token_b),
        ).status_code
        == 404
    )
    assert client.delete(f"/api/services/{service_id}", headers=auth_header(token_b)).status_code == 404
    # B's own list is empty.
    assert client.get("/api/services", headers=auth_header(token_b)).json() == []
