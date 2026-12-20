"""Sessions: login, refresh-token rotation with reuse detection, logout; user administration."""

import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.auth.access import AuthContext, load_context
from app.auth.models import Facility, FacilityMembership, RefreshToken, Role, User, UserRole
from app.auth.security import (
    create_access_token,
    hash_password,
    new_opaque_token,
    sha256_hex,
    tokens_match,
    verify_password,
)
from app.config import get_settings
from app.core import audit
from app.core.errors import Conflict, Forbidden, NotFound, Unauthorized, Unprocessable

log = logging.getLogger("predictai.auth")


@dataclass
class IssuedSession:
    access_token: str
    refresh_token: str
    csrf_token: str
    context: AuthContext


def _issue(db: Session, user: User, family_id: uuid.UUID, request_id: str | None) -> IssuedSession:
    s = get_settings()
    refresh, csrf = new_opaque_token(), new_opaque_token()
    row = RefreshToken(
        user_id=user.id,
        token_hash=sha256_hex(refresh),
        csrf_hash=sha256_hex(csrf),
        family_id=family_id,
        expires_at=datetime.now(UTC) + timedelta(days=s.refresh_token_ttl_days),
    )
    db.add(row)
    db.flush()
    ctx = load_context(db, user.id, family_id, request_id)
    assert ctx is not None
    access = create_access_token(user_id=user.id, org_id=user.org_id, family_id=family_id, roles=sorted(ctx.roles))
    return IssuedSession(access, refresh, csrf, ctx)


def login(db: Session, email: str, password: str, request_id: str | None) -> IssuedSession:
    user = db.scalar(select(User).where(func.lower(User.email) == email.lower()))
    if not verify_password(password, user.password_hash if user else None) or user is None:
        raise Unauthorized("Invalid email or password", code="INVALID_CREDENTIALS")
    if not user.active:
        raise Unauthorized("Invalid email or password", code="INVALID_CREDENTIALS")
    issued = _issue(db, user, uuid.uuid4(), request_id)
    audit.record(db, org_id=user.org_id, actor_id=user.id, entity_type="user", entity_id=user.id, action="auth.login", request_id=request_id)
    return issued


def refresh(db: Session, refresh_token: str | None, csrf_token: str | None, request_id: str | None) -> IssuedSession:
    if not refresh_token:
        raise Unauthorized("Missing refresh token", code="REFRESH_MISSING")
    row = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == sha256_hex(refresh_token)).with_for_update())
    if row is None:
        raise Unauthorized("Invalid refresh token", code="REFRESH_INVALID")
    if not tokens_match(csrf_token, row.csrf_hash):
        raise Forbidden("CSRF token missing or invalid", code="CSRF_FAILED")
    now = datetime.now(UTC)
    if row.revoked_at is not None:
        # A rotated token was presented again: assume theft and revoke the whole family.
        db.execute(
            update(RefreshToken).where(RefreshToken.family_id == row.family_id, RefreshToken.revoked_at.is_(None)).values(revoked_at=now)
        )
        user = db.get(User, row.user_id)
        if user is not None:
            audit.record(db, org_id=user.org_id, actor_id=user.id, entity_type="user", entity_id=user.id, action="auth.refresh_reuse_detected", request_id=request_id)
        db.commit()
        raise Unauthorized("Refresh token reuse detected; please sign in again", code="REFRESH_REUSED")
    if row.expires_at <= now:
        raise Unauthorized("Refresh token expired", code="REFRESH_EXPIRED")
    user = db.get(User, row.user_id)
    if user is None or not user.active:
        raise Unauthorized("Account disabled", code="SESSION_REVOKED")
    issued = _issue(db, user, row.family_id, request_id)
    row.revoked_at = now
    row.replaced_by = db.scalar(select(RefreshToken.id).where(RefreshToken.token_hash == sha256_hex(issued.refresh_token)))
    return issued


def logout(db: Session, refresh_token: str | None, csrf_token: str | None) -> None:
    if not refresh_token:
        return
    row = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == sha256_hex(refresh_token)))
    if row is None:
        return
    if not tokens_match(csrf_token, row.csrf_hash):
        raise Forbidden("CSRF token missing or invalid", code="CSRF_FAILED")
    db.execute(
        update(RefreshToken)
        .where(RefreshToken.family_id == row.family_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=datetime.now(UTC))
    )


def revoke_all_sessions(db: Session, user_id: uuid.UUID) -> None:
    db.execute(update(RefreshToken).where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None)).values(revoked_at=datetime.now(UTC)))


# ---------- administration ----------
def _role_ids(db: Session, names: Sequence[str]) -> dict[str, int]:
    return {r.name: r.id for r in db.scalars(select(Role).where(Role.name.in_(names)))}


def _check_facilities(ctx: AuthContext, db: Session, facility_ids: list[uuid.UUID], *, manage: bool) -> None:
    for fid in facility_ids:
        facility = db.get(Facility, fid)
        if facility is None or facility.organization_id != ctx.org_id or fid not in ctx.facility_ids:
            raise NotFound("Facility not found")
        if manage and not ctx.manages_facility(fid):
            raise Forbidden("You can only add users to facilities you manage")


def create_user(db: Session, ctx: AuthContext, *, email: str, full_name: str, password: str, role: str, facility_ids: list[uuid.UUID]) -> User:
    if ctx.has("users.manage"):
        pass
    elif ctx.has("users.create_technician"):
        if role != "TECHNICIAN":
            raise Forbidden("Managers can only create technician accounts")
        _check_facilities(ctx, db, facility_ids, manage=True)
    else:
        raise Forbidden("You do not have permission to create users")
    _check_facilities(ctx, db, facility_ids, manage=False)
    if db.scalar(select(User.id).where(func.lower(User.email) == email.lower())):
        raise Conflict("A user with this email already exists", code="EMAIL_TAKEN")
    user = User(org_id=ctx.org_id, email=email.lower(), full_name=full_name, password_hash=hash_password(password), created_by=ctx.user_id)
    db.add(user)
    db.flush()
    db.add(UserRole(user_id=user.id, role_id=_role_ids(db, [role])[role]))
    for fid in sorted(set(facility_ids)):
        db.add(FacilityMembership(user_id=user.id, facility_id=fid))
    audit.record(
        db, org_id=ctx.org_id, actor_id=ctx.user_id, entity_type="user", entity_id=user.id, action="user.created",
        facility_id=facility_ids[0], metadata={"role": role, "facility_ids": [str(f) for f in facility_ids]}, request_id=ctx.request_id,
    )
    return user


def update_user(db: Session, ctx: AuthContext, user_id: uuid.UUID, *, active: bool | None, roles: Sequence[str] | None, facility_ids: list[uuid.UUID] | None) -> User:
    ctx.require("users.manage")
    user = db.get(User, user_id, with_for_update=True)
    if user is None or user.org_id != ctx.org_id:
        raise NotFound("User not found")
    changes: dict[str, object] = {}
    if user.id == ctx.user_id and (active is False or (roles is not None and "ADMIN" not in roles)):
        raise Unprocessable("Administrators cannot disable or demote themselves", code="SELF_LOCKOUT")
    if active is not None and active != user.active:
        user.active = active
        changes["active"] = active
        if not active:
            revoke_all_sessions(db, user.id)
    if roles is not None:
        db.execute(delete(UserRole).where(UserRole.user_id == user.id))
        ids = _role_ids(db, roles)
        for name in sorted(set(roles)):
            db.add(UserRole(user_id=user.id, role_id=ids[name]))
        changes["roles"] = sorted(set(roles))
        revoke_all_sessions(db, user.id)  # new privileges take effect on the next sign-in
    if facility_ids is not None:
        _check_facilities(ctx, db, facility_ids, manage=False)
        db.execute(delete(FacilityMembership).where(FacilityMembership.user_id == user.id))
        for fid in sorted(set(facility_ids)):
            db.add(FacilityMembership(user_id=user.id, facility_id=fid))
        changes["facility_ids"] = [str(f) for f in sorted(set(facility_ids))]
    audit.record(db, org_id=ctx.org_id, actor_id=ctx.user_id, entity_type="user", entity_id=user.id, action="user.updated", metadata=changes, request_id=ctx.request_id)
    return user
