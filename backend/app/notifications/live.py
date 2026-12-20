"""Live events: queued on the session and published to Redis only after the transaction commits.

Clients treat events as hints ("something changed for asset X") and refetch authoritative data from the API,
so a missed or duplicated event can never show wrong state.
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import UTC, datetime
from typing import Any

import redis
from sqlalchemy import event
from sqlalchemy.orm import Session

from app.core.redis import get_redis

log = logging.getLogger("predictai.live")
PENDING_KEY = "live_events"


def channel(facility_id: uuid.UUID | str) -> str:
    return f"live:facility:{facility_id}"


def queue(db: Session, event_type: str, facility_id: uuid.UUID, **data: Any) -> None:
    payload = {
        "event_id": uuid.uuid4().hex,
        "type": event_type,
        "facility_id": str(facility_id),
        "at": datetime.now(UTC).isoformat(),
        **{k: (str(v) if isinstance(v, uuid.UUID) else v) for k, v in data.items()},
    }
    db.info.setdefault(PENDING_KEY, []).append(payload)


@event.listens_for(Session, "after_commit")
def _publish_after_commit(session: Session) -> None:
    events = session.info.pop(PENDING_KEY, [])
    if not events:
        return
    try:
        r = get_redis()
        for payload in events:
            r.publish(channel(payload["facility_id"]), json.dumps(payload))
    except redis.RedisError:
        log.warning("live event publish failed; clients fall back to polling", extra={"count": len(events)})


@event.listens_for(Session, "after_rollback")
def _discard_after_rollback(session: Session) -> None:
    session.info.pop(PENDING_KEY, None)
