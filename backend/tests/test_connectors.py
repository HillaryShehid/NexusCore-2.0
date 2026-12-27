"""Device connectors: off by default, approvals, logs, timeouts, isolation."""

from __future__ import annotations

import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

from app.api.auth import AuthUser, get_current_user
from app.core.config import settings
from app.db import LOCAL_USER_ID, initialize
from app.main import create_app
from app.services import connectors as svc
from app.services.auth_store import UserStore
from app.services.connectors import ConnectorError, ConnectorToolbox


FAKE_TOOLS = [
    {"name": "list_notes", "description": "List notes in a folder", "inputSchema": {"type": "object", "properties": {"folder": {"type": "string"}}}},
    {"name": "create_note", "description": "Create a note", "inputSchema": {"type": "object", "properties": {"title": {"type": "string"}}}},
    {"name": "run_shell", "description": "Run a shell command on the PC", "inputSchema": {"type": "object", "properties": {"command": {"type": "string"}}}},
]


def _setup(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_BEST_SELF_GOALS", "0")
    monkeypatch.setenv("NEXUS_SWARM_SCHEDULER", "0")
    database = tmp_path / "connectors.db"
    app = create_app([], auth_required=False)
    app.state.setup_token = ""
    app.state.database_path = str(database)
    monkeypatch.setattr(settings, "database_path", str(database))
    UserStore(database)
    state = {"user": AuthUser(id=LOCAL_USER_ID, display_name="Hilal Shahid", is_admin=True, local=True)}
    app.dependency_overrides[get_current_user] = lambda: state["user"]
    return app, database, state


def _add_http(client, name="Notes"):
    response = client.post(
        "/api/connectors",
        json={"name": name, "transport": "http", "config": {"url": "http://192.168.1.20:8765/mcp", "timeout_seconds": 5}},
    )
    assert response.status_code == 201, response.text
    return response.json()["server"]


def _fake_list(url, timeout=15):
    return [svc.normalize_tool(item) for item in FAKE_TOOLS]


def _fake_call(url, tool_name, arguments, timeout=15):
    calls.append(tool_name)
    return {"ok": True, "content": f"{tool_name} ran with {json.dumps(arguments)}", "raw": {}}


calls: list[str] = []


def test_connector_off_by_default_tools_approval_and_logs(tmp_path, monkeypatch) -> None:
    calls.clear()
    monkeypatch.setattr(svc, "http_list_tools", _fake_list)
    monkeypatch.setattr(svc, "http_call_tool", _fake_call)
    app, database, state = _setup(tmp_path, monkeypatch)
    with TestClient(app) as client:
        server = _add_http(client)
        assert server["enabled"] is False
        assert server["status"] == "offline"
        assert server["tool_count"] == 0
        # Off by default: running a tool before enabling is refused.
        blocked = client.post(f"/api/connectors/{server['id']}/run", json={"tool": "list_notes", "arguments": {}})
        assert blocked.status_code == 409
        assert calls == []

        tested = client.post(f"/api/connectors/{server['id']}/test")
        assert tested.status_code == 200, tested.text
        body = tested.json()
        assert body["status"] == "connected" and body["tool_count"] == 3
        tools = {item["name"]: item for item in body["server"]["tools"]}
        assert tools["list_notes"]["risky"] is False
        assert tools["create_note"]["risky"] is True
        assert tools["run_shell"]["shell"] is True and tools["run_shell"]["risky"] is True
        assert tools["run_shell"]["shell_enabled"] is False

        on = client.patch(f"/api/connectors/{server['id']}", json={"enabled": True})
        assert on.status_code == 200 and on.json()["server"]["enabled"] is True

        # Non-risky tool runs and is logged.
        ran = client.post(f"/api/connectors/{server['id']}/run", json={"tool": "list_notes", "arguments": {"folder": "Docs"}})
        assert ran.status_code == 200 and ran.json()["ok"] is True
        assert calls == ["list_notes"]
        log = client.get("/api/connectors/calls").json()["calls"]
        assert log[0]["tool_name"] == "list_notes" and log[0]["ok"] is True and "Docs" in log[0]["input_summary"]
        assert client.get("/api/connectors").json()["servers"][0]["last_used_at"]

        # Risky tool: approval required, nothing runs yet, shows in the approvals list.
        pending = client.post(f"/api/connectors/{server['id']}/run", json={"tool": "create_note", "arguments": {"title": "Hello", "token": "tok-123"}})
        assert pending.status_code == 200, pending.text
        pbody = pending.json()
        assert pbody["status"] == "pending_approval" and calls == ["list_notes"]
        assert "tok-123" not in json.dumps(client.get("/api/connectors/calls").json())
        proposals = client.get("/api/fix-proposals").json()
        assert any(item["id"] == pbody["proposal_id"] and item["status"] == "pending" for item in proposals)
        approvals = client.get("/api/connectors/approvals").json()["approvals"]
        assert approvals[0]["status"] == "pending" and approvals[0]["tool_name"] == "create_note"

        approved = client.post(f"/api/fix-proposals/{pbody['proposal_id']}/approve", json={"note": "ok"})
        assert approved.status_code == 200, approved.text
        assert approved.json()["execution_mode"] == "connector_tool_once"
        assert calls == ["list_notes", "create_note"]
        log = client.get("/api/connectors/calls").json()["calls"]
        assert log[0]["tool_name"] == "create_note" and log[0]["ok"] is True
        assert client.get("/api/connectors/approvals").json()["approvals"][0]["status"] == "approved"

        # Shell tools stay blocked until explicitly enabled, and still need approval.
        shell_blocked = client.post(f"/api/connectors/{server['id']}/run", json={"tool": "run_shell", "arguments": {"command": "dir"}})
        assert shell_blocked.status_code == 403
        policy = client.post(f"/api/connectors/{server['id']}/tools/run_shell/policy", json={"shell_enabled": True})
        assert policy.status_code == 200 and policy.json()["tool"]["shell_enabled"] is True
        shell_pending = client.post(f"/api/connectors/{server['id']}/run", json={"tool": "run_shell", "arguments": {"command": "dir"}})
        assert shell_pending.json()["status"] == "pending_approval"
        assert calls == ["list_notes", "create_note"]
        rejected = client.post(f"/api/fix-proposals/{shell_pending.json()['proposal_id']}/reject", json={"note": "no"})
        assert rejected.status_code == 200 and rejected.json()["execution_mode"] == "connector_tool_once"
        assert calls == ["list_notes", "create_note"]
        assert client.get("/api/connectors/calls").json()["calls"][0]["status"] == "denied"

        # Edit resets the connector and removes it; secrets/headers in config are dropped.
        edited = client.patch(f"/api/connectors/{server['id']}", json={"name": "Notes 2", "config": {"url": "http://192.168.1.20:8765/mcp", "env": {"OPENAI_API_KEY": "sk-x"}, "headers": {"Authorization": "Bearer x"}}})
        assert edited.status_code == 200
        edited_server = edited.json()["server"]
        assert edited_server["name"] == "Notes 2" and edited_server["enabled"] is False
        assert "env" not in edited_server["config"] and "headers" not in edited_server["config"]
        assert client.delete(f"/api/connectors/{server['id']}").status_code == 200
        assert client.get("/api/connectors").json()["servers"] == []


def test_connector_timeout_marks_error_without_retry(tmp_path, monkeypatch) -> None:
    attempts = {"count": 0}

    def hang(url, tool_name, arguments, timeout=15):
        attempts["count"] += 1
        raise svc.McpTimeout("The connector did not answer before the timeout.")

    monkeypatch.setattr(svc, "http_list_tools", _fake_list)
    monkeypatch.setattr(svc, "http_call_tool", hang)
    app, database, state = _setup(tmp_path, monkeypatch)
    with TestClient(app) as client:
        server = _add_http(client, "Slow")
        client.post(f"/api/connectors/{server['id']}/test")
        client.patch(f"/api/connectors/{server['id']}", json={"enabled": True})
        result = client.post(f"/api/connectors/{server['id']}/run", json={"tool": "list_notes", "arguments": {}})
        assert result.status_code == 200
        body = result.json()
        assert body["ok"] is False and body["status"] == "timeout" and "timeout" in body["error"].lower()
        assert attempts["count"] == 1  # one try, no endless retry
        saved = client.get(f"/api/connectors/{server['id']}").json()["server"]
        assert saved["status"] == "error" and "timeout" in saved["status_detail"].lower()
        log = client.get("/api/connectors/calls").json()["calls"]
        assert log[0]["status"] == "timeout" and log[0]["ok"] is False


def test_stdio_connector_uses_local_runner_for_test_and_call(tmp_path, monkeypatch) -> None:
    app, database, state = _setup(tmp_path, monkeypatch)
    with TestClient(app) as client:
        added = client.post(
            "/api/connectors",
            json={"name": "PC files", "transport": "stdio", "config": {"command": "npx", "args": ["-y", "server-filesystem", "/home/hilal/docs"], "env": {"NEXUS_SECRET": "nope"}}},
        )
        assert added.status_code == 201, added.text
        server = added.json()["server"]
        assert server["config"]["env"] == {} if "env" in server["config"] else "env" not in server["config"]
        assert "NEXUS_SECRET" not in json.dumps(server)

        queued = client.post(f"/api/connectors/{server['id']}/test")
        assert queued.status_code == 200 and queued.json()["status"] == "queued"

        token = client.post("/api/local-runner/token").json()["token"]
        headers = {"X-Runner-Token": token}
        claimed = client.post("/api/local-runner/runner/claim", headers=headers).json()
        job = claimed["job"]
        assert job["kind"] == "mcp_test" and job["payload"]["command"] == "npx"
        done = client.post(
            f"/api/local-runner/runner/jobs/{job['id']}/complete",
            headers=headers,
            json={"status": "done", "result": {"tools": FAKE_TOOLS}, "error": ""},
        )
        assert done.status_code == 200
        saved = client.get(f"/api/connectors/{server['id']}").json()["server"]
        assert saved["status"] == "connected" and saved["tool_count"] == 3

        client.patch(f"/api/connectors/{server['id']}", json={"enabled": True})
        run = client.post(f"/api/connectors/{server['id']}/run", json={"tool": "list_notes", "arguments": {"folder": "Docs"}})
        assert run.status_code == 200 and run.json()["status"] == "queued"
        job = client.post("/api/local-runner/runner/claim", headers=headers).json()["job"]
        assert job["kind"] == "mcp_call" and job["payload"]["tool_name"] == "list_notes"
        client.post(
            f"/api/local-runner/runner/jobs/{job['id']}/complete",
            headers=headers,
            json={"status": "done", "result": {"content": [{"type": "text", "text": "3 notes"}], "isError": False}, "error": ""},
        )
        log = client.get("/api/connectors/calls").json()["calls"]
        assert log[0]["tool_name"] == "list_notes" and log[0]["ok"] is True and log[0]["status"] == "done"

        # Runner reported failure marks the connector as error.
        client.post(f"/api/connectors/{server['id']}/test")
        job = client.post("/api/local-runner/runner/claim", headers=headers).json()["job"]
        client.post(
            f"/api/local-runner/runner/jobs/{job['id']}/complete",
            headers=headers,
            json={"status": "failed", "result": {}, "error": "MCP server timed out after 15s."},
        )
        assert client.get(f"/api/connectors/{server['id']}").json()["server"]["status"] == "error"


def test_connector_tools_are_invisible_to_another_account_and_chat_is_capped(tmp_path, monkeypatch) -> None:
    calls.clear()
    monkeypatch.setattr(svc, "http_list_tools", _fake_list)
    monkeypatch.setattr(svc, "http_call_tool", _fake_call)
    app, database, state = _setup(tmp_path, monkeypatch)
    with TestClient(app) as client:
        server = _add_http(client, "My PC")
        client.post(f"/api/connectors/{server['id']}/test")
        client.patch(f"/api/connectors/{server['id']}", json={"enabled": True})

        # Another account sees nothing in the API and no connector tools in chat.
        state["user"] = AuthUser(id="other-user", display_name="Other", is_admin=False, local=False)
        assert client.get("/api/connectors").status_code == 403
        assert client.get("/api/connectors/calls").status_code == 403
        assert svc.list_servers(str(database), "other-user") == []
        assert ConnectorToolbox(str(database), "other-user").schemas() == []
        with pytest.raises(ConnectorError) as excinfo:
            svc.run_tool(str(database), "other-user", server["id"], "list_notes", {})
        assert excinfo.value.status_code == 404
        assert calls == []

        state["user"] = AuthUser(id=LOCAL_USER_ID, display_name="Hilal Shahid", is_admin=True, local=True)
        box = ConnectorToolbox(str(database), LOCAL_USER_ID, max_calls=1)
        names = [item["function"]["name"] for item in box.schemas()]
        assert len(names) == 2  # shell tool stays hidden until enabled
        safe_name = next(name for name in names if "list_notes" in name)
        risky_name = next(name for name in names if "create_note" in name)
        assert "Risky" in next(item["function"]["description"] for item in box.schemas() if item["function"]["name"] == risky_name)
        first = box.execute(safe_name, {"folder": "Docs"})
        assert first.ok is True and calls == ["list_notes"]
        second = box.execute(safe_name, {"folder": "Docs"})
        assert second.ok is False and second.status == "limit" and calls == ["list_notes"]

        # Risky tool from chat only creates an approval.
        box2 = ConnectorToolbox(str(database), LOCAL_USER_ID, max_calls=2)
        pending = box2.execute(risky_name, {"title": "Hi"})
        assert pending.status == "pending_approval" and calls == ["list_notes"]
        assert "wait" in pending.content.lower()
        log = svc.list_calls(str(database), LOCAL_USER_ID)
        assert log[0]["status"] == "pending_approval"


def test_local_runner_script_has_mcp_stdio_client() -> None:
    from pathlib import Path

    script = (Path(__file__).resolve().parents[2] / "scripts" / "nexus_local_runner.py").read_text()
    assert "def _mcp_stdio" in script and '"mcp_test"' in script and '"mcp_call"' in script
    compile(script, "nexus_local_runner.py", "exec")
