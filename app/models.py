from datetime import datetime

from sqlalchemy import DateTime, Float, ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class Source(Base):
    __tablename__ = "sources"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String, unique=True, nullable=False)

    data_points: Mapped[list["DataPoint"]] = relationship(back_populates="source")
    rules: Mapped[list["Rule"]] = relationship(back_populates="source")


class Metric(Base):
    __tablename__ = "metrics"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String, unique=True, nullable=False)

    data_points: Mapped[list["DataPoint"]] = relationship(back_populates="metric")
    rules: Mapped[list["Rule"]] = relationship(back_populates="metric")


class DataPoint(Base):
    __tablename__ = "data_points"
    __table_args__ = (
        UniqueConstraint("source_id", "metric_id", "timestamp", name="uq_data_points_series_ts"),
        Index("ix_data_points_series_ts", "source_id", "metric_id", "timestamp"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"), nullable=False)
    metric_id: Mapped[int] = mapped_column(ForeignKey("metrics.id"), nullable=False)
    value: Mapped[float] = mapped_column(Float, nullable=False)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    source: Mapped["Source"] = relationship(back_populates="data_points")
    metric: Mapped["Metric"] = relationship(back_populates="data_points")


class Rule(Base):
    __tablename__ = "rules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"), nullable=False)
    metric_id: Mapped[int] = mapped_column(ForeignKey("metrics.id"), nullable=False)
    type: Mapped[str] = mapped_column(String, nullable=False)
    params: Mapped[str] = mapped_column(String, nullable=False)

    source: Mapped["Source"] = relationship(back_populates="rules")
    metric: Mapped["Metric"] = relationship(back_populates="rules")
    alerts: Mapped[list["Alert"]] = relationship(back_populates="rule")


class Alert(Base):
    __tablename__ = "alerts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    rule_id: Mapped[int] = mapped_column(ForeignKey("rules.id"), nullable=False)
    triggered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    value: Mapped[float] = mapped_column(Float, nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False, default="open")

    rule: Mapped["Rule"] = relationship(back_populates="alerts")
