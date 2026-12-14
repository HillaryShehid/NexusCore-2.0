"""Partners and interaction logs: stores, routes and account isolation."""

from __future__ import annotations

from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.auth import get_user_store
from app.api.partners import get_partner_store
from app.main import create_app
from app.services.auth_store import UserStore
from app.services.partner_store import PartnerStore


def build_hosted(tmp_path: Path):
    app = create_app([], auth_required=True)
    app.state.setup_token = ""
    app.state.keys_dir = str(tmp_path / "keys")
    database = tmp_path / "partners.db"
    app.state.database_path = str(database)
    app.dependency_overrides[get_user_store] = lambda: UserStore(database)
    app.dependency_overrides[get_partner_store] = lambda: PartnerStore(database)
    return app


async def signup(client: AsyncClient, email: str) -> None:
    response = await client.post(
        "/api/auth/signup",
        json={"email": email, "password": "a-good-password"},
    )
    assert response.status_code == 201, response.text


@pytest.mark.anyio
async def test_partners_and_interactions_are_scoped_to_one_account(tmp_path) -> None:
    app = build_hosted(tmp_path)

    async with (
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as owner,
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as jane,
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as anon,
    ):
        await signup(owner, "owner@example.com")
        await signup(jane, "jane@example.com")

        created = await owner.post(
            "/api/partners",
            json={
                "name": "North Star Studio",
                "role": "Design partner",
                "contact": "hello@northstar.example",
                "status": "active",
            },
        )
        assert created.status_code == 201, created.text
        partner = created.json()
        partner_id = partner["id"]
        assert partner["interaction_count"] == 0
        assert partner["last_interaction_on"] is None
        assert created.headers["cache-control"] == "no-store"

        listed = await owner.get("/api/partners")
        assert listed.status_code == 200
        assert listed.json()[0]["name"] == "North Star Studio"
        assert listed.json()[0]["interaction_count"] == 0

        # A second account cannot read, change, log against or delete it.
        assert (await jane.get("/api/partners")).json() == []
        assert (await jane.get(f"/api/partners/{partner_id}")).status_code == 404
        assert (
            await jane.patch(f"/api/partners/{partner_id}", json={"name": "Mine"})
        ).status_code == 404
        assert (await jane.delete(f"/api/partners/{partner_id}")).status_code == 404
        assert (
            await jane.post(
                f"/api/partners/{partner_id}/interactions",
                json={"occurred_on": "2026-12-14", "summary": "Stolen"},
            )
        ).status_code == 404

        interaction = await owner.post(
            f"/api/partners/{partner_id}/interactions",
            json={"occurred_on": "2026-12-10", "summary": "Agreed on the home page."},
        )
        assert interaction.status_code == 201, interaction.text
        assert interaction.json()["summary"] == "Agreed on the home page."

        detail = await owner.get(f"/api/partners/{partner_id}")
        assert detail.status_code == 200
        assert detail.json()["interactions"][0]["occurred_on"] == "2026-12-10"
        assert detail.json()["interaction_count"] == 1
        assert detail.json()["last_interaction_on"] == "2026-12-10"

        changed = await owner.patch(
            f"/api/partners/{partner_id}",
            json={"role": "Build partner", "status": "paused"},
        )
        assert changed.status_code == 200, changed.text
        assert changed.json()["role"] == "Build partner"
        assert changed.json()["status"] == "paused"
        assert changed.json()["interaction_count"] == 1

        assert (
            await owner.post(
                "/api/partners",
                json={
                    "name": "Bad",
                    "role": "Role",
                    "contact": "x",
                    "status": "unknown",
                },
            )
        ).status_code == 422
        assert (
            await owner.post(
                f"/api/partners/{partner_id}/interactions",
                json={"occurred_on": "not-a-date", "summary": "Bad date"},
            )
        ).status_code == 422
        assert (
            await owner.patch(f"/api/partners/{partner_id}", json={})
        ).status_code == 422
        assert (await anon.get("/api/partners")).status_code == 401

        assert (await owner.delete(f"/api/partners/{partner_id}")).status_code == 204
        assert (await owner.get("/api/partners")).json() == []
        assert (await owner.get(f"/api/partners/{partner_id}")).status_code == 404
