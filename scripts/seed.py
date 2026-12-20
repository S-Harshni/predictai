"""Seed a local demo: two organizations, facilities, users for every role, C-MAPSS-backed assets, spare parts,
labelled synthetic maintenance/failure history, telemetry, predictions and a few work orders.

    python scripts/seed.py            # refuses to touch a non-empty database
    python scripts/seed.py --reset    # truncate application tables first (local development only)

Demo accounts share one password: SEED_DEMO_PASSWORD from the environment, default "PredictAI-demo-2026".
The script refuses to run when ENVIRONMENT=production.
"""

from __future__ import annotations

import argparse
import csv
import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "scripts"))

from sqlalchemy import func, select, text  # noqa: E402

from app import models  # noqa: E402,F401
from app.assets.models import Equipment, EquipmentType, FailureHistory  # noqa: E402
from app.auth.access import load_context  # noqa: E402
from app.auth.models import Facility, FacilityMembership, NotificationPreference, Organization, Role, User, UserRole  # noqa: E402
from app.auth.security import hash_password  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.database import session_scope  # noqa: E402
from app.predictions.features import CMAPSS_SCHEMA  # noqa: E402
from app.predictions.registry import sync_registry  # noqa: E402
from app.work_orders.models import MaintenanceLog, SparePart  # noqa: E402

SEED = 42
DEMO_DOMAIN = "predictai.example"  # reserved name (RFC 2606): mail can never reach a real inbox
SYNTHETIC_DIR = ROOT / "data" / "synthetic"
FAILURE_TYPES = ["HPC degradation", "Bearing wear", "Seal leak", "Fuel nozzle fouling", "Sensor fault"]
PARTS = [
    ("BRG-6204", "Shaft bearing 6204", 85.0, 6),
    ("SEAL-KIT-A", "HPC seal kit", 240.0, 3),
    ("FLT-OIL-12", "Oil filter", 32.5, 10),
    ("NOZ-FUEL-3", "Fuel nozzle", 410.0, 2),
    ("SNS-T50", "T50 temperature sensor", 195.0, 3),
    ("GSK-COMB-8", "Combustor gasket set", 58.0, 5),
    ("BLD-HPC-S1", "HPC stage-1 blade", 720.0, 2),
    ("LUB-SYN-5L", "Synthetic lubricant 5 L", 64.0, 8),
]


def truncate() -> None:
    with session_scope() as db:
        tables = [t for (t,) in db.execute(text("SELECT tablename FROM pg_tables WHERE schemaname = 'public' AND tablename NOT IN ('alembic_version','roles','permissions','role_permissions')"))]
        db.execute(text("TRUNCATE " + ", ".join(f'"{t}"' for t in tables) + " RESTART IDENTITY CASCADE"))


def pick_units() -> list[int]:
    rul = pd.read_csv(ROOT / "data" / "processed" / "cmapss_fd001_test_rul.csv").sort_values(["true_rul", "unit_id"])
    return [int(u) for u in rul["unit_id"].to_numpy()[::4][:25]]  # 25 engines spanning the whole RUL range


def seed(password: str) -> dict[str, object]:
    rng = np.random.default_rng(SEED)
    now = datetime.now(UTC).replace(microsecond=0)
    with session_scope() as db:
        n_models = sync_registry(db)
        roles = {r.name: r.id for r in db.scalars(select(Role))}
        org = Organization(name="Demo Aero Maintenance")
        org_b = Organization(name="Second Tenant Co")
        db.add_all([org, org_b])
        db.flush()
        north = Facility(organization_id=org.id, name="North Hangar", timezone="UTC")
        south = Facility(organization_id=org.id, name="South Hangar", timezone="UTC")
        plant_b = Facility(organization_id=org_b.id, name="Tenant B Plant", timezone="UTC")
        db.add_all([north, south, plant_b])
        db.flush()

        pw = hash_password(password)
        people = [
            ("admin", "Alex Rivera", "ADMIN", [north, south], org),
            ("manager.north", "Priya Nair", "MANAGER", [north], org),
            ("manager.south", "Sam Okafor", "MANAGER", [south], org),
            ("tech.jordan", "Jordan Lee", "TECHNICIAN", [north], org),
            ("tech.maya", "Maya Chen", "TECHNICIAN", [north], org),
            ("tech.diego", "Diego Santos", "TECHNICIAN", [south], org),
            ("admin.b", "Robin Hale", "ADMIN", [plant_b], org_b),
        ]
        users: dict[str, User] = {}
        for key, name, role, facilities, o in people:
            u = User(org_id=o.id, email=f"{key}@{DEMO_DOMAIN}", full_name=name, password_hash=pw)
            db.add(u)
            db.flush()
            db.add(UserRole(user_id=u.id, role_id=roles[role]))
            for f in facilities:
                db.add(FacilityMembership(user_id=u.id, facility_id=f.id))
            users[key] = u
        db.add(NotificationPreference(user_id=users["manager.north"].id, email_enabled=True, min_severity="CRITICAL"))

        engine = EquipmentType(organization_id=org.id, name="Turbofan engine", sensor_schema=CMAPSS_SCHEMA, description="Telemetry schema of NASA C-MAPSS FD001 (21 sensors, 3 settings)")
        cnc = EquipmentType(organization_id=org.id, name="CNC milling machine", sensor_schema=None, description="AI4I-style process machine; no time-series model (use /predict/failure/ai4i)")
        engine_b = EquipmentType(organization_id=org_b.id, name="Turbofan engine", sensor_schema=CMAPSS_SCHEMA, description="C-MAPSS FD001 schema")
        db.add_all([engine, cnc, engine_b])
        db.flush()

        units = pick_units()
        assets: list[Equipment] = []
        for i, unit in enumerate(units):
            fac = north if i % 5 < 3 else south
            e = Equipment(
                facility_id=fac.id, type_id=engine.id, asset_tag=f"EQ-{101 + i}", serial_number=f"TF-{2019 + i % 5}-{4100 + unit:05d}",
                name=f"Turbofan {chr(65 + i % 4)}{101 + i}", installed_at=now - timedelta(days=int(rng.integers(400, 1400))),
                provenance={"dataset": "C-MAPSS FD001", "file": "test_FD001", "unit": unit, "note": "public simulated benchmark trajectory"},
                created_by=users["admin"].id,
            )
            db.add(e)
            assets.append(e)
        for j, fac in enumerate((north, south)):
            for k in range(2):
                db.add(Equipment(facility_id=fac.id, type_id=cnc.id, asset_tag=f"CNC-{j + 1}{k + 1}", serial_number=f"MILL-{7300 + 10 * j + k}", name=f"CNC mill {j + 1}{k + 1}",
                                 installed_at=now - timedelta(days=900), provenance={"dataset": "none", "note": "no telemetry; AI4I classifier available on demand"}, created_by=users["admin"].id))
        other_units = [u for u in range(1, 101) if u not in units][:3]
        for k, unit in enumerate(other_units):
            db.add(Equipment(facility_id=plant_b.id, type_id=engine_b.id, asset_tag=f"B-{201 + k}", serial_number=f"TB-{9000 + unit}", name=f"Tenant B engine {k + 1}",
                             provenance={"dataset": "C-MAPSS FD001", "file": "test_FD001", "unit": unit}, created_by=users["admin.b"].id))
        for fac in (north, south):
            for sku, name, cost, reorder in PARTS:
                db.add(SparePart(facility_id=fac.id, sku=sku, name=name, unit_cost=cost, quantity_on_hand=int(rng.integers(reorder, reorder * 4 + 1)), reorder_level=reorder))
        db.flush()

        # Synthetic operational history (labelled provenance='synthetic'); also exported to data/synthetic for review.
        logs, failures = [], []
        rate = get_settings().labor_rate_per_hour
        for e in assets:
            t = now - timedelta(days=180)
            while True:
                t += timedelta(days=float(rng.uniform(35, 60)))
                if t > now - timedelta(days=3):
                    break
                hours = float(np.round(rng.uniform(6, 14), 1))
                parts_cost = float(np.round(rng.uniform(80, 900), 2))
                logs.append(dict(equipment_id=e.id, actual_start=t, actual_end=t + timedelta(hours=hours), labor_hours=hours, labor_cost=round(hours * rate, 2), parts_cost=parts_cost,
                                 maintenance_type="PREVENTIVE", notes="Scheduled inspection (synthetic record)", provenance="synthetic"))
            for _ in range(int(rng.poisson(0.8))):
                at = now - timedelta(days=float(rng.uniform(5, 175)))
                downtime = float(np.round(rng.uniform(18, 96), 1))
                ftype = str(rng.choice(FAILURE_TYPES))
                failures.append(dict(equipment_id=e.id, occurred_at=at, failure_type=ftype, downtime_hours=downtime, provenance="synthetic", notes="Unplanned stop (synthetic record)"))
                repair = float(np.round(rng.uniform(8, 30), 1))
                logs.append(dict(equipment_id=e.id, actual_start=at, actual_end=at + timedelta(hours=repair), labor_hours=repair, labor_cost=round(repair * rate, 2),
                                 parts_cost=float(np.round(rng.uniform(400, 4500), 2)), maintenance_type="CORRECTIVE", notes=f"Corrective repair: {ftype} (synthetic record)", provenance="synthetic"))
        db.add_all([MaintenanceLog(**row) for row in logs])
        db.add_all([FailureHistory(**row) for row in failures])
        for e in assets:
            last = max((row["actual_end"] for row in logs if row["equipment_id"] == e.id), default=None)
            e.last_maintenance_at = last
        tags = {e.id: e.asset_tag for e in assets}
        SYNTHETIC_DIR.mkdir(parents=True, exist_ok=True)
        for name, rows in (("maintenance_logs.csv", logs), ("failure_history.csv", failures)):
            with (SYNTHETIC_DIR / name).open("w", newline="") as fh:
                w = csv.DictWriter(fh, fieldnames=["asset_tag", *[k for k in rows[0] if k != "equipment_id"]])
                w.writeheader()
                for row in sorted(rows, key=lambda r: (tags[r["equipment_id"]], str(r.get("actual_start", r.get("occurred_at"))))):
                    w.writerow({"asset_tag": tags[row["equipment_id"]], **{k: v for k, v in row.items() if k != "equipment_id"}})
        return {"models": n_models, "assets": len(assets), "logs": len(logs), "failures": len(failures), "users": {k: u.id for k, u in users.items()}, "north": north.id, "south": south.id}


def demo_work_orders(ids: dict[str, object]) -> None:
    """Exercise the real workflow: one closed order, one assigned, one awaiting approval."""
    from app.work_orders import service  # noqa: PLC0415
    from app.work_orders.schemas import TransitionIn, WorkOrderCreate  # noqa: PLC0415

    users = ids["users"]
    now = datetime.now(UTC).replace(second=0, microsecond=0)
    with session_scope() as db:
        risky = db.execute(text(
            "SELECT r.equipment_id, a.id AS alert_id FROM equipment_latest_risk_view r JOIN equipment e ON e.id = r.equipment_id "
            "LEFT JOIN alerts a ON a.equipment_id = e.id AND a.status = 'OPEN' WHERE e.facility_id = :f ORDER BY r.probability DESC, r.predicted_rul_cycles LIMIT 3"
        ), {"f": ids["north"]}).all()
    mgr = lambda db: load_context(db, users["manager.north"], request_id="seed")  # noqa: E731
    tech = lambda db: load_context(db, users["tech.jordan"], request_id="seed")  # noqa: E731

    def step(actor, wo_id, **kw):  # type: ignore[no-untyped-def]
        with session_scope() as db:
            ctx = actor(db)
            wo = service.get_visible(db, ctx, wo_id)
            return service.transition(db, ctx, wo_id, TransitionIn(version=wo.version, **kw)).id

    # 1) Completed predictive job on the highest-risk asset's alert (manager -> technician -> manager).
    with session_scope() as db:
        wo, _ = service.create(db, mgr(db), WorkOrderCreate(equipment_id=risky[0].equipment_id, alert_id=risky[0].alert_id, title="Borescope inspection and HPC seal replacement",
                                                             reason="Critical failure risk from predictive model", priority="CRITICAL", due_at=now + timedelta(days=1)), "seed-wo-1")
        wo1 = wo.id
    step(mgr, wo1, to_status="APPROVED")
    step(mgr, wo1, to_status="ASSIGNED", assignee_id=users["tech.jordan"], scheduled_start=now - timedelta(hours=8), scheduled_end=now - timedelta(hours=2))
    step(tech, wo1, to_status="IN_PROGRESS")
    step(tech, wo1, to_status="UNDER_REVIEW", repair_notes="Replaced HPC seal kit; borescope found blade tip erosion within limits.", actual_start=now - timedelta(hours=7),
         actual_end=now - timedelta(hours=3), labor_hours=4.0, maintenance_type="PREDICTIVE")
    step(mgr, wo1, to_status="COMPLETED", review_notes="Verified. Return to service.")
    # 2) Assigned for tomorrow.
    with session_scope() as db:
        wo, _ = service.create(db, mgr(db), WorkOrderCreate(equipment_id=risky[1].equipment_id, alert_id=risky[1].alert_id, title="Inspect bearing temperature trend",
                                                             reason="Rising failure risk", priority="HIGH", due_at=now + timedelta(days=2)), "seed-wo-2")
        wo2 = wo.id
    step(mgr, wo2, to_status="APPROVED")
    tomorrow = (now + timedelta(days=1)).replace(hour=9, minute=0)
    step(mgr, wo2, to_status="ASSIGNED", assignee_id=users["tech.jordan"], scheduled_start=tomorrow, scheduled_end=tomorrow + timedelta(hours=4))
    # 3) Awaiting approval.
    with session_scope() as db:
        service.create(db, mgr(db), WorkOrderCreate(equipment_id=risky[2].equipment_id, title="Replace T50 temperature sensor", reason="Sensor drift noticed during inspection",
                                                    priority="MEDIUM", due_at=now + timedelta(days=5)), "seed-wo-3")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--reset", action="store_true")
    parser.add_argument("--holdback", type=int, default=15)
    args = parser.parse_args()
    if get_settings().environment == "production":
        sys.exit("refusing to seed a production environment")
    password = os.environ.get("SEED_DEMO_PASSWORD", "PredictAI-demo-2026")
    if args.reset:
        truncate()
    with session_scope() as db:
        if db.scalar(select(func.count()).select_from(Organization)):
            sys.exit("database already has data; use --reset to start over")
    ids = seed(password)
    print(f"seeded: {ids['assets']} engines, {ids['logs']} synthetic maintenance logs, {ids['failures']} synthetic failures, {ids['models']} registered models")
    import ingest  # noqa: E402

    rep = ingest.load(args.holdback)
    print(f"telemetry reconciliation: {rep['status']}")
    scored = ingest.predict_latest()
    print("risk levels:", pd.Series([r.get("risk", "skipped") for r in scored]).value_counts().to_dict())
    demo_work_orders(ids)
    print(f"demo users: admin, manager.north, manager.south, tech.jordan, tech.maya, tech.diego, admin.b @{DEMO_DOMAIN}")
