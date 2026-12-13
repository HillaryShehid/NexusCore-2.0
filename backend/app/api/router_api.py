"""HTTP surface for the key pool shown on the Router page."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.services.key_router import NexusRouter, RouterError, get_key_pool

router = APIRouter(prefix="/router", tags=["router"])

TEST_PROMPT = "Reply with exactly one word: OK"
MAX_TEST_TOKENS = 32


class KeyOut(BaseModel):
    id: str
    label: str
    provider: str
    provider_name: str
    masked_key: str
    status: Literal["active", "cooldown", "invalid"]
    cooldown_remaining: int
    requests: int
    tokens: int
    last_latency_ms: int
    last_error: str | None = None


class ProviderOut(BaseModel):
    id: str
    name: str


class RouterStats(BaseModel):
    mode: Literal["fast", "smart"]
    last_provider: str | None
    total_keys: int
    active_keys: int
    total_requests: int
    total_tokens: int
    keys: list[KeyOut]
    providers: list[ProviderOut]


class KeyCreate(BaseModel):
    label: str = Field(default="", max_length=60)
    provider: str = Field(min_length=1, max_length=32)
    api_key: str = Field(min_length=8, max_length=4096)


class ModeUpdate(BaseModel):
    mode: Literal["fast", "smart"]


class TestRequest(BaseModel):
    mode: Literal["fast", "smart"] | None = None


class TestResult(BaseModel):
    reply: str
    provider: str
    provider_name: str
    key_label: str
    model: str
    mode: str
    latency_ms: int
    tokens: int


@router.get("/stats", response_model=RouterStats)
def router_stats(pool: NexusRouter = Depends(get_key_pool)) -> RouterStats:
    try:
        return RouterStats(**pool.get_dashboard_stats())
    except RouterError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.post("/keys", response_model=KeyOut, status_code=201)
def add_router_key(
    payload: KeyCreate, pool: NexusRouter = Depends(get_key_pool)
) -> KeyOut:
    try:
        entry = pool.add_key(payload.label, payload.provider, payload.api_key)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return KeyOut(**entry)


@router.delete("/keys/{key_id}", status_code=204)
def delete_router_key(key_id: str, pool: NexusRouter = Depends(get_key_pool)) -> None:
    if not pool.delete_key(key_id):
        raise HTTPException(status_code=404, detail="That key is not in the pool.")


@router.post("/mode", response_model=ModeUpdate)
def set_router_mode(
    payload: ModeUpdate, pool: NexusRouter = Depends(get_key_pool)
) -> ModeUpdate:
    try:
        return ModeUpdate(mode=pool.set_mode(payload.mode))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/test", response_model=TestResult)
def test_router(
    payload: TestRequest | None = None, pool: NexusRouter = Depends(get_key_pool)
) -> TestResult:
    mode = payload.mode if payload else None
    try:
        result = pool.chat(
            [{"role": "user", "content": TEST_PROMPT}], mode=mode
        )
    except RouterError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return TestResult(**result)
