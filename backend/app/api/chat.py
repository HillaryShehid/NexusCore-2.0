"""Chat API.

The conversation is written to SQLite before the model is called, so a provider
failure never loses what the user said. Durable facts the model marks are stored
in memory, recalled into later conversations, and never shown as markers.
"""

from __future__ import annotations

import logging
import re
from functools import lru_cache
from typing import Any, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.api.auth import AuthUser, get_current_user
from app.core.config import load_gateway_settings, settings
from app.db import LOCAL_USER_ID
from app.personality import system_prompt
from app.services.best_self import chat_system_prompt_for
from app.services.clock import clock_context, now_utc, plain_date_line, resolve_timezone
from app.services.chat_store import ChatStore, title_for
from app.services.chat_documents import (
    DOCUMENT_MARKER,
    DOCUMENT_ONLY_PROMPT,
    MAX_DOCUMENT_CHARS,
    ChatDocumentStore,
    fmt_size,
    prepare_document,
    public_document,
)
from app.services.nexus_router import NexusRouter, get_key_pool
from app.services.knowledge_store import knowledge_store_for
from app.services.image_store import ImageStore
from app.services.memory_store import (
    MEMORY_SECRET_MESSAGE,
    MemoryStore,
    SecretMemoryError,
    extract_facts,
)
from app.services.money_guard import (
    MoneyGuard,
    actual_chat_cost_cents,
    chat_service_label,
    cost_guard_detail,
    estimate_chat_cost,
    public_cost,
)
from app.services.model_gateway import ModelGateway, ProviderBusyError, ProviderError
from app.services.owner_tools import OwnerToolExecutor
from app.services.paste_store import (
    AUTO_SAVE_THRESHOLD,
    PASTE_BODY_MAX,
    PASTE_SECRET_WARNING,
    PasteStore,
    looks_like_secret,
    summarize_paste,
)
from app.services.reminders import (
    ReminderStore,
    format_when,
    looks_like_reminder,
    parse_reminder,
)
from app.services.tool_run_store import ToolRunStore
from app.services.usage_store import UsageStore, day_key, minute_key
from app.services.web_tools import MAX_TOOL_CALLS, OWNER_MAX_TOOL_CALLS, WebToolbox
from app.services.connectors import ConnectorToolbox
from app.services.account_dials import work_profile
from app.services.music import MergedChatTools, MusicToolbox
from app.services.omnivoice import OmniVoiceToolbox
from app.services.comfyui import ComfyUIToolbox

logger = logging.getLogger(__name__)

router = APIRouter()

MAX_FACTS_PER_REPLY = 3
MAX_MEMORIES_IN_CONTEXT = 5
LIGHT_MEMORIES_IN_CONTEXT = 2
FULL_MEMORY_RE = re.compile(
    r"(?i)\b(?:remember|recall|memories|memory|who am i|about me|"
    r"what do you know|what did i (?:say|tell|mention)|"
    r"my (?:business|work|name|company|shop|bakery|site|website|preferences))\b"
)
NO_TEXT_REPLY = "Noted."
MAX_IMAGE_CHARS = 8_000_000
IMAGE_MARKER = "\n\n[image attached]"
IMAGE_ONLY_PROMPT = "What is in this image?"
REMINDER_HELP = (
    "I can save a reminder in chat. Try “remind me in 10 minutes to take the "
    "chicken out”, “remind me at 6pm to call Sam”, or “remind me tomorrow at "
    "9am to send the invoice”."
)


@lru_cache(maxsize=8)
def _store_for(path: str) -> ChatStore:
    return ChatStore(path)


@lru_cache(maxsize=8)
def _memory_for(path: str) -> MemoryStore:
    return MemoryStore(path)


def get_store() -> ChatStore:
    return _store_for(settings.database_path)


def get_memory_store() -> MemoryStore:
    return _memory_for(settings.database_path)


@lru_cache(maxsize=8)
def _reminders_for(path: str) -> ReminderStore:
    return ReminderStore(path)


def get_gateway(
    request: Request,
    user: AuthUser = Depends(get_current_user),
    pool: NexusRouter = Depends(get_key_pool),
) -> ModelGateway:
    config = load_gateway_settings()
    # The single .env gateway belongs to the local owner. A hosted person may
    # only use keys in their own encrypted pool.
    local_owner = user.id == LOCAL_USER_ID and not request.app.state.auth_required
    zone = resolve_timezone(user.timezone)
    database_path = str(
        getattr(request.app.state, "database_path", None) or settings.database_path
    )
    return ModelGateway(
        base_url=config.base_url,
        api_key=config.api_key if local_owner else "",
        model=config.model,
        timeout_seconds=config.timeout_seconds,
        system_prompt=chat_system_prompt_for(
            database_path, user, personality=user.personality
        ),
        key_router=pool,
        clock_context=clock_context(now_utc(), zone),
    )


def memory_context_limit(message: str) -> int:
    """Small context for normal chat, none for one-word messages, full when asked."""
    words = re.findall(r"[A-Za-z0-9']+", message or "")
    if len(words) <= 1:
        return 0
    if FULL_MEMORY_RE.search(message or ""):
        return MAX_MEMORIES_IN_CONTEXT
    return LIGHT_MEMORIES_IN_CONTEXT


def build_memory_context(memories: list[dict]) -> str | None:
    if not memories:
        return None
    facts = "\n".join(f"- {memory['fact']}" for memory in memories)
    return (
        "Durable facts remembered from earlier conversations with this user:\n"
        f"{facts}\n"
        "Use them only when they are relevant. Do not invent facts that are not listed."
    )


class ChatRequest(BaseModel):
    message: str = Field(default="", max_length=PASTE_BODY_MAX)
    # A data URL (data:image/png;base64,...) read by the browser.
    image: str | None = Field(default=None, max_length=MAX_IMAGE_CHARS)
    # A data URL (data:application/pdf;base64,...) for PDF, DOCX, TXT, MD, CSV or JSON.
    document: str | None = Field(default=None, max_length=MAX_DOCUMENT_CHARS)
    document_name: str | None = Field(default=None, max_length=200)
    document_mime: str | None = Field(default=None, max_length=120)
    conversation_id: str | None = None
    # Optional IANA zone override. When omitted, the account timezone is used.
    timezone: str | None = Field(default=None, max_length=64)
    # Run anyway for this one job after the money guard asked a question.
    approve_cost: bool = False


class ReminderOut(BaseModel):
    id: int
    conversation_id: str
    text: str
    due_at: str
    timezone: str
    created_at: str


class ChatResponse(BaseModel):
    conversation_id: str
    reply: str
    source: Literal["mock", "model", "reminder", "local"]
    created_at: str
    user_message_id: int | None = None
    assistant_message_id: int | None = None
    user_content: str | None = None
    user_paste_id: str | None = None
    paste_warning: str | None = None
    document: dict[str, Any] | None = None
    reminder: ReminderOut | None = None
    routing: dict[str, Any] | None = None
    compression: dict[str, Any] | None = None
    cost: dict[str, Any] | None = None


class ClockOut(BaseModel):
    now: str
    timezone: str
    date_line: str


class ToolRunOut(BaseModel):
    id: int
    conversation_id: str | None = None
    tool: str
    query: str
    status: str
    detail: str
    result_count: int
    duration_ms: int
    created_at: str


class MessageOut(BaseModel):
    id: int
    role: Literal["user", "assistant"]
    content: str
    source: str | None = None
    unread: bool = False
    paste_id: str | None = None
    document: dict[str, Any] | None = None
    reminder_due_at: str | None = None
    created_at: str


class ConversationOut(BaseModel):
    id: str
    title: str
    created_at: str
    updated_at: str
    messages: list[MessageOut]


class ConversationSummary(BaseModel):
    id: str
    title: str
    created_at: str
    updated_at: str
    message_count: int


class MemoryOut(BaseModel):
    id: int
    fact: str
    created_at: str
    updated_at: str


class MemorySettingsIn(BaseModel):
    enabled: bool


class MemorySettingsOut(BaseModel):
    personal_enabled: bool
    global_enabled: bool
    enabled: bool


def _record_chat_usage_background(
    database_path: str,
    user_id: str,
    timezone_name: str,
    completed_at: Any,
    events: list[dict[str, Any]],
    compression: dict[str, Any] | None,
    key_router: Any,
) -> None:
    """Best-effort quota and savings write. Runs after the response is sent."""
    try:
        store = UsageStore(database_path)
        day = day_key(timezone_name, completed_at)
        minute = minute_key(completed_at)
        grouped: dict[str, list[int]] = {}
        for event in events:
            if not isinstance(event, dict):
                continue
            provider = str(event.get("provider") or "").strip().lower()
            if not provider:
                continue
            bucket = grouped.setdefault(provider, [0, 0, 0])
            try:
                bucket[0] += max(0, int(event.get("requests", 1) or 0))
                bucket[1] += max(0, int(event.get("tokens_in", 0) or 0))
                bucket[2] += max(0, int(event.get("tokens_out", 0) or 0))
            except (TypeError, ValueError):
                continue
        for provider, (requests, tokens_in, tokens_out) in grouped.items():
            store.record_provider(
                user_id,
                provider,
                day=day,
                minute=minute,
                requests=requests,
                tokens_in=tokens_in,
                tokens_out=tokens_out,
                now=completed_at,
            )
        if isinstance(compression, dict):
            try:
                before = max(0, int(compression.get("before_tokens", 0) or 0))
                after = max(0, int(compression.get("after_tokens", 0) or 0))
            except (TypeError, ValueError):
                before, after = 0, 0
            if before > 0 and str(compression.get("mode") or "") in {"light", "strong"}:
                mode = str(compression.get("mode"))
                store.record_compression(
                    user_id,
                    day=day,
                    mode=mode,
                    before_tokens=before,
                    after_tokens=after,
                    now=completed_at,
                )
                logger.info(
                    "Token compression mode=%s before=%d after=%d saved=%d%% fallback=%s",
                    mode,
                    before,
                    after,
                    int(compression.get("saved_percent", 0) or 0),
                    bool(compression.get("fallback")),
                )
        if key_router is not None and hasattr(key_router, "refresh_quota_cache"):
            key_router.refresh_quota_cache()
    except Exception as exc:  # noqa: BLE001 - usage must never affect chat
        logger.warning("Best-effort usage write skipped: %s", exc)


@router.post("/chat", response_model=ChatResponse, tags=["chat"])
def send_message(
    payload: ChatRequest,
    background_tasks: BackgroundTasks,
    request: Request,
    store: ChatStore = Depends(get_store),
    memory_store: MemoryStore = Depends(get_memory_store),
    gateway: ModelGateway = Depends(get_gateway),
    user: AuthUser = Depends(get_current_user),
) -> ChatResponse:
    message = payload.message.strip()
    image = (payload.image or "").strip() or None
    if image is not None and (
        not image.startswith("data:image/") or ";base64," not in image
    ):
        raise HTTPException(
            status_code=422,
            detail="Attach the image as a data URL, for example data:image/png;base64,...",
        )
    document_data = (payload.document or "").strip() or None
    doc_info = (
        prepare_document(
            document_data or "",
            payload.document_name or "document",
            payload.document_mime,
        )
        if document_data is not None
        else None
    )
    if not message and image is None and doc_info is None:
        raise HTTPException(status_code=422, detail="The message cannot be empty.")

    prompt = message or (
        DOCUMENT_ONLY_PROMPT if doc_info is not None else IMAGE_ONLY_PROMPT
    )
    conversation_id = payload.conversation_id
    if conversation_id:
        if not store.conversation_exists(conversation_id, user.id):
            raise HTTPException(status_code=404, detail="Conversation not found.")

    secret_paste = bool(message) and looks_like_secret(message)
    is_long_paste = (
        bool(message) and len(message) > AUTO_SAVE_THRESHOLD and not secret_paste
    )
    document_failed = doc_info is not None and doc_info.get("status") != "ready"
    reminder_like = (
        image is None
        and doc_info is None
        and not is_long_paste
        and looks_like_reminder(prompt)
    )

    # Money guard: stop a paid model call before anything is saved or sent.
    guard = MoneyGuard(str(store.path))
    cost_decision: dict[str, Any] | None = None
    if not secret_paste and not reminder_like and not document_failed:
        estimate_cents = estimate_chat_cost(gateway, prompt, image=image is not None)
        if estimate_cents > 0:
            cost_decision = guard.start(
                user_id=user.id,
                kind="paid_model_call",
                label="Chat model call",
                estimate_cents=estimate_cents,
                service=chat_service_label(gateway),
                approve=bool(payload.approve_cost),
            )
            if not cost_decision["run"]:
                raise HTTPException(
                    status_code=409, detail=cost_guard_detail(cost_decision)
                )

    user_content: str | None = None
    user_paste_id: str | None = None
    paste_warning: str | None = None
    paste_summary: str | None = None
    paste_title: str | None = None
    if secret_paste:
        # Never save a key-looking paste and never send it to a model.
        user_content = (
            f"Pasted text ({len(message):,} characters) · "
            "flagged: looks like a key or password"
        )
        paste_warning = PASTE_SECRET_WARNING
    elif is_long_paste:
        paste = PasteStore(str(store.path)).create_paste(
            body=prompt,
            note="Saved from chat.",
            source="chat",
            user_id=user.id,
        )
        user_paste_id = paste["id"]
        paste_title = paste["title"]
        user_content = f"Pasted text ({len(prompt):,} characters) · open in Paste bin"
        paste_summary = summarize_paste(paste["title"], prompt)

    if secret_paste:
        conversation_title = f"Pasted text ({len(message):,} characters) · flagged"
    elif is_long_paste:
        conversation_title = title_for(paste_title or prompt)
    else:
        conversation_title = title_for(prompt)
    if not conversation_id:
        conversation_id = store.create_conversation(
            title=conversation_title, user_id=user.id
        )

    if secret_paste or is_long_paste:
        stored_text = f"{user_content}{IMAGE_MARKER}" if image else (user_content or "")
    else:
        stored_text = f"{prompt}{IMAGE_MARKER}" if image else prompt
    if doc_info is not None:
        stored_text = f"{stored_text}{DOCUMENT_MARKER}"
    user_message = store.add_message(
        conversation_id,
        "user",
        stored_text,
        user_id=user.id,
        paste_id=user_paste_id,
    )

    document_out: dict[str, Any] | None = None
    if doc_info is not None:
        saved_doc = ChatDocumentStore(str(store.path)).save(
            user_id=user.id,
            conversation_id=conversation_id,
            name=str(doc_info.get("name") or "document"),
            kind=str(doc_info.get("kind") or ""),
            mime=str(doc_info.get("mime") or ""),
            size_bytes=int(doc_info.get("size_bytes") or 0),
            payload=doc_info.get("payload") or b"",
            text=str(doc_info.get("text") or ""),
            count=doc_info.get("count"),
            count_unit=str(doc_info.get("count_unit") or ""),
            pages=doc_info.get("pages"),
            rows=doc_info.get("rows"),
            status=str(doc_info.get("status") or "failed"),
            error=str(doc_info.get("error") or ""),
            message_id=int(user_message["id"]),
        )
        document_out = public_document(saved_doc)

    if doc_info is not None and document_failed:
        size_text = (
            f" ({fmt_size(int(doc_info.get('size_bytes') or 0))})"
            if int(doc_info.get("size_bytes") or 0) > 0
            else ""
        )
        reason = str(doc_info.get("error") or "it could not be read.")
        reply_text = (
            f"I could not read {doc_info.get('name')}{size_text}: {reason} "
            "The file was not read, so I cannot answer from it."
        )
        stored = store.add_message(
            conversation_id,
            "assistant",
            reply_text,
            source="local",
            user_id=user.id,
        )
        return ChatResponse(
            conversation_id=conversation_id,
            reply=stored["content"],
            source="local",
            created_at=stored["created_at"],
            user_message_id=user_message["id"],
            assistant_message_id=stored["id"],
            user_content=user_content,
            user_paste_id=None,
            document=document_out,
        )

    # One real clock reading powers this whole request: the reminder parser
    # and the model/agent clock note use the same local timezone.
    now = now_utc()
    zone = resolve_timezone(payload.timezone, user.timezone)
    if hasattr(gateway, "set_clock_context"):
        gateway.set_clock_context(clock_context(now, zone))

    if secret_paste:
        stored = store.add_message(
            conversation_id,
            "assistant",
            f"{PASTE_SECRET_WARNING} {MEMORY_SECRET_MESSAGE}",
            source="local",
            user_id=user.id,
        )
        return ChatResponse(
            conversation_id=conversation_id,
            reply=stored["content"],
            source="local",
            created_at=stored["created_at"],
            user_message_id=user_message["id"],
            assistant_message_id=stored["id"],
            user_content=user_content,
            user_paste_id=None,
            paste_warning=paste_warning,
            document=document_out,
        )

    # Reminder sentences are a fixed, local feature: no model call, no key
    # pool, no cooldown. The parser runs only when there is no image.
    if reminder_like:
        parsed = parse_reminder(prompt, now, zone.key)
        if parsed is None:
            reply_text = REMINDER_HELP
            reminder_out = None
        else:
            saved = _reminders_for(str(store.path)).add(
                conversation_id,
                parsed.text,
                parsed.due_at,
                parsed.timezone,
                user_id=user.id,
            )
            when = format_when(
                parsed.due_at.astimezone(zone), now.astimezone(zone)
            )
            reply_text = f"Reminder saved for {when}: {parsed.text}"
            reminder_out = ReminderOut(**saved)

        stored = store.add_message(
            conversation_id,
            "assistant",
            reply_text,
            source="reminder",
            user_id=user.id,
        )
        return ChatResponse(
            conversation_id=conversation_id,
            reply=stored["content"],
            source="reminder",
            created_at=stored["created_at"],
            user_message_id=user_message["id"],
            assistant_message_id=stored["id"],
            reminder=reminder_out,
            routing={
                "task": "quick_chat",
                "task_label": "Quick chat",
                "task_reason": "local reminder; no model call",
                "strategy": "local",
                "provider": "reminder",
                "provider_name": "Local reminder",
                "model": None,
                "capability": "chat",
                "fallback_used": False,
            },
        )

    memory_enabled = memory_store.is_enabled(user.id)
    memory_limit = memory_context_limit(prompt) if memory_enabled else 0
    memories = (
        memory_store.search(
            paste_summary or prompt,
            limit=memory_limit,
            user_id=user.id,
        )
        if memory_limit
        else []
    )
    memory_context = build_memory_context(memories)
    memory_used = bool(memory_context)
    history = store.history(conversation_id)
    if paste_summary:
        # The saved chat line stays collapsed; the model sees only the short
        # summary, never the whole pasted text.
        for item in reversed(history):
            if item.get("role") == "user":
                item["content"] = paste_summary
                break
    work = work_profile(str(store.path), user.id)
    work_level = str(work.get("key") or "normal")
    try:
        reply_with_tools = getattr(gateway, "reply_with_tools", None)
        if callable(reply_with_tools):
            owner_tools = None
            if getattr(user, "is_admin", False):
                owner_tools = OwnerToolExecutor(
                    database_path=str(store.path),
                    user_id=user.id,
                    conversation_id=conversation_id,
                    app=request.app,
                    key_pool=getattr(gateway, "key_router", None),
                    auth_required=bool(
                        getattr(
                            request.app.state,
                            "auth_required",
                            settings.auth_required,
                        )
                    ),
                    secret_key=str(
                        getattr(request.app.state, "secret_key", "")
                        or settings.secret_key
                        or ""
                    ),
                    timezone_name=zone.key,
                    clock=lambda: now,
                )
            from app.services.ultron_guard import UltronGuard

            toolbox = WebToolbox(
                user_id=user.id,
                conversation_id=conversation_id,
                run_store=ToolRunStore(str(store.path)),
                knowledge_store=knowledge_store_for(str(store.path)),
                image_store=ImageStore(str(store.path)),
                owner_tools=owner_tools,
                connector_tools=MergedChatTools(
                    ConnectorToolbox(str(store.path), user.id),
                    MusicToolbox(str(store.path), user.id),
                    OmniVoiceToolbox(
                        str(store.path),
                        user.id,
                        money_guard=guard,
                        cost_approved=bool(payload.approve_cost),
                    ),
                    ComfyUIToolbox(
                        str(store.path),
                        user.id,
                        money_guard=guard,
                        cost_approved=bool(payload.approve_cost),
                    ),
                ),
                money_guard=guard,
                cost_approved=bool(payload.approve_cost),
                ultron_guard=UltronGuard(str(store.path), user.id),
                max_calls=(
                    max(
                        1,
                        min(
                            16,
                            int(work["tool_calls"])
                            * (2 if owner_tools is not None else 1),
                        ),
                    )
                ),
                clock=lambda: now,
            )
            try:
                reply = reply_with_tools(
                    history,
                    toolbox=toolbox,
                    context=memory_context,
                    image=image,
                    work_level=work_level,
                )
            except TypeError:
                reply = reply_with_tools(
                    history,
                    toolbox=toolbox,
                    context=memory_context,
                    image=image,
                )
        else:
            try:
                reply = gateway.reply(
                    history,
                    context=memory_context,
                    image=image,
                    work_level=work_level,
                )
            except TypeError:
                reply = gateway.reply(
                    history,
                    context=memory_context,
                    image=image,
                )
    except ProviderBusyError as exc:
        cost_job_id = (cost_decision or {}).get("job_id")
        message_text = str(exc)
        if cost_job_id is not None:
            guard.finish(
                int(cost_job_id), actual_cents=0, status="failed", error=message_text
            )
            message_text = f"{message_text} This job failed, so it cost nothing."
        raise HTTPException(
            status_code=429,
            detail={
                "message": message_text,
                "retry_after": exc.retry_after,
                "conversation_id": conversation_id,
            },
        ) from exc
    except ProviderError as exc:
        cost_job_id = (cost_decision or {}).get("job_id")
        message_text = str(exc)
        if cost_job_id is not None:
            guard.finish(
                int(cost_job_id), actual_cents=0, status="failed", error=message_text
            )
            message_text = f"{message_text} This job failed, so it cost nothing."
        raise HTTPException(status_code=502, detail=message_text) from exc

    text, facts = extract_facts(reply.text, limit=MAX_FACTS_PER_REPLY)
    secret_blocked = False
    if memory_enabled:
        for fact in facts:
            try:
                memory_store.remember(fact, user_id=user.id)
            except SecretMemoryError:
                secret_blocked = True

    reply_text = text or NO_TEXT_REPLY
    if secret_blocked and MEMORY_SECRET_MESSAGE not in reply_text:
        reply_text = f"{reply_text} {MEMORY_SECRET_MESSAGE}".strip()
    stored = store.add_message(
        conversation_id,
        "assistant",
        reply_text,
        source=reply.source,
        user_id=user.id,
    )

    usage_events = [
        dict(event)
        for event in (getattr(reply, "usage", None) or [])
        if isinstance(event, dict)
    ]
    compression_stats = getattr(reply, "compression", None)
    if isinstance(compression_stats, dict):
        compression_out: dict[str, Any] | None = dict(compression_stats)
    else:
        compression_out = None
    reply_routing = getattr(reply, "routing", None)
    cost_out: dict[str, Any] | None = None
    cost_job_id = (cost_decision or {}).get("job_id")
    if cost_decision is not None and cost_job_id is not None:
        actual_cents = actual_chat_cost_cents(usage_events, reply_routing)
        guard.finish(
            int(cost_job_id),
            actual_cents=actual_cents,
            status="succeeded",
            service=chat_service_label(gateway, reply_routing),
        )
        decision_for_output = {**cost_decision, "status": "succeeded"}
        cost_out = public_cost(decision_for_output, actual_cents=actual_cents)
    if usage_events or compression_out is not None:
        completed_at = now_utc()
        database_path = str(getattr(store, "path", settings.database_path))
        key_router = getattr(gateway, "key_router", None)
        background_tasks.add_task(
            _record_chat_usage_background,
            database_path,
            user.id,
            zone.key,
            completed_at,
            usage_events,
            compression_out,
            key_router,
        )

    routing = reply_routing
    if memory_used:
        routing = {**(routing or {}), "memory_used": True}
    if cost_decision is not None and cost_decision.get("line"):
        routing = {**(routing or {}), "cost_line": cost_decision["line"]}
        if cost_out is not None:
            cost_out["line"] = cost_decision["line"]
    return ChatResponse(
        conversation_id=conversation_id,
        reply=stored["content"],
        source=reply.source,
        created_at=stored["created_at"],
        user_message_id=user_message["id"],
        assistant_message_id=stored["id"],
        user_content=user_content,
        user_paste_id=user_paste_id,
        paste_warning=paste_warning,
        document=document_out,
        routing=routing,
        compression=compression_out,
        cost=cost_out,
    )


@router.get("/conversations", response_model=list[ConversationSummary], tags=["chat"])
def list_conversations(
    store: ChatStore = Depends(get_store),
    user: AuthUser = Depends(get_current_user),
) -> list[ConversationSummary]:
    return [
        ConversationSummary(**row)
        for row in store.list_conversations(user_id=user.id)
    ]


@router.get(
    "/conversations/{conversation_id}",
    response_model=ConversationOut,
    tags=["chat"],
)
def get_conversation(
    conversation_id: str,
    store: ChatStore = Depends(get_store),
    user: AuthUser = Depends(get_current_user),
) -> ConversationOut:
    conversation = store.get_conversation(conversation_id, user.id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    documents = ChatDocumentStore(str(store.path))
    for message in conversation.get("messages") or []:
        doc = documents.for_message(int(message["id"]), user.id)
        if doc is not None:
            message["document"] = public_document(doc)
    return ConversationOut(**conversation)


@router.post(
    "/conversations/{conversation_id}/read", status_code=204, tags=["chat"]
)
def mark_conversation_read(
    conversation_id: str,
    store: ChatStore = Depends(get_store),
    user: AuthUser = Depends(get_current_user),
) -> None:
    if not store.conversation_exists(conversation_id, user.id):
        raise HTTPException(status_code=404, detail="Conversation not found.")
    store.mark_read(conversation_id, user.id)


@router.get("/clock", response_model=ClockOut, tags=["clock"])
def read_clock(user: AuthUser = Depends(get_current_user)) -> ClockOut:
    """The real server clock in this account's timezone, for plain display."""
    current = now_utc()
    zone = resolve_timezone(user.timezone)
    return ClockOut(
        now=current.isoformat(timespec="seconds"),
        timezone=zone.key,
        date_line=plain_date_line(current, zone),
    )


@router.get("/tool-runs", response_model=list[ToolRunOut], tags=["tools"])
def list_tool_runs(
    store: ChatStore = Depends(get_store),
    user: AuthUser = Depends(get_current_user),
) -> list[ToolRunOut]:
    """Recent web tool calls for the owner, with no fetched page content."""
    return [
        ToolRunOut(**row)
        for row in ToolRunStore(str(store.path)).recent(user_id=user.id, limit=20)
    ]


@router.get("/reminders", response_model=list[ReminderOut], tags=["reminders"])
def list_reminders(
    store: ChatStore = Depends(get_store),
    user: AuthUser = Depends(get_current_user),
) -> list[ReminderOut]:
    return [
        ReminderOut(**reminder)
        for reminder in _reminders_for(str(store.path)).list_pending(user_id=user.id)
    ]


@router.delete("/reminders/{reminder_id}", status_code=204, tags=["reminders"])
def cancel_reminder(
    reminder_id: int,
    store: ChatStore = Depends(get_store),
    user: AuthUser = Depends(get_current_user),
) -> None:
    if not _reminders_for(str(store.path)).cancel(reminder_id, user.id):
        raise HTTPException(status_code=404, detail="Reminder not found.")


@router.get("/memories", response_model=list[MemoryOut], tags=["memory"])
def list_memories(
    memory_store: MemoryStore = Depends(get_memory_store),
    user: AuthUser = Depends(get_current_user),
) -> list[MemoryOut]:
    return [
        MemoryOut(**memory) for memory in memory_store.all(user_id=user.id)
    ]


@router.delete("/memories", status_code=204, tags=["memory"])
def clear_memories(
    memory_store: MemoryStore = Depends(get_memory_store),
    user: AuthUser = Depends(get_current_user),
) -> None:
    memory_store.clear(user.id)


@router.get(
    "/memory/settings", response_model=MemorySettingsOut, tags=["memory"]
)
def get_memory_settings(
    memory_store: MemoryStore = Depends(get_memory_store),
    user: AuthUser = Depends(get_current_user),
) -> MemorySettingsOut:
    return MemorySettingsOut(**memory_store.settings_for(user.id))


@router.put(
    "/memory/settings", response_model=MemorySettingsOut, tags=["memory"]
)
def set_memory_settings(
    payload: MemorySettingsIn,
    memory_store: MemoryStore = Depends(get_memory_store),
    user: AuthUser = Depends(get_current_user),
) -> MemorySettingsOut:
    return MemorySettingsOut(
        **memory_store.set_personal_enabled(user.id, payload.enabled)
    )


@router.delete("/memories/{memory_id}", status_code=204, tags=["memory"])
def forget_memory(
    memory_id: int,
    memory_store: MemoryStore = Depends(get_memory_store),
    user: AuthUser = Depends(get_current_user),
) -> None:
    if not memory_store.forget(memory_id, user.id):
        raise HTTPException(status_code=404, detail="Memory not found.")
