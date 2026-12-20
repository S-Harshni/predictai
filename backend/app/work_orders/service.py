"""Work orders, technician scheduling and spare-part inventory.

Every change locks the row, checks the client's version (409 on mismatch), validates the transition and
writes history + audit in the same transaction. Overlapping bookings are rejected by a database exclusion
constraint, so two concurrent assignments cannot both succeed.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import ColumnElement, case, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.assets.models import Equipment, FailureHistory
from app.auth.access import AuthContext, get_visible_equipment
from app.auth.models import FacilityMembership, Role, User, UserRole
from app.config import get_settings
from app.core import audit, cache
from app.core.errors import Conflict, Forbidden, NotFound, Unprocessable
from app.notifications import live
from app.notifications import service as alerts
from app.notifications.models import Alert
from app.work_orders import state
from app.work_orders.models import (
    MaintenanceLog,
    MaintenanceSchedule,
    SparePart,
    SparePartTransaction,
    WorkOrder,
    WorkOrderHistory,
)
from app.work_orders.schemas import PartTransactionIn, TransitionIn, WorkOrderCreate


def actor_for(ctx: AuthContext, wo: WorkOrder) -> state.Actor:
    return state.Actor(
        permissions=ctx.permissions,
        is_manager_of_facility=ctx.manages_facility(wo.facility_id),
        is_assignee=wo.assignee_id == ctx.user_id,
        is_admin=ctx.is_admin,
    )


def visible_filter(ctx: AuthContext) -> ColumnElement[bool]:
    clause: ColumnElement[bool] = WorkOrder.facility_id.in_(ctx.facility_ids or {uuid.UUID(int=0)})
    if ctx.is_technician_only:
        clause = clause & (WorkOrder.assignee_id == ctx.user_id)
    return clause


def get_visible(db: Session, ctx: AuthContext, wo_id: uuid.UUID, *, for_update: bool = False) -> WorkOrder:
    stmt = select(WorkOrder).where(WorkOrder.id == wo_id, visible_filter(ctx))
    if for_update:
        stmt = stmt.with_for_update()
    wo = db.scalar(stmt)
    if wo is None:
        raise NotFound("Work order not found")
    return wo


def _history(db: Session, wo: WorkOrder, old: str | None, new: str, actor_id: uuid.UUID, reason: str | None) -> None:
    db.add(WorkOrderHistory(work_order_id=wo.id, old_status=old, new_status=new, actor_id=actor_id, reason=reason))


def _notify_user(db: Session, user_id: uuid.UUID, wo: WorkOrder, title: str, body: str, key: str) -> None:
    user = db.get(User, user_id)
    if user is not None and user.active:
        alerts.notify(db, user, title=title, body=body, dedup=f"wo:{wo.id}:{key}", work_order_id=wo.id, severity="WARNING")


def _notify_managers(db: Session, ctx: AuthContext, wo: WorkOrder, title: str, body: str, key: str) -> None:
    for user in alerts.recipients(db, wo.facility_id, ctx.org_id):
        if user.id != ctx.user_id:
            alerts.notify(db, user, title=title, body=body, dedup=f"wo:{wo.id}:{key}", work_order_id=wo.id, severity="WARNING")


def _changed(db: Session, ctx: AuthContext, wo: WorkOrder) -> None:
    live.queue(db, "work_order.updated", wo.facility_id, work_order_id=wo.id, equipment_id=wo.equipment_id, status=wo.status, version=wo.version)
    cache.invalidate(ctx.org_id, "dashboard", "analytics")


def _replay(existing: WorkOrder, body: WorkOrderCreate) -> tuple[WorkOrder, bool]:
    """Same key + same request returns the original order; same key + a different request is a client error."""
    same = (existing.equipment_id, existing.alert_id, existing.title, existing.description, existing.reason, existing.priority, existing.due_at) == (
        body.equipment_id, body.alert_id, body.title, body.description, body.reason, body.priority, body.due_at)
    if not same:
        raise Unprocessable("This idempotency key was already used for a different request", code="IDEMPOTENCY_KEY_REUSED")
    return existing, False


def create(db: Session, ctx: AuthContext, body: WorkOrderCreate, idempotency_key: str | None) -> tuple[WorkOrder, bool]:
    ctx.require("work_orders.create")
    if idempotency_key:
        existing = db.scalar(select(WorkOrder).where(WorkOrder.created_by == ctx.user_id, WorkOrder.idempotency_key == idempotency_key))
        if existing is not None:
            return _replay(existing, body)
    equipment = get_visible_equipment(ctx, db, body.equipment_id)
    if not ctx.manages_facility(equipment.facility_id):
        raise NotFound("Equipment not found")
    if equipment.status == "ARCHIVED":
        raise Conflict("Archived assets cannot receive work orders", code="ARCHIVED")
    if body.alert_id is not None:
        alert = db.get(Alert, body.alert_id)
        if alert is None or alert.equipment_id != equipment.id:
            raise Unprocessable("The alert does not belong to this asset", code="ALERT_MISMATCH")
        if alert.status == "RESOLVED":
            raise Conflict("The alert is already resolved", code="INVALID_STATE")
    wo = WorkOrder(
        facility_id=equipment.facility_id, equipment_id=equipment.id, alert_id=body.alert_id, title=body.title, description=body.description,
        reason=body.reason, priority=body.priority, due_at=body.due_at, created_by=ctx.user_id, idempotency_key=idempotency_key,
    )
    db.add(wo)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        if "uq_wo_open_alert" in str(exc.orig):
            raise Conflict("An open work order already exists for this alert", code="DUPLICATE_WORK_ORDER") from None
        existing = db.scalar(select(WorkOrder).where(WorkOrder.created_by == ctx.user_id, WorkOrder.idempotency_key == idempotency_key))
        if existing is not None:  # concurrent retry of the same request
            return _replay(existing, body)
        raise
    _history(db, wo, None, "CREATED", ctx.user_id, body.reason)
    audit.record(db, org_id=ctx.org_id, facility_id=wo.facility_id, actor_id=ctx.user_id, entity_type="work_order", entity_id=wo.id, action="work_order.created", metadata={"number": wo.number, "priority": wo.priority, "alert_id": str(body.alert_id) if body.alert_id else None}, request_id=ctx.request_id)
    if body.alert_id is not None:
        alerts.acknowledge_if_open(db, ctx, body.alert_id)
    _changed(db, ctx, wo)
    return wo, True


def _technician_in_facility(db: Session, technician_id: uuid.UUID, facility_id: uuid.UUID, org_id: uuid.UUID) -> User:
    user = db.scalar(
        select(User)
        .join(UserRole, UserRole.user_id == User.id)
        .join(Role, Role.id == UserRole.role_id)
        .join(FacilityMembership, FacilityMembership.user_id == User.id)
        .where(User.id == technician_id, User.org_id == org_id, User.active.is_(True), Role.name == "TECHNICIAN", FacilityMembership.facility_id == facility_id)
    )
    if user is None:
        raise Unprocessable("Assignee must be an active technician of this facility", code="INVALID_ASSIGNEE")
    return user


def _book(db: Session, wo: WorkOrder, technician_id: uuid.UUID, start: datetime, end: datetime) -> None:
    db.execute(update(MaintenanceSchedule).where(MaintenanceSchedule.work_order_id == wo.id, MaintenanceSchedule.status == "SCHEDULED").values(status="CANCELLED"))
    booking = MaintenanceSchedule(work_order_id=wo.id, technician_id=technician_id, start_at=start, end_at=end)
    db.add(booking)
    try:
        with db.begin_nested():
            db.flush()
    except IntegrityError as exc:
        if "ex_schedule_technician_overlap" in str(exc.orig):
            raise Conflict("The technician already has a booking in that time window", code="SCHEDULE_CONFLICT") from None
        raise


def reservation_balances(db: Session, wo_id: uuid.UUID) -> dict[uuid.UUID, dict[str, int]]:
    rows = db.execute(
        select(
            SparePartTransaction.part_id,
            func.sum(case((SparePartTransaction.action == "RESERVE", SparePartTransaction.quantity), else_=0)),
            func.sum(case((SparePartTransaction.action == "CONSUME", SparePartTransaction.quantity), else_=0)),
            func.sum(case((SparePartTransaction.action == "RELEASE", SparePartTransaction.quantity), else_=0)),
        )
        .where(SparePartTransaction.work_order_id == wo_id)
        .group_by(SparePartTransaction.part_id)
    ).all()
    return {r[0]: {"reserved": int(r[1]), "consumed": int(r[2]), "released": int(r[3]), "outstanding": int(r[1] - r[2] - r[3])} for r in rows}


def _release_all(db: Session, ctx: AuthContext, wo: WorkOrder) -> None:
    for part_id, bal in reservation_balances(db, wo.id).items():
        if bal["outstanding"] > 0:
            part = db.scalar(select(SparePart).where(SparePart.id == part_id).with_for_update())
            assert part is not None
            part.quantity_reserved -= bal["outstanding"]
            db.add(SparePartTransaction(part_id=part_id, work_order_id=wo.id, action="RELEASE", quantity=bal["outstanding"], actor_id=ctx.user_id))


def _parts_cost(db: Session, wo_id: uuid.UUID) -> float:
    return float(
        db.scalar(
            select(func.coalesce(func.sum(SparePartTransaction.quantity * SparePart.unit_cost), 0.0))
            .join(SparePart, SparePart.id == SparePartTransaction.part_id)
            .where(SparePartTransaction.work_order_id == wo_id, SparePartTransaction.action == "CONSUME")
        )
        or 0.0
    )


def transition(db: Session, ctx: AuthContext, wo_id: uuid.UUID, body: TransitionIn) -> WorkOrder:
    wo = get_visible(db, ctx, wo_id, for_update=True)
    if wo.version != body.version:
        raise Conflict("This work order was changed by someone else; reload and try again", code="STALE_VERSION", details={"current_version": wo.version, "current_status": wo.status})
    old, target = wo.status, body.to_status
    override = body.override_reason is not None
    problem = state.check(old, target, actor_for(ctx, wo), override=override)
    if problem == "INVALID_TRANSITION":
        raise Conflict(f"Cannot move a work order from {old} to {target}", code="INVALID_TRANSITION")
    if problem == "OVERRIDE_REASON_REQUIRED":
        raise Forbidden("Only the assigned technician performs this step; admins must give an override reason", code="OVERRIDE_REASON_REQUIRED")
    if problem:
        raise Forbidden("You are not allowed to perform this transition")
    if (old, target) in state.REASON_REQUIRED and not (body.reason and body.reason.strip()):
        raise Unprocessable("A reason is required for this transition", code="REASON_REQUIRED")
    now = datetime.now(UTC)
    equipment = db.scalar(select(Equipment).where(Equipment.id == wo.equipment_id).with_for_update())
    assert equipment is not None

    if target == "APPROVED":
        wo.approved_by = ctx.user_id
    elif target == "ASSIGNED":
        if body.assignee_id is None or body.scheduled_start is None or body.scheduled_end is None:
            raise Unprocessable("assignee_id, scheduled_start and scheduled_end are required to assign", code="ASSIGNMENT_INCOMPLETE")
        tech = _technician_in_facility(db, body.assignee_id, wo.facility_id, ctx.org_id)
        _book(db, wo, tech.id, body.scheduled_start, body.scheduled_end)
        previous = wo.assignee_id
        wo.assignee_id = tech.id
        _notify_user(db, tech.id, wo, f"Work order #{wo.number} assigned", f"{wo.title} — {body.scheduled_start:%Y-%m-%d %H:%M} UTC", f"assigned:{wo.version}")
        if previous and previous != tech.id:
            _notify_user(db, previous, wo, f"Work order #{wo.number} reassigned", "This work order was reassigned to another technician.", f"unassigned:{wo.version}")
    elif target == "IN_PROGRESS":
        if old == "ASSIGNED":
            wo.started_at = now
            if equipment.status == "ACTIVE":
                equipment.status = "UNDER_MAINTENANCE"
                equipment.version += 1
        else:  # rejected at review
            wo.review_notes = body.reason
            if wo.assignee_id:
                _notify_user(db, wo.assignee_id, wo, f"Work order #{wo.number} returned", body.reason or "", f"rejected:{wo.version}")
    elif target == "UNDER_REVIEW":
        if not (body.repair_notes and body.repair_notes.strip()) or body.labor_hours is None or body.actual_start is None or body.actual_end is None:
            raise Unprocessable("repair_notes, actual_start, actual_end and labor_hours are required to submit", code="SUBMISSION_INCOMPLETE")
        if body.actual_end > now:
            raise Unprocessable("actual_end cannot be in the future", code="SUBMISSION_INCOMPLETE")
        wo.repair_notes = body.repair_notes
        wo.submitted_at = now
        log = db.scalar(select(MaintenanceLog).where(MaintenanceLog.work_order_id == wo.id))
        values: dict[str, Any] = {
            "actual_start": body.actual_start, "actual_end": body.actual_end, "labor_hours": body.labor_hours,
            "labor_cost": round(body.labor_hours * get_settings().labor_rate_per_hour, 2), "parts_cost": _parts_cost(db, wo.id),
            "maintenance_type": body.maintenance_type or ("PREDICTIVE" if wo.alert_id else "CORRECTIVE"), "notes": body.repair_notes,
        }
        if log is None:
            db.add(MaintenanceLog(equipment_id=wo.equipment_id, work_order_id=wo.id, created_by=ctx.user_id, **values))
        else:
            for k, v in values.items():
                setattr(log, k, v)
        _notify_managers(db, ctx, wo, f"Work order #{wo.number} ready for review", wo.title, f"submitted:{wo.version}")
    elif target == "COMPLETED":
        log = db.scalar(select(MaintenanceLog).where(MaintenanceLog.work_order_id == wo.id))
        if log is None:
            raise Conflict("No maintenance record was submitted", code="SUBMISSION_INCOMPLETE")
        log.parts_cost = _parts_cost(db, wo.id)
        wo.completed_at = now
        wo.review_notes = body.review_notes
        _release_all(db, ctx, wo)
        db.execute(update(MaintenanceSchedule).where(MaintenanceSchedule.work_order_id == wo.id, MaintenanceSchedule.status == "SCHEDULED").values(status="DONE"))
        equipment.last_maintenance_at = log.actual_end
        if equipment.status == "UNDER_MAINTENANCE":
            equipment.status = "ACTIVE"
        equipment.version += 1
        if body.failure_found:
            if body.downtime_hours is None or not body.failure_type:
                raise Unprocessable("failure_type and downtime_hours are required when a failure is recorded", code="FAILURE_INCOMPLETE")
            db.add(FailureHistory(equipment_id=equipment.id, work_order_id=wo.id, occurred_at=log.actual_start, failure_type=body.failure_type, downtime_hours=body.downtime_hours, provenance="recorded", notes=body.review_notes or ""))
        if wo.alert_id:
            alerts.resolve_for_work_order(db, wo.alert_id, ctx.user_id)
        if wo.assignee_id:
            _notify_user(db, wo.assignee_id, wo, f"Work order #{wo.number} closed", body.review_notes or "Approved by manager.", "completed")
    elif target == "CANCELLED":
        wo.cancel_reason = body.reason
        _release_all(db, ctx, wo)
        db.execute(update(MaintenanceSchedule).where(MaintenanceSchedule.work_order_id == wo.id, MaintenanceSchedule.status == "SCHEDULED").values(status="CANCELLED"))
        if equipment.status == "UNDER_MAINTENANCE" and old == "IN_PROGRESS":
            equipment.status = "ACTIVE"
            equipment.version += 1
        if wo.assignee_id:
            _notify_user(db, wo.assignee_id, wo, f"Work order #{wo.number} cancelled", body.reason or "", "cancelled")

    wo.status = target
    wo.version += 1
    _history(db, wo, old, target, ctx.user_id, body.reason or body.override_reason)
    meta: dict[str, Any] = {"from": old, "to": target}
    if override:
        meta["override_reason"] = body.override_reason
    if body.assignee_id:
        meta["assignee_id"] = str(body.assignee_id)
    audit.record(db, org_id=ctx.org_id, facility_id=wo.facility_id, actor_id=ctx.user_id, entity_type="work_order", entity_id=wo.id, action="work_order.override" if override else "work_order.transition", metadata=meta, request_id=ctx.request_id)
    _changed(db, ctx, wo)
    return wo


def part_transaction(db: Session, ctx: AuthContext, part_id: uuid.UUID, body: PartTransactionIn) -> tuple[SparePartTransaction, SparePart, bool]:
    """Inventory moves under a row lock. Replaying the same idempotency key returns the original transaction."""
    perm = {"RESERVE": "parts.reserve", "CONSUME": "parts.consume", "RELEASE": "parts.release", "RESTOCK": "parts.restock"}[body.action]
    ctx.require(perm)
    existing = db.scalar(select(SparePartTransaction).where(SparePartTransaction.actor_id == ctx.user_id, SparePartTransaction.idempotency_key == body.idempotency_key))
    if existing is not None:
        if existing.part_id != part_id or existing.action != body.action or existing.quantity != body.quantity or existing.work_order_id != body.work_order_id:
            raise Unprocessable("This idempotency key was already used for a different request", code="IDEMPOTENCY_KEY_REUSED")
        part = db.get(SparePart, part_id)
        assert part is not None
        return existing, part, False
    part = db.scalar(select(SparePart).where(SparePart.id == part_id, SparePart.facility_id.in_(ctx.facility_ids or {uuid.UUID(int=0)})).with_for_update())
    if part is None:
        raise NotFound("Part not found")
    if body.action == "RESTOCK":
        if not ctx.manages_facility(part.facility_id):
            raise NotFound("Part not found")
        part.quantity_on_hand += body.quantity
    else:
        assert body.work_order_id is not None
        wo = get_visible(db, ctx, body.work_order_id, for_update=True)
        if wo.facility_id != part.facility_id:
            raise Unprocessable("Part and work order belong to different facilities", code="FACILITY_MISMATCH")
        if wo.status not in ("APPROVED", "ASSIGNED", "IN_PROGRESS", "UNDER_REVIEW"):
            raise Conflict(f"Parts cannot be moved for a {wo.status} work order", code="INVALID_STATE")
        if ctx.is_technician_only and wo.assignee_id != ctx.user_id:
            raise NotFound("Work order not found")
        if body.action != "RESERVE" and not ctx.is_technician_only and not ctx.manages_facility(wo.facility_id):
            raise Forbidden("Not allowed")
        if body.action == "CONSUME" and wo.status != "IN_PROGRESS":
            raise Conflict("Parts are consumed while the work is in progress", code="INVALID_STATE")
        outstanding = reservation_balances(db, wo.id).get(part.id, {}).get("outstanding", 0)
        if body.action == "RESERVE":
            available = part.quantity_on_hand - part.quantity_reserved
            if body.quantity > available:
                raise Conflict(f"Only {available} available", code="INSUFFICIENT_STOCK", details={"available": available})
            part.quantity_reserved += body.quantity
        elif body.action == "CONSUME":
            if body.quantity > outstanding:
                raise Conflict(f"Only {outstanding} reserved for this work order", code="INSUFFICIENT_RESERVATION", details={"outstanding": outstanding})
            part.quantity_reserved -= body.quantity
            part.quantity_on_hand -= body.quantity
        else:  # RELEASE
            if body.quantity > outstanding:
                raise Conflict(f"Only {outstanding} reserved for this work order", code="INSUFFICIENT_RESERVATION", details={"outstanding": outstanding})
            part.quantity_reserved -= body.quantity
    tx = SparePartTransaction(part_id=part.id, work_order_id=body.work_order_id, action=body.action, quantity=body.quantity, actor_id=ctx.user_id, idempotency_key=body.idempotency_key)
    db.add(tx)
    db.flush()
    audit.record(db, org_id=ctx.org_id, facility_id=part.facility_id, actor_id=ctx.user_id, entity_type="spare_part", entity_id=part.id, action=f"part.{body.action.lower()}", metadata={"quantity": body.quantity, "work_order_id": str(body.work_order_id) if body.work_order_id else None}, request_id=ctx.request_id)
    if part.quantity_on_hand - part.quantity_reserved <= part.reorder_level:
        live.queue(db, "part.low_stock", part.facility_id, part_id=part.id, sku=part.sku, available=part.quantity_on_hand - part.quantity_reserved)
    cache.invalidate(ctx.org_id, "analytics")
    return tx, part, True
