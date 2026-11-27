"""Anomaly detection engine (FR-30, §4.5, §13.3).

Pure statistical processing — no LLM calls (SRS §6.8). Computes rolling
baseline event rates per (service, environment, category) bucket and flags
statistically unusual deviations using a configurable z-score threshold.

The minimum baseline window is enforced: anomaly detection only fires when
enough history exists to form a meaningful baseline (§4.5). Thresholds and
sensitivity are configurable (§13.3).
"""

from __future__ import annotations

import math
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.anomaly import (
    ANOMALY_DETECTED,
    CATEGORY_ERROR_RATE,
    CATEGORY_EVENT_RATE,
    Anomaly,
)
from app.models.event import Event
from app.models.service import Service
from app.logging_config import get_logger

logger = get_logger("incidentiq.anomaly")

# Minimum number of hourly data points required before we compute a baseline.
MIN_BASELINE_DATA_POINTS = 24  # at least 24 hours of history
# Default rolling window for the baseline (hours).
DEFAULT_BASELINE_WINDOW_HOURS = 168  # 7 days
# Default z-score threshold for flagging an anomaly.
DEFAULT_THRESHOLD = 2.0
# Score scaling: anomaly_score = min(100, z_score / max_z * 100)
MAX_Z_FOR_SCORE = 6.0


@dataclass(frozen=True)
class BaselineStats:
    """Baseline statistics for one (service, environment, category) bucket."""

    service_name: str
    environment: str | None
    mean: float
    stddev: float
    data_points: int
    window_hours: int


@dataclass(frozen=True)
class AnomalySignal:
    """A detected anomaly ready to be persisted."""

    service_name: str
    service_id: uuid.UUID | None
    environment: str | None
    category: str
    anomaly_score: float
    threshold: float
    baseline_mean: float
    baseline_stddev: float
    observed_value: float
    baseline_window_hours: int
    baseline_data_points: int
    description: str


def _compute_hourly_rates(
    db: Session,
    workspace_id: uuid.UUID,
    service_name: str,
    environment: str | None,
    since: datetime,
    until: datetime,
) -> list[float]:
    """Count events per hour for one (service, environment) bucket."""
    stmt = (
        select(
            func.date_trunc("hour", Event.occurred_at).label("hour"),
            func.count().label("cnt"),
        )
        .where(
            Event.workspace_id == workspace_id,
            Event.service_name == service_name,
            Event.occurred_at >= since,
            Event.occurred_at < until,
        )
        .group_by("hour")
        .order_by("hour")
    )
    if environment is not None:
        stmt = stmt.where(Event.environment == environment)

    rows = db.execute(stmt).all()
    hour_counts = {row.hour: row.cnt for row in rows}

    rates: list[float] = []
    current = since.replace(minute=0, second=0, microsecond=0)
    while current < until:
        rates.append(float(hour_counts.get(current, 0)))
        current += timedelta(hours=1)
    return rates


def compute_baseline(
    db: Session,
    workspace_id: uuid.UUID,
    service_name: str,
    environment: str | None,
    *,
    window_hours: int = DEFAULT_BASELINE_WINDOW_HOURS,
    current_hour_offset: int = 1,
) -> BaselineStats | None:
    """Compute baseline stats for one bucket, excluding the most recent hour(s)."""
    now = datetime.now(timezone.utc)
    until = now - timedelta(hours=current_hour_offset)
    since = until - timedelta(hours=window_hours)

    rates = _compute_hourly_rates(db, workspace_id, service_name, environment, since, until)
    if len(rates) < MIN_BASELINE_DATA_POINTS:
        return None

    mean = sum(rates) / len(rates)
    variance = sum((r - mean) ** 2 for r in rates) / len(rates)
    stddev = math.sqrt(variance)

    return BaselineStats(
        service_name=service_name,
        environment=environment,
        mean=mean,
        stddev=stddev,
        data_points=len(rates),
        window_hours=window_hours,
    )


def detect_anomaly(
    baseline: BaselineStats,
    observed_value: float,
    *,
    threshold: float = DEFAULT_THRESHOLD,
) -> AnomalySignal | None:
    """Check if the observed value is anomalous relative to the baseline.

    Uses a z-score approach: flag when (observed - mean) / stddev > threshold.
    When stddev is near zero (stable rate), any significant increase flags.
    """
    if baseline.stddev < 0.001:
        if observed_value <= baseline.mean + 1:
            return None
        z_score = min(MAX_Z_FOR_SCORE, observed_value - baseline.mean)
    else:
        z_score = (observed_value - baseline.mean) / baseline.stddev

    if z_score < threshold:
        return None

    anomaly_score = min(100.0, (z_score / MAX_Z_FOR_SCORE) * 100.0)
    anomaly_score = round(anomaly_score, 1)

    description = (
        f"Event rate for {baseline.service_name}"
        f"{f' ({baseline.environment})' if baseline.environment else ''} "
        f"is {observed_value:.1f}/hr vs baseline {baseline.mean:.1f}/hr "
        f"(z-score {z_score:.2f}, threshold {threshold})."
    )

    return AnomalySignal(
        service_name=baseline.service_name,
        service_id=None,
        environment=baseline.environment,
        category=CATEGORY_EVENT_RATE,
        anomaly_score=anomaly_score,
        threshold=threshold,
        baseline_mean=baseline.mean,
        baseline_stddev=baseline.stddev,
        observed_value=observed_value,
        baseline_window_hours=baseline.window_hours,
        baseline_data_points=baseline.data_points,
        description=description,
    )


def get_current_rate(
    db: Session,
    workspace_id: uuid.UUID,
    service_name: str,
    environment: str | None,
) -> float:
    """Count events in the most recent complete hour."""
    now = datetime.now(timezone.utc)
    hour_end = now.replace(minute=0, second=0, microsecond=0)
    hour_start = hour_end - timedelta(hours=1)

    stmt = (
        select(func.count())
        .select_from(Event)
        .where(
            Event.workspace_id == workspace_id,
            Event.service_name == service_name,
            Event.occurred_at >= hour_start,
            Event.occurred_at < hour_end,
        )
    )
    if environment is not None:
        stmt = stmt.where(Event.environment == environment)

    return float(db.scalar(stmt) or 0)


def run_detection(
    db: Session,
    workspace_id: uuid.UUID,
    *,
    threshold: float = DEFAULT_THRESHOLD,
    window_hours: int = DEFAULT_BASELINE_WINDOW_HOURS,
) -> list[Anomaly]:
    """Run anomaly detection across all services in a workspace (FR-30).

    Returns newly created Anomaly records for any detected anomalies.
    """
    # Get distinct (service_name, environment) buckets with recent events.
    cutoff = datetime.now(timezone.utc) - timedelta(hours=window_hours + 1)
    buckets = db.execute(
        select(Event.service_name, Event.environment)
        .where(
            Event.workspace_id == workspace_id,
            Event.occurred_at >= cutoff,
        )
        .distinct()
    ).all()

    service_lookup: dict[str, uuid.UUID] = {}
    services = db.scalars(
        select(Service).where(Service.workspace_id == workspace_id)
    ).all()
    for svc in services:
        key = f"{svc.name}|{svc.environment}"
        service_lookup[key] = svc.id

    new_anomalies: list[Anomaly] = []

    for service_name, environment in buckets:
        baseline = compute_baseline(
            db, workspace_id, service_name, environment,
            window_hours=window_hours,
        )
        if baseline is None:
            continue

        observed = get_current_rate(db, workspace_id, service_name, environment)
        signal = detect_anomaly(baseline, observed, threshold=threshold)
        if signal is None:
            continue

        svc_id = service_lookup.get(f"{service_name}|{environment}")

        anomaly = Anomaly(
            workspace_id=workspace_id,
            service_id=svc_id,
            service_name=service_name,
            environment=environment,
            category=signal.category,
            anomaly_score=signal.anomaly_score,
            threshold=signal.threshold,
            baseline_mean=signal.baseline_mean,
            baseline_stddev=signal.baseline_stddev,
            observed_value=signal.observed_value,
            baseline_window_hours=signal.baseline_window_hours,
            baseline_data_points=signal.baseline_data_points,
            status=ANOMALY_DETECTED,
            description=signal.description,
            detected_at=datetime.now(timezone.utc),
        )
        db.add(anomaly)
        new_anomalies.append(anomaly)
        logger.info(
            "Anomaly detected: %s (%s) score=%.1f",
            service_name, environment or "*", signal.anomaly_score,
        )

    if new_anomalies:
        db.commit()
        for a in new_anomalies:
            db.refresh(a)

    return new_anomalies
