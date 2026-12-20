import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import FileResponse
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.analytics import service
from app.analytics.models import ReportJob
from app.auth.access import AuthContext, require_facility
from app.config import get_settings
from app.core import audit, cache, rate_limit
from app.core.errors import Conflict, NotFound, Unprocessable
from app.dependencies import get_db, require
from app.notifications import outbox

router = APIRouter(tags=["analytics & reports"])


def _scope_key(ctx: AuthContext, *parts: Any) -> str:
    who = f"tech:{ctx.user_id}" if ctx.is_technician_only else "fac:" + ",".join(sorted(str(f) for f in ctx.facility_ids))
    return "|".join([who, *(str(p) for p in parts)])


def _period(start: datetime | None, end: datetime | None) -> tuple[datetime, datetime]:
    s, e = service.period(start, end)
    if e <= s or (e - s) > timedelta(days=731):
        raise Unprocessable("'to' must be after 'from' and the range at most two years")
    return s, e


@router.get("/analytics/overview")
def overview(
    response: Response,
    start: datetime | None = Query(default=None, alias="from"),
    end: datetime | None = Query(default=None, alias="to"),
    facility_id: uuid.UUID | None = None,
    ctx: AuthContext = Depends(require("analytics.read")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    s, e = _period(start, end)
    if facility_id:
        require_facility(ctx, facility_id)
    # cache key rounds the default "now" to the minute so the dashboard can be served from cache
    key = _scope_key(ctx, facility_id, s.replace(second=0, microsecond=0).isoformat(), e.replace(second=0, microsecond=0).isoformat())
    value, status = cache.cached(ctx.org_id, "dashboard", key, lambda: cache.to_jsonable(service.overview(db, ctx, service.scope_ids(db, ctx, facility_id), s, e)))
    response.headers["X-Cache"] = status
    return value


@router.get("/analytics/downtime")
def downtime(
    response: Response,
    start: datetime | None = Query(default=None, alias="from"),
    end: datetime | None = Query(default=None, alias="to"),
    facility_id: uuid.UUID | None = None,
    bucket: Literal["day", "week", "month"] = "week",
    ctx: AuthContext = Depends(require("analytics.read")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    s, e = _period(start, end)
    if facility_id:
        require_facility(ctx, facility_id)
    key = _scope_key(ctx, facility_id, bucket, s.replace(second=0, microsecond=0).isoformat(), e.replace(second=0, microsecond=0).isoformat())
    value, status = cache.cached(ctx.org_id, "analytics", key, lambda: cache.to_jsonable(service.downtime(db, service.scope_ids(db, ctx, facility_id), s, e, bucket)))
    response.headers["X-Cache"] = status
    return value


class ReportIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    report_type: Literal["work_orders", "predictions", "downtime", "alerts"]
    start: AwareDatetime = Field(alias="from")
    end: AwareDatetime = Field(alias="to")
    facility_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def _range(self) -> "ReportIn":
        if self.end <= self.start or (self.end - self.start).days > 731:
            raise ValueError("'to' must be after 'from' and the range at most two years")
        return self


class ReportOut(BaseModel):
    id: uuid.UUID
    report_type: str
    status: str
    params: dict[str, Any]
    row_count: int | None
    error: str | None
    created_at: datetime
    completed_at: datetime | None
    expires_at: datetime | None
    download_url: str | None


def report_out(r: ReportJob) -> ReportOut:
    ready = r.status == "DONE" and r.file_path is not None
    return ReportOut(id=r.id, report_type=r.report_type, status=r.status, params=r.params, row_count=r.row_count, error=r.error, created_at=r.created_at,
                     completed_at=r.completed_at, expires_at=r.expires_at, download_url=f"/api/v1/reports/{r.id}/download" if ready else None)


@router.post("/reports", response_model=ReportOut, status_code=202)
def create_report(body: ReportIn, ctx: AuthContext = Depends(require("reports.create")), db: Session = Depends(get_db)) -> ReportOut:
    rate_limit.check("reports", str(ctx.user_id))
    if body.facility_id:
        require_facility(ctx, body.facility_id)
    params = {"from": body.start.isoformat(), "to": body.end.isoformat(), "facility_id": str(body.facility_id) if body.facility_id else None}
    job = ReportJob(organization_id=ctx.org_id, requested_by=ctx.user_id, report_type=body.report_type, params=params)
    db.add(job)
    db.flush()
    outbox.enqueue(db, outbox.EVENT_REPORT, {"report_id": str(job.id)}, f"report:{job.id}")
    audit.record(db, org_id=ctx.org_id, actor_id=ctx.user_id, entity_type="report", entity_id=job.id, action="report.requested", metadata={"type": body.report_type, **params}, request_id=ctx.request_id)
    return report_out(job)


def _own_report(db: Session, ctx: AuthContext, report_id: uuid.UUID) -> ReportJob:
    r = db.scalar(select(ReportJob).where(ReportJob.id == report_id, ReportJob.organization_id == ctx.org_id))
    if r is None or (r.requested_by != ctx.user_id and not ctx.is_admin):
        raise NotFound("Report not found")
    return r


@router.get("/reports", response_model=list[ReportOut])
def list_reports(ctx: AuthContext = Depends(require("reports.create")), db: Session = Depends(get_db)) -> list[ReportOut]:
    rows = db.scalars(select(ReportJob).where(ReportJob.organization_id == ctx.org_id, ReportJob.requested_by == ctx.user_id).order_by(ReportJob.created_at.desc()).limit(20))
    return [report_out(r) for r in rows]


@router.get("/reports/{report_id}", response_model=ReportOut)
def get_report(report_id: uuid.UUID, ctx: AuthContext = Depends(require("reports.create")), db: Session = Depends(get_db)) -> ReportOut:
    return report_out(_own_report(db, ctx, report_id))


@router.get("/reports/{report_id}/download")
def download_report(report_id: uuid.UUID, ctx: AuthContext = Depends(require("reports.create")), db: Session = Depends(get_db)) -> FileResponse:
    r = _own_report(db, ctx, report_id)
    if r.status != "DONE" or not r.file_path:
        raise Conflict("Report is not ready", code="REPORT_NOT_READY")
    if r.expires_at and r.expires_at < datetime.now(UTC):
        raise NotFound("Report has expired")
    root = get_settings().report_dir.resolve()
    path = (root / r.file_path).resolve()
    if root not in path.parents or not path.exists():
        raise NotFound("Report file not found")
    return FileResponse(Path(path), media_type="text/csv", filename=f"predictai-{r.report_type}-{r.created_at:%Y%m%d}.csv")
