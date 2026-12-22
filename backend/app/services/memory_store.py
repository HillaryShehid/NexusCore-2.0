"""Private durable memory, scoped per person.

Each row belongs to exactly one user id and is only read back for that user.
Facts marked by the model are stored, one sentence per row, after a secret
check. Settings live in app_settings: the owner can switch memory off for
everyone, and each person can switch it off for themselves.
"""

from __future__ import annotations

import re
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.db import LOCAL_USER_ID, connect, initialize
from app.services.paste_store import looks_like_secret

FACT_LIMIT = 240
MARKER = re.compile(r"\[\[\s*remember\s*:\s*([^\[\]]{3,%d})\s*\]\]" % FACT_LIMIT, re.IGNORECASE)
MIN_TOKEN_LENGTH = 3
GLOBAL_SETTING = "memory_global_enabled"
PERSONAL_PREFIX = "memory_user_enabled:"
MEMORY_SECRET_MESSAGE = "Secrets are not kept in memory."

# A card number is 13 to 19 digits, with optional spaces or dashes.
_CARD_NUMBER = re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)")
# Obvious secret labels are refused even when the value is short.
_SECRET_LABEL = re.compile(
    r"(?i)\b(?:password|passwd|passcode|pwd|api[\s_-]?key|apikey|"
    r"access[\s_-]?token|auth[\s_-]?token|secret[\s_-]?key|private[\s_-]?key|"
    r"client[\s_-]?secret|credit[\s_-]?card|card[\s_-]?number|cvv|cvc|"
    r"security[\s_-]?code|ssn|social[\s_-]?security|token|secret)\b"
    r"\s*(?:is|are|was|were|:|=|#)"
)


class SecretMemoryError(ValueError):
    """Raised when a fact looks like a secret and must not be stored."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def normalize(fact: str) -> str:
    return " ".join(fact.split()).casefold()


def tokens(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9']+", text.casefold())
    return {word for word in words if len(word) >= MIN_TOKEN_LENGTH}


def sentences(text: str) -> list[str]:
    """Split flat text into complete sentences, preserving end punctuation."""
    flat = " ".join((text or "").split())
    if not flat:
        return []
    parts = re.split(r"(?<=[.!?])\s+", flat)
    return [part.strip() for part in parts if part.strip()]


def looks_like_memory_secret(fact: str) -> bool:
    """True when a fact looks like a key, password, token or card number."""
    text = fact or ""
    if looks_like_secret(text):
        return True
    if _CARD_NUMBER.search(text):
        return True
    return bool(_SECRET_LABEL.search(text))


def extract_facts(reply: str, limit: int = 3) -> tuple[str, list[str]]:
    """Split memory markers out of a reply.

    Returns the reply with markers removed plus the facts to store, so a marker
    is never shown to the user or written into the conversation history. Each
    stored fact is one complete sentence.
    """
    facts: list[str] = []
    for match in MARKER.finditer(reply):
        for sentence in sentences(match.group(1)):
            if sentence and sentence not in facts:
                facts.append(sentence)
                if len(facts) >= limit:
                    break
        if len(facts) >= limit:
            break

    cleaned = MARKER.sub("", reply)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    return cleaned, facts[:limit]


def _is_related(old: str, new: str) -> tuple[bool, tuple[int, float]]:
    """Conservative replacement check for one person's own correction."""
    old_tokens = old.split()
    new_tokens = new.split()
    prefix = 0
    for left, right in zip(old_tokens, new_tokens):
        if left != right:
            break
        prefix += 1
    old_set = set(old_tokens)
    new_set = set(new_tokens)
    overlap = len(old_set & new_set)
    union = len(old_set | new_set)
    jaccard = overlap / union if union else 0.0
    if prefix >= 2 and jaccard >= 0.5:
        return True, (prefix, jaccard)
    if overlap >= 3 and jaccard >= 0.6:
        return True, (prefix, jaccard)
    return False, (prefix, jaccard)


class MemoryStore:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        initialize(self.path)

    def _setting(self, name: str, default: bool = True) -> bool:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT value FROM app_settings WHERE name = ?", (name,)
            ).fetchone()
        if row is None:
            return default
        return str(row["value"]).strip().lower() in {"1", "true", "on", "yes"}

    def _set_setting(self, name: str, enabled: bool) -> None:
        timestamp = _now()
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO app_settings (name, value, updated_at)"
                " VALUES (?, ?, ?)"
                " ON CONFLICT(name) DO UPDATE SET"
                " value = excluded.value, updated_at = excluded.updated_at",
                (name, "1" if enabled else "0", timestamp),
            )
            connection.commit()

    def global_enabled(self) -> bool:
        return self._setting(GLOBAL_SETTING, True)

    def personal_enabled(self, user_id: str = LOCAL_USER_ID) -> bool:
        return self._setting(f"{PERSONAL_PREFIX}{user_id}", True)

    def is_enabled(self, user_id: str = LOCAL_USER_ID) -> bool:
        return self.global_enabled() and self.personal_enabled(user_id)

    def settings_for(self, user_id: str = LOCAL_USER_ID) -> dict[str, bool]:
        global_on = self.global_enabled()
        personal_on = self.personal_enabled(user_id)
        return {
            "personal_enabled": personal_on,
            "global_enabled": global_on,
            "enabled": global_on and personal_on,
        }

    def set_personal_enabled(
        self, user_id: str, enabled: bool
    ) -> dict[str, bool]:
        self._set_setting(f"{PERSONAL_PREFIX}{user_id}", enabled)
        return self.settings_for(user_id)

    def set_global_enabled(self, enabled: bool) -> bool:
        self._set_setting(GLOBAL_SETTING, enabled)
        return self.global_enabled()

    def remember(
        self, fact: str, user_id: str = LOCAL_USER_ID
    ) -> dict[str, Any] | None:
        found = sentences(fact)
        text = (found[0] if found else "")[:FACT_LIMIT]
        key = normalize(text)
        if not key:
            return None
        if looks_like_memory_secret(text):
            raise SecretMemoryError(MEMORY_SECRET_MESSAGE)

        timestamp = _now()
        with closing(connect(self.path)) as connection:
            existing = connection.execute(
                "SELECT id, normalized FROM memories WHERE user_id = ?",
                (user_id,),
            ).fetchall()
            match = next(
                (row for row in existing if row["normalized"] == key), None
            )
            if match is None:
                candidates = []
                for row in existing:
                    related, score = _is_related(row["normalized"], key)
                    if related:
                        candidates.append((score, row["id"], row["normalized"]))
                if candidates:
                    candidates.sort(reverse=True)
                    match = {"id": candidates[0][1], "normalized": key}

            if match is not None:
                connection.execute(
                    "UPDATE memories SET fact = ?, normalized = ?,"
                    " created_at = ?, updated_at = ?"
                    " WHERE id = ? AND user_id = ?",
                    (text, key, timestamp, timestamp, match["id"], user_id),
                )
            else:
                connection.execute(
                    "INSERT INTO memories"
                    " (user_id, fact, normalized, created_at, updated_at)"
                    " VALUES (?, ?, ?, ?, ?)",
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
        if limit <= 0:
            return []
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

    def clear(self, user_id: str = LOCAL_USER_ID) -> int:
        """Delete all memories for one person. Never touches another person."""
        with closing(connect(self.path)) as connection:
            cursor = connection.execute(
                "DELETE FROM memories WHERE user_id = ?", (user_id,)
            )
            connection.commit()
        return cursor.rowcount
