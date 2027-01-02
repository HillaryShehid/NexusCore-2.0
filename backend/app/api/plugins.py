"""Plugins API and the Twilio SMS webhook for the phone bot."""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
from xml.sax.saxutils import escape

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response as RawResponse
from pydantic import BaseModel, Field

from app.api.auth import AuthUser, get_current_user
from app.api.chat import get_gateway
from app.core.config import settings
from app.services.phone_bot import PHONE_BOT_LIMITS, PhoneBotStore, handle_incoming_sms
from app.services.plugins import PluginStore
from app.services import sms_provider

plugins_router = APIRouter(prefix="/plugins", tags=["plugins"])
phone_router = APIRouter(prefix="/phone-bot", tags=["phone-bot"])


def _database_path(request: Request) -> str:
    return str(
        getattr(request.app.state, "database_path", None) or settings.database_path
    )


class ToggleIn(BaseModel):
    enabled: bool


class PhoneLinkIn(BaseModel):
    phone_number: str = Field(min_length=7, max_length=40)


@plugins_router.get("")
def list_plugins(
    request: Request,
    response: Response,
    user: AuthUser = Depends(get_current_user),
) -> dict:
    response.headers["Cache-Control"] = "no-store"
    items = PluginStore(_database_path(request)).list_plugins(user.id)
    return {"items": items, "count": len(items)}


@plugins_router.patch("/{plugin_id}")
def toggle_plugin(
    plugin_id: str,
    payload: ToggleIn,
    request: Request,
    response: Response,
    user: AuthUser = Depends(get_current_user),
) -> dict:
    response.headers["Cache-Control"] = "no-store"
    store = PluginStore(_database_path(request))
    try:
        return store.set_enabled(user.id, plugin_id, bool(payload.enabled))
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _phone_status(request: Request, user_id: str) -> dict:
    path = _database_path(request)
    link = PhoneBotStore(path).get_link(user_id)
    sms = sms_provider.provider_state()
    base = str(request.base_url).rstrip("/")
    return {
        "linked_number": (link or {}).get("phone_number") or "",
        "conversation_id": (link or {}).get("conversation_id") or "",
        "plugin_enabled": PluginStore(path).is_enabled(user_id, "phone_bot"),
        "sms": sms,
        "webhook_url": f"{base}/api/phone-bot/sms",
        "cloud_only": True,
        "limits": PHONE_BOT_LIMITS,
    }


def _twiml(message: str = "") -> RawResponse:
    body = f"<Response><Message>{escape(message)}</Message></Response>" if message else "<Response></Response>"
    return RawResponse(
        content=f'<?xml version="1.0" encoding="UTF-8"?>{body}',
        media_type="application/xml",
        headers={"Cache-Control": "no-store"},
    )


@phone_router.get("/status")
def get_phone_bot_status(
    request: Request,
    response: Response,
    user: AuthUser = Depends(get_current_user),
) -> dict:
    response.headers["Cache-Control"] = "no-store"
    return _phone_status(request, user.id)


@phone_router.put("/link")
def link_phone_number(
    payload: PhoneLinkIn,
    request: Request,
    response: Response,
    user: AuthUser = Depends(get_current_user),
) -> dict:
    response.headers["Cache-Control"] = "no-store"
    try:
        PhoneBotStore(_database_path(request)).link(user.id, payload.phone_number)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _phone_status(request, user.id)


@phone_router.delete("/link")
def unlink_phone_number(
    request: Request,
    response: Response,
    user: AuthUser = Depends(get_current_user),
) -> dict:
    response.headers["Cache-Control"] = "no-store"
    PhoneBotStore(_database_path(request)).unlink(user.id)
    return _phone_status(request, user.id)


def _valid_twilio_signature(request: Request, form: dict[str, str]) -> bool:
    from app.core.security import verify_twilio_request

    token = (os.environ.get("TWILIO_AUTH_TOKEN") or "").strip()
    if not token:
        return False
    return verify_twilio_request(request, form, token)


def _webhook_gateway(request: Request, from_number: str):
    """Build a model gateway for the linked account without a browser session."""
    path = _database_path(request)
    link = PhoneBotStore(path).user_for_number(from_number)
    if link is None:
        return None
    # Tests override get_gateway with a fake; keep that seam for webhook tests.
    override = request.app.dependency_overrides.get(get_gateway)
    if override is not None:
        return override()
    from app.api.auth import AuthUser
    from app.core.config import load_gateway_settings
    from app.services.auth_store import UserStore
    from app.services.best_self import chat_system_prompt_for
    from app.services.clock import clock_context, now_utc, resolve_timezone
    from app.services.model_gateway import ModelGateway
    from app.services.nexus_router import pool_for_user_id
    from app.db import LOCAL_USER_ID

    user = UserStore(path).get_user(str(link["user_id"]))
    if user is None:
        return None
    account = AuthUser(
        id=user.id,
        email=user.email,
        display_name=user.display_name,
        personality=user.personality,
        is_admin=bool(user.is_admin),
        timezone=user.timezone or "America/Toronto",
    )
    config = load_gateway_settings()
    local_owner = user.id == LOCAL_USER_ID and not request.app.state.auth_required
    zone = resolve_timezone(account.timezone)
    return ModelGateway(
        base_url=config.base_url,
        api_key=config.api_key if local_owner else "",
        model=config.model,
        timeout_seconds=config.timeout_seconds,
        system_prompt=chat_system_prompt_for(path, account, personality=account.personality),
        key_router=pool_for_user_id(request.app, user.id),
        clock_context=clock_context(now_utc(), zone),
    )


@phone_router.post("/sms")
async def incoming_sms(
    request: Request,
) -> RawResponse:
    """Twilio SMS webhook. Replies use the linked account's real memory."""
    form: dict[str, str] = {}
    content_type = (request.headers.get("content-type") or "").lower()
    if "application/json" in content_type:
        data = await request.json()
        form = {str(key): str(value) for key, value in (data or {}).items()}
    else:
        raw = (await request.body()).decode("utf-8", "replace")
        try:
            parsed = await request.form()
            form = {str(key): str(value) for key, value in parsed.items()}
        except Exception:
            form = {}
        if not form and raw:
            from urllib.parse import parse_qs

            form = {key: values[0] for key, values in parse_qs(raw).items() if values}
    if not (os.environ.get("TWILIO_AUTH_TOKEN") or "").strip():
        raise HTTPException(
            status_code=503,
            detail="Twilio SMS webhook is disabled. Set TWILIO_AUTH_TOKEN on the server to enable it.",
        )
    if not _valid_twilio_signature(request, form):
        raise HTTPException(status_code=403, detail="Invalid Twilio signature.")
    from_number = form.get("From") or form.get("from") or ""
    body = form.get("Body") or form.get("body") or ""
    if not from_number:
        return _twiml()
    def answer() -> dict:
        gateway = _webhook_gateway(request, from_number)
        return handle_incoming_sms(
            _database_path(request), from_number, body, gateway=gateway
        )

    result = await run_in_threadpool(answer)
    if not result.get("handled"):
        return _twiml()
    return _twiml(str(result.get("reply") or ""))
