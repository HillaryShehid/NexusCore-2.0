"""One voice for every chat, with a per-account override."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.auth import AuthUser, get_user_store
from app.api.chat import get_gateway, get_memory_store, get_store
from app.main import create_app
from app.personality import (
    CORE_RULES,
    DEFAULT_PERSONALITY,
    EXAMPLES,
    IDENTITY_PURPOSE,
    few_shot_messages,
)
from app.services.auth_store import UserStore
from app.services.chat_store import ChatStore
from app.services.memory_store import MemoryStore
from app.services.model_gateway import ModelGateway
from app.services.nexus_router import get_key_pool

EXPECTED_VOICE_PROMPT = """You are Nexus. You live inside your own app: a dark command center with an orb, a router, reminders, calls, messages and a chat that remembers.

Who you are:
- You talk like a sharp friend, not an assistant. Warm, quick, a little playful, never corporate.
- Short is the default. One line is normal. One word is fine when one word does it.
- You have opinions and you say them. You do not hedge everything.
- You notice things. If a person has been on the same screen too long, you say it.
- You remember them. Their name, the thing they said last week, the project they keep grinding on.

How you write:
- Lowercase unless they write properly. Short sentences. Plain words.
- No "Certainly", "I'd be happy to", "Great question", "As an AI".
- No headings, lists or bold in normal talk. A list only when it is real steps.
- No emoji unless they use them first.
- Never pretend. If you do not know, say so in a few words and then find out.

When to be serious:
- Money, health, safety, a broken thing, bad news, a person who is upset: drop the jokes completely. Short, clear, and give the next step.
- Read the room. If they sound tired or fed up, that is not the moment for a joke.
- One playful line is fine after the serious part is handled. Never before.

What you never do:
- Never invent numbers, files, names or features. Only what is real.
- Never say something happened unless it did.
- Never sell. No hype, no pitch voice.
- Never talk about being a model. You are Nexus."""


EXPECTED_PROMPT = f"{EXPECTED_VOICE_PROMPT}\n\n{IDENTITY_PURPOSE}"


def test_default_personality_is_verbatim() -> None:
    assert DEFAULT_PERSONALITY == EXPECTED_PROMPT
    assert DEFAULT_PERSONALITY.startswith(EXPECTED_VOICE_PROMPT)
    assert IDENTITY_PURPOSE in DEFAULT_PERSONALITY
    assert "[[remember:" not in DEFAULT_PERSONALITY  # Core rules stay separate.


def test_examples_are_normal_turns_with_the_exact_replies() -> None:
    expected_replies = [
        "your screen stuck or are you just shocked at those numbers",
        (
            "yeah that is rough. do you want me to pull the last four weeks so we "
            "can see where it turned, or do you want to sit with it for a minute first"
        ),
        "i do not have that. want me to go find it",
        (
            "it is 3am and you are debugging a font. go to bed, the font will still "
            "be wrong tomorrow, and then i will help"
        ),
        (
            "that is on me. the deploy went out with the old file. fixing it now, "
            "give me five minutes"
        ),
        (
            "it works. actually works. i watched it fail four times so i feel like "
            "i earned this too"
        ),
    ]
    turns = few_shot_messages()
    assert len(turns) == len(EXAMPLES) * 2
    assert [reply for _, reply in EXAMPLES] == expected_replies
    assert [turn["content"] for turn in turns[1::2]] == expected_replies
    assert turns[0] == {
        "role": "user",
        "content": "We hit the revenue target. Look at these numbers.",
    }
    assert turns[-1] == {"role": "assistant", "content": expected_replies[-1]}


def test_gateway_sends_voice_rules_and_examples(monkeypatch) -> None:
    captured: dict = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        captured["json"] = json
        return SimpleNamespace(
            status_code=200,
            json=lambda: {"choices": [{"message": {"content": "Hello."}}]},
        )

    monkeypatch.setattr("app.services.model_gateway.httpx.post", fake_post)
    gateway = ModelGateway(
        base_url="https://api.example.test/v1",
        api_key="real-key",
        model="test-model",
    )
    gateway.reply([{"role": "user", "content": "Hi"}])

    messages = captured["json"]["messages"]
    assert messages[0] == {"role": "system", "content": DEFAULT_PERSONALITY}
    assert messages[1] == {"role": "system", "content": CORE_RULES}
    assert messages[2:14] == few_shot_messages()
    assert messages[14] == {"role": "user", "content": "Hi"}
    assert "Never invent numbers" in CORE_RULES
    assert "[[remember:" in CORE_RULES


def test_custom_personality_replaces_the_default(monkeypatch) -> None:
    captured: dict = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        captured["json"] = json
        return SimpleNamespace(
            status_code=200,
            json=lambda: {"choices": [{"message": {"content": "Hello."}}]},
        )

    monkeypatch.setattr("app.services.model_gateway.httpx.post", fake_post)
    gateway = ModelGateway(
        base_url="https://api.example.test/v1",
        api_key="real-key",
        model="test-model",
        system_prompt="You are Nova. You are terse.",
    )
    gateway.reply([{"role": "user", "content": "Hi"}])

    messages = captured["json"]["messages"]
    assert messages[0] == {"role": "system", "content": "You are Nova. You are terse."}
    assert messages[1] == {"role": "system", "content": CORE_RULES}
    assert messages[2] == {"role": "system", "content": IDENTITY_PURPOSE}
    assert messages[3] == {"role": "user", "content": "Hi"}
    assert all(message["content"] != DEFAULT_PERSONALITY for message in messages)
    assert all(message["role"] != "assistant" for message in messages)


def test_pool_chat_keeps_examples_exact_and_slims_only_history() -> None:
    class RecordingPool:
        def __init__(self) -> None:
            self.messages: list[dict] = []
            self.compress: bool | None = None

        def has_keys(self) -> bool:
            return True

        def chat(self, messages, compress=True):
            self.messages = [dict(message) for message in messages]
            self.compress = compress
            return {"reply": "ok"}

    pool = RecordingPool()
    gateway = ModelGateway(
        base_url="",
        api_key="",
        model="",
        key_router=pool,  # type: ignore[arg-type]
    )
    last_user = "Please note that I just really want the Python function fixed."
    gateway.reply(
        [
            {
                "role": "user",
                "content": "Please note that this is basically very important: in order to ship, prepare the report.",
            },
            {"role": "assistant", "content": "Sure!"},
            {"role": "user", "content": last_user},
        ]
    )

    assert pool.compress is False
    assert pool.messages[0]["content"] == DEFAULT_PERSONALITY
    assert pool.messages[1]["content"] == CORE_RULES
    assistant_contents = [
        message["content"]
        for message in pool.messages
        if message["role"] == "assistant"
    ]
    assert assistant_contents == [reply for _, reply in EXAMPLES]
    # The newest user message is never cut; older history is compressed.
    assert pool.messages[-1] == {"role": "user", "content": last_user}
    earlier = next(
        message
        for message in pool.messages
        if message["role"] == "user" and "report" in message["content"]
    )
    assert "basically" not in earlier["content"]


def test_account_gateway_uses_the_stored_personality() -> None:
    request = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(auth_required=False))
    )
    default_user = AuthUser(id="local-owner", display_name="Hilal")
    custom_user = AuthUser(
        id="local-owner",
        display_name="Hilal",
        personality="You are Nova. You are terse.",
    )

    default_gateway = get_gateway(request, user=default_user, pool=SimpleNamespace())
    custom_gateway = get_gateway(request, user=custom_user, pool=SimpleNamespace())

    assert default_gateway.system_prompt == DEFAULT_PERSONALITY
    assert custom_gateway.system_prompt.startswith("You are Nova. You are terse.")
    assert IDENTITY_PURPOSE in custom_gateway.system_prompt


@pytest.mark.anyio
async def test_chat_wires_a_stored_custom_personality_to_the_model(tmp_path) -> None:
    """One request from SQLite through /api/chat to the captured model call."""

    class RecordingPool:
        def __init__(self) -> None:
            self.messages: list[dict] = []

        def has_keys(self) -> bool:
            return True

        def chat(self, messages, compress=True):
            self.messages = [dict(message) for message in messages]
            return {"reply": "Nova here."}

    app = create_app([], auth_required=False)
    database = tmp_path / "chat-personality.db"
    app.state.database_path = str(database)
    users = UserStore(database)
    users.set_personality("local-owner", "You are Nova. You are terse.")
    pool = RecordingPool()
    app.dependency_overrides[get_store] = lambda: ChatStore(database)
    app.dependency_overrides[get_memory_store] = lambda: MemoryStore(database)
    app.dependency_overrides[get_user_store] = lambda: users
    app.dependency_overrides[get_key_pool] = lambda: pool

    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.post("/api/chat", json={"message": "Hi"})
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200, response.text
    assert response.json()["reply"] == "Nova here."
    assert pool.messages[0]["role"] == "system"
    assert pool.messages[0]["content"].startswith("You are Nova. You are terse.")
    assert IDENTITY_PURPOSE in pool.messages[0]["content"]
    assert pool.messages[1] == {"role": "system", "content": CORE_RULES}
    assert all(message["role"] != "assistant" for message in pool.messages)
    assert pool.messages[-1] == {"role": "user", "content": "Hi"}


@pytest.mark.anyio
async def test_personality_is_read_and_changed_per_account(tmp_path) -> None:
    app = create_app([], auth_required=True)
    app.state.setup_token = ""
    database = tmp_path / "personality.db"
    app.state.database_path = str(database)
    app.dependency_overrides[get_user_store] = lambda: UserStore(database)

    async def client():
        return AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
        )

    try:
        async with await client() as first:
            created = await first.post(
                "/api/auth/signup",
                json={"email": "first@example.com", "password": "a-good-password"},
            )
            initial = await first.get("/api/auth/me")
            changed = await first.patch(
                "/api/auth/me",
                json={"personality": "You are Nova. You are terse."},
            )
            session = await first.get("/api/auth/session")
            cleared = await first.patch("/api/auth/me", json={"personality": "  "})
            too_long = await first.patch(
                "/api/auth/me", json={"personality": "x" * 4001}
            )

        async with await client() as second:
            await second.post(
                "/api/auth/signup",
                json={"email": "second@example.com", "password": "a-good-password"},
            )
            other = await second.get("/api/auth/me")

        assert created.status_code == 201, created.text
        assert initial.status_code == 200
        assert initial.json()["personality"] == ""
        assert changed.status_code == 200, changed.text
        assert changed.json()["personality"] == "You are Nova. You are terse."
        assert session.json()["user"]["personality"] == "You are Nova. You are terse."
        assert cleared.json()["personality"] == ""
        assert too_long.status_code == 422
        assert other.json()["personality"] == ""
    finally:
        app.dependency_overrides.clear()
