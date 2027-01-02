"""Websites builder API and public published-site serving.

Building uses the same NexusRoute-backed ModelGateway as chat and email. A
provider failure is saved as a failed row, so the page shows an error card and
never a broken preview. Only the owner can read, edit, duplicate, delete or
publish a row. The public ``/s/{slug}`` response is sandboxed with CSP and sent
without an authentication requirement.
"""

from __future__ import annotations

import html as html_lib
import json
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal, NoReturn
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from app.api.auth import AuthUser, get_current_user
from app.api.chat import get_gateway
from app.core.config import settings
from app.services import cloudflare_service, image_generation
from app.services.built_site_store import BuiltSiteStore
from app.services.image_generation import ImageGenerationError
from app.services.image_store import ImageStore
from app.services.long_jobs import INLINE_LEASE_SECONDS, LongJobStore
from app.services.run_log import RunLogStore
from app.services.money_guard import (
    CUSTOM_DOMAIN_CENTS,
    SITE_DEPLOY_CENTS,
    MoneyGuard,
    cost_guard_detail,
    public_cost,
)
from app.services.launch_checklist import (
    enforce_launch_checklist,
    evaluate_build,
    fix_safe_gaps,
)
from app.services.business_foundation_store import BusinessFoundationStore
from app.services.cloudflare_service import (
    CloudflareError,
    CloudflareNotConfiguredError,
)
from app.services.model_gateway import (
    ModelGateway,
    ProviderBusyError,
    ProviderError,
)
from app.services.sale_watch import (
    check_site_watches,
    clean_watch_name,
    clean_watch_url,
)
from app.services.site_guide import (
    evaluate_guide,
    guide_failure_message,
    guide_repair_prompt,
)
from app.services.design_skill import run_screenshot_fix_loop
from app.services.design_taste import check_design_taste, taste_fix_prompt
from app.services.plugins import ensure_plugin_enabled
from app.services.site_review import (
    SiteLessonStore,
    resolve_customer,
    site_type_for,
)
from app.services.site_builder import (
    APP_BUILDING_RULES,
    APP_REVIEW_RULES,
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
    clean_kind,
    clean_preset,
    clean_prompt,
    clean_section,
    clean_vibe,
    detect_kind,
    extract_html,
    extract_title,
    fallback_title,
    format_audit,
    html_quick_audit,
    provider_details,
    provider_failure_message,
    review_prompt,
    revise_prompt,
    sanitize_site_html,
    strip_test_emails_from_text,
)

logger = logging.getLogger(__name__)


def _record_built_site_run(path: str | Path, user_id: str, job_id: str) -> None:
    """Write one short run record for an inline Builder build."""
    try:
        job = LongJobStore(path).get_job(job_id, user_id)
        RunLogStore(path).record_job_run(user_id, job)
    except Exception:  # noqa: BLE001 - a run log error must not undo a build
        logger.exception("Could not record the run log row for job %s", job_id)

MAX_SITE_IMAGES = 6
MAX_AUTO_IMAGE_SLOTS = 4
IMAGE_SECTION_ALIASES = {
    "hero": "hero",
    "home": "hero",
    "story": "story",
    "about": "about",
    "menu": "menu",
    "dishes": "dishes",
    "food": "dishes",
    "catering": "catering",
    "gallery": "gallery",
    "contact": "contact",
    "general": "general",
}
IMAGE_SECTION_GUIDANCE = {
    "hero": "Wide editorial hero photograph for the business, showing its signature product or place in warm natural light",
    "story": "Warm editorial photograph for the story section, showing the people, craft or workspace behind the business",
    "about": "Warm editorial photograph for the about section, showing the business's craft, team or interior",
    "menu": "Appetising editorial food or product photograph for the menu section, arranged on a simple surface in warm natural light",
    "dishes": "Appetising editorial food or product photograph for the dishes section, arranged on a simple surface in warm natural light",
    "catering": "Warm editorial photograph of a generous catering spread on a wooden table, natural light, inviting and uncluttered",
    "gallery": "Editorial gallery photograph of the business's work, products or space in warm natural light",
    "contact": "Warm editorial photograph of the storefront or welcoming interior of the business",
    "general": "Warm editorial photograph that fits this business, natural light, uncluttered",
}
_IMAGE_SLOT_PATTERN = re.compile(
    r"<(figure|div)\b[^>]*\bdata-site-image\b[^>]*>\s*</\1\s*>",
    re.IGNORECASE | re.DOTALL,
)
_ATTR_PATTERN = re.compile(r'([a-zA-Z0-9_-]+)\s*=\s*"([^"]*)"')
_SECTION_PATTERN = re.compile(
    r'<section\b[^>]*>.*?</section\s*>', re.IGNORECASE | re.DOTALL
)
_PHOTO_FIGURE_PATTERN = re.compile(
    r'<figure\b[^>]*class\s*=\s*"[^"]*site-photo[^"]*"[^>]*>.*?</figure\s*>',
    re.IGNORECASE | re.DOTALL,
)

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
    kind: str = "site"
    vibe: str = DEFAULT_VIBE
    preset: str | None = None
    reviewed: bool = False
    review_changed: bool = False
    published: bool
    slug: str | None = None
    published_at: str | None = None
    publish_provider: str = ""
    worker_name: str = ""
    worker_url: str = ""
    publish_status: str = ""
    publish_error: str | None = None
    last_published_at: str | None = None
    custom_domain: str = ""
    domain_status: str = ""
    domain_zone_id: str = ""
    domain_zone_name: str = ""
    domain_worker_domain_id: str = ""
    domain_error: str | None = None
    domain_checked_at: str | None = None
    domain_connected_at: str | None = None
    domain_dns_records: list[dict[str, Any]] = Field(default_factory=list)
    watch_count: int = 0
    sale_watch_last_checked_at: str | None = None
    sale_watch_error: str | None = None
    sale_watch_last_note: str = ""
    sale_watch_last_changed_at: str | None = None
    draft: bool = False
    source_quote_id: str | None = None
    source_lead_id: str | None = None
    source_thread_id: str | None = None
    launch_ready: bool = False
    launch_ready_at: str | None = None
    owner_approved: bool = False
    owner_approved_at: str | None = None
    checklist_checked_at: str | None = None
    checklist_required_failed: int = 0
    checklist_recommended_failed: int = 0
    design_taste: dict[str, Any] | None = None
    created_at: str
    updated_at: str


class LaunchChecklistPointOut(BaseModel):
    id: int
    title: str
    why: str
    must_contain: str
    severity: Literal["required", "recommended"]
    passed: bool
    reason: str
    auto_fixable: bool = False


class LaunchChecklistOut(BaseModel):
    points: list[LaunchChecklistPointOut]
    total: int
    passed: bool
    launch_ready: bool
    required_failed: list[int] = Field(default_factory=list)
    recommended_failed: list[int] = Field(default_factory=list)
    required_total: int = 0
    recommended_total: int = 0
    auto_fixable_ids: list[int] = Field(default_factory=list)
    checked_at: str | None = None


class SiteChecklistFixOut(BaseModel):
    site: "BuiltSiteOut"
    checklist: LaunchChecklistOut
    fixed_ids: list[int] = Field(default_factory=list)
    remaining_required: list[int] = Field(default_factory=list)
    remaining_recommended: list[int] = Field(default_factory=list)
    risky_gaps: list[int] = Field(default_factory=list)


class SiteWatchOut(BaseModel):
    id: str
    site_id: str
    name: str
    url: str
    price_cents: int | None = None
    currency: str = ""
    price_text: str = ""
    on_sale: bool = False
    source: str = ""
    last_checked_at: str | None = None
    last_error: str | None = None
    created_at: str
    updated_at: str


class SiteWatchChangeOut(BaseModel):
    id: int
    site_id: str
    watch_id: str
    product_name: str
    url: str
    change_type: str
    old_price_cents: int | None = None
    new_price_cents: int | None = None
    old_price_text: str = ""
    new_price_text: str = ""
    old_on_sale: bool = False
    new_on_sale: bool = False
    note: str
    status: str
    error: str | None = None
    created_at: str


class CostApprovalIn(BaseModel):
    approve_cost: bool = False


class SiteLockOut(BaseModel):
    active: bool = True
    kind: str = "revise"
    actor: str = "You"
    started_at: str | None = None
    expires_at: str | None = None


class SitePendingEditOut(BaseModel):
    html: str
    saved_at: str | None = None
    actor: str = "You"


class SiteMergeItemOut(BaseModel):
    block_id: str
    label: str = ""
    reason: str = ""
    text: str = ""


class SiteMergeConflictOut(BaseModel):
    block_id: str
    label: str = ""
    hand: str = ""
    generated: str = ""
    chosen: Literal["hand", "generated"] = "hand"


class SiteMergeOut(BaseModel):
    kind: str = "revise"
    actor: str = "You"
    created_at: str | None = None
    merged: list[SiteMergeItemOut] = Field(default_factory=list)
    conflicts: list[SiteMergeConflictOut] = Field(default_factory=list)
    note: str = ""


class SiteConflictChoiceIn(BaseModel):
    block_id: str = Field(min_length=1, max_length=80)
    choice: Literal["hand", "generated"] = "hand"


class BuiltSiteOut(BuiltSiteSummaryOut):
    html: str
    checklist: LaunchChecklistOut | None = None
    watches: list[SiteWatchOut] = Field(default_factory=list)
    watch_changes: list[SiteWatchChangeOut] = Field(default_factory=list)
    cost: dict[str, Any] | None = None
    lock: SiteLockOut | None = None
    pending_edit: SitePendingEditOut | None = None
    merge: SiteMergeOut | None = None


class SiteWatchIn(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    url: str = Field(min_length=1, max_length=2048)


class SiteWatchCheckOut(BaseModel):
    site: BuiltSiteOut
    checked: int
    changed: int
    applied: int
    failed: int
    errors: list[str] = Field(default_factory=list)
    message: str


class BuildSiteIn(BaseModel):
    prompt: str = Field(min_length=1, max_length=PROMPT_LIMIT)
    kind: str | None = Field(default=None, max_length=20)
    preset: str | None = Field(default=None, max_length=PRESET_LIMIT)
    vibe: str | None = Field(default=None, max_length=VIBE_LIMIT)
    source_quote_id: str | None = Field(default=None, max_length=64)
    source_lead_id: str | None = Field(default=None, max_length=64)
    source_thread_id: str | None = Field(default=None, max_length=500)
    model: str | None = Field(default=None, max_length=160)


class SiteEditIn(BaseModel):
    html: str = Field(min_length=1, max_length=HTML_LIMIT)


class SiteWorkerNameIn(BaseModel):
    worker_name: str = Field(min_length=1, max_length=80)


class SiteDomainIn(BaseModel):
    domain: str = Field(min_length=3, max_length=253)
    approve_cost: bool = False


class DnsRecordOut(BaseModel):
    type: str
    name: str
    target: str
    proxied: bool | None = None
    note: str = ""


class SiteDomainOut(BaseModel):
    site_id: str
    domain: str | None = None
    status: Literal["none", "pending_dns", "live", "failed", "unpublished"] = "none"
    connected: bool = False
    live_url: str | None = None
    worker_url: str | None = None
    zone_in_account: bool = False
    dns_records: list[DnsRecordOut] = Field(default_factory=list)
    nameservers: list[str] = Field(default_factory=list)
    instructions: str | None = None
    customer_message: str | None = None
    message: str | None = None
    error: str | None = None
    checked_at: str | None = None
    cost: dict[str, Any] | None = None


class SiteReviseIn(BaseModel):
    mode: Literal["different", "section", "followup"]
    section: str | None = Field(default=None, max_length=SECTION_LIMIT)
    instruction: str | None = Field(default=None, max_length=INSTRUCTION_LIMIT)
    model: str | None = Field(default=None, max_length=160)


class SiteReviewIn(BaseModel):
    audit: dict[str, Any] | None = None
    screenshot: str | None = Field(default=None, max_length=SCREENSHOT_LIMIT)
    model: str | None = Field(default=None, max_length=160)


class SiteReviewOut(BaseModel):
    site: BuiltSiteOut
    reviewed: bool
    changed: bool
    notes: list[str]
    issues: list[str]
    used_vision: bool
    design_taste: dict[str, Any] = Field(default_factory=dict)


class SiteImageIn(BaseModel):
    section: str = Field(default="hero", max_length=40)
    prompt: str | None = Field(default=None, max_length=500)
    alt: str | None = Field(default=None, max_length=200)
    width: int = Field(default=1024, ge=256, le=1536)
    height: int = Field(default=768, ge=256, le=1536)
    style: str | None = Field(default=None, max_length=160)
    seed: int | None = None
    insert: bool = True


class SiteImageAssetOut(BaseModel):
    id: str
    url: str
    alt: str
    section: str
    prompt: str
    width: int
    height: int
    size_bytes: int
    provider: str
    mime_type: str


class SiteImageOut(BaseModel):
    asset: SiteImageAssetOut
    site: BuiltSiteOut
    inserted: bool
    count: int
    limit: int = MAX_SITE_IMAGES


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
    requested_model: str | None = None,
) -> _AskResult:
    """Ask through NexusRoute for one complete HTML document."""
    try:
        kwargs: dict[str, Any] = {
            "context": context,
            "image": image,
            "skip_examples": True,
            "max_tokens": BUILD_MAX_TOKENS,
        }
        if requested_model:
            kwargs["requested_model"] = requested_model
        reply = gateway.reply(
            [{"role": "user", "content": prompt_text}],
            **kwargs,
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


def _repair_site_for_guide(
    gateway: ModelGateway,
    html: str,
    prompt: str,
    missing: list[str],
    *,
    requested_model: str | None = None,
    vibe: str | None = None,
    mode: str = "build",
    instruction: str | None = None,
    section: str | None = None,
) -> tuple[str | None, _AskResult]:
    """Ask the Builder to fix every missing live 3D guide item."""
    prompt_text = guide_repair_prompt(
        html,
        prompt,
        missing,
        mode=mode,
        instruction=instruction,
        section=section,
        vibe=vibe,
    )
    answer = _ask_model(
        gateway,
        prompt_text,
        context=WEBSITE_BUILDING_RULES,
        requested_model=requested_model,
    )
    if answer.error is not None or answer.text is None:
        if answer.text is not None:
            _log_incomplete_html(answer)
        return None, answer
    repaired = extract_html(answer.text)
    if repaired is None:
        _log_incomplete_html(answer)
        return None, answer
    return repaired, answer


def _repair_site_for_taste(
    gateway: ModelGateway,
    html: str,
    prompt: str,
    violations: list[dict[str, Any]],
    *,
    kind: str,
    requested_model: str | None = None,
    vibe: str | None = None,
) -> tuple[str | None, _AskResult]:
    """One Builder fix round with the plain design taste violation list."""
    prompt_text = taste_fix_prompt(html, prompt, violations, kind=kind, vibe=vibe)
    context = APP_BUILDING_RULES if kind == "app" else WEBSITE_BUILDING_RULES
    answer = _ask_model(
        gateway,
        prompt_text,
        context=context,
        requested_model=requested_model,
    )
    if answer.error is not None or answer.text is None:
        if answer.text is not None:
            _log_incomplete_html(answer)
        return None, answer
    repaired = extract_html(answer.text)
    if repaired is None:
        _log_incomplete_html(answer)
        return None, answer
    return repaired, answer


def _owned(store: BuiltSiteStore, site_id: str, user_id: str) -> dict[str, Any]:
    site = store.get(site_id, user_id)
    if site is None:
        raise HTTPException(status_code=404, detail="That site is not in your account.")
    return site


def _public_base(request: Request | None) -> str:
    configured = (settings.public_backend_url or "").strip().rstrip("/")
    if configured:
        return configured
    if request is not None:
        return str(request.base_url).rstrip("/")
    return image_generation.DEFAULT_BACKEND_BASE


def _clean_image_section(value: str | None) -> str:
    key = " ".join((value or "").split()).lower()[:40]
    if key in IMAGE_SECTION_ALIASES:
        return IMAGE_SECTION_ALIASES[key]
    for alias, canonical in IMAGE_SECTION_ALIASES.items():
        if alias in key:
            return canonical
    return "general"


def _image_prompt_for_site(
    site: dict[str, Any],
    section: str,
    override: str | None = None,
) -> str:
    if override and override.strip():
        return " ".join(override.split())[:500]
    guidance = IMAGE_SECTION_GUIDANCE.get(section, IMAGE_SECTION_GUIDANCE["general"])
    title = " ".join(str(site.get("title") or "the business").split())[:120]
    brief = strip_test_emails_from_text(str(site.get("prompt") or ""))[:260]
    return (
        f"{guidance}. Subject: {title}. Business context: {brief}. "
        "Warm natural light, realistic editorial photograph, no text, no watermark, no logo."
    )[:700]


def _image_alt_for_site(site: dict[str, Any], section: str, override: str | None = None) -> str:
    if override and override.strip():
        return " ".join(override.split())[:200]
    title = " ".join(str(site.get("title") or "the business").split())[:90]
    return (
        {
            "hero": f"Signature product and setting for {title}",
            "story": f"The craft and workspace behind {title}",
            "about": f"Inside the business: {title}",
            "menu": f"Fresh menu items from {title}",
            "dishes": f"Signature dishes from {title}",
            "catering": f"Catering spread by {title}",
            "gallery": f"Work and space at {title}",
            "contact": f"Storefront and welcome at {title}",
        }.get(section, f"Photo of {title}")
    )[:200]


def _photo_figure(url: str, alt: str, width: int, height: int) -> str:
    safe_url = html_lib.escape(url, quote=True)
    safe_alt = html_lib.escape(alt, quote=True)
    return (
        '<figure class="site-photo" style="margin:0;border-radius:28px;overflow:hidden;'
        'background:#e9dfd2;min-height:220px;">'
        f'<img src="{safe_url}" alt="{safe_alt}" loading="lazy" decoding="async" '
        f'width="{int(width)}" height="{int(height)}" style="display:block;width:100%;'
        'height:100%;object-fit:cover;"></figure>'
    )


def _empty_photo_shape() -> str:
    return (
        '<div class="site-photo is-empty" aria-hidden="true" style="margin:0;'
        'border-radius:28px;min-height:220px;background:linear-gradient(135deg,#e9dfd2,#d8c7b3);">'
        "</div>"
    )


def _generate_and_store_asset(
    *,
    image_store: ImageStore,
    user_id: str,
    site_id: str | None,
    site: dict[str, Any],
    section: str,
    prompt: str,
    alt: str,
    width: int,
    height: int,
    base_url: str,
    style: str | None = None,
    seed: int | None = None,
) -> dict[str, Any]:
    generated = image_generation.generate_image(
        prompt,
        width,
        height,
        style=style,
        seed=seed,
    )
    record = image_store.save(
        user_id=user_id,
        prompt=prompt,
        content=generated.content,
        mime_type=generated.mime_type,
        site_id=site_id,
        section=section,
        alt_text=alt,
        width=generated.width or width,
        height=generated.height or height,
        provider=generated.provider,
    )
    record["url"] = image_generation.asset_url(str(record["id"]), base_url)
    return record


def _fill_site_image_slots(
    html: str,
    site: dict[str, Any],
    image_store: ImageStore,
    base_url: str,
    *,
    limit: int = MAX_AUTO_IMAGE_SLOTS,
) -> str:
    """Fill data-site-image slots with real stored photos, or clean shapes."""
    document = html or ""
    matches = list(_IMAGE_SLOT_PATTERN.finditer(document))
    if not matches:
        return document
    existing = image_store.count_for_site(str(site["id"]))
    allowed = max(0, min(limit, MAX_SITE_IMAGES - existing))
    jobs: list[dict[str, Any] | None] = []
    for index, match in enumerate(matches):
        if index >= allowed:
            jobs.append(None)
            continue
        attrs = {
            key.lower(): html_lib.unescape(value)
            for key, value in _ATTR_PATTERN.findall(match.group(0))
        }
        section = _clean_image_section(
            attrs.get("data-image-section") or attrs.get("data-section") or "general"
        )
        prompt = _image_prompt_for_site(site, section, attrs.get("data-image-prompt"))
        alt = _image_alt_for_site(site, section, attrs.get("data-image-alt"))
        jobs.append({"section": section, "prompt": prompt, "alt": alt})

    def run(job: dict[str, Any] | None) -> str:
        if job is None:
            return _empty_photo_shape()
        try:
            record = _generate_and_store_asset(
                image_store=image_store,
                user_id=str(site["user_id"]),
                site_id=str(site["id"]),
                site=site,
                section=job["section"],
                prompt=job["prompt"],
                alt=job["alt"],
                width=1024,
                height=768,
                base_url=base_url,
                style="warm natural light editorial photograph",
            )
            return _photo_figure(record["url"], record["alt_text"], 1024, 768)
        except Exception as exc:  # noqa: BLE001 - a failed image must not break a build
            logger.warning("Site image slot failed for %s: %s", site.get("id"), exc)
            return _empty_photo_shape()

    active = [job for job in jobs if job is not None]
    if len(active) > 1:
        with ThreadPoolExecutor(max_workers=min(4, len(active))) as pool:
            generated_results = list(pool.map(run, jobs))
    else:
        generated_results = [run(job) for job in jobs]

    parts: list[str] = []
    last = 0
    for match, replacement in zip(matches, generated_results):
        parts.append(document[last : match.start()])
        parts.append(replacement)
        last = match.end()
    parts.append(document[last:])
    return "".join(parts)


def _insert_image_into_section(html: str, section: str, figure: str) -> tuple[str, bool]:
    """Place a generated photo in the matching section or its existing photo."""
    document = html or ""
    aliases = [section]
    if section in {"menu", "dishes"}:
        aliases = ["menu", "dishes"]
    elif section in {"story", "about"}:
        aliases = ["story", "about"]
    for sec_match in _SECTION_PATTERN.finditer(document):
        block = sec_match.group(0)
        opening = block[: block.find(">", 0) + 1] if ">" in block else ""
        id_match = re.search(r'\bid\s*=\s*["\']([^"\']+)["\']', opening, re.IGNORECASE)
        label = (id_match.group(1) if id_match else "").lower()
        text_start = re.sub(r"<[^>]+>", " ", block[:500]).lower()
        if not any(alias in label or alias in text_start for alias in aliases):
            continue
        slot = _IMAGE_SLOT_PATTERN.search(block)
        if slot is not None:
            new_block = block[: slot.start()] + figure + block[slot.end() :]
        else:
            photo = _PHOTO_FIGURE_PATTERN.search(block)
            if photo is not None:
                new_block = block[: photo.start()] + figure + block[photo.end() :]
            else:
                close = block.lower().rfind("</section")
                if close == -1:
                    break
                new_block = block[:close] + figure + block[close:]
        return document[: sec_match.start()] + new_block + document[sec_match.end() :], True
    if "</main>" in document.lower():
        index = document.lower().rfind("</main>")
        return document[:index] + figure + document[index:], True
    return document, False


def _link_quote_after_build(
    database_path: str | Path,
    user_id: str,
    source_quote_id: str | None,
    site: dict[str, Any],
) -> None:
    """Point the quote at the finished site so its Open link stays valid."""
    if not source_quote_id:
        return
    try:
        quote_store = BusinessFoundationStore(database_path)
        quote = quote_store.get_quote(user_id, source_quote_id)
        if quote.get("built_site_id") == site["id"]:
            return
        quote_store.update_quote_draft(
            user_id,
            source_quote_id,
            status="started",
            built_site_id=site["id"],
        )
        is_app = clean_kind(site.get("kind")) == "app"
        quote_store.add_quote_activity(
            user_id,
            source_quote_id,
            "Finished built-app draft" if is_app else "Finished built-site draft",
            f"Built “{site['title']}” from the quote draft ({'app' if is_app else 'site'} {site['id']}).",
        )
    except Exception:  # noqa: BLE001 - the finished site must still be returned
        logger.exception(
            "Could not link built site %s to quote %s",
            site.get("id"),
            source_quote_id,
        )


def _link_lead_after_build(
    database_path: str | Path,
    user_id: str,
    source_lead_id: str | None,
    site: dict[str, Any],
) -> None:
    """Point the Researcher lead at the finished site so its Open link stays valid."""
    if not source_lead_id:
        return
    try:
        from app.services.researcher_store import ResearcherStore

        lead_store = ResearcherStore(database_path)
        lead = lead_store.get_lead(user_id, source_lead_id)
        if lead.get("built_site_id") == site["id"] and lead.get("draft_status") == "built":
            return
        lead_store.update_lead(
            user_id,
            source_lead_id,
            built_site_id=site["id"],
            draft_status="built",
            draft_error="",
        )
    except Exception:  # noqa: BLE001 - the finished site must still be returned
        logger.exception(
            "Could not link built site %s to Researcher lead %s",
            site.get("id"),
            source_lead_id,
        )


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _cloudflare_http_error(exc: CloudflareError) -> HTTPException:
    if isinstance(exc, CloudflareNotConfiguredError):
        return HTTPException(status_code=503, detail=str(exc))
    return HTTPException(status_code=502, detail=str(exc))


def _unique_worker_name(store: BuiltSiteStore, title: str, site_id: str) -> str:
    base = cloudflare_service.slugify_worker_name(title, site_id)
    candidate = base
    for index in range(2, 100):
        if store.worker_name_owner(candidate, exclude_site_id=site_id) is None:
            return candidate
        suffix = f"-{index}"
        candidate = f"{base[: 63 - len(suffix)].rstrip('-')}{suffix}"
    raise HTTPException(
        status_code=409,
        detail="Could not find a free worker name. Edit the worker name and try again.",
    )


def _ensure_worker_name_available(
    store: BuiltSiteStore,
    worker_name: str,
    site_id: str,
    current_name: str,
) -> None:
    owner = store.worker_name_owner(worker_name, exclude_site_id=site_id)
    if owner is not None:
        raise HTTPException(
            status_code=409,
            detail="That worker name is already used by another site. Choose another name.",
        )
    if cloudflare_service.cloudflare_configured() and worker_name != current_name:
        try:
            exists = cloudflare_service.worker_exists(worker_name)
        except CloudflareError as exc:
            raise _cloudflare_http_error(exc) from exc
        if exists:
            raise HTTPException(
                status_code=409,
                detail=(
                    "That worker name is already used by another Cloudflare Worker. "
                    "Choose another name."
                ),
            )


def _domain_records(domain: str, worker_name: str) -> list[dict[str, Any]]:
    return [
        {
            "type": "CNAME",
            "name": domain,
            "target": cloudflare_service.worker_hostname(worker_name),
            "proxied": None,
            "note": (
                "Add this at the customer's domain registrar. Use @ if the registrar "
                "asks for the root name."
            ),
        }
    ]


def _nameserver_records(domain: str, nameservers: list[str]) -> list[dict[str, Any]]:
    return [
        {
            "type": "NS",
            "name": domain,
            "target": server,
            "proxied": None,
            "note": "Set this nameserver at the domain registrar.",
        }
        for server in nameservers
        if server.strip()
    ]


def _zone_nameservers(zone: dict[str, Any]) -> list[str]:
    raw = zone.get("name_servers")
    if not isinstance(raw, list):
        return []
    return [str(item).strip() for item in raw if str(item).strip()]


def _zone_is_active(zone: dict[str, Any]) -> bool:
    # Older test doubles omit status; real Cloudflare zones include it.
    return str(zone.get("status") or "active").strip().lower() == "active"


def _domain_instructions(
    domain: str,
    worker_name: str,
    *,
    zone_in_account: bool,
    nameservers: list[str] | None = None,
) -> str:
    host = cloudflare_service.worker_hostname(worker_name)
    servers = list(nameservers or [])
    if servers and not zone_in_account:
        return (
            f"At the domain registrar, change the nameservers for {domain} to: "
            f"{', '.join(servers)}. Press Check again after saving them."
        )
    if servers and zone_in_account:
        return (
            f"At the domain registrar, change the nameservers for {domain} to: "
            f"{', '.join(servers)}. Press Check again after saving them; Nexus will "
            "attach the Worker custom domain once the zone is active."
        )
    if zone_in_account:
        return (
            "Cloudflare manages DNS for this domain. The Worker custom domain is "
            "attached automatically."
        )
    return (
        f"At the domain registrar, add a CNAME record: name {domain}, target {host}. "
        "Cloudflare Workers custom domains need Cloudflare DNS, so if the CNAME "
        "does not load with HTTPS, add this domain in the Cloudflare dashboard for "
        "this account, then switch the registrar nameservers to the Cloudflare "
        "nameservers assigned there. Press Check again after either step; Nexus "
        "will attach the Worker custom domain automatically once the zone is active."
    )


def _domain_customer_message(domain: str, worker_name: str) -> str:
    host = cloudflare_service.worker_hostname(worker_name)
    return (
        f"To connect {domain} to your website, add this CNAME record at your domain "
        f"registrar: {domain} -> {host}. If it does not load, I can send the two "
        "Cloudflare nameservers to use instead. Tell me when it is saved."
    )


def _nameserver_customer_message(domain: str, nameservers: list[str]) -> str:
    return (
        f"To connect {domain} to your website, change the nameservers at your domain "
        f"registrar to {', '.join(nameservers)}. Tell me when it is saved."
    )


def _domain_response(
    site: dict[str, Any],
    *,
    message: str | None = None,
    error: str | None = None,
    zone_in_account: bool | None = None,
    nameservers: list[str] | None = None,
    cost: dict[str, Any] | None = None,
) -> SiteDomainOut:
    domain = str(site.get("custom_domain") or "") or None
    worker_name = str(site.get("worker_name") or "")
    raw_status = str(site.get("domain_status") or "")
    if not domain:
        status: Literal["none", "pending_dns", "live", "failed", "unpublished"] = "none"
    elif raw_status in ("pending_dns", "live", "failed", "unpublished"):
        status = raw_status  # type: ignore[assignment]
    else:
        status = "pending_dns"
    stored_error = error if error is not None else (site.get("domain_error") or None)
    if message is None:
        message = {
            "none": "No custom domain is connected.",
            "pending_dns": (
                "DNS is not pointing to your Worker yet. Add the record below, then "
                "press Check again."
            ),
            "live": "Domain is connected.",
            "failed": stored_error or "Cloudflare could not connect this domain yet.",
            "unpublished": "Publish the site again to bring this domain back online.",
        }[status]
    records = site.get("domain_dns_records")
    if not isinstance(records, list):
        records = []
    if status == "pending_dns" and not records and domain and worker_name:
        if not site.get("domain_zone_id"):
            records = _domain_records(domain, worker_name)
    zone_in = (
        bool(site.get("domain_zone_id")) if zone_in_account is None else zone_in_account
    )
    nameserver_list = list(nameservers or [])
    if not nameserver_list:
        nameserver_list = [
            str(item.get("target") or "").strip()
            for item in records
            if isinstance(item, dict)
            and str(item.get("type") or "").upper() == "NS"
            and str(item.get("target") or "").strip()
        ]
    worker_url = str(site.get("worker_url") or "") or (
        cloudflare_service.worker_url(worker_name) if worker_name else None
    )
    pending = status in ("pending_dns", "failed")
    if pending and domain and nameserver_list:
        instructions = _domain_instructions(
            domain,
            worker_name,
            zone_in_account=zone_in,
            nameservers=nameserver_list,
        )
        customer_message = _nameserver_customer_message(domain, nameserver_list)
    else:
        instructions = (
            _domain_instructions(domain, worker_name, zone_in_account=zone_in)
            if domain and worker_name
            else None
        )
        customer_message = (
            _domain_customer_message(domain, worker_name)
            if domain and worker_name and pending
            else None
        )
    return SiteDomainOut(
        site_id=str(site["id"]),
        domain=domain,
        status=status,
        connected=status == "live",
        live_url=f"https://{domain}" if status == "live" and domain else None,
        worker_url=worker_url,
        zone_in_account=zone_in,
        dns_records=[DnsRecordOut(**item) for item in records if isinstance(item, dict)],
        nameservers=nameserver_list,
        instructions=instructions,
        customer_message=customer_message,
        message=message,
        error=stored_error,
        checked_at=site.get("domain_checked_at"),
        cost=cost,
    )


def _attach_domain_for_site(
    store: BuiltSiteStore,
    site: dict[str, Any],
    user_id: str,
    domain: str,
    zone: dict[str, Any],
) -> dict[str, Any]:
    worker_name = str(site.get("worker_name") or "")
    if not worker_name:
        raise HTTPException(
            status_code=409,
            detail="Publish the site to Cloudflare Workers before connecting a domain.",
        )
    zone_id = str(zone.get("id") or "").strip()
    zone_name = str(zone.get("name") or "").strip().lower()
    if not zone_id or not zone_name:
        raise HTTPException(
            status_code=502,
            detail="Cloudflare returned a zone without an id or name. Try again.",
        )
    try:
        existing = cloudflare_service.find_worker_domain(domain)
    except CloudflareError as exc:
        raise _cloudflare_http_error(exc) from exc
    if existing and str(existing.get("service") or "") != worker_name:
        raise HTTPException(
            status_code=409,
            detail=(
                f"That domain is already connected to another Worker "
                f"({existing.get('service')}). Remove it there first."
            ),
        )
    if existing and str(existing.get("service") or "") == worker_name:
        attached = existing
    else:
        try:
            attached = cloudflare_service.attach_worker_domain(
                worker_name, domain, zone_id, zone_name
            )
        except CloudflareError as exc:
            raise _cloudflare_http_error(exc) from exc
    now = _now()
    return store.set_domain(
        str(site["id"]),
        user_id,
        custom_domain=domain,
        status="live",
        zone_id=zone_id,
        zone_name=zone_name,
        worker_domain_id=str(attached.get("id") or ""),
        records=[],
        error=None,
        checked_at=now,
        connected_at=now,
    )


def _restore_domain_after_publish(
    store: BuiltSiteStore, site: dict[str, Any], user_id: str
) -> dict[str, Any]:
    domain = str(site.get("custom_domain") or "")
    zone_id = str(site.get("domain_zone_id") or "")
    zone_name = str(site.get("domain_zone_name") or "")
    worker_name = str(site.get("worker_name") or "")
    if not domain or not worker_name:
        return site
    now = _now()
    records = site.get("domain_dns_records") or []
    has_ns = any(
        isinstance(item, dict) and str(item.get("type") or "").upper() == "NS"
        for item in records
    )
    if not zone_id:
        if str(site.get("domain_status") or "") == "unpublished":
            return store.set_domain(
                str(site["id"]),
                user_id,
                custom_domain=domain,
                status="pending_dns",
                zone_id="",
                zone_name="",
                worker_domain_id="",
                records=_domain_records(domain, worker_name),
                error=None,
                checked_at=now,
                connected_at=None,
            )
        return site
    if site.get("domain_worker_domain_id"):
        return site
    if has_ns:
        if str(site.get("domain_status") or "") == "unpublished":
            return store.set_domain(
                str(site["id"]),
                user_id,
                custom_domain=domain,
                status="pending_dns",
                zone_id=zone_id,
                zone_name=zone_name,
                worker_domain_id="",
                records=records,
                error=None,
                checked_at=now,
                connected_at=None,
            )
        return site
    if str(site.get("domain_status") or "") == "pending_dns":
        return site
    try:
        existing = cloudflare_service.find_worker_domain(domain)
        if existing and str(existing.get("service") or "") == worker_name:
            attached = existing
        else:
            attached = cloudflare_service.attach_worker_domain(
                worker_name, domain, zone_id, zone_name
            )
    except CloudflareError as exc:
        logger.warning(
            "Could not reconnect custom domain %s after publish: %s", domain, exc
        )
        return store.set_domain(
            str(site["id"]),
            user_id,
            custom_domain=domain,
            status="failed",
            zone_id=zone_id,
            zone_name=zone_name,
            worker_domain_id="",
            records=site.get("domain_dns_records") or [],
            error=str(exc),
            checked_at=now,
            connected_at=None,
        )
    return store.set_domain(
        str(site["id"]),
        user_id,
        custom_domain=domain,
        status="live",
        zone_id=zone_id,
        zone_name=zone_name,
        worker_domain_id=str(attached.get("id") or ""),
        records=[],
        error=None,
        checked_at=now,
        connected_at=now,
    )


def _publish_to_cloudflare(
    store: BuiltSiteStore, site: dict[str, Any], user_id: str
) -> dict[str, Any]:
    current_name = str(site.get("worker_name") or "")
    try:
        if current_name:
            worker_name = cloudflare_service.clean_worker_name(current_name)
        else:
            worker_name = _unique_worker_name(store, str(site["title"]), str(site["id"]))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    _ensure_worker_name_available(store, worker_name, str(site["id"]), current_name)
    if worker_name != current_name:
        try:
            site = store.save_worker_name(
                str(site["id"]),
                user_id,
                worker_name,
                worker_url=cloudflare_service.worker_url(worker_name),
            )
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
    try:
        deploy_kwargs: dict[str, Any] = {
            "title": str(site["title"]),
            "site_id": str(site["id"]),
        }
        if site.get("kind") == "app":
            deploy_kwargs["allow_same_origin"] = True
        cloudflare_service.deploy_site_worker(
            worker_name,
            str(site["html"]),
            **deploy_kwargs,
        )
    except CloudflareNotConfiguredError:
        return store.record_publish(
            str(site["id"]),
            user_id,
            provider="render",
            worker_name=worker_name,
            worker_url=cloudflare_service.worker_url(worker_name),
            status="fallback",
            error=None,
            last_published_at=_now(),
        )
    except CloudflareError as exc:
        return store.record_publish(
            str(site["id"]),
            user_id,
            provider="cloudflare_worker",
            worker_name=worker_name,
            worker_url=cloudflare_service.worker_url(worker_name),
            status="failed",
            error=str(exc),
            last_published_at=None,
        )
    updated = store.record_publish(
        str(site["id"]),
        user_id,
        provider="cloudflare_worker",
        worker_name=worker_name,
        worker_url=cloudflare_service.worker_url(worker_name),
        status="live",
        error=None,
        last_published_at=_now(),
    )
    return _restore_domain_after_publish(store, updated, user_id)


def republish_site_for_watch(
    store: BuiltSiteStore, site_id: str, user_id: str
) -> dict[str, Any]:
    """Republish a site after a sale-watch revision, keeping Render fallback."""
    site = _owned(store, site_id, user_id)
    if clean_kind(site.get("kind")) == "site":
        guide = evaluate_guide(str(site.get("html") or ""))
        if not guide["passed"]:
            raise ValueError(guide_failure_message(guide["missing"]))
    if not site.get("published"):
        return site
    if not cloudflare_service.cloudflare_configured():
        return store.record_publish(
            site_id,
            user_id,
            provider="render",
            worker_name=str(site.get("worker_name") or ""),
            worker_url=str(site.get("worker_url") or ""),
            status="fallback",
            error=None,
            last_published_at=_now(),
        )
    return _publish_to_cloudflare(store, site, user_id)


def publish_site_now(
    store: BuiltSiteStore,
    current: dict[str, Any],
    user_id: str,
    approve_cost: bool = False,
) -> dict[str, Any]:
    """Publish one owner-approved, checked site. Used by publish and approve."""
    site_id = str(current["id"])
    if current["status"] != "ready":
        raise HTTPException(
            status_code=409, detail="Only a finished site can be published."
        )
    checklist = current.get("checklist") or {}
    if not checklist.get("launch_ready"):
        failed_titles = [
            point["title"]
            for point in checklist.get("points", [])
            if point.get("severity") == "required" and not point.get("passed")
        ]
        raise HTTPException(
            status_code=409,
            detail="Fix the required launch checklist points before publishing: "
            + ", ".join(failed_titles[:4])
            + ("." if failed_titles else "."),
        )
    if clean_kind(current.get("kind")) == "site":
        guide = evaluate_guide(str(current.get("html") or ""))
        if not guide["passed"]:
            raise HTTPException(
                status_code=409, detail=guide_failure_message(guide["missing"])
            )
    if not current.get("owner_approved"):
        raise HTTPException(
            status_code=409,
            detail="Waiting for your OK. The owner must approve this site before it can publish.",
        )
    guard = MoneyGuard(store.path)
    decision = guard.start(
        user_id=user_id,
        kind="site_deploy",
        label=f"Publish {current.get('title') or 'site'}",
        estimate_cents=SITE_DEPLOY_CENTS,
        service="Cloudflare Workers",
        approve=approve_cost,
    )
    if not decision["run"]:
        raise HTTPException(status_code=409, detail=cost_guard_detail(decision))
    cost = public_cost({**decision, "status": "succeeded"})
    with guard.tracking(decision):
        try:
            published = store.publish(site_id, user_id)
        except (LookupError, ValueError) as exc:
            _raise(exc)
        if not cloudflare_service.cloudflare_configured():
            site = store.record_publish(
                site_id,
                user_id,
                provider="render",
                worker_name=str(published.get("worker_name") or ""),
                worker_url=str(published.get("worker_url") or ""),
                status="fallback",
                error=None,
                last_published_at=_now(),
            )
            return {**site, "cost": cost}
        return {**_publish_to_cloudflare(store, published, user_id), "cost": cost}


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
    await run_in_threadpool(ensure_plugin_enabled, store.path, user.id, "builder")
    try:
        prompt = clean_prompt(payload.prompt)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    prompt = strip_test_emails_from_text(prompt) or prompt
    preset = clean_preset(payload.preset)
    vibe = clean_vibe(payload.vibe)
    kind = (
        clean_kind(payload.kind)
        if (payload.kind or "").strip()
        else detect_kind(prompt)
    )
    build_context = APP_BUILDING_RULES if kind == "app" else WEBSITE_BUILDING_RULES
    source_quote_id = (payload.source_quote_id or "").strip()[:64] or None
    source_lead_id = (payload.source_lead_id or "").strip()[:64] or None
    source_thread_id = (payload.source_thread_id or "").strip()[:500] or None
    if await request.is_disconnected():
        return Response(status_code=499)

    # Before a new build, add up to three recent rejection lessons that match
    # this customer or this site type. No paid call is made for the lookup.
    _site_type, site_type_key = site_type_for(
        {"preset": preset, "vibe": vibe, "kind": kind}
    )
    _customer, customer_key = await run_in_threadpool(
        resolve_customer,
        store.path,
        user.id,
        {"source_quote_id": source_quote_id, "source_lead_id": source_lead_id},
    )
    lessons = await run_in_threadpool(
        SiteLessonStore(store.path).relevant_lessons,
        user.id,
        customer_key=customer_key,
        site_type_key=site_type_key,
        limit=3,
    )
    job_store = LongJobStore(store.path)
    job = await run_in_threadpool(
        job_store.create_job,
        user.id,
        "site_build",
        fallback_title(prompt, preset, kind),
        prompt=prompt,
        customer=_customer,
        steps=[
            {"key": "read", "title": "Read the brief"},
            {"key": "draft", "title": "Draft the first page"},
            {"key": "pages", "title": "Add contact and legal pages"},
            {"key": "guide", "title": "Run the guide check"},
            {"key": "save", "title": "Save the finished site"},
        ],
        meta={
            "kind": kind,
            "preset": preset,
            "vibe": vibe,
            "model": (payload.model or "").strip(),
            "source_quote_id": source_quote_id,
            "source_lead_id": source_lead_id,
            "source_thread_id": source_thread_id,
        },
    )
    job_id = job["id"]
    if await run_in_threadpool(job_store.claim_job, 
        job_id,
        worker_id=f"inline-{uuid4().hex[:8]}",
        lease_seconds=INLINE_LEASE_SECONDS,
        require_background=False,
    ) is None:
        await run_in_threadpool(job_store.delete_job, job_id, user.id)
        raise HTTPException(
            status_code=409,
            detail="Another job is already running for this account. Wait for it to finish.",
        )
    await run_in_threadpool(job_store.mark_step_done, 
        job_id,
        user.id,
        index=0,
        result={"kind": kind, "preset": preset, "vibe": vibe},
        summary="Brief ready.",
    )

    # The provider call is blocking; keep it off the event loop and check for a
    # cancelled request before saving a late result as a site.
    requested_model = (payload.model or "").strip() or None
    answer = await run_in_threadpool(
        _ask_model,
        gateway,
        build_prompt(prompt, preset, vibe, kind=kind, lessons=lessons),
        context=build_context,
        requested_model=requested_model,
    )
    # A closed tab does not stop the build. The request keeps going and saves
    # each finished step, so the worker can finish or resume it later.
    if answer.error is not None or answer.text is None:
        await run_in_threadpool(job_store.mark_step_failed, 
            job_id,
            user.id,
            index=1,
            error=answer.error or EMPTY_REPLY_MESSAGE,
        )
        failed = await run_in_threadpool(store.create, 
            prompt=prompt,
            title=fallback_title(prompt, preset, kind),
            html="",
            model=answer.model,
            provider=answer.provider,
            kind=kind,
            vibe=vibe,
            preset=preset,
            status="failed",
            error=answer.error or EMPTY_REPLY_MESSAGE,
            user_id=user.id,
        )
        await run_in_threadpool(_record_built_site_run, store.path, user.id, job_id)
        return BuiltSiteOut(**failed)

    html = extract_html(answer.text)
    if html is None:
        _log_incomplete_html(answer)
        await run_in_threadpool(job_store.mark_step_failed, 
            job_id,
            user.id,
            index=1,
            error=_invalid_html_error(answer),
        )
        failed = await run_in_threadpool(store.create, 
            prompt=prompt,
            title=fallback_title(prompt, preset, kind),
            html="",
            model=answer.model,
            provider=answer.provider,
            kind=kind,
            vibe=vibe,
            preset=preset,
            status="failed",
            error=_invalid_html_error(answer),
            user_id=user.id,
        )
        await run_in_threadpool(_record_built_site_run, store.path, user.id, job_id)
        return BuiltSiteOut(**failed)

    kb = max(1, len(html) // 1024)
    await run_in_threadpool(job_store.mark_step_done, 
        job_id,
        user.id,
        index=1,
        result={"chars": len(html)},
        summary=f"Page draft ready ({kb} KB).",
    )
    await run_in_threadpool(job_store.update_meta, 
        job_id,
        user.id,
        {"model": answer.model or "", "provider": answer.provider or ""},
    )

    if kind == "site":
        html = sanitize_site_html(html, prompt)
    html = enforce_launch_checklist(html, kind=kind)
    await run_in_threadpool(job_store.set_artifact, job_id, user.id, "site_html", html)
    await run_in_threadpool(job_store.mark_step_done, 
        job_id,
        user.id,
        index=2,
        result={"chars": len(html)},
        summary="Contact and legal pages added.",
    )
    if kind == "site":
        guide = evaluate_guide(html)
        if not guide["passed"]:
            repaired_html, repair_answer = await run_in_threadpool(
                _repair_site_for_guide,
                gateway,
                html,
                prompt,
                guide["missing"],
                requested_model=requested_model,
                vibe=vibe,
            )
            if repaired_html is not None:
                html = enforce_launch_checklist(
                    sanitize_site_html(repaired_html, prompt), kind=kind
                )
                if repair_answer.error is None:
                    answer = repair_answer
                guide = evaluate_guide(html)
            if not guide["passed"]:
                logger.warning(
                    "Live 3D guide check failed after retry: provider=%s model=%s gaps=%d",
                    answer.provider or "-",
                    answer.model or "-",
                    len(guide["missing"]),
                )
                await run_in_threadpool(job_store.mark_step_failed, 
                    job_id,
                    user.id,
                    index=3,
                    error=guide_failure_message(guide["missing"]),
                )
                failed = await run_in_threadpool(store.create, 
                    prompt=prompt,
                    title=fallback_title(prompt, preset, kind),
                    html="",
                    model=answer.model,
                    provider=answer.provider,
                    kind=kind,
                    vibe=vibe,
                    preset=preset,
                    status="failed",
                    error=guide_failure_message(guide["missing"]),
                    user_id=user.id,
                )
                await run_in_threadpool(_record_built_site_run, store.path, user.id, job_id)
                return BuiltSiteOut(**failed)
    await run_in_threadpool(job_store.mark_step_done, 
        job_id,
        user.id,
        index=3,
        result={"passed": True},
        summary="Guide check passed.",
    )
    # Built-in design skill check: real headless screenshots when Chromium is
    # installed, safe visual fixes, then recheck before the owner sees it.
    design_report = await run_in_threadpool(run_screenshot_fix_loop, html)
    if design_report.get("fixed_html"):
        html = str(design_report["fixed_html"])
    await run_in_threadpool(job_store.update_meta, 
        job_id,
        user.id,
        {
            "design_skill_browser": bool(design_report.get("browser_available")),
            "design_skill_fixes": list(design_report.get("fixes_applied") or []),
            "design_skill_remaining": len(design_report.get("remaining") or []),
        },
    )
    # Design taste (unslop) check: one fix round with the plain violation list.
    # If violations remain, the build is marked as needing work instead of passed.
    taste = await run_in_threadpool(check_design_taste, html, kind=kind)
    taste_fix_round = False
    if taste.get("violations"):
        taste_fix_round = True
        repaired_html, repair_answer = await run_in_threadpool(
            _repair_site_for_taste,
            gateway,
            html,
            prompt,
            list(taste["violations"]),
            kind=kind,
            requested_model=requested_model,
            vibe=vibe,
        )
        if repaired_html is not None:
            candidate = repaired_html
            if kind == "site":
                candidate = enforce_launch_checklist(
                    sanitize_site_html(candidate, prompt), kind=kind
                )
                # Never accept a taste fix that breaks the live 3D guide.
                if evaluate_guide(candidate)["passed"]:
                    html = candidate
                    if repair_answer.error is None:
                        answer = repair_answer
            else:
                html = enforce_launch_checklist(candidate, kind=kind)
                if repair_answer.error is None:
                    answer = repair_answer
        taste = await run_in_threadpool(check_design_taste, html, kind=kind)
    if taste.get("violations"):
        taste_status = "needs_work"
    elif taste_fix_round:
        taste_status = "fixed"
    else:
        taste_status = "passed"
    taste["fix_round"] = taste_fix_round
    taste["status"] = taste_status
    await run_in_threadpool(job_store.update_meta, 
        job_id,
        user.id,
        {
            "design_taste_status": taste_status,
            "design_taste_passed": not taste.get("violations"),
            "design_taste_fix_round": taste_fix_round,
            "design_taste_violations": list(taste.get("violations") or []),
            "design_taste_browser_available": bool(taste.get("browser_available")),
            "design_taste_screenshot_checked": bool(taste.get("screenshot_checked")),
        },
    )
    current_job = await run_in_threadpool(job_store.get_job, job_id, user.id)
    if current_job is not None and (
        current_job["status"] != "running" or current_job["stop_requested"]
    ):
        await run_in_threadpool(_record_built_site_run, store.path, user.id, job_id)
        return JSONResponse(
            {"detail": "Paused. Resume this job from the Jobs list."},
            status_code=409,
        )
    site = await run_in_threadpool(store.create, 
        prompt=prompt,
        title=extract_title(html, fallback_title(prompt, preset, kind)),
        html=html,
        model=answer.model,
        provider=answer.provider,
        kind=kind,
        vibe=vibe,
        preset=preset,
        status="ready",
        source_quote_id=source_quote_id,
        source_lead_id=source_lead_id,
        source_thread_id=source_thread_id,
        user_id=user.id,
    )
    if kind == "site" and _IMAGE_SLOT_PATTERN.search(site["html"]):
        filled = await run_in_threadpool(
            _fill_site_image_slots,
            site["html"],
            site,
            ImageStore(store.path),
            _public_base(request),
        )
        if filled.strip() != site["html"].strip():
            try:
                site = await run_in_threadpool(
                    store.save_html, site["id"], user.id, filled
                )
            except (LookupError, ValueError):
                logger.exception("Could not save filled image slots for site %s", site.get("id"))
    site = dict(site)
    site["design_taste"] = taste
    await run_in_threadpool(
        _link_quote_after_build, store.path, user.id, source_quote_id, site
    )
    await run_in_threadpool(
        _link_lead_after_build, store.path, user.id, source_lead_id, site
    )
    await run_in_threadpool(job_store.update_meta, job_id, user.id, {"site_id": site["id"]})
    await run_in_threadpool(job_store.delete_artifact, job_id, user.id, "site_html")
    await run_in_threadpool(job_store.mark_step_done, 
        job_id,
        user.id,
        index=4,
        result={"site_id": site["id"], "title": site.get("title") or ""},
        summary="Site saved.",
    )
    await run_in_threadpool(job_store.finish_job, job_id, user.id)
    await run_in_threadpool(_record_built_site_run, store.path, user.id, job_id)
    return BuiltSiteOut(**site)


def _ensure_checked(
    store: BuiltSiteStore, site: dict[str, Any], user_id: str
) -> dict[str, Any]:
    """Old builds without a saved checklist get one saved on first view."""
    if site.get("status") == "ready" and not site.get("checklist"):
        site = store.refresh_checklist(str(site["id"]), user_id)
    if site.get("status") == "ready" and not site.get("design_taste"):
        site = dict(site)
        site["design_taste"] = check_design_taste(
            str(site.get("html") or ""), kind=clean_kind(site.get("kind"))
        )
    return site


@router.get("/{site_id}", response_model=BuiltSiteOut)
def get_built_site(
    site_id: str,
    store: BuiltSiteStore = Depends(get_built_site_store),
    user: AuthUser = Depends(get_current_user),
) -> BuiltSiteOut:
    return BuiltSiteOut(**_ensure_checked(store, _owned(store, site_id, user.id), user.id))


@router.patch("/{site_id}", response_model=BuiltSiteOut)
def save_built_site(
    site_id: str,
    payload: SiteEditIn,
    store: BuiltSiteStore = Depends(get_built_site_store),
    user: AuthUser = Depends(get_current_user),
) -> BuiltSiteOut:
    current = _owned(store, site_id, user.id)
    html = payload.html
    if clean_kind(current.get("kind")) == "site":
        html = sanitize_site_html(html, str(current.get("prompt") or ""))
        guide = evaluate_guide(enforce_launch_checklist(html, kind="site"))
        if not guide["passed"]:
            raise HTTPException(
                status_code=422, detail=guide_failure_message(guide["missing"])
            )
    try:
        site = store.save_html(site_id, user.id, html)
    except (LookupError, ValueError) as exc:
        _raise(exc)
    return BuiltSiteOut(**site)


@router.post("/{site_id}/revise", response_model=BuiltSiteOut)
def revise_built_site(
    site_id: str,
    payload: SiteReviseIn,
    request: Request,
    store: BuiltSiteStore = Depends(get_built_site_store),
    gateway: ModelGateway = Depends(get_gateway),
    user: AuthUser = Depends(get_current_user),
) -> BuiltSiteOut:
    _owned(store, site_id, user.id)
    actor = user.display_name or user.email or "You"
    try:
        lock = store.acquire_lock(
            site_id, user.id, kind="revise", actor=actor
        )
    except (LookupError, ValueError) as exc:
        if isinstance(exc, ValueError):
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        _raise(exc)
    job_id = str(lock["job_id"])
    try:
        updated = _run_revise_job(
            site_id, payload, request, store, gateway, user, job_id
        )
    except BaseException:
        store.release_lock(site_id, user.id, job_id)
        raise
    return BuiltSiteOut(**updated)


def _run_revise_job(
    site_id: str,
    payload: SiteReviseIn,
    request: Request,
    store: BuiltSiteStore,
    gateway: ModelGateway,
    user: AuthUser,
    job_id: str,
) -> dict[str, Any]:
    current = _owned(store, site_id, user.id)
    if current["status"] != "ready":
        raise HTTPException(
            status_code=409, detail="This build failed. Build the site again instead."
        )
    section = clean_section(payload.section)
    if payload.mode == "section" and section is None:
        raise HTTPException(status_code=422, detail="Choose a section to regenerate.")
    kind = clean_kind(current.get("kind"))
    try:
        prompt_text = revise_prompt(
            current["html"],
            current["prompt"],
            mode=payload.mode,
            section=section,
            instruction=payload.instruction,
            vibe=current.get("vibe"),
            kind=kind,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    answer = _ask_model(
        gateway,
        prompt_text,
        context=APP_BUILDING_RULES if kind == "app" else WEBSITE_BUILDING_RULES,
        requested_model=(payload.model or "").strip() or None,
    )
    if answer.error is not None or answer.text is None:
        raise HTTPException(
            status_code=answer.status_code, detail=answer.error or EMPTY_REPLY_MESSAGE
        )
    html = extract_html(answer.text)
    if html is None:
        _log_incomplete_html(answer)
        raise HTTPException(status_code=502, detail=_invalid_html_error(answer))
    if kind == "site":
        html = sanitize_site_html(html, str(current.get("prompt") or ""))
        if _IMAGE_SLOT_PATTERN.search(html):
            html = _fill_site_image_slots(
                html,
                current,
                ImageStore(store.path),
                _public_base(request),
            )
    html = enforce_launch_checklist(html, kind=kind)
    if kind == "site":
        guide = evaluate_guide(html)
        if not guide["passed"]:
            repaired_html, repair_answer = _repair_site_for_guide(
                gateway,
                html,
                str(current.get("prompt") or ""),
                guide["missing"],
                requested_model=(payload.model or "").strip() or None,
                vibe=current.get("vibe"),
                mode=payload.mode,
                instruction=payload.instruction,
                section=section,
            )
            if repaired_html is not None:
                html = sanitize_site_html(repaired_html, str(current.get("prompt") or ""))
                if _IMAGE_SLOT_PATTERN.search(html):
                    html = _fill_site_image_slots(
                        html,
                        current,
                        ImageStore(store.path),
                        _public_base(request),
                    )
                html = enforce_launch_checklist(html, kind=kind)
                if repair_answer.error is None:
                    answer = repair_answer
                guide = evaluate_guide(html)
            if not guide["passed"]:
                raise HTTPException(
                    status_code=422, detail=guide_failure_message(guide["missing"])
                )
    try:
        updated = store.save_generated(
            site_id,
            user.id,
            job_id,
            html=html,
            provider=answer.provider,
            model=answer.model,
        )
    except (LookupError, ValueError) as exc:
        _raise(exc)
    return updated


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
    request: Request,
    store: BuiltSiteStore = Depends(get_built_site_store),
    gateway: ModelGateway = Depends(get_gateway),
    user: AuthUser = Depends(get_current_user),
) -> SiteReviewOut:
    """Render-audit and screenshot self-review before the owner sees a build."""
    _owned(store, site_id, user.id)
    actor = user.display_name or user.email or "You"
    try:
        lock = store.acquire_lock(
            site_id, user.id, kind="review", actor=actor
        )
    except (LookupError, ValueError) as exc:
        if isinstance(exc, ValueError):
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        _raise(exc)
    job_id = str(lock["job_id"])
    try:
        result = _run_review_job(
            site_id, payload, request, store, gateway, user, job_id
        )
    except BaseException:
        store.release_lock(site_id, user.id, job_id)
        raise
    store.release_lock(site_id, user.id, job_id)
    return result


def _run_review_job(
    site_id: str,
    payload: SiteReviewIn,
    request: Request,
    store: BuiltSiteStore,
    gateway: ModelGateway,
    user: AuthUser,
    job_id: str,
) -> SiteReviewOut:
    current = _owned(store, site_id, user.id)
    if current["status"] != "ready":
        raise HTTPException(
            status_code=409, detail="This build failed. Build the site again instead."
        )
    audit = _audit_payload(payload.audit)
    screenshot = _validate_screenshot(payload.screenshot)
    vibe = current.get("vibe") or DEFAULT_VIBE
    kind = clean_kind(current.get("kind"))
    is_app = kind == "app"
    review_context = APP_REVIEW_RULES if is_app else SITE_REVIEW_RULES
    static_issues = html_quick_audit(current["html"], kind=kind)
    audit_text = format_audit(audit)
    issues = _review_issues(audit, static_issues)

    def _taste_lines(report: dict[str, Any]) -> list[str]:
        return [
            f"Design taste ({item.get('rule')}) at {item.get('location')}: {item.get('message')}"
            for item in list(report.get("violations") or [])
        ]

    taste_before = check_design_taste(str(current.get("html") or ""), kind=kind)
    prompt_static = [*static_issues, *_taste_lines(taste_before)]

    prompt_text = review_prompt(
        current["html"],
        current["prompt"],
        audit_text,
        vibe=vibe,
        static_issues=prompt_static,
        has_image=bool(screenshot),
        kind=kind,
    )
    requested_model = (payload.model or "").strip() or None
    answer = _ask_model(
        gateway,
        prompt_text,
        context=review_context,
        image=screenshot,
        requested_model=requested_model,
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
            static_issues=prompt_static,
            has_image=False,
            kind=kind,
        )
        answer = _ask_model(
            gateway,
            prompt_text,
            context=review_context,
            requested_model=requested_model,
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
    remaining = award_bar_issues(html, kind=kind)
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
            kind=kind,
        )
        retry = _ask_model(
            gateway,
            retry_prompt,
            context=review_context,
            requested_model=requested_model,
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
    if not is_app:
        html = sanitize_site_html(html, str(current.get("prompt") or ""))
        if _IMAGE_SLOT_PATTERN.search(html):
            html = _fill_site_image_slots(
                html,
                current,
                ImageStore(store.path),
                _public_base(request),
            )
    html = enforce_launch_checklist(html, kind=kind)
    guide_missing: list[str] = []
    if not is_app:
        guide = evaluate_guide(html)
        if not guide["passed"]:
            repair = _ask_model(
                gateway,
                guide_repair_prompt(
                    html,
                    current["prompt"],
                    guide["missing"],
                    mode="build",
                    vibe=vibe,
                ),
                context=review_context,
                requested_model=requested_model,
            )
            repaired_html = (
                extract_html(repair.text)
                if repair.error is None and repair.text is not None
                else None
            )
            if repaired_html is not None:
                html = sanitize_site_html(repaired_html, str(current.get("prompt") or ""))
                if _IMAGE_SLOT_PATTERN.search(html):
                    html = _fill_site_image_slots(
                        html,
                        current,
                        ImageStore(store.path),
                        _public_base(request),
                    )
                html = enforce_launch_checklist(html, kind=kind)
                answer = repair
                guide = evaluate_guide(html)
            if not guide["passed"]:
                guide_missing = list(guide["missing"])
                # Never save a review edit that breaks the guide.
                html = str(current.get("html") or "")
    final_static = html_quick_audit(html, kind=kind)
    remaining = award_bar_issues(html, kind=kind)
    if retried:
        for item in final_static:
            text = " ".join(str(item).split())
            if text and text not in issues:
                issues.append(text[:240])
        issues = issues[:18]
    if guide_missing:
        for item in guide_missing:
            text = " ".join(str(item).split())
            if text and text not in issues:
                issues.append(text[:240])
        issues = issues[:18]

    changed = html.strip() != current["html"].strip()
    if changed:
        try:
            updated = store.save_generated(
                site_id,
                user.id,
                job_id,
                html=html,
                provider=answer.provider,
                model=answer.model,
            )
            updated = store.mark_reviewed(site_id, user.id, changed=True)
        except (LookupError, ValueError) as exc:
            _raise(exc)
        notes = [
            (
                "Looked at the 1440px and 390px screenshots and polished the app."
                if is_app
                else "Looked at the 1440px and 390px screenshots and polished the site."
            )
            if used_vision
            else (
                "Applied fixes from the browser audit and app review."
                if is_app
                else "Applied fixes from the browser audit and design review."
            )
        ]
    else:
        updated = store.mark_reviewed(site_id, user.id, changed=False)
        notes = [
            (
                "Reviewed the 1440px and 390px screenshots; no layout fixes were needed."
                if used_vision
                else "Reviewed with the browser audit; no layout fixes were needed."
            )
        ]
    if retried:
        notes.append(
            "Ran a second app-bar pass to strengthen a thin or unfinished result."
            if is_app
            else "Ran a second award-bar pass to strengthen a thin or flat result."
        )
    if guide_missing:
        notes.append(
            f"The live 3D guide check still lists {len(guide_missing)} missing item(s); fix them before publishing."
        )
    if remaining:
        notes.append(
            f"{len(remaining)} design-bar check(s) still remain; run Check again or ask for changes."
        )
    taste_result = check_design_taste(str(html or ""), kind=kind)
    taste_lines = _taste_lines(taste_result)
    if taste_lines:
        for line in taste_lines:
            if line not in issues:
                issues.append(line[:240])
        issues = issues[:24]
        notes.append(
            f"Design taste check needs work: {len(taste_lines)} violation(s) remain. "
            "Fix them with a follow-up change before publishing."
        )
    updated = dict(updated)
    updated["design_taste"] = taste_result
    return SiteReviewOut(
        site=BuiltSiteOut(**updated),
        reviewed=True,
        changed=changed,
        notes=notes,
        issues=issues,
        used_vision=used_vision,
        design_taste=taste_result,
    )


@router.post("/{site_id}/merge/conflict", response_model=BuiltSiteOut)
def choose_site_merge_conflict(
    site_id: str,
    payload: SiteConflictChoiceIn,
    store: BuiltSiteStore = Depends(get_built_site_store),
    user: AuthUser = Depends(get_current_user),
) -> BuiltSiteOut:
    """Pick the hand or generated text for one conflicting block."""
    _owned(store, site_id, user.id)
    try:
        site = store.choose_conflict(site_id, user.id, payload.block_id, payload.choice)
    except (LookupError, ValueError) as exc:
        _raise(exc)
    return BuiltSiteOut(**site)


@router.post("/{site_id}/merge/dismiss", response_model=BuiltSiteOut)
def dismiss_site_merge(
    site_id: str,
    store: BuiltSiteStore = Depends(get_built_site_store),
    user: AuthUser = Depends(get_current_user),
) -> BuiltSiteOut:
    """Close the merge summary after the owner has seen it."""
    _owned(store, site_id, user.id)
    try:
        site = store.dismiss_merge(site_id, user.id)
    except (LookupError, ValueError) as exc:
        _raise(exc)
    return BuiltSiteOut(**site)


@router.post("/{site_id}/images", response_model=SiteImageOut)
def generate_site_image(
    site_id: str,
    payload: SiteImageIn,
    request: Request,
    store: BuiltSiteStore = Depends(get_built_site_store),
    user: AuthUser = Depends(get_current_user),
) -> SiteImageOut:
    """Build one real photo for a section and store it as a stable asset."""
    current = _owned(store, site_id, user.id)
    if current["status"] != "ready":
        raise HTTPException(
            status_code=409, detail="This build failed. Build the site again instead."
        )
    image_store = ImageStore(store.path)
    existing = image_store.count_for_site(site_id)
    if existing >= MAX_SITE_IMAGES:
        raise HTTPException(
            status_code=409,
            detail=(
                f"This site already has {MAX_SITE_IMAGES} generated images. "
                "Delete one or keep the current images."
            ),
        )
    section = _clean_image_section(payload.section)
    prompt = _image_prompt_for_site(current, section, payload.prompt)
    alt = _image_alt_for_site(current, section, payload.alt)
    width = max(256, min(int(payload.width), 1536))
    height = max(256, min(int(payload.height), 1536))
    try:
        record = _generate_and_store_asset(
            image_store=image_store,
            user_id=user.id,
            site_id=site_id,
            site=current,
            section=section,
            prompt=prompt,
            alt=alt,
            width=width,
            height=height,
            base_url=_public_base(request),
            style=payload.style,
            seed=payload.seed,
        )
    except ImageGenerationError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except Exception:  # noqa: BLE001 - keep the endpoint safe on any provider fault
        logger.exception("Image generation failed for site %s", site_id)
        raise HTTPException(
            status_code=502, detail="Could not generate an image right now."
        ) from None

    inserted = False
    if payload.insert:
        figure = _photo_figure(
            record["url"], record["alt_text"], record["width"], record["height"]
        )
        new_html, inserted = _insert_image_into_section(current["html"], section, figure)
        if inserted:
            new_html = sanitize_site_html(new_html, str(current.get("prompt") or ""))
            try:
                current = store.save_html(site_id, user.id, new_html)
            except (LookupError, ValueError) as exc:
                _raise(exc)
    asset = SiteImageAssetOut(
        id=str(record["id"]),
        url=str(record["url"]),
        alt=str(record["alt_text"]),
        section=str(record["section"]),
        prompt=str(record["prompt"]),
        width=int(record["width"]),
        height=int(record["height"]),
        size_bytes=int(record["size_bytes"]),
        provider=str(record["provider"]),
        mime_type=str(record["mime_type"]),
    )
    return SiteImageOut(
        asset=asset,
        site=BuiltSiteOut(**current),
        inserted=inserted,
        count=image_store.count_for_site(site_id),
        limit=MAX_SITE_IMAGES,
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
    current = store.get(site_id, user.id)
    if current is None:
        raise HTTPException(status_code=404, detail="That site is not in your account.")
    if cloudflare_service.cloudflare_configured():
        if current.get("domain_worker_domain_id"):
            try:
                cloudflare_service.detach_worker_domain(
                    str(current["domain_worker_domain_id"])
                )
            except CloudflareError as exc:
                raise _cloudflare_http_error(exc) from exc
        if (
            current.get("worker_name")
            and current.get("publish_provider") == "cloudflare_worker"
        ):
            try:
                cloudflare_service.delete_worker(str(current["worker_name"]))
            except CloudflareError as exc:
                raise _cloudflare_http_error(exc) from exc
    if not store.delete(site_id, user.id):
        raise HTTPException(status_code=404, detail="That site is not in your account.")
    try:
        ImageStore(store.path).delete_for_site(site_id)
    except Exception:  # noqa: BLE001 - the site is already deleted
        logger.exception("Could not delete image assets for site %s", site_id)
    try:
        from app.services.researcher_store import ResearcherStore

        ResearcherStore(store.path).clear_site_links_for_site(user.id, site_id)
    except Exception:  # noqa: BLE001 - the deleted site is already gone
        logger.exception("Could not clear Researcher links for deleted site %s", site_id)


@router.get("/{site_id}/checklist", response_model=LaunchChecklistOut)
def get_site_checklist(
    site_id: str,
    store: BuiltSiteStore = Depends(get_built_site_store),
    user: AuthUser = Depends(get_current_user),
) -> LaunchChecklistOut:
    current = _ensure_checked(store, _owned(store, site_id, user.id), user.id)
    if current["status"] != "ready" or not current.get("checklist"):
        result = evaluate_build("", kind=str(current.get("kind") or "site"))
        result["launch_ready"] = False
        return LaunchChecklistOut(**result)
    return LaunchChecklistOut(**current["checklist"])


@router.post("/{site_id}/checklist/run", response_model=LaunchChecklistOut)
def run_site_checklist(
    site_id: str,
    store: BuiltSiteStore = Depends(get_built_site_store),
    user: AuthUser = Depends(get_current_user),
) -> LaunchChecklistOut:
    current = _owned(store, site_id, user.id)
    if current["status"] != "ready":
        raise HTTPException(
            status_code=409, detail="This build failed. Build it again before checking it."
        )
    updated = store.refresh_checklist(site_id, user.id)
    return LaunchChecklistOut(**updated["checklist"])


@router.post("/{site_id}/checklist/fix", response_model=SiteChecklistFixOut)
def fix_site_checklist(
    site_id: str,
    store: BuiltSiteStore = Depends(get_built_site_store),
    user: AuthUser = Depends(get_current_user),
) -> SiteChecklistFixOut:
    current = _owned(store, site_id, user.id)
    if current["status"] != "ready":
        raise HTTPException(
            status_code=409, detail="This build failed. Build it again before fixing it."
        )
    kind = str(current.get("kind") or "site")
    html, fixed_ids = fix_safe_gaps(str(current.get("html") or ""), kind=kind)
    if html.strip() != str(current.get("html") or "").strip():
        try:
            updated = store.save_html(site_id, user.id, html)
        except (LookupError, ValueError) as exc:
            _raise(exc)
    else:
        updated = _ensure_checked(store, current, user.id)
    checklist = updated.get("checklist") or evaluate_build("", kind=kind)
    points = checklist.get("points", [])
    risky = [
        int(point["id"])
        for point in points
        if not point.get("passed") and not point.get("auto_fixable")
    ]
    return SiteChecklistFixOut(
        site=BuiltSiteOut(**updated),
        checklist=LaunchChecklistOut(**checklist),
        fixed_ids=fixed_ids,
        remaining_required=list(checklist.get("required_failed", [])),
        remaining_recommended=list(checklist.get("recommended_failed", [])),
        risky_gaps=risky,
    )


@router.post("/{site_id}/launch-ready", response_model=BuiltSiteOut)
def mark_site_launch_ready(
    site_id: str,
    store: BuiltSiteStore = Depends(get_built_site_store),
    user: AuthUser = Depends(get_current_user),
) -> BuiltSiteOut:
    current = _ensure_checked(store, _owned(store, site_id, user.id), user.id)
    if current["status"] != "ready":
        raise HTTPException(
            status_code=409, detail="This build failed, so it cannot be marked launch-ready."
        )
    checklist = current.get("checklist") or {}
    if not checklist.get("launch_ready"):
        failed_titles = [
            point["title"]
            for point in checklist.get("points", [])
            if point.get("severity") == "required" and not point.get("passed")
        ]
        raise HTTPException(
            status_code=409,
            detail={
                "message": "This build is not launch-ready. Fix the required checklist points first.",
                "required_failed": checklist.get("required_failed", []),
                "failed_titles": failed_titles,
            },
        )
    if clean_kind(current.get("kind")) == "site":
        guide = evaluate_guide(str(current.get("html") or ""))
        if not guide["passed"]:
            raise HTTPException(
                status_code=409, detail=guide_failure_message(guide["missing"])
            )
    try:
        updated = store.mark_launch_ready(site_id, user.id)
    except (LookupError, ValueError) as exc:
        _raise(exc)
    return BuiltSiteOut(**updated)


@router.post("/{site_id}/publish", response_model=BuiltSiteOut)
def publish_built_site(
    site_id: str,
    payload: CostApprovalIn | None = None,
    store: BuiltSiteStore = Depends(get_built_site_store),
    user: AuthUser = Depends(get_current_user),
) -> BuiltSiteOut:
    current = _ensure_checked(store, _owned(store, site_id, user.id), user.id)
    return BuiltSiteOut(
        **publish_site_now(
            store, current, user.id, bool(payload and payload.approve_cost)
        )
    )


@router.post("/{site_id}/unpublish", response_model=BuiltSiteOut)
def unpublish_built_site(
    site_id: str,
    store: BuiltSiteStore = Depends(get_built_site_store),
    user: AuthUser = Depends(get_current_user),
) -> BuiltSiteOut:
    current = _owned(store, site_id, user.id)
    if cloudflare_service.cloudflare_configured() and current.get("worker_name"):
        if current.get("domain_worker_domain_id"):
            try:
                cloudflare_service.detach_worker_domain(
                    str(current["domain_worker_domain_id"])
                )
            except CloudflareError as exc:
                raise _cloudflare_http_error(exc) from exc
        try:
            cloudflare_service.delete_worker(str(current["worker_name"]))
        except CloudflareError as exc:
            raise _cloudflare_http_error(exc) from exc
    try:
        site = store.unpublish(site_id, user.id)
    except (LookupError, ValueError) as exc:
        _raise(exc)
    return BuiltSiteOut(**site)


@router.patch("/{site_id}/worker-name", response_model=BuiltSiteOut)
def update_worker_name(
    site_id: str,
    payload: SiteWorkerNameIn,
    store: BuiltSiteStore = Depends(get_built_site_store),
    user: AuthUser = Depends(get_current_user),
) -> BuiltSiteOut:
    current = _owned(store, site_id, user.id)
    try:
        name = cloudflare_service.clean_worker_name(payload.worker_name)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    old_name = str(current.get("worker_name") or "")
    if name == old_name:
        return BuiltSiteOut(**current)
    _ensure_worker_name_available(store, name, site_id, old_name)
    new_url = cloudflare_service.worker_url(name)
    if (
        current.get("published")
        and current.get("publish_provider") == "cloudflare_worker"
        and old_name
        and cloudflare_service.cloudflare_configured()
    ):
        try:
            rename_kwargs: dict[str, Any] = {
                "title": str(current["title"]),
                "site_id": str(current["id"]),
            }
            if current.get("kind") == "app":
                rename_kwargs["allow_same_origin"] = True
            cloudflare_service.deploy_site_worker(
                name,
                str(current["html"]),
                **rename_kwargs,
            )
        except CloudflareError as exc:
            raise _cloudflare_http_error(exc) from exc
        custom_domain = str(current.get("custom_domain") or "")
        zone_id = str(current.get("domain_zone_id") or "")
        zone_name = str(current.get("domain_zone_name") or "")
        domain_id = str(current.get("domain_worker_domain_id") or "")
        domain_status = str(current.get("domain_status") or "")
        moved_domain = False
        new_domain_id = domain_id
        if custom_domain and zone_id and (domain_id or domain_status == "live"):
            detached = False
            try:
                if domain_id:
                    cloudflare_service.detach_worker_domain(domain_id)
                    detached = True
                attached = cloudflare_service.attach_worker_domain(
                    name, custom_domain, zone_id, zone_name
                )
                new_domain_id = str(attached.get("id") or "")
                moved_domain = True
            except CloudflareError as exc:
                if detached:
                    try:
                        cloudflare_service.attach_worker_domain(
                            old_name, custom_domain, zone_id, zone_name
                        )
                    except CloudflareError:
                        pass
                try:
                    cloudflare_service.delete_worker(name)
                except CloudflareError:
                    pass
                raise _cloudflare_http_error(exc) from exc
        try:
            updated = store.save_worker_name(
                site_id, user.id, name, worker_url=new_url
            )
            updated = store.record_publish(
                site_id,
                user.id,
                provider="cloudflare_worker",
                worker_name=name,
                worker_url=new_url,
                status="live",
                error=None,
                last_published_at=_now(),
            )
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        if custom_domain and zone_id and moved_domain:
            now = _now()
            updated = store.set_domain(
                site_id,
                user.id,
                custom_domain=custom_domain,
                status="live",
                zone_id=zone_id,
                zone_name=zone_name,
                worker_domain_id=new_domain_id,
                records=[],
                error=None,
                checked_at=now,
                connected_at=current.get("domain_connected_at") or now,
            )
        elif custom_domain and not zone_id:
            updated = store.set_domain(
                site_id,
                user.id,
                custom_domain=custom_domain,
                status="pending_dns",
                zone_id="",
                zone_name="",
                worker_domain_id="",
                records=_domain_records(custom_domain, name),
                error=None,
                checked_at=_now(),
                connected_at=None,
            )
        try:
            cloudflare_service.delete_worker(old_name)
        except CloudflareError as exc:
            logger.warning(
                "Old worker %s could not be deleted after rename: %s",
                old_name,
                exc,
            )
        return BuiltSiteOut(**updated)
    try:
        updated = store.save_worker_name(site_id, user.id, name, worker_url=new_url)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    custom_domain = str(updated.get("custom_domain") or "")
    if custom_domain and not str(updated.get("domain_zone_id") or ""):
        updated = store.set_domain(
            site_id,
            user.id,
            custom_domain=custom_domain,
            status="pending_dns",
            zone_id="",
            zone_name="",
            worker_domain_id="",
            records=_domain_records(custom_domain, name),
            error=None,
            checked_at=_now(),
            connected_at=None,
        )
    return BuiltSiteOut(**updated)


@router.post("/{site_id}/domain", response_model=SiteDomainOut)
def connect_site_domain(
    site_id: str,
    payload: SiteDomainIn,
    store: BuiltSiteStore = Depends(get_built_site_store),
    user: AuthUser = Depends(get_current_user),
) -> SiteDomainOut:
    current = _owned(store, site_id, user.id)
    if current["status"] != "ready":
        raise HTTPException(
            status_code=409, detail="Only a finished site can connect a domain."
        )
    if (
        not current.get("published")
        or current.get("publish_provider") != "cloudflare_worker"
        or current.get("publish_status") != "live"
        or not current.get("worker_name")
    ):
        raise HTTPException(
            status_code=409,
            detail="Publish the site to Cloudflare Workers before connecting a domain.",
        )
    try:
        domain = cloudflare_service.clean_domain(payload.domain)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    worker_name = str(current["worker_name"])
    if domain == cloudflare_service.worker_hostname(worker_name):
        raise HTTPException(
            status_code=422,
            detail=(
                "That is already the site's Worker address. Enter the customer's own domain."
            ),
        )
    existing_domain = str(current.get("custom_domain") or "")
    if existing_domain and existing_domain != domain:
        raise HTTPException(
            status_code=409,
            detail=(
                "This site already has a custom domain. Remove it before connecting a "
                "different domain."
            ),
        )
    owner = store.domain_owner(domain, exclude_site_id=site_id)
    if owner is not None:
        raise HTTPException(
            status_code=409,
            detail=(
                "That domain is already connected to another site. Remove it there first."
            ),
        )
    if not cloudflare_service.cloudflare_configured():
        raise HTTPException(
            status_code=503,
            detail="Cloudflare Workers is not configured. Set CLOUDFLARE_API_TOKEN on the server.",
        )
    guard = MoneyGuard(store.path)
    decision = guard.start(
        user_id=user.id,
        kind="custom_domain",
        label=f"Connect {domain}",
        estimate_cents=CUSTOM_DOMAIN_CENTS,
        service="Cloudflare Workers",
        approve=bool(payload.approve_cost),
    )
    if not decision["run"]:
        raise HTTPException(status_code=409, detail=cost_guard_detail(decision))
    domain_cost = public_cost({**decision, "status": "succeeded"})
    with guard.tracking(decision):
        try:
            zone = cloudflare_service.find_zone(domain)
        except CloudflareError as exc:
            raise _cloudflare_http_error(exc) from exc
        now = _now()
        if zone is not None:
            zone_id = str(zone.get("id") or "").strip()
            zone_name = str(zone.get("name") or "").strip().lower()
            zone_nameservers = _zone_nameservers(zone)
            if not _zone_is_active(zone):
                records = _nameserver_records(domain, zone_nameservers)
                updated = store.set_domain(
                    site_id,
                    user.id,
                    custom_domain=domain,
                    status="pending_dns",
                    zone_id=zone_id,
                    zone_name=zone_name,
                    worker_domain_id="",
                    records=records,
                    error=None,
                    checked_at=now,
                    connected_at=None,
                )
                return _domain_response(
                    updated,
                    cost=domain_cost,
                    message=(
                        "Cloudflare has the zone, but its nameservers are not active yet. "
                        "Update the registrar to the nameservers below, then press Check again."
                        if zone_nameservers
                        else "Cloudflare has the zone, but it is not active yet. Activate it "
                        "in Cloudflare, then press Check again."
                    ),
                    zone_in_account=True,
                    nameservers=zone_nameservers,
                )
            updated = _attach_domain_for_site(store, current, user.id, domain, zone)
            return _domain_response(
                updated,
                cost=domain_cost,
                message="Domain is connected. Cloudflare DNS is handled automatically.",
                zone_in_account=True,
                nameservers=zone_nameservers,
            )
        records = _domain_records(domain, worker_name)
        updated = store.set_domain(
            site_id,
            user.id,
            custom_domain=domain,
            status="pending_dns",
            zone_id="",
            zone_name="",
            worker_domain_id="",
            records=records,
            error=None,
            checked_at=now,
            connected_at=None,
        )
        return _domain_response(
            updated,
            cost=domain_cost,
            message=(
                "Add the DNS record below at the customer's registrar, then press Check again. "
                "If it does not load over HTTPS, add the domain in Cloudflare and use the "
                "nameservers route."
            ),
            zone_in_account=False,
        )


@router.get("/{site_id}/domain/status", response_model=SiteDomainOut)
def site_domain_status(
    site_id: str,
    store: BuiltSiteStore = Depends(get_built_site_store),
    user: AuthUser = Depends(get_current_user),
) -> SiteDomainOut:
    current = _owned(store, site_id, user.id)
    domain = str(current.get("custom_domain") or "")
    if not domain:
        return _domain_response(current)
    worker_name = str(current.get("worker_name") or "")
    status = str(current.get("domain_status") or "pending_dns")
    if status == "live":
        return _domain_response(
            current,
            message="Domain is connected.",
            zone_in_account=bool(current.get("domain_zone_id")),
        )
    if status == "unpublished":
        return _domain_response(current)
    if not current.get("published") or not worker_name:
        return _domain_response(
            current,
            message="Publish the site to Cloudflare Workers before checking this domain.",
        )
    if not cloudflare_service.cloudflare_configured():
        raise HTTPException(
            status_code=503,
            detail="Cloudflare Workers is not configured. Set CLOUDFLARE_API_TOKEN on the server.",
        )
    try:
        zone = cloudflare_service.find_zone(domain)
    except CloudflareError as exc:
        raise _cloudflare_http_error(exc) from exc
    now = _now()
    if zone is not None:
        zone_id = str(zone.get("id") or "")
        zone_name = str(zone.get("name") or "")
        zone_nameservers = _zone_nameservers(zone)
        if not _zone_is_active(zone):
            records = (
                _nameserver_records(domain, zone_nameservers)
                if zone_nameservers
                else (current.get("domain_dns_records") or [])
            )
            updated = store.set_domain(
                site_id,
                user.id,
                custom_domain=domain,
                status="pending_dns",
                zone_id=zone_id,
                zone_name=zone_name,
                worker_domain_id="",
                records=records,
                error=None,
                checked_at=now,
                connected_at=None,
            )
            return _domain_response(
                updated,
                message=(
                    "Cloudflare has the zone, but its nameservers are not active yet. "
                    "Update the registrar to the nameservers below, then press Check again."
                    if zone_nameservers
                    else "Cloudflare has the zone, but it is not active yet. Activate it "
                    "in Cloudflare, then press Check again."
                ),
                zone_in_account=True,
                nameservers=zone_nameservers,
            )
        try:
            existing = cloudflare_service.find_worker_domain(domain)
            if existing and str(existing.get("service") or "") != worker_name:
                raise HTTPException(
                    status_code=409,
                    detail=(
                        "That domain is already connected to another Worker "
                        f"({existing.get('service')})."
                    ),
                )
            if existing and str(existing.get("service") or "") == worker_name:
                attached = existing
            else:
                attached = cloudflare_service.attach_worker_domain(
                    worker_name, domain, zone_id, zone_name
                )
        except CloudflareError as exc:
            updated = store.set_domain(
                site_id,
                user.id,
                custom_domain=domain,
                status="failed",
                zone_id=zone_id,
                zone_name=zone_name,
                worker_domain_id="",
                records=current.get("domain_dns_records") or [],
                error=str(exc),
                checked_at=now,
                connected_at=None,
            )
            return _domain_response(
                updated,
                message="Cloudflare could not connect this domain yet.",
                error=str(exc),
                zone_in_account=True,
                nameservers=zone_nameservers,
            )
        updated = store.set_domain(
            site_id,
            user.id,
            custom_domain=domain,
            status="live",
            zone_id=zone_id,
            zone_name=zone_name,
            worker_domain_id=str(attached.get("id") or ""),
            records=[],
            error=None,
            checked_at=now,
            connected_at=now,
        )
        return _domain_response(
            updated,
            message="Domain is connected. Cloudflare DNS is handled automatically.",
            zone_in_account=True,
            nameservers=zone_nameservers,
        )
    try:
        resolved = cloudflare_service.dns_points_to_worker(domain, worker_name)
    except Exception:  # noqa: BLE001 - a DNS lookup failure stays pending
        resolved = False
    if resolved:
        try:
            serves_site = cloudflare_service.custom_domain_serves_site(
                domain, str(current.get("title") or "")
            )
        except Exception:  # noqa: BLE001 - a probe failure stays pending
            serves_site = False
        if serves_site:
            updated = store.set_domain(
                site_id,
                user.id,
                custom_domain=domain,
                status="live",
                zone_id="",
                zone_name="",
                worker_domain_id="",
                records=[],
                error=None,
                checked_at=now,
                connected_at=now,
            )
            return _domain_response(
                updated,
                message="Domain is connected and serving your site over HTTPS.",
                zone_in_account=False,
            )
        records = _domain_records(domain, worker_name)
        updated = store.set_domain(
            site_id,
            user.id,
            custom_domain=domain,
            status="pending_dns",
            zone_id="",
            zone_name="",
            worker_domain_id="",
            records=records,
            error=None,
            checked_at=now,
            connected_at=None,
        )
        return _domain_response(
            updated,
            message=(
                "The CNAME points to your Worker, but the domain is not serving the site "
                "over HTTPS yet. Cloudflare Workers custom domains need Cloudflare DNS: "
                "add the domain in this Cloudflare account and use the nameservers route, "
                "then press Check again."
            ),
            zone_in_account=False,
        )
    records = _domain_records(domain, worker_name)
    updated = store.set_domain(
        site_id,
        user.id,
        custom_domain=domain,
        status="pending_dns",
        zone_id="",
        zone_name="",
        worker_domain_id="",
        records=records,
        error=None,
        checked_at=now,
        connected_at=None,
    )
    return _domain_response(
        updated,
        message=(
            "DNS is not pointing to your Worker yet. Add the record below, then press "
            "Check again."
        ),
        zone_in_account=False,
    )


@router.delete("/{site_id}/domain", response_model=SiteDomainOut)
def remove_site_domain(
    site_id: str,
    store: BuiltSiteStore = Depends(get_built_site_store),
    user: AuthUser = Depends(get_current_user),
) -> SiteDomainOut:
    current = _owned(store, site_id, user.id)
    domain = str(current.get("custom_domain") or "")
    if not domain:
        return _domain_response(current)
    domain_id = str(current.get("domain_worker_domain_id") or "")
    zone_id = str(current.get("domain_zone_id") or "")
    if cloudflare_service.cloudflare_configured() and (domain_id or zone_id):
        try:
            if not domain_id:
                existing = cloudflare_service.find_worker_domain(domain)
                if existing and str(existing.get("service") or "") == str(
                    current.get("worker_name") or ""
                ):
                    domain_id = str(existing.get("id") or "")
            if domain_id:
                cloudflare_service.detach_worker_domain(domain_id)
        except CloudflareError as exc:
            raise _cloudflare_http_error(exc) from exc
    updated = store.clear_domain(site_id, user.id)
    return _domain_response(updated, message="Custom domain removed.")


@router.post("/{site_id}/watches", response_model=BuiltSiteOut, status_code=201)
def add_site_watch(
    site_id: str,
    payload: SiteWatchIn,
    store: BuiltSiteStore = Depends(get_built_site_store),
    user: AuthUser = Depends(get_current_user),
) -> BuiltSiteOut:
    current = _owned(store, site_id, user.id)
    if current["status"] != "ready":
        raise HTTPException(
            status_code=409, detail="Only a finished site can watch products."
        )
    if current.get("kind") == "app":
        raise HTTPException(
            status_code=409, detail="Sale watch is for websites, not apps."
        )
    try:
        url = clean_watch_url(payload.url)
        name = clean_watch_name(payload.name, url)
        site = store.add_watch(site_id, user.id, name=name, url=url)
    except (LookupError, ValueError) as exc:
        _raise(exc)
    return BuiltSiteOut(**site)


@router.patch("/{site_id}/watches/{watch_id}", response_model=BuiltSiteOut)
def update_site_watch(
    site_id: str,
    watch_id: str,
    payload: SiteWatchIn,
    store: BuiltSiteStore = Depends(get_built_site_store),
    user: AuthUser = Depends(get_current_user),
) -> BuiltSiteOut:
    _owned(store, site_id, user.id)
    try:
        url = clean_watch_url(payload.url)
        name = clean_watch_name(payload.name, url)
        site = store.update_watch(
            watch_id, site_id, user.id, name=name, url=url
        )
    except (LookupError, ValueError) as exc:
        _raise(exc)
    return BuiltSiteOut(**site)


@router.delete("/{site_id}/watches/{watch_id}", response_model=BuiltSiteOut)
def delete_site_watch(
    site_id: str,
    watch_id: str,
    store: BuiltSiteStore = Depends(get_built_site_store),
    user: AuthUser = Depends(get_current_user),
) -> BuiltSiteOut:
    _owned(store, site_id, user.id)
    if not store.delete_watch(watch_id, site_id, user.id):
        raise HTTPException(
            status_code=404, detail="That watched product is not on this site."
        )
    return BuiltSiteOut(**store.get(site_id, user.id))  # type: ignore[arg-type]


@router.post("/{site_id}/watches/check", response_model=SiteWatchCheckOut)
def check_site_watches_now(
    site_id: str,
    store: BuiltSiteStore = Depends(get_built_site_store),
    gateway: ModelGateway = Depends(get_gateway),
    user: AuthUser = Depends(get_current_user),
) -> SiteWatchCheckOut:
    current = _owned(store, site_id, user.id)
    if current["status"] != "ready":
        raise HTTPException(
            status_code=409, detail="Only a finished site can watch products."
        )
    if current.get("kind") == "app":
        raise HTTPException(
            status_code=409, detail="Sale watch is for websites, not apps."
        )
    try:
        result = check_site_watches(
            store,
            site_id,
            user.id,
            gateway=gateway,
            republish_fn=lambda updated: republish_site_for_watch(
                store, site_id, user.id
            ),
        )
    except (LookupError, ValueError) as exc:
        _raise(exc)
    return SiteWatchCheckOut(**result)


@public_router.get("/s/assets/{asset_id}")
def serve_generated_image(
    asset_id: str,
    store: BuiltSiteStore = Depends(get_built_site_store),
) -> Response:
    """Serve one stored generated image at its stable public URL."""
    if not re.fullmatch(r"[a-f0-9]{16,64}", asset_id or ""):
        raise HTTPException(status_code=404, detail="That image was not found.")
    asset = ImageStore(store.path).get_image(asset_id)
    if asset is None:
        raise HTTPException(status_code=404, detail="That image was not found.")
    return Response(
        content=asset["content"],
        media_type=str(asset["mime_type"]),
        headers={
            "Cache-Control": "public, max-age=31536000, immutable",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; sandbox",
        },
    )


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
