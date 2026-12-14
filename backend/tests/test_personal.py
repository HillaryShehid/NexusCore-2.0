"""Personal notes and goals: every route, every account boundary."""

from __future__ import annotations

from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.auth import get_user_store
from app.api.personal import get_personal_store
from app.main import create_app
from app.services.auth_store import UserStore
from app.services.personal_store import PersonalStore


def build_hosted(tmp_path: Path):
    app = create_app([], auth_required=True)
    app.state.setup_token = ""
    app.state.keys_dir = str(tmp_path / "keys")
    database = tmp_path / "personal.db"
    app.state.database_path = str(database)
    app.dependency_overrides[get_user_store] = lambda: UserStore(database)
    app.dependency_overrides[get_personal_store] = lambda: PersonalStore(database)
    return app


async def signup(client: AsyncClient, email: str) -> None:
    response = await client.post(
        "/api/auth/signup",
        json={"email": email, "password": "a-good-password"},
    )
    assert response.status_code == 201, response.text


@pytest.mark.anyio
async def test_notes_and_goals_are_private_editable_and_deletable(tmp_path) -> None:
    app = build_hosted(tmp_path)

    async with (
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as owner,
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as jane,
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as anon,
    ):
        await signup(owner, "owner@example.com")
        await signup(jane, "jane@example.com")

        note = await owner.post(
            "/api/personal/notes",
            json={"title": "Launch notes", "body": "Call the printer."},
        )
        assert note.status_code == 201, note.text
        note_id = note.json()["id"]
        assert note.json()["title"] == "Launch notes"
        assert note.headers["cache-control"] == "no-store"

        goal = await owner.post(
            "/api/personal/goals",
            json={"title": "Ship the site", "target_date": "2027-01-15"},
        )
        assert goal.status_code == 201, goal.text
        goal_id = goal.json()["id"]
        assert goal.json()["done"] is False

        assert (await owner.get("/api/personal/notes")).json()[0]["body"] == "Call the printer."
        assert (await owner.get("/api/personal/goals")).json()[0]["target_date"] == "2027-01-15"

        # A second account sees nothing of the first account's rows.
        assert (await jane.get("/api/personal/notes")).json() == []
        assert (await jane.get("/api/personal/goals")).json() == []
        assert (
            await jane.patch(f"/api/personal/notes/{note_id}", json={"body": "Stolen"})
        ).status_code == 404
        assert (await jane.delete(f"/api/personal/notes/{note_id}")).status_code == 404
        assert (
            await jane.patch(f"/api/personal/goals/{goal_id}", json={"done": True})
        ).status_code == 404
        assert (await jane.delete(f"/api/personal/goals/{goal_id}")).status_code == 404

        changed_note = await owner.patch(
            f"/api/personal/notes/{note_id}", json={"body": "Call the printer on Monday."}
        )
        assert changed_note.status_code == 200, changed_note.text
        assert changed_note.json()["title"] == "Launch notes"
        assert changed_note.json()["body"] == "Call the printer on Monday."

        changed_goal = await owner.patch(
            f"/api/personal/goals/{goal_id}",
            json={"done": True, "target_date": "2027-02-01"},
        )
        assert changed_goal.status_code == 200, changed_goal.text
        assert changed_goal.json()["done"] is True
        assert changed_goal.json()["target_date"] == "2027-02-01"

        cleared_date = await owner.patch(
            f"/api/personal/goals/{goal_id}", json={"target_date": None}
        )
        assert cleared_date.status_code == 200
        assert cleared_date.json()["target_date"] is None

        assert (await anon.get("/api/personal/notes")).status_code == 401
        assert (
            await owner.patch(f"/api/personal/notes/{note_id}", json={})
        ).status_code == 422
        assert (
            await owner.post(
                "/api/personal/goals", json={"title": "Bad date", "target_date": "tomorrow"}
            )
        ).status_code == 422
        assert (
            await owner.patch(f"/api/personal/goals/{goal_id}", json={})
        ).status_code == 422

        assert (await owner.delete(f"/api/personal/notes/{note_id}")).status_code == 204
        assert (await owner.delete(f"/api/personal/goals/{goal_id}")).status_code == 204
        assert (await owner.get("/api/personal/notes")).json() == []
        assert (await owner.get("/api/personal/goals")).json() == []
