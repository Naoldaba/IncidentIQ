"""Service dependency CRUD tests (FR-17, §9.1, §12)."""

from __future__ import annotations

from tests.conftest import auth_header, register


def _create_service(client, token, name, environment="production"):
    return client.post(
        "/api/services",
        json={"name": name, "environment": environment},
        headers=auth_header(token),
    ).json()["id"]


def test_create_and_list_dependency(client):
    token = register(client, email="dep@acme.example.com")
    src = _create_service(client, token, "web")
    dst = _create_service(client, token, "payments")

    resp = client.post(
        "/api/dependencies",
        json={
            "source_service_id": src,
            "target_service_id": dst,
            "dependency_type": "sync-api",
            "confidence": 0.9,
        },
        headers=auth_header(token),
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["dependency_type"] == "sync-api"

    listed = client.get("/api/dependencies", headers=auth_header(token))
    assert listed.status_code == 200
    assert len(listed.json()) == 1


def test_self_loop_rejected(client):
    token = register(client, email="loop@acme.example.com")
    svc = _create_service(client, token, "web")
    resp = client.post(
        "/api/dependencies",
        json={"source_service_id": svc, "target_service_id": svc, "dependency_type": "x"},
        headers=auth_header(token),
    )
    assert resp.status_code == 422  # schema-level self-loop guard


def test_duplicate_edge_rejected(client):
    token = register(client, email="dupedge@acme.example.com")
    src = _create_service(client, token, "web")
    dst = _create_service(client, token, "db")
    body = {"source_service_id": src, "target_service_id": dst, "dependency_type": "database"}
    assert client.post("/api/dependencies", json=body, headers=auth_header(token)).status_code == 201
    assert client.post("/api/dependencies", json=body, headers=auth_header(token)).status_code == 409


def test_dependency_cannot_reference_other_workspace_service(client):
    token_a = register(client, email="depa@acme.example.com", workspace="A")
    token_b = register(client, email="depb@beta.example.com", workspace="B")
    a_service = _create_service(client, token_a, "a-svc")
    b_service = _create_service(client, token_b, "b-svc")

    # B tries to wire a dependency to A's service → rejected (§12).
    resp = client.post(
        "/api/dependencies",
        json={
            "source_service_id": b_service,
            "target_service_id": a_service,
            "dependency_type": "sync",
        },
        headers=auth_header(token_b),
    )
    assert resp.status_code == 400


def test_delete_dependency(client):
    token = register(client, email="depdel@acme.example.com")
    src = _create_service(client, token, "web")
    dst = _create_service(client, token, "cache")
    dep_id = client.post(
        "/api/dependencies",
        json={"source_service_id": src, "target_service_id": dst, "dependency_type": "cache"},
        headers=auth_header(token),
    ).json()["id"]
    assert client.delete(f"/api/dependencies/{dep_id}", headers=auth_header(token)).status_code == 204
    assert client.get("/api/dependencies", headers=auth_header(token)).json() == []
