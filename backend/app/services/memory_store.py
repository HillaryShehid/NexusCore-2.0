"""Durable memory.

Ported from the previous Nexus brain: a small memory facade with a replaceable
store, facts that persist, and explicit deletion. The old implementation's
search() was only a key lookup and said so; here retrieval is real keyword
overlap scoring so relevant facts can be recalled from any conversation.
Retrieval is deliberately literal: a fact is recalled only when it shares a
word with the question, because recalling an irrelevant fact is worse than
recalling nothing at all.

Nothing is remembered unless the model explicitly marks a durable fact, so
speculation is never written to memory.
"""

from __future__ import annotations

import re
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.db import LOCAL_USER_ID, connect, initialize

FACT_LIMIT = 240
MARKER = re.compile(r"\[\[\s*remember\s*:\s*([^\[\]]{3,%d})\s*\]\]" % FACT_LIMIT, re.IGNORECASE)
MIN_TOKEN_LENGTH = 3


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def normalize(fact: str) -> str:
    return " ".join(fact.split()).casefold()


def tokens(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9']+", text.casefold())
    return {word for word in words if len(word) >= MIN_TOKEN_LENGTH}


def extract_facts(reply: str, limit: int = 3) -> tuple[str, list[str]]:
    """Split memory markers out of a reply.

    Returns the reply with markers removed plus the facts to store, so a marker
    is never shown to the user or written into the conversation history.
    """
    facts: list[str] = []
    for match in MARKER.finditer(reply):
        fact = " ".join(match.group(1).split())
        if fact and fact not in facts:
            facts.append(fact)

    cleaned = MARKER.sub("", reply)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    return cleaned, facts[:limit]


class MemoryStore:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        initialize(self.path)

    def remember(
        self, fact: str, user_id: str = LOCAL_USER_ID
    ) -> dict[str, Any] | None:
        text = " ".join(fact.split())[:FACT_LIMIT]
        key = normalize(text)
        if not key:
            return None

        timestamp = _now()
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO memories"
                " (user_id, fact, normalized, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?)"
                " ON CONFLICT(user_id, normalized) DO UPDATE SET"
                " fact = excluded.fact, updated_at = excluded.updated_at",
                (user_id, text, key, timestamp, timestamp),
            )
            connection.commit()
            row = connection.execute(
                "SELECT id, fact, created_at, updated_at FROM memories"
                " WHERE user_id = ? AND normalized = ?",
                (user_id, key),
            ).fetchone()
        return dict(row) if row else None

    def all(
        self, limit: int = 100, user_id: str = LOCAL_USER_ID
    ) -> list[dict[str, Any]]:
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT id, fact, created_at, updated_at FROM memories"
                " WHERE user_id = ? ORDER BY updated_at DESC, id DESC LIMIT ?",
                (user_id, limit),
            ).fetchall()
        return [dict(row) for row in rows]

    def count(self, user_id: str = LOCAL_USER_ID) -> int:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT COUNT(*) AS total FROM memories WHERE user_id = ?", (user_id,)
            ).fetchone()
        return int(row["total"])

    def search(
        self, query: str, limit: int = 5, user_id: str = LOCAL_USER_ID
    ) -> list[dict[str, Any]]:
        """Facts ranked by keyword overlap. No overlap means no recall.

        Spare slots are left empty on purpose: padding them with unrelated
        recent facts pushed irrelevant context into every conversation.
        """
        wanted = tokens(query)
        if not wanted:
            return []

        scored = []
        for position, memory in enumerate(self.all(limit=200, user_id=user_id)):
            overlap = len(wanted & tokens(memory["fact"]))
            if overlap:
                scored.append((overlap, -position, memory))

        scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
        return [item[2] for item in scored[:limit]]

    def forget(self, memory_id: int, user_id: str = LOCAL_USER_ID) -> bool:
        with closing(connect(self.path)) as connection:
            cursor = connection.execute(
                "DELETE FROM memories WHERE id = ? AND user_id = ?",
                (memory_id, user_id),
            )
            connection.commit()
        return cursor.rowcount > 0
