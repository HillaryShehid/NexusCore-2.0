"""Builder: turn a prompt into a saved app spec."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal, NoReturn

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from app.api.auth import AuthUser, get_current_user
from app.core.config import settings
from app.services.builder_store import BuilderStore

SpecStatus = Literal["draft", "ready", "archived"]


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(
    tags=["builder"], dependencies=[Depends(_no_store)]
)


@lru_cache(maxsize=4)
def _store_for(path: str) -> BuilderStore:
    return BuilderStore(path)


def get_builder_store() -> BuilderStore:
    return _store_for(settings.database_path)


class SpecPlan(BaseModel):
    pages: list[str]
    data: list[str]
    steps: list[str]


class SpecOut(BaseModel):
    id: str
    title: str
    prompt: str
    plan: SpecPlan
    status: SpecStatus
    created_at: str
    updated_at: str


class SpecCreate(BaseModel):
    prompt: str = Field(min_length=1, max_length=2000)


class SpecUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=120)
    status: SpecStatus | None = None


def _raise(exc: Exception) -> NoReturn:
    if isinstance(exc, LookupError):
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/builder/specs", response_model=list[SpecOut])
def list_specs(
    store: BuilderStore = Depends(get_builder_store),
    user: AuthUser = Depends(get_current_user),
) -> list[SpecOut]:
    return [SpecOut(**spec) for spec in store.list_specs(user.id)]


@router.post("/builder/specs", response_model=SpecOut, status_code=201)
def create_spec(
    payload: SpecCreate,
    store: BuilderStore = Depends(get_builder_store),
    user: AuthUser = Depends(get_current_user),
) -> SpecOut:
    try:
        spec = store.create_spec(payload.prompt, user.id)
    except ValueError as exc:
        _raise(exc)
    return SpecOut(**spec)


@router.patch("/builder/specs/{spec_id}", response_model=SpecOut)
def update_spec(
    spec_id: str,
    payload: SpecUpdate,
    store: BuilderStore = Depends(get_builder_store),
    user: AuthUser = Depends(get_current_user),
) -> SpecOut:
    try:
        spec = store.update_spec(
            spec_id,
            user.id,
            title=payload.title,
            status=payload.status,
        )
    except (ValueError, LookupError) as exc:
        _raise(exc)
    return SpecOut(**spec)


@router.delete("/builder/specs/{spec_id}", status_code=204)
def delete_spec(
    spec_id: str,
    store: BuilderStore = Depends(get_builder_store),
    user: AuthUser = Depends(get_current_user),
) -> None:
    try:
        store.delete_spec(spec_id, user.id)
    except LookupError as exc:
        _raise(exc)
