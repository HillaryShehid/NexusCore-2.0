"""Paste bin storage: long text kept per account with a short title and note.

Pastes are small plain-text records in the shared database. They are always
scoped by ``user_id``. A paste that looks like it holds a key or password is
refused with a plain warning, so a secret is never stored silently in a paste
field.
"""

from __future__ import annotations

import re
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.db import LOCAL_USER_ID, connect, initialize

PASTE_TITLE_MAX = 80
PASTE_NOTE_MAX = 500
PASTE_BODY_MAX = 200_000
AUTO_SAVE_THRESHOLD = 2000
PASTE_TITLE_FALLBACK = "Pasted text"
PASTE_SECRET_WARNING = (
    "This paste looks like it holds a key or password. "
    "Nexus did not save it and did not send it to a model."
)

_SECRET_PATTERNS = (
    re.compile(
        r"(?i)\b(?:sk|pk|rk)-(?:ant-)?[A-Za-z0-9_-]{8,}\b"
    ),
    re.compile(
        r"\b(?:gsk_|csk_|re_|tvly-|shpat_|ghp_|gho_|ghu_|ghs_|ghr_|github_pat_)"
        r"[A-Za-z0-9_-]{8,}"
    ),
    re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{12,}"),
    re.compile(
        r"(?im)\b(?:api[_-]?key|apikey|password|passwd|pwd|client[_-]?secret|"
        r"secret[_-]?key|access[_-]?token|auth[_-]?token)\b"
        r"\s*(?::|=|\bis\b)\s*['\"]?([^\s'\"]{6,})"
    ),
)


class SecretPasteWarning(ValueError):
    """The text looks like it holds a key or password. Nothing was saved."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def looks_like_secret(text: str | None) -> bool:
    """True when text looks like it contains an API key or a password."""
    raw = str(text or "")
    if not raw.strip():
        return False
    return any(pattern.search(raw) for pattern in _SECRET_PATTERNS)


def secret_warning_for(*fields: str | None) -> str | None:
    """Return the plain warning when any field looks like a secret."""
    if any(looks_like_secret(field) for field in fields):
        return PASTE_SECRET_WARNING
    return None


def title_from_text(text: str) -> str:
    """Pick a short title from the first useful line of a paste."""
    for raw_line in str(text or "").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("```"):
            continue
        line = re.sub(r"^#{1,6}\s*", "", line)
        line = re.sub(r"^[>*+\-]\s+", "", line)
        line = " ".join(line.split())
        if not line:
            continue
        if len(line) <= PASTE_TITLE_MAX:
            return line
        return line[: PASTE_TITLE_MAX - 1].rstrip() + "…"
    return PASTE_TITLE_FALLBACK


def _clean_title(value: str | None, fallback_text: str = "") -> str:
    line = " ".join(str(value or "").split())
    if not line:
        return title_from_text(fallback_text)
    if len(line) > PASTE_TITLE_MAX:
        line = line[: PASTE_TITLE_MAX - 1].rstrip() + "…"
    return line


def _clean_note(value: str | None) -> str:
    cleaned = str(value or "").strip()
    if len(cleaned) > PASTE_NOTE_MAX:
        raise ValueError(f"Keep the note under {PASTE_NOTE_MAX} characters.")
    return cleaned


def _clean_body(value: str | None, *, allow_empty: bool = False) -> str:
    cleaned = str(value or "").strip()
    if not cleaned and not allow_empty:
        raise ValueError("Paste some text first.")
    if len(cleaned) > PASTE_BODY_MAX:
        raise ValueError(
            f"Keep the paste under {PASTE_BODY_MAX:,} characters."
        )
    return cleaned


def summarize_paste(title: str, body: str, *, limit: int = 600) -> str:
    """A short local summary. The model never gets the whole long paste."""
    cleaned = " ".join(str(body or "").split())
    preview = cleaned[:limit].strip()
    if len(cleaned) > limit:
        preview = preview.rstrip() + "…"
    return (
        f'Pasted text saved in Paste bin with the title "{title}" '
        f"({len(str(body or '')):,} characters). Short summary: {preview} "
        "[The full text is in Paste bin. Do not ask the user to paste it again.]"
    )


def _paste(row: Any) -> dict[str, Any]:
    body = str(row["body"] or "")
    return {
        "id": row["id"],
        "title": row["title"],
        "note": row["note"] or "",
        "body": body,
        "source": row["source"] or "manual",
        "character_count": len(body),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


class PasteStore:
    """Per-account paste records. Plain text only, no files or links."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        initialize(self.path)

    def list_pastes(
        self,
        user_id: str = LOCAL_USER_ID,
        *,
        query: str = "",
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        """Newest first. Every search word must appear in title, note or text."""
        terms = [part.lower() for part in str(query or "").split() if part.strip()]
        capped = max(1, min(int(limit), 500))
        clauses = ["user_id = ?"]
        params: list[Any] = [user_id]
        for term in terms[:12]:
            clauses.append(
                "(instr(lower(title), ?) > 0 OR instr(lower(note), ?) > 0"
                " OR instr(lower(body), ?) > 0)"
            )
            params.extend([term, term, term])
        params.append(capped)
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT id, title, note, body, source, created_at, updated_at"
                " FROM pastes WHERE " + " AND ".join(clauses) +
                " ORDER BY created_at DESC, rowid DESC LIMIT ?",
                tuple(params),
            ).fetchall()
        return [_paste(row) for row in rows]

    def get_paste(
        self, paste_id: str, user_id: str = LOCAL_USER_ID
    ) -> dict[str, Any] | None:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT id, title, note, body, source, created_at, updated_at"
                " FROM pastes WHERE id = ? AND user_id = ?",
                (paste_id, user_id),
            ).fetchone()
        return _paste(row) if row is not None else None

    def create_paste(
        self,
        *,
        body: str,
        note: str = "",
        title: str | None = None,
        source: str = "manual",
        user_id: str = LOCAL_USER_ID,
        created_at: str | None = None,
    ) -> dict[str, Any]:
        cleaned_body = _clean_body(body)
        cleaned_note = _clean_note(note)
        cleaned_title = _clean_title(title, cleaned_body)
        warning = secret_warning_for(cleaned_body, cleaned_note, cleaned_title)
        if warning:
            raise SecretPasteWarning(warning)
        paste_id = uuid4().hex
        stamp = str(created_at or _now())
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO pastes"
                " (id, user_id, title, note, body, source, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    paste_id,
                    user_id,
                    cleaned_title,
                    cleaned_note,
                    cleaned_body,
                    str(source or "manual")[:24],
                    stamp,
                    stamp,
                ),
            )
            connection.commit()
        return self.get_paste(paste_id, user_id)  # type: ignore[return-value]

    def update_paste(
        self,
        paste_id: str,
        *,
        title: str | None = None,
        note: str | None = None,
        body: str | None = None,
        user_id: str = LOCAL_USER_ID,
    ) -> dict[str, Any]:
        current = self.get_paste(paste_id, user_id)
        if current is None:
            raise LookupError("That paste is not in your workspace.")
        if title is None and note is None and body is None:
            raise ValueError("Send a new title, note or text.")
        next_body = _clean_body(body) if body is not None else current["body"]
        next_note = _clean_note(note) if note is not None else current["note"]
        next_title = (
            _clean_title(title, next_body)
            if title is not None
            else current["title"]
        )
        warning = secret_warning_for(next_body, next_note, next_title)
        if warning:
            raise SecretPasteWarning(warning)
        with closing(connect(self.path)) as connection:
            connection.execute(
                "UPDATE pastes SET title = ?, note = ?, body = ?, updated_at = ?"
                " WHERE id = ? AND user_id = ?",
                (next_title, next_note, next_body, _now(), paste_id, user_id),
            )
            connection.commit()
        return self.get_paste(paste_id, user_id)  # type: ignore[return-value]

    def delete_paste(self, paste_id: str, user_id: str = LOCAL_USER_ID) -> bool:
        with closing(connect(self.path)) as connection:
            cursor = connection.execute(
                "DELETE FROM pastes WHERE id = ? AND user_id = ?",
                (paste_id, user_id),
            )
            connection.commit()
        return cursor.rowcount > 0
