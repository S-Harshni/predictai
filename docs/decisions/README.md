# Architecture decision records

Short records of choices that shape the code. Each one gives the context, the decision and its consequences.

| # | Decision |
|---|---|
| [0001](0001-modular-monolith.md) | Modular monolith with separate worker and scheduler processes |
| [0002](0002-transactional-outbox.md) | Transactional outbox between the database and Celery |
| [0003](0003-telemetry-jsonb-typed-view.md) | Telemetry as JSONB with a typed analytics view |
| [0004](0004-engine-level-split.md) | Split by engine; select on validation; score the official test set once |
| [0005](0005-token-model.md) | Memory-held access token, rotating HttpOnly refresh cookie with reuse detection |
| [0006](0006-dataset-sources.md) | Dataset sources, checksums and labelling of simulated and synthetic data |
| [0007](0007-concurrency-in-the-database.md) | Enforce scheduling and stock invariants in PostgreSQL, not only in code |
