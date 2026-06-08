import re
from datetime import datetime, timedelta, timezone
from typing import Literal

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.exceptions import AppHTTPException, metric_not_found, source_not_found
from app.models import DataPoint, Metric, Source
from app.schemas import BucketSummary, CorrelationResponse
from app.services.ingestion import ensure_aware, get_metric, get_source, resolve_source_metric, validate_time_range


BUCKET_PATTERN = re.compile(r"^(\d+)(m|h|d)$")

BUCKET_CANDIDATES: list[tuple[str, timedelta]] = [
    ("1m", timedelta(minutes=1)),
    ("2m", timedelta(minutes=2)),
    ("5m", timedelta(minutes=5)),
    ("10m", timedelta(minutes=10)),
    ("15m", timedelta(minutes=15)),
    ("30m", timedelta(minutes=30)),
    ("1h", timedelta(hours=1)),
    ("2h", timedelta(hours=2)),
    ("4h", timedelta(hours=4)),
    ("6h", timedelta(hours=6)),
    ("12h", timedelta(hours=12)),
    ("1d", timedelta(days=1)),
]


def parse_bucket(bucket: str) -> timedelta:
    match = BUCKET_PATTERN.match(bucket)
    if not match:
        raise AppHTTPException(400, f"invalid bucket format: {bucket}", "invalid_bucket")
    amount, unit = int(match.group(1)), match.group(2)
    if amount < 1:
        raise AppHTTPException(400, f"invalid bucket format: {bucket}", "invalid_bucket")
    if unit == "m":
        return timedelta(minutes=amount)
    if unit == "h":
        return timedelta(hours=amount)
    return timedelta(days=amount)


def auto_bucket(from_ts: datetime, to_ts: datetime, target_buckets: int = 100) -> str:
    if target_buckets < 1:
        raise AppHTTPException(400, "target_buckets must be >= 1", "invalid_target_buckets")
    from_aware = ensure_aware(from_ts)
    to_aware = ensure_aware(to_ts)
    range_sec = (to_aware - from_aware).total_seconds()
    if range_sec <= 0:
        raise AppHTTPException(400, "from must be <= to", "invalid_time_range")

    best_label = BUCKET_CANDIDATES[0][0]
    best_delta = BUCKET_CANDIDATES[0][1]
    best_distance = float("inf")

    for label, delta in BUCKET_CANDIDATES:
        bucket_sec = delta.total_seconds()
        pair_count = int(range_sec // bucket_sec)
        distance = abs(pair_count - target_buckets)
        if distance < best_distance or (distance == best_distance and delta < best_delta):
            best_distance = distance
            best_label = label
            best_delta = delta

    return best_label


def floor_timestamp(ts: datetime, delta: timedelta) -> datetime:
    ts = ensure_aware(ts)
    epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)
    seconds = (ts - epoch).total_seconds()
    bucket_seconds = delta.total_seconds()
    floored = int(seconds // bucket_seconds) * bucket_seconds
    return epoch + timedelta(seconds=floored)


def _fetch_points(
    db: Session,
    source: Source,
    metric: Metric,
    from_aware: datetime,
    to_aware: datetime,
) -> list[DataPoint]:
    return list(
        db.scalars(
            select(DataPoint)
            .where(
                DataPoint.source_id == source.id,
                DataPoint.metric_id == metric.id,
                DataPoint.timestamp >= from_aware,
                DataPoint.timestamp <= to_aware,
            )
            .order_by(DataPoint.timestamp.asc())
        ).all()
    )


def _exact_series(points: list[DataPoint]) -> dict[datetime, float]:
    return {p.timestamp: p.value for p in points}


def _bucket_averages(points: list[DataPoint], delta: timedelta) -> dict[datetime, float]:
    buckets: dict[datetime, list[float]] = {}
    for point in points:
        key = floor_timestamp(point.timestamp, delta)
        buckets.setdefault(key, []).append(point.value)
    return {bucket_ts: float(np.mean(values)) for bucket_ts, values in buckets.items()}


def _pearson_correlation(
    series_a: dict[datetime, float],
    series_b: dict[datetime, float],
) -> tuple[float | None, int, Literal["insufficient_pairs", "zero_variance"] | None]:
    common_ts = set(series_a.keys()) & set(series_b.keys())
    paired_points = len(common_ts)
    if paired_points < 2:
        return None, paired_points, "insufficient_pairs"

    xs = np.array([series_a[ts] for ts in sorted(common_ts)])
    ys = np.array([series_b[ts] for ts in sorted(common_ts)])
    if np.std(xs) == 0 or np.std(ys) == 0:
        return None, paired_points, "zero_variance"

    return float(np.corrcoef(xs, ys)[0, 1]), paired_points, None


def compute_summary(
    db: Session,
    source_name: str,
    metric_name: str,
    from_ts: datetime,
    to_ts: datetime,
    bucket: str,
) -> list[BucketSummary]:
    source, metric = resolve_source_metric(db, source_name, metric_name)
    delta = parse_bucket(bucket)
    from_aware, to_aware = validate_time_range(from_ts, to_ts)

    points = _fetch_points(db, source, metric, from_aware, to_aware)

    buckets: dict[datetime, list[float]] = {}
    for point in points:
        key = floor_timestamp(point.timestamp, delta)
        buckets.setdefault(key, []).append(point.value)

    result: list[BucketSummary] = []
    for bucket_ts in sorted(buckets.keys()):
        values = buckets[bucket_ts]
        arr = np.array(values)
        result.append(
            BucketSummary(
                bucket=bucket_ts,
                min=float(np.min(arr)),
                max=float(np.max(arr)),
                avg=float(np.mean(arr)),
                count=len(values),
                p95=float(np.percentile(arr, 95)),
            )
        )
    return result


def compute_correlation(
    db: Session,
    source_name: str,
    metric_names: list[str],
    from_ts: datetime,
    to_ts: datetime,
    *,
    alignment: Literal["exact", "bucket"] = "exact",
    bucket: str | None = None,
    target_buckets: int = 100,
) -> CorrelationResponse:
    if len(metric_names) != 2:
        raise AppHTTPException(
            400,
            "exactly two metrics are required",
            "invalid_metrics_count",
        )

    source = get_source(db, source_name)
    if source is None:
        raise source_not_found(source_name)

    metrics: list[Metric] = []
    for name in metric_names:
        metric = get_metric(db, name)
        if metric is None:
            raise metric_not_found(name)
        metrics.append(metric)

    from_aware, to_aware = validate_time_range(from_ts, to_ts)

    points_by_metric = [_fetch_points(db, source, metric, from_aware, to_aware) for metric in metrics]

    resolved_bucket: str | None = None
    resolved_target_buckets: int | None = None

    if alignment == "exact":
        series = [_exact_series(points) for points in points_by_metric]
    else:
        if bucket is not None:
            resolved_bucket = bucket
        else:
            resolved_bucket = auto_bucket(from_aware, to_aware, target_buckets)
            resolved_target_buckets = target_buckets
        delta = parse_bucket(resolved_bucket)
        series = [_bucket_averages(points, delta) for points in points_by_metric]

    correlation, paired_points, reason = _pearson_correlation(series[0], series[1])

    return CorrelationResponse(
        source=source_name,
        metrics=metric_names,
        **{"from": from_aware, "to": to_aware},
        correlation=correlation,
        alignment=alignment,
        paired_points=paired_points,
        reason=reason,
        bucket=resolved_bucket,
        target_buckets=resolved_target_buckets,
    )
