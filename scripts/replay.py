"""Simulated live telemetry: stream the held-back C-MAPSS FD001 test cycles through the real API.

    python scripts/replay.py --email manager.north@predictai.example --password '<demo password>' --interval 2

Every tick sends the next stored-plus-one cycle of each asset to POST /api/v1/sensors/ingest. The API stores
the reading idempotently and enqueues inference; the worker scores it, raises or escalates alerts and pushes
WebSocket events to the dashboard. The source is a public simulated benchmark replayed in (accelerated) time.
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
TEST_CSV = ROOT / "data" / "processed" / "cmapss_fd001_test.csv"
FIELDS = ["setting1", "setting2", "setting3", *[f"s{i}" for i in range(1, 22)]]


def login(client: httpx.Client, email: str, password: str) -> str:
    r = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    r.raise_for_status()
    return r.json()["access_token"]


def assets(client: httpx.Client) -> list[dict]:
    out, offset = [], 0
    while True:
        page = client.get("/api/v1/equipment", params={"limit": 100, "offset": offset}).json()
        out += [a for a in page["items"] if a["provenance"].get("file") == "test_FD001"]
        offset += 100
        if offset >= page["total"]:
            return out


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--api", default="http://localhost:8000")
    p.add_argument("--email", required=True)
    p.add_argument("--password", required=True)
    p.add_argument("--interval", type=float, default=2.0, help="seconds between ticks")
    p.add_argument("--ticks", type=int, default=0, help="stop after N ticks (0 = until data runs out)")
    args = p.parse_args()

    test = pd.read_csv(TEST_CSV)
    with httpx.Client(base_url=args.api, timeout=15) as client:
        client.headers["Authorization"] = f"Bearer {login(client, args.email, args.password)}"
        tracked = assets(client)
        if not tracked:
            print("no C-MAPSS assets visible to this user")
            return 1
        tick = 0
        while True:
            readings = []
            for a in tracked:
                unit, nxt = int(a["provenance"]["unit"]), (a.get("latest_cycle") or 0) + 1
                row = test[(test["unit_id"] == unit) & (test["cycle"] == nxt)]
                if row.empty:
                    continue
                r = row.iloc[0]
                readings.append({
                    "equipment_id": a["id"], "source_id": f"fd001-test-u{unit}-c{nxt}", "cycle": nxt,
                    "observed_at": datetime.now(UTC).isoformat(), "sensor_schema": "cmapss_fd001_v1",
                    "values": {f: float(r[f]) for f in FIELDS},
                })
                a["latest_cycle"] = nxt
            if not readings:
                print("all held-back cycles replayed")
                return 0
            resp = client.post("/api/v1/sensors/ingest", json={"readings": readings})
            if resp.status_code == 401:
                client.headers["Authorization"] = f"Bearer {login(client, args.email, args.password)}"
                continue
            resp.raise_for_status()
            body = resp.json()
            tick += 1
            print(f"tick {tick}: accepted={body['accepted']} duplicates={body['duplicates']} rejected={len(body['rejected'])} predictions_queued={body['predictions_queued']}")
            if args.ticks and tick >= args.ticks:
                return 0
            time.sleep(args.interval)


if __name__ == "__main__":
    sys.exit(main())
