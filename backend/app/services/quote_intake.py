"""Public quote intake and Nexus's automatic handling path.

A quote from the tzhhmsites site is saved as a Business company and quote row.
A background worker then does three things on its own and records each step in
the quote activity log:

1. Sends a notification from the shared AgentMail mailbox to the owner inbox.
2. Drafts and sends a reply to the customer from the shared mailbox.
3. Starts a built-site draft in Websites from the quote details.

Each step is independent: a failed email or model call never stops the other
steps, and every failure is visible on the quote record.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from pathlib import Path
from typing import Any, Callable, Mapping

from app.core.config import settings
from app.db import LOCAL_USER_ID, connect
from app.services import agentmail_service
from app.services.agentmail_service import AGENTMAIL_FROM_EMAIL, AGENTMAIL_INBOX_ID
from app.services.built_site_store import BuiltSiteStore
from app.services.business_foundation_store import BusinessFoundationStore
from app.services.email_inbox_store import EmailInboxStore
from app.services.email_service import normalize_email_identity
from app.services.email_store import EmailStore
from app.services.quote_pricing import suggest_quote_price_for_quote
from app.services.sale_watch import build_gateway_for_user
from app.services.site_builder import detect_kind

logger = logging.getLogger(__name__)

QUOTE_RATE_LIMIT_WINDOW_SECONDS = 600
QUOTE_RATE_LIMIT_PER_IP = 5
QUOTE_RATE_LIMIT_PER_EMAIL = 3
_EMAIL_PATTERN = re.compile(r"^[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+$")

QUOTE_REPLY_RULES = (
    "You are Hilal Shahid, the founder of TZHHMsites, a small web-design "
    "studio in Toronto. Write a short, warm, plain-English reply to a new "
    "quote request. Thank the person by name, mention their business and what "
    "they asked for in one sentence, and say you will review the details and "
    "follow up with a quote range and next steps. NEVER write any price, dollar "
    "amount, discount or cost. Do not invent a firm timeline or claim the site "
    "is already built. Never mention Nexus, NexusCore or AI in the email. "
    "Never write HillaryShehid. Write the business name exactly as TZHHMsites. "
    "Do not include an unsubscribe line, an opt-out line, \"stop sending\", or "
    "any line that tells the recipient to stop or reply STOP. "
    "Keep it under 140 words. Sign off with a closing line, then Hilal Shahid "
    "on its own line, then TZHHMsites · Toronto on the next line. Return only "
    "the email body, with no subject line."
)

_MONEY_IN_REPLY = re.compile(
    r"(\$\s*\d|\d[\d,.]*\s*(?:cad|usd|dollars?)\b|\b(?:cad|usd)\s*\$?\s*\d|"
    r"\b(?:price|cost|quote|total|fee)\s+(?:is|will be|would be|starts? at|comes? to)\s*\$?\d)",
    re.IGNORECASE,
)


def _clean(value: Any, label: str, limit: int, *, required: bool = False, multiline: bool = False) -> str:
    raw = "" if value is None else str(value).replace("\x00", "")
    if multiline:
        cleaned = raw.replace("\r\n", "\n").replace("\r", "\n").strip()
    else:
        cleaned = " ".join(raw.split())
    if required and not cleaned:
        raise ValueError(f"{label} is required.")
    if len(cleaned) > limit:
        raise ValueError(f"{label} must be {limit} characters or fewer.")
    return cleaned


def clean_quote_payload(data: Mapping[str, Any]) -> dict[str, str]:
    """Validate and normalize one public quote submission."""
    name = _clean(data.get("name"), "Name", 120, required=True)
    email = _clean(data.get("email"), "Email", 254, required=True).lower()
    if not _EMAIL_PATTERN.match(email):
        raise ValueError("Enter a valid email address.")
    business_name = _clean(data.get("business_name"), "Business name", 160, required=True)
    need = _clean(data.get("need"), "What you need", 4000, required=True, multiline=True)
    budget = _clean(data.get("budget"), "Budget range", 120)
    phone = _clean(data.get("phone"), "Phone", 80)
    return {
        "name": name,
        "email": email,
        "business_name": business_name,
        "need": need,
        "budget": budget,
        "phone": phone,
    }


class QuoteRateLimiter:
    """Small in-memory sliding-window limiter for the public quote form."""

    def __init__(
        self,
        *,
        window_seconds: int = QUOTE_RATE_LIMIT_WINDOW_SECONDS,
        per_ip: int = QUOTE_RATE_LIMIT_PER_IP,
        per_email: int = QUOTE_RATE_LIMIT_PER_EMAIL,
    ) -> None:
        self.window_seconds = max(1, int(window_seconds))
        self.per_ip = max(1, int(per_ip))
        self.per_email = max(1, int(per_email))
        self._lock = threading.Lock()
        self._hits: dict[str, list[float]] = {}

    def allow(self, ip: str, email: str) -> tuple[bool, int]:
        now = time.monotonic()
        cutoff = now - self.window_seconds
        ip_key = f"ip:{ip or 'unknown'}"
        email_key = f"email:{(email or '').strip().lower()}"
        with self._lock:
            for key in list(self._hits):
                kept = [stamp for stamp in self._hits[key] if stamp > cutoff]
                if kept:
                    self._hits[key] = kept
                else:
                    del self._hits[key]
            ip_hits = self._hits.get(ip_key, [])
            email_hits = self._hits.get(email_key, [])
            retry_after = 0
            if len(ip_hits) >= self.per_ip:
                retry_after = max(
                    retry_after,
                    int(self.window_seconds - (now - ip_hits[0])) + 1,
                )
            if len(email_hits) >= self.per_email:
                retry_after = max(
                    retry_after,
                    int(self.window_seconds - (now - email_hits[0])) + 1,
                )
            if retry_after > 0:
                return False, retry_after
            ip_hits.append(now)
            email_hits.append(now)
            self._hits[ip_key] = ip_hits
            self._hits[email_key] = email_hits
            return True, 0

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


_rate_limiter = QuoteRateLimiter()
_processing_lock = threading.Lock()
_processing_threads: dict[str, threading.Thread] = {}


def quote_rate_limiter() -> QuoteRateLimiter:
    return _rate_limiter


def reset_quote_rate_limiter() -> None:
    _rate_limiter.reset()


def resolve_owner_user_id(database_path: str | Path) -> str:
    """Use the first admin account as the owner; local mode falls back safely."""
    try:
        with connect(database_path) as connection:
            row = connection.execute(
                "SELECT id FROM users WHERE is_admin = 1"
                " ORDER BY created_at ASC, id ASC LIMIT 1"
            ).fetchone()
            if row and str(row["id"]).strip():
                return str(row["id"])
    except Exception:  # noqa: BLE001 - a lookup failure must not drop the quote
        logger.exception("Could not resolve the owner account for a quote.")
    return LOCAL_USER_ID


def quote_notification_body(quote: Mapping[str, Any]) -> str:
    return (
        "New quote request from TZHHMsites\n\n"
        f"Quote ID: {quote.get('id', '')}\n"
        f"Name: {quote.get('name', '')}\n"
        f"Email: {quote.get('email', '')}\n"
        f"Phone: {quote.get('phone') or 'Not provided'}\n"
        f"Business: {quote.get('business_name', '')}\n"
        f"Budget range: {quote.get('budget') or 'Not provided'}\n"
        f"Submitted: {quote.get('created_at', '')}\n\n"
        "What they need:\n"
        f"{quote.get('need', '')}\n\n"
        + _quote_price_notification_line(quote)
        + "\n"
        + "A TZHHMsites auto-reply is going to the customer and a "
        + f"built-{'app' if quote_draft_kind(quote) == 'app' else 'site'} draft is starting.\n\n"
        "Hilal Shahid\n"
        "TZHHMsites"
    )


def _quote_price_notification_line(quote: Mapping[str, Any]) -> str:
    if quote.get("price_status") == "ready" and quote.get("price_recommended_cents"):
        low = int(quote.get("price_low_cents") or 0)
        high = int(quote.get("price_high_cents") or 0)
        recommended = int(quote.get("price_recommended_cents") or 0)
        currency = str(quote.get("price_currency") or "CAD")
        return (
            f"Suggested price: ${recommended // 100:,} {currency} "
            f"(range ${low // 100:,}–${high // 100:,}). "
            "Review or edit it in Business before sending a firm price."
        )
    if quote.get("price_status") == "failed":
        return "Price suggestion unavailable. Add a price by hand in Business."
    return "A price suggestion is being prepared for Business."


def quote_reply_prompt(quote: Mapping[str, Any]) -> str:
    return (
        "Write the reply email for this new TZHHMsites quote request.\n\n"
        f"Name: {quote.get('name', '')}\n"
        f"Email: {quote.get('email', '')}\n"
        f"Business: {quote.get('business_name', '')}\n"
        f"What they need: {quote.get('need', '')}\n"
        f"Budget range: {quote.get('budget') or 'not provided'}\n"
        f"Phone: {quote.get('phone') or 'not provided'}\n"
    )


def fallback_quote_reply(quote: Mapping[str, Any]) -> str:
    name = str(quote.get("name") or "there").strip()
    first_name = name.split()[0] if name else "there"
    need = " ".join(str(quote.get("need") or "").split())
    if len(need) > 180:
        need = need[:177].rstrip() + "..."
    business = str(quote.get("business_name") or "your business").strip()
    return (
        f"Hi {first_name},\n\n"
        f"Thanks for reaching out to TZHHMsites about {business}. I've got your "
        f"note about {need}.\n\n"
        "I'll review the details and send you a clear quote range with next "
        "steps within one business day. If you want to add anything, just reply "
        "to this email.\n\n"
        "Hilal Shahid\n"
        "TZHHMsites · Toronto\n"
    )


def quote_draft_kind(quote: Mapping[str, Any]) -> str:
    """Return 'app' when the quote asks for an app, tool, dashboard, form or portal."""
    need = str(quote.get("need") or "")
    return detect_kind(need)


def quote_builder_prompt(quote: Mapping[str, Any]) -> str:
    need = " ".join(str(quote.get("need") or "").split())
    phone = str(quote.get("phone") or "").strip()
    contact = str(quote.get("email") or "").strip()
    if contact.lower().endswith(".test") or "@nexuscore.test" in contact.lower():
        contact = ""
    if phone:
        contact = f"{contact}, {phone}" if contact else phone
    contact = contact or "not provided"
    if quote_draft_kind(quote) == "app":
        prompt = (
            f"Build a complete working web app for {quote.get('business_name', '')}, a "
            f"business in Toronto. Client: {quote.get('name', '')} ({contact}). "
            f"What they need: {need}. "
            f"Budget range: {quote.get('budget') or 'not provided'}. "
            "This draft was started from a tzhhmsites quote request. Create a "
            "polished, rounded, mobile-friendly single-page app with a clean app "
            "layout (sidebar or topbar plus card grid), real working controls, "
            "sample data and saved state in the browser where it fits. Use teal "
            "#5ff0d3 as the primary accent with small violet accents, real SVG "
            "icons, no emoji, and no placeholder text. Every button, tab, form and "
            "calculator must actually work. Make it feel hand-crafted and ready for "
            "the owner to review and publish."
        )
        return prompt[:3900]
    prompt = (
        f"Build a complete website for {quote.get('business_name', '')}, a business "
        f"in Toronto. Client: {quote.get('name', '')} ({contact}). "
        f"What they need: {need}. "
        f"Budget range: {quote.get('budget') or 'not provided'}. "
        "This draft was started from a tzhhmsites quote request. Create a "
        "polished, rounded, mobile-friendly website with real copy, clear calls "
        "to action, a services or menu section, a contact section with the "
        "client's real details (never a .test email), and a warm visual style "
        "pulled from the business's own world. Never use Nexus teal #5ff0d3, "
        "violet or neon glow. Keep motion calm with gentle hover states only: no "
        "[data-reveal] fades, count-ups or parallax. Use real generated photo slots "
        "instead of hand-drawn decorative SVG scenes, no fake submit-only forms, "
        "no emoji and no placeholder text. Make it feel hand-crafted and ready for "
        "the owner to review and publish."
    )
    return prompt[:3900]


def _record_outbound(
    *,
    inbox_store: EmailInboxStore | None,
    email_store: EmailStore | None,
    quote: Mapping[str, Any],
    user_id: str,
    recipient: str,
    subject: str,
    body: str,
    message_id: str,
    thread_id: str,
    auto_sent: bool,
) -> None:
    if inbox_store is not None:
        try:
            inbox_store.record_outbound(
                thread_id=thread_id or message_id,
                message_id=message_id,
                from_email=AGENTMAIL_FROM_EMAIL,
                to=[recipient],
                subject=subject,
                body=body,
                auto_reply=auto_sent,
                company_id=quote.get("company_id"),
                company_name=quote.get("business_name"),
                user_id=user_id,
            )
        except Exception:  # noqa: BLE001 - the email was already sent
            logger.exception("Could not record outbound quote email in the inbox view.")
    if email_store is not None:
        try:
            email_store.record_sent(
                instruction=f"Quote email: {subject}",
                recipient=recipient,
                subject=subject,
                body=body,
                provider_message_id=message_id,
                thread_id=thread_id or None,
                provider="agentmail",
                auto_sent=auto_sent,
                company_id=quote.get("company_id"),
                company_name=quote.get("business_name"),
                user_id=user_id,
            )
        except Exception:  # noqa: BLE001 - the email was already sent
            logger.exception("Could not record sent quote email in the Email page.")


def process_quote(
    quote_id: str,
    user_id: str,
    *,
    app: Any = None,
    database_path: str | Path | None = None,
    gateway: Any = None,
    store: BusinessFoundationStore | None = None,
    built_store: BuiltSiteStore | None = None,
    inbox_store: EmailInboxStore | None = None,
    email_store: EmailStore | None = None,
    mailer: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Run notification, customer reply and built-site draft for one quote."""
    path = (
        database_path
        or (getattr(getattr(app, "state", None), "database_path", None) if app is not None else None)
        or settings.database_path
    )
    store = store or BusinessFoundationStore(path)
    built_store = built_store or BuiltSiteStore(path)
    inbox_store = inbox_store if inbox_store is not None else EmailInboxStore(path)
    email_store = email_store if email_store is not None else EmailStore(path)
    send = mailer or agentmail_service.send_message

    quote = store.get_quote(user_id, quote_id)

    def log(action: str, detail: str, *, status: str = "ok") -> None:
        try:
            store.add_quote_activity(user_id, quote_id, action, detail, status=status)
        except Exception:  # noqa: BLE001 - logging must not stop the flow
            logger.exception("Could not add quote activity for %s.", quote_id)

    gateway = gateway
    if gateway is None and app is not None:
        try:
            gateway = build_gateway_for_user(app, user_id)
        except Exception:  # noqa: BLE001 - keep the quote moving without a model
            logger.exception("Could not build a model gateway for quote %s.", quote_id)
            gateway = None

    # 0. Suggest a price from the scope. This is for the owner only and never
    # sends a price to the customer.
    if quote.get("price_status") != "ready" and quote.get("accepted_price_cents") is None:
        try:
            quote = suggest_quote_price_for_quote(
                user_id,
                quote_id,
                store=store,
                gateway=gateway,
            )
        except Exception as exc:  # noqa: BLE001 - pricing must not stop the flow
            logger.warning("Quote pricing step failed: %s", exc)
            try:
                quote = store.update_quote_price_suggestion(
                    user_id,
                    quote_id,
                    status="failed",
                    error="Nexus could not suggest a price right now. Add a price by hand.",
                )
            except Exception:  # noqa: BLE001 - keep going
                quote = store.get_quote(user_id, quote_id)

    # 1. Notify the owner inbox from the shared mailbox.
    if quote.get("notification_status") != "sent":
        subject = f"New quote request — {quote['business_name']} ({quote['name']})"
        body = quote_notification_body(quote)
        try:
            result = send(recipients=[AGENTMAIL_INBOX_ID], subject=subject, body=body)
            message_id = str(result.get("message_id") or "").strip()
            thread_id = str(result.get("thread_id") or "").strip()
            store.update_quote_notification(
                user_id, quote_id, status="sent", message_id=message_id
            )
            log(
                "Sent quote notification",
                f"Email sent to {AGENTMAIL_INBOX_ID} (message {message_id or 'no id'}).",
            )
            _record_outbound(
                inbox_store=inbox_store,
                email_store=email_store,
                quote=quote,
                user_id=user_id,
                recipient=AGENTMAIL_INBOX_ID,
                subject=subject,
                body=body,
                message_id=message_id,
                thread_id=thread_id,
                auto_sent=False,
            )
        except Exception as exc:  # noqa: BLE001 - keep going with the reply and draft
            message = str(exc)[:1000]
            store.update_quote_notification(
                user_id, quote_id, status="failed", error=message
            )
            log("Quote notification failed", message, status="failed")

    # 2. Draft and send the customer reply from the shared mailbox. The auto
    # reply never contains a firm price; it only says a quote range is coming.
    quote = store.get_quote(user_id, quote_id)
    if quote.get("reply_status") != "sent":
        reply_body = ""
        if gateway is not None:
            try:
                reply = gateway.reply(
                    [{"role": "user", "content": quote_reply_prompt(quote)}],
                    context=QUOTE_REPLY_RULES,
                    skip_examples=True,
                )
                if bool(getattr(reply, "is_mock", False)) or getattr(reply, "source", None) == "mock":
                    raise RuntimeError("No model provider is connected.")
                text = str(getattr(reply, "text", "") or "").strip()
                if not text:
                    raise RuntimeError("The model returned an empty reply.")
                if _MONEY_IN_REPLY.search(text):
                    log(
                        "Reply price removed",
                        "The drafted reply mentioned a price. Nexus used the safe template instead so no firm price went out.",
                        status="info",
                    )
                else:
                    reply_body = normalize_email_identity(text[:6000])
            except Exception as exc:  # noqa: BLE001 - template keeps the reply moving
                logger.warning("Quote reply model failed; using template: %s", exc)
                log(
                    "Reply model unavailable",
                    "Used the standard reply template instead.",
                    status="info",
                )
        if not reply_body:
            reply_body = fallback_quote_reply(quote)
        subject = normalize_email_identity(
            f"Re: Your TZHHMsites quote request — {quote['business_name']}"
        )
        try:
            result = send(recipients=[quote["email"]], subject=subject, body=reply_body)
            message_id = str(result.get("message_id") or "").strip()
            thread_id = str(result.get("thread_id") or "").strip()
            store.update_quote_reply(
                user_id,
                quote_id,
                status="sent",
                body=reply_body,
                message_id=message_id,
            )
            log(
                "Replied to customer",
                f"Reply sent to {quote['email']} (message {message_id or 'no id'}).",
            )
            _record_outbound(
                inbox_store=inbox_store,
                email_store=email_store,
                quote=quote,
                user_id=user_id,
                recipient=quote["email"],
                subject=subject,
                body=reply_body,
                message_id=message_id,
                thread_id=thread_id,
                auto_sent=True,
            )
        except Exception as exc:  # noqa: BLE001 - still start the draft
            message = str(exc)[:1000]
            store.update_quote_reply(
                user_id,
                quote_id,
                status="failed",
                body=reply_body,
                error=message,
            )
            log("Customer reply failed", message, status="failed")

    # 3. Start a built-site or built-app draft the owner can open and finish.
    quote = store.get_quote(user_id, quote_id)
    if quote.get("draft_status") != "started":
        kind = quote_draft_kind(quote)
        is_app = kind == "app"
        title = f"{quote['business_name']} — {'app' if is_app else 'website'} draft"
        prompt = quote_builder_prompt(quote)
        try:
            site = built_store.create(
                prompt=prompt,
                title=title,
                html="",
                kind=kind,
                status="failed",
                error="Draft from quote — open in Builder to finish.",
                draft=True,
                source_quote_id=quote_id,
                user_id=user_id,
            )
            store.update_quote_draft(
                user_id, quote_id, status="started", built_site_id=site["id"]
            )
            log(
                "Started built-app draft" if is_app else "Started built-site draft",
                f"Created {'app' if is_app else 'site'} draft “{site['title']}” in "
                f"Websites ({'app' if is_app else 'site'} {site['id']}).",
            )
        except Exception as exc:  # noqa: BLE001 - the quote stays visible with the error
            message = str(exc)[:1000]
            store.update_quote_draft(user_id, quote_id, status="failed", error=message)
            log("Built-site draft failed", message, status="failed")

    return store.get_quote(user_id, quote_id)


def looks_like_quote_request_email(subject: Any, body: Any) -> bool:
    """Return True when an inbound email looks like a new website quote request."""
    text = " ".join(f"{subject or ''} {body or ''}".lower().split())[:6000]
    if not text:
        return False
    has_quote = any(
        cue in text
        for cue in (
            "quote",
            "pricing",
            "price",
            "how much",
            "estimate",
            "cost",
            "budget",
        )
    )
    has_project = any(
        cue in text
        for cue in (
            "website",
            "web site",
            "landing page",
            "web app",
            "online store",
            "redesign",
            "booking",
            "portfolio",
            "business site",
            "new site",
            "app for",
            "my site",
        )
    )
    has_request = any(
        cue in text
        for cue in (
            "need",
            "looking for",
            "want",
            "would like",
            "can you",
            "could you",
            "please",
            "request",
            "interested in",
            "get a",
            "send a",
            "quote for",
            "pricing for",
            "how much",
        )
    )
    return bool(has_quote and has_project and has_request)


def create_quote_from_email(
    *,
    user_id: str,
    message: Mapping[str, Any],
    company_id: str | None = None,
    company_name: str = "",
    database_path: str | Path | None = None,
    store: BusinessFoundationStore | None = None,
) -> dict[str, Any] | None:
    """Save an email quote request as a Business quote once per message."""
    store = store or BusinessFoundationStore(database_path or settings.database_path)
    message_id = str(message.get("message_id") or message.get("id") or "").strip()
    email = str(message.get("from_email") or "").strip().lower()
    if not _EMAIL_PATTERN.match(email):
        return None
    source_ref = f"email:{message_id}" if message_id else ""
    if source_ref:
        existing = store.find_quote_by_source_ref(user_id, source_ref)
        if existing is not None:
            return existing
    from_name = str(message.get("from_name") or "").strip()
    subject = " ".join(str(message.get("subject") or "").split())[:300]
    body = str(message.get("body") or "").replace("\x00", "").strip()
    need = (f"Subject: {subject}\n\n{body}" if subject else body).strip()[:4000]
    if not need:
        need = subject or "Quote request by email."
    local_part = email.split("@", 1)[0]
    business_name = " ".join((company_name or from_name or local_part).split())[:160] or "Email lead"
    quote = store.create_quote(
        user_id,
        {
            "name": (from_name or local_part)[:120],
            "email": email,
            "business_name": business_name,
            "need": need,
            "budget": "",
            "phone": "",
            "source": "Email",
            "source_ref": source_ref,
        },
    )
    # Attach the quote to an existing company when the inbox matched one.
    if company_id and not quote.get("company_id"):
        try:
            with connect(store.path) as connection:
                connection.execute(
                    "UPDATE business_quotes SET company_id = ? WHERE id = ? AND user_id = ?",
                    (company_id, quote["id"], user_id),
                )
                connection.commit()
            quote = store.get_quote(user_id, quote["id"])
        except Exception:  # noqa: BLE001 - the quote already exists and is usable
            logger.exception("Could not link an email quote to its company.")
    return quote


def ensure_quote_from_lead(
    user_id: str,
    lead: Mapping[str, Any],
    *,
    database_path: str | Path | None = None,
    store: BusinessFoundationStore | None = None,
) -> dict[str, Any] | None:
    """Hand an interested Researcher lead to the Business quote flow once."""
    store = store or BusinessFoundationStore(database_path or settings.database_path)
    lead_id = str(lead.get("id") or "").strip()
    email = str(lead.get("email") or profile_email(lead)).strip().lower()
    if not _EMAIL_PATTERN.match(email):
        return None
    source_ref = f"lead:{lead_id}" if lead_id else ""
    if source_ref:
        existing = store.find_quote_by_source_ref(user_id, source_ref)
        if existing is not None:
            return existing
    name = str(lead.get("name") or "Researcher lead").strip()[:160]
    category = str(lead.get("category") or "").strip()
    place = str(lead.get("place") or lead.get("address") or "").strip()
    reply_body = str(lead.get("reply_body") or "").replace("\x00", "").strip()
    offerings = lead.get("offerings") if isinstance(lead.get("offerings"), list) else []
    missing = lead.get("missing_online") if isinstance(lead.get("missing_online"), list) else []
    lines = [
        f"Website project for {name}"
        + (f", a {category} business" if category else "")
        + (f" in {place}." if place else "."),
    ]
    if reply_body:
        lines.append(f"What the owner said: {reply_body[:1000]}")
    if offerings:
        lines.append("What they offer: " + "; ".join(str(item) for item in offerings[:6]))
    if missing:
        lines.append("Missing online: " + "; ".join(str(item) for item in missing[:6]))
    lines.append(
        "The lead replied with interest to tzhhmsites outreach. "
        "Scope details were not confirmed yet."
    )
    contact_name = str(lead.get("contact_name") or name)[:120]
    quote = store.create_quote(
        user_id,
        {
            "name": contact_name,
            "email": email,
            "business_name": name,
            "need": "\n".join(lines)[:4000],
            "budget": "",
            "phone": str(lead.get("phone") or "")[:80],
            "source": "Researcher lead",
            "source_ref": source_ref,
        },
    )
    company_id = lead.get("company_id")
    if company_id and not quote.get("company_id"):
        try:
            with connect(store.path) as connection:
                connection.execute(
                    "UPDATE business_quotes SET company_id = ? WHERE id = ? AND user_id = ?",
                    (str(company_id), quote["id"], user_id),
                )
                connection.commit()
            quote = store.get_quote(user_id, quote["id"])
        except Exception:  # noqa: BLE001 - the quote already exists and is usable
            logger.exception("Could not link a lead quote to its company.")
    return quote


def profile_email(lead: Mapping[str, Any]) -> str:
    profile = lead.get("profile") if isinstance(lead.get("profile"), dict) else {}
    return str(profile.get("email") or "")


def start_quote_processing(
    quote_id: str,
    user_id: str,
    *,
    app: Any = None,
    database_path: str | Path | None = None,
) -> threading.Thread:
    """Run process_quote in a daemon thread so the public form returns quickly."""
    with _processing_lock:
        existing = _processing_threads.get(quote_id)
        if existing is not None and existing.is_alive():
            return existing

        def run() -> None:
            try:
                process_quote(quote_id, user_id, app=app, database_path=database_path)
            except Exception:  # noqa: BLE001 - a background failure must not crash the server
                logger.exception("Quote processing failed for %s.", quote_id)
            finally:
                with _processing_lock:
                    if _processing_threads.get(quote_id) is threading.current_thread():
                        _processing_threads.pop(quote_id, None)

        thread = threading.Thread(
            target=run,
            daemon=True,
            name=f"nexus-quote-{quote_id[:8]}",
        )
        _processing_threads[quote_id] = thread
        thread.start()
        return thread
