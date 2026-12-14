"""HTTP surface for the key pool shown on the NexusRoute page."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from app.services.key_vault import KeyVaultError
from app.services.nexus_router import (
    CUSTOM_TEST_PROMPT,
    NexusRouter,
    RouterError,
    get_key_pool,
)

router = APIRouter(prefix="/router", tags=["router"])

MAX_TEST_TOKENS = 32


class KeyOut(BaseModel):
    id: str
    label: str
    provider: str
    provider_name: str
    masked_key: str
    status: Literal["active", "cooldown", "invalid", "untested"]
    cooldown_remaining: int
    requests: int
    tokens: int
    last_latency_ms: int
    last_error: str | None = None
    custom: bool = False
    base_url: str | None = None
    models: list[str] = []
    selected_model: str = ""
    primary: bool = False
    verified: bool = True
    unreachable_reason: str | None = None


class ProviderOut(BaseModel):
    id: str
    name: str
    custom: bool = False
    models: list[str] = []


class KeylessOut(BaseModel):
    provider: str
    name: str
    model: str


class CatalogOut(BaseModel):
    synced_at: str | None = None
    openrouter_free: int = 0
    providers: int = 0


class GrabCapturedKeyOut(BaseModel):
    provider: str
    name: str
    masked_key: str


class GrabStateOut(BaseModel):
    started: bool
    finished: bool
    seconds: int
    captured: int = 0
    captured_keys: list[GrabCapturedKeyOut] = []
    errors: list[str] = []
    portals_opened: bool | None = None


class ModelRowOut(BaseModel):
    id: str
    name: str
    provider: str
    provider_name: str
    free: bool = True
    context_length: int | None = None
    vision: bool = False
    note: str | None = None


class KeylessModelsOut(BaseModel):
    provider: str
    provider_name: str
    state: Literal["ready", "off"]
    models: list[ModelRowOut]


class OpenRouterModelsOut(BaseModel):
    count: int
    synced_at: str | None = None
    source: str | None = None
    models: list[ModelRowOut]


class GrabPortalOut(BaseModel):
    provider: str
    name: str
    url: str
    automatic: bool


class GrabLastResultOut(BaseModel):
    finished: bool
    seconds: int
    captured: int
    captured_keys: list[GrabCapturedKeyOut] = []
    portals_opened: bool | None = None
    errors: list[str] = []


class GrabberModelsOut(BaseModel):
    state: Literal["idle", "watching", "finished"]
    watching_for: list[GrabPortalOut]
    last_result: GrabLastResultOut | None = None


class RouterModelLists(BaseModel):
    keyless: KeylessModelsOut
    openrouter: OpenRouterModelsOut | None = None
    grab: GrabberModelsOut


class RouterStats(BaseModel):
    mode: Literal["fast", "smart"]
    last_provider: str | None
    total_keys: int
    active_keys: int
    total_requests: int
    total_tokens: int
    keys: list[KeyOut]
    providers: list[ProviderOut]
    custom_providers: list[KeyOut] = []
    keyless: list[KeylessOut] = []
    catalog: CatalogOut | None = None
    grab: GrabStateOut | None = None


class KeyCreate(BaseModel):
    label: str = Field(default="", max_length=60)
    provider: str = Field(min_length=1, max_length=32)
    api_key: str = Field(min_length=8, max_length=4096)
    # Only used by the custom provider (FreeLLMAPI, Ollama, LM Studio).
    base_url: str | None = Field(default=None, max_length=500)
    model: str | None = Field(default=None, max_length=120)


class CustomProviderCreate(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    base_url: str = Field(min_length=1, max_length=500)
    api_key: str = Field(min_length=1, max_length=4096)
    models: list[str] = Field(min_length=1, max_length=20)
    primary: bool = False


class CustomProviderTest(BaseModel):
    model: str | None = Field(default=None, max_length=120)


class CustomProviderPrimary(BaseModel):
    primary: bool


class CustomProviderModel(BaseModel):
    model: str = Field(min_length=1, max_length=120)


class ModeUpdate(BaseModel):
    mode: Literal["fast", "smart"]


class TestRequest(BaseModel):
    mode: Literal["fast", "smart"] | None = None


class GrabRequest(BaseModel):
    seconds: int = Field(default=300, ge=60, le=900)


class GrabStatus(BaseModel):
    started: bool
    seconds: int
    message: str


class CatalogSyncResult(BaseModel):
    synced_at: str | None = None
    openrouter_free: int = 0
    keyless: int = 0
    providers: int = 0
    errors: list[str] = []


class VisionRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=4000)
    images: list[str] = Field(min_length=1, max_length=4)
    mode: Literal["fast", "smart"] = "smart"


class VisionResult(BaseModel):
    reply: str
    provider: str
    provider_name: str
    model: str
    latency_ms: int
    tokens: int


class ImageRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=1000)
    width: int = Field(default=1024, ge=256, le=1536)
    height: int = Field(default=1024, ge=256, le=1536)
    model: str = Field(default="flux", max_length=40)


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
    except (RouterError, KeyVaultError) as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("/models", response_model=RouterModelLists)
def router_models(pool: NexusRouter = Depends(get_key_pool)) -> RouterModelLists:
    """Read-only lists behind the key-pool pills. Needs the same account sign-in."""
    try:
        return RouterModelLists(**pool.get_model_lists())
    except (RouterError, KeyVaultError) as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.post("/custom-providers", response_model=KeyOut, status_code=201)
def add_custom_provider(
    payload: CustomProviderCreate, pool: NexusRouter = Depends(get_key_pool)
) -> KeyOut:
    try:
        entry = pool.add_custom_provider(
            payload.name,
            payload.base_url,
            payload.api_key,
            payload.models,
            primary=payload.primary,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return KeyOut(**entry)


@router.post("/custom-providers/{provider_id}/test", response_model=TestResult)
def test_custom_provider(
    provider_id: str,
    payload: CustomProviderTest | None = None,
    pool: NexusRouter = Depends(get_key_pool),
) -> TestResult:
    model = payload.model if payload else None
    try:
        result = pool.test_custom_provider(provider_id, model=model)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RouterError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return TestResult(**result)


@router.post("/custom-providers/{provider_id}/model", response_model=KeyOut)
def set_custom_provider_model(
    provider_id: str,
    payload: CustomProviderModel,
    pool: NexusRouter = Depends(get_key_pool),
) -> KeyOut:
    try:
        entry = pool.set_custom_model(provider_id, payload.model)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return KeyOut(**entry)


@router.post("/custom-providers/{provider_id}/primary", response_model=KeyOut)
def set_custom_provider_primary(
    provider_id: str,
    payload: CustomProviderPrimary,
    pool: NexusRouter = Depends(get_key_pool),
) -> KeyOut:
    try:
        entry = pool.set_custom_primary(provider_id, payload.primary)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return KeyOut(**entry)


@router.delete("/custom-providers/{provider_id}", status_code=204)
def delete_custom_provider(
    provider_id: str, pool: NexusRouter = Depends(get_key_pool)
) -> None:
    if not pool.delete_custom_provider(provider_id):
        raise HTTPException(status_code=404, detail="That custom provider is not saved.")


@router.post("/keys", response_model=KeyOut, status_code=201)
def add_router_key(
    payload: KeyCreate, pool: NexusRouter = Depends(get_key_pool)
) -> KeyOut:
    try:
        entry = pool.add_key(
            payload.label,
            payload.provider,
            payload.api_key,
            base_url=payload.base_url,
            model=payload.model,
        )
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
            [{"role": "user", "content": CUSTOM_TEST_PROMPT}], mode=mode
        )
    except RouterError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return TestResult(**result)


@router.post("/grab", response_model=GrabStatus)
def grab_free_keys(
    payload: GrabRequest | None = None, pool: NexusRouter = Depends(get_key_pool)
) -> GrabStatus:
    seconds = payload.seconds if payload else 300
    try:
        result = pool.grab_free_keys(duration_seconds=seconds, background=True)
    except Exception as exc:  # noqa: BLE001 - the grabber must not break the API
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return GrabStatus(**result)


@router.post("/catalog/sync", response_model=CatalogSyncResult)
def sync_free_catalog(pool: NexusRouter = Depends(get_key_pool)) -> CatalogSyncResult:
    try:
        catalog = pool.sync_free_catalog()
    except RouterError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return CatalogSyncResult(
        synced_at=catalog.get("synced_at"),
        openrouter_free=int(catalog.get("openrouter_free_count", 0) or 0),
        keyless=len(catalog.get("keyless") or []),
        providers=len(catalog.get("providers") or {}),
        errors=list(catalog.get("errors") or []),
    )


@router.post("/vision", response_model=VisionResult)
def router_vision(
    payload: VisionRequest, pool: NexusRouter = Depends(get_key_pool)
) -> VisionResult:
    try:
        result = pool.vision(payload.prompt, payload.images, mode=payload.mode)
    except RouterError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return VisionResult(**result)


@router.post("/image")
def router_image(
    payload: ImageRequest, pool: NexusRouter = Depends(get_key_pool)
) -> Response:
    try:
        result = pool.generate_image(
            payload.prompt, payload.width, payload.height, payload.model
        )
    except RouterError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return Response(content=result["image_bytes"], media_type=result["mime_type"])
