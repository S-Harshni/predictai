-- PredictAI SQL analytics portfolio (PostgreSQL 16).
-- Run against a seeded database:  database/run_portfolio.sh  (or psql "$PSQL_URL" -f this file)
-- Data provenance: telemetry is NASA C-MAPSS FD001 (benchmark); maintenance logs, failures, parts and costs are
-- SYNTHETIC (scripts/seed.py, provenance = 'synthetic'). Results describe the demo data, not a real fleet.
-- Saved outputs: reports/sql/analytics_results.txt (database/run_portfolio.sh).

\echo '== Q1. Rolling 10-cycle mean temperature (T50) per asset: window frame over the typed view'
SELECT e.asset_tag,
       v.cycle,
       round(v.temperature::numeric, 2) AS temperature_degr,
       round(avg(v.temperature) OVER w::numeric, 2) AS rolling_mean_10,
       round((v.temperature - avg(v.temperature) OVER w)::numeric, 2) AS deviation
FROM sensor_analytics_view v
JOIN equipment e ON e.id = v.equipment_id
WHERE e.asset_tag = 'EQ-101'
WINDOW w AS (PARTITION BY v.equipment_id ORDER BY v.cycle ROWS BETWEEN 9 PRECEDING AND CURRENT ROW)
ORDER BY v.cycle DESC
LIMIT 10;

\echo '== Q2. Temperature drift per asset: first vs last 20 cycles (CTE + window ranking)'
WITH ranked AS (
    SELECT equipment_id, temperature,
           row_number() OVER (PARTITION BY equipment_id ORDER BY cycle)      AS from_start,
           row_number() OVER (PARTITION BY equipment_id ORDER BY cycle DESC) AS from_end
    FROM sensor_analytics_view
), drift AS (
    SELECT equipment_id,
           avg(temperature) FILTER (WHERE from_start <= 20) AS early_mean,
           avg(temperature) FILTER (WHERE from_end <= 20)   AS recent_mean,
           count(*) AS cycles
    FROM ranked
    GROUP BY equipment_id
)
SELECT e.asset_tag, d.cycles,
       round(d.early_mean::numeric, 2)  AS early_mean,
       round(d.recent_mean::numeric, 2) AS recent_mean,
       round((d.recent_mean - d.early_mean)::numeric, 2) AS drift_degr,
       rank() OVER (ORDER BY d.recent_mean - d.early_mean DESC) AS drift_rank
FROM drift d
JOIN equipment e ON e.id = d.equipment_id
ORDER BY drift_rank
LIMIT 10;

\echo '== Q3. Failures and downtime by asset (JOINs + aggregation), synthetic history'
SELECT e.asset_tag, et.name AS equipment_type, f.name AS facility,
       count(fh.id)                                  AS failures,
       round(coalesce(sum(fh.downtime_hours), 0)::numeric, 1) AS downtime_hours,
       max(fh.occurred_at)::date                     AS last_failure
FROM equipment e
JOIN equipment_types et ON et.id = e.type_id
JOIN facilities f       ON f.id = e.facility_id
LEFT JOIN failure_history fh ON fh.equipment_id = e.id
GROUP BY e.asset_tag, et.name, f.name
HAVING count(fh.id) > 0
ORDER BY failures DESC, downtime_hours DESC
LIMIT 10;

\echo '== Q4. Mean time between failures per asset (LAG over each asset''s failure sequence)'
WITH gaps AS (
    SELECT equipment_id, occurred_at,
           occurred_at - lag(occurred_at) OVER (PARTITION BY equipment_id ORDER BY occurred_at) AS gap
    FROM failure_history
)
SELECT e.asset_tag,
       count(*) + 1 AS failures,
       round((extract(epoch FROM avg(gap)) / 86400)::numeric, 1) AS mtbf_days
FROM gaps g
JOIN equipment e ON e.id = g.equipment_id
WHERE gap IS NOT NULL
GROUP BY e.asset_tag
ORDER BY mtbf_days
LIMIT 10;

\echo '== Q5. Monthly maintenance cost by type with a running total (date_trunc + cumulative window)'
WITH monthly AS (
    SELECT date_trunc('month', actual_start)::date AS month,
           maintenance_type,
           count(*) AS jobs,
           sum(labor_cost + parts_cost) AS cost
    FROM maintenance_logs
    GROUP BY 1, 2
)
SELECT month, maintenance_type, jobs,
       round(cost::numeric, 0) AS cost,
       round(sum(cost) OVER (PARTITION BY maintenance_type ORDER BY month)::numeric, 0) AS running_cost
FROM monthly
ORDER BY month DESC, maintenance_type
LIMIT 12;

\echo '== Q6. Planned vs unplanned share and MTTR by facility (conditional aggregation)'
SELECT f.name AS facility,
       count(*) AS jobs,
       round(100.0 * count(*) FILTER (WHERE ml.maintenance_type IN ('PREVENTIVE', 'PREDICTIVE')) / count(*), 1) AS planned_pct,
       round(avg(extract(epoch FROM ml.actual_end - ml.actual_start) / 3600)
             FILTER (WHERE ml.maintenance_type = 'CORRECTIVE')::numeric, 2) AS mttr_hours
FROM maintenance_logs ml
JOIN equipment e  ON e.id = ml.equipment_id
JOIN facilities f ON f.id = e.facility_id
GROUP BY f.name
ORDER BY f.name;

\echo '== Q7. Current risk ranking with the latest prediction and open work (view + correlated subquery)'
SELECT e.asset_tag, lr.cycle, round(lr.probability::numeric, 3) AS failure_probability,
       round(lr.predicted_rul_cycles::numeric, 1) AS rul_cycles, lr.risk_level,
       (SELECT count(*) FROM work_orders wo
         WHERE wo.equipment_id = e.id AND wo.status NOT IN ('COMPLETED', 'CANCELLED')) AS open_work_orders
FROM equipment_latest_risk_view lr
JOIN equipment e ON e.id = lr.equipment_id
ORDER BY lr.probability DESC, lr.predicted_rul_cycles
LIMIT 10;

\echo '== Q8. Parts below reorder level and their committed demand (JOIN + aggregation over the ledger)'
SELECT p.sku, p.name, p.quantity_on_hand, p.quantity_reserved,
       p.quantity_on_hand - p.quantity_reserved AS available, p.reorder_level,
       coalesce(sum(t.quantity) FILTER (WHERE t.action = 'CONSUME'), 0) AS consumed_to_date
FROM spare_parts p
LEFT JOIN spare_part_transactions t ON t.part_id = p.id
GROUP BY p.id
HAVING p.quantity_on_hand - p.quantity_reserved <= p.reorder_level
ORDER BY available;

\echo '== Q9. Transactional reservation: lock the row, check availability, update stock, all or nothing (rolled back)'
-- This mirrors app/work_orders/service.py::part_transaction. The CHECK constraint
-- (quantity_reserved <= quantity_on_hand) is the last line of defence; SELECT ... FOR UPDATE makes
-- concurrent reservations queue instead of overselling. Rolled back so the demo data is unchanged.
BEGIN;
SELECT id, sku, quantity_on_hand - quantity_reserved AS available
FROM spare_parts WHERE sku = 'FLT-OIL-12' ORDER BY id LIMIT 1 FOR UPDATE;
UPDATE spare_parts SET quantity_reserved = quantity_reserved + 1, updated_at = now()
WHERE id = (SELECT id FROM spare_parts WHERE sku = 'FLT-OIL-12' ORDER BY id LIMIT 1)
  AND quantity_on_hand - quantity_reserved >= 1
RETURNING sku, quantity_on_hand, quantity_reserved;
ROLLBACK;

\echo '== Q10. EXPLAIN ANALYZE: latest readings for one asset use the (equipment_id, cycle DESC) index'
EXPLAIN (ANALYZE, BUFFERS, COSTS OFF, TIMING OFF, SUMMARY OFF)
SELECT cycle, sensor_values
FROM sensor_readings
WHERE equipment_id = (SELECT id FROM equipment WHERE asset_tag = 'EQ-101')
ORDER BY cycle DESC
LIMIT 50;

\echo '== Q11. EXPLAIN ANALYZE: open alerts for a facility use the (facility_id, status, created_at DESC) index'
EXPLAIN (ANALYZE, COSTS OFF, TIMING OFF, SUMMARY OFF)
SELECT id, severity, message
FROM alerts
WHERE facility_id = (SELECT facility_id FROM equipment WHERE asset_tag = 'EQ-101')
  AND status = 'OPEN'
ORDER BY created_at DESC
LIMIT 20;
