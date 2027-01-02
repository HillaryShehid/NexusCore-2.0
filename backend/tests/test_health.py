import threading
import time

import pytest
from httpx import ASGITransport, AsyncClient

from app import db
from app.api import health
from app.core.config import settings
from app.main import app


@pytest.mark.anyio
async def test_health_endpoint_returns_ok(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(settings, "database_path", str(tmp_path / "health.db"))

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        response = await client.get("/api/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "database": {"backend": "local", "connected": True},
        "accounts": 0,
    }
    assert app.state.secret_key not in response.text


@pytest.mark.anyio
async def test_health_answers_degraded_when_database_is_slow(
    monkeypatch,
) -> None:
    release = threading.Event()

    def slow_snapshot(path):
        release.wait(3.0)
        return (
            db.DatabaseStatus(backend="turso", connected=True),
            1,
        )

    monkeypatch.setattr(db, "database_health_snapshot", slow_snapshot)
    monkeypatch.setattr(health, "HEALTH_DB_TIMEOUT_SECONDS", 0.05)
    started = time.monotonic()
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            response = await client.get("/api/health")
    finally:
        release.set()
    elapsed = time.monotonic() - started

    assert elapsed < 1.5
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "degraded"
    assert body["database"]["connected"] is False
    assert "timed out" in body["database"]["detail"]
