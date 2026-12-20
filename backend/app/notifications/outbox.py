"""Transactional outbox: domain changes and their follow-up events commit together."""

from typing import Any

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.notifications.models import OutboxEvent

EVENT_PREDICT = "reading.ingested"
EVENT_NOTIFY = "notification.created"
EVENT_REPORT = "report.requested"
EVENT_BROADCAST = "live.broadcast"


def enqueue(db: Session, event_type: str, payload: dict[str, Any], dedup_key: str) -> bool:
    """Insert an outbox row once per dedup_key. Returns False when the event already exists."""
    stmt = (
        insert(OutboxEvent)
        .values(event_type=event_type, payload=payload, dedup_key=dedup_key)
        .on_conflict_do_nothing(index_elements=["dedup_key"])
        .returning(OutboxEvent.id)
    )
    return db.execute(stmt).scalar_one_or_none() is not None
