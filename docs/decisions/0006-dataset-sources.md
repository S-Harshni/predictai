# 0006 · Dataset sources, checksums and labelling of simulated and synthetic data

**Context.** The project needs run-to-failure telemetry with ground truth, and the budget is $0. NASA's C-MAPSS
download (data.nasa.gov / PHM S3) returned "Access Denied" during the build. Maintenance costs and failure
logs for real assets are not available.

**Decision.**
- **C-MAPSS FD001** is fetched from a public GitHub mirror and verified byte-for-byte against recorded SHA-256
  checksums (`scripts/download.py`). **UCI AI4I 2020** (CC BY 4.0) is fetched from UCI.
- **Nothing generated is committed.** Raw and processed data are git-ignored and rebuilt by scripts; the ETL
  records the checksums it read.
- **Synthetic history.** Maintenance logs, failures, parts and costs for the demo are generated
  (`scripts/seed.py`, seed 42), stored with `provenance = 'synthetic'` and exported to `data/synthetic/` for
  review. They are never used as model labels.
- **Labelling.** Telemetry "live" in the demo is the C-MAPSS test set replayed through the real API in
  accelerated time. It is described that way in the UI, README and resume bullets.

**Consequences.**
- The pipeline is reproducible from a clean clone.
- Claims stay scoped: model metrics are benchmark results; downtime "reduction" is a simulated policy result
  with stated assumptions and a bootstrap interval, not a measured saving.
