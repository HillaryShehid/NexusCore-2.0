"""Small durable log of web tool calls.

Only metadata is stored: tool name, search query or sanitized URL, status, a
short detail, result count, duration and timestamp. Fetched page content and
provider secrets are never written here.
"""

from __future__ import annotations

from contextlib import closing
from pathlib import Path
from typing import Any

from app.db import LOCAL_USER_ID, connect, initialize

MAX_QUERY_CHARS = 300
MAX_DETAIL_CHARS = 300


def _clip(value: str, limit: int) -> str:
    cleaned = " ".join(str(value or "").split())
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: limit - 1].rstrip() + "…"


class ToolRunStore:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        initialize(self.path)

    def log(
        self,
        *,
        user_id: str = LOCAL_USER_ID,
        conversation_id: str | None = None,
        tool: str,
        query: str = "",
        status: str = "ok",
        detail: str = "",
        result_count: int = 0,
        duration_ms: int = 0,
        created_at: str | None = None,
    ) -> int:
        from app.services.clock import now_utc

        timestamp = created_at or now_utc().isoformat(timespec="seconds")
        with closing(connect(self.path)) as connection:
            cursor = connection.execute(
                "INSERT INTO tool_runs"
                " (user_id, conversation_id, tool, query, status, detail,"
                " result_count, duration_ms, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    user_id,
                    conversation_id,
                    _clip(tool, 40),
                    _clip(query, MAX_QUERY_CHARS),
                    _clip(status, 20),
                    _clip(detail, MAX_DETAIL_CHARS),
                    max(0, int(result_count)),
                    max(0, int(duration_ms)),
                    timestamp,
                ),
            )
            connection.commit()
            return int(cursor.lastrowid or 0)

    def recent(self, user_id: str = LOCAL_USER_ID, limit: int = 20) -> list[dict[str, Any]]:
        capped = max(1, min(int(limit), 100))
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT id, conversation_id, tool, query, status, detail,"
                " result_count, duration_ms, created_at"
                " FROM tool_runs WHERE user_id = ?"
                " ORDER BY id DESC LIMIT ?",
                (user_id, capped),
            ).fetchall()
        return [dict(row) for row in rows]
