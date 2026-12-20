# 0002 · Transactional outbox between the database and Celery

**Context.** Ingesting a reading must lead to exactly one prediction, even if the broker is down or the request
is retried. Publishing to the broker inside the request has two failure modes: a message can be lost when the
commit succeeds but the publish fails, or a phantom message can be sent when the publish succeeds but the
commit rolls back.

**Decision.**
- **Write events in the business transaction.** Events go into `outbox_events`, with a unique `dedup_key` such
  as `predict:{asset}:{cycle}`, in the same transaction as the business change.
- **Dispatch from the table.** A beat-scheduled dispatcher claims unpublished rows with
  `FOR UPDATE SKIP LOCKED`, sends them, and records `attempts`, `last_error` and `published_at`.
- **Make the tasks idempotent:**
  - predictions are unique per (asset, cycle, model);
  - alerts are deduplicated by a partial unique index while open;
  - reports are keyed by job id.
- **Retries:**
  - Transient failures retry with exponential backoff.
  - After the retries are used up, a row goes to `failed_jobs`. An admin can replay it once (`409` on a
    second replay).
- **Live events** are queued on the session and published to Redis only **after commit**. A rolled-back change
  never reaches a browser.

**Consequences.**
- Delivery is at-least-once with idempotent effects. Tested in
  `backend/tests/integration/test_worker.py`, which covers a broker outage, a repeated message, a transient
  database error and retry exhaustion followed by replay.
- Each event adds up to about one second of latency (the dispatcher interval).
