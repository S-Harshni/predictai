import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import and_, column, func, or_, select, text
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Session

from app.assets import service
from app.assets.models import Equipment, EquipmentType, FailureHistory, SensorReading
from app.assets.schemas import (
    EquipmentCreate,
    EquipmentOut,
    EquipmentTypeOut,
    EquipmentUpdate,
    HistoryOut,
    IngestIn,
    IngestOut,
    LatestRisk,
    PredictionOut,
    PredictionPage,
    ReadingOut,
    ReadingPage,
    VersionIn,
)
from app.auth.access import AuthContext, get_visible_equipment, visible_equipment_filter
from app.auth.models import Facility, User
from app.auth.schemas import Page
from app.core import rate_limit
from app.core.query import like_pattern
from app.dependencies import get_db, require
from app.notifications.models import Alert
from app.predictions.models import FailurePrediction, ModelRegistry, RulPrediction
from app.work_orders.models import MaintenanceLog, WorkOrder

router = APIRouter(tags=["assets"])


def _latest_risk(db: Session, ids: list[uuid.UUID]) -> dict[uuid.UUID, LatestRisk]:
    if not ids:
        return {}
    rows = db.execute(
        text(
            "SELECT equipment_id, cycle, probability, risk_level, predicted_rul_cycles, created_at "
            "FROM equipment_latest_risk_view WHERE equipment_id = ANY(:ids)"
        ),
        {"ids": ids},
    ).all()
    return {r.equipment_id: LatestRisk(cycle=r.cycle, probability=r.probability, risk_level=r.risk_level, predicted_rul_cycles=r.predicted_rul_cycles, created_at=r.created_at) for r in rows}


def to_out(db: Session, rows: list[Equipment]) -> list[EquipmentOut]:
    ids = [e.id for e in rows]
    risks = _latest_risk(db, ids)
    types = {t.id: t for t in db.scalars(select(EquipmentType).where(EquipmentType.id.in_({e.type_id for e in rows})))}
    facilities = {f.id: f.name for f in db.scalars(select(Facility).where(Facility.id.in_({e.facility_id for e in rows})))}
    alerts: dict[uuid.UUID, int] = dict(
        db.execute(select(Alert.equipment_id, func.count()).where(Alert.equipment_id.in_(ids), Alert.status.in_(["OPEN", "ACKNOWLEDGED"])).group_by(Alert.equipment_id)).all()  # type: ignore[arg-type]
    )
    latest: dict[uuid.UUID, int] = dict(db.execute(select(SensorReading.equipment_id, func.max(SensorReading.cycle)).where(SensorReading.equipment_id.in_(ids)).group_by(SensorReading.equipment_id)).all())  # type: ignore[arg-type]
    out = []
    for e in rows:
        t = types[e.type_id]
        out.append(
            EquipmentOut(
                id=e.id, asset_tag=e.asset_tag, serial_number=e.serial_number, name=e.name, status=e.status, facility_id=e.facility_id,
                facility_name=facilities.get(e.facility_id, ""), type_id=e.type_id, type_name=t.name, sensor_schema=t.sensor_schema,
                installed_at=e.installed_at, last_maintenance_at=e.last_maintenance_at, provenance=e.provenance, version=e.version,
                latest_risk=risks.get(e.id), latest_cycle=latest.get(e.id), open_alerts=int(alerts.get(e.id, 0)), created_at=e.created_at, updated_at=e.updated_at,
            )
        )
    return out


@router.get("/equipment-types", response_model=list[EquipmentTypeOut])
def equipment_types(ctx: AuthContext = Depends(require("assets.read")), db: Session = Depends(get_db)) -> list[EquipmentTypeOut]:
    rows = db.scalars(select(EquipmentType).where(EquipmentType.organization_id == ctx.org_id).order_by(EquipmentType.name))
    return [EquipmentTypeOut(id=t.id, name=t.name, sensor_schema=t.sensor_schema, description=t.description) for t in rows]


@router.get("/equipment", response_model=Page[EquipmentOut])
def list_equipment(
    q: str | None = Query(default=None, max_length=100),
    facility_id: uuid.UUID | None = None,
    status: str | None = Query(default=None, pattern="^(ACTIVE|UNDER_MAINTENANCE|OUT_OF_SERVICE|ARCHIVED)$"),
    type_id: uuid.UUID | None = None,
    risk_level: str | None = Query(default=None, pattern="^(LOW|WARNING|CRITICAL)$"),
    include_archived: bool = False,
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=100_000),
    ctx: AuthContext = Depends(require("assets.read")),
    db: Session = Depends(get_db),
) -> Page[EquipmentOut]:
    where = [visible_equipment_filter(ctx, db)]
    if q:
        p = like_pattern(q)
        where.append(or_(func.lower(Equipment.name).like(p), func.lower(Equipment.asset_tag).like(p), func.lower(Equipment.serial_number).like(p)))
    if facility_id:
        where.append(Equipment.facility_id == facility_id)
    if status:
        where.append(Equipment.status == status)
    elif not include_archived:
        where.append(Equipment.status != "ARCHIVED")
    if type_id:
        where.append(Equipment.type_id == type_id)
    if risk_level:
        where.append(Equipment.id.in_(text("SELECT equipment_id FROM equipment_latest_risk_view WHERE risk_level = :rl").bindparams(rl=risk_level).columns(column("equipment_id", PG_UUID(as_uuid=True)))))
    total = db.scalar(select(func.count()).select_from(Equipment).where(and_(*where))) or 0
    rows = list(db.scalars(select(Equipment).where(and_(*where)).order_by(Equipment.asset_tag, Equipment.id).limit(limit).offset(offset)))
    return Page[EquipmentOut](items=to_out(db, rows), total=total, limit=limit, offset=offset)


@router.post("/equipment", response_model=EquipmentOut, status_code=201)
def create_equipment(body: EquipmentCreate, ctx: AuthContext = Depends(require("assets.write")), db: Session = Depends(get_db)) -> EquipmentOut:
    rate_limit.check("write", str(ctx.user_id))
    return to_out(db, [service.create_equipment(db, ctx, body)])[0]


@router.get("/equipment/{equipment_id}", response_model=EquipmentOut)
def get_equipment(equipment_id: uuid.UUID, ctx: AuthContext = Depends(require("assets.read")), db: Session = Depends(get_db)) -> EquipmentOut:
    return to_out(db, [get_visible_equipment(ctx, db, equipment_id)])[0]


@router.patch("/equipment/{equipment_id}", response_model=EquipmentOut)
def update_equipment(equipment_id: uuid.UUID, body: EquipmentUpdate, ctx: AuthContext = Depends(require("assets.write")), db: Session = Depends(get_db)) -> EquipmentOut:
    return to_out(db, [service.update_equipment(db, ctx, equipment_id, body)])[0]


@router.post("/equipment/{equipment_id}/archive", response_model=EquipmentOut)
def archive_equipment(equipment_id: uuid.UUID, body: VersionIn, ctx: AuthContext = Depends(require("assets.write")), db: Session = Depends(get_db)) -> EquipmentOut:
    return to_out(db, [service.archive_equipment(db, ctx, equipment_id, body.version)])[0]


@router.get("/equipment/{equipment_id}/history", response_model=HistoryOut)
def equipment_history(equipment_id: uuid.UUID, ctx: AuthContext = Depends(require("assets.read")), db: Session = Depends(get_db)) -> HistoryOut:
    eq = get_visible_equipment(ctx, db, equipment_id)
    logs = db.scalars(select(MaintenanceLog).where(MaintenanceLog.equipment_id == eq.id).order_by(MaintenanceLog.actual_end.desc()).limit(50))
    failures = db.scalars(select(FailureHistory).where(FailureHistory.equipment_id == eq.id).order_by(FailureHistory.occurred_at.desc()).limit(50))
    orders = db.execute(
        select(WorkOrder, User.full_name).outerjoin(User, User.id == WorkOrder.assignee_id).where(WorkOrder.equipment_id == eq.id).order_by(WorkOrder.created_at.desc()).limit(50)
    ).all()
    return HistoryOut(
        maintenance=[{"id": str(m.id), "work_order_id": str(m.work_order_id) if m.work_order_id else None, "actual_start": m.actual_start, "actual_end": m.actual_end, "labor_hours": m.labor_hours, "labor_cost": m.labor_cost, "parts_cost": m.parts_cost, "maintenance_type": m.maintenance_type, "notes": m.notes, "provenance": m.provenance} for m in logs],
        failures=[{"id": str(f.id), "occurred_at": f.occurred_at, "failure_type": f.failure_type, "downtime_hours": f.downtime_hours, "provenance": f.provenance, "notes": f.notes} for f in failures],
        work_orders=[{"id": str(w.id), "number": w.number, "title": w.title, "status": w.status, "priority": w.priority, "assignee": name, "created_at": w.created_at, "completed_at": w.completed_at} for w, name in orders],
    )


@router.post("/sensors/ingest", response_model=IngestOut)
def ingest(body: IngestIn, response: Response, ctx: AuthContext = Depends(require("sensors.ingest")), db: Session = Depends(get_db)) -> IngestOut:
    rate_limit.check("ingest", str(ctx.user_id))
    out, created = service.ingest(db, ctx, body.readings)
    response.status_code = 201 if created else 200
    return out


@router.get("/equipment/{equipment_id}/sensors", response_model=ReadingPage)
def sensor_history(
    equipment_id: uuid.UUID,
    from_cycle: int | None = Query(default=None, ge=1),
    to_cycle: int | None = Query(default=None, ge=1),
    start: datetime | None = Query(default=None, alias="from"),
    end: datetime | None = Query(default=None, alias="to"),
    cursor: int | None = Query(default=None, ge=0, description="Return cycles after this one (keyset)"),
    limit: int = Query(default=200, ge=1, le=1000),
    ctx: AuthContext = Depends(require("assets.read")),
    db: Session = Depends(get_db),
) -> ReadingPage:
    eq = get_visible_equipment(ctx, db, equipment_id)
    where = [SensorReading.equipment_id == eq.id]
    if from_cycle:
        where.append(SensorReading.cycle >= from_cycle)
    if to_cycle:
        where.append(SensorReading.cycle <= to_cycle)
    if start:
        where.append(SensorReading.observed_at >= start)
    if end:
        where.append(SensorReading.observed_at <= end)
    if cursor is not None:
        where.append(SensorReading.cycle > cursor)
    rows = list(db.scalars(select(SensorReading).where(and_(*where)).order_by(SensorReading.cycle).limit(limit + 1)))
    page = rows[:limit]
    return ReadingPage(
        items=[ReadingOut(cycle=r.cycle, observed_at=r.observed_at, source_id=r.source_id, values=r.sensor_values) for r in page],
        next_cursor=page[-1].cycle if len(rows) > limit else None,
    )


@router.get("/equipment/{equipment_id}/predictions", response_model=PredictionPage)
def prediction_history(
    equipment_id: uuid.UUID,
    cursor: int | None = Query(default=None, ge=0, description="Return cycles before this one (keyset, newest first)"),
    limit: int = Query(default=100, ge=1, le=500),
    ctx: AuthContext = Depends(require("predictions.read")),
    db: Session = Depends(get_db),
) -> PredictionPage:
    eq = get_visible_equipment(ctx, db, equipment_id)
    fm, rm = ModelRegistry.__table__.alias("fm"), ModelRegistry.__table__.alias("rm")
    where = [FailurePrediction.equipment_id == eq.id]
    if cursor is not None:
        where.append(FailurePrediction.cycle < cursor)
    rows = db.execute(
        select(FailurePrediction, RulPrediction.predicted_rul_cycles, fm.c.version, rm.c.version)
        .join(fm, fm.c.id == FailurePrediction.model_id)
        .outerjoin(RulPrediction, RulPrediction.id == FailurePrediction.rul_prediction_id)
        .outerjoin(rm, rm.c.id == RulPrediction.model_id)
        .where(and_(*where))
        .order_by(FailurePrediction.cycle.desc(), FailurePrediction.created_at.desc())
        .limit(limit + 1)
    ).all()
    page = rows[:limit]
    items = [
        PredictionOut(id=p.id, cycle=p.cycle, probability=p.probability, horizon_cycles=p.horizon_cycles, risk_level=p.risk_level, predicted_rul_cycles=rul,
                      failure_model_version=fv, rul_model_version=rv, explanation=p.explanation, created_at=p.created_at)
        for p, rul, fv, rv in page
    ]
    return PredictionPage(items=items, next_cursor=page[-1][0].cycle if len(rows) > limit else None)
