"""Seed the database with realistic demo data (Phase 10, SRS §16).

Creates a workspace with services, events, incidents, investigations, and
agent tasks to give a live-looking dashboard for demos and presentations.
Run via:

    cd backend && python -m scripts.seed_demo

Requires a running PostgreSQL with migrations applied.
"""

from __future__ import annotations

import sys
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

# Ensure the app package is importable
sys.path.insert(0, ".")

from app.db import get_session
from app.models.base import Base
from app.db import get_engine
from app.models.workspace import Workspace, User, ROLE_OWNER
from app.models.service import Service
from app.models.event import Event
from app.models.incident import Incident
from app.models.investigation import (
    Investigation,
    AgentTask,
    Evidence,
    INV_COMPLETED,
    INV_RUNNING,
    TASK_SUCCEEDED,
    TASK_RUNNING,
)
from app.models.response import (
    ACTION_GITHUB_ISSUE,
    ActionLog,
    DECISION_PENDING,
    EXEC_PENDING,
    RemediationPlan,
)
from app.models.audit import AuditEvent
from app.security.passwords import hash_password

NOW = datetime.now(timezone.utc)


def _ts(hours_ago: float) -> datetime:
    return NOW - timedelta(hours=hours_ago)


SERVICES = [
    {"name": "checkout-api", "environment": "production", "description": "Order processing and checkout flow", "criticality": "critical"},
    {"name": "payments-worker", "environment": "production", "description": "Background payment processing", "criticality": "high"},
    {"name": "user-service", "environment": "production", "description": "User authentication and profiles", "criticality": "high"},
    {"name": "notification-svc", "environment": "production", "description": "Email and push notifications", "criticality": "medium"},
    {"name": "inventory-api", "environment": "production", "description": "Product inventory management", "criticality": "medium"},
    {"name": "api-gateway", "environment": "production", "description": "Edge proxy and rate limiting", "criticality": "critical"},
]

INCIDENTS = [
    {
        "title": "ConnectionPoolExhausted in checkout-api",
        "service": "checkout-api",
        "severity": "Critical",
        "status": "Investigating",
        "hours_ago": 2,
        "event_count": 47,
        "events": [
            {"title": "ConnectionPoolExhausted: max pool size reached", "level": "error", "error_type": "ConnectionPoolExhausted", "hours_ago": 2},
            {"title": "ConnectionPoolExhausted: max pool size reached", "level": "error", "error_type": "ConnectionPoolExhausted", "hours_ago": 1.8},
            {"title": "TimeoutError: request timed out after 30s", "level": "error", "error_type": "TimeoutError", "hours_ago": 1.5},
        ],
    },
    {
        "title": "PaymentGatewayTimeout in payments-worker",
        "service": "payments-worker",
        "severity": "High",
        "status": "Investigating",
        "hours_ago": 5,
        "event_count": 23,
        "events": [
            {"title": "PaymentGatewayTimeout: stripe API timed out", "level": "error", "error_type": "PaymentGatewayTimeout", "hours_ago": 5},
            {"title": "RetryExhausted: payment retry limit reached", "level": "error", "error_type": "RetryExhausted", "hours_ago": 4.5},
        ],
    },
    {
        "title": "OOM killed on user-service pod",
        "service": "user-service",
        "severity": "Critical",
        "status": "Mitigating",
        "hours_ago": 8,
        "event_count": 12,
        "events": [
            {"title": "RuntimeError: OOM killed", "level": "fatal", "error_type": "RuntimeError", "hours_ago": 8},
            {"title": "RuntimeError: OOM killed", "level": "fatal", "error_type": "RuntimeError", "hours_ago": 7},
        ],
    },
    {
        "title": "Rate limit exceeded on api-gateway",
        "service": "api-gateway",
        "severity": "Medium",
        "status": "Open",
        "hours_ago": 12,
        "event_count": 156,
        "events": [
            {"title": "RateLimitError: 429 Too Many Requests", "level": "warning", "error_type": "RateLimitError", "hours_ago": 12},
        ],
    },
    {
        "title": "NullPointerException in inventory-api",
        "service": "inventory-api",
        "severity": "Low",
        "status": "Resolved",
        "hours_ago": 48,
        "event_count": 3,
        "events": [
            {"title": "NullPointerException: inventory item not found", "level": "error", "error_type": "NullPointerException", "hours_ago": 48},
        ],
    },
    {
        "title": "SMTP connection refused for notification-svc",
        "service": "notification-svc",
        "severity": "Medium",
        "status": "Resolved",
        "hours_ago": 72,
        "event_count": 8,
        "events": [
            {"title": "SMTPConnectionError: connection refused", "level": "error", "error_type": "SMTPConnectionError", "hours_ago": 72},
        ],
    },
]

AGENT_TYPES = ["triage", "correlation", "rca", "remediation", "reporting"]


def seed(db: Session) -> None:
    # --- Workspace + user ---
    ws = Workspace(name="Acme SaaS")
    db.add(ws)
    db.flush()

    user = User(
        workspace_id=ws.id,
        email="demo@example.com",
        hashed_password=hash_password("demo1234!"),
        name="Demo Engineer",
        role=ROLE_OWNER,
    )
    db.add(user)
    db.flush()
    print(f"  Workspace: {ws.id}")
    print(f"  User: demo@example.com / demo1234!")

    # --- Services ---
    svc_map: dict[str, Service] = {}
    for s in SERVICES:
        svc = Service(
            workspace_id=ws.id,
            name=s["name"],
            environment=s["environment"],
            description=s["description"],
            criticality=s["criticality"],
        )
        db.add(svc)
        db.flush()
        svc_map[s["name"]] = svc
    print(f"  Services: {len(svc_map)}")

    # --- Dependencies ---
    from app.models.dependency import ServiceDependency
    deps = [
        ("checkout-api", "payments-worker"),
        ("checkout-api", "inventory-api"),
        ("checkout-api", "user-service"),
        ("api-gateway", "checkout-api"),
        ("api-gateway", "user-service"),
        ("notification-svc", "user-service"),
    ]
    for upstream, downstream in deps:
        if upstream in svc_map and downstream in svc_map:
            dep = ServiceDependency(
                workspace_id=ws.id,
                upstream_service_id=svc_map[upstream].id,
                downstream_service_id=svc_map[downstream].id,
                dependency_type="runtime",
            )
            db.add(dep)
    db.flush()
    print(f"  Dependencies: {len(deps)}")

    # --- Incidents, events, investigations ---
    inc_count = 0
    for inc_data in INCIDENTS:
        svc = svc_map.get(inc_data["service"])
        fp = f"{inc_data['service']}:{inc_data['events'][0]['error_type']}"
        gk = f"{inc_data['service']}:production:{fp}"

        inc = Incident(
            workspace_id=ws.id,
            service_id=svc.id if svc else None,
            title=inc_data["title"],
            severity=inc_data["severity"],
            status=inc_data["status"],
            service_name=inc_data["service"],
            environment="production",
            fingerprint=fp,
            grouping_key=gk,
            first_seen_at=_ts(inc_data["hours_ago"]),
            last_seen_at=_ts(inc_data["hours_ago"] * 0.5),
            event_count=inc_data["event_count"],
        )
        db.add(inc)
        db.flush()
        inc_count += 1

        # Events
        for ev in inc_data["events"]:
            event = Event(
                workspace_id=ws.id,
                incident_id=inc.id,
                service_id=svc.id if svc else None,
                source="sentry",
                event_type="error",
                title=ev["title"],
                level=ev["level"],
                service_name=inc_data["service"],
                environment="production",
                error_type=ev.get("error_type"),
                error_message=ev["title"],
                fingerprint=fp,
                grouping_key=gk,
                dedup_key=f"{gk}:{ev['hours_ago']}",
                occurred_at=_ts(ev["hours_ago"]),
            )
            db.add(event)
        db.flush()

        # Investigation (for active incidents)
        if inc_data["status"] not in ("Resolved", "Closed"):
            inv = Investigation(
                workspace_id=ws.id,
                incident_id=inc.id,
                run_number=1,
                status=INV_COMPLETED if inc_data["status"] in ("Mitigating", "Open") else INV_RUNNING,
                max_iterations=10,
                max_model_calls=20,
                max_tool_calls=30,
                max_duration_seconds=300,
            )
            db.add(inv)
            db.flush()

            # Agent tasks
            for i, agent_type in enumerate(AGENT_TYPES):
                task = AgentTask(
                    investigation_id=inv.id,
                    workspace_id=ws.id,
                    agent_type=agent_type,
                    status=TASK_SUCCEEDED,
                    worker_id="seed-worker",
                    started_at=_ts(inc_data["hours_ago"] - 0.1 * i),
                    completed_at=_ts(inc_data["hours_ago"] - 0.1 * (i + 1)),
                )
                db.add(task)
            db.flush()

            # Pending action for the most critical active incident
            if inc_data["severity"] == "Critical" and svc:
                action = ActionLog(
                    workspace_id=ws.id,
                    incident_id=inc.id,
                    investigation_id=inv.id,
                    action_type=ACTION_GITHUB_ISSUE,
                    action_details={
                        "repo_full_name": f"acme/{inc_data['service']}",
                        "title": f"[IncidentIQ] {inc_data['title']}",
                        "body": f"Auto-proposed by the Remediation Agent.\n\nSeverity: {inc_data['severity']}",
                    },
                    decision=DECISION_PENDING,
                    execution_outcome=EXEC_PENDING,
                )
                db.add(action)

    db.flush()
    print(f"  Incidents: {inc_count}")

    # --- Audit events ---
    audit = AuditEvent(
        workspace_id=ws.id,
        actor_kind="system",
        operation="seed.complete",
        target_type="workspace",
        target_id=ws.id,
        outcome="success",
        message="Demo data seeded successfully.",
    )
    db.add(audit)
    db.commit()
    print("  Seed complete.")


def main() -> None:
    print("Seeding demo data...")
    db = get_session()
    try:
        seed(db)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    main()
