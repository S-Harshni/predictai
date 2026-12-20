"""API integration: permissions, tenant isolation, validation, pagination, conflicts, caching and the main workflows."""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient

from tests.integration.conftest import PASSWORD, equipment
from tests.integration.helpers import API, assigned_order, create_order, slot, technician_id, transition

pytestmark = pytest.mark.integration


def facility_ids(client, headers):
    return {f["name"]: f["id"] for f in client.get(f"{API}/facilities", headers=headers).json()}


def an_engine_type(client, headers):
    return next(t["id"] for t in client.get(f"{API}/equipment-types", headers=headers).json() if "urbofan" in t["name"])


# ---------------------------------------------------------------- health / contract
def test_health_and_openapi(client: TestClient):
    health = client.get(f"{API}/health").json()
    assert health["status"] == "ok", health
    spec = client.get(f"{API}/openapi.json").json()
    assert "/api/v1/work-orders/{wo_id}/transition" in spec["paths"]


def test_unauthenticated_requests_are_rejected(client: TestClient):
    assert client.get(f"{API}/equipment").status_code == 401
    assert client.get(f"{API}/equipment", headers={"Authorization": "Bearer not-a-token"}).status_code == 401


# ---------------------------------------------------------------- role permissions
def test_manager_creates_asset_and_technician_but_not_managers(client: TestClient, auth):
    manager = auth("manager.north")
    fac = facility_ids(client, manager)
    north = fac["North Hangar"]
    tag = f"IT-{uuid.uuid4().hex[:6]}"
    r = client.post(f"{API}/equipment", headers=manager, json={"facility_id": north, "type_id": an_engine_type(client, manager), "asset_tag": tag, "serial_number": tag, "name": "Integration engine"})
    assert r.status_code == 201, r.text

    email = f"tech.{uuid.uuid4().hex[:6]}@predictai.example"
    body = {"email": email, "full_name": "New Technician", "password": "a-long-initial-password", "role": "TECHNICIAN", "facility_ids": [north]}
    assert client.post(f"{API}/admin/users", headers=manager, json=body).status_code == 201
    assert client.post(f"{API}/admin/users", headers=manager, json={**body, "email": "m." + email, "role": "MANAGER"}).status_code == 403

    # The new technician can sign in, sees no assets until assigned work, and cannot manage users.
    login = TestClient(client.app).post(f"{API}/auth/login", json={"email": email, "password": "a-long-initial-password"})
    assert login.status_code == 200
    tech = {"Authorization": f"Bearer {login.json()['access_token']}"}
    assert client.get(f"{API}/equipment", headers=tech).json()["total"] == 0
    assert client.get(f"{API}/admin/users", headers=tech).status_code == 403
    assert client.post(f"{API}/admin/users", headers=tech, json={**body, "email": "x." + email}).status_code == 403


def test_manager_cannot_act_on_another_facility(client: TestClient, auth):
    manager, admin = auth("manager.north"), auth("admin")
    south = facility_ids(client, admin)["South Hangar"]
    r = client.post(f"{API}/equipment", headers=manager, json={"facility_id": south, "type_id": an_engine_type(client, manager), "asset_tag": "IT-SOUTH", "serial_number": "IT-SOUTH", "name": "Not allowed"})
    assert r.status_code in (403, 404)
    south_asset = client.get(f"{API}/equipment", headers=auth("manager.south")).json()["items"][0]
    assert client.get(f"{API}/equipment/{south_asset['id']}", headers=manager).status_code == 404


def test_technician_is_read_only_on_assets_and_cannot_approve(client: TestClient, auth):
    tech, manager = auth("tech.jordan"), auth("manager.north")
    visible = client.get(f"{API}/equipment", headers=tech).json()
    assert 0 < visible["total"] < client.get(f"{API}/equipment", headers=manager).json()["total"]
    eq = visible["items"][0]
    assert client.patch(f"{API}/equipment/{eq['id']}", headers=tech, json={"version": eq["version"], "name": "nope"}).status_code == 403
    order = create_order(client, manager, equipment(client, manager, "EQ-106")["id"])
    code, _ = transition(client, tech, order, "APPROVED")
    assert code in (403, 404)


# ---------------------------------------------------------------- tenant isolation
def test_other_organization_sees_nothing(client: TestClient, auth):
    other = auth("admin.b")
    eq = equipment(client, auth("manager.north"), "EQ-101")
    assert client.get(f"{API}/equipment/{eq['id']}", headers=other).status_code == 404
    assert all(e["asset_tag"] != "EQ-101" for e in client.get(f"{API}/equipment", headers=other, params={"limit": 100}).json()["items"])
    assert client.post(f"{API}/predict/failure", headers=other, json={"equipment_id": eq["id"]}).status_code == 404
    orders = client.get(f"{API}/work-orders", headers=auth("manager.north")).json()["items"]
    assert client.get(f"{API}/work-orders/{orders[0]['id']}", headers=other).status_code == 404


# ---------------------------------------------------------------- validation / pagination
def test_validation_errors_are_422_with_field_details(client: TestClient, auth):
    manager = auth("manager.north")
    r = client.post(f"{API}/equipment", headers=manager, json={"facility_id": str(uuid.uuid4()), "type_id": str(uuid.uuid4()), "asset_tag": "bad tag!", "serial_number": "s", "name": "n"})
    assert r.status_code == 422
    body = r.json()["error"]
    assert body["code"] == "VALIDATION_FAILED" and any("asset_tag" in d["loc"] for d in body["details"])
    assert client.get(f"{API}/equipment", headers=manager, params={"limit": 1000}).status_code == 422
    assert client.post(f"{API}/sensors/ingest", headers=manager, json={"readings": [], "extra": 1}).status_code == 422


def test_pagination_is_bounded_stable_and_complete(client: TestClient, auth):
    manager = auth("manager.north")
    first = client.get(f"{API}/equipment", headers=manager, params={"limit": 5, "offset": 0}).json()
    second = client.get(f"{API}/equipment", headers=manager, params={"limit": 5, "offset": 5}).json()
    again = client.get(f"{API}/equipment", headers=manager, params={"limit": 5, "offset": 0}).json()
    ids1, ids2 = [e["id"] for e in first["items"]], [e["id"] for e in second["items"]]
    assert len(ids1) == 5 and not set(ids1) & set(ids2)
    assert ids1 == [e["id"] for e in again["items"]]
    assert first["total"] == second["total"] >= 10


# ---------------------------------------------------------------- conflicts
def test_duplicate_and_stale_updates_conflict(client: TestClient, auth):
    manager = auth("manager.north")
    eq = equipment(client, manager, "EQ-107")
    north = eq["facility_id"]
    dup = client.post(f"{API}/equipment", headers=manager, json={"facility_id": north, "type_id": an_engine_type(client, manager), "asset_tag": "EQ-107", "serial_number": "other", "name": "Duplicate"})
    assert dup.status_code == 409
    ok = client.patch(f"{API}/equipment/{eq['id']}", headers=manager, json={"version": eq["version"], "name": eq["name"] + " (edited)"})
    assert ok.status_code == 200 and ok.json()["version"] == eq["version"] + 1
    stale = client.patch(f"{API}/equipment/{eq['id']}", headers=manager, json={"version": eq["version"], "name": "Late edit"})
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "STALE_VERSION"


def test_invalid_transition_and_stale_order_conflict(client: TestClient, auth):
    manager = auth("manager.north")
    order = create_order(client, manager, equipment(client, manager, "EQ-106")["id"])
    code, body = transition(client, manager, order, "COMPLETED")
    assert code == 409 and body["error"]["code"] == "INVALID_TRANSITION"
    code, approved = transition(client, manager, order, "APPROVED")
    assert code == 200
    code, body = transition(client, manager, order, "CANCELLED", reason="stale version")  # still the old version
    assert code == 409 and body["error"]["code"] == "STALE_VERSION"
    code, body = transition(client, manager, approved, "CANCELLED")
    assert code == 422  # a reason is required


def test_overlapping_technician_bookings_conflict(client: TestClient, auth):
    manager = auth("manager.north")
    eq = equipment(client, manager, "EQ-111")
    assigned_order(client, manager, eq, "tech.jordan@predictai.example", days_ahead=60, hour=8)  # 08:00-10:00
    other = create_order(client, manager, eq["id"])
    _, other = transition(client, manager, other, "APPROVED")
    tech = technician_id(client, manager, eq["facility_id"], "tech.jordan@predictai.example")
    start, end = slot(60, 9)  # overlaps 09:00-10:00
    code, body = transition(client, manager, other, "ASSIGNED", assignee_id=tech, scheduled_start=start, scheduled_end=end)
    assert code == 409 and body["error"]["code"] == "SCHEDULE_CONFLICT"
    start, end = slot(60, 10)  # back-to-back is fine: ranges are half-open
    code, body = transition(client, manager, other, "ASSIGNED", assignee_id=tech, scheduled_start=start, scheduled_end=end)
    assert code == 200, body


def test_idempotent_work_order_creation(client: TestClient, auth):
    manager = auth("manager.north")
    eq = equipment(client, manager, "EQ-112")
    key = uuid.uuid4().hex
    a = create_order(client, manager, eq["id"], key=key)
    b = create_order(client, manager, eq["id"], key=key)
    assert a["id"] == b["id"]
    r = client.post(f"{API}/work-orders", headers={**manager, "Idempotency-Key": key}, json={"equipment_id": eq["id"], "title": "Different body", "reason": "x x x", "priority": "LOW"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "IDEMPOTENCY_KEY_REUSED"


# ---------------------------------------------------------------- full workflow
def test_work_order_lifecycle_updates_history_parts_audit_and_kpis(client: TestClient, auth):
    manager, tech, admin = auth("manager.north"), auth("tech.maya"), auth("admin")
    eq = equipment(client, manager, "EQ-113")
    before = client.get(f"{API}/analytics/overview", headers=manager).json()
    order = assigned_order(client, manager, eq, "tech.maya@predictai.example", days_ahead=70, hour=12)
    part = client.get(f"{API}/parts", headers=tech, params={"q": "FLT-OIL-12", "facility_id": eq["facility_id"]}).json()["items"][0]
    tx = lambda action, qty: client.post(f"{API}/parts/{part['id']}/transactions", headers=tech, json={"action": action, "quantity": qty, "work_order_id": order["id"], "idempotency_key": uuid.uuid4().hex})  # noqa: E731
    assert tx("RESERVE", 3).status_code == 201

    code, order = transition(client, tech, order, "IN_PROGRESS")
    assert code == 200
    assert tx("CONSUME", 1).status_code == 201
    code, order = transition(client, tech, order, "UNDER_REVIEW", repair_notes="Replaced oil filter", labor_hours=1.5,
                             actual_start="2026-12-01T08:00:00Z", actual_end="2026-12-01T09:30:00Z", maintenance_type="PREVENTIVE")
    assert code == 200, order
    code, order = transition(client, manager, order, "IN_PROGRESS", reason="Torque check missing")
    assert code == 200
    code, order = transition(client, tech, order, "UNDER_REVIEW", repair_notes="Replaced oil filter; torque checked", labor_hours=2,
                             actual_start="2026-12-01T08:00:00Z", actual_end="2026-12-01T10:00:00Z", maintenance_type="PREVENTIVE")
    assert code == 200
    code, order = transition(client, manager, order, "COMPLETED", review_notes="Verified")
    assert code == 200

    detail = client.get(f"{API}/work-orders/{order['id']}", headers=manager).json()
    assert [h["new_status"] for h in detail["history"]][-3:] == ["IN_PROGRESS", "UNDER_REVIEW", "COMPLETED"]
    line = next(p for p in detail["parts"] if p["part_id"] == part["id"])
    assert (line["reserved"], line["consumed"], line["released"]) == (3, 1, 2)  # leftovers released on close

    history = client.get(f"{API}/equipment/{eq['id']}/history", headers=manager).json()
    assert any(m["work_order_id"] == order["id"] for m in history["maintenance"])
    audit = client.get(f"{API}/audit-logs", headers=admin, params={"entity_type": "work_order", "limit": 100}).json()["items"]
    assert any(a["entity_id"] == order["id"] and "COMPLETED" in str(a["metadata"]) for a in audit)
    after = client.get(f"{API}/analytics/overview", headers=manager).json()
    assert after["kpis"]["maintenance_jobs"] == before["kpis"]["maintenance_jobs"] + 1  # cache invalidated by the close


def test_technician_cannot_restock_and_admin_override_requires_reason(client: TestClient, auth):
    manager, tech, admin = auth("manager.north"), auth("tech.jordan"), auth("admin")
    part = client.get(f"{API}/parts", headers=tech, params={"limit": 1}).json()["items"][0]
    assert client.post(f"{API}/parts/{part['id']}/transactions", headers=tech, json={"action": "RESTOCK", "quantity": 1, "idempotency_key": uuid.uuid4().hex}).status_code == 403
    order = assigned_order(client, manager, equipment(client, manager, "EQ-116"), "tech.jordan@predictai.example", days_ahead=80, hour=7)
    code, body = transition(client, admin, order, "IN_PROGRESS")
    assert code == 403 and body["error"]["code"] == "OVERRIDE_REASON_REQUIRED"
    code, body = transition(client, admin, order, "IN_PROGRESS", override_reason="Technician unreachable; supervisor on site")
    assert code == 200, body


# ---------------------------------------------------------------- ingestion and prediction
def test_ingestion_is_idempotent_and_validated(client: TestClient, auth):
    manager = auth("manager.north")
    eq = equipment(client, manager, "EQ-117")
    readings = client.get(f"{API}/equipment/{eq['id']}/sensors", headers=manager, params={"limit": 1}).json()["items"]
    values = readings[0]["values"]
    cycle = eq["latest_cycle"] + 1000  # far ahead so it never collides with the replay data
    reading = {"equipment_id": eq["id"], "source_id": f"it-{uuid.uuid4().hex}", "cycle": cycle, "observed_at": "2026-12-20T10:00:00Z", "sensor_schema": "cmapss_fd001_v1", "values": values}
    first = client.post(f"{API}/sensors/ingest", headers=manager, json={"readings": [reading]})
    assert first.status_code == 201 and first.json()["accepted"] == 1
    again = client.post(f"{API}/sensors/ingest", headers=manager, json={"readings": [reading]})
    assert again.status_code == 200 and again.json()["duplicates"] == 1
    bad = {**reading, "source_id": f"it-{uuid.uuid4().hex}", "cycle": cycle + 1, "values": {"s1": 1.0}}
    rejected = client.post(f"{API}/sensors/ingest", headers=manager, json={"readings": [bad]}).json()
    assert rejected["accepted"] == 0 and rejected["rejected"]


def test_prediction_contract_and_guards(client: TestClient, auth):
    manager = auth("manager.north")
    r = client.post(f"{API}/predict/failure", headers=manager, json={"equipment_id": "EQ-101", "persist": False})
    assert r.status_code == 200, r.text
    p = r.json()
    assert 0 <= p["failure_probability"] <= 1 and p["remaining_useful_life_cycles"] >= 0
    assert p["risk_level"] in ("LOW", "WARNING", "CRITICAL") and p["explanation"]
    assert p["failure_model_version"] and p["rul_model_version"]
    assert client.post(f"{API}/predict/failure", headers=manager, json={"equipment_id": "EQ-101", "prediction_horizon_cycles": 50}).status_code == 422
    short = client.post(f"{API}/predict/failure", headers=manager, json={"equipment_id": "EQ-101", "operating_cycle": 10})
    assert short.status_code == 422 and short.json()["error"]["code"] == "INSUFFICIENT_HISTORY"
    cnc = client.post(f"{API}/predict/failure", headers=manager, json={"equipment_id": "CNC-11"})
    assert cnc.status_code == 422 and cnc.json()["error"]["code"] == "UNSUPPORTED_SCHEMA"
    ai4i = client.post(f"{API}/predict/failure/ai4i", headers=manager, json={"product_type": "L", "air_temperature_k": 302, "process_temperature_k": 311, "rotational_speed_rpm": 1300, "torque_nm": 65, "tool_wear_min": 210})
    assert ai4i.status_code == 200 and 0 <= ai4i.json()["failure_probability"] <= 1


# ---------------------------------------------------------------- caching, reports, rate limits
def test_dashboard_cache_hits_and_is_scoped_per_user(client: TestClient, auth):
    manager, south = auth("manager.north"), auth("manager.south")
    client.get(f"{API}/analytics/overview", headers=manager)
    hit = client.get(f"{API}/analytics/overview", headers=manager)
    assert hit.headers["x-cache"] == "HIT"
    other = client.get(f"{API}/analytics/overview", headers=south)
    assert other.json()["assets"]["total"] != hit.json()["assets"]["total"] or other.headers["x-cache"] == "MISS"


def test_report_is_generated_asynchronously_and_downloadable(client: TestClient, auth, captured_tasks):
    from app.workers import tasks  # noqa: PLC0415

    manager = auth("manager.north")
    r = client.post(f"{API}/reports", headers=manager, json={"report_type": "work_orders", "from": "2026-01-01T00:00:00Z", "to": "2027-12-31T00:00:00Z"})
    assert r.status_code == 202
    report_id = r.json()["id"]
    tasks.dispatch_outbox.run()
    for name, kwargs in captured_tasks:
        if name == "reports.generate":
            tasks.generate_report.run(**kwargs)
    status = client.get(f"{API}/reports/{report_id}", headers=manager).json()
    assert status["status"] == "DONE" and status["row_count"] > 0
    csv = client.get(f"{API}/reports/{report_id}/download", headers=manager)
    assert csv.status_code == 200 and csv.text.splitlines()[0].startswith("number")
    assert client.get(f"{API}/reports/{report_id}", headers=auth("manager.south")).status_code == 404


def test_login_is_rate_limited(client: TestClient, fresh_limits):
    c = TestClient(client.app)
    codes = [c.post(f"{API}/auth/login", json={"email": "nobody@predictai.example", "password": "wrong"}).status_code for _ in range(6)]
    assert codes[:5] == [401] * 5 and codes[5] == 429


# ---------------------------------------------------------------- sessions
def test_refresh_rotation_reuse_detection_and_csrf(client: TestClient, fresh_limits):
    c = TestClient(client.app)
    session = c.post(f"{API}/auth/login", json={"email": "manager.south@predictai.example", "password": PASSWORD}).json()
    old_cookie = c.cookies.get("pa_refresh")
    assert c.post(f"{API}/auth/refresh").status_code == 403  # no CSRF header
    rotated = c.post(f"{API}/auth/refresh", headers={"X-CSRF-Token": session["csrf_token"]})
    assert rotated.status_code == 200 and c.cookies.get("pa_refresh") != old_cookie

    thief = TestClient(client.app)
    thief.cookies.set("pa_refresh", old_cookie, path="/api/v1/auth")
    reused = thief.post(f"{API}/auth/refresh", headers={"X-CSRF-Token": session["csrf_token"]})
    assert reused.status_code == 401 and reused.json()["error"]["code"] == "REFRESH_REUSED"
    # the whole family is revoked, so the legitimate holder must sign in again
    assert c.post(f"{API}/auth/refresh", headers={"X-CSRF-Token": rotated.json()["csrf_token"]}).status_code == 401


def test_logout_revokes_the_refresh_token(client: TestClient, fresh_limits):
    c = TestClient(client.app)
    session = c.post(f"{API}/auth/login", json={"email": "manager.south@predictai.example", "password": PASSWORD}).json()
    assert c.post(f"{API}/auth/logout", headers={"X-CSRF-Token": session["csrf_token"]}).status_code == 204
    assert c.post(f"{API}/auth/refresh", headers={"X-CSRF-Token": session["csrf_token"]}).status_code == 401
