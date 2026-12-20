"""Worker integration: repeated events, retries after transient failures, failed-job recovery, alert deduplication
and outbox recovery. Tasks run in-process against the test database; the broker is replaced by a recorder."""

from __future__ import annotations

import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError

from app.database import session_scope
from app.notifications.models import Alert, FailedJob, OutboxEvent
from app.predictions.models import FailurePrediction
from app.workers import tasks
from machine_learning.paths import PROCESSED_DIR
from tests.integration.conftest import equipment
from tests.integration.helpers import API

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not (PROCESSED_DIR / "cmapss_fd001_test.csv").exists(), reason="processed data not built"),
]

TRANSIENT = OperationalError("SELECT 1", {}, Exception("server closed the connection unexpectedly"))


def ingest_next_cycle(client: TestClient, headers: dict, asset_tag: str) -> tuple[dict, int]:
    """Post the next held-back C-MAPSS cycle for an asset, exactly as scripts/replay.py does."""
    eq = equipment(client, headers, asset_tag)
    test = pd.read_csv(PROCESSED_DIR / "cmapss_fd001_test.csv")
    unit, cycle = eq["provenance"]["unit"], eq["latest_cycle"] + 1
    row = test[(test.unit_id == unit) & (test.cycle == cycle)].iloc[0]
    values = {c: float(row[c]) for c in test.columns if c not in ("unit_id", "cycle")}
    body = {"readings": [{"equipment_id": eq["id"], "source_id": f"fd001-test-u{unit}-c{cycle}", "cycle": cycle, "observed_at": "2026-12-20T12:00:00Z", "sensor_schema": "cmapss_fd001_v1", "values": values}]}
    r = client.post(f"{API}/sensors/ingest", headers=headers, json=body)
    assert r.status_code == 201, r.text
    return eq, cycle


def dispatched_prediction(captured: list, equipment_id: str, cycle: int) -> dict:
    tasks.dispatch_outbox.run()
    return next(kw for name, kw in captured if name == "predictions.run" and kw["equipment_id"] == equipment_id and kw["cycle"] == cycle)


def prediction_count(equipment_id: str, cycle: int) -> int:
    with session_scope() as db:
        return db.scalar(select(func.count()).select_from(FailurePrediction).where(FailurePrediction.equipment_id == equipment_id, FailurePrediction.cycle == cycle))


def test_repeated_event_creates_one_prediction(client, auth, captured_tasks):
    eq, cycle = ingest_next_cycle(client, auth("manager.north"), "EQ-102")
    kwargs = dispatched_prediction(captured_tasks, eq["id"], cycle)
    first = tasks.run_prediction.run(**kwargs)
    second = tasks.run_prediction.run(**kwargs)  # at-least-once delivery: the same message again
    assert first["created"] is True and second["created"] is False
    assert prediction_count(eq["id"], cycle) == 1


def test_alert_is_deduplicated_and_escalated(client, auth, captured_tasks):
    manager = auth("manager.north")
    for _ in range(2):
        eq, cycle = ingest_next_cycle(client, manager, "EQ-103")
        tasks.run_prediction.run(**dispatched_prediction(captured_tasks, eq["id"], cycle))
    with session_scope() as db:
        active = db.scalars(select(Alert).where(Alert.equipment_id == eq["id"], Alert.status.in_(("OPEN", "ACKNOWLEDGED")))).all()
    assert len(active) == 1
    assert active[0].occurrences >= 2  # repeated high risk updates the one alert instead of creating new ones


def test_transient_failure_is_retried(client, auth, captured_tasks, monkeypatch):
    eq, cycle = ingest_next_cycle(client, auth("manager.north"), "EQ-106")
    kwargs = dispatched_prediction(captured_tasks, eq["id"], cycle)
    real = tasks.inference.predict_equipment
    calls = {"n": 0}

    def flaky(*args, **kw):
        calls["n"] += 1
        if calls["n"] == 1:
            raise TRANSIENT
        return real(*args, **kw)

    monkeypatch.setattr(tasks.inference, "predict_equipment", flaky)
    tasks.run_prediction.apply(kwargs=kwargs)  # eager: the retry runs immediately
    assert calls["n"] == 2
    assert prediction_count(eq["id"], cycle) == 1


def test_exhausted_retries_land_in_failed_jobs_and_can_be_replayed(client, auth, captured_tasks, monkeypatch):
    eq, cycle = ingest_next_cycle(client, auth("manager.north"), "EQ-107")
    kwargs = dispatched_prediction(captured_tasks, eq["id"], cycle)

    real = tasks.inference.predict_equipment

    def down(*_, **__):
        raise TRANSIENT

    monkeypatch.setattr(tasks.inference, "predict_equipment", down)
    tasks.run_prediction.apply(kwargs=kwargs)
    with session_scope() as db:
        job = db.scalars(select(FailedJob).where(FailedJob.task_name == "predictions.run").order_by(FailedJob.created_at.desc())).first()
        assert job is not None and job.payload == {"equipment_id": eq["id"], "cycle": cycle}
        assert job.attempts == tasks.run_prediction.max_retries + 1
        job_id = str(job.id)
    assert prediction_count(eq["id"], cycle) == 0

    monkeypatch.setattr(tasks.inference, "predict_equipment", real)  # the database is back
    captured_tasks.clear()
    admin = auth("admin")
    assert client.post(f"{API}/admin/jobs/failed/{job_id}/replay", headers=admin).status_code == 202
    assert client.post(f"{API}/admin/jobs/failed/{job_id}/replay", headers=admin).status_code == 409  # only once
    name, replayed = captured_tasks[-1]
    assert name == "predictions.run"
    tasks.run_prediction.run(**replayed)
    assert prediction_count(eq["id"], cycle) == 1


def test_outbox_survives_a_broker_outage(client, auth, monkeypatch):
    from app.workers.celery_app import celery  # noqa: PLC0415

    eq, cycle = ingest_next_cycle(client, auth("manager.north"), "EQ-108")
    key = f"predict:{eq['id']}:{cycle}"

    def broker_down(*_, **__):
        raise ConnectionError("broker unavailable")

    monkeypatch.setattr(celery, "send_task", broker_down)
    tasks.dispatch_outbox.run()
    with session_scope() as db:
        row = db.scalar(select(OutboxEvent).where(OutboxEvent.dedup_key == key))
        assert row is not None and row.published_at is None and row.attempts >= 1 and "broker" in row.last_error

    sent: list = []
    monkeypatch.setattr(celery, "send_task", lambda name, kwargs=None, **_: sent.append((name, kwargs)) or type("R", (), {"id": "x"})())
    tasks.dispatch_outbox.run()
    with session_scope() as db:
        assert db.scalar(select(OutboxEvent.published_at).where(OutboxEvent.dedup_key == key)) is not None
    assert ("predictions.run", {"equipment_id": eq["id"], "cycle": cycle}) in sent
