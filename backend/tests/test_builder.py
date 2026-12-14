"""Builder specs: generation, editing and account isolation."""

from __future__ import annotations

from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.auth import get_user_store
from app.api.builder import get_builder_store
from app.main import create_app
from app.services.auth_store import UserStore
from app.services.builder_store import BuilderStore, build_plan


def build_hosted(tmp_path: Path):
    app = create_app([], auth_required=True)
    app.state.setup_token = ""
    app.state.keys_dir = str(tmp_path / "keys")
    database = tmp_path / "builder.db"
    app.state.database_path = str(database)
    users = UserStore(database)
    specs = BuilderStore(database)
    app.dependency_overrides[get_user_store] = lambda: users
    app.dependency_overrides[get_builder_store] = lambda: specs
    return app, specs, database


def client_for(app) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def signup(client: AsyncClient, email: str) -> dict:
    response = await client.post(
        "/api/auth/signup",
        json={"email": email, "password": "a-good-password"},
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_plan_is_built_from_the_prompt_without_metrics() -> None:
    plan = build_plan("Build a booking app for a barber shop")
    assert plan["pages"]
    assert plan["data"]
    assert plan["steps"]
    assert any("booking" in item.lower() for item in plan["pages"])
    assert all("$" not in item for item in plan["steps"])


@pytest.mark.anyio
async def test_a_spec_is_created_listed_edited_and_deleted(tmp_path) -> None:
    app, _, _ = build_hosted(tmp_path)
    async with client_for(app) as owner:
        await signup(owner, "owner@example.com")

        blank = await owner.post("/api/builder/specs", json={"prompt": "   "})
        assert blank.status_code == 422

        created = await owner.post(
            "/api/builder/specs",
            json={"prompt": "Build a booking app for a barber shop"},
        )
        assert created.status_code == 201, created.text
        spec = created.json()
        assert spec["status"] == "draft"
        assert spec["prompt"] == "Build a booking app for a barber shop"
        assert spec["plan"]["pages"]
        assert spec["plan"]["data"]
        assert spec["plan"]["steps"]

        listed = await owner.get("/api/builder/specs")
        assert listed.status_code == 200
        assert listed.headers["cache-control"] == "no-store"
        assert [item["id"] for item in listed.json()] == [spec["id"]]

        updated = await owner.patch(
            f"/api/builder/specs/{spec['id']}",
            json={"status": "ready", "title": "Barber bookings"},
        )
        assert updated.status_code == 200, updated.text
        assert updated.json()["status"] == "ready"
        assert updated.json()["title"] == "Barber bookings"

        bad_status = await owner.patch(
            f"/api/builder/specs/{spec['id']}", json={"status": "shipped"}
        )
        assert bad_status.status_code == 422

        deleted = await owner.delete(f"/api/builder/specs/{spec['id']}")
        assert deleted.status_code == 204
        assert (await owner.get("/api/builder/specs")).json() == []


@pytest.mark.anyio
async def test_one_account_cannot_read_or_change_another_account_s_spec(tmp_path) -> None:
    app, store, _ = build_hosted(tmp_path)
    async with client_for(app) as owner, client_for(app) as jane:
        await signup(owner, "owner@example.com")
        await signup(jane, "jane@example.com")

        created = await owner.post(
            "/api/builder/specs", json={"prompt": "Build an invoice tracker"}
        )
        spec_id = created.json()["id"]
        assert (await jane.get("/api/builder/specs")).json() == []

        patched = await jane.patch(
            f"/api/builder/specs/{spec_id}", json={"status": "ready"}
        )
        assert patched.status_code == 404
        deleted = await jane.delete(f"/api/builder/specs/{spec_id}")
        assert deleted.status_code == 404
        assert len(store.list_specs("local-owner")) == 1


@pytest.mark.anyio
async def test_builder_requires_sign_in(tmp_path) -> None:
    app, _, _ = build_hosted(tmp_path)
    async with client_for(app) as anon:
        assert (await anon.get("/api/builder/specs")).status_code == 401
        assert (
            await anon.post("/api/builder/specs", json={"prompt": "Build an app"})
        ).status_code == 401
