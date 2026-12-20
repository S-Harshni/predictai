"""Short-TTL, organization-scoped cache for dashboard aggregates and model metadata.

Keys embed a per-organization version number; any relevant write bumps the version, so stale entries are never
read again and expire on their own. PostgreSQL remains authoritative and a Redis outage only disables caching.
"""

import json
import logging
import uuid
from collections.abc import Callable
from typing import Any, TypeVar, cast

import redis

from app.config import get_settings
from app.core.redis import get_redis

log = logging.getLogger("predictai.cache")
T = TypeVar("T")


def _version_key(org_id: uuid.UUID, scope: str) -> str:
    return f"cache:v:{scope}:{org_id}"


def invalidate(org_id: uuid.UUID, *scopes: str) -> None:
    try:
        r = get_redis()
        for scope in scopes:
            r.incr(_version_key(org_id, scope))
    except redis.RedisError:
        log.warning("cache invalidation failed", extra={"scopes": list(scopes)})


def cached(org_id: uuid.UUID, scope: str, key: str, producer: Callable[[], T]) -> tuple[T, str]:
    """Returns (value, 'HIT'|'MISS'|'BYPASS')."""
    s = get_settings()
    if not s.cache_enabled:
        return producer(), "BYPASS"
    try:
        r = get_redis()
        version = r.get(_version_key(org_id, scope)) or "0"
        full_key = f"cache:{scope}:{org_id}:{version}:{key}"
        raw = r.get(full_key)
        if raw is not None:
            return json.loads(cast(str, raw)), "HIT"
    except redis.RedisError:
        return producer(), "BYPASS"
    value = producer()
    try:
        r.set(full_key, json.dumps(value, default=str), ex=s.cache_ttl_seconds)
    except redis.RedisError:
        pass
    return value, "MISS"


def to_jsonable(value: Any) -> Any:
    return json.loads(json.dumps(value, default=str))
