"""Database-level guarantees, analytics views and role/permission reference data.

Revision ID: 0002
Revises: 0001
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ROLES = {
    "ADMIN": "Organization administrator: users, roles, facility access and explicit overrides",
    "MANAGER": "Facility manager: assets, approvals, assignment, review and reports for member facilities",
    "TECHNICIAN": "Technician: executes assigned work orders and sees assigned assets",
}

# permission code -> roles that hold it (the access matrix; scope rules are applied in services)
PERMISSIONS: dict[str, tuple[str, ...]] = {
    "users.manage": ("ADMIN",),
    "users.create_technician": ("ADMIN", "MANAGER"),
    "assets.read": ("ADMIN", "MANAGER", "TECHNICIAN"),
    "assets.write": ("ADMIN", "MANAGER"),
    "sensors.ingest": ("ADMIN", "MANAGER"),
    "predictions.read": ("ADMIN", "MANAGER", "TECHNICIAN"),
    "predictions.request": ("ADMIN", "MANAGER"),
    "alerts.read": ("ADMIN", "MANAGER", "TECHNICIAN"),
    "alerts.ack": ("ADMIN", "MANAGER"),
    "work_orders.read": ("ADMIN", "MANAGER", "TECHNICIAN"),
    "work_orders.create": ("ADMIN", "MANAGER"),
    "work_orders.approve": ("ADMIN", "MANAGER"),
    "work_orders.assign": ("ADMIN", "MANAGER"),
    "work_orders.execute": ("TECHNICIAN",),
    "work_orders.review": ("ADMIN", "MANAGER"),
    "work_orders.cancel": ("ADMIN", "MANAGER"),
    "work_orders.override": ("ADMIN",),
    "schedule.read": ("ADMIN", "MANAGER", "TECHNICIAN"),
    "parts.read": ("ADMIN", "MANAGER", "TECHNICIAN"),
    "parts.reserve": ("ADMIN", "MANAGER", "TECHNICIAN"),
    "parts.consume": ("ADMIN", "TECHNICIAN"),
    "parts.release": ("ADMIN", "MANAGER"),
    "parts.restock": ("ADMIN", "MANAGER"),
    "analytics.read": ("ADMIN", "MANAGER", "TECHNICIAN"),
    "reports.create": ("ADMIN", "MANAGER"),
    "models.read": ("ADMIN", "MANAGER", "TECHNICIAN"),
    "audit.read": ("ADMIN", "MANAGER", "TECHNICIAN"),
    "jobs.replay": ("ADMIN",),
}


def upgrade() -> None:
    # A technician cannot hold two overlapping active bookings (half-open ranges, so back-to-back is allowed).
    op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")
    op.execute(
        """
        ALTER TABLE maintenance_schedule ADD CONSTRAINT ex_schedule_technician_overlap
        EXCLUDE USING gist (technician_id WITH =, tstzrange(start_at, end_at, '[)') WITH &&)
        WHERE (status = 'SCHEDULED')
        """
    )

    # Audit log is append-only.
    op.execute(
        """
        CREATE FUNCTION audit_logs_block_mutation() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          RAISE EXCEPTION 'audit_logs is append-only' USING ERRCODE = 'insufficient_privilege';
        END $$;
        CREATE TRIGGER audit_logs_no_update BEFORE UPDATE OR DELETE ON audit_logs
          FOR EACH ROW EXECUTE FUNCTION audit_logs_block_mutation();
        """
    )

    # Typed view over JSONB telemetry. Only C-MAPSS FD001 readings carry these measurements
    # (units as published: temperatures in degrees Rankine, pressures in psia, speeds in rpm).
    op.execute(
        """
        CREATE VIEW sensor_analytics_view AS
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
        WHERE r.sensor_schema = 'cmapss_fd001_v1'
        """
    )

    # Latest failure-risk prediction per asset (from whichever model produced it).
    op.execute(
        """
        CREATE VIEW equipment_latest_risk_view AS
        SELECT DISTINCT ON (fp.equipment_id)
               fp.equipment_id, e.facility_id, fp.cycle, fp.probability, fp.risk_level,
               rp.predicted_rul_cycles, fp.model_id, fp.created_at
        FROM failure_predictions fp
        JOIN equipment e ON e.id = fp.equipment_id
        LEFT JOIN rul_predictions rp ON rp.id = fp.rul_prediction_id
        ORDER BY fp.equipment_id, fp.cycle DESC, fp.created_at DESC
        """
    )

    for i, (name, desc) in enumerate(ROLES.items(), start=1):
        op.execute(f"INSERT INTO roles (id, name, description) VALUES ({i}, '{name}', '{desc}')")
    role_ids = {name: i for i, name in enumerate(ROLES, start=1)}
    for j, (code, roles) in enumerate(PERMISSIONS.items(), start=1):
        op.execute(f"INSERT INTO permissions (id, code, description) VALUES ({j}, '{code}', '')")
        for role in roles:
            op.execute(f"INSERT INTO role_permissions (role_id, permission_id) VALUES ({role_ids[role]}, {j})")


def downgrade() -> None:
    # Role assignments reference the roles this revision seeds, so they go with them.
    op.execute("DELETE FROM user_roles; DELETE FROM role_permissions; DELETE FROM permissions; DELETE FROM roles;")
    op.execute("DROP VIEW IF EXISTS equipment_latest_risk_view")
    op.execute("DROP VIEW IF EXISTS sensor_analytics_view")
    op.execute("DROP TRIGGER IF EXISTS audit_logs_no_update ON audit_logs; DROP FUNCTION IF EXISTS audit_logs_block_mutation()")
    op.execute("ALTER TABLE maintenance_schedule DROP CONSTRAINT IF EXISTS ex_schedule_technician_overlap")
