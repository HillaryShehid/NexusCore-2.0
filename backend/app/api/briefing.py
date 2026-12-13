"""The greeting endpoint: Nexus says something before being asked.

Everything it says comes from stored state, so this works with no model
connected and cannot fabricate a conversation or a memory.
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.api.chat import get_memory_store, get_store
from app.services.briefing import compose_greeting
from app.services.chat_store import ChatStore
from app.services.memory_store import MemoryStore

router = APIRouter()


class GreetingOut(BaseModel):
    text: str
    reason: str


@router.get("/greeting", response_model=GreetingOut, tags=["nexus"])
def greeting(
    store: ChatStore = Depends(get_store),
    memory_store: MemoryStore = Depends(get_memory_store),
) -> GreetingOut:
    recent = store.list_conversations(limit=1)
    result = compose_greeting(
        now=datetime.now(),
        memories=memory_store.all(limit=5),
        last_conversation=recent[0] if recent else None,
    )
    return GreetingOut(text=result.text, reason=result.reason)
