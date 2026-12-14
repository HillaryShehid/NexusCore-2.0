"""One private search over the signed-in account's saved records."""

from __future__ import annotations

from functools import lru_cache

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel

from app.api.auth import AuthUser, get_current_user
from app.core.config import settings
from app.services.finder_store import FinderStore

def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(
    prefix="/finder",
    tags=["finder"],
    dependencies=[Depends(_no_store)],
)


@lru_cache(maxsize=4)
def _store_for(path: str) -> FinderStore:
    return FinderStore(path)


def get_finder_store() -> FinderStore:
    return _store_for(settings.database_path)


class FinderItem(BaseModel):
    id: str
    title: str
    detail: str
    path: str


class FinderGroup(BaseModel):
    type: str
    label: str
    items: list[FinderItem]


class FinderResult(BaseModel):
    query: str
    groups: list[FinderGroup]


@router.get("", response_model=FinderResult)
def find(
    q: str = Query(min_length=1, max_length=200),
    store: FinderStore = Depends(get_finder_store),
    user: AuthUser = Depends(get_current_user),
) -> FinderResult:
    return FinderResult(**store.search(q, user.id))
