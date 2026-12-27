"""Phone bot over SMS. Cloud only, real memory, no fake screen control."""

from __future__ import annotations

import re
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.db import connect, initialize
from app.services.best_self import chat_system_prompt_for
from app.services.chat_store import ChatStore
from app.services.plugins import PluginStore

PHONE_BOT_LIMITS = (
    "Nexus is cloud only. It cannot see or control your phone screen. "
    "It reads and replies to SMS through Twilio when Twilio is connected."
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def normalize_phone(value: str) -> str:
    digits = re.sub(r"\D", "", value or "")
    if len(digits) < 7:
        raise ValueError("Enter a full phone number with country code.")
    return "+" + digits


class PhoneBotStore:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        initialize(self.path)

    def get_link(self, user_id: str) -> dict[str, Any] | None:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT * FROM phone_bot_links WHERE user_id = ?", (user_id,)
            ).fetchone()
        return dict(row) if row is not None else None

    def link(self, user_id: str, phone_number: str) -> dict[str, Any]:
        number = normalize_phone(phone_number)
        now = _now()
        with closing(connect(self.path)) as connection:
            other = connection.execute(
                "SELECT user_id FROM phone_bot_links WHERE phone_number = ? AND user_id <> ?",
                (number, user_id),
            ).fetchone()
            if other is not None:
                raise ValueError("That phone number is already linked to another account.")
            existing = connection.execute(
                "SELECT user_id FROM phone_bot_links WHERE user_id = ?", (user_id,)
            ).fetchone()
            if existing is None:
                connection.execute(
                    "INSERT INTO phone_bot_links (user_id, phone_number, conversation_id,"
                    " created_at, updated_at) VALUES (?, ?, '', ?, ?)",
                    (user_id, number, now, now),
                )
            else:
                connection.execute(
                    "UPDATE phone_bot_links SET phone_number = ?, updated_at = ?"
                    " WHERE user_id = ?",
                    (number, now, user_id),
                )
            connection.commit()
        return self.get_link(user_id) or {}

    def unlink(self, user_id: str) -> None:
        with closing(connect(self.path)) as connection:
            connection.execute("DELETE FROM phone_bot_links WHERE user_id = ?", (user_id,))
            connection.commit()

    def user_for_number(self, phone_number: str) -> dict[str, Any] | None:
        try:
            number = normalize_phone(phone_number)
        except ValueError:
            return None
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT * FROM phone_bot_links WHERE phone_number = ?", (number,)
            ).fetchone()
        return dict(row) if row is not None else None

    def set_conversation(self, user_id: str, conversation_id: str) -> None:
        with closing(connect(self.path)) as connection:
            connection.execute(
                "UPDATE phone_bot_links SET conversation_id = ?, updated_at = ?"
                " WHERE user_id = ?",
                (conversation_id, _now(), user_id),
            )
            connection.commit()


def handle_incoming_sms(
    path: str | Path,
    from_number: str,
    body: str,
    *,
    gateway: Any,
) -> dict[str, Any]:
    """Reply to one real SMS using the account's memory and chat persona."""
    database = Path(path)
    link = PhoneBotStore(database).user_for_number(from_number)
    if link is None:
        return {"handled": False, "reason": "This phone number is not linked to a Nexus account."}
    user_id = str(link["user_id"])
    if not PluginStore(database).is_enabled(user_id, "phone_bot"):
        return {"handled": False, "reason": "The Phone bot plugin is switched off for this account."}
    text = " ".join((body or "").split())
    if not text:
        return {"handled": False, "reason": "The SMS had no text."}
    from app.services.auth_store import UserStore

    user = UserStore(database).get_user(user_id)
    if user is None:
        return {"handled": False, "reason": "The linked account no longer exists."}
    chat = ChatStore(database)
    conversation_id = str(link.get("conversation_id") or "")
    if not conversation_id or not chat.conversation_exists(conversation_id, user_id):
        conversation_id = chat.create_conversation("Phone bot", user_id=user_id)
        PhoneBotStore(database).set_conversation(user_id, conversation_id)
    chat.add_message(conversation_id, "user", text, user_id=user_id)
    history = chat.history(conversation_id, limit=20)
    system = chat_system_prompt_for(database, user)
    memory_block = ""
    try:
        from app.services.memory_store import MemoryStore

        memory = MemoryStore(database)
        if memory.is_enabled(user_id):
            facts = [
                " ".join(str(row.get("fact") or "").split())[:240]
                for row in memory.all(limit=6, user_id=user_id)
                if row.get("fact")
            ]
            if facts:
                memory_block = (
                    "\n\nStored memory facts for this account (real rows only):\n"
                    + "\n".join(f"- {fact}" for fact in facts)
                )
    except Exception:  # noqa: BLE001 - memory must not block an SMS reply
        memory_block = ""
    context = (
        system
        + memory_block
        + "\n\nYou are answering a real SMS on the owner's phone. Keep it short, plain text, "
        "no markdown, under 300 characters. Use only stored facts; never invent one. "
        "You cannot see or control the phone screen."
    )
    try:
        reply = gateway.reply(
            [{"role": str(item.get("role") or "user"), "content": str(item.get("content") or "")} for item in history],
            context=context,
            skip_examples=True,
        )
        answer = " ".join(str(getattr(reply, "text", "") or "").split())[:1200]
    except Exception as exc:  # noqa: BLE001 - keep the failure plain
        answer = ""
        error = f"The model could not answer: {str(exc)[:160]}"
    else:
        error = ""
    if not answer:
        answer = "Nexus could not answer that text right now. Try again in a moment."
    chat.add_message(conversation_id, "assistant", answer, source="phone_bot", user_id=user_id)
    return {
        "handled": True,
        "user_id": user_id,
        "conversation_id": conversation_id,
        "reply": answer,
        "error": error,
    }


__all__ = [
    "PHONE_BOT_LIMITS",
    "PhoneBotStore",
    "handle_incoming_sms",
    "normalize_phone",
]
