"""In-process request metrics (per API instance): counts, error rate and latency percentiles by route."""

from __future__ import annotations

import threading
from collections import defaultdict, deque
from typing import Any

import numpy as np

_lock = threading.Lock()
_latency: dict[str, deque[float]] = defaultdict(lambda: deque(maxlen=2000))
_count: dict[str, int] = defaultdict(int)
_errors: dict[str, int] = defaultdict(int)


def observe(route: str, status: int, ms: float) -> None:
    with _lock:
        _latency[route].append(ms)
        _count[route] += 1
        if status >= 500:
            _errors[route] += 1


def _pct(values: list[float]) -> dict[str, float]:
    if not values:
        return {"p50": 0.0, "p95": 0.0, "p99": 0.0}
    arr = np.asarray(values)
    return {k: round(float(np.percentile(arr, q)), 2) for k, q in (("p50", 50), ("p95", 95), ("p99", 99))}


def snapshot(model_latency: list[float]) -> dict[str, Any]:
    with _lock:
        routes = {r: {"requests": _count[r], "server_errors": _errors[r], **_pct(list(_latency[r]))} for r in sorted(_count)}
        total = sum(_count.values())
        errors = sum(_errors.values())
    return {
        "requests_total": total,
        "error_rate": round(errors / total, 4) if total else 0.0,
        "routes": routes,
        "model_latency_ms": _pct(list(model_latency)),
    }
