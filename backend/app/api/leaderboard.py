"""Read-only activity counts for the Leaderboard page."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel

from app.api.auth import AuthUser, get_current_user
from app.core.config import settings
from app.services.leaderboard_store import LeaderboardStore

router = APIRouter(tags=["leaderboard"])
Period = Literal["daily", "weekly", "monthly", "all"]


@lru_cache(maxsize=4)
def _store_for(path: str) -> LeaderboardStore:
    return LeaderboardStore(path)


def get_leaderboard_store() -> LeaderboardStore:
    return _store_for(settings.database_path)


class LeaderboardRow(BaseModel):
    user_id: str
    display_name: str
    chat_messages: int
    team_messages: int
    chats: int
    reminders: int
    total: int


class LeaderboardTotals(BaseModel):
    chat_messages: int
    team_messages: int
    chats: int
    reminders: int
    total: int
    accounts: int


class LeaderboardOut(BaseModel):
    period: Period
    window_label: str
    window_start: str | None
    window_end: str
    rows: list[LeaderboardRow]
    totals: LeaderboardTotals


@router.get("/leaderboard", response_model=LeaderboardOut)
def leaderboard(
    response: Response,
    period: Period = Query(default="all"),
    offset_minutes: int = Query(default=0, ge=-840, le=840),
    store: LeaderboardStore = Depends(get_leaderboard_store),
    user: AuthUser = Depends(get_current_user),
) -> LeaderboardOut:
    response.headers["Cache-Control"] = "no-store"
    return LeaderboardOut(**store.rows(period, offset_minutes))
