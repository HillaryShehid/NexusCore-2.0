from datetime import datetime

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.chat import get_memory_store, get_store
from app.main import app
from app.services.briefing import compose_greeting, part_of_day
from app.services.chat_store import ChatStore
from app.services.memory_store import MemoryStore

MORNING = datetime(2026, 11, 21, 9, 0)


def test_parts_of_day_follow_the_clock() -> None:
    assert part_of_day(8) == "Good morning"
    assert part_of_day(13) == "Good afternoon"
    assert part_of_day(19) == "Good evening"
    assert part_of_day(2) == "Good morning"


def test_empty_state_still_says_something_honest() -> None:
    result = compose_greeting(now=MORNING)

    assert result.text.startswith("Good morning, Hilal.")
    assert "Nothing on the shelf yet" in result.text
    assert result.reason == "empty"


def test_greeting_recalls_where_the_last_conversation_stopped() -> None:
    result = compose_greeting(
        now=MORNING,
        last_conversation={"title": "Calgary roofers", "updated_at": "2026-11-21T07:30:00"},
    )

    assert "Calgary roofers" in result.text
    assert "earlier today" in result.text
    assert result.reason == "conversation"


def test_greeting_knows_how_old_the_last_conversation_is() -> None:
    yesterday = compose_greeting(
        now=MORNING,
        last_conversation={"title": "Pricing", "updated_at": "2026-11-20T18:00:00"},
    )
    older = compose_greeting(
        now=MORNING,
        last_conversation={"title": "Pricing", "updated_at": "2026-11-14T18:00:00"},
    )

    assert "Yesterday" in yesterday.text
    assert "7 days ago" in older.text


def test_greeting_names_what_it_remembers() -> None:
    result = compose_greeting(
        now=MORNING,
        memories=[{"fact": "Hilal runs True North Web."}],
        last_conversation={"title": "Calgary roofers", "updated_at": "2026-11-21T08:00:00"},
    )

    assert "1 thing" in result.text
    assert "“Hilal runs True North Web”" in result.text
    assert "Web.”." not in result.text
    assert result.reason == "conversation+memory"


def test_a_conversation_without_a_title_does_not_produce_a_dangling_sentence() -> None:
    result = compose_greeting(
        now=MORNING, last_conversation={"title": "   ", "updated_at": None}
    )

    assert result.reason == "empty"
    assert "“”" not in result.text


@pytest.mark.anyio
async def test_greeting_endpoint_reads_stored_state(tmp_path) -> None:
    store = ChatStore(tmp_path / "greeting.db")
    memories = MemoryStore(tmp_path / "greeting-memory.db")
    conversation_id = store.create_conversation(title="Calgary roofers")
    store.add_message(conversation_id, "user", "find me roofers")
    memories.remember("Hilal runs True North Web.")

    app.dependency_overrides[get_store] = lambda: store
    app.dependency_overrides[get_memory_store] = lambda: memories
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.get("/api/greeting")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    body = response.json()
    assert "Calgary roofers" in body["text"]
    assert "“Hilal runs True North Web”" in body["text"]
    assert body["reason"] == "conversation+memory"
