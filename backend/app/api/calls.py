"""Businesses and call records.

The first module with real persistence: add a business, log a call against it,
and read the numbers back. Every figure comes from SQLite, not from a mock.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.core.config import settings
from app.services.business_store import OUTCOMES, BusinessStore

router = APIRouter(tags=["calls"])

Outcome = Literal["connected", "no_answer", "callback", "interested", "not_interested"]


@lru_cache(maxsize=4)
def _store_for(path: str) -> BusinessStore:
    return BusinessStore(path)


def get_business_store() -> BusinessStore:
    return _store_for(settings.database_path)


class BusinessCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    phone: str | None = Field(default=None, max_length=40)
    category: str | None = Field(default=None, max_length=60)
    website: str | None = Field(default=None, max_length=200)


class BusinessOut(BaseModel):
    id: str
    name: str
    phone: str | None
    category: str | None
    website: str | None
    status: str
    created_at: str
    updated_at: str
    call_count: int
    last_call_at: str | None
    last_outcome: str | None


class CallCreate(BaseModel):
    business_id: str = Field(min_length=1, max_length=64)
    caller: str = Field(min_length=1, max_length=60)
    outcome: Outcome
    notes: str | None = Field(default=None, max_length=4000)
    follow_up: str | None = Field(default=None, max_length=10)


class CallOut(BaseModel):
    id: int
    business_id: str
    business_name: str
    caller: str
    outcome: str
    notes: str | None
    follow_up: str | None
    created_at: str


class SummaryOut(BaseModel):
    calls_today: int
    follow_ups_due: int
    interested: int
    no_answer: int
    total_calls: int
    total_businesses: int


class OutcomeOut(BaseModel):
    id: str
    label: str


OUTCOME_LABELS = {
    "connected": "Connected",
    "no_answer": "No answer",
    "callback": "Call back later",
    "interested": "Interested",
    "not_interested": "Not interested",
}


@router.get("/businesses", response_model=list[BusinessOut], tags=["calls"])
def list_businesses(
    store: BusinessStore = Depends(get_business_store),
) -> list[BusinessOut]:
    return [BusinessOut(**row) for row in store.list_businesses()]


@router.post("/businesses", response_model=BusinessOut, status_code=201, tags=["calls"])
def add_business(
    payload: BusinessCreate, store: BusinessStore = Depends(get_business_store)
) -> BusinessOut:
    try:
        business = store.add_business(
            name=payload.name,
            phone=payload.phone,
            category=payload.category,
            website=payload.website,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return BusinessOut(**business)


@router.get("/calls", response_model=list[CallOut], tags=["calls"])
def list_calls(store: BusinessStore = Depends(get_business_store)) -> list[CallOut]:
    return [CallOut(**row) for row in store.list_calls()]


@router.post("/calls", response_model=CallOut, status_code=201, tags=["calls"])
def log_call(
    payload: CallCreate, store: BusinessStore = Depends(get_business_store)
) -> CallOut:
    try:
        call = store.log_call(
            business_id=payload.business_id,
            caller=payload.caller,
            outcome=payload.outcome,
            notes=payload.notes,
            follow_up=payload.follow_up,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return CallOut(**call)


@router.get("/calls/summary", response_model=SummaryOut, tags=["calls"])
def call_summary(store: BusinessStore = Depends(get_business_store)) -> SummaryOut:
    return SummaryOut(**store.summary())


@router.get("/calls/outcomes", response_model=list[OutcomeOut], tags=["calls"])
def list_outcomes() -> list[OutcomeOut]:
    return [
        OutcomeOut(id=key, label=label) for key, label in OUTCOME_LABELS.items()
        if key in OUTCOMES
    ]
