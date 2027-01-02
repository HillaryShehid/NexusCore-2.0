"""Owner-only API for monthly client add-ons, plus public widget and webhook.

Four add-ons for local-business clients: missed-call text-back, a website chat
helper that books real appointments, review request texts after a finished job,
and a social post planner. Anything that needs an SMS account reports plainly
that SMS is not connected yet and queues the text instead of faking a send.
"""

from __future__ import annotations

import html as html_lib
import json
import logging
import re
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from app.api.auth import AuthUser, get_current_user
from app.api.chat import get_gateway
from app.core.config import settings
from app.services import image_generation, sms_provider
from app.services.built_site_store import BuiltSiteStore
from app.services.client_addons_store import (
    DEFAULT_MISSED_TEMPLATE,
    ClientAddonsStore,
)
from app.services.image_generation import ImageGenerationError
from app.services.image_store import ImageStore
from app.services.model_gateway import (
    ModelGateway,
    ProviderBusyError,
    ProviderError,
)

logger = logging.getLogger("nexuscore.client_addons")

router = APIRouter(
    prefix="/client-addons", tags=["client-addons"]
)
public_router = APIRouter(tags=["client-addons-public"])

WIDGET_PATH = Path(__file__).resolve().parents[1] / "resources" / "client_chat_widget.js"


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


router.dependencies.append(Depends(_no_store))


@lru_cache(maxsize=4)
def _store_for(path: str) -> ClientAddonsStore:
    return ClientAddonsStore(path)


def get_client_addons_store() -> ClientAddonsStore:
    return _store_for(settings.database_path)


def _require_owner(user: AuthUser) -> None:
    if not user.is_admin:
        raise HTTPException(
            status_code=403,
            detail="Only the owner can open and change Client add-ons.",
        )


def _raise(exc: Exception) -> None:
    if isinstance(exc, LookupError):
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if isinstance(exc, ValueError):
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    raise HTTPException(status_code=400, detail=str(exc)) from exc


# --------------------------------------------------------------- site info
def _clean_site_html(document: str) -> str:
    text = re.sub(r"<script.*?</script>|<style.*?</style>", " ", document, flags=re.I | re.S)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html_lib.unescape(text)
    return " ".join(text.split())[:4000]


def _site_text(store: ClientAddonsStore, client: dict[str, Any]) -> str:
    saved = str(client.get("site_info") or "").strip()
    if saved:
        return saved[:4000]
    site_id = client.get("site_id")
    if not site_id:
        return ""
    site = BuiltSiteStore(store.path).get(site_id, str(client.get("user_id") or ""))
    if site is None:
        return ""
    return _clean_site_html(str(site.get("html") or ""))


# ------------------------------------------------------------- chat helper
BOOKING_WORDS = re.compile(
    r"\b(book|booking|appointment|appointments|schedule|reserve|reservation|"
    r"available|availability|slot|slots|open times?)\b",
    re.IGNORECASE,
)
HUMAN_WORDS = re.compile(
    r"\b(human|person|someone|manager|owner|speak to|talk to|call me|"
    r"callback|complaint|refund)\b",
    re.IGNORECASE,
)
STOP_WORDS = {
    "the", "and", "for", "are", "you", "your", "with", "what", "when", "where",
    "this", "that", "have", "does", "can", "how", "about", "from", "they",
    "there", "will", "would", "could", "should", "please", "hello", "hi",
}


def _chat_reply(
    client: dict[str, Any], message: str, site_text: str, slots: list[str]
) -> dict[str, Any]:
    """Answer only from saved site info and booking slots, or ask a human."""
    text = " ".join((message or "").split())[:1000]
    lower = text.lower()
    name = str(client.get("name") or "the business")
    phone = str(client.get("phone") or "")
    if HUMAN_WORDS.search(lower):
        return {
            "reply": f"I will ask a person from {name} to follow up with you.",
            "needs_human": True,
            "booking": False,
            "slots": slots,
        }
    if BOOKING_WORDS.search(lower):
        if slots:
            reply = (
                f"I can help you book with {name}. Pick an open time below and "
                "press Save appointment. It is saved only after that step."
            )
            return {
                "reply": reply,
                "needs_human": False,
                "booking": True,
                "slots": slots,
            }
        call_line = f" Call {phone} and a person will help you." if phone else ""
        return {
            "reply": (
                f"No booking times are open right now.{call_line} "
                "I will ask a person to follow up."
            ),
            "needs_human": True,
            "booking": False,
            "slots": [],
        }
    words = {
        word for word in re.findall(r"[a-z0-9']{3,}", lower) if word not in STOP_WORDS
    }
    best = ""
    best_score = 0
    if words and site_text:
        for sentence in re.split(r"(?<=[.!?])\s+", site_text):
            cleaned = " ".join(sentence.split())
            if len(cleaned) < 20:
                continue
            sentence_words = set(re.findall(r"[a-z0-9']{3,}", cleaned.lower()))
            score = 0
            for word in words:
                stem = word[:4]
                if any(
                    item == word
                    or (len(stem) >= 4 and item.startswith(stem))
                    for item in sentence_words
                ):
                    score += 1
            if score > best_score:
                best = cleaned
                best_score = score
    if best:
        return {
            "reply": f"From the {name} website: {best[:320]}",
            "needs_human": False,
            "booking": False,
            "slots": slots,
        }
    if phone and re.search(r"\b(phone|number|call)\b", lower):
        return {
            "reply": f"You can reach {name} at {phone}.",
            "needs_human": False,
            "booking": False,
            "slots": slots,
        }
    return {
        "reply": (
            "I am not sure about that, so I will ask a person from "
            f"{name} to follow up with you."
        ),
        "needs_human": True,
        "booking": False,
        "slots": slots,
    }


# ------------------------------------------------------------ owner models
class ClientCreateIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    phone: str | None = Field(default=None, max_length=40)
    google_review_url: str | None = Field(default=None, max_length=500)
    missed_call_template: str | None = Field(default=None, max_length=600)
    booking_slots: list[str] | str | None = None
    site_info: str | None = Field(default=None, max_length=8000)
    site_id: str | None = Field(default=None, max_length=64)


class ClientUpdateIn(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    phone: str | None = Field(default=None, max_length=40)
    google_review_url: str | None = Field(default=None, max_length=500)
    missed_call_template: str | None = Field(default=None, max_length=600)
    booking_slots: list[str] | str | None = None
    site_info: str | None = Field(default=None, max_length=8000)
    site_id: str | None = Field(default=None, max_length=64)


class JobDoneIn(BaseModel):
    customer_name: str = Field(default="", max_length=120)
    customer_phone: str = Field(default="", max_length=40)
    job_note: str = Field(default="", max_length=1000)


class SocialGenerateIn(BaseModel):
    start_date: str | None = Field(default=None, max_length=10)
    post_count: int = Field(default=12, ge=1, le=31)
    focus: str | None = Field(default=None, max_length=400)


class SocialUpdateIn(BaseModel):
    caption: str | None = Field(default=None, max_length=2000)
    image_prompt: str | None = Field(default=None, max_length=800)
    post_date: str | None = Field(default=None, max_length=10)


class WidgetChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=1000)
    history: list[dict[str, str]] | None = None


class WidgetBookingIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    phone: str = Field(default="", max_length=40)
    email: str = Field(default="", max_length=200)
    service: str = Field(default="", max_length=160)
    slot: str = Field(min_length=1, max_length=80)
    notes: str = Field(default="", max_length=1000)


# ------------------------------------------------------------ owner routes
@router.get("/overview")
def addons_overview(
    store: ClientAddonsStore = Depends(get_client_addons_store),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    _require_owner(user)
    return {
        "provider": sms_provider.provider_state(),
        "clients": store.list_clients(user.id),
        "bookings": store.list_bookings(user.id),
        "missed_calls": store.list_missed_calls(user.id),
        "review_requests": store.list_review_requests(user.id),
        "social_posts": store.list_social_posts(user.id),
    }


@router.post("/clients", status_code=201)
def add_client(
    payload: ClientCreateIn,
    store: ClientAddonsStore = Depends(get_client_addons_store),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    _require_owner(user)
    try:
        return store.create_client(
            user.id,
            name=payload.name,
            phone=payload.phone,
            google_review_url=payload.google_review_url,
            missed_call_template=payload.missed_call_template,
            booking_slots=payload.booking_slots,
            site_info=payload.site_info,
            site_id=payload.site_id,
        )
    except (LookupError, ValueError) as exc:
        _raise(exc)
        raise


@router.patch("/clients/{client_id}")
def change_client(
    client_id: str,
    payload: ClientUpdateIn,
    store: ClientAddonsStore = Depends(get_client_addons_store),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    _require_owner(user)
    changes = payload.model_dump(exclude_unset=True)
    try:
        return store.update_client(client_id, user.id, **changes)
    except (LookupError, ValueError) as exc:
        _raise(exc)
        raise


@router.delete("/clients/{client_id}", status_code=204)
def remove_client(
    client_id: str,
    store: ClientAddonsStore = Depends(get_client_addons_store),
    user: AuthUser = Depends(get_current_user),
) -> None:
    _require_owner(user)
    if not store.delete_client(client_id, user.id):
        raise HTTPException(status_code=404, detail="That client is not in your account.")


@router.post("/clients/{client_id}/jobs-done", status_code=201)
def mark_job_done(
    client_id: str,
    payload: JobDoneIn,
    store: ClientAddonsStore = Depends(get_client_addons_store),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    """Create the review request text for a finished job, honestly labelled."""
    _require_owner(user)
    client = store.get_client(client_id, user.id)
    if client is None:
        raise HTTPException(status_code=404, detail="That client is not in your account.")
    name = " ".join(payload.customer_name.split())[:120]
    phone = " ".join(payload.customer_phone.split())[:40]
    business = str(client.get("name") or "us")
    review_url = str(client.get("google_review_url") or "").strip()
    first = name.split(" ")[0] if name else "there"
    message = (
        f"Hi {first}, thanks for choosing {business}! Would you leave us a quick "
        f"Google review? {review_url}"
    ).strip()
    if not review_url:
        try:
            row = store.create_review_request(
                client,
                customer_name=name,
                customer_phone=phone,
                job_note=payload.job_note,
                message="",
                google_review_url="",
                status="skipped",
                error="No Google review link is saved for this client.",
            )
        except ValueError as exc:
            _raise(exc)
            raise
        return row
    if not phone:
        try:
            row = store.create_review_request(
                client,
                customer_name=name,
                customer_phone="",
                job_note=payload.job_note,
                message=message,
                google_review_url=review_url,
                status="skipped",
                error="No customer phone number was given.",
            )
        except ValueError as exc:
            _raise(exc)
            raise
        return row
    state = sms_provider.provider_state()
    if not state["connected"]:
        try:
            row = store.create_review_request(
                client,
                customer_name=name,
                customer_phone=phone,
                job_note=payload.job_note,
                message=message,
                google_review_url=review_url,
                status="queued",
                error=state["message"],
            )
        except ValueError as exc:
            _raise(exc)
            raise
        return row
    try:
        sent = sms_provider.send_sms(phone, message)
    except sms_provider.SmsSendError as exc:
        try:
            row = store.create_review_request(
                client,
                customer_name=name,
                customer_phone=phone,
                job_note=payload.job_note,
                message=message,
                google_review_url=review_url,
                status="failed",
                error=str(exc),
            )
        except ValueError as cause:
            _raise(cause)
            raise
        return row
    except sms_provider.SmsNotConnected as exc:
        try:
            row = store.create_review_request(
                client,
                customer_name=name,
                customer_phone=phone,
                job_note=payload.job_note,
                message=message,
                google_review_url=review_url,
                status="queued",
                error=str(exc),
            )
        except ValueError as cause:
            _raise(cause)
            raise
        return row
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    try:
        return store.create_review_request(
            client,
            customer_name=name,
            customer_phone=phone,
            job_note=payload.job_note,
            message=message,
            google_review_url=review_url,
            status="sent",
            provider_message_id=sent.get("id") or "",
            sent_at=now,
        )
    except ValueError as exc:
        _raise(exc)
        raise


SOCIAL_RULES = (
    "You write a month of social posts for a local business. Return ONLY a JSON "
    "array. Each item has keys: \"date\" (YYYY-MM-DD), \"platform\" (for example "
    "Instagram, Facebook or Google), \"caption\" (plain text, no emoji, no "
    "hashtags spam) and \"image_prompt\" (a short photo description for an image "
    "generator). Use only facts about the business that were given. Do not "
    "invent prices, dates, awards or events. Keep captions friendly and short."
)


def _plan_dates(start: date, count: int) -> list[str]:
    if count <= 1:
        return [start.isoformat()]
    step = max(1, 29 // (count - 1))
    return [(start + timedelta(days=index * step)).isoformat() for index in range(count)]


def _parse_post_plan(text: str, fallback_dates: list[str]) -> list[dict[str, str]]:
    cleaned = (text or "").strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```[a-zA-Z]*\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    start = cleaned.find("[")
    end = cleaned.rfind("]")
    if start == -1 or end == -1 or end <= start:
        return []
    try:
        parsed = json.loads(cleaned[start : end + 1])
    except ValueError:
        return []
    if not isinstance(parsed, list):
        return []
    date_pattern = re.compile(r"^\d{4}-\d{2}-\d{2}$")
    posts: list[dict[str, str]] = []
    for index, item in enumerate(parsed):
        if not isinstance(item, dict):
            continue
        caption = " ".join(str(item.get("caption") or "").split())
        if not caption:
            continue
        raw_date = str(item.get("date") or "").strip()[:10]
        post_date = (
            raw_date
            if date_pattern.match(raw_date)
            else fallback_dates[min(index, len(fallback_dates) - 1)]
        )
        posts.append(
            {
                "post_date": post_date,
                "platform": " ".join(str(item.get("platform") or "general").split())[:40],
                "caption": caption[:2000],
                "image_prompt": " ".join(str(item.get("image_prompt") or "").split())[:800],
            }
        )
    return posts


@router.post("/clients/{client_id}/social-posts/generate", status_code=201)
def generate_social_month(
    client_id: str,
    payload: SocialGenerateIn,
    request: Request,
    store: ClientAddonsStore = Depends(get_client_addons_store),
    gateway: ModelGateway = Depends(get_gateway),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    _require_owner(user)
    client = store.get_client(client_id, user.id)
    if client is None:
        raise HTTPException(status_code=404, detail="That client is not in your account.")
    day_text = (payload.start_date or "").strip()
    if day_text:
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", day_text):
            raise HTTPException(status_code=422, detail="Use YYYY-MM-DD for the start date.")
        try:
            start = date.fromisoformat(day_text)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="Use a real date for the start date.") from exc
    else:
        start = datetime.now(timezone.utc).date()
    fallback_dates = _plan_dates(start, payload.post_count)
    info = _site_text(store, client)
    prompt = (
        f"Business: {client['name']}.\n"
        f"Business phone: {client.get('phone') or 'not given'}.\n"
        f"Business info from the site: {info or 'not given'}.\n"
        f"Make {payload.post_count} posts for the month starting {start.isoformat()}.\n"
        f"Extra focus: {payload.focus or 'none'}.\n"
        "Return only the JSON array described in the rules."
    )
    try:
        reply = gateway.reply(
            [{"role": "user", "content": prompt}],
            context=SOCIAL_RULES,
            skip_examples=True,
            max_tokens=3000,
        )
    except ProviderBusyError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except ProviderError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    if bool(getattr(reply, "is_mock", False)) or getattr(reply, "source", None) == "mock":
        raise HTTPException(
            status_code=503,
            detail=(
                "Nexus has no model connected yet. Add a provider key on "
                "NexusRoute, then generate the month plan."
            ),
        )
    posts = _parse_post_plan(str(getattr(reply, "text", "") or ""), fallback_dates)
    if not posts:
        raise HTTPException(
            status_code=502,
            detail="Nexus did not return a usable month plan. Try again.",
        )
    try:
        saved = store.save_social_posts(user.id, client_id, posts)
    except ValueError as exc:
        _raise(exc)
        raise
    return {"batch_id": saved[0]["batch_id"] if saved else "", "posts": saved}


@router.patch("/social-posts/{post_id}")
def change_social_post(
    post_id: str,
    payload: SocialUpdateIn,
    store: ClientAddonsStore = Depends(get_client_addons_store),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    _require_owner(user)
    changes = payload.model_dump(exclude_unset=True)
    try:
        return store.update_social_post(post_id, user.id, **changes)
    except (LookupError, ValueError) as exc:
        _raise(exc)
        raise


@router.post("/social-posts/{post_id}/approve")
def approve_social_post(
    post_id: str,
    store: ClientAddonsStore = Depends(get_client_addons_store),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    _require_owner(user)
    try:
        return store.update_social_post(post_id, user.id, status="scheduled")
    except (LookupError, ValueError) as exc:
        _raise(exc)
        raise


@router.post("/social-posts/{post_id}/skip")
def skip_social_post(
    post_id: str,
    store: ClientAddonsStore = Depends(get_client_addons_store),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    _require_owner(user)
    try:
        return store.update_social_post(post_id, user.id, status="skipped")
    except (LookupError, ValueError) as exc:
        _raise(exc)
        raise


@router.post("/social-posts/{post_id}/image")
def make_social_post_image(
    post_id: str,
    request: Request,
    store: ClientAddonsStore = Depends(get_client_addons_store),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    _require_owner(user)
    post = store.get_social_post(post_id, user.id)
    if post is None:
        raise HTTPException(status_code=404, detail="That social post is not in your account.")
    prompt = str(post.get("image_prompt") or post.get("caption") or "").strip()
    if not prompt:
        raise HTTPException(status_code=422, detail="Add an image prompt or caption first.")
    try:
        generated = image_generation.generate_image(prompt, 1024, 1024)
        base = (settings.public_backend_url or "").strip().rstrip("/") or str(
            request.base_url
        ).rstrip("/")
        record = ImageStore(store.path).save(
            user_id=user.id,
            prompt=prompt,
            content=generated.content,
            mime_type=generated.mime_type,
            section="social",
            alt_text=str(post.get("caption") or "")[:200],
            width=generated.width or 1024,
            height=generated.height or 1024,
            provider=generated.provider,
        )
        url = f"{base}/s/assets/{record['id']}"
    except ImageGenerationError as exc:
        detail = str(exc)
        store.update_social_post(post_id, user.id, image_error=detail)
        raise HTTPException(status_code=502, detail=detail) from exc
    except ValueError as exc:
        store.update_social_post(post_id, user.id, image_error=str(exc))
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return store.update_social_post(
        post_id,
        user.id,
        image_asset_id=str(record["id"]),
        image_url=url,
        image_error="",
    )


# ------------------------------------------------------ public widget routes
@public_router.get("/addons/widget.js")
def widget_script() -> Response:
    """Serve the embed script that client sites load."""
    try:
        body = WIDGET_PATH.read_text(encoding="utf-8")
    except OSError:
        body = "/* NexusCore chat widget is not packaged on this server. */"
    return Response(
        content=body,
        media_type="application/javascript",
        headers={"Cache-Control": "public, max-age=300", "X-Content-Type-Options": "nosniff"},
    )


def _public_client(
    store: ClientAddonsStore, key: str
) -> dict[str, Any]:
    client = store.get_client_by_key(key)
    if client is None:
        raise HTTPException(status_code=404, detail="This chat widget is not set up.")
    return client


@public_router.get("/addons/widget/{key}/config")
def widget_config(
    key: str,
    store: ClientAddonsStore = Depends(get_client_addons_store),
) -> dict[str, Any]:
    client = _public_client(store, key)
    name = client["name"]
    return {
        "business_name": name,
        "greeting": (
            f"Hi! Ask about {name} or book an appointment. Anything unclear "
            "goes to a person."
        ),
        "phone": client.get("phone") or "",
        "slots": store.available_slots(client),
    }


@public_router.post("/addons/widget/{key}/chat")
def widget_chat(
    key: str,
    payload: WidgetChatIn,
    store: ClientAddonsStore = Depends(get_client_addons_store),
) -> dict[str, Any]:
    client = _public_client(store, key)
    slots = store.available_slots(client)
    return _chat_reply(client, payload.message, _site_text(store, client), slots)


@public_router.post("/addons/widget/{key}/bookings", status_code=201)
def widget_booking(
    key: str,
    payload: WidgetBookingIn,
    store: ClientAddonsStore = Depends(get_client_addons_store),
) -> dict[str, Any]:
    client = _public_client(store, key)
    try:
        booking = store.create_booking(
            client,
            customer_name=payload.name,
            customer_phone=payload.phone,
            customer_email=payload.email,
            service=payload.service,
            slot=payload.slot,
            notes=payload.notes,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {
        "booking": booking,
        "available_slots": store.available_slots(client),
        "message": "Your appointment is saved. The business will see it.",
    }


@public_router.post("/addons/webhooks/missed-call/{key}")
async def missed_call_webhook(
    key: str,
    request: Request,
    store: ClientAddonsStore = Depends(get_client_addons_store),
) -> dict[str, Any]:
    """Accept a missed-call event from a phone provider and text the caller back."""
    client = await run_in_threadpool(_public_client, store, key)
    from urllib.parse import parse_qs

    content_type = (request.headers.get("content-type") or "").lower()
    payload: dict[str, Any] = {}
    raw_body = await request.body()
    if "application/json" in content_type:
        # Signed phone-provider webhooks are form posts; never trust unsigned JSON.
        raise HTTPException(
            status_code=403,
            detail="Missed-call webhooks must be signed form posts from the phone provider.",
        )
    if raw_body:
        parsed = parse_qs(raw_body.decode("utf-8", "replace"), keep_blank_values=True)
        payload = {key: values[0] for key, values in parsed.items() if values}
    if not payload:
        raise HTTPException(status_code=403, detail="A signed webhook body is required.")
    from app.core.security import require_twilio_signature

    require_twilio_signature(request, payload)

    def pick(*names: str) -> str:
        for name in names:
            value = payload.get(name)
            if value is not None and str(value).strip():
                return str(value).strip()
        return ""

    provider = "twilio" if ("CallSid" in payload or "CallStatus" in payload) else "generic"
    from_number = pick("From", "from", "from_number", "caller", "Caller")
    to_number = pick("To", "to", "to_number", "called", "Called")
    call_status = (pick("CallStatus", "call_status", "status", "event") or "").lower()
    missed_flag = str(payload.get("missed") or "").strip().lower() in {
        "1", "true", "yes", "on"
    }
    missed_statuses = {
        "no-answer", "no_answer", "missed", "busy", "canceled", "cancelled",
        "voicemail", "noanswer",
    }
    if not missed_flag and call_status not in missed_statuses:
        return {
            "ok": True,
            "ignored": True,
            "status": "skipped",
            "reason": "This webhook is not a missed call.",
        }

    template = str(client.get("missed_call_template") or DEFAULT_MISSED_TEMPLATE)
    message = (
        template.replace("{business}", client["name"])
        .replace("{name}", client["name"])
        .replace("{caller}", from_number or "there")
    ).strip()
    state = sms_provider.provider_state()
    if not state["connected"]:
        event = await run_in_threadpool(store.record_missed_call, 
            client,
            provider=provider,
            from_number=from_number,
            to_number=to_number,
            call_status=call_status or "missed",
            message=message,
            status="queued",
            error=state["message"],
        )
        return {
            "ok": True,
            "status": "queued",
            "message": state["message"],
            "event": event,
        }
    if not from_number:
        event = await run_in_threadpool(store.record_missed_call, 
            client,
            provider=provider,
            from_number="",
            to_number=to_number,
            call_status=call_status or "missed",
            message=message,
            status="skipped",
            error="No caller number was in the webhook.",
        )
        return {
            "ok": True,
            "status": "skipped",
            "message": "No caller number was in the webhook.",
            "event": event,
        }
    try:
        sent = await run_in_threadpool(
            sms_provider.send_sms, from_number, message
        )
    except sms_provider.SmsNotConnected as exc:
        event = await run_in_threadpool(store.record_missed_call, 
            client,
            provider=provider,
            from_number=from_number,
            to_number=to_number,
            call_status=call_status or "missed",
            message=message,
            status="queued",
            error=str(exc),
        )
        return {"ok": True, "status": "queued", "message": str(exc), "event": event}
    except sms_provider.SmsSendError as exc:
        event = await run_in_threadpool(store.record_missed_call, 
            client,
            provider=provider,
            from_number=from_number,
            to_number=to_number,
            call_status=call_status or "missed",
            message=message,
            status="failed",
            error=str(exc),
        )
        return {"ok": True, "status": "failed", "message": str(exc), "event": event}
    event = await run_in_threadpool(store.record_missed_call, 
        client,
        provider=provider,
        from_number=from_number,
        to_number=to_number,
        call_status=call_status or "missed",
        message=message,
        status="sent",
        provider_message_id=sent.get("id") or "",
    )
    return {"ok": True, "status": "sent", "message": "Text-back sent.", "event": event}


__all__ = ["get_client_addons_store", "public_router", "router"]
