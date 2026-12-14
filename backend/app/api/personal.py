"""Private personal notes and goals."""

from __future__ import annotations

from functools import lru_cache
from typing import NoReturn

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from app.api.auth import AuthUser, get_current_user
from app.core.config import settings
from app.services.personal_store import PersonalStore

router = APIRouter(tags=["personal"], dependencies=[Depends(get_current_user)])


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


@lru_cache(maxsize=4)
def _store_for(path: str) -> PersonalStore:
    return PersonalStore(path)


def get_personal_store() -> PersonalStore:
    return _store_for(settings.database_path)


class NoteCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(default="", max_length=10_000)


class NoteUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    body: str | None = Field(default=None, max_length=10_000)


class NoteOut(BaseModel):
    id: str
    title: str
    body: str
    created_at: str
    updated_at: str


class GoalCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    target_date: str | None = Field(default=None, max_length=10)


class GoalUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    target_date: str | None = Field(default=None, max_length=10)
    done: bool | None = None


class GoalOut(BaseModel):
    id: str
    title: str
    target_date: str | None
    done: bool
    created_at: str
    updated_at: str


def _raise(exc: Exception) -> NoReturn:
    if isinstance(exc, LookupError):
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/personal/notes", response_model=list[NoteOut])
def list_notes(
    response: Response,
    store: PersonalStore = Depends(get_personal_store),
    user: AuthUser = Depends(get_current_user),
) -> list[NoteOut]:
    _no_store(response)
    return [NoteOut(**note) for note in store.list_notes(user.id)]


@router.post("/personal/notes", response_model=NoteOut, status_code=201)
def add_note(
    payload: NoteCreate,
    response: Response,
    store: PersonalStore = Depends(get_personal_store),
    user: AuthUser = Depends(get_current_user),
) -> NoteOut:
    _no_store(response)
    try:
        note = store.create_note(
            title=payload.title, body=payload.body, user_id=user.id
        )
    except ValueError as exc:
        _raise(exc)
    return NoteOut(**note)


@router.patch("/personal/notes/{note_id}", response_model=NoteOut)
def change_note(
    note_id: str,
    payload: NoteUpdate,
    response: Response,
    store: PersonalStore = Depends(get_personal_store),
    user: AuthUser = Depends(get_current_user),
) -> NoteOut:
    _no_store(response)
    if payload.title is None and payload.body is None:
        raise HTTPException(status_code=422, detail="Send a title or body.")
    try:
        note = store.update_note(
            note_id,
            title=payload.title,
            body=payload.body,
            user_id=user.id,
        )
    except (ValueError, LookupError) as exc:
        _raise(exc)
    return NoteOut(**note)


@router.delete("/personal/notes/{note_id}", status_code=204)
def remove_note(
    note_id: str,
    response: Response,
    store: PersonalStore = Depends(get_personal_store),
    user: AuthUser = Depends(get_current_user),
) -> None:
    _no_store(response)
    if not store.delete_note(note_id, user.id):
        raise HTTPException(status_code=404, detail="That note is not in your workspace.")


@router.get("/personal/goals", response_model=list[GoalOut])
def list_goals(
    response: Response,
    store: PersonalStore = Depends(get_personal_store),
    user: AuthUser = Depends(get_current_user),
) -> list[GoalOut]:
    _no_store(response)
    return [GoalOut(**goal) for goal in store.list_goals(user.id)]


@router.post("/personal/goals", response_model=GoalOut, status_code=201)
def add_goal(
    payload: GoalCreate,
    response: Response,
    store: PersonalStore = Depends(get_personal_store),
    user: AuthUser = Depends(get_current_user),
) -> GoalOut:
    _no_store(response)
    try:
        goal = store.create_goal(
            title=payload.title,
            target_date=payload.target_date,
            user_id=user.id,
        )
    except ValueError as exc:
        _raise(exc)
    return GoalOut(**goal)


@router.patch("/personal/goals/{goal_id}", response_model=GoalOut)
def change_goal(
    goal_id: str,
    payload: GoalUpdate,
    response: Response,
    store: PersonalStore = Depends(get_personal_store),
    user: AuthUser = Depends(get_current_user),
) -> GoalOut:
    _no_store(response)
    fields = payload.model_fields_set
    if not fields:
        raise HTTPException(status_code=422, detail="Send a change to the goal.")
    try:
        goal = store.update_goal(
            goal_id,
            title=payload.title,
            target_date=payload.target_date,
            target_date_set="target_date" in fields,
            done=payload.done,
            user_id=user.id,
        )
    except (ValueError, LookupError) as exc:
        _raise(exc)
    return GoalOut(**goal)


@router.delete("/personal/goals/{goal_id}", status_code=204)
def remove_goal(
    goal_id: str,
    response: Response,
    store: PersonalStore = Depends(get_personal_store),
    user: AuthUser = Depends(get_current_user),
) -> None:
    _no_store(response)
    if not store.delete_goal(goal_id, user.id):
        raise HTTPException(status_code=404, detail="That goal is not in your workspace.")
