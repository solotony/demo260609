import json

from fastapi import APIRouter, Depends, Query
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.exceptions import AppHTTPException, source_not_found
from app.models import Rule
from app.schemas import (
    RateOfChangeParams,
    RuleCreate,
    RuleResponse,
    ThresholdParams,
    ZScoreParams,
)
from app.services.ingestion import get_source, resolve_source_metric

router = APIRouter(tags=["rules"])


def _validate_rule_params(rule_type: str, params: dict) -> dict:
    try:
        if rule_type == "threshold":
            return ThresholdParams.model_validate(params).model_dump()
        if rule_type == "z-score":
            return ZScoreParams.model_validate(params).model_dump()
        if rule_type == "rate_of_change":
            return RateOfChangeParams.model_validate(params).model_dump()
    except ValidationError as exc:
        raise AppHTTPException(422, "invalid rule parameters", "invalid_rule_params") from exc
    raise AppHTTPException(400, "invalid rule type", "invalid_rule_type")


def _rule_to_response(rule: Rule, source_name: str, metric_name: str) -> RuleResponse:
    return RuleResponse(
        id=rule.id,
        source=source_name,
        metric=metric_name,
        type=rule.type,
        params=json.loads(rule.params),
    )


@router.post("/rules", response_model=RuleResponse, status_code=201)
def create_rule(payload: RuleCreate, db: Session = Depends(get_db)) -> RuleResponse:
    source, metric = resolve_source_metric(db, payload.source, payload.metric)
    validated_params = _validate_rule_params(payload.type, payload.params)

    rule = Rule(
        source_id=source.id,
        metric_id=metric.id,
        type=payload.type,
        params=json.dumps(validated_params),
    )
    db.add(rule)
    db.commit()
    db.refresh(rule)
    return _rule_to_response(rule, payload.source, payload.metric)


@router.get("/rules", response_model=list[RuleResponse])
def list_rules(
    source: str = Query(...),
    db: Session = Depends(get_db),
) -> list[RuleResponse]:
    src = get_source(db, source)
    if src is None:
        raise source_not_found(source)

    rules = list(
        db.scalars(
            select(Rule)
            .options(joinedload(Rule.metric))
            .where(Rule.source_id == src.id)
        ).all()
    )
    result: list[RuleResponse] = []
    for rule in rules:
        metric_name = rule.metric.name
        result.append(_rule_to_response(rule, source, metric_name))
    return result
