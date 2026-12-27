"""MCP device connectors: servers, tools, approvals, call log and chat tools.

HTTP/SSE servers are reached from the backend with a hard timeout. stdio
servers run only on the owner's PC through the local runner. Risky tools need
owner approval before they run. Nothing is retried forever: one failure marks
the connector as error and the real error is shown.
"""

from __future__ import annotations

import json
import re
import time
from contextlib import closing
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

import httpx

from app.db import connect, initialize

DEFAULT_TIMEOUT = 15
MIN_TIMEOUT = 3
MAX_TIMEOUT = 60
MAX_TOOLS_PER_SERVER = 80
MAX_ARGUMENT_CHARS = 20000
DEFAULT_MAX_CALLS_PER_TURN = 2

TRANSPORTS = {"stdio", "http", "sse"}
RISKY_PATTERN = re.compile(
    r"\b(write|create|delete|remove|send|post|update|patch|insert|drop|move|rename|upload|"
    r"run|exec|execute|shell|command|terminal|bash|powershell|pay|spend|purchase|buy|charge|"
    r"install|uninstall|deploy|publish|email|message|tweet|comment|submit|put|kill|stop|start|"
    r"reset|wipe|format|transfer|money|order|book|schedule|invite|share|grant|revoke)\b",
    re.I,
)
SHELL_PATTERN = re.compile(
    r"(shell|exec|execute|command|terminal|bash|powershell|subprocess|run_command|run_shell|cmd)",
    re.I,
)
SECRET_KEY_HINT = re.compile(r"(token|secret|password|passwd|api[_-]?key|authorization|cookie)", re.I)


class ConnectorError(RuntimeError):
    def __init__(self, message: str, *, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


class McpTimeout(ConnectorError):
    def __init__(self, message: str = "The connector did not answer before the timeout.") -> None:
        super().__init__(message, status_code=504)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _raw(value: Any, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


# ---------------------------------------------------------------------------
# Config and tool classification
# ---------------------------------------------------------------------------


def normalize_config(transport: str, value: Any) -> dict[str, Any]:
    """Keep only safe fields. Secret-looking keys (env, headers, tokens) are dropped."""
    data = value if isinstance(value, dict) else {}
    try:
        timeout = int(data.get("timeout_seconds") or DEFAULT_TIMEOUT)
    except (TypeError, ValueError):
        timeout = DEFAULT_TIMEOUT
    timeout = max(MIN_TIMEOUT, min(MAX_TIMEOUT, timeout))
    if transport == "stdio":
        command = _raw(data.get("command"), 200)
        if not command:
            raise ConnectorError("A stdio connector needs a command to start on your PC.")
        args_raw = data.get("args") or []
        if isinstance(args_raw, str):
            args_raw = args_raw.splitlines() if "\n" in args_raw else args_raw.split()
        args = [_raw(item, 400) for item in list(args_raw)[:30] if str(item).strip()]
        if any(ch in command for ch in ("\n", "\r", "\x00")):
            raise ConnectorError("The command contains invalid characters.")
        return {"command": command, "args": args, "timeout_seconds": timeout}
    url = str(data.get("url") or "").strip()[:500]
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ConnectorError("Enter a real http:// or https:// URL for this connector.")
    host = (parsed.hostname or "").lower()
    if host in {"169.254.169.254", "metadata.google.internal"}:
        raise ConnectorError("That address is blocked because it is a cloud metadata endpoint.")
    return {"url": url, "timeout_seconds": timeout}


def tool_is_shell(name: str, description: str = "") -> bool:
    return bool(SHELL_PATTERN.search(name or "") or SHELL_PATTERN.search((description or "")[:160]))


def tool_is_risky(name: str, description: str = "") -> bool:
    text = f"{name or ''} {description or ''}"
    return bool(tool_is_shell(name, description) or RISKY_PATTERN.search(text))


def normalize_tool(raw: dict[str, Any]) -> dict[str, Any] | None:
    name = _raw(raw.get("name"), 80)
    if not name:
        return None
    description = _raw(raw.get("description"), 600)
    schema = raw.get("inputSchema") or raw.get("input_schema") or {}
    if not isinstance(schema, dict):
        schema = {}
    if schema.get("type") != "object":
        schema = {"type": "object", "properties": schema.get("properties") or {}}
    shell = tool_is_shell(name, description)
    return {
        "name": name,
        "description": description,
        "input_schema": schema,
        "risky": tool_is_risky(name, description),
        "shell": shell,
        "shell_enabled": False,
    }


def _merge_tools(previous: list[dict[str, Any]], fresh: list[dict[str, Any]]) -> list[dict[str, Any]]:
    old = {str(item.get("name")): item for item in previous if isinstance(item, dict)}
    merged: list[dict[str, Any]] = []
    for tool in fresh[:MAX_TOOLS_PER_SERVER]:
        kept = old.get(tool["name"], {})
        if "risky" in kept and isinstance(kept.get("risky"), bool):
            tool["risky"] = bool(kept["risky"])
        tool["shell_enabled"] = bool(kept.get("shell_enabled")) and bool(tool["shell"])
        merged.append(tool)
    return merged


def summarize_input(arguments: Any) -> str:
    def redact(value: Any) -> Any:
        if isinstance(value, dict):
            return {
                key: ("[redacted]" if SECRET_KEY_HINT.search(str(key)) else redact(item))
                for key, item in value.items()
            }
        if isinstance(value, list):
            return [redact(item) for item in value]
        return value

    try:
        text = json.dumps(redact(arguments or {}), ensure_ascii=False)
    except (TypeError, ValueError):
        text = str(arguments)
    return text[:400]


# ---------------------------------------------------------------------------
# Storage helpers
# ---------------------------------------------------------------------------


def _row_server(row: Any) -> dict[str, Any]:
    data = dict(row)
    data["config"] = json.loads(data.pop("config_json", "{}") or "{}")
    data["tools"] = json.loads(data.pop("tools_json", "[]") or "[]")
    data["enabled"] = bool(data.get("enabled"))
    data["tool_count"] = len(data["tools"])
    return data


def _get_server(path: str, user_id: str, server_id: str) -> dict[str, Any] | None:
    with closing(connect(path)) as connection:
        row = connection.execute(
            "SELECT * FROM mcp_servers WHERE id = ? AND user_id = ?", (server_id, user_id)
        ).fetchone()
    return _row_server(row) if row is not None else None


def _require_server(path: str, user_id: str, server_id: str) -> dict[str, Any]:
    server = _get_server(path, user_id, server_id)
    if server is None:
        raise ConnectorError("That connector was not found.", status_code=404)
    return server


def list_servers(path: str, user_id: str) -> list[dict[str, Any]]:
    with closing(connect(path)) as connection:
        rows = connection.execute(
            "SELECT * FROM mcp_servers WHERE user_id = ? ORDER BY created_at DESC", (user_id,)
        ).fetchall()
    return [_row_server(row) for row in rows]


def create_server(path: str, user_id: str, *, name: str, transport: str, config: Any) -> dict[str, Any]:
    clean_name = _raw(name, 80)
    if not clean_name:
        raise ConnectorError("Give this connector a name.")
    clean_transport = str(transport or "http").strip().lower()
    if clean_transport not in TRANSPORTS:
        raise ConnectorError("Transport must be stdio, http or sse.")
    clean_config = normalize_config(clean_transport, config)
    server_id = uuid4().hex
    now = _now()
    with closing(connect(path)) as connection:
        connection.execute(
            "INSERT INTO mcp_servers (id, user_id, name, transport, config_json, enabled, status,"
            " status_detail, tools_json, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, 0, 'offline', '', '[]', ?, ?)",
            (server_id, user_id, clean_name, clean_transport, json.dumps(clean_config), now, now),
        )
        connection.commit()
    return _require_server(path, user_id, server_id)


def update_server(path: str, user_id: str, server_id: str, *, name: str | None, transport: str | None, config: Any) -> dict[str, Any]:
    current = _require_server(path, user_id, server_id)
    clean_name = _raw(name, 80) if name is not None else current["name"]
    if not clean_name:
        raise ConnectorError("Give this connector a name.")
    clean_transport = str(transport or current["transport"]).strip().lower()
    if clean_transport not in TRANSPORTS:
        raise ConnectorError("Transport must be stdio, http or sse.")
    clean_config = normalize_config(clean_transport, config if config is not None else current["config"])
    now = _now()
    with closing(connect(path)) as connection:
        connection.execute(
            "UPDATE mcp_servers SET name = ?, transport = ?, config_json = ?, enabled = 0,"
            " status = 'offline', status_detail = '', tools_json = '[]', updated_at = ?"
            " WHERE id = ? AND user_id = ?",
            (clean_name, clean_transport, json.dumps(clean_config), now, server_id, user_id),
        )
        connection.commit()
    return _require_server(path, user_id, server_id)


def delete_server(path: str, user_id: str, server_id: str) -> None:
    _require_server(path, user_id, server_id)
    with closing(connect(path)) as connection:
        connection.execute("DELETE FROM mcp_servers WHERE id = ? AND user_id = ?", (server_id, user_id))
        connection.commit()


def set_enabled(path: str, user_id: str, server_id: str, enabled: bool) -> dict[str, Any]:
    server = _require_server(path, user_id, server_id)
    if enabled and server["status"] != "connected":
        raise ConnectorError(
            "Test the connection first. A connector can only be turned on after it reports its tools.",
            status_code=409,
        )
    with closing(connect(path)) as connection:
        connection.execute(
            "UPDATE mcp_servers SET enabled = ?, updated_at = ? WHERE id = ? AND user_id = ?",
            (1 if enabled else 0, _now(), server_id, user_id),
        )
        connection.commit()
    return _require_server(path, user_id, server_id)


def _set_status(path: str, server_id: str, status: str, detail: str = "") -> None:
    with closing(connect(path)) as connection:
        connection.execute(
            "UPDATE mcp_servers SET status = ?, status_detail = ?, updated_at = ? WHERE id = ?",
            (status, _raw(detail, 500), _now(), server_id),
        )
        connection.commit()


def set_tool_policy(path: str, user_id: str, server_id: str, tool_name: str, *, risky: bool | None = None, shell_enabled: bool | None = None) -> dict[str, Any]:
    server = _require_server(path, user_id, server_id)
    tools = server["tools"]
    found = None
    for tool in tools:
        if tool.get("name") == tool_name:
            if risky is not None:
                tool["risky"] = bool(risky)
            if shell_enabled is not None:
                if not tool.get("shell"):
                    raise ConnectorError("This tool is not a shell tool.")
                tool["shell_enabled"] = bool(shell_enabled)
            found = tool
            break
    if found is None:
        raise ConnectorError("That tool is not on this server.", status_code=404)
    with closing(connect(path)) as connection:
        connection.execute(
            "UPDATE mcp_servers SET tools_json = ?, updated_at = ? WHERE id = ? AND user_id = ?",
            (json.dumps(tools, ensure_ascii=False), _now(), server_id, user_id),
        )
        connection.commit()
    return found


# ---------------------------------------------------------------------------
# HTTP / SSE MCP client (backend side)
# ---------------------------------------------------------------------------


def _parse_rpc_body(text: str, content_type: str, rpc_id: int | None) -> dict[str, Any]:
    stripped = (text or "").strip()
    if not stripped:
        return {}
    ct = (content_type or "").lower()
    if "text/event-stream" in ct or stripped.startswith("data:") or "\ndata:" in stripped:
        found: list[dict[str, Any]] = []
        for line in stripped.splitlines():
            if not line.startswith("data:"):
                continue
            chunk = line[5:].strip()
            if not chunk or chunk == "[DONE]":
                continue
            try:
                parsed = json.loads(chunk)
            except ValueError:
                continue
            if isinstance(parsed, dict):
                found.append(parsed)
        for item in found:
            if rpc_id is not None and item.get("id") == rpc_id:
                return item
        return found[-1] if found else {}
    try:
        parsed = json.loads(stripped)
    except ValueError as exc:
        raise ConnectorError("The MCP server returned a body that is not JSON or SSE.") from exc
    return parsed if isinstance(parsed, dict) else {}


def _post_rpc(client: httpx.Client, url: str, payload: dict[str, Any], session_id: str | None, timeout: float) -> tuple[dict[str, Any], str | None]:
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": "2025-03-26",
    }
    if session_id:
        headers["Mcp-Session-Id"] = session_id
    try:
        response = client.post(url, json=payload, headers=headers, timeout=timeout)
    except httpx.TimeoutException as exc:
        raise McpTimeout() from exc
    except httpx.HTTPError as exc:
        raise ConnectorError(f"Could not reach the connector: {_raw(exc, 220)}", status_code=502) from exc
    next_session = response.headers.get("mcp-session-id") or session_id
    if response.status_code >= 400:
        raise ConnectorError(
            f"The connector returned HTTP {response.status_code}: {_raw(response.text, 220)}",
            status_code=502,
        )
    parsed = _parse_rpc_body(response.text, response.headers.get("content-type", ""), payload.get("id"))
    if "error" in parsed and parsed.get("error"):
        error = parsed.get("error")
        message = error.get("message") if isinstance(error, dict) else str(error)
        raise ConnectorError(f"MCP error: {_raw(message, 300)}", status_code=502)
    return parsed, next_session


def _http_session(client: httpx.Client, url: str, timeout: float) -> str | None:
    init, session = _post_rpc(
        client,
        url,
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "Nexus", "version": "1.0"},
            },
        },
        None,
        timeout,
    )
    if not init.get("result"):
        raise ConnectorError("The MCP server did not answer the initialize handshake.", status_code=502)
    try:
        client.post(
            url,
            json={"jsonrpc": "2.0", "method": "notifications/initialized"},
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream",
                **({"Mcp-Session-Id": session} if session else {}),
            },
            timeout=timeout,
        )
    except httpx.HTTPError:
        pass
    return session


def http_list_tools(url: str, timeout: float = DEFAULT_TIMEOUT) -> list[dict[str, Any]]:
    timeout = float(timeout)
    try:
        with httpx.Client(follow_redirects=False) as client:
            session = _http_session(client, url, timeout)
            parsed, _ = _post_rpc(
                client, url, {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}, session, timeout
            )
    except ConnectorError:
        raise
    except Exception as exc:  # noqa: BLE001 - never loop or hide the real error
        raise ConnectorError(f"Connector failed: {_raw(exc, 220)}", status_code=502) from exc
    result = parsed.get("result") if isinstance(parsed.get("result"), dict) else {}
    raw_tools = result.get("tools") if isinstance(result.get("tools"), list) else []
    tools = [item for item in (normalize_tool(raw) for raw in raw_tools[:MAX_TOOLS_PER_SERVER]) if item]
    return tools


def http_call_tool(url: str, tool_name: str, arguments: dict[str, Any], timeout: float = DEFAULT_TIMEOUT) -> dict[str, Any]:
    timeout = float(timeout)
    with httpx.Client(follow_redirects=False) as client:
        session = _http_session(client, url, timeout)
        parsed, _ = _post_rpc(
            client,
            url,
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": tool_name, "arguments": arguments},
            },
            session,
            timeout,
        )
    result = parsed.get("result") if isinstance(parsed.get("result"), dict) else {}
    is_error = bool(result.get("isError"))
    blocks = result.get("content") if isinstance(result.get("content"), list) else []
    texts = [str(item.get("text")) for item in blocks if isinstance(item, dict) and item.get("text") is not None]
    if texts:
        content = "\n".join(texts)
    else:
        content = json.dumps(result or parsed, ensure_ascii=False)
    return {"ok": not is_error, "content": content[:12000], "raw": result}


# ---------------------------------------------------------------------------
# Call log, approvals and execution
# ---------------------------------------------------------------------------


def _log_call(path: str, *, user_id: str, server: dict[str, Any], tool_name: str, arguments: Any, status: str, ok: bool, error: str = "", duration_ms: int = 0, approval_id: str = "", job_id: str = "") -> int:
    with closing(connect(path)) as connection:
        cursor = connection.execute(
            "INSERT INTO mcp_tool_calls (user_id, server_id, server_name, tool_name, input_summary,"
            " status, ok, error, duration_ms, approval_id, job_id, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                user_id,
                str(server.get("id") or ""),
                _raw(server.get("name"), 80),
                _raw(tool_name, 80),
                summarize_input(arguments),
                status,
                1 if ok else 0,
                _raw(error, 600),
                int(duration_ms),
                approval_id,
                job_id,
                _now(),
            ),
        )
        connection.commit()
        return int(cursor.lastrowid)


def _finish_call(path: str, call_id: int | None, *, status: str, ok: bool, error: str = "", duration_ms: int = 0, job_id: str = "") -> None:
    if call_id is None:
        return
    with closing(connect(path)) as connection:
        connection.execute(
            "UPDATE mcp_tool_calls SET status = ?, ok = ?, error = ?, duration_ms = ?"
            + (", job_id = ?" if job_id else "")
            + " WHERE id = ?",
            (status, 1 if ok else 0, _raw(error, 600), int(duration_ms), *([job_id] if job_id else []), call_id),
        )
        connection.commit()


def list_calls(path: str, user_id: str, limit: int = 50) -> list[dict[str, Any]]:
    with closing(connect(path)) as connection:
        rows = connection.execute(
            "SELECT * FROM mcp_tool_calls WHERE user_id = ? ORDER BY id DESC LIMIT ?",
            (user_id, max(1, min(int(limit), 200))),
        ).fetchall()
    items = []
    for row in rows:
        data = dict(row)
        data["ok"] = bool(data.get("ok"))
        items.append(data)
    return items


def _create_approval(path: str, user_id: str, server: dict[str, Any], tool: dict[str, Any], arguments: dict[str, Any]) -> dict[str, Any]:
    from app.services.owner_store import OwnerStore

    summary = summarize_input(arguments)
    proposal = OwnerStore(path).create_proposal(
        user_id,
        title=f"Connector tool call: {server['name']} / {tool['name']}",
        reason=f"The model wants to run the risky connector tool '{tool['name']}' on '{server['name']}'. Input: {summary}",
        exact_change=(
            "Approving runs this one tool call once through the connector, with the saved input. "
            "It does not change connector settings or run anything else."
        ),
        risk="high",
    )
    approval_id = uuid4().hex
    now = _now()
    call_id = _log_call(
        path,
        user_id=user_id,
        server=server,
        tool_name=tool["name"],
        arguments=arguments,
        status="pending_approval",
        ok=False,
        error="Waiting for owner approval.",
        approval_id=approval_id,
    )
    with closing(connect(path)) as connection:
        connection.execute(
            "INSERT INTO mcp_approvals (id, user_id, server_id, server_name, tool_name,"
            " arguments_json, proposal_id, status, call_id, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?)",
            (
                approval_id,
                user_id,
                server["id"],
                server["name"],
                tool["name"],
                json.dumps(arguments, ensure_ascii=False)[:MAX_ARGUMENT_CHARS],
                proposal["id"],
                call_id,
                now,
                now,
            ),
        )
        connection.commit()
    return {"approval_id": approval_id, "proposal_id": proposal["id"], "call_id": call_id}


def _queue_runner_job(path: str, user_id: str, *, title: str, kind: str, payload: dict[str, Any]) -> str:
    job_id = uuid4().hex
    now = _now()
    with closing(connect(path)) as connection:
        connection.execute(
            "INSERT INTO local_runner_jobs (id, user_id, title, kind, status, payload_json,"
            " created_at, updated_at) VALUES (?, ?, ?, ?, 'queued', ?, ?, ?)",
            (job_id, user_id, _raw(title, 160), kind, json.dumps(payload, ensure_ascii=False)[:20000], now, now),
        )
        connection.commit()
    return job_id


def _execute_now(path: str, user_id: str, server: dict[str, Any], tool: dict[str, Any], arguments: dict[str, Any], *, call_id: int | None = None, approval_id: str = "") -> dict[str, Any]:
    if server["transport"] == "stdio":
        payload = {
            "server_id": server["id"],
            "command": server["config"].get("command", ""),
            "args": server["config"].get("args") or [],
            "tool_name": tool["name"],
            "arguments": arguments,
            "timeout_seconds": int(server["config"].get("timeout_seconds") or DEFAULT_TIMEOUT),
        }
        job_id = _queue_runner_job(
            path, user_id, title=f"MCP call {server['name']} / {tool['name']}", kind="mcp_call", payload=payload
        )
        if call_id is None:
            call_id = _log_call(
                path, user_id=user_id, server=server, tool_name=tool["name"], arguments=arguments,
                status="queued", ok=False, error="", approval_id=approval_id, job_id=job_id,
            )
        else:
            _finish_call(path, call_id, status="queued", ok=False, job_id=job_id)
        return {
            "ok": True,
            "status": "queued",
            "job_id": job_id,
            "call_id": call_id,
            "message": "Queued for your local runner. The result will appear in the call log.",
        }
    timeout = float(server["config"].get("timeout_seconds") or DEFAULT_TIMEOUT)
    started = time.monotonic()
    try:
        outcome = http_call_tool(str(server["config"].get("url") or ""), tool["name"], arguments, timeout)
    except ConnectorError as exc:
        duration = int((time.monotonic() - started) * 1000)
        status_name = "timeout" if isinstance(exc, McpTimeout) else "failed"
        _set_status(path, server["id"], "error", str(exc))
        if call_id is None:
            call_id = _log_call(path, user_id=user_id, server=server, tool_name=tool["name"], arguments=arguments, status=status_name, ok=False, error=str(exc), duration_ms=duration, approval_id=approval_id)
        else:
            _finish_call(path, call_id, status=status_name, ok=False, error=str(exc), duration_ms=duration)
        return {"ok": False, "status": status_name, "error": str(exc), "call_id": call_id, "duration_ms": duration}
    duration = int((time.monotonic() - started) * 1000)
    ok = bool(outcome.get("ok"))
    error = "" if ok else _raw(outcome.get("content"), 500) or "The tool returned an error."
    status_name = "done" if ok else "failed"
    with closing(connect(path)) as connection:
        connection.execute(
            "UPDATE mcp_servers SET last_used_at = ?, status = ?, status_detail = ?, updated_at = ? WHERE id = ?",
            (_now(), "connected" if ok else "error", "" if ok else _raw(error, 300), _now(), server["id"]),
        )
        connection.commit()
    if call_id is None:
        call_id = _log_call(path, user_id=user_id, server=server, tool_name=tool["name"], arguments=arguments, status=status_name, ok=ok, error=error, duration_ms=duration, approval_id=approval_id)
    else:
        _finish_call(path, call_id, status=status_name, ok=ok, error=error, duration_ms=duration)
    return {"ok": ok, "status": status_name, "result": outcome.get("content"), "error": error, "call_id": call_id, "duration_ms": duration}


def test_connection(path: str, user_id: str, server_id: str) -> dict[str, Any]:
    server = _require_server(path, user_id, server_id)
    if server["transport"] == "stdio":
        payload = {
            "server_id": server["id"],
            "command": server["config"].get("command", ""),
            "args": server["config"].get("args") or [],
            "timeout_seconds": int(server["config"].get("timeout_seconds") or DEFAULT_TIMEOUT),
        }
        job_id = _queue_runner_job(
            path, user_id, title=f"MCP test {server['name']}", kind="mcp_test", payload=payload
        )
        _set_status(path, server["id"], "offline", "Waiting for your local runner to test this stdio connector.")
        return {"status": "queued", "job_id": job_id, "message": "Test queued for your local runner. Start it on your PC to run the test."}
    timeout = float(server["config"].get("timeout_seconds") or DEFAULT_TIMEOUT)
    try:
        fresh = http_list_tools(str(server["config"].get("url") or ""), timeout)
    except ConnectorError as exc:
        _set_status(path, server["id"], "error", str(exc))
        raise ConnectorError(str(exc), status_code=502 if exc.status_code != 504 else 504) from exc
    merged = _merge_tools(server["tools"], fresh)
    with closing(connect(path)) as connection:
        connection.execute(
            "UPDATE mcp_servers SET tools_json = ?, status = 'connected', status_detail = '', updated_at = ? WHERE id = ? AND user_id = ?",
            (json.dumps(merged, ensure_ascii=False), _now(), server["id"], user_id),
        )
        connection.commit()
    updated = _require_server(path, user_id, server_id)
    return {"status": "connected", "tool_count": len(merged), "server": updated}


def run_tool(path: str, user_id: str, server_id: str, tool_name: str, arguments: Any, *, tool_label: str = "") -> dict[str, Any]:
    server = _require_server(path, user_id, server_id)
    if not server["enabled"]:
        raise ConnectorError("Turn this connector on before running its tools.", status_code=409)
    if server["status"] != "connected" and server["transport"] != "stdio":
        raise ConnectorError("This connector is not connected. Test the connection first.", status_code=409)
    clean_name = _raw(tool_name, 80)
    tool = next((item for item in server["tools"] if item.get("name") == clean_name), None)
    if tool is None:
        raise ConnectorError("That tool is not in this connector's tool list. Run Test connection to refresh.", status_code=404)
    if not isinstance(arguments, dict):
        raise ConnectorError("Tool input must be a JSON object.")
    if len(json.dumps(arguments, ensure_ascii=False)) > MAX_ARGUMENT_CHARS:
        raise ConnectorError("Tool input is too large.")
    if tool.get("shell") and not tool.get("shell_enabled"):
        raise ConnectorError(
            "Shell tools are disabled for this connector. Enable the shell tool first; it still needs approval for every run.",
            status_code=403,
        )
    if tool.get("risky"):
        approval = _create_approval(path, user_id, server, tool, arguments)
        return {
            "ok": False,
            "status": "pending_approval",
            "approval_id": approval["approval_id"],
            "proposal_id": approval["proposal_id"],
            "call_id": approval["call_id"],
            "message": "This tool is marked risky. It appears in the approvals list and will not run until you approve it.",
        }
    return _execute_now(path, user_id, server, tool, arguments)


def handle_proposal_decision(path: str, proposal_id: str, decision: str) -> dict[str, Any] | None:
    """Run an approved connector call once, or mark it denied. Other proposals are untouched."""
    with closing(connect(path)) as connection:
        row = connection.execute(
            "SELECT * FROM mcp_approvals WHERE proposal_id = ?", (proposal_id,)
        ).fetchone()
        if row is None:
            return None
        approval = dict(row)
        if approval["status"] != "pending":
            return {"status": approval["status"], "skipped": True}
        if decision != "approved":
            connection.execute(
                "UPDATE mcp_approvals SET status = 'rejected', updated_at = ? WHERE id = ?",
                (_now(), approval["id"]),
            )
            connection.commit()
            _finish_call(path, approval.get("call_id"), status="denied", ok=False, error="Rejected by owner.")
            return {"status": "rejected"}
        connection.execute(
            "UPDATE mcp_approvals SET status = 'approved', updated_at = ? WHERE id = ?",
            (_now(), approval["id"]),
        )
        connection.commit()
    server = _get_server(path, str(approval["user_id"]), str(approval["server_id"]))
    if server is None:
        _finish_call(path, approval.get("call_id"), status="failed", ok=False, error="The connector was removed before approval.")
        return {"status": "failed", "error": "The connector was removed."}
    tool = next((item for item in server["tools"] if item.get("name") == approval["tool_name"]), None)
    if tool is None:
        _finish_call(path, approval.get("call_id"), status="failed", ok=False, error="The tool is no longer listed on this connector.")
        return {"status": "failed", "error": "Tool missing."}
    try:
        arguments = json.loads(approval.get("arguments_json") or "{}")
        if not isinstance(arguments, dict):
            arguments = {}
    except ValueError:
        arguments = {}
    outcome = _execute_now(
        path, str(approval["user_id"]), server, tool, arguments,
        call_id=approval.get("call_id"), approval_id=approval["id"],
    )
    return {"status": outcome.get("status"), "ok": outcome.get("ok"), "call_id": outcome.get("call_id")}


def on_runner_job_complete(path: str, user_id: str, job_id: str, kind: str, payload: dict[str, Any], result: dict[str, Any], job_status: str, error: str) -> None:
    """Apply a stdio MCP test or call result reported by the local runner."""
    if kind not in {"mcp_test", "mcp_call"}:
        return
    server_id = str(payload.get("server_id") or "")
    server = _get_server(path, user_id, server_id)
    if server is None:
        return
    ok = job_status == "done"
    if kind == "mcp_test":
        if not ok:
            _set_status(path, server_id, "error", error or "The local runner could not start this MCP server.")
            return
        fresh = [item for item in (normalize_tool(raw) for raw in (result.get("tools") or []) if isinstance(raw, dict)) if item]
        merged = _merge_tools(server["tools"], fresh)
        with closing(connect(path)) as connection:
            connection.execute(
                "UPDATE mcp_servers SET tools_json = ?, status = 'connected', status_detail = '', updated_at = ? WHERE id = ?",
                (json.dumps(merged, ensure_ascii=False), _now(), server_id),
            )
            connection.commit()
        return
    # Tool call finished on the runner.
    with closing(connect(path)) as connection:
        row = connection.execute(
            "SELECT id FROM mcp_tool_calls WHERE job_id = ? AND user_id = ? ORDER BY id DESC LIMIT 1",
            (job_id, user_id),
        ).fetchone()
    call_id = int(row["id"]) if row is not None else None
    is_error = bool(result.get("isError")) or not ok
    blocks = result.get("content") if isinstance(result.get("content"), list) else []
    text = "\n".join(str(item.get("text")) for item in blocks if isinstance(item, dict) and item.get("text") is not None)
    if not text and result:
        text = json.dumps(result, ensure_ascii=False)[:12000]
    call_error = "" if not is_error else _raw(error or text or "The connector tool returned an error.", 600)
    timeout = bool(re.search(r"timed?\s*out|timeout", call_error, re.I))
    status_name = "done" if not is_error else ("timeout" if timeout else "failed")
    _finish_call(path, call_id, status=status_name, ok=not is_error, error=call_error)
    if text:
        # Keep the real result visible in the log error-free path via status_detail.
        pass
    with closing(connect(path)) as connection:
        connection.execute(
            "UPDATE mcp_servers SET status = ?, status_detail = ?, last_used_at = ?, updated_at = ? WHERE id = ?",
            ("connected" if not is_error else "error", "" if not is_error else call_error[:300], _now(), _now(), server_id),
        )
        connection.commit()


# ---------------------------------------------------------------------------
# Chat integration: expose enabled connectors as capped tools
# ---------------------------------------------------------------------------


class ConnectorToolbox:
    """Tools from enabled connectors for one chat turn, with a hard call cap."""

    def __init__(self, path: str, user_id: str, *, max_calls: int = DEFAULT_MAX_CALLS_PER_TURN) -> None:
        self.path = str(path)
        self.user_id = user_id
        self.max_calls = max(0, int(max_calls))
        self.calls_used = 0
        self._tools: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {}
        for server in list_servers(self.path, user_id):
            if not server["enabled"] or server["status"] != "connected":
                continue
            slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", server["name"]).strip("_")[:24] or "server"
            for tool in server["tools"]:
                if tool.get("shell") and not tool.get("shell_enabled"):
                    continue
                name = "mcp__" + slug + "__" + re.sub(r"[^a-zA-Z0-9_-]+", "_", str(tool["name"]))[:40]
                name = name[:64]
                self._tools[name] = (server, tool)
        self.failures: list[str] = []

    def has_tool(self, name: str) -> bool:
        return name in self._tools

    def schemas(self) -> list[dict[str, Any]]:
        offered: list[dict[str, Any]] = []
        for name, (server, tool) in self._tools.items():
            schema = tool.get("input_schema") if isinstance(tool.get("input_schema"), dict) else {"type": "object", "properties": {}}
            params = {"type": "object", "properties": schema.get("properties") or {}, "required": schema.get("required") or []}
            risk_note = " Risky: each run needs the owner's approval before it runs." if tool.get("risky") else ""
            offered.append(
                {
                    "type": "function",
                    "function": {
                        "name": name,
                        "description": f"[{server['name']}] {tool.get('description') or tool['name']}.{risk_note}"[:500],
                        "parameters": params,
                    },
                }
            )
        return offered

    def is_risky(self, name: str) -> bool:
        """True when this connector tool uses its own owner approval list."""
        entry = self._tools.get(name)
        return bool(entry and entry[1].get("risky"))

    def execute(self, name: str, arguments: dict[str, Any]):
        from app.services.web_tools import ToolResult

        if name not in self._tools:
            return ToolResult(content="That connector tool is not available.", ok=False, detail="unknown connector tool", status="error")
        if self.calls_used >= self.max_calls:
            return ToolResult(content="Connector tool call limit reached for this turn. Answer with what you already have.", ok=False, detail="connector call limit reached", status="limit")
        self.calls_used += 1
        server, tool = self._tools[name]
        try:
            outcome = run_tool(self.path, self.user_id, server["id"], tool["name"], arguments)
        except ConnectorError as exc:
            self.failures.append(f"{server['name']}/{tool['name']}: {exc}")
            return ToolResult(content=f"Connector tool failed: {exc}", ok=False, detail=_raw(exc, 160), status="error")
        status = str(outcome.get("status") or "")
        if status == "pending_approval":
            return ToolResult(
                content=(
                    f"Approval needed: {server['name']} / {tool['name']} is risky and waits in the approvals list. "
                    "It did not run. Tell the owner to approve it there."
                ),
                ok=False,
                detail="needs approval",
                status="pending_approval",
            )
        if outcome.get("ok"):
            content = str(outcome.get("result") or outcome.get("message") or "Done.")[:4000]
            return ToolResult(content=f"{server['name']} / {tool['name']} result:\n{content}", ok=True, detail="connector tool ok", status="ok", result_count=1)
        message = str(outcome.get("error") or outcome.get("message") or "Connector tool failed.")
        self.failures.append(f"{server['name']}/{tool['name']}: {message}")
        return ToolResult(content=f"Connector tool failed: {message}", ok=False, detail=_raw(message, 160), status=str(outcome.get("status") or "error"))
