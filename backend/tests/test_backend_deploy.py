"""Owner-only backend redeploy hook storage, protection and failure handling."""

from __future__ import annotations

from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.auth import get_user_store
from app.core.config import settings
from app.db import connect
from app.main import create_app
from app.services import backend_deploy_store as deploy_store
from app.services.auth_store import UserStore

HOOK = "https://railway.com/project/demo/service/backend?token=hook-secret-value-9876"
HOOK_SECRET = "hook-secret-value"
HOOK_TAIL = "9876"


def build_hosted(tmp_path: Path):
    app = create_app([], auth_required=True)
    app.state.setup_token = ""
    app.state.keys_dir = str(tmp_path / "keys")
    database = tmp_path / "backend-deploy.db"
    app.state.database_path = str(database)
    app.dependency_overrides[get_user_store] = lambda: UserStore(database)
    return app, database


def client_for(app) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def signup(client: AsyncClient, email: str) -> dict:
    response = await client.post(
        "/api/auth/signup",
        json={"email": email, "password": "a-good-password"},
    )
    assert response.status_code == 201, response.text
    return response.json()


async def signin(client: AsyncClient, email: str) -> dict:
    response = await client.post(
        "/api/auth/signin",
        json={"email": email, "password": "a-good-password"},
    )
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture(autouse=True)
def _isolated_pools(tmp_path, monkeypatch):
    from app.services import nexus_router

    monkeypatch.setattr(settings, "keys_path", str(tmp_path / "legacy-keys.json"))
    nexus_router._user_pools.clear()
    yield
    nexus_router._user_pools.clear()


@pytest.mark.anyio
async def test_saving_a_hook_never_returns_the_secret(tmp_path, caplog) -> None:
    app, database = build_hosted(tmp_path)

    async with client_for(app) as owner:
        first = await signup(owner, "owner@example.com")
        assert first["user"]["is_admin"] is True

        saved = await owner.put(
            "/api/admin/backend-deploy/hook", json={"hook_url": HOOK}
        )
        state = await owner.get("/api/admin/backend-deploy")

        invalid = await owner.put(
            "/api/admin/backend-deploy/hook",
            json={"hook_url": "http://example.com/not-https-SECRET-9876"},
        )

    assert saved.status_code == 200, saved.text
    assert saved.headers["cache-control"] == "no-store"
    for response in (saved, state):
        assert HOOK not in response.text
        assert HOOK_SECRET not in response.text
        assert response.json()["saved"] is True
        assert response.json()["hint"].endswith(HOOK_TAIL)
        assert len(response.json()["hint"]) == 5
    assert state.status_code == 200
    assert state.headers["cache-control"] == "no-store"
    assert HOOK not in caplog.text

    with closing(connect(database)) as connection:
        row = connection.execute(
            "SELECT value FROM app_settings WHERE name = ?",
            (deploy_store.HOOK_SETTING_NAME,),
        ).fetchone()
    assert row is not None
    assert HOOK not in str(row["value"])
    assert HOOK_SECRET not in str(row["value"])

    assert invalid.status_code == 400
    assert "https://" in invalid.json()["detail"]
    assert "SECRET-9876" not in invalid.text


@pytest.mark.anyio
async def test_non_owner_is_refused_on_hook_and_trigger_routes(tmp_path) -> None:
    app, _database = build_hosted(tmp_path)

    async with client_for(app) as owner:
        await signup(owner, "owner@example.com")
        await owner.put("/api/admin/backend-deploy/hook", json={"hook_url": HOOK})

    async with client_for(app) as other:
        await signup(other, "jane@example.com")
        put = await other.put(
            "/api/admin/backend-deploy/hook", json={"hook_url": HOOK}
        )
        clear = await other.delete("/api/admin/backend-deploy/hook")
        trigger = await other.post("/api/admin/backend-deploy/trigger")
        state = await other.get("/api/admin/backend-deploy")

    async with client_for(app) as anonymous:
        anon_save = await anonymous.put(
            "/api/admin/backend-deploy/hook", json={"hook_url": HOOK}
        )
        anon_trigger = await anonymous.post("/api/admin/backend-deploy/trigger")

    for response in (put, clear, trigger, state, anon_save, anon_trigger):
        assert response.status_code == 403, response.text
        assert "Only the owner" in response.json()["detail"]
        assert HOOK not in response.text


@pytest.mark.anyio
async def test_second_trigger_inside_two_minutes_is_refused(tmp_path, monkeypatch) -> None:
    app, _database = build_hosted(tmp_path)
    calls: list[tuple[str, float]] = []

    def fake_hook(url: str, timeout: float = 0) -> None:
        calls.append((url, timeout))
        return None

    monkeypatch.setattr(deploy_store, "_post_deploy_hook", fake_hook)

    async with client_for(app) as owner:
        await signup(owner, "owner@example.com")
        saved = await owner.put(
            "/api/admin/backend-deploy/hook", json={"hook_url": HOOK}
        )
        assert saved.status_code == 200
        first = await owner.post("/api/admin/backend-deploy/trigger")
        second = await owner.post("/api/admin/backend-deploy/trigger")

    assert first.status_code == 200, first.text
    assert first.json() == {
        "ok": True,
        "message": "Asked the backend to redeploy. Give it a few minutes, then Check again.",
    }
    assert HOOK not in first.text
    assert len(calls) == 1
    assert calls[0][1] == deploy_store.HOOK_TIMEOUT_SECONDS
    assert deploy_store.HOOK_TIMEOUT_SECONDS <= 10

    assert second.status_code == 429
    assert "less than 2 minutes ago" in second.json()["detail"]
    assert second.headers.get("retry-after")
    assert HOOK not in second.text
    assert len(calls) == 1


@pytest.mark.anyio
async def test_failed_hook_call_returns_a_plain_reason_and_does_not_crash(
    tmp_path, monkeypatch
) -> None:
    app, _database = build_hosted(tmp_path)

    def failing_hook(url: str, timeout: float = 0) -> None:
        raise deploy_store.DeployHookError(
            "The deploy hook did not answer in time. Try again in a moment."
        )

    monkeypatch.setattr(deploy_store, "_post_deploy_hook", failing_hook)

    async with client_for(app) as owner:
        await signup(owner, "owner@example.com")
        await owner.put("/api/admin/backend-deploy/hook", json={"hook_url": HOOK})
        failed = await owner.post("/api/admin/backend-deploy/trigger")

    assert failed.status_code == 200, failed.text
    assert failed.json() == {
        "ok": False,
        "message": "The deploy hook did not answer in time. Try again in a moment.",
    }
    assert HOOK not in failed.text


def test_unexpected_hook_exception_does_not_leak_the_url(tmp_path, monkeypatch) -> None:
    app, database = build_hosted(tmp_path)
    database_path = str(database)

    def exploding_hook(url: str, timeout: float = 0) -> None:
        raise RuntimeError(f"network failure for {url}")

    monkeypatch.setattr(deploy_store, "_post_deploy_hook", exploding_hook)
    deploy_store.save_deploy_hook(database_path, HOOK, app.state.secret_key)
    result = deploy_store.trigger_redeploy(database_path, app.state.secret_key)

    assert result["status"] == "failed"
    assert result["message"] == deploy_store.FAILED_MESSAGE
    assert HOOK not in result["message"]


def test_deploy_hook_uses_a_short_timeout_and_plain_timeout_reason(monkeypatch) -> None:
    seen: dict[str, float] = {}

    def fake_urlopen(request, timeout):
        seen["timeout"] = timeout
        raise TimeoutError("timed out")

    monkeypatch.setattr(deploy_store, "urlopen", fake_urlopen)
    with pytest.raises(deploy_store.DeployHookError) as excinfo:
        deploy_store._post_deploy_hook(HOOK)

    assert seen["timeout"] == deploy_store.HOOK_TIMEOUT_SECONDS
    assert seen["timeout"] <= 10
    assert "did not answer in time" in str(excinfo.value)
    assert HOOK not in str(excinfo.value)


@pytest.mark.anyio
async def test_clearing_removes_the_hook(tmp_path, monkeypatch) -> None:
    app, database = build_hosted(tmp_path)
    calls: list[str] = []

    def fake_hook(url: str, timeout: float = 0) -> None:
        calls.append(url)
        return None

    monkeypatch.setattr(deploy_store, "_post_deploy_hook", fake_hook)

    async with client_for(app) as owner:
        await signup(owner, "owner@example.com")
        await owner.put("/api/admin/backend-deploy/hook", json={"hook_url": HOOK})
        cleared = await owner.delete("/api/admin/backend-deploy/hook")
        state = await owner.get("/api/admin/backend-deploy")
        trigger = await owner.post("/api/admin/backend-deploy/trigger")

    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["saved"] is False
    assert cleared.json()["hint"] is None
    assert HOOK not in cleared.text
    assert state.json()["saved"] is False
    assert state.json()["hint"] is None
    assert trigger.status_code == 409
    assert "No deploy hook is saved" in trigger.json()["detail"]
    assert calls == []

    with closing(connect(database)) as connection:
        row = connection.execute(
            "SELECT value FROM app_settings WHERE name = ?",
            (deploy_store.HOOK_SETTING_NAME,),
        ).fetchone()
    assert row is None


def test_cooldown_clears_after_two_minutes(tmp_path, monkeypatch) -> None:
    app, database = build_hosted(tmp_path)
    path = str(database)
    secret = app.state.secret_key
    start = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
    calls: list[str] = []

    def fake_hook(url: str, timeout: float = 0) -> None:
        calls.append(url)

    monkeypatch.setattr(deploy_store, "_post_deploy_hook", fake_hook)
    deploy_store.save_deploy_hook(path, HOOK, secret)
    first = deploy_store.trigger_redeploy(path, secret, now=start)
    too_soon = deploy_store.trigger_redeploy(
        path, secret, now=start + timedelta(seconds=119)
    )
    later = deploy_store.trigger_redeploy(
        path, secret, now=start + timedelta(seconds=121)
    )

    assert first["status"] == "sent"
    assert too_soon["status"] == "cooldown"
    assert too_soon["retry_after_seconds"] >= 1
    assert later["status"] == "sent"
    assert len(calls) == 2
    state = deploy_store.get_deploy_state(
        path, secret, now=start + timedelta(seconds=10)
    )
    assert state["saved"] is True
    assert state["cooldown_remaining_seconds"] > 0
