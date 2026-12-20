"""Background jobs: outbox dispatch, inference after ingestion, e-mail notifications and CSV reports.

Every task can run more than once (at-least-once delivery) without duplicating effects: predictions,
alerts and notifications are protected by unique keys, reports by their status.
"""

from __future__ import annotations

import csv
import logging
import smtplib
import uuid
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from typing import Any
from urllib.parse import urlparse

from sqlalchemy import select, text, update
from sqlalchemy.exc import OperationalError

from app.analytics.models import ReportJob
from app.analytics.service import REPORT_TYPES
from app.assets.models import Equipment
from app.auth.models import User
from app.config import get_settings
from app.core import cache
from app.core.errors import AppError, ServiceUnavailable, Unprocessable
from app.database import session_scope
from app.notifications import live, outbox
from app.notifications import service as alerts
from app.notifications.models import FailedJob, Notification, OutboxEvent
from app.predictions import inference
from app.workers.celery_app import celery

log = logging.getLogger("predictai.worker")
MAX_OUTBOX_ATTEMPTS = 10
TASK_FOR_EVENT = {
    outbox.EVENT_PREDICT: "predictions.run",
    outbox.EVENT_NOTIFY: "notifications.email",
    outbox.EVENT_REPORT: "reports.generate",
}


def record_failure(task_name: str, task_id: str | None, payload: dict[str, Any], error: str, attempts: int) -> None:
    with session_scope() as db:
        db.add(FailedJob(task_name=task_name, task_id=task_id, payload=payload, error=error[:2000], attempts=attempts))
    log.error("job moved to failed_jobs", extra={"task": task_name, "attempts": attempts})


@celery.task(name="outbox.dispatch")
def dispatch_outbox(batch: int = 200) -> int:
    """Publish committed outbox rows to the broker. SKIP LOCKED lets several dispatchers run safely."""
    sent = 0
    with session_scope() as db:
        rows = db.scalars(
            select(OutboxEvent)
            .where(OutboxEvent.published_at.is_(None), OutboxEvent.attempts < MAX_OUTBOX_ATTEMPTS)
            .order_by(OutboxEvent.id)
            .limit(batch)
            .with_for_update(skip_locked=True)
        ).all()
        for row in rows:
            task = TASK_FOR_EVENT.get(row.event_type)
            try:
                if task is None:
                    raise ValueError(f"no handler for {row.event_type}")
                celery.send_task(task, kwargs=row.payload)
                row.published_at = datetime.now(UTC)
                sent += 1
            except Exception as exc:  # broker down or bad event: keep the row and retry on the next tick
                row.attempts += 1
                row.last_error = str(exc)[:500]
                if row.attempts >= MAX_OUTBOX_ATTEMPTS:
                    db.add(FailedJob(task_name="outbox.dispatch", task_id=str(row.id), payload={"event_type": row.event_type, **row.payload}, error=row.last_error, attempts=row.attempts))
    return sent


@celery.task(name="predictions.run", bind=True, max_retries=4)
def run_prediction(self, equipment_id: str, cycle: int) -> dict[str, Any] | None:  # type: ignore[no-untyped-def]
    """Score an asset at a cycle, store the prediction, raise/escalate the alert and notify live clients."""
    try:
        with session_scope() as db:
            eq = db.get(Equipment, uuid.UUID(equipment_id))
            if eq is None or eq.status == "ARCHIVED":
                return None
            try:
                result = inference.predict_equipment(db, eq, cycle)
            except Unprocessable as exc:  # e.g. fewer than 30 cycles yet: expected, not a failure
                log.info("prediction skipped", extra={"equipment_id": equipment_id, "cycle": cycle, "reason": exc.code})
                return None
            pred, created = inference.persist(db, result)
            alert_id = None
            if created:
                alert, _ = alerts.raise_alert(db, pred, result.recommended_action)
                alert_id = str(alert.id) if alert else None
                live.queue(db, "prediction.created", eq.facility_id, equipment_id=eq.id, cycle=cycle, risk_level=result.risk_level,
                           probability=result.failure_probability, rul=result.remaining_useful_life_cycles)
                org_id = db.scalar(text("SELECT organization_id FROM facilities WHERE id = :f"), {"f": eq.facility_id})
                cache.invalidate(org_id, "dashboard")
            return {"risk_level": result.risk_level, "created": created, "alert_id": alert_id}
    except (OperationalError, ServiceUnavailable) as exc:
        if self.request.retries >= self.max_retries:
            record_failure(self.name, self.request.id, {"equipment_id": equipment_id, "cycle": cycle}, repr(exc), self.request.retries + 1)
            return None
        raise self.retry(exc=exc, countdown=min(2 ** self.request.retries * 2, 60)) from exc
    except AppError:
        raise
    except Exception as exc:
        record_failure(self.name, self.request.id, {"equipment_id": equipment_id, "cycle": cycle}, repr(exc), self.request.retries + 1)
        raise


def _send_email(to: str, subject: str, body: str) -> None:
    url = urlparse(get_settings().smtp_url)
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = get_settings().mail_from, to, subject
    msg.set_content(body)
    with smtplib.SMTP(url.hostname or "localhost", url.port or 25, timeout=10) as smtp:
        if url.scheme == "smtp+starttls":
            smtp.starttls()
        if url.username:
            smtp.login(url.username, url.password or "")
        smtp.send_message(msg)


@celery.task(name="notifications.email", bind=True, max_retries=3)
def send_email_notification(self, notification_id: str) -> str:  # type: ignore[no-untyped-def]
    with session_scope() as db:
        n = db.scalar(select(Notification).where(Notification.id == uuid.UUID(notification_id)).with_for_update())
        if n is None or n.status == "SENT":
            return "skipped"
        if not get_settings().smtp_url:
            n.status, n.attempts = "FAILED", n.attempts + 1
            log.info("email disabled (SMTP_URL empty); in-app notification already delivered", extra={"notification_id": notification_id})
            return "disabled"
        user = db.get(User, n.user_id)
        assert user is not None
        try:
            _send_email(user.email, n.title, n.body)
        except (OSError, smtplib.SMTPException) as exc:
            n.attempts += 1
            if self.request.retries >= self.max_retries:
                n.status = "FAILED"
                record_failure(self.name, self.request.id, {"notification_id": notification_id}, repr(exc), n.attempts)
                return "failed"
            db.commit()
            raise self.retry(exc=exc, countdown=30 * (self.request.retries + 1)) from exc
        n.status, n.sent_at, n.attempts = "SENT", datetime.now(UTC), n.attempts + 1
        return "sent"


@celery.task(name="reports.generate", bind=True, max_retries=2)
def generate_report(self, report_id: str) -> str:  # type: ignore[no-untyped-def]
    settings = get_settings()
    with session_scope() as db:
        job = db.scalar(select(ReportJob).where(ReportJob.id == uuid.UUID(report_id)).with_for_update(skip_locked=True))
        if job is None or job.status not in ("QUEUED", "RUNNING"):
            return "skipped"
        job.status = "RUNNING"
    try:
        with session_scope() as db:
            job = db.get(ReportJob, uuid.UUID(report_id))
            assert job is not None
            from app.auth.access import load_context, visible_equipment_filter  # noqa: PLC0415

            ctx = load_context(db, job.requested_by)
            if ctx is None:
                raise PermissionError("requesting user is no longer active")
            q = select(Equipment.id).where(visible_equipment_filter(ctx, db))
            if job.params.get("facility_id"):
                q = q.where(Equipment.facility_id == uuid.UUID(job.params["facility_id"]))
            ids = list(db.scalars(q))
            result = db.execute(text(REPORT_TYPES[job.report_type]), {"ids": ids, "start": datetime.fromisoformat(job.params["from"]), "end": datetime.fromisoformat(job.params["to"])})
            relative = f"{job.organization_id}/{job.id}.csv"
            path = settings.report_dir / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            count = 0
            with path.open("w", newline="") as fh:
                writer = csv.writer(fh)
                writer.writerow(result.keys())
                for row in result:
                    writer.writerow(["" if v is None else (v.isoformat() if isinstance(v, datetime) else v) for v in row])
                    count += 1
            job.status, job.file_path, job.row_count = "DONE", relative, count
            job.completed_at = datetime.now(UTC)
            job.expires_at = job.completed_at + timedelta(hours=settings.report_ttl_hours)
            owner = db.get(User, job.requested_by)
            if owner is not None:
                alerts.notify(db, owner, title="Report ready", body=f"{job.report_type.replace('_', ' ').title()} report ({count} rows) is ready to download.", dedup=f"report:{job.id}", severity="WARNING")
        return "done"
    except Exception as exc:
        with session_scope() as db:
            db.execute(update(ReportJob).where(ReportJob.id == uuid.UUID(report_id)).values(status="FAILED", error=str(exc)[:500], completed_at=datetime.now(UTC)))
        record_failure(self.name, self.request.id, {"report_id": report_id}, repr(exc), self.request.retries + 1)
        return "failed"


@celery.task(name="reports.expire")
def expire_reports() -> int:
    settings = get_settings()
    n = 0
    with session_scope() as db:
        for job in db.scalars(select(ReportJob).where(ReportJob.status == "DONE", ReportJob.expires_at < datetime.now(UTC))):
            if job.file_path:
                (settings.report_dir / job.file_path).unlink(missing_ok=True)
            job.status, job.file_path = "EXPIRED", None
            n += 1
    return n
