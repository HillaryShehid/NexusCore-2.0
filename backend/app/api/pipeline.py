"""API for the autonomous acquisition pipeline: settings, log and manual run."""

from __future__ import annotations

import hmac
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, Field

from app.api.auth import AuthUser, current_user_or_none, get_current_user
from app.core.coalesce import coalesce, invalidate_coalesced
from app.core.config import settings
from app.services import pipeline_store
from app.services.auto_pipeline import run_pipeline_pass
from app.services.quote_intake import resolve_owner_user_id

router = APIRouter(prefix="/pipeline", tags=["pipeline"])


class PipelineSettingsIn(BaseModel):
    paused: bool | None = None
    sending_paused: bool | None = None
    daily_send_cap: int | None = Field(default=None, ge=1, le=500)


class PipelineRunIn(BaseModel):
    force_discovery: bool = True


def _database_path(request: Request) -> str:
    return str(
        getattr(request.app.state, "database_path", None) or settings.database_path
    )


def _is_owner(user: AuthUser) -> bool:
    return bool(user.is_admin or user.local)


def _owner(user: AuthUser) -> AuthUser:
    if not _is_owner(user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the owner can control the auto pipeline.",
        )
    return user


def _owner_or_cron(request: Request, user: AuthUser | None) -> str:
    path = _database_path(request)
    owner = resolve_owner_user_id(path)
    secret = (settings.nexus_cron_secret or "").strip()
    provided = (request.headers.get("x-nexus-cron-secret") or "").strip()
    if secret and provided and hmac.compare_digest(secret, provided):
        return owner
    if user is not None and _is_owner(user):
        return owner
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Sign in as the owner or present the scheduler secret.",
        )
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Only the owner can control the auto pipeline.",
    )


@router.get("/overview")
def pipeline_overview(
    request: Request,
    response: Response,
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    _owner(user)
    response.headers["Cache-Control"] = "no-store"
    path = _database_path(request)

    def read() -> dict[str, Any]:
        return {
            "settings": pipeline_store.get_pipeline_settings(path),
            "jobs": pipeline_store.list_jobs(
                path, resolve_owner_user_id(path), limit=60
            ),
        }

    return coalesce(("pipeline_overview", path, user.id), read)


@router.get("/jobs")
def pipeline_jobs(
    request: Request,
    response: Response,
    limit: int = Query(default=60, ge=1, le=200),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    _owner(user)
    response.headers["Cache-Control"] = "no-store"
    path = _database_path(request)
    return {
        "jobs": pipeline_store.list_jobs(path, resolve_owner_user_id(path), limit=limit)
    }


@router.patch("/settings")
def update_pipeline_settings(
    request: Request,
    response: Response,
    payload: PipelineSettingsIn,
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    _owner(user)
    response.headers["Cache-Control"] = "no-store"
    path = _database_path(request)
    try:
        updated = pipeline_store.set_pipeline_settings(
            path, payload.model_dump(exclude_unset=True)
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    invalidate_coalesced("pipeline_overview")
    invalidate_coalesced("autonomy_status")
    return {"settings": updated}


@router.post("/discover")
def run_pipeline_discovery(
    request: Request,
    response: Response,
    user: AuthUser | None = Depends(current_user_or_none),
) -> dict[str, Any]:
    """Run the throttled discovery job from the owner session or cron secret."""
    response.headers["Cache-Control"] = "no-store"
    owner = _owner_or_cron(request, user)
    path = _database_path(request)
    from app.services import account_dials

    if not account_dials.autonomy_enabled(path, owner):
        return {
            "status": "off",
            "skipped": True,
            "reason": "Nexus autonomy is switched off. No discovery job ran.",
        }
    # The master switch owns a background loop that runs the full pass
    # (discover, contacts, outreach, replies, Partners and Builder).
    return {
        "status": "handled",
        "skipped": True,
        "reason": "Nexus autonomy is on. The background loop runs the full pass.",
    }


@router.post("/run")
def run_pipeline_now(
    request: Request,
    response: Response,
    payload: PipelineRunIn | None = Body(default=None),
    user: AuthUser | None = Depends(current_user_or_none),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    owner = _owner_or_cron(request, user)
    path = _database_path(request)
    gateway = None
    try:
        from app.services.sale_watch import build_gateway_for_user

        gateway = build_gateway_for_user(request.app, owner)
    except Exception:  # noqa: BLE001 - discovery and email still run without a model
        gateway = None
    result = run_pipeline_pass(
        path,
        user_id=owner,
        gateway=gateway,
        discover=True,
        force_discovery=bool(payload.force_discovery) if payload else True,
        poll_replies=True,
        build=True,
        send=True,
        sync_partners=True,
    )
    invalidate_coalesced("pipeline_overview")
    invalidate_coalesced("autonomy_status")
    invalidate_coalesced("autonomy_activity")
    return result
