"""Audit trail helper: writes in the caller's transaction; metadata is redacted."""

import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.auth.models import AuditLog
from app.core.logging import redact


def record(
    db: Session,
    *,
    org_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    entity_type: str,
    entity_id: Any,
    action: str,
    facility_id: uuid.UUID | None = None,
    metadata: dict[str, Any] | None = None,
    request_id: str | None = None,
) -> None:
    db.add(
        AuditLog(
            org_id=org_id,
            facility_id=facility_id,
            actor_id=actor_id,
            entity_type=entity_type,
            entity_id=str(entity_id),
            action=action,
            meta=redact(metadata or {}),
            request_id=request_id,
        )
    )
