"""Chat API.

The conversation is written to SQLite before the model is called, so a provider
failure never loses what the user said.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.core.config import settings
from app.services.chat_store import ChatStore, title_for
from app.services.model_gateway import ModelGateway, ProviderError

router = APIRouter()


@lru_cache(maxsize=8)
def _store_for(path: str) -> ChatStore:
    return ChatStore(path)


def get_store() -> ChatStore:
    return _store_for(settings.database_path)


def get_gateway() -> ModelGateway:
    return ModelGateway(
        base_url=settings.llm_base_url,
        api_key=settings.llm_api_key,
        model=settings.llm_model,
        timeout_seconds=settings.llm_timeout_seconds,
    )


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=8000)
    conversation_id: str | None = None


class ChatResponse(BaseModel):
    conversation_id: str
    reply: str
    source: Literal["mock", "model"]
    created_at: str


class MessageOut(BaseModel):
    id: int
    role: Literal["user", "assistant"]
    content: str
    source: str | None = None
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


@router.post("/chat", response_model=ChatResponse, tags=["chat"])
def send_message(
    payload: ChatRequest,
    store: ChatStore = Depends(get_store),
    gateway: ModelGateway = Depends(get_gateway),
) -> ChatResponse:
    message = payload.message.strip()
    if not message:
        raise HTTPException(status_code=422, detail="The message cannot be empty.")

    conversation_id = payload.conversation_id
    if conversation_id:
        if not store.conversation_exists(conversation_id):
            raise HTTPException(status_code=404, detail="Conversation not found.")
    else:
        conversation_id = store.create_conversation(title=title_for(message))

    store.add_message(conversation_id, "user", message)

    try:
        reply = gateway.reply(store.history(conversation_id))
    except ProviderError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    stored = store.add_message(
        conversation_id, "assistant", reply.text, source=reply.source
    )

    return ChatResponse(
        conversation_id=conversation_id,
        reply=stored["content"],
        source=reply.source,
        created_at=stored["created_at"],
    )


@router.get("/conversations", response_model=list[ConversationSummary], tags=["chat"])
def list_conversations(store: ChatStore = Depends(get_store)) -> list[ConversationSummary]:
    return [ConversationSummary(**row) for row in store.list_conversations()]


@router.get(
    "/conversations/{conversation_id}",
    response_model=ConversationOut,
    tags=["chat"],
)
def get_conversation(
    conversation_id: str,
    store: ChatStore = Depends(get_store),
) -> ConversationOut:
    conversation = store.get_conversation(conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return ConversationOut(**conversation)
