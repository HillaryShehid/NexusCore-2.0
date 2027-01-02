"""Home dashboard, per-account control dials and Spotify music endpoints."""

from __future__ import annotations

import json
import os
from contextlib import closing
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from app.api.auth import AuthUser, get_current_user
from app.core.coalesce import invalidate_coalesced
from app.core.config import settings
from app.db import connect, initialize
from app.services import account_dials, music
from app.services.clock import greeting_word, resolve_timezone

router = APIRouter(prefix="/home", tags=["home"])
dials_router = APIRouter(prefix="/dials", tags=["dials"])
music_router = APIRouter(prefix="/music", tags=["music"])


def _path(request: Request) -> str:
    return str(getattr(request.app.state, "database_path", None) or settings.database_path)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


def _rows(path: str, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    try:
        with closing(connect(path)) as connection:
            return [dict(row) for row in connection.execute(sql, params).fetchall()]
    except Exception:  # noqa: BLE001 - a new install may not have a table yet
        return []


def _one(path: str, sql: str, params: tuple[Any, ...] = (), default: Any = 0) -> Any:
    rows = _rows(path, sql, params)
    if not rows:
        return default
    value = next(iter(rows[0].values()), default)
    return default if value is None else value


def _display_name(path: str, user: AuthUser) -> str:
    rows = _rows(path, "SELECT * FROM users WHERE id = ? LIMIT 1", (user.id,))
    if rows:
        row = rows[0]
        for key in ("display_name", "name", "full_name", "email"):
            value = str(row.get(key) or "").strip()
            if value:
                return value.split("@")[0].split()[0].title()
    fallback = (user.display_name or "").strip()
    return fallback.split("@")[0].split()[0].title() if fallback else "Hilal"




def _job_count(path: str, since: str | None = None) -> int:
    total = 0
    for table in ("owner_jobs", "long_jobs"):
        sql = f"SELECT COUNT(*) AS n FROM {table} WHERE status IN ('done', 'succeeded', 'completed')"
        params: tuple[Any, ...] = ()
        if since:
            sql += " AND created_at >= ?"
            params = (since,)
        total += int(_one(path, sql, params, 0) or 0)
    sql = "SELECT COUNT(*) AS n FROM local_runner_jobs WHERE status = 'done'"
    params = ()
    if since:
        sql += " AND created_at >= ?"
        params = (since,)
    total += int(_one(path, sql, params, 0) or 0)
    return total


def _jobs_created_between(path: str, start: str, end: str) -> int:
    total = 0
    for table in ("owner_jobs", "long_jobs", "local_runner_jobs"):
        total += int(
            _one(path, f"SELECT COUNT(*) AS n FROM {table} WHERE created_at >= ? AND created_at < ?", (start, end), 0) or 0
        )
    return total


def home_summary(path: str, user: AuthUser) -> dict[str, Any]:
    initialize(path)
    now = _now()
    week_ago = now - timedelta(days=7)
    two_weeks_ago = now - timedelta(days=14)

    jobs_total = _job_count(path)
    jobs_this_week = _job_count(path, _iso(week_ago))
    jobs_last_week = _job_count(path, _iso(two_weeks_ago)) - jobs_this_week
    sites_built = int(_one(path, "SELECT COUNT(*) AS n FROM built_sites", (), 0) or 0)
    sites_this_week = int(_one(path, "SELECT COUNT(*) AS n FROM built_sites WHERE created_at >= ?", (_iso(week_ago),), 0) or 0)
    chats_answered = int(_one(path, "SELECT COUNT(*) AS n FROM messages WHERE role = 'assistant'", (), 0) or 0)
    chats_this_week = int(_one(path, "SELECT COUNT(*) AS n FROM messages WHERE role = 'assistant' AND created_at >= ?", (_iso(week_ago),), 0) or 0)
    connector_calls = int(_one(path, "SELECT COUNT(*) AS n FROM mcp_tool_calls", (), 0) or 0)
    connector_calls_week = int(_one(path, "SELECT COUNT(*) AS n FROM mcp_tool_calls WHERE created_at >= ?", (_iso(week_ago),), 0) or 0)
    pending_approvals = int(_one(path, "SELECT COUNT(*) AS n FROM fix_proposals WHERE status = 'pending'", (), 0) or 0)
    running_jobs = sum(
        int(_one(path, f"SELECT COUNT(*) AS n FROM {table} WHERE status IN ('running', 'queued')", (), 0) or 0)
        for table in ("owner_jobs", "long_jobs", "local_runner_jobs")
    )
    running_agents = int(
        _one(path, "SELECT COUNT(*) AS n FROM clone_workers WHERE status IN ('running', 'queued')", (), 0) or 0
    ) + running_jobs

    spark: list[dict[str, Any]] = []
    for offset in range(6, -1, -1):
        day = (now - timedelta(days=offset)).date()
        start = f"{day.isoformat()}T00:00:00"
        end = f"{(day + timedelta(days=1)).isoformat()}T00:00:00"
        spark.append({"day": day.strftime("%a"), "value": _jobs_created_between(path, start, end)})

    def delta(now_value: int, before: int) -> dict[str, Any]:
        change = now_value - before
        pct = round((change / before) * 100) if before else (100 if change > 0 else 0)
        return {"value": change, "percent": pct, "direction": "up" if change >= 0 else "down"}

    hero = {
        "key": "jobs_done",
        "label": "Nexus jobs done",
        "value": jobs_total,
        "display": f"{jobs_total:,}",
        "delta": delta(jobs_this_week, jobs_last_week),
        "delta_note": f"{jobs_this_week} this week vs {jobs_last_week} last week",
        "spark": spark,
        "has_data": jobs_total > 0,
    }
    side = [
        {"label": "Sites built", "value": sites_built, "display": f"{sites_built:,}", "delta": delta(sites_this_week, max(0, sites_built - sites_this_week)), "has_data": sites_built > 0},
        {"label": "Chats answered", "value": chats_answered, "display": f"{chats_answered:,}", "delta": delta(chats_this_week, max(0, chats_answered - chats_this_week)), "has_data": chats_answered > 0},
        {"label": "Connector tool calls", "value": connector_calls, "display": f"{connector_calls:,}", "delta": delta(connector_calls_week, max(0, connector_calls - connector_calls_week)), "has_data": connector_calls > 0},
    ]
    how = [
        {
            "stat": "Nexus jobs done",
            "value": jobs_total,
            "line": (
                f"Nexus finished {jobs_total} local runner and background jobs, tracked in owner_jobs, long_jobs and local_runner_jobs."
                if jobs_total
                else "None yet. Finished local runner and background jobs will count here."
            ),
        },
        {
            "stat": "Sites built",
            "value": sites_built,
            "line": (
                f"The Builder saved {sites_built} site{'s' if sites_built != 1 else ''} in built_sites."
                if sites_built
                else "None yet. Sites you build and save in Builder will count here."
            ),
        },
        {
            "stat": "Chats answered",
            "value": chats_answered,
            "line": (
                f"Nexus sent {chats_answered} assistant repl{'ies' if chats_answered != 1 else 'y'} in your conversations."
                if chats_answered
                else "None yet. Every answer Nexus sends in chat will count here."
            ),
        },
        {
            "stat": "Connector tool calls",
            "value": connector_calls,
            "line": (
                f"{connector_calls} MCP tool call{'s' if connector_calls != 1 else ''} ran through your device connectors, each logged with its result."
                if connector_calls
                else "None yet. Calls you run on Connectors will count here."
            ),
        },
    ]

    activity: list[dict[str, Any]] = []
    for row in _rows(path, "SELECT title, status, created_at FROM owner_jobs ORDER BY created_at DESC LIMIT 5"):
        activity.append({"date": row.get("created_at"), "description": row.get("title") or "Background job", "outcome": "Background job", "status": _pill(row.get("status"))})
    for row in _rows(path, "SELECT title, status, created_at FROM local_runner_jobs ORDER BY created_at DESC LIMIT 5"):
        activity.append({"date": row.get("created_at"), "description": row.get("title") or "Local runner job", "outcome": "Local runner", "status": _pill(row.get("status"))})
    for row in _rows(path, "SELECT tool_name, server_name, status, created_at FROM mcp_tool_calls ORDER BY created_at DESC LIMIT 5"):
        activity.append({"date": row.get("created_at"), "description": f"{row.get('server_name') or 'Connector'} / {row.get('tool_name') or 'tool'}", "outcome": "Connector call", "status": _pill(row.get("status"))})
    for row in _rows(path, "SELECT title, status, created_at FROM fix_proposals ORDER BY created_at DESC LIMIT 5"):
        activity.append({"date": row.get("created_at"), "description": row.get("title") or "Approval request", "outcome": "Approval", "status": _pill(row.get("status"))})
    for row in _rows(path, "SELECT name, created_at FROM built_sites ORDER BY created_at DESC LIMIT 3"):
        activity.append({"date": row.get("created_at"), "description": row.get("name") or "Built site", "outcome": "Site build", "status": "Completed"})
    activity.sort(key=lambda item: str(item.get("date") or ""), reverse=True)
    activity = activity[:6]

    conversations = [
        {"id": row.get("id"), "title": row.get("title") or "Conversation", "updated_at": row.get("updated_at") or row.get("created_at")}
        for row in _rows(path, "SELECT id, title, updated_at, created_at FROM conversations ORDER BY COALESCE(updated_at, created_at) DESC LIMIT 5")
    ]

    brief_parts: list[str] = []
    if jobs_this_week:
        brief_parts.append(f"finished {jobs_this_week} job{'s' if jobs_this_week != 1 else ''}")
    if chats_this_week:
        brief_parts.append(f"answered {chats_this_week} chat message{'s' if chats_this_week != 1 else ''}")
    if connector_calls_week:
        brief_parts.append(f"ran {connector_calls_week} connector tool call{'s' if connector_calls_week != 1 else ''}")
    if pending_approvals:
        brief_parts.append(f"is waiting for your OK on {pending_approvals} approval{'s' if pending_approvals != 1 else ''}")
    if running_agents:
        brief_parts.append(f"has {running_agents} job{'s' if running_agents != 1 else ''} still running")
    brief = (
        "Since last time, Nexus " + ", ".join(brief_parts) + "."
        if brief_parts
        else "Nothing ran since last time. Ask Nexus something below, or turn on a connector, and your real activity will show here."
    )

    local_now = now.astimezone(resolve_timezone(getattr(user, "timezone", None)))
    return {
        "greeting": f"{greeting_word(local_now.hour)}, {_display_name(path, user)}",
        "timezone": str(local_now.tzinfo) if local_now.tzinfo else "America/Toronto",
        "brief": brief,
        "generated_at": _iso(now),
        "hero": hero,
        "side": side,
        "how": how,
        "activity": activity,
        "agents_running": running_agents,
        "pending_approvals": pending_approvals,
        "conversations": conversations,
    }


def _pill(status: Any) -> str:
    value = str(status or "").strip().lower()
    if value in {"done", "succeeded", "completed", "approved", "ok"}:
        return "Completed"
    if value in {"failed", "error", "timeout", "rejected", "denied"}:
        return "Failed"
    if value in {"running", "queued", "pending", "pending_approval"}:
        return "Pending"
    return value.title() if value else "Pending"


@router.get("/summary")
def summary(request: Request, response: Response, user: AuthUser = Depends(get_current_user)) -> dict:
    response.headers["Cache-Control"] = "no-store"
    return home_summary(_path(request), user)


class DialsIn(BaseModel):
    work_level: str | None = None
    money_cap_usd: float | None = Field(default=None, ge=0, le=1000)
    people_cap: int | None = Field(default=None, ge=0, le=500)
    autonomy_enabled: bool | None = None


@dials_router.get("")
def read_dials(request: Request, response: Response, user: AuthUser = Depends(get_current_user)) -> dict:
    response.headers["Cache-Control"] = "no-store"
    return {"dials": account_dials.get_dials(_path(request), user.id)}


@dials_router.patch("")
def write_dials(payload: DialsIn, request: Request, response: Response, user: AuthUser = Depends(get_current_user)) -> dict:
    response.headers["Cache-Control"] = "no-store"
    try:
        path = _path(request)
        saved = account_dials.save_dials(
            path, user.id,
            work_level=payload.work_level,
            money_cap_usd=payload.money_cap_usd,
            people_cap=payload.people_cap,
            autonomy_enabled=payload.autonomy_enabled,
        )
        if payload.autonomy_enabled:
            from app.services import autonomy_runner

            autonomy_runner.start_loop(request.app, path, user.id)
        invalidate_coalesced("autonomy_status")
        invalidate_coalesced("pipeline_overview")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"dials": saved}


@music_router.get("/status")
def music_status(request: Request, response: Response, user: AuthUser = Depends(get_current_user)) -> dict:
    response.headers["Cache-Control"] = "no-store"
    return music.playback(_path(request), user.id)


@music_router.post("/login-url")
def music_login_url(response: Response, user: AuthUser = Depends(get_current_user)) -> dict:
    response.headers["Cache-Control"] = "no-store"
    if not music.configured():
        return {
            "configured": False,
            "url": "",
            "message": "Spotify is not configured on the Nexus server yet. Add SPOTIFY_CLIENT_ID and SPOTIFY_CLIENT_SECRET on Railway, then connect.",
        }
    return {"configured": True, "url": music.login_url(user.id)}


@music_router.get("/callback")
def music_callback(request: Request, code: str = "", state: str = "", error: str = ""):
    """Public OAuth callback. The signed state identifies the account; never a session cookie."""
    target = music.web_url()
    if error or not code:
        return RedirectResponse(f"{target}/?music=error&reason={error or 'no_code'}", status_code=302)
    path = _path(request)
    ok, detail = music.complete_login(path, code, state)
    if not ok:
        return RedirectResponse(f"{target}/?music=error", status_code=302)
    return RedirectResponse(f"{target}/?music=connected", status_code=302)


class MusicControlIn(BaseModel):
    action: str = Field(min_length=1, max_length=30)
    query: str = Field(default="", max_length=200)
    volume: int | None = Field(default=None, ge=0, le=100)


@music_router.post("/control")
def music_control(payload: MusicControlIn, request: Request, response: Response, user: AuthUser = Depends(get_current_user)) -> dict:
    response.headers["Cache-Control"] = "no-store"
    return music.control(_path(request), user.id, payload.action, query=payload.query, volume=payload.volume)


@music_router.post("/disconnect")
def music_disconnect(request: Request, response: Response, user: AuthUser = Depends(get_current_user)) -> dict:
    response.headers["Cache-Control"] = "no-store"
    music.disconnect(_path(request), user.id)
    return {"ok": True}
