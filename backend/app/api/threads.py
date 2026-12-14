"""Threads for Messages and Team Chat.

Shared threads are readable by every signed-in account and writable only by
members. Direct threads are visible only to their members. Every response is
private, so it carries ``Cache-Control: no-store``.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal, NoReturn

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field

from app.api.auth import AuthUser, get_current_user
from app.core.config import settings
from app.services.thread_store import ThreadStore

ThreadKind = Literal["direct", "shared"]


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(
    prefix="/threads", tags=["threads"], dependencies=[Depends(_no_store)]
)


@lru_cache(maxsize=4)
def _store_for(path: str) -> ThreadStore:
    return ThreadStore(path)


def get_thread_store() -> ThreadStore:
    return _store_for(settings.database_path)


class ThreadMember(BaseModel):
    id: str
    display_name: str
    email: str | None = None
    role: Literal["owner", "member"]
    joined_at: str


class ThreadMessage(BaseModel):
    id: int
    author_id: str
    author_name: str
    body: str
    created_at: str


class ThreadLastMessage(BaseModel):
    id: int
    author_id: str
    author_name: str
    body: str
    created_at: str


class ThreadOut(BaseModel):
    id: str
    name: str
    kind: ThreadKind
    created_by: str
    created_at: str
    updated_at: str
    members: list[ThreadMember]
    message_count: int
    unread_count: int
    is_member: bool
    last_message: ThreadLastMessage | None = None


class ThreadDetailOut(ThreadOut):
    messages: list[ThreadMessage]


class ThreadCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    kind: ThreadKind
    member_emails: list[str] = Field(default_factory=list, max_length=50)


class ThreadMessageCreate(BaseModel):
    body: str = Field(min_length=1, max_length=4000)


class ThreadMemberCreate(BaseModel):
    email: str = Field(min_length=1, max_length=254)


def _raise(exc: Exception) -> NoReturn:
    if isinstance(exc, PermissionError):
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    if isinstance(exc, LookupError):
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("", response_model=list[ThreadOut])
def list_threads(
    kind: ThreadKind | None = Query(default=None),
    store: ThreadStore = Depends(get_thread_store),
    user: AuthUser = Depends(get_current_user),
) -> list[ThreadOut]:
    try:
        rows = store.list_threads(user.id, kind)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return [ThreadOut(**row) for row in rows]


@router.post("", response_model=ThreadOut, status_code=201)
def create_thread(
    payload: ThreadCreate,
    store: ThreadStore = Depends(get_thread_store),
    user: AuthUser = Depends(get_current_user),
) -> ThreadOut:
    try:
        thread = store.create_thread(
            name=payload.name,
            kind=payload.kind,
            creator_id=user.id,
            member_emails=payload.member_emails,
        )
    except (ValueError, PermissionError, LookupError) as exc:
        _raise(exc)
    return ThreadOut(**thread)


@router.get("/{thread_id}", response_model=ThreadDetailOut)
def get_thread(
    thread_id: str,
    store: ThreadStore = Depends(get_thread_store),
    user: AuthUser = Depends(get_current_user),
) -> ThreadDetailOut:
    try:
        thread = store.get_thread(thread_id, user.id)
    except (ValueError, PermissionError, LookupError) as exc:
        _raise(exc)
    return ThreadDetailOut(**thread)


@router.post("/{thread_id}/messages", response_model=ThreadMessage, status_code=201)
def send_thread_message(
    thread_id: str,
    payload: ThreadMessageCreate,
    store: ThreadStore = Depends(get_thread_store),
    user: AuthUser = Depends(get_current_user),
) -> ThreadMessage:
    try:
        message = store.send_message(thread_id, user.id, payload.body)
    except (ValueError, PermissionError, LookupError) as exc:
        _raise(exc)
    return ThreadMessage(**message)


@router.post("/{thread_id}/members", response_model=ThreadMember, status_code=201)
def invite_thread_member(
    thread_id: str,
    payload: ThreadMemberCreate,
    store: ThreadStore = Depends(get_thread_store),
    user: AuthUser = Depends(get_current_user),
) -> ThreadMember:
    try:
        member = store.add_member(thread_id, user.id, payload.email)
    except (ValueError, PermissionError, LookupError) as exc:
        _raise(exc)
    return ThreadMember(**member)


@router.delete("/{thread_id}/members/{member_id}", status_code=204)
def remove_thread_member(
    thread_id: str,
    member_id: str,
    store: ThreadStore = Depends(get_thread_store),
    user: AuthUser = Depends(get_current_user),
) -> None:
    """Remove another member, or leave. The creator cannot be removed."""
    try:
        store.remove_member(thread_id, user.id, member_id)
    except (ValueError, PermissionError, LookupError) as exc:
        _raise(exc)


@router.post("/{thread_id}/read", status_code=204)
def mark_thread_read(
    thread_id: str,
    store: ThreadStore = Depends(get_thread_store),
    user: AuthUser = Depends(get_current_user),
) -> None:
    try:
        store.mark_read(thread_id, user.id)
    except (ValueError, PermissionError, LookupError) as exc:
        _raise(exc)
