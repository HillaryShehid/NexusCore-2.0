from datetime import datetime, timedelta, timezone

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.chat import get_gateway, get_memory_store, get_store
from app.main import app
from app.services.chat_store import ChatStore
from app.services.memory_store import MemoryStore
from app.services.reminders import (
    ReminderStore,
    format_when,
    looks_like_reminder,
    parse_reminder,
    zone_for,
)

NOW = datetime(2026, 12, 13, 18, 0, tzinfo=timezone.utc)  # 11:00 AM in Edmonton
EDMONTON = "America/Edmonton"


def make_client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


class NeverCalledGateway:
    """A reminder must be a fixed local reply, never a model call."""

    def reply(self, *args, **kwargs):
        raise AssertionError("The reminder path called the model.")


@pytest.fixture(autouse=True)
def clear_overrides():
    yield
    app.dependency_overrides.clear()


def wire(tmp_path):
    database = tmp_path / "reminders-api.db"
    store = ChatStore(database)
    app.dependency_overrides[get_store] = lambda: store
    app.dependency_overrides[get_memory_store] = lambda: MemoryStore(database)
    app.dependency_overrides[get_gateway] = lambda: NeverCalledGateway()
    return store


def reminder_store_and_chat(tmp_path) -> tuple[ChatStore, ReminderStore, str]:
    database = tmp_path / "reminders.db"
    chat = ChatStore(database)
    conversation = chat.create_conversation("Reminder test")
    return chat, ReminderStore(database), conversation


def test_relative_reminder_uses_the_users_clock() -> None:
    parsed = parse_reminder(
        "remind me in 10 minutes to take the chicken out", NOW, EDMONTON
    )

    assert parsed is not None
    assert parsed.text == "take the chicken out"
    assert parsed.due_at == NOW + timedelta(minutes=10)
    assert parsed.timezone == EDMONTON
    zone = zone_for(EDMONTON)
    local_due = parsed.due_at.astimezone(zone)
    local_now = NOW.astimezone(zone)
    clock = local_due.strftime("%I:%M %p").lstrip("0")
    assert format_when(local_due, local_now) == f"today at {clock}"


def test_absolute_reminder_uses_pm_in_the_user_zone() -> None:
    parsed = parse_reminder("remind me at 3:42 pm to call Sam", NOW, EDMONTON)

    assert parsed is not None
    assert parsed.text == "call Sam"
    expected = datetime(2026, 12, 13, 15, 42, tzinfo=zone_for(EDMONTON))
    assert parsed.due_at == expected.astimezone(timezone.utc)


def test_tomorrow_reminder_is_the_next_local_day() -> None:
    parsed = parse_reminder(
        "remind me tomorrow at 9am to send the invoice", NOW, EDMONTON
    )

    assert parsed is not None
    expected = datetime(2026, 12, 14, 9, 0, tzinfo=zone_for(EDMONTON))
    assert parsed.due_at == expected.astimezone(timezone.utc)


def test_zoneinfo_handles_daylight_saving() -> None:
    summer_now = datetime(2026, 7, 13, 18, 0, tzinfo=timezone.utc)  # 12:00 PM MDT
    parsed = parse_reminder("remind me tomorrow at 9am to water plants", summer_now, EDMONTON)

    assert parsed is not None
    expected = datetime(2026, 7, 14, 9, 0, tzinfo=zone_for(EDMONTON))
    assert parsed.due_at == expected.astimezone(timezone.utc)


def test_the_same_local_time_in_two_zones_has_two_utc_times() -> None:
    text = "remind me tomorrow at 9am to check the oven"
    edmonton = parse_reminder(text, NOW, EDMONTON)
    tokyo = parse_reminder(text, NOW, "Asia/Tokyo")

    assert edmonton is not None and tokyo is not None
    expected_edmonton = datetime(2026, 12, 14, 9, 0, tzinfo=zone_for(EDMONTON))
    expected_tokyo = datetime(2026, 12, 15, 9, 0, tzinfo=zone_for("Asia/Tokyo"))
    assert edmonton.due_at == expected_edmonton.astimezone(timezone.utc)
    assert tokyo.due_at == expected_tokyo.astimezone(timezone.utc)
    assert edmonton.due_at != tokyo.due_at


def test_unparsed_and_invalid_inputs_are_clear() -> None:
    assert parse_reminder("remind me later to call the bank", NOW, EDMONTON) is None
    assert parse_reminder("remind me at 25pm to call", NOW, EDMONTON) is None
    assert looks_like_reminder("Please remind me in 5 minutes to stretch") is True
    assert looks_like_reminder("Hello Nexus") is False
    assert zone_for("Mars/Olympus").key == "UTC"


def test_a_reminder_fires_on_time_and_is_unread(tmp_path) -> None:
    chat, reminders, conversation = reminder_store_and_chat(tmp_path)
    saved = reminders.add(conversation, "take the chicken out", NOW, EDMONTON)

    fired = reminders.fire_due(NOW)

    assert len(fired) == 1
    assert fired[0]["id"] == saved["id"]
    assert fired[0]["late"] is False
    assert fired[0]["content"] == "Reminder: take the chicken out"
    stored = chat.get_conversation(conversation)
    message = stored["messages"][-1]
    assert message["role"] == "assistant"
    assert message["source"] == "reminder"
    assert message["unread"] is True
    assert message["reminder_due_at"] == saved["due_at"]
    assert reminders.list_pending() == []


def test_a_few_seconds_late_is_still_on_time(tmp_path) -> None:
    _, reminders, conversation = reminder_store_and_chat(tmp_path)
    reminders.add(conversation, "turn the oven off", NOW, EDMONTON)

    fired = reminders.fire_due(NOW + timedelta(seconds=5))

    assert len(fired) == 1
    assert fired[0]["late"] is False
    assert "late" not in fired[0]["content"].lower()


def test_a_thirty_second_delay_is_late(tmp_path) -> None:
    chat, reminders, conversation = reminder_store_and_chat(tmp_path)
    reminders.add(conversation, "turn the oven off", NOW, EDMONTON)

    fired = reminders.fire_due(NOW + timedelta(seconds=30))

    assert len(fired) == 1
    assert fired[0]["late"] is True
    assert "This reminder is late." in fired[0]["content"]
    assert chat.get_conversation(conversation)["messages"][-1]["unread"] is True


def test_a_reminder_that_missed_its_time_says_it_is_late(tmp_path) -> None:
    chat, reminders, conversation = reminder_store_and_chat(tmp_path)
    due = datetime(2026, 12, 13, 15, 42, tzinfo=zone_for(EDMONTON))
    reminders.add(conversation, "call the dentist", due, EDMONTON)

    fired = reminders.fire_due(due + timedelta(hours=2))

    assert len(fired) == 1
    assert fired[0]["late"] is True
    content = fired[0]["content"]
    assert "This reminder is late." in content
    assert "3:42 PM on December 13" in content
    stored = chat.get_conversation(conversation)
    assert stored["messages"][-1]["unread"] is True


def test_a_reminder_never_fires_twice(tmp_path) -> None:
    chat, reminders, conversation = reminder_store_and_chat(tmp_path)
    reminders.add(conversation, "lock the door", NOW, EDMONTON)

    first = reminders.fire_due(NOW)
    second = reminders.fire_due(NOW + timedelta(hours=1))

    assert len(first) == 1
    assert second == []
    messages = chat.get_conversation(conversation)["messages"]
    assert [message["source"] for message in messages].count("reminder") == 1


def test_cancel_prevents_a_reminder_from_firing(tmp_path) -> None:
    chat, reminders, conversation = reminder_store_and_chat(tmp_path)
    saved = reminders.add(conversation, "call the bank", NOW, EDMONTON)

    assert reminders.cancel(saved["id"]) is True
    assert reminders.fire_due(NOW + timedelta(hours=1)) == []
    assert chat.get_conversation(conversation)["messages"] == []
    assert reminders.list_pending() == []
    assert reminders.cancel(saved["id"]) is False


def test_a_reminder_survives_a_restart_and_fires_late(tmp_path) -> None:
    database = tmp_path / "restart-reminders.db"
    chat = ChatStore(database)
    conversation = chat.create_conversation("Restart")
    ReminderStore(database).add(conversation, "water the plants", NOW, EDMONTON)

    reopened = ReminderStore(database)
    fired = reopened.fire_due(NOW + timedelta(hours=3))

    assert len(fired) == 1
    assert fired[0]["late"] is True
    assert "water the plants" in fired[0]["content"]
    assert chat.get_conversation(conversation)["messages"][-1]["unread"] is True


def test_pending_reminders_are_listed_in_due_order(tmp_path) -> None:
    _, reminders, conversation = reminder_store_and_chat(tmp_path)
    later = reminders.add(conversation, "later", NOW + timedelta(hours=2), EDMONTON)
    sooner = reminders.add(conversation, "sooner", NOW + timedelta(hours=1), EDMONTON)

    assert [item["id"] for item in reminders.list_pending()] == [sooner["id"], later["id"]]


def test_mark_read_clears_the_unread_marker(tmp_path) -> None:
    chat, reminders, conversation = reminder_store_and_chat(tmp_path)
    reminders.add(conversation, "read me", NOW, EDMONTON)
    reminders.fire_due(NOW)

    assert chat.get_conversation(conversation)["messages"][-1]["unread"] is True
    assert chat.mark_read(conversation) == 1
    assert chat.get_conversation(conversation)["messages"][-1]["unread"] is False


@pytest.mark.anyio
async def test_chat_saves_a_reminder_without_calling_the_model(tmp_path) -> None:
    store = wire(tmp_path)

    async with make_client() as client:
        response = await client.post(
            "/api/chat",
            json={
                "message": "remind me in 10 minutes to take the chicken out",
                "timezone": EDMONTON,
            },
        )

    assert response.status_code == 200
    body = response.json()
    assert body["source"] == "reminder"
    assert body["reply"].startswith("Reminder saved for ")
    assert body["reply"].endswith(": take the chicken out")
    assert body["reminder"]["text"] == "take the chicken out"
    assert body["reminder"]["timezone"] == EDMONTON
    due = datetime.fromisoformat(body["reminder"]["due_at"])
    assert abs((due - datetime.now(timezone.utc)).total_seconds() - 600) < 30

    messages = store.get_conversation(body["conversation_id"])["messages"]
    assert [message["role"] for message in messages] == ["user", "assistant"]
    assert messages[-1]["source"] == "reminder"
    assert messages[-1]["reminder_due_at"] is None


@pytest.mark.anyio
async def test_unparsed_reminder_gets_help_text_and_saves_nothing(tmp_path) -> None:
    store = wire(tmp_path)

    async with make_client() as client:
        response = await client.post(
            "/api/chat",
            json={"message": "remind me later to call the bank", "timezone": EDMONTON},
        )
        reminders = await client.get("/api/reminders")

    assert response.status_code == 200
    body = response.json()
    assert body["source"] == "reminder"
    assert "remind me in 10 minutes" in body["reply"]
    assert body["reminder"] is None
    assert reminders.json() == []
    assert store.list_conversations()[0]["message_count"] == 2


@pytest.mark.anyio
async def test_reminders_can_be_listed_and_cancelled(tmp_path) -> None:
    wire(tmp_path)

    async with make_client() as client:
        created = await client.post(
            "/api/chat",
            json={
                "message": "remind me at 6pm to call Sam",
                "timezone": EDMONTON,
            },
        )
        listed = await client.get("/api/reminders")
        reminder_id = listed.json()[0]["id"]
        removed = await client.delete(f"/api/reminders/{reminder_id}")
        after = await client.get("/api/reminders")
        missing = await client.delete(f"/api/reminders/{reminder_id}")

    assert created.status_code == 200
    assert listed.json()[0]["text"] == "call Sam"
    assert removed.status_code == 204
    assert after.json() == []
    assert missing.status_code == 404


@pytest.mark.anyio
async def test_a_fired_reminder_is_unread_until_the_chat_is_opened(tmp_path) -> None:
    store = wire(tmp_path)

    async with make_client() as client:
        created = await client.post(
            "/api/chat",
            json={
                "message": "remind me in 1 minute to check the pot",
                "timezone": EDMONTON,
            },
        )
        conversation_id = created.json()["conversation_id"]
        ReminderStore(store.path).fire_due(datetime.now(timezone.utc) + timedelta(minutes=2))
        before = await client.get(f"/api/conversations/{conversation_id}")
        read = await client.post(f"/api/conversations/{conversation_id}/read")
        after = await client.get(f"/api/conversations/{conversation_id}")

    assert before.status_code == 200
    assert before.json()["messages"][-1]["source"] == "reminder"
    assert before.json()["messages"][-1]["unread"] is True
    assert before.json()["messages"][-1]["reminder_due_at"] is not None
    assert read.status_code == 204
    assert after.json()["messages"][-1]["unread"] is False
