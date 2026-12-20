import math
import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

EquipmentStatus = Literal["ACTIVE", "UNDER_MAINTENANCE", "OUT_OF_SERVICE", "ARCHIVED"]


class EquipmentTypeOut(BaseModel):
    id: uuid.UUID
    name: str
    sensor_schema: str | None
    description: str


class EquipmentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    facility_id: uuid.UUID
    type_id: uuid.UUID
    asset_tag: str = Field(min_length=2, max_length=32, pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
    serial_number: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=2, max_length=160)
    installed_at: AwareDatetime | None = None


class EquipmentUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=1)
    name: str | None = Field(default=None, min_length=2, max_length=160)
    serial_number: str | None = Field(default=None, min_length=1, max_length=64)
    status: Literal["ACTIVE", "UNDER_MAINTENANCE", "OUT_OF_SERVICE"] | None = None
    installed_at: AwareDatetime | None = None


class VersionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=1)


class LatestRisk(BaseModel):
    cycle: int
    probability: float
    risk_level: str
    predicted_rul_cycles: float | None
    created_at: datetime


class EquipmentOut(BaseModel):
    id: uuid.UUID
    asset_tag: str
    serial_number: str
    name: str
    status: str
    facility_id: uuid.UUID
    facility_name: str
    type_id: uuid.UUID
    type_name: str
    sensor_schema: str | None
    installed_at: datetime | None
    last_maintenance_at: datetime | None
    provenance: dict[str, Any]
    version: int
    latest_risk: LatestRisk | None = None
    latest_cycle: int | None = None
    open_alerts: int = 0
    created_at: datetime
    updated_at: datetime


class ReadingIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    equipment_id: uuid.UUID
    source_id: str = Field(min_length=1, max_length=96)
    cycle: int = Field(ge=1, le=1_000_000)
    observed_at: AwareDatetime
    sensor_schema: str = Field(min_length=1, max_length=48)
    values: dict[str, float] = Field(min_length=1, max_length=64)

    @field_validator("values")
    @classmethod
    def _finite(cls, v: dict[str, float]) -> dict[str, float]:
        bad = [k for k, x in v.items() if not math.isfinite(x)]
        if bad:
            raise ValueError(f"non-finite values for {bad[:5]}")
        return v


class IngestIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    readings: list[ReadingIn] = Field(min_length=1, max_length=500)


class IngestRejected(BaseModel):
    index: int
    source_id: str
    reason: str


class IngestOut(BaseModel):
    accepted: int
    duplicates: int
    rejected: list[IngestRejected]
    predictions_queued: int


class ReadingOut(BaseModel):
    cycle: int
    observed_at: datetime
    source_id: str
    values: dict[str, float]


class ReadingPage(BaseModel):
    items: list[ReadingOut]
    next_cursor: int | None


class PredictionOut(BaseModel):
    id: uuid.UUID
    cycle: int
    probability: float
    horizon_cycles: int
    risk_level: str
    predicted_rul_cycles: float | None
    failure_model_version: str
    rul_model_version: str | None
    explanation: list[dict[str, Any]] | None
    created_at: datetime


class PredictionPage(BaseModel):
    items: list[PredictionOut]
    next_cursor: int | None


class HistoryOut(BaseModel):
    maintenance: list[dict[str, Any]]
    failures: list[dict[str, Any]]
    work_orders: list[dict[str, Any]]
