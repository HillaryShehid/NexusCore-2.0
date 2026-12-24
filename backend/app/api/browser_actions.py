"""API for hosted browser actions.

Members see and control their own browser jobs. The owner sees every account's
jobs and is the only one who can approve a final step, reject a job or change
the browser settings.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.api.auth import AuthUser, get_current_user
from app.core.config import settings
from app.services.browser_actions import (
    BrowserActionBlocked,
    BrowserActionConflict,
    BrowserActionError,
    BrowserActionStore,
)

router = APIRouter(prefix="/browser-actions", tags=["browser-actions"])


@lru_cache(maxsize=4)
def _store_for(path: str) -> BrowserActionStore:
    return BrowserActionStore(path)


def get_browser_action_store() -> BrowserActionStore:
    return _store_for(settings.database_path)


class BrowserSettingsIn(BaseModel):
    enabled: bool = True
    max_browsers: int = Field(default=1, ge=1, le=3)
    allowed_sites: list[str] = Field(default_factory=list, max_length=30)


class BrowserSettingsOut(BaseModel):
    enabled: bool
    max_browsers: int
    allowed_sites: list[str]


class StartBrowserActionIn(BaseModel):
    name: str = Field(default="", max_length=140)
    url: str = Field(default="", max_length=2000)
    actions: list[dict[str, Any]] = Field(min_length=1, max_length=40)


def _require_owner(user: AuthUser) -> None:
    if not user.is_admin:
        raise HTTPException(
            status_code=403,
            detail="Only the owner can approve, reject or change browser action settings.",
        )


def _raise_http(exc: Exception) -> None:
    if isinstance(exc, BrowserActionBlocked):
        raise HTTPException(status_code=402, detail=str(exc)) from exc
    if isinstance(exc, BrowserActionConflict):
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if isinstance(exc, LookupError):
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if isinstance(exc, PermissionError):
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    if isinstance(exc, BrowserActionError):
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    raise exc


@router.get("/settings", response_model=BrowserSettingsOut)
def get_browser_action_settings(
    store: BrowserActionStore = Depends(get_browser_action_store),
    user: AuthUser = Depends(get_current_user),
) -> BrowserSettingsOut:
    _require_owner(user)
    return BrowserSettingsOut(**store.settings())


@router.put("/settings", response_model=BrowserSettingsOut)
def save_browser_action_settings(
    payload: BrowserSettingsIn,
    store: BrowserActionStore = Depends(get_browser_action_store),
    user: AuthUser = Depends(get_current_user),
) -> BrowserSettingsOut:
    _require_owner(user)
    try:
        return BrowserSettingsOut(
            **store.set_settings(
                enabled=bool(payload.enabled),
                max_browsers=int(payload.max_browsers),
                allowed_sites=list(payload.allowed_sites),
            )
        )
    except Exception as exc:  # noqa: BLE001 - map to plain HTTP reasons
        _raise_http(exc)
        raise


@router.get("")
def list_browser_actions(
    store: BrowserActionStore = Depends(get_browser_action_store),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    listed = store.list_jobs(user.id, include_all=bool(user.is_admin))
    if user.is_admin:
        listed["settings"] = store.settings()
    return listed


@router.post("", status_code=201)
def start_browser_action(
    payload: StartBrowserActionIn,
    store: BrowserActionStore = Depends(get_browser_action_store),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        return store.create_job(
            user.id,
            payload.name,
            payload.actions,
            url=payload.url,
        )
    except Exception as exc:  # noqa: BLE001 - map to plain HTTP reasons
        _raise_http(exc)
        raise


@router.get("/{job_id}")
def get_browser_action(
    job_id: str,
    store: BrowserActionStore = Depends(get_browser_action_store),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    job = store.get_job(job_id, user.id, include_all=bool(user.is_admin))
    if job is None:
        raise HTTPException(
            status_code=404, detail="That browser action is not in your account."
        )
    return job


@router.post("/{job_id}/stop")
def stop_browser_action(
    job_id: str,
    store: BrowserActionStore = Depends(get_browser_action_store),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    job = store.stop_job(job_id, user.id, include_all=bool(user.is_admin))
    if job is None:
        raise HTTPException(
            status_code=404, detail="That browser action is not in your account."
        )
    return job


@router.post("/{job_id}/resume")
def resume_browser_action(
    job_id: str,
    store: BrowserActionStore = Depends(get_browser_action_store),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        job = store.resume_job(job_id, user.id, include_all=bool(user.is_admin))
    except Exception as exc:  # noqa: BLE001 - map to plain HTTP reasons
        _raise_http(exc)
        raise
    if job is None:
        raise HTTPException(
            status_code=404, detail="That browser action is not in your account."
        )
    return job


@router.post("/{job_id}/approve")
def approve_browser_action(
    job_id: str,
    store: BrowserActionStore = Depends(get_browser_action_store),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    _require_owner(user)
    try:
        return store.approve_job(job_id, user.id)
    except Exception as exc:  # noqa: BLE001 - map to plain HTTP reasons
        _raise_http(exc)
        raise


@router.post("/{job_id}/reject")
def reject_browser_action(
    job_id: str,
    store: BrowserActionStore = Depends(get_browser_action_store),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    _require_owner(user)
    try:
        return store.reject_job(job_id, user.id)
    except Exception as exc:  # noqa: BLE001 - map to plain HTTP reasons
        _raise_http(exc)
        raise


__all__ = ["get_browser_action_store", "router"]
