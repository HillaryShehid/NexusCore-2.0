"""Personal notes and goals, kept private to one account.

Both records are simple by design. A note is a title and plain text; a goal is a
title, an optional target date and a done flag. There are no generated numbers:
every list and count comes from these rows.
"""

from __future__ import annotations

from contextlib import closing
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.db import LOCAL_USER_ID, connect, initialize

NOTE_TITLE_MAX = 200
NOTE_BODY_MAX = 10_000
GOAL_TITLE_MAX = 200


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _clean_text(value: str | None, label: str, limit: int) -> str:
    cleaned = (value or "").strip()
    if not cleaned:
        raise ValueError(f"Give the {label} a value.")
    if len(cleaned) > limit:
        raise ValueError(f"Keep the {label} under {limit} characters.")
    return cleaned


def _clean_body(value: str | None) -> str:
    cleaned = (value or "").strip()
    if len(cleaned) > NOTE_BODY_MAX:
        raise ValueError(f"Keep the note under {NOTE_BODY_MAX} characters.")
    return cleaned


def _clean_date(value: str | None) -> str | None:
    if value is None or not str(value).strip():
        return None
    cleaned = str(value).strip()
    try:
        return date.fromisoformat(cleaned).isoformat()
    except ValueError as exc:
        raise ValueError("Use a date in YYYY-MM-DD form.") from exc


def _note(row: Any) -> dict[str, Any]:
    return {
        "id": row["id"],
        "title": row["title"],
        "body": row["body"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _goal(row: Any) -> dict[str, Any]:
    return {
        "id": row["id"],
        "title": row["title"],
        "target_date": row["target_date"],
        "done": bool(row["done"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


class PersonalStore:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        initialize(self.path)

    # ------------------------------------------------------------------ notes

    def list_notes(self, user_id: str = LOCAL_USER_ID) -> list[dict[str, Any]]:
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT id, title, body, created_at, updated_at FROM personal_notes"
                " WHERE user_id = ? ORDER BY updated_at DESC, rowid DESC",
                (user_id,),
            ).fetchall()
        return [_note(row) for row in rows]

    def get_note(
        self, note_id: str, user_id: str = LOCAL_USER_ID
    ) -> dict[str, Any] | None:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT id, title, body, created_at, updated_at FROM personal_notes"
                " WHERE id = ? AND user_id = ?",
                (note_id, user_id),
            ).fetchone()
        return _note(row) if row is not None else None

    def create_note(
        self,
        *,
        title: str,
        body: str = "",
        user_id: str = LOCAL_USER_ID,
    ) -> dict[str, Any]:
        note_id = uuid4().hex
        timestamp = _now()
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO personal_notes"
                " (id, user_id, title, body, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (
                    note_id,
                    user_id,
                    _clean_text(title, "note title", NOTE_TITLE_MAX),
                    _clean_body(body),
                    timestamp,
                    timestamp,
                ),
            )
            connection.commit()
        return self.get_note(note_id, user_id)  # type: ignore[return-value]

    def update_note(
        self,
        note_id: str,
        *,
        title: str | None = None,
        body: str | None = None,
        user_id: str = LOCAL_USER_ID,
    ) -> dict[str, Any]:
        if title is None and body is None:
            raise ValueError("Send a new title or body.")
        current = self.get_note(note_id, user_id)
        if current is None:
            raise LookupError("That note is not in your workspace.")

        with closing(connect(self.path)) as connection:
            connection.execute(
                "UPDATE personal_notes SET title = ?, body = ?, updated_at = ?"
                " WHERE id = ? AND user_id = ?",
                (
                    _clean_text(title, "note title", NOTE_TITLE_MAX)
                    if title is not None
                    else current["title"],
                    _clean_body(body) if body is not None else current["body"],
                    _now(),
                    note_id,
                    user_id,
                ),
            )
            connection.commit()
        return self.get_note(note_id, user_id)  # type: ignore[return-value]

    def delete_note(self, note_id: str, user_id: str = LOCAL_USER_ID) -> bool:
        with closing(connect(self.path)) as connection:
            cursor = connection.execute(
                "DELETE FROM personal_notes WHERE id = ? AND user_id = ?",
                (note_id, user_id),
            )
            connection.commit()
        return cursor.rowcount > 0

    # ------------------------------------------------------------------ goals

    def list_goals(self, user_id: str = LOCAL_USER_ID) -> list[dict[str, Any]]:
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT id, title, target_date, done, created_at, updated_at"
                " FROM goals WHERE user_id = ?"
                " ORDER BY done ASC, updated_at DESC, rowid DESC",
                (user_id,),
            ).fetchall()
        return [_goal(row) for row in rows]

    def get_goal(
        self, goal_id: str, user_id: str = LOCAL_USER_ID
    ) -> dict[str, Any] | None:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT id, title, target_date, done, created_at, updated_at"
                " FROM goals WHERE id = ? AND user_id = ?",
                (goal_id, user_id),
            ).fetchone()
        return _goal(row) if row is not None else None

    def create_goal(
        self,
        *,
        title: str,
        target_date: str | None = None,
        user_id: str = LOCAL_USER_ID,
    ) -> dict[str, Any]:
        goal_id = uuid4().hex
        timestamp = _now()
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO goals"
                " (id, user_id, title, target_date, done, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, 0, ?, ?)",
                (
                    goal_id,
                    user_id,
                    _clean_text(title, "goal", GOAL_TITLE_MAX),
                    _clean_date(target_date),
                    timestamp,
                    timestamp,
                ),
            )
            connection.commit()
        return self.get_goal(goal_id, user_id)  # type: ignore[return-value]

    def update_goal(
        self,
        goal_id: str,
        *,
        title: str | None = None,
        target_date: str | None = None,
        target_date_set: bool = False,
        done: bool | None = None,
        user_id: str = LOCAL_USER_ID,
    ) -> dict[str, Any]:
        current = self.get_goal(goal_id, user_id)
        if current is None:
            raise LookupError("That goal is not in your workspace.")
        if title is None and not target_date_set and done is None:
            raise ValueError("Send a title, target date or done flag.")

        with closing(connect(self.path)) as connection:
            connection.execute(
                "UPDATE goals SET title = ?, target_date = ?, done = ?, updated_at = ?"
                " WHERE id = ? AND user_id = ?",
                (
                    _clean_text(title, "goal", GOAL_TITLE_MAX)
                    if title is not None
                    else current["title"],
                    _clean_date(target_date)
                    if target_date_set
                    else current["target_date"],
                    int(done) if done is not None else int(current["done"]),
                    _now(),
                    goal_id,
                    user_id,
                ),
            )
            connection.commit()
        return self.get_goal(goal_id, user_id)  # type: ignore[return-value]

    def delete_goal(self, goal_id: str, user_id: str = LOCAL_USER_ID) -> bool:
        with closing(connect(self.path)) as connection:
            cursor = connection.execute(
                "DELETE FROM goals WHERE id = ? AND user_id = ?",
                (goal_id, user_id),
            )
            connection.commit()
        return cursor.rowcount > 0
