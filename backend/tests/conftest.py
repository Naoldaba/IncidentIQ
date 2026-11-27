"""Shared test fixtures.

Phase 1 tests run against an in-memory SQLite database so the full auth +
authorization + CRUD surface is exercised without a running Postgres (fast, CI
friendly). Models are dialect-portable (``sa.Uuid``/``sa.JSON``), so the same
schema that ships to Postgres is created here via ``Base.metadata.create_all``.
The ``get_db`` dependency is overridden to use the test session.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_db
from app.main import app
from app.models import Base


@pytest.fixture()
def db_session() -> Iterator[Session]:
    # A single shared in-memory database for the duration of one test. StaticPool
    # keeps every connection pointed at the same in-memory DB.
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(engine)
        engine.dispose()


@pytest.fixture()
def client(db_session: Session) -> Iterator[TestClient]:
    def _override_get_db() -> Iterator[Session]:
        # Reuse the one test session; do not close it here (the db_session
        # fixture owns its lifecycle).
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.pop(get_db, None)


def register(client: TestClient, *, email: str, workspace: str = "Acme SRE") -> str:
    """Register a user and return their bearer token."""
    resp = client.post(
        "/api/auth/register",
        json={
            "email": email,
            "password": "sup3rsecret!",
            "name": "Test User",
            "workspace_name": workspace,
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["access_token"]


def auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}
