from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

API = "/api/v1"


def iso(d: datetime) -> str:
    return d.astimezone(UTC).isoformat()


def create_order(client: TestClient, headers: dict, equipment_id: str, title: str = "Integration test order", key: str | None = None) -> dict:
    r = client.post(f"{API}/work-orders", headers={**headers, "Idempotency-Key": key or uuid.uuid4().hex},
                    json={"equipment_id": equipment_id, "title": title, "reason": "Integration test", "priority": "MEDIUM"})
    assert r.status_code in (200, 201), r.text
    return r.json()


def transition(client: TestClient, headers: dict, order: dict, to: str, **fields) -> tuple[int, dict]:
    r = client.post(f"{API}/work-orders/{order['id']}/transition", headers=headers, json={"to_status": to, "version": order["version"], **fields})
    return r.status_code, r.json()


def technician_id(client: TestClient, headers: dict, facility_id: str, email: str) -> str:
    techs = client.get(f"{API}/technicians", headers=headers, params={"facility_id": facility_id}).json()
    return next(t["id"] for t in techs if t["email"] == email)


def slot(days_ahead: int, hour: int, hours: float = 2) -> tuple[str, str]:
    start = (datetime.now(UTC) + timedelta(days=days_ahead)).replace(hour=hour, minute=0, second=0, microsecond=0)
    return iso(start), iso(start + timedelta(hours=hours))


def assigned_order(client: TestClient, manager: dict, equipment: dict, tech_email: str, days_ahead: int, hour: int) -> dict:
    order = create_order(client, manager, equipment["id"])
    code, order = transition(client, manager, order, "APPROVED")
    assert code == 200, order
    start, end = slot(days_ahead, hour)
    code, order = transition(client, manager, order, "ASSIGNED", assignee_id=technician_id(client, manager, equipment["facility_id"], tech_email),
                             scheduled_start=start, scheduled_end=end)
    assert code == 200, order
    return order
