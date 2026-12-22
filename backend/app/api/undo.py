"""Owner-facing undo list and exact inverse for Nexus's own changes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status

from app.api.auth import AuthUser, get_current_user
from app.core.config import settings
from app.services.nexus_router import NexusRouter, get_key_pool
from app.services.undo_store import (
    UNDO_WINDOW_DAYS,
    UndoError,
    list_undo,
    undo_action,
)

router = APIRouter(prefix="/undo", tags=["undo"])


def _database_path(request: Request) -> str:
    return str(
        getattr(request.app.state, "database_path", None) or settings.database_path
    )


@router.get("")
def get_undo_list(
    request: Request,
    response: Response,
    limit: int = Query(default=8, ge=1, le=30),
    user: AuthUser = Depends(get_current_user),
) -> dict:
    """Return this account's available undo rows, newest first."""
    response.headers["Cache-Control"] = "no-store"
    return {
        "undo": list_undo(user.id, _database_path(request), limit=limit),
        "window_days": UNDO_WINDOW_DAYS,
    }


@router.post("/{undo_id}")
def apply_undo(
    undo_id: str,
    request: Request,
    response: Response,
    user: AuthUser = Depends(get_current_user),
    pool: NexusRouter = Depends(get_key_pool),
) -> dict:
    """Apply one recorded inverse, or refuse plainly and change nothing."""
    response.headers["Cache-Control"] = "no-store"
    try:
        return undo_action(
            user.id,
            _database_path(request),
            undo_id,
            pool=pool,
        )
    except UndoError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
