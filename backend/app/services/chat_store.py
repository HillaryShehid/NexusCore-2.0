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

from app.db import LOCAL_USER_ID, connect, initialize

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

    def create_conversation(
        self, title: str | None = None, user_id: str = LOCAL_USER_ID
    ) -> str:
        conversation_id = uuid4().hex
        timestamp = _now()
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO conversations (id, user_id, title, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?)",
                (
                    conversation_id,
                    user_id,
                    title or "New conversation",
                    timestamp,
                    timestamp,
                ),
            )
            connection.commit()
        return conversation_id

    def conversation_exists(
        self, conversation_id: str, user_id: str = LOCAL_USER_ID
    ) -> bool:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT 1 FROM conversations WHERE id = ? AND user_id = ?",
                (conversation_id, user_id),
            ).fetchone()
        return row is not None

    def add_message(
        self,
        conversation_id: str,
        role: str,
        content: str,
        source: str | None = None,
        unread: bool = False,
        user_id: str | None = None,
        paste_id: str | None = None,
    ) -> dict[str, Any]:
        if role not in VALID_ROLES:
            raise ValueError(f"Unsupported message role: {role}")

        timestamp = _now()
        with closing(connect(self.path)) as connection:
            if user_id is not None:
                owner = connection.execute(
                    "SELECT user_id FROM conversations WHERE id = ?", (conversation_id,)
                ).fetchone()
                if owner is None or owner["user_id"] != user_id:
                    raise LookupError("Conversation not found.")
            cursor = connection.execute(
                "INSERT INTO messages"
                " (conversation_id, role, content, source, unread, paste_id, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    conversation_id,
                    role,
                    content,
                    source,
                    int(unread),
                    paste_id,
                    timestamp,
                ),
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
            "paste_id": paste_id,
            "created_at": timestamp,
        }

    def get_conversation(
        self, conversation_id: str, user_id: str = LOCAL_USER_ID
    ) -> dict[str, Any] | None:
        """Read the conversation header and all its messages in one query."""
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT c.id AS conversation_id, c.title,"
                " c.created_at AS conversation_created_at,"
                " c.updated_at AS conversation_updated_at,"
                " m.id AS message_id, m.role, m.content, m.source, m.unread,"
                " m.paste_id, m.created_at AS message_created_at,"
                " r.due_at AS reminder_due_at"
                " FROM conversations c"
                " LEFT JOIN messages m ON m.conversation_id = c.id"
                " LEFT JOIN reminders r ON r.message_id = m.id"
                " WHERE c.id = ? AND c.user_id = ?"
                " ORDER BY m.id",
                (conversation_id, user_id),
            ).fetchall()
        if not rows:
            return None
        first = rows[0]
        messages = [
            {
                "id": row["message_id"],
                "role": row["role"],
                "content": row["content"],
                "source": row["source"],
                "unread": bool(row["unread"]),
                "paste_id": row["paste_id"],
                "created_at": row["message_created_at"],
                "reminder_due_at": row["reminder_due_at"],
            }
            for row in rows
            if row["message_id"] is not None
        ]
        return {
            "id": first["conversation_id"],
            "title": first["title"],
            "created_at": first["conversation_created_at"],
            "updated_at": first["conversation_updated_at"],
            "messages": messages,
        }

    def mark_read(self, conversation_id: str, user_id: str = LOCAL_USER_ID) -> int:
        """Clear the unread marker once the conversation is on screen."""
        with closing(connect(self.path)) as connection:
            cursor = connection.execute(
                "UPDATE messages SET unread = 0"
                " WHERE conversation_id = ? AND unread = 1"
                " AND conversation_id IN"
                " (SELECT id FROM conversations WHERE id = ? AND user_id = ?)",
                (conversation_id, conversation_id, user_id),
            )
            connection.commit()
        return cursor.rowcount

    def list_conversations(
        self, limit: int = 20, user_id: str = LOCAL_USER_ID
    ) -> list[dict[str, Any]]:
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT c.id, c.title, c.created_at, c.updated_at,"
                " (SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.id)"
                " AS message_count"
                " FROM conversations c WHERE c.user_id = ?"
                " ORDER BY c.updated_at DESC, c.rowid DESC LIMIT ?",
                (user_id, limit),
            ).fetchall()
        return [dict(row) for row in rows]

    def history(self, conversation_id: str, limit: int = HISTORY_LIMIT) -> list[dict[str, str]]:
        """Recent messages in oldest-to-newest order, shaped for a model call.

        A user message with an attached document gets the extracted text,
        file name and page/row count in place of the marker. A failed
        extraction stays a plain note saying the file was not read.
        """
        from app.services.chat_documents import (
            DOCUMENT_MARKER,
            document_context,
            fmt_size,
            public_document,
        )

        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT id, role, content FROM messages WHERE conversation_id = ?"
                " ORDER BY id DESC LIMIT ?",
                (conversation_id, limit),
            ).fetchall()
            doc_rows = connection.execute(
                "SELECT * FROM chat_documents WHERE conversation_id = ?"
                " AND message_id IS NOT NULL",
                (conversation_id,),
            ).fetchall()
        docs = {int(row["message_id"]): dict(row) for row in doc_rows}
        result: list[dict[str, str]] = []
        for row in reversed(rows):
            content = row["content"]
            if row["role"] == "user" and DOCUMENT_MARKER in content:
                doc = docs.get(int(row["id"]))
                if doc is not None:
                    info = public_document(doc)
                    if info["status"] == "ready":
                        body = {
                            **info,
                            "text": doc.get("extracted_text") or "",
                        }
                        content = content.replace(
                            DOCUMENT_MARKER, "\n\n" + document_context(body)
                        )
                    else:
                        content = content.replace(
                            DOCUMENT_MARKER,
                            f"\n\n[Attached document {info['name']} "
                            f"({fmt_size(info['size_bytes'])}) was not read: "
                            f"{info['error'] or 'extraction failed'}]",
                        )
            result.append({"role": row["role"], "content": content})
        return result
