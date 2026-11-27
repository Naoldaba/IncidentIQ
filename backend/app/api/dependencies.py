"""Service dependency CRUD over the adjacency model (FR-17, §9.1).

Phase 1 lands manual create/list/delete so operators can record dependency
relationships (SRS §13 — manual entry, no automatic discovery). Traversal and the
service-map UI build on this adjacency model in Phase 3.5. Both endpoints are
workspace-scoped (§12): a dependency may only connect two services owned by the
caller's workspace.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.deps import CurrentUser, DbSession
from app.models.service import Service, ServiceDependency
from app.models.workspace import User
from app.orchestration.dependency_graph import (
    detect_cycles,
    edge_type,
    load_workspace_graph,
    neighborhood,
)
from app.schemas.dependency import (
    DependencyCreate,
    DependencyGraphResponse,
    DependencyResponse,
    GraphEdge,
    GraphNode,
    NeighborRef,
    ServiceNeighborhoodResponse,
)

router = APIRouter(prefix="/api/dependencies", tags=["dependencies"])


def _require_owned_service(db: DbSession, current_user: User, service_id: uuid.UUID) -> Service:
    service = db.get(Service, service_id)
    if service is None or service.workspace_id != current_user.workspace_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Referenced service does not exist in this workspace.",
        )
    return service


@router.get("", response_model=list[DependencyResponse])
def list_dependencies(current_user: CurrentUser, db: DbSession) -> list[ServiceDependency]:
    stmt = (
        select(ServiceDependency)
        .where(ServiceDependency.workspace_id == current_user.workspace_id)
        .order_by(ServiceDependency.created_at)
    )
    return list(db.scalars(stmt))


@router.get("/graph", response_model=DependencyGraphResponse)
def get_dependency_graph(current_user: CurrentUser, db: DbSession) -> DependencyGraphResponse:
    """Return the workspace dependency graph for the service map (FR-17, §10).

    Nodes are every registered service (isolated ones included), edges are the
    directed dependencies, and ``cycles`` flags any dependency cycles found by the
    NetworkX traversal layer. Scoped to the caller's workspace (§12).
    """
    services = list(
        db.scalars(
            select(Service)
            .where(Service.workspace_id == current_user.workspace_id)
            .order_by(Service.name, Service.environment)
        )
    )
    deps = list(
        db.scalars(
            select(ServiceDependency).where(
                ServiceDependency.workspace_id == current_user.workspace_id
            )
        )
    )
    graph = load_workspace_graph(db, current_user.workspace_id)
    cycles = [[uuid.UUID(node) for node in cycle] for cycle in detect_cycles(graph)]

    return DependencyGraphResponse(
        nodes=[
            GraphNode(
                id=s.id, name=s.name, environment=s.environment, criticality=s.criticality
            )
            for s in services
        ],
        edges=[
            GraphEdge(
                source_service_id=d.source_service_id,
                target_service_id=d.target_service_id,
                dependency_type=d.dependency_type,
            )
            for d in deps
        ],
        cycles=cycles,
    )


@router.get("/service/{service_id}", response_model=ServiceNeighborhoodResponse)
def get_service_neighborhood(
    service_id: uuid.UUID, current_user: CurrentUser, db: DbSession
) -> ServiceNeighborhoodResponse:
    """Traverse a service's dependency neighbourhood (FR-17).

    Returns the service's direct and transitive dependencies (what it relies on)
    and dependents (what relies on it). 404 if the service is not in the caller's
    workspace, so tenant existence is not leaked (§12).
    """
    service = db.get(Service, service_id)
    if service is None or service.workspace_id != current_user.workspace_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Service not found.")

    graph = load_workspace_graph(db, current_user.workspace_id)
    hood = neighborhood(graph, str(service_id))

    services = db.scalars(
        select(Service).where(Service.workspace_id == current_user.workspace_id)
    ).all()
    by_id = {str(s.id): s for s in services}

    def _ref(node_id: str, *, as_dependency: bool, include_type: bool) -> NeighborRef | None:
        svc = by_id.get(node_id)
        if svc is None:
            return None
        dep_type: str | None = None
        if include_type:
            # Direct dependency edge is service → neighbor; direct dependent is
            # neighbor → service.
            if as_dependency:
                dep_type = edge_type(graph, str(service_id), node_id)
            else:
                dep_type = edge_type(graph, node_id, str(service_id))
        return NeighborRef(
            id=svc.id, name=svc.name, environment=svc.environment, dependency_type=dep_type
        )

    def _refs(node_ids: tuple[str, ...], *, as_dependency: bool, include_type: bool):
        return [
            ref
            for nid in node_ids
            if (ref := _ref(nid, as_dependency=as_dependency, include_type=include_type))
            is not None
        ]

    return ServiceNeighborhoodResponse(
        service_id=service_id,
        direct_dependencies=_refs(
            hood.direct_dependencies, as_dependency=True, include_type=True
        ),
        transitive_dependencies=_refs(
            hood.transitive_dependencies, as_dependency=True, include_type=False
        ),
        direct_dependents=_refs(
            hood.direct_dependents, as_dependency=False, include_type=True
        ),
        transitive_dependents=_refs(
            hood.transitive_dependents, as_dependency=False, include_type=False
        ),
    )


@router.post("", response_model=DependencyResponse, status_code=status.HTTP_201_CREATED)
def create_dependency(
    payload: DependencyCreate,
    current_user: CurrentUser,
    db: DbSession,
) -> ServiceDependency:
    # Both endpoints of the edge must be services in the caller's workspace.
    _require_owned_service(db, current_user, payload.source_service_id)
    _require_owned_service(db, current_user, payload.target_service_id)

    dependency = ServiceDependency(
        workspace_id=current_user.workspace_id,
        source_service_id=payload.source_service_id,
        target_service_id=payload.target_service_id,
        dependency_type=payload.dependency_type,
        confidence=payload.confidence,
        source=payload.source,
        effective_from=payload.effective_from,
        effective_to=payload.effective_to,
    )
    db.add(dependency)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This dependency edge already exists.",
        )
    db.refresh(dependency)
    return dependency


@router.delete("/{dependency_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_dependency(
    dependency_id: uuid.UUID,
    current_user: CurrentUser,
    db: DbSession,
) -> Response:
    dependency = db.get(ServiceDependency, dependency_id)
    if dependency is None or dependency.workspace_id != current_user.workspace_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dependency not found.")
    db.delete(dependency)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
