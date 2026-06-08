from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.exceptions import (
    future_timestamp_error,
    invalid_time_range_error,
    metric_not_found,
    source_not_found,
    stale_timestamp_error,
)
from app.models import DataPoint, Metric, Source
from app.schemas import DataPointCreate, SkippedDetail


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def ensure_aware(ts: datetime) -> datetime:
    if ts.tzinfo is None:
        return ts.replace(tzinfo=timezone.utc)
    return ts.astimezone(timezone.utc)


def validate_time_range(from_ts: datetime, to_ts: datetime) -> tuple[datetime, datetime]:
    from_aware = ensure_aware(from_ts)
    to_aware = ensure_aware(to_ts)
    if from_aware > to_aware:
        raise invalid_time_range_error()
    return from_aware, to_aware


def get_source(db: Session, name: str) -> Source | None:
    return db.scalar(select(Source).where(Source.name == name))


def get_metric(db: Session, name: str) -> Metric | None:
    return db.scalar(select(Metric).where(Metric.name == name))


def resolve_source_metric(db: Session, source_name: str, metric_name: str) -> tuple[Source, Metric]:
    source = get_source(db, source_name)
    if source is None:
        raise source_not_found(source_name)
    metric = get_metric(db, metric_name)
    if metric is None:
        raise metric_not_found(metric_name)
    return source, metric


def validate_not_future(timestamp: datetime) -> datetime:
    ts = ensure_aware(timestamp)
    if ts > utc_now():
        raise future_timestamp_error()
    return ts


def get_last_timestamp(db: Session, source_id: int, metric_id: int) -> datetime | None:
    return db.scalar(
        select(func.max(DataPoint.timestamp)).where(
            DataPoint.source_id == source_id,
            DataPoint.metric_id == metric_id,
        )
    )


def validate_monotonic(db: Session, source_id: int, metric_id: int, timestamp: datetime) -> datetime:
    """Reject future and stale timestamps; equal timestamps are allowed (idempotent /check)."""
    ts = validate_not_future(timestamp)
    last_ts = get_last_timestamp(db, source_id, metric_id)
    if last_ts is not None and ts < ensure_aware(last_ts):
        raise stale_timestamp_error()
    return ts


def add_data_point(
    db: Session,
    source: Source,
    metric: Metric,
    value: float,
    timestamp: datetime,
) -> DataPoint:
    point = DataPoint(
        source_id=source.id,
        metric_id=metric.id,
        value=value,
        timestamp=ensure_aware(timestamp),
    )
    db.add(point)
    db.flush()
    db.refresh(point)
    return point


def upsert_data_point(
    db: Session,
    source: Source,
    metric: Metric,
    value: float,
    timestamp: datetime,
) -> DataPoint:
    """Insert or update a point by (source, metric, timestamp) for idempotent /check."""
    ts = ensure_aware(timestamp)
    existing = db.scalar(
        select(DataPoint).where(
            DataPoint.source_id == source.id,
            DataPoint.metric_id == metric.id,
            DataPoint.timestamp == ts,
        )
    )
    if existing is not None:
        existing.value = value
        db.flush()
        return existing
    return add_data_point(db, source, metric, value, ts)


def save_data_point(
    db: Session,
    source: Source,
    metric: Metric,
    value: float,
    timestamp: datetime,
    *,
    commit: bool = True,
) -> DataPoint:
    point = add_data_point(db, source, metric, value, timestamp)
    if commit:
        db.commit()
        db.refresh(point)
    return point


def ingest_single(db: Session, payload: DataPointCreate) -> DataPoint:
    source, metric = resolve_source_metric(db, payload.source, payload.metric)
    ts = validate_not_future(payload.timestamp)
    return save_data_point(db, source, metric, payload.value, ts)


def _validate_batch_point(
    db: Session, payload: DataPointCreate, index: int
) -> tuple[Source, Metric, float, datetime] | SkippedDetail:
    source = get_source(db, payload.source)
    if source is None:
        return SkippedDetail(
            index=index,
            reason="source_not_found",
            detail=f"source '{payload.source}' not found",
        )
    metric = get_metric(db, payload.metric)
    if metric is None:
        return SkippedDetail(
            index=index,
            reason="metric_not_found",
            detail=f"metric '{payload.metric}' not found",
        )
    ts = ensure_aware(payload.timestamp)
    if ts > utc_now():
        return SkippedDetail(
            index=index,
            reason="future_timestamp",
            detail="timestamp is in the future",
        )
    return source, metric, payload.value, ts


def ingest_batch(db: Session, points: list[DataPointCreate]) -> tuple[int, list[SkippedDetail]]:
    skipped: list[SkippedDetail] = []
    accepted = 0
    batch_keys: dict[tuple[int, int, datetime], DataPoint] = {}

    for index, payload in enumerate(points):
        result = _validate_batch_point(db, payload, index)
        if isinstance(result, SkippedDetail):
            skipped.append(result)
            continue
        source, metric, value, ts = result
        key = (source.id, metric.id, ts)
        if key in batch_keys:
            batch_keys[key].value = value
        else:
            existing = db.scalar(
                select(DataPoint).where(
                    DataPoint.source_id == source.id,
                    DataPoint.metric_id == metric.id,
                    DataPoint.timestamp == ts,
                )
            )
            if existing is not None:
                existing.value = value
                batch_keys[key] = existing
            else:
                point = DataPoint(
                    source_id=source.id,
                    metric_id=metric.id,
                    value=value,
                    timestamp=ts,
                )
                db.add(point)
                batch_keys[key] = point
        accepted += 1

    if accepted:
        db.commit()

    return accepted, skipped


def get_data_points(
    db: Session,
    source_name: str,
    metric_name: str,
    from_ts: datetime,
    to_ts: datetime,
) -> list[DataPoint]:
    source, metric = resolve_source_metric(db, source_name, metric_name)
    from_aware, to_aware = validate_time_range(from_ts, to_ts)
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
