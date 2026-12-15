"""Real clock injection, timezone resolution and timezone-aware reminders."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient

from app.api import chat as chat_api
from app.api.auth import get_user_store
from app.api.chat import get_gateway, get_memory_store, get_store
from app.main import create_app
from app.services.chat_store import ChatStore
from app.services.clock import (
    DEFAULT_TIMEZONE,
    clock_context,
    now_utc,
    plain_date_line,
    resolve_timezone,
)
from app.services.memory_store import MemoryStore
from app.services.model_gateway import ModelGateway
from app.services.reminders import parse_reminder
from app.services.auth_store import UserStore

FIXED_NOW = datetime(2026, 12, 15, 20, 5, tzinfo=timezone.utc)


class RecordingPool:
    def __init__(self, reply: str = "It is Tuesday.") -> None:
        self.reply_text = reply
        self.calls: list[dict] = []

    def has_keys(self) -> bool:
        return True

    def chat(self, messages, compress=True, tools=None):
        self.calls.append(
            {
                "messages": [dict(message) for message in messages],
                "compress": compress,
                "tools": tools,
            }
        )
        return {"reply": self.reply_text}


class RecordingGateway:
    def __init__(self) -> None:
        self.clock_contexts: list[str | None] = []

    def set_clock_context(self, value: str | None) -> None:
        self.clock_contexts.append(value)

    def reply(self, history, *, context=None, image=None):
        from app.services.model_gateway import ModelReply

        return ModelReply(text="Stub reply.", source="model")


def test_clock_context_states_real_date_time_and_timezone() -> None:
    text = clock_context(FIXED_NOW, "America/Toronto")

    assert "Tuesday, December 15, 2026" in text
    assert "3:05 PM" in text
    assert "America/Toronto" in text
    assert "EST" in text or "UTC-05:00" in text
    assert "Never guess" in text


def test_clock_context_crosses_midnight_in_the_user_timezone() -> None:
    text = clock_context(FIXED_NOW, "Asia/Tokyo")

    assert "Wednesday, December 16, 2026" in text
    assert "5:05 AM" in text
    assert "Asia/Tokyo" in text


def test_clock_context_changes_with_dst() -> None:
    summer = datetime(2026, 7, 13, 18, 0, tzinfo=timezone.utc)
    text = clock_context(summer, "America/Edmonton")

    assert "Monday, July 13, 2026" in text
    assert "12:00 PM" in text
    assert "MDT" in text or "UTC-06:00" in text


def test_resolve_timezone_prefers_request_then_account_then_default() -> None:
    assert resolve_timezone("America/Edmonton", "Asia/Tokyo").key == "America/Edmonton"
    assert resolve_timezone("Mars/Olympus", "Asia/Tokyo").key == "Asia/Tokyo"
    assert resolve_timezone(None, "not-a-zone").key == DEFAULT_TIMEZONE
    assert resolve_timezone("", "  ").key == "America/Toronto"


def test_model_gateway_injects_the_clock_note_into_the_model_messages() -> None:
    pool = RecordingPool()
    gateway = ModelGateway(
        base_url="",
        api_key="",
        model="",
        key_router=pool,
        clock_context=clock_context(FIXED_NOW, "America/Toronto"),
    )
    gateway.reply([{"role": "user", "content": "What day is it?"}])

    contents = [message["content"] for message in pool.calls[0]["messages"]]
    assert any("Tuesday, December 15, 2026" in content for content in contents)
    assert any("America/Toronto" in content for content in contents)


def test_model_gateway_without_clock_keeps_the_existing_message_layout() -> None:
    pool = RecordingPool()
    gateway = ModelGateway(base_url="", api_key="", model="", key_router=pool)
    gateway.reply([{"role": "user", "content": "Hi"}])

    contents = [message["content"] for message in pool.calls[0]["messages"]]
    assert not any("Current date and time from the real server clock" in c for c in contents)


@pytest.mark.anyio
async def test_chat_request_injects_real_clock_with_account_timezone(tmp_path, monkeypatch) -> None:
    app = create_app([], auth_required=False)
    database = tmp_path / "clock.db"
    app.state.database_path = str(database)
    users = UserStore(database)
    users.set_timezone("local-owner", "Asia/Tokyo")
    store = ChatStore(database)
    pool = RecordingPool()
    app.dependency_overrides[get_store] = lambda: store
    app.dependency_overrides[get_memory_store] = lambda: MemoryStore(database)
    app.dependency_overrides[get_user_store] = lambda: users
    app.dependency_overrides[chat_api.get_key_pool] = lambda: pool
    monkeypatch.setattr(chat_api, "now_utc", lambda: FIXED_NOW)

    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.post(
                "/api/chat", json={"message": "What is today's date?"}
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200, response.text
    contents = [message["content"] for message in pool.calls[0]["messages"]]
    clock_messages = [
        content
        for content in contents
        if "Current date and time from the real server clock" in content
    ]
    assert len(clock_messages) == 1
    assert "Wednesday, December 16, 2026" in clock_messages[0]
    assert "5:05 AM" in clock_messages[0]
    assert "Asia/Tokyo" in clock_messages[0]


@pytest.mark.anyio
async def test_chat_request_timezone_override_and_default_reach_the_clock(
    tmp_path, monkeypatch
) -> None:
    app = create_app([], auth_required=False)
    database = tmp_path / "clock-override.db"
    app.state.database_path = str(database)
    users = UserStore(database)
    store = ChatStore(database)
    pool = RecordingPool()
    app.dependency_overrides[get_store] = lambda: store
    app.dependency_overrides[get_memory_store] = lambda: MemoryStore(database)
    app.dependency_overrides[get_user_store] = lambda: users
    app.dependency_overrides[chat_api.get_key_pool] = lambda: pool
    monkeypatch.setattr(chat_api, "now_utc", lambda: FIXED_NOW)

    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            first = await client.post("/api/chat", json={"message": "What time is it?"})
            second = await client.post(
                "/api/chat",
                json={"message": "What time is it?", "timezone": "America/Los_Angeles"},
            )
    finally:
        app.dependency_overrides.clear()

    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    first_clock = next(
        message["content"]
        for message in pool.calls[0]["messages"]
        if "Current date and time" in message["content"]
    )
    second_clock = next(
        message["content"]
        for message in pool.calls[1]["messages"]
        if "Current date and time" in message["content"]
    )
    assert "Tuesday, December 15, 2026" in first_clock
    assert "3:05 PM" in first_clock
    assert "America/Toronto" in first_clock
    assert "12:05 PM" in second_clock
    assert "America/Los_Angeles" in second_clock


@pytest.mark.anyio
async def test_get_gateway_always_carries_a_clock_note() -> None:
    request = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(auth_required=False))
    )
    from app.api.auth import AuthUser

    user = AuthUser(id="local-owner", display_name="Hilal", timezone="Europe/London")
    gateway = get_gateway(request, user=user, pool=SimpleNamespace())
    assert gateway.clock_context is not None
    assert "Europe/London" in gateway.clock_context
    assert "Current date and time" in gateway.clock_context


@pytest.mark.anyio
async def test_account_timezone_defaults_and_can_be_changed(tmp_path) -> None:
    app = create_app([], auth_required=False)
    database = tmp_path / "account-timezone.db"
    app.state.database_path = str(database)
    users = UserStore(database)
    app.dependency_overrides[get_user_store] = lambda: users

    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            initial = await client.get("/api/auth/me")
            changed = await client.patch(
                "/api/auth/me", json={"timezone": "Europe/London"}
            )
            session = await client.get("/api/auth/session")
            after = await client.get("/api/auth/me")
            invalid = await client.patch(
                "/api/auth/me", json={"timezone": "Mars/Olympus"}
            )
            empty = await client.patch("/api/auth/me", json={})
    finally:
        app.dependency_overrides.clear()

    assert initial.status_code == 200
    assert initial.json()["timezone"] == "America/Toronto"
    assert changed.status_code == 200, changed.text
    assert changed.json()["timezone"] == "Europe/London"
    assert session.json()["user"]["timezone"] == "Europe/London"
    assert after.json()["timezone"] == "Europe/London"
    assert invalid.status_code == 422
    assert empty.status_code == 422


@pytest.mark.anyio
async def test_reminder_uses_the_account_timezone_when_no_override_is_sent(
    tmp_path, monkeypatch
) -> None:
    app = create_app([], auth_required=False)
    database = tmp_path / "reminder-zone.db"
    app.state.database_path = str(database)
    users = UserStore(database)
    store = ChatStore(database)
    app.dependency_overrides[get_store] = lambda: store
    app.dependency_overrides[get_memory_store] = lambda: MemoryStore(database)
    app.dependency_overrides[get_user_store] = lambda: users
    app.dependency_overrides[get_gateway] = lambda: RecordingGateway()
    monkeypatch.setattr(chat_api, "now_utc", lambda: FIXED_NOW)

    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.post(
                "/api/chat",
                json={"message": "remind me tomorrow at 3 to send the invoice"},
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200, response.text
    reminder = response.json()["reminder"]
    assert reminder is not None
    assert reminder["timezone"] == "America/Toronto"
    due = datetime.fromisoformat(reminder["due_at"])
    # 3pm in Toronto on Dec 16 is 20:00 UTC (EST, UTC-5).
    assert due == datetime(2026, 12, 16, 20, 0, tzinfo=timezone.utc)


def test_relative_reminder_words_use_the_real_local_clock() -> None:
    # Tuesday, December 15, 2026 at 10:00 AM in Toronto.
    now = datetime(2026, 12, 15, 15, 0, tzinfo=timezone.utc)

    tomorrow_three = parse_reminder(
        "remind me tomorrow at 3 to send the invoice", now, "America/Toronto"
    )
    assert tomorrow_three is not None
    assert tomorrow_three.due_at == datetime(
        2026, 12, 16, 20, 0, tzinfo=timezone.utc
    )
    assert tomorrow_three.timezone == "America/Toronto"

    next_friday = parse_reminder(
        "remind me next friday at 10am to call Sam", now, "America/Toronto"
    )
    assert next_friday is not None
    assert next_friday.due_at == datetime(
        2026, 12, 18, 15, 0, tzinfo=timezone.utc
    )

    today_three = parse_reminder(
        "remind me today at 3 to take the chicken out", now, "America/Toronto"
    )
    assert today_three is not None
    assert today_three.due_at == datetime(
        2026, 12, 15, 20, 0, tzinfo=timezone.utc
    )

    bare_three = parse_reminder(
        "remind me at 3 to take the chicken out", now, "America/Toronto"
    )
    assert bare_three is not None
    assert bare_three.due_at == datetime(2026, 12, 15, 20, 0, tzinfo=timezone.utc)

    # At 15:00 UTC it is already Wednesday in Tokyo, so tomorrow is Dec 17:
    # 3pm JST is 06:00 UTC, not 20:00 UTC.
    tokyo = parse_reminder(
        "remind me tomorrow at 3 to send the invoice", now, "Asia/Tokyo"
    )
    assert tokyo is not None
    assert tokyo.due_at == datetime(2026, 12, 17, 6, 0, tzinfo=timezone.utc)


def test_parse_reminder_rejects_a_past_today_time() -> None:
    # 5:00 PM in Toronto.
    now = datetime(2026, 12, 15, 22, 0, tzinfo=timezone.utc)
    assert parse_reminder(
        "remind me today at 3 to call Sam", now, "America/Toronto"
    ) is None


def test_real_clock_is_timezone_aware_and_moves() -> None:
    before = now_utc()
    assert before.tzinfo is timezone.utc
    assert abs((datetime.now(timezone.utc) - before).total_seconds()) < 2
    assert before + timedelta(seconds=1) > before


def test_plain_date_line_is_plain_readable_local_time() -> None:
    line = plain_date_line(FIXED_NOW, "America/Toronto")
    assert line.startswith("Tuesday, December 15, 2026 · 3:05 PM")
    assert line.endswith("America/Toronto")


@pytest.mark.anyio
async def test_clock_endpoint_returns_server_time_in_account_timezone(
    tmp_path, monkeypatch
) -> None:
    app = create_app([], auth_required=False)
    database = tmp_path / "clock-endpoint.db"
    app.state.database_path = str(database)
    users = UserStore(database)
    users.set_timezone("local-owner", "Asia/Tokyo")
    app.dependency_overrides[get_user_store] = lambda: users
    monkeypatch.setattr(chat_api, "now_utc", lambda: FIXED_NOW)

    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.get("/api/clock")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["timezone"] == "Asia/Tokyo"
    assert body["now"] == FIXED_NOW.isoformat(timespec="seconds")
    assert body["date_line"].startswith("Wednesday, December 16, 2026 · 5:05 AM")
    assert body["date_line"].endswith("Asia/Tokyo")
