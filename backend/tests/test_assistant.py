"""Nexus assistant: model slot, memory, tools, API keys, scopes and limits."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.api.assistant import get_assistant_api_key_store, get_assistant_store
from app.api.auth import AuthUser, get_current_user
from app.core.config import settings
from app.db import connect
from app.main import app
from app.api import assistant as assistant_api_module
from app.services.assistant import AssistantApiKeyStore, AssistantService, AssistantStore, LocalSlot, ModelSlot, NexusRouteSlot, SlotReply, build_slot_for_user, read_assistant_settings, slot_info, write_assistant_settings
from app.services.assistant.brain import NEXUS_IDENTITY
from app.services.long_jobs import LongJobStore
from app.services.memory_store import MemoryStore
from app.services.money_guard import MoneyGuard
from app.services.run_log import RunLessonStore, RunLogStore


class FakeSlot(ModelSlot):
    def __init__(self, reply: str = "Done.", tool_calls: list[dict[str, Any]] | None = None) -> None:
        self.reply = reply
        self.tool_calls = tool_calls or []
        self.seen: list[dict[str, Any]] = []
        self.messages: list[list[dict[str, Any]]] = []
        self.tools: list[Any] = []

    @property
    def name(self) -> str:
        return "NexusRoute"

    def chat(self, messages: Any, tools: Any = None) -> SlotReply:
        self.messages.append([dict(item) for item in messages])
        self.tools.append(tools)
        return SlotReply(text=self.reply, tool_calls=self.tool_calls, source="model")

    def embed(self, text: str) -> list[float] | None:
        return None


class FakeGateway:
    def __init__(self, text: str) -> None:
        self.text = text
        self.calls: list[dict[str, Any]] = []

    def reply(self, history: Any, *, context: str | None = None, max_tokens: int | None = None) -> Any:
        self.calls.append({"history": list(history), "context": context, "max_tokens": max_tokens})
        from app.services.model_gateway import ModelReply

        return ModelReply(text=self.text, source="model", routing={"provider": "fake", "model": "fake"})


def test_slot_selection_defaults_to_nexusroute_and_switches_to_local(tmp_path: Path):
    path = tmp_path / "slot.db"
    slot = build_slot_for_user(path, "alice")
    assert isinstance(slot, NexusRouteSlot)
    assert slot.name == "NexusRoute"
    info = slot_info(path)
    assert info["active"] == "nexusroute"
    assert info["label"] == "NexusRoute"
    assert info["indicator"] == "Thinking with NexusRoute"

    saved = write_assistant_settings(path, slot="local", local_model_path=str(tmp_path / "missing-model"))
    assert saved["slot"] == "local"
    local = build_slot_for_user(path, "alice")
    assert isinstance(local, LocalSlot)
    assert local.name == "local model"
    answer = local.chat([{"role": "user", "content": "hello"}], [])
    assert "no local model installed" in answer.text.lower()
    assert local.embed("hello") is None
    info = slot_info(path)
    assert info["active"] == "local"
    assert info["indicator"] == "Thinking with local model"
    assert info["local_available"] is False


def test_nexus_route_slot_calls_the_existing_gateway_and_reads_tool_calls():
    gateway = FakeGateway(
        '```json\n{"reply":"I will check the jobs.","tool_calls":[{"name":"check_job_status","arguments":{}}]}\n```'
    )
    slot = NexusRouteSlot(gateway)
    reply = slot.chat(
        [
            {"role": "system", "content": NEXUS_IDENTITY},
            {"role": "user", "content": "what is running?"},
        ],
        [{"name": "check_job_status", "description": "Check jobs", "parameters": {}}],
    )
    assert gateway.calls
    assert "Nexus" in gateway.calls[0]["context"]
    assert "check_job_status" in gateway.calls[0]["context"]
    assert reply.text == "I will check the jobs."
    assert reply.tool_calls == [{"name": "check_job_status", "arguments": {}}]
    assert slot.embed("x") is None


def test_brain_uses_private_memory_and_keeps_identity_out_of_memory_rows(tmp_path: Path):
    path = tmp_path / "memory.db"
    memory = MemoryStore(path)
    memory.remember("Hilal runs TZHHMsites.", user_id="hilal")
    memory.remember("Other account fact.", user_id="bob")
    slot = FakeSlot("Done. [[remember: Hilal likes short calls]]")
    service = AssistantService(path, slot=slot)
    result = service.handle("hilal", "what do you know about me?", account={"display_name": "Hilal"})
    assert result["reply"].startswith("Done.")
    joined = "\n".join(str(item.get("content") or "") for item in slot.messages[0])
    assert NEXUS_IDENTITY in joined
    assert "Hilal runs TZHHMsites." in joined
    assert "Other account fact." not in joined
    rows = memory.all(limit=20, user_id="hilal")
    facts = [row["fact"] for row in rows]
    assert "Hilal likes short calls" in facts
    assert not any("You are Nexus" in fact or "works for Hilal" in fact for fact in facts)
    assert all("Other account fact." != fact for fact in facts)


def test_tool_start_site_build_passes_money_guard_and_writes_run_log(tmp_path: Path):
    path = tmp_path / "tool.db"
    slot = FakeSlot(
        "Started the Maple Bean build.",
        [{"name": "start_site_build", "arguments": {"prompt": "A site for Maple Bean bakery", "name": "Maple Bean"}}],
    )
    service = AssistantService(path, slot=slot)
    result = service.handle("hilal", "build a site for Maple Bean", is_owner=True)
    jobs = LongJobStore(path).list_jobs("hilal")
    assert len(jobs) == 1
    assert jobs[0]["kind"] == "site_build"
    assert jobs[0]["name"] == "Maple Bean"
    assert any(step["key"] == "guide" for step in jobs[0]["steps"])
    assert result["tool_lines"][0]["ok"] is True
    assert "started a site build" in result["tool_lines"][0]["line"].lower()
    runs = RunLogStore(path).list_runs("hilal", limit=10)["items"]
    assert runs and runs[0]["kind"] == "assistant"
    assert runs[0]["outcome"] == "succeeded"
    assert "start_site_build" in runs[0]["summary"]
    saved_run = RunLogStore(path).get_run(runs[0]["id"], include_all=True)
    assert "start_site_build" in str(saved_run["steps"])
    assert MoneyGuard(path).state()["jobs"]


def test_tool_blocked_by_money_guard_and_failure_writes_a_lesson(tmp_path: Path):
    path = tmp_path / "blocked.db"
    MoneyGuard(path).set_limits(job_limit_cents=0, monthly_limit_cents=1000)
    slot = FakeSlot(
        "Starting it now.",
        [{"name": "start_site_build", "arguments": {"prompt": "A site for Maple Bean", "name": "Maple Bean"}}],
    )
    service = AssistantService(path, slot=slot)
    result = service.handle("hilal", "build a site for Maple Bean", is_owner=True)
    assert result["tool_lines"][0]["ok"] is False
    assert result["tool_lines"][0]["status"] == "blocked"
    assert LongJobStore(path).list_jobs("hilal") == []
    assert "did not run" in result["reply"].lower()
    runs = RunLogStore(path).list_runs("hilal", limit=10)["items"]
    assistant_runs = [row for row in runs if row["kind"] == "assistant"]
    assert assistant_runs and assistant_runs[0]["outcome"] == "blocked"
    assert RunLessonStore(path).list_lessons("hilal")


def test_chat_key_without_jobs_scope_cannot_start_a_job_or_build(tmp_path: Path):
    path = tmp_path / "scope.db"
    keys = AssistantApiKeyStore(path)
    created = keys.create("hilal", "Chat only", scopes=["chat"])
    key = keys.authenticate(created["secret"])
    assert key is not None
    slot = FakeSlot(
        "Started the build.",
        [{"name": "start_site_build", "arguments": {"prompt": "A site for Maple Bean"}}],
    )
    service = AssistantService(path, slot=slot)
    result = service.handle(
        "hilal",
        "build a site",
        scopes=key["scopes"],
        api_key=key,
        api_key_store=keys,
        is_owner=True,
    )
    assert result["tool_lines"][0]["ok"] is False
    assert result["tool_lines"][0]["status"] == "denied"
    assert "sites" in result["tool_lines"][0]["line"]
    assert LongJobStore(path).list_jobs("hilal") == []
    assert any(row["outcome"] == "denied" and row["scope"] == "sites" for row in keys.usage(created["id"], "hilal")["recent"])


def test_browser_action_tool_respects_money_guard_and_scope(tmp_path: Path):
    path = tmp_path / "browser-tool.db"
    actions = [
        {"action": "open", "url": "https://example.com/form"},
        {"action": "type", "selector": "#name", "label": "Name", "value": "Hilal"},
        {"action": "click", "text": "Submit"},
    ]
    MoneyGuard(path).set_limits(job_limit_cents=0, monthly_limit_cents=1000)
    slot = FakeSlot(
        "Started the browser action.",
        [{"name": "run_browser_action", "arguments": {"name": "Renew form", "actions": actions}}],
    )
    service = AssistantService(path, slot=slot)
    result = service.handle("hilal", "fill this form", is_owner=True, start_browser=False)
    assert result["tool_lines"][0]["status"] == "blocked"
    assert LongJobStore(path).list_jobs("hilal", scope="builder") == []

    MoneyGuard(path).set_limits(job_limit_cents=1000, monthly_limit_cents=1000)
    service = AssistantService(path, slot=slot)
    allowed = service.handle("hilal", "fill this form", is_owner=True, start_browser=False)
    assert allowed["tool_lines"][0]["ok"] is True
    assert "browser action" in allowed["tool_lines"][0]["line"].lower()
    jobs = LongJobStore(path).list_jobs("hilal", scope="builder")
    assert len(jobs) == 1 and jobs[0]["kind"] == "hosted_action"


def test_email_tool_saves_a_draft_and_never_sends_without_owner_approval(tmp_path: Path):
    path = tmp_path / "email-tool.db"
    slot = FakeSlot(
        "Saved the draft.",
        [{"name": "send_email", "arguments": {"to": "sam@example.com", "subject": "Quote", "body": "Here is the quote."}}],
    )
    service = AssistantService(path, slot=slot)
    result = service.handle("hilal", "email Sam the quote", is_owner=True)
    line = result["tool_lines"][0]
    assert line["ok"] is True
    assert "waits for your approval" in line["line"].lower()
    from app.services.email_store import EmailStore

    drafts = EmailStore(path).list_emails("hilal")
    assert len(drafts) == 1
    assert drafts[0]["status"] == "draft"
    assert drafts[0]["to"] == "sam@example.com"


def test_read_tools_return_run_log_lessons_and_money_guard(tmp_path: Path):
    path = tmp_path / "read-tools.db"
    RunLogStore(path).record_run("hilal", "site_build", outcome="failed", title="Maple Bean", error="Model missing")
    slot = FakeSlot(
        "Here is what I found.",
        [
            {"name": "read_run_log", "arguments": {"limit": 3}},
            {"name": "read_lessons", "arguments": {"limit": 3}},
            {"name": "check_money_guard", "arguments": {}},
        ],
    )
    service = AssistantService(path, slot=slot)
    result = service.handle("hilal", "what happened?", is_owner=True)
    assert all(line["ok"] for line in result["tool_lines"])
    text = " ".join(line["line"].lower() for line in result["tool_lines"])
    assert "run log" in text or "run right" in text
    assert "lesson" in text
    assert "money guard" in text


def test_api_key_secret_is_shown_once_and_stored_hashed(tmp_path: Path, monkeypatch):
    path = tmp_path / "keys.db"
    monkeypatch.setattr(settings, "database_path", str(path))
    app.dependency_overrides[get_current_user] = lambda: AuthUser(
        id="owner", display_name="Owner", is_admin=True
    )
    app.dependency_overrides[get_assistant_store] = lambda: AssistantStore(path)
    app.dependency_overrides[get_assistant_api_key_store] = lambda: AssistantApiKeyStore(path)
    client = TestClient(app)
    try:
        created = client.post(
            "/api/assistant/keys",
            json={"name": "Other app", "scopes": ["chat"], "requests_per_minute": 2, "requests_per_day": 10},
        )
        assert created.status_code == 201, created.text
        body = created.json()
        secret = body["secret"]
        assert secret.startswith("nxk_live_")
        masked = client.get("/api/assistant/keys").json()["items"]
        assert masked and "secret" not in masked[0]
        assert "key_hash" not in masked[0]
        assert secret not in json.dumps(masked)
        assert secret.startswith(masked[0]["prefix"])
        with connect(path) as connection:
            row = connection.execute("SELECT * FROM nexus_api_keys WHERE id = ?", (body["id"],)).fetchone()
        assert row is not None
        assert row["key_hash"] == hashlib.sha256(secret.encode()).hexdigest()
        assert row["key_hash"] != secret
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(get_assistant_store, None)
        app.dependency_overrides.pop(get_assistant_api_key_store, None)
        client.close()


def test_bad_key_is_rejected_and_revoked_key_is_rejected(tmp_path: Path, monkeypatch):
    path = tmp_path / "bad-key.db"
    monkeypatch.setattr(settings, "database_path", str(path))
    keys = AssistantApiKeyStore(path)
    created = keys.create("hilal", "Other app", scopes=["chat"])
    app.dependency_overrides[get_assistant_store] = lambda: AssistantStore(path)
    app.dependency_overrides[get_assistant_api_key_store] = lambda: keys
    app.dependency_overrides[get_current_user] = lambda: AuthUser(id="hilal", display_name="Hilal", is_admin=True)
    client = TestClient(app)
    try:
        assert client.post("/api/assistant/message", json={"message": "hi"}, headers={"Authorization": "Bearer nxk_live_wrong"}).status_code == 401
        assert client.post("/api/assistant/message", json={"message": "hi"}, headers={"Authorization": "Bearer totally-wrong"}).status_code == 401
        revoked = client.delete(f"/api/assistant/keys/{created['id']}")
        assert revoked.status_code == 200, revoked.text
        assert revoked.json()["revoked"] is True
        assert client.post("/api/assistant/message", json={"message": "hi"}, headers={"Authorization": f"Bearer {created['secret']}"}).status_code == 401
    finally:
        for dep in (get_current_user, get_assistant_store, get_assistant_api_key_store):
            app.dependency_overrides.pop(dep, None)
        client.close()


def test_key_scope_and_rate_limit_are_enforced_and_usage_is_logged(tmp_path: Path, monkeypatch):
    path = tmp_path / "limits.db"
    monkeypatch.setattr(settings, "database_path", str(path))
    # Use the local slot so the test makes no provider call.
    write_assistant_settings(path, slot="local", local_model_path=str(tmp_path / "missing"))
    keys = AssistantApiKeyStore(path)
    chat_key = keys.create("hilal", "Chat app", scopes=["chat"], requests_per_minute=1, requests_per_day=5)
    jobs_key = keys.create("hilal", "Jobs app", scopes=["chat", "jobs"], requests_per_minute=5, requests_per_day=5)
    app.dependency_overrides[get_assistant_store] = lambda: AssistantStore(path)
    app.dependency_overrides[get_assistant_api_key_store] = lambda: keys
    # The key belongs to the owner account for this local test.
    with connect(path) as connection:
        connection.execute(
            "INSERT OR IGNORE INTO users (id, email, password_hash, name, picture, created_at, is_admin) VALUES (?, NULL, NULL, ?, '', ?, 1)",
            ("hilal", "Hilal", "2026-12-24T00:00:00+00:00"),
        )
        connection.commit()
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {chat_key['secret']}"}
    try:
        first = client.post("/api/assistant/message", json={"message": "hello"}, headers=headers)
        assert first.status_code == 200, first.text
        assert "no local model installed" in first.json()["reply"].lower()
        second = client.post("/api/assistant/message", json={"message": "again"}, headers=headers)
        assert second.status_code == 429, second.text
        usage = client.get("/api/assistant/keys") if False else None
        mine = keys.usage(chat_key["id"], "hilal")
        assert mine["last_minute"] >= 1
        assert any(row["outcome"] == "rate_limited" for row in mine["recent"])
        assert any(row["outcome"] == "ok" and row["scope"] == "chat" for row in mine["recent"])

        # No tools scope enforcement on a key whose chat works.
        assert keys.has_scope(keys.authenticate(jobs_key["secret"]), "jobs") is True
        assert keys.has_scope(keys.authenticate(chat_key["secret"]), "jobs") is False
    finally:
        for dep in (get_current_user, get_assistant_store, get_assistant_api_key_store):
            app.dependency_overrides.pop(dep, None)
        client.close()


def test_human_endpoints_scoping_settings_and_member_key_setting(tmp_path: Path, monkeypatch):
    path = tmp_path / "api.db"
    monkeypatch.setattr(settings, "database_path", str(path))
    keys = AssistantApiKeyStore(path)
    store = AssistantStore(path)
    owner_key = keys.create("owner", "Owner key", scopes=["chat"])
    holder = {"user": AuthUser(id="alice", display_name="Alice")}
    app.dependency_overrides[get_assistant_store] = lambda: store
    app.dependency_overrides[get_assistant_api_key_store] = lambda: keys
    app.dependency_overrides[get_current_user] = lambda: holder["user"]
    client = TestClient(app)
    try:
        # Member cannot create keys by default and gets no settings.
        assert client.get("/api/assistant/settings").status_code == 403
        assert client.put("/api/assistant/settings", json={"slot": "local"}).status_code == 403
        assert client.get("/api/assistant/keys").status_code == 403
        assert client.post("/api/assistant/keys", json={"name": "Mine", "scopes": ["chat"]}).status_code == 403

        # Owner allows member keys and sees every key masked.
        holder["user"] = AuthUser(id="owner", display_name="Owner", is_admin=True)
        saved = client.put(
            "/api/assistant/settings",
            json={"slot": "local", "local_model_path": str(tmp_path / "missing"), "allow_member_keys": True},
        )
        assert saved.status_code == 200, saved.text
        assert saved.json()["slot"] == "local"
        assert saved.json()["allow_member_keys"] is True
        models = client.get("/api/assistant/models").json()
        assert models["active"] == "local"
        listed = client.get("/api/assistant/keys").json()
        assert listed["all"] is True
        assert {item["id"] for item in listed["items"]} >= {owner_key["id"]}

        holder["user"] = AuthUser(id="alice", display_name="Alice")
        assert client.get("/api/assistant/keys").status_code == 200
        created = client.post("/api/assistant/keys", json={"name": "Alice app", "scopes": ["chat", "read", "read"]})
        assert created.status_code == 201, created.text
        alice_key = created.json()
        assert alice_key["scopes"] == ["chat", "read"]
        assert client.get("/api/assistant/keys").json()["all"] is False
        assert {item["id"] for item in client.get("/api/assistant/keys").json()["items"]} == {alice_key["id"]}
        usage = client.get(f"/api/assistant/keys/{alice_key['id']}/usage")
        assert usage.status_code == 200 and usage.json()["total"] == 0
        # Alice cannot see or revoke the owner's key.
        assert client.get(f"/api/assistant/keys/{owner_key['id']}/usage").status_code == 404
        assert client.post(f"/api/assistant/keys/{owner_key['id']}/revoke").status_code == 404

        # Human conversations remain private and saved with tool lines.
        slot = FakeSlot(
            "Checked your jobs.",
            [{"name": "check_job_status", "arguments": {}}],
        )
        monkeypatch.setattr(assistant_api_module, "build_slot_for_user", lambda *args, **kwargs: slot)
        sent = client.post("/api/assistant/message", json={"message": "what is running?"})
        assert sent.status_code == 200, sent.text
        body = sent.json()
        assert body["conversation_id"]
        assert body["tool_lines"][0]["tool"] == "check_job_status"
        assert body["tool_lines"][0]["line"]
        listed_convs = client.get("/api/assistant/conversations").json()
        assert listed_convs["count"] == 1
        detail = client.get(f"/api/assistant/conversations/{body['conversation_id']}").json()
        assert len(detail["messages"]) == 2
        assert detail["messages"][1]["tool_lines"][0]["line"]

        holder["user"] = AuthUser(id="bob", display_name="Bob")
        assert client.get(f"/api/assistant/conversations/{body['conversation_id']}").status_code == 404
        assert client.get("/api/assistant/conversations").json()["items"] == []
    finally:
        for dep in (get_current_user, get_assistant_store, get_assistant_api_key_store):
            app.dependency_overrides.pop(dep, None)
        client.close()


def test_member_message_tool_denied_without_jobs_scope_through_api(tmp_path: Path, monkeypatch):
    path = tmp_path / "api-scope.db"
    monkeypatch.setattr(settings, "database_path", str(path))
    keys = AssistantApiKeyStore(path)
    created = keys.create("hilal", "Chat only", scopes=["chat"])
    slot = FakeSlot(
        "Started it.",
        [{"name": "run_browser_action", "arguments": {"name": "Form", "actions": [{"action": "open", "url": "https://example.com"}]}}],
    )
    monkeypatch.setattr(assistant_api_module, "build_slot_for_user", lambda *args, **kwargs: slot)
    app.dependency_overrides[get_assistant_api_key_store] = lambda: keys
    client = TestClient(app)
    try:
        response = client.post(
            "/api/assistant/message",
            json={"message": "fill the form"},
            headers={"Authorization": f"Bearer {created['secret']}"},
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["key_id"] == created["id"]
        assert body["tool_lines"][0]["status"] == "denied"
        assert "jobs" in body["tool_lines"][0]["line"]
        assert LongJobStore(path).list_jobs("hilal", scope="builder") == []
    finally:
        app.dependency_overrides.pop(get_assistant_api_key_store, None)
        client.close()
