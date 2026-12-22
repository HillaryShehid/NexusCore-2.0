"""Private memory per person: scoping, secrets, correction, clear, switches."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.auth import get_user_store
from app.api.chat import get_gateway, get_memory_store, get_store
from app.api.status import get_status_gateway
from app.core.config import settings
from app.db import LOCAL_USER_ID, connect
from app.main import create_app
from app.services.auth_store import UserStore
from app.services.chat_store import ChatStore
from app.services.memory_store import (
    MEMORY_SECRET_MESSAGE,
    MemoryStore,
    SecretMemoryError,
    extract_facts,
    looks_like_memory_secret,
)
from app.services.model_gateway import ModelGateway, ModelReply


class RecordingGateway:
    def __init__(self, text: str = "Just a normal answer.") -> None:
        self.text = text
        self.contexts: list[str | None] = []

    def reply(self, history, *, context=None, image=None):
        self.contexts.append(context)
        return ModelReply(text=self.text, source="model")


def build_hosted(tmp_path: Path):
    app = create_app([], auth_required=True)
    app.state.setup_token = "test-setup-code"
    app.state.keys_dir = str(tmp_path / "keys")
    database = tmp_path / "private-memory.db"
    app.state.database_path = str(database)
    store = ChatStore(database)
    memory = MemoryStore(database)
    gateway = RecordingGateway()
    app.dependency_overrides[get_store] = lambda: store
    app.dependency_overrides[get_memory_store] = lambda: memory
    app.dependency_overrides[get_gateway] = lambda: gateway
    app.dependency_overrides[get_user_store] = lambda: UserStore(database)
    app.dependency_overrides[get_status_gateway] = lambda: ModelGateway(
        base_url="", api_key="", model=""
    )
    return app, database, memory, gateway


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
async def test_each_person_only_reads_and_recalls_their_own_memories(tmp_path) -> None:
    app, database, memory, gateway = build_hosted(tmp_path)
    async with client_for(app) as first:
        owner = await signup(first, "owner@example.com")
    async with client_for(app) as second:
        jane = await signup(second, "jane@example.com")

    owner_id = owner["user"]["id"]
    jane_id = jane["user"]["id"]
    memory.remember("My bakery is in Toronto.", owner_id)
    memory.remember("My bakery is in Ottawa.", jane_id)

    async with client_for(app) as jane_client:
        listed = await jane_client.get("/api/memories", headers=bearer(jane["token"]))
        asked = await jane_client.post(
            "/api/chat",
            headers=bearer(jane["token"]),
            json={"message": "Where is my bakery?"},
        )

    assert listed.status_code == 200
    facts = [row["fact"] for row in listed.json()]
    assert facts == ["My bakery is in Ottawa."]
    assert asked.status_code == 200
    context = gateway.contexts[-1] or ""
    assert "Ottawa" in context
    assert "Toronto" not in context

    async with client_for(app) as owner_client:
        owner_list = await owner_client.get("/api/memories", headers=bearer(owner["token"]))
        owner_chat = await owner_client.post(
            "/api/chat",
            headers=bearer(owner["token"]),
            json={"message": "Where is my bakery?"},
        )
    assert owner_list.json()[0]["fact"] == "My bakery is in Toronto."
    assert "Toronto" in (gateway.contexts[-1] or "")
    assert "Ottawa" not in (gateway.contexts[-1] or "")
    assert owner_chat.json()["routing"]["memory_used"] is True


def test_secret_facts_are_refused_and_plainly_named(tmp_path) -> None:
    store = MemoryStore(tmp_path / "memory.db")

    for fact in (
        "my api key is sk-" + "a" * 32,
        "my password is hunter2",
        "card number 4111 1111 1111 1111",
    ):
        assert looks_like_memory_secret(fact) is True
        with pytest.raises(SecretMemoryError) as caught:
            store.remember(fact)
        assert str(caught.value) == "Secrets are not kept in memory."
    assert store.count() == 0

    assert looks_like_memory_secret("My bakery is in Toronto.") is False


@pytest.mark.anyio
async def test_a_marked_secret_is_not_saved_and_the_reply_says_so(tmp_path) -> None:
    app, _, memory, gateway = build_hosted(tmp_path)
    gateway.text = "Noted. [[remember: my password is hunter2]]"
    async with client_for(app) as owner:
        session = await signup(owner, "owner@example.com")
        response = await owner.post(
            "/api/chat",
            headers=bearer(session["token"]),
            json={"message": "Remember my password is hunter2."},
        )
        listed = await owner.get("/api/memories", headers=bearer(session["token"]))

    assert response.status_code == 200
    body = response.json()
    assert MEMORY_SECRET_MESSAGE in body["reply"]
    assert "hunter2" not in body["reply"]
    assert listed.json() == []
    assert memory.count(session["user"]["id"]) == 0


@pytest.mark.anyio
async def test_a_pasted_key_is_refused_with_the_memory_line(tmp_path) -> None:
    app, _, memory, gateway = build_hosted(tmp_path)
    secret = "sk-" + "b" * 32
    async with client_for(app) as owner:
        session = await signup(owner, "owner@example.com")
        response = await owner.post(
            "/api/chat",
            headers=bearer(session["token"]),
            json={"message": f"Here is my key:\n{secret}"},
        )

    body = response.json()
    assert response.status_code == 200
    assert MEMORY_SECRET_MESSAGE in body["reply"]
    assert secret not in body["reply"]
    assert gateway.contexts == []
    assert memory.count(session["user"]["id"]) == 0


def test_a_person_can_correct_or_replace_their_own_fact(tmp_path) -> None:
    store = MemoryStore(tmp_path / "memory.db")
    first = store.remember("My bakery is in Toronto.", "owner")
    changed = store.remember("My bakery is in Ottawa.", "owner")
    other = store.remember("My bakery is in Toronto.", "jane")
    assert first is not None and changed is not None and other is not None

    assert first["id"] == changed["id"]
    assert store.count("owner") == 1
    assert store.all(user_id="owner")[0]["fact"] == "My bakery is in Ottawa."
    assert store.all(user_id="jane")[0]["fact"] == "My bakery is in Toronto."
    assert datetime.fromisoformat(changed["created_at"]).date() == datetime.now().date()

    store.remember("Call me Hilal.", "owner")
    store.remember("Call me Sam.", "owner")
    facts = [row["fact"] for row in store.all(user_id="owner")]
    assert "Call me Sam." in facts
    assert "Call me Hilal." not in facts


def test_extract_facts_keeps_one_sentence_per_fact() -> None:
    cleaned, facts = extract_facts(
        "Noted. [[remember: My bakery is in Toronto. The site is for a coffee shop.]]"
    )
    assert cleaned == "Noted."
    assert facts == ["My bakery is in Toronto.", "The site is for a coffee shop."]


@pytest.mark.anyio
async def test_clear_all_only_clears_the_person_who_asked(tmp_path) -> None:
    app, _, memory, gateway = build_hosted(tmp_path)
    async with client_for(app) as first:
        owner = await signup(first, "owner@example.com")
    async with client_for(app) as second:
        jane = await signup(second, "jane@example.com")

    owner_id = owner["user"]["id"]
    jane_id = jane["user"]["id"]
    memory.remember("My bakery is in Toronto.", owner_id)
    memory.remember("The site is for a coffee shop.", owner_id)
    memory.remember("My bakery is in Ottawa.", jane_id)

    async with client_for(app) as owner_client:
        cleared = await owner_client.delete(
            "/api/memories", headers=bearer(owner["token"])
        )
        listed = await owner_client.get("/api/memories", headers=bearer(owner["token"]))
    assert cleared.status_code == 204
    assert listed.json() == []
    assert memory.count(jane_id) == 1


@pytest.mark.anyio
async def test_memory_off_for_one_person_stops_their_store_and_context(tmp_path) -> None:
    app, _, memory, gateway = build_hosted(tmp_path)
    async with client_for(app) as first:
        owner = await signup(first, "owner@example.com")
    async with client_for(app) as second:
        jane = await signup(second, "jane@example.com")

    jane_id = jane["user"]["id"]
    memory.remember("My bakery is in Ottawa.", jane_id)
    gateway.text = "Noted. [[remember: Call me Sam.]]"
    async with client_for(app) as jane_client:
        off = await jane_client.put(
            "/api/memory/settings",
            headers=bearer(jane["token"]),
            json={"enabled": False},
        )
        asked = await jane_client.post(
            "/api/chat",
            headers=bearer(jane["token"]),
            json={"message": "Where is my bakery?"},
        )
        listed = await jane_client.get("/api/memories", headers=bearer(jane["token"]))

    assert off.status_code == 200
    assert off.json() == {
        "personal_enabled": False,
        "global_enabled": True,
        "enabled": False,
    }
    assert gateway.contexts[-1] is None
    assert asked.json()["routing"] is None
    assert [row["fact"] for row in listed.json()] == ["My bakery is in Ottawa."]
    assert memory.count(jane_id) == 1

    # The owner is unaffected by Jane's personal switch.
    async with client_for(app) as owner_client:
        owner_asked = await owner_client.post(
            "/api/chat",
            headers=bearer(owner["token"]),
            json={"message": "Hello there"},
        )
    assert owner_asked.status_code == 200
    assert memory.count(owner["user"]["id"]) == 1


@pytest.mark.anyio
async def test_task_size_gives_no_light_or_full_memory_context(tmp_path) -> None:
    app, _, memory, gateway = build_hosted(tmp_path)
    async with client_for(app) as owner:
        session = await signup(owner, "owner@example.com")
        token = session["token"]
        owner_id = session["user"]["id"]
        for fact in (
            "My bakery is in Toronto.",
            "My bakery sells coffee.",
            "The bakery opens at seven.",
            "The bakery has two ovens.",
            "My bakery website is live.",
        ):
            memory.remember(fact, owner_id)

        one_word = await owner.post(
            "/api/chat", headers=bearer(token), json={"message": "Bakery"}
        )
        normal = await owner.post(
            "/api/chat",
            headers=bearer(token),
            json={"message": "Please tell me about the bakery"},
        )
        full = await owner.post(
            "/api/chat",
            headers=bearer(token),
            json={"message": "What do you remember about my bakery?"},
        )

    assert one_word.json()["routing"] is None
    one_context = gateway.contexts[0]
    normal_context = gateway.contexts[1] or ""
    full_context = gateway.contexts[2] or ""
    assert one_context is None
    assert normal_context.count("\n- ") == 2
    assert full_context.count("\n- ") == 5
    assert normal.json()["routing"]["memory_used"] is True
    assert full.json()["routing"]["memory_used"] is True


@pytest.mark.anyio
async def test_owner_switch_stops_all_and_counts_are_labels_only(tmp_path) -> None:
    app, _, memory, gateway = build_hosted(tmp_path)
    async with client_for(app) as first:
        owner = await signup(first, "owner@example.com")
    async with client_for(app) as second:
        jane = await signup(second, "jane@example.com")

    owner_id = owner["user"]["id"]
    jane_id = jane["user"]["id"]
    memory.remember("Owner private bakery fact.", owner_id)
    memory.remember("Jane private bakery fact.", jane_id)
    memory.remember("Jane second fact.", jane_id)

    async with client_for(app) as jane_client:
        refused = await jane_client.get(
            "/api/admin/memory", headers=bearer(jane["token"])
        )
    assert refused.status_code == 403

    async with client_for(app) as owner_client:
        state = await owner_client.get(
            "/api/admin/memory", headers=bearer(owner["token"])
        )
        off = await owner_client.put(
            "/api/admin/memory",
            headers=bearer(owner["token"]),
            json={"enabled": False},
        )
    assert state.status_code == 200
    body = state.json()
    assert body["enabled"] is True
    people = {row["id"]: row for row in body["people"]}
    assert people[owner_id]["label"] == "Hilal"
    assert people[owner_id]["memories"] == 1
    assert people[jane_id]["memories"] == 2
    serialized = str(body)
    assert "private bakery fact" not in serialized
    assert people[jane_id]["label"] == "Jane"
    assert "jane@example.com" not in serialized

    assert off.json()["enabled"] is False
    gateway.text = "Noted. [[remember: Call me Sam.]]"
    async with client_for(app) as jane_client:
        asked = await jane_client.post(
            "/api/chat",
            headers=bearer(jane["token"]),
            json={"message": "Where is my bakery?"},
        )
    assert gateway.contexts[-1] is None
    assert asked.json()["routing"] is None
    assert memory.count(jane_id) == 2
    assert memory.count(owner_id) == 1


def test_owner_local_memory_stays_separate_from_other_ids(tmp_path) -> None:
    store = MemoryStore(tmp_path / "memory.db")
    store.remember("Local owner fact.", LOCAL_USER_ID)
    store.remember("Someone else fact.", "other-user")
    with connect(store.path) as connection:
        rows = connection.execute(
            "SELECT user_id, fact FROM memories ORDER BY user_id"
        ).fetchall()
    assert {(row["user_id"], row["fact"]) for row in rows} == {
        (LOCAL_USER_ID, "Local owner fact."),
        ("other-user", "Someone else fact."),
    }
