"""Private Paste bin API: long text, search, rename, note edits and delete."""

from __future__ import annotations

from functools import lru_cache
from typing import NoReturn

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field

from app.api.auth import AuthUser, get_current_user
from app.core.config import settings
from app.services.paste_store import (
    PASTE_BODY_MAX,
    PASTE_NOTE_MAX,
    PASTE_TITLE_MAX,
    PasteStore,
    SecretPasteWarning,
)

router = APIRouter(prefix="/pastes", tags=["pastes"])


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


@lru_cache(maxsize=4)
def _store_for(path: str) -> PasteStore:
    return PasteStore(path)


def get_paste_store() -> PasteStore:
    return _store_for(settings.database_path)


class PasteCreate(BaseModel):
    body: str = Field(min_length=1, max_length=PASTE_BODY_MAX)
    note: str = Field(default="", max_length=PASTE_NOTE_MAX)
    title: str | None = Field(default=None, max_length=PASTE_TITLE_MAX)


class PasteUpdate(BaseModel):
    title: str | None = Field(default=None, max_length=PASTE_TITLE_MAX)
    note: str | None = Field(default=None, max_length=PASTE_NOTE_MAX)
    body: str | None = Field(default=None, max_length=PASTE_BODY_MAX)


class PasteOut(BaseModel):
    id: str
    title: str
    note: str
    body: str
    source: str
    character_count: int
    created_at: str
    updated_at: str


def _raise(exc: Exception) -> NoReturn:
    if isinstance(exc, SecretPasteWarning):
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if isinstance(exc, LookupError):
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("", response_model=list[PasteOut])
def list_pastes(
    response: Response,
    q: str = Query(default="", max_length=200),
    store: PasteStore = Depends(get_paste_store),
    user: AuthUser = Depends(get_current_user),
) -> list[PasteOut]:
    _no_store(response)
    return [PasteOut(**item) for item in store.list_pastes(user.id, query=q)]


@router.post("", response_model=PasteOut, status_code=201)
def add_paste(
    payload: PasteCreate,
    response: Response,
    store: PasteStore = Depends(get_paste_store),
    user: AuthUser = Depends(get_current_user),
) -> PasteOut:
    _no_store(response)
    try:
        paste = store.create_paste(
            body=payload.body,
            note=payload.note,
            title=payload.title,
            user_id=user.id,
        )
    except (ValueError, LookupError) as exc:
        _raise(exc)
    return PasteOut(**paste)


@router.get("/{paste_id}", response_model=PasteOut)
def get_paste(
    paste_id: str,
    response: Response,
    store: PasteStore = Depends(get_paste_store),
    user: AuthUser = Depends(get_current_user),
) -> PasteOut:
    _no_store(response)
    paste = store.get_paste(paste_id, user.id)
    if paste is None:
        raise HTTPException(status_code=404, detail="That paste is not in your workspace.")
    return PasteOut(**paste)


@router.patch("/{paste_id}", response_model=PasteOut)
def change_paste(
    paste_id: str,
    payload: PasteUpdate,
    response: Response,
    store: PasteStore = Depends(get_paste_store),
    user: AuthUser = Depends(get_current_user),
) -> PasteOut:
    _no_store(response)
    if payload.title is None and payload.note is None and payload.body is None:
        raise HTTPException(status_code=422, detail="Send a new title, note or text.")
    try:
        paste = store.update_paste(
            paste_id,
            title=payload.title,
            note=payload.note,
            body=payload.body,
            user_id=user.id,
        )
    except (ValueError, LookupError) as exc:
        _raise(exc)
    return PasteOut(**paste)


@router.delete("/{paste_id}", status_code=204)
def remove_paste(
    paste_id: str,
    response: Response,
    store: PasteStore = Depends(get_paste_store),
    user: AuthUser = Depends(get_current_user),
) -> None:
    _no_store(response)
    if not store.delete_paste(paste_id, user.id):
        raise HTTPException(status_code=404, detail="That paste is not in your workspace.")
