"""Alerts (deduplicated), notifications (deduplicated, optional email) and acknowledgement."""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime

from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.assets.models import Equipment
from app.auth.access import AuthContext
from app.auth.models import Facility, FacilityMembership, NotificationPreference, Role, User, UserRole
from app.core import audit, cache
from app.core.errors import Conflict, NotFound
from app.notifications import live, outbox
from app.notifications.models import Alert, Notification
from app.predictions.models import FailurePrediction, RulPrediction

log = logging.getLogger("predictai.alerts")
SEVERITY_RANK = {"WARNING": 1, "CRITICAL": 2}


def dedup_key(equipment_id: uuid.UUID) -> str:
    return f"failure-risk:{equipment_id}"


def recipients(db: Session, facility_id: uuid.UUID, org_id: uuid.UUID) -> list[User]:
    """Managers of the facility and the organization's administrators (active accounts only)."""
    managers = select(FacilityMembership.user_id).where(FacilityMembership.facility_id == facility_id)
    return list(
        db.scalars(
            select(User)
            .join(UserRole, UserRole.user_id == User.id)
            .join(Role, Role.id == UserRole.role_id)
            .where(
                User.org_id == org_id,
                User.active.is_(True),
                or_((Role.name == "ADMIN"), (Role.name == "MANAGER") & User.id.in_(managers)),
            )
            .distinct()
        )
    )


def notify(db: Session, user: User, *, title: str, body: str, dedup: str, alert_id: uuid.UUID | None = None, work_order_id: uuid.UUID | None = None, severity: str = "WARNING") -> None:
    """In-app always; email additionally when the user opted in for this severity. Both deduplicated."""
    ids = []
    channels = ["IN_APP"]
    pref = db.get(NotificationPreference, user.id)
    if pref and pref.email_enabled and SEVERITY_RANK.get(severity, 1) >= SEVERITY_RANK[pref.min_severity]:
        channels.append("EMAIL")
    for ch in channels:
        new_id = db.execute(
            insert(Notification)
            .values(user_id=user.id, alert_id=alert_id, work_order_id=work_order_id, channel=ch, title=title, body=body,
                    dedup_key=f"{dedup}:{user.id}:{ch}", status="SENT" if ch == "IN_APP" else "PENDING",
                    sent_at=datetime.now(UTC) if ch == "IN_APP" else None)
            .on_conflict_do_nothing(index_elements=["dedup_key"])
            .returning(Notification.id)
        ).scalar_one_or_none()
        if new_id is not None and ch == "EMAIL":
            ids.append(new_id)
    for nid in ids:
        outbox.enqueue(db, outbox.EVENT_NOTIFY, {"notification_id": str(nid)}, f"email:{nid}")


def raise_alert(db: Session, prediction: FailurePrediction, recommended_action: str) -> tuple[Alert | None, bool]:
    """Create or escalate the single active alert for this asset. Returns (alert, created)."""
    if prediction.risk_level == "LOW":
        return None, False
    equipment = db.get(Equipment, prediction.equipment_id)
    assert equipment is not None
    facility = db.get(Facility, equipment.facility_id)
    assert facility is not None
    key = dedup_key(equipment.id)
    rul = db.get(RulPrediction, prediction.rul_prediction_id) if prediction.rul_prediction_id else None
    rul_text = f", predicted RUL {rul.predicted_rul_cycles:.0f} cycles" if rul is not None else ""
    message = f"{equipment.asset_tag}: {prediction.probability:.0%} failure risk within {prediction.horizon_cycles} cycles{rul_text} (cycle {prediction.cycle})"
    new_id = db.execute(
        insert(Alert)
        .values(facility_id=equipment.facility_id, equipment_id=equipment.id, prediction_id=prediction.id, severity=prediction.risk_level,
                dedup_key=key, message=message, recommended_action=recommended_action)
        .on_conflict_do_nothing(index_elements=["dedup_key"], index_where=Alert.status.in_(["OPEN", "ACKNOWLEDGED"]))
        .returning(Alert.id)
    ).scalar_one_or_none()
    if new_id is not None:
        alert = db.get(Alert, new_id)
        assert alert is not None
        for user in recipients(db, equipment.facility_id, facility.organization_id):
            notify(db, user, title=f"{prediction.risk_level.title()} risk: {equipment.name}", body=message, dedup=f"alert:{alert.id}", alert_id=alert.id, severity=prediction.risk_level)
        live.queue(db, "alert.created", equipment.facility_id, equipment_id=equipment.id, alert_id=alert.id, severity=alert.severity)
        cache.invalidate(facility.organization_id, "dashboard")
        return alert, True
    alert = db.scalar(select(Alert).where(Alert.dedup_key == key, Alert.status.in_(["OPEN", "ACKNOWLEDGED"])).with_for_update())
    if alert is None:  # resolved between the insert and this read
        return None, False
    if alert.prediction_id != prediction.id:
        alert.occurrences += 1
        alert.prediction_id = prediction.id
        alert.message = message
        if SEVERITY_RANK[prediction.risk_level] > SEVERITY_RANK[alert.severity]:
            alert.severity = prediction.risk_level
            alert.recommended_action = recommended_action
            for user in recipients(db, equipment.facility_id, facility.organization_id):
                notify(db, user, title=f"Escalated to critical: {equipment.name}", body=message, dedup=f"alert:{alert.id}:critical", alert_id=alert.id, severity="CRITICAL")
        live.queue(db, "alert.updated", equipment.facility_id, equipment_id=equipment.id, alert_id=alert.id, severity=alert.severity)
    return alert, False


def acknowledge(db: Session, ctx: AuthContext, alert_id: uuid.UUID) -> Alert:
    ctx.require("alerts.ack")
    alert = db.scalar(select(Alert).where(Alert.id == alert_id).with_for_update())
    if alert is None or not ctx.manages_facility(alert.facility_id):
        raise NotFound("Alert not found")
    if alert.status == "RESOLVED":
        raise Conflict("Alert is already resolved", code="INVALID_STATE")
    if alert.status == "OPEN":
        alert.status = "ACKNOWLEDGED"
        alert.acknowledged_by = ctx.user_id
        alert.acknowledged_at = datetime.now(UTC)
        audit.record(db, org_id=ctx.org_id, facility_id=alert.facility_id, actor_id=ctx.user_id, entity_type="alert", entity_id=alert.id, action="alert.acknowledged", request_id=ctx.request_id)
        live.queue(db, "alert.updated", alert.facility_id, equipment_id=alert.equipment_id, alert_id=alert.id, status=alert.status)
    return alert


def resolve_for_work_order(db: Session, alert_id: uuid.UUID, actor_id: uuid.UUID) -> None:
    alert = db.scalar(select(Alert).where(Alert.id == alert_id).with_for_update())
    if alert is not None and alert.status != "RESOLVED":
        alert.status = "RESOLVED"
        alert.resolved_at = datetime.now(UTC)
        if alert.acknowledged_by is None:
            alert.acknowledged_by, alert.acknowledged_at = actor_id, alert.resolved_at
        live.queue(db, "alert.updated", alert.facility_id, equipment_id=alert.equipment_id, alert_id=alert.id, status="RESOLVED")


def acknowledge_if_open(db: Session, ctx: AuthContext, alert_id: uuid.UUID) -> None:
    """Opening a work order for an alert counts as acknowledging it."""
    alert = db.get(Alert, alert_id)
    if alert is not None and alert.status == "OPEN" and ctx.has("alerts.ack"):
        acknowledge(db, ctx, alert_id)
