"""API for the agent swarm: overnight sweep, reviews and morning report."""

from __future__ import annotations

import hmac
import os
from datetime import datetime, timezone

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel

from app.api.auth import AuthUser, current_user_or_none, get_current_user
from app.core.config import settings
from app.services.agent_swarm import (
    AgentSwarmStore,
    is_quiet_hours,
    run_swarm_sweep,
    should_auto_sweep,
)
from app.services.quote_intake import resolve_owner_user_id

router = APIRouter(prefix="/swarm", tags=["swarm"])


class SweepTrigger(BaseModel):
    force: bool | None = None


def _database_path(request: Request) -> str:
    return str(
        getattr(request.app.state, "database_path", None) or settings.database_path
    )


def _is_owner(user: AuthUser) -> bool:
    return bool(user.is_admin or user.local)


@router.post("/sweep")
def trigger_swarm_sweep(
    request: Request,
    response: Response,
    payload: SweepTrigger | None = Body(default=None),
    user: AuthUser | None = Depends(current_user_or_none),
) -> dict:
    """Run one swarm sweep. Accepts an owner session or the cron secret."""
    response.headers["Cache-Control"] = "no-store"
    path = _database_path(request)
    secret = (settings.nexus_cron_secret or "").strip()
    provided = (request.headers.get("x-nexus-cron-secret") or "").strip()
    trigger = "manual"
    if secret and provided and hmac.compare_digest(secret, provided):
        owner_id = resolve_owner_user_id(path)
        trigger = "cron"
    elif user is not None and _is_owner(user):
        owner_id = user.id
    else:
        if user is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Sign in as the owner or present the scheduler secret.",
            )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the owner can run the agent swarm.",
        )
    force = payload.force if payload is not None and payload.force is not None else None
    now = datetime.now(timezone.utc)
    if trigger == "cron":
        if force is False:
            return {"status": "skipped", "reason": "Force is off.", "user_id": owner_id}
        if force is not True and not should_auto_sweep(_path(path), owner_id, now):
            return {
                "status": "skipped",
                "reason": "Outside overnight hours or already swept recently.",
                "user_id": owner_id,
                "overnight": is_quiet_hours(now),
            }
    result = run_swarm_sweep(
        path, user_id=owner_id, now=now, app=request.app, window_hours=36
    )
    if result.get("status") == "ran" and trigger == "cron":
        store = AgentSwarmStore(_path(path))
        store.set_last_auto_sweep(owner_id, now)
    result["trigger"] = trigger
    return result


def _path(value: str):
    from pathlib import Path

    return Path(value)


@router.get("/report")
def get_swarm_report(
    request: Request,
    response: Response,
    date: str | None = Query(default=None),
    user: AuthUser = Depends(get_current_user),
) -> dict:
    """Latest morning report (or one date) plus the recent report list."""
    response.headers["Cache-Control"] = "no-store"
    if not _is_owner(user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the owner can read the swarm report.",
        )
    store = AgentSwarmStore(_database_path(request))
    report = store.get_report(user.id, date)
    return {
        "report": report,
        "reports": store.list_reports(user.id, limit=7),
    }


@router.get("/reviews")
def list_swarm_reviews(
    request: Request,
    response: Response,
    source: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    user: AuthUser = Depends(get_current_user),
) -> dict:
    """Reviewer verdicts and their problems, scoped to the account."""
    response.headers["Cache-Control"] = "no-store"
    store = AgentSwarmStore(_database_path(request))
    include_all = _is_owner(user)
    rows = store.list_reviews(
        user.id, include_all=include_all, limit=limit, source=source
    )
    return {"items": rows, "count": len(rows)}


@router.get("/status")
def get_swarm_status(
    request: Request,
    response: Response,
    user: AuthUser = Depends(get_current_user),
) -> dict:
    """Small status row for the owner view."""
    response.headers["Cache-Control"] = "no-store"
    if not _is_owner(user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the owner can read swarm status.",
        )
    path = _database_path(request)
    store = AgentSwarmStore(path)
    now = datetime.now(timezone.utc)
    return {
        "enabled": os.environ.get("NEXUS_SWARM_SCHEDULER", "1") != "0",
        "overnight": is_quiet_hours(now),
        "last_auto_sweep": store.last_auto_sweep(user.id),
        "report_date": (store.get_report(user.id) or {}).get("report_date") or "",
        "report_summary": (store.get_report(user.id) or {}).get("summary") or "",
    }
