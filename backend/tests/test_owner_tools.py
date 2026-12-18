"""Owner-only inspection, audited safe fixes and approval-gated proposals."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.auth import get_user_store
from app.api.chat import get_gateway, get_memory_store, get_store
from app.core.config import settings
from app.db import LOCAL_USER_ID, connect
from app.main import create_app
from app.services.auth_store import UserStore
from app.services.chat_store import ChatStore
from app.services.email_store import EmailAccountStore
from app.services.memory_store import MemoryStore
from app.services.model_gateway import ModelGateway
from app.services.owner_jobs import process_owner_jobs
from app.services.owner_store import OwnerStore
from app.services.owner_tools import (
    OWNER_ACTION_TOOL_NAMES,
    OWNER_READ_TOOL_NAMES,
    OWNER_TOOL_NAMES,
    OwnerToolExecutor,
)
from app.services.personal_store import PersonalStore
from app.services.reminders import ReminderStore
from app.services.request_log_store import RequestLogStore
from app.services.tool_run_store import ToolRunStore
from app.services.web_tools import (
    OWNER_MAX_TOOL_CALLS,
    TOOL_SCHEMAS,
    WebToolbox,
)

FIXED_NOW = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)
TOOL_SCHEMA_NAMES = {"web_search", "read_url", "read_my_vision", "generate_image"}


def build_hosted(tmp_path: Path):
    app = create_app([], auth_required=True)
    app.state.setup_token = ""
    app.state.keys_dir = str(tmp_path / "keys")
    database = tmp_path / "owner-tools.db"
    app.state.database_path = str(database)
    app.dependency_overrides[get_user_store] = lambda: UserStore(database)
    return app, database


def client_for(app) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def signup(client: AsyncClient, email: str) -> dict:
    response = await client.post(
        "/api/auth/signup",
        json={"email": email, "password": "a-good-password"},
    )
    assert response.status_code == 201, response.text
    return response.json()


def tool_call(call_id: str, name: str, arguments: dict) -> dict:
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(arguments)},
    }


class ScriptedPool:
    def __init__(self, script: list, *, stats: dict | None = None) -> None:
        self.script = list(script)
        self.calls: list[dict] = []
        self.stats = stats or {}

    def has_keys(self) -> bool:
        return True

    def get_dashboard_stats(self) -> dict:
        return dict(self.stats)

    def chat(self, messages, compress=True, tools=None):
        self.calls.append(
            {
                "messages": [dict(message) for message in messages],
                "compress": compress,
                "tools": tools,
            }
        )
        if not self.script:
            return {"reply": "Done."}
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def system_contents(call: dict) -> list[str]:
    return [
        str(message.get("content") or "")
        for message in call["messages"]
        if message.get("role") == "system"
    ]


def offered_names(call: dict) -> set[str]:
    return {
        item["function"]["name"]
        for item in (call["tools"] or [])
        if isinstance(item, dict) and isinstance(item.get("function"), dict)
    }


@pytest.fixture(autouse=True)
def _isolated_pools(tmp_path, monkeypatch):
    from app.services import nexus_router

    monkeypatch.setattr(settings, "keys_path", str(tmp_path / "legacy-keys.json"))
    nexus_router._user_pools.clear()
    yield
    nexus_router._user_pools.clear()


# ---------------------------------------------------------------- read tools


def test_read_tools_list_live_routes_and_schema_without_any_write(tmp_path) -> None:
    database = tmp_path / "schema.db"
    app = create_app([], auth_required=False)
    executor = OwnerToolExecutor(
        database_path=str(database),
        user_id=LOCAL_USER_ID,
        app=app,
        http_get=lambda *args, **kwargs: SimpleNamespace(
            status_code=200, json=lambda: {"status": "ok"}
        ),
    )

    routes = executor.execute("inspect_api_routes", {"search": "fix-proposals"})
    assert routes.ok is True, routes.content
    assert "GET /api/fix-proposals" in routes.content
    assert "POST /api/fix-proposals/{proposal_id}/approve" in routes.content
    assert "POST /api/fix-proposals/{proposal_id}/reject" in routes.content
    assert "—" in routes.content
    assert routes.result_count >= 3

    health_routes = executor.execute(
        "inspect_api_routes", {"search": "health", "method": "GET"}
    )
    assert health_routes.ok is True
    assert "GET /api/health" in health_routes.content
    assert "POST /api/health" not in health_routes.content

    public_site = executor.execute(
        "inspect_api_routes", {"search": "/s/{slug}"}
    )
    assert public_site.ok is True
    assert "GET /s/{slug}" in public_site.content

    schema = executor.execute("inspect_database_schema", {})
    assert schema.ok is True
    for table in (
        "users",
        "fix_proposals",
        "owner_jobs",
        "owner_audit_log",
        "knowledge_entries",
    ):
        assert table in schema.content
    assert schema.result_count >= 20

    proposal_schema = executor.execute(
        "inspect_database_schema", {"table": "fix_proposals"}
    )
    assert proposal_schema.ok is True
    assert "fix_proposals (" in proposal_schema.content
    assert "exact_change TEXT (NOT NULL)" in proposal_schema.content
    assert "risk TEXT (NOT NULL)" in proposal_schema.content
    assert "status TEXT (NOT NULL)" in proposal_schema.content
    assert "id TEXT (PK)" in proposal_schema.content

    injection = executor.execute(
        "inspect_database_schema", {"table": "users; DROP TABLE users"}
    )
    assert injection.ok is False
    assert "No table matched" in injection.content
    users_after = executor.execute("inspect_database_schema", {"table": "users"})
    assert users_after.ok is True
    assert "password_hash TEXT" in users_after.content


def test_owner_settings_mask_every_secret_and_never_show_key_values(
    tmp_path, monkeypatch
) -> None:
    database = tmp_path / "settings.db"
    users = UserStore(database)
    users.ensure_local_user()
    users.set_name(LOCAL_USER_ID, "Hilal")
    users.set_personality(LOCAL_USER_ID, "Short and direct.")
    server_secret = "test-server-secret-0123456789abcdef-XYZ"
    gateway_key = "sk-gateway-secret-123456789"
    tavily_key = "tvly-tavily-secret-987654321"
    jina_key = "jina-secret-555555555"
    sso_secret = "sso-secret-zzz999999"
    email_key = "re_email_secret_123456789"
    setup_token = "setup-token-secret-777"
    vapid_private = "vapid-private-secret-xyz"
    leaked_from_stats = "SHOULD_NOT_LEAK_FROM_STATS"

    monkeypatch.setenv("OMNIROUTE_API_KEY", gateway_key)
    monkeypatch.setenv("TAVILY_API_KEY", tavily_key)
    monkeypatch.setenv("JINA_API_KEY", jina_key)
    monkeypatch.setenv("NEXUS_OMNIROUTE_SSO_SECRET", sso_secret)
    monkeypatch.setenv("OMNIROUTE_PUBLIC_URL", "https://nexus-route.test")
    monkeypatch.setattr(settings, "secret_key", "settings-secret-key-abc123")
    monkeypatch.setattr(settings, "setup_token", setup_token)
    monkeypatch.setattr(settings, "vapid_private_key", vapid_private)
    monkeypatch.setattr(settings, "vapid_public_key", "vapid-public-key-ok")
    monkeypatch.setattr(settings, "vapid_subject", "mailto:owner@example.com")

    EmailAccountStore(database, server_secret).save(
        LOCAL_USER_ID,
        provider="resend",
        api_key=email_key,
        from_email="owner@example.com",
        from_name="Hilal",
    )
    pool = ScriptedPool(
        [],
        stats={
            "mode": "task",
            "active_keys": 1,
            "total_keys": 2,
            "total_requests": 9,
            "last_provider": "gemini",
            "providers": [{"provider": "gemini", "name": "Gemini"}, {"provider": "openrouter"}],
            "keys": [{"api_key": leaked_from_stats, "label": leaked_from_stats}],
        },
    )
    executor = OwnerToolExecutor(
        database_path=str(database),
        user_id=LOCAL_USER_ID,
        key_pool=pool,
        secret_key=server_secret,
        auth_required=False,
    )

    outcome = executor.execute("inspect_settings", {})
    assert outcome.ok is True, outcome.content
    text = outcome.content
    assert "every secret is masked" in text
    assert "Hilal" in text
    assert "Short and direct." in text
    assert "owner@example.com" in text
    assert "Key Pool" in text
    assert "gemini" in text
    assert "active keys: 1" in text
    assert "total keys: 2" in text
    for secret in (
        server_secret,
        gateway_key,
        tavily_key,
        jina_key,
        sso_secret,
        email_key,
        setup_token,
        vapid_private,
        "settings-secret-key-abc123",
        leaked_from_stats,
    ):
        assert secret not in text
    assert "••••••••" in text
    assert "re_email_secret_123456789" not in text


def test_logs_and_errors_are_owner_scoped_and_secret_values_are_scrubbed(
    tmp_path, monkeypatch
) -> None:
    database = tmp_path / "logs.db"
    secret = "sk-log-secret-1234567890"
    server_secret = "test-server-secret-0123456789abcdef-XYZ"
    stored_email_key = "re_stored_email_secret_123456"
    stored_pool_key = "custom-provider-raw-key-ABCDEF1234567890"
    stored_header_secret = "header-secret-value-987654"
    raw_password = "raw-password-secret-456789"
    monkeypatch.setenv("OMNIROUTE_API_KEY", secret)
    UserStore(database).ensure_local_user()
    EmailAccountStore(database, server_secret).save(
        LOCAL_USER_ID,
        provider="resend",
        api_key=stored_email_key,
        from_email="owner@example.com",
    )

    class StoredPool:
        def _entries(self):
            return (
                {},
                [
                    {
                        "id": "custom-key",
                        "provider": "custom",
                        "api_key": stored_pool_key,
                        "headers": {"X-Api-Key": stored_header_secret},
                    }
                ],
            )

    runs = ToolRunStore(database)
    runs.log(
        user_id=LOCAL_USER_ID,
        conversation_id="conv-owner",
        tool="web_search",
        query="owner safe query",
        status="ok",
        detail="1 result",
        result_count=1,
    )
    runs.log(
        user_id=LOCAL_USER_ID,
        conversation_id="conv-owner",
        tool="web_search",
        query="owner broken query",
        status="error",
        detail=(
            f"Auth failed with key {secret}, stored {stored_pool_key}, "
            f"email {stored_email_key}, header {stored_header_secret}, "
            f"password={raw_password}"
        ),
    )
    runs.log(
        user_id="other-user",
        conversation_id="conv-other",
        tool="web_search",
        query="OTHER TOOL QUERY",
        status="error",
        detail="OTHER ACCOUNT ERROR",
    )

    logs = RequestLogStore(database)
    logs.record(
        LOCAL_USER_ID,
        provider="gemini",
        provider_name="Gemini",
        model="gemini-test",
        status="error",
        error="owner router boom",
    )
    logs.record(
        "other-user",
        provider="openrouter",
        provider_name="OpenRouter",
        model="other-model",
        status="error",
        error="OTHER_ROUTER_BOOM",
    )

    stamp = "2026-12-16T10:00:00+00:00"
    with connect(database) as connection:
        connection.execute(
            "INSERT INTO built_sites (id, user_id, title, prompt, status, error,"
            " created_at, updated_at) VALUES (?, ?, ?, ?, 'failed', ?, ?, ?)",
            ("site-owner", LOCAL_USER_ID, "Owner site boom", "p", "Owner build error", stamp, stamp),
        )
        connection.execute(
            "INSERT INTO built_sites (id, user_id, title, prompt, status, error,"
            " created_at, updated_at) VALUES (?, ?, ?, ?, 'failed', ?, ?, ?)",
            ("site-other", "other-user", "OTHER_SITE_BOOM", "p", "OTHER_SITE_ERROR", stamp, stamp),
        )
        connection.execute(
            "INSERT INTO emails (id, user_id, instruction, recipient, subject, body,"
            " status, error, created_at, updated_at) VALUES (?, ?, 'x', 'a@b.test',"
            " ?, 'body', 'failed', ?, ?, ?)",
            ("mail-owner", LOCAL_USER_ID, "Owner email boom", "Owner mail error", stamp, stamp),
        )
        connection.execute(
            "INSERT INTO emails (id, user_id, instruction, recipient, subject, body,"
            " status, error, created_at, updated_at) VALUES (?, ?, 'x', 'a@b.test',"
            " ?, 'body', 'failed', ?, ?, ?)",
            ("mail-other", "other-user", "OTHER_EMAIL_BOOM", "OTHER_EMAIL_ERROR", stamp, stamp),
        )
        connection.commit()

    store = OwnerStore(database)
    owner_job = store.create_job(LOCAL_USER_ID, kind="health_check", title="Owner failed job")
    claimed = store.claim_jobs()
    assert [job["id"] for job in claimed] == [owner_job["id"]]
    store.finish_job(owner_job["id"], ok=False, error="owner job boom")
    other_job = store.create_job("other-user", kind="health_check", title="Other failed job")
    claimed = store.claim_jobs()
    assert [job["id"] for job in claimed] == [other_job["id"]]
    store.finish_job(other_job["id"], ok=False, error="OTHER_JOB_BOOM")

    stamp_turn = "2026-12-16T11:00:00+00:00"
    with connect(database) as connection:
        connection.execute(
            "INSERT INTO conversations (id, user_id, title, created_at, updated_at)"
            " VALUES ('conv-owner-chat', ?, 'Owner thread', ?, ?)",
            (LOCAL_USER_ID, stamp_turn, stamp_turn),
        )
        connection.execute(
            "INSERT INTO messages (conversation_id, role, content, source, unread,"
            " created_at) VALUES ('conv-owner-chat', 'user', 'Owner chat turn marker',"
            " NULL, 0, ?)",
            (stamp_turn,),
        )
        connection.execute(
            "INSERT INTO conversations (id, user_id, title, created_at, updated_at)"
            " VALUES ('conv-other-chat', 'other-user', 'Other thread', ?, ?)",
            (stamp_turn, stamp_turn),
        )
        connection.execute(
            "INSERT INTO messages (conversation_id, role, content, source, unread,"
            " created_at) VALUES ('conv-other-chat', 'user', 'OTHER_CHAT_TURN',"
            " NULL, 0, ?)",
            (stamp_turn,),
        )
        connection.commit()

    executor = OwnerToolExecutor(
        database_path=str(database),
        user_id=LOCAL_USER_ID,
        key_pool=StoredPool(),
        secret_key=server_secret,
    )

    errors = executor.execute("inspect_logs", {"kind": "errors", "limit": 30})
    assert errors.ok is True
    for owner_text in (
        "owner broken query",
        "owner router boom",
        "Owner site boom",
        "Owner mail error",
        "owner job boom",
    ):
        assert owner_text in errors.content
    for other_text in (
        "OTHER TOOL QUERY",
        "OTHER ACCOUNT ERROR",
        "OTHER_ROUTER_BOOM",
        "OTHER_SITE_BOOM",
        "OTHER_EMAIL_BOOM",
        "OTHER_EMAIL_ERROR",
        "OTHER_JOB_BOOM",
        "Other failed job",
    ):
        assert other_text not in errors.content
    for leaked in (
        secret,
        stored_pool_key,
        stored_email_key,
        stored_header_secret,
        raw_password,
    ):
        assert leaked not in errors.content
    assert "••••••••" in errors.content

    turns = executor.execute("inspect_logs", {"kind": "turns", "limit": 20})
    assert "owner safe query" in turns.content
    assert "Owner chat turn marker" in turns.content
    assert "OTHER TOOL QUERY" not in turns.content
    assert "OTHER_CHAT_TURN" not in turns.content

    jobs = executor.execute("inspect_logs", {"kind": "jobs", "limit": 20})
    assert owner_job["id"] in jobs.content
    assert other_job["id"] not in jobs.content
    assert "OTHER_JOB_BOOM" not in jobs.content

    bad = executor.execute("inspect_logs", {"kind": "everything"})
    assert bad.ok is False
    assert "Choose a log kind" in bad.content


def test_health_tool_reports_backend_and_nexus_route(tmp_path, monkeypatch) -> None:
    database = tmp_path / "health.db"
    UserStore(database).ensure_local_user()
    monkeypatch.setenv("OMNIROUTE_PUBLIC_URL", "https://nexus-route.test")
    called: list[tuple[str, dict]] = []

    def healthy_get(url: str, **kwargs):
        called.append((url, kwargs))
        return SimpleNamespace(status_code=200, json=lambda: {"status": "ok"})

    pool = ScriptedPool(
        [],
        stats={
            "mode": "task",
            "active_keys": 2,
            "total_keys": 3,
            "total_requests": 11,
            "last_provider": "gemini",
            "providers": [],
        },
    )
    executor = OwnerToolExecutor(
        database_path=str(database),
        user_id=LOCAL_USER_ID,
        key_pool=pool,
        http_get=healthy_get,
    )
    outcome = executor.execute("inspect_health", {})
    assert outcome.ok is True
    assert "nexus-backend: ok" in outcome.content
    assert "database backend local is connected" in outcome.content
    assert "2 active of 3" in outcome.content
    assert "last provider gemini" in outcome.content
    assert "nexus-route: ok" in outcome.content
    assert "health endpoint /api/health answered ok" in outcome.content
    assert called and called[0][0] == "https://nexus-route.test/api/health"

    def offline_get(url: str, **kwargs):
        raise RuntimeError("network unavailable")

    offline = OwnerToolExecutor(
        database_path=str(database),
        user_id=LOCAL_USER_ID,
        http_get=offline_get,
    )
    down = offline.execute("inspect_health", {})
    assert down.ok is True
    assert "nexus-route: unreachable" in down.content
    assert "could not be reached" in down.content

    bad_route = OwnerToolExecutor(
        database_path=str(database),
        user_id=LOCAL_USER_ID,
        http_get=lambda *args, **kwargs: SimpleNamespace(
            status_code=503, json=lambda: {"status": "degraded"}
        ),
    ).execute("inspect_health", {})
    assert "nexus-route: unhealthy" in bad_route.content
    assert "HTTP 503" in bad_route.content


def test_search_my_knowledge_returns_only_owner_records(tmp_path) -> None:
    database = tmp_path / "knowledge.db"
    UserStore(database).ensure_local_user()
    owner = LOCAL_USER_ID
    other = "other-user"
    MemoryStore(database).remember("Owner loves zebra analytics", owner)
    MemoryStore(database).remember("Other zebra secret memory", other)
    personal = PersonalStore(database)
    personal.create_note(title="Zebra plan", body="Owner zebra note details", user_id=owner)
    personal.create_note(title="Other zebra plan", body="Other zebra note details", user_id=other)
    with connect(database) as connection:
        for note_id, user_id, question, answer in (
            ("research-owner", owner, "How do zebras help?", "Owner zebra research answer"),
            ("research-other", other, "Other zebra question", "Other zebra research answer"),
        ):
            connection.execute(
                "INSERT INTO research_notes (id, user_id, question, answer, sources_json,"
                " created_at, updated_at) VALUES (?, ?, ?, ?, '[]', ?, ?)",
                (note_id, user_id, question, answer, FIXED_NOW.isoformat(), FIXED_NOW.isoformat()),
            )
        for user_id, title, content in (
            (owner, "Owner zebra doc", "Owner zebra document content"),
            (other, "Other zebra doc", "Other zebra document content"),
        ):
            connection.execute(
                "INSERT INTO knowledge_entries (user_id, slug, title, content, updated_at)"
                " VALUES (?, 'zebra-doc', ?, ?, ?)"
                " ON CONFLICT(user_id, slug) DO UPDATE SET title = excluded.title,"
                " content = excluded.content",
                (user_id, title, content, FIXED_NOW.isoformat()),
            )
        connection.commit()

    executor = OwnerToolExecutor(database_path=str(database), user_id=owner)
    outcome = executor.execute("search_my_knowledge", {"query": "what do I know about zebra"})
    assert outcome.ok is True
    assert "Owner loves zebra analytics" in outcome.content
    assert "Owner zebra note details" in outcome.content
    assert "Owner zebra research answer" in outcome.content
    assert "Owner zebra document content" in outcome.content
    for other_text in (
        "Other zebra secret memory",
        "Other zebra note details",
        "Other zebra research answer",
        "Other zebra document content",
    ):
        assert other_text not in outcome.content
    assert outcome.result_count >= 4

    missing = executor.execute("search_my_knowledge", {"query": "zzzznotfound"})
    assert missing.ok is True
    assert missing.result_count == 0
    assert "Nothing in this account's saved knowledge matched" in missing.content


# --------------------------------------------------------- low-risk self-fixes


def test_low_risk_fixes_are_audited_with_before_and_after(tmp_path) -> None:
    database = tmp_path / "actions.db"
    users = UserStore(database)
    users.ensure_local_user()
    before_user = users.get_user(LOCAL_USER_ID)
    assert before_user is not None
    conversation = ChatStore(database).create_conversation(
        "Owner chat", user_id=LOCAL_USER_ID
    )
    clock = lambda: FIXED_NOW
    executor = OwnerToolExecutor(
        database_path=str(database),
        user_id=LOCAL_USER_ID,
        conversation_id=conversation,
        timezone_name="America/Toronto",
        clock=clock,
    )
    store = OwnerStore(database)

    note = executor.execute(
        "write_internal_note",
        {"title": "Runbook", "body": "Check logs first."},
    )
    assert note.ok is True
    notes = PersonalStore(database).list_notes(LOCAL_USER_ID)
    assert [(item["title"], item["body"]) for item in notes] == [
        ("Runbook", "Check logs first.")
    ]
    audit = store.list_audit(LOCAL_USER_ID, limit=50)
    assert audit[0]["action"] == "write_internal_note"
    assert audit[0]["target"] == notes[0]["id"]
    assert audit[0]["before"] is None
    assert audit[0]["after"]["note_id"] == notes[0]["id"]
    assert audit[0]["after"]["title"] == "Runbook"
    assert audit[0]["after"]["body"] == "Check logs first."

    suggestion = executor.execute(
        "record_fix_suggestion",
        {
            "title": "Tune examples",
            "suggestion": "Add a short reminder example.",
            "reason": "Replies get long.",
        },
    )
    assert suggestion.ok is True
    notes = PersonalStore(database).list_notes(LOCAL_USER_ID)
    suggestion_note = next(
        item for item in notes if item["title"] == "Fix suggestion: Tune examples"
    )
    assert "Add a short reminder example." in suggestion_note["body"]
    assert "Reason: Replies get long." in suggestion_note["body"]
    latest = store.list_audit(LOCAL_USER_ID, limit=1)[0]
    assert latest["action"] == "record_fix_suggestion"
    assert latest["target"] == suggestion_note["id"]
    assert latest["before"] is None
    assert latest["after"]["suggestion"] == "Add a short reminder example."

    empty_title = executor.execute(
        "record_fix_suggestion",
        {"title": "", "suggestion": "Do a thing"},
    )
    assert empty_title.ok is False
    assert "title" in empty_title.content.lower()
    notes_after_empty = PersonalStore(database).list_notes(LOCAL_USER_ID)
    assert not any(
        item["title"].strip() == "Fix suggestion:" for item in notes_after_empty
    )
    latest = store.list_audit(LOCAL_USER_ID, limit=1)[0]
    assert latest["action"] == "record_fix_suggestion"
    assert latest["status"] == "error"

    rename = executor.execute(
        "update_account_config", {"key": "display_name", "value": "Hilal Shah"}
    )
    assert rename.ok is True
    assert UserStore(database).get_user(LOCAL_USER_ID).name == "Hilal Shah"
    latest = store.list_audit(LOCAL_USER_ID, limit=1)[0]
    assert latest["action"] == "update_account_config"
    assert latest["before"] == {"display_name": before_user.name}
    assert latest["after"] == {"display_name": "Hilal Shah"}

    zone = executor.execute(
        "update_account_config", {"key": "timezone", "value": "Europe/London"}
    )
    assert zone.ok is True
    assert UserStore(database).get_user(LOCAL_USER_ID).timezone == "Europe/London"
    latest = store.list_audit(LOCAL_USER_ID, limit=1)[0]
    assert latest["before"] == {"timezone": before_user.timezone}
    assert latest["after"] == {"timezone": "Europe/London"}

    personality = executor.execute(
        "update_account_config", {"key": "personality", "value": "Be brief."}
    )
    assert personality.ok is True
    assert UserStore(database).get_user(LOCAL_USER_ID).personality == "Be brief."
    latest = store.list_audit(LOCAL_USER_ID, limit=1)[0]
    assert latest["before"] == {"personality": before_user.personality}
    assert latest["after"] == {"personality": "Be brief."}

    forbidden = executor.execute(
        "update_account_config", {"key": "is_admin", "value": "0"}
    )
    assert forbidden.ok is False
    assert "Only display_name, timezone and personality" in forbidden.content
    assert UserStore(database).get_user(LOCAL_USER_ID).is_admin == 1
    latest = store.list_audit(LOCAL_USER_ID, limit=1)[0]
    assert latest["action"] == "update_account_config"
    assert latest["status"] == "error"
    assert latest["before"] is None
    assert "error" in latest["after"]

    bad_zone = executor.execute(
        "update_account_config", {"key": "timezone", "value": "Not/AZone"}
    )
    assert bad_zone.ok is False
    assert UserStore(database).get_user(LOCAL_USER_ID).timezone == "Europe/London"
    latest = store.list_audit(LOCAL_USER_ID, limit=1)[0]
    assert latest["status"] == "error"
    assert latest["before"] == {"timezone": "Europe/London"}
    assert "error" in latest["after"]

    reminder = executor.execute(
        "schedule_reminder", {"text": "Check backups", "due_in_minutes": 30}
    )
    assert reminder.ok is True
    pending = ReminderStore(database).list_pending(conversation, LOCAL_USER_ID)
    assert len(pending) == 1
    assert pending[0]["text"] == "Check backups"
    assert pending[0]["due_at"].startswith("2026-12-16T12:30")
    latest = store.list_audit(LOCAL_USER_ID, limit=1)[0]
    assert latest["action"] == "schedule_reminder"
    assert latest["before"] is None
    assert latest["after"]["reminder_id"] == pending[0]["id"]
    assert latest["after"]["text"] == "Check backups"

    no_chat = OwnerToolExecutor(
        database_path=str(database), user_id=LOCAL_USER_ID, clock=clock
    ).execute("schedule_reminder", {"text": "No chat", "due_in_minutes": 5})
    assert no_chat.ok is False
    assert "needs an open chat conversation" in no_chat.content
    latest = store.list_audit(LOCAL_USER_ID, limit=1)[0]
    assert latest["action"] == "schedule_reminder"
    assert latest["status"] == "error"

    queued = executor.execute("queue_job", {"kind": "health_check"})
    assert queued.ok is True
    refresh = executor.execute(
        "queue_job", {"kind": "refresh_knowledge", "title": "Refresh docs"}
    )
    assert refresh.ok is True
    jobs = store.list_jobs(LOCAL_USER_ID, limit=10)
    assert {job["kind"] for job in jobs} == {"health_check", "refresh_knowledge"}
    assert all(job["status"] == "queued" for job in jobs)
    latest = store.list_audit(LOCAL_USER_ID, limit=1)[0]
    assert latest["action"] == "queue_job"
    assert latest["before"] is None
    assert latest["after"]["status"] == "queued"
    assert latest["after"]["kind"] == "refresh_knowledge"

    finished = process_owner_jobs(database)
    assert len(finished) == 2
    assert all(job["status"] == "done" for job in finished)
    health_result = next(job for job in finished if job["kind"] == "health_check")
    assert health_result["result"]["database_connected"] is True
    knowledge_result = next(
        job for job in finished if job["kind"] == "refresh_knowledge"
    )
    assert knowledge_result["result"]["documents"] >= 1

    bad_job = executor.execute("queue_job", {"kind": "deploy_production"})
    assert bad_job.ok is False
    latest = store.list_audit(LOCAL_USER_ID, limit=1)[0]
    assert latest["action"] == "queue_job"
    assert latest["status"] == "error"
    assert "Allowed job kinds" in bad_job.content

    failed_job = store.create_job(
        LOCAL_USER_ID, kind="refresh_knowledge", title="Retry me"
    )
    claimed = store.claim_jobs()
    assert [job["id"] for job in claimed] == [failed_job["id"]]
    store.finish_job(failed_job["id"], ok=False, error="simulated failure")
    retried = executor.execute("retry_failed_job", {"job_id": failed_job["id"]})
    assert retried.ok is True
    assert "queued for retry" in retried.content
    assert store.get_job(failed_job["id"], LOCAL_USER_ID)["status"] == "queued"
    latest = store.list_audit(LOCAL_USER_ID, limit=1)[0]
    assert latest["action"] == "retry_failed_job"
    assert latest["target"] == failed_job["id"]
    assert latest["before"] == {
        "status": "failed",
        "attempts": 1,
        "last_error": "simulated failure",
    }
    assert latest["after"] == {"status": "queued", "attempts": 1}
    assert process_owner_jobs(database)[0]["status"] == "done"
    done_retry = executor.execute("retry_failed_job", {"job_id": failed_job["id"]})
    assert done_retry.ok is False
    assert "not failed" in done_retry.content
    latest = store.list_audit(LOCAL_USER_ID, limit=1)[0]
    assert latest["action"] == "retry_failed_job"
    assert latest["status"] == "error"

    other_job = store.create_job(
        "other-user", kind="health_check", title="Other secret job title"
    )
    claimed = store.claim_jobs()
    assert [job["id"] for job in claimed] == [other_job["id"]]
    store.finish_job(other_job["id"], ok=False, error="OTHER_JOB_SECRET_ERROR")
    foreign = executor.execute("retry_failed_job", {"job_id": other_job["id"]})
    assert foreign.ok is False
    assert "OTHER_JOB_SECRET_ERROR" not in foreign.content
    assert "Other secret job title" not in foreign.content
    assert store.get_job(other_job["id"], "other-user")["status"] == "failed"

    audit_rows = store.list_audit(LOCAL_USER_ID, limit=100)
    assert len(audit_rows) >= 12
    for row in audit_rows:
        assert row["user_id"] == LOCAL_USER_ID
        assert row["action"]
        assert row["created_at"]
        assert "before" in row and "after" in row
    assert store.list_audit("other-user", limit=10) == []
    assert all(row["action"] in OWNER_ACTION_TOOL_NAMES for row in audit_rows)


# -------------------------------------------------------------- proposals


def test_risky_changes_only_become_pending_proposals_for_owner_approval(
    tmp_path,
) -> None:
    database = tmp_path / "proposals.db"
    UserStore(database).ensure_local_user()
    executor = OwnerToolExecutor(database_path=str(database), user_id=LOCAL_USER_ID)
    store = OwnerStore(database)

    for forbidden_name in (
        "execute_sql",
        "deploy_backend",
        "delete_user_data",
        "change_provider_key",
        "edit_nexusroute_combo",
        "run_shell",
    ):
        assert forbidden_name not in OWNER_TOOL_NAMES
        blocked = executor.execute(forbidden_name, {})
        assert blocked.ok is False
        assert "Unknown owner tool" in blocked.content
    assert not any(
        "deploy" in name or "delete" in name or "sql" in name
        for name in OWNER_TOOL_NAMES
    )
    assert OWNER_READ_TOOL_NAMES.isdisjoint(OWNER_ACTION_TOOL_NAMES)
    assert store.list_audit(LOCAL_USER_ID, limit=10) == []

    proposed = executor.execute(
        "propose_fix",
        {
            "title": "Rotate the NexusRoute provider key",
            "reason": "The old Gemini key hit its quota.",
            "exact_change": "Replace only the live Gemini key in NexusRoute and never print it.",
            "risk": "high",
        },
    )
    assert proposed.ok is True
    assert "NOT executed" in proposed.content
    assert "Settings, Fix proposals" in proposed.content
    proposals = store.list_proposals(LOCAL_USER_ID)
    assert len(proposals) == 1
    proposal = proposals[0]
    assert proposal["status"] == "pending"
    assert proposal["risk"] == "high"
    assert proposal["title"] == "Rotate the NexusRoute provider key"
    assert proposal["reason"] == "The old Gemini key hit its quota."
    assert "Replace only the live Gemini key" in proposal["exact_change"]
    audit = store.list_audit(LOCAL_USER_ID, limit=1)[0]
    assert audit["action"] == "propose_fix"
    assert audit["target"] == proposal["id"]
    assert audit["before"] is None
    assert audit["after"]["status"] == "pending"
    assert audit["after"]["risk"] == "high"
    assert audit["after"]["exact_change"] == proposal["exact_change"]

    listed = executor.execute("list_fix_proposals", {"status": "pending"})
    assert listed.ok is True
    assert proposal["id"] in listed.content
    assert "Rotate the NexusRoute provider key" in listed.content

    bad = executor.execute(
        "propose_fix",
        {
            "title": "X",
            "reason": "Y",
            "exact_change": "Z",
            "risk": "extreme",
        },
    )
    assert bad.ok is False
    assert "Choose a risk level" in bad.content
    assert len(store.list_proposals(LOCAL_USER_ID)) == 1
    latest = store.list_audit(LOCAL_USER_ID, limit=1)[0]
    assert latest["action"] == "propose_fix"
    assert latest["status"] == "error"

    assert store.get_proposal(proposal["id"], "other-user") is None
    assert store.list_proposals("other-user") == []
    with pytest.raises(LookupError):
        store.decide_proposal(proposal["id"], "other-user", "approved")


@pytest.mark.anyio
async def test_owner_can_approve_or_reject_proposals_but_nothing_executes(
    tmp_path,
) -> None:
    app, database = build_hosted(tmp_path)

    async with client_for(app) as owner:
        first = await signup(owner, "owner@example.com")
        assert first["user"]["is_admin"] is True
        owner_id = first["user"]["id"]

    async with client_for(app) as other:
        second = await signup(other, "other@example.com")
        assert second["user"]["is_admin"] is False
        other_id = second["user"]["id"]

    store = OwnerStore(database)
    first_proposal = store.create_proposal(
        owner_id,
        title="Deploy the backend index fix",
        reason="Queries are slow.",
        exact_change="Add the index in db.py, run tests, deploy nexus-backend.",
        risk="medium",
    )
    second_proposal = store.create_proposal(
        owner_id,
        title="Delete old failed emails",
        reason="Cleanup.",
        exact_change="Delete failed email rows older than 90 days.",
        risk="high",
    )
    foreign_proposal = store.create_proposal(
        other_id,
        title="Other account proposal",
        reason="Not the owner's.",
        exact_change="Should never appear to the owner.",
        risk="high",
    )

    async with client_for(app) as anonymous:
        hidden = await anonymous.get("/api/fix-proposals")
    assert hidden.status_code == 403

    async with client_for(app) as other:
        await other.post(
            "/api/auth/signin",
            json={"email": "other@example.com", "password": "a-good-password"},
        )
        other_list = await other.get("/api/fix-proposals")
        other_approve = await other.post(
            f"/api/fix-proposals/{first_proposal['id']}/approve"
        )
    assert other_list.status_code == 403
    assert other_approve.status_code == 403
    assert store.get_proposal(first_proposal["id"], owner_id)["status"] == "pending"

    async with client_for(app) as owner:
        await owner.post(
            "/api/auth/signin",
            json={"email": "owner@example.com", "password": "a-good-password"},
        )
        listed = await owner.get("/api/fix-proposals")
        pending = await owner.get("/api/fix-proposals?status=pending")
        foreign_decision = await owner.post(
            f"/api/fix-proposals/{foreign_proposal['id']}/approve"
        )
        missing = await owner.post("/api/fix-proposals/fix_missing/approve")

        assert listed.status_code == 200, listed.text
        assert listed.headers["cache-control"] == "no-store"
        rows = listed.json()
        ids = [row["id"] for row in rows]
        assert first_proposal["id"] in ids
        assert second_proposal["id"] in ids
        assert foreign_proposal["id"] not in ids
        assert all(row["execution_mode"] == "manual" for row in rows)
        assert pending.status_code == 200
        assert {row["id"] for row in pending.json()} == {
            first_proposal["id"],
            second_proposal["id"],
        }
        assert foreign_decision.status_code == 404
        assert missing.status_code == 404

        approved = await owner.post(
            f"/api/fix-proposals/{first_proposal['id']}/approve",
            json={"note": "Do this in the next Code chat."},
        )
        assert approved.status_code == 200, approved.text
        body = approved.json()
        assert body["status"] == "approved"
        assert body["decision_note"] == "Do this in the next Code chat."
        assert body["decided_by"] == owner_id
        assert body["decided_at"]
        assert body["execution_mode"] == "manual"
        assert "token" not in approved.text.lower()
        assert "secret" not in approved.text.lower()

        again = await owner.post(f"/api/fix-proposals/{first_proposal['id']}/approve")
        reject_after = await owner.post(
            f"/api/fix-proposals/{first_proposal['id']}/reject"
        )
        assert again.status_code == 409
        assert reject_after.status_code == 409
        assert "already approved" in again.json()["detail"]

        rejected = await owner.post(
            f"/api/fix-proposals/{second_proposal['id']}/reject",
            json={"note": "Keep the rows for now."},
        )
        assert rejected.status_code == 200, rejected.text
        rejected_body = rejected.json()
        assert rejected_body["status"] == "rejected"
        assert rejected_body["decision_note"] == "Keep the rows for now."
        assert rejected_body["execution_mode"] == "manual"

        approved_only = await owner.get("/api/fix-proposals?status=approved")
        assert approved_only.status_code == 200
        assert [row["id"] for row in approved_only.json()] == [
            first_proposal["id"]
        ]

    final = store.get_proposal(first_proposal["id"], owner_id)
    assert final["status"] == "approved"
    assert store.get_proposal(second_proposal["id"], owner_id)["status"] == "rejected"
    assert store.get_proposal(foreign_proposal["id"], other_id)["status"] == "pending"

    audit_rows = store.list_audit(owner_id, limit=20)
    assert [row["action"] for row in audit_rows[:2]] == [
        "reject_fix_proposal",
        "approve_fix_proposal",
    ]
    assert audit_rows[0]["before"] == {"status": "pending"}
    assert audit_rows[0]["after"]["status"] == "rejected"
    assert audit_rows[1]["before"] == {"status": "pending"}
    assert audit_rows[1]["after"]["status"] == "approved"
    assert audit_rows[1]["after"]["execution_mode"] == "manual"
    assert audit_rows[1]["created_at"]
    assert store.list_audit(other_id, limit=10) == []


# ------------------------------------------------------- toolbox and chat


def test_web_toolbox_hides_and_blocks_owner_tools_for_non_owners(tmp_path) -> None:
    database = tmp_path / "toolbox.db"
    UserStore(database).ensure_local_user()
    runs = ToolRunStore(database)

    non_owner = WebToolbox(
        user_id=LOCAL_USER_ID,
        conversation_id="conv-1",
        run_store=runs,
    )
    assert {schema["function"]["name"] for schema in non_owner.schemas()} == TOOL_SCHEMA_NAMES
    blocked = non_owner.execute("propose_fix", {"title": "x"})
    assert blocked.ok is False
    assert blocked.status == "blocked"
    assert "only available to the site owner" in blocked.content
    blocked_schema = non_owner.execute("inspect_api_routes", {})
    assert blocked_schema.ok is False
    assert blocked_schema.status == "blocked"
    assert "/api/" not in blocked_schema.content
    assert OwnerStore(database).list_proposals(LOCAL_USER_ID) == []
    logs = runs.recent(LOCAL_USER_ID)
    assert [row["status"] for row in logs] == ["blocked", "blocked"]

    executor = OwnerToolExecutor(
        database_path=str(database), user_id=LOCAL_USER_ID, conversation_id="conv-1"
    )
    owner_box = WebToolbox(
        user_id=LOCAL_USER_ID,
        conversation_id="conv-1",
        run_store=runs,
        owner_tools=executor,
        max_calls=OWNER_MAX_TOOL_CALLS,
    )
    offered = {schema["function"]["name"] for schema in owner_box.schemas()}
    assert offered == TOOL_SCHEMA_NAMES | OWNER_TOOL_NAMES

    schema_result = owner_box.execute("inspect_database_schema", {"table": "fix_proposals"})
    assert schema_result.ok is True
    assert "fix_proposals" in schema_result.content
    assert owner_box.owner_context_chars_used > 0
    assert owner_box.web_context_chars_used == 0

    proposal_result = owner_box.execute(
        "propose_fix",
        {
            "title": "Change schema",
            "reason": "Need a column.",
            "exact_change": "ALTER TABLE users ADD COLUMN ...",
            "risk": "high",
        },
    )
    assert proposal_result.ok is True
    assert "NOT executed" in proposal_result.content
    assert len(OwnerStore(database).list_proposals(LOCAL_USER_ID)) == 1

    small_box = WebToolbox(
        user_id=LOCAL_USER_ID,
        conversation_id="conv-1",
        run_store=runs,
        owner_tools=executor,
        owner_context_chars=500,
    )
    first = small_box.execute("inspect_database_schema", {})
    assert first.ok is True
    assert len(first.content) <= 500
    second = small_box.execute("inspect_database_schema", {})
    assert "context is full" in second.content
    assert small_box.web_context_chars_used == 0


@pytest.mark.anyio
async def test_owner_chat_offers_owner_tools_and_can_inspect_and_propose(
    tmp_path, monkeypatch
) -> None:
    database = tmp_path / "owner-chat.db"
    monkeypatch.setenv("OMNIROUTE_API_KEY", "sk-chat-owner-secret-123456")
    app = create_app([], auth_required=False)
    app.state.keys_dir = str(tmp_path / "keys")
    app.state.database_path = str(database)
    app.dependency_overrides[get_user_store] = lambda: UserStore(database)
    store = ChatStore(database)
    app.dependency_overrides[get_store] = lambda: store
    app.dependency_overrides[get_memory_store] = lambda: MemoryStore(database)

    pool = ScriptedPool(
        [
            {
                "reply": "",
                "tool_calls": [
                    tool_call(
                        "call_schema",
                        "inspect_database_schema",
                        {"table": "fix_proposals"},
                    ),
                    tool_call(
                        "call_propose",
                        "propose_fix",
                        {
                            "title": "Rotate the live key",
                            "reason": "The live key hit its quota.",
                            "exact_change": "Replace the live key in NexusRoute.",
                            "risk": "high",
                        },
                    ),
                ],
            },
            {"reply": "I checked the schema and made a proposal for you to approve."},
        ]
    )
    gateway = ModelGateway(
        base_url="",
        api_key="",
        model="",
        key_router=pool,  # type: ignore[arg-type]
    )
    app.dependency_overrides[get_gateway] = lambda: gateway

    async with client_for(app) as client:
        response = await client.post(
            "/api/chat",
            json={"message": "Look around the site and propose a key fix."},
        )

    assert response.status_code == 200, response.text
    assert "proposal" in response.json()["reply"].lower()
    assert pool.calls, "model was never called"
    first_call = pool.calls[0]
    assert offered_names(first_call) == TOOL_SCHEMA_NAMES | OWNER_TOOL_NAMES
    policies = system_contents(first_call)
    assert any("Owner site tools are available for this reply" in text for text in policies)
    assert any("propose_fix" in text and "NEVER run directly" in text for text in policies)
    assert any("at most 8 tool calls" in text for text in policies)
    assert any("12000 characters of owner site tool text" in text for text in policies)
    assert "sk-chat-owner-secret-123456" not in "\n".join(policies)

    second_messages = pool.calls[1]["messages"]
    tool_results = [
        message["content"]
        for message in second_messages
        if message.get("role") == "tool"
    ]
    assert len(tool_results) == 2
    assert "fix_proposals" in tool_results[0]
    assert "exact_change TEXT (NOT NULL)" in tool_results[0]
    assert "OWNER SITE DATA" in tool_results[0]
    assert "NOT executed" in tool_results[1]

    proposals = OwnerStore(database).list_proposals(LOCAL_USER_ID)
    assert len(proposals) == 1
    assert proposals[0]["status"] == "pending"
    assert proposals[0]["risk"] == "high"
    audit = OwnerStore(database).list_audit(LOCAL_USER_ID)
    assert audit[0]["action"] == "propose_fix"
    assert audit[0]["target"] == proposals[0]["id"]
    run_logs = ToolRunStore(database).recent(LOCAL_USER_ID)
    assert {row["tool"] for row in run_logs} == {
        "inspect_database_schema",
        "propose_fix",
    }


@pytest.mark.anyio
async def test_non_owner_chat_never_offers_owner_tools_and_owner_tool_is_blocked(
    tmp_path,
) -> None:
    app, database = build_hosted(tmp_path)

    async with client_for(app) as owner:
        await signup(owner, "owner@example.com")

    chat_store = ChatStore(database)
    memory_store = MemoryStore(database)
    app.dependency_overrides[get_store] = lambda: chat_store
    app.dependency_overrides[get_memory_store] = lambda: memory_store
    pool = ScriptedPool(
        [
            {
                "reply": "",
                "tool_calls": [tool_call("call_sneak", "inspect_api_routes", {})],
            },
            {"reply": "I cannot inspect that."},
        ]
    )
    gateway = ModelGateway(
        base_url="",
        api_key="",
        model="",
        key_router=pool,  # type: ignore[arg-type]
    )
    app.dependency_overrides[get_gateway] = lambda: gateway

    async with client_for(app) as other:
        second = await signup(other, "other@example.com")
        other_id = second["user"]["id"]
        response = await other.post(
            "/api/chat",
            json={"message": "Look around the site."},
        )

    assert response.status_code == 200, response.text
    assert response.json()["reply"] == "I cannot inspect that."
    assert pool.calls
    first_call = pool.calls[0]
    assert offered_names(first_call) == TOOL_SCHEMA_NAMES
    policies = system_contents(first_call)
    assert not any("Owner site tools are available" in text for text in policies)
    assert not any("inspect_api_routes" in text for text in policies)

    tool_results = [
        message["content"]
        for message in pool.calls[1]["messages"]
        if message.get("role") == "tool"
    ]
    assert tool_results
    assert "only available to the site owner" in tool_results[0]
    assert "/api/fix-proposals" not in tool_results[0]
    assert "/api/health" not in tool_results[0]

    store = OwnerStore(database)
    assert store.list_proposals(other_id) == []
    assert store.list_audit(other_id) == []
    blocked_runs = [
        row
        for row in ToolRunStore(database).recent(other_id)
        if row["tool"] == "inspect_api_routes"
    ]
    assert blocked_runs and blocked_runs[0]["status"] == "blocked"
