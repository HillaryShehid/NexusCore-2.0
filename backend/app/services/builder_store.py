"""Saved app specs for Builder.

A spec is a prompt plus a deterministic starter plan. The plan is generated
locally, so it works without a model key and never invents a metric. Every row
belongs to one account.
"""

from __future__ import annotations

import json
import re
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.db import connect, initialize

STATUSES = ("draft", "ready", "archived")
PROMPT_LIMIT = 2000
TITLE_LIMIT = 120

_STOPWORDS = {
    "a",
    "an",
    "and",
    "app",
    "application",
    "build",
    "create",
    "for",
    "from",
    "help",
    "i",
    "in",
    "make",
    "me",
    "my",
    "of",
    "on",
    "that",
    "the",
    "to",
    "tool",
    "want",
    "with",
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _clean_prompt(value: str) -> str:
    cleaned = (value or "").strip()
    if not cleaned:
        raise ValueError("Write a short prompt for the app.")
    if len(cleaned) > PROMPT_LIMIT:
        raise ValueError(f"Keep the prompt under {PROMPT_LIMIT} characters.")
    return cleaned


def _clean_title(value: str) -> str:
    cleaned = " ".join((value or "").split())
    if not cleaned:
        raise ValueError("Give the spec a title.")
    return cleaned[:TITLE_LIMIT]


def title_for(prompt: str) -> str:
    cleaned = " ".join(prompt.split())
    if len(cleaned) <= 72:
        return cleaned
    return cleaned[:71].rstrip() + "…"


def _subject(prompt: str) -> str:
    words = re.findall(r"[a-zA-Z0-9]+", prompt.lower())
    useful = [word for word in words if word not in _STOPWORDS]
    return " ".join(useful[:4]) or "app"


def build_plan(prompt: str) -> dict[str, list[str]]:
    """Turn a prompt into pages, data and steps a person can keep."""
    subject = _subject(prompt)
    label = subject.title()
    return {
        "pages": [
            "Overview",
            f"{label} list",
            "Record detail",
            "Settings",
        ],
        "data": [
            f"{label} record: title, status, notes and dates",
            "Account: owner, role and preferences",
            "Activity log: what changed and when",
        ],
        "steps": [
            f"Write the one job the {subject} must do first.",
            f"Define the fields for each {subject} record.",
            "Build the list, detail and create/edit views.",
            "Connect account sign-in and per-account storage.",
            "Test the empty, filled and error states.",
        ],
    }


def _as_spec(row: Any) -> dict[str, Any]:
    try:
        plan = json.loads(row["plan_json"])
    except (TypeError, ValueError):
        plan = {}
    if not isinstance(plan, dict):
        plan = {}
    return {
        "id": row["id"],
        "title": row["title"],
        "prompt": row["prompt"],
        "plan": {
            "pages": list(plan.get("pages", [])),
            "data": list(plan.get("data", [])),
            "steps": list(plan.get("steps", [])),
        },
        "status": row["status"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


class BuilderStore:
    """SQLite or Turso storage for app specs."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        initialize(self.path)

    def list_specs(self, user_id: str) -> list[dict[str, Any]]:
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT id, title, prompt, plan_json, status, created_at, updated_at"
                " FROM app_specs WHERE user_id = ?"
                " ORDER BY created_at DESC, rowid DESC LIMIT 500",
                (user_id,),
            ).fetchall()
        return [_as_spec(row) for row in rows]

    def get_spec(self, spec_id: str, user_id: str) -> dict[str, Any] | None:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT id, title, prompt, plan_json, status, created_at, updated_at"
                " FROM app_specs WHERE id = ? AND user_id = ?",
                (spec_id, user_id),
            ).fetchone()
        return _as_spec(row) if row is not None else None

    def create_spec(self, prompt: str, user_id: str) -> dict[str, Any]:
        cleaned = _clean_prompt(prompt)
        timestamp = _now()
        spec_id = uuid4().hex
        plan = build_plan(cleaned)
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO app_specs"
                " (id, user_id, title, prompt, plan_json, status, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, 'draft', ?, ?)",
                (
                    spec_id,
                    user_id,
                    title_for(cleaned),
                    cleaned,
                    json.dumps(plan, ensure_ascii=False),
                    timestamp,
                    timestamp,
                ),
            )
            connection.commit()
        spec = self.get_spec(spec_id, user_id)
        if spec is None:  # pragma: no cover - the insert just succeeded
            raise RuntimeError("The spec could not be read after saving.")
        return spec

    def update_spec(
        self,
        spec_id: str,
        user_id: str,
        *,
        title: str | None = None,
        status: str | None = None,
    ) -> dict[str, Any]:
        if title is None and status is None:
            raise ValueError("Send a title or a status.")
        if status is not None and status not in STATUSES:
            raise ValueError("Choose draft, ready or archived for the status.")

        changes: list[str] = []
        values: list[Any] = []
        if title is not None:
            changes.append("title = ?")
            values.append(_clean_title(title))
        if status is not None:
            changes.append("status = ?")
            values.append(status)
        changes.append("updated_at = ?")
        values.append(_now())
        values.extend([spec_id, user_id])

        with closing(connect(self.path)) as connection:
            cursor = connection.execute(
                f"UPDATE app_specs SET {', '.join(changes)}"
                " WHERE id = ? AND user_id = ?",
                tuple(values),
            )
            connection.commit()
        if cursor.rowcount == 0:
            raise LookupError("That app spec is not in your account.")
        spec = self.get_spec(spec_id, user_id)
        if spec is None:  # pragma: no cover - the update just succeeded
            raise LookupError("That app spec is not in your account.")
        return spec

    def delete_spec(self, spec_id: str, user_id: str) -> None:
        with closing(connect(self.path)) as connection:
            cursor = connection.execute(
                "DELETE FROM app_specs WHERE id = ? AND user_id = ?",
                (spec_id, user_id),
            )
            connection.commit()
        if cursor.rowcount == 0:
            raise LookupError("That app spec is not in your account.")
