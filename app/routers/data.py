from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas import (
    BatchDataRequest,
    BatchDataResponse,
    DataPointCreate,
    DataPointResponse,
)
from app.services.ingestion import get_data_points, ingest_batch, ingest_single

router = APIRouter(tags=["data"])


@router.post("/data", response_model=DataPointResponse, status_code=201)
def create_data_point(payload: DataPointCreate, db: Session = Depends(get_db)) -> DataPointResponse:
    point = ingest_single(db, payload)
    return DataPointResponse(
        id=point.id,
        source=payload.source,
        metric=payload.metric,
        value=point.value,
        timestamp=point.timestamp,
    )


@router.post("/data/batch", response_model=BatchDataResponse)
def create_data_batch(payload: BatchDataRequest, db: Session = Depends(get_db)) -> BatchDataResponse:
    accepted, skipped_details = ingest_batch(db, payload.points)
    return BatchDataResponse(
        accepted=accepted,
        skipped=len(skipped_details),
        skipped_details=skipped_details,
    )


@router.get("/data", response_model=list[DataPointResponse])
def list_data_points(
    source: str = Query(...),
    metric: str = Query(...),
    from_: datetime = Query(..., alias="from"),
    to: datetime = Query(...),
    db: Session = Depends(get_db),
) -> list[DataPointResponse]:
    points = get_data_points(db, source, metric, from_, to)
    return [
        DataPointResponse(
            id=p.id,
            source=source,
            metric=metric,
            value=p.value,
            timestamp=p.timestamp,
        )
        for p in points
    ]
