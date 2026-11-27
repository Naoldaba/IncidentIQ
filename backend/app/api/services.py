"""Service catalog CRUD (FR-02).

Every operation is authenticated and scoped to the caller's workspace (§12):
reads and writes can only touch services owned by ``current_user.workspace_id``.
A service that exists in another workspace is reported as 404 (not 403) so the
API does not leak the existence of other tenants' records.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.deps import CurrentUser, DbSession
from app.models.service import Service
from app.models.workspace import User
from app.schemas.service import ServiceCreate, ServiceResponse, ServiceUpdate

router = APIRouter(prefix="/api/services", tags=["services"])

_DUPLICATE = HTTPException(
    status_code=status.HTTP_409_CONFLICT,
    detail="A service with this name already exists in this environment.",
)


def _get_owned_service(db: DbSession, current_user: User, service_id: uuid.UUID) -> Service:
    service = db.get(Service, service_id)
    if service is None or service.workspace_id != current_user.workspace_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Service not found.")
    return service


@router.get("", response_model=list[ServiceResponse])
def list_services(current_user: CurrentUser, db: DbSession) -> list[Service]:
    stmt = (
        select(Service)
        .where(Service.workspace_id == current_user.workspace_id)
        .order_by(Service.name, Service.environment)
    )
    return list(db.scalars(stmt))


@router.post("", response_model=ServiceResponse, status_code=status.HTTP_201_CREATED)
def create_service(payload: ServiceCreate, current_user: CurrentUser, db: DbSession) -> Service:
    service = Service(
        workspace_id=current_user.workspace_id,
        name=payload.name,
        environment=payload.environment,
        description=payload.description,
        repo_full_name=payload.repo_full_name,
        repo_url=payload.repo_url,
        criticality=payload.criticality,
    )
    db.add(service)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise _DUPLICATE
    db.refresh(service)
    return service


@router.get("/{service_id}", response_model=ServiceResponse)
def get_service(service_id: uuid.UUID, current_user: CurrentUser, db: DbSession) -> Service:
    return _get_owned_service(db, current_user, service_id)


@router.patch("/{service_id}", response_model=ServiceResponse)
def update_service(
    service_id: uuid.UUID,
    payload: ServiceUpdate,
    current_user: CurrentUser,
    db: DbSession,
) -> Service:
    service = _get_owned_service(db, current_user, service_id)
    # Only apply fields the client actually sent (PATCH semantics).
    changes = payload.model_dump(exclude_unset=True)
    for field, value in changes.items():
        setattr(service, field, value)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise _DUPLICATE
    db.refresh(service)
    return service


@router.delete("/{service_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_service(service_id: uuid.UUID, current_user: CurrentUser, db: DbSession) -> Response:
    service = _get_owned_service(db, current_user, service_id)
    db.delete(service)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
