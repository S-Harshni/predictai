# 0003 · Telemetry as JSONB with a typed analytics view

**Context.** Equipment types carry different sensor sets. C-MAPSS engines have 21 sensors and 3 settings; the
AI4I-style CNC machines have process variables and no time series. A column per sensor would need a migration
per equipment type.

**Decision.**
- **Storage.** `sensor_readings` stores `sensor_values` as JSONB, tagged with `sensor_schema`
  (for example `cmapss_fd001_v1`). Ingestion checks each reading against its schema's exact key set and
  rejects bad rows individually with a reason, for example `FIELD_MISMATCH`, `UNSUPPORTED_SCHEMA` or
  `CYCLE_ALREADY_RECORDED`. Non-finite values (NaN, ±inf) fail request validation (422).
- **Uniqueness.** `(equipment_id, source_id)` and `(equipment_id, cycle)` are unique, so a resend is a
  duplicate, not a new row. An index on `(equipment_id, cycle DESC)` serves the "latest N readings" path used
  by inference and charts.
- **Typed view.** `sensor_analytics_view` exposes typed columns for SQL analysis. It includes a `temperature`
  column (T50), **only for the schema that actually has one**; other equipment types are not given a fake
  temperature.

**Consequences.**
- Adding an equipment type is data plus a schema definition, not DDL.
- Analytics SQL reads the view, and `EXPLAIN ANALYZE` confirms the index is used
  (`reports/sql/analytics_results.txt`).
- JSONB costs some storage and casting compared with typed columns. That is acceptable at this scale.
