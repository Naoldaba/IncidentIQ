"""Shared FastAPI dependencies: database session and the authenticated user.

Authentication (FR-01): a bearer token identifies the user. Authorization (§12):
the token's workspace claim must match the loaded user's workspace, and all
resource queries elsewhere are scoped to ``current_user.workspace_id`` — so a
user can never read or mutate another workspace's records.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.db import get_db
from app.models.workspace import User
from app.security.tokens import InvalidToken, decode_access_token

# auto_error=False so we can return a consistent 401 with a WWW-Authenticate
# header rather than FastAPI's default 403 for a missing credential.
_bearer = HTTPBearer(auto_error=False, description="Session bearer token (FR-01).")

_UNAUTHENTICATED = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="Not authenticated.",
    headers={"WWW-Authenticate": "Bearer"},
)


def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    db: Annotated[Session, Depends(get_db)],
) -> User:
    if credentials is None or not credentials.credentials:
        raise _UNAUTHENTICATED
    try:
        claims = decode_access_token(credentials.credentials)
    except InvalidToken:
        raise _UNAUTHENTICATED

    user = db.get(User, claims.user_id)
    if user is None or user.workspace_id != claims.workspace_id:
        # User removed, or token workspace does not match the user's workspace.
        raise _UNAUTHENTICATED
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]
DbSession = Annotated[Session, Depends(get_db)]
