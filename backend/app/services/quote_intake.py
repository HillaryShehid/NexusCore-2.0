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
from app.services.email_store import EmailStore
from app.services.sale_watch import build_gateway_for_user
from app.services.site_builder import detect_kind

logger = logging.getLogger(__name__)

QUOTE_RATE_LIMIT_WINDOW_SECONDS = 600
QUOTE_RATE_LIMIT_PER_IP = 5
QUOTE_RATE_LIMIT_PER_EMAIL = 3
_EMAIL_PATTERN = re.compile(r"^[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+$")

QUOTE_REPLY_RULES = (
    "You are HillaryShehid, the founder of tzhhmsites, a small web-design "
    "studio in Toronto. Write a short, warm, plain-English reply to a new "
    "quote request. Thank the person by name, mention their business and what "
    "they asked for in one sentence, and say you will review the details and "
    "follow up with next steps and a clear plan. Do not invent a price, a "
    "firm timeline, or claim the site is already built. Keep it under 140 "
    "words. Sign as HillaryShehid, tzhhmsites, Toronto. Return only the email "
    "body, with no subject line."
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
        "New quote request from tzhhmsites\n\n"
        f"Quote ID: {quote.get('id', '')}\n"
        f"Name: {quote.get('name', '')}\n"
        f"Email: {quote.get('email', '')}\n"
        f"Phone: {quote.get('phone') or 'Not provided'}\n"
        f"Business: {quote.get('business_name', '')}\n"
        f"Budget range: {quote.get('budget') or 'Not provided'}\n"
        f"Submitted: {quote.get('created_at', '')}\n\n"
        "What they need:\n"
        f"{quote.get('need', '')}\n\n"
        "Nexus is replying to the customer and starting a "
        f"built-{'app' if quote_draft_kind(quote) == 'app' else 'site'} draft."
    )


def quote_reply_prompt(quote: Mapping[str, Any]) -> str:
    return (
        "Write the reply email for this new tzhhmsites quote request.\n\n"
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
        f"Thanks for reaching out to tzhhmsites about {business}. I've got your "
        f"note about {need}.\n\n"
        "I'll review the details and reply with next steps and a clear plan "
        "within one business day. If you want to add anything, just reply to "
        "this email.\n\n"
        "HillaryShehid\n"
        "tzhhmsites · Toronto\n"
    )


def quote_draft_kind(quote: Mapping[str, Any]) -> str:
    """Return 'app' when the quote asks for an app, tool, dashboard, form or portal."""
    need = str(quote.get("need") or "")
    return detect_kind(need)


def quote_builder_prompt(quote: Mapping[str, Any]) -> str:
    need = " ".join(str(quote.get("need") or "").split())
    phone = str(quote.get("phone") or "").strip()
    contact = str(quote.get("email") or "").strip()
    if phone:
        contact = f"{contact}, {phone}"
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
        "client's details, and a warm visual style. Use teal #5ff0d3 as the "
        "primary accent with small violet accents, real SVG icons, no emoji, and "
        "no placeholder text. Make it feel hand-crafted and ready for the owner "
        "to review and publish."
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

    # 2. Draft and send the customer reply from the shared mailbox.
    quote = store.get_quote(user_id, quote_id)
    if quote.get("reply_status") != "sent":
        reply_body = ""
        if gateway is None and app is not None:
            try:
                gateway = build_gateway_for_user(app, user_id)
            except Exception:  # noqa: BLE001 - fall back to the template
                logger.exception("Could not build a model gateway for quote %s.", quote_id)
                gateway = None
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
                reply_body = text[:6000]
            except Exception as exc:  # noqa: BLE001 - template keeps the reply moving
                logger.warning("Quote reply model failed; using template: %s", exc)
                log(
                    "Reply model unavailable",
                    "Used the standard reply template instead.",
                    status="info",
                )
        if not reply_body:
            reply_body = fallback_quote_reply(quote)
        subject = f"Re: Your tzhhmsites quote request — {quote['business_name']}"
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
