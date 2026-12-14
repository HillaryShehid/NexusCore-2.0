"""Website list and server-side reachability checks.

Every response is scoped to the signed-in account. A site is never shown as up
until a check actually ran and returned an HTTP response.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from app.api.auth import AuthUser, get_current_user
from app.core.config import settings
from app.services.website_store import WebsiteStore

def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(
    prefix="/websites",
    tags=["websites"],
    dependencies=[Depends(_no_store)],
)


@lru_cache(maxsize=4)
def _store_for(path: str) -> WebsiteStore:
    return WebsiteStore(path)


def get_website_store() -> WebsiteStore:
    return _store_for(settings.database_path)


class WebsiteCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    url: str = Field(min_length=1, max_length=500)


class WebsiteUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    url: str | None = Field(default=None, min_length=1, max_length=500)


class WebsiteOut(BaseModel):
    id: str
    name: str
    url: str
    status: Literal["not_checked", "up", "down"]
    status_code: int | None
    last_checked_at: str | None
    last_error: str | None
    created_at: str
    updated_at: str


def _raise(exc: Exception) -> None:
    if isinstance(exc, LookupError):
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("", response_model=list[WebsiteOut])
def list_websites(
    store: WebsiteStore = Depends(get_website_store),
    user: AuthUser = Depends(get_current_user),
) -> list[WebsiteOut]:
    return [WebsiteOut(**row) for row in store.list(user.id)]


@router.post("", response_model=WebsiteOut, status_code=201)
def add_website(
    payload: WebsiteCreate,
    store: WebsiteStore = Depends(get_website_store),
    user: AuthUser = Depends(get_current_user),
) -> WebsiteOut:
    try:
        website = store.create(name=payload.name, url=payload.url, user_id=user.id)
    except ValueError as exc:
        _raise(exc)
    return WebsiteOut(**website)


@router.patch("/{website_id}", response_model=WebsiteOut)
def edit_website(
    website_id: str,
    payload: WebsiteUpdate,
    store: WebsiteStore = Depends(get_website_store),
    user: AuthUser = Depends(get_current_user),
) -> WebsiteOut:
    try:
        website = store.update(
            website_id,
            user_id=user.id,
            name=payload.name,
            url=payload.url,
        )
    except (LookupError, ValueError) as exc:
        _raise(exc)
    return WebsiteOut(**website)


@router.delete("/{website_id}", status_code=204)
def remove_website(
    website_id: str,
    store: WebsiteStore = Depends(get_website_store),
    user: AuthUser = Depends(get_current_user),
) -> None:
    if not store.delete(website_id, user.id):
        raise HTTPException(status_code=404, detail="That website is not in your list.")


@router.post("/{website_id}/check", response_model=WebsiteOut)
def check_website(
    website_id: str,
    store: WebsiteStore = Depends(get_website_store),
    user: AuthUser = Depends(get_current_user),
) -> WebsiteOut:
    try:
        website = store.check(website_id, user_id=user.id)
    except LookupError as exc:
        _raise(exc)
    return WebsiteOut(**website)
