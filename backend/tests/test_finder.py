"""Finder groups only the signed-in account's records."""

from __future__ import annotations

from contextlib import closing
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.auth import get_user_store
from app.api.finder import get_finder_store
from app.db import connect, initialize
from app.main import create_app
from app.services.auth_store import UserStore
from app.services.finder_store import FinderStore


def build_hosted(tmp_path: Path):
    app = create_app([], auth_required=True)
    app.state.setup_token = ""
    database = tmp_path / "finder.db"
    app.state.database_path = str(database)
    initialize(database)
    users = UserStore(database)
    finder = FinderStore(database)
    app.dependency_overrides[get_user_store] = lambda: users
    app.dependency_overrides[get_finder_store] = lambda: finder
    return app, database


def client_for(app) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def signup(client: AsyncClient, email: str) -> dict:
    response = await client.post(
        "/api/auth/signup",
        json={"email": email, "password": "a-good-password"},
    )
    assert response.status_code == 201, response.text
    return response.json()["user"]


def seed(database: Path, user_id: str, marker: str) -> dict[str, str]:
    ids = {name: f"{user_id}-{name}" for name in (
        "conversation", "note", "goal", "spec", "research", "payment"
    )}
    with closing(connect(database)) as connection:
        connection.execute(
            "INSERT INTO conversations (id, user_id, title, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (
                ids["conversation"],
                user_id,
                f"{marker} chat",
                "2026-12-01T10:00:00+00:00",
                "2026-12-02T10:00:00+00:00",
            ),
        )
        connection.execute(
            "INSERT INTO messages (conversation_id, role, content, created_at)"
            " VALUES (?, 'user', ?, ?)",
            (ids["conversation"], f"we spoke about {marker}", "2026-12-02T10:00:00+00:00"),
        )
        connection.execute(
            "INSERT INTO personal_notes (id, user_id, title, body, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (
                ids["note"],
                user_id,
                f"{marker} note",
                "The details are here.",
                "2026-12-01T10:00:00+00:00",
                "2026-12-01T10:00:00+00:00",
            ),
        )
        connection.execute(
            "INSERT INTO goals (id, user_id, title, target_date, done, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, 0, ?, ?)",
            (
                ids["goal"],
                user_id,
                f"{marker} goal",
                "2027-01-31",
                "2026-12-01T10:00:00+00:00",
                "2026-12-01T10:00:00+00:00",
            ),
        )
        connection.execute(
            "INSERT INTO app_specs"
            " (id, user_id, title, prompt, plan_json, status, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, 'draft', ?, ?)",
            (
                ids["spec"],
                user_id,
                f"{marker} spec",
                f"Build a {marker} tool",
                '{"pages": [], "data": [], "steps": []}',
                "2026-12-01T10:00:00+00:00",
                "2026-12-01T10:00:00+00:00",
            ),
        )
        connection.execute(
            "INSERT INTO research_notes"
            " (id, user_id, question, answer, sources_json, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, '[]', ?, ?)",
            (
                ids["research"],
                user_id,
                f"What about {marker}?",
                "A saved answer.",
                "2026-12-01T10:00:00+00:00",
                "2026-12-01T10:00:00+00:00",
            ),
        )
        connection.execute(
            "INSERT INTO payment_entries"
            " (id, user_id, entry_date, counterparty, direction, amount_cents,"
            " currency, status, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, 'in', 12500, 'USD', 'paid', ?, ?)",
            (
                ids["payment"],
                user_id,
                "2026-12-01",
                f"{marker} client",
                "2026-12-01T10:00:00+00:00",
                "2026-12-01T10:00:00+00:00",
            ),
        )
        connection.commit()
    return ids


@pytest.mark.anyio
async def test_finder_groups_each_type_and_never_leaks_another_account(tmp_path) -> None:
    app, database = build_hosted(tmp_path)

    async with client_for(app) as owner, client_for(app) as jane:
        owner_user = await signup(owner, "owner@example.com")
        jane_user = await signup(jane, "jane@example.com")
        owner_ids = seed(database, owner_user["id"], "roof")
        seed(database, jane_user["id"], "roof jane")

        response = await owner.get("/api/finder?q=roof")
        assert response.status_code == 200, response.text
        assert response.headers["cache-control"] == "no-store"
        result = response.json()
        assert result["query"] == "roof"
        assert [group["type"] for group in result["groups"]] == [
            "conversation",
            "note",
            "goal",
            "spec",
            "research",
            "payment",
        ]
        assert len(result["groups"][0]["items"]) == 1
        assert result["groups"][0]["items"][0]["id"] == owner_ids["conversation"]
        assert result["groups"][0]["items"][0]["path"] == (
            f"/conversations/{owner_ids['conversation']}"
        )
        assert result["groups"][1]["items"][0]["path"] == (
            f"/personal#note-{owner_ids['note']}"
        )
        assert result["groups"][2]["items"][0]["path"] == (
            f"/personal#goal-{owner_ids['goal']}"
        )
        assert result["groups"][3]["items"][0]["path"] == (
            f"/builder#spec-{owner_ids['spec']}"
        )
        assert result["groups"][4]["items"][0]["path"] == (
            f"/research#research-{owner_ids['research']}"
        )
        assert result["groups"][5]["items"][0]["path"] == (
            f"/payments#payment-{owner_ids['payment']}"
        )
        assert "jane" not in response.text.lower()

        jane_result = await jane.get("/api/finder?q=roof")
        assert jane_result.status_code == 200
        jane_titles = [
            item["title"]
            for group in jane_result.json()["groups"]
            for item in group["items"]
        ]
        assert all("jane" in title.lower() for title in jane_titles)

        # Searching the other account's exact marker finds only the owner's rows.
        exact = await jane.get("/api/finder?q=roof%20client")
        assert exact.status_code == 200
        assert exact.json()["groups"] == []


@pytest.mark.anyio
async def test_finder_needs_a_query_and_a_session(tmp_path) -> None:
    app, _ = build_hosted(tmp_path)

    async with client_for(app) as owner, client_for(app) as anon:
        await signup(owner, "owner@example.com")
        assert (await owner.get("/api/finder?q=")).status_code == 422
        assert (await owner.get("/api/finder?q=%25")).status_code == 200
        assert (await anon.get("/api/finder?q=roof")).status_code == 401
