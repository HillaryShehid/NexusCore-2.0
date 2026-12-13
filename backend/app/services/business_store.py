"""Businesses and calls, stored in SQLite.

This is the first real business record in NexusCore: a business you can add and
a call you can log against it. Nothing here is a placeholder, and every number
the Calls page shows is counted from these two tables.
"""

from __future__ import annotations

from contextlib import closing
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.db import connect

# The pipeline from the POV, trimmed to the stages a logged call can reach.
STATUS_FOUND = "found"
STATUS_CALLED = "called"
STATUS_FOLLOW_UP = "follow_up"
STATUS_INTERESTED = "interested"
STATUS_DECLINED = "declined"

OUTCOMES = {
    "connected": STATUS_CALLED,
    "no_answer": STATUS_CALLED,
    "callback": STATUS_FOLLOW_UP,
    "interested": STATUS_INTERESTED,
    "not_interested": STATUS_DECLINED,
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS businesses (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    phone TEXT,
    category TEXT,
    website TEXT,
    status TEXT NOT NULL DEFAULT 'found',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS calls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
    caller TEXT NOT NULL,
    outcome TEXT NOT NULL,
    notes TEXT,
    follow_up TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS calls_by_business ON calls (business_id, id DESC);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _clean(value: str | None, limit: int) -> str | None:
    if value is None:
        return None
    cleaned = " ".join(value.split())
    return cleaned[:limit] or None


class BusinessStore:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(connect(self.path)) as connection:
            connection.executescript(SCHEMA)
            connection.commit()

    # ------------------------------------------------------------- businesses

    def add_business(
        self,
        *,
        name: str,
        phone: str | None = None,
        category: str | None = None,
        website: str | None = None,
    ) -> dict[str, Any]:
        cleaned_name = _clean(name, 120)
        if not cleaned_name:
            raise ValueError("A business needs a name.")

        with closing(connect(self.path)) as connection:
            duplicate = connection.execute(
                "SELECT id FROM businesses WHERE lower(name) = lower(?)", (cleaned_name,)
            ).fetchone()
            if duplicate is not None:
                raise ValueError(f"“{cleaned_name}” is already in the list.")

            business_id = uuid4().hex
            timestamp = _now()
            connection.execute(
                "INSERT INTO businesses (id, name, phone, category, website, status,"
                " created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    business_id,
                    cleaned_name,
                    _clean(phone, 40),
                    _clean(category, 60),
                    _clean(website, 200),
                    STATUS_FOUND,
                    timestamp,
                    timestamp,
                ),
            )
            connection.commit()

        return self.get_business(business_id)  # type: ignore[return-value]

    def get_business(self, business_id: str) -> dict[str, Any] | None:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT b.*,"
                " (SELECT COUNT(*) FROM calls c WHERE c.business_id = b.id) AS call_count,"
                " (SELECT MAX(c.created_at) FROM calls c WHERE c.business_id = b.id)"
                " AS last_call_at,"
                " (SELECT c.outcome FROM calls c WHERE c.business_id = b.id"
                "  ORDER BY c.id DESC LIMIT 1) AS last_outcome"
                " FROM businesses b WHERE b.id = ?",
                (business_id,),
            ).fetchone()
        return dict(row) if row is not None else None

    def list_businesses(self, limit: int = 100) -> list[dict[str, Any]]:
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT b.*,"
                " (SELECT COUNT(*) FROM calls c WHERE c.business_id = b.id) AS call_count,"
                " (SELECT MAX(c.created_at) FROM calls c WHERE c.business_id = b.id)"
                " AS last_call_at,"
                " (SELECT c.outcome FROM calls c WHERE c.business_id = b.id"
                "  ORDER BY c.id DESC LIMIT 1) AS last_outcome"
                " FROM businesses b"
                " ORDER BY b.updated_at DESC, b.rowid DESC LIMIT ?",
                (max(1, min(limit, 500)),),
            ).fetchall()
        return [dict(row) for row in rows]

    # ------------------------------------------------------------------ calls

    def log_call(
        self,
        *,
        business_id: str,
        caller: str,
        outcome: str,
        notes: str | None = None,
        follow_up: str | None = None,
    ) -> dict[str, Any]:
        cleaned_caller = _clean(caller, 60)
        if not cleaned_caller:
            raise ValueError("A call needs a caller.")
        if outcome not in OUTCOMES:
            raise ValueError(
                f"Unknown outcome “{outcome}”. Use one of: {', '.join(OUTCOMES)}."
            )

        business = self.get_business(business_id)
        if business is None:
            raise LookupError("That business is not in the list.")

        cleaned_follow_up = None
        if follow_up:
            try:
                cleaned_follow_up = date.fromisoformat(follow_up).isoformat()
            except ValueError as exc:
                raise ValueError("A follow-up must be a date in YYYY-MM-DD form.") from exc

        timestamp = _now()
        with closing(connect(self.path)) as connection:
            cursor = connection.execute(
                "INSERT INTO calls (business_id, caller, outcome, notes, follow_up,"
                " created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (
                    business_id,
                    cleaned_caller,
                    outcome,
                    _clean(notes, 4000),
                    cleaned_follow_up,
                    timestamp,
                ),
            )
            connection.execute(
                "UPDATE businesses SET status = ?, updated_at = ? WHERE id = ?",
                (OUTCOMES[outcome], timestamp, business_id),
            )
            connection.commit()
            call_id = int(cursor.lastrowid or 0)

        return {
            "id": call_id,
            "business_id": business_id,
            "business_name": business["name"],
            "caller": cleaned_caller,
            "outcome": outcome,
            "notes": _clean(notes, 4000),
            "follow_up": cleaned_follow_up,
            "created_at": timestamp,
        }

    def list_calls(self, limit: int = 25) -> list[dict[str, Any]]:
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT c.id, c.business_id, b.name AS business_name, c.caller,"
                " c.outcome, c.notes, c.follow_up, c.created_at"
                " FROM calls c JOIN businesses b ON b.id = c.business_id"
                " ORDER BY c.id DESC LIMIT ?",
                (max(1, min(limit, 200)),),
            ).fetchall()
        return [dict(row) for row in rows]

    # ---------------------------------------------------------------- summary

    def summary(self) -> dict[str, int]:
        with closing(connect(self.path)) as connection:
            calls_today = connection.execute(
                "SELECT COUNT(*) FROM calls WHERE date(created_at) = date('now')"
            ).fetchone()[0]
            follow_ups = connection.execute(
                "SELECT COUNT(DISTINCT business_id) FROM calls"
                " WHERE follow_up IS NOT NULL AND follow_up <= date('now')"
            ).fetchone()[0]
            interested = connection.execute(
                "SELECT COUNT(*) FROM businesses WHERE status = ?", (STATUS_INTERESTED,)
            ).fetchone()[0]
            no_answer = connection.execute(
                "SELECT COUNT(*) FROM calls WHERE outcome = 'no_answer'"
                " AND date(created_at) = date('now')"
            ).fetchone()[0]
            total_calls = connection.execute("SELECT COUNT(*) FROM calls").fetchone()[0]
            total_businesses = connection.execute("SELECT COUNT(*) FROM businesses").fetchone()[0]

        return {
            "calls_today": int(calls_today),
            "follow_ups_due": int(follow_ups),
            "interested": int(interested),
            "no_answer": int(no_answer),
            "total_calls": int(total_calls),
            "total_businesses": int(total_businesses),
        }
