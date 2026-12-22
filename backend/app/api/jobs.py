"""API for durable long jobs.

Jobs are scoped to the account that started them. The app owner (admin) can
see every account's jobs with a count, but another person never sees or opens
a job that is not theirs.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from app.api.auth import AuthUser, get_current_user
from app.core.config import settings
from app.services.long_jobs import KINDS, LongJobStore, active_job_ids
from app.services.long_job_runners import start_job_runner
from app.services.researcher_store import ResearcherStore

router = APIRouter(prefix="/jobs", tags=["jobs"])


@lru_cache(maxsize=4)
def _store_for(path: str) -> LongJobStore:
    return LongJobStore(path)


def get_long_job_store() -> LongJobStore:
    return _store_for(settings.database_path)


class CreateJobIn(BaseModel):
    kind: str = Field(min_length=3, max_length=40)
    name: str = Field(default="", max_length=140)
    prompt: str = Field(default="", max_length=4000)
    customer: str = Field(default="", max_length=140)
    lead_ids: list[str] = Field(default_factory=list)
    clones: list[str] = Field(default_factory=list)
    count: int = Field(default=0, ge=0, le=12)


class BackgroundSettingIn(BaseModel):
    run_in_background: bool = True


class BackgroundSettingOut(BaseModel):
    run_in_background: bool


def _serialize_list(
    store: LongJobStore, user: AuthUser, scope: str | None
) -> dict[str, Any]:
    store.recover_stalled(active_job_ids())
    include_all = bool(user.is_admin)
    jobs = store.list_jobs(user.id, scope=scope, include_all=include_all)
    total = store.count_jobs(user.id, include_all=include_all, scope=scope)
    return {
        "items": jobs,
        "count": len(jobs),
        "total": total,
        "all": include_all,
    }


@router.get("")
def list_jobs(
    scope: str | None = None,
    store: LongJobStore = Depends(get_long_job_store),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    return _serialize_list(store, user, scope)


@router.post("", status_code=201)
def create_job(
    payload: CreateJobIn,
    request: Request,
    store: LongJobStore = Depends(get_long_job_store),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    kind = payload.kind.strip()
    if kind not in KINDS:
        raise HTTPException(status_code=422, detail="Choose a supported job kind.")
    if kind in {"site_build", "research_sweep", "outreach_batch"}:
        raise HTTPException(
            status_code=422,
            detail="Start this job from its own area so its checks and costs still apply.",
        )
    if kind == "clone_3d":
        clones = [str(item)[:80] for item in payload.clones if str(item).strip()]
        if not clones:
            count = payload.count or 0
            if count <= 0:
                raise HTTPException(
                    status_code=422, detail="List the clones to place, or give a count."
                )
            clones = [f"Clone {index}" for index in range(1, count + 1)]
        steps = [{"key": "plan", "title": "Plan the 3D scene"}]
        for index, _clone in enumerate(clones, start=1):
            steps.append({"key": f"clone:{index}", "title": f"Place clone {index}"})
        name = payload.name.strip() or "3D scene build"
        meta = {"clones": clones, "count": len(clones)}
    else:  # contact_sweep
        lead_ids = [str(item).strip() for item in payload.lead_ids if str(item).strip()]
        if not lead_ids:
            raise HTTPException(status_code=422, detail="Choose at least one lead.")
        researcher = ResearcherStore(store.path)
        steps = []
        for lead_id in lead_ids:
            title = "Find public contact details"
            try:
                lead = researcher.get_lead(user.id, lead_id)
                title = f"Find contact details for {str(lead.get('name') or 'lead')[:80]}"
            except LookupError:
                pass
            steps.append({"key": f"contact:{lead_id}", "title": title})
        name = payload.name.strip() or f"Contact sweep ({len(lead_ids)} leads)"
        meta = {"lead_ids": lead_ids}
    job = store.create_job(
        user.id,
        kind,
        name,
        prompt=payload.prompt,
        customer=payload.customer,
        steps=steps,
        meta=meta,
    )
    start_job_runner(
        job["id"],
        user.id,
        store.path,
        app=request.app,
    )
    return store.get_job(job["id"], user.id) or job


@router.get("/settings", response_model=BackgroundSettingOut)
def get_background_setting(
    store: LongJobStore = Depends(get_long_job_store),
    user: AuthUser = Depends(get_current_user),
) -> BackgroundSettingOut:
    return BackgroundSettingOut(
        run_in_background=store.background_enabled(user.id)
    )


@router.put("/settings", response_model=BackgroundSettingOut)
def save_background_setting(
    payload: BackgroundSettingIn,
    store: LongJobStore = Depends(get_long_job_store),
    user: AuthUser = Depends(get_current_user),
) -> BackgroundSettingOut:
    enabled = store.set_background_enabled(user.id, bool(payload.run_in_background))
    return BackgroundSettingOut(run_in_background=enabled)


@router.get("/{job_id}")
def get_job(
    job_id: str,
    store: LongJobStore = Depends(get_long_job_store),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    store.recover_stalled(active_job_ids())
    job = store.get_job(job_id, user.id, include_all=bool(user.is_admin))
    if job is None:
        raise HTTPException(status_code=404, detail="That job is not in your account.")
    return job


@router.post("/{job_id}/resume")
def resume_job(
    job_id: str,
    request: Request,
    store: LongJobStore = Depends(get_long_job_store),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    store.recover_stalled(active_job_ids())
    job = store.resume_job(job_id, user.id, include_all=bool(user.is_admin))
    if job is None:
        raise HTTPException(status_code=404, detail="That job is not in your account.")
    if job["status"] != "finished":
        start_job_runner(
            job_id,
            job["user_id"],
            store.path,
            app=request.app,
        )
    return store.get_job(job_id, job["user_id"]) or job


@router.post("/{job_id}/stop")
def stop_job(
    job_id: str,
    store: LongJobStore = Depends(get_long_job_store),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    store.recover_stalled(active_job_ids())
    job = store.request_stop(job_id, user.id, include_all=bool(user.is_admin))
    if job is None:
        raise HTTPException(status_code=404, detail="That job is not in your account.")
    return job


@router.post("/{job_id}/steps/{step_index}/retry")
def retry_job_step(
    job_id: str,
    step_index: int,
    request: Request,
    store: LongJobStore = Depends(get_long_job_store),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    store.recover_stalled(active_job_ids())
    existing = store.get_job(job_id, user.id, include_all=bool(user.is_admin))
    if existing is None:
        raise HTTPException(status_code=404, detail="That job is not in your account.")
    try:
        job = store.retry_step(
            job_id, user.id, step_index, include_all=bool(user.is_admin)
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if job is None:
        raise HTTPException(status_code=404, detail="That job is not in your account.")
    start_job_runner(job_id, job["user_id"], store.path, app=request.app)
    return store.get_job(job_id, job["user_id"]) or job


@router.delete("/{job_id}", status_code=204)
def delete_job(
    job_id: str,
    store: LongJobStore = Depends(get_long_job_store),
    user: AuthUser = Depends(get_current_user),
) -> Response:
    deleted = store.delete_job(job_id, user.id, include_all=bool(user.is_admin))
    if not deleted:
        raise HTTPException(status_code=404, detail="That job is not in your account.")
    return Response(status_code=204)


__all__ = ["get_long_job_store", "router"]
