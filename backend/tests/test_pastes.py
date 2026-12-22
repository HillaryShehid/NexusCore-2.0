"""Focused tests for Paste bin and long chat pastes."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.auth import get_user_store
from app.api.chat import get_gateway, get_memory_store, get_store
from app.api.pastes import get_paste_store
from app.main import app as shared_app
from app.main import create_app
from app.services.auth_store import UserStore
from app.services.chat_store import ChatStore
from app.services.memory_store import MemoryStore
from app.services.model_gateway import ModelReply
from app.services.paste_store import (
    PASTE_SECRET_WARNING,
    PasteStore,
    SecretPasteWarning,
    looks_like_secret,
)

OWNER = "local-owner"


class StubGateway:
    """Stands in for the model so tests can inspect exactly what was sent."""

    def __init__(self) -> None:
        self.calls = 0
        self.seen_history: list[dict[str, str]] = []

    def reply(self, history, *, context=None, image=None):
        self.calls += 1
        self.seen_history = [dict(item) for item in history]
        return ModelReply(text="Stub reply.", source="model")


def _client(app) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


@pytest.fixture(autouse=True)
def clear_shared_overrides():
    yield
    shared_app.dependency_overrides.clear()


@pytest.mark.anyio
async def test_long_chat_paste_saves_full_text_and_shows_only_the_short_line(
    tmp_path,
) -> None:
    database = tmp_path / "long-paste.db"
    store = ChatStore(database)
    gateway = StubGateway()
    shared_app.dependency_overrides[get_store] = lambda: store
    shared_app.dependency_overrides[get_memory_store] = lambda: MemoryStore(database)
    shared_app.dependency_overrides[get_gateway] = lambda: gateway

    text = (
        "Harbor launch spec\n"
        + "\n".join(
            f"Step {index}: write the real section about shelves and coffee."
            for index in range(1, 80)
        )
        + "\nUNIQUE_END_MARKER_NEAR_TAIL"
    )
    assert len(text) > 2000

    async with _client(shared_app) as client:
        response = await client.post("/api/chat", json={"message": text})

    assert response.status_code == 200, response.text
    body = response.json()
    short_line = f"Pasted text ({len(text):,} characters) · open in Paste bin"
    assert body["user_content"] == short_line
    assert body["user_paste_id"]

    paste = PasteStore(database).get_paste(body["user_paste_id"], OWNER)
    assert paste is not None
    assert paste["title"] == "Harbor launch spec"
    assert paste["body"] == text
    assert paste["source"] == "chat"

    stored = store.get_conversation(body["conversation_id"], OWNER)
    assert stored is not None
    assert stored["messages"][0]["content"] == short_line
    assert stored["messages"][0]["paste_id"] == paste["id"]
    assert "UNIQUE_END_MARKER_NEAR_TAIL" not in stored["messages"][0]["content"]
    assert text not in stored["messages"][0]["content"]

    # Only the short summary reaches the model, never the full paste.
    assert gateway.calls == 1
    sent = gateway.seen_history[-1]["content"]
    assert "Harbor launch spec" in sent
    assert "Short summary" in sent
    assert "UNIQUE_END_MARKER_NEAR_TAIL" not in sent
    assert len(sent) < 1200


def test_search_finds_a_word_inside_text_and_returns_newest_first(tmp_path) -> None:
    database = tmp_path / "search.db"
    store = PasteStore(database)
    now = datetime.now(timezone.utc)
    first = store.create_paste(
        body="Harbor launch spec\nRemember the lemon shelf near the door.",
        note="Shop notes",
        created_at=(now - timedelta(hours=2)).isoformat(timespec="seconds"),
        user_id=OWNER,
    )
    second = store.create_paste(
        body="Tuesday checklist\nCall the printer.",
        note="Calls",
        created_at=(now - timedelta(hours=1)).isoformat(timespec="seconds"),
        user_id=OWNER,
    )

    found = store.list_pastes(OWNER, query="lemon")
    assert [item["id"] for item in found] == [first["id"]]
    assert store.list_pastes(OWNER, query="harbor lemon")[0]["id"] == first["id"]
    assert store.list_pastes(OWNER, query="not-in-any-paste") == []
    all_items = store.list_pastes(OWNER)
    assert [item["id"] for item in all_items] == [second["id"], first["id"]]


def test_delete_removes_only_that_owners_paste(tmp_path) -> None:
    database = tmp_path / "owner-delete.db"
    store = PasteStore(database)
    owner_paste = store.create_paste(body="Owner spec", user_id=OWNER)
    other_paste = store.create_paste(body="Other spec", user_id="other-user")

    assert store.delete_paste(owner_paste["id"], "other-user") is False
    assert store.get_paste(owner_paste["id"], OWNER) is not None
    assert store.delete_paste(other_paste["id"], "other-user") is True
    assert store.get_paste(other_paste["id"], "other-user") is None
    assert store.get_paste(owner_paste["id"], OWNER) is not None
    assert [item["id"] for item in store.list_pastes(OWNER)] == [owner_paste["id"]]
    assert store.list_pastes("other-user") == []


@pytest.mark.anyio
async def test_a_pasted_key_is_flagged_not_saved_and_not_sent_to_a_model(
    tmp_path,
) -> None:
    database = tmp_path / "secret-paste.db"
    store = ChatStore(database)
    gateway = StubGateway()
    shared_app.dependency_overrides[get_store] = lambda: store
    shared_app.dependency_overrides[get_memory_store] = lambda: MemoryStore(database)
    shared_app.dependency_overrides[get_gateway] = lambda: gateway
    secret = "sk-" + "a" * 32
    message = f"Here is my key for the API:\n{secret}"

    async with _client(shared_app) as client:
        response = await client.post("/api/chat", json={"message": message})

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["paste_warning"] == PASTE_SECRET_WARNING
    assert "key or password" in body["reply"]
    assert body["user_paste_id"] is None
    assert gateway.calls == 0
    assert gateway.seen_history == []
    assert PasteStore(database).list_pastes(OWNER) == []

    stored = store.get_conversation(body["conversation_id"], OWNER)
    assert stored is not None
    joined = " ".join(item["content"] or "" for item in stored["messages"])
    assert secret not in joined
    assert "flagged" in stored["messages"][0]["content"]


@pytest.mark.anyio
async def test_paste_api_create_search_rename_delete_and_refuse_secret(
    tmp_path,
) -> None:
    database = tmp_path / "paste-api.db"
    store = PasteStore(database)
    UserStore(database)
    app = create_app([], auth_required=False)
    app.state.keys_dir = str(tmp_path / "keys")
    app.dependency_overrides[get_paste_store] = lambda: store
    app.dependency_overrides[get_user_store] = lambda: UserStore(database)

    async with _client(app) as client:
        created = await client.post(
            "/api/pastes",
            json={
                "body": "Harbor spec\nKeep the shelves near the window.",
                "note": "First note",
            },
        )
        assert created.status_code == 201, created.text
        paste = created.json()
        assert paste["title"] == "Harbor spec"
        assert paste["note"] == "First note"

        renamed = await client.patch(
            f"/api/pastes/{paste['id']}",
            json={"title": "Harbor final", "note": "Renamed note"},
        )
        assert renamed.status_code == 200
        assert renamed.json()["title"] == "Harbor final"

        found = await client.get("/api/pastes", params={"q": "shelves"})
        assert found.status_code == 200
        assert [item["id"] for item in found.json()] == [paste["id"]]

        secret = await client.post(
            "/api/pastes",
            json={"body": "API key: sk-" + "b" * 32},
        )
        assert secret.status_code == 422
        assert "key or password" in secret.json()["detail"]
        assert len(store.list_pastes(OWNER)) == 1

        removed = await client.delete(f"/api/pastes/{paste['id']}")
        assert removed.status_code == 204
        assert (await client.get(f"/api/pastes/{paste['id']}")).status_code == 404
        assert store.list_pastes(OWNER) == []


def test_secret_detection_flags_keys_and_passwords_but_not_plain_words(tmp_path) -> None:
    assert looks_like_secret("sk-" + "a" * 32)
    assert looks_like_secret("password = hunter2!")
    assert looks_like_secret("api_key: my-secret-value")
    assert not looks_like_secret("Users can reset their password in settings.")
    assert not looks_like_secret("A guide to building a Harbor site with shelves.")

    store = PasteStore(tmp_path / "refuse.db")
    with pytest.raises(SecretPasteWarning, match="key or password"):
        store.create_paste(body="api_key=my-secret-value", user_id=OWNER)
    assert store.list_pastes(OWNER) == []
