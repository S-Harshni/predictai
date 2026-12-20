import uuid
from datetime import datetime
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

Priority = Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]
Status = Literal["CREATED", "APPROVED", "ASSIGNED", "IN_PROGRESS", "UNDER_REVIEW", "COMPLETED", "CANCELLED"]


class WorkOrderCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    equipment_id: uuid.UUID
    alert_id: uuid.UUID | None = None
    title: str = Field(min_length=3, max_length=200)
    description: str = Field(default="", max_length=4000)
    reason: str = Field(min_length=3, max_length=2000)
    priority: Priority
    due_at: AwareDatetime | None = None


class TransitionIn(BaseModel):
    """One request per state change. Fields required depend on the target state (validated in the service)."""

    model_config = ConfigDict(extra="forbid")
    to_status: Status
    version: int = Field(ge=1)
    reason: str | None = Field(default=None, max_length=2000)
    override_reason: str | None = Field(default=None, min_length=5, max_length=500, description="Admin acting on technician steps")
    # ASSIGNED
    assignee_id: uuid.UUID | None = None
    scheduled_start: AwareDatetime | None = None
    scheduled_end: AwareDatetime | None = None
    # UNDER_REVIEW (technician submission)
    repair_notes: str | None = Field(default=None, max_length=4000)
    actual_start: AwareDatetime | None = None
    actual_end: AwareDatetime | None = None
    labor_hours: float | None = Field(default=None, gt=0, le=200)
    maintenance_type: Literal["PREVENTIVE", "PREDICTIVE", "CORRECTIVE"] | None = None
    # COMPLETED (manager review)
    review_notes: str | None = Field(default=None, max_length=4000)
    failure_found: bool = False
    failure_type: str | None = Field(default=None, max_length=64)
    downtime_hours: float | None = Field(default=None, ge=0, le=10_000)

    @model_validator(mode="after")
    def _ranges(self) -> "TransitionIn":
        if self.scheduled_start and self.scheduled_end and self.scheduled_end <= self.scheduled_start:
            raise ValueError("scheduled_end must be after scheduled_start")
        if self.actual_start and self.actual_end and self.actual_end <= self.actual_start:
            raise ValueError("actual_end must be after actual_start")
        return self


class HistoryEntry(BaseModel):
    old_status: str | None
    new_status: str
    actor: str | None
    reason: str | None
    created_at: datetime


class ScheduleOut(BaseModel):
    id: uuid.UUID
    work_order_id: uuid.UUID
    work_order_number: int
    work_order_title: str
    equipment_id: uuid.UUID
    asset_tag: str
    technician_id: uuid.UUID
    technician_name: str
    start_at: datetime
    end_at: datetime
    status: str
    priority: str


class PartUse(BaseModel):
    part_id: uuid.UUID
    sku: str
    name: str
    reserved: int
    consumed: int
    released: int
    unit_cost: float


class WorkOrderOut(BaseModel):
    id: uuid.UUID
    number: int
    facility_id: uuid.UUID
    equipment_id: uuid.UUID
    asset_tag: str
    equipment_name: str
    alert_id: uuid.UUID | None
    title: str
    description: str
    reason: str
    priority: str
    status: str
    due_at: datetime | None
    assignee_id: uuid.UUID | None
    assignee_name: str | None
    approved_by: uuid.UUID | None
    started_at: datetime | None
    submitted_at: datetime | None
    completed_at: datetime | None
    repair_notes: str | None
    review_notes: str | None
    cancel_reason: str | None
    version: int
    created_by: uuid.UUID
    created_at: datetime
    updated_at: datetime
    allowed_transitions: list[str] = []
    history: list[HistoryEntry] | None = None
    schedule: list[ScheduleOut] | None = None
    parts: list[PartUse] | None = None


class PartOut(BaseModel):
    id: uuid.UUID
    facility_id: uuid.UUID
    sku: str
    name: str
    unit_cost: float
    quantity_on_hand: int
    quantity_reserved: int
    quantity_available: int
    reorder_level: int
    below_reorder: bool
    updated_at: datetime


class PartTransactionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["RESERVE", "CONSUME", "RELEASE", "RESTOCK"]
    quantity: int = Field(gt=0, le=10_000)
    work_order_id: uuid.UUID | None = None
    idempotency_key: str = Field(min_length=8, max_length=80)

    @model_validator(mode="after")
    def _wo(self) -> "PartTransactionIn":
        if self.action != "RESTOCK" and self.work_order_id is None:
            raise ValueError("work_order_id is required for RESERVE, CONSUME and RELEASE")
        if self.action == "RESTOCK" and self.work_order_id is not None:
            raise ValueError("RESTOCK is not tied to a work order")
        return self


class PartTransactionOut(BaseModel):
    id: int
    part: PartOut
    action: str
    quantity: int
    work_order_id: uuid.UUID | None
    created_at: datetime
    replayed: bool
