import uuid
from datetime import datetime
from typing import Any, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, EmailStr, Field

RoleName = Literal["ADMIN", "MANAGER", "TECHNICIAN"]


class LoginIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)


class FacilityOut(BaseModel):
    id: uuid.UUID
    name: str
    timezone: str


class MeOut(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str
    org_id: uuid.UUID
    roles: list[str]
    permissions: list[str]
    facilities: list[FacilityOut]


class SessionOut(BaseModel):
    access_token: str
    token_type: Literal["Bearer"] = "Bearer"
    expires_in: int
    csrf_token: str
    user: MeOut


class UserCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: EmailStr
    full_name: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=12, max_length=200)
    role: RoleName
    facility_ids: list[uuid.UUID] = Field(min_length=1, max_length=50)


class UserUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    active: bool | None = None
    roles: list[RoleName] | None = Field(default=None, min_length=1, max_length=3)
    facility_ids: list[uuid.UUID] | None = Field(default=None, max_length=50)


class UserOut(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str
    active: bool
    roles: list[str]
    facility_ids: list[uuid.UUID]
    created_at: datetime


class AuditOut(BaseModel):
    id: int
    created_at: datetime
    actor_id: uuid.UUID | None
    actor_name: str | None
    facility_id: uuid.UUID | None
    entity_type: str
    entity_id: str
    action: str
    metadata: dict[str, Any]
    request_id: str | None


T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    limit: int
    offset: int
