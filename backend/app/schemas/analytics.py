"""Phase 9 reliability analytics schemas (FR-31, §10)."""

from __future__ import annotations

from pydantic import BaseModel


class SeverityBreakdownResponse(BaseModel):
    critical: int = 0
    high: int = 0
    medium: int = 0
    low: int = 0


class ServiceIncidentSummaryResponse(BaseModel):
    service_name: str
    total_incidents: int
    open_incidents: int
    severity_breakdown: SeverityBreakdownResponse
    avg_resolution_hours: float | None
    recurrence_count: int


class DailyTrendResponse(BaseModel):
    date: str
    total: int
    critical: int
    high: int
    medium: int
    low: int


class ReliabilityOverviewResponse(BaseModel):
    total_incidents: int
    open_incidents: int
    resolved_incidents: int
    severity_breakdown: SeverityBreakdownResponse
    service_summaries: list[ServiceIncidentSummaryResponse]
    daily_trend: list[DailyTrendResponse]
    active_anomaly_count: int
    mttr_hours: float | None
    mttd_hours: float | None
    investigated_count: int = 0
    investigation_rate: float | None = None
