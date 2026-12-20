# Architecture

PredictAI is a modular monolith: one FastAPI application holds the domain modules. Separate processes exist only
where the workload needs them: a Celery worker for inference, reports and email, and a single Celery beat
scheduler.

```mermaid
flowchart LR
    subgraph Browser
        UI[React + TypeScript SPA<br/>TanStack Query · Redux Toolkit · Plotly]
    end
    subgraph API[FastAPI application]
        R[REST /api/v1<br/>auth · validation · rate limits · errors]
        WS[WebSocket /api/v1/ws]
        D[Domain services<br/>auth · assets · work orders · predictions<br/>analytics · notifications]
        M[Model store<br/>checksummed artifacts, loaded once]
    end
    subgraph Async[Async processing]
        B[Celery beat<br/>outbox every 1 s · report expiry hourly]
        W[Celery worker<br/>inference · reports · email]
    end
    PG[(PostgreSQL 16<br/>durable records · outbox · audit)]
    RD[(Redis 7<br/>cache · rate limits · broker · pub/sub)]
    FS[(Report files / model artifacts)]
    GW[Telemetry source<br/>scripts/replay.py]

    UI -- HTTPS JSON --> R
    UI <-- live events --> WS
    GW -- POST /sensors/ingest --> R
    R --> D --> PG
    D -- cached reads --> RD
    D --> M
    B -- enqueue --> RD
    W -- consume --> RD
    W --> PG
    W --> M
    W -- publish after commit --> RD
    RD -- live:facility:{id} --> WS
    W --> FS
```

## Request path

1. **Edge concerns:**
   - Every request gets an `X-Request-ID`, a structured JSON log line and timing metrics (`GET /api/v1/metrics`).
   - Errors use one envelope: `{"error": {"code", "message", "details", "request_id"}}`.
2. **Authentication:**
   - A short-lived JWT access token (15 min) is sent as a bearer token. It is held in memory by the SPA.
   - The refresh token is an opaque, rotating, HttpOnly cookie (`pa_refresh`, path `/api/v1/auth`) with a CSRF
     double-submit header.
   - Reusing a rotated refresh token revokes the whole token family (`REFRESH_REUSED`).
3. **Authorization:**
   - Roles (ADMIN, MANAGER, TECHNICIAN) map to permission codes stored in the database.
   - Every query is scoped to the caller's organization and facility memberships.
   - Technicians additionally see only the assets and orders assigned to them.
   - An object outside the caller's scope returns **404**, not 403, so its existence does not leak.
4. **Writes:**
   - Writes use optimistic concurrency: the request carries `version`, and a mismatch returns `409 STALE_VERSION`.
   - Idempotency keys protect work-order creation and part transactions.
   - Audit rows are written in the same transaction.

## Telemetry → prediction → alert → screen

```mermaid
sequenceDiagram
    participant G as Gateway (replay)
    participant A as API
    participant P as PostgreSQL
    participant B as Beat + outbox dispatcher
    participant W as Worker
    participant R as Redis pub/sub
    participant U as Browser (WebSocket)
    G->>A: POST /sensors/ingest (batch)
    A->>P: INSERT readings ON CONFLICT DO NOTHING<br/>+ outbox row "predict:{asset}:{cycle}" (same transaction)
    A-->>G: 201 accepted / 200 duplicates
    B->>P: SELECT unpublished outbox rows FOR UPDATE SKIP LOCKED
    B->>W: predictions.run(asset, cycle)
    W->>P: features from stored history → failure + RUL models → risk policy
    W->>P: INSERT prediction (unique asset, cycle, model) + raise/escalate one deduplicated alert
    W->>R: publish after commit (live:facility:{id})
    R->>U: prediction / alert events → TanStack Query invalidation
```

- **Transactional outbox.** The API never talks to the broker inside a request. Events are written to
  `outbox_events` in the business transaction. The dispatcher (beat, every second) publishes them and records
  `attempts`, `last_error` and `published_at`. A broker outage therefore delays work but loses nothing.
- **At-least-once tasks, idempotent effects.**
  - Predictions are unique per asset, cycle and model.
  - Alerts use a partial unique index on `dedup_key` while OPEN or ACKNOWLEDGED. A repeat increments `occurrences`
    or escalates severity instead of creating a new alert.
  - Transient database errors retry with backoff. After the retries are used up, the job lands in `failed_jobs`;
    an admin can replay it once.
- **Live updates.**
  - The WebSocket authenticates with the first message (`{"token": ...}`) and subscribes to the caller's
    facilities. Events are filtered per user, so technicians receive only their assets.
  - The SPA shows the connection state. While the socket is down, it falls back to polling every 10 s.

## Data model (main tables)

| Area | Tables |
|---|---|
| Tenancy & access | `organizations`, `facilities`, `users`, `roles`, `permissions`, `role_permissions`, `user_roles`, `facility_memberships`, `refresh_tokens` |
| Assets & telemetry | `equipment_types`, `equipment`, `sensor_readings` (JSONB values, unique `(equipment_id, source_id)` and `(equipment_id, cycle)`), `processed_features` |
| Predictions | `model_registry`, `model_metrics`, `failure_predictions`, `rul_predictions`, `alerts` |
| Maintenance | `work_orders`, `work_order_history`, `maintenance_schedule` (GiST exclusion: no overlapping bookings per technician), `maintenance_logs`, `failure_history`, `spare_parts` (CHECK: reserved ≤ on hand), `spare_part_transactions` |
| Platform | `outbox_events`, `failed_jobs`, `notifications`, `notification_preferences`, `report_jobs`, `audit_logs` (append-only trigger) |

Full DDL: [`database/schema/schema.sql`](../../database/schema/schema.sql). Views: [`database/views/views.sql`](../../database/views/views.sql).

## Work-order state machine

```mermaid
stateDiagram-v2
    [*] --> CREATED
    CREATED --> APPROVED: manager
    APPROVED --> ASSIGNED: manager (technician + slot, no overlap)
    ASSIGNED --> ASSIGNED: reassign
    ASSIGNED --> IN_PROGRESS: assigned technician
    IN_PROGRESS --> UNDER_REVIEW: technician (repair notes, labor, actual times)
    UNDER_REVIEW --> IN_PROGRESS: manager rejects (reason)
    UNDER_REVIEW --> COMPLETED: manager closes
    CREATED --> CANCELLED: reason
    APPROVED --> CANCELLED: reason
    ASSIGNED --> CANCELLED: reason
    IN_PROGRESS --> CANCELLED: reason
    UNDER_REVIEW --> CANCELLED: reason
    COMPLETED --> [*]
    CANCELLED --> [*]
```

- **Admin override.** An admin may perform a transition outside their normal role only with an `override_reason`,
  which is audited.
- **Submitting for review** writes the `maintenance_logs` row: actual times, labor hours and cost, and the
  maintenance type.
- **Closing** finalizes the parts cost from the consumed parts and releases unused reservations. It marks the
  booking done, resolves the linked alert, and optionally records a failure (type and downtime). It then
  invalidates the analytics cache.

## Machine learning in the request path

- **Training is offline** (`scripts/train.py`). It produces versioned artifacts in
  `machine_learning/artifacts/<version>/` (model, metadata and feature schema) plus `registry.json` with SHA-256
  checksums.
- **Loading.** The API and the worker load an artifact once. Before use they verify its checksum and the
  feature-schema checksum, and refuse a mismatch with `ModelUnavailable`.
- **One feature code path.** Features are computed by the same code that training used
  (`backend/app/predictions/features.py`), so training/serving skew is structurally excluded.
- **Unsupported input** is rejected, not guessed: insufficient history → `422 INSUFFICIENT_HISTORY`; an asset with
  no time-series schema → `422 UNSUPPORTED_SCHEMA`.

## Caching

- **Cached endpoints:** `GET /analytics/overview` and `GET /analytics/downtime`, cached in Redis per user scope
  and query for 30 s (`X-Cache: HIT|MISS`).
- **Invalidation:** any write that changes their inputs, such as a work-order transition, part move or alert,
  bumps the organization's cache version for those scopes. Old entries are never read again and expire on their
  own.
- **Measured effect:** [`reports/benchmarks/caching_comparison.md`](../../reports/benchmarks/caching_comparison.md).

## Processes and ports (local)

| Process | Command | Port |
|---|---|---|
| API | `uvicorn app.main:app` (in `backend/`) | 8000 |
| Worker | `celery -A app.workers.celery_app worker` (`--pool=threads` on macOS) | n/a |
| Beat | `celery -A app.workers.celery_app beat` (exactly one) | n/a |
| Web | `npm run dev` (in `frontend/`) | 5175 |
| PostgreSQL / Redis | `docker compose up postgres redis` | 5432 / 6379 |
