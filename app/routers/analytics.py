from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas import BucketSummary, CorrelationResponse
from app.services.analytics import compute_correlation, compute_summary

router = APIRouter(prefix="/analytics", tags=["analytics"])


@router.get("/summary", response_model=list[BucketSummary])
def analytics_summary(
    source: str = Query(...),
    metric: str = Query(...),
    from_: datetime = Query(..., alias="from"),
    to: datetime = Query(...),
    bucket: str = Query(...),
    db: Session = Depends(get_db),
) -> list[BucketSummary]:
    return compute_summary(db, source, metric, from_, to, bucket)


@router.get("/correlations", response_model=CorrelationResponse)
def analytics_correlations(
    source: str = Query(...),
    metrics: str = Query(...),
    from_: datetime = Query(..., alias="from"),
    to: datetime = Query(...),
    alignment: Literal["exact", "bucket"] = Query("exact"),
    bucket: str | None = Query(None),
    target_buckets: int = Query(100, ge=1),
    db: Session = Depends(get_db),
) -> CorrelationResponse:
    metric_names = [m.strip() for m in metrics.split(",") if m.strip()]
    return compute_correlation(
        db,
        source,
        metric_names,
        from_,
        to,
        alignment=alignment,
        bucket=bucket,
        target_buckets=target_buckets,
    )
