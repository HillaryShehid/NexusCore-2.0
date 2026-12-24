"""Nexus assistant API.

Human endpoints use the signed-in session. The public ``POST /message``
endpoint accepts a Nexus assistant API key in ``Authorization: Bearer`` and
checks its plain-word scopes and stored rate limits. ``GET /models`` is public
and says which model slot is active.
"""

from __future__ import annotations

import logging
from functools import lru_cache
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from app.api.auth import AuthUser, get_current_user
from app.core.config import settings
from app.services.assistant.api_keys import (
    ApiKeyError,
    AssistantApiKeyStore,
    KEY_PREFIX,
    VALID_SCOPES,
)
from app.services.assistant.brain import AssistantError, AssistantService
from app.services.assistant.slot import (
    SLOT_VALUES,
    build_slot_for_user,
    read_assistant_settings,
    slot_info,
    write_assistant_settings,
)
from app.services.assistant.store import AssistantStore
from app.services.auth_store import UserStore

logger = logging.getLogger("nexuscore.assistant")
router = APIRouter(prefix="/assistant", tags=["assistant"])


@lru_cache(maxsize=4)
def _assistant_store_for(path: str) -> AssistantStore:
    return AssistantStore(path)


@lru_cache(maxsize=4)
def _key_store_for(path: str) -> AssistantApiKeyStore:
    return AssistantApiKeyStore(path)


def get_assistant_store() -> AssistantStore:
    return _assistant_store_for(settings.database_path)


def get_assistant_api_key_store() -> AssistantApiKeyStore:
    return _key_store_for(settings.database_path)


class MessageIn(BaseModel):
    message: str = Field(default="", max_length=16000)
    conversation_id: str | None = Field(default=None, max_length=80)
    approve_cost: bool = False


class SettingsIn(BaseModel):
    slot: str | None = Field(default=None, max_length=20)
    local_model_path: str | None = Field(default=None, max_length=500)
    allow_member_keys: bool | None = None


class KeyCreateIn(BaseModel):
    name: str = Field(default="", max_length=80)
    scopes: list[str] = Field(default_factory=lambda: ["chat", "read"], max_length=5)
    requests_per_minute: int = Field(default=30, ge=1, le=600)
    requests_per_day: int = Field(default=500, ge=1, le=100000)


def _require_owner(user: AuthUser) -> None:
    if not user.is_admin:
        raise HTTPException(
            status_code=403,
            detail="Only the owner can change assistant settings or manage every API key.",
        )


def _bearer(request: Request) -> str:
    header = request.headers.get("authorization", "")
    scheme, _, value = header.partition(" ")
    if scheme.lower() != "bearer":
        return ""
    return value.strip()


def _resolve_human(request: Request, response: Response) -> AuthUser:
    """Resolve the session, still honouring FastAPI dependency overrides."""
    override = request.app.dependency_overrides.get(get_current_user)
    if override is not None:
        resolved = override()
        if isinstance(resolved, AuthUser):
            return resolved
    return get_current_user(request, response)


def _human_from_session_token(request: Request) -> AuthUser | None:
    """Check a non-assistant Bearer token strictly as an account session."""
    token = _bearer(request)
    if not token:
        return None
    user = UserStore(settings.database_path).user_for_token(token)
    if user is None:
        return None
    return AuthUser(
        id=user.id,
        email=user.email,
        display_name=user.display_name,
        picture=getattr(user, "picture", "") or "",
        personality=user.personality,
        local=False,
        is_admin=bool(user.is_admin),
        tour_status=user.tour_status,
        tour_step=user.tour_step,
        timezone=user.timezone or "America/Toronto",
        role=user.role or "",
        role_prompted=bool(user.role_prompted),
    )


def _account_for(path: str, user_id: str) -> dict[str, Any]:
    user = UserStore(path).get_user(user_id)
    if user is None:
        return {"id": user_id, "display_name": "Person", "is_admin": False}
    return {
        "id": user.id,
        "display_name": user.display_name,
        "personality": user.personality,
        "timezone": user.timezone,
        "is_admin": bool(user.is_admin),
    }


def _authenticate_key(
    request: Request,
    key_store: AssistantApiKeyStore,
    *,
    scope: str,
) -> dict[str, Any]:
    raw = _bearer(request)
    if not raw:
        raise HTTPException(
            status_code=401,
            detail="Send an Authorization header with 'Bearer <assistant key>'.",
        )
    key = key_store.authenticate(raw)
    if key is None:
        raise HTTPException(status_code=401, detail="Incorrect or revoked assistant API key.")
    if not key_store.has_scope(key, scope):
        key_store.record_usage(
            str(key["id"]),
            str(key["user_id"]),
            scope,
            "denied",
            detail="missing scope",
            is_request=True,
        )
        raise HTTPException(
            status_code=403,
            detail=f"This API key does not have the {scope} scope.",
        )
    allowed, reason, retry_after = key_store.check_rate_limit(key)
    if not allowed:
        key_store.record_usage(
            str(key["id"]),
            str(key["user_id"]),
            scope,
            "rate_limited",
            detail=reason,
            is_request=True,
        )
        raise HTTPException(
            status_code=429,
            detail=reason,
            headers={"Retry-After": str(max(1, int(retry_after or 60)))},
        )
    return key


def _service_for(
    request: Request,
    path: str,
    user_id: str,
    account: dict[str, Any],
) -> AssistantService:
    slot = build_slot_for_user(
        path,
        user_id,
        app=request.app,
        account=account,
    )
    return AssistantService(path, slot=slot, app=request.app)


def _run_and_record(
    *,
    request: Request,
    path: str,
    key_store: AssistantApiKeyStore | None,
    key: dict[str, Any] | None,
    user_id: str,
    account: dict[str, Any],
    payload: MessageIn,
    source: str,
    scopes: list[str] | None,
    is_owner: bool,
) -> dict[str, Any]:
    try:
        service = _service_for(request, path, user_id, account)
        result = service.handle(
            user_id,
            payload.message,
            conversation_id=payload.conversation_id,
            scopes=scopes,
            api_key=key,
            api_key_store=key_store,
            is_owner=is_owner,
            account=account,
            source=source,
            approve_cost=bool(payload.approve_cost),
        )
    except LookupError as exc:
        if key is not None and key_store is not None:
            key_store.record_usage(
                str(key["id"]),
                str(key["user_id"]),
                "chat",
                "not_found",
                detail=str(exc),
                is_request=True,
            )
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except AssistantError as exc:
        if key is not None and key_store is not None:
            key_store.record_usage(
                str(key["id"]),
                str(key["user_id"]),
                "chat",
                "error",
                detail=str(exc),
                is_request=True,
            )
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - keep the reason plain
        logger.warning("Assistant message failed: %s", type(exc).__name__)
        if key is not None and key_store is not None:
            key_store.record_usage(
                str(key["id"]),
                str(key["user_id"]),
                "chat",
                "error",
                detail=type(exc).__name__,
                is_request=True,
            )
        raise HTTPException(
            status_code=500, detail="The assistant could not finish that message."
        ) from exc

    if key is not None and key_store is not None:
        outcomes = [str(line.get("status") or "") for line in result.get("tool_lines", [])]
        if "denied" in outcomes:
            outcome = "tool_denied"
        elif "failed" in outcomes or "blocked" in outcomes:
            outcome = "tool_failed"
        else:
            outcome = "ok"
        key_store.record_usage(
            str(key["id"]),
            str(key["user_id"]),
            "chat",
            outcome,
            detail=f"conversation:{result.get('conversation_id', '')}",
            is_request=True,
        )
        result = {**result, "key_id": str(key["id"]), "key_name": key.get("name", "")}
    return result


@router.get("/models")
def assistant_models() -> dict[str, Any]:
    """Public slot check: which model is answering for Nexus right now."""
    return slot_info(settings.database_path)


@router.post("/message")
def assistant_message(
    payload: MessageIn,
    request: Request,
    response: Response,
    key_store: AssistantApiKeyStore = Depends(get_assistant_api_key_store),
) -> dict[str, Any]:
    path = settings.database_path
    raw_token = _bearer(request)
    if raw_token.startswith(KEY_PREFIX):
        key = _authenticate_key(request, key_store, scope="chat")
        account = _account_for(path, str(key["user_id"]))
        return _run_and_record(
            request=request,
            path=path,
            key_store=key_store,
            key=key,
            user_id=str(key["user_id"]),
            account=account,
            payload=payload,
            source="api",
            scopes=list(key.get("scopes") or []),
            is_owner=bool(account.get("is_admin")),
        )
    if raw_token:
        # A session token from the browser is a person, not an assistant key.
        # A wrong token is refused instead of falling back to the local owner.
        user = _human_from_session_token(request)
        if user is None:
            raise HTTPException(
                status_code=401, detail="Incorrect or revoked assistant API key or sign-in."
            )
    else:
        try:
            user = _resolve_human(request, response)
        except HTTPException:
            raise
    account = {
        "id": user.id,
        "display_name": user.display_name,
        "personality": user.personality,
        "timezone": user.timezone,
        "is_admin": bool(user.is_admin),
    }
    return _run_and_record(
        request=request,
        path=path,
        key_store=None,
        key=None,
        user_id=user.id,
        account=account,
        payload=payload,
        source="human",
        scopes=None,
        is_owner=bool(user.is_admin),
    )


@router.get("/conversations")
def list_assistant_conversations(
    store: AssistantStore = Depends(get_assistant_store),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    items = store.list_conversations(user.id)
    return {"items": items, "count": len(items)}


@router.get("/conversations/{conversation_id}")
def get_assistant_conversation(
    conversation_id: str,
    store: AssistantStore = Depends(get_assistant_store),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    conversation = store.get_conversation(conversation_id, user.id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return conversation


@router.post("/conversations/{conversation_id}/messages")
def send_assistant_message(
    conversation_id: str,
    payload: MessageIn,
    request: Request,
    store: AssistantStore = Depends(get_assistant_store),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    if store.get_conversation(conversation_id, user.id) is None:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    account = {
        "id": user.id,
        "display_name": user.display_name,
        "personality": user.personality,
        "timezone": user.timezone,
        "is_admin": bool(user.is_admin),
    }
    return _run_and_record(
        request=request,
        path=settings.database_path,
        key_store=None,
        key=None,
        user_id=user.id,
        account=account,
        payload=payload.model_copy(update={"conversation_id": conversation_id}),
        source="human",
        scopes=None,
        is_owner=bool(user.is_admin),
    )


@router.get("/settings")
def get_assistant_settings(
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    _require_owner(user)
    path = settings.database_path
    settings_out = read_assistant_settings(path)
    return {**slot_info(path), **settings_out}


@router.put("/settings")
def save_assistant_settings(
    payload: SettingsIn,
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    _require_owner(user)
    path = settings.database_path
    if payload.slot is not None and payload.slot.strip().lower() not in SLOT_VALUES:
        raise HTTPException(
            status_code=422,
            detail="Choose NexusRoute or local model for the assistant slot.",
        )
    try:
        write_assistant_settings(
            path,
            slot=payload.slot,
            local_model_path=payload.local_model_path,
            allow_member_keys=payload.allow_member_keys,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {**slot_info(path), **read_assistant_settings(path)}


def _can_manage_keys(path: str, user: AuthUser) -> bool:
    if user.is_admin:
        return True
    return bool(read_assistant_settings(path).get("allow_member_keys"))


@router.get("/keys")
def list_assistant_keys(
    key_store: AssistantApiKeyStore = Depends(get_assistant_api_key_store),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    path = settings.database_path
    if not _can_manage_keys(path, user):
        raise HTTPException(
            status_code=403,
            detail="Only the owner can manage API keys unless the owner allows members.",
        )
    items = key_store.list_keys(user.id, include_all=bool(user.is_admin))
    return {
        "items": items,
        "count": len(items),
        "all": bool(user.is_admin),
        "allow_member_keys": bool(read_assistant_settings(path).get("allow_member_keys")),
    }


@router.post("/keys", status_code=201)
def create_assistant_key(
    payload: KeyCreateIn,
    key_store: AssistantApiKeyStore = Depends(get_assistant_api_key_store),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    path = settings.database_path
    if not _can_manage_keys(path, user):
        raise HTTPException(
            status_code=403,
            detail="Members cannot create API keys unless the owner allows it in settings.",
        )
    clean_scopes = [str(scope).strip().lower() for scope in payload.scopes if str(scope).strip()]
    if not clean_scopes:
        raise HTTPException(status_code=422, detail="Choose at least one scope for this key.")
    unknown = [scope for scope in clean_scopes if scope not in VALID_SCOPES]
    if unknown:
        raise HTTPException(
            status_code=422,
            detail="Use these scopes only: " + ", ".join(VALID_SCOPES) + ".",
        )
    try:
        item = key_store.create(
            user.id,
            payload.name,
            scopes=clean_scopes,
            requests_per_minute=payload.requests_per_minute,
            requests_per_day=payload.requests_per_day,
        )
    except ApiKeyError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {**item, "account_label": user.display_name}


def _revoke_key(
    key_id: str,
    key_store: AssistantApiKeyStore,
    user: AuthUser,
) -> dict[str, Any]:
    path = settings.database_path
    if not _can_manage_keys(path, user):
        raise HTTPException(
            status_code=403,
            detail="Members cannot manage API keys unless the owner allows it in settings.",
        )
    revoked = key_store.revoke(key_id, user.id, include_all=bool(user.is_admin))
    if revoked is None:
        raise HTTPException(status_code=404, detail="That API key is not saved.")
    return revoked


@router.post("/keys/{key_id}/revoke")
def revoke_assistant_key_post(
    key_id: str,
    key_store: AssistantApiKeyStore = Depends(get_assistant_api_key_store),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    return _revoke_key(key_id, key_store, user)


@router.delete("/keys/{key_id}")
def revoke_assistant_key_delete(
    key_id: str,
    key_store: AssistantApiKeyStore = Depends(get_assistant_api_key_store),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    return _revoke_key(key_id, key_store, user)


@router.get("/keys/{key_id}/usage")
def assistant_key_usage(
    key_id: str,
    key_store: AssistantApiKeyStore = Depends(get_assistant_api_key_store),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    path = settings.database_path
    if not _can_manage_keys(path, user):
        raise HTTPException(
            status_code=403,
            detail="Members cannot read API key usage unless the owner allows it in settings.",
        )
    usage = key_store.usage(key_id, user.id, include_all=bool(user.is_admin))
    if usage is None:
        raise HTTPException(status_code=404, detail="That API key is not saved.")
    return usage


__all__ = [
    "get_assistant_api_key_store",
    "get_assistant_store",
    "router",
]
