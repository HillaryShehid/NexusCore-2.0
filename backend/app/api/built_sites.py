"""Websites builder API and public published-site serving.

Building uses the same NexusRoute-backed ModelGateway as chat and email. A
provider failure is saved as a failed row, so the page shows an error card and
never a broken preview. Only the owner can read, edit, duplicate, delete or
publish a row. The public ``/s/{slug}`` response is sandboxed with CSP and sent
without an authentication requirement.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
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
    AUDIT_TEXT_LIMIT,
    BUILD_MAX_TOKENS,
    DEFAULT_VIBE,
    EMPTY_REPLY_MESSAGE,
    HTML_LIMIT,
    INSTRUCTION_LIMIT,
    INVALID_HTML_MESSAGE,
    NO_PROVIDER_MESSAGE,
    PRESET_LIMIT,
    PROMPT_LIMIT,
    PROVIDER_FAILURE_MESSAGE,
    SCREENSHOT_LIMIT,
    SECTION_LIMIT,
    SITE_REVIEW_RULES,
    TRUNCATED_REPLY_MESSAGE,
    VIBE_LIMIT,
    WEBSITE_BUILDING_RULES,
    award_bar_issues,
    build_prompt,
    clean_instruction,
    clean_preset,
    clean_prompt,
    clean_section,
    clean_vibe,
    extract_html,
    extract_title,
    fallback_title,
    format_audit,
    html_quick_audit,
    provider_details,
    provider_failure_message,
    review_prompt,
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
    vibe: str = DEFAULT_VIBE
    preset: str | None = None
    reviewed: bool = False
    review_changed: bool = False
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
    vibe: str | None = Field(default=None, max_length=VIBE_LIMIT)


class SiteEditIn(BaseModel):
    html: str = Field(min_length=1, max_length=HTML_LIMIT)


class SiteReviseIn(BaseModel):
    mode: Literal["different", "section", "followup"]
    section: str | None = Field(default=None, max_length=SECTION_LIMIT)
    instruction: str | None = Field(default=None, max_length=INSTRUCTION_LIMIT)


class SiteReviewIn(BaseModel):
    audit: dict[str, Any] | None = None
    screenshot: str | None = Field(default=None, max_length=SCREENSHOT_LIMIT)


class SiteReviewOut(BaseModel):
    site: BuiltSiteOut
    reviewed: bool
    changed: bool
    notes: list[str]
    issues: list[str]
    used_vision: bool


_DATA_IMAGE_PATTERN = re.compile(
    r"^data:image/(?:png|jpe?g|webp);base64,[A-Za-z0-9+/=\s]+$"
)


def _raise(exc: Exception) -> NoReturn:
    if isinstance(exc, LookupError):
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    raise HTTPException(status_code=422, detail=str(exc)) from exc


@dataclass(frozen=True)
class _AskResult:
    text: str | None
    provider: str
    model: str
    status_code: int
    error: str | None
    finish_reason: str | None = None
    reply_length: int = 0


def _ask_model(
    gateway: ModelGateway,
    prompt_text: str,
    *,
    context: str = WEBSITE_BUILDING_RULES,
    image: str | None = None,
) -> _AskResult:
    """Ask through NexusRoute for one complete HTML document."""
    try:
        reply = gateway.reply(
            [{"role": "user", "content": prompt_text}],
            context=context,
            image=image,
            skip_examples=True,
            max_tokens=BUILD_MAX_TOKENS,
        )
    except ProviderBusyError as exc:
        return _AskResult(None, "", "", 429, provider_failure_message(exc))
    except ProviderError as exc:
        return _AskResult(None, "", "", 502, provider_failure_message(exc))
    except Exception:  # noqa: BLE001 - provider faults become a visible error card
        logger.exception("Website builder model call failed.")
        return _AskResult(None, "", "", 502, PROVIDER_FAILURE_MESSAGE)

    provider, model = provider_details(reply)
    if bool(getattr(reply, "is_mock", False)) or getattr(reply, "source", None) == "mock":
        return _AskResult(None, provider, model, 503, NO_PROVIDER_MESSAGE)
    text = str(getattr(reply, "text", "") or "").strip()
    raw_reason = getattr(reply, "finish_reason", None)
    finish_reason = (
        raw_reason.strip()
        if isinstance(raw_reason, str) and raw_reason.strip()
        else None
    )
    if not text:
        error = (
            TRUNCATED_REPLY_MESSAGE
            if finish_reason == "length"
            else EMPTY_REPLY_MESSAGE
        )
        logger.warning(
            "Website builder reply was empty: provider=%s model=%s status=%s "
            "finish_reason=%s reply_len=0",
            provider or "-",
            model or "-",
            "502",
            finish_reason or "-",
        )
        return _AskResult(None, provider, model, 502, error, finish_reason, 0)
    return _AskResult(
        text, provider, model, 200, None, finish_reason, len(text)
    )


def _invalid_html_error(answer: _AskResult) -> str:
    if answer.finish_reason == "length":
        return TRUNCATED_REPLY_MESSAGE
    return INVALID_HTML_MESSAGE


def _log_incomplete_html(answer: _AskResult) -> None:
    logger.warning(
        "Website builder reply was not a complete HTML page: provider=%s model=%s "
        "finish_reason=%s reply_len=%d",
        answer.provider or "-",
        answer.model or "-",
        answer.finish_reason or "-",
        answer.reply_length,
    )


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
    vibe = clean_vibe(payload.vibe)
    if await request.is_disconnected():
        return Response(status_code=499)

    # The provider call is blocking; keep it off the event loop and check for a
    # cancelled request before saving a late result as a site.
    answer = await run_in_threadpool(
        _ask_model, gateway, build_prompt(prompt, preset, vibe)
    )
    if await request.is_disconnected():
        return Response(status_code=499)
    if answer.error is not None or answer.text is None:
        failed = store.create(
            prompt=prompt,
            title=fallback_title(prompt, preset),
            html="",
            model=answer.model,
            provider=answer.provider,
            vibe=vibe,
            preset=preset,
            status="failed",
            error=answer.error or EMPTY_REPLY_MESSAGE,
            user_id=user.id,
        )
        return BuiltSiteOut(**failed)

    html = extract_html(answer.text)
    if html is None:
        _log_incomplete_html(answer)
        failed = store.create(
            prompt=prompt,
            title=fallback_title(prompt, preset),
            html="",
            model=answer.model,
            provider=answer.provider,
            vibe=vibe,
            preset=preset,
            status="failed",
            error=_invalid_html_error(answer),
            user_id=user.id,
        )
        return BuiltSiteOut(**failed)

    site = store.create(
        prompt=prompt,
        title=extract_title(html, fallback_title(prompt, preset)),
        html=html,
        model=answer.model,
        provider=answer.provider,
        vibe=vibe,
        preset=preset,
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
            vibe=current.get("vibe"),
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    answer = _ask_model(gateway, prompt_text)
    if answer.error is not None or answer.text is None:
        raise HTTPException(
            status_code=answer.status_code, detail=answer.error or EMPTY_REPLY_MESSAGE
        )
    html = extract_html(answer.text)
    if html is None:
        _log_incomplete_html(answer)
        raise HTTPException(status_code=502, detail=_invalid_html_error(answer))
    try:
        updated = store.save_revision(
            site_id,
            user.id,
            html=html,
            provider=answer.provider,
            model=answer.model,
        )
    except (LookupError, ValueError) as exc:
        _raise(exc)
    return BuiltSiteOut(**updated)


def _validate_screenshot(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    if not _DATA_IMAGE_PATTERN.match(cleaned):
        raise HTTPException(
            status_code=422,
            detail="A review screenshot must be a PNG, JPEG or WebP data URL.",
        )
    return cleaned


def _audit_payload(audit: dict[str, Any] | None) -> dict[str, Any]:
    if not audit:
        return {}
    try:
        encoded = json.dumps(audit, ensure_ascii=False)
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail="The browser audit is not valid JSON.") from exc
    if len(encoded) > AUDIT_TEXT_LIMIT * 4:
        raise HTTPException(status_code=422, detail="The browser audit is too large.")
    return audit


def _review_issues(audit: dict[str, Any], static_issues: list[str]) -> list[str]:
    issues: list[str] = []
    # Static design-bar checks come first so an award-bar gap is never hidden
    # behind a long list of browser audit notes.
    for item in static_issues:
        text = " ".join(str(item).split())
        if text and text not in issues:
            issues.append(text[:240])
    raw = audit.get("issues") if isinstance(audit, dict) else None
    if isinstance(raw, list):
        for item in raw[:18]:
            text = " ".join(str(item).split())
            if text and text not in issues:
                issues.append(text[:240])
    return issues[:18]


@router.post("/{site_id}/review", response_model=SiteReviewOut)
def review_built_site(
    site_id: str,
    payload: SiteReviewIn,
    store: BuiltSiteStore = Depends(get_built_site_store),
    gateway: ModelGateway = Depends(get_gateway),
    user: AuthUser = Depends(get_current_user),
) -> SiteReviewOut:
    """Render-audit and screenshot self-review before the owner sees a build."""
    current = _owned(store, site_id, user.id)
    if current["status"] != "ready":
        raise HTTPException(
            status_code=409, detail="This build failed. Build the site again instead."
        )
    audit = _audit_payload(payload.audit)
    screenshot = _validate_screenshot(payload.screenshot)
    vibe = current.get("vibe") or DEFAULT_VIBE
    static_issues = html_quick_audit(current["html"])
    audit_text = format_audit(audit)
    issues = _review_issues(audit, static_issues)

    prompt_text = review_prompt(
        current["html"],
        current["prompt"],
        audit_text,
        vibe=vibe,
        static_issues=static_issues,
        has_image=bool(screenshot),
    )
    answer = _ask_model(
        gateway,
        prompt_text,
        context=SITE_REVIEW_RULES,
        image=screenshot,
    )
    html = (
        extract_html(answer.text)
        if answer.error is None and answer.text is not None
        else None
    )
    used_vision = bool(screenshot) and html is not None

    # Many free routes have no vision model, are busy, or cannot accept an
    # image. Keep the fix pass useful by falling back to the browser audit and
    # HTML whenever the image call fails or does not return a complete page.
    if screenshot and html is None:
        if answer.error is None and answer.text is not None:
            _log_incomplete_html(answer)
        prompt_text = review_prompt(
            current["html"],
            current["prompt"],
            audit_text,
            vibe=vibe,
            static_issues=static_issues,
            has_image=False,
        )
        answer = _ask_model(
            gateway,
            prompt_text,
            context=SITE_REVIEW_RULES,
        )
        html = (
            extract_html(answer.text)
            if answer.error is None and answer.text is not None
            else None
        )
        used_vision = False

    if answer.error is not None or answer.text is None:
        raise HTTPException(
            status_code=answer.status_code or 502,
            detail=answer.error or EMPTY_REPLY_MESSAGE,
        )
    if html is None:
        _log_incomplete_html(answer)
        raise HTTPException(status_code=502, detail=_invalid_html_error(answer))

    # Hold the award bar: a single review pass is not enough when the
    # returned document is still thin, flat, sharp, static or overlong. Give
    # the model one focused text-only rework pass, then measure the result.
    remaining = award_bar_issues(html)
    retried = False
    if remaining:
        retry_prompt = review_prompt(
            html,
            current["prompt"],
            audit_text,
            vibe=vibe,
            static_issues=remaining,
            has_image=False,
            second_pass=True,
        )
        retry = _ask_model(
            gateway,
            retry_prompt,
            context=SITE_REVIEW_RULES,
        )
        retry_html = (
            extract_html(retry.text)
            if retry.error is None and retry.text is not None
            else None
        )
        if retry_html is not None:
            html = retry_html
            answer = retry
            retried = True
        else:
            logger.warning(
                "Award-bar rework pass did not return complete HTML: provider=%s model=%s status=%s",
                retry.provider or "-",
                retry.model or "-",
                retry.status_code,
            )
    final_static = html_quick_audit(html)
    remaining = award_bar_issues(html)
    if retried:
        for item in final_static:
            text = " ".join(str(item).split())
            if text and text not in issues:
                issues.append(text[:240])
        issues = issues[:18]

    changed = html.strip() != current["html"].strip()
    if changed:
        try:
            updated = store.save_revision(
                site_id,
                user.id,
                html=html,
                provider=answer.provider,
                model=answer.model,
            )
            updated = store.mark_reviewed(site_id, user.id, changed=True)
        except (LookupError, ValueError) as exc:
            _raise(exc)
        notes = [
            "Looked at the 1440px and 390px screenshots and polished the site."
            if used_vision
            else "Applied fixes from the browser audit and design review."
        ]
    else:
        updated = store.mark_reviewed(site_id, user.id, changed=False)
        notes = [
            "Reviewed the 1440px and 390px screenshots; no layout fixes were needed."
            if used_vision
            else "Reviewed with the browser audit; no layout fixes were needed."
        ]
    if retried:
        notes.append("Ran a second award-bar pass to strengthen a thin or flat result.")
    if remaining:
        notes.append(
            f"{len(remaining)} design-bar check(s) still remain; run Check again or ask for changes."
        )
    return SiteReviewOut(
        site=BuiltSiteOut(**updated),
        reviewed=True,
        changed=changed,
        notes=notes,
        issues=issues,
        used_vision=used_vision,
    )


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
