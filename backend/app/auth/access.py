"""Authorization context and object-level scope rules (organization -> facility -> assignment).

Rules (the role matrix):
* ADMIN: every facility of their own organization.
* MANAGER: facilities they are a member of.
* TECHNICIAN: assets for which they hold a (non-cancelled) work order, inside their member facilities.
A tenant/facility id sent by the client is never trusted on its own: every lookup is re-scoped here.
"""

import uuid
from dataclasses import dataclass, field

from sqlalchemy import ColumnElement, select
from sqlalchemy.orm import Session

from app.assets.models import Equipment
from app.auth.models import Facility, FacilityMembership, Permission, RefreshToken, Role, RolePermission, User, UserRole
from app.core.errors import Forbidden, NotFound
from app.work_orders.models import WorkOrder


@dataclass(frozen=True)
class AuthContext:
    user_id: uuid.UUID
    org_id: uuid.UUID
    email: str
    full_name: str
    roles: frozenset[str]
    permissions: frozenset[str]
    facility_ids: frozenset[uuid.UUID]
    family_id: uuid.UUID | None = None
    request_id: str | None = None
    _assigned_cache: dict[str, frozenset[uuid.UUID]] = field(default_factory=dict, compare=False, hash=False)

    @property
    def is_admin(self) -> bool:
        return "ADMIN" in self.roles

    @property
    def is_manager(self) -> bool:
        return "MANAGER" in self.roles

    @property
    def is_technician_only(self) -> bool:
        return not self.is_admin and not self.is_manager

    def has(self, permission: str) -> bool:
        return permission in self.permissions

    def require(self, permission: str) -> None:
        if permission not in self.permissions:
            raise Forbidden("You do not have permission to perform this action", code="FORBIDDEN")

    def manages_facility(self, facility_id: uuid.UUID) -> bool:
        """Manager-level rights over a facility (admins: any facility of their organization)."""
        return facility_id in self.facility_ids and (self.is_admin or self.is_manager)

    def assigned_equipment_ids(self, db: Session) -> frozenset[uuid.UUID]:
        if "assigned" not in self._assigned_cache:
            rows = db.scalars(
                select(WorkOrder.equipment_id).where(
                    WorkOrder.assignee_id == self.user_id, WorkOrder.status != "CANCELLED"
                )
            ).all()
            self._assigned_cache["assigned"] = frozenset(rows)
        return self._assigned_cache["assigned"]


def load_context(db: Session, user_id: uuid.UUID, family_id: uuid.UUID | None = None, request_id: str | None = None) -> AuthContext | None:
    user = db.get(User, user_id)
    if user is None or not user.active:
        return None
    if family_id is not None:
        live = db.scalar(
            select(RefreshToken.id).where(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None)).limit(1)
        )
        if live is None:  # logged out, rotated-away family revoked, or disabled
            return None
    roles = frozenset(db.scalars(select(Role.name).join(UserRole, UserRole.role_id == Role.id).where(UserRole.user_id == user.id)))
    perms = frozenset(
        db.scalars(
            select(Permission.code)
            .join(RolePermission, RolePermission.permission_id == Permission.id)
            .join(UserRole, UserRole.role_id == RolePermission.role_id)
            .where(UserRole.user_id == user.id)
        )
    )
    if "ADMIN" in roles:
        facilities = db.scalars(select(Facility.id).where(Facility.organization_id == user.org_id))
    else:
        facilities = db.scalars(
            select(FacilityMembership.facility_id)
            .join(Facility, Facility.id == FacilityMembership.facility_id)
            .where(FacilityMembership.user_id == user.id, Facility.organization_id == user.org_id)
        )
    return AuthContext(
        user_id=user.id,
        org_id=user.org_id,
        email=user.email,
        full_name=user.full_name,
        roles=roles,
        permissions=perms,
        facility_ids=frozenset(facilities),
        family_id=family_id,
        request_id=request_id,
    )


def visible_equipment_filter(ctx: AuthContext, db: Session) -> ColumnElement[bool]:
    """SQL predicate selecting the assets this user may see."""
    clause: ColumnElement[bool] = Equipment.facility_id.in_(ctx.facility_ids or {uuid.UUID(int=0)})
    if ctx.is_technician_only:
        assigned = ctx.assigned_equipment_ids(db) or {uuid.UUID(int=0)}
        clause = clause & Equipment.id.in_(assigned)
    return clause


def get_visible_equipment(ctx: AuthContext, db: Session, equipment_id: uuid.UUID, *, for_update: bool = False) -> Equipment:
    """404 (not 403) for assets outside the caller's scope, so ids cannot be probed."""
    stmt = select(Equipment).where(Equipment.id == equipment_id, visible_equipment_filter(ctx, db))
    if for_update:
        stmt = stmt.with_for_update()
    equipment = db.scalar(stmt)
    if equipment is None:
        raise NotFound("Equipment not found")
    return equipment


def require_facility(ctx: AuthContext, facility_id: uuid.UUID, *, manage: bool = False) -> None:
    if facility_id not in ctx.facility_ids or (manage and not ctx.manages_facility(facility_id)):
        raise NotFound("Facility not found")
