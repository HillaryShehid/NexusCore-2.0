"""Websites builder API and public published-site serving.

Building uses the same NexusRoute-backed ModelGateway as chat and email. A
provider failure is saved as a failed row, so the page shows an error card and
never a broken preview. Only the owner can read, edit, duplicate, delete or
publish a row. The public ``/s/{slug}`` response is sandboxed with CSP and sent
without an authentication requirement.
"""

from __future__ import annotations

import logging
from functools import lru_cache
from typing import Any, Literal, NoReturn

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from app.api.auth import AuthUser, get_current_user
from app.api.chat import get_gateway
from app.core.config import settings
from app.services.built_site_store import BuiltSiteStore
from app.services.model_gateway import (
    ModelGateway,
    ProviderBusyError,
    ProviderError,
)
from app.services.site_builder import (
    EMPTY_REPLY_MESSAGE,
    HTML_LIMIT,
    INSTRUCTION_LIMIT,
    INVALID_HTML_MESSAGE,
    NO_PROVIDER_MESSAGE,
    PRESET_LIMIT,
    PROMPT_LIMIT,
    PROVIDER_FAILURE_MESSAGE,
    SECTION_LIMIT,
    WEBSITE_BUILDING_RULES,
    build_prompt,
    clean_prompt,
    clean_instruction,
    clean_preset,
    clean_section,
    extract_html,
    extract_title,
    fallback_title,
    provider_details,
    provider_failure_message,
    revise_prompt,
)

logger = logging.getLogger(__name__)

SITE_CSP = (
    "sandbox allow-scripts; "
    "default-src 'none'; "
    "style-src 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src https://fonts.gstatic.com data:; "
    "img-src data: blob: https:; "
    "media-src data: blob: https:; "
    "script-src 'unsafe-inline' https://cdn.jsdelivr.net https://unpkg.com "
    "https://cdnjs.cloudflare.com; "
    "connect-src 'none'; object-src 'none'; frame-src 'none'; "
    "base-uri 'none'; form-action 'none'"
)

SITE_SECURITY_HEADERS = {
    "Content-Security-Policy": SITE_CSP,
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Cache-Control": "no-store",
}


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(
    prefix="/built-sites",
    tags=["built-sites"],
    dependencies=[Depends(_no_store)],
)
public_router = APIRouter(tags=["built-sites-public"])


@lru_cache(maxsize=4)
def _store_for(path: str) -> BuiltSiteStore:
    return BuiltSiteStore(path)


def get_built_site_store() -> BuiltSiteStore:
    return _store_for(settings.database_path)


class BuiltSiteSummaryOut(BaseModel):
    id: str
    title: str
    prompt: str
    status: Literal["ready", "failed"]
    error: str | None = None
    model: str
    provider: str
    published: bool
    slug: str | None = None
    published_at: str | None = None
    created_at: str
    updated_at: str


class BuiltSiteOut(BuiltSiteSummaryOut):
    html: str


class BuildSiteIn(BaseModel):
    prompt: str = Field(min_length=1, max_length=PROMPT_LIMIT)
    preset: str | None = Field(default=None, max_length=PRESET_LIMIT)


class SiteEditIn(BaseModel):
    html: str = Field(min_length=1, max_length=HTML_LIMIT)


class SiteReviseIn(BaseModel):
    mode: Literal["different", "section", "followup"]
    section: str | None = Field(default=None, max_length=SECTION_LIMIT)
    instruction: str | None = Field(default=None, max_length=INSTRUCTION_LIMIT)


def _raise(exc: Exception) -> NoReturn:
    if isinstance(exc, LookupError):
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    raise HTTPException(status_code=422, detail=str(exc)) from exc


def _ask_model(
    gateway: ModelGateway, prompt_text: str
) -> tuple[str | None, str, str, int, str | None]:
    """Ask through NexusRoute and return (text, provider, model, status, error)."""
    try:
        reply = gateway.reply(
            [{"role": "user", "content": prompt_text}],
            context=WEBSITE_BUILDING_RULES,
            skip_examples=True,
        )
    except ProviderBusyError as exc:
        return None, "", "", 429, provider_failure_message(exc)
    except ProviderError as exc:
        return None, "", "", 502, provider_failure_message(exc)
    except Exception:  # noqa: BLE001 - provider faults become a visible error card
        logger.exception("Website builder model call failed.")
        return None, "", "", 502, PROVIDER_FAILURE_MESSAGE

    provider, model = provider_details(reply)
    if bool(getattr(reply, "is_mock", False)) or getattr(reply, "source", None) == "mock":
        return None, provider, model, 503, NO_PROVIDER_MESSAGE
    text = str(getattr(reply, "text", "") or "").strip()
    if not text:
        return None, provider, model, 502, EMPTY_REPLY_MESSAGE
    return text, provider, model, 200, None


def _owned(store: BuiltSiteStore, site_id: str, user_id: str) -> dict[str, Any]:
    site = store.get(site_id, user_id)
    if site is None:
        raise HTTPException(status_code=404, detail="That site is not in your account.")
    return site


@router.get("", response_model=list[BuiltSiteSummaryOut])
def list_built_sites(
    store: BuiltSiteStore = Depends(get_built_site_store),
    user: AuthUser = Depends(get_current_user),
) -> list[BuiltSiteSummaryOut]:
    return [BuiltSiteSummaryOut(**row) for row in store.list(user.id)]


@router.post("", response_model=BuiltSiteOut, status_code=201)
async def build_site(
    payload: BuildSiteIn,
    request: Request,
    store: BuiltSiteStore = Depends(get_built_site_store),
    gateway: ModelGateway = Depends(get_gateway),
    user: AuthUser = Depends(get_current_user),
) -> BuiltSiteOut | Response:
    try:
        prompt = clean_prompt(payload.prompt)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    preset = clean_preset(payload.preset)
    if await request.is_disconnected():
        return Response(status_code=499)

    # The provider call is blocking; keep it off the event loop and check for a
    # cancelled request before saving a late result as a site.
    text, provider, model, _status_code, failure = await run_in_threadpool(
        _ask_model, gateway, build_prompt(prompt, preset)
    )
    if await request.is_disconnected():
        return Response(status_code=499)
    if failure is not None or text is None:
        failed = store.create(
            prompt=prompt,
            title=fallback_title(prompt, preset),
            html="",
            model=model,
            provider=provider,
            status="failed",
            error=failure or EMPTY_REPLY_MESSAGE,
            user_id=user.id,
        )
        return BuiltSiteOut(**failed)

    html = extract_html(text)
    if html is None:
        failed = store.create(
            prompt=prompt,
            title=fallback_title(prompt, preset),
            html="",
            model=model,
            provider=provider,
            status="failed",
            error=INVALID_HTML_MESSAGE,
            user_id=user.id,
        )
        return BuiltSiteOut(**failed)

    site = store.create(
        prompt=prompt,
        title=extract_title(html, fallback_title(prompt, preset)),
        html=html,
        model=model,
        provider=provider,
        status="ready",
        user_id=user.id,
    )
    return BuiltSiteOut(**site)


@router.get("/{site_id}", response_model=BuiltSiteOut)
def get_built_site(
    site_id: str,
    store: BuiltSiteStore = Depends(get_built_site_store),
    user: AuthUser = Depends(get_current_user),
) -> BuiltSiteOut:
    return BuiltSiteOut(**_owned(store, site_id, user.id))


@router.patch("/{site_id}", response_model=BuiltSiteOut)
def save_built_site(
    site_id: str,
    payload: SiteEditIn,
    store: BuiltSiteStore = Depends(get_built_site_store),
    user: AuthUser = Depends(get_current_user),
) -> BuiltSiteOut:
    try:
        site = store.save_html(site_id, user.id, payload.html)
    except (LookupError, ValueError) as exc:
        _raise(exc)
    return BuiltSiteOut(**site)


@router.post("/{site_id}/revise", response_model=BuiltSiteOut)
def revise_built_site(
    site_id: str,
    payload: SiteReviseIn,
    store: BuiltSiteStore = Depends(get_built_site_store),
    gateway: ModelGateway = Depends(get_gateway),
    user: AuthUser = Depends(get_current_user),
) -> BuiltSiteOut:
    current = _owned(store, site_id, user.id)
    if current["status"] != "ready":
        raise HTTPException(
            status_code=409, detail="This build failed. Build the site again instead."
        )
    section = clean_section(payload.section)
    if payload.mode == "section" and section is None:
        raise HTTPException(status_code=422, detail="Choose a section to regenerate.")
    try:
        prompt_text = revise_prompt(
            current["html"],
            current["prompt"],
            mode=payload.mode,
            section=section,
            instruction=payload.instruction,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    text, provider, model, status_code, failure = _ask_model(gateway, prompt_text)
    if failure is not None or text is None:
        raise HTTPException(
            status_code=status_code, detail=failure or EMPTY_REPLY_MESSAGE
        )
    html = extract_html(text)
    if html is None:
        raise HTTPException(status_code=502, detail=INVALID_HTML_MESSAGE)
    try:
        updated = store.save_revision(
            site_id,
            user.id,
            html=html,
            provider=provider,
            model=model,
        )
    except (LookupError, ValueError) as exc:
        _raise(exc)
    return BuiltSiteOut(**updated)


@router.post("/{site_id}/duplicate", response_model=BuiltSiteOut, status_code=201)
def duplicate_built_site(
    site_id: str,
    store: BuiltSiteStore = Depends(get_built_site_store),
    user: AuthUser = Depends(get_current_user),
) -> BuiltSiteOut:
    try:
        copy = store.duplicate(site_id, user.id)
    except (LookupError, ValueError) as exc:
        _raise(exc)
    return BuiltSiteOut(**copy)


@router.delete("/{site_id}", status_code=204)
def delete_built_site(
    site_id: str,
    store: BuiltSiteStore = Depends(get_built_site_store),
    user: AuthUser = Depends(get_current_user),
) -> None:
    if not store.delete(site_id, user.id):
        raise HTTPException(status_code=404, detail="That site is not in your account.")


@router.post("/{site_id}/publish", response_model=BuiltSiteOut)
def publish_built_site(
    site_id: str,
    store: BuiltSiteStore = Depends(get_built_site_store),
    user: AuthUser = Depends(get_current_user),
) -> BuiltSiteOut:
    current = _owned(store, site_id, user.id)
    if current["status"] != "ready":
        raise HTTPException(
            status_code=409, detail="Only a finished site can be published."
        )
    try:
        site = store.publish(site_id, user.id)
    except (LookupError, ValueError) as exc:
        _raise(exc)
    return BuiltSiteOut(**site)


@router.post("/{site_id}/unpublish", response_model=BuiltSiteOut)
def unpublish_built_site(
    site_id: str,
    store: BuiltSiteStore = Depends(get_built_site_store),
    user: AuthUser = Depends(get_current_user),
) -> BuiltSiteOut:
    try:
        site = store.unpublish(site_id, user.id)
    except (LookupError, ValueError) as exc:
        _raise(exc)
    return BuiltSiteOut(**site)


@public_router.get("/s/{slug}", response_class=HTMLResponse)
def serve_built_site(
    slug: str,
    store: BuiltSiteStore = Depends(get_built_site_store),
) -> HTMLResponse:
    """Serve a published site from the database with a sandboxed CSP."""
    site = store.get_public(slug)
    if site is None:
        raise HTTPException(status_code=404, detail="That site is not published.")
    return HTMLResponse(content=site["html"], headers=SITE_SECURITY_HEADERS)
