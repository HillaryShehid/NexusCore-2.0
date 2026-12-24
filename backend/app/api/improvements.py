"""API for the self-improvement loop: proposals, trials, decisions and toggle.

Listing is scoped to the account; the owner sees all accounts. Approving,
rejecting, reverting and the loop on/off setting are owner-only.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from app.api.auth import AuthUser, get_current_user
from app.core.config import settings
from app.services.improvement_store import ImprovementStore

router = APIRouter(prefix="/improvements", tags=["improvements"])


@lru_cache(maxsize=4)
def _store_for(path: str) -> ImprovementStore:
    return ImprovementStore(path)


def get_improvement_store() -> ImprovementStore:
    return _store_for(settings.database_path)


class LoopSettingIn(BaseModel):
    enabled: bool = True


class ImprovementSettingsOut(BaseModel):
    enabled: bool


def _require_owner(user: AuthUser) -> None:
    if not user.is_admin:
        raise HTTPException(
            status_code=403,
            detail="Only the owner can change or approve self-improvement proposals.",
        )


@router.get("/settings", response_model=ImprovementSettingsOut)
def get_improvement_settings(
    store: ImprovementStore = Depends(get_improvement_store),
    user: AuthUser = Depends(get_current_user),
) -> ImprovementSettingsOut:
    _require_owner(user)
    return ImprovementSettingsOut(enabled=store.loop_enabled())


@router.put("/settings", response_model=ImprovementSettingsOut)
def save_improvement_settings(
    payload: LoopSettingIn,
    store: ImprovementStore = Depends(get_improvement_store),
    user: AuthUser = Depends(get_current_user),
) -> ImprovementSettingsOut:
    _require_owner(user)
    return ImprovementSettingsOut(enabled=store.set_loop_enabled(bool(payload.enabled)))


@router.get("")
def list_improvement_proposals(
    status: str | None = None,
    limit: int = Query(default=100, ge=1, le=200),
    store: ImprovementStore = Depends(get_improvement_store),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    store.evaluate_trials()
    if not user.is_admin:
        return store.list_proposals(
            user.id, include_all=False, status=status, limit=limit
        )
    return store.list_proposals(
        user.id, include_all=True, status=status, limit=limit
    )


@router.get("/{proposal_id}")
def get_improvement_proposal(
    proposal_id: str,
    store: ImprovementStore = Depends(get_improvement_store),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    store.evaluate_trials()
    proposal = store.get_proposal(
        proposal_id,
        user_id=user.id,
        include_all=bool(user.is_admin),
    )
    if proposal is None:
        raise HTTPException(
            status_code=404, detail="That proposal is not in your account."
        )
    return proposal


@router.post("/{proposal_id}/approve")
def approve_improvement_proposal(
    proposal_id: str,
    store: ImprovementStore = Depends(get_improvement_store),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    _require_owner(user)
    try:
        return store.approve_proposal(proposal_id, user.id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.post("/{proposal_id}/reject")
def reject_improvement_proposal(
    proposal_id: str,
    store: ImprovementStore = Depends(get_improvement_store),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    _require_owner(user)
    try:
        return store.reject_proposal(proposal_id, user.id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/{proposal_id}/revert")
def revert_improvement_proposal(
    proposal_id: str,
    store: ImprovementStore = Depends(get_improvement_store),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    _require_owner(user)
    try:
        return store.revert_proposal(proposal_id, user.id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


__all__ = ["get_improvement_store", "router"]
