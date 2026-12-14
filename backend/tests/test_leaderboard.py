"""The leaderboard counts stored activity and never invents a score."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.auth import get_user_store
from app.api.leaderboard import get_leaderboard_store
from app.db import connect
from app.main import create_app
from app.services.auth_store import UserStore
from app.services.chat_store import ChatStore
from app.services.leaderboard_store import LeaderboardStore
from app.services.reminders import ReminderStore
from app.services.thread_store import ThreadStore


def build_data(tmp_path: Path):
    database = tmp_path / "leaderboard.db"
    users = UserStore(database)
    owner = users.get_user("local-owner")
    assert owner is not None
    jane = users.sign_up("jane@example.com", "a-good-password")
    chat = ChatStore(database)
    threads = ThreadStore(database)
    reminders = ReminderStore(database)

    owner_chat = chat.create_conversation("Owner chat", owner.id)
    chat.add_message(owner_chat, "user", "Owner question", user_id=owner.id)
    chat.add_message(owner_chat, "assistant", "Owner answer", user_id=owner.id)
    jane_chat = chat.create_conversation("Jane chat", jane.id)
    chat.add_message(jane_chat, "user", "Jane question", user_id=jane.id)

    shared = threads.create_thread(
        name="Team room",
        kind="shared",
        creator_id=owner.id,
        member_emails=[jane.email or ""],
    )
    threads.send_message(shared["id"], jane.id, "Jane in team chat")

    reminders.add(
        owner_chat,
        "Owner reminder",
        datetime.now(timezone.utc) + timedelta(hours=1),
        "UTC",
        owner.id,
    )
    return database, users, jane, owner_chat, shared


def test_counts_are_grouped_by_account(tmp_path) -> None:
    database, users, jane, _, _ = build_data(tmp_path)
    report = LeaderboardStore(database).rows("all", 0)

    assert report["window_label"] == "All time"
    assert report["totals"]["chat_messages"] == 2
    assert report["totals"]["team_messages"] == 1
    assert report["totals"]["chats"] == 2
    assert report["totals"]["reminders"] == 1
    assert report["totals"]["total"] == 6

    by_id = {row["user_id"]: row for row in report["rows"]}
    assert by_id["local-owner"]["chat_messages"] == 1
    assert by_id["local-owner"]["chats"] == 1
    assert by_id["local-owner"]["reminders"] == 1
    assert by_id["local-owner"]["total"] == 3
    assert by_id[jane.id]["team_messages"] == 1
    assert by_id[jane.id]["total"] == 3
    assert "jane@example.com" not in str(report)


def test_period_filters_use_stored_timestamps(tmp_path) -> None:
    database, _, jane, owner_chat, _ = build_data(tmp_path)
    old = (datetime.now(timezone.utc) - timedelta(days=40)).isoformat(timespec="seconds")
    with connect(database) as connection:
        connection.execute(
            "UPDATE messages SET created_at = ? WHERE conversation_id = ?",
            (old, owner_chat),
        )
        connection.execute(
            "UPDATE conversations SET created_at = ? WHERE id = ?",
            (old, owner_chat),
        )
        connection.commit()

    store = LeaderboardStore(database)
    all_time = store.rows("all", 0)
    monthly = store.rows("monthly", 0)

    assert all_time["totals"]["chat_messages"] == 2
    assert monthly["totals"]["chat_messages"] == 1
    assert monthly["window_label"] == "Last 30 days"
    assert monthly["window_start"] is not None
    by_id = {row["user_id"]: row for row in monthly["rows"]}
    assert by_id["local-owner"]["chat_messages"] == 0
    assert by_id[jane.id]["chat_messages"] == 1


@pytest.mark.anyio
async def test_the_route_requires_an_account_and_returns_no_private_fields(
    tmp_path,
) -> None:
    database, users, _, _, _ = build_data(tmp_path)
    store = LeaderboardStore(database)
    app = create_app([], auth_required=True)
    app.state.setup_token = ""
    app.state.keys_dir = str(tmp_path / "keys")
    app.state.database_path = str(database)
    app.dependency_overrides[get_user_store] = lambda: users
    app.dependency_overrides[get_leaderboard_store] = lambda: store

    async with (
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as anon,
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as owner,
    ):
        anonymous = await anon.get("/api/leaderboard?period=all")
        signed_in = await owner.post(
            "/api/auth/signin",
            json={"email": "jane@example.com", "password": "a-good-password"},
        )
        assert signed_in.status_code == 200
        report = await owner.get(
            "/api/leaderboard", params={"period": "daily", "offset_minutes": 300}
        )
        bad = await owner.get("/api/leaderboard", params={"period": "yearly"})

    assert anonymous.status_code == 401
    assert report.status_code == 200
    assert report.headers["cache-control"] == "no-store"
    body = report.json()
    assert body["period"] == "daily"
    assert body["window_label"] == "Today"
    assert len(body["rows"]) == 2
    assert "jane@example.com" not in report.text
    assert "password_hash" not in report.text
    assert bad.status_code == 422
