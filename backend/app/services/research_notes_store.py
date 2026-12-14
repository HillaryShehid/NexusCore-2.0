"""Saved research notes.

A note is the question, the model's answer and only the source URLs that were
present in that answer. Every row belongs to one account.
"""

from __future__ import annotations

import json
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.db import connect, initialize

QUESTION_LIMIT = 1000
SEARCH_LIMIT = 200


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _clean_question(value: str) -> str:
    cleaned = (value or "").strip()
    if not cleaned:
        raise ValueError("Write a question first.")
    if len(cleaned) > QUESTION_LIMIT:
        raise ValueError(f"Keep the question under {QUESTION_LIMIT} characters.")
    return cleaned


def _as_note(row: Any) -> dict[str, Any]:
    try:
        sources = json.loads(row["sources_json"])
    except (TypeError, ValueError):
        sources = []
    if not isinstance(sources, list):
        sources = []
    cleaned_sources: list[dict[str, str]] = []
    for source in sources:
        if not isinstance(source, dict):
            continue
        title = str(source.get("title") or "").strip()
        url = str(source.get("url") or "").strip()
        if url.startswith(("http://", "https://")):
            cleaned_sources.append({"title": title or url, "url": url})
    return {
        "id": row["id"],
        "question": row["question"],
        "answer": row["answer"],
        "sources": cleaned_sources,
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


class ResearchNoteStore:
    """SQLite or Turso storage for research notes."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        initialize(self.path)

    def list_notes(self, user_id: str, query: str = "") -> list[dict[str, Any]]:
        cleaned = (query or "").strip()
        parameters: list[Any] = [user_id]
        clause = ""
        if cleaned:
            pattern = f"%{cleaned.lower()}%"
            clause = (
                " AND (lower(question) LIKE ? OR lower(answer) LIKE ?)"
            )
            parameters.extend([pattern, pattern])
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT id, question, answer, sources_json, created_at, updated_at"
                " FROM research_notes WHERE user_id = ?"
                f"{clause}"
                " ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (*parameters, SEARCH_LIMIT),
            ).fetchall()
        return [_as_note(row) for row in rows]

    def add_note(
        self,
        user_id: str,
        question: str,
        answer: str,
        sources: list[dict[str, str]],
    ) -> dict[str, Any]:
        cleaned_question = _clean_question(question)
        cleaned_answer = (answer or "").strip()
        if not cleaned_answer:
            raise ValueError("The model returned no answer, so nothing was saved.")
        note_id = uuid4().hex
        timestamp = _now()
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO research_notes"
                " (id, user_id, question, answer, sources_json, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    note_id,
                    user_id,
                    cleaned_question,
                    cleaned_answer,
                    json.dumps(sources, ensure_ascii=False),
                    timestamp,
                    timestamp,
                ),
            )
            connection.commit()
            row = connection.execute(
                "SELECT id, question, answer, sources_json, created_at, updated_at"
                " FROM research_notes WHERE id = ? AND user_id = ?",
                (note_id, user_id),
            ).fetchone()
        if row is None:  # pragma: no cover - the insert just succeeded
            raise RuntimeError("The research note could not be read after saving.")
        return _as_note(row)

    def delete_note(self, note_id: str, user_id: str) -> None:
        with closing(connect(self.path)) as connection:
            cursor = connection.execute(
                "DELETE FROM research_notes WHERE id = ? AND user_id = ?",
                (note_id, user_id),
            )
            connection.commit()
        if cursor.rowcount == 0:
            raise LookupError("That research note is not in your account.")
