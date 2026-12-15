"""Draft-and-approve email API.

Nexus writes drafts through the same NexusRoute gateway that answers chat.
Nothing sends on a timer, on a draft request or from a background job. A real
send happens only when the owner clicks Send for real, which calls the send
endpoint with ``approved: true`` and the current draft revision.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal, NoReturn

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from app.api.auth import AuthUser, get_current_user
from app.api.chat import get_gateway
from app.core.config import settings
from app.services.email_service import (
    EMAIL_WRITING_RULES,
    EmailSendError,
    draft_prompt,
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
    created_at: str
    updated_at: str
    sent_at: str | None = None


class EmailDraftIn(BaseModel):
    instruction: str = Field(min_length=1, max_length=INSTRUCTION_LIMIT)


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
    provider: Literal["resend", "smtp"] = "resend"
    api_key: str | None = Field(default=None, max_length=4096)
    from_email: str = Field(min_length=3, max_length=254)
    from_name: str = Field(default="", max_length=80)
    host: str | None = Field(default=None, max_length=255)
    port: int | None = Field(default=None, ge=1, le=65535)
    username: str | None = Field(default=None, max_length=320)
    password: str | None = Field(default=None, max_length=4096)
    tls: bool = True


class EmailSettingsOut(BaseModel):
    configured: bool
    provider: Literal["resend", "smtp"] = "resend"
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


class SmtpTestIn(BaseModel):
    host: str = Field(min_length=1, max_length=255)
    port: int = Field(default=465, ge=1, le=65535)
    username: str = Field(min_length=1, max_length=320)
    password: str | None = Field(default=None, max_length=4096)
    tls: bool = True


class EmailTestOut(BaseModel):
    ok: bool = True
    message: str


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
        saved = store.create_draft(
            instruction=instruction,
            recipient=parsed["to"],
            subject=parsed["subject"],
            body=parsed["body"],
            user_id=user.id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return EmailOut(**saved)


@router.get("/settings", response_model=EmailSettingsOut)
def get_settings(
    accounts: EmailAccountStore = Depends(get_email_account_store),
    user: AuthUser = Depends(get_current_user),
) -> EmailSettingsOut:
    try:
        return EmailSettingsOut(**accounts.public(user.id))
    except KeyVaultError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.put("/settings", response_model=EmailSettingsOut)
def save_settings(
    payload: EmailSettingsIn,
    accounts: EmailAccountStore = Depends(get_email_account_store),
    user: AuthUser = Depends(get_current_user),
) -> EmailSettingsOut:
    try:
        saved = accounts.save(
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
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except KeyVaultError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return EmailSettingsOut(**saved)


@router.delete("/settings", status_code=204)
def delete_settings(
    accounts: EmailAccountStore = Depends(get_email_account_store),
    user: AuthUser = Depends(get_current_user),
) -> None:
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
    """Open the SMTP connection and sign in only. No email is sent or saved.

    This sync endpoint runs in FastAPI's thread pool, so the blocking SMTP
    connect and login do not block other requests.
    """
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
        account = accounts.read(user.id)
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
        recipients = recipient_list(current["to"])
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    # Claim the send before talking to the provider. Only the request that wins
    # this conditional update may send; edits and other sends get 409.
    try:
        claim_token = store.claim_for_send(email_id, user.id, payload.revision)
    except (LookupError, EmailConflictError) as exc:
        _fail(exc)

    # This sync endpoint runs in FastAPI's thread pool, so a blocking SMTP
    # connect/login/send does not block the event loop for other requests.
    provider_label = "The SMTP server" if account["provider"] == "smtp" else "Resend"
    try:
        message_id = send_email_via_account(
            account, recipients=recipients, subject=subject, body=body
        )
    except EmailSendError as exc:
        try:
            store.mark_failed(email_id, user.id, claim_token, str(exc))
        except (LookupError, EmailConflictError):
            pass
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except Exception as exc:
        try:
            store.mark_failed(
                email_id,
                user.id,
                claim_token,
                "The email could not be sent because of an unexpected error.",
            )
        except (LookupError, EmailConflictError):
            pass
        raise HTTPException(
            status_code=502,
            detail="The email could not be sent. Check your connection and try again.",
        ) from exc
    try:
        saved = store.mark_sent(email_id, user.id, claim_token, message_id)
    except (LookupError, EmailConflictError) as exc:
        raise HTTPException(
            status_code=502,
            detail=(
                f"{provider_label} accepted the email, but Nexus could not "
                "update this draft. Check your send history before trying again."
            ),
        ) from exc
    return EmailOut(**saved)
