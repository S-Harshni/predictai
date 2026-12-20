import asyncio
import json
import logging
import uuid
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, Query, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, ConfigDict
from sqlalchemy import and_, func, select, update
from sqlalchemy.orm import Session

from app.assets.models import Equipment
from app.auth.access import AuthContext, visible_equipment_filter
from app.auth.models import NotificationPreference
from app.auth.schemas import Page
from app.core.errors import NotFound
from app.core.redis import get_async_redis
from app.database import session_scope
from app.dependencies import authenticate_token, current_user, get_db, require
from app.notifications import live
from app.notifications import service as alerts
from app.notifications.models import Alert, Notification

log = logging.getLogger("predictai.ws")
router = APIRouter(tags=["alerts & notifications"])


class AlertOut(BaseModel):
    id: uuid.UUID
    facility_id: uuid.UUID
    equipment_id: uuid.UUID
    asset_tag: str
    equipment_name: str
    prediction_id: uuid.UUID | None
    severity: str
    status: str
    message: str
    recommended_action: str
    occurrences: int
    acknowledged_by: uuid.UUID | None
    acknowledged_at: datetime | None
    resolved_at: datetime | None
    created_at: datetime
    updated_at: datetime


class NotificationOut(BaseModel):
    id: uuid.UUID
    channel: str
    status: str
    title: str
    body: str
    alert_id: uuid.UUID | None
    work_order_id: uuid.UUID | None
    read_at: datetime | None
    created_at: datetime


class PreferenceIO(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email_enabled: bool
    min_severity: Literal["WARNING", "CRITICAL"]


def alert_out(a: Alert, eq: Equipment) -> AlertOut:
    return AlertOut(id=a.id, facility_id=a.facility_id, equipment_id=a.equipment_id, asset_tag=eq.asset_tag, equipment_name=eq.name, prediction_id=a.prediction_id,
                    severity=a.severity, status=a.status, message=a.message, recommended_action=a.recommended_action, occurrences=a.occurrences,
                    acknowledged_by=a.acknowledged_by, acknowledged_at=a.acknowledged_at, resolved_at=a.resolved_at, created_at=a.created_at, updated_at=a.updated_at)


@router.get("/alerts", response_model=Page[AlertOut])
def list_alerts(
    status: Literal["OPEN", "ACKNOWLEDGED", "RESOLVED", "ACTIVE"] | None = "ACTIVE",
    severity: Literal["WARNING", "CRITICAL"] | None = None,
    equipment_id: uuid.UUID | None = None,
    facility_id: uuid.UUID | None = None,
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    ctx: AuthContext = Depends(require("alerts.read")),
    db: Session = Depends(get_db),
) -> Page[AlertOut]:
    where = [visible_equipment_filter(ctx, db)]
    if status == "ACTIVE":
        where.append(Alert.status.in_(["OPEN", "ACKNOWLEDGED"]))
    elif status:
        where.append(Alert.status == status)
    if severity:
        where.append(Alert.severity == severity)
    if equipment_id:
        where.append(Alert.equipment_id == equipment_id)
    if facility_id:
        where.append(Alert.facility_id == facility_id)
    base = select(Alert, Equipment).join(Equipment, Equipment.id == Alert.equipment_id).where(and_(*where))
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    sev = func.array_position(["CRITICAL", "WARNING"], Alert.severity)
    rows = db.execute(base.order_by(sev, Alert.created_at.desc(), Alert.id).limit(limit).offset(offset)).all()
    return Page[AlertOut](items=[alert_out(a, e) for a, e in rows], total=total, limit=limit, offset=offset)


@router.post("/alerts/{alert_id}/ack", response_model=AlertOut)
def ack(alert_id: uuid.UUID, ctx: AuthContext = Depends(require("alerts.ack")), db: Session = Depends(get_db)) -> AlertOut:
    a = alerts.acknowledge(db, ctx, alert_id)
    eq = db.get(Equipment, a.equipment_id)
    assert eq is not None
    return alert_out(a, eq)


@router.get("/notifications", response_model=Page[NotificationOut])
def list_notifications(
    unread: bool = True,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    ctx: AuthContext = Depends(current_user),
    db: Session = Depends(get_db),
) -> Page[NotificationOut]:
    where = [Notification.user_id == ctx.user_id, Notification.channel == "IN_APP"]
    if unread:
        where.append(Notification.read_at.is_(None))
    total = db.scalar(select(func.count()).select_from(Notification).where(and_(*where))) or 0
    rows = db.scalars(select(Notification).where(and_(*where)).order_by(Notification.created_at.desc(), Notification.id).limit(limit).offset(offset))
    items = [NotificationOut(id=n.id, channel=n.channel, status=n.status, title=n.title, body=n.body, alert_id=n.alert_id, work_order_id=n.work_order_id, read_at=n.read_at, created_at=n.created_at) for n in rows]
    return Page[NotificationOut](items=items, total=total, limit=limit, offset=offset)


@router.post("/notifications/{notification_id}/read", status_code=204)
def mark_read(notification_id: uuid.UUID, ctx: AuthContext = Depends(current_user), db: Session = Depends(get_db)) -> None:
    n = db.scalar(select(Notification).where(Notification.id == notification_id, Notification.user_id == ctx.user_id))
    if n is None:
        raise NotFound("Notification not found")
    if n.read_at is None:
        n.read_at = datetime.now(UTC)


@router.post("/notifications/read-all", status_code=204)
def mark_all_read(ctx: AuthContext = Depends(current_user), db: Session = Depends(get_db)) -> None:
    db.execute(update(Notification).where(Notification.user_id == ctx.user_id, Notification.read_at.is_(None)).values(read_at=datetime.now(UTC)))


@router.get("/notifications/preferences", response_model=PreferenceIO)
def get_preferences(ctx: AuthContext = Depends(current_user), db: Session = Depends(get_db)) -> PreferenceIO:
    p = db.get(NotificationPreference, ctx.user_id)
    return PreferenceIO(email_enabled=p.email_enabled, min_severity=p.min_severity) if p else PreferenceIO(email_enabled=False, min_severity="CRITICAL")  # type: ignore[arg-type]


@router.put("/notifications/preferences", response_model=PreferenceIO)
def put_preferences(body: PreferenceIO, ctx: AuthContext = Depends(current_user), db: Session = Depends(get_db)) -> PreferenceIO:
    p = db.get(NotificationPreference, ctx.user_id)
    if p is None:
        db.add(NotificationPreference(user_id=ctx.user_id, email_enabled=body.email_enabled, min_severity=body.min_severity))
    else:
        p.email_enabled, p.min_severity = body.email_enabled, body.min_severity
    return body


@router.websocket("/ws")
async def websocket(ws: WebSocket) -> None:
    """Authenticated with the access token as the first message ({"token": ...}); events are filtered per user."""
    await ws.accept()
    try:
        first = json.loads(await asyncio.wait_for(ws.receive_text(), timeout=10))
        with session_scope() as db:
            ctx = authenticate_token(db, first.get("token"), None)
            technician_assets = {str(i) for i in ctx.assigned_equipment_ids(db)} if ctx.is_technician_only else None
    except Exception:
        await ws.close(code=4401)
        return
    channels = [live.channel(f) for f in ctx.facility_ids]
    pubsub = get_async_redis().pubsub()
    await pubsub.subscribe(*channels) if channels else None
    await ws.send_json({"type": "ready", "facilities": [str(f) for f in ctx.facility_ids]})

    async def pump() -> None:
        async for message in pubsub.listen():
            if message.get("type") != "message":
                continue
            payload = json.loads(message["data"])
            if technician_assets is not None:
                eq = payload.get("equipment_id")
                if payload["type"] == "work_order.updated" and eq:
                    technician_assets.add(eq)  # may be a newly assigned asset; the API re-checks on refetch
                elif eq is None or eq not in technician_assets:
                    continue
            await ws.send_json(payload)

    task = asyncio.create_task(pump())
    try:
        while True:
            msg = await ws.receive_text()
            if msg == "ping":
                await ws.send_text("pong")
    except WebSocketDisconnect:
        pass
    finally:
        task.cancel()
        await pubsub.aclose()
