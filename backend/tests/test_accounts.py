from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.auth import get_user_store
from app.api.chat import get_gateway, get_memory_store, get_store
from app.api.status import get_status_gateway
from app.core.config import settings
from app.db import connect, initialize
from app.main import create_app
from app.services.auth_store import (
    LOCAL_USER_ID,
    SESSION_COOKIE,
    SESSION_COOKIE_MAX_AGE,
    UserStore,
    verify_password,
)
from app.services.chat_store import ChatStore
from app.services.key_vault import MAGIC, EncryptedKeyCodec, KeyVaultError
from app.services.memory_store import MemoryStore
from app.services.model_gateway import ModelGateway, ModelReply
from app.services.reminders import ReminderStore


class StubGateway:
    def reply(self, history, *, context=None, image=None):
        return ModelReply(text="Stub reply.", source="model")


async def signup(
    client: AsyncClient,
    email: str,
    password: str = "a-good-password",
    setup_token: str = "test-setup-code",
) -> dict:
    response = await client.post(
        "/api/auth/signup",
        json={"email": email, "password": password, "setup_token": setup_token},
    )
    assert response.status_code == 201, response.text
    return response.json()


async def signin(client: AsyncClient, email: str, password: str = "a-good-password") -> dict:
    response = await client.post(
        "/api/auth/signin", json={"email": email, "password": password}
    )
    assert response.status_code == 200, response.text
    return response.json()


def build_hosted(tmp_path: Path):
    app = create_app([], auth_required=True)
    app.state.setup_token = "test-setup-code"
    app.state.keys_dir = str(tmp_path / "keys")
    database = tmp_path / "accounts.db"
    app.state.database_path = str(database)
    store = ChatStore(database)
    memory = MemoryStore(database)
    app.dependency_overrides[get_store] = lambda: store
    app.dependency_overrides[get_memory_store] = lambda: memory
    app.dependency_overrides[get_gateway] = lambda: StubGateway()
    app.dependency_overrides[get_status_gateway] = lambda: ModelGateway(
        base_url="", api_key="", model=""
    )
    app.dependency_overrides[get_user_store] = lambda: UserStore(database)
    return app, store, memory, database


def client_for(app) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


@pytest.fixture(autouse=True)
def _isolated_pools(tmp_path, monkeypatch):
    from app.services import nexus_router

    monkeypatch.setattr(settings, "keys_path", str(tmp_path / "legacy-keys.json"))
    nexus_router._user_pools.clear()
    yield
    nexus_router._user_pools.clear()


@pytest.mark.anyio
async def test_a_new_hosted_request_without_a_session_is_refused(tmp_path) -> None:
    app, _, _, _ = build_hosted(tmp_path)

    async with client_for(app) as client:
        conversations = await client.get("/api/conversations")
        chat = await client.post("/api/chat", json={"message": "Hello"})
        keys = await client.get("/api/router/stats")
        model_lists = await client.get("/api/router/models")
        research = await client.post(
            "/api/research",
            json={"city": "Calgary", "niche": "roofing", "limit": 1},
        )
        outcomes = await client.get("/api/calls/outcomes")
        health = await client.get("/api/health")
        session = await client.get("/api/auth/session")

    assert conversations.status_code == 401
    assert chat.status_code == 401
    assert keys.status_code == 401
    assert model_lists.status_code == 401
    assert research.status_code == 401
    assert outcomes.status_code == 401
    assert health.status_code == 200
    assert session.status_code == 200
    assert session.json()["auth_required"] is True
    assert session.json()["setup_required"] is True
    assert session.json()["user"] is None
    assert session.json()["token"] is None


@pytest.mark.anyio
async def test_the_bearer_header_works_alone_and_wins_over_the_cookie(tmp_path) -> None:
    app, _, _, _ = build_hosted(tmp_path)

    async with client_for(app) as first:
        owner = await signup(first, "owner@example.com")
    async with client_for(app) as second:
        other = await signup(second, "other@example.com")

    owner_token = owner["token"]
    other_token = other["token"]
    assert owner_token and other_token and owner_token != other_token

    async with client_for(app) as bearer:
        response = await bearer.get(
            "/api/auth/me",
            headers={"Authorization": f"Bearer {owner_token}"},
        )
    assert response.status_code == 200
    assert response.json()["email"] == "owner@example.com"

    async with client_for(app) as both:
        both.cookies.set("nexus_session", other_token)
        response = await both.get(
            "/api/auth/me",
            headers={"Authorization": f"Bearer {owner_token}"},
        )
    assert response.status_code == 200
    assert response.json()["email"] == "owner@example.com"

    async with client_for(app) as cookie_only:
        cookie_only.cookies.set("nexus_session", other_token)
        response = await cookie_only.get("/api/auth/me")
    assert response.status_code == 200
    assert response.json()["email"] == "other@example.com"

    async with client_for(app) as anonymous:
        refused = await anonymous.get("/api/auth/me")
    assert refused.status_code == 401


@pytest.mark.anyio
async def test_sign_in_register_and_refresh_return_the_token_in_the_body(tmp_path) -> None:
    app, _, _, _ = build_hosted(tmp_path)

    async with client_for(app) as client:
        created = await client.post(
            "/api/auth/signup",
            json={
                "email": "sauda@example.com",
                "password": "a-good-password",
                "setup_token": "test-setup-code",
            },
        )
        signed = await client.post(
            "/api/auth/signin",
            json={"email": "sauda@example.com", "password": "a-good-password"},
        )
        refreshed_cookie = await client.get("/api/auth/session")

    assert created.status_code == 201
    assert created.json()["token"]
    assert "nexus_session=" in created.headers["set-cookie"]
    assert signed.status_code == 200
    assert signed.json()["token"] == created.json()["token"]
    assert refreshed_cookie.status_code == 200
    assert refreshed_cookie.json()["token"] == created.json()["token"]

    async with client_for(app) as bearer:
        headers = {"Authorization": f"Bearer {created.json()['token']}"}
        refreshed = await bearer.get("/api/auth/session", headers=headers)
        me = await bearer.get("/api/auth/me", headers=headers)
    assert refreshed.status_code == 200
    assert refreshed.json()["user"]["email"] == "sauda@example.com"
    assert refreshed.json()["token"] == created.json()["token"]
    assert me.status_code == 200
    assert "token" not in me.json()


@pytest.mark.anyio
async def test_signing_in_again_from_the_same_device_reuses_the_session_row(
    tmp_path,
) -> None:
    app, _, _, database = build_hosted(tmp_path)

    async with client_for(app) as client:
        created = await signup(client, "sauda@example.com")
        token = created["token"]

    # A fresh client has no cookie: the bearer header alone must reuse the row.
    async with client_for(app) as repeated:
        again = await repeated.post(
            "/api/auth/signin",
            json={"email": "sauda@example.com", "password": "a-good-password"},
            headers={"Authorization": f"Bearer {token}"},
        )

    assert again.status_code == 200
    assert again.json()["token"] == token
    with closing(sqlite3.connect(database)) as connection:
        total = connection.execute(
            "SELECT COUNT(*) FROM sessions WHERE user_id = ?",
            (created["user"]["id"],),
        ).fetchone()[0]
    assert total == 1

    # A different device with no token still gets its own session.
    async with client_for(app) as other:
        second = await other.post(
            "/api/auth/signin",
            json={"email": "sauda@example.com", "password": "a-good-password"},
        )
    assert second.json()["token"] != token
    with closing(sqlite3.connect(database)) as connection:
        total = connection.execute(
            "SELECT COUNT(*) FROM sessions WHERE user_id = ?",
            (created["user"]["id"],),
        ).fetchone()[0]
    assert total == 2


@pytest.mark.anyio
async def test_sign_out_clears_the_bearer_token_and_the_cookie(tmp_path) -> None:
    app, _, _, database = build_hosted(tmp_path)

    async with client_for(app) as first:
        created = await signup(first, "sauda@example.com")
    async with client_for(app) as second:
        signed = await signin(second, "sauda@example.com")

    token = created["token"]
    cookie_token = signed["token"]
    assert token != cookie_token

    async with client_for(app) as client:
        client.cookies.set("nexus_session", cookie_token)
        response = await client.post(
            "/api/auth/signout",
            headers={"Authorization": f"Bearer {token}"},
        )

    assert response.status_code == 200
    assert "nexus_session=" in response.headers["set-cookie"]
    store = UserStore(database)
    assert store.user_for_token(token) is None
    assert store.user_for_token(cookie_token) is None


@pytest.mark.anyio
async def test_local_mode_needs_no_sign_in(tmp_path) -> None:
    app = create_app([], auth_required=False)
    app.state.keys_dir = str(tmp_path / "keys")
    database = tmp_path / "local.db"
    app.dependency_overrides[get_store] = lambda: ChatStore(database)
    app.dependency_overrides[get_memory_store] = lambda: MemoryStore(database)
    app.dependency_overrides[get_gateway] = lambda: StubGateway()
    app.dependency_overrides[get_status_gateway] = lambda: ModelGateway(
        base_url="", api_key="", model=""
    )
    app.dependency_overrides[get_user_store] = lambda: UserStore(database)

    async with client_for(app) as client:
        session = await client.get("/api/auth/session")
        chat = await client.post("/api/chat", json={"message": "Hello locally"})
        renamed = await client.patch("/api/auth/me", json={"name": "Owner"})
        after = await client.get("/api/auth/session")

    assert session.json()["auth_required"] is False
    assert session.json()["local"] is True
    assert session.json()["user"]["id"] == LOCAL_USER_ID
    assert chat.status_code == 200
    assert chat.json()["source"] == "model"
    assert renamed.json()["display_name"] == "Owner"
    assert after.json()["user"]["display_name"] == "Owner"


@pytest.mark.anyio
async def test_first_account_claims_the_existing_local_data(tmp_path) -> None:
    app, store, memory, _ = build_hosted(tmp_path)
    existing = store.create_conversation("My existing chat")
    store.add_message(existing, "user", "This must survive")
    memory.remember("The old local memory.")

    async with client_for(app) as client:
        account = await signup(client, "first@example.com")
        conversations = await client.get("/api/conversations")
        memories = await client.get("/api/memories")
        session = await client.get("/api/auth/session")

    assert account["user"]["id"] == LOCAL_USER_ID
    assert conversations.json()[0]["id"] == existing
    assert memories.json()[0]["fact"] == "The old local memory."
    assert session.json()["user"]["email"] == "first@example.com"


@pytest.mark.anyio
async def test_people_cannot_read_each_others_chats_memories_or_reminders(tmp_path) -> None:
    app, store, memory, _ = build_hosted(tmp_path)

    async with client_for(app) as alice:
        await signup(alice, "alice@example.com")
        conversation = store.create_conversation("Alice only", user_id=LOCAL_USER_ID)
        store.add_message(
            conversation, "user", "Alice secret", user_id=LOCAL_USER_ID
        )
        memory.remember("Alice remembers this.", user_id=LOCAL_USER_ID)
        reminder = ReminderStore(store.path).add(
            conversation,
            "Alice reminder",
            datetime.now(timezone.utc) + timedelta(hours=2),
            "UTC",
            user_id=LOCAL_USER_ID,
        )
        memory_id = memory.all(user_id=LOCAL_USER_ID)[0]["id"]

        async with client_for(app) as bob:
            await signup(bob, "bob@example.com")
            alice_chat = await bob.get(f"/api/conversations/{conversation}")
            bob_list = await bob.get("/api/conversations")
            bob_memories = await bob.get("/api/memories")
            bob_reminders = await bob.get("/api/reminders")
            bob_cancel = await bob.delete(f"/api/reminders/{reminder['id']}")
            bob_forget = await bob.delete(f"/api/memories/{memory_id}")
            bob_post = await bob.post(
                "/api/chat",
                json={"message": "Can I join?", "conversation_id": conversation},
            )

    assert alice_chat.status_code == 404
    assert bob_list.json() == []
    assert bob_memories.json() == []
    assert bob_reminders.json() == []
    assert bob_cancel.status_code == 404
    assert bob_forget.status_code == 404
    assert bob_post.status_code == 404


@pytest.mark.anyio
async def test_keys_are_per_person_and_encrypted_at_rest(tmp_path) -> None:
    app, _, _, _ = build_hosted(tmp_path)
    alice_key = "gsk_alice_private_key_123456789"
    bob_key = "gsk_bob_private_key_123456789"

    async with client_for(app) as alice:
        await signup(alice, "alice@example.com")
        added = await alice.post(
            "/api/router/keys",
            json={"label": "Alice", "provider": "groq", "api_key": alice_key},
        )
        stats = await alice.get("/api/router/stats")
        assert added.status_code == 201
        assert alice_key not in added.text
        assert stats.json()["total_keys"] == 1

        with connect(app.state.database_path) as connection:
            row = connection.execute(
                "SELECT payload FROM provider_key_pools WHERE user_id = ?",
                (LOCAL_USER_ID,),
            ).fetchone()
        assert row is not None
        raw = bytes(row["payload"])
        assert raw.startswith(MAGIC)
        assert alice_key.encode() not in raw
        assert b"gsk_alice" not in raw
        assert not (Path(app.state.keys_dir) / f"{LOCAL_USER_ID}.json").exists()

        async with client_for(app) as bob:
            await signup(bob, "bob@example.com")
            bob_stats = await bob.get("/api/router/stats")
            bob_added = await bob.post(
                "/api/router/keys",
                json={"label": "Bob", "provider": "groq", "api_key": bob_key},
            )
            bob_stats_after = await bob.get("/api/router/stats")

    assert bob_stats.json()["total_keys"] == 0
    assert bob_stats.json()["keys"] == []
    assert bob_added.status_code == 201
    assert bob_stats_after.json()["total_keys"] == 1
    assert bob_stats_after.json()["keys"][0]["label"] == "Bob"


@pytest.mark.anyio
async def test_custom_providers_are_scoped_to_one_account(tmp_path) -> None:
    app, _, _, _ = build_hosted(tmp_path)

    async with client_for(app) as alice:
        await signup(alice, "alice-custom@example.com")
        created = await alice.post(
            "/api/router/custom-providers",
            json={
                "name": "Alice gateway",
                "base_url": "http://localhost:3001/v1",
                "api_key": "sk-alice-custom-123456789",
                "models": ["model-a"],
            },
        )
        alice_stats = await alice.get("/api/router/stats")

        async with client_for(app) as bob:
            await signup(bob, "bob-custom@example.com")
            bob_stats = await bob.get("/api/router/stats")

    assert created.status_code == 201
    assert alice_stats.json()["custom_providers"][0]["label"] == "Alice gateway"
    assert "sk-alice-custom-123456789" not in alice_stats.text
    assert bob_stats.json()["custom_providers"] == []


@pytest.mark.anyio
async def test_passwords_are_scrypt_hashes_and_sessions_survive_a_reload(tmp_path) -> None:
    app, _, _, database = build_hosted(tmp_path)

    async with client_for(app) as client:
        await signup(client, "hashed@example.com", "correct horse battery")
        with connect(database) as connection:
            row = connection.execute(
                "SELECT password_hash FROM users WHERE email = ?",
                ("hashed@example.com",),
            ).fetchone()
        assert row is not None
        assert row["password_hash"].startswith("scrypt$")
        assert "correct horse battery" not in row["password_hash"]
        assert verify_password("correct horse battery", row["password_hash"])
        assert not verify_password("wrong password", row["password_hash"])

        # A new client carrying the same cookie is the reload case.
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            cookies=client.cookies,
        ) as reloaded:
            session = await reloaded.get("/api/auth/session")
            conversations = await reloaded.get("/api/conversations")

    assert session.json()["user"]["email"] == "hashed@example.com"
    assert conversations.status_code == 200


@pytest.mark.anyio
async def test_sign_out_removes_the_session(tmp_path) -> None:
    app, _, _, _ = build_hosted(tmp_path)

    async with client_for(app) as client:
        await signup(client, "out@example.com")
        before = await client.get("/api/conversations")
        await client.post("/api/auth/signout")
        after = await client.get("/api/auth/session")
        refused = await client.get("/api/conversations")

    assert before.status_code == 200
    assert after.json()["user"] is None
    assert refused.status_code == 401


@pytest.mark.anyio
async def test_wrong_password_is_rejected(tmp_path) -> None:
    app, _, _, _ = build_hosted(tmp_path)

    async with client_for(app) as client:
        await signup(client, "right@example.com", "the-right-password")
        await client.post("/api/auth/signout")
        wrong = await client.post(
            "/api/auth/signin",
            json={"email": "right@example.com", "password": "the-wrong-password"},
        )

    assert wrong.status_code == 401


@pytest.mark.anyio
async def test_the_account_name_is_readable_and_editable(tmp_path) -> None:
    app, _, _, database = build_hosted(tmp_path)

    async with client_for(app) as owner:
        created = await signup(owner, "mohammedhilal.shahid@gmail.com")

    async with client_for(app) as other:
        second = await signup(other, "jane.doe@example.com")
        renamed = await other.patch("/api/auth/me", json={"name": "  Janet  "})
        session = await other.get("/api/auth/session")
        blank = await other.patch("/api/auth/me", json={"name": "   "})
        too_long = await other.patch("/api/auth/me", json={"name": "x" * 61})

    # The first account claims the local owner row, which the data fix names Hilal.
    assert created["user"]["id"] == LOCAL_USER_ID
    assert created["user"]["display_name"] == "Hilal"
    assert second["user"]["display_name"] == "Jane Doe"
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["display_name"] == "Janet"
    assert renamed.json()["email"] == "jane.doe@example.com"
    assert session.json()["user"]["display_name"] == "Janet"
    assert blank.status_code == 422
    assert too_long.status_code == 422
    assert UserStore(database).get_user(second["user"]["id"]).display_name == "Janet"


def test_an_older_database_gets_a_name_without_resetting_a_later_edit(tmp_path) -> None:
    database = tmp_path / "older.db"
    with closing(sqlite3.connect(database)) as connection:
        connection.executescript(
            "CREATE TABLE users ("
            " id TEXT PRIMARY KEY,"
            " email TEXT UNIQUE,"
            " password_hash TEXT,"
            " created_at TEXT NOT NULL"
            ");"
            "INSERT INTO users (id, email, password_hash, created_at) VALUES"
            " ('local-owner', 'mohammedhilal.shahid@gmail.com', NULL, '2026-01-01'),"
            " ('other', 'jane.doe@example.com', NULL, '2026-01-01');"
        )
        connection.commit()

    initialize(database)

    with connect(database) as connection:
        names = {
            row["id"]: row["name"]
            for row in connection.execute("SELECT id, name FROM users")
        }
        personalities = {
            row["id"]: row["personality"]
            for row in connection.execute("SELECT id, personality FROM users")
        }
    assert names == {"local-owner": "Hilal", "other": "Jane Doe"}
    assert personalities == {"local-owner": "", "other": ""}

    # A name and personality edited later must survive every later startup.
    store = UserStore(database)
    store.set_name("other", "Janet")
    store.set_personality("other", "You are Nova. You are terse.")
    initialize(database)
    with connect(database) as connection:
        names = {
            row["id"]: row["name"]
            for row in connection.execute("SELECT id, name FROM users")
        }
        personalities = {
            row["id"]: row["personality"]
            for row in connection.execute("SELECT id, personality FROM users")
        }
    assert names == {"local-owner": "Hilal", "other": "Janet"}
    assert personalities == {
        "local-owner": "",
        "other": "You are Nova. You are terse.",
    }


def test_a_plaintext_key_file_is_not_accepted_as_encrypted(tmp_path) -> None:
    codec = EncryptedKeyCodec(settings.secret_key)
    plaintext = json.dumps(
        {"mode": "fast", "last_provider": None, "keys": [{"api_key": "gsk_plain"}]}
    ).encode()

    with pytest.raises(KeyVaultError, match="not encrypted"):
        codec.decode(plaintext)


@pytest.mark.anyio
async def test_the_first_hosted_account_needs_the_server_setup_code(tmp_path) -> None:
    app, _, _, _ = build_hosted(tmp_path)

    async with client_for(app) as client:
        session = await client.get("/api/auth/session")
        wrong = await client.post(
            "/api/auth/signup",
            json={
                "email": "first@example.com",
                "password": "a-good-password",
                "setup_token": "wrong-code",
            },
        )
        missing = await client.post(
            "/api/auth/signup",
            json={"email": "first@example.com", "password": "a-good-password"},
        )
        accepted = await client.post(
            "/api/auth/signup",
            json={
                "email": "first@example.com",
                "password": "a-good-password",
                "setup_token": "test-setup-code",
            },
        )

    assert session.json()["setup_required"] is True
    assert wrong.status_code == 403
    assert missing.status_code == 403
    assert accepted.status_code == 201
    assert accepted.json()["setup_required"] is False


@pytest.mark.anyio
async def test_a_hosted_first_account_needs_no_setup_code_when_none_is_configured(
    tmp_path,
) -> None:
    app, _, _, database = build_hosted(tmp_path)
    app.state.setup_token = ""

    async with client_for(app) as client:
        session = await client.get("/api/auth/session")
        response = await client.post(
            "/api/auth/signup",
            json={"email": "first@example.com", "password": "a-good-password"},
        )

    assert session.json()["setup_required"] is False
    assert response.status_code == 201, response.text
    assert response.json()["user"]["email"] == "first@example.com"
    assert UserStore(database).count_registered() == 1


@pytest.mark.anyio
async def test_a_cross_site_write_is_refused_on_hosted(tmp_path) -> None:
    app = create_app(["https://app.example"], auth_required=True)
    app.state.keys_dir = str(tmp_path / "keys")
    database = tmp_path / "csrf.db"
    app.dependency_overrides[get_user_store] = lambda: UserStore(database)

    async with client_for(app) as client:
        evil = await client.post(
            "/api/auth/signout",
            headers={"Origin": "https://evil.example"},
        )
        allowed = await client.post(
            "/api/auth/signout",
            headers={"Origin": "https://app.example"},
        )

    assert evil.status_code == 403
    assert allowed.status_code == 200



@pytest.mark.anyio
async def test_the_guided_tour_is_saved_for_the_signed_in_account_only(
    tmp_path,
) -> None:
    app, _, _, _ = build_hosted(tmp_path)

    async with client_for(app) as first:
        owner = await signup(first, "owner@example.com")
    async with client_for(app) as second:
        other = await signup(second, "other@example.com")

    owner_token = owner["token"]
    other_token = other["token"]
    assert owner_token and other_token

    async with client_for(app) as owner_client:
        me = await owner_client.get(
            "/api/auth/me", headers={"Authorization": f"Bearer {owner_token}"}
        )
    assert me.status_code == 200
    assert me.json()["tour_status"] == "not_started"
    assert me.json()["tour_step"] == 0

    async with client_for(app) as owner_client:
        saved = await owner_client.post(
            "/api/auth/tour",
            json={"status": "in_progress", "step": 4},
            headers={"Authorization": f"Bearer {owner_token}"},
        )
    assert saved.status_code == 200, saved.text
    assert saved.json()["tour_status"] == "in_progress"
    assert saved.json()["tour_step"] == 4

    # The other account keeps its own place. The route never takes a user id.
    async with client_for(app) as other_client:
        other_me = await other_client.get(
            "/api/auth/me", headers={"Authorization": f"Bearer {other_token}"}
        )
    assert other_me.json()["tour_status"] == "not_started"
    assert other_me.json()["tour_step"] == 0

    async with client_for(app) as other_client:
        other_saved = await other_client.post(
            "/api/auth/tour",
            json={"status": "done", "step": 8},
            headers={"Authorization": f"Bearer {other_token}"},
        )
    assert other_saved.status_code == 200, other_saved.text

    async with client_for(app) as owner_client:
        after = await owner_client.get(
            "/api/auth/me", headers={"Authorization": f"Bearer {owner_token}"}
        )
    assert after.json()["tour_status"] == "in_progress"
    assert after.json()["tour_step"] == 4

    async with client_for(app) as anonymous:
        refused = await anonymous.post(
            "/api/auth/tour", json={"status": "done", "step": 8}
        )
    assert refused.status_code == 401

    async with client_for(app) as owner_client:
        bad_status = await owner_client.post(
            "/api/auth/tour",
            json={"status": "watched", "step": 2},
            headers={"Authorization": f"Bearer {owner_token}"},
        )
        bad_step = await owner_client.post(
            "/api/auth/tour",
            json={"status": "done", "step": -1},
            headers={"Authorization": f"Bearer {owner_token}"},
        )
    assert bad_status.status_code == 422
    assert bad_step.status_code == 422


def test_an_older_database_gains_the_tour_columns(tmp_path) -> None:
    database = tmp_path / "older-tour.db"
    with closing(sqlite3.connect(database)) as connection:
        connection.execute(
            "CREATE TABLE users ("
            " id TEXT PRIMARY KEY,"
            " email TEXT UNIQUE,"
            " password_hash TEXT,"
            " name TEXT,"
            " created_at TEXT NOT NULL"
            ")"
        )
        connection.execute(
            "INSERT INTO users (id, name, created_at)"
            " VALUES ('local-owner', 'Hilal', '2026-01-01')"
        )
        connection.commit()

    initialize(database)

    with closing(connect(database)) as connection:
        columns = {row[1] for row in connection.execute("PRAGMA table_info(users)")}
        row = connection.execute(
            "SELECT tour_status, tour_step FROM users WHERE id = 'local-owner'"
        ).fetchone()

    assert {"tour_status", "tour_step"} <= columns
    assert (row["tour_status"], row["tour_step"]) == ("not_started", 0)


@pytest.mark.anyio
async def test_sign_in_cookie_lasts_400_days_with_existing_flags(tmp_path) -> None:
    app, _, _, _ = build_hosted(tmp_path)
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="https://test"
    ) as client:
        created = await client.post(
            "/api/auth/signup",
            json={
                "email": "sauda@example.com",
                "password": "a-good-password",
                "setup_token": "test-setup-code",
            },
        )
        signed = await client.post(
            "/api/auth/signin",
            json={"email": "sauda@example.com", "password": "a-good-password"},
        )

    assert created.status_code == 201
    assert signed.status_code == 200
    header = signed.headers.get("set-cookie", "")
    lowered = header.lower()
    assert lowered.startswith(f"{SESSION_COOKIE}=")
    assert SESSION_COOKIE_MAX_AGE == 34560000
    assert "max-age=34560000" in lowered
    assert "httponly" in lowered
    assert "secure" in lowered
    assert "samesite=none" in lowered
    assert "path=/" in lowered


@pytest.mark.anyio
async def test_authenticated_request_and_session_check_renew_cookie_without_rotating(
    tmp_path,
) -> None:
    app, _, _, database = build_hosted(tmp_path)
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="https://test"
    ) as client:
        created = await client.post(
            "/api/auth/signup",
            json={
                "email": "sauda@example.com",
                "password": "a-good-password",
                "setup_token": "test-setup-code",
            },
        )
        token = created.json()["token"]
        # Simulate an older stored session that is close to its expiry.
        soon = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat(
            timespec="seconds"
        )
        with closing(sqlite3.connect(database)) as connection:
            connection.execute("UPDATE sessions SET expires_at = ?", (soon,))
            connection.commit()

        me = await client.get("/api/auth/me")
        session = await client.get("/api/auth/session")

    assert me.status_code == 200
    assert me.json()["email"] == "sauda@example.com"
    for response in (me, session):
        header = response.headers.get("set-cookie", "")
        lowered = header.lower()
        assert header.startswith(f"{SESSION_COOKIE}={token}")
        assert "max-age=34560000" in lowered
        assert "httponly" in lowered
        assert "secure" in lowered
        assert "samesite=none" in lowered
        assert "path=/" in lowered
    assert session.status_code == 200
    assert session.json()["token"] == token
    assert session.json()["user"]["email"] == "sauda@example.com"

    # The session id was not rotated and its stored expiry moved forward.
    with closing(sqlite3.connect(database)) as connection:
        rows = connection.execute("SELECT expires_at FROM sessions").fetchall()
    assert len(rows) == 1
    assert rows[0][0] > (
        datetime.now(timezone.utc) + timedelta(days=300)
    ).isoformat(timespec="seconds")

    # A bearer-only request also renews the cookie with the same token.
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="https://test"
    ) as bearer:
        renewed = await bearer.get(
            "/api/auth/me",
            headers={"Authorization": f"Bearer {token}"},
        )
    assert renewed.status_code == 200
    header = renewed.headers.get("set-cookie", "")
    assert header.startswith(f"{SESSION_COOKIE}={token}")
    assert "max-age=34560000" in header.lower()

    # The same session still validates after renewal.
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="https://test"
    ) as check:
        again = await check.get(
            "/api/auth/me", headers={"Authorization": f"Bearer {token}"}
        )
    assert again.status_code == 200
    assert again.json()["email"] == "sauda@example.com"
