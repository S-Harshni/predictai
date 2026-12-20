-- Analytical views. Created by migration 0002 (backend/migrations/versions/0002_constraints_views_reference_data.py);
-- kept here so the SQL can be read and run on its own. CREATE OR REPLACE keeps this file re-runnable.

-- Typed view over the JSONB telemetry. Only C-MAPSS FD001 readings carry these measurements, so the view is
-- filtered to that schema; the AI4I/CNC asset has no temperature series here and is deliberately absent.
-- "temperature" is T50 (LPT outlet), the sensor with the clearest degradation trend in FD001. Units as published:
-- temperatures in degrees Rankine, pressures in psia, speeds in rpm.
CREATE OR REPLACE VIEW sensor_analytics_view AS
SELECT r.equipment_id,
       e.facility_id,
       r.cycle,
       r.observed_at,
       (r.sensor_values->>'s4')::double precision  AS temperature,          -- T50, LPT outlet (degR)
       (r.sensor_values->>'s3')::double precision  AS hpc_outlet_temp,      -- T30 (degR)
       (r.sensor_values->>'s2')::double precision  AS lpc_outlet_temp,      -- T24 (degR)
       (r.sensor_values->>'s7')::double precision  AS hpc_outlet_pressure,  -- P30 (psia)
       (r.sensor_values->>'s11')::double precision AS hpc_static_pressure,  -- Ps30 (psia)
       (r.sensor_values->>'s9')::double precision  AS core_speed,           -- Nc (rpm)
       (r.sensor_values->>'s15')::double precision AS bypass_ratio          -- BPR
FROM sensor_readings r
JOIN equipment e ON e.id = r.equipment_id
WHERE r.sensor_schema = 'cmapss_fd001_v1';

-- Latest failure-risk prediction per asset, with the paired RUL estimate.
CREATE OR REPLACE VIEW equipment_latest_risk_view AS
SELECT DISTINCT ON (fp.equipment_id)
       fp.equipment_id, e.facility_id, fp.cycle, fp.probability, fp.risk_level,
       rp.predicted_rul_cycles, fp.model_id, fp.created_at
FROM failure_predictions fp
JOIN equipment e ON e.id = fp.equipment_id
LEFT JOIN rul_predictions rp ON rp.id = fp.rul_prediction_id
ORDER BY fp.equipment_id, fp.cycle DESC, fp.created_at DESC;
