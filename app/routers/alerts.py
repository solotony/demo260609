from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.exceptions import source_not_found
from app.models import Alert, Rule
from app.schemas import AlertResponse
from app.services.ingestion import ensure_aware, get_source
from app.services.rules import is_active_open_alert

router = APIRouter(tags=["alerts"])

AlertStatus = Literal["open", "resolved"]


@router.get("/alerts", response_model=list[AlertResponse])
def list_alerts(
    source: str | None = Query(None),
    status: AlertStatus | None = Query(None),
    from_: datetime | None = Query(None, alias="from"),
    to: datetime | None = Query(None),
    db: Session = Depends(get_db),
) -> list[AlertResponse]:
    query = select(Alert).options(
        joinedload(Alert.rule).joinedload(Rule.source),
        joinedload(Alert.rule).joinedload(Rule.metric),
    )

    if source is not None:
        src = get_source(db, source)
        if src is None:
            raise source_not_found(source)
        query = query.join(Alert.rule).where(Rule.source_id == src.id)

    if status is not None:
        query = query.where(Alert.status == status)

    if from_ is not None:
        query = query.where(Alert.triggered_at >= ensure_aware(from_))

    if to is not None:
        query = query.where(Alert.triggered_at <= ensure_aware(to))

    alerts = list(db.scalars(query.order_by(Alert.triggered_at.asc())).all())
    if status == "open":
        alerts = [a for a in alerts if is_active_open_alert(db, a)]
    return [
        AlertResponse(
            id=a.id,
            rule_id=a.rule_id,
            source=a.rule.source.name,
            metric=a.rule.metric.name,
            rule_type=a.rule.type,
            triggered_at=a.triggered_at,
            value=a.value,
            status=a.status,
            active=is_active_open_alert(db, a) if a.status == "open" else False,
        )
        for a in alerts
    ]
