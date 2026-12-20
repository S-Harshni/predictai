"""Database integration: migrations, foreign keys, the unique ingestion key and transactional parts reservation."""

from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.database import session_scope
from app.work_orders.models import SparePart
from tests.integration.conftest import equipment
from tests.integration.helpers import API, assigned_order

pytestmark = pytest.mark.integration


def test_migrations_reach_head_after_a_down_up_cycle(database):
    head = ScriptDirectory.from_config(Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))).get_current_head()
    with session_scope() as db:
        assert db.scalar(text("SELECT version_num FROM alembic_version")) == head
        constraints = set(db.scalars(text("SELECT conname FROM pg_constraint")))
    assert "ex_schedule_technician_overlap" in constraints
    assert any(c.startswith("uq_sensor_readings") and "source_id" in c for c in constraints), sorted(constraints)


def test_foreign_keys_reject_orphans(database):
    with pytest.raises(IntegrityError), session_scope() as db:
        db.execute(
            text("INSERT INTO sensor_readings (equipment_id, source_id, cycle, observed_at, sensor_schema, sensor_values) "
                 "VALUES (:e, 'orphan', 1, now(), 'cmapss_fd001_v1', '{}')"),
            {"e": uuid.uuid4()},
        )


def test_unique_ingestion_key_is_enforced_by_the_database(database):
    with session_scope() as db:
        row = db.execute(text("SELECT equipment_id, source_id, cycle FROM sensor_readings LIMIT 1")).one()
    with pytest.raises(IntegrityError), session_scope() as db:
        db.execute(
            text("INSERT INTO sensor_readings (equipment_id, source_id, cycle, observed_at, sensor_schema, sensor_values) "
                 "VALUES (:e, :s, :c, now(), 'cmapss_fd001_v1', '{}')"),
            {"e": row.equipment_id, "s": row.source_id, "c": 999_999},
        )


def test_stock_constraints_hold_in_the_database(database):
    with pytest.raises(IntegrityError), session_scope() as db:
        part = db.scalars(select(SparePart).limit(1)).one()
        part.quantity_reserved = part.quantity_on_hand + 1


def test_concurrent_reservations_never_oversell(client: TestClient, auth):
    manager, tech = auth("manager.north"), auth("tech.maya")
    eq = equipment(client, manager, "EQ-108")
    order = assigned_order(client, manager, eq, "tech.maya@predictai.example", days_ahead=40, hour=6)
    part = client.get(f"{API}/parts", headers=manager, params={"q": "SEAL-KIT-A", "facility_id": eq["facility_id"]}).json()["items"][0]
    available = part["quantity_available"]
    assert available >= 2

    def reserve(i: int) -> int:
        body = {"action": "RESERVE", "quantity": available, "work_order_id": order["id"], "idempotency_key": f"race-{uuid.uuid4().hex}"}
        return TestClient(client.app).post(f"{API}/parts/{part['id']}/transactions", headers=tech, json=body).status_code

    with ThreadPoolExecutor(max_workers=6) as pool:
        codes = list(pool.map(reserve, range(6)))
    assert codes.count(201) == 1, codes
    assert set(codes) - {201} == {409}, codes
    after = client.get(f"{API}/parts", headers=manager, params={"q": "SEAL-KIT-A", "facility_id": eq["facility_id"]}).json()["items"][0]
    assert after["quantity_available"] == 0 and after["quantity_reserved"] <= after["quantity_on_hand"]
    # release so later tests start from a clean stock position
    body = {"action": "RELEASE", "quantity": available, "work_order_id": order["id"], "idempotency_key": f"rel-{datetime.now(UTC).timestamp()}"}
    assert client.post(f"{API}/parts/{part['id']}/transactions", headers=manager, json=body).status_code == 201
