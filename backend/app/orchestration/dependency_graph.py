"""Service dependency graph traversal & analysis (FR-17, SRS §7.1 graph layer).

Phase 1 persisted the dependency **adjacency model** (``ServiceDependency``: a
directed edge *source → target* meaning "source depends on target"). Phase 3.5 adds
the **traversal and relationship analysis** over that model, using **NetworkX** as
the graph layer (SRS §7.1). The persisted PostgreSQL rows remain the single source
of truth; the ``DiGraph`` is built on demand from them and holds no state of its own.

Direction convention (matches the CRUD/UI "source depends on → target"):

    an edge  A → B  means  "A depends on B"  (B is a dependency of A).

so B failing can impact A, and A is therefore a *dependent* of B. For a service S we
expose two complementary views, each with direct and transitive members:

  * **dependencies** — services S relies on  (successors / descendants of S).
    Candidate *upstream causes* when S has an incident.
  * **dependents**   — services that rely on S (predecessors / ancestors of S).
    Candidate *blast radius* when S has an incident.

Everything here is pure graph logic over opaque node ids. The DB loader
(:func:`load_workspace_graph`) is the only part that touches SQLAlchemy, and it
filters by ``workspace_id`` so a graph never spans tenants (§12). Cycles are
tolerated: dependency data may legitimately contain them, and
:func:`neighborhood`/:func:`detect_cycles` are cycle-safe.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

import networkx as nx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.service import Service, ServiceDependency


@dataclass(frozen=True)
class EdgeInput:
    """One directed dependency edge (source depends on target)."""

    source_id: str
    target_id: str
    dependency_type: str


@dataclass(frozen=True)
class Neighborhood:
    """Traversal result for one service (all fields are node-id tuples).

    ``transitive_*`` are the **full reachable sets** (they include the direct
    members). ``direct_*`` are only the immediate neighbours.
    """

    service_id: str
    direct_dependencies: tuple[str, ...]
    transitive_dependencies: tuple[str, ...]
    direct_dependents: tuple[str, ...]
    transitive_dependents: tuple[str, ...]


def build_graph(node_ids: list[str], edges: list[EdgeInput]) -> nx.DiGraph:
    """Build a directed dependency graph. Nodes are added first so isolated
    services (no edges) still appear in the graph and the service map."""
    graph = nx.DiGraph()
    graph.add_nodes_from(node_ids)
    for edge in edges:
        # Keep the edge label so callers can report *how* two services relate.
        graph.add_edge(edge.source_id, edge.target_id, dependency_type=edge.dependency_type)
    return graph


def neighborhood(graph: nx.DiGraph, service_id: str) -> Neighborhood:
    """Compute the dependency neighbourhood of ``service_id`` (FR-17).

    Returns empty tuples if the service is not in the graph (e.g. an incident on an
    unregistered service). ``nx.descendants``/``nx.ancestors`` are cycle-safe.
    """
    if service_id not in graph:
        return Neighborhood(service_id, (), (), (), ())
    return Neighborhood(
        service_id=service_id,
        direct_dependencies=tuple(sorted(graph.successors(service_id))),
        transitive_dependencies=tuple(sorted(nx.descendants(graph, service_id))),
        direct_dependents=tuple(sorted(graph.predecessors(service_id))),
        transitive_dependents=tuple(sorted(nx.ancestors(graph, service_id))),
    )


def edge_type(graph: nx.DiGraph, source_id: str, target_id: str) -> str | None:
    """The recorded dependency type for a direct edge, if present."""
    data = graph.get_edge_data(source_id, target_id)
    return data.get("dependency_type") if data else None


def detect_cycles(graph: nx.DiGraph) -> list[list[str]]:
    """Return dependency cycles as lists of node ids.

    A cycle (A depends on B depends on … depends on A) is worth surfacing on the
    service map: it complicates root-cause reasoning and blast-radius estimates.
    Node ids within each cycle are sorted for a stable, testable ordering.
    """
    return [sorted(cycle) for cycle in nx.simple_cycles(graph)]


# --- Database loader (the only SQLAlchemy-aware part) ------------------------


def load_workspace_graph(db: Session, workspace_id: uuid.UUID) -> nx.DiGraph:
    """Build the dependency graph for one workspace from persisted rows (§12).

    Scoped to ``workspace_id`` on both nodes and edges so a graph never crosses
    tenant boundaries. All node ids are stringified uuids.
    """
    node_ids = [
        str(sid)
        for sid in db.scalars(
            select(Service.id).where(Service.workspace_id == workspace_id)
        )
    ]
    rows = db.scalars(
        select(ServiceDependency).where(ServiceDependency.workspace_id == workspace_id)
    ).all()
    edges = [
        EdgeInput(
            source_id=str(row.source_service_id),
            target_id=str(row.target_service_id),
            dependency_type=row.dependency_type,
        )
        for row in rows
    ]
    return build_graph(node_ids, edges)
