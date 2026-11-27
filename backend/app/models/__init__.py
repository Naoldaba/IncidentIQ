"""SQLAlchemy ORM models (SRS §9.1).

PostgreSQL is authoritative for all domain and investigation state. Models are
kept dialect-portable (``sa.Uuid``, ``sa.JSON``) so the same definitions back the
Postgres deployment and the in-memory SQLite used by the unit tests.

Phase 1 introduces the foundation entities: ``Workspace``, ``User``, ``Service``,
``ServiceDependency``, and ``Integration``. Phase 2 adds the event/incident core:
``RawPayload``, ``Event``, and ``Incident``. Phase 3 adds the orchestration core:
``Investigation``, ``AgentTask``, ``Evidence``, and ``AuditEvent``. Later phases
add risk assessments, remediation plans, and knowledge records.

Importing this package registers every model on ``Base.metadata`` so Alembic and
``create_all`` see the full schema.
"""

from __future__ import annotations

from app.models.alert_signal import AlertSignal
from app.models.anomaly import Anomaly
from app.models.audit import AuditEvent
from app.models.base import Base
from app.models.event import Event, RawPayload
from app.models.feedback import FeedbackRecord
from app.models.findings import ChangeReference, Hypothesis, IncidentRelation
from app.models.incident import Incident
from app.models.integration import Integration
from app.models.investigation import AgentTask, Evidence, Investigation
from app.models.knowledge import KnowledgeRecord
from app.models.notification import Notification
from app.models.response import ActionLog, IncidentNote, RemediationPlan
from app.models.risk import RiskAssessment
from app.models.service import Service, ServiceDependency
from app.models.workspace import User, Workspace

__all__ = [
    "Base",
    "Workspace",
    "User",
    "Service",
    "ServiceDependency",
    "Integration",
    "RawPayload",
    "Event",
    "Incident",
    "Investigation",
    "AgentTask",
    "Evidence",
    "AuditEvent",
    "IncidentRelation",
    "ChangeReference",
    "Hypothesis",
    "KnowledgeRecord",
    "RiskAssessment",
    "RemediationPlan",
    "ActionLog",
    "IncidentNote",
    "Notification",
    "AlertSignal",
    "Anomaly",
    "FeedbackRecord",
]
