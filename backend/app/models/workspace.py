"""Workspace and user identity models (SRS §9.1, FR-01, §12).

A **Workspace** is the top-level tenant boundary. Every domain record (services,
dependencies, integrations, and later incidents/investigations) belongs to exactly
one workspace, and authorization is enforced by scoping every query to the
requesting user's workspace (§12).

A **User** authenticates to access the dashboard and protected operations
(FR-01). Passwords are stored only as bcrypt hashes — never in clear text, never
returned to the browser, never logged (NFR-01).
"""

from __future__ import annotations

import uuid

from sqlalchemy import Boolean, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

# Workspace roles. The first user to register a workspace becomes its OWNER; the
# distinction is recorded now so later phases can gate administrative operations
# (e.g. scoring-weight configuration, integration management) by role (§12).
ROLE_OWNER = "owner"
ROLE_MEMBER = "member"
VALID_ROLES = frozenset({ROLE_OWNER, ROLE_MEMBER})


class Workspace(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "workspaces"

    name: Mapped[str] = mapped_column(String(200), nullable=False)

    users: Mapped[list["User"]] = relationship(
        back_populates="workspace",
        cascade="all, delete-orphan",
    )


class User(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "users"

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Email is the globally unique login identity. Registration creates a new
    # workspace with this user as owner, so each email maps to exactly one user;
    # uniqueness keeps login-by-email unambiguous.
    email: Mapped[str] = mapped_column(String(320), nullable=False, unique=True, index=True)
    # bcrypt hash only — never the plaintext password (NFR-01).
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False, default=ROLE_MEMBER)
    job_title: Mapped[str | None] = mapped_column(String(100), nullable=True, default=None)
    avatar_url: Mapped[str | None] = mapped_column(String(500), nullable=True, default=None)
    email_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")

    workspace: Mapped["Workspace"] = relationship(back_populates="users")
