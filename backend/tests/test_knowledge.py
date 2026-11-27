"""Phase 6 — Historical & change intelligence tests (SRS §6, FR-20/21/22, AC-9/10/17).

Covers: knowledge service (embedding, similarity, approval, retrieval),
Historical Intelligence Agent, deeper change-impact in Repository Intelligence,
and the Knowledge Base API endpoints. Uses the in-memory SQLite test database.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy import select

from app.intake.normalize import NormalizedEvent
from app.intake.pipeline import ingest
from app.knowledge.embeddings import cosine_similarity, embed_text
from app.knowledge.service import (
    approve_record,
    create_from_incident,
    retire_record,
    search_similar,
)
from app.models.event import SOURCE_MANUAL
from app.models.incident import (
    Incident,
    STATUS_RESOLVED,
)
from app.models.investigation import (
    AGENT_HISTORICAL,
    INV_COMPLETED,
    AgentTask,
    Investigation,
)
from app.models.knowledge import KR_APPROVED, KR_DRAFT, KR_RETIRED, KnowledgeRecord
from app.models.service import Service
from app.models.workspace import User, Workspace
from app.orchestration import engine
from app.orchestration.agents.historical import HistoricalIntelligenceAgent
from app.orchestration.agents.repository import (
    _extract_symbols,
    _file_overlap_signals,
)
from app.orchestration.context import (
    EventView,
    HistoricalMatchView,
    IncidentView,
    InvestigationContext,
    RepoChangeView,
)
from app.orchestration.policy import WorkspacePolicy

from tests.conftest import auth_header, register


WORKER = "test-worker"


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #

def _workspace(db) -> Workspace:
    ws = Workspace(name="Acme SRE")
    db.add(ws)
    db.flush()
    db.add(
        User(
            workspace_id=ws.id,
            email=f"sre-{uuid.uuid4().hex[:8]}@acme.example.com",
            hashed_password="x",
            name="SRE",
            role="owner",
        )
    )
    db.commit()
    return ws


def _service(db, ws, *, name="api-gateway", env="production") -> Service:
    svc = Service(workspace_id=ws.id, name=name, environment=env)
    db.add(svc)
    db.commit()
    return svc


def _normalized(service="api-gateway", **over) -> NormalizedEvent:
    now = datetime.now(timezone.utc)
    base = dict(
        source=SOURCE_MANUAL,
        event_type="manual",
        dedup_key=f"dk-{uuid.uuid4().hex}",
        external_id=None,
        title=f"{service} errors",
        level="error",
        culprit=None,
        service_name=service,
        environment="production",
        release=None,
        platform=None,
        error_type="ConnectionError",
        error_message="connection refused",
        stack_trace=None,
        fingerprint=f"fp-{uuid.uuid4().hex[:6]}",
        trace_id=None,
        occurred_at=now,
        severity="high",
    )
    base.update(over)
    return NormalizedEvent(**base)


def _ingest(db, ws, **over) -> Incident:
    return ingest(
        db, workspace_id=ws.id, normalized=_normalized(**over), raw_payload={}
    ).incident


def _resolve(db, incident: Incident) -> None:
    incident.status = STATUS_RESOLVED
    incident.description = "Connection errors from downstream timeout"
    db.commit()


def _make_context(*, historical_matches=(), knowledge_mode=None) -> InvestigationContext:
    return InvestigationContext(
        investigation_id=str(uuid.uuid4()),
        workspace_id=str(uuid.uuid4()),
        incident=IncidentView(
            id=str(uuid.uuid4()),
            title="Connection errors",
            description="downstream timeout",
            severity="high",
            status="Investigating",
            service_name="api-gateway",
            environment="production",
            service_registered=True,
            event_count=5,
            fingerprint="fp-xxx",
        ),
        events=(),
        evidence=(),
        prior_results=(),
        historical_matches=historical_matches,
        knowledge_retrieval_mode=knowledge_mode,
    )


# --------------------------------------------------------------------------- #
# 1. Embedding unit tests
# --------------------------------------------------------------------------- #

class TestEmbeddings:
    def test_embed_returns_fixed_dimensions(self):
        vec = embed_text("connection timeout in api-gateway")
        assert len(vec) == 384
        assert all(isinstance(v, float) for v in vec)

    def test_identical_texts_have_similarity_one(self):
        text = "database connection pool exhausted"
        a = embed_text(text)
        b = embed_text(text)
        assert abs(cosine_similarity(a, b) - 1.0) < 1e-6

    def test_similar_texts_have_higher_similarity(self):
        a = embed_text("connection timeout in api-gateway production")
        b = embed_text("connection timeout in api-gateway staging")
        c = embed_text("disk full on monitoring server")
        sim_ab = cosine_similarity(a, b)
        sim_ac = cosine_similarity(a, c)
        assert sim_ab > sim_ac, "Related texts should be more similar"

    def test_empty_text_embeds_without_error(self):
        vec = embed_text("")
        assert len(vec) == 384


# --------------------------------------------------------------------------- #
# 2. Knowledge service tests (FR-22, AC-17)
# --------------------------------------------------------------------------- #

class TestKnowledgeService:
    def test_create_draft_from_resolved_incident(self, db_session):
        ws = _workspace(db_session)
        _service(db_session, ws)
        inc = _ingest(db_session, ws)
        _resolve(db_session, inc)

        record = create_from_incident(db_session, inc)
        assert record.status == KR_DRAFT
        assert record.source_incident_id == inc.id
        assert record.service_name == inc.service_name
        assert record.embedding is None

    def test_approve_generates_embedding(self, db_session):
        ws = _workspace(db_session)
        _service(db_session, ws)
        inc = _ingest(db_session, ws)
        _resolve(db_session, inc)

        record = create_from_incident(db_session, inc)
        user = db_session.scalar(select(User).where(User.workspace_id == ws.id))
        approve_record(db_session, record, user_id=user.id)

        assert record.status == KR_APPROVED
        assert record.embedding is not None
        assert len(record.embedding) == 384
        assert record.approved_by_user_id == user.id
        assert record.approved_at is not None

    def test_retire_removes_from_retrieval(self, db_session):
        ws = _workspace(db_session)
        _service(db_session, ws)
        inc = _ingest(db_session, ws)
        _resolve(db_session, inc)

        record = create_from_incident(db_session, inc)
        user = db_session.scalar(select(User).where(User.workspace_id == ws.id))
        approve_record(db_session, record, user_id=user.id)
        retire_record(db_session, record)

        assert record.status == KR_RETIRED
        results = search_similar(db_session, ws.id, "connection errors")
        assert len(results) == 0

    def test_search_returns_approved_only(self, db_session):
        ws = _workspace(db_session)
        _service(db_session, ws)
        user = db_session.scalar(select(User).where(User.workspace_id == ws.id))

        inc1 = _ingest(db_session, ws, fingerprint="fp-aaa")
        _resolve(db_session, inc1)
        rec1 = create_from_incident(db_session, inc1)
        approve_record(db_session, rec1, user_id=user.id)

        inc2 = _ingest(db_session, ws, fingerprint="fp-bbb")
        _resolve(db_session, inc2)
        create_from_incident(db_session, inc2)  # stays draft

        results = search_similar(
            db_session, ws.id, "api-gateway errors connection refused",
            min_similarity=0.0,
        )
        assert len(results) == 1
        assert results[0][0].id == rec1.id

    def test_search_filters_by_service(self, db_session):
        ws = _workspace(db_session)
        _service(db_session, ws, name="api-gateway")
        _service(db_session, ws, name="payments")
        user = db_session.scalar(select(User).where(User.workspace_id == ws.id))

        inc1 = _ingest(db_session, ws, service="api-gateway")
        _resolve(db_session, inc1)
        rec1 = create_from_incident(db_session, inc1)
        approve_record(db_session, rec1, user_id=user.id)

        inc2 = _ingest(db_session, ws, service="payments")
        _resolve(db_session, inc2)
        rec2 = create_from_incident(db_session, inc2)
        approve_record(db_session, rec2, user_id=user.id)

        results = search_similar(
            db_session, ws.id, "errors",
            service_name="payments",
            min_similarity=0.0,
        )
        ids = {r[0].id for r in results}
        assert rec2.id in ids
        assert rec1.id not in ids


# --------------------------------------------------------------------------- #
# 3. Historical Intelligence Agent (FR-21, AC-10)
# --------------------------------------------------------------------------- #

class TestHistoricalAgent:
    def test_produces_evidence_from_matches(self):
        agent = HistoricalIntelligenceAgent()
        ctx = _make_context(
            historical_matches=(
                HistoricalMatchView(
                    record_id=str(uuid.uuid4()),
                    source_incident_id=str(uuid.uuid4()),
                    title="API gateway timeout (Oct 2025)",
                    summary="Timeout errors caused by upstream rate limiting",
                    root_cause="Upstream rate limit exceeded",
                    resolution="Increased rate limit and added circuit breaker",
                    service_name="api-gateway",
                    environment="production",
                    severity="high",
                    incident_type="availability",
                    similarity=0.82,
                    service_match=True,
                    severity_match=True,
                    type_match=True,
                ),
            ),
            knowledge_mode="semantic",
        )

        result = agent.run(ctx)
        assert len(result.evidence) > 0
        assert any("knowledge_record" in e.source_type for e in result.evidence)
        assert result.output["match_count"] == 1
        assert result.output["has_resolution_guidance"] is True
        assert len(result.output["matched_record_ids"]) == 1
        assert result.summary is not None

    def test_no_matches_returns_gracefully(self):
        agent = HistoricalIntelligenceAgent()
        ctx = _make_context(
            historical_matches=(),
            knowledge_mode="none",
        )

        result = agent.run(ctx)
        assert result.output["match_count"] == 0
        assert result.output["has_resolution_guidance"] is False
        assert len(result.evidence) == 0


# --------------------------------------------------------------------------- #
# 4. Repository Intelligence — deeper change-impact (FR-20, AC-9)
# --------------------------------------------------------------------------- #

class TestChangeImpactDepth:
    def test_extract_symbols_from_events(self):
        events = (
            EventView(
                id=str(uuid.uuid4()),
                title="api failures",
                level="error",
                service_name="api",
                environment="production",
                error_type="django.db.utils.OperationalError",
                error_message="could not connect",
                fingerprint="fp-1",
                trace_id=None,
                occurred_at=datetime.now(timezone.utc).isoformat(),
            ),
        )
        ctx = _make_context()
        ctx = InvestigationContext(
            investigation_id=ctx.investigation_id,
            workspace_id=ctx.workspace_id,
            incident=ctx.incident,
            events=events,
            evidence=(),
            prior_results=(),
        )
        symbols = _extract_symbols(ctx)
        assert "django" in symbols or "operationalerror" in symbols or "db" in symbols

    def test_file_overlap_detects_matching_filenames(self):
        change = RepoChangeView(
            change_type="commit",
            external_id="abc123",
            title="fix db pool",
            author="dev",
            url=None,
            changed_at=datetime.now(timezone.utc).isoformat(),
            changed_files=({"filename": "app/db/pool.py", "status": "modified"},),
            repo_full_name="org/repo",
        )
        symbols = {"db", "pool", "connection"}
        affected, signals = _file_overlap_signals(change, symbols)
        assert len(affected) > 0 or len(signals) > 0


# --------------------------------------------------------------------------- #
# 5. Knowledge Base API (§10, FR-21/22, AC-17)
# --------------------------------------------------------------------------- #

class TestKnowledgeAPI:
    def _setup(self, client, token):
        """Create a service, ingest + resolve an incident, return the incident id."""
        h = auth_header(token)
        resp = client.post(
            "/api/services",
            headers=h,
            json={"name": "api-gateway", "environment": "production"},
        )
        assert resp.status_code == 201

        resp = client.post(
            "/api/events",
            headers=h,
            json={
                "title": "Connection timeout",
                "service": "api-gateway",
                "environment": "production",
                "level": "error",
                "error_type": "ConnectionError",
                "error_message": "timeout",
            },
        )
        assert resp.status_code == 201
        incident_id = resp.json()["incident_id"]

        resp = client.patch(
            f"/api/incidents/{incident_id}/status",
            headers=h,
            json={"status": "Investigating"},
        )
        assert resp.status_code == 200
        resp = client.patch(
            f"/api/incidents/{incident_id}/status",
            headers=h,
            json={"status": "Resolved"},
        )
        assert resp.status_code == 200
        return incident_id

    def test_create_approve_search_lifecycle(self, client):
        token = register(client, email="sre@acme.example.com")
        h = auth_header(token)
        incident_id = self._setup(client, token)

        resp = client.post(
            "/api/knowledge",
            headers=h,
            json={"source_incident_id": incident_id},
        )
        assert resp.status_code == 201
        rec = resp.json()
        assert rec["status"] == "draft"
        record_id = rec["id"]

        resp = client.get("/api/knowledge", headers=h)
        assert resp.status_code == 200
        assert len(resp.json()) == 1

        # Enrich content so the embedding has enough signal for search
        resp = client.patch(
            f"/api/knowledge/{record_id}",
            headers=h,
            json={
                "summary": "Connection timeout errors in api-gateway production environment caused by downstream service failure",
                "root_cause": "Connection timeout in api-gateway production due to downstream failure",
                "resolution": "Increased connection timeout and added circuit breaker for api-gateway",
            },
        )
        assert resp.status_code == 200

        resp = client.post(f"/api/knowledge/{record_id}/approve", headers=h)
        assert resp.status_code == 200
        assert resp.json()["status"] == "approved"
        assert resp.json()["has_embedding"] is True

        resp = client.post(
            "/api/knowledge/search",
            headers=h,
            json={"query": "connection timeout api-gateway production environment"},
        )
        assert resp.status_code == 200
        results = resp.json()
        assert len(results) >= 1
        assert results[0]["record"]["id"] == record_id

        resp = client.post(f"/api/knowledge/{record_id}/retire", headers=h)
        assert resp.status_code == 200
        assert resp.json()["status"] == "retired"

        resp = client.post(
            "/api/knowledge/search",
            headers=h,
            json={"query": "connection timeout"},
        )
        assert resp.status_code == 200
        assert len(resp.json()) == 0

    def test_cannot_create_from_non_resolved(self, client):
        token = register(client, email="sre2@acme.example.com")
        h = auth_header(token)
        client.post(
            "/api/services",
            headers=h,
            json={"name": "payments", "environment": "production"},
        )
        resp = client.post(
            "/api/events",
            headers=h,
            json={
                "title": "Payment error",
                "service": "payments",
                "environment": "production",
            },
        )
        assert resp.status_code == 201
        incident_id = resp.json()["incident_id"]

        resp = client.post(
            "/api/knowledge",
            headers=h,
            json={"source_incident_id": incident_id},
        )
        assert resp.status_code == 409

    def test_duplicate_create_returns_existing(self, client):
        token = register(client, email="sre3@acme.example.com")
        h = auth_header(token)
        incident_id = self._setup(client, token)

        resp1 = client.post(
            "/api/knowledge", headers=h, json={"source_incident_id": incident_id}
        )
        resp2 = client.post(
            "/api/knowledge", headers=h, json={"source_incident_id": incident_id}
        )
        assert resp1.status_code == 201
        assert resp2.status_code == 201
        assert resp1.json()["id"] == resp2.json()["id"]

    def test_update_re_embeds_approved_record(self, client):
        token = register(client, email="sre4@acme.example.com")
        h = auth_header(token)
        incident_id = self._setup(client, token)

        resp = client.post(
            "/api/knowledge", headers=h, json={"source_incident_id": incident_id}
        )
        record_id = resp.json()["id"]
        client.post(f"/api/knowledge/{record_id}/approve", headers=h)

        resp = client.patch(
            f"/api/knowledge/{record_id}",
            headers=h,
            json={"root_cause": "upstream rate limit", "resolution": "add circuit breaker"},
        )
        assert resp.status_code == 200
        assert resp.json()["root_cause"] == "upstream rate limit"
        assert resp.json()["has_embedding"] is True
