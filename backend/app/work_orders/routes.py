import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Header, Query, Response
from sqlalchemy import ColumnElement, String, and_, cast, func, or_, select
from sqlalchemy.orm import Session, aliased

from app.assets.models import Equipment
from app.auth.access import AuthContext
from app.auth.models import User
from app.auth.schemas import Page
from app.core import rate_limit
from app.core.errors import Unprocessable
from app.core.query import like_pattern
from app.dependencies import get_db, require
from app.work_orders import service, state
from app.work_orders.models import MaintenanceSchedule, SparePart, WorkOrder, WorkOrderHistory
from app.work_orders.schemas import (
    HistoryEntry,
    PartOut,
    PartTransactionIn,
    PartTransactionOut,
    PartUse,
    ScheduleOut,
    TransitionIn,
    WorkOrderCreate,
    WorkOrderOut,
)

router = APIRouter(tags=["work orders"])


def part_out(p: SparePart) -> PartOut:
    available = p.quantity_on_hand - p.quantity_reserved
    return PartOut(id=p.id, facility_id=p.facility_id, sku=p.sku, name=p.name, unit_cost=p.unit_cost, quantity_on_hand=p.quantity_on_hand,
                   quantity_reserved=p.quantity_reserved, quantity_available=available, reorder_level=p.reorder_level, below_reorder=available <= p.reorder_level, updated_at=p.updated_at)


def _schedule_rows(db: Session, where: list) -> list[ScheduleOut]:  # type: ignore[type-arg]
    tech = aliased(User)
    rows = db.execute(
        select(MaintenanceSchedule, WorkOrder, Equipment.asset_tag, tech.full_name)
        .join(WorkOrder, WorkOrder.id == MaintenanceSchedule.work_order_id)
        .join(Equipment, Equipment.id == WorkOrder.equipment_id)
        .join(tech, tech.id == MaintenanceSchedule.technician_id)
        .where(and_(*where))
        .order_by(MaintenanceSchedule.start_at)
        .limit(500)
    ).all()
    return [
        ScheduleOut(id=s.id, work_order_id=w.id, work_order_number=w.number, work_order_title=w.title, equipment_id=w.equipment_id, asset_tag=tag,
                    technician_id=s.technician_id, technician_name=name, start_at=s.start_at, end_at=s.end_at, status=s.status, priority=w.priority)
        for s, w, tag, name in rows
    ]


def to_out(db: Session, ctx: AuthContext, rows: list[WorkOrder], detail: bool = False) -> list[WorkOrderOut]:
    eq = {e.id: e for e in db.scalars(select(Equipment).where(Equipment.id.in_({w.equipment_id for w in rows})))}
    names: dict[uuid.UUID, str] = dict(db.execute(select(User.id, User.full_name).where(User.id.in_({w.assignee_id for w in rows if w.assignee_id}))).all())  # type: ignore[arg-type]
    out = []
    for w in rows:
        actor = service.actor_for(ctx, w)
        item = WorkOrderOut(
            id=w.id, number=w.number, facility_id=w.facility_id, equipment_id=w.equipment_id, asset_tag=eq[w.equipment_id].asset_tag, equipment_name=eq[w.equipment_id].name,
            alert_id=w.alert_id, title=w.title, description=w.description, reason=w.reason, priority=w.priority, status=w.status, due_at=w.due_at,
            assignee_id=w.assignee_id, assignee_name=names.get(w.assignee_id) if w.assignee_id else None, approved_by=w.approved_by, started_at=w.started_at, submitted_at=w.submitted_at,
            completed_at=w.completed_at, repair_notes=w.repair_notes, review_notes=w.review_notes, cancel_reason=w.cancel_reason, version=w.version,
            created_by=w.created_by, created_at=w.created_at, updated_at=w.updated_at, allowed_transitions=state.allowed_targets(w.status, actor),
        )
        if detail:
            actor_user = aliased(User)
            hist = db.execute(
                select(WorkOrderHistory, actor_user.full_name).outerjoin(actor_user, actor_user.id == WorkOrderHistory.actor_id)
                .where(WorkOrderHistory.work_order_id == w.id).order_by(WorkOrderHistory.id)
            ).all()
            item.history = [HistoryEntry(old_status=h.old_status, new_status=h.new_status, actor=n, reason=h.reason, created_at=h.created_at) for h, n in hist]
            item.schedule = _schedule_rows(db, [MaintenanceSchedule.work_order_id == w.id])
            balances = service.reservation_balances(db, w.id)
            parts = {p.id: p for p in db.scalars(select(SparePart).where(SparePart.id.in_(balances)))}
            item.parts = [PartUse(part_id=pid, sku=parts[pid].sku, name=parts[pid].name, reserved=b["reserved"], consumed=b["consumed"], released=b["released"], unit_cost=parts[pid].unit_cost) for pid, b in balances.items()]
            if ctx.is_admin:
                item.allowed_transitions = sorted(set(item.allowed_transitions) | {f"override:{t}" for t in state.override_targets(w.status, actor)})
        out.append(item)
    return out


@router.get("/work-orders", response_model=Page[WorkOrderOut])
def list_work_orders(
    status: list[str] | None = Query(default=None),
    priority: str | None = Query(default=None, pattern="^(LOW|MEDIUM|HIGH|CRITICAL)$"),
    equipment_id: uuid.UUID | None = None,
    assignee_id: uuid.UUID | None = None,
    facility_id: uuid.UUID | None = None,
    q: str | None = Query(default=None, max_length=100),
    mine: bool = False,
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=100_000),
    ctx: AuthContext = Depends(require("work_orders.read")),
    db: Session = Depends(get_db),
) -> Page[WorkOrderOut]:
    where = [service.visible_filter(ctx)]
    if status:
        bad = set(status) - set(state.OPEN_STATUSES) - {"COMPLETED", "CANCELLED"}
        if bad:
            raise Unprocessable(f"Unknown status {sorted(bad)}")
        where.append(WorkOrder.status.in_(status))
    if priority:
        where.append(WorkOrder.priority == priority)
    if equipment_id:
        where.append(WorkOrder.equipment_id == equipment_id)
    if assignee_id:
        where.append(WorkOrder.assignee_id == assignee_id)
    if facility_id:
        where.append(WorkOrder.facility_id == facility_id)
    if mine:
        where.append(WorkOrder.assignee_id == ctx.user_id)
    if q:
        p = like_pattern(q)
        where.append(or_(func.lower(WorkOrder.title).like(p), cast(WorkOrder.number, String).like(p)))
    total = db.scalar(select(func.count()).select_from(WorkOrder).where(and_(*where))) or 0
    prio = func.array_position(["CRITICAL", "HIGH", "MEDIUM", "LOW"], WorkOrder.priority)
    rows = list(db.scalars(select(WorkOrder).where(and_(*where)).order_by(prio, WorkOrder.due_at.asc().nulls_last(), WorkOrder.number.desc()).limit(limit).offset(offset)))
    return Page[WorkOrderOut](items=to_out(db, ctx, rows), total=total, limit=limit, offset=offset)


@router.post("/work-orders", response_model=WorkOrderOut, status_code=201)
def create_work_order(
    body: WorkOrderCreate,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key", min_length=8, max_length=80),
    ctx: AuthContext = Depends(require("work_orders.create")),
    db: Session = Depends(get_db),
) -> WorkOrderOut:
    rate_limit.check("write", str(ctx.user_id))
    wo, created = service.create(db, ctx, body, idempotency_key)
    if not created:
        response.status_code = 200
    return to_out(db, ctx, [wo], detail=True)[0]


@router.get("/work-orders/{wo_id}", response_model=WorkOrderOut)
def get_work_order(wo_id: uuid.UUID, ctx: AuthContext = Depends(require("work_orders.read")), db: Session = Depends(get_db)) -> WorkOrderOut:
    return to_out(db, ctx, [service.get_visible(db, ctx, wo_id)], detail=True)[0]


@router.post("/work-orders/{wo_id}/transition", response_model=WorkOrderOut)
def transition(wo_id: uuid.UUID, body: TransitionIn, ctx: AuthContext = Depends(require("work_orders.read")), db: Session = Depends(get_db)) -> WorkOrderOut:
    rate_limit.check("write", str(ctx.user_id))
    wo = service.transition(db, ctx, wo_id, body)
    return to_out(db, ctx, [wo], detail=True)[0]


@router.get("/technicians")
def technicians(facility_id: uuid.UUID, ctx: AuthContext = Depends(require("work_orders.assign")), db: Session = Depends(get_db)) -> list[dict[str, str]]:
    from app.auth.models import FacilityMembership, Role, UserRole  # noqa: PLC0415

    if not ctx.manages_facility(facility_id):
        return []
    rows = db.execute(
        select(User.id, User.full_name, User.email).join(UserRole, UserRole.user_id == User.id).join(Role, Role.id == UserRole.role_id)
        .join(FacilityMembership, FacilityMembership.user_id == User.id)
        .where(Role.name == "TECHNICIAN", FacilityMembership.facility_id == facility_id, User.active.is_(True)).order_by(User.full_name)
    ).all()
    return [{"id": str(r.id), "full_name": r.full_name, "email": r.email} for r in rows]


@router.get("/maintenance/schedule", response_model=list[ScheduleOut])
def schedule(
    start: datetime = Query(alias="from"),
    end: datetime = Query(alias="to"),
    technician_id: uuid.UUID | None = None,
    facility_id: uuid.UUID | None = None,
    include_cancelled: bool = False,
    ctx: AuthContext = Depends(require("schedule.read")),
    db: Session = Depends(get_db),
) -> list[ScheduleOut]:
    if end <= start or (end - start).days > 92:
        raise Unprocessable("'to' must be after 'from' and the range at most 92 days")
    where = [MaintenanceSchedule.start_at < end, MaintenanceSchedule.end_at > start, service.visible_filter(ctx)]
    if not include_cancelled:
        where.append(MaintenanceSchedule.status != "CANCELLED")
    if technician_id:
        where.append(MaintenanceSchedule.technician_id == technician_id)
    if facility_id:
        where.append(WorkOrder.facility_id == facility_id)
    return _schedule_rows(db, where)


@router.get("/parts", response_model=Page[PartOut])
def list_parts(
    facility_id: uuid.UUID | None = None,
    q: str | None = Query(default=None, max_length=100),
    low_stock: bool = False,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    ctx: AuthContext = Depends(require("parts.read")),
    db: Session = Depends(get_db),
) -> Page[PartOut]:
    where: list[ColumnElement[bool]] = [SparePart.facility_id.in_(ctx.facility_ids or {uuid.UUID(int=0)})]
    if facility_id:
        where.append(SparePart.facility_id == facility_id)
    if q:
        p = like_pattern(q)
        where.append(or_(func.lower(SparePart.name).like(p), func.lower(SparePart.sku).like(p)))
    if low_stock:
        where.append(SparePart.quantity_on_hand - SparePart.quantity_reserved <= SparePart.reorder_level)
    total = db.scalar(select(func.count()).select_from(SparePart).where(and_(*where))) or 0
    rows = db.scalars(select(SparePart).where(and_(*where)).order_by(SparePart.sku).limit(limit).offset(offset))
    return Page[PartOut](items=[part_out(p) for p in rows], total=total, limit=limit, offset=offset)


@router.post("/parts/{part_id}/transactions", response_model=PartTransactionOut, status_code=201)
def part_transaction(part_id: uuid.UUID, body: PartTransactionIn, response: Response, ctx: AuthContext = Depends(require("parts.read")), db: Session = Depends(get_db)) -> PartTransactionOut:
    rate_limit.check("write", str(ctx.user_id))
    tx, part, created = service.part_transaction(db, ctx, part_id, body)
    if not created:
        response.status_code = 200
    return PartTransactionOut(id=tx.id, part=part_out(part), action=tx.action, quantity=tx.quantity, work_order_id=tx.work_order_id, created_at=tx.created_at, replayed=not created)
