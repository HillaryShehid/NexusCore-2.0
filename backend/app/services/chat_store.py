"""Conversation persistence.

A conversation is a durable record of what the user asked and what Nexus
replied. Messages are appended in order and never rewritten.
"""

from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.db import connect, initialize

VALID_ROLES = ("user", "assistant")
TITLE_LIMIT = 80
HISTORY_LIMIT = 40


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def title_for(message: str) -> str:
    cleaned = " ".join(message.split())
    if len(cleaned) <= TITLE_LIMIT:
        return cleaned or "New conversation"
    return cleaned[: TITLE_LIMIT - 1].rstrip() + "…"


class ChatStore:
    """SQLite-backed store for conversations and their messages."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        initialize(self.path)

    def create_conversation(self, title: str | None = None) -> str:
        conversation_id = uuid4().hex
        timestamp = _now()
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO conversations (id, title, created_at, updated_at)"
                " VALUES (?, ?, ?, ?)",
                (conversation_id, title or "New conversation", timestamp, timestamp),
            )
            connection.commit()
        return conversation_id

    def conversation_exists(self, conversation_id: str) -> bool:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT 1 FROM conversations WHERE id = ?", (conversation_id,)
            ).fetchone()
        return row is not None

    def add_message(
        self,
        conversation_id: str,
        role: str,
        content: str,
        source: str | None = None,
        unread: bool = False,
    ) -> dict[str, Any]:
        if role not in VALID_ROLES:
            raise ValueError(f"Unsupported message role: {role}")

        timestamp = _now()
        with closing(connect(self.path)) as connection:
            cursor = connection.execute(
                "INSERT INTO messages"
                " (conversation_id, role, content, source, unread, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (conversation_id, role, content, source, int(unread), timestamp),
            )
            connection.execute(
                "UPDATE conversations SET updated_at = ? WHERE id = ?",
                (timestamp, conversation_id),
            )
            connection.commit()
            message_id = int(cursor.lastrowid or 0)

        return {
            "id": message_id,
            "conversation_id": conversation_id,
            "role": role,
            "content": content,
            "source": source,
            "unread": unread,
            "created_at": timestamp,
        }

    def get_conversation(self, conversation_id: str) -> dict[str, Any] | None:
        with closing(connect(self.path)) as connection:
            conversation = connection.execute(
                "SELECT id, title, created_at, updated_at FROM conversations WHERE id = ?",
                (conversation_id,),
            ).fetchone()
            if conversation is None:
                return None

            messages = connection.execute(
                "SELECT m.id, m.role, m.content, m.source, m.unread, m.created_at,"
                " r.due_at AS reminder_due_at"
                " FROM messages m"
                " LEFT JOIN reminders r ON r.message_id = m.id"
                " WHERE m.conversation_id = ? ORDER BY m.id",
                (conversation_id,),
            ).fetchall()

        return {
            "id": conversation["id"],
            "title": conversation["title"],
            "created_at": conversation["created_at"],
            "updated_at": conversation["updated_at"],
            "messages": [
                {**dict(message), "unread": bool(message["unread"])}
                for message in messages
            ],
        }

    def mark_read(self, conversation_id: str) -> int:
        """Clear the unread marker once the conversation is on screen."""
        with closing(connect(self.path)) as connection:
            cursor = connection.execute(
                "UPDATE messages SET unread = 0"
                " WHERE conversation_id = ? AND unread = 1",
                (conversation_id,),
            )
            connection.commit()
        return cursor.rowcount

    def list_conversations(self, limit: int = 20) -> list[dict[str, Any]]:
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT c.id, c.title, c.created_at, c.updated_at,"
                " (SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.id)"
                " AS message_count"
                " FROM conversations c ORDER BY c.updated_at DESC, c.rowid DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    def history(self, conversation_id: str, limit: int = HISTORY_LIMIT) -> list[dict[str, str]]:
        """Recent messages in oldest-to-newest order, shaped for a model call."""
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT role, content FROM messages WHERE conversation_id = ?"
                " ORDER BY id DESC LIMIT ?",
                (conversation_id, limit),
            ).fetchall()
        return [{"role": row["role"], "content": row["content"]} for row in reversed(rows)]
