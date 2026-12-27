"""Ultron guard: risky tool calls wait for owner approval; wake-word setting saves."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.api.auth import AuthUser, get_current_user
from app.core.config import settings
from app.db import LOCAL_USER_ID
from app.main import create_app
from app.services.auth_store import UserStore
from app.services.ultron_guard import UltronGuard, looks_risky
from app.services.web_tools import WebToolbox


def _setup(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_BEST_SELF_GOALS", "0")
    monkeypatch.setenv("NEXUS_SWARM_SCHEDULER", "0")
    db = tmp_path / "ultron.db"
    app = create_app([], auth_required=False)
    app.state.setup_token = ""
    app.state.database_path = str(db)
    monkeypatch.setattr(settings, "database_path", str(db))
    UserStore(db)
    app.dependency_overrides[get_current_user] = lambda: AuthUser(
        id=LOCAL_USER_ID, display_name="Hilal Shahid", is_admin=True, local=True
    )
    return app, db


def test_risky_classifier_covers_money_sends_publish_deletes() -> None:
    assert looks_risky("send_email", {})
    assert looks_risky("delete_site", {})
    assert looks_risky("publish_page", {})
    assert looks_risky("pay_invoice", {})
    assert looks_risky("any_tool", {"action": "delete"})
    assert looks_risky("music_control", {"action": "transfer"})
    assert not looks_risky("web_search", {"query": "coffee"})
    assert not looks_risky("read_url", {"url": "https://example.com"})
    assert not looks_risky("mcp__gmail__send_email", {})


def test_risky_tool_is_blocked_until_owner_approves_once(tmp_path) -> None:
    guard = UltronGuard(tmp_path / "guard.db", "alice")
    first = guard.check("delete_site", {"site_id": "site-1"})
    assert first["allowed"] is False
    assert first["required"] is True
    approval_id = first["approval_id"]
    pending = guard.list_approvals("pending")
    assert [item["id"] for item in pending] == [approval_id]
    assert guard.pending_count() == 1

    # Asking again while pending stays blocked and does not create a duplicate.
    second = guard.check("delete_site", {"site_id": "site-1"})
    assert second["allowed"] is False and second["approval_id"] == approval_id
    assert len(guard.list_approvals("pending")) == 1

    decided = guard.decide(approval_id, True)
    assert decided is not None and decided["status"] == "approved"
    allowed = guard.check("delete_site", {"site_id": "site-1"})
    assert allowed["allowed"] is True
    # One approval covers one run only.
    again = guard.check("delete_site", {"site_id": "site-1"})
    assert again["allowed"] is False and again["approval_id"] != approval_id


def test_web_toolbox_blocks_risky_tool_and_logs_pending(tmp_path) -> None:
    path = tmp_path / "toolbox.db"
    guard = UltronGuard(path, "alice")
    toolbox = WebToolbox(user_id="alice", conversation_id="c1", run_store=None, ultron_guard=guard)
    result = toolbox.execute("delete_site", {"site_id": "site-1"})
    assert result.ok is False
    assert result.status == "pending_approval"
    assert "Ultron guard asks first" in result.content
    assert len(guard.list_approvals("pending")) == 1

    safe = toolbox.execute("web_search", {"query": "coffee"})
    # Safe tools are not routed to the approval gate.
    assert safe.status != "pending_approval"


def test_ultron_api_settings_and_approvals(tmp_path, monkeypatch) -> None:
    app, db = _setup(tmp_path, monkeypatch)
    with TestClient(app) as client:
        status = client.get("/api/ultron/status").json()
        assert status["wake_word"] == "ultron"
        assert status["gate"]["enabled"] is True
        assert status["screen_control"]["available"] is False

        saved = client.put(
            "/api/ultron/settings",
            json={"wake_word": "Hey Ultron", "wake_enabled": True},
        )
        assert saved.status_code == 200
        assert saved.json()["wake_word"] == "hey ultron"
        assert saved.json()["wake_enabled"] is True

        bad = client.put("/api/ultron/settings", json={"wake_word": "!"})
        assert bad.status_code == 422

        guard = UltronGuard(db, LOCAL_USER_ID)
        blocked = guard.check("send_email", {"to": "client@example.com"})
        pending_id = blocked["approval_id"]
        listed = client.get("/api/ultron/approvals").json()
        assert listed["pending"] == 1
        approved = client.post(f"/api/ultron/approvals/{pending_id}/approve")
        assert approved.status_code == 200
        assert approved.json()["item"]["status"] == "approved"
        assert client.get("/api/ultron/approvals").json()["pending"] == 0
        again = client.post(f"/api/ultron/approvals/{pending_id}/reject")
        assert again.status_code == 404
