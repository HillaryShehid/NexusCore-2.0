"""Account backup export and real restore."""

from __future__ import annotations

from contextlib import closing
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.auth import get_user_store
from app.api.backup import get_backup_store
from app.core.config import settings
from app.db import connect
from app.main import create_app
from app.services.auth_store import UserStore
from app.services.backup_store import BackupStore


def build_hosted(tmp_path: Path):
    app = create_app([], auth_required=True)
    app.state.setup_token = "test-setup-code"
    app.state.keys_dir = str(tmp_path / "keys")
    database = tmp_path / "backup.db"
    app.state.database_path = str(database)
    app.dependency_overrides[get_user_store] = lambda: UserStore(database)
    app.dependency_overrides[get_backup_store] = lambda: BackupStore(database)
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


def seed_account(database: Path, user_id: str, label: str) -> None:
    with closing(connect(database)) as connection:
        connection.execute(
            "INSERT INTO conversations (id, user_id, title, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (
                f"conv-{label}",
                user_id,
                f"{label} conversation",
                "2026-12-20T10:00:00+00:00",
                "2026-12-20T10:05:00+00:00",
            ),
        )
        connection.execute(
            "INSERT INTO messages"
            " (conversation_id, role, content, source, unread, paste_id, created_at)"
            " VALUES (?, 'user', ?, NULL, 0, NULL, ?)",
            (
                f"conv-{label}",
                f"{label} question",
                "2026-12-20T10:00:00+00:00",
            ),
        )
        cursor = connection.execute(
            "INSERT INTO messages"
            " (conversation_id, role, content, source, unread, paste_id, created_at)"
            " VALUES (?, 'assistant', ?, 'model', 1, NULL, ?)",
            (
                f"conv-{label}",
                f"{label} answer",
                "2026-12-20T10:01:00+00:00",
            ),
        )
        assistant_id = int(cursor.lastrowid)
        connection.execute(
            "INSERT INTO memories (user_id, fact, normalized, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (
                user_id,
                f"{label} remembers this.",
                f"{label} remembers this",
                "2026-12-20T10:02:00+00:00",
                "2026-12-20T10:02:00+00:00",
            ),
        )
        connection.execute(
            "INSERT INTO reminders"
            " (user_id, conversation_id, text, timezone, due_at, created_at,"
            "  fired_at, message_id, cancelled_at)"
            " VALUES (?, ?, ?, 'UTC', ?, ?, NULL, ?, NULL)",
            (
                user_id,
                f"conv-{label}",
                f"{label} follow up",
                "2026-12-27T09:00:00+00:00",
                "2026-12-20T10:03:00+00:00",
                assistant_id,
            ),
        )
        connection.execute(
            "INSERT INTO pastes (id, user_id, title, note, body, source,"
            " created_at, updated_at) VALUES (?, ?, ?, ?, ?, 'manual', ?, ?)",
            (
                f"paste-{label}",
                user_id,
                f"{label} paste",
                "note",
                f"{label} paste body",
                "2026-12-20T10:04:00+00:00",
                "2026-12-20T10:04:00+00:00",
            ),
        )
        connection.execute(
            "INSERT INTO personal_notes (id, user_id, title, body, created_at,"
            " updated_at) VALUES (?, ?, ?, ?, ?, ?)",
            (
                f"note-{label}",
                user_id,
                f"{label} note",
                f"{label} private note",
                "2026-12-20T10:06:00+00:00",
                "2026-12-20T10:06:00+00:00",
            ),
        )
        connection.execute(
            "INSERT INTO goals (id, user_id, title, target_date, done, created_at,"
            " updated_at) VALUES (?, ?, ?, '2026-12-31', 0, ?, ?)",
            (
                f"goal-{label}",
                user_id,
                f"{label} goal",
                "2026-12-20T10:07:00+00:00",
                "2026-12-20T10:07:00+00:00",
            ),
        )
        connection.commit()


def account_rows(database: Path, user_id: str) -> dict[str, list]:
    with closing(connect(database)) as connection:
        conversations = [
            dict(row)
            for row in connection.execute(
                "SELECT id, title, created_at, updated_at FROM conversations"
                " WHERE user_id = ? ORDER BY id",
                (user_id,),
            ).fetchall()
        ]
        messages = [
            (row["role"], row["content"], row["source"], row["unread"])
            for row in connection.execute(
                "SELECT m.role, m.content, m.source, m.unread FROM messages m"
                " JOIN conversations c ON c.id = m.conversation_id"
                " WHERE c.user_id = ? ORDER BY m.id",
                (user_id,),
            ).fetchall()
        ]
        memories = [
            row["fact"]
            for row in connection.execute(
                "SELECT fact FROM memories WHERE user_id = ? ORDER BY id", (user_id,)
            ).fetchall()
        ]
        reminders = [
            (row["conversation_id"], row["text"], row["due_at"])
            for row in connection.execute(
                "SELECT conversation_id, text, due_at FROM reminders"
                " WHERE user_id = ? ORDER BY id",
                (user_id,),
            ).fetchall()
        ]
        pastes = [
            (row["id"], row["title"], row["body"])
            for row in connection.execute(
                "SELECT id, title, body FROM pastes WHERE user_id = ? ORDER BY id",
                (user_id,),
            ).fetchall()
        ]
        notes = [
            (row["id"], row["title"], row["body"])
            for row in connection.execute(
                "SELECT id, title, body FROM personal_notes"
                " WHERE user_id = ? ORDER BY id",
                (user_id,),
            ).fetchall()
        ]
        goals = [
            (row["id"], row["title"], row["done"])
            for row in connection.execute(
                "SELECT id, title, done FROM goals WHERE user_id = ? ORDER BY id",
                (user_id,),
            ).fetchall()
        ]
    return {
        "conversations": conversations,
        "messages": messages,
        "memories": memories,
        "reminders": reminders,
        "pastes": pastes,
        "personal_notes": notes,
        "goals": goals,
    }


@pytest.mark.anyio
async def test_export_then_restore_brings_the_whole_private_workspace_back(
    tmp_path,
) -> None:
    app, database = build_hosted(tmp_path)
    async with client_for(app) as client:
        owner = await signup(client, "owner@example.com")
        other = await signup(client, "other@example.com")
    owner_id = owner["user"]["id"]
    other_id = other["user"]["id"]
    seed_account(database, owner_id, "owner")
    seed_account(database, other_id, "other")
    before_owner = account_rows(database, owner_id)
    before_other = account_rows(database, other_id)

    async with client_for(app) as client:
        exported = await client.get(
            "/api/backup/export", headers=bearer(owner["token"])
        )
        assert exported.status_code == 200, exported.text
        backup = exported.json()
        assert backup["format"] == "nexuscore-account-backup"
        assert backup["version"] == 1
        assert backup["account_id"] == owner_id
        assert len(backup["data"]["conversations"]) == 1
        assert len(backup["data"]["messages"]) == 2
        assert len(backup["data"]["memories"]) == 1
        assert len(backup["data"]["reminders"]) == 1
        assert len(backup["data"]["pastes"]) == 1
        assert len(backup["data"]["personal_notes"]) == 1
        assert len(backup["data"]["goals"]) == 1
        # No secrets or credentials are in the export.
        assert "password" not in str(backup).lower()
        assert "token" not in backup

        # Wipe the owner's data and add a newer row that the restore replaces.
        with closing(connect(database)) as connection:
            connection.execute(
                "DELETE FROM messages WHERE conversation_id IN"
                " (SELECT id FROM conversations WHERE user_id = ?)",
                (owner_id,),
            )
            for table in (
                "reminders",
                "memories",
                "pastes",
                "personal_notes",
                "goals",
                "conversations",
            ):
                connection.execute(
                    f"DELETE FROM {table} WHERE user_id = ?", (owner_id,)
                )
            connection.execute(
                "INSERT INTO pastes (id, user_id, title, note, body, source,"
                " created_at, updated_at) VALUES (?, ?, 'new after backup', '',"
                " 'gone after restore', 'manual', ?, ?)",
                (
                    "paste-new",
                    owner_id,
                    "2026-12-21T10:00:00+00:00",
                    "2026-12-21T10:00:00+00:00",
                ),
            )
            connection.commit()
        assert account_rows(database, owner_id)["conversations"] == []

        restored = await client.post(
            "/api/backup/restore",
            headers=bearer(owner["token"]),
            json=backup,
        )
        assert restored.status_code == 200, restored.text
        result = restored.json()
        assert result["replaced_existing"] is True
        assert result["counts"] == {
            "conversations": 1,
            "messages": 2,
            "memories": 1,
            "reminders": 1,
            "pastes": 1,
            "personal_notes": 1,
            "goals": 1,
        }
        assert "1 conversation" in result["message"]
        assert "2 messages" in result["message"]

    assert account_rows(database, owner_id) == before_owner
    assert account_rows(database, other_id) == before_other


@pytest.mark.anyio
async def test_restore_refuses_other_accounts_damaged_files_and_keeps_data(
    tmp_path,
) -> None:
    app, database = build_hosted(tmp_path)
    async with client_for(app) as client:
        owner = await signup(client, "owner@example.com")
        other = await signup(client, "other@example.com")
    owner_id = owner["user"]["id"]
    other_id = other["user"]["id"]
    seed_account(database, owner_id, "owner")
    seed_account(database, other_id, "other")

    async with client_for(app) as client:
        other_backup = (
            await client.get("/api/backup/export", headers=bearer(other["token"]))
        ).json()
        owner_backup = (
            await client.get("/api/backup/export", headers=bearer(owner["token"]))
        ).json()

        wrong_account = await client.post(
            "/api/backup/restore",
            headers=bearer(owner["token"]),
            json=other_backup,
        )
        assert wrong_account.status_code == 422
        assert "different account" in wrong_account.json()["detail"]

        not_backup = await client.post(
            "/api/backup/restore",
            headers=bearer(owner["token"]),
            json={"format": "something-else", "version": 1},
        )
        assert not_backup.status_code == 422
        assert "not a NexusCore account backup" in not_backup.json()["detail"]

        damaged = {
            **owner_backup,
            "data": {
                **owner_backup["data"],
                "messages": [
                    {
                        "id": 1,
                        "conversation_id": "missing-conversation",
                        "role": "user",
                        "content": "orphan",
                        "source": None,
                        "unread": 0,
                        "paste_id": None,
                        "created_at": "2026-12-20T10:00:00+00:00",
                    }
                ],
            },
        }
        refused = await client.post(
            "/api/backup/restore",
            headers=bearer(owner["token"]),
            json=damaged,
        )
        assert refused.status_code == 422
        assert "not in the file" in refused.json()["detail"]

    async with client_for(app) as anonymous_client:
        anonymous = await anonymous_client.get("/api/backup/export")
        anonymous_restore = await anonymous_client.post(
            "/api/backup/restore", json=owner_backup
        )
        assert anonymous.status_code == 401
        assert anonymous_restore.status_code == 401

    # The refused files changed nothing.
    owner_rows = account_rows(database, owner_id)
    assert owner_rows["messages"] == [
        ("user", "owner question", None, 0),
        ("assistant", "owner answer", "model", 1),
    ]
    assert owner_rows["pastes"][0][0] == "paste-owner"


def test_export_for_an_empty_account_is_still_a_valid_backup(tmp_path) -> None:
    store = BackupStore(tmp_path / "empty.db")
    result = store.export_account("someone", now=None)
    assert result["format"] == "nexuscore-account-backup"
    assert result["account_id"] == "someone"
    assert all(value == [] for value in result["data"].values())
    restored = store.restore_account("someone", result)
    assert restored["replaced_existing"] is True
    assert all(count == 0 for count in restored["counts"].values())
