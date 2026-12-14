"""Partners and the dated log of interactions with each one.

A partner is a name, a role, a contact and a status. Interactions are append-only
records with a date and a summary. Every row belongs to one account.
"""

from __future__ import annotations

from contextlib import closing
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.db import LOCAL_USER_ID, connect, initialize

STATUSES = ("active", "paused", "ended")
NAME_MAX = 120
ROLE_MAX = 80
CONTACT_MAX = 200
SUMMARY_MAX = 2000


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _clean(value: str | None, label: str, limit: int) -> str:
    cleaned = (value or "").strip()
    if not cleaned:
        raise ValueError(f"Give the partner a {label}.")
    if len(cleaned) > limit:
        raise ValueError(f"Keep the {label} under {limit} characters.")
    return cleaned


def _clean_status(value: str) -> str:
    cleaned = (value or "").strip().lower()
    if cleaned not in STATUSES:
        raise ValueError(f"Use one of these partner statuses: {', '.join(STATUSES)}.")
    return cleaned


def _clean_date(value: str | None) -> str:
    cleaned = (value or "").strip()
    if not cleaned:
        raise ValueError("Give the interaction a date.")
    try:
        return date.fromisoformat(cleaned).isoformat()
    except ValueError as exc:
        raise ValueError("Use a date in YYYY-MM-DD form.") from exc


def _partner(row: Any) -> dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "role": row["role"],
        "contact": row["contact"],
        "status": row["status"],
        "interaction_count": int(row["interaction_count"] or 0),
        "last_interaction_on": row["last_interaction_on"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _interaction(row: Any) -> dict[str, Any]:
    return {
        "id": row["id"],
        "partner_id": row["partner_id"],
        "occurred_on": row["occurred_on"],
        "summary": row["summary"],
        "created_at": row["created_at"],
    }


class PartnerStore:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        initialize(self.path)

    def _base_query(self) -> str:
        return (
            "SELECT p.*,"
            " (SELECT COUNT(*) FROM partner_interactions i"
            "  WHERE i.partner_id = p.id AND i.user_id = p.user_id)"
            " AS interaction_count,"
            " (SELECT MAX(i.occurred_on) FROM partner_interactions i"
            "  WHERE i.partner_id = p.id AND i.user_id = p.user_id)"
            " AS last_interaction_on"
            " FROM partners p"
        )

    def list_partners(self, user_id: str = LOCAL_USER_ID) -> list[dict[str, Any]]:
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                self._base_query() + " WHERE p.user_id = ?"
                " ORDER BY p.updated_at DESC, p.rowid DESC",
                (user_id,),
            ).fetchall()
        return [_partner(row) for row in rows]

    def get_partner(
        self, partner_id: str, user_id: str = LOCAL_USER_ID
    ) -> dict[str, Any] | None:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                self._base_query() + " WHERE p.id = ? AND p.user_id = ?",
                (partner_id, user_id),
            ).fetchone()
            if row is None:
                return None
            interactions = connection.execute(
                "SELECT id, partner_id, occurred_on, summary, created_at"
                " FROM partner_interactions WHERE partner_id = ? AND user_id = ?"
                " ORDER BY occurred_on DESC, rowid DESC",
                (partner_id, user_id),
            ).fetchall()
        result = _partner(row)
        result["interactions"] = [_interaction(item) for item in interactions]
        return result

    def create_partner(
        self,
        *,
        name: str,
        role: str,
        contact: str,
        status: str = "active",
        user_id: str = LOCAL_USER_ID,
    ) -> dict[str, Any]:
        partner_id = uuid4().hex
        timestamp = _now()
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO partners"
                " (id, user_id, name, role, contact, status, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    partner_id,
                    user_id,
                    _clean(name, "name", NAME_MAX),
                    _clean(role, "role", ROLE_MAX),
                    _clean(contact, "contact", CONTACT_MAX),
                    _clean_status(status),
                    timestamp,
                    timestamp,
                ),
            )
            connection.commit()
        return self.get_partner(partner_id, user_id)  # type: ignore[return-value]

    def update_partner(
        self,
        partner_id: str,
        *,
        name: str | None = None,
        role: str | None = None,
        contact: str | None = None,
        status: str | None = None,
        user_id: str = LOCAL_USER_ID,
    ) -> dict[str, Any]:
        current = self.get_partner(partner_id, user_id)
        if current is None:
            raise LookupError("That partner is not in your workspace.")
        if all(value is None for value in (name, role, contact, status)):
            raise ValueError("Send something to change.")

        with closing(connect(self.path)) as connection:
            connection.execute(
                "UPDATE partners SET name = ?, role = ?, contact = ?,"
                " status = ?, updated_at = ? WHERE id = ? AND user_id = ?",
                (
                    _clean(name, "name", NAME_MAX) if name is not None else current["name"],
                    _clean(role, "role", ROLE_MAX) if role is not None else current["role"],
                    _clean(contact, "contact", CONTACT_MAX)
                    if contact is not None
                    else current["contact"],
                    _clean_status(status) if status is not None else current["status"],
                    _now(),
                    partner_id,
                    user_id,
                ),
            )
            connection.commit()
        return self.get_partner(partner_id, user_id)  # type: ignore[return-value]

    def delete_partner(self, partner_id: str, user_id: str = LOCAL_USER_ID) -> bool:
        with closing(connect(self.path)) as connection:
            cursor = connection.execute(
                "DELETE FROM partners WHERE id = ? AND user_id = ?",
                (partner_id, user_id),
            )
            connection.commit()
        return cursor.rowcount > 0

    def add_interaction(
        self,
        partner_id: str,
        *,
        occurred_on: str,
        summary: str,
        user_id: str = LOCAL_USER_ID,
    ) -> dict[str, Any]:
        if self.get_partner(partner_id, user_id) is None:
            raise LookupError("That partner is not in your workspace.")

        interaction_id = uuid4().hex
        timestamp = _now()
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO partner_interactions"
                " (id, user_id, partner_id, occurred_on, summary, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (
                    interaction_id,
                    user_id,
                    partner_id,
                    _clean_date(occurred_on),
                    _clean(summary, "interaction summary", SUMMARY_MAX),
                    timestamp,
                ),
            )
            connection.execute(
                "UPDATE partners SET updated_at = ? WHERE id = ? AND user_id = ?",
                (timestamp, partner_id, user_id),
            )
            connection.commit()
            row = connection.execute(
                "SELECT id, partner_id, occurred_on, summary, created_at"
                " FROM partner_interactions WHERE id = ? AND user_id = ?",
                (interaction_id, user_id),
            ).fetchone()
        return _interaction(row)
