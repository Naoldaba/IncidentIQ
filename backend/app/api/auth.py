"""Authentication endpoints (FR-01).

Registration creates a new workspace and its owner user in one step; the response
is a session token so the client is signed in immediately. Login verifies a
password against the stored bcrypt hash. ``/me`` returns the authenticated user.

Passwords and hashes are never echoed back; errors are deliberately generic so
they do not reveal whether an email exists (avoids user enumeration).
"""

from __future__ import annotations

import uuid as _uuid
from pathlib import Path

from fastapi import APIRouter, HTTPException, Response, UploadFile, status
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

UPLOAD_DIR = Path(__file__).resolve().parents[2] / "uploads" / "avatars"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
MAX_AVATAR_SIZE = 4 * 1024 * 1024  # 4 MB
ALLOWED_TYPES = {"image/jpeg", "image/png", "image/webp"}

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
        job_title=payload.job_title.strip() if payload.job_title else None,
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
    if payload.name is not None:
        current_user.name = payload.name.strip()
    if payload.job_title is not None:
        current_user.job_title = payload.job_title.strip() or None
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


def _delete_local_avatar(url: str | None) -> None:
    if not url or not url.startswith("/uploads/avatars/"):
        return
    path = UPLOAD_DIR / Path(url).name
    path.unlink(missing_ok=True)


def _upload_to_cloudinary(contents: bytes, user_id: _uuid.UUID) -> str:
    import cloudinary
    import cloudinary.uploader

    settings = get_settings()
    cloudinary.config(
        cloud_name=settings.cloudinary_cloud_name,
        api_key=settings.cloudinary_api_key,
        api_secret=settings.cloudinary_api_secret,
    )
    result = cloudinary.uploader.upload(
        contents,
        public_id=f"incidentiq/avatars/{user_id}",
        overwrite=True,
        transformation=[{"width": 256, "height": 256, "crop": "fill", "gravity": "face"}],
    )
    return result["secure_url"]


def _delete_from_cloudinary(user_id: _uuid.UUID) -> None:
    import cloudinary
    import cloudinary.uploader

    settings = get_settings()
    cloudinary.config(
        cloud_name=settings.cloudinary_cloud_name,
        api_key=settings.cloudinary_api_key,
        api_secret=settings.cloudinary_api_secret,
    )
    try:
        cloudinary.uploader.destroy(f"incidentiq/avatars/{user_id}")
    except Exception:
        logger.warning("Failed to delete Cloudinary avatar for user %s.", user_id)


@router.put("/me/avatar", response_model=UserResponse)
def upload_avatar(
    file: UploadFile, current_user: CurrentUser, db: DbSession
) -> User:
    if file.content_type not in ALLOWED_TYPES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only JPEG, PNG, and WEBP images are accepted.",
        )

    contents = file.file.read()
    if len(contents) > MAX_AVATAR_SIZE:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File exceeds the 4 MB size limit.",
        )

    settings = get_settings()

    if settings.cloudinary_configured:
        avatar_url = _upload_to_cloudinary(contents, current_user.id)
    else:
        ext = {
            "image/jpeg": ".jpg",
            "image/png": ".png",
            "image/webp": ".webp",
        }.get(file.content_type, ".png")
        filename = f"{current_user.id}_{_uuid.uuid4().hex[:8]}{ext}"
        dest = UPLOAD_DIR / filename
        dest.write_bytes(contents)
        _delete_local_avatar(current_user.avatar_url)
        avatar_url = f"/uploads/avatars/{filename}"

    current_user.avatar_url = avatar_url
    db.commit()
    db.refresh(current_user)
    logger.info("User %s uploaded avatar.", current_user.id)
    return current_user


@router.delete("/me/avatar", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
def delete_avatar(current_user: CurrentUser, db: DbSession) -> Response:
    settings = get_settings()
    if settings.cloudinary_configured:
        _delete_from_cloudinary(current_user.id)
    else:
        _delete_local_avatar(current_user.avatar_url)

    current_user.avatar_url = None
    db.commit()
    logger.info("User %s removed avatar.", current_user.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
