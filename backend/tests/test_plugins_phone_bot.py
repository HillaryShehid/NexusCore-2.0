"""Plugins map to real abilities and switch off; phone bot uses the same memory."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.api.auth import AuthUser, get_current_user
from app.api.chat import get_gateway
from app.core.config import settings
from app.db import LOCAL_USER_ID
from app.main import create_app
from app.services.auth_store import UserStore
from app.services.chat_store import ChatStore
from app.services.memory_store import MemoryStore
from app.services.model_gateway import ModelReply
from app.services.phone_bot import PhoneBotStore, normalize_phone
from app.services.plugins import PluginStore


class FakeGateway:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    def reply(self, history, *, context=None, skip_examples=False, **kwargs):
        self.calls.append({"history": list(history), "context": context})
        return ModelReply(
            text=f"Reply {len(self.calls)} from memory.",
            source="model",
            routing={"provider": "test-provider", "model": "test-model"},
        )


def _client(tmp_path, monkeypatch, gateway=None):
    monkeypatch.setenv("NEXUS_BEST_SELF_GOALS", "0")
    monkeypatch.setenv("NEXUS_SWARM_SCHEDULER", "0")
    for key in ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_FROM_NUMBER"):
        monkeypatch.delenv(key, raising=False)
    # Webhooks fail closed without a signing token; set only the token here so
    # the SMS provider still reports "not connected" (account SID/from missing).
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "token-test")
    database = tmp_path / "plugins.db"
    app = create_app([], auth_required=False)
    app.state.setup_token = ""
    app.state.database_path = str(database)
    monkeypatch.setattr(settings, "database_path", str(database))
    UserStore(database)
    fake = gateway or FakeGateway()
    app.dependency_overrides[get_gateway] = lambda: fake
    app.dependency_overrides[get_current_user] = lambda: AuthUser(
        id=LOCAL_USER_ID, display_name="Hilal Shahid", is_admin=True, local=True
    )
    return app, database, fake


def _sms_headers(client: TestClient, form: dict) -> dict:
    from app.core.security import twilio_signature

    base = str(client.base_url).rstrip("/")
    return {"X-Twilio-Signature": twilio_signature(base + "/api/phone-bot/sms", form, "token-test")}


def test_plugin_catalog_toggle_blocks_real_skill_and_core_stays_on(tmp_path, monkeypatch) -> None:
    app, database, _fake = _client(tmp_path, monkeypatch)
    with TestClient(app) as client:
        listed = client.get("/api/plugins")
        assert listed.status_code == 200, listed.text
        data = listed.json()
        ids = {item["id"] for item in data["items"]}
        assert {"best_self", "study", "brand_kits", "builder", "phone_bot", "memory"} <= ids
        study = next(item for item in data["items"] if item["id"] == "study")
        assert study["enabled"] is True and study["abilities"]
        phone = next(item for item in data["items"] if item["id"] == "phone_bot")
        assert phone["status"]["ready"] is False
        assert "TWILIO_ACCOUNT_SID" in phone["status"]["missing"]

        blocked = client.patch("/api/plugins/memory", json={"enabled": False})
        assert blocked.status_code == 422
        assert PluginStore(database).is_enabled(LOCAL_USER_ID, "memory") is True

        off = client.patch("/api/plugins/study", json={"enabled": False})
        assert off.status_code == 200 and off.json()["enabled"] is False
        denied = client.post("/api/study/sessions", json={"material": "Python lists"})
        assert denied.status_code == 403
        assert "switched off" in denied.json()["detail"]
        # Turning it back on restores the real route (model is only reached after the gate).
        on = client.patch("/api/plugins/study", json={"enabled": True})
        assert on.status_code == 200 and on.json()["enabled"] is True
        assert client.patch("/api/plugins/not-real", json={"enabled": False}).status_code == 404


def test_phone_bot_uses_same_memory_and_saves_transcript(tmp_path, monkeypatch) -> None:
    app, database, fake = _client(tmp_path, monkeypatch)
    MemoryStore(database).remember("My bakery client is called Willow Cafe.", user_id=LOCAL_USER_ID)
    assert normalize_phone("(416) 555-0123") == "+4165550123"
    with TestClient(app) as client:
        status = client.get("/api/phone-bot/status").json()
        assert status["cloud_only"] is True
        assert "cannot see or control your phone screen" in status["limits"]
        assert status["sms"]["connected"] is False
        assert status["webhook_url"].endswith("/api/phone-bot/sms")

        linked = client.put("/api/phone-bot/link", json={"phone_number": "+1 416 555 0123"})
        assert linked.status_code == 200, linked.text
        assert linked.json()["linked_number"] == "+14165550123"

        # Real Twilio-style form post from the linked number.
        first = client.post(
            "/api/phone-bot/sms",
            data={"From": "+14165550123", "Body": "Who is my bakery client?"},
            headers=_sms_headers(client, {"From": "+14165550123", "Body": "Who is my bakery client?"}),
        )
        assert first.status_code == 200
        assert "Reply 1 from memory." in first.text
        call = fake.calls[0]
        assert "Willow Cafe" in call["context"]
        assert "cloud only" in call["context"].lower() or "cannot see or control" in call["context"].lower()
        assert call["history"][-1]["content"] == "Who is my bakery client?"

        second = client.post(
            "/api/phone-bot/sms",
            data={"From": "+14165550123", "Body": "And what did I ask?"},
            headers=_sms_headers(client, {"From": "+14165550123", "Body": "And what did I ask?"}),
        )
        assert "Reply 2 from memory." in second.text
        assert len(fake.calls[1]["history"]) >= 3
        assert any("Who is my bakery client?" in item["content"] for item in fake.calls[1]["history"])

        link = PhoneBotStore(database).get_link(LOCAL_USER_ID)
        assert link is not None and link["conversation_id"]
        history = ChatStore(database).history(link["conversation_id"])
        assert len(history) == 4
        assert any("Phone bot" == row["title"] for row in ChatStore(database).list_conversations(user_id=LOCAL_USER_ID))

        # An unknown number gets no reply and no model call.
        unknown = client.post("/api/phone-bot/sms", data={"From": "+15550009999", "Body": "Hello"}, headers=_sms_headers(client, {"From": "+15550009999", "Body": "Hello"}))
        assert unknown.status_code == 200 and "<Message>" not in unknown.text
        assert len(fake.calls) == 2

        # Switching the phone bot plugin off stops replies from the linked number.
        client.patch("/api/plugins/phone_bot", json={"enabled": False})
        off = client.post("/api/phone-bot/sms", data={"From": "+14165550123", "Body": "Still there?"}, headers=_sms_headers(client, {"From": "+14165550123", "Body": "Still there?"}))
        assert off.status_code == 200 and "<Message>" not in off.text
        assert len(fake.calls) == 2

        # A second account cannot steal the same phone number.
        app.dependency_overrides[get_current_user] = lambda: AuthUser(
            id="friend-account", display_name="Friend", is_admin=False
        )
        stolen = client.put("/api/phone-bot/link", json={"phone_number": "+14165550123"})
        assert stolen.status_code == 422


def test_phone_webhook_checks_twilio_signature_when_token_exists(tmp_path, monkeypatch) -> None:
    app, _database, _fake = _client(tmp_path, monkeypatch)
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "test-token")
    with TestClient(app) as client:
        client.put("/api/phone-bot/link", json={"phone_number": "+14165550123"})
        bad = client.post(
            "/api/phone-bot/sms",
            data={"From": "+14165550123", "Body": "Hello"},
            headers={"X-Twilio-Signature": "wrong"},
        )
        assert bad.status_code == 403
