"""API for the autonomous 15-minute Nexus pass and its activity log."""

from __future__ import annotations

import hmac

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel

from app.api.auth import AuthUser, current_user_or_none, get_current_user
from app.core.coalesce import coalesce, invalidate_coalesced
from app.core.config import settings
from app.services import autonomy_runner
from app.services.autonomy import run_autonomy_pass
from app.services.autonomy_store import AutonomyStore
from app.services.quote_intake import resolve_owner_user_id
from app.services.undo_store import UNDO_WINDOW_DAYS, list_undo

router = APIRouter(prefix="/autonomy", tags=["autonomy"])


class PassTrigger(BaseModel):
    trigger: str | None = None


class SwitchIn(BaseModel):
    enabled: bool


def _database_path(request: Request) -> str:
    return str(
        getattr(request.app.state, "database_path", None) or settings.database_path
    )


def _is_owner(user: AuthUser) -> bool:
    return bool(user.is_admin or user.local)


@router.post("/pass")
def trigger_autonomy_pass(
    request: Request,
    response: Response,
    payload: PassTrigger | None = Body(default=None),
    user: AuthUser | None = Depends(current_user_or_none),
) -> dict:
    """Run one pass for the owner. Accepts an owner session or cron secret."""
    response.headers["Cache-Control"] = "no-store"
    path = _database_path(request)
    secret = (settings.nexus_cron_secret or "").strip()
    provided = (request.headers.get("x-nexus-cron-secret") or "").strip()
    if secret and provided and hmac.compare_digest(secret, provided):
        owner_id = resolve_owner_user_id(path)
        trigger = "cron"
    elif user is not None and _is_owner(user):
        owner_id = user.id
        trigger = "manual"
    else:
        if user is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Sign in as the owner or present the scheduler secret.",
            )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the owner can run a Nexus pass.",
        )
    result = run_autonomy_pass(
        request.app,
        trigger=trigger,
        database_path=path,
        owner_id=owner_id,
    )
    invalidate_coalesced("autonomy_status")
    invalidate_coalesced("autonomy_activity")
    invalidate_coalesced("pipeline_overview")
    return result


@router.get("/status")
def get_autonomy_switch_status(
    request: Request,
    response: Response,
    user: AuthUser = Depends(get_current_user),
) -> dict:
    """Live master-switch state, current job, activity and honest blockers."""
    response.headers["Cache-Control"] = "no-store"
    if not _is_owner(user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the owner can read the Nexus switch.",
        )
    path = _database_path(request)
    app = request.app
    return coalesce(
        ("autonomy_status", path, user.id),
        lambda: autonomy_runner.status(app, path, user.id),
    )


@router.post("/switch")
def set_autonomy_switch(
    payload: SwitchIn,
    request: Request,
    response: Response,
    user: AuthUser = Depends(get_current_user),
) -> dict:
    """Turn the master autonomy switch on or off and persist it per account."""
    response.headers["Cache-Control"] = "no-store"
    if not _is_owner(user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the owner can change the Nexus switch.",
        )
    path = _database_path(request)
    autonomy_runner.set_enabled(request.app, path, user.id, bool(payload.enabled))
    invalidate_coalesced("autonomy_status")
    return autonomy_runner.status(request.app, path, user.id)


@router.get("/activity")
def get_autonomy_activity(
    request: Request,
    response: Response,
    limit: int = Query(default=10, ge=1, le=30),
    user: AuthUser = Depends(get_current_user),
) -> dict:
    """Return the owner's pass log and notices, and mark notices as seen."""
    response.headers["Cache-Control"] = "no-store"
    if not _is_owner(user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the owner can read Nexus activity.",
        )
    path = _database_path(request)

    def read() -> dict:
        store = AutonomyStore(path)
        result = store.activity(user.id, limit=limit)
        result["undo"] = list_undo(user.id, path, limit=8)
        result["undo_window_days"] = UNDO_WINDOW_DAYS
        return result

    return coalesce(("autonomy_activity", path, user.id, limit), read)


@router.post("/activity/seen")
def mark_autonomy_activity_seen(
    request: Request,
    response: Response,
    user: AuthUser = Depends(get_current_user),
) -> dict:
    """Mark the owner's visible notices as seen after the panel is opened."""
    response.headers["Cache-Control"] = "no-store"
    if not _is_owner(user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the owner can update Nexus activity.",
        )
    store = AutonomyStore(_database_path(request))
    seen = store.mark_seen(user.id)
    invalidate_coalesced("autonomy_activity")
    return {"ok": True, "seen": seen}
