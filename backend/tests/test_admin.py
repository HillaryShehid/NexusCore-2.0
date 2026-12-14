"""The owner view: who may open it, and what it shows.

Normal accounts must never reach another person's chats through these routes,
and no response may carry a password hash or a provider key.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.auth import get_user_store
from app.core.config import settings
from app.db import LOCAL_USER_ID, connect, initialize
from app.main import create_app
from app.services.auth_store import UserStore
from app.services.chat_store import ChatStore
from app.services.memory_store import MemoryStore
from app.services.reminders import ReminderStore


def build_hosted(tmp_path: Path):
    app = create_app([], auth_required=True)
    app.state.setup_token = ""
    app.state.keys_dir = str(tmp_path / "keys")
    database = tmp_path / "admin.db"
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
async def test_the_owner_reads_every_account_its_chats_and_messages(tmp_path) -> None:
    app, database = build_hosted(tmp_path)

    async with client_for(app) as owner:
        first = await signup(owner, "owner@example.com")
        assert first["user"]["is_admin"] is True
        owner_id = first["user"]["id"]

    async with client_for(app) as other:
        second = await signup(other, "jane.doe@example.com")
        assert second["user"]["is_admin"] is False
        other_id = second["user"]["id"]

    chat = ChatStore(database)
    owner_chat = chat.create_conversation("Owner chat", owner_id)
    chat.add_message(owner_chat, "user", "Owner question", user_id=owner_id)
    jane_chat = chat.create_conversation("Jane chat", other_id)
    chat.add_message(jane_chat, "user", "Jane question", user_id=other_id)
    chat.add_message(jane_chat, "assistant", "Jane answer", user_id=other_id)

    MemoryStore(database).remember("Owner memory", owner_id)
    ReminderStore(database).add(
        owner_chat,
        "Owner reminder",
        datetime.now(timezone.utc) + timedelta(hours=1),
        "UTC",
        user_id=owner_id,
    )

    # Distinct timestamps make the "most recent first" order deterministic.
    with connect(database) as connection:
        connection.execute(
            "UPDATE users SET created_at = ? WHERE id = ?",
            ("2026-01-01T00:00:00+00:00", owner_id),
        )
        connection.execute(
            "UPDATE users SET created_at = ? WHERE id = ?",
            ("2026-01-02T00:00:00+00:00", other_id),
        )
        connection.commit()

    async with client_for(app) as admin:
        await signin(admin, "owner@example.com")
        accounts = await admin.get("/api/admin/accounts")
        conversations = await admin.get(
            f"/api/admin/accounts/{other_id}/conversations"
        )
        messages = await admin.get(
            f"/api/admin/conversations/{jane_chat}/messages"
        )
        missing_account = await admin.get(
            "/api/admin/accounts/not-a-user/conversations"
        )
        missing_conversation = await admin.get(
            "/api/admin/conversations/not-a-chat/messages"
        )

    assert accounts.status_code == 200, accounts.text
    assert accounts.headers["cache-control"] == "no-store"
    assert conversations.headers["cache-control"] == "no-store"
    assert messages.headers["cache-control"] == "no-store"
    rows = accounts.json()
    assert [row["id"] for row in rows] == [other_id, owner_id]
    assert rows[0]["name"] == "Jane Doe"
    assert rows[0]["email"] == "jane.doe@example.com"
    assert rows[0]["conversations"] == 1
    assert rows[0]["messages"] == 2
    assert rows[0]["reminders"] == 0
    assert rows[0]["memories"] == 0
    assert rows[1]["id"] == LOCAL_USER_ID
    assert rows[1]["name"] == "Hilal"
    assert rows[1]["conversations"] == 1
    assert rows[1]["messages"] == 1
    assert rows[1]["reminders"] == 1
    assert rows[1]["memories"] == 1
    assert "password_hash" not in accounts.text
    assert "scrypt$" not in accounts.text

    assert conversations.status_code == 200, conversations.text
    assert conversations.json() == [
        {
            "id": jane_chat,
            "title": "Jane chat",
            "created_at": conversations.json()[0]["created_at"],
            "message_count": 2,
        }
    ]

    assert messages.status_code == 200, messages.text
    assert [row["role"] for row in messages.json()] == ["user", "assistant"]
    assert [row["content"] for row in messages.json()] == [
        "Jane question",
        "Jane answer",
    ]
    assert all(row["created_at"] for row in messages.json())
    assert "scrypt$" not in messages.text

    assert missing_account.status_code == 404
    assert missing_conversation.status_code == 404


@pytest.mark.anyio
async def test_a_normal_account_is_refused_on_every_admin_route(tmp_path) -> None:
    app, _ = build_hosted(tmp_path)

    async with client_for(app) as owner:
        await signup(owner, "owner@example.com")

    async with client_for(app) as other:
        await signup(other, "jane@example.com")
        account_list = await other.get("/api/admin/accounts")
        conversations = await other.get(
            f"/api/admin/accounts/{LOCAL_USER_ID}/conversations"
        )
        messages = await other.get("/api/admin/conversations/anything/messages")

    assert account_list.status_code == 403
    assert conversations.status_code == 403
    assert messages.status_code == 403
    assert "password_hash" not in account_list.text

    async with client_for(app) as anon:
        anonymous = await anon.get("/api/admin/accounts")

    # The owner view refuses everyone it cannot identify with 403 as well.
    assert anonymous.status_code == 403
    assert "Only the owner" in anonymous.text


def test_the_earliest_account_becomes_admin_once(tmp_path) -> None:
    database = tmp_path / "older.db"
    with closing(sqlite3.connect(database)) as connection:
        connection.executescript(
            "CREATE TABLE users ("
            " id TEXT PRIMARY KEY,"
            " email TEXT UNIQUE,"
            " password_hash TEXT,"
            " name TEXT,"
            " created_at TEXT NOT NULL"
            ");"
            "INSERT INTO users (id, email, password_hash, name, created_at) VALUES"
            " ('local-owner', 'owner@example.com', NULL, 'Hilal',"
            "  '2026-01-01T00:00:00+00:00'),"
            " ('other', 'other@example.com', NULL, 'Other',"
            "  '2026-02-01T00:00:00+00:00');"
        )
        connection.commit()

    initialize(database)

    def flags() -> dict[str, int]:
        with connect(database) as connection:
            return {
                row["id"]: int(row["is_admin"])
                for row in connection.execute("SELECT id, is_admin FROM users")
            }

    assert flags() == {"local-owner": 1, "other": 0}

    # A later start with a newer account must not move the owner flag.
    with connect(database) as connection:
        connection.execute(
            "INSERT INTO users (id, email, password_hash, name, created_at)"
            " VALUES ('newer', 'new@example.com', NULL, 'New',"
            " '2026-03-01T00:00:00+00:00')"
        )
        connection.commit()
    initialize(database)

    assert flags() == {"local-owner": 1, "other": 0, "newer": 0}


def test_a_new_database_makes_the_local_owner_admin(tmp_path) -> None:
    store = UserStore(tmp_path / "fresh.db")

    owner = store.get_user(LOCAL_USER_ID)

    assert owner is not None
    assert owner.is_admin == 1
