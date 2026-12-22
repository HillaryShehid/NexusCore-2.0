"""Tests for the read-only backend version facts route."""

from __future__ import annotations

import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.version import BUILD_ENV_KEYS, running_build_id
from app.main import app

BACKEND_ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.anyio
async def test_version_route_reports_honest_facts_without_secrets(monkeypatch) -> None:
    for key in BUILD_ENV_KEYS:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("RAILWAY_GIT_COMMIT_SHA", "a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6e7f8a9b0")

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        response = await client.get("/api/version")

    assert response.status_code == 200
    assert response.headers.get("cache-control") == "no-store"
    body = response.json()
    assert body["app_version"] == "0.1.0"
    assert body["build"] == "a1b2c3d4e5f6"
    assert body["route_count"] == len(app.openapi().get("paths", {}))
    assert body["route_count"] >= 179
    datetime.fromisoformat(body["started_at"])
    assert app.state.secret_key not in response.text


def test_build_id_is_none_when_no_host_variable_and_short_when_present() -> None:
    assert running_build_id({}) is None
    assert running_build_id({"BUILD_ID": "  short-build  "}) == "short-build"
    assert running_build_id({"RENDER_GIT_COMMIT": "1234567890abcdef"}) == "1234567890ab"


def test_static_route_count_matches_the_fastapi_app() -> None:
    script = BACKEND_ROOT / "scripts" / "api_route_count.py"
    result = subprocess.run(
        [sys.executable, str(script)],
        cwd=BACKEND_ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    assert int(result.stdout.strip()) == len(app.openapi().get("paths", {}))
