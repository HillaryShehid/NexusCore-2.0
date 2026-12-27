"""AI voice receptionist: not-connected state, booking save and handoff rules."""

from __future__ import annotations

from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.auth import get_user_store
from app.api.client_addons import get_client_addons_store
from app.main import create_app
from app.services import telephony, voice_tts
from app.services.auth_store import UserStore
from app.services.client_addons_store import ClientAddonsStore

VOICE_ENV = (
    *telephony.TWILIO_ENV,
    *telephony.TELNYX_ENV,
    "NEXUS_VOICE_PROVIDER",
    "NEXUS_VOICE_TTS",
    "OMNIVOICE_URL",
    "OMNIVOICE_API_KEY",
    "ELEVENLABS_API_KEY",
    "ELEVENLABS_VOICE_ID",
    "NEXUS_EDGE_TTS_VOICE",
)


def clear_voice_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in VOICE_ENV:
        monkeypatch.delenv(name, raising=False)


def connect_twilio(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TWILIO_ACCOUNT_SID", "AC-test")
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "token-test")
    monkeypatch.setenv("TWILIO_FROM_NUMBER", "+19025550100")
    monkeypatch.setenv("NEXUS_PUBLIC_BACKEND_URL", "https://nexus.example")


def build_app(tmp_path: Path):
    app = create_app([], auth_required=True)
    app.state.setup_token = "setup-code"
    app.state.keys_dir = str(tmp_path / "keys")
    database = tmp_path / f"voice-{len(list(tmp_path.glob('*.db')))}.db"
    app.state.database_path = str(database)
    store = ClientAddonsStore(database)
    users = UserStore(database)
    app.dependency_overrides[get_client_addons_store] = lambda: store
    app.dependency_overrides[get_user_store] = lambda: users
    return app, store


def client_for(app) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def signup(client: AsyncClient, email: str) -> dict:
    response = await client.post(
        "/api/auth/signup",
        json={
            "email": email,
            "password": "a-good-password",
            "setup_token": "setup-code",
        },
    )
    assert response.status_code == 201, response.text
    return {"Authorization": f"Bearer {response.json()['token']}"}


async def make_client(client: AsyncClient, headers: dict) -> dict:
    response = await client.post(
        "/api/client-addons/clients",
        headers=headers,
        json={
            "name": "Willow Cafe",
            "phone": "+19025550100",
            "booking_slots": "Mon 10:00\nTue 14:00",
            "site_info": "Willow Cafe serves fresh coffee and pastries on King Street. Open daily from 8 to 4.",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


async def enable_receptionist(
    client: AsyncClient, headers: dict, client_id: str, **extra
) -> dict:
    payload = {
        "enabled": True,
        "greeting": "Thank you for calling Willow Cafe. How can I help?",
        "booking_rules": "Book only open slots. Hand off urgent calls to a person.",
        **extra,
    }
    response = await client.put(
        f"/api/client-addons/voice/clients/{client_id}", headers=headers, json=payload
    )
    assert response.status_code == 200, response.text
    return response.json()


def twilio_form(call_sid: str, **extra) -> dict:
    return {
        "CallSid": call_sid,
        "From": "+19025550111",
        "To": "+19025550100",
        "CallStatus": "ringing",
        **extra,
    }


async def signed_post(client: AsyncClient, path: str, form: dict, *, token: str = "token-test"):
    """POST a Twilio form with a real signature for the test host."""
    from app.core.security import twilio_signature

    base = str(client.base_url).rstrip("/")
    headers = {"X-Twilio-Signature": twilio_signature(base + path, form, token)}
    return await client.post(path, data=form, headers=headers)


@pytest.mark.anyio
async def test_voice_adapter_not_connected_state(tmp_path, monkeypatch) -> None:
    clear_voice_env(monkeypatch)
    app, store = build_app(tmp_path)
    async with client_for(app) as owner:
        headers = await signup(owner, "owner@example.com")
        business = await make_client(owner, headers)
        overview = await owner.get("/api/client-addons/voice", headers=headers)
        assert overview.status_code == 200, overview.text
        assert overview.headers["cache-control"] == "no-store"
        body = overview.json()
        telephony_state = body["telephony"]
        assert telephony_state["connected"] is False
        assert telephony_state["label"] == "Not connected yet"
        assert "not connected yet" in telephony_state["message"].lower()
        assert telephony_state["required_env"] == [
            "TWILIO_ACCOUNT_SID",
            "TWILIO_AUTH_TOKEN",
            "TWILIO_FROM_NUMBER",
            "NEXUS_PUBLIC_BACKEND_URL",
        ]
        assert telephony_state["alternate"]["required_env"] == list(telephony.TELNYX_ENV)
        voice = body["voice"]
        assert voice["provider"] == "edge"
        assert "free" in voice["label"].lower()
        assert "edge-tts" in voice["message"]
        assert body["settings"][0]["client_id"] == business["id"]
        assert body["settings"][0]["enabled"] is False
        assert body["calls"] == []

        refused = await signed_post(owner, f"/addons/voice/{business['widget_key']}/incoming", twilio_form("CA-not-connected"))
        assert refused.status_code == 503
        assert "not connected yet" in refused.json()["detail"].lower()
        assert store.list_calls("local-owner") == []


def test_voice_tts_swap_defaults_to_free_provider(monkeypatch) -> None:
    clear_voice_env(monkeypatch)
    state = voice_tts.voice_state()
    assert state["provider"] == "edge"
    assert "free" in state["label"].lower()
    monkeypatch.setenv("NEXUS_VOICE_TTS", "omnivoice")
    state = voice_tts.voice_state()
    assert state["state"] == "not_set"
    assert state["available"] is False
    assert "edge-tts" in state["fallback"].lower()
    monkeypatch.setenv("NEXUS_VOICE_TTS", "elevenlabs")
    assert voice_tts.voice_state()["available"] is False
    monkeypatch.setenv("NEXUS_VOICE_TTS", "provider")
    assert voice_tts.voice_state()["available"] is True


@pytest.mark.anyio
async def test_voice_booking_saves_real_appointment(tmp_path, monkeypatch) -> None:
    clear_voice_env(monkeypatch)
    connect_twilio(monkeypatch)
    app, store = build_app(tmp_path)
    async with client_for(app) as owner:
        headers = await signup(owner, "owner@example.com")
        business = await make_client(owner, headers)
        await enable_receptionist(owner, headers, business["id"])
        key = business["widget_key"]

        inbound = await signed_post(owner, f"/addons/voice/{key}/incoming", twilio_form("CA-book"))
        assert inbound.status_code == 200, inbound.text
        xml = inbound.text
        assert "Thank you for calling Willow Cafe. How can I help?" in xml
        assert f'action="https://nexus.example/addons/voice/{key}/speech"' in xml
        call = store.get_call_by_sid("CA-book")
        assert call is not None
        assert call["outcome"] == "in_progress"
        assert call["transcript"][0]["role"] == "receptionist"

        first = await signed_post(owner, f"/addons/voice/{key}/speech", twilio_form("CA-book", SpeechResult="I would like to book Monday at 10:00"))
        assert first.status_code == 200, first.text
        assert "What name should I put on the booking?" in first.text
        call = store.get_call_by_sid("CA-book")
        assert call["outcome"] == "in_progress"
        assert call["state"] == {"stage": "awaiting_name", "slot": "Mon 10:00"}
        # The slot is not stored yet, so nothing is called booked yet.
        assert store.list_bookings(str(call["user_id"]), business["id"]) == []

        second = await signed_post(owner, f"/addons/voice/{key}/speech", twilio_form("CA-book", SpeechResult="Sam Rivera"))
        assert second.status_code == 200, second.text
        assert "booked for Mon 10:00" in second.text
        assert "<Hangup/>" in second.text
        bookings = store.list_bookings(str(call["user_id"]), business["id"])
        assert len(bookings) == 1
        assert bookings[0]["customer_name"] == "Sam Rivera"
        assert bookings[0]["customer_phone"] == "+19025550111"
        assert bookings[0]["slot"] == "Mon 10:00"
        assert "voice receptionist" in bookings[0]["notes"].lower()
        call = store.get_call_by_sid("CA-book")
        assert call["outcome"] == "booked"
        assert call["status"] == "completed"
        assert call["ended_at"]
        assert "Booked Mon 10:00 for Sam Rivera" in call["action_text"]
        roles = [item["role"] for item in call["transcript"]]
        assert roles.count("caller") == 2
        assert roles.count("receptionist") == 3


@pytest.mark.anyio
async def test_voice_handoff_rule_for_human_urgent_and_unclear(
    tmp_path, monkeypatch
) -> None:
    clear_voice_env(monkeypatch)
    connect_twilio(monkeypatch)
    app, store = build_app(tmp_path)
    async with client_for(app) as owner:
        headers = await signup(owner, "owner@example.com")
        business = await make_client(owner, headers)
        await enable_receptionist(owner, headers, business["id"])
        key = business["widget_key"]

        cases = [
            ("CA-human", "Can I speak to a person please?", "handed off"),
            ("CA-urgent", "There is a gas leak emergency right now", "urgent"),
            ("CA-unclear", "What is the capital of France?", "saved info"),
        ]
        for call_sid, spoken, marker in cases:
            inbound = await signed_post(owner, f"/addons/voice/{key}/incoming", twilio_form(call_sid))
            assert inbound.status_code == 200
            reply = await signed_post(owner, f"/addons/voice/{key}/speech", twilio_form(call_sid, SpeechResult=spoken))
            assert reply.status_code == 200, reply.text
            assert "<Hangup/>" in reply.text
            call = store.get_call_by_sid(call_sid)
            assert call is not None
            assert call["outcome"] == "asked_for_human"
            assert call["status"] == "completed"
            assert marker in call["action_text"].lower()
            assert any(item["role"] == "caller" and item["text"] == spoken for item in call["transcript"])
            assert any("person" in item["text"].lower() for item in call["transcript"])
        user_id = store.get_client_by_key(key)["user_id"]
        assert store.list_bookings(user_id, business["id"]) == []


@pytest.mark.anyio
async def test_voice_owner_scope_disabled_state_and_info_call(
    tmp_path, monkeypatch
) -> None:
    clear_voice_env(monkeypatch)
    connect_twilio(monkeypatch)
    app, store = build_app(tmp_path)
    async with client_for(app) as owner, client_for(app) as jane, client_for(app) as anon:
        headers = await signup(owner, "owner@example.com")
        jane_headers = await signup(jane, "jane@example.com")
        business = await make_client(owner, headers)
        key = business["widget_key"]

        assert (await anon.get("/api/client-addons/voice")).status_code == 401
        assert (await jane.get("/api/client-addons/voice", headers=jane_headers)).status_code == 403
        assert (
            await jane.put(
                f"/api/client-addons/voice/clients/{business['id']}",
                headers=jane_headers,
                json={"enabled": True},
            )
        ).status_code == 403

        # Receptionist off: the call is logged honestly as missed, not answered.
        off = await signed_post(owner, f"/addons/voice/{key}/incoming", twilio_form("CA-off"))
        assert off.status_code == 200
        assert "thank you for calling" not in off.text.lower()
        off_call = store.get_call_by_sid("CA-off")
        assert off_call is not None
        assert off_call["outcome"] == "missed"
        assert "off" in off_call["action_text"].lower()

        await enable_receptionist(owner, headers, business["id"])
        inbound = await signed_post(owner, f"/addons/voice/{key}/incoming", twilio_form("CA-info"))
        assert inbound.status_code == 200
        info_reply = await signed_post(owner, f"/addons/voice/{key}/speech", twilio_form("CA-info", SpeechResult="What coffee do you serve?"))
        assert info_reply.status_code == 200, info_reply.text
        assert "<Gather" in info_reply.text
        assert "fresh coffee" in info_reply.text
        call = store.get_call_by_sid("CA-info")
        assert call["outcome"] == "in_progress"
        assert "saved business info" in call["action_text"].lower()

        status = await signed_post(owner, f"/addons/voice/{key}/status", twilio_form("CA-info", CallStatus="completed"))
        assert status.status_code == 200
        call = store.get_call_by_sid("CA-info")
        assert call["outcome"] == "info_given"
        assert call["status"] == "completed"
        assert call["ended_at"]

        # A call the provider reports as missed before answer is logged, not invented.
        missed = await signed_post(owner, f"/addons/voice/{key}/status", twilio_form("CA-missed", CallStatus="no-answer"))
        assert missed.status_code == 200
        missed_call = store.get_call_by_sid("CA-missed")
        assert missed_call is not None
        assert missed_call["outcome"] == "missed"
        assert missed_call["status"] == "completed"
        voice = await owner.get("/api/client-addons/voice", headers=headers)
        assert voice.json()["telephony"]["connected"] is True
        assert voice.json()["telephony"]["provider"] == "twilio"
        call_ids = {item["call_sid"] for item in voice.json()["calls"]}
        assert {"CA-off", "CA-info", "CA-missed"} <= call_ids


def test_telnyx_adapter_is_pluggable_second_provider(monkeypatch) -> None:
    clear_voice_env(monkeypatch)
    monkeypatch.setenv("NEXUS_VOICE_PROVIDER", "telnyx")
    state = telephony.provider_state()
    assert state["connected"] is False
    assert state["required_env"] == list(telephony.TELNYX_ENV)
    assert "TELNYX_API_KEY" in state["message"]
    monkeypatch.setenv("TELNYX_API_KEY", "key-test")
    monkeypatch.setenv("TELNYX_CONNECTION_ID", "conn-test")
    monkeypatch.setenv("TELNYX_FROM_NUMBER", "+19025550100")
    monkeypatch.setenv("NEXUS_PUBLIC_BACKEND_URL", "https://nexus.example")
    state = telephony.provider_state()
    assert state["connected"] is True
    assert state["provider"] == "telnyx"
    adapter = telephony.get_adapter()
    assert isinstance(adapter, telephony.TelnyxVoiceAdapter)
    xml = adapter.answer_call("Hello", "cx_key")
    assert "<Speak>Hello</Speak>" in xml
    assert "/addons/voice/cx_key/speech" in xml
    info = adapter.parse_inbound(
        {
            "data": {
                "event_type": "call.initiated",
                "payload": {
                    "call_control_id": "v3-call",
                    "from": "+19025550111",
                    "to": "+19025550100",
                },
            }
        }
    )
    assert info["call_id"] == "v3-call"
    assert info["caller_number"] == "+19025550111"
    assert info["call_status"] == "ringing"


@pytest.mark.anyio
async def test_voice_webhook_rejects_unsigned_request(tmp_path, monkeypatch) -> None:
    clear_voice_env(monkeypatch)
    connect_twilio(monkeypatch)
    app, _store = build_app(tmp_path)
    async with client_for(app) as owner:
        headers = await signup(owner, "owner@example.com")
        business = await make_client(owner, headers)
        await enable_receptionist(owner, headers, business["id"])
        key = business["widget_key"]
        unsigned = await owner.post(
            f"/addons/voice/{key}/incoming", data=twilio_form("CA-unsigned")
        )
        assert unsigned.status_code == 403
        assert "signature" in unsigned.json()["detail"].lower()
        bad = await owner.post(
            f"/addons/voice/{key}/speech",
            data=twilio_form("CA-unsigned", SpeechResult="hello"),
            headers={"X-Twilio-Signature": "wrong"},
        )
        assert bad.status_code == 403
