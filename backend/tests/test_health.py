"""Phase 0 smoke tests — the API skeleton boots and liveness responds.

These do not require a database (they only hit the liveness probe), so they run
in CI or locally without Postgres. Run with:  pytest   (from ./backend)
"""

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_liveness() -> None:
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_root_metadata() -> None:
    resp = client.get("/")
    assert resp.status_code == 200
    body = resp.json()
    assert body["name"] == "IncidentIQ API"
    assert body["status"] == "ok"


def test_status_exposes_no_secrets() -> None:
    """Provider status must be booleans only, never secret values (NFR-01)."""
    resp = client.get("/api/status")
    assert resp.status_code == 200
    providers = resp.json()["providers"]
    assert all(isinstance(v, bool) for v in providers.values())
