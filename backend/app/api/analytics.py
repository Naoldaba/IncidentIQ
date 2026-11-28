"""Reliability analytics API (FR-31, §10).

Deterministic summaries of incident counts, severity, recurrence, service
distribution, event-rate trends, and resolution patterns. All data is
workspace-scoped (§12).
"""

from __future__ import annotations

from fastapi import APIRouter, Query

from app.api.deps import CurrentUser, DbSession
from app.analytics.service import compute_overview, compute_service_analytics
from app.schemas.analytics import (
    DailyTrendResponse,
    ReliabilityOverviewResponse,
    ServiceIncidentSummaryResponse,
    SeverityBreakdownResponse,
)

router = APIRouter(prefix="/api/analytics", tags=["analytics"])


def _overview_to_response(overview) -> ReliabilityOverviewResponse:
    return ReliabilityOverviewResponse(
        total_incidents=overview.total_incidents,
        open_incidents=overview.open_incidents,
        resolved_incidents=overview.resolved_incidents,
        severity_breakdown=SeverityBreakdownResponse(
            critical=overview.severity_breakdown.critical,
            high=overview.severity_breakdown.high,
            medium=overview.severity_breakdown.medium,
            low=overview.severity_breakdown.low,
        ),
        service_summaries=[
            ServiceIncidentSummaryResponse(
                service_name=s.service_name,
                total_incidents=s.total_incidents,
                open_incidents=s.open_incidents,
                severity_breakdown=SeverityBreakdownResponse(
                    critical=s.severity_breakdown.critical,
                    high=s.severity_breakdown.high,
                    medium=s.severity_breakdown.medium,
                    low=s.severity_breakdown.low,
                ),
                avg_resolution_hours=s.avg_resolution_hours,
                recurrence_count=s.recurrence_count,
            )
            for s in overview.service_summaries
        ],
        daily_trend=[
            DailyTrendResponse(
                date=d.date,
                total=d.total,
                critical=d.critical,
                high=d.high,
                medium=d.medium,
                low=d.low,
            )
            for d in overview.daily_trend
        ],
        active_anomaly_count=overview.active_anomaly_count,
        mttr_hours=overview.mttr_hours,
        mttd_hours=overview.mttd_hours,
        investigated_count=overview.investigated_count,
        investigation_rate=overview.investigation_rate,
    )


@router.get("/overview", response_model=ReliabilityOverviewResponse)
def reliability_overview(
    current_user: CurrentUser,
    db: DbSession,
    days: int = Query(default=30, ge=1, le=365),
) -> ReliabilityOverviewResponse:
    """Reliability analytics overview for the workspace (FR-31, §10)."""
    overview = compute_overview(db, current_user.workspace_id, days=days)
    return _overview_to_response(overview)


@router.get(
    "/services/{service_name}",
    response_model=ServiceIncidentSummaryResponse | None,
)
def service_analytics(
    service_name: str,
    current_user: CurrentUser,
    db: DbSession,
    days: int = Query(default=30, ge=1, le=365),
) -> ServiceIncidentSummaryResponse | None:
    """Analytics for a single service (FR-31)."""
    summary = compute_service_analytics(
        db, current_user.workspace_id, service_name, days=days,
    )
    if summary is None:
        return None
    return ServiceIncidentSummaryResponse(
        service_name=summary.service_name,
        total_incidents=summary.total_incidents,
        open_incidents=summary.open_incidents,
        severity_breakdown=SeverityBreakdownResponse(
            critical=summary.severity_breakdown.critical,
            high=summary.severity_breakdown.high,
            medium=summary.severity_breakdown.medium,
            low=summary.severity_breakdown.low,
        ),
        avg_resolution_hours=summary.avg_resolution_hours,
        recurrence_count=summary.recurrence_count,
    )
