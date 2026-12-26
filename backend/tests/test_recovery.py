"""Account recovery with a one-time code. No email service is needed."""

from __future__ import annotations

from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.auth import get_user_store
from app.core.config import settings
from app.main import create_app
from app.services.auth_store import UserStore


def build_hosted(tmp_path: Path):
    app = create_app([], auth_required=True)
    app.state.setup_token = "test-setup-code"
    app.state.keys_dir = str(tmp_path / "keys")
    database = tmp_path / "recovery.db"
    app.state.database_path = str(database)
    app.dependency_overrides[get_user_store] = lambda: UserStore(database)
    return app, database


def build_local(tmp_path: Path):
    app = create_app([], auth_required=False)
    app.state.keys_dir = str(tmp_path / "keys")
    database = tmp_path / "local-recovery.db"
    app.state.database_path = str(database)
    app.dependency_overrides[get_user_store] = lambda: UserStore(database)
    return app, database


def client_for(app) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def signup(client: AsyncClient, email: str) -> dict:
    response = await client.post(
        "/api/auth/signup",
        json={
            "email": email,
            "password": "a-good-password",
            "setup_token": "test-setup-code",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(autouse=True)
def _isolated_pools(tmp_path, monkeypatch):
    from app.services import nexus_router

    monkeypatch.setattr(settings, "keys_path", str(tmp_path / "legacy-keys.json"))
    nexus_router._user_pools.clear()
    yield
    nexus_router._user_pools.clear()


@pytest.mark.anyio
async def test_recovery_code_resets_password_once_and_signs_old_sessions_out(
    tmp_path,
) -> None:
    app, _ = build_hosted(tmp_path)
    async with client_for(app) as client:
        owner = await signup(client, "owner@example.com")
        token = owner["token"]

        status_before = await client.get(
            "/api/auth/recovery-code", headers=bearer(token)
        )
        assert status_before.status_code == 200
        assert status_before.json() == {"has_code": False}

        created = await client.post(
            "/api/auth/recovery-code", headers=bearer(token)
        )
        assert created.status_code == 200, created.text
        body = created.json()
        code = body["code"]
        assert code.startswith("NEXUS-")
        assert "shown once" in body["message"]
        assert created.headers.get("cache-control") == "no-store"

        status_after = await client.get(
            "/api/auth/recovery-code", headers=bearer(token)
        )
        assert status_after.json() == {"has_code": True}

        # Lower-case without dashes still matches.
        messy = code.lower().replace("-", " ")
        weak = await client.post(
            "/api/auth/recover",
            json={
                "email": "owner@example.com",
                "code": messy,
                "new_password": "short",
            },
        )
        assert weak.status_code == 422
        assert "at least 8 characters" in weak.json()["detail"]

        wrong = await client.post(
            "/api/auth/recover",
            json={
                "email": "owner@example.com",
                "code": "NEXUS-AAAA-BBBB-CCCC",
                "new_password": "a-new-password",
            },
        )
        assert wrong.status_code == 401
        assert wrong.json()["detail"] == "The email or recovery code is incorrect."

        recovered = await client.post(
            "/api/auth/recover",
            json={
                "email": "owner@example.com",
                "code": messy,
                "new_password": "a-new-password",
            },
        )
        assert recovered.status_code == 200, recovered.text
        assert recovered.json() == {"ok": True}
        assert recovered.headers.get("cache-control") == "no-store"

    async with client_for(app) as second:
        old_password = await second.post(
            "/api/auth/signin",
            json={"email": "owner@example.com", "password": "a-good-password"},
        )
        assert old_password.status_code == 401
        new_password = await second.post(
            "/api/auth/signin",
            json={"email": "owner@example.com", "password": "a-new-password"},
        )
        assert new_password.status_code == 200, new_password.text

        # The old session was signed out and the code cannot be used twice.
        old_session = await second.get("/api/auth/me", headers=bearer(token))
        assert old_session.status_code == 401
        reused = await second.post(
            "/api/auth/recover",
            json={
                "email": "owner@example.com",
                "code": code,
                "new_password": "another-password",
            },
        )
        assert reused.status_code == 401
        after_use = await second.get(
            "/api/auth/recovery-code",
            headers=bearer(new_password.json()["token"]),
        )
        assert after_use.json() == {"has_code": False}


@pytest.mark.anyio
async def test_a_new_code_replaces_the_old_one_and_codes_are_scoped_to_accounts(
    tmp_path,
) -> None:
    app, _ = build_hosted(tmp_path)
    async with client_for(app) as client:
        owner = await signup(client, "owner@example.com")
        other = await signup(client, "other@example.com")
        first = (
            await client.post(
                "/api/auth/recovery-code", headers=bearer(owner["token"])
            )
        ).json()["code"]
        second = (
            await client.post(
                "/api/auth/recovery-code", headers=bearer(owner["token"])
            )
        ).json()["code"]
        other_code = (
            await client.post(
                "/api/auth/recovery-code", headers=bearer(other["token"])
            )
        ).json()["code"]
        assert first != second and first != other_code

        old_code = await client.post(
            "/api/auth/recover",
            json={
                "email": "owner@example.com",
                "code": first,
                "new_password": "a-new-password",
            },
        )
        assert old_code.status_code == 401

        wrong_account = await client.post(
            "/api/auth/recover",
            json={
                "email": "owner@example.com",
                "code": other_code,
                "new_password": "a-new-password",
            },
        )
        assert wrong_account.status_code == 401

        good = await client.post(
            "/api/auth/recover",
            json={
                "email": "owner@example.com",
                "code": second,
                "new_password": "a-new-password",
            },
        )
        assert good.status_code == 200

    async with client_for(app) as anonymous_client:
        anonymous_generate = await anonymous_client.post("/api/auth/recovery-code")
        assert anonymous_generate.status_code == 401


@pytest.mark.anyio
async def test_local_owner_has_no_recovery_code(tmp_path) -> None:
    app, _ = build_local(tmp_path)
    async with client_for(app) as client:
        status = await client.get("/api/auth/recovery-code")
        assert status.status_code == 200
        assert status.json() == {"has_code": False}
        created = await client.post("/api/auth/recovery-code")
        assert created.status_code == 400
        assert "hosted account" in created.json()["detail"]
        recover = await client.post(
            "/api/auth/recover",
            json={
                "email": "owner@example.com",
                "code": "NEXUS-AAAA-BBBB-CCCC",
                "new_password": "a-new-password",
            },
        )
        assert recover.status_code == 400
