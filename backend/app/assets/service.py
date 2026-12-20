"""Equipment lifecycle and idempotent telemetry ingestion."""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.assets.models import Equipment, EquipmentType, SensorReading
from app.assets.schemas import EquipmentCreate, EquipmentUpdate, IngestOut, IngestRejected, ReadingIn
from app.auth.access import AuthContext, get_visible_equipment, require_facility
from app.auth.models import Facility
from app.core import audit, cache
from app.core.errors import Conflict, NotFound
from app.notifications import live, outbox
from app.predictions.features import CMAPSS_FIELDS, CMAPSS_SCHEMA
from app.work_orders.models import WorkOrder

SCHEMA_FIELDS = {CMAPSS_SCHEMA: set(CMAPSS_FIELDS)}
OPEN_WO = ("CREATED", "APPROVED", "ASSIGNED", "IN_PROGRESS", "UNDER_REVIEW")


def create_equipment(db: Session, ctx: AuthContext, body: EquipmentCreate) -> Equipment:
    ctx.require("assets.write")
    require_facility(ctx, body.facility_id, manage=True)
    eq_type = db.get(EquipmentType, body.type_id)
    if eq_type is None or eq_type.organization_id != ctx.org_id:
        raise NotFound("Equipment type not found")
    equipment = Equipment(
        facility_id=body.facility_id, type_id=body.type_id, asset_tag=body.asset_tag.upper(), serial_number=body.serial_number,
        name=body.name, installed_at=body.installed_at, created_by=ctx.user_id,
    )
    db.add(equipment)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise Conflict("Asset tag or serial number already exists", code="DUPLICATE_ASSET") from None
    audit.record(db, org_id=ctx.org_id, facility_id=body.facility_id, actor_id=ctx.user_id, entity_type="equipment", entity_id=equipment.id, action="equipment.created", metadata={"asset_tag": equipment.asset_tag}, request_id=ctx.request_id)
    cache.invalidate(ctx.org_id, "dashboard")
    return equipment


def _locked_for_change(db: Session, ctx: AuthContext, equipment_id: uuid.UUID, version: int) -> Equipment:
    ctx.require("assets.write")
    equipment = get_visible_equipment(ctx, db, equipment_id, for_update=True)
    require_facility(ctx, equipment.facility_id, manage=True)
    if equipment.version != version:
        raise Conflict("This asset was changed by someone else; reload and try again", code="STALE_VERSION", details={"current_version": equipment.version})
    return equipment


def update_equipment(db: Session, ctx: AuthContext, equipment_id: uuid.UUID, body: EquipmentUpdate) -> Equipment:
    equipment = _locked_for_change(db, ctx, equipment_id, body.version)
    if equipment.status == "ARCHIVED":
        raise Conflict("Archived assets are read-only", code="ARCHIVED")
    changes: dict[str, Any] = {}
    for field in ("name", "serial_number", "status", "installed_at"):
        value = getattr(body, field)
        if value is not None and value != getattr(equipment, field):
            changes[field] = [str(getattr(equipment, field)), str(value)]
            setattr(equipment, field, value)
    if changes:
        equipment.version += 1
        try:
            db.flush()
        except IntegrityError:
            db.rollback()
            raise Conflict("Serial number already exists for this equipment type", code="DUPLICATE_ASSET") from None
        audit.record(db, org_id=ctx.org_id, facility_id=equipment.facility_id, actor_id=ctx.user_id, entity_type="equipment", entity_id=equipment.id, action="equipment.updated", metadata=changes, request_id=ctx.request_id)
        cache.invalidate(ctx.org_id, "dashboard")
    return equipment


def archive_equipment(db: Session, ctx: AuthContext, equipment_id: uuid.UUID, version: int) -> Equipment:
    equipment = _locked_for_change(db, ctx, equipment_id, version)
    if equipment.status == "ARCHIVED":
        return equipment
    open_orders = db.scalar(select(func.count()).select_from(WorkOrder).where(WorkOrder.equipment_id == equipment.id, WorkOrder.status.in_(OPEN_WO))) or 0
    if open_orders:
        raise Conflict("Close or cancel open work orders before archiving", code="OPEN_WORK_ORDERS")
    equipment.status = "ARCHIVED"
    equipment.archived_at = datetime.now(UTC)
    equipment.version += 1
    audit.record(db, org_id=ctx.org_id, facility_id=equipment.facility_id, actor_id=ctx.user_id, entity_type="equipment", entity_id=equipment.id, action="equipment.archived", request_id=ctx.request_id)
    cache.invalidate(ctx.org_id, "dashboard")
    return equipment


def ingest(db: Session, ctx: AuthContext, readings: list[ReadingIn]) -> tuple[IngestOut, bool]:
    """Validate and store each reading at most once; queue one prediction per asset at its newest new cycle."""
    ctx.require("sensors.ingest")
    rejected: list[IngestRejected] = []
    accepted = duplicates = 0
    newest: dict[uuid.UUID, int] = {}
    equipment_cache: dict[uuid.UUID, tuple[Equipment, EquipmentType] | None] = {}
    facility_of: dict[uuid.UUID, uuid.UUID] = {}
    by_equipment: dict[uuid.UUID, int] = defaultdict(int)

    for index, r in enumerate(readings):
        if r.equipment_id not in equipment_cache:
            eq = db.scalar(select(Equipment).where(Equipment.id == r.equipment_id, Equipment.facility_id.in_(ctx.facility_ids or {uuid.UUID(int=0)})))
            if eq is None or not ctx.manages_facility(eq.facility_id):
                equipment_cache[r.equipment_id] = None
            else:
                eq_type = db.get(EquipmentType, eq.type_id)
                assert eq_type is not None
                equipment_cache[r.equipment_id] = (eq, eq_type)
        found = equipment_cache[r.equipment_id]
        if found is None:
            rejected.append(IngestRejected(index=index, source_id=r.source_id, reason="UNKNOWN_EQUIPMENT"))
            continue
        eq, eq_type = found
        if eq.status == "ARCHIVED":
            rejected.append(IngestRejected(index=index, source_id=r.source_id, reason="EQUIPMENT_ARCHIVED"))
            continue
        if r.sensor_schema != eq_type.sensor_schema or r.sensor_schema not in SCHEMA_FIELDS:
            rejected.append(IngestRejected(index=index, source_id=r.source_id, reason="UNSUPPORTED_SCHEMA"))
            continue
        expected = SCHEMA_FIELDS[r.sensor_schema]
        if set(r.values) != expected:
            missing, extra = sorted(expected - set(r.values)), sorted(set(r.values) - expected)
            rejected.append(IngestRejected(index=index, source_id=r.source_id, reason=f"FIELD_MISMATCH missing={missing[:5]} unexpected={extra[:5]}"))
            continue
        new_id = db.execute(
            insert(SensorReading)
            .values(equipment_id=eq.id, source_id=r.source_id, cycle=r.cycle, observed_at=r.observed_at, sensor_schema=r.sensor_schema, sensor_values=r.values)
            .on_conflict_do_nothing()
            .returning(SensorReading.id)
        ).scalar_one_or_none()
        if new_id is not None:
            accepted += 1
            by_equipment[eq.id] += 1
            facility_of[eq.id] = eq.facility_id
            newest[eq.id] = max(newest.get(eq.id, 0), r.cycle)
            continue
        existing = db.scalar(select(SensorReading.source_id).where(SensorReading.equipment_id == eq.id, SensorReading.source_id == r.source_id))
        if existing is not None:
            duplicates += 1  # same source key: idempotent replay
        else:
            rejected.append(IngestRejected(index=index, source_id=r.source_id, reason="CYCLE_ALREADY_RECORDED"))

    queued = 0
    for equipment_id, cycle in newest.items():
        if outbox.enqueue(db, outbox.EVENT_PREDICT, {"equipment_id": str(equipment_id), "cycle": cycle}, f"predict:{equipment_id}:{cycle}"):
            queued += 1
        live.queue(db, "reading.ingested", facility_of[equipment_id], equipment_id=equipment_id, cycle=cycle, count=by_equipment[equipment_id])
    return IngestOut(accepted=accepted, duplicates=duplicates, rejected=rejected, predictions_queued=queued), accepted > 0


def facility_name(db: Session, facility_id: uuid.UUID) -> str:
    f = db.get(Facility, facility_id)
    return f.name if f else ""
