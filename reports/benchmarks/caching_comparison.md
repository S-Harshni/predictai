# Load test: Redis read cache off vs on

Generated 2026-12-20T13:23:29+00:00 with `python backend/tests/load/compare_caching.py --users 30 --duration 45`.
Darwin arm64, Python 3.11.15; one uvicorn worker; rate limiting disabled for the run. Local single-machine run (API, PostgreSQL, Redis and Locust on one host). Absolute numbers depend on hardware; the comparison is the point.

| Endpoint | p50 off → on (ms) | p95 off → on (ms) | req/s off → on | errors off / on |
|---|---|---|---|---|
| GET /alerts | 12 → 13 | 21 → 25 | 4.96 → 5.03 | 0.00% / 0.00% |
| GET /analytics/downtime | 16 → 11 | 29 → 21 | 5.38 → 4.87 | 0.00% / 0.00% |
| GET /analytics/overview | 18 → 11 | 29 → 23 | 10.29 → 9.68 | 0.00% / 0.00% |
| GET /equipment | 18 → 21 | 33 → 35 | 7.74 → 7.73 | 0.00% / 0.00% |
| GET /equipment/{id}/sensors | 19 → 21 | 32 → 36 | 5.1 → 5.17 | 0.00% / 0.00% |
| GET /work-orders | 14 → 15 | 25 → 30 | 5.03 → 5.33 | 0.00% / 0.00% |
| POST /sensors/ingest | 26 → 27 | 44 → 46 | 5.82 → 5.92 | 0.00% / 0.00% |
| Aggregated | 18 → 17 | 33 → 35 | 44.32 → 43.73 | 0.00% / 0.00% |

Only `/analytics/overview` and `/analytics/downtime` are cached (per user scope, 30 s TTL, invalidated on writes); the uncached rows are a control: their differences between the two runs are run-to-run noise at this load, not a caching effect.
