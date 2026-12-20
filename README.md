# PredictAI: predictive maintenance platform

PredictAI is a full-stack platform for industrial asset maintenance.
- **Telemetry and models.** It ingests sensor telemetry and scores each reading with machine-learning models:
  failure within 30 cycles, and remaining useful life (RUL).
- **Alerts and work orders.** It raises deduplicated alerts and runs the maintenance work-order lifecycle
  (approve → assign → execute → review → close), with scheduling and spare parts.
- **Dashboards.** It reports availability, MTBF, MTTR, downtime and cost on live, role-specific dashboards.

> **Data disclosure.** Telemetry is **NASA C-MAPSS FD001**, a public *simulated* turbofan benchmark. It is
> replayed through the real API as "live" data. The tabular classifier uses **UCI AI4I 2020**, which is
> itself synthetic. Maintenance logs, failures, parts and costs are **synthetic demo data** (labelled
> `provenance = 'synthetic'`). Model metrics are benchmark results. Downtime figures from the policy study
> are **simulated**, not measured savings. See [`data/README.md`](data/README.md).

![Operations dashboard](docs/screenshots/02-dashboard-manager.png)

| | |
|---|---|
| ![Asset detail with explanation](docs/screenshots/04-asset-detail.png) | ![Live monitoring](docs/screenshots/03-monitoring.png) |
| ![Work-order board](docs/screenshots/05-work-orders-board.png) | ![Work-order detail](docs/screenshots/06-work-order-detail.png) |
| ![Analytics](docs/screenshots/07-analytics.png) | ![Model results](docs/screenshots/08-models.png) |
| ![Spare parts](docs/screenshots/09-parts.png) | ![Technician dashboard](docs/screenshots/10-dashboard-technician.png) |

## What it does

| Role | Can |
|---|---|
| **Admin** | Manage users and roles across the organization, see the full audit log, replay failed background jobs, override a work-order step (reason required, audited). |
| **Manager** | For their facilities: create and edit assets, create technician accounts, approve, assign, schedule, review and close work orders, restock parts, export CSV reports, and see analytics. |
| **Technician** | See only assigned assets and orders, start work, reserve and use parts, and submit repair notes with labor and actual times for review. |

- **Live monitoring.**
  - Readings go into PostgreSQL idempotently. A transactional outbox hands them to Celery; the worker
    computes features from stored history and scores two models.
  - The risk policy raises or escalates **one** alert per asset, and the browser updates over a WebSocket.
    It falls back to polling every 10 s while disconnected.
- **Explanations.** Every prediction stores the model versions and the top feature contributions. The UI shows
  them as "why" bars.
- **Integrity.**
  - **Optimistic locking:** a stale write returns `409 STALE_VERSION`.
  - **Idempotency keys** protect work-order creation and part transactions.
  - **PostgreSQL constraints:**
    - a GiST exclusion constraint prevents double-booking a technician;
    - a CHECK constraint (reserved ≤ on hand) prevents overselling parts;
    - a trigger keeps the audit log append-only.
  - **Tenant isolation:** objects outside the caller's scope return 404.
- **Security.**
  - **Sessions:** a 15-minute access token held in memory, and a rotating HttpOnly refresh cookie with CSRF
    protection. Reusing a refresh token revokes its whole family.
  - **Rate limits** on login, refresh, writes, predictions, ingestion and reports.

## Architecture

```
React + TS (Vite, TanStack Query, Redux Toolkit, Plotly)
        │  REST /api/v1  +  WebSocket /api/v1/ws
FastAPI modular monolith (auth · assets · work orders · predictions · analytics · notifications)
        │                         │
PostgreSQL 16  ◄── outbox ──► Celery beat (1 s) ──► Celery worker (inference · reports · email)
        │                                              │
Redis 7: cache · rate limits · broker · pub/sub ◄──────┘ (events published after commit)
```

Details, sequence and state diagrams: [`docs/architecture`](docs/architecture/README.md).
Decisions: [`docs/decisions`](docs/decisions/README.md). API reference: [`docs/api`](docs/api/README.md).
Postman collection: [`docs/postman`](docs/postman/PredictAI.postman_collection.json).
Deployment plan: [`docs/deployment.md`](docs/deployment.md).

## Model results (measured)

Engines are split **by engine**: 70 train, 15 validation and 15 policy hold-out from `train_FD001`. Models are
selected on validation only. The official test set is the last cycle of each of the 100 `test_FD001` engines,
scored once. 95% intervals come from 1,000 bootstrap resamples of the test engines. Full report:
[`reports/model_evaluation.md`](reports/model_evaluation.md); walkthrough:
[`machine_learning/notebooks`](machine_learning/notebooks).

**Failure within 30 cycles (C-MAPSS FD001):**

| Model | Validation PR-AUC | Test PR-AUC | Test F1 | Test precision / recall |
|---|---|---|---|---|
| **Logistic regression (selected)** | 0.985 | 1.000 | 0.980 | 0.962 / 1.000 |
| XGBoost | 0.984 | 0.984 | 0.920 | 0.920 / 0.920 |
| Random Forest | 0.982 | 0.979 | 0.870 | 0.952 / 0.800 |
| LSTM | 0.968 | 0.979 | 0.894 | 0.955 / 0.840 |

**Remaining useful life (cycles):**

| Model | Validation RMSE (RUL ≤ 150) | Test RMSE [95% CI] | Test MAE | Test R² |
|---|---|---|---|---|
| Median-life baseline | 37.81 | 39.96 [34.3–46.3] | 30.93 | 0.075 |
| **XGBoost (selected)** | 16.31 | 13.65 [10.9–16.3] | 9.45 | 0.892 |
| Random Forest | 16.99 | 13.44 [11.1–15.6] | 9.86 | 0.895 |
| LSTM | 18.87 | 15.90 [13.2–18.4] | 12.02 | 0.854 |

**AI4I 2020 machine failure (tabular, stratified 70/15/15):** Random Forest is selected, with test PR-AUC
0.895, ROC-AUC 0.974 and F1 0.872 (XGBoost 0.865 / 0.985 / 0.854; logistic regression 0.464 / 0.924 / 0.470).

The test set is small: 100 engines, of which 25 are within 30 cycles of failure. The top models' intervals
overlap, so their ranking is not decisive.

**Simulated policy impact.** On the 15 policy hold-out engines, the risk policy (critical: P ≥ 0.864 or
RUL ≤ 28.1; tuned on validation) scheduled maintenance before every failure. Under the stated cost and
downtime assumptions, simulated downtime fell by **78%** versus run-to-failure (bootstrap interval
**61%–78%**). Each planned stop costs an average of 26.5 cycles of unused life. This is a simulation:
[`reports/metrics/policy_simulation.json`](reports/metrics/policy_simulation.json).

## Quick start

Requirements: Docker; Python 3.11; Node 22.

```bash
cp .env.example .env        # then set JWT_SECRET to a long random value
docker compose up -d --build            # postgres, redis, api (runs migrations), worker, beat, web
python3.11 -m venv .venv && source .venv/bin/activate
pip install -r backend/requirements.txt
python scripts/download.py                       # public datasets, SHA-256 verified
python -m machine_learning.preprocessing.etl     # data/processed + data quality report
python scripts/seed.py                           # demo org, users, assets, synthetic history, telemetry
```

Open http://localhost:5175 and sign in, for example as `manager.north@predictai.example`. All demo accounts
share the password `PredictAI-demo-2026` (`SEED_DEMO_PASSWORD`). The accounts are `admin`,
`manager.north`, `manager.south`, `tech.jordan`, `tech.maya`, `tech.diego` and `admin.b` (a second
organization).

Stream live telemetry (the held-back C-MAPSS cycles) through the API:

```bash
python scripts/replay.py --email manager.north@predictai.example --password PredictAI-demo-2026 --interval 2
```

### Running without Docker for the app processes

```bash
docker compose up -d postgres redis
cd backend && alembic upgrade head && uvicorn app.main:app --reload          # API on :8000
cd backend && celery -A app.workers.celery_app beat                          # exactly one scheduler
cd backend && celery -A app.workers.celery_app worker --pool=threads         # see note
cd frontend && npm ci && npm run dev                                         # web on :5175
```

**macOS note.** Celery's default prefork pool fails on macOS (Python's `spawn` start method), so run the worker
with `--pool=threads` locally. The Linux containers use prefork.

Retrain the models (optional; artifacts are committed): `pip install -r machine_learning/requirements.txt &&
python scripts/train.py` (about 3 minutes on a laptop CPU).

## Demo scenario

This follows the blueprint's acceptance checklist; each step was exercised in the browser and covered by tests.

1. **Access control.**
   - As `manager.north`, create an asset (**Assets → Create asset**) and a technician account
     (**Admin & audit → Create user**).
   - Sign in as that technician. They see no assets until work is assigned to them, and cannot open user
     management or other facilities' assets (404). Tested in `test_api.py`.
2. **Live data → prediction → alert.**
   - Run `scripts/replay.py`. Each tick stores unique readings; a resend is reported as a duplicate.
   - The worker scores each new cycle with the registered models and raises **one** alert per at-risk asset.
     A repeat escalates the same alert.
   - The dashboard and **Live monitoring** update without a reload. Tested in `test_worker.py`.
3. **Work order.**
   - From a critical asset, create a work order, approve it, and assign Maya Chen to a free slot. An
     overlapping slot is refused with a conflict message.
   - As `tech.maya`, start the work, reserve and use a part, and submit repair notes with labor hours.
   - As the manager, close it. The history timeline, audit log, parts ledger and dashboard KPIs reflect the
     change. Automated end to end in `frontend/tests/e2e/work-order-lifecycle.spec.ts`.
4. **Evidence.**
   - **Models** shows the measured results stored in the database's model registry.
   - **Analytics** shows KPIs computed by SQL from maintenance and failure records. No figure is hard-coded
     in the frontend.

## Testing and quality

| Suite | What it checks | Count |
|---|---|---|
| Unit (`backend/tests/unit`) | feature math, risk rules, work-order transitions, token handling, KPI formulas, request metrics | 44 |
| ML (`backend/tests/ml`) | engine-level split has no leakage, feature schema round-trip, every artifact loads with a valid checksum, a tampered artifact is refused, saved models reproduce reported test metrics | 18 |
| Database integration | migrations down/up, foreign keys, unique ingestion key, stock CHECK constraints, concurrent part reservations (6 parallel requests → exactly 1 success, no oversell) | 5 |
| API integration | role permissions, cross-tenant 404s, validation 422s, stable pagination, 409s (duplicate, stale version, schedule overlap, invalid transition), idempotency, full lifecycle → audit and KPIs, refresh rotation and reuse detection, rate limits, cache hits, async CSV reports | 21 |
| Worker integration | repeated event → one prediction, transient DB error → retry, exhausted retries → `failed_jobs` → replay, alert deduplication, outbox survives a broker outage | 5 |
| Frontend unit (Vitest) | formatting, permissions, live-event handling, token refresh client | 12 |
| End-to-end (Playwright) | manager assigns → technician completes → manager closes → a second dashboard tab refreshes live | 1 |

```bash
cd backend && pytest -q                 # needs TEST_DATABASE_URL (a database whose name contains "test") and Redis
cd frontend && npm run lint && npm run typecheck && npm test && npm run build
cd frontend && npm run test:e2e         # against a running, seeded stack
```

**Load test** (Locust, [`backend/tests/load`](backend/tests/load)). This was a 45-second run on one laptop with
30 users and one API worker, measured with the Redis read cache off and then on. The two cached analytics
endpoints improved at the median: overview p50 dropped from 18 to 11 ms and downtime from 16 to 11 ms. At this
load the uncached endpoints stayed within run-to-run noise. The error rate was 0% in both runs, at about 44
req/s. Full table: [`reports/benchmarks/caching_comparison.md`](reports/benchmarks/caching_comparison.md).

**CI** ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) runs:
- **backend:** ruff, mypy, a migration up/down/up gate with `alembic check`, then the full pytest suite against
  Postgres and Redis service containers;
- **frontend:** ESLint, `tsc`, Vitest and the production build;
- **E2E:** Playwright against a seeded stack;
- **container builds;**
- **deploy gate:** runs only on `main`, and only when a deployment is configured.

## SQL and analytics

[`database/`](database) holds:
- the schema snapshot;
- the typed `sensor_analytics_view` (temperature exists only for the C-MAPSS schema);
- reference seed data;
- the analytics portfolio, run with `database/run_portfolio.sh`. It covers rolling-window temperature, drift
  ranking with CTEs, failures by asset, MTBF with `LAG`, running cost totals, MTTR by facility, risk ranking,
  a transactional reservation example and two `EXPLAIN ANALYZE` plans showing index use.

Saved outputs: [`reports/sql`](reports/sql). KPI definitions match the API and are unit-tested
([`database/analytics/kpis.sql`](database/analytics/kpis.sql)).

## Repository layout

```
backend/            FastAPI app (app/auth, assets, work_orders, predictions, analytics, notifications, workers),
                    Alembic migrations, tests (unit, ml, integration, load), Dockerfile
frontend/           React + TypeScript (src/pages, components, hooks, api, store), Vitest + Playwright tests, Dockerfile
machine_learning/   preprocessing (ETL), training, evaluation, notebooks, versioned artifacts + registry
database/           schema, views, seeds, analytics SQL
data/               raw / processed / synthetic (generated; see data/README.md)
scripts/            download, ingest, replay, seed, train
reports/            data quality, model evaluation and figures, policy simulation, SQL outputs, benchmarks
docs/               architecture, API (OpenAPI + Postman), decisions, deployment, screenshots
```

## Resume descriptions

Every number below was measured in this repository. Simulated results are labelled.

**SDE / Full-Stack.** *AI-Powered Predictive Maintenance Platform | React, TypeScript, FastAPI, PostgreSQL, Redis, Celery, Docker*
- Built a full-stack maintenance platform with role-specific dashboards for equipment monitoring, scheduling and
  a seven-state work-order workflow, backed by about 50 REST endpoints.
- Implemented JWT access tokens with rotating refresh cookies and reuse detection, role-based access control,
  and tenant isolation.
- Enforced concurrency in PostgreSQL with GiST exclusion and CHECK constraints, row locks, optimistic locking
  and idempotency keys. In tests, 6 concurrent reservations produced exactly 1 success and no oversell.
- Delivered real-time updates through a transactional outbox, Celery workers and Redis pub/sub WebSockets.
  Retries go to a replayable failed-jobs queue.
- Measured Redis caching with Locust: cached dashboard reads fell from 18 to 11 ms p50.
- Covered the platform with 93 backend tests, a Playwright E2E test, and GitHub Actions CI gates for lint,
  types, migrations, tests and builds.

**Data Scientist.** *Predictive Maintenance System | Python, Pandas, SQL, PostgreSQL, XGBoost, TensorFlow*
- Cleaned and explored NASA C-MAPSS turbofan telemetry, a simulated benchmark. Engineered 283 leakage-free
  lag, rolling and slope features, and split the data by engine.
- Trained and compared logistic regression, Random Forest, XGBoost and LSTM models on two tasks:
  - failure within 30 cycles: test PR-AUC 1.00;
  - RUL: test RMSE 13.6 cycles, against 40.0 for a median-life baseline.
- Reported bootstrap confidence intervals and SHAP explanations.
- Simulated a risk-based maintenance policy on held-out engines. Under stated assumptions it **supports**
  downtime reduction: 78% simulated, interval 61–78%.
- Served predictions and equipment-health analytics from PostgreSQL through a FastAPI backend.

**Data Analyst.** *Industrial Equipment Analytics System | Python, Pandas, SQL, PostgreSQL, Plotly*
- Analyzed sensor and maintenance records, including labelled synthetic history, to surface degradation
  trends, failure patterns and downtime drivers.
- Wrote SQL with CTEs, window functions (rolling means, `LAG`, running totals, ranking), views and
  transactions to compute availability, MTBF, MTTR, downtime and maintenance cost.
- Verified index use with `EXPLAIN ANALYZE`.
- Built interactive Plotly dashboards with date and facility filters, plus asynchronous CSV report exports.

**ML Engineer.** *Predictive Maintenance ML System | TensorFlow, XGBoost, Scikit-learn, FastAPI, Docker*
- Built a reproducible pipeline (checksum-verified download → ETL → training → evaluation) that produces 11
  versioned, checksummed model artifacts with a registry.
- Shared one feature implementation between training and serving to avoid skew.
- Served the models from FastAPI and Celery workers, with schema and history validation, per-prediction SHAP
  explanations and model-version tracking.
- Tested leakage-free splits, artifact integrity and metric reproducibility; containerized the API and worker
  with Docker.

## Limitations

- The models are trained on one simulated operating condition and fault mode (FD001). They are
  decision-support examples, not safety-certified controls.
- Maintenance costs, failures and parts data are synthetic. KPI values describe the demo, not a real plant.
- The policy study is a simulation on 15 engines with assumed costs and downtimes.
- The project has not been deployed to a hosting provider. [`docs/deployment.md`](docs/deployment.md) holds the
  plan and the CI deploy gate.
