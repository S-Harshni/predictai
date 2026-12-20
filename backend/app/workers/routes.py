import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.access import AuthContext
from app.core import audit
from app.core.errors import Conflict, NotFound
from app.dependencies import get_db, require
from app.notifications.models import FailedJob

router = APIRouter(tags=["jobs"])
REPLAYABLE = {"predictions.run", "notifications.email", "reports.generate"}


@router.get("/admin/jobs/failed")
def failed_jobs(include_replayed: bool = False, limit: int = Query(default=50, ge=1, le=200), ctx: AuthContext = Depends(require("jobs.replay")), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    q = select(FailedJob).order_by(FailedJob.created_at.desc()).limit(limit)
    if not include_replayed:
        q = q.where(FailedJob.replayed_at.is_(None))
    return [
        {"id": str(j.id), "task_name": j.task_name, "task_id": j.task_id, "payload": j.payload, "error": j.error, "attempts": j.attempts,
         "created_at": j.created_at, "replayed_at": j.replayed_at, "replayable": j.task_name in REPLAYABLE}
        for j in db.scalars(q)
    ]


@router.post("/admin/jobs/failed/{job_id}/replay", status_code=202)
def replay(job_id: uuid.UUID, ctx: AuthContext = Depends(require("jobs.replay")), db: Session = Depends(get_db)) -> dict[str, str]:
    from app.workers.celery_app import celery  # noqa: PLC0415

    job = db.scalar(select(FailedJob).where(FailedJob.id == job_id).with_for_update())
    if job is None:
        raise NotFound("Failed job not found")
    if job.replayed_at is not None:
        raise Conflict("This job was already replayed", code="ALREADY_REPLAYED")
    if job.task_name not in REPLAYABLE:
        raise Conflict("This job type cannot be replayed", code="NOT_REPLAYABLE")
    if job.task_name == "reports.generate":
        from app.analytics.models import ReportJob  # noqa: PLC0415

        report = db.get(ReportJob, uuid.UUID(job.payload["report_id"]))
        if report is not None:
            report.status, report.error = "QUEUED", None
    result = celery.send_task(job.task_name, kwargs=job.payload)
    job.replayed_at = datetime.now(UTC)
    audit.record(db, org_id=ctx.org_id, actor_id=ctx.user_id, entity_type="failed_job", entity_id=job.id, action="job.replayed", metadata={"task": job.task_name}, request_id=ctx.request_id)
    return {"status": "queued", "task_id": result.id}
