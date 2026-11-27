"""Seed the knowledge base with sample historical incidents (SRS §16).

Provides a representative dataset for demonstrating Historical Intelligence
Agent retrieval (FR-21, AC-10). Run via:

    python -m app.knowledge.seed

Each record is auto-approved and embedded so the knowledge base is immediately
usable for semantic search and agent retrieval.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.db import SessionLocal
from app.knowledge.embeddings import embed_text
from app.models.knowledge import KR_APPROVED, KnowledgeRecord

SEED_RECORDS = [
    {
        "title": "API gateway connection pool exhaustion",
        "summary": (
            "High volume of requests caused the connection pool to exhaust. "
            "New requests were rejected with 503 errors. The pool size was "
            "insufficient for the spike in traffic during a marketing campaign."
        ),
        "root_cause": "Connection pool max_size was set to 50, insufficient for 10x traffic spike.",
        "resolution": (
            "Increased pool max_size to 200, added connection pool monitoring alert, "
            "and implemented graceful backpressure with 429 status codes."
        ),
        "lessons_learned": (
            "Connection pool limits should be validated against projected peak traffic. "
            "Monitoring should alert before exhaustion, not after."
        ),
        "service_name": "api-gateway",
        "environment": "production",
        "severity": "critical",
        "incident_type": "availability",
        "tags": ["connection-pool", "traffic-spike", "503"],
    },
    {
        "title": "Payment service timeout cascade",
        "summary": (
            "Slow responses from the payment provider caused timeouts in the "
            "checkout service. Retries amplified the load, leading to cascading "
            "failures across the checkout, inventory, and notification services."
        ),
        "root_cause": "Payment provider degradation combined with aggressive retry policy (5 retries, no backoff).",
        "resolution": (
            "Added exponential backoff to payment retries, circuit breaker with "
            "50% error threshold, and a fallback payment queue for deferred processing."
        ),
        "lessons_learned": (
            "Unbounded retries without backoff turn a single slow dependency into "
            "a system-wide outage. Circuit breakers should be standard for all "
            "external service calls."
        ),
        "service_name": "payments",
        "environment": "production",
        "severity": "critical",
        "incident_type": "cascading_failure",
        "tags": ["timeout", "cascade", "circuit-breaker", "retries"],
    },
    {
        "title": "Database migration deadlock during deploy",
        "summary": (
            "A schema migration acquired an exclusive lock on the users table "
            "during peak hours, blocking all read/write queries for 4 minutes. "
            "Login and registration were completely unavailable."
        ),
        "root_cause": "ALTER TABLE with NOT NULL column addition required full table lock on 2M-row table.",
        "resolution": (
            "Rolled back migration, re-implemented using a three-step approach: "
            "add nullable column, backfill in batches, then add NOT NULL constraint. "
            "Added migration runbook requiring off-peak scheduling for DDL changes."
        ),
        "lessons_learned": (
            "Schema migrations on large tables must use online DDL techniques. "
            "All migrations should be tested against production-sized data before deploy."
        ),
        "service_name": "user-service",
        "environment": "production",
        "severity": "high",
        "incident_type": "deployment",
        "tags": ["migration", "deadlock", "database", "deploy"],
    },
    {
        "title": "Memory leak in notification worker",
        "summary": (
            "The notification worker process leaked memory over 48 hours, "
            "eventually triggering OOM kills. Email and Slack notifications "
            "were delayed by up to 30 minutes during the period."
        ),
        "root_cause": "Unclosed HTTP connections in the Slack SDK client accumulated in a global list.",
        "resolution": (
            "Updated Slack SDK to latest version with connection pooling fix, "
            "added explicit connection cleanup in the worker loop, and set up "
            "memory usage alerts at 80% threshold."
        ),
        "lessons_learned": (
            "Long-running workers need memory monitoring with proactive alerts. "
            "HTTP client lifecycle should be managed with context managers."
        ),
        "service_name": "notification-worker",
        "environment": "production",
        "severity": "medium",
        "incident_type": "performance",
        "tags": ["memory-leak", "oom", "slack", "worker"],
    },
    {
        "title": "Rate limit breach on Sentry API",
        "summary": (
            "A sudden spike in error events caused the Sentry API rate limit "
            "to be hit. Event ingestion continued but enrichment data (issue "
            "details, stack traces) was unavailable for 2 hours."
        ),
        "root_cause": "Burst of 10k+ events in 5 minutes exceeded the Sentry org rate limit of 5k/min.",
        "resolution": (
            "Implemented rate-limit-aware retry with exponential backoff, "
            "added request queuing with bounded concurrency (10 concurrent), "
            "and added rate limit headroom monitoring."
        ),
        "lessons_learned": (
            "External API integrations must handle rate limits gracefully. "
            "Event data should be preserved even when enrichment is temporarily unavailable."
        ),
        "service_name": "event-intake",
        "environment": "production",
        "severity": "medium",
        "incident_type": "integration",
        "tags": ["rate-limit", "sentry", "api", "enrichment"],
    },
    {
        "title": "TLS certificate expiration on internal service mesh",
        "summary": (
            "Internal mTLS certificates expired, causing all inter-service "
            "communication to fail. The monitoring system detected the outage "
            "within 2 minutes but recovery took 45 minutes."
        ),
        "root_cause": "Certificate auto-renewal job had been silently failing for 2 weeks due to permissions change.",
        "resolution": (
            "Manually renewed certificates, fixed renewal job permissions, "
            "added certificate expiry monitoring with 30-day and 7-day alerts, "
            "and added renewal job success/failure alerting."
        ),
        "lessons_learned": (
            "Silent failures in certificate renewal are a high-risk blind spot. "
            "Certificate expiry should be monitored independently of the renewal process."
        ),
        "service_name": "service-mesh",
        "environment": "production",
        "severity": "critical",
        "incident_type": "configuration",
        "tags": ["tls", "certificate", "mtls", "expiration"],
    },
    {
        "title": "Redis cluster split-brain after network partition",
        "summary": (
            "A brief network partition caused the Redis Sentinel cluster to "
            "promote a replica to primary. When connectivity restored, two "
            "primaries existed, causing data inconsistency in session storage."
        ),
        "root_cause": "Sentinel quorum was set to 1 (minimum), allowing premature failover on transient partition.",
        "resolution": (
            "Increased Sentinel quorum to 2, added WAIT command for critical "
            "writes, implemented session validation on read to detect stale data, "
            "and added cluster health monitoring."
        ),
        "lessons_learned": (
            "Redis Sentinel quorum should be set to majority of nodes. "
            "Applications must handle split-brain scenarios in distributed caches."
        ),
        "service_name": "session-store",
        "environment": "production",
        "severity": "high",
        "incident_type": "data_integrity",
        "tags": ["redis", "split-brain", "sentinel", "network-partition"],
    },
    {
        "title": "Disk space exhaustion from unrotated application logs",
        "summary": (
            "Application logs filled the root partition on 3 of 5 API servers. "
            "New requests failed with 500 errors due to inability to write "
            "temporary files. The issue was detected by health checks after "
            "10 minutes of degraded service."
        ),
        "root_cause": "Log rotation configuration was missing after server rebuild. Logs grew to 50GB over 2 weeks.",
        "resolution": (
            "Freed disk space, restored logrotate configuration, added disk "
            "usage alerts at 80% and 90%, and added logrotate config to the "
            "server provisioning template."
        ),
        "lessons_learned": (
            "Server provisioning must include logging configuration. "
            "Disk usage monitoring should cover all mounted volumes."
        ),
        "service_name": "api-gateway",
        "environment": "production",
        "severity": "high",
        "incident_type": "infrastructure",
        "tags": ["disk-space", "logs", "logrotate", "infrastructure"],
    },
]


def seed_knowledge(db: Session, workspace_id: uuid.UUID) -> list[KnowledgeRecord]:
    """Insert and approve sample knowledge records. Returns the created records."""
    records = []
    base_time = datetime.now(timezone.utc) - timedelta(days=90)

    for i, data in enumerate(SEED_RECORDS):
        resolved_at = base_time + timedelta(days=i * 10)
        incident_id = uuid.uuid4()

        rec = KnowledgeRecord(
            workspace_id=workspace_id,
            source_incident_id=incident_id,
            status=KR_APPROVED,
            title=data["title"],
            summary=data["summary"],
            root_cause=data.get("root_cause"),
            resolution=data.get("resolution"),
            lessons_learned=data.get("lessons_learned"),
            service_name=data["service_name"],
            environment=data.get("environment", "production"),
            severity=data["severity"],
            incident_type=data.get("incident_type"),
            tags=data.get("tags"),
            embedding=None,  # generated after add
            approved_at=resolved_at + timedelta(days=1),
            source_resolved_at=resolved_at,
            source_event_count=5 + i * 3,
        )
        db.add(rec)
        db.flush()
        from app.knowledge.service import _build_embedding_text
        rec.embedding = embed_text(_build_embedding_text(rec))
        records.append(rec)

    db.commit()
    return records


if __name__ == "__main__":
    from sqlalchemy import select as sa_select

    from app.models.workspace import Workspace

    db = SessionLocal()
    try:
        ws = db.scalar(sa_select(Workspace).limit(1))
        if ws is None:
            print("No workspace found. Register a user first.")
            raise SystemExit(1)
        existing = db.scalar(
            sa_select(KnowledgeRecord).where(
                KnowledgeRecord.workspace_id == ws.id
            ).limit(1)
        )
        if existing:
            print(f"Knowledge records already exist in workspace '{ws.name}'. Skipping.")
        else:
            records = seed_knowledge(db, ws.id)
            print(f"Seeded {len(records)} knowledge records in workspace '{ws.name}'.")
    finally:
        db.close()
