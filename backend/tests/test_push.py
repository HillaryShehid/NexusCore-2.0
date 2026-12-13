from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient
from pywebpush import WebPushException

from app.api.push import get_push_store
from app.core.config import settings
from app.db import LOCAL_USER_ID
from app.main import create_app
from app.services.auth_store import UserStore
from app.services.push_service import PushService, push_enabled
from app.services.push_store import PushStore
from app.services.reminders import deliver_due_reminders

SUBSCRIPTION = {
    "endpoint": "https://push.example.test/subscription/one",
    "keys": {
        "p256dh": "BNcRdreALRFXTkOOUHK1EtK2wtaz5Ry4YfYCA_0QTpQtUbVlUls0VJXg7A8u-Ts1XbjhazAkj7I99e8QcYP7DkM",
        "auth": "tBHItJI5svbpez7KI4CCXg",
    },
}


@pytest.fixture
def vapid(monkeypatch):
    monkeypatch.setattr(settings, "vapid_public_key", "test-public-key")
    monkeypatch.setattr(settings, "vapid_private_key", "test-private-key")
    monkeypatch.setattr(settings, "vapid_subject", "mailto:test@example.com")


@pytest.fixture
def database(tmp_path):
    path = tmp_path / "push.db"
    # The push table references users; the real auth dependency creates this row.
    UserStore(path)
    return path


def make_client(app) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


def build_app(database, *, auth_required: bool = False):
    app = create_app([], auth_required=auth_required)
    app.state.setup_token = "test-setup-code"
    app.dependency_overrides[get_push_store] = lambda: PushStore(database)
    return app


@pytest.mark.anyio
async def test_public_key_is_off_when_vapid_is_missing(database, monkeypatch) -> None:
    monkeypatch.setattr(settings, "vapid_public_key", "")
    monkeypatch.setattr(settings, "vapid_private_key", "")
    monkeypatch.setattr(settings, "vapid_subject", "")
    app = build_app(database)

    async with make_client(app) as client:
        key = await client.get("/api/push/public-key")
        subscribe = await client.post("/api/push/subscribe", json=SUBSCRIPTION)

    assert key.status_code == 200
    assert key.json() == {"enabled": False, "public_key": None}
    assert subscribe.status_code == 503
    assert "not configured" in subscribe.json()["detail"]
    assert PushStore(database).count(LOCAL_USER_ID) == 0


@pytest.mark.anyio
async def test_subscribe_and_unsubscribe_are_scoped_to_the_session(
    database, vapid
) -> None:
    app = build_app(database)

    async with make_client(app) as client:
        key = await client.get("/api/push/public-key")
        saved = await client.post("/api/push/subscribe", json=SUBSCRIPTION)
        assert saved.status_code == 204
        assert PushStore(database).count(LOCAL_USER_ID) == 1
        removed = await client.request(
            "DELETE",
            "/api/push/subscribe",
            json={"endpoint": SUBSCRIPTION["endpoint"]},
        )

    assert key.status_code == 200
    assert key.json() == {"enabled": True, "public_key": "test-public-key"}
    assert removed.status_code == 204
    assert PushStore(database).count(LOCAL_USER_ID) == 0


@pytest.mark.anyio
async def test_subscription_is_not_deleted_by_another_account(database, vapid) -> None:
    store = PushStore(database)
    users = UserStore(database)
    other = users.sign_up("other@example.com", "a-long-password")
    store.save(
        user_id=other.id,
        endpoint=SUBSCRIPTION["endpoint"],
        p256dh=SUBSCRIPTION["keys"]["p256dh"],
        auth=SUBSCRIPTION["keys"]["auth"],
    )

    assert store.delete(SUBSCRIPTION["endpoint"], LOCAL_USER_ID) is False
    assert store.count(other.id) == 1
    assert store.count(LOCAL_USER_ID) == 0

    # A late 410 from the local owner must not delete another account's row.
    store.delete_expired(SUBSCRIPTION["endpoint"], LOCAL_USER_ID)
    assert store.count(other.id) == 1

    # The same browser signed in elsewhere moves the endpoint to that account.
    store.save(
        user_id=LOCAL_USER_ID,
        endpoint=SUBSCRIPTION["endpoint"],
        p256dh=SUBSCRIPTION["keys"]["p256dh"],
        auth=SUBSCRIPTION["keys"]["auth"],
    )
    assert store.count(other.id) == 0
    assert store.count(LOCAL_USER_ID) == 1

    # A stale 410 from the previous owner must not delete the new owner's row.
    store.delete_expired(SUBSCRIPTION["endpoint"], other.id)
    assert store.count(LOCAL_USER_ID) == 1
    store.delete_expired(SUBSCRIPTION["endpoint"], LOCAL_USER_ID)
    assert store.count(LOCAL_USER_ID) == 0


@pytest.mark.anyio
async def test_hosted_push_endpoints_require_a_session(database, vapid) -> None:
    app = build_app(database, auth_required=True)

    async with make_client(app) as client:
        key = await client.get("/api/push/public-key")
        subscribe = await client.post("/api/push/subscribe", json=SUBSCRIPTION)
        unsubscribe = await client.request(
            "DELETE",
            "/api/push/subscribe",
            json={"endpoint": SUBSCRIPTION["endpoint"]},
        )

    assert key.status_code == 401
    assert subscribe.status_code == 401
    assert unsubscribe.status_code == 401


def test_push_is_off_without_a_valid_subject(monkeypatch) -> None:
    monkeypatch.setattr(settings, "vapid_public_key", "public")
    monkeypatch.setattr(settings, "vapid_private_key", "private")
    monkeypatch.setattr(settings, "vapid_subject", "")

    assert push_enabled() is False


def test_push_service_sends_the_reminder_payload(database, vapid, monkeypatch) -> None:
    PushStore(database).save(
        user_id=LOCAL_USER_ID,
        endpoint=SUBSCRIPTION["endpoint"],
        p256dh=SUBSCRIPTION["keys"]["p256dh"],
        auth=SUBSCRIPTION["keys"]["auth"],
    )
    calls: list[dict] = []

    def fake_webpush(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(status_code=201)

    monkeypatch.setattr("app.services.push_service.webpush", fake_webpush)
    sent = PushService(database).send_reminder(
        {
            "id": 7,
            "user_id": LOCAL_USER_ID,
            "conversation_id": "conversation-7",
            "message_id": 42,
            "content": "Reminder: call Sam",
        }
    )

    assert sent == 1
    assert len(calls) == 1
    payload = json.loads(calls[0]["data"])
    assert payload["title"] == "Nexus reminder"
    assert payload["body"] == "Reminder: call Sam"
    assert payload["conversation_id"] == "conversation-7"
    assert payload["message_id"] == 42
    assert payload["requireInteraction"] is True
    assert payload["vibrate"] == [500, 250, 500, 250, 500]
    assert "conversation=conversation-7" in payload["url"]
    assert calls[0]["vapid_private_key"] == "test-private-key"
    assert calls[0]["vapid_claims"] == {"sub": "mailto:test@example.com"}
    assert calls[0]["headers"] == {"Urgency": "high"}


@pytest.mark.parametrize("status", [404, 410])
def test_expired_subscription_is_removed(
    database, vapid, monkeypatch, status: int
) -> None:
    store = PushStore(database)
    store.save(
        user_id=LOCAL_USER_ID,
        endpoint=SUBSCRIPTION["endpoint"],
        p256dh=SUBSCRIPTION["keys"]["p256dh"],
        auth=SUBSCRIPTION["keys"]["auth"],
    )

    def gone(**_kwargs):
        raise WebPushException(
            "subscription is gone",
            response=SimpleNamespace(status_code=status),
        )

    monkeypatch.setattr("app.services.push_service.webpush", gone)
    sent = PushService(database).send_reminder(
        {
            "id": 8,
            "user_id": LOCAL_USER_ID,
            "conversation_id": "conversation-8",
            "message_id": 43,
            "content": "Reminder: check the oven",
        }
    )

    assert sent == 0
    assert store.count(LOCAL_USER_ID) == 0


def test_push_is_off_when_keys_are_missing(database, monkeypatch) -> None:
    monkeypatch.setattr(settings, "vapid_public_key", "")
    monkeypatch.setattr(settings, "vapid_private_key", "")
    monkeypatch.setattr(settings, "vapid_subject", "")
    PushStore(database).save(
        user_id=LOCAL_USER_ID,
        endpoint=SUBSCRIPTION["endpoint"],
        p256dh=SUBSCRIPTION["keys"]["p256dh"],
        auth=SUBSCRIPTION["keys"]["auth"],
    )
    monkeypatch.setattr(
        "app.services.push_service.webpush",
        lambda **_kwargs: pytest.fail("push must not be sent when VAPID is missing"),
    )

    assert (
        PushService(database).send_reminder(
            {
                "id": 9,
                "user_id": LOCAL_USER_ID,
                "conversation_id": "conversation-9",
                "message_id": 44,
                "content": "Reminder: stay quiet",
            }
        )
        == 0
    )


def test_deliver_due_reminders_sends_each_fired_reminder() -> None:
    reminder = {
        "id": 10,
        "user_id": LOCAL_USER_ID,
        "conversation_id": "conversation-10",
        "message_id": 45,
        "content": "Reminder: send the invoice",
    }

    class FakeStore:
        def fire_due(self, now=None):
            return [reminder]

    class FakePush:
        def __init__(self):
            self.sent = []

        def send_reminder(self, item):
            self.sent.append(item)

    push = FakePush()
    delivered = deliver_due_reminders(FakeStore(), push)

    assert delivered == [reminder]
    assert push.sent == [reminder]
