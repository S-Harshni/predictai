"""Load test: API reads (dashboard, asset list, alerts, work orders, telemetry) and sensor ingestion.

    locust -f backend/tests/load/locustfile.py --host http://localhost:8001

One login per test run (the token is shared by all simulated users) so the login rate limit is not what gets measured.
Credentials: LOAD_EMAIL / LOAD_PASSWORD (default: the seeded north manager).
"""

from __future__ import annotations

import os
import random
import uuid

import requests
from locust import HttpUser, between, events, task

API = "/api/v1"
STATE: dict[str, object] = {}


@events.test_start.add_listener
def _login(environment, **_):
    host = environment.host.rstrip("/")
    email = os.environ.get("LOAD_EMAIL", "manager.north@predictai.example")
    password = os.environ.get("LOAD_PASSWORD", os.environ.get("SEED_DEMO_PASSWORD", "PredictAI-demo-2026"))
    r = requests.post(f"{host}{API}/auth/login", json={"email": email, "password": password}, timeout=10)
    r.raise_for_status()
    headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assets = requests.get(f"{host}{API}/equipment", headers=headers, params={"q": "EQ-", "limit": 100}, timeout=10).json()["items"]
    engines = [a for a in assets if a["sensor_schema"] == "cmapss_fd001_v1"]
    sample = requests.get(f"{host}{API}/equipment/{engines[0]['id']}/sensors", headers=headers, params={"limit": 1}, timeout=10).json()["items"][0]
    STATE.update(headers=headers, engines=engines, values=sample["values"])


class ApiReader(HttpUser):
    """A dashboard user: mostly reads, with the overview polled the way the UI does."""

    weight = 4
    wait_time = between(0.2, 1.0)

    @task(4)
    def overview(self):
        self.client.get(f"{API}/analytics/overview", headers=STATE["headers"], name="GET /analytics/overview")

    @task(2)
    def downtime(self):
        self.client.get(f"{API}/analytics/downtime", headers=STATE["headers"], params={"bucket": "week"}, name="GET /analytics/downtime")

    @task(3)
    def equipment(self):
        self.client.get(f"{API}/equipment", headers=STATE["headers"], params={"limit": 25}, name="GET /equipment")

    @task(2)
    def alerts(self):
        self.client.get(f"{API}/alerts", headers=STATE["headers"], name="GET /alerts")

    @task(2)
    def work_orders(self):
        self.client.get(f"{API}/work-orders", headers=STATE["headers"], name="GET /work-orders")

    @task(2)
    def telemetry(self):
        eq = random.choice(STATE["engines"])
        self.client.get(f"{API}/equipment/{eq['id']}/sensors", headers=STATE["headers"], params={"limit": 200}, name="GET /equipment/{id}/sensors")


class Ingestor(HttpUser):
    """A gateway posting small batches of readings with unique source ids (synthetic load, high cycle numbers)."""

    weight = 1
    wait_time = between(0.5, 1.5)

    @task
    def ingest(self):
        readings = []
        for _ in range(5):
            eq = random.choice(STATE["engines"])
            readings.append({
                "equipment_id": eq["id"], "source_id": f"load-{uuid.uuid4().hex}", "cycle": random.randint(100_000, 999_999),
                "observed_at": "2026-12-20T00:00:00Z", "sensor_schema": "cmapss_fd001_v1", "values": STATE["values"],
            })
        self.client.post(f"{API}/sensors/ingest", headers=STATE["headers"], json={"readings": readings}, name="POST /sensors/ingest")
