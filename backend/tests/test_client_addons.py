"""Monthly client add-ons: owner scope, widget bookings, texts and posts."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.chat import get_gateway
from app.api.client_addons import get_client_addons_store
from app.api.auth import get_user_store
from app.main import create_app
from app.services import image_generation, sms_provider
from app.services.auth_store import UserStore
from app.services.client_addons_store import ClientAddonsStore


class FakeGateway:
    def __init__(self, reply_text: str, source: str = "model") -> None:
        self.reply_text = reply_text
        self.source = source
        self.calls: list[dict] = []

    def reply(self, history, **kwargs):
        self.calls.append({"history": history, **kwargs})
        return SimpleNamespace(
            text=self.reply_text,
            source=self.source,
            is_mock=self.source == "mock",
        )


def build_app(tmp_path: Path, gateway: FakeGateway | None = None):
    app = create_app([], auth_required=True)
    app.state.setup_token = "setup-code"
    app.state.keys_dir = str(tmp_path / "keys")
    database = tmp_path / f"addons-{len(list(tmp_path.glob('*.db')))}.db"
    app.state.database_path = str(database)
    store = ClientAddonsStore(database)
    users = UserStore(database)
    app.dependency_overrides[get_client_addons_store] = lambda: store
    app.dependency_overrides[get_user_store] = lambda: users
    if gateway is not None:
        app.dependency_overrides[get_gateway] = lambda: gateway
    return app, store


def client_for(app) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def signup(client: AsyncClient, email: str, token: str) -> dict:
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


@pytest.mark.anyio
async def test_client_addons_owner_scope_and_plain_provider_state(tmp_path) -> None:
    monkeypatch_env = pytest.MonkeyPatch()
    for name in sms_provider.TWILIO_ENV:
        monkeypatch_env.delenv(name, raising=False)
    try:
        app, _ = build_app(tmp_path)
        async with client_for(app) as owner, client_for(app) as jane, client_for(app) as anon:
            owner_headers = await signup(owner, "owner@example.com", "setup-code")
            jane_headers = await signup(jane, "jane@example.com", "setup-code")

            assert (await anon.get("/api/client-addons/overview")).status_code == 401
            denied = await jane.get("/api/client-addons/overview", headers=jane_headers)
            assert denied.status_code == 403
            assert "owner" in denied.json()["detail"].lower()
            assert (
                await jane.post(
                    "/api/client-addons/clients",
                    headers=jane_headers,
                    json={"name": "Nope"},
                )
            ).status_code == 403

            overview = await owner.get("/api/client-addons/overview", headers=owner_headers)
            assert overview.status_code == 200, overview.text
            body = overview.json()
            assert overview.headers["cache-control"] == "no-store"
            assert body["clients"] == []
            assert body["bookings"] == []
            assert body["provider"]["connected"] is False
            assert body["provider"]["provider"] == "none"
            assert "not connected yet" in body["provider"]["message"].lower()

            created = await owner.post(
                "/api/client-addons/clients",
                headers=owner_headers,
                json={
                    "name": "Willow Cafe",
                    "phone": "902-555-0100",
                    "google_review_url": "https://g.page/r/willow/review",
                    "booking_slots": "Mon 10:00\nTue 14:00",
                    "site_info": "Willow Cafe serves fresh coffee and pastries on King Street.",
                },
            )
            assert created.status_code == 201, created.text
            client = created.json()
            assert client["booking_slots"] == ["Mon 10:00", "Tue 14:00"]
            assert client["widget_key"].startswith("cx_")
            assert client["missed_call_template"]

            assert (
                await owner.post(
                    "/api/client-addons/clients",
                    headers=owner_headers,
                    json={"name": "Bad Link", "google_review_url": "g.page/r/x"},
                )
            ).status_code == 422

            patched = await owner.patch(
                f"/api/client-addons/clients/{client['id']}",
                headers=owner_headers,
                json={"phone": "902-555-0199", "booking_slots": ["Wed 09:00"]},
            )
            assert patched.status_code == 200, patched.text
            assert patched.json()["phone"] == "902-555-0199"
            assert patched.json()["booking_slots"] == ["Wed 09:00"]

            # Jane cannot read or change the owner's client.
            assert (
                await jane.patch(
                    f"/api/client-addons/clients/{client['id']}",
                    headers=jane_headers,
                    json={"name": "Hijack"},
                )
            ).status_code == 403
            assert (
                await jane.delete(
                    f"/api/client-addons/clients/{client['id']}", headers=jane_headers
                )
            ).status_code == 403
    finally:
        monkeypatch_env.undo()


@pytest.mark.anyio
async def test_widget_answers_from_site_info_and_saves_real_booking(tmp_path) -> None:
    app, store = build_app(tmp_path)
    client_row = store.create_client(
        "owner-1",
        name="Willow Cafe",
        phone="902-555-0100",
        booking_slots=["Mon 10:00", "Tue 14:00"],
        site_info="Willow Cafe serves fresh coffee and pastries on King Street. Open daily until 6pm.",
    )
    key = client_row["widget_key"]

    async with client_for(app) as anon:
        script = await anon.get("/addons/widget.js")
        assert script.status_code == 200
        assert "nexus" in script.text.lower() or "nxw" in script.text
        assert script.headers["access-control-allow-origin"] == "*"

        config = await anon.get(f"/addons/widget/{key}/config")
        assert config.status_code == 200
        assert config.json()["business_name"] == "Willow Cafe"
        assert config.json()["slots"] == ["Mon 10:00", "Tue 14:00"]

        grounded = await anon.post(
            f"/addons/widget/{key}/chat",
            json={"message": "What coffee do you serve?"},
        )
        assert grounded.status_code == 200, grounded.text
        assert "coffee and pastries" in grounded.json()["reply"].lower()
        assert grounded.json()["needs_human"] is False
        assert grounded.json()["booking"] is False

        unclear = await anon.post(
            f"/addons/widget/{key}/chat",
            json={"message": "Do you have gluten free vegan cakes on Sundays?"},
        )
        assert unclear.status_code == 200
        # No saved site sentence answers this, so it asks for a person.
        assert unclear.json()["needs_human"] is True

        booking_intent = await anon.post(
            f"/addons/widget/{key}/chat",
            json={"message": "I want to book an appointment"},
        )
        assert booking_intent.status_code == 200
        payload = booking_intent.json()
        assert payload["booking"] is True
        assert payload["slots"] == ["Mon 10:00", "Tue 14:00"]
        assert "saved" in payload["reply"].lower()
        # A booking is not saved just by asking for one.
        _ = store.list_bookings("owner-1")

        missing_name = await anon.post(
            f"/addons/widget/{key}/bookings",
            json={"slot": "Mon 10:00", "name": "  "},
        )
        assert missing_name.status_code in (409, 422)

        taken = await anon.post(
            f"/addons/widget/{key}/bookings",
            json={"name": "Sam", "slot": "Sun 09:00"},
        )
        assert taken.status_code == 409
        assert "available" in taken.json()["detail"].lower()

        saved = await anon.post(
            f"/addons/widget/{key}/bookings",
            json={"name": "Sam Rivera", "phone": "902-555-0111", "slot": "Mon 10:00", "notes": "Morning"},
        )
        assert saved.status_code == 201, saved.text
        assert saved.json()["booking"]["slot"] == "Mon 10:00"
        assert saved.json()["booking"]["status"] == "booked"
        assert saved.json()["available_slots"] == ["Tue 14:00"]

        again = await anon.post(
            f"/addons/widget/{key}/bookings",
            json={"name": "Alex", "slot": "Mon 10:00"},
        )
        assert again.status_code == 409

        unknown = await anon.get("/addons/widget/cx_missing/config")
        assert unknown.status_code == 404

    bookings = store.list_bookings("owner-1")
    assert [(item["customer_name"], item["slot"]) for item in bookings] == [
        ("Sam Rivera", "Mon 10:00")
    ]


@pytest.mark.anyio
async def test_missed_call_webhook_requires_signature_and_sends_signed_events(
    tmp_path, monkeypatch
) -> None:
    from app.core.security import twilio_signature

    for name in sms_provider.TWILIO_ENV:
        monkeypatch.delenv(name, raising=False)
    app, store = build_app(tmp_path)
    client = store.create_client(
        "local-owner",
        name="Willow Cafe",
        missed_call_template="Hi from {business}. We missed your call!",
    )
    key = client["widget_key"]
    base = "http://test"
    path = f"/addons/webhooks/missed-call/{key}"

    import os

    def headers(form: dict, token: str | None = None) -> dict:
        secret = token or os.environ.get("TWILIO_AUTH_TOKEN") or "token-test"
        return {"X-Twilio-Signature": twilio_signature(base + path, form, secret)}

    # No signing token: webhook is disabled, never open.
    async with client_for(app) as anon:
        unsigned = await anon.post(path, data={"From": "+19025550111", "CallStatus": "no-answer"})
        assert unsigned.status_code == 503

    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "token-test")
    # Account SID and from number are still missing, so SMS is not connected.
    async with client_for(app) as anon:
        no_sig = await anon.post(path, data={"From": "+19025550111", "CallStatus": "no-answer"})
        assert no_sig.status_code == 403
        bad_sig = await anon.post(
            path,
            data={"From": "+19025550111", "CallStatus": "no-answer"},
            headers={"X-Twilio-Signature": "wrong"},
        )
        assert bad_sig.status_code == 403
        as_json = await anon.post(
            path,
            json={"From": "+19025550111", "CallStatus": "no-answer"},
            headers={"X-Twilio-Signature": "anything"},
        )
        assert as_json.status_code == 403

        form = {"From": "+19025550111", "CallStatus": "completed"}
        ignored = await anon.post(path, data=form, headers=headers(form))
        assert ignored.status_code == 200
        assert ignored.json()["ignored"] is True

        form = {"From": "+19025550111", "To": "+19025550100", "CallStatus": "no-answer", "CallSid": "CA1"}
        queued = await anon.post(path, data=form, headers=headers(form))
        assert queued.status_code == 200, queued.text
        body = queued.json()
        assert body["status"] == "queued"
        assert body["event"]["message"] == "Hi from Willow Cafe. We missed your call!"
        assert "not connected" in body["message"].lower()

        # Connect a fake Twilio account and check a real send path is used.
        for name in sms_provider.TWILIO_ENV:
            monkeypatch.setenv(name, "test-value")
        sent_calls: list[tuple[str, str]] = []

        def fake_send(to: str, message: str) -> dict:
            sent_calls.append((to, message))
            return {"id": "SM123", "provider": "twilio", "status": "queued"}

        monkeypatch.setattr(sms_provider, "send_sms", fake_send)
        form = {"From": "+19025550112", "To": "+19025550100", "CallStatus": "missed"}
        sent = await anon.post(path, data=form, headers=headers(form))
        assert sent.status_code == 200, sent.text
        assert sent.json()["status"] == "sent"
        assert sent.json()["event"]["provider_message_id"] == "SM123"
        assert sent_calls == [("+19025550112", "Hi from Willow Cafe. We missed your call!")]

        failed_calls: list[tuple[str, str]] = []

        def failing_send(to: str, message: str) -> dict:
            failed_calls.append((to, message))
            raise sms_provider.SmsSendError("The SMS provider returned status 500.")

        monkeypatch.setattr(sms_provider, "send_sms", failing_send)
        form = {"From": "+19025550113", "CallStatus": "missed"}
        failed = await anon.post(path, data=form, headers=headers(form))
        assert failed.status_code == 200
        assert failed.json()["status"] == "failed"
        assert failed.json()["event"]["error"].startswith("The SMS provider")

    rows = store.list_missed_calls("local-owner")
    statuses = [row["status"] for row in rows]
    assert "queued" in statuses and "sent" in statuses and "failed" in statuses


@pytest.mark.anyio
async def test_job_done_review_requests_have_honest_states(tmp_path, monkeypatch) -> None:
    for name in sms_provider.TWILIO_ENV:
        monkeypatch.delenv(name, raising=False)
    app, store = build_app(tmp_path)
    async with client_for(app) as owner:
        headers = await signup(owner, "owner@example.com", "setup-code")
        with_link = (
            await owner.post(
                "/api/client-addons/clients",
                headers=headers,
                json={
                    "name": "With Link",
                    "google_review_url": "https://g.page/r/with-link/review",
                },
            )
        ).json()
        no_link = (
            await owner.post(
                "/api/client-addons/clients",
                headers=headers,
                json={"name": "No Link"},
            )
        ).json()

        skipped_no_link = await owner.post(
            f"/api/client-addons/clients/{no_link['id']}/jobs-done",
            headers=headers,
            json={"customer_name": "Sam", "customer_phone": "+19025550111"},
        )
        assert skipped_no_link.status_code == 201, skipped_no_link.text
        assert skipped_no_link.json()["status"] == "skipped"
        assert "review link" in skipped_no_link.json()["error"].lower()

        skipped_no_phone = await owner.post(
            f"/api/client-addons/clients/{with_link['id']}/jobs-done",
            headers=headers,
            json={"customer_name": "Sam"},
        )
        assert skipped_no_phone.json()["status"] == "skipped"
        assert "phone" in skipped_no_phone.json()["error"].lower()

        queued = await owner.post(
            f"/api/client-addons/clients/{with_link['id']}/jobs-done",
            headers=headers,
            json={"customer_name": "Sam", "customer_phone": "+19025550111", "job_note": "Fixed the gate"},
        )
        assert queued.status_code == 201
        assert queued.json()["status"] == "queued"
        assert "https://g.page/r/with-link/review" in queued.json()["message"]
        assert "not connected" in queued.json()["error"].lower()

        # Connected provider: a real send marks the row sent.
        for name in sms_provider.TWILIO_ENV:
            monkeypatch.setenv(name, "test-value")
        sent_calls: list[tuple[str, str]] = []
        monkeypatch.setattr(
            sms_provider,
            "send_sms",
            lambda to, message: (sent_calls.append((to, message)) or {"id": "SM9"}),
        )
        sent = await owner.post(
            f"/api/client-addons/clients/{with_link['id']}/jobs-done",
            headers=headers,
            json={"customer_name": "Ava", "customer_phone": "+19025550112"},
        )
        assert sent.json()["status"] == "sent"
        assert sent.json()["sent_at"]
        assert sent_calls[0][0] == "+19025550112"
        assert "With Link" in sent_calls[0][1]

        def failing(to: str, message: str) -> dict:
            raise sms_provider.SmsSendError("The SMS provider returned status 500.")

        monkeypatch.setattr(sms_provider, "send_sms", failing)
        failed = await owner.post(
            f"/api/client-addons/clients/{with_link['id']}/jobs-done",
            headers=headers,
            json={"customer_name": "Lee", "customer_phone": "+19025550113"},
        )
        assert failed.json()["status"] == "failed"
        assert "500" in failed.json()["error"]

        overview = await owner.get("/api/client-addons/overview", headers=headers)
        assert overview.status_code == 200
        statuses = {row["status"] for row in overview.json()["review_requests"]}
        # "skipped", "queued", "sent" and "failed" all come from real rows.
        assert statuses == {"skipped", "queued", "sent", "failed"}


@pytest.mark.anyio
async def test_social_month_plan_flow_and_image_uses_existing_path(
    tmp_path, monkeypatch
) -> None:
    plan = (
        '[{"date":"2026-12-28","platform":"Instagram","caption":"Fresh roast is ready.",'
        '"image_prompt":"Warm photo of coffee beans"},'
        '{"date":"2026-12-30","platform":"Facebook","caption":"Weekend pastry tray.",'
        '"image_prompt":"Pastries on a wooden table"}]'
    )
    gateway = FakeGateway(plan)
    app, store = build_app(tmp_path, gateway)
    async with client_for(app) as owner:
        headers = await signup(owner, "owner@example.com", "setup-code")
        client = (
            await owner.post(
                "/api/client-addons/clients",
                headers=headers,
                json={"name": "Willow Cafe", "site_info": "Fresh coffee and pastries."},
            )
        ).json()

        generated = await owner.post(
            f"/api/client-addons/clients/{client['id']}/social-posts/generate",
            headers=headers,
            json={"start_date": "2026-12-28", "post_count": 2},
        )
        assert generated.status_code == 201, generated.text
        posts = generated.json()["posts"]
        assert len(posts) == 2
        assert all(post["status"] == "draft" for post in posts)
        assert posts[0]["caption"] == "Fresh roast is ready."
        assert gateway.calls and "Willow Cafe" in gateway.calls[0]["history"][0]["content"]

        edited = await owner.patch(
            f"/api/client-addons/social-posts/{posts[0]['id']}",
            headers=headers,
            json={"caption": "Fresh roast is ready this morning."},
        )
        assert edited.status_code == 200
        assert edited.json()["caption"] == "Fresh roast is ready this morning."

        approved = await owner.post(
            f"/api/client-addons/social-posts/{posts[0]['id']}/approve", headers=headers
        )
        assert approved.status_code == 200
        assert approved.json()["status"] == "scheduled"
        skipped = await owner.post(
            f"/api/client-addons/social-posts/{posts[1]['id']}/skip", headers=headers
        )
        assert skipped.json()["status"] == "skipped"

        # Image generation uses the existing keyless image path and image store.
        monkeypatch.setattr(
            image_generation,
            "generate_image",
            lambda prompt, width, height, **kwargs: SimpleNamespace(
                content=b"\xff\xd8\xff\xe0fake-jpeg",
                mime_type="image/jpeg",
                provider="pollinations",
                width=1024,
                height=1024,
            ),
        )
        with_image = await owner.post(
            f"/api/client-addons/social-posts/{posts[0]['id']}/image", headers=headers
        )
        assert with_image.status_code == 200, with_image.text
        assert with_image.json()["image_asset_id"]
        assert "/s/assets/" in with_image.json()["image_url"]
        assert with_image.json()["image_error"] == ""

        overview = await owner.get("/api/client-addons/overview", headers=headers)
        saved_posts = [
            post for post in overview.json()["social_posts"] if post["client_id"] == client["id"]
        ]
        assert sorted(post["status"] for post in saved_posts) == ["scheduled", "skipped"]

        # Without a model the plan is refused plainly, never faked.
    mock_gateway = FakeGateway("[]", source="mock")
    app2, store2 = build_app(tmp_path, mock_gateway)
    async with client_for(app2) as owner:
        headers = await signup(owner, "owner2@example.com", "setup-code")
        client = (
            await owner.post(
                "/api/client-addons/clients",
                headers=headers,
                json={"name": "Maple Roofing"},
            )
        ).json()
        refused = await owner.post(
            f"/api/client-addons/clients/{client['id']}/social-posts/generate",
            headers=headers,
            json={"post_count": 2},
        )
        assert refused.status_code == 503
        assert "no model" in refused.json()["detail"].lower()
        owner_overview = await owner.get("/api/client-addons/overview", headers=headers)
        assert owner_overview.json()["social_posts"] == []
