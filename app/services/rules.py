import json
import math

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.exceptions import invalid_rule_params_error
from app.models import Alert, DataPoint, Rule
from app.schemas import TriggeredRule


def get_rules_for_series(db: Session, source_id: int, metric_id: int) -> list[Rule]:
    return list(
        db.scalars(
            select(Rule).where(
                Rule.source_id == source_id,
                Rule.metric_id == metric_id,
            )
        ).all()
    )


def get_previous_point(
    db: Session,
    source_id: int,
    metric_id: int,
    current: DataPoint,
) -> DataPoint | None:
    """Previous point by (timestamp desc, id desc); tie-break on id for equal timestamps."""
    return db.scalar(
        select(DataPoint)
        .where(
            DataPoint.source_id == source_id,
            DataPoint.metric_id == metric_id,
            (DataPoint.timestamp < current.timestamp)
            | (
                (DataPoint.timestamp == current.timestamp)
                & (DataPoint.id < current.id)
            ),
        )
        .order_by(DataPoint.timestamp.desc(), DataPoint.id.desc())
        .limit(1)
    )


def get_last_n_points(
    db: Session,
    source_id: int,
    metric_id: int,
    n: int,
) -> list[float]:
    points = list(
        db.scalars(
            select(DataPoint)
            .where(
                DataPoint.source_id == source_id,
                DataPoint.metric_id == metric_id,
            )
            .order_by(DataPoint.timestamp.desc(), DataPoint.id.desc())
            .limit(n)
        ).all()
    )
    return [p.value for p in reversed(points)]


def evaluate_threshold(value: float, params: dict) -> bool:
    operator = params["operator"]
    threshold = params["value"]
    if operator == "gt":
        return value > threshold
    if operator == "lt":
        return value < threshold
    return False


def evaluate_z_score(
    db: Session,
    source_id: int,
    metric_id: int,
    value: float,
    params: dict,
) -> bool:
    window = params["window"]
    threshold = params["threshold"]
    values = get_last_n_points(db, source_id, metric_id, window)
    if len(values) < window:
        return False
    if values[-1] != value:
        raise invalid_rule_params_error("z-score window does not include current value")
    mean = sum(values) / len(values)
    variance = sum((v - mean) ** 2 for v in values) / len(values)
    std = math.sqrt(variance)
    if std == 0:
        return False
    return abs(value - mean) / std > threshold


def evaluate_rate_of_change(
    db: Session,
    source_id: int,
    metric_id: int,
    current: DataPoint,
    params: dict,
) -> bool:
    previous = get_previous_point(db, source_id, metric_id, current)
    if previous is None or previous.value == 0:
        return False
    max_change = params["max_change_percent"] / 100
    change = abs(current.value - previous.value) / previous.value
    return change > max_change


def _load_rule_params(rule: Rule) -> dict:
    try:
        return json.loads(rule.params)
    except json.JSONDecodeError as exc:
        raise invalid_rule_params_error(f"rule {rule.id} has invalid JSON params") from exc


def evaluate_rule(
    db: Session,
    rule: Rule,
    current: DataPoint,
) -> bool:
    params = _load_rule_params(rule)
    if rule.type == "threshold":
        return evaluate_threshold(current.value, params)
    if rule.type == "z-score":
        return evaluate_z_score(db, rule.source_id, rule.metric_id, current.value, params)
    if rule.type == "rate_of_change":
        return evaluate_rate_of_change(db, rule.source_id, rule.metric_id, current, params)
    return False


def is_active_open_alert(db: Session, alert: Alert) -> bool:
    """Open is inactive if a later resolved event exists for the same rule."""
    if alert.status != "open":
        return False
    resolved_after = db.scalar(
        select(Alert.id)
        .where(
            Alert.rule_id == alert.rule_id,
            Alert.status == "resolved",
            Alert.triggered_at > alert.triggered_at,
        )
        .limit(1)
    )
    return resolved_after is None


def get_open_alert(db: Session, rule_id: int) -> Alert | None:
    open_alerts = list(
        db.scalars(
            select(Alert)
            .where(Alert.rule_id == rule_id, Alert.status == "open")
            .order_by(Alert.id.desc())
        ).all()
    )
    for open_alert in open_alerts:
        if is_active_open_alert(db, open_alert):
            return open_alert
    return None


def check_and_create_alerts(
    db: Session,
    source_id: int,
    metric_id: int,
    current: DataPoint,
    *,
    commit: bool = True,
) -> list[TriggeredRule]:
    rules = get_rules_for_series(db, source_id, metric_id)
    triggered: list[TriggeredRule] = []

    for rule in rules:
        is_anomaly = evaluate_rule(db, rule, current)
        open_alert = get_open_alert(db, rule.id)

        if is_anomaly:
            if open_alert is None:
                open_alert = Alert(
                    rule_id=rule.id,
                    triggered_at=current.timestamp,
                    value=current.value,
                    status="open",
                )
                db.add(open_alert)
                db.flush()
            triggered.append(
                TriggeredRule(
                    rule_id=rule.id,
                    type=rule.type,
                    value=current.value,
                    triggered_at=current.timestamp,
                    alert_id=open_alert.id,
                )
            )
        elif open_alert is not None:
            db.add(
                Alert(
                    rule_id=rule.id,
                    triggered_at=current.timestamp,
                    value=current.value,
                    status="resolved",
                )
            )

    if commit:
        db.commit()
    return triggered
