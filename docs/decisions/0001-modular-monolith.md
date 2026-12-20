# 0001 · Modular monolith with separate worker and scheduler processes

**Context.** The product has one team and one deployable domain: assets, work orders, predictions, analytics and
notifications. These share transactions (a work-order close touches orders, parts, logs, alerts and audit).
Model inference and report generation are slower and must not block requests.

**Decision.**
- **One process for the domain.** One FastAPI application holds the domain modules (`backend/app/<module>`),
  each with its own models, schemas, service and routes.
- **Separate processes only where needed:**
  - a Celery **worker** for inference, CSV reports and email;
  - exactly one Celery **beat** for the outbox dispatcher (every second) and report expiry (hourly).
- **Redis** is the cache, the rate-limit store, the broker and the pub/sub bus for live events.

**Consequences.**
- Cross-module invariants are plain database transactions, and a local stack is five containers.
- Modules can be split out later along their existing boundaries.
- The API and worker share the code and the model artifacts, so they must be deployed from the same commit.
- macOS: Celery's prefork pool fails under the `spawn` start method, so the worker runs with
  `--pool=threads` locally. Linux containers keep prefork.
