import uuid

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.auth import service
from app.auth.access import AuthContext
from app.auth.models import AuditLog, Facility, FacilityMembership, Role, User, UserRole
from app.auth.schemas import (
    AuditOut,
    FacilityOut,
    LoginIn,
    MeOut,
    Page,
    SessionOut,
    UserCreateIn,
    UserOut,
    UserUpdateIn,
)
from app.config import get_settings
from app.core import rate_limit
from app.core.errors import NotFound
from app.core.query import like_pattern
from app.dependencies import current_user, get_db, require

router = APIRouter(tags=["auth"])
REFRESH_COOKIE = "pa_refresh"
COOKIE_PATH = "/api/v1/auth"


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def me_out(db: Session, ctx: AuthContext) -> MeOut:
    facilities = db.scalars(select(Facility).where(Facility.id.in_(ctx.facility_ids)).order_by(Facility.name)).all()
    return MeOut(
        id=ctx.user_id,
        email=ctx.email,
        full_name=ctx.full_name,
        org_id=ctx.org_id,
        roles=sorted(ctx.roles),
        permissions=sorted(ctx.permissions),
        facilities=[FacilityOut(id=f.id, name=f.name, timezone=f.timezone) for f in facilities],
    )


def _session_response(response: Response, db: Session, issued: service.IssuedSession) -> SessionOut:
    s = get_settings()
    response.set_cookie(
        REFRESH_COOKIE,
        issued.refresh_token,
        max_age=s.refresh_token_ttl_days * 86400,
        httponly=True,
        secure=s.cookie_secure,
        samesite=s.cookie_samesite,  # type: ignore[arg-type]
        path=COOKIE_PATH,
    )
    response.headers["Cache-Control"] = "no-store"
    return SessionOut(
        access_token=issued.access_token,
        expires_in=s.access_token_ttl_seconds,
        csrf_token=issued.csrf_token,
        user=me_out(db, issued.context),
    )


@router.post("/auth/login", response_model=SessionOut)
def login(body: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)) -> SessionOut:
    rate_limit.check("login_ip", _client_ip(request))
    rate_limit.check("login_email", body.email.lower())
    issued = service.login(db, body.email, body.password, request.state.request_id)
    return _session_response(response, db, issued)


@router.post("/auth/refresh", response_model=SessionOut)
def refresh(request: Request, response: Response, db: Session = Depends(get_db)) -> SessionOut:
    rate_limit.check("refresh", _client_ip(request))
    issued = service.refresh(db, request.cookies.get(REFRESH_COOKIE), request.headers.get("x-csrf-token"), request.state.request_id)
    return _session_response(response, db, issued)


@router.post("/auth/logout", status_code=204)
def logout(request: Request, response: Response, db: Session = Depends(get_db)) -> Response:
    service.logout(db, request.cookies.get(REFRESH_COOKIE), request.headers.get("x-csrf-token"))
    response.delete_cookie(REFRESH_COOKIE, path=COOKIE_PATH)
    response.status_code = 204
    return response


@router.get("/auth/me", response_model=MeOut)
def me(ctx: AuthContext = Depends(current_user), db: Session = Depends(get_db)) -> MeOut:
    return me_out(db, ctx)


@router.get("/facilities", response_model=list[FacilityOut])
def facilities(ctx: AuthContext = Depends(current_user), db: Session = Depends(get_db)) -> list[FacilityOut]:
    rows = db.scalars(select(Facility).where(Facility.id.in_(ctx.facility_ids)).order_by(Facility.name)).all()
    return [FacilityOut(id=f.id, name=f.name, timezone=f.timezone) for f in rows]


# ---------- user administration ----------
def _user_out(db: Session, user: User) -> UserOut:
    roles = db.scalars(select(Role.name).join(UserRole, UserRole.role_id == Role.id).where(UserRole.user_id == user.id)).all()
    fids = db.scalars(select(FacilityMembership.facility_id).where(FacilityMembership.user_id == user.id)).all()
    return UserOut(id=user.id, email=user.email, full_name=user.full_name, active=user.active, roles=sorted(roles), facility_ids=list(fids), created_at=user.created_at)


@router.get("/admin/users", response_model=Page[UserOut])
def list_users(
    q: str | None = Query(default=None, max_length=100),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=10_000),
    ctx: AuthContext = Depends(current_user),
    db: Session = Depends(get_db),
) -> Page[UserOut]:
    # Admins see their organization; managers see technicians of facilities they manage (to staff work orders).
    if ctx.has("users.manage"):
        where = [User.org_id == ctx.org_id]
    else:
        ctx.require("users.create_technician")
        managed = [f for f in ctx.facility_ids if ctx.manages_facility(f)]
        where = [
            User.org_id == ctx.org_id,
            User.id.in_(select(FacilityMembership.user_id).where(FacilityMembership.facility_id.in_(managed))),
            User.id.in_(select(UserRole.user_id).join(Role, Role.id == UserRole.role_id).where(Role.name == "TECHNICIAN")),
        ]
    if q:
        pattern = like_pattern(q)
        where.append(or_(func.lower(User.email).like(pattern), func.lower(User.full_name).like(pattern)))
    total = db.scalar(select(func.count()).select_from(User).where(and_(*where))) or 0
    users = db.scalars(select(User).where(and_(*where)).order_by(User.full_name, User.id).limit(limit).offset(offset)).all()
    return Page[UserOut](items=[_user_out(db, u) for u in users], total=total, limit=limit, offset=offset)


@router.post("/admin/users", response_model=UserOut, status_code=201)
def create_user(body: UserCreateIn, ctx: AuthContext = Depends(current_user), db: Session = Depends(get_db)) -> UserOut:
    rate_limit.check("write", str(ctx.user_id))
    user = service.create_user(db, ctx, email=body.email, full_name=body.full_name, password=body.password, role=body.role, facility_ids=body.facility_ids)
    return _user_out(db, user)


@router.patch("/admin/users/{user_id}", response_model=UserOut)
def update_user(user_id: uuid.UUID, body: UserUpdateIn, ctx: AuthContext = Depends(require("users.manage")), db: Session = Depends(get_db)) -> UserOut:
    user = service.update_user(db, ctx, user_id, active=body.active, roles=body.roles, facility_ids=body.facility_ids)
    return _user_out(db, user)


@router.get("/audit-logs", response_model=Page[AuditOut])
def audit_logs(
    entity_type: str | None = Query(default=None, max_length=48),
    action: str | None = Query(default=None, max_length=64),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=10_000),
    ctx: AuthContext = Depends(require("audit.read")),
    db: Session = Depends(get_db),
) -> Page[AuditOut]:
    # Admin: whole organization. Manager: history of their facilities (+ own actions). Technician: own activity.
    where = [AuditLog.org_id == ctx.org_id]
    if ctx.is_admin:
        pass
    elif ctx.is_manager:
        managed = [f for f in ctx.facility_ids if ctx.manages_facility(f)]
        where.append(or_(AuditLog.facility_id.in_(managed), AuditLog.actor_id == ctx.user_id))
    else:
        where.append(AuditLog.actor_id == ctx.user_id)
    if entity_type:
        where.append(AuditLog.entity_type == entity_type)
    if action:
        where.append(AuditLog.action == action)
    total = db.scalar(select(func.count()).select_from(AuditLog).where(and_(*where))) or 0
    rows = db.execute(
        select(AuditLog, User.full_name)
        .outerjoin(User, User.id == AuditLog.actor_id)
        .where(and_(*where))
        .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    items = [
        AuditOut(
            id=a.id, created_at=a.created_at, actor_id=a.actor_id, actor_name=name, facility_id=a.facility_id,
            entity_type=a.entity_type, entity_id=a.entity_id, action=a.action, metadata=a.meta, request_id=a.request_id,
        )
        for a, name in rows
    ]
    return Page[AuditOut](items=items, total=total, limit=limit, offset=offset)


@router.get("/admin/users/{user_id}", response_model=UserOut)
def get_user(user_id: uuid.UUID, ctx: AuthContext = Depends(require("users.manage")), db: Session = Depends(get_db)) -> UserOut:
    user = db.get(User, user_id)
    if user is None or user.org_id != ctx.org_id:
        raise NotFound("User not found")
    return _user_out(db, user)
