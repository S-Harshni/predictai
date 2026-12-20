"""Integration fixtures: migrate the dedicated test database down and up (migration smoke test), seed the demo
data through the real scripts, and expose an API client plus per-user auth headers."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.conftest import TEST_DATABASE_URL

PASSWORD = os.environ.get("SEED_DEMO_PASSWORD", "PredictAI-demo-2026")
API = "/api/v1"

if not TEST_DATABASE_URL:
    pytest.skip("TEST_DATABASE_URL is not set", allow_module_level=True)


def flush_redis() -> None:
    """Empty the test cache/rate-limit DB and the test broker DB (both separate from development)."""
    import redis  # noqa: PLC0415

    from app.config import get_settings  # noqa: PLC0415
    from app.core.redis import get_redis  # noqa: PLC0415

    get_redis().flushdb()
    redis.Redis.from_url(get_settings().celery_broker_url).flushdb()


@pytest.fixture(scope="session")
def database() -> Iterator[None]:
    from alembic import command  # noqa: PLC0415
    from alembic.config import Config  # noqa: PLC0415

    import ingest  # noqa: PLC0415
    import seed  # noqa: PLC0415

    cfg = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "base")  # every migration must also reverse cleanly
    command.upgrade(cfg, "head")
    flush_redis()
    ids = seed.seed(PASSWORD)
    ingest.load(15)
    ingest.predict_latest()
    seed.demo_work_orders(ids)
    yield


@pytest.fixture(scope="session")
def client(database: None) -> Iterator[TestClient]:
    from app.main import create_app  # noqa: PLC0415

    with TestClient(create_app()) as c:
        yield c


@pytest.fixture(scope="session")
def tokens() -> dict[str, str]:
    return {}


@pytest.fixture
def auth(client: TestClient, tokens: dict[str, str]):
    """auth("manager.north") -> headers. One login per user per run keeps the login rate limit out of the way."""

    def _headers(user: str) -> dict[str, str]:
        if user not in tokens:
            r = TestClient(client.app).post(f"{API}/auth/login", json={"email": f"{user}@predictai.example", "password": PASSWORD})
            assert r.status_code == 200, r.text
            tokens[user] = r.json()["access_token"]
        return {"Authorization": f"Bearer {tokens[user]}"}

    return _headers


@pytest.fixture
def fresh_limits() -> Iterator[None]:
    from app.core.redis import get_redis  # noqa: PLC0415

    r = get_redis()
    for key in r.scan_iter("rl:*"):
        r.delete(key)
    yield
    for key in r.scan_iter("rl:*"):
        r.delete(key)


@pytest.fixture
def captured_tasks(monkeypatch):
    """Record what the outbox dispatcher would send to the broker instead of sending it."""
    from app.workers.celery_app import celery  # noqa: PLC0415

    sent: list[tuple[str, dict]] = []

    def fake_send(name, kwargs=None, **_):
        sent.append((name, kwargs or {}))
        return type("Result", (), {"id": "captured"})()

    monkeypatch.setattr(celery, "send_task", fake_send)
    return sent


def equipment(client: TestClient, headers: dict[str, str], q: str) -> dict:
    items = client.get(f"{API}/equipment", headers=headers, params={"q": q, "limit": 5}).json()["items"]
    match = [e for e in items if e["asset_tag"] == q]
    assert match, f"{q} not visible"
    return match[0]
