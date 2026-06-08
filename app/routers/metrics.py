from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.exceptions import already_exists
from app.models import Metric
from app.schemas import MetricCreate, MetricResponse

router = APIRouter(tags=["metrics"])


@router.post("/metrics", response_model=MetricResponse, status_code=201)
def create_metric(payload: MetricCreate, db: Session = Depends(get_db)) -> Metric:
    existing = db.query(Metric).filter(Metric.name == payload.name).first()
    if existing:
        raise already_exists("metric", payload.name)
    metric = Metric(name=payload.name)
    db.add(metric)
    db.commit()
    db.refresh(metric)
    return metric
