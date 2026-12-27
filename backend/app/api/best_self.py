"""Best Self mode API: persona switch and autonomous goal runs."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field

from app.api.auth import AuthUser, get_current_user
from app.api.chat import get_gateway
from app.core.config import settings
from app.services.best_self import BestSelfStore, start_goal
from app.services.plugins import ensure_plugin_enabled

router = APIRouter(prefix="/best-self", tags=["best-self"])


def _database_path(request: Request) -> str:
    return str(
        getattr(request.app.state, "database_path", None) or settings.database_path
    )


class ModeIn(BaseModel):
    enabled: bool


class GoalIn(BaseModel):
    goal: str = Field(min_length=3, max_length=4000)
    title: str | None = Field(default=None, max_length=160)


@router.get("/mode")
def get_best_self_mode(
    request: Request,
    response: Response,
    user: AuthUser = Depends(get_current_user),
) -> dict:
    response.headers["Cache-Control"] = "no-store"
    store = BestSelfStore(_database_path(request))
    return {"enabled": store.mode_enabled(user.id)}


@router.put("/mode")
def set_best_self_mode(
    payload: ModeIn,
    request: Request,
    response: Response,
    user: AuthUser = Depends(get_current_user),
) -> dict:
    response.headers["Cache-Control"] = "no-store"
    store = BestSelfStore(_database_path(request))
    return store.set_mode(user.id, bool(payload.enabled))


@router.post("/goals", status_code=status.HTTP_201_CREATED)
def create_best_self_goal(
    payload: GoalIn,
    request: Request,
    response: Response,
    gateway=Depends(get_gateway),
    user: AuthUser = Depends(get_current_user),
) -> dict:
    """Create one goal and start its background run without check-ins."""
    response.headers["Cache-Control"] = "no-store"
    path = _database_path(request)
    ensure_plugin_enabled(path, user.id, "best_self")
    try:
        goal = BestSelfStore(path).create_goal(
            user.id, payload.goal, title=payload.title
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    start_goal(goal["id"], user.id, path, gateway=gateway, app=request.app, user=user)
    return BestSelfStore(path).get_goal(goal["id"], user.id) or goal


@router.get("/goals")
def list_best_self_goals(
    request: Request,
    response: Response,
    limit: int = 30,
    user: AuthUser = Depends(get_current_user),
) -> dict:
    response.headers["Cache-Control"] = "no-store"
    items = BestSelfStore(_database_path(request)).list_goals(
        user.id, limit=max(1, min(int(limit), 100))
    )
    return {"items": items, "count": len(items)}


@router.get("/goals/{goal_id}")
def get_best_self_goal(
    goal_id: str,
    request: Request,
    response: Response,
    user: AuthUser = Depends(get_current_user),
) -> dict:
    response.headers["Cache-Control"] = "no-store"
    goal = BestSelfStore(_database_path(request)).get_goal(goal_id, user.id)
    if goal is None:
        raise HTTPException(status_code=404, detail="Goal not found.")
    return goal


@router.post("/goals/{goal_id}/resume")
def resume_best_self_goal(
    goal_id: str,
    request: Request,
    response: Response,
    gateway=Depends(get_gateway),
    user: AuthUser = Depends(get_current_user),
) -> dict:
    """Resume a saved goal from its unfinished steps after a stop or restart."""
    response.headers["Cache-Control"] = "no-store"
    path = _database_path(request)
    store = BestSelfStore(path)
    goal = store.get_goal(goal_id, user.id)
    if goal is None:
        raise HTTPException(status_code=404, detail="Goal not found.")
    if goal["status"] in {"queued", "running"}:
        return goal
    store.update_goal(goal_id, status="queued", error="")
    start_goal(goal_id, user.id, path, gateway=gateway, app=request.app, user=user)
    return store.get_goal(goal_id, user.id) or goal
