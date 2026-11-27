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
from app.schemas.dependency import DependencyCreate, DependencyResponse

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
