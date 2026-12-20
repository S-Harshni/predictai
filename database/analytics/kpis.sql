-- KPI definitions, identical to the API (backend/app/analytics/service.py::kpis + derive_kpis, unit-tested in
-- backend/tests/unit/test_kpis.py). Window: the last 180 days, all non-archived assets. Edit the params CTE.
--
--   asset_hours        scheduled exposure: hours each asset existed inside the window
--   downtime_hours     unplanned failure downtime + documented maintenance work hours
--   MTBF (hours)       (asset_hours - downtime_hours) / failures       (operating time between failures)
--   MTTR (hours)       unplanned failure downtime / failures
--   availability       1 - downtime_hours / asset_hours
--   maintenance cost   documented labor + parts on maintenance logs (completed work orders only)
--
-- The history these run on is SYNTHETIC demo data (provenance = 'synthetic').

WITH params AS (
    SELECT now() - interval '180 days' AS start_at, now() AS end_at
), assets AS (
    SELECT e.id, GREATEST(p.start_at, COALESCE(e.installed_at, p.start_at)) AS since
    FROM equipment e, params p
    WHERE e.status <> 'ARCHIVED'
), exposure AS (
    SELECT COUNT(*) AS asset_count,
           COALESCE(SUM(GREATEST(EXTRACT(EPOCH FROM (p.end_at - a.since)) / 3600.0, 0)), 0) AS asset_hours
    FROM assets a, params p
), failures AS (
    SELECT COUNT(*) AS n, COALESCE(SUM(fh.downtime_hours), 0) AS hours
    FROM failure_history fh JOIN assets a ON a.id = fh.equipment_id, params p
    WHERE fh.occurred_at >= p.start_at AND fh.occurred_at < p.end_at
), work AS (
    SELECT COUNT(*) AS n,
           COALESCE(SUM(EXTRACT(EPOCH FROM (ml.actual_end - ml.actual_start)) / 3600.0), 0) AS hours,
           COALESCE(SUM(ml.labor_cost), 0) AS labor,
           COALESCE(SUM(ml.parts_cost), 0) AS parts
    FROM maintenance_logs ml JOIN assets a ON a.id = ml.equipment_id, params p
    WHERE ml.actual_end >= p.start_at AND ml.actual_end < p.end_at
      AND (ml.work_order_id IS NULL OR EXISTS (SELECT 1 FROM work_orders w WHERE w.id = ml.work_order_id AND w.status = 'COMPLETED'))
)
SELECT x.asset_count,
       round(x.asset_hours::numeric, 1)                                            AS asset_hours,
       f.n                                                                         AS failures,
       round((f.hours + w.hours)::numeric, 1)                                      AS downtime_hours,
       round(((x.asset_hours - f.hours - w.hours) / NULLIF(f.n, 0))::numeric, 1)   AS mtbf_hours,
       round((f.hours / NULLIF(f.n, 0))::numeric, 2)                               AS mttr_hours,
       round((1 - (f.hours + w.hours) / NULLIF(x.asset_hours, 0))::numeric, 4)     AS availability,
       round((w.labor + w.parts)::numeric, 2)                                      AS maintenance_cost
FROM exposure x, failures f, work w;
