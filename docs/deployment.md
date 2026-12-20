# Deployment plan

Locally, everything runs with Docker Compose. For a hosted deployment, the services map to providers as below.
**This repository has not been deployed to any provider.** The plan and the CI deploy gate are ready, but
hosting needs accounts and secrets that are not part of the code.

| Service | Suggested hosting | Notes |
|---|---|---|
| Frontend | Vercel, or any static/container host | Static Vite build (`frontend/Dockerfile` serves it with nginx). `VITE_API_URL` is baked in at build time. |
| API | Render web service, or AWS (ECS/App Runner) | `backend/Dockerfile`; command `uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port $PORT`. Health check `/api/v1/health/live`. Needs WebSocket support. |
| Worker | Render background worker, or AWS ECS service | Same image; `celery --workdir backend -A app.workers.celery_app worker`. Deployed independently of the API. |
| Scheduler | One instance only | Same image; `celery --workdir backend -A app.workers.celery_app beat`. Two schedulers would double-dispatch; dispatch is idempotent, so this wastes work but does not corrupt data. |
| PostgreSQL | Supabase Postgres or another managed PostgreSQL 16 | Needs the `btree_gist` extension (created by migration 0002). Enable automated backups. |
| Redis | Managed Redis (Upstash, Render Key Value, ElastiCache) | Cache, rate limits, broker and pub/sub. Use persistence (AOF) so queued tasks survive restarts. |
| Model artifacts | Baked into the image, or private object storage / a persistent volume | About 7 MB, committed in `machine_learning/artifacts`. Checksums are verified on load. |
| Report files | Private object storage or a persistent volume | `REPORT_DIR`; files expire after `REPORT_TTL_HOURS`. |
| CI/CD | GitHub Actions (`.github/workflows/ci.yml`) | lint → type-check → tests (incl. migration up/down/up gate) → build → E2E → container build → gated deploy |

## Deploy gate

The `deploy` job runs only on a push to `main`, only after every other job has passed, and only when the
repository variable `DEPLOY_ENABLED` is `true`. It does two things:
1. Applies Alembic migrations to the production database.
2. Calls the provider deploy hooks.

It uses these GitHub secrets (environment `production`):

| Secret | Purpose |
|---|---|
| `PRODUCTION_DATABASE_URL` | `postgresql+psycopg://…` of the managed database |
| `PRODUCTION_JWT_SECRET` | same value the API uses |
| `RENDER_API_DEPLOY_HOOK`, `RENDER_WORKER_DEPLOY_HOOK`, `RENDER_BEAT_DEPLOY_HOOK` | Render deploy hook URLs |
| `VERCEL_DEPLOY_HOOK` | Vercel deploy hook URL |

## Production environment variables

Set these on the API, worker and beat (see `.env.example` for every variable):

```
ENVIRONMENT=production
DATABASE_URL=…            REDIS_URL=…            CELERY_BROKER_URL=…
JWT_SECRET=<48+ random bytes, from a secret store>
CORS_ORIGINS=https://<web origin>                 # exact origins, no wildcard
COOKIE_SECURE=true
COOKIE_SAMESITE=none      # web and API on different sites; use lax when both share a site
SMTP_URL=smtp://user:pass@host:587               # empty = emails are only logged
MODEL_DIR=/app/machine_learning/artifacts         REPORT_DIR=<persistent path>
```

`scripts/seed.py` refuses to run when `ENVIRONMENT=production`. Demo accounts are for local use only.

## Checks before going live

The blueprint warns not to assume free hosting supports every service. Verify each of these with the
provider chosen:
- Memory: the selected models (logistic regression, XGBoost, Random Forest) are small. TensorFlow is imported
  only if an LSTM version is activated. The compose file allows 1.5 GB per API and worker container; keep
  that headroom if LSTM models are served.
- WebSockets: the provider must support them and its idle timeout must suit long-lived connections. The client
  reconnects and polls every 10 s while disconnected.
- Background workers and a single scheduler must be supported (some free tiers sleep or lack workers).
- Redis must be persistent, and the database must have backups.
- Artifact and report storage must be durable across deploys.
- Each service needs resource limits, health checks and secrets set in the provider, not in the repository.

## Release steps (manual, without the gate)

```bash
alembic -c backend/alembic.ini upgrade head        # against the production DATABASE_URL
docker build -f backend/Dockerfile -t predictai-api .
docker build --build-arg VITE_API_URL=https://api.example.com -t predictai-web frontend
# push both images to the registry the provider pulls from, then restart api, worker and beat
```
