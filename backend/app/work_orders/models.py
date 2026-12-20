import uuid
from datetime import datetime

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
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.auth.models import UUID_PK
from app.database import Base

WO_STATUSES = ("CREATED", "APPROVED", "ASSIGNED", "IN_PROGRESS", "UNDER_REVIEW", "COMPLETED", "CANCELLED")
PRIORITIES = ("LOW", "MEDIUM", "HIGH", "CRITICAL")
PART_ACTIONS = ("RESERVE", "CONSUME", "RELEASE", "RESTOCK")


class WorkOrder(Base):
    __tablename__ = "work_orders"
    __table_args__ = (
        Index("ix_wo_assignee_status_due", "assignee_id", "status", "due_at"),
        Index("ix_wo_facility_status_due", "facility_id", "status", "due_at"),
        Index("ix_wo_equipment_created", "equipment_id", text("created_at DESC")),
        # At most one open work order per alert.
        Index(
            "uq_wo_open_alert",
            "alert_id",
            unique=True,
            postgresql_where=text("alert_id IS NOT NULL AND status NOT IN ('COMPLETED','CANCELLED')"),
        ),
        UniqueConstraint("created_by", "idempotency_key"),
        CheckConstraint(f"status IN {WO_STATUSES}", name="status_valid"),
        CheckConstraint(f"priority IN {PRIORITIES}", name="priority_valid"),
        CheckConstraint("version > 0", name="version_positive"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), **UUID_PK)
    number: Mapped[int] = mapped_column(BigInteger, Identity(always=True), unique=True)
    facility_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("facilities.id", ondelete="RESTRICT"))
    equipment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("equipment.id", ondelete="RESTRICT"))
    alert_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("alerts.id", ondelete="RESTRICT"))
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    reason: Mapped[str] = mapped_column(Text)
    priority: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), default="CREATED", server_default="CREATED")
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    assignee_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    approved_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    repair_notes: Mapped[str | None] = mapped_column(Text)
    review_notes: Mapped[str | None] = mapped_column(Text)
    cancel_reason: Mapped[str | None] = mapped_column(Text)
    idempotency_key: Mapped[str | None] = mapped_column(String(100))
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class WorkOrderHistory(Base):
    __tablename__ = "work_order_history"
    __table_args__ = (Index("ix_wo_history_order", "work_order_id", "id"),)
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    work_order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("work_orders.id", ondelete="RESTRICT"))
    old_status: Mapped[str | None] = mapped_column(String(16))
    new_status: Mapped[str] = mapped_column(String(16))
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class MaintenanceSchedule(Base):
    """Technician bookings. A GiST exclusion constraint (migration 0002) forbids overlapping active bookings."""

    __tablename__ = "maintenance_schedule"
    __table_args__ = (
        CheckConstraint("end_at > start_at", name="end_after_start"),
        CheckConstraint("status IN ('SCHEDULED','DONE','CANCELLED')", name="status_valid"),
        Index("ix_schedule_technician_start", "technician_id", "start_at"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), **UUID_PK)
    work_order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("work_orders.id", ondelete="RESTRICT"), index=True)
    technician_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(16), default="SCHEDULED", server_default="SCHEDULED")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class MaintenanceLog(Base):
    __tablename__ = "maintenance_logs"
    __table_args__ = (
        CheckConstraint("actual_end > actual_start", name="end_after_start"),
        CheckConstraint("labor_cost >= 0 AND labor_hours >= 0 AND parts_cost >= 0", name="costs_non_negative"),
        Index("ix_mlog_equipment_end", "equipment_id", text("actual_end DESC")),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), **UUID_PK)
    equipment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("equipment.id", ondelete="RESTRICT"))
    work_order_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("work_orders.id", ondelete="RESTRICT"), unique=True)
    actual_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    actual_end: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    labor_hours: Mapped[float] = mapped_column(Float)
    labor_cost: Mapped[float] = mapped_column(Float)
    parts_cost: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    maintenance_type: Mapped[str] = mapped_column(String(16), default="CORRECTIVE", server_default="CORRECTIVE")
    notes: Mapped[str] = mapped_column(Text)
    provenance: Mapped[str] = mapped_column(String(16), default="recorded", server_default="recorded")
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class SparePart(Base):
    __tablename__ = "spare_parts"
    __table_args__ = (
        UniqueConstraint("facility_id", "sku"),
        CheckConstraint("quantity_on_hand >= 0", name="on_hand_non_negative"),
        CheckConstraint("quantity_reserved >= 0", name="reserved_non_negative"),
        CheckConstraint("quantity_reserved <= quantity_on_hand", name="reserved_within_stock"),
        CheckConstraint("reorder_level >= 0 AND unit_cost >= 0", name="levels_non_negative"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), **UUID_PK)
    facility_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("facilities.id", ondelete="RESTRICT"))
    sku: Mapped[str] = mapped_column(String(48))
    name: Mapped[str] = mapped_column(String(160))
    unit_cost: Mapped[float] = mapped_column(Float, default=0.0)
    quantity_on_hand: Mapped[int] = mapped_column(Integer, default=0)
    quantity_reserved: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    reorder_level: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class SparePartTransaction(Base):
    __tablename__ = "spare_part_transactions"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint(f"action IN {PART_ACTIONS}", name="action_valid"),
        CheckConstraint("action = 'RESTOCK' OR work_order_id IS NOT NULL", name="work_order_required"),
        Index("ix_part_tx_part_created", "part_id", text("created_at DESC")),
        Index("ix_part_tx_work_order", "work_order_id"),
        UniqueConstraint("actor_id", "idempotency_key"),
    )
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    part_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("spare_parts.id", ondelete="RESTRICT"))
    work_order_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("work_orders.id", ondelete="RESTRICT"))
    action: Mapped[str] = mapped_column(String(16))
    quantity: Mapped[int] = mapped_column(Integer)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    idempotency_key: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
