"""Shared AgentMail inbox polling and safe automatic replies.

Inbound email text is untrusted data. The automatic path only asks the model
for a reply body and sends it back through AgentMail. It never calls owner
tools, changes business records, sends money, deletes data, or edits code.
A failed automatic reply is recorded once and is not retried in a loop.
"""

from __future__ import annotations

import logging
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.core.config import load_gateway_settings, settings
from app.db import LOCAL_USER_ID
from app.personality import system_prompt
from app.services import agentmail_service
from app.services.agentmail_service import (
    AGENTMAIL_FROM_EMAIL,
    AGENTMAIL_INBOX_ID,
    AgentMailError,
    AgentMailRateLimitError,
    message_body,
    parse_address,
    parse_address_list,
)
from app.services.auth_store import UserStore
from app.services.clock import clock_context, now_utc, resolve_timezone
from app.services.email_inbox_store import EmailInboxStore
from app.services.email_service import (
    INBOUND_REPLY_RULES,
    EmailSendError,
    inbound_reply_prompt,
    parse_inbound_reply,
)
from app.services.email_store import EmailStore
from app.services.model_gateway import (
    ModelGateway,
    ProviderBusyError,
    ProviderError,
)
from app.services.nexus_router import pool_for_user_id

logger = logging.getLogger(__name__)

EMAIL_SCHEDULER_INTERVAL_SECONDS = 900.0
MAX_SYNC_PAGES = 3
AUTO_REPLY_SKIP_LOCAL_PARTS = {
    "mailer-daemon",
    "postmaster",
    "no-reply",
    "noreply",
    "do-not-reply",
    "donotreply",
}
AUTO_REPLY_SKIP_LABELS = {"sent", "draft", "spam", "blocked", "trash"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def build_owner_gateway(app: Any) -> ModelGateway:
    """Build a gateway for the owner account without a browser request."""
    config = load_gateway_settings()
    pool = pool_for_user_id(app, LOCAL_USER_ID)
    local_owner = not bool(getattr(app.state, "auth_required", False))
    user = None
    try:
        user = UserStore(settings.database_path).get_user(LOCAL_USER_ID)
    except Exception:  # noqa: BLE001 - fall back to default persona and zone
        user = None
    zone = resolve_timezone(getattr(user, "timezone", None))
    personality = getattr(user, "personality", "") or None
    return ModelGateway(
        base_url=config.base_url,
        api_key=config.api_key if local_owner else "",
        model=config.model,
        timeout_seconds=config.timeout_seconds,
        system_prompt=system_prompt(personality),
        key_router=pool,
        clock_context=clock_context(now_utc(), zone),
    )


def _normalize_inbound(
    summary: dict[str, Any], detail: dict[str, Any]
) -> dict[str, Any]:
    from_name, from_email = parse_address(detail.get("from") or summary.get("from"))
    to_list = [
        address
        for _, address in parse_address_list(detail.get("to") or summary.get("to"))
    ]
    body = message_body(detail) or message_body(summary)
    preview = str(detail.get("preview") or summary.get("preview") or body[:200])
    headers = detail.get("headers") if isinstance(detail.get("headers"), dict) else {}
    labels = detail.get("labels") or summary.get("labels") or []
    message_id = str(detail.get("message_id") or summary.get("message_id") or "").strip()
    thread_id = str(detail.get("thread_id") or summary.get("thread_id") or "").strip()
    return {
        "message_id": message_id,
        "thread_id": thread_id or message_id,
        "from_email": from_email,
        "from_name": from_name,
        "to": to_list,
        "subject": str(detail.get("subject") or summary.get("subject") or "").strip(),
        "body": body,
        "preview": preview,
        "timestamp": str(
            detail.get("timestamp") or summary.get("timestamp") or _now()
        ),
        "in_reply_to": detail.get("in_reply_to") or summary.get("in_reply_to"),
        "labels": labels if isinstance(labels, list) else [],
        "headers": headers if isinstance(headers, dict) else {},
    }


def _skip_reason(message: dict[str, Any]) -> str | None:
    from_email = str(message.get("from_email") or "").lower()
    if not from_email:
        return "The sender address is missing."
    if from_email == AGENTMAIL_INBOX_ID.lower():
        return "The message came from the Nexus mailbox."
    local_part = from_email.split("@", 1)[0]
    if local_part in AUTO_REPLY_SKIP_LOCAL_PARTS:
        return "The sender looks automated."
    labels = {
        str(item).strip().lower()
        for item in (message.get("labels") or [])
        if str(item).strip()
    }
    if labels & AUTO_REPLY_SKIP_LABELS:
        return "The message has a label that disables automatic replies."
    headers = message.get("headers") if isinstance(message.get("headers"), dict) else {}
    auto_submitted = str(
        headers.get("Auto-Submitted") or headers.get("auto-submitted") or ""
    ).strip().lower()
    if auto_submitted and auto_submitted != "no":
        return "The message is marked Auto-Submitted."
    if not str(message.get("body") or "").strip():
        return "The message has no readable text body."
    return None


def _reply_failure_text(exc: Exception) -> str:
    if isinstance(exc, (AgentMailRateLimitError, EmailSendError)):
        return str(exc) or "Nexus could not send the reply."
    if isinstance(exc, (ProviderBusyError, ProviderError)):
        return str(exc) or "Nexus could not write a reply right now."
    return str(exc) or "Nexus could not write a reply right now."


def generate_inbound_reply(
    gateway: ModelGateway, inbound: dict[str, Any], profile_context: str = ""
) -> dict[str, str]:
    prompt = inbound_reply_prompt(inbound, profile_context=profile_context)
    reply = gateway.reply(
        [{"role": "user", "content": prompt}],
        context=INBOUND_REPLY_RULES,
        skip_examples=True,
    )
    if reply.source == "mock":
        raise ProviderError(
            "Nexus has no model configured yet. Add a provider key on NexusRoute, then try again."
        )
    return parse_inbound_reply(
        reply.text,
        recipient=str(inbound.get("from_email") or ""),
        subject=str(inbound.get("subject") or ""),
        instruction=f"Automatic reply to {inbound.get('from_email') or 'sender'}",
    )


def _mailbox_allows_auto_reply(database_path: str | Path, recipient: str) -> tuple[bool, str]:
    """Check the shared mailbox's ramp limit before an automatic reply."""
    from app.services.researcher_store import ResearcherStore

    store = ResearcherStore(database_path)
    activity = store.outreach_activity()
    contacted = {address for address, _ in activity}
    sender = str(recipient or "").strip().lower()
    if sender and sender in contacted:
        # Replying to someone already counted does not add a new recipient.
        return True, ""
    quota = store.quota("")
    if quota["limit_reached"]:
        return False, quota["note"]
    return True, ""


def deliver_inbound_reply(
    email_store: EmailStore,
    inbox_store: EmailInboxStore,
    stored_message: dict[str, Any],
    gateway: ModelGateway,
    *,
    allow_statuses: tuple[str, ...] = ("pending", "failed"),
    profile_context: str = "",
    enforce_mailbox_quota: bool = False,
) -> dict[str, Any]:
    """Write and send one reply to an inbound stored message, once."""
    message_id = str(stored_message.get("message_id") or "").strip()
    if not message_id:
        return stored_message
    if not inbox_store.claim_auto_reply(message_id, allow_statuses=allow_statuses):
        return inbox_store.get_message(message_id) or stored_message
    current = inbox_store.get_message(message_id) or stored_message
    if current.get("direction") != "inbound":
        inbox_store.finish_auto_reply(message_id, "skipped", error="Not an inbound message.")
        return inbox_store.get_message(message_id) or current
    reason = _skip_reason(current)
    if reason:
        inbox_store.finish_auto_reply(message_id, "skipped", error=reason)
        return inbox_store.get_message(message_id) or current
    if enforce_mailbox_quota:
        allowed, quota_reason = _mailbox_allows_auto_reply(
            email_store.path, str(current.get("from_email") or "")
        )
        if not allowed:
            inbox_store.finish_auto_reply(
                message_id,
                "skipped",
                error=f"{quota_reason} Reply is waiting for the owner or the next window.",
            )
            return inbox_store.get_message(message_id) or current

    match = inbox_store.match_inbound(
        thread_id=str(current.get("thread_id") or ""),
        from_email=str(current.get("from_email") or ""),
    )
    user_id = str(match.get("user_id") or LOCAL_USER_ID)
    company_id = match.get("company_id")
    company_name = match.get("company_name") or None
    recipient = str(current.get("from_email") or "").lower()
    instruction = f"Automatic reply to {recipient}: {current.get('subject') or '(no subject)'}"
    reply_subject = (
        f"Re: {current.get('subject')}"
        if current.get("subject")
        else "Re: Your email"
    )
    if reply_subject.lower().startswith("re: re:"):
        reply_subject = reply_subject[4:]

    try:
        reply = generate_inbound_reply(
            gateway, current, profile_context=profile_context
        )
    except Exception as exc:  # noqa: BLE001 - a reply failure is stored, not retried
        text = _reply_failure_text(exc)
        logger.warning("Nexus auto-reply model failed for %s: %s", message_id, text)
        inbox_store.finish_auto_reply(message_id, "failed", error=text)
        return inbox_store.get_message(message_id) or current

    reply_subject = reply.get("subject") or reply_subject
    reply_body = reply.get("body") or ""
    try:
        result = agentmail_service.reply_to_message(
            message_id=message_id,
            body=reply_body,
        )
    except Exception as exc:  # noqa: BLE001 - store one clear failure, never loop
        text = _reply_failure_text(exc)
        logger.warning("Nexus auto-reply send failed for %s: %s", message_id, text)
        try:
            failed = email_store.record_failed(
                instruction=instruction,
                recipient=recipient,
                subject=reply_subject,
                body=reply_body,
                error=text,
                thread_id=str(current.get("thread_id") or ""),
                provider="agentmail",
                auto_sent=True,
                in_reply_to=message_id,
                company_id=company_id,
                company_name=company_name,
                user_id=user_id,
            )
            inbox_store.finish_auto_reply(
                message_id, "failed", reply_email_id=failed["id"], error=text
            )
        except Exception:  # noqa: BLE001 - keep the original error on the message
            inbox_store.finish_auto_reply(message_id, "failed", error=text)
        return inbox_store.get_message(message_id) or current

    reply_message_id = result.get("message_id") or ""
    thread_id = result.get("thread_id") or str(current.get("thread_id") or "")
    try:
        sent = email_store.record_sent(
            instruction=instruction,
            recipient=recipient,
            subject=reply_subject,
            body=reply_body,
            provider_message_id=reply_message_id,
            thread_id=thread_id,
            provider="agentmail",
            auto_sent=True,
            in_reply_to=message_id,
            company_id=company_id,
            company_name=company_name,
            user_id=user_id,
        )
        inbox_store.record_outbound(
            thread_id=thread_id,
            message_id=reply_message_id,
            from_email=AGENTMAIL_FROM_EMAIL,
            to=[recipient],
            subject=reply_subject,
            body=reply_body,
            auto_reply=True,
            in_reply_to=message_id,
            company_id=company_id,
            company_name=company_name,
            user_id=user_id,
        )
        inbox_store.finish_auto_reply(
            message_id,
            "replied",
            reply_email_id=sent["id"],
            reply_message_id=reply_message_id,
        )
    except Exception:  # noqa: BLE001 - the email was sent; record what we can
        logger.exception("AgentMail reply sent for %s but local logging failed.", message_id)
        inbox_store.finish_auto_reply(
            message_id, "replied", reply_message_id=reply_message_id
        )
    logger.info("Nexus auto-replied to %s in thread %s.", recipient, thread_id or "unknown")
    return inbox_store.get_message(message_id) or current


def sync_agentmail_inbox(
    database_path: str | Path,
    *,
    gateway: ModelGateway | None = None,
    auto_reply: bool = True,
    limit: int = 50,
) -> dict[str, Any]:
    """Read the shared inbox once and let Nexus reply to new inbound mail."""
    email_store = EmailStore(database_path)
    inbox_store = EmailInboxStore(database_path)
    checked_at = _now()
    if not agentmail_service.agentmail_configured():
        message = "AgentMail is not configured. Set AGENTMAIL_API_KEY on the server."
        inbox_store.set_sync_state(
            last_checked_at=checked_at, last_error=message
        )
        return {
            "ok": False,
            "configured": False,
            "checked": 0,
            "new_messages": 0,
            "auto_replied": 0,
            "errors": [message],
            "last_checked_at": checked_at,
            "message": message,
        }

    api_key = agentmail_service.agentmail_api_key()
    checked = 0
    new_messages = 0
    auto_replied = 0
    errors: list[str] = []
    page_token: str | None = None
    rate_limited = False
    try:
        for page in range(MAX_SYNC_PAGES):
            listing = agentmail_service.list_messages(
                api_key=api_key, limit=limit, page_token=page_token
            )
            messages = listing.get("messages") or []
            for item in messages:
                if not isinstance(item, dict):
                    continue
                checked += 1
                message_id = str(item.get("message_id") or "").strip()
                if not message_id:
                    continue
                if inbox_store.get_message(message_id) is not None:
                    continue
                _, from_email = parse_address(item.get("from"))
                if not from_email:
                    continue
                # Our own sent messages are stored when Nexus sends them.
                if from_email == AGENTMAIL_INBOX_ID.lower():
                    continue
                labels = item.get("labels") if isinstance(item.get("labels"), list) else []
                label_set = {str(label).strip().lower() for label in labels}
                if label_set & {"sent", "draft"}:
                    continue
                try:
                    detail = agentmail_service.get_message(
                        message_id, api_key=api_key
                    )
                except AgentMailRateLimitError as exc:
                    errors.append(str(exc))
                    logger.warning(
                        "AgentMail rate limit while reading message %s: %s",
                        message_id,
                        exc,
                    )
                    rate_limited = True
                    break
                except AgentMailError as exc:
                    errors.append(str(exc))
                    logger.warning(
                        "AgentMail could not read message %s: %s", message_id, exc
                    )
                    continue
                normalized = _normalize_inbound(item, detail)
                if not normalized["from_email"]:
                    continue
                skip_reason = _skip_reason(normalized)
                if normalized["from_email"] == AGENTMAIL_INBOX_ID.lower():
                    continue
                match = inbox_store.match_inbound(
                    thread_id=normalized["thread_id"],
                    from_email=normalized["from_email"],
                )
                stored, created = inbox_store.record_inbound(
                    normalized,
                    match,
                    auto_reply_status="skipped" if skip_reason else "pending",
                )
                if not created:
                    continue
                new_messages += 1
                if skip_reason:
                    inbox_store.finish_auto_reply(
                        message_id, "skipped", error=skip_reason
                    )
                    continue
                outreach_result: dict[str, Any] = {"matched": False}
                try:
                    from app.services.researcher_outreach import handle_outreach_reply

                    outreach_result = handle_outreach_reply(
                        database_path, stored, match, gateway=gateway
                    )
                except Exception:  # noqa: BLE001 - inbox sync must keep going
                    logger.exception(
                        "Could not apply Researcher reply handling for %s.", message_id
                    )
                if outreach_result.get("matched") and outreach_result.get("skip_auto_reply"):
                    inbox_store.finish_auto_reply(
                        message_id,
                        "skipped",
                        error=str(
                            outreach_result.get("reason")
                            or "This reply needs the owner."
                        ),
                    )
                    continue
                # A new inbound email that asks for a quote becomes a Business
                # quote request, so Nexus can suggest a price from its scope.
                if not outreach_result.get("matched"):
                    try:
                        from app.services.quote_intake import (
                            create_quote_from_email,
                            looks_like_quote_request_email,
                            resolve_owner_user_id,
                        )
                        from app.services.quote_pricing import (
                            suggest_quote_price_for_quote,
                        )

                        if looks_like_quote_request_email(
                            stored.get("subject"), stored.get("body")
                        ):
                            quote_user = str(match.get("user_id") or resolve_owner_user_id(database_path))
                            quote = create_quote_from_email(
                                user_id=quote_user,
                                message=stored,
                                company_id=match.get("company_id"),
                                company_name=str(match.get("company_name") or ""),
                                database_path=database_path,
                            )
                            if quote is not None and gateway is not None:
                                suggest_quote_price_for_quote(
                                    quote_user,
                                    quote["id"],
                                    database_path=database_path,
                                    gateway=gateway,
                                )
                    except Exception:  # noqa: BLE001 - inbox sync must keep going
                        logger.exception(
                            "Could not create a Business quote from email %s.",
                            message_id,
                        )
                if auto_reply and gateway is not None:
                    result = deliver_inbound_reply(
                        email_store,
                        inbox_store,
                        stored,
                        gateway,
                        profile_context=str(outreach_result.get("profile_context") or ""),
                        enforce_mailbox_quota=True,
                    )
                    if result.get("auto_reply_status") == "replied":
                        auto_replied += 1
                    elif result.get("auto_reply_status") == "failed":
                        errors.append(
                            str(
                                result.get("auto_reply_error")
                                or "Nexus could not reply to an inbound email."
                            )
                        )
            if rate_limited:
                break
            next_token = listing.get("next_page_token")
            if not next_token or page + 1 >= MAX_SYNC_PAGES:
                break
            page_token = str(next_token)
    except AgentMailRateLimitError as exc:
        # One clear message. No retry loop; the next 15-minute poll tries once.
        errors.append(str(exc))
        logger.warning("AgentMail inbox check rate limited: %s", exc)
    except AgentMailError as exc:
        errors.append(str(exc))
        logger.warning("AgentMail inbox check failed: %s", exc)

    last_error = "; ".join(errors)[:1000] if errors else None
    inbox_store.set_sync_state(
        last_checked_at=checked_at,
        last_error=last_error,
        last_new_messages=new_messages,
        last_auto_replied=auto_replied,
    )
    if new_messages or auto_replied:
        logger.info(
            "AgentMail inbox checked: %s new message(s), %s automatic reply(ies).",
            new_messages,
            auto_replied,
        )
    return {
        "ok": not errors,
        "configured": True,
        "checked": checked,
        "new_messages": new_messages,
        "auto_replied": auto_replied,
        "errors": errors,
        "last_checked_at": checked_at,
        "message": "; ".join(errors)
        if errors
        else (
            f"Checked {checked} message(s). {new_messages} new, {auto_replied} replied."
        ),
    }


def run_email_scheduler(
    stop: threading.Event,
    database_path: str | Path,
    app: Any = None,
    interval: float = EMAIL_SCHEDULER_INTERVAL_SECONDS,
) -> None:
    """Poll the shared inbox every 15 minutes until shutdown."""
    if not agentmail_service.agentmail_configured():
        logger.info("AgentMail inbox polling is idle: AGENTMAIL_API_KEY is not set.")
    else:
        logger.info("AgentMail inbox scheduler started (every 15 minutes).")
    while not stop.is_set():
        if agentmail_service.agentmail_configured():
            try:
                gateway = build_owner_gateway(app) if app is not None else None
                result = sync_agentmail_inbox(
                    database_path, gateway=gateway, auto_reply=gateway is not None
                )
                if result.get("errors"):
                    logger.warning(
                        "AgentMail inbox poll finished with a problem: %s",
                        result["errors"],
                    )
                try:
                    from app.services.researcher_outreach import process_outreach_queue

                    process_outreach_queue(database_path)
                except Exception:  # noqa: BLE001 - queue sending must not stop polling
                    logger.exception("Researcher outreach queue failed; waiting for the next pass.")
            except Exception:  # noqa: BLE001 - a scheduler loop must keep running
                logger.exception("AgentMail inbox poll failed; waiting for the next pass.")
        stop.wait(max(0.5, float(interval)))
