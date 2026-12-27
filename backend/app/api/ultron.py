"""Ultron guard settings, approvals and honest cloud limits."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from app.api.auth import AuthUser, get_current_user
from app.core.config import settings
from app.services.ultron_guard import UltronGuard, read_settings, save_settings

router = APIRouter(prefix="/ultron", tags=["ultron"])


def _path(request: Request) -> str:
    return str(getattr(request.app.state, "database_path", None) or settings.database_path)


class UltronSettingsIn(BaseModel):
    wake_word: str | None = Field(default=None, max_length=30)
    wake_enabled: bool | None = None


@router.get("/status")
def ultron_status(
    request: Request,
    response: Response,
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    path = _path(request)
    guard = UltronGuard(path, user.id)
    config = read_settings(path, user.id)
    return {
        **config,
        "pending_approvals": guard.pending_count(),
        "gate": {
            "enabled": True,
            "description": (
                "Every risky action (money, external sends, publishing, deletes, shell or "
                "upload tools) waits for your OK before it runs. Safe read and search tools "
                "run normally."
            ),
        },
        "screen_control": {
            "available": False,
            "note": (
                "Cloud Nexus cannot move a Windows mouse or install OpenUltron. This gate "
                "and the browser wake word are the parts that work here."
            ),
        },
    }


@router.put("/settings")
def ultron_settings(
    payload: UltronSettingsIn,
    request: Request,
    response: Response,
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    try:
        saved = save_settings(
            _path(request),
            user.id,
            wake_word=payload.wake_word,
            wake_enabled=payload.wake_enabled,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {**saved, "ok": True, "message": "Ultron settings saved."}


@router.get("/approvals")
def ultron_approvals(
    request: Request,
    response: Response,
    status: str = "pending",
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    guard = UltronGuard(_path(request), user.id)
    items = guard.list_approvals(status=status)
    return {"items": items, "count": len(items), "pending": guard.pending_count()}


@router.post("/approvals/{approval_id}/approve")
def ultron_approve(
    approval_id: str,
    request: Request,
    response: Response,
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    item = UltronGuard(_path(request), user.id).decide(approval_id, True)
    if item is None:
        raise HTTPException(status_code=404, detail="That pending approval was not found.")
    return {"item": item, "ok": True, "message": "Approved once. The action can run on the next call."}


@router.post("/approvals/{approval_id}/reject")
def ultron_reject(
    approval_id: str,
    request: Request,
    response: Response,
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    item = UltronGuard(_path(request), user.id).decide(approval_id, False)
    if item is None:
        raise HTTPException(status_code=404, detail="That pending approval was not found.")
    return {"item": item, "ok": True, "message": "Rejected. The action did not run."}
