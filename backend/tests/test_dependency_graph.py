"""Phase 3.5 service dependency graph tests (FR-17, FR-12, §7.1, §10, §12).

Three layers:
  * pure NetworkX traversal (``dependency_graph``) — direct/transitive dependencies
    and dependents, and cycle detection, with no DB;
  * the DB loader + investigation-context wiring (``build_context``) — the incident
    service's dependency relationships are exposed to agents (FR-12);
  * the HTTP graph + neighbourhood endpoints, including workspace scoping (§12).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from app.models.incident import Incident
from app.models.investigation import INV_QUEUED, Investigation
from app.models.service import Service, ServiceDependency
from app.models.workspace import User, Workspace
from app.orchestration.context import (
    DIRECTION_DEPENDED_ON_BY,
    DIRECTION_DEPENDS_ON,
    build_context,
)
from app.orchestration.dependency_graph import (
    EdgeInput,
    build_graph,
    detect_cycles,
    neighborhood,
)
from tests.conftest import auth_header, register


# --------------------------------------------------------------------------- #
# Pure traversal (no DB) — "A -> B" means A depends on B.
# --------------------------------------------------------------------------- #
def _edge(s: str, t: str, kind: str = "sync-api") -> EdgeInput:
    return EdgeInput(source_id=s, target_id=t, dependency_type=kind)


def test_neighborhood_direct_and_transitive():
    # web -> payments -> db ;  web -> cache  (isolated: logs)
    graph = build_graph(
        ["web", "payments", "db", "cache", "logs"],
        [_edge("web", "payments"), _edge("payments", "db"), _edge("web", "cache")],
    )

    web = neighborhood(graph, "web")
    assert web.direct_dependencies == ("cache", "payments")
    # transitive reach includes the indirect db.
    assert web.transitive_dependencies == ("cache", "db", "payments")
    assert web.direct_dependents == ()
    assert web.transitive_dependents == ()

    db_node = neighborhood(graph, "db")
    assert db_node.direct_dependents == ("payments",)
    # everything that (transitively) relies on db = the blast radius.
    assert db_node.transitive_dependents == ("payments", "web")
    assert db_node.direct_dependencies == ()


def test_neighborhood_unknown_service_is_empty():
    graph = build_graph(["a"], [])
    hood = neighborhood(graph, "does-not-exist")
    assert hood.direct_dependencies == ()
    assert hood.transitive_dependents == ()


def test_detect_cycles():
    # a -> b -> a is a dependency cycle; c stands alone.
    graph = build_graph(["a", "b", "c"], [_edge("a", "b"), _edge("b", "a")])
    cycles = detect_cycles(graph)
    assert len(cycles) == 1
    assert cycles[0] == ["a", "b"]

    acyclic = build_graph(["a", "b"], [_edge("a", "b")])
    assert detect_cycles(acyclic) == []


# --------------------------------------------------------------------------- #
# DB loader + investigation-context wiring (FR-12, FR-17)
# --------------------------------------------------------------------------- #
def _workspace(db) -> Workspace:
    ws = Workspace(name="Acme SRE")
    db.add(ws)
    db.flush()
    db.add(
        User(
            workspace_id=ws.id,
            email=f"sre-{uuid.uuid4().hex[:8]}@acme.example.com",
            hashed_password="x",
            name="SRE",
            role="owner",
        )
    )
    db.commit()
    return ws


def _service(db, ws, name) -> Service:
    svc = Service(workspace_id=ws.id, name=name, environment="production")
    db.add(svc)
    db.flush()
    return svc


def _dependency(db, ws, src, dst, kind="sync-api") -> None:
    db.add(
        ServiceDependency(
            workspace_id=ws.id,
            source_service_id=src.id,
            target_service_id=dst.id,
            dependency_type=kind,
        )
    )


def _incident_on(db, ws, service: Service) -> Incident:
    now = datetime.now(timezone.utc)
    incident = Incident(
        workspace_id=ws.id,
        service_id=service.id,
        title=f"{service.name} failing",
        severity="high",
        status="New",
        service_name=service.name,
        environment="production",
        grouping_key=f"gk-{uuid.uuid4().hex}",
        first_seen_at=now,
        last_seen_at=now,
        event_count=1,
    )
    db.add(incident)
    db.flush()
    return incident


def _investigation(db, ws, incident) -> Investigation:
    inv = Investigation(
        workspace_id=ws.id, incident_id=incident.id, run_number=1, status=INV_QUEUED
    )
    db.add(inv)
    db.commit()
    return inv


def test_context_exposes_dependency_relationships(db_session):
    ws = _workspace(db_session)
    web = _service(db_session, ws, "web")
    payments = _service(db_session, ws, "payments")
    db_svc = _service(db_session, ws, "db")
    _dependency(db_session, ws, web, payments, kind="sync-api")
    _dependency(db_session, ws, payments, db_svc, kind="database")
    db_session.commit()

    # Incident on `web`: depends on payments (direct) and db (transitive).
    inv = _investigation(db_session, ws, _incident_on(db_session, ws, web))
    ctx = build_context(db_session, inv)

    assert ctx.dependencies is not None
    dep_names = {(r.service_name, r.direction) for r in ctx.dependencies.dependencies}
    assert ("payments", DIRECTION_DEPENDS_ON) in dep_names
    assert ctx.dependencies.dependencies[0].dependency_type == "sync-api"
    assert ctx.dependencies.dependents == ()
    assert ctx.dependencies.transitive_dependency_count == 2  # payments + db
    assert ctx.dependencies.transitive_dependent_count == 0


def test_context_exposes_dependents_as_blast_radius(db_session):
    ws = _workspace(db_session)
    web = _service(db_session, ws, "web")
    payments = _service(db_session, ws, "payments")
    db_svc = _service(db_session, ws, "db")
    _dependency(db_session, ws, web, payments)
    _dependency(db_session, ws, payments, db_svc)
    db_session.commit()

    # Incident on `db`: everything upstream relies on it.
    inv = _investigation(db_session, ws, _incident_on(db_session, ws, db_svc))
    ctx = build_context(db_session, inv)

    assert ctx.dependencies is not None
    dependents = {(r.service_name, r.direction) for r in ctx.dependencies.dependents}
    assert ("payments", DIRECTION_DEPENDED_ON_BY) in dependents
    assert ctx.dependencies.dependencies == ()
    assert ctx.dependencies.transitive_dependent_count == 2  # payments + web


def test_context_has_no_dependencies_for_unregistered_service(db_session):
    ws = _workspace(db_session)
    now = datetime.now(timezone.utc)
    # Incident with no registered service (service_id is None).
    incident = Incident(
        workspace_id=ws.id,
        service_id=None,
        title="ghost service failing",
        severity="high",
        status="New",
        service_name="ghost",
        environment="production",
        grouping_key=f"gk-{uuid.uuid4().hex}",
        first_seen_at=now,
        last_seen_at=now,
        event_count=1,
    )
    db_session.add(incident)
    db_session.flush()
    inv = _investigation(db_session, ws, incident)

    ctx = build_context(db_session, inv)
    assert ctx.dependencies is None


# --------------------------------------------------------------------------- #
# HTTP endpoints — service map graph + neighbourhood traversal (FR-17, §10, §12)
# --------------------------------------------------------------------------- #
def _api_service(client, token, name) -> str:
    return client.post(
        "/api/services",
        json={"name": name, "environment": "production"},
        headers=auth_header(token),
    ).json()["id"]


def _api_dependency(client, token, src, dst, kind="sync-api") -> None:
    resp = client.post(
        "/api/dependencies",
        json={"source_service_id": src, "target_service_id": dst, "dependency_type": kind},
        headers=auth_header(token),
    )
    assert resp.status_code == 201, resp.text


def test_graph_endpoint_returns_nodes_edges_and_cycles(client):
    token = register(client, email="graph@acme.example.com")
    web = _api_service(client, token, "web")
    payments = _api_service(client, token, "payments")
    _api_dependency(client, token, web, payments)
    # Introduce a cycle: payments -> web.
    _api_dependency(client, token, payments, web, kind="callback")

    resp = client.get("/api/dependencies/graph", headers=auth_header(token))
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert len(body["nodes"]) == 2
    assert len(body["edges"]) == 2
    assert len(body["cycles"]) == 1
    assert {web, payments} == set(body["cycles"][0])


def test_neighborhood_endpoint_traverses(client):
    token = register(client, email="hood@acme.example.com")
    web = _api_service(client, token, "web")
    payments = _api_service(client, token, "payments")
    db_svc = _api_service(client, token, "db")
    _api_dependency(client, token, web, payments)
    _api_dependency(client, token, payments, db_svc, kind="database")

    resp = client.get(f"/api/dependencies/service/{web}", headers=auth_header(token))
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert [d["id"] for d in body["direct_dependencies"]] == [payments]
    assert body["direct_dependencies"][0]["dependency_type"] == "sync-api"
    transitive = {d["id"] for d in body["transitive_dependencies"]}
    assert transitive == {payments, db_svc}
    assert body["direct_dependents"] == []


def test_neighborhood_rejects_other_workspace_service(client):
    token_a = register(client, email="na@acme.example.com", workspace="A")
    token_b = register(client, email="nb@beta.example.com", workspace="B")
    a_service = _api_service(client, token_a, "a-svc")

    # B asks for A's service neighbourhood → 404 (existence not leaked, §12).
    resp = client.get(
        f"/api/dependencies/service/{a_service}", headers=auth_header(token_b)
    )
    assert resp.status_code == 404


def test_graph_endpoint_is_workspace_scoped(client):
    token_a = register(client, email="ga@acme.example.com", workspace="A")
    token_b = register(client, email="gb@beta.example.com", workspace="B")
    _api_service(client, token_a, "a-svc")

    # B's graph does not include A's services.
    resp = client.get("/api/dependencies/graph", headers=auth_header(token_b))
    assert resp.status_code == 200
    assert resp.json()["nodes"] == []
