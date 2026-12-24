"""Local AI API: dataset, eval history, promote, revert and per-task switches.

Members can read task status. Build, settings, promote, revert and eval
details are owner-only. Every refusal is a plain sentence and changes nothing.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field

from app.api.auth import AuthUser, get_current_user
from app.core.config import settings
from app.services.local_ai.dataset import build_dataset, dataset_stats, default_data_dir
from app.services.local_ai.service import (
    promote_local_model,
    revert_local_model,
    update_local_ai_settings,
)
from app.services.local_ai.store import (
    LocalAiError,
    LocalAiEvalStore,
    read_local_ai_settings,
    task_status,
)

logger = logging.getLogger("nexuscore.local_ai")
router = APIRouter(prefix="/local-ai", tags=["local-ai"])


class DatasetBuildIn(BaseModel):
    pass


class PromoteIn(BaseModel):
    eval_id: str | None = Field(default=None, max_length=80)


class SettingsIn(BaseModel):
    tasks: dict[str, bool] | None = None
    switches: dict[str, bool] | None = None
    model_path: str | None = Field(default=None, max_length=500)


def _require_owner(user: AuthUser) -> None:
    if not user.is_admin:
        raise HTTPException(
            status_code=403,
            detail="Only the owner can build the dataset, change Local AI settings, promote or revert a model.",
        )


def get_local_ai_data_dir() -> Path:
    return Path(
        os.environ.get("NEXUS_LOCAL_AI_DATA_DIR")
        or os.environ.get("LOCAL_AI_DATA_DIR")
        or default_data_dir()
    )


def _path() -> str:
    return settings.database_path


def _error_detail(cause: Exception, fallback: str) -> str:
    return str(cause).strip() or fallback


@router.get("/tasks")
def local_ai_tasks(
    response: Response,
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    """Any signed-in person can see which small tasks use local or NexusRoute."""
    response.headers["Cache-Control"] = "no-store"
    path = _path()
    status_info = task_status(path)
    stats = dataset_stats(get_local_ai_data_dir())
    store = LocalAiEvalStore(path)
    latest = store.latest_eval()
    return {
        **status_info,
        "tasks": status_info["tasks"],
        "dataset_built": bool(stats.get("built")),
        "dataset_total": int(stats.get("total_rows") or 0),
        "latest_eval": (
            {
                "id": latest["id"],
                "created_at": latest["created_at"],
                "local_accuracy": latest["local_accuracy"],
                "borrowed_accuracy": latest["borrowed_accuracy"],
                "eligible": latest["eligible"],
            }
            if latest
            else None
        ),
        "viewer_is_owner": bool(user.is_admin),
    }


@router.get("/dataset")
def local_ai_dataset_stats(
    response: Response,
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    _require_owner(user)
    response.headers["Cache-Control"] = "no-store"
    return dataset_stats(get_local_ai_data_dir())


@router.post("/dataset/build")
def local_ai_dataset_build(
    response: Response,
    payload: DatasetBuildIn | None = None,
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    _require_owner(user)
    response.headers["Cache-Control"] = "no-store"
    folder = get_local_ai_data_dir()
    try:
        manifest = build_dataset(_path(), folder)
    except Exception as exc:  # noqa: BLE001 - plain reason, no internals
        logger.warning("Local AI dataset build failed: %s", type(exc).__name__)
        raise HTTPException(
            status_code=500,
            detail="The dataset could not be built from the logged rows.",
        ) from exc
    stats = dataset_stats(folder)
    return {
        "ok": True,
        "message": (
            f"Built {manifest.get('total_rows', 0)} clean training rows across "
            f"{len(manifest.get('tasks') or {})} tasks. Saved as JSONL under {folder}."
        ),
        "manifest": manifest,
        "stats": stats,
        "total_rows": stats.get("total_rows", 0),
        "counts": stats.get("counts", {}),
        "tasks": stats.get("tasks", {}),
    }


@router.get("/evals")
def local_ai_eval_list(
    response: Response,
    limit: int = Query(default=20, ge=1, le=100),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    _require_owner(user)
    response.headers["Cache-Control"] = "no-store"
    store = LocalAiEvalStore(_path())
    items = store.list_evals(limit=limit)
    return {"items": items, "count": len(items)}


@router.get("/evals/{eval_id}")
def local_ai_eval_detail(
    eval_id: str,
    response: Response,
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    _require_owner(user)
    response.headers["Cache-Control"] = "no-store"
    run = LocalAiEvalStore(_path()).get_eval(eval_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Eval run not found.")
    return run


@router.get("/settings")
def local_ai_settings_get(
    response: Response,
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    _require_owner(user)
    response.headers["Cache-Control"] = "no-store"
    path = _path()
    info = read_local_ai_settings(path)
    latest = LocalAiEvalStore(path).latest_eval()
    return {
        **info,
        "latest_eval": latest,
        "dataset": dataset_stats(get_local_ai_data_dir()),
    }


@router.put("/settings")
def local_ai_settings_put(
    payload: SettingsIn,
    response: Response,
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    _require_owner(user)
    response.headers["Cache-Control"] = "no-store"
    path = _path()
    try:
        info = update_local_ai_settings(
            path,
            tasks=payload.tasks if payload.tasks is not None else payload.switches,
            model_path=payload.model_path,
        )
    except LocalAiError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    latest = LocalAiEvalStore(path).latest_eval()
    return {
        **info,
        "ok": True,
        "message": "Local AI switches saved.",
        "latest_eval": latest,
        "dataset": dataset_stats(get_local_ai_data_dir()),
    }


@router.post("/promote")
def local_ai_promote(
    response: Response,
    payload: PromoteIn | None = None,
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    _require_owner(user)
    response.headers["Cache-Control"] = "no-store"
    try:
        result = promote_local_model(
            _path(),
            user.id,
            eval_id=payload.eval_id if payload else None,
        )
    except LocalAiError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return result


@router.post("/revert")
def local_ai_revert(
    response: Response,
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    _require_owner(user)
    response.headers["Cache-Control"] = "no-store"
    try:
        result = revert_local_model(_path(), user.id)
    except LocalAiError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return result


__all__ = ["get_local_ai_data_dir", "router"]
