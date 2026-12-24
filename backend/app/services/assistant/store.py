"""Saved conversations for the Nexus assistant.

Each conversation belongs to one person. The assistant message keeps the plain
tool lines so the page can say what Nexus did after each answer.
"""

from __future__ import annotations

import json
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.db import connect, initialize

TITLE_LIMIT = 80
HISTORY_LIMIT = 24


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def title_for(message: str) -> str:
    cleaned = " ".join(str(message or "").split())
    if len(cleaned) <= TITLE_LIMIT:
        return cleaned or "New conversation"
    return cleaned[: TITLE_LIMIT - 1].rstrip() + "…"


class AssistantStore:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        initialize(self.path)

    def create_conversation(self, user_id: str, title: str = "") -> dict[str, Any]:
        conversation_id = f"aconv_{uuid4().hex[:16]}"
        timestamp = _now()
        cleaned = " ".join(str(title or "").split())[:TITLE_LIMIT] or "New conversation"
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO assistant_conversations"
                " (id, user_id, title, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?)",
                (conversation_id, user_id, cleaned, timestamp, timestamp),
            )
            connection.commit()
        return {
            "id": conversation_id,
            "user_id": user_id,
            "title": cleaned,
            "created_at": timestamp,
            "updated_at": timestamp,
            "messages": [],
        }

    def get_conversation(self, conversation_id: str, user_id: str) -> dict[str, Any] | None:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT * FROM assistant_conversations WHERE id = ? AND user_id = ?",
                (conversation_id, user_id),
            ).fetchone()
            if row is None:
                return None
            rows = connection.execute(
                "SELECT * FROM assistant_messages"
                " WHERE conversation_id = ? AND user_id = ?"
                " ORDER BY id ASC",
                (conversation_id, user_id),
            ).fetchall()
        return self._conversation(row, rows)

    def _conversation(self, row: Any, message_rows: list[Any]) -> dict[str, Any]:
        messages = []
        for message in message_rows:
            item = dict(message)
            try:
                tool_lines = json.loads(str(item.pop("tool_lines", "[]") or "[]"))
            except (TypeError, ValueError):
                tool_lines = []
            item["tool_lines"] = tool_lines if isinstance(tool_lines, list) else []
            item["tools_used"] = [
                str(line.get("tool") or "")
                for line in item["tool_lines"]
                if isinstance(line, dict) and line.get("tool")
            ]
            messages.append(item)
        return {
            "id": row["id"],
            "user_id": row["user_id"],
            "title": row["title"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "messages": messages,
        }

    def list_conversations(self, user_id: str) -> list[dict[str, Any]]:
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT c.*,"
                " (SELECT COUNT(*) FROM assistant_messages m"
                "  WHERE m.conversation_id = c.id) AS message_count,"
                " (SELECT content FROM assistant_messages m"
                "  WHERE m.conversation_id = c.id ORDER BY m.id DESC LIMIT 1) AS last_line"
                " FROM assistant_conversations c"
                " WHERE c.user_id = ?"
                " ORDER BY c.updated_at DESC, c.created_at DESC",
                (user_id,),
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["message_count"] = int(item.get("message_count") or 0)
            item["last_line"] = str(item.get("last_line") or "")
            result.append(item)
        return result

    def add_message(
        self,
        conversation_id: str,
        user_id: str,
        role: str,
        content: str,
        *,
        source: str = "",
        tool_lines: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        if role not in ("user", "assistant"):
            raise ValueError("Unsupported message role.")
        timestamp = _now()
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT id, title FROM assistant_conversations"
                " WHERE id = ? AND user_id = ?",
                (conversation_id, user_id),
            ).fetchone()
            if row is None:
                raise LookupError("Conversation not found.")
            cursor = connection.execute(
                "INSERT INTO assistant_messages"
                " (conversation_id, user_id, role, content, source, tool_lines, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    conversation_id,
                    user_id,
                    role,
                    str(content or ""),
                    str(source or ""),
                    json.dumps(tool_lines or [], ensure_ascii=False),
                    timestamp,
                ),
            )
            title = str(row["title"] or "")
            if role == "user" and (not title or title == "New conversation"):
                connection.execute(
                    "UPDATE assistant_conversations SET title = ?, updated_at = ?"
                    " WHERE id = ?",
                    (title_for(content), timestamp, conversation_id),
                )
            else:
                connection.execute(
                    "UPDATE assistant_conversations SET updated_at = ? WHERE id = ?",
                    (timestamp, conversation_id),
                )
            connection.commit()
            message_id = int(cursor.lastrowid or 0)
        return {
            "id": message_id,
            "conversation_id": conversation_id,
            "user_id": user_id,
            "role": role,
            "content": str(content or ""),
            "source": str(source or ""),
            "tool_lines": tool_lines or [],
            "created_at": timestamp,
        }

    def history(self, conversation_id: str, user_id: str, *, limit: int = HISTORY_LIMIT) -> list[dict[str, Any]]:
        conversation = self.get_conversation(conversation_id, user_id)
        if conversation is None:
            return []
        return conversation["messages"][-max(1, int(limit)) :]


__all__ = ["AssistantStore", "title_for"]
