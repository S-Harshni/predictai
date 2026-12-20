import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Identity,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.auth.models import UUID_PK
from app.database import Base

EQUIPMENT_STATUSES = ("ACTIVE", "UNDER_MAINTENANCE", "OUT_OF_SERVICE", "ARCHIVED")


class EquipmentType(Base):
    __tablename__ = "equipment_types"
    __table_args__ = (UniqueConstraint("organization_id", "name"),)
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), **UUID_PK)
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="RESTRICT"))
    name: Mapped[str] = mapped_column(String(120))
    # Telemetry schema this type reports (e.g. cmapss_fd001_v1). Readings with another schema are rejected.
    sensor_schema: Mapped[str | None] = mapped_column(String(48))
    description: Mapped[str] = mapped_column(Text, default="")


class Equipment(Base):
    __tablename__ = "equipment"
    __table_args__ = (
        UniqueConstraint("type_id", "serial_number"),
        UniqueConstraint("facility_id", "asset_tag"),
        Index("ix_equipment_facility_status", "facility_id", "status"),
        CheckConstraint(f"status IN {EQUIPMENT_STATUSES}", name="status_valid"),
        CheckConstraint("version > 0", name="version_positive"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), **UUID_PK)
    facility_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("facilities.id", ondelete="RESTRICT"))
    type_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("equipment_types.id", ondelete="RESTRICT"))
    asset_tag: Mapped[str] = mapped_column(String(32))
    serial_number: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(160))
    installed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(24), default="ACTIVE", server_default="ACTIVE")
    # Dataset provenance for benchmark-backed assets, e.g. {"dataset": "C-MAPSS FD001", "split": "test", "unit_id": 31}.
    provenance: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default=text("'{}'::jsonb"))
    last_maintenance_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class SensorReading(Base):
    __tablename__ = "sensor_readings"
    __table_args__ = (
        UniqueConstraint("equipment_id", "source_id"),
        UniqueConstraint("equipment_id", "cycle"),
        Index("ix_readings_equipment_cycle_desc", "equipment_id", text("cycle DESC")),
        CheckConstraint("cycle > 0", name="cycle_positive"),
    )
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    equipment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("equipment.id", ondelete="RESTRICT"))
    source_id: Mapped[str] = mapped_column(String(96))
    cycle: Mapped[int] = mapped_column(Integer)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    sensor_schema: Mapped[str] = mapped_column(String(48))
    sensor_values: Mapped[dict[str, float]] = mapped_column(JSONB)
    ingested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ProcessedFeature(Base):
    __tablename__ = "processed_features"
    __table_args__ = (UniqueConstraint("equipment_id", "cycle", "feature_schema_version"),)
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    equipment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("equipment.id", ondelete="RESTRICT"))
    cycle: Mapped[int] = mapped_column(Integer)
    feature_schema_version: Mapped[str] = mapped_column(String(48))
    feature_values: Mapped[dict[str, float]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class FailureHistory(Base):
    __tablename__ = "failure_history"
    __table_args__ = (
        Index("ix_failure_equipment_occurred", "equipment_id", text("occurred_at DESC")),
        CheckConstraint("downtime_hours >= 0", name="downtime_non_negative"),
        CheckConstraint("provenance IN ('synthetic', 'cmapss_run_to_failure', 'recorded')", name="provenance_valid"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), **UUID_PK)
    equipment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("equipment.id", ondelete="RESTRICT"))
    work_order_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("work_orders.id", ondelete="SET NULL"))
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    failure_type: Mapped[str] = mapped_column(String(64))
    downtime_hours: Mapped[float] = mapped_column(Float)
    provenance: Mapped[str] = mapped_column(String(32))
    notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
