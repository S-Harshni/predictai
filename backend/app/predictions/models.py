import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.auth.models import UUID_PK
from app.database import Base

TASKS = ("failure_30", "rul", "ai4i_failure")
RISK_LEVELS = ("LOW", "WARNING", "CRITICAL")


class ModelRegistry(Base):
    __tablename__ = "model_registry"
    __table_args__ = (
        UniqueConstraint("version"),
        # One active (serving) model per task.
        Index("uq_model_active_task", "task", unique=True, postgresql_where=text("is_active")),
        CheckConstraint(f"task IN {TASKS}", name="task_valid"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), **UUID_PK)
    task: Mapped[str] = mapped_column(String(24))
    dataset: Mapped[str] = mapped_column(String(48))
    algorithm: Mapped[str] = mapped_column(String(48))
    version: Mapped[str] = mapped_column(String(64))
    artifact_uri: Mapped[str] = mapped_column(String(255))
    feature_schema: Mapped[dict[str, Any]] = mapped_column(JSONB)
    horizon_cycles: Mapped[int | None] = mapped_column(Integer)
    checksum: Mapped[str] = mapped_column(String(64))
    params: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default=text("'{}'::jsonb"))
    risk_policy: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    is_active: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    trained_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ModelMetric(Base):
    __tablename__ = "model_metrics"
    model_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("model_registry.id", ondelete="CASCADE"), primary_key=True)
    split_name: Mapped[str] = mapped_column(String(24), primary_key=True)
    metric_name: Mapped[str] = mapped_column(String(48), primary_key=True)
    metric_value: Mapped[float] = mapped_column(Float)
    evaluated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class FailurePrediction(Base):
    __tablename__ = "failure_predictions"
    __table_args__ = (
        UniqueConstraint("equipment_id", "cycle", "model_id"),
        Index("ix_failure_pred_equipment_created", "equipment_id", text("created_at DESC")),
        CheckConstraint("probability >= 0 AND probability <= 1", name="probability_range"),
        CheckConstraint(f"risk_level IN {RISK_LEVELS}", name="risk_level_valid"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), **UUID_PK)
    equipment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("equipment.id", ondelete="RESTRICT"))
    cycle: Mapped[int] = mapped_column(Integer)
    model_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("model_registry.id", ondelete="RESTRICT"))
    probability: Mapped[float] = mapped_column(Float)
    horizon_cycles: Mapped[int] = mapped_column(Integer)
    risk_level: Mapped[str] = mapped_column(String(16))
    rul_prediction_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("rul_predictions.id", ondelete="SET NULL"))
    # Top SHAP contributions for tree models: [{"feature": ..., "value": ..., "shap": ...}]
    explanation: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class RulPrediction(Base):
    __tablename__ = "rul_predictions"
    __table_args__ = (
        UniqueConstraint("equipment_id", "cycle", "model_id"),
        Index("ix_rul_pred_equipment_created", "equipment_id", text("created_at DESC")),
        CheckConstraint("predicted_rul_cycles >= 0", name="rul_non_negative"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), **UUID_PK)
    equipment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("equipment.id", ondelete="RESTRICT"))
    cycle: Mapped[int] = mapped_column(Integer)
    model_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("model_registry.id", ondelete="RESTRICT"))
    predicted_rul_cycles: Mapped[float] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
