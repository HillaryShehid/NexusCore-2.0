"""Email API: shared AgentMail mailbox, drafts, automatic sends and replies.

Every Nexus account uses the one shared AgentMail identity
``Hilal Shahid <tzhhmsites@agentmail.to>`` for inbox, drafts, sending and replies.
Outbound subjects and bodies always use the name Hilal Shahid and the business
name TZHHMsites.
Legacy Resend/SMTP rows in ``email_accounts`` stay readable and still work when
AgentMail is not configured, so older installs and tests keep working.

Nexus can draft and send by itself through ``POST /api/email/drafts`` with
``send: true`` and through automatic replies to inbound mail. The existing
draft/review UI remains for manual edits and manual "Send for real" sends.
"""

from __future__ import annotations

import logging
from functools import lru_cache
from typing import Any, Literal, NoReturn

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from app.api.auth import AuthUser, get_current_user
from app.api.chat import get_gateway
from app.core.config import settings
from app.services import agentmail_service
from app.services.agentmail_service import (
    AGENTMAIL_FROM_EMAIL,
    AGENTMAIL_FROM_NAME,
    AGENTMAIL_INBOX_ID,
    AgentMailRateLimitError,
    mask_secret,
    ramp_limits,
)
from app.services.email_inbox import (
    build_owner_gateway,
    deliver_inbound_reply,
    sync_agentmail_inbox,
)
from app.services.email_inbox_store import EmailInboxStore
from app.services.email_service import (
    EMAIL_WRITING_RULES,
    EmailSendError,
    draft_prompt,
    normalize_email_identity,
    parse_draft,
    regenerate_prompt,
    revise_prompt,
    send_email_via_account,
    test_smtp_connection,
)
from app.services.email_store import (
    BODY_LIMIT,
    CHANGE_LIMIT,
    INSTRUCTION_LIMIT,
    RECIPIENT_LIMIT,
    SUBJECT_LIMIT,
    EmailAccountStore,
    EmailConflictError,
    EmailStore,
    clean_smtp_config,
    clean_smtp_target,
    recipient_list,
)
from app.services.key_vault import KeyVaultError
from app.services.model_gateway import (
    ModelGateway,
    ProviderBusyError,
    ProviderError,
)

logger = logging.getLogger(__name__)


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(
    prefix="/email",
    tags=["email"],
    dependencies=[Depends(_no_store)],
)


@lru_cache(maxsize=4)
def _email_store_for(path: str) -> EmailStore:
    return EmailStore(path)


def get_email_store() -> EmailStore:
    return _email_store_for(settings.database_path)


@lru_cache(maxsize=4)
def _account_store_for(path: str, secret: str) -> EmailAccountStore:
    return EmailAccountStore(path, secret)


def get_email_account_store(request: Request) -> EmailAccountStore:
    return _account_store_for(
        settings.database_path, str(getattr(request.app.state, "secret_key", ""))
    )


@lru_cache(maxsize=4)
def _inbox_store_for(path: str) -> EmailInboxStore:
    return EmailInboxStore(path)


def get_email_inbox_store() -> EmailInboxStore:
    return _inbox_store_for(settings.database_path)


def get_email_gateway(request: Request) -> ModelGateway:
    """Model gateway for the shared mailbox owner, used for automatic replies."""
    return build_owner_gateway(request.app)


class EmailOut(BaseModel):
    id: str
    instruction: str
    to: str
    subject: str
    body: str
    status: Literal["draft", "sent", "failed"]
    revision: int
    error: str | None = None
    provider_message_id: str | None = None
    thread_id: str | None = None
    provider: str = ""
    auto_sent: bool = False
    in_reply_to: str | None = None
    company_id: str | None = None
    company_name: str | None = None
    created_at: str
    updated_at: str
    sent_at: str | None = None


class EmailDraftIn(BaseModel):
    instruction: str = Field(min_length=1, max_length=INSTRUCTION_LIMIT)
    send: bool = False


class EmailUpdateIn(BaseModel):
    to: str | None = Field(default=None, max_length=RECIPIENT_LIMIT)
    subject: str | None = Field(default=None, max_length=SUBJECT_LIMIT)
    body: str | None = Field(default=None, max_length=BODY_LIMIT)


class EmailReviseIn(BaseModel):
    change: str | None = Field(default=None, max_length=CHANGE_LIMIT)
    regenerate: bool = False


class EmailSendIn(BaseModel):
    approved: bool = False
    revision: int = Field(ge=1)


class EmailSettingsIn(BaseModel):
    provider: Literal["agentmail", "resend", "smtp"] = "resend"
    api_key: str | None = Field(default=None, max_length=4096)
    from_email: str = Field(min_length=3, max_length=254)
    from_name: str = Field(default="", max_length=80)
    host: str | None = Field(default=None, max_length=255)
    port: int | None = Field(default=None, ge=1, le=65535)
    username: str | None = Field(default=None, max_length=320)
    password: str | None = Field(default=None, max_length=4096)
    tls: bool = True


class LegacyEmailSummaryOut(BaseModel):
    provider: str = "resend"
    from_email: str = ""
    from_name: str = ""
    masked_key: str = ""
    updated_at: str | None = None


class EmailSettingsOut(BaseModel):
    configured: bool
    provider: Literal["agentmail", "resend", "smtp"] = "resend"
    from_email: str
    from_name: str
    masked_key: str
    updated_at: str | None = None
    host: str = ""
    port: int = 465
    username: str = ""
    tls: bool = True
    password_set: bool = False
    masked_password: str = ""
    shared: bool = False
    inbox_id: str = ""
    legacy_configured: bool = False
    legacy: LegacyEmailSummaryOut | None = None
    ramp_limits: dict[str, int] = Field(default_factory=dict)
    last_sync_at: str | None = None
    last_sync_error: str | None = None


class SmtpTestIn(BaseModel):
    host: str = Field(min_length=1, max_length=255)
    port: int = Field(default=465, ge=1, le=65535)
    username: str = Field(min_length=1, max_length=320)
    password: str | None = Field(default=None, max_length=4096)
    tls: bool = True


class EmailTestOut(BaseModel):
    ok: bool = True
    message: str


class EmailMessageOut(BaseModel):
    id: str
    message_id: str
    thread_id: str
    direction: Literal["inbound", "outbound"]
    from_email: str
    from_name: str = ""
    to: list[str] = Field(default_factory=list)
    subject: str = ""
    body: str = ""
    preview: str = ""
    timestamp: str
    in_reply_to: str | None = None
    auto_reply: bool = False
    auto_reply_status: str = "not_applicable"
    auto_reply_error: str | None = None
    reply_email_id: str | None = None
    reply_message_id: str | None = None
    matched_company_id: str | None = None
    matched_company_name: str | None = None
    matched_user_id: str | None = None
    labels: list[str] = Field(default_factory=list)
    created_at: str | None = None
    updated_at: str | None = None


class EmailThreadOut(BaseModel):
    thread_id: str
    subject: str = ""
    counterparty_email: str = ""
    counterparty_name: str = ""
    matched_company_id: str | None = None
    matched_company_name: str | None = None
    matched_user_id: str | None = None
    last_message_at: str
    last_direction: str = ""
    unread_count: int = 0
    latest_auto_reply_status: str = "not_applicable"
    latest_auto_reply_error: str | None = None
    needs_attention: bool = False
    messages: list[EmailMessageOut] = Field(default_factory=list)
    created_at: str | None = None
    updated_at: str | None = None


class EmailSyncOut(BaseModel):
    ok: bool
    configured: bool
    checked: int = 0
    new_messages: int = 0
    auto_replied: int = 0
    errors: list[str] = Field(default_factory=list)
    last_checked_at: str | None = None
    message: str = ""


def _fail(exc: Exception) -> NoReturn:
    if isinstance(exc, LookupError):
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if isinstance(exc, EmailConflictError):
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    raise HTTPException(status_code=422, detail=str(exc)) from exc


def _ask_model(gateway: ModelGateway, prompt: str) -> str:
    try:
        reply = gateway.reply(
            [{"role": "user", "content": prompt}],
            context=EMAIL_WRITING_RULES,
            skip_examples=True,
        )
    except ProviderBusyError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except ProviderError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    if reply.source == "mock":
        raise HTTPException(
            status_code=503,
            detail=(
                "Nexus has no model configured yet. Add a provider key on "
                "NexusRoute, then try again."
            ),
        )
    return reply.text


def _legacy_public(accounts: EmailAccountStore, user_id: str) -> dict[str, Any] | None:
    try:
        return accounts.public(user_id)
    except KeyVaultError:
        raise
    except Exception:  # noqa: BLE001 - a damaged legacy row must not hide shared mail
        return None


def _settings_payload(
    accounts: EmailAccountStore | None,
    inbox_store: EmailInboxStore,
    user_id: str,
) -> dict[str, Any]:
    key = agentmail_service.agentmail_api_key()
    sync_state = inbox_store.get_sync_state()
    if key:
        try:
            legacy = _legacy_public(accounts, user_id) if accounts is not None else None
        except KeyVaultError:
            # A damaged legacy row must not hide the shared mailbox.
            legacy = None
        legacy_summary = None
        if legacy and legacy.get("configured"):
            legacy_summary = {
                "provider": legacy.get("provider") or "resend",
                "from_email": legacy.get("from_email") or "",
                "from_name": legacy.get("from_name") or "",
                "masked_key": legacy.get("masked_key") or "",
                "updated_at": legacy.get("updated_at"),
            }
        return {
            "configured": True,
            "provider": "agentmail",
            "from_email": AGENTMAIL_FROM_EMAIL,
            "from_name": AGENTMAIL_FROM_NAME,
            "masked_key": mask_secret(key),
            "updated_at": None,
            "host": "",
            "port": 465,
            "username": "",
            "tls": True,
            "password_set": False,
            "masked_password": "",
            "shared": True,
            "inbox_id": AGENTMAIL_INBOX_ID,
            "legacy_configured": legacy_summary is not None,
            "legacy": legacy_summary,
            "ramp_limits": ramp_limits(),
            "last_sync_at": sync_state.get("last_checked_at"),
            "last_sync_error": sync_state.get("last_error"),
        }
    legacy = accounts.public(user_id) if accounts is not None else None
    if legacy is None:
        legacy = {
            "configured": False,
            "provider": "resend",
            "from_email": "",
            "from_name": "",
            "masked_key": "",
            "updated_at": None,
            "host": "",
            "port": 465,
            "username": "",
            "tls": True,
            "password_set": False,
            "masked_password": "",
        }
    return {
        **legacy,
        "shared": False,
        "inbox_id": "",
        "legacy_configured": bool(legacy.get("configured")),
        "ramp_limits": ramp_limits(),
        "last_sync_at": sync_state.get("last_checked_at"),
        "last_sync_error": sync_state.get("last_error"),
    }


def _sender_account(
    accounts: EmailAccountStore, user_id: str
) -> dict[str, Any] | None:
    key = agentmail_service.agentmail_api_key()
    if key:
        return {
            "provider": "agentmail",
            "api_key": key,
            "from_email": AGENTMAIL_FROM_EMAIL,
            "from_name": AGENTMAIL_FROM_NAME,
            "inbox_id": AGENTMAIL_INBOX_ID,
        }
    return accounts.read(user_id)


def _sender_label(account: dict[str, Any]) -> str:
    provider = account.get("provider")
    if provider == "agentmail":
        return "AgentMail"
    if provider == "smtp":
        return "The SMTP server"
    return "Resend"


def _deliver_draft(
    store: EmailStore,
    inbox_store: EmailInboxStore,
    current: dict[str, Any],
    user_id: str,
    account: dict[str, Any],
    *,
    auto_sent: bool = False,
) -> dict[str, Any]:
    """Claim and send one draft through AgentMail or a legacy sender.

    Raises EmailSendError or ValueError after recording the failure on the draft.
    """
    email_id = current["id"]
    subject = normalize_email_identity(current["subject"].strip())
    body = normalize_email_identity(current["body"].strip())
    recipients = recipient_list(current["to"])
    if not subject:
        raise ValueError("Add a subject before sending.")
    if not body:
        raise ValueError("Write a body before sending.")
    try:
        claim_token = store.claim_for_send(email_id, user_id, int(current["revision"]))
    except (LookupError, EmailConflictError):
        raise

    provider = str(account.get("provider") or "")
    company = inbox_store.match_recipient(recipients[0]) if recipients else {}
    company_id = company.get("company_id") or None
    company_name = company.get("company_name") or None
    try:
        if provider == "agentmail":
            if current.get("in_reply_to"):
                result = agentmail_service.reply_to_message(
                    message_id=str(current["in_reply_to"]), body=body
                )
            else:
                result = agentmail_service.send_message(
                    recipients=recipients, subject=subject, body=body
                )
            message_id = result.get("message_id") or ""
            thread_id = result.get("thread_id") or ""
        else:
            message_id = send_email_via_account(
                account, recipients=recipients, subject=subject, body=body
            )
            thread_id = ""
    except EmailSendError as exc:
        try:
            store.mark_failed(
                email_id, user_id, claim_token, str(exc), provider=provider
            )
        except (LookupError, EmailConflictError):
            pass
        if isinstance(exc, AgentMailRateLimitError):
            logger.warning("AgentMail send limit reached for draft %s: %s", email_id, exc)
        raise
    except Exception as exc:
        logger.exception("Unexpected send failure for draft %s", email_id)
        try:
            store.mark_failed(
                email_id,
                user_id,
                claim_token,
                "The email could not be sent because of an unexpected error.",
                provider=provider,
            )
        except (LookupError, EmailConflictError):
            pass
        raise EmailSendError(
            "The email could not be sent. Check your connection and try again."
        ) from exc

    try:
        saved = store.mark_sent(
            email_id,
            user_id,
            claim_token,
            message_id,
            thread_id=thread_id,
            provider=provider,
            auto_sent=auto_sent,
            company_id=company_id,
            company_name=company_name,
        )
    except (LookupError, EmailConflictError) as exc:
        raise EmailSendError(
            f"{_sender_label(account)} accepted the email, but Nexus could not "
            "update this draft. Check your send history before trying again."
        ) from exc
    if provider == "agentmail":
        try:
            inbox_store.record_outbound(
                thread_id=thread_id,
                message_id=message_id,
                from_email=AGENTMAIL_FROM_EMAIL,
                to=recipients,
                subject=subject,
                body=body,
                auto_reply=auto_sent,
                in_reply_to=str(current.get("in_reply_to") or "") or None,
                company_id=company_id,
                company_name=company_name,
                user_id=user_id,
            )
        except Exception:  # noqa: BLE001 - the email was sent; keep the send log
            logger.exception("AgentMail sent draft %s but thread logging failed.", email_id)
    return saved


def _record_unclaimed_failure(
    store: EmailStore,
    draft: dict[str, Any],
    user_id: str,
    error: str,
    *,
    provider: str,
) -> dict[str, Any]:
    try:
        token = store.claim_for_send(draft["id"], user_id, int(draft["revision"]))
        return store.mark_failed(draft["id"], user_id, token, error, provider=provider)
    except (LookupError, EmailConflictError):
        return store.get_email(draft["id"], user_id) or draft


@router.get("", response_model=list[EmailOut])
def list_emails(
    store: EmailStore = Depends(get_email_store),
    user: AuthUser = Depends(get_current_user),
) -> list[EmailOut]:
    return [EmailOut(**row) for row in store.list_emails(user.id)]


@router.post("/drafts", response_model=EmailOut, status_code=201)
def create_draft(
    payload: EmailDraftIn,
    store: EmailStore = Depends(get_email_store),
    accounts: EmailAccountStore = Depends(get_email_account_store),
    inbox_store: EmailInboxStore = Depends(get_email_inbox_store),
    gateway: ModelGateway = Depends(get_gateway),
    user: AuthUser = Depends(get_current_user),
) -> EmailOut:
    instruction = " ".join(payload.instruction.split())
    if not instruction:
        raise HTTPException(
            status_code=422, detail="Write a short instruction for the email first."
        )
    text = _ask_model(gateway, draft_prompt(instruction))
    parsed = parse_draft(text, instruction=instruction)
    try:
        draft = store.create_draft(
            instruction=instruction,
            recipient=parsed["to"],
            subject=parsed["subject"],
            body=parsed["body"],
            user_id=user.id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if not payload.send:
        return EmailOut(**draft)

    # "Nexus sends": draft and deliver without asking for a manual approval click.
    try:
        account = _sender_account(accounts, user.id)
    except KeyVaultError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    if account is None:
        error = (
            "No sending account is set up. AgentMail is not configured on this "
            "server. Set AGENTMAIL_API_KEY before Nexus can send."
        )
        failed = _record_unclaimed_failure(
            store, draft, user.id, error, provider="agentmail"
        )
        return EmailOut(**failed)
    try:
        saved = _deliver_draft(
            store, inbox_store, draft, user.id, account, auto_sent=True
        )
    except (EmailSendError, ValueError) as exc:
        latest = store.get_email(draft["id"], user.id) or draft
        if latest.get("status") != "failed":
            latest = _record_unclaimed_failure(
                store,
                draft,
                user.id,
                str(exc),
                provider=str(account.get("provider") or ""),
            )
        return EmailOut(**latest)
    return EmailOut(**saved)


@router.get("/settings", response_model=EmailSettingsOut)
def get_settings(
    accounts: EmailAccountStore = Depends(get_email_account_store),
    inbox_store: EmailInboxStore = Depends(get_email_inbox_store),
    user: AuthUser = Depends(get_current_user),
) -> EmailSettingsOut:
    try:
        return EmailSettingsOut(**_settings_payload(accounts, inbox_store, user.id))
    except KeyVaultError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.put("/settings", response_model=EmailSettingsOut)
def save_settings(
    payload: EmailSettingsIn,
    accounts: EmailAccountStore = Depends(get_email_account_store),
    inbox_store: EmailInboxStore = Depends(get_email_inbox_store),
    user: AuthUser = Depends(get_current_user),
) -> EmailSettingsOut:
    if agentmail_service.agentmail_configured():
        raise HTTPException(
            status_code=409,
            detail=(
                "Shared AgentMail is active and handles all Nexus email. Old per-user "
                "sending account settings are read-only now."
            ),
        )
    if payload.provider == "agentmail":
        raise HTTPException(
            status_code=422,
            detail=(
                "AgentMail is the shared mailbox and is not configured on this "
                "server. Set AGENTMAIL_API_KEY instead of saving a per-user account."
            ),
        )
    try:
        accounts.save(
            user.id,
            provider=payload.provider,
            api_key=payload.api_key,
            from_email=payload.from_email,
            from_name=payload.from_name,
            host=payload.host,
            port=payload.port,
            username=payload.username,
            password=payload.password,
            tls=payload.tls,
        )
        return EmailSettingsOut(**_settings_payload(accounts, inbox_store, user.id))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except KeyVaultError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.delete("/settings", status_code=204)
def delete_settings(
    accounts: EmailAccountStore = Depends(get_email_account_store),
    user: AuthUser = Depends(get_current_user),
) -> None:
    if agentmail_service.agentmail_configured():
        raise HTTPException(
            status_code=409,
            detail=(
                "Shared AgentMail is active and handles all Nexus email. Old per-user "
                "sending account settings are kept as read-only history."
            ),
        )
    try:
        accounts.remove(user.id)
    except KeyVaultError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.post("/settings/test", response_model=EmailTestOut)
def test_email_settings(
    payload: SmtpTestIn,
    accounts: EmailAccountStore = Depends(get_email_account_store),
    user: AuthUser = Depends(get_current_user),
) -> EmailTestOut:
    """Open the SMTP connection and sign in only. No email is sent or saved."""
    try:
        target = clean_smtp_target(
            host=payload.host, port=payload.port, username=payload.username
        )
        raw_password = (payload.password or "").strip()
        if not raw_password:
            existing = accounts.read(user.id)
            if (
                existing is not None
                and existing["provider"] == "smtp"
                and existing["host"] == target["host"]
                and existing["username"] == target["username"]
            ):
                raw_password = existing["password"]
        config = clean_smtp_config(
            host=target["host"],
            port=target["port"],
            username=target["username"],
            password=raw_password,
            tls=payload.tls,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except KeyVaultError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    try:
        message = test_smtp_connection(config)
    except EmailSendError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return EmailTestOut(ok=True, message=message)


@router.get("/threads", response_model=list[EmailThreadOut])
def list_email_threads(
    inbox_store: EmailInboxStore = Depends(get_email_inbox_store),
    user: AuthUser = Depends(get_current_user),
) -> list[EmailThreadOut]:
    """Shared inbox threads for every Nexus account."""
    return [EmailThreadOut(**thread) for thread in inbox_store.list_threads(50)]


@router.get("/threads/{thread_id}", response_model=EmailThreadOut)
def get_email_thread(
    thread_id: str,
    inbox_store: EmailInboxStore = Depends(get_email_inbox_store),
    user: AuthUser = Depends(get_current_user),
) -> EmailThreadOut:
    thread = inbox_store.get_thread(thread_id)
    if thread is None:
        raise HTTPException(status_code=404, detail="That email thread was not found.")
    return EmailThreadOut(**thread)


@router.post("/threads/{thread_id}/read", response_model=EmailThreadOut)
def mark_email_thread_read(
    thread_id: str,
    inbox_store: EmailInboxStore = Depends(get_email_inbox_store),
    user: AuthUser = Depends(get_current_user),
) -> EmailThreadOut:
    if inbox_store.get_thread_row(thread_id) is None:
        raise HTTPException(status_code=404, detail="That email thread was not found.")
    inbox_store.mark_thread_read(thread_id)
    thread = inbox_store.get_thread(thread_id)
    if thread is None:
        raise HTTPException(status_code=404, detail="That email thread was not found.")
    return EmailThreadOut(**thread)


@router.post("/check", response_model=EmailSyncOut)
def check_email_now(
    inbox_store: EmailInboxStore = Depends(get_email_inbox_store),
    gateway: ModelGateway = Depends(get_email_gateway),
    user: AuthUser = Depends(get_current_user),
) -> EmailSyncOut:
    """Read the shared inbox now and let Nexus reply to new inbound mail."""
    result = sync_agentmail_inbox(
        inbox_store.path, gateway=gateway, auto_reply=True
    )
    return EmailSyncOut(**result)


@router.post("/messages/{message_id}/reply", response_model=EmailMessageOut)
def ask_nexus_to_reply(
    message_id: str,
    store: EmailStore = Depends(get_email_store),
    inbox_store: EmailInboxStore = Depends(get_email_inbox_store),
    gateway: ModelGateway = Depends(get_email_gateway),
    user: AuthUser = Depends(get_current_user),
) -> EmailMessageOut:
    """Retry or start Nexus's reply to one stored inbound message."""
    current = inbox_store.get_message(message_id)
    if current is None:
        raise HTTPException(status_code=404, detail="That incoming email was not found.")
    if current["direction"] != "inbound":
        raise HTTPException(
            status_code=409, detail="Nexus can only reply to an incoming email."
        )
    status = current["auto_reply_status"]
    if status == "replied":
        raise HTTPException(
            status_code=409, detail="Nexus already replied to this email."
        )
    if status == "processing":
        raise HTTPException(
            status_code=409, detail="Nexus is already writing a reply to this email."
        )
    if status == "skipped":
        reason = current.get("auto_reply_error") or "This email does not need an automatic reply."
        raise HTTPException(
            status_code=409,
            detail=f"Nexus skipped this email on purpose: {reason}",
        )
    updated = deliver_inbound_reply(
        store,
        inbox_store,
        current,
        gateway,
        allow_statuses=("pending", "failed"),
        enforce_mailbox_quota=True,
    )
    return EmailMessageOut(**updated)


@router.patch("/{email_id}", response_model=EmailOut)
def update_draft(
    email_id: str,
    payload: EmailUpdateIn,
    store: EmailStore = Depends(get_email_store),
    user: AuthUser = Depends(get_current_user),
) -> EmailOut:
    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(status_code=422, detail="Send at least one field to change.")
    try:
        saved = store.update_draft(email_id, user.id, **changes)
    except (ValueError, LookupError, EmailConflictError) as exc:
        _fail(exc)
    return EmailOut(**saved)


@router.post("/{email_id}/revise", response_model=EmailOut)
def revise_draft(
    email_id: str,
    payload: EmailReviseIn,
    store: EmailStore = Depends(get_email_store),
    gateway: ModelGateway = Depends(get_gateway),
    user: AuthUser = Depends(get_current_user),
) -> EmailOut:
    current = store.get_email(email_id, user.id)
    if current is None:
        raise HTTPException(status_code=404, detail="That email is not in this account.")
    if current["status"] == "sent":
        raise HTTPException(
            status_code=409, detail="This email was already sent and cannot be changed."
        )
    change = " ".join((payload.change or "").split())
    if not payload.regenerate and not change:
        raise HTTPException(
            status_code=422, detail="Tell Nexus what to change, or press Regenerate."
        )
    if payload.regenerate:
        text = _ask_model(gateway, regenerate_prompt(current["instruction"]))
        parsed = parse_draft(text, instruction=current["instruction"], regenerate=True)
    else:
        text = _ask_model(gateway, revise_prompt(current, change))
        parsed = parse_draft(
            text, instruction=current["instruction"], current=current
        )
    try:
        saved = store.update_draft(
            email_id,
            user.id,
            to=parsed["to"],
            subject=parsed["subject"],
            body=parsed["body"],
            expected_revision=current["revision"],
        )
    except (ValueError, LookupError, EmailConflictError) as exc:
        _fail(exc)
    return EmailOut(**saved)


@router.post("/{email_id}/send", response_model=EmailOut)
def send_email(
    email_id: str,
    payload: EmailSendIn,
    store: EmailStore = Depends(get_email_store),
    accounts: EmailAccountStore = Depends(get_email_account_store),
    inbox_store: EmailInboxStore = Depends(get_email_inbox_store),
    user: AuthUser = Depends(get_current_user),
) -> EmailOut:
    current = store.get_email(email_id, user.id)
    if current is None:
        raise HTTPException(status_code=404, detail="That email is not in this account.")
    if not payload.approved:
        raise HTTPException(
            status_code=409,
            detail=(
                "The draft is not approved. Click “Send for real” to approve and "
                "send the current version."
            ),
        )
    if current["status"] == "sent":
        raise HTTPException(status_code=409, detail="This email was already sent.")
    if current["revision"] != payload.revision:
        raise HTTPException(
            status_code=409,
            detail="The draft changed. Review the latest version before sending.",
        )
    try:
        account = _sender_account(accounts, user.id)
    except KeyVaultError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    if account is None:
        raise HTTPException(
            status_code=409,
            detail=(
                "No sending account is set up. Add Resend or SMTP details in "
                "Email settings before sending."
            ),
        )

    subject = current["subject"].strip()
    body = current["body"].strip()
    if not subject:
        raise HTTPException(status_code=422, detail="Add a subject before sending.")
    if not body:
        raise HTTPException(status_code=422, detail="Write a body before sending.")
    try:
        recipient_list(current["to"])
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    try:
        saved = _deliver_draft(
            store, inbox_store, current, user.id, account, auto_sent=False
        )
    except AgentMailRateLimitError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except EmailSendError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except (LookupError, EmailConflictError) as exc:
        _fail(exc)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return EmailOut(**saved)
