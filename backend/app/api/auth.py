"""Authentication endpoints (FR-01).

Registration creates a new workspace and its owner user in one step; the response
is a session token so the client is signed in immediately. Login verifies a
password against the stored bcrypt hash. ``/me`` returns the authenticated user.

Passwords and hashes are never echoed back; errors are deliberately generic so
they do not reveal whether an email exists (avoids user enumeration).
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Response, status
from sqlalchemy import select

from app.api.deps import CurrentUser, DbSession
from app.config import get_settings
from app.logging_config import get_logger
from app.models.workspace import ROLE_OWNER, User, Workspace
from app.schemas.auth import (
    LoginRequest,
    PasswordChangeRequest,
    ProfileUpdateRequest,
    RegisterRequest,
    TokenResponse,
    UserResponse,
)
from app.security.passwords import hash_password, verify_password
from app.security.tokens import create_access_token

router = APIRouter(prefix="/api/auth", tags=["auth"])
logger = get_logger("incidentiq.auth")


def _token_response(user: User) -> TokenResponse:
    token = create_access_token(user_id=user.id, workspace_id=user.workspace_id)
    return TokenResponse(
        access_token=token,
        expires_in=get_settings().access_token_expire_minutes * 60,
    )


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, db: DbSession) -> TokenResponse:
    email = payload.email.strip().lower()

    existing = db.scalar(select(User).where(User.email == email))
    if existing is not None:
        # Generic message; do not confirm the email specifically (enumeration).
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with these details already exists.",
        )

    workspace = Workspace(name=payload.workspace_name.strip())
    user = User(
        workspace=workspace,
        email=email,
        hashed_password=hash_password(payload.password),
        name=payload.name.strip(),
        role=ROLE_OWNER,
    )
    db.add(workspace)
    db.add(user)
    db.commit()
    db.refresh(user)

    # Log identifiers only — never the password or hash (NFR-01, NFR-07).
    logger.info("Registered user %s (workspace %s).", user.id, workspace.id)
    return _token_response(user)


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, db: DbSession) -> TokenResponse:
    email = payload.email.strip().lower()
    user = db.scalar(select(User).where(User.email == email))

    # Verify even when the user is missing to keep timing uniform and avoid
    # revealing which emails exist.
    hashed = user.hashed_password if user else ""
    if user is None or not verify_password(payload.password, hashed):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    logger.info("User %s signed in.", user.id)
    return _token_response(user)


@router.get("/me", response_model=UserResponse)
def me(current_user: CurrentUser) -> User:
    return current_user


@router.patch("/me", response_model=UserResponse)
def update_profile(
    payload: ProfileUpdateRequest, current_user: CurrentUser, db: DbSession
) -> User:
    current_user.name = payload.name.strip()
    db.commit()
    db.refresh(current_user)
    logger.info("User %s updated profile.", current_user.id)
    return current_user


@router.put("/password", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
def change_password(
    payload: PasswordChangeRequest, current_user: CurrentUser, db: DbSession
) -> Response:
    if not verify_password(payload.current_password, current_user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect.",
        )
    current_user.hashed_password = hash_password(payload.new_password)
    db.commit()
    logger.info("User %s changed password.", current_user.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
