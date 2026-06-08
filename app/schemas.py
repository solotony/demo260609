import math
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


class SourceCreate(BaseModel):
    name: str


class SourceResponse(BaseModel):
    id: int
    name: str

    model_config = {"from_attributes": True}


class MetricCreate(BaseModel):
    name: str


class MetricResponse(BaseModel):
    id: int
    name: str

    model_config = {"from_attributes": True}


def _finite_float(v: float) -> float:
    if not math.isfinite(v):
        raise ValueError("value must be a finite number")
    return v


class DataPointCreate(BaseModel):
    source: str
    metric: str
    value: float
    timestamp: datetime

    @field_validator("value")
    @classmethod
    def finite_value(cls, v: float) -> float:
        return _finite_float(v)


class DataPointResponse(BaseModel):
    id: int
    source: str
    metric: str
    value: float
    timestamp: datetime

    model_config = {"from_attributes": True}


class BatchDataRequest(BaseModel):
    points: list[DataPointCreate] = Field(..., max_length=1000)


class SkippedDetail(BaseModel):
    index: int
    reason: str
    detail: str


class BatchDataResponse(BaseModel):
    accepted: int
    skipped: int
    skipped_details: list[SkippedDetail] = []


class ThresholdParams(BaseModel):
    operator: Literal["gt", "lt"]
    value: float

    @field_validator("value")
    @classmethod
    def finite_value(cls, v: float) -> float:
        return _finite_float(v)


class ZScoreParams(BaseModel):
    window: int = Field(gt=0)
    threshold: float = Field(gt=0)


class RateOfChangeParams(BaseModel):
    max_change_percent: float = Field(ge=0)


class RuleCreate(BaseModel):
    source: str
    metric: str
    type: Literal["threshold", "z-score", "rate_of_change"]
    params: dict[str, Any]


class RuleResponse(BaseModel):
    id: int
    source: str
    metric: str
    type: str
    params: dict[str, Any]

    model_config = {"from_attributes": True}


class TriggeredRule(BaseModel):
    rule_id: int
    type: str
    value: float
    triggered_at: datetime
    alert_id: int


class CheckResponse(BaseModel):
    triggered: list[TriggeredRule]


class AlertResponse(BaseModel):
    id: int
    rule_id: int
    source: str
    metric: str
    rule_type: str
    triggered_at: datetime
    value: float
    status: str
    active: bool


class BucketSummary(BaseModel):
    bucket: datetime
    min: float
    max: float
    avg: float
    count: int
    p95: float


class CorrelationResponse(BaseModel):
    source: str
    metrics: list[str]
    from_: datetime = Field(alias="from")
    to: datetime
    correlation: float | None
    alignment: Literal["exact", "bucket"]
    paired_points: int
    reason: Literal["insufficient_pairs", "zero_variance"] | None = None
    bucket: str | None = None
    target_buckets: int | None = None

    model_config = {"populate_by_name": True}


class ErrorResponse(BaseModel):
    detail: str
    code: str
