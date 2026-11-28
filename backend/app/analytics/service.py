"""Reliability analytics computations (FR-31).

All analytics are deterministic SQL aggregations — no LLM calls (§6.8).
Produces summary data for the reliability analytics screen (§10).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select, case
from sqlalchemy.orm import Session

from app.models.anomaly import Anomaly, ANOMALY_DETECTED
from app.models.incident import (
    Incident,
    SEVERITY_CRITICAL,
    SEVERITY_HIGH,
    SEVERITY_LOW,
    SEVERITY_MEDIUM,
    STATUS_CLOSED,
    STATUS_RESOLVED,
)
from app.models.investigation import Investigation


@dataclass(frozen=True)
class SeverityBreakdown:
    critical: int = 0
    high: int = 0
    medium: int = 0
    low: int = 0


@dataclass(frozen=True)
class ServiceIncidentSummary:
    service_name: str
    total_incidents: int
    open_incidents: int
    severity_breakdown: SeverityBreakdown
    avg_resolution_hours: float | None
    recurrence_count: int


@dataclass(frozen=True)
class DailyTrend:
    date: str  # ISO date
    total: int
    critical: int
    high: int
    medium: int
    low: int


@dataclass(frozen=True)
class ResolutionPattern:
    service_name: str
    avg_resolution_hours: float
    median_resolution_hours: float | None
    incident_count: int


@dataclass
class ReliabilityOverview:
    total_incidents: int = 0
    open_incidents: int = 0
    resolved_incidents: int = 0
    severity_breakdown: SeverityBreakdown = field(default_factory=SeverityBreakdown)
    service_summaries: list[ServiceIncidentSummary] = field(default_factory=list)
    daily_trend: list[DailyTrend] = field(default_factory=list)
    resolution_patterns: list[ResolutionPattern] = field(default_factory=list)
    active_anomaly_count: int = 0
    mttr_hours: float | None = None
    mttd_hours: float | None = None
    investigated_count: int = 0
    investigation_rate: float | None = None


def _severity_breakdown(db: Session, workspace_id: uuid.UUID, stmt) -> SeverityBreakdown:
    rows = db.execute(
        select(
            Incident.severity,
            func.count().label("cnt"),
        )
        .where(Incident.workspace_id == workspace_id)
        .where(stmt)
        .group_by(Incident.severity)
    ).all()
    counts = {row.severity: row.cnt for row in rows}
    return SeverityBreakdown(
        critical=counts.get(SEVERITY_CRITICAL, 0),
        high=counts.get(SEVERITY_HIGH, 0),
        medium=counts.get(SEVERITY_MEDIUM, 0),
        low=counts.get(SEVERITY_LOW, 0),
    )


def compute_overview(
    db: Session,
    workspace_id: uuid.UUID,
    *,
    days: int = 30,
) -> ReliabilityOverview:
    """Compute the reliability analytics overview for a workspace (FR-31)."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)

    # Total and open counts.
    total = db.scalar(
        select(func.count())
        .select_from(Incident)
        .where(
            Incident.workspace_id == workspace_id,
            Incident.created_at >= cutoff,
        )
    ) or 0

    terminal = frozenset({STATUS_RESOLVED, STATUS_CLOSED})
    open_count = db.scalar(
        select(func.count())
        .select_from(Incident)
        .where(
            Incident.workspace_id == workspace_id,
            Incident.created_at >= cutoff,
            Incident.status.not_in(terminal),
        )
    ) or 0

    resolved_count = db.scalar(
        select(func.count())
        .select_from(Incident)
        .where(
            Incident.workspace_id == workspace_id,
            Incident.created_at >= cutoff,
            Incident.status.in_(terminal),
        )
    ) or 0

    sev_breakdown = _severity_breakdown(
        db, workspace_id, Incident.created_at >= cutoff,
    )

    # Per-service summaries.
    svc_rows = db.execute(
        select(
            Incident.service_name,
            func.count().label("total"),
            func.sum(
                case(
                    (Incident.status.not_in(terminal), 1),
                    else_=0,
                )
            ).label("open_count"),
            func.sum(case((Incident.severity == SEVERITY_CRITICAL, 1), else_=0)).label("n_crit"),
            func.sum(case((Incident.severity == SEVERITY_HIGH, 1), else_=0)).label("n_high"),
            func.sum(case((Incident.severity == SEVERITY_MEDIUM, 1), else_=0)).label("n_med"),
            func.sum(case((Incident.severity == SEVERITY_LOW, 1), else_=0)).label("n_low"),
        )
        .where(
            Incident.workspace_id == workspace_id,
            Incident.created_at >= cutoff,
        )
        .group_by(Incident.service_name)
        .order_by(func.count().desc())
        .limit(20)
    ).all()

    service_summaries: list[ServiceIncidentSummary] = []
    for row in svc_rows:
        # Recurrence: same service_name appearing > 1 time.
        recurrence = max(0, row.total - 1)
        service_summaries.append(
            ServiceIncidentSummary(
                service_name=row.service_name,
                total_incidents=row.total,
                open_incidents=row.open_count or 0,
                severity_breakdown=SeverityBreakdown(
                    critical=row.n_crit or 0,
                    high=row.n_high or 0,
                    medium=row.n_med or 0,
                    low=row.n_low or 0,
                ),
                avg_resolution_hours=None,
                recurrence_count=recurrence,
            )
        )

    # Daily trend (last N days).
    daily_trend: list[DailyTrend] = []
    for i in range(days):
        day_start = (datetime.now(timezone.utc) - timedelta(days=days - 1 - i)).replace(
            hour=0, minute=0, second=0, microsecond=0,
        )
        day_end = day_start + timedelta(days=1)
        day_rows = db.execute(
            select(
                Incident.severity,
                func.count().label("cnt"),
            )
            .where(
                Incident.workspace_id == workspace_id,
                Incident.first_seen_at >= day_start,
                Incident.first_seen_at < day_end,
            )
            .group_by(Incident.severity)
        ).all()
        day_counts = {r.severity: r.cnt for r in day_rows}
        c = day_counts.get(SEVERITY_CRITICAL, 0)
        h = day_counts.get(SEVERITY_HIGH, 0)
        m = day_counts.get(SEVERITY_MEDIUM, 0)
        lo = day_counts.get(SEVERITY_LOW, 0)
        daily_trend.append(
            DailyTrend(
                date=day_start.strftime("%Y-%m-%d"),
                total=c + h + m + lo,
                critical=c,
                high=h,
                medium=m,
                low=lo,
            )
        )

    # MTTR for resolved incidents.
    mttr = _compute_mttr(db, workspace_id, cutoff)

    # Active anomalies.
    anomaly_count = db.scalar(
        select(func.count())
        .select_from(Anomaly)
        .where(
            Anomaly.workspace_id == workspace_id,
            Anomaly.status == ANOMALY_DETECTED,
        )
    ) or 0

    # Investigation rate: incidents with at least one investigation.
    investigated = db.scalar(
        select(func.count(func.distinct(Investigation.incident_id)))
        .where(
            Investigation.workspace_id == workspace_id,
            Investigation.created_at >= cutoff,
        )
    ) or 0
    inv_rate = round(investigated / total * 100, 1) if total > 0 else None

    return ReliabilityOverview(
        total_incidents=total,
        open_incidents=open_count,
        resolved_incidents=resolved_count,
        severity_breakdown=sev_breakdown,
        service_summaries=service_summaries,
        daily_trend=daily_trend,
        active_anomaly_count=anomaly_count,
        mttr_hours=mttr,
        investigated_count=investigated,
        investigation_rate=inv_rate,
    )


def _compute_mttr(
    db: Session, workspace_id: uuid.UUID, since: datetime,
) -> float | None:
    """Mean time to resolve (hours) for resolved incidents since cutoff."""
    terminal = frozenset({STATUS_RESOLVED, STATUS_CLOSED})
    resolved = db.scalars(
        select(Incident)
        .where(
            Incident.workspace_id == workspace_id,
            Incident.created_at >= since,
            Incident.status.in_(terminal),
        )
    ).all()
    if not resolved:
        return None

    durations: list[float] = []
    for inc in resolved:
        if inc.first_seen_at and inc.updated_at:
            first = inc.first_seen_at
            updated = inc.updated_at
            if first.tzinfo is None:
                first = first.replace(tzinfo=timezone.utc)
            if updated.tzinfo is None:
                updated = updated.replace(tzinfo=timezone.utc)
            delta = (updated - first).total_seconds() / 3600
            if delta >= 0:
                durations.append(delta)

    if not durations:
        return None
    return round(sum(durations) / len(durations), 2)


def compute_service_analytics(
    db: Session,
    workspace_id: uuid.UUID,
    service_name: str,
    *,
    days: int = 30,
) -> ServiceIncidentSummary | None:
    """Compute analytics for a single service (FR-31)."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    terminal = frozenset({STATUS_RESOLVED, STATUS_CLOSED})

    total = db.scalar(
        select(func.count())
        .select_from(Incident)
        .where(
            Incident.workspace_id == workspace_id,
            Incident.service_name == service_name,
            Incident.created_at >= cutoff,
        )
    ) or 0
    if total == 0:
        return None

    open_count = db.scalar(
        select(func.count())
        .select_from(Incident)
        .where(
            Incident.workspace_id == workspace_id,
            Incident.service_name == service_name,
            Incident.created_at >= cutoff,
            Incident.status.not_in(terminal),
        )
    ) or 0

    sev_rows = db.execute(
        select(Incident.severity, func.count().label("cnt"))
        .where(
            Incident.workspace_id == workspace_id,
            Incident.service_name == service_name,
            Incident.created_at >= cutoff,
        )
        .group_by(Incident.severity)
    ).all()
    sev = {r.severity: r.cnt for r in sev_rows}

    return ServiceIncidentSummary(
        service_name=service_name,
        total_incidents=total,
        open_incidents=open_count,
        severity_breakdown=SeverityBreakdown(
            critical=sev.get(SEVERITY_CRITICAL, 0),
            high=sev.get(SEVERITY_HIGH, 0),
            medium=sev.get(SEVERITY_MEDIUM, 0),
            low=sev.get(SEVERITY_LOW, 0),
        ),
        avg_resolution_hours=None,
        recurrence_count=max(0, total - 1),
    )
