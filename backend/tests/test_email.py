"""Email draft-and-approve tests.

Drafting goes through the real ModelGateway with a stub NexusRoute pool, so the
persona prompt and provider path are checked without any network call. Resend is
replaced with a small fake that records the exact request.
"""

import asyncio
import json
import smtplib
import socket
import sqlite3
import ssl
import threading
from contextlib import closing

import pytest
from httpx import ASGITransport, AsyncClient

import app.services.email_service as email_service
from app.api.auth import AuthUser, get_current_user
from app.api.chat import get_gateway
from app.api.email import (
    get_email_account_store,
    get_email_inbox_store,
    get_email_store,
)
from app.core.config import settings
from app.main import app
from app.personality import DEFAULT_PERSONALITY
from app.services.email_service import EMAIL_WRITING_RULES
from app.services.email_inbox_store import EmailInboxStore
from app.services.email_store import EmailAccountStore, EmailStore
from app.services.key_vault import MAGIC
from app.services.model_gateway import ModelGateway, ModelReply
from app.services.nexus_router import get_key_pool

RESEND_KEY = "re_test_secret_key_123456789"
SMTP_USERNAME = "owner@gmail.com"
SMTP_PASSWORD = "abcdefghijklmnop"  # 16-character test app password
DRAFT_JSON = json.dumps(
    {
        "to": "client@example.com",
        "subject": "Invoice follow-up",
        "body": "Hi Sam,\n\nI wanted to follow up about the invoice.\n\nBest,\nHilal",
    }
)
REVISED_JSON = json.dumps(
    {
        "subject": "Invoice follow-up",
        "body": "Hi Sam,\n\nA short follow-up about the invoice.\n\nBest,\nHilal",
    }
)
REGENERATED_JSON = json.dumps(
    {
        "to": "client@example.com",
        "subject": "Checking in on the invoice",
        "body": "Hi Sam,\n\nThis is a fresh draft about the invoice.\n\nBest,\nHilal",
    }
)


class FakePool:
    """Stands in for the account's NexusRoute key pool."""

    def __init__(self, replies: list[str] | None = None) -> None:
        self.replies = list(replies or [DRAFT_JSON])
        self.calls: list[list[dict]] = []

    def has_keys(self) -> bool:
        return True

    def chat(self, messages, mode=None, *, compress=True, stream=False):
        self.calls.append([dict(message) for message in messages])
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        return {
            "reply": reply,
            "provider": "groq",
            "provider_name": "Groq",
            "key_label": "Test key",
            "model": "test-model",
            "mode": "fast",
            "latency_ms": 1,
            "tokens": 1,
        }


def make_client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


def wire(tmp_path, pool: FakePool | None = None):
    store = EmailStore(tmp_path / "email-test.db")
    accounts = EmailAccountStore(tmp_path / "email-test.db", app.state.secret_key)
    inbox_store = EmailInboxStore(tmp_path / "email-test.db")
    app.dependency_overrides[get_email_store] = lambda: store
    app.dependency_overrides[get_email_account_store] = lambda: accounts
    app.dependency_overrides[get_email_inbox_store] = lambda: inbox_store
    if pool is not None:
        app.dependency_overrides[get_key_pool] = lambda: pool
    return store, accounts


def configure_account(accounts: EmailAccountStore) -> None:
    accounts.save(
        "local-owner",
        api_key=RESEND_KEY,
        from_email="owner@example.com",
        from_name="Hilal",
    )


def configure_smtp_account(
    accounts: EmailAccountStore, *, port: int = 465, tls: bool = True
) -> None:
    accounts.save(
        "local-owner",
        provider="smtp",
        host="smtp.gmail.com",
        port=port,
        username=SMTP_USERNAME,
        password=SMTP_PASSWORD,
        tls=tls,
        from_email=SMTP_USERNAME,
        from_name="Hilal",
    )


def install_fake_smtp(monkeypatch, *, login_error=None, send_error=None):
    """Replace the standard library SMTP classes with a recording fake."""
    events: list[tuple] = []
    sent: list = []

    class FakeSmtp:
        def __init__(self, mode: str) -> None:
            self.mode = mode

        def ehlo(self):
            events.append((self.mode, "ehlo"))
            return (250, b"ok")

        def starttls(self, *, context=None):
            events.append((self.mode, "starttls", context is not None))
            return (220, b"ready")

        def login(self, username, password):
            events.append((self.mode, "login", username, password))
            if login_error is not None:
                raise login_error
            return (235, b"ok")

        def send_message(self, message, from_addr=None, to_addrs=None):
            events.append((self.mode, "send_message", from_addr, to_addrs))
            sent.append(message)
            if send_error is not None:
                raise send_error
            return {}

        def quit(self):
            events.append((self.mode, "quit"))

        def close(self):
            events.append((self.mode, "close"))

    def ssl_factory(host, port, *, timeout=None, context=None):
        events.append(("ssl", "connect", host, port, timeout, context is not None))
        return FakeSmtp("ssl")

    def plain_factory(host, port, *, timeout=None):
        events.append(("plain", "connect", host, port, timeout))
        return FakeSmtp("plain")

    monkeypatch.setattr(email_service.smtplib, "SMTP_SSL", ssl_factory)
    monkeypatch.setattr(email_service.smtplib, "SMTP", plain_factory)
    return events, sent


class FakeResendResponse:
    def __init__(self, status_code: int = 200, body: dict | None = None) -> None:
        self.status_code = status_code
        self._body = body if body is not None else {"id": "msg_abc123"}

    def json(self) -> dict:
        return self._body


@pytest.fixture(autouse=True)
def clear_overrides():
    yield
    app.dependency_overrides.clear()


@pytest.mark.anyio
async def test_draft_creation_uses_nexusroute_persona_and_saves_a_draft(tmp_path) -> None:
    pool = FakePool([DRAFT_JSON])
    store, _ = wire(tmp_path, pool)

    async with make_client() as client:
        response = await client.post(
            "/api/email/drafts",
            json={
                "instruction": "follow up with client@example.com about the invoice"
            },
        )
        listed = await client.get("/api/email")

    assert response.status_code == 201
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["status"] == "draft"
    assert body["to"] == "client@example.com"
    assert body["subject"] == "Invoice follow-up"
    assert body["body"].startswith("Hi Sam,")
    assert body["revision"] == 1
    assert body["sent_at"] is None
    assert body["error"] is None

    # The existing gateway path is used: default playful persona first, then
    # core rules, the real clock, and the plain/professional drafting rules as
    # the last system message, with no playful chat few-shot examples.
    assert len(pool.calls) == 1
    messages = pool.calls[0]
    assert [message["role"] for message in messages] == [
        "system",
        "system",
        "system",
        "system",
        "user",
    ]
    assert messages[0] == {"role": "system", "content": DEFAULT_PERSONALITY}
    assert "Current date and time from the real server clock" in messages[2]["content"]
    assert "plain, professional" in EMAIL_WRITING_RULES
    assert messages[3] == {"role": "system", "content": EMAIL_WRITING_RULES}
    assert all(message["role"] != "assistant" for message in messages)
    assert "follow up with client@example.com about the invoice" in messages[-1]["content"]

    assert listed.status_code == 200
    rows = listed.json()
    assert len(rows) == 1
    assert rows[0]["id"] == body["id"]
    assert store.get_email(body["id"]) is not None


@pytest.mark.anyio
async def test_draft_edit_then_change_and_regenerate(tmp_path) -> None:
    pool = FakePool([DRAFT_JSON, REVISED_JSON, REGENERATED_JSON])
    _, _ = wire(tmp_path, pool)

    async with make_client() as client:
        created = (
            await client.post(
                "/api/email/drafts",
                json={"instruction": "follow up with the client about the invoice"},
            )
        ).json()
        email_id = created["id"]

        edited = await client.patch(
            f"/api/email/{email_id}",
            json={"subject": "Updated subject", "body": "Owner edit about the invoice."},
        )
        assert edited.status_code == 200
        assert edited.json()["revision"] == 2
        assert edited.json()["to"] == "client@example.com"
        assert edited.json()["body"] == "Owner edit about the invoice."

        empty_change = await client.post(
            f"/api/email/{email_id}/revise", json={"change": "   "}
        )
        assert empty_change.status_code == 422

        revised = await client.post(
            f"/api/email/{email_id}/revise", json={"change": "shorter"}
        )
        assert revised.status_code == 200
        revised_body = revised.json()
        assert revised_body["revision"] == 3
        assert revised_body["to"] == "client@example.com"
        assert revised_body["body"].startswith("Hi Sam,")
        assert "shorter" in pool.calls[-1][-1]["content"]
        assert "Owner edit about the invoice." in pool.calls[-1][-1]["content"]

        regenerated = await client.post(
            f"/api/email/{email_id}/revise", json={"regenerate": True}
        )
        assert regenerated.status_code == 200
        regenerated_body = regenerated.json()
        assert regenerated_body["revision"] == 4
        assert regenerated_body["subject"] == "Checking in on the invoice"
        assert "fresh draft" in regenerated_body["body"]
        assert "follow up with the client about the invoice" in pool.calls[-1][-1]["content"]
        assert "from scratch" in pool.calls[-1][-1]["content"]


@pytest.mark.anyio
async def test_sending_account_is_encrypted_and_masked(tmp_path) -> None:
    _, accounts = wire(tmp_path)

    async with make_client() as client:
        saved = await client.put(
            "/api/email/settings",
            json={
                "api_key": RESEND_KEY,
                "from_email": "owner@example.com",
                "from_name": "Hilal",
            },
        )
        fetched = await client.get("/api/email/settings")

    assert saved.status_code == 200
    assert saved.headers["cache-control"] == "no-store"
    body = saved.json()
    assert body["configured"] is True
    assert body["provider"] == "resend"
    assert body["from_email"] == "owner@example.com"
    assert body["from_name"] == "Hilal"
    assert body["masked_key"] == "re_t…6789"
    assert RESEND_KEY not in saved.text
    assert RESEND_KEY not in fetched.text
    assert fetched.json()["configured"] is True

    with closing(sqlite3.connect(tmp_path / "email-test.db")) as connection:
        payload = connection.execute(
            "SELECT payload FROM email_accounts WHERE user_id = 'local-owner'"
        ).fetchone()[0]
    assert isinstance(payload, bytes)
    assert payload.startswith(MAGIC)
    assert RESEND_KEY.encode() not in payload
    assert accounts.read("local-owner")["api_key"] == RESEND_KEY

    # Leaving the key blank keeps the saved key and updates the visible fields.
    async with make_client() as client:
        updated = await client.put(
            "/api/email/settings",
            json={"from_email": "billing@example.com", "from_name": "Hilal B."},
        )
        bad_key = await client.put(
            "/api/email/settings",
            json={
                "api_key": "not-a-resend-key",
                "from_email": "billing@example.com",
                "from_name": "",
            },
        )
        bad_email = await client.put(
            "/api/email/settings",
            json={"api_key": "", "from_email": "not-an-email", "from_name": ""},
        )
    assert updated.status_code == 200
    assert updated.json()["configured"] is True
    assert updated.json()["from_email"] == "billing@example.com"
    assert accounts.read("local-owner")["api_key"] == RESEND_KEY
    assert bad_key.status_code == 422
    assert bad_email.status_code == 422

    async with make_client() as client:
        removed = await client.delete("/api/email/settings")
        after = await client.get("/api/email/settings")
    assert removed.status_code == 204
    assert after.json()["configured"] is False
    assert after.json()["masked_key"] == ""


@pytest.mark.anyio
async def test_send_is_blocked_without_a_sending_account(tmp_path, monkeypatch) -> None:
    wire(tmp_path, FakePool([DRAFT_JSON]))
    calls: list[tuple] = []

    def fake_post(*args, **kwargs):
        calls.append((args, kwargs))
        return FakeResendResponse()

    monkeypatch.setattr(email_service.httpx, "post", fake_post)

    async with make_client() as client:
        draft = (
            await client.post(
                "/api/email/drafts",
                json={"instruction": "follow up with the client about the invoice"},
            )
        ).json()
        blocked = await client.post(
            f"/api/email/{draft['id']}/send",
            json={"approved": True, "revision": draft["revision"]},
        )
        listed = await client.get("/api/email")

    assert blocked.status_code == 409
    assert "no sending account" in blocked.json()["detail"].lower()
    assert "email settings" in blocked.json()["detail"].lower()
    assert calls == []
    assert listed.json()[0]["status"] == "draft"
    assert listed.json()[0]["sent_at"] is None


@pytest.mark.anyio
async def test_send_is_blocked_without_approval_or_current_revision(
    tmp_path, monkeypatch
) -> None:
    store, accounts = wire(tmp_path, FakePool([DRAFT_JSON]))
    configure_account(accounts)
    calls: list[tuple] = []

    def fake_post(*args, **kwargs):
        calls.append((args, kwargs))
        return FakeResendResponse()

    monkeypatch.setattr(email_service.httpx, "post", fake_post)

    async with make_client() as client:
        draft = (
            await client.post(
                "/api/email/drafts",
                json={"instruction": "follow up with the client about the invoice"},
            )
        ).json()
        no_flag = await client.post(
            f"/api/email/{draft['id']}/send",
            json={"revision": draft["revision"]},
        )
        false_flag = await client.post(
            f"/api/email/{draft['id']}/send",
            json={"approved": False, "revision": draft["revision"]},
        )
        assert no_flag.status_code == 409
        assert "not approved" in no_flag.json()["detail"].lower()
        assert false_flag.status_code == 409
        assert calls == []
        assert store.get_email(draft["id"])["status"] == "draft"

        # An edit creates a new revision. Approval for the old revision must not
        # send the new content.
        edited = (
            await client.patch(
                f"/api/email/{draft['id']}",
                json={"body": "A new body waiting for a fresh review."},
            )
        ).json()
        stale = await client.post(
            f"/api/email/{draft['id']}/send",
            json={"approved": True, "revision": draft["revision"]},
        )
        assert stale.status_code == 409
        assert "changed" in stale.json()["detail"].lower()
        assert calls == []
        assert store.get_email(draft["id"])["status"] == "draft"
        assert store.get_email(draft["id"])["body"] == edited["body"]


@pytest.mark.anyio
async def test_successful_send_uses_resend_with_the_current_draft(
    tmp_path, monkeypatch
) -> None:
    _, accounts = wire(tmp_path, FakePool([DRAFT_JSON]))
    configure_account(accounts)
    captured: list[dict] = []

    def fake_post(url, *, headers, json, timeout):
        captured.append(
            {"url": url, "headers": headers, "json": json, "timeout": timeout}
        )
        return FakeResendResponse(200, {"id": "msg_abc123"})

    monkeypatch.setattr(email_service.httpx, "post", fake_post)

    async with make_client() as client:
        draft = (
            await client.post(
                "/api/email/drafts",
                json={"instruction": "follow up with the client about the invoice"},
            )
        ).json()
        edited = (
            await client.patch(
                f"/api/email/{draft['id']}",
                json={
                    "to": "sam@client.example",
                    "subject": "Invoice 1042 follow-up",
                    "body": "Hi Sam,\n\nA quick note about invoice 1042.\n\nBest,\nHilal",
                },
            )
        ).json()
        sent = await client.post(
            f"/api/email/{draft['id']}/send",
            json={"approved": True, "revision": edited["revision"]},
        )
        again = await client.post(
            f"/api/email/{draft['id']}/send",
            json={"approved": True, "revision": edited["revision"]},
        )
        listed = await client.get("/api/email")

    assert sent.status_code == 200
    body = sent.json()
    assert body["status"] == "sent"
    assert body["sent_at"] is not None
    assert body["provider_message_id"] == "msg_abc123"
    assert body["error"] is None
    assert RESEND_KEY not in sent.text
    assert len(captured) == 1
    request = captured[0]
    assert request["url"] == "https://api.resend.com/emails"
    assert request["headers"]["Authorization"] == f"Bearer {RESEND_KEY}"
    assert request["json"] == {
        "from": "Hilal <owner@example.com>",
        "to": ["sam@client.example"],
        "subject": "Invoice 1042 follow-up",
        "text": "Hi Sam,\n\nA quick note about invoice 1042.\n\nBest,\nHilal",
    }
    assert again.status_code == 409
    assert "already sent" in again.json()["detail"].lower()
    assert len(captured) == 1
    assert listed.json()[0]["status"] == "sent"


@pytest.mark.anyio
async def test_failed_resend_call_is_recorded_and_editing_returns_it_to_draft(
    tmp_path, monkeypatch
) -> None:
    store, accounts = wire(tmp_path, FakePool([DRAFT_JSON]))
    configure_account(accounts)

    def fake_post(*args, **kwargs):
        return FakeResendResponse(
            403, {"message": f"Domain is not verified for key {RESEND_KEY}"}
        )

    monkeypatch.setattr(email_service.httpx, "post", fake_post)

    async with make_client() as client:
        draft = (
            await client.post(
                "/api/email/drafts",
                json={"instruction": "follow up with the client about the invoice"},
            )
        ).json()
        failed = await client.post(
            f"/api/email/{draft['id']}/send",
            json={"approved": True, "revision": draft["revision"]},
        )
        assert failed.status_code == 502
        assert RESEND_KEY not in failed.text
        assert "[redacted]" in failed.json()["detail"]
        saved = store.get_email(draft["id"])
        assert saved["status"] == "failed"
        assert saved["error"] and RESEND_KEY not in saved["error"]

        edited = await client.patch(
            f"/api/email/{draft['id']}", json={"to": "sam@client.example"}
        )
        assert edited.status_code == 200
        assert edited.json()["status"] == "draft"
        assert edited.json()["error"] is None


@pytest.mark.anyio
async def test_drafting_refuses_a_placeholder_mock_reply(tmp_path) -> None:
    wire(tmp_path)

    class MockGateway:
        def reply(self, history, *, context=None, image=None, skip_examples=False):
            return ModelReply(text="Placeholder reply.", source="mock")

    app.dependency_overrides[get_gateway] = lambda: MockGateway()

    async with make_client() as client:
        response = await client.post(
            "/api/email/drafts", json={"instruction": "follow up about the invoice"}
        )
        listed = await client.get("/api/email")

    assert response.status_code == 503
    assert "no model configured" in response.json()["detail"].lower()
    assert listed.json() == []


@pytest.mark.anyio
async def test_draft_parsing_falls_back_to_plain_text_headers(tmp_path) -> None:
    pool = FakePool(
        [
            "To: sam@client.example\nSubject: Quick follow-up\n\nHi Sam,\n\nJust checking in.\n"
        ]
    )
    wire(tmp_path, pool)

    async with make_client() as client:
        response = await client.post(
            "/api/email/drafts",
            json={"instruction": "follow up with sam@client.example about the invoice"},
        )

    assert response.status_code == 201
    body = response.json()
    assert body["to"] == "sam@client.example"
    assert body["subject"] == "Quick follow-up"
    assert body["body"] == "Hi Sam,\n\nJust checking in."


@pytest.mark.anyio
async def test_resend_redirect_is_recorded_as_a_failed_send(tmp_path, monkeypatch) -> None:
    store, accounts = wire(tmp_path, FakePool([DRAFT_JSON]))
    configure_account(accounts)

    def fake_post(*args, **kwargs):
        return FakeResendResponse(302, {"message": "Moved temporarily"})

    monkeypatch.setattr(email_service.httpx, "post", fake_post)

    async with make_client() as client:
        draft = (
            await client.post(
                "/api/email/drafts",
                json={"instruction": "follow up with the client about the invoice"},
            )
        ).json()
        failed = await client.post(
            f"/api/email/{draft['id']}/send",
            json={"approved": True, "revision": draft["revision"]},
        )

    assert failed.status_code == 502
    assert "302" in failed.json()["detail"]
    saved = store.get_email(draft["id"])
    assert saved["status"] == "failed"
    assert saved["sent_at"] is None
    assert saved["provider_message_id"] is None


@pytest.mark.anyio
async def test_concurrent_sends_only_call_resend_once_and_block_edits(
    tmp_path, monkeypatch
) -> None:
    store, accounts = wire(tmp_path, FakePool([DRAFT_JSON]))
    configure_account(accounts)
    entered = threading.Event()
    release = threading.Event()
    calls: list[tuple] = []

    def fake_post(*args, **kwargs):
        calls.append((args, kwargs))
        entered.set()
        if not release.wait(timeout=5):
            raise AssertionError("The test did not release the in-flight send.")
        return FakeResendResponse(200, {"id": "msg_once"})

    monkeypatch.setattr(email_service.httpx, "post", fake_post)

    async with make_client() as client:
        draft = (
            await client.post(
                "/api/email/drafts",
                json={"instruction": "follow up with the client about the invoice"},
            )
        ).json()
        send_url = f"/api/email/{draft['id']}/send"
        payload = {"approved": True, "revision": draft["revision"]}
        first_task = asyncio.create_task(client.post(send_url, json=payload))
        try:
            assert await asyncio.to_thread(entered.wait, 5)
            second = await client.post(send_url, json=payload)
            blocked_edit = await client.patch(
                f"/api/email/{draft['id']}",
                json={"body": "Edited while the send was in flight."},
            )
        finally:
            release.set()
        first = await first_task

    assert first.status_code == 200
    assert first.json()["status"] == "sent"
    assert second.status_code == 409
    assert "already being sent" in second.json()["detail"].lower()
    assert blocked_edit.status_code == 409
    assert "being sent" in blocked_edit.json()["detail"].lower()
    assert len(calls) == 1
    saved = store.get_email(draft["id"])
    assert saved["status"] == "sent"
    assert saved["provider_message_id"] == "msg_once"
    assert saved["body"].startswith("Hi Sam,")
    assert "Edited while" not in saved["body"]


@pytest.mark.anyio
async def test_another_account_cannot_read_or_change_a_draft(tmp_path) -> None:
    pool = FakePool([DRAFT_JSON])
    store, _ = wire(tmp_path, pool)

    async with make_client() as client:
        draft = (
            await client.post(
                "/api/email/drafts",
                json={"instruction": "follow up with the client about the invoice"},
            )
        ).json()
        app.dependency_overrides[get_current_user] = lambda: AuthUser(
            id="other-account", display_name="Other"
        )
        listed = await client.get("/api/email")
        settings = await client.get("/api/email/settings")
        patched = await client.patch(
            f"/api/email/{draft['id']}", json={"body": "Changed by someone else."}
        )
        revised = await client.post(
            f"/api/email/{draft['id']}/revise", json={"change": "shorter"}
        )
        sent = await client.post(
            f"/api/email/{draft['id']}/send",
            json={"approved": True, "revision": draft["revision"]},
        )

    assert listed.status_code == 200
    assert listed.json() == []
    assert settings.json()["configured"] is False
    assert patched.status_code == 404
    assert revised.status_code == 404
    assert sent.status_code == 404
    assert len(pool.calls) == 1
    assert store.get_email(draft["id"])["body"].startswith("Hi Sam,")


@pytest.mark.anyio
async def test_smtp_settings_are_encrypted_masked_and_keep_the_saved_password(
    tmp_path,
) -> None:
    _, accounts = wire(tmp_path)

    async with make_client() as client:
        saved = await client.put(
            "/api/email/settings",
            json={
                "provider": "smtp",
                "host": "smtp.gmail.com",
                "port": 465,
                "username": SMTP_USERNAME,
                "password": SMTP_PASSWORD,
                "tls": True,
                "from_email": SMTP_USERNAME,
                "from_name": "Hilal",
            },
        )
        fetched = await client.get("/api/email/settings")

    assert saved.status_code == 200
    assert saved.headers["cache-control"] == "no-store"
    body = saved.json()
    assert body["configured"] is True
    assert body["provider"] == "smtp"
    assert body["host"] == "smtp.gmail.com"
    assert body["port"] == 465
    assert body["username"] == SMTP_USERNAME
    assert body["tls"] is True
    assert body["from_email"] == SMTP_USERNAME
    assert body["from_name"] == "Hilal"
    assert body["masked_key"] == ""
    assert body["password_set"] is True
    assert body["masked_password"] == "••••••••"
    assert SMTP_PASSWORD not in saved.text
    assert SMTP_PASSWORD not in fetched.text
    assert fetched.json()["password_set"] is True

    with closing(sqlite3.connect(tmp_path / "email-test.db")) as connection:
        payload = connection.execute(
            "SELECT payload FROM email_accounts WHERE user_id = 'local-owner'"
        ).fetchone()[0]
    assert isinstance(payload, bytes)
    assert payload.startswith(MAGIC)
    assert SMTP_PASSWORD.encode() not in payload
    stored = accounts.read("local-owner")
    assert stored["provider"] == "smtp"
    assert stored["password"] == SMTP_PASSWORD

    # A blank password keeps the saved password for the same host and username,
    # even when the port changes. A new host or username needs the password again.
    async with make_client() as client:
        kept = await client.put(
            "/api/email/settings",
            json={
                "provider": "smtp",
                "host": "smtp.gmail.com",
                "port": 587,
                "username": SMTP_USERNAME,
                "tls": True,
                "from_email": SMTP_USERNAME,
                "from_name": "Hilal B.",
            },
        )
        changed_host = await client.put(
            "/api/email/settings",
            json={
                "provider": "smtp",
                "host": "mail.example.com",
                "port": 465,
                "username": SMTP_USERNAME,
                "from_email": SMTP_USERNAME,
            },
        )
        changed_username = await client.put(
            "/api/email/settings",
            json={
                "provider": "smtp",
                "host": "smtp.gmail.com",
                "port": 465,
                "username": "other@gmail.com",
                "from_email": SMTP_USERNAME,
            },
        )
        bad_port = await client.put(
            "/api/email/settings",
            json={
                "provider": "smtp",
                "host": "smtp.gmail.com",
                "port": 70000,
                "username": SMTP_USERNAME,
                "password": SMTP_PASSWORD,
                "from_email": SMTP_USERNAME,
            },
        )
        bad_host = await client.put(
            "/api/email/settings",
            json={
                "provider": "smtp",
                "host": "smtp.gmail.com:465",
                "port": 465,
                "username": SMTP_USERNAME,
                "password": SMTP_PASSWORD,
                "from_email": SMTP_USERNAME,
            },
        )
        switch_without_key = await client.put(
            "/api/email/settings",
            json={
                "provider": "resend",
                "from_email": "owner@example.com",
                "from_name": "Hilal",
            },
        )
    assert kept.status_code == 200
    assert kept.json()["port"] == 587
    assert kept.json()["from_name"] == "Hilal B."
    assert kept.json()["password_set"] is True
    assert accounts.read("local-owner")["password"] == SMTP_PASSWORD
    assert changed_host.status_code == 422
    assert changed_username.status_code == 422
    assert bad_port.status_code == 422
    assert bad_host.status_code == 422
    assert switch_without_key.status_code == 422
    assert accounts.read("local-owner")["port"] == 587

    async with make_client() as client:
        removed = await client.delete("/api/email/settings")
        after = await client.get("/api/email/settings")
    assert removed.status_code == 204
    assert after.json()["configured"] is False
    assert after.json()["provider"] == "resend"
    assert after.json()["password_set"] is False
    assert after.json()["masked_password"] == ""


@pytest.mark.anyio
async def test_smtp_send_is_blocked_without_approval_or_current_revision(
    tmp_path, monkeypatch
) -> None:
    store, accounts = wire(tmp_path, FakePool([DRAFT_JSON]))
    configure_smtp_account(accounts)
    events, sent = install_fake_smtp(monkeypatch)

    async with make_client() as client:
        draft = (
            await client.post(
                "/api/email/drafts",
                json={"instruction": "follow up with the client about the invoice"},
            )
        ).json()
        no_flag = await client.post(
            f"/api/email/{draft['id']}/send",
            json={"revision": draft["revision"]},
        )
        false_flag = await client.post(
            f"/api/email/{draft['id']}/send",
            json={"approved": False, "revision": draft["revision"]},
        )
        edited = (
            await client.patch(
                f"/api/email/{draft['id']}",
                json={"body": "A new body waiting for a fresh review."},
            )
        ).json()
        stale = await client.post(
            f"/api/email/{draft['id']}/send",
            json={"approved": True, "revision": draft["revision"]},
        )

    assert no_flag.status_code == 409
    assert "not approved" in no_flag.json()["detail"].lower()
    assert false_flag.status_code == 409
    assert stale.status_code == 409
    assert "changed" in stale.json()["detail"].lower()
    assert events == []
    assert sent == []
    saved = store.get_email(draft["id"])
    assert saved["status"] == "draft"
    assert saved["body"] == edited["body"]


@pytest.mark.anyio
async def test_smtp_send_success_with_mocked_smtp(tmp_path, monkeypatch) -> None:
    store, accounts = wire(tmp_path, FakePool([DRAFT_JSON]))
    configure_smtp_account(accounts)
    events, sent = install_fake_smtp(monkeypatch)

    def resend_must_not_run(*args, **kwargs):
        raise AssertionError("Resend must not be called for an SMTP account.")

    monkeypatch.setattr(email_service.httpx, "post", resend_must_not_run)

    async with make_client() as client:
        draft = (
            await client.post(
                "/api/email/drafts",
                json={"instruction": "follow up with the client about the invoice"},
            )
        ).json()
        edited = (
            await client.patch(
                f"/api/email/{draft['id']}",
                json={
                    "to": "sam@client.example",
                    "subject": "Invoice 1042 follow-up",
                    "body": "Hi Sam,\n\nA quick note about invoice 1042.\n\nBest,\nHilal",
                },
            )
        ).json()
        response = await client.post(
            f"/api/email/{draft['id']}/send",
            json={"approved": True, "revision": edited["revision"]},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "sent"
    assert body["sent_at"] is not None
    assert body["error"] is None
    assert body["provider_message_id"] is None
    assert SMTP_PASSWORD not in response.text
    assert (
        "ssl",
        "connect",
        "smtp.gmail.com",
        465,
        email_service.SMTP_TIMEOUT_SECONDS,
        True,
    ) in events
    assert ("ssl", "login", SMTP_USERNAME, SMTP_PASSWORD) in events
    assert ("ssl", "quit") in events
    assert not any(event[1] == "starttls" for event in events)
    assert len(sent) == 1
    message = sent[0]
    assert message["From"] == f"Hilal <{SMTP_USERNAME}>"
    assert message["To"] == "sam@client.example"
    assert message["Subject"] == "Invoice 1042 follow-up"
    assert message.get_content_type() == "text/plain"
    assert "A quick note about invoice 1042." in message.get_content()
    assert store.get_email(draft["id"])["status"] == "sent"


@pytest.mark.anyio
async def test_smtp_port_587_uses_starttls_and_tls_can_be_turned_off(
    tmp_path, monkeypatch
) -> None:
    _, accounts = wire(tmp_path, FakePool([DRAFT_JSON, DRAFT_JSON]))
    configure_smtp_account(accounts, port=587, tls=True)
    events, sent = install_fake_smtp(monkeypatch)

    async with make_client() as client:
        first = (
            await client.post(
                "/api/email/drafts",
                json={"instruction": "follow up with the client about the invoice"},
            )
        ).json()
        first_send = await client.post(
            f"/api/email/{first['id']}/send",
            json={"approved": True, "revision": first["revision"]},
        )
        updated = await client.put(
            "/api/email/settings",
            json={
                "provider": "smtp",
                "host": "smtp.gmail.com",
                "port": 587,
                "username": SMTP_USERNAME,
                "tls": False,
                "from_email": SMTP_USERNAME,
                "from_name": "Hilal",
            },
        )
        second = (
            await client.post(
                "/api/email/drafts",
                json={"instruction": "send a second follow-up about the invoice"},
            )
        ).json()
        second_send = await client.post(
            f"/api/email/{second['id']}/send",
            json={"approved": True, "revision": second["revision"]},
        )

    assert first_send.status_code == 200
    assert second_send.status_code == 200
    assert updated.status_code == 200
    assert updated.json()["tls"] is False
    first_quit = events.index(("plain", "quit")) + 1
    first_events = events[:first_quit]
    second_events = events[first_quit:]
    assert (
        "plain",
        "connect",
        "smtp.gmail.com",
        587,
        email_service.SMTP_TIMEOUT_SECONDS,
    ) in first_events
    assert sum(1 for event in first_events if event[1] == "starttls") == 1
    assert ("plain", "starttls", True) in first_events
    assert ("plain", "login", SMTP_USERNAME, SMTP_PASSWORD) in first_events
    assert not any(event[1] == "starttls" for event in second_events)
    assert ("plain", "login", SMTP_USERNAME, SMTP_PASSWORD) in second_events
    assert len(sent) == 2


@pytest.mark.anyio
async def test_smtp_auth_failure_records_a_clear_error_and_releases_the_claim(
    tmp_path, monkeypatch
) -> None:
    store, accounts = wire(tmp_path, FakePool([DRAFT_JSON]))
    configure_smtp_account(accounts)
    login_error = smtplib.SMTPAuthenticationError(
        535,
        b"5.7.8 Username and Password not accepted. Learn more at https://support.google.com/mail/?p=BadCredentials",
    )
    events, sent = install_fake_smtp(monkeypatch, login_error=login_error)

    async with make_client() as client:
        draft = (
            await client.post(
                "/api/email/drafts",
                json={"instruction": "follow up with the client about the invoice"},
            )
        ).json()
        failed = await client.post(
            f"/api/email/{draft['id']}/send",
            json={"approved": True, "revision": draft["revision"]},
        )
        assert failed.status_code == 502
        detail = failed.json()["detail"]
        assert "username or password" in detail.lower()
        assert "app password" in detail.lower()
        assert "5.7.8" not in detail
        assert "support.google.com" not in detail
        assert SMTP_PASSWORD not in detail
        saved = store.get_email(draft["id"])
        assert saved["status"] == "failed"
        assert saved["error"] == detail
        assert saved["sent_at"] is None
        assert sent == []
        assert ("ssl", "quit") in events

        # The send claim was released, so the failed row can be edited again.
        edited = await client.patch(
            f"/api/email/{draft['id']}",
            json={"body": "Edited after the auth failure."},
        )
        assert edited.status_code == 200
        assert edited.json()["status"] == "draft"
        assert edited.json()["error"] is None


def _start_plain_smtp_stub(*, advertise_starttls: bool = False):
    """A loopback plain SMTP listener with no AUTH or mail support."""
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    port = server.getsockname()[1]
    commands: list[str] = []

    def serve() -> None:
        try:
            connection, _ = server.accept()
            with connection:
                reader = connection.makefile("rb")
                connection.sendall(b"220 localhost ESMTP\r\n")
                line = reader.readline()
                while line:
                    command = line.decode("ascii", "replace").strip()
                    commands.append(command)
                    upper = command.upper()
                    if upper.startswith("EHLO"):
                        if advertise_starttls:
                            connection.sendall(b"250-localhost\r\n250 STARTTLS\r\n")
                        else:
                            connection.sendall(b"250-localhost\r\n250 HELP\r\n")
                    elif upper.startswith("QUIT"):
                        connection.sendall(b"221 Bye\r\n")
                        break
                    else:
                        connection.sendall(b"500 Not supported\r\n")
                    line = reader.readline()
        except OSError:
            pass
        finally:
            try:
                server.close()
            except OSError:
                pass

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    return port, commands, thread


def test_real_smtp_stalled_server_is_reported_as_a_timeout() -> None:
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    port = server.getsockname()[1]
    release = threading.Event()
    accepted = threading.Event()

    def stall() -> None:
        try:
            connection, _ = server.accept()
            accepted.set()
            release.wait(timeout=5)
            connection.close()
        except OSError:
            pass
        finally:
            try:
                server.close()
            except OSError:
                pass

    thread = threading.Thread(target=stall, daemon=True)
    thread.start()
    config = {
        "provider": "smtp",
        "host": "127.0.0.1",
        "port": port,
        "username": "user@example.com",
        "password": "smtp-secret-password",
        "tls": False,
    }
    try:
        with pytest.raises(email_service.EmailSendError) as caught:
            email_service.test_smtp_connection(config, timeout=1.0)
    finally:
        release.set()
        thread.join(timeout=2)
    message = str(caught.value)
    assert "did not answer in time" in message.lower()
    assert "closed the connection" not in message.lower()
    assert "smtp-secret-password" not in message
    assert accepted.is_set()
    assert not thread.is_alive()


def test_real_smtp_server_without_starttls_fails_plainly_without_auth() -> None:
    port, commands, thread = _start_plain_smtp_stub(advertise_starttls=False)
    config = {
        "provider": "smtp",
        "host": "127.0.0.1",
        "port": port,
        "username": "user@example.com",
        "password": "smtp-secret-password",
        "tls": True,
    }
    try:
        with pytest.raises(email_service.EmailSendError) as caught:
            email_service.test_smtp_connection(config, timeout=1.0)
    finally:
        thread.join(timeout=2)
    message = str(caught.value)
    assert "does not support this tls or sign-in method" in message.lower()
    assert "starttls extension" not in message.lower()
    assert "smtp-secret-password" not in message
    assert not any(
        command.upper().startswith(("AUTH", "DATA", "MAIL")) for command in commands
    )
    assert not thread.is_alive()


def test_smtp_tls_failure_message_is_plain(monkeypatch) -> None:
    def fail_ssl(*args, **kwargs):
        raise ssl.SSLError(
            1, "[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed"
        )

    monkeypatch.setattr(email_service.smtplib, "SMTP_SSL", fail_ssl)
    config = {
        "provider": "smtp",
        "host": "smtp.example.com",
        "port": 465,
        "username": "owner@example.com",
        "password": "smtp-secret-password",
        "tls": True,
    }
    with pytest.raises(email_service.EmailSendError) as caught:
        email_service.test_smtp_connection(config, timeout=1.0)
    message = str(caught.value)
    assert "secure tls connection" in message.lower()
    assert "port 465 uses implicit tls" in message.lower()
    assert "certificate_verify_failed" not in message.lower()
    assert "smtp-secret-password" not in message


@pytest.mark.anyio
async def test_smtp_message_rejection_records_a_plain_error(
    tmp_path, monkeypatch
) -> None:
    store, accounts = wire(tmp_path, FakePool([DRAFT_JSON]))
    configure_smtp_account(accounts)
    send_error = smtplib.SMTPDataError(550, b"5.7.1 Message rejected as spam")
    events, sent = install_fake_smtp(monkeypatch, send_error=send_error)

    async with make_client() as client:
        draft = (
            await client.post(
                "/api/email/drafts",
                json={"instruction": "follow up with the client about the invoice"},
            )
        ).json()
        failed = await client.post(
            f"/api/email/{draft['id']}/send",
            json={"approved": True, "revision": draft["revision"]},
        )

    assert failed.status_code == 502
    detail = failed.json()["detail"]
    assert "rejected the message" in detail.lower()
    assert "5.7.1" not in detail
    assert "spam" not in detail
    saved = store.get_email(draft["id"])
    assert saved["status"] == "failed"
    assert saved["error"] == detail
    assert len(sent) == 1
    assert ("ssl", "quit") in events


@pytest.mark.anyio
async def test_smtp_test_connection_authenticates_without_sending(
    tmp_path, monkeypatch
) -> None:
    _, accounts = wire(tmp_path)
    configure_smtp_account(accounts)
    events, sent = install_fake_smtp(monkeypatch)

    async with make_client() as client:
        response = await client.post(
            "/api/email/settings/test",
            json={
                "host": "smtp.gmail.com",
                "port": 465,
                "username": SMTP_USERNAME,
                "password": None,
                "tls": True,
            },
        )
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert "smtp.gmail.com" in body["message"]
    assert "No email was sent" in body["message"]
    assert SMTP_PASSWORD not in response.text
    assert (
        "ssl",
        "connect",
        "smtp.gmail.com",
        465,
        email_service.SMTP_TEST_TIMEOUT_SECONDS,
        True,
    ) in events
    assert ("ssl", "login", SMTP_USERNAME, SMTP_PASSWORD) in events
    assert sent == []
    assert accounts.read("local-owner")["password"] == SMTP_PASSWORD

    # Unsaved details can be tested with an explicit password. No account is created.
    async with make_client() as client:
        explicit = await client.post(
            "/api/email/settings/test",
            json={
                "host": "smtp.example.com",
                "port": 587,
                "username": "me@example.com",
                "password": "explicit-test-secret",
                "tls": True,
            },
        )
        missing_password = await client.post(
            "/api/email/settings/test",
            json={
                "host": "smtp.example.com",
                "port": 465,
                "username": "me@example.com",
                "password": None,
                "tls": True,
            },
        )
    assert explicit.status_code == 200
    assert ("plain", "starttls", True) in events
    assert sent == []
    assert missing_password.status_code == 422
    assert "password" in missing_password.json()["detail"].lower()
    assert accounts.read("local-owner")["username"] == SMTP_USERNAME


@pytest.mark.anyio
async def test_smtp_test_connection_failure_is_plain_and_never_sends(
    tmp_path, monkeypatch
) -> None:
    wire(tmp_path)
    login_error = smtplib.SMTPAuthenticationError(
        535,
        b"5.7.8 Username and Password not accepted. Learn more at https://support.google.com/mail/?p=BadCredentials",
    )
    events, sent = install_fake_smtp(monkeypatch, login_error=login_error)

    async with make_client() as client:
        failed = await client.post(
            "/api/email/settings/test",
            json={
                "host": "smtp.gmail.com",
                "port": 465,
                "username": SMTP_USERNAME,
                "password": SMTP_PASSWORD,
                "tls": True,
            },
        )

    assert failed.status_code == 502
    detail = failed.json()["detail"]
    assert "username or password" in detail.lower()
    assert "app password" in detail.lower()
    assert "5.7.8" not in detail
    assert "support.google.com" not in detail
    assert SMTP_PASSWORD not in detail
    assert sent == []
    assert ("ssl", "quit") in events
