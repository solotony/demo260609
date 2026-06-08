from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas import CheckResponse, DataPointCreate
from app.services.ingestion import resolve_source_metric, upsert_data_point, validate_monotonic
from app.services.rules import check_and_create_alerts

router = APIRouter(tags=["check"])


@router.post("/check", response_model=CheckResponse)
def check_data_point(payload: DataPointCreate, db: Session = Depends(get_db)) -> CheckResponse:
    source, metric = resolve_source_metric(db, payload.source, payload.metric)
    ts = validate_monotonic(db, source.id, metric.id, payload.timestamp)
    try:
        point = upsert_data_point(db, source, metric, payload.value, ts)
        triggered = check_and_create_alerts(db, source.id, metric.id, point, commit=False)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return CheckResponse(triggered=triggered)
