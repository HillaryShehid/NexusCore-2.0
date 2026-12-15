"""The greeting endpoint: Nexus says something before being asked.

Everything it says comes from stored state, so this works with no model
connected and cannot fabricate a conversation or a memory.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.api.auth import AuthUser, get_current_user
from app.api.chat import get_memory_store, get_store
from app.services.briefing import compose_greeting
from app.services.chat_store import ChatStore
from app.services.clock import now_utc, resolve_timezone
from app.services.memory_store import MemoryStore

router = APIRouter()


class GreetingOut(BaseModel):
    text: str
    reason: str


@router.get("/greeting", response_model=GreetingOut, tags=["nexus"])
def greeting(
    store: ChatStore = Depends(get_store),
    memory_store: MemoryStore = Depends(get_memory_store),
    user: AuthUser = Depends(get_current_user),
) -> GreetingOut:
    recent = store.list_conversations(limit=1, user_id=user.id)
    local_now = now_utc().astimezone(resolve_timezone(user.timezone))
    result = compose_greeting(
        now=local_now,
        memories=memory_store.all(limit=5, user_id=user.id),
        last_conversation=recent[0] if recent else None,
        name=user.display_name,
    )
    return GreetingOut(text=result.text, reason=result.reason)
