"""Batch-load C-MAPSS FD001 telemetry for demo assets, then reconcile source rows against stored rows.

    python scripts/ingest.py                 # load each mapped engine's history except the last --holdback cycles
    python scripts/ingest.py --holdback 0    # load everything
    python scripts/ingest.py --predict       # also score each asset at its latest stored cycle

Assets are mapped to test engines through equipment.provenance ({"dataset": "C-MAPSS FD001", "file": "test_FD001",
"unit": n}). Each reading's source_id is "fd001-test-u{unit}-c{cycle}", so re-running (or replaying the same cycles
through the API) never duplicates rows. The held-back cycles are streamed later by scripts/replay.py.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from sqlalchemy import func, select  # noqa: E402
from sqlalchemy.dialects.postgresql import insert  # noqa: E402

from app import models  # noqa: E402,F401
from app.assets.models import Equipment, SensorReading  # noqa: E402
from app.database import session_scope  # noqa: E402
from app.predictions.features import CMAPSS_FIELDS, CMAPSS_SCHEMA  # noqa: E402

TEST_CSV = ROOT / "data" / "processed" / "cmapss_fd001_test.csv"
BATCH = 1000


def source_id(unit: int, cycle: int) -> str:
    return f"fd001-test-u{unit}-c{cycle}"


def mapped_assets() -> list[tuple[str, str, int]]:
    with session_scope() as db:
        rows = db.execute(select(Equipment.id, Equipment.asset_tag, Equipment.provenance).where(Equipment.provenance["file"].astext == "test_FD001")).all()
        return [(str(r.id), r.asset_tag, int(r.provenance["unit"])) for r in rows]


def load(holdback: int, now: datetime | None = None) -> dict[str, object]:
    now = now or datetime.now(UTC)
    test = pd.read_csv(TEST_CSV)
    assets = mapped_assets()
    expected: dict[str, int] = {}
    for equipment_id, tag, unit in assets:
        traj = test[test["unit_id"] == unit].sort_values("cycle")
        keep = traj.iloc[: max(len(traj) - holdback, 0)]
        last = int(keep["cycle"].max()) if len(keep) else 0
        expected[tag] = len(keep)
        rows = [
            {
                "equipment_id": equipment_id,
                "source_id": source_id(unit, int(r.cycle)),
                "cycle": int(r.cycle),
                # one cycle = one operating hour (documented simulation assumption); the newest loaded cycle is "now"
                "observed_at": now - timedelta(hours=last - int(r.cycle)),
                "sensor_schema": CMAPSS_SCHEMA,
                "sensor_values": {f: float(getattr(r, f)) for f in CMAPSS_FIELDS},
            }
            for r in keep.itertuples(index=False)
        ]
        with session_scope() as db:
            for i in range(0, len(rows), BATCH):
                db.execute(insert(SensorReading).values(rows[i : i + BATCH]).on_conflict_do_nothing())
    # Reconciliation: every expected source row must be stored exactly once (later replayed cycles may add more).
    report = {"generated_at": now.isoformat(), "holdback_cycles": holdback, "assets": []}
    ok = True
    with session_scope() as db:
        for equipment_id, tag, unit in assets:
            stored = db.scalar(select(func.count()).select_from(SensorReading).where(SensorReading.equipment_id == equipment_id, SensorReading.source_id.like(f"fd001-test-u{unit}-c%"))) or 0
            dupes = db.scalar(
                select(func.count()).select_from(
                    select(SensorReading.cycle).where(SensorReading.equipment_id == equipment_id).group_by(SensorReading.cycle).having(func.count() > 1).subquery()
                )
            ) or 0
            status = "ok" if stored >= expected[tag] and dupes == 0 else "mismatch"
            ok &= status == "ok"
            report["assets"].append({"asset_tag": tag, "unit": unit, "expected_at_least": expected[tag], "stored": stored, "duplicate_cycles": dupes, "status": status})
    report["status"] = "ok" if ok else "mismatch"
    out = ROOT / "reports" / "ingest_reconciliation.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2))
    return report


def predict_latest() -> list[dict[str, object]]:
    from app.core.errors import AppError  # noqa: PLC0415
    from app.notifications import service as alerts  # noqa: PLC0415
    from app.predictions import inference  # noqa: PLC0415

    results = []
    for equipment_id, tag, _ in mapped_assets():
        with session_scope() as db:
            eq = db.get(Equipment, equipment_id)
            cycle = db.scalar(select(func.max(SensorReading.cycle)).where(SensorReading.equipment_id == eq.id))
            try:
                r = inference.predict_equipment(db, eq, cycle)
            except AppError as exc:
                results.append({"asset_tag": tag, "skipped": exc.code})
                continue
            pred, _ = inference.persist(db, r)
            alerts.raise_alert(db, pred, r.recommended_action)
            results.append({"asset_tag": tag, "cycle": cycle, "risk": r.risk_level, "p": r.failure_probability, "rul": r.remaining_useful_life_cycles})
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--holdback", type=int, default=15, help="cycles per engine left for scripts/replay.py")
    parser.add_argument("--predict", action="store_true", help="score each asset at its latest stored cycle")
    args = parser.parse_args()
    rep = load(args.holdback)
    print(f"reconciliation: {rep['status']} ({len(rep['assets'])} assets) -> reports/ingest_reconciliation.json")
    if args.predict:
        for row in predict_latest():
            print(row)
    sys.exit(0 if rep["status"] == "ok" else 1)
