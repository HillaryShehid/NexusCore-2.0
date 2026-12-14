"""Chat API.

The conversation is written to SQLite before the model is called, so a provider
failure never loses what the user said. Durable facts the model marks are stored
in memory, recalled into later conversations, and never shown as markers.
"""

from __future__ import annotations

from datetime import datetime, timezone
from functools import lru_cache
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.api.auth import AuthUser, get_current_user
from app.core.config import load_gateway_settings, settings
from app.db import LOCAL_USER_ID
from app.personality import system_prompt
from app.services.chat_store import ChatStore, title_for
from app.services.nexus_router import NexusRouter, get_key_pool
from app.services.memory_store import MemoryStore, extract_facts
from app.services.model_gateway import ModelGateway, ProviderBusyError, ProviderError
from app.services.reminders import (
    ReminderStore,
    format_when,
    looks_like_reminder,
    parse_reminder,
    zone_for,
)

router = APIRouter()

MAX_FACTS_PER_REPLY = 3
MAX_MEMORIES_IN_CONTEXT = 5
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
    return ModelGateway(
        base_url=config.base_url,
        api_key=config.api_key if local_owner else "",
        model=config.model,
        timeout_seconds=config.timeout_seconds,
        system_prompt=system_prompt(user.personality),
        key_router=pool,
    )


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
    message: str = Field(default="", max_length=8000)
    # A data URL (data:image/png;base64,...) read by the browser.
    image: str | None = Field(default=None, max_length=MAX_IMAGE_CHARS)
    conversation_id: str | None = None
    # The browser's IANA zone, so "6pm" means the user's 6pm, not the server's.
    timezone: str | None = Field(default=None, max_length=64)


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
    source: Literal["mock", "model", "reminder"]
    created_at: str
    user_message_id: int | None = None
    assistant_message_id: int | None = None
    reminder: ReminderOut | None = None


class MessageOut(BaseModel):
    id: int
    role: Literal["user", "assistant"]
    content: str
    source: str | None = None
    unread: bool = False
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


@router.post("/chat", response_model=ChatResponse, tags=["chat"])
def send_message(
    payload: ChatRequest,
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
    if not message and image is None:
        raise HTTPException(status_code=422, detail="The message cannot be empty.")

    prompt = message or IMAGE_ONLY_PROMPT
    stored_text = f"{prompt}{IMAGE_MARKER}" if image else prompt

    conversation_id = payload.conversation_id
    if conversation_id:
        if not store.conversation_exists(conversation_id, user.id):
            raise HTTPException(status_code=404, detail="Conversation not found.")
    else:
        conversation_id = store.create_conversation(
            title=title_for(prompt), user_id=user.id
        )

    user_message = store.add_message(
        conversation_id, "user", stored_text, user_id=user.id
    )

    # Reminder sentences are a fixed, local feature: no model call, no key
    # pool, no cooldown. The parser runs only when there is no image.
    if image is None and looks_like_reminder(prompt):
        now = datetime.now(timezone.utc)
        zone = zone_for(payload.timezone)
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
        )

    memories = memory_store.search(
        prompt, limit=MAX_MEMORIES_IN_CONTEXT, user_id=user.id
    )
    try:
        reply = gateway.reply(
            store.history(conversation_id),
            context=build_memory_context(memories),
            image=image,
        )
    except ProviderBusyError as exc:
        raise HTTPException(
            status_code=429,
            detail={
                "message": str(exc),
                "retry_after": exc.retry_after,
                "conversation_id": conversation_id,
            },
        ) from exc
    except ProviderError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    text, facts = extract_facts(reply.text, limit=MAX_FACTS_PER_REPLY)
    for fact in facts:
        memory_store.remember(fact, user_id=user.id)

    stored = store.add_message(
        conversation_id,
        "assistant",
        text or NO_TEXT_REPLY,
        source=reply.source,
        user_id=user.id,
    )

    return ChatResponse(
        conversation_id=conversation_id,
        reply=stored["content"],
        source=reply.source,
        created_at=stored["created_at"],
        user_message_id=user_message["id"],
        assistant_message_id=stored["id"],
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


@router.delete("/memories/{memory_id}", status_code=204, tags=["memory"])
def forget_memory(
    memory_id: int,
    memory_store: MemoryStore = Depends(get_memory_store),
    user: AuthUser = Depends(get_current_user),
) -> None:
    if not memory_store.forget(memory_id, user.id):
        raise HTTPException(status_code=404, detail="Memory not found.")
