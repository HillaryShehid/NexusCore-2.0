"""Finder: one search over the things this account already saved.

Every query starts with ``WHERE user_id = ?``. Results are grouped by the kind
of record, and each result carries the route to open it.
"""

from __future__ import annotations

from contextlib import closing
from pathlib import Path
from typing import Any
from urllib.parse import quote

from app.db import LOCAL_USER_ID, connect, initialize

GROUP_LIMIT = 10


def _like(value: str) -> str:
    escaped = (
        value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    )
    return f"%{escaped}%"


def _clip(value: str | None, limit: int = 150) -> str:
    cleaned = " ".join((value or "").split())
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: limit - 1].rstrip() + "…"


def _path(prefix: str, item_id: str) -> str:
    return f"{prefix}/{quote(item_id, safe='')}"


class FinderStore:
    """Read-only search over one account's records."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        initialize(self.path)

    def search(self, query: str, user_id: str = LOCAL_USER_ID) -> dict[str, Any]:
        cleaned = query.strip()
        if not cleaned:
            return {"query": "", "groups": []}
        pattern = _like(cleaned)
        groups = [
            self._conversations(pattern, cleaned, user_id),
            self._notes(pattern, cleaned, user_id),
            self._goals(pattern, cleaned, user_id),
            self._specs(pattern, cleaned, user_id),
            self._research(pattern, cleaned, user_id),
            self._payments(pattern, cleaned, user_id),
        ]
        return {
            "query": cleaned,
            "groups": [group for group in groups if group["items"]],
        }

    def _conversations(
        self, pattern: str, query: str, user_id: str
    ) -> dict[str, Any]:
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT c.id, c.title, c.updated_at,"
                " (SELECT m.content FROM messages m"
                "  WHERE m.conversation_id = c.id"
                "  AND lower(m.content) LIKE lower(?) ESCAPE '\\'"
                "  ORDER BY m.id DESC LIMIT 1) AS snippet,"
                " (SELECT COUNT(*) FROM messages m2"
                "  WHERE m2.conversation_id = c.id) AS message_count"
                " FROM conversations c"
                " WHERE c.user_id = ? AND ("
                "  lower(c.title) LIKE lower(?) ESCAPE '\\' OR EXISTS ("
                "   SELECT 1 FROM messages m3 WHERE m3.conversation_id = c.id"
                "   AND lower(m3.content) LIKE lower(?) ESCAPE '\\'"
                "  )"
                " )"
                " ORDER BY c.updated_at DESC, c.rowid DESC LIMIT ?",
                (pattern, user_id, pattern, pattern, GROUP_LIMIT),
            ).fetchall()
        items = []
        for row in rows:
            detail = _clip(row["snippet"])
            if not detail:
                count = int(row["message_count"])
                detail = f"{count} saved {count == 1 and 'message' or 'messages'}"
            items.append(
                {
                    "id": row["id"],
                    "title": row["title"],
                    "detail": detail,
                    "path": _path("/conversations", row["id"]),
                }
            )
        return {"type": "conversation", "label": "Conversations", "items": items}

    def _notes(self, pattern: str, query: str, user_id: str) -> dict[str, Any]:
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT id, title, body FROM personal_notes"
                " WHERE user_id = ? AND (lower(title) LIKE lower(?) ESCAPE '\\'"
                " OR lower(body) LIKE lower(?) ESCAPE '\\')"
                " ORDER BY updated_at DESC, rowid DESC LIMIT ?",
                (user_id, pattern, pattern, GROUP_LIMIT),
            ).fetchall()
        return {
            "type": "note",
            "label": "Personal notes",
            "items": [
                {
                    "id": row["id"],
                    "title": row["title"],
                    "detail": _clip(row["body"]),
                    "path": f"/personal#note-{quote(row['id'], safe='')}",
                }
                for row in rows
            ],
        }

    def _goals(self, pattern: str, query: str, user_id: str) -> dict[str, Any]:
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT id, title, target_date, done FROM goals"
                " WHERE user_id = ? AND lower(title) LIKE lower(?) ESCAPE '\\'"
                " ORDER BY done ASC, updated_at DESC, rowid DESC LIMIT ?",
                (user_id, pattern, GROUP_LIMIT),
            ).fetchall()
        items = []
        for row in rows:
            detail = "Done" if row["done"] else "Open"
            if row["target_date"]:
                detail += f" · target {row['target_date']}"
            items.append(
                {
                    "id": row["id"],
                    "title": row["title"],
                    "detail": detail,
                    "path": f"/personal#goal-{quote(row['id'], safe='')}",
                }
            )
        return {"type": "goal", "label": "Goals", "items": items}

    def _specs(self, pattern: str, query: str, user_id: str) -> dict[str, Any]:
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT id, title, prompt, status FROM app_specs"
                " WHERE user_id = ? AND (lower(title) LIKE lower(?) ESCAPE '\\'"
                " OR lower(prompt) LIKE lower(?) ESCAPE '\\'"
                " OR lower(plan_json) LIKE lower(?) ESCAPE '\\')"
                " ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (user_id, pattern, pattern, pattern, GROUP_LIMIT),
            ).fetchall()
        return {
            "type": "spec",
            "label": "App specs",
            "items": [
                {
                    "id": row["id"],
                    "title": row["title"],
                    "detail": f"{row['status']} · {_clip(row['prompt'], 110)}",
                    "path": f"/builder#spec-{quote(row['id'], safe='')}",
                }
                for row in rows
            ],
        }

    def _research(self, pattern: str, query: str, user_id: str) -> dict[str, Any]:
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT id, question, answer FROM research_notes"
                " WHERE user_id = ? AND (lower(question) LIKE lower(?) ESCAPE '\\'"
                " OR lower(answer) LIKE lower(?) ESCAPE '\\')"
                " ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (user_id, pattern, pattern, GROUP_LIMIT),
            ).fetchall()
        return {
            "type": "research",
            "label": "Research notes",
            "items": [
                {
                    "id": row["id"],
                    "title": row["question"],
                    "detail": _clip(row["answer"]),
                    "path": f"/research#research-{quote(row['id'], safe='')}",
                }
                for row in rows
            ],
        }

    def _payments(self, pattern: str, query: str, user_id: str) -> dict[str, Any]:
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT id, counterparty, direction, amount_cents, currency, status"
                " FROM payment_entries"
                " WHERE user_id = ? AND (lower(counterparty) LIKE lower(?) ESCAPE '\\'"
                " OR lower(currency) LIKE lower(?) ESCAPE '\\'"
                " OR lower(status) LIKE lower(?) ESCAPE '\\')"
                " ORDER BY entry_date DESC, rowid DESC LIMIT ?",
                (user_id, pattern, pattern, pattern, GROUP_LIMIT),
            ).fetchall()
        return {
            "type": "payment",
            "label": "Payments",
            "items": [
                {
                    "id": row["id"],
                    "title": row["counterparty"],
                    "detail": (
                        f"{'In' if row['direction'] == 'in' else 'Out'} · "
                        f"{row['currency']} {row['amount_cents'] / 100:.2f} · "
                        f"{row['status']}"
                    ),
                    "path": f"/payments#payment-{quote(row['id'], safe='')}",
                }
                for row in rows
            ],
        }
