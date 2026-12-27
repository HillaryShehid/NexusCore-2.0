"""HTTP surface for the key pool shown on the NexusRoute page."""

from __future__ import annotations

from typing import Any, Literal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, Field

from app.api.auth import AuthUser, get_current_user
from app.core.config import settings
from app.services.api_key_store import RouterApiKeyStore
from app.services.key_vault import KeyVaultError
from app.services.nexus_router import (
    CUSTOM_TEST_PROMPT,
    NexusRouter,
    RouterError,
    get_key_pool,
    pool_for_user_id,
)
from app.services.model_check_service import (
    build_scoreboard,
    get_job,
    start_check,
)
from app.services.omniroute_catalog import CatalogSyncError
from app.services.request_log_store import RequestLogStore

router = APIRouter(prefix="/router", tags=["router"])

MAX_TEST_TOKENS = 32
RoutingMode = Literal["task", "priority", "cheapest", "round_robin", "fast", "smart"]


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
    model_count: int = 0
    models_known: bool = True
    models_source: str | None = None
    models_error: str | None = None
    selected_model: str = ""
    primary: bool = False
    verified: bool = True
    unreachable_reason: str | None = None
    usage: dict[str, Any] | None = None


class ProviderOut(BaseModel):
    id: str
    name: str
    custom: bool = False
    models: list[str] = []


class KeylessOut(BaseModel):
    provider: str
    name: str
    model: str
    model_count: int = 0
    models_known: bool = True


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


class RouterFreeLimitsOut(BaseModel):
    requests_per_minute: int | None = None
    requests_per_day: int | None = None
    tokens_per_day: int | None = None


class UsageLimitLineOut(BaseModel):
    kind: str
    label: str
    used: int = 0
    limit: int
    percent: float | None = None


class ProviderUsageOut(BaseModel):
    day: str | None = None
    requests: int = 0
    requests_last_minute: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    tokens_total: int = 0
    limits: RouterFreeLimitsOut = RouterFreeLimitsOut()
    published: bool = False
    limit_lines: list[UsageLimitLineOut] = []
    limit_percent: float = 0
    near_limit: bool = False
    headline: str = "No published limit"


class CompressionModeOut(BaseModel):
    requests: int = 0
    tokens_before: int = 0
    tokens_after: int = 0
    saved_tokens: int = 0
    saved_percent: int = 0


class CompressionSummaryOut(BaseModel):
    week_start: str | None = None
    week_end: str | None = None
    requests: int = 0
    tokens_before: int = 0
    tokens_after: int = 0
    saved_tokens: int = 0
    saved_percent: int = 0
    sentence: str = "No token savings recorded yet"
    modes: dict[str, CompressionModeOut] = {}


class ModelCheckSummaryOut(BaseModel):
    models_total: int = 0
    models_answered: int = 0
    models_failed: int = 0
    models_not_tested: int = 0


class ModelCheckProviderOut(BaseModel):
    id: str
    name: str


class ModelCheckModelOut(BaseModel):
    provider: str
    provider_name: str
    model: str
    status: Literal["answered", "failed", "not_tested"]
    reason: str | None = None
    latency_ms: int = 0
    checked_at: str = ""
    answered_count: int = 0
    checks_count: int = 0
    recent: list[Literal["answered", "failed", "not_tested"]] = []
    trend: Literal["up", "down", "steady"] = "steady"


class ModelCheckJobOut(BaseModel):
    running: bool = False
    blocked: bool = False
    cooldown_remaining: int = 0
    provider: str | None = None
    done: int = 0
    total: int = 0
    current: str = ""
    started_at: str = ""
    finished_at: str | None = None
    error: str | None = None
    summary: dict[str, Any] | None = None
    run_id: str | None = None


class ModelCheckFailedModelOut(BaseModel):
    model: str
    reason: str | None = None


class ModelCheckKeyOut(BaseModel):
    key_id: str = ""
    key_label: str = ""
    provider: str
    provider_name: str
    key_kind: Literal["key", "keyless"] = "key"
    status: str = "active"
    models_unknown: bool = False
    models_error: str | None = None
    models_listed: list[str] = []
    answered: list[str] = []
    failed: list[ModelCheckFailedModelOut] = []
    skipped: list[ModelCheckFailedModelOut] = []


class ModelCheckScoreboardOut(BaseModel):
    generated_at: str | None = None
    run_id: str | None = None
    summary: ModelCheckSummaryOut = ModelCheckSummaryOut()
    keys_saved: int = 0
    keys_active: int = 0
    keys_answered: int = 0
    keyless_routes_total: int = 0
    keyless_routes_answered: int = 0
    models_unknown: int = 0
    providers: list[ModelCheckProviderOut] = []
    keys: list[ModelCheckKeyOut] = []
    models: list[ModelCheckModelOut] = []
    job: ModelCheckJobOut | None = None


class RouterStats(BaseModel):
    mode: RoutingMode
    routing: dict[str, Any] | None = None
    usage_day: str | None = None
    compression: CompressionSummaryOut | None = None
    last_provider: str | None
    total_keys: int
    active_keys: int
    total_models: int = 0
    unknown_model_keys: int = 0
    total_requests: int
    total_tokens: int
    keys: list[KeyOut]
    providers: list[ProviderOut]
    custom_providers: list[KeyOut] = []
    keyless: list[KeylessOut] = []
    catalog: CatalogOut | None = None
    grab: GrabStateOut | None = None
    model_check: ModelCheckScoreboardOut | None = None


class KeyCreate(BaseModel):
    label: str = Field(default="", max_length=60)
    provider: str = Field(min_length=1, max_length=32)
    api_key: str = Field(min_length=8, max_length=4096)
    # Only used by the custom provider (FreeLLMAPI, Ollama, LM Studio).
    base_url: str | None = Field(default=None, max_length=500)
    model: str | None = Field(default=None, max_length=120)


class CatalogHealthOut(BaseModel):
    state: str
    label: str
    detail: str | None = None
    cooldown_remaining: int = 0
    successes: int = 0
    failures: int = 0
    timeouts: int = 0
    rate_limits: int = 0
    consecutive_failures: int = 0
    last_success_at: str | None = None
    last_failure_at: str | None = None
    last_timeout_at: str | None = None
    last_rate_limit_at: str | None = None
    last_error: str | None = None
    last_latency_ms: int = 0


class CatalogProviderOut(BaseModel):
    id: str
    name: str
    tier: Literal["keyless", "free", "paid"]
    tier_label: str
    keyless: bool
    key_url: str | None = None
    good_for: str = ""
    models: list[str] = []
    model_count: int = 0
    live_model_count: int = 0
    custom_models: list[str] = []
    base_url: str = ""
    base_url_editable: bool = False
    base_url_note: str = ""
    allow_custom_models: bool = False
    free_note: str = ""
    state: Literal["connected", "not_connected", "testing", "error"]
    working: bool = False
    masked_key: str | None = None
    connected_keys: int = 0
    keys: list[dict[str, Any]] = []
    last_error: str | None = None
    source: str = "curated"
    limits: RouterFreeLimitsOut = RouterFreeLimitsOut()
    usage: ProviderUsageOut | None = None
    health: CatalogHealthOut | None = None


class CatalogGroupOut(BaseModel):
    id: Literal["keyless", "free", "paid"]
    title: str
    providers: list[CatalogProviderOut]


class SyncPendingOut(BaseModel):
    id: str
    name: str = ""
    kind: str
    summary: str = ""
    current: dict[str, Any] | None = None
    candidate: dict[str, Any] = {}
    applyable: bool = True


class RouterCatalogSyncOut(BaseModel):
    last_checked_at: str | None = None
    source_commit: str | None = None
    source_tag: str | None = None
    source_release_name: str | None = None
    source_repo: str
    source_repo_url: str = ""
    pending: list[SyncPendingOut] = []
    pending_count: int = 0
    applyable_count: int = 0
    applied: list[dict[str, Any]] = []
    applied_count: int = 0
    applied_now: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    errors: list[str] = []
    files: list[str] = []
    docs: dict[str, Any] = {}


class RouterProviderCatalogOut(BaseModel):
    groups: list[CatalogGroupOut]
    providers: list[CatalogProviderOut] = []
    counts: dict[str, int] = {}
    routing: dict[str, Any] = {}
    usage_day: str | None = None
    compression: CompressionSummaryOut | None = None
    sync: RouterCatalogSyncOut
    notice: str
    rule: str
    source: dict[str, Any] = {}
    can_manage: bool = False


class CatalogConnectRequest(BaseModel):
    api_key: str = Field(min_length=8, max_length=4096)
    label: str | None = Field(default=None, max_length=60)
    model: str | None = Field(default=None, max_length=120)
    base_url: str | None = Field(default=None, max_length=500)


class CatalogTestRequest(BaseModel):
    model: str | None = Field(default=None, max_length=120)


class CatalogApplyRequest(BaseModel):
    ids: list[str] | None = None


class CatalogActionOut(BaseModel):
    provider_id: str
    provider: CatalogProviderOut
    worked: bool
    error: str | None = None
    reply: str | None = None
    model: str | None = None
    model_count: int = 0
    live_model_count: int = 0
    latency_ms: int = 0
    tokens: int = 0
    message: str = ""


class LinkAllStepOut(BaseModel):
    id: str
    name: str
    method: Literal["oauth", "key_page"]
    status: Literal["linked", "needs_key", "skipped", "error"]
    key_url: str = ""
    description: str = ""
    message: str = ""
    masked_key: str | None = None
    connected_keys: int = 0
    last_error: str | None = None


class LinkAllCountsOut(BaseModel):
    linked: int = 0
    needs_key: int = 0
    skipped: int = 0
    error: int = 0


class LinkAllOAuthOut(BaseModel):
    ready: bool = True
    callback_path: str = ""
    callback_url: str = ""
    note: str = ""


class LinkAllOut(BaseModel):
    steps: list[LinkAllStepOut] = []
    counts: LinkAllCountsOut = LinkAllCountsOut()
    total: int = 0
    oauth: dict[str, LinkAllOAuthOut] = {}


class LinkAllOAuthStartRequest(BaseModel):
    return_url: str | None = Field(default=None, max_length=500)


class LinkAllOAuthStartOut(BaseModel):
    provider: str
    authorize_url: str
    state: str


class LinkAllOAuthCompleteRequest(BaseModel):
    state: str = Field(min_length=16, max_length=512)
    code: str = Field(min_length=1, max_length=4096)


class LinkAllKeyRequest(BaseModel):
    api_key: str = Field(min_length=8, max_length=4096)
    label: str | None = Field(default=None, max_length=60)


class LinkAllKeyOut(BaseModel):
    action: CatalogActionOut
    link_all: LinkAllOut


class CatalogModelCreate(BaseModel):
    model: str = Field(min_length=1, max_length=120)


class CatalogModelOut(BaseModel):
    provider_id: str
    provider: CatalogProviderOut
    model: str
    model_count: int = 0
    message: str = ""


class RouterPickerModelOut(BaseModel):
    id: str
    provider: str
    provider_name: str
    label: str = ""
    free: bool = True
    keyless: bool = False


class RouterPickerProviderOut(BaseModel):
    id: str
    name: str
    keyless: bool = False
    connected: bool = False
    model_count: int = 0
    models: list[RouterPickerModelOut] = []


class RouterPickerOut(BaseModel):
    providers: list[RouterPickerProviderOut] = []
    models: list[RouterPickerModelOut] = []
    total_models: int = 0


class CatalogRemoveOut(BaseModel):
    provider_id: str
    provider: CatalogProviderOut
    removed_keys: int = 0
    disabled_keyless: bool = False
    message: str = ""


class ApiKeyCreate(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    rate_limit_per_minute: int = Field(default=60, ge=1, le=600)


class ApiKeyOut(BaseModel):
    id: str
    name: str
    masked_key: str
    rate_limit_per_minute: int = 60
    requests: int = 0
    created_at: str
    last_used_at: str | None = None


class ApiKeyCreatedOut(ApiKeyOut):
    key: str


class RequestLogRowOut(BaseModel):
    id: int
    request_id: str
    created_at: str
    source: str = "router"
    task: str = ""
    provider: str = ""
    provider_name: str = ""
    model: str = ""
    tokens_in: int = 0
    tokens_out: int = 0
    latency_ms: int = 0
    compressed_percent: float = 0
    status: Literal["success", "error"]
    fallback_step: int = 1
    error: str | None = None
    stream: bool = False


class RequestProviderStatsOut(BaseModel):
    provider: str
    provider_name: str = ""
    requests: int = 0
    success_rate: float = 0
    avg_latency_ms: int = 0
    tokens_in: int = 0
    tokens_out: int = 0


class RequestStatsOut(BaseModel):
    requests: int = 0
    successes: int = 0
    errors: int = 0
    success_rate: float = 0
    avg_latency_ms: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    compression_requests: int = 0
    tokens_before: int = 0
    tokens_saved: int = 0
    compression_percent: float = 0
    providers: list[RequestProviderStatsOut] = []


class RequestFilterProviderOut(BaseModel):
    id: str
    name: str = ""


class RequestFiltersOut(BaseModel):
    providers: list[RequestFilterProviderOut] = []
    statuses: list[str] = ["success", "error"]


class RouterRequestsOut(BaseModel):
    items: list[RequestLogRowOut] = []
    total: int = 0
    limit: int = 100
    filters: RequestFiltersOut = RequestFiltersOut()
    stats: RequestStatsOut = RequestStatsOut()


class ComboStepIn(BaseModel):
    provider: str = Field(min_length=1, max_length=64)
    model: str = Field(min_length=1, max_length=160)


class TaskComboUpdate(BaseModel):
    chain: list[ComboStepIn] = Field(default_factory=list, max_length=20)


class ComboStepOut(BaseModel):
    provider: str
    provider_name: str = ""
    model: str
    connected: bool = False
    available: bool = False


class TaskComboOut(BaseModel):
    id: str
    label: str = ""
    detail: str = ""
    customized: bool = False
    chain: list[ComboStepOut] = []
    default_chain: list[ComboStepOut] = []


class TaskCombosOut(BaseModel):
    tasks: list[TaskComboOut] = []
    options: list[ComboStepOut] = []


class CustomProviderCreate(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    base_url: str = Field(min_length=1, max_length=500)
    api_key: str = Field(min_length=1, max_length=4096)
    models: list[str] = Field(default_factory=list, max_length=2000)
    primary: bool = False


class CustomProviderTest(BaseModel):
    model: str | None = Field(default=None, max_length=120)


class CustomProviderPrimary(BaseModel):
    primary: bool


class CustomProviderModel(BaseModel):
    model: str = Field(min_length=1, max_length=120)


class ModeUpdate(BaseModel):
    mode: RoutingMode


class TestRequest(BaseModel):
    mode: RoutingMode | None = None


class ModelCheckRunRequest(BaseModel):
    provider: str | None = Field(default=None, max_length=64)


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
    mode: RoutingMode | None = None


class VisionResult(BaseModel):
    reply: str
    provider: str
    provider_name: str
    model: str
    latency_ms: int
    tokens: int
    mode: str | None = None
    task: str | None = None
    task_label: str | None = None
    task_reason: str | None = None
    routing: dict[str, Any] | None = None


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
    model_count: int = 0
    task: str | None = None
    task_label: str | None = None
    task_reason: str | None = None
    routing: dict[str, Any] | None = None


def _record_pool_usage_background(
    pool: NexusRouter, result: dict[str, Any], *, provider: str | None = None
) -> None:
    """Best-effort provider quota write for router test/vision/connect calls."""
    try:
        provider_id = (
            provider
            or str(result.get("provider_id") or result.get("provider") or "")
        ).strip().lower()
        if pool is None or not provider_id:
            return
        usage = result.get("usage") if isinstance(result.get("usage"), dict) else {}
        tokens_in = result.get("tokens_in")
        if tokens_in is None:
            tokens_in = usage.get("prompt_tokens", 0)
        tokens_out = result.get("tokens_out")
        if tokens_out is None:
            tokens_out = usage.get("completion_tokens", 0)
        tokens_in = max(0, int(tokens_in or 0))
        tokens_out = max(0, int(tokens_out or 0))
        if tokens_in == 0 and tokens_out == 0:
            tokens_out = max(0, int(result.get("tokens", 0) or 0))
        pool.record_usage_after_response(
            [
                {
                    "provider": provider_id,
                    "requests": 1,
                    "tokens_in": tokens_in,
                    "tokens_out": tokens_out,
                }
            ]
        )
    except Exception:  # noqa: BLE001 - usage must never affect the response
        return


@router.get("/stats", response_model=RouterStats)
def router_stats(pool: NexusRouter = Depends(get_key_pool)) -> RouterStats:
    try:
        payload = pool.get_dashboard_stats()
        if pool.database_path:
            try:
                payload["model_check"] = build_scoreboard(
                    pool.user_id,
                    pool.database_path,
                    job=get_job(pool.user_id),
                    seed_if_empty=False,
                )
            except Exception:  # noqa: BLE001 - the pool stats still answer
                payload["model_check"] = None
        return RouterStats(**payload)
    except (RouterError, KeyVaultError) as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


def _require_catalog_owner(
    user: AuthUser = Depends(get_current_user),
) -> AuthUser:
    """Only the owner may run or apply shared NexusRoute catalog updates."""
    if not (user.is_admin or user.local):
        raise HTTPException(
            status_code=403,
            detail="Only the owner can check NexusRoute for updates or apply catalog changes.",
        )
    return user


@router.get("/model-check", response_model=ModelCheckScoreboardOut)
def router_model_check(
    pool: NexusRouter = Depends(get_key_pool),
    _owner: AuthUser = Depends(_require_catalog_owner),
) -> ModelCheckScoreboardOut:
    if not pool.database_path:
        raise HTTPException(status_code=503, detail="The model scoreboard needs a database.")
    return ModelCheckScoreboardOut(
        **build_scoreboard(
            pool.user_id,
            pool.database_path,
            job=get_job(pool.user_id),
            seed_if_empty=False,
        )
    )


@router.post("/model-check/run", response_model=ModelCheckScoreboardOut)
def router_model_check_run(
    payload: ModelCheckRunRequest | None = None,
    pool: NexusRouter = Depends(get_key_pool),
    _owner: AuthUser = Depends(_require_catalog_owner),
) -> ModelCheckScoreboardOut:
    if not pool.database_path:
        raise HTTPException(status_code=503, detail="The model scoreboard needs a database.")
    try:
        job = start_check(
            pool.user_id,
            pool.database_path,
            pool,
            provider=payload.provider if payload else None,
        )
        return ModelCheckScoreboardOut(
            **build_scoreboard(
                pool.user_id,
                pool.database_path,
                job=job,
                seed_if_empty=False,
            )
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - keep startup errors plain
        raise HTTPException(
            status_code=500, detail="Could not start the model check. Try again."
        ) from exc


@router.get("/catalog", response_model=RouterProviderCatalogOut)
def provider_catalog(
    pool: NexusRouter = Depends(get_key_pool),
    user: AuthUser = Depends(get_current_user),
) -> RouterProviderCatalogOut:
    try:
        payload = pool.get_provider_catalog()
        payload["can_manage"] = bool(user.is_admin or user.local)
        return RouterProviderCatalogOut(**payload)
    except (RouterError, KeyVaultError, CatalogSyncError) as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


def _catalog_value_error(exc: ValueError) -> HTTPException:
    text = str(exc)
    if (
        "not in the catalog" in text
        or "No key is saved" in text
        or "not saved for this provider" in text
    ):
        return HTTPException(status_code=404, detail=text)
    return HTTPException(status_code=409, detail=text)


@router.post("/catalog/providers/{provider_id}/connect", response_model=CatalogActionOut)
def connect_provider(
    provider_id: str,
    payload: CatalogConnectRequest,
    background_tasks: BackgroundTasks,
    pool: NexusRouter = Depends(get_key_pool),
) -> CatalogActionOut:
    try:
        result = pool.connect_catalog_provider(
            provider_id,
            payload.api_key,
            label=payload.label,
            model=payload.model,
            base_url=payload.base_url,
        )
    except ValueError as exc:
        raise _catalog_value_error(exc) from exc
    except (RouterError, KeyVaultError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    background_tasks.add_task(_record_pool_usage_background, pool, result)
    return CatalogActionOut(**result)


@router.post("/catalog/providers/{provider_id}/test", response_model=CatalogActionOut)
def test_provider(
    provider_id: str,
    background_tasks: BackgroundTasks,
    payload: CatalogTestRequest | None = None,
    pool: NexusRouter = Depends(get_key_pool),
) -> CatalogActionOut:
    model = payload.model if payload else None
    try:
        result = pool.test_catalog_provider(provider_id, model=model)
    except ValueError as exc:
        raise _catalog_value_error(exc) from exc
    except (RouterError, KeyVaultError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    background_tasks.add_task(_record_pool_usage_background, pool, result)
    return CatalogActionOut(**result)


@router.post("/catalog/providers/{provider_id}/models", response_model=CatalogModelOut)
def add_catalog_model(
    provider_id: str,
    payload: CatalogModelCreate,
    pool: NexusRouter = Depends(get_key_pool),
) -> CatalogModelOut:
    try:
        result = pool.add_catalog_model(provider_id, payload.model)
    except ValueError as exc:
        raise _catalog_value_error(exc) from exc
    except (RouterError, KeyVaultError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return CatalogModelOut(**result)


def _oauth_callback_url(request: Request) -> str:
    base = (settings.public_backend_url or "").strip().rstrip("/")
    if not base:
        base = str(request.base_url).rstrip("/")
    return f"{base}/api/router/link-all/oauth/openrouter/callback"


def _web_root_url() -> str:
    base = (settings.public_web_url or "").strip().rstrip("/")
    if not base:
        return ""
    parsed = urlsplit(base)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return ""
    return f"{parsed.scheme}://{parsed.netloc}/"


def _allowed_web_origins() -> set[str]:
    origins: set[str] = set()
    root = _web_root_url()
    if root:
        origins.add(root.rstrip("/").lower())
    origins.update(
        {
            "http://localhost:3000",
            "http://127.0.0.1:3000",
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:5174",
            "http://127.0.0.1:5174",
        }
    )
    return origins


def _safe_return_url(value: str | None) -> str:
    """Allow only the configured web origin or local dev, and land on root.

    Static hosts serve index.html at the root. The app then routes to /router
    and reads the Link all query params, so a deep path never 404s.
    """
    cleaned = (value or "").strip()
    if not cleaned:
        return ""
    try:
        parsed = urlsplit(cleaned)
    except ValueError:
        return ""
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return ""
    origin = f"{parsed.scheme}://{parsed.netloc}".lower()
    host = (parsed.hostname or "").lower()
    if origin not in _allowed_web_origins() and host not in {"localhost", "127.0.0.1"}:
        return ""
    return f"{parsed.scheme}://{parsed.netloc}/"


def _redirect_with(return_url: str, params: dict[str, str]) -> str:
    parsed = urlsplit(return_url)
    query = dict(parse_qsl(parsed.query, keep_blank_values=True))
    query.update(params)
    return urlunsplit(
        (parsed.scheme, parsed.netloc, parsed.path or "/", urlencode(query), parsed.fragment)
    )


def _link_all_payload(request: Request, pool: NexusRouter) -> dict[str, Any]:
    payload = pool.get_link_all_status()
    callback_url = _oauth_callback_url(request)
    oauth = payload.setdefault("oauth", {})
    openrouter = oauth.setdefault("openrouter", {})
    openrouter["callback_url"] = callback_url
    return payload


@router.get("/link-all", response_model=LinkAllOut)
def link_all_status(
    request: Request,
    pool: NexusRouter = Depends(get_key_pool),
) -> LinkAllOut:
    """Per-provider Link all progress from the real pool."""
    try:
        return LinkAllOut(**_link_all_payload(request, pool))
    except (RouterError, KeyVaultError) as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.post("/link-all/oauth/{provider}/start", response_model=LinkAllOAuthStartOut)
def link_all_oauth_start(
    provider: str,
    request: Request,
    payload: LinkAllOAuthStartRequest | None = None,
    user: AuthUser = Depends(get_current_user),
) -> LinkAllOAuthStartOut:
    """Start a real OAuth PKCE consent flow for one provider."""
    from app.services import link_all

    provider_id = (provider or "").strip().lower()
    spec = link_all.LINK_PROVIDER_MAP.get(provider_id)
    if spec is None:
        raise HTTPException(status_code=404, detail="That provider is not in Link all.")
    if spec.get("method") != "oauth" or provider_id != "openrouter":
        raise HTTPException(
            status_code=409,
            detail="This provider does not support API-key creation through OAuth. Use its key page step.",
        )
    database_path = str(
        getattr(request.app.state, "database_path", settings.database_path)
    )
    verifier = link_all.generate_code_verifier()
    challenge = link_all.code_challenge_for(verifier)
    return_url = _safe_return_url(payload.return_url if payload else None)
    state = link_all.create_oauth_state(
        database_path,
        user_id=user.id,
        provider=provider_id,
        code_verifier=verifier,
        return_url=return_url,
    )
    authorize_url = link_all.openrouter_authorize_url(
        callback_url=_oauth_callback_url(request),
        state=state,
        code_challenge=challenge,
        key_label="NexusCore",
    )
    return LinkAllOAuthStartOut(
        provider=provider_id, authorize_url=authorize_url, state=state
    )


@router.get("/link-all/oauth/{provider}/callback")
def link_all_oauth_callback(
    provider: str,
    request: Request,
    code: str | None = Query(default=None, max_length=4096),
    state: str | None = Query(default=None, max_length=512),
    error: str | None = Query(default=None, max_length=500),
) -> Response:
    """Return the browser to the web app. The app finishes the key exchange.

    The callback does not need a cookie, so it works when the web app and API
    are on different sites and privacy browsers block third-party cookies.
    """
    from app.services import link_all

    provider_id = (provider or "").strip().lower()
    database_path = str(
        getattr(request.app.state, "database_path", settings.database_path)
    )
    web_root = _web_root_url()
    saved = link_all.get_oauth_state(database_path, state or "")
    if saved is not None and saved.get("provider") == provider_id:
        target = _safe_return_url(saved.get("return_url")) or web_root
    else:
        target = web_root
        saved = None
    if not target:
        return JSONResponse(
            status_code=400,
            content={"detail": "That OAuth sign-in expired or is not valid."},
        )
    params = {"link_all": provider_id}
    if saved is None:
        params["link_status"] = "error"
        params["link_error"] = (
            "That OAuth sign-in expired or is not valid. Start Link all again."
        )
    elif error:
        params["link_status"] = "error"
        params["link_error"] = (
            f"OpenRouter consent was cancelled or refused: {error}"[:300]
        )
    elif not code:
        params["link_status"] = "error"
        params["link_error"] = "OpenRouter did not return an authorization code."
    else:
        params["oauth_state"] = str(state or "")
        params["oauth_code"] = str(code)
    return RedirectResponse(_redirect_with(target, params), status_code=303)


@router.post("/link-all/oauth/{provider}/complete", response_model=LinkAllOut)
def link_all_oauth_complete(
    provider: str,
    payload: LinkAllOAuthCompleteRequest,
    request: Request,
    background_tasks: BackgroundTasks,
    pool: NexusRouter = Depends(get_key_pool),
    user: AuthUser = Depends(get_current_user),
) -> LinkAllOut:
    """Exchange the OAuth code for a real key after the browser returns."""
    from app.services import link_all

    provider_id = (provider or "").strip().lower()
    spec = link_all.LINK_PROVIDER_MAP.get(provider_id)
    if spec is None:
        raise HTTPException(status_code=404, detail="That provider is not in Link all.")
    if spec.get("method") != "oauth" or provider_id != "openrouter":
        raise HTTPException(
            status_code=409,
            detail="This provider does not support API-key creation through OAuth. Use its key page step.",
        )
    database_path = str(
        getattr(request.app.state, "database_path", settings.database_path)
    )
    saved = link_all.consume_oauth_state(database_path, payload.state)
    if (
        saved is None
        or saved.get("provider") != provider_id
        or saved.get("user_id") != user.id
    ):
        raise HTTPException(
            status_code=400,
            detail="That OAuth sign-in expired or is not valid. Start Link all again.",
        )
    try:
        api_key = link_all.exchange_openrouter_code(
            payload.code, str(saved.get("code_verifier") or "")
        )
        result = pool.complete_link_key(
            provider_id, api_key, label="OpenRouter (OAuth)"
        )
    except Exception as exc:  # noqa: BLE001 - return a clear error to the app
        message = str(exc) or "OpenRouter could not be linked."
        pool.mark_link_error(provider_id, message)
        raise HTTPException(status_code=400, detail=message) from exc
    action = result.get("action") or {}
    if not action.get("worked"):
        message = str(
            action.get("error")
            or action.get("message")
            or "The new key failed the test."
        )
        pool.mark_link_error(provider_id, message)
        raise HTTPException(status_code=400, detail=message)
    background_tasks.add_task(_record_pool_usage_background, pool, action)
    return LinkAllOut(**_link_all_payload(request, pool))


@router.post("/link-all/{provider}/skip", response_model=LinkAllOut)
def link_all_skip(
    provider: str,
    request: Request,
    pool: NexusRouter = Depends(get_key_pool),
) -> LinkAllOut:
    try:
        pool.skip_link_provider(provider)
        return LinkAllOut(**_link_all_payload(request, pool))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (RouterError, KeyVaultError) as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.post("/link-all/{provider}/retry", response_model=LinkAllOut)
def link_all_retry(
    provider: str,
    request: Request,
    pool: NexusRouter = Depends(get_key_pool),
) -> LinkAllOut:
    try:
        pool.retry_link_provider(provider)
        return LinkAllOut(**_link_all_payload(request, pool))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (RouterError, KeyVaultError) as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.post("/link-all/{provider}/key", response_model=LinkAllKeyOut)
def link_all_key(
    provider: str,
    payload: LinkAllKeyRequest,
    request: Request,
    background_tasks: BackgroundTasks,
    pool: NexusRouter = Depends(get_key_pool),
) -> LinkAllKeyOut:
    """Save and test a key pasted on a Link all key-page step."""
    try:
        result = pool.complete_link_key(
            provider, payload.api_key, label=payload.label
        )
    except ValueError as exc:
        raise _catalog_value_error(exc) from exc
    except (RouterError, KeyVaultError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    background_tasks.add_task(_record_pool_usage_background, pool, result["action"])
    return LinkAllKeyOut(
        action=CatalogActionOut(**result["action"]),
        link_all=LinkAllOut(**_link_all_payload(request, pool)),
    )


@router.post("/catalog/providers/{provider_id}/enable", response_model=CatalogActionOut)
def enable_keyless_provider(
    provider_id: str,
    pool: NexusRouter = Depends(get_key_pool),
) -> CatalogActionOut:
    try:
        result = pool.enable_keyless_provider(provider_id)
    except ValueError as exc:
        raise _catalog_value_error(exc) from exc
    except (RouterError, KeyVaultError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return CatalogActionOut(**result)


@router.delete("/catalog/providers/{provider_id}", response_model=CatalogRemoveOut)
def remove_catalog_provider(
    provider_id: str,
    pool: NexusRouter = Depends(get_key_pool),
) -> CatalogRemoveOut:
    try:
        result = pool.remove_catalog_provider(provider_id)
    except ValueError as exc:
        raise _catalog_value_error(exc) from exc
    except (RouterError, KeyVaultError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return CatalogRemoveOut(**result)


@router.delete(
    "/catalog/providers/{provider_id}/keys/{key_id}", response_model=CatalogRemoveOut
)
def delete_catalog_provider_key(
    provider_id: str,
    key_id: str,
    pool: NexusRouter = Depends(get_key_pool),
) -> CatalogRemoveOut:
    try:
        result = pool.delete_catalog_provider_key(provider_id, key_id)
    except ValueError as exc:
        raise _catalog_value_error(exc) from exc
    except (RouterError, KeyVaultError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return CatalogRemoveOut(**result)


@router.post("/catalog/omniroute/sync", response_model=RouterCatalogSyncOut)
def sync_omniroute_catalog(
    pool: NexusRouter = Depends(get_key_pool),
    _owner: AuthUser = Depends(_require_catalog_owner),
) -> RouterCatalogSyncOut:
    try:
        result = pool.sync_omniroute_provider_catalog()
    except (CatalogSyncError, RouterError, KeyVaultError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return RouterCatalogSyncOut(**result)


@router.post("/catalog/omniroute/apply", response_model=RouterCatalogSyncOut)
def apply_omniroute_updates(
    payload: CatalogApplyRequest | None = None,
    pool: NexusRouter = Depends(get_key_pool),
    _owner: AuthUser = Depends(_require_catalog_owner),
) -> RouterCatalogSyncOut:
    ids = payload.ids if payload else None
    try:
        result = pool.apply_omniroute_provider_updates(ids)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (RouterError, KeyVaultError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return RouterCatalogSyncOut(**result)


def _router_api_key_store(request: Request) -> RouterApiKeyStore:
    store = getattr(request.app.state, "router_api_keys", None)
    if store is None:
        database_path = str(
            getattr(request.app.state, "database_path", settings.database_path)
        )
        store = RouterApiKeyStore(database_path)
        request.app.state.router_api_keys = store
    return store


def _request_log_store(request: Request) -> RequestLogStore:
    store = getattr(request.app.state, "router_request_logs", None)
    if store is None:
        database_path = str(
            getattr(request.app.state, "database_path", settings.database_path)
        )
        store = RequestLogStore(database_path)
        request.app.state.router_request_logs = store
    return store


@router.get("/api-keys", response_model=list[ApiKeyOut])
def list_router_api_keys(
    request: Request, user: AuthUser = Depends(get_current_user)
) -> list[ApiKeyOut]:
    """List active NexusRoute endpoint keys for this account (masked only)."""
    return [ApiKeyOut(**row) for row in _router_api_key_store(request).list(user.id)]


@router.post("/api-keys", response_model=ApiKeyCreatedOut, status_code=201)
def create_router_api_key(
    payload: ApiKeyCreate,
    request: Request,
    user: AuthUser = Depends(get_current_user),
) -> ApiKeyCreatedOut:
    """Create one key. The raw value is returned here once and never stored."""
    try:
        row = _router_api_key_store(request).create(
            user.id,
            payload.name,
            rate_limit_per_minute=payload.rate_limit_per_minute,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return ApiKeyCreatedOut(**row)


@router.delete("/api-keys/{key_id}", status_code=204)
def revoke_router_api_key(
    key_id: str, request: Request, user: AuthUser = Depends(get_current_user)
) -> None:
    if not _router_api_key_store(request).revoke(user.id, key_id):
        raise HTTPException(status_code=404, detail="That NexusRoute key is not saved.")


@router.get("/requests", response_model=RouterRequestsOut)
def router_requests(
    request: Request,
    provider: str | None = Query(default=None, max_length=64),
    status: str | None = Query(default=None, max_length=16),
    limit: int = Query(default=100, ge=1, le=100),
    user: AuthUser = Depends(get_current_user),
) -> RouterRequestsOut:
    """Read-only request history and all-time stats for this account."""
    if status and status.lower() not in {"all", "success", "error"}:
        raise HTTPException(status_code=422, detail="Status must be success, error, or all.")
    try:
        payload = _request_log_store(request).list(
            user.id, provider=provider, status=status, limit=limit
        )
    except Exception as exc:  # noqa: BLE001 - database errors are reported cleanly
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return RouterRequestsOut(**payload)


@router.get("/combos", response_model=TaskCombosOut)
def list_task_combos(pool: NexusRouter = Depends(get_key_pool)) -> TaskCombosOut:
    """Per-task model chains and the models available to add."""
    try:
        return TaskCombosOut(**pool.get_task_combos())
    except (RouterError, KeyVaultError) as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.put("/combos/{task}", response_model=TaskCombosOut)
def save_task_combo(
    task: str,
    payload: TaskComboUpdate,
    pool: NexusRouter = Depends(get_key_pool),
) -> TaskCombosOut:
    try:
        result = pool.set_task_combo(task, [step.model_dump() for step in payload.chain])
        return TaskCombosOut(**result)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except (RouterError, KeyVaultError) as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.delete("/combos/{task}", response_model=TaskCombosOut)
def reset_task_combo(
    task: str, pool: NexusRouter = Depends(get_key_pool)
) -> TaskCombosOut:
    try:
        return TaskCombosOut(**pool.reset_task_combo(task))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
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
    background_tasks: BackgroundTasks,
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
    background_tasks.add_task(_record_pool_usage_background, pool, result)
    return TestResult(**result)


@router.post("/custom-providers/{provider_id}/refresh", response_model=KeyOut)
def refresh_custom_provider(
    provider_id: str, pool: NexusRouter = Depends(get_key_pool)
) -> KeyOut:
    try:
        entry = pool.refresh_custom_models(provider_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RouterError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return KeyOut(**entry)


@router.post("/custom-providers/{provider_id}/models", response_model=KeyOut)
def add_custom_provider_model(
    provider_id: str,
    payload: CustomProviderModel,
    pool: NexusRouter = Depends(get_key_pool),
) -> KeyOut:
    try:
        entry = pool.add_custom_model(provider_id, payload.model)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return KeyOut(**entry)


@router.get("/picker", response_model=RouterPickerOut)
def router_picker(pool: NexusRouter = Depends(get_key_pool)) -> RouterPickerOut:
    """Connected providers and every model the Builder picker can request."""
    try:
        return RouterPickerOut(**pool.get_model_picker())
    except (RouterError, KeyVaultError) as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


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


@router.post("/usage/{provider_id}/reset", response_model=ProviderUsageOut)
def reset_provider_usage(
    provider_id: str, pool: NexusRouter = Depends(get_key_pool)
) -> ProviderUsageOut:
    """Reset the account's own counter for today. Published limits stay."""
    try:
        payload = pool.reset_provider_usage(provider_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (RouterError, KeyVaultError) as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return ProviderUsageOut(**payload)


@router.post("/test", response_model=TestResult)
def test_router(
    background_tasks: BackgroundTasks,
    payload: TestRequest | None = None,
    pool: NexusRouter = Depends(get_key_pool),
) -> TestResult:
    mode = payload.mode if payload else None
    try:
        result = pool.chat(
            [{"role": "user", "content": CUSTOM_TEST_PROMPT}], mode=mode
        )
    except RouterError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    background_tasks.add_task(_record_pool_usage_background, pool, result)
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
    payload: VisionRequest,
    background_tasks: BackgroundTasks,
    pool: NexusRouter = Depends(get_key_pool),
) -> VisionResult:
    try:
        result = pool.vision(payload.prompt, payload.images, mode=payload.mode)
    except RouterError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    background_tasks.add_task(_record_pool_usage_background, pool, result)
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


# --- Hosted NexusRoute (NexusRoute) bridge ------------------------------------


class OmniRouteLaunchIn(BaseModel):
    next: str = Field(default="/dashboard", max_length=300)


class OmniRouteLaunchOut(BaseModel):
    url: str
    expires_in: int = 300


class OmniRouteStatusOut(BaseModel):
    configured: bool
    url: str
    gateway_url: str
    connected: bool
    auth_ok: bool
    providers: int = 0
    combos: int = 0
    api_keys: int = 0
    version: str | None = None
    error: str | None = None


class OmniRouteMigrateOut(BaseModel):
    migrated: int
    skipped: int
    failed: int
    results: list[dict[str, Any]] = []


class NexusRoutePullOut(BaseModel):
    pulled: int
    keys_added: int
    combos: int
    skipped: int
    failed: int
    results: list[dict[str, Any]] = []
    pulled_at: str | None = None


@router.get("/omniroute/status", response_model=OmniRouteStatusOut)
async def omniroute_status(
    user: AuthUser = Depends(get_current_user),
) -> OmniRouteStatusOut:
    """Health and connection summary for the hosted NexusRoute service."""
    from app.services import omniroute_bridge

    payload = await omniroute_bridge.status()
    return OmniRouteStatusOut(**payload)


@router.post("/omniroute/launch", response_model=OmniRouteLaunchOut)
def omniroute_launch(
    payload: OmniRouteLaunchIn | None = None,
    user: AuthUser = Depends(get_current_user),
) -> OmniRouteLaunchOut:
    """Return a short-lived, signed handoff link into the NexusRoute console."""
    from app.services import omniroute_bridge

    try:
        url = omniroute_bridge.launch_url(user.id, payload.next if payload else "/dashboard")
    except omniroute_bridge.OmniRouteBridgeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return OmniRouteLaunchOut(url=url)


@router.post("/nexusroute/pull", response_model=NexusRoutePullOut)
async def nexusroute_pull(
    pool: NexusRouter = Depends(get_key_pool),
) -> NexusRoutePullOut:
    """Pull the owner's NexusRoute providers, keys and combos into Nexus (one-way)."""
    from app.services import omniroute_bridge

    try:
        result = await omniroute_bridge.pull_into_pool(pool)
    except omniroute_bridge.OmniRouteBridgeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return NexusRoutePullOut(**result)


@router.post("/omniroute/migrate", response_model=OmniRouteMigrateOut)
async def omniroute_migrate(
    user: AuthUser = Depends(get_current_user),
) -> OmniRouteMigrateOut:
    """Retired push path: Nexus keys are never pushed into NexusRoute."""
    raise HTTPException(
        status_code=410,
        detail="Pushing Nexus keys into NexusRoute is disabled. Use Pull from NexusRoute instead.",
    )
