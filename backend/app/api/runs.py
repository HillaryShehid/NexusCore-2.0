"""API for the run log, run reviews, lessons and run stats.

Runs are scoped to the account that started them. The app owner (admin) can
see every account's runs and lessons, and only the owner can delete or mute a
lesson. A member only sees their own account's runs and lessons.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel

from app.api.auth import AuthUser, get_current_user
from app.core.config import settings
from app.services.run_log import RunLessonStore, RunLogStore

router = APIRouter(prefix="/runs", tags=["runs"])


@lru_cache(maxsize=4)
def _store_for(path: str) -> RunLogStore:
    return RunLogStore(path)


@lru_cache(maxsize=4)
def _lesson_store_for(path: str) -> RunLessonStore:
    return RunLessonStore(path)


def get_run_log_store() -> RunLogStore:
    return _store_for(settings.database_path)


def get_run_lesson_store() -> RunLessonStore:
    return _lesson_store_for(settings.database_path)


class LessonMuteIn(BaseModel):
    muted: bool = True


@router.get("/stats")
def get_run_stats(
    days: int = Query(default=7, ge=1, le=90),
    store: RunLogStore = Depends(get_run_log_store),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    return store.stats(user.id, include_all=bool(user.is_admin), days=days)


@router.get("/lessons")
def list_run_lessons(
    include_muted: bool = True,
    limit: int = Query(default=100, ge=1, le=500),
    store: RunLessonStore = Depends(get_run_lesson_store),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    include_all = bool(user.is_admin)
    items = store.list_lessons(
        user.id,
        include_all=include_all,
        limit=limit,
        include_muted=include_muted,
    )
    return {
        "items": items,
        "count": len(items),
        "total": len(items),
        "all": include_all,
    }


@router.patch("/lessons/{lesson_id}")
def mute_run_lesson(
    lesson_id: int,
    payload: LessonMuteIn,
    store: RunLessonStore = Depends(get_run_lesson_store),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    if not user.is_admin:
        raise HTTPException(
            status_code=403, detail="Only the owner can mute a lesson."
        )
    lesson = store.set_lesson_muted(lesson_id, bool(payload.muted))
    if lesson is None:
        raise HTTPException(status_code=404, detail="That lesson was not found.")
    return lesson


@router.delete("/lessons/{lesson_id}", status_code=204)
def delete_run_lesson(
    lesson_id: int,
    store: RunLessonStore = Depends(get_run_lesson_store),
    user: AuthUser = Depends(get_current_user),
) -> Response:
    if not user.is_admin:
        raise HTTPException(
            status_code=403, detail="Only the owner can delete a lesson."
        )
    if not store.delete_lesson(lesson_id):
        raise HTTPException(status_code=404, detail="That lesson was not found.")
    return Response(status_code=204)


@router.get("")
def list_runs(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    kind: str | None = None,
    outcome: str | None = None,
    store: RunLogStore = Depends(get_run_log_store),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    return store.list_runs(
        user.id,
        include_all=bool(user.is_admin),
        limit=limit,
        offset=offset,
        kind=kind,
        outcome=outcome,
    )


@router.get("/{run_id}")
def get_run(
    run_id: str,
    store: RunLogStore = Depends(get_run_log_store),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    run = store.get_run(
        run_id,
        user_id=user.id,
        include_all=bool(user.is_admin),
        include_steps=True,
    )
    if run is None:
        raise HTTPException(status_code=404, detail="That run is not in your account.")
    return run


__all__ = [
    "get_run_lesson_store",
    "get_run_log_store",
    "router",
]
