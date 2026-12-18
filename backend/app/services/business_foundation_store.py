"""Persistent data foundation for Nexus Business.

The store keeps companies, team members, calls, follow-ups, and payments in
Turso (or local SQLite for development) through the shared database layer.
Every row is scoped to an owner account. Existing legacy business/calls tables
and APIs are left separate.
"""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.db import connect, initialize

OWNER = "local-owner"

COMPANY_STATUSES = ("new", "interested", "call_booked", "sold", "lost")
WEBSITE_STATUSES = ("none", "old", "needs_work")
CALL_OUTCOMES = (
    "no_answer",
    "decision_maker_reached",
    "interested",
    "not_interested",
    "follow_up",
    "sold",
)
PAYMENT_STATUSES = ("expected", "invoiced", "paid")
QUOTE_STATUSES = ("new", "replied", "draft_started")
QUOTE_NOTIFICATION_STATUSES = ("pending", "sent", "failed")
QUOTE_REPLY_STATUSES = ("pending", "sent", "failed")
QUOTE_DRAFT_STATUSES = ("pending", "started", "failed")
PRICE_STATUSES = ("pending", "ready", "failed")
PRICE_CONFIDENCES = ("high", "medium", "low")
_EMAIL_PATTERN = re.compile(r"^[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+$")


class BusinessNotFound(LookupError):
    """A requested business record does not exist for this owner."""


class BusinessConflict(ValueError):
    """A business record would duplicate another record."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _text(value: Any, label: str, limit: int, *, required: bool = False, multiline: bool = False) -> str:
    raw = "" if value is None else str(value)
    raw = raw.replace("\x00", "")
    if multiline:
        cleaned = raw.replace("\r\n", "\n").replace("\r", "\n").strip()
    else:
        cleaned = " ".join(raw.split())
    if required and not cleaned:
        raise ValueError(f"{label} is required.")
    if len(cleaned) > limit:
        raise ValueError(f"{label} must be {limit} characters or fewer.")
    return cleaned


def _choice(value: Any, label: str, allowed: tuple[str, ...]) -> str:
    cleaned = "" if value is None else str(value).strip()
    if cleaned not in allowed:
        raise ValueError(f"{label} must be one of: {', '.join(allowed)}.")
    return cleaned


def _bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def _clean_called_at(value: Any) -> str:
    """Normalize a date and time to a sortable YYYY-MM-DDTHH:MM string."""
    if value is None or not str(value).strip():
        return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M")
    raw = str(value).strip().replace(" ", "T")
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError as exc:
        raise ValueError("Called date must be a valid date and time.") from exc
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed.strftime("%Y-%m-%dT%H:%M")


def _clean_date(value: Any, label: str, *, required: bool = False) -> str | None:
    if value is None or not str(value).strip():
        if required:
            raise ValueError(f"{label} is required.")
        return None
    raw = str(value).strip()[:10]
    try:
        return date.fromisoformat(raw).isoformat()
    except ValueError as exc:
        raise ValueError(f"{label} must use YYYY-MM-DD.") from exc


def _clean_month(value: Any) -> str:
    if value is None or not str(value).strip():
        return date.today().strftime("%Y-%m")
    raw = str(value).strip()
    if len(raw) != 7 or raw[4] != "-" or not (raw[:4] + raw[5:]).isdigit():
        raise ValueError("Month must use YYYY-MM.")
    year, month = int(raw[:4]), int(raw[5:])
    if month < 1 or month > 12 or year < 1900:
        raise ValueError("Month must use YYYY-MM.")
    return raw


def _previous_month(month: str) -> str:
    year, mon = int(month[:4]), int(month[5:])
    if mon == 1:
        return f"{year - 1:04d}-12"
    return f"{year:04d}-{mon - 1:02d}"


def _profile(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return {}
        try:
            parsed = json.loads(raw)
        except (TypeError, ValueError):
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _clean_profile(value: Any) -> str:
    if value is None:
        return "{}"
    if not isinstance(value, dict):
        raise ValueError("Research profile must be a JSON object.")
    encoded = json.dumps(value, ensure_ascii=True, separators=(",", ":"))
    if len(encoded) > 200_000:
        raise ValueError("Research profile is too large.")
    return encoded


def _checklist_from_row(row: Any) -> dict[str, bool]:
    return {
        "contacted": bool(row["check_contacted"]),
        "decision_maker_reached": bool(row["check_decision_maker"]),
        "interested": bool(row["check_interested"]),
        "price_discussed": bool(row["check_price_discussed"]),
        "follow_up_required": bool(row["check_follow_up_required"]),
        "sold": bool(row["check_sold"]),
    }


def _status_after_call(current: str, outcome: str, checklist: dict[str, bool]) -> str:
    """Move the pipeline forward with a call without regressing a sale."""
    if current == "sold":
        return "sold"
    if checklist.get("sold") or outcome == "sold":
        return "sold"
    if outcome == "not_interested":
        return "lost"
    if outcome in ("interested", "decision_maker_reached", "follow_up") and current in ("new", "lost"):
        return "interested"
    return current


class BusinessFoundationStore:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        initialize(self.path)

    # ------------------------------------------------------------------ team
    def list_team(self, user_id: str = OWNER, today: str | None = None) -> list[dict[str, Any]]:
        today_date = date.fromisoformat(_clean_date(today, "Today") or date.today().isoformat())
        with connect(self.path) as connection:
            rows = connection.execute(
                """
                SELECT t.*,
                       (SELECT COUNT(*)
                          FROM business_calls c
                          JOIN business_companies co
                            ON co.id = c.company_id AND co.user_id = c.user_id
                         WHERE c.user_id = t.user_id
                           AND c.id = (
                               SELECT c2.id FROM business_calls c2
                                WHERE c2.company_id = c.company_id AND c2.user_id = c.user_id
                                ORDER BY c2.called_at DESC, c2.created_at DESC, c2.rowid DESC
                                LIMIT 1
                           )
                           AND c.next_follow_up IS NOT NULL AND c.next_follow_up != ''
                           AND co.status NOT IN ('sold', 'lost')
                           AND c.caller_id = t.id
                       ) AS open_follow_up_count
                  FROM business_team t
                 WHERE t.user_id = ?
                 ORDER BY t.name COLLATE NOCASE ASC, t.created_at ASC
                """,
                (user_id,),
            ).fetchall()
            follow_ups = self.list_follow_ups(user_id, today_date.isoformat(), connection=connection)
        members: list[dict[str, Any]] = []
        for row in rows:
            member = dict(row)
            member["open_follow_ups"] = [
                {
                    "company_id": item["company_id"],
                    "company_name": item["company_name"],
                    "due_date": item["due_date"],
                    "overdue": item["overdue"],
                    "outcome": item["outcome"],
                }
                for item in follow_ups
                if item["caller_id"] == member["id"]
            ]
            member["open_follow_up_count"] = len(member["open_follow_ups"])
            members.append(member)
        return members

    def get_team_member(self, user_id: str, member_id: str, today: str | None = None) -> dict[str, Any]:
        members = self.list_team(user_id, today)
        for member in members:
            if member["id"] == str(member_id):
                return member
        raise BusinessNotFound("Team member not found.")

    def create_team_member(self, user_id: str, *, name: str, email: str = "") -> dict[str, Any]:
        clean_name = _text(name, "Name", 120, required=True)
        clean_email = _text(email, "Email", 200)
        if clean_email and ("@" not in clean_email or " " in clean_email or clean_email.startswith("@") or clean_email.endswith("@")):
            raise ValueError("Email must look like name@example.com.")
        member_id = __import__("uuid").uuid4().hex
        now = _now()
        with connect(self.path) as connection:
            duplicate = connection.execute(
                "SELECT id FROM business_team WHERE user_id = ? AND lower(name) = lower(?)",
                (user_id, clean_name),
            ).fetchone()
            if duplicate:
                raise BusinessConflict(f"{clean_name} is already on the team.")
            connection.execute(
                "INSERT INTO business_team (id, user_id, name, email, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                (member_id, user_id, clean_name, clean_email, now, now),
            )
            connection.commit()
        return self.get_team_member(user_id, member_id)

    def update_team_member(self, user_id: str, member_id: str, changes: dict[str, Any]) -> dict[str, Any]:
        current = self.get_team_member(user_id, member_id)
        updates: dict[str, Any] = {}
        if "name" in changes:
            updates["name"] = _text(changes["name"], "Name", 120, required=True)
        if "email" in changes:
            clean_email = _text(changes["email"], "Email", 200)
            if clean_email and ("@" not in clean_email or " " in clean_email or clean_email.startswith("@") or clean_email.endswith("@")):
                raise ValueError("Email must look like name@example.com.")
            updates["email"] = clean_email
        if not updates:
            return current
        with connect(self.path) as connection:
            duplicate = connection.execute(
                "SELECT id FROM business_team WHERE user_id = ? AND lower(name) = lower(?) AND id != ?",
                (user_id, updates.get("name", current["name"]), member_id),
            ).fetchone()
            if duplicate:
                raise BusinessConflict(f"{updates.get('name', current['name'])} is already on the team.")
            assignments = ", ".join(f"{column} = ?" for column in updates)
            connection.execute(
                f"UPDATE business_team SET {assignments}, updated_at = ? WHERE id = ? AND user_id = ?",
                (*updates.values(), _now(), member_id, user_id),
            )
            connection.commit()
        return self.get_team_member(user_id, member_id)

    def delete_team_member(self, user_id: str, member_id: str) -> None:
        with connect(self.path) as connection:
            existing = connection.execute(
                "SELECT id FROM business_team WHERE id = ? AND user_id = ?",
                (member_id, user_id),
            ).fetchone()
            if not existing:
                raise BusinessNotFound("Team member not found.")
            connection.execute(
                "UPDATE business_companies SET assigned_to = NULL WHERE user_id = ? AND assigned_to = ?",
                (user_id, member_id),
            )
            connection.execute(
                "UPDATE business_calls SET caller_id = NULL WHERE user_id = ? AND caller_id = ?",
                (user_id, member_id),
            )
            connection.execute(
                "DELETE FROM business_team WHERE id = ? AND user_id = ?",
                (member_id, user_id),
            )
            connection.commit()

    # -------------------------------------------------------------- companies
    def _company_select(self) -> str:
        return """
            SELECT co.*, t.name AS assigned_to_name,
                   (SELECT COUNT(*) FROM business_calls c
                     WHERE c.company_id = co.id AND c.user_id = co.user_id) AS call_count,
                   (SELECT MAX(c.called_at) FROM business_calls c
                     WHERE c.company_id = co.id AND c.user_id = co.user_id) AS last_called_at
              FROM business_companies co
              LEFT JOIN business_team t
                ON t.id = co.assigned_to AND t.user_id = co.user_id
        """

    def _company_from_row(self, row: Any, follow_ups: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        company = dict(row)
        company["research_profile"] = _profile(company.get("research_profile"))
        company["call_count"] = int(company.get("call_count") or 0)
        company["next_follow_up"] = None
        company["follow_up_overdue"] = False
        if follow_ups is not None:
            for item in follow_ups:
                if item["company_id"] == company["id"]:
                    company["next_follow_up"] = item["due_date"]
                    company["follow_up_overdue"] = item["overdue"]
                    break
        return company

    def list_companies(self, user_id: str = OWNER, *, today: str | None = None, limit: int = 500) -> list[dict[str, Any]]:
        today_date = date.fromisoformat(_clean_date(today, "Today") or date.today().isoformat())
        with connect(self.path) as connection:
            rows = connection.execute(
                self._company_select()
                + " WHERE co.user_id = ? ORDER BY co.last_touched_at DESC, co.created_at DESC, co.rowid DESC LIMIT ?",
                (user_id, max(1, min(int(limit), 1000))),
            ).fetchall()
            follow_ups = self.list_follow_ups(user_id, today_date.isoformat(), connection=connection)
        return [self._company_from_row(row, follow_ups) for row in rows]

    def get_company(self, user_id: str, company_id: str, *, today: str | None = None) -> dict[str, Any]:
        today_date = date.fromisoformat(_clean_date(today, "Today") or date.today().isoformat())
        with connect(self.path) as connection:
            row = connection.execute(
                self._company_select() + " WHERE co.user_id = ? AND co.id = ?",
                (user_id, str(company_id)),
            ).fetchone()
            if not row:
                raise BusinessNotFound("Company not found.")
            follow_ups = self.list_follow_ups(user_id, today_date.isoformat(), connection=connection)
        return self._company_from_row(row, follow_ups)

    def _clean_company_fields(self, data: dict[str, Any], *, partial: bool) -> dict[str, Any]:
        fields: dict[str, Any] = {}
        text_fields = {
            "company_name": ("Company name", 160, True, False),
            "location": ("Location", 200, False, False),
            "services": ("Services", 1000, False, True),
            "social_google": ("Google profile", 500, False, False),
            "social_instagram": ("Instagram", 500, False, False),
            "social_facebook": ("Facebook", 500, False, False),
            "phone": ("Phone", 80, False, False),
            "email": ("Email", 200, False, False),
            "source": ("Source", 160, False, False),
            "notes": ("Notes", 10_000, False, True),
        }
        for field, (label, limit, required, multiline) in text_fields.items():
            if field in data:
                fields[field] = _text(data[field], label, limit, required=required, multiline=multiline)
        if "website_status" in data:
            fields["website_status"] = _choice(data["website_status"], "Website status", WEBSITE_STATUSES)
        if "status" in data:
            fields["status"] = _choice(data["status"], "Status", COMPANY_STATUSES)
        if "research_profile" in data:
            fields["research_profile"] = _clean_profile(data["research_profile"])
        if "assigned_to" in data:
            member = _text(data["assigned_to"], "Assigned owner", 64) or None
            fields["assigned_to"] = member
        return fields

    def _ensure_team_member(self, connection: sqlite3.Connection, user_id: str, member_id: str | None) -> None:
        if not member_id:
            return
        exists = connection.execute(
            "SELECT id FROM business_team WHERE id = ? AND user_id = ?",
            (member_id, user_id),
        ).fetchone()
        if not exists:
            raise ValueError("Assigned owner must be a team member.")

    def create_company(self, user_id: str, data: dict[str, Any]) -> dict[str, Any]:
        fields = self._clean_company_fields(data, partial=False)
        if not fields.get("company_name"):
            raise ValueError("Company name is required.")
        fields.setdefault("location", "")
        fields.setdefault("services", "")
        fields.setdefault("website_status", "none")
        fields.setdefault("social_google", "")
        fields.setdefault("social_instagram", "")
        fields.setdefault("social_facebook", "")
        fields.setdefault("phone", "")
        fields.setdefault("email", "")
        fields.setdefault("source", "")
        fields.setdefault("status", "new")
        fields.setdefault("assigned_to", None)
        fields.setdefault("notes", "")
        fields.setdefault("research_profile", "{}")
        company_id = __import__("uuid").uuid4().hex
        now = _now()
        with connect(self.path) as connection:
            duplicate = connection.execute(
                "SELECT id FROM business_companies WHERE user_id = ? AND lower(company_name) = lower(?)",
                (user_id, fields["company_name"]),
            ).fetchone()
            if duplicate:
                raise BusinessConflict(f"{fields['company_name']} is already a company record.")
            self._ensure_team_member(connection, user_id, fields.get("assigned_to"))
            columns = ", ".join(["id", "user_id", *fields.keys(), "created_at", "last_touched_at"])
            placeholders = ", ".join(["?"] * (len(fields) + 4))
            connection.execute(
                f"INSERT INTO business_companies ({columns}) VALUES ({placeholders})",
                (company_id, user_id, *fields.values(), now, now),
            )
            connection.commit()
        return self.get_company(user_id, company_id)

    def update_company(self, user_id: str, company_id: str, changes: dict[str, Any]) -> dict[str, Any]:
        current = self.get_company(user_id, company_id)
        fields = self._clean_company_fields(changes, partial=True)
        if not fields:
            return current
        with connect(self.path) as connection:
            if "company_name" in fields and fields["company_name"].lower() != current["company_name"].lower():
                duplicate = connection.execute(
                    "SELECT id FROM business_companies WHERE user_id = ? AND lower(company_name) = lower(?) AND id != ?",
                    (user_id, fields["company_name"], company_id),
                ).fetchone()
                if duplicate:
                    raise BusinessConflict(f"{fields['company_name']} is already a company record.")
            if "assigned_to" in fields:
                self._ensure_team_member(connection, user_id, fields.get("assigned_to"))
            assignments = ", ".join(f"{column} = ?" for column in fields)
            connection.execute(
                f"UPDATE business_companies SET {assignments}, last_touched_at = ? WHERE id = ? AND user_id = ?",
                (*fields.values(), _now(), company_id, user_id),
            )
            connection.commit()
        return self.get_company(user_id, company_id)

    def delete_company(self, user_id: str, company_id: str) -> None:
        with connect(self.path) as connection:
            existing = connection.execute(
                "SELECT id FROM business_companies WHERE id = ? AND user_id = ?",
                (company_id, user_id),
            ).fetchone()
            if not existing:
                raise BusinessNotFound("Company not found.")
            connection.execute(
                "DELETE FROM business_calls WHERE company_id = ? AND user_id = ?",
                (company_id, user_id),
            )
            connection.execute(
                "DELETE FROM business_payments WHERE company_id = ? AND user_id = ?",
                (company_id, user_id),
            )
            connection.execute(
                "UPDATE business_quotes SET company_id = NULL WHERE company_id = ? AND user_id = ?",
                (company_id, user_id),
            )
            connection.execute(
                "DELETE FROM business_companies WHERE id = ? AND user_id = ?",
                (company_id, user_id),
            )
            connection.commit()

    # ------------------------------------------------------------------ calls
    def _call_select(self) -> str:
        return """
            SELECT c.*, co.company_name, co.status AS company_status,
                   COALESCE(t.name, c.caller_name) AS caller_display_name
              FROM business_calls c
              JOIN business_companies co
                ON co.id = c.company_id AND co.user_id = c.user_id
              LEFT JOIN business_team t
                ON t.id = c.caller_id AND t.user_id = c.user_id
        """

    def _call_from_row(self, row: Any) -> dict[str, Any]:
        call = dict(row)
        call["caller_name"] = call.get("caller_display_name") or call.get("caller_name") or ""
        call["checklist"] = _checklist_from_row(row)
        return call

    def list_calls(
        self,
        user_id: str = OWNER,
        *,
        company_id: str | None = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        query = self._call_select() + " WHERE c.user_id = ?"
        params: list[Any] = [user_id]
        if company_id:
            query += " AND c.company_id = ?"
            params.append(str(company_id))
        query += " ORDER BY c.called_at DESC, c.created_at DESC, c.rowid DESC LIMIT ?"
        params.append(max(1, min(int(limit), 500)))
        with connect(self.path) as connection:
            rows = connection.execute(query, tuple(params)).fetchall()
        return [self._call_from_row(row) for row in rows]

    def get_call(self, user_id: str, call_id: str) -> dict[str, Any]:
        with connect(self.path) as connection:
            row = connection.execute(
                self._call_select() + " WHERE c.user_id = ? AND c.id = ?",
                (user_id, str(call_id)),
            ).fetchone()
        if not row:
            raise BusinessNotFound("Call not found.")
        return self._call_from_row(row)

    def create_call(self, user_id: str, data: dict[str, Any]) -> dict[str, Any]:
        company_id = _text(data.get("company_id"), "Company", 64, required=True)
        outcome = _choice(data.get("outcome"), "Outcome", CALL_OUTCOMES)
        called_at = _clean_called_at(data.get("called_at"))
        next_follow_up = _clean_date(data.get("next_follow_up"), "Next follow-up date")
        notes = _text(data.get("notes"), "Notes", 4000, multiline=True)
        checklist_in = data.get("checklist") or {}
        if not isinstance(checklist_in, dict):
            checklist_in = {}
        checklist = {
            key: _bool(checklist_in.get(key, False))
            for key in (
                "contacted",
                "decision_maker_reached",
                "interested",
                "price_discussed",
                "follow_up_required",
                "sold",
            )
        }
        if checklist["sold"] or outcome == "sold":
            checklist["sold"] = True
            checklist["contacted"] = True
            checklist["decision_maker_reached"] = checklist["decision_maker_reached"] or True
            next_follow_up = None
        if outcome == "no_answer" and not checklist_in:
            checklist["contacted"] = True
        if outcome == "decision_maker_reached" and not checklist_in:
            checklist["contacted"] = True
            checklist["decision_maker_reached"] = True
        if outcome == "interested" and not checklist_in:
            checklist["contacted"] = True
            checklist["decision_maker_reached"] = True
            checklist["interested"] = True
        if outcome == "follow_up" and not checklist_in:
            checklist["contacted"] = True
            checklist["follow_up_required"] = True
        needs_follow_up_date = (
            not checklist["sold"]
            and (outcome == "follow_up" or checklist["follow_up_required"])
        )
        if needs_follow_up_date and not next_follow_up:
            raise ValueError("Add a next follow-up date when the call needs a follow-up.")

        caller_raw = _text(data.get("caller_id"), "Caller", 64)
        caller_name_input = _text(data.get("caller_name"), "Caller name", 120)
        call_id = __import__("uuid").uuid4().hex
        now = _now()
        with connect(self.path) as connection:
            company = connection.execute(
                "SELECT * FROM business_companies WHERE id = ? AND user_id = ?",
                (company_id, user_id),
            ).fetchone()
            if not company:
                raise BusinessNotFound("Company not found.")
            caller_id: str | None = None
            caller_name = caller_name_input
            if caller_raw:
                member = connection.execute(
                    "SELECT id, name FROM business_team WHERE id = ? AND user_id = ?",
                    (caller_raw, user_id),
                ).fetchone()
                if member:
                    caller_id = member["id"]
                    caller_name = member["name"]
                elif caller_name_input:
                    caller_id = None
                else:
                    raise ValueError("Caller must be a team member.")
            if not caller_name:
                # If no caller is picked, attribute the call to the assigned owner when possible.
                assigned = company["assigned_to"]
                if assigned:
                    member = connection.execute(
                        "SELECT id, name FROM business_team WHERE id = ? AND user_id = ?",
                        (assigned, user_id),
                    ).fetchone()
                    if member:
                        caller_id = member["id"]
                        caller_name = member["name"]
                if not caller_name:
                    caller_name = "Unassigned"

            new_status = _status_after_call(company["status"], outcome, checklist)
            connection.execute(
                """
                INSERT INTO business_calls (
                    id, user_id, company_id, caller_id, caller_name, called_at,
                    outcome, notes, next_follow_up,
                    check_contacted, check_decision_maker, check_interested,
                    check_price_discussed, check_follow_up_required, check_sold,
                    created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    call_id,
                    user_id,
                    company_id,
                    caller_id,
                    caller_name,
                    called_at,
                    outcome,
                    notes,
                    next_follow_up,
                    int(checklist["contacted"]),
                    int(checklist["decision_maker_reached"]),
                    int(checklist["interested"]),
                    int(checklist["price_discussed"]),
                    int(checklist["follow_up_required"]),
                    int(checklist["sold"]),
                    now,
                ),
            )
            connection.execute(
                "UPDATE business_companies SET status = ?, last_touched_at = ? WHERE id = ? AND user_id = ?",
                (new_status, now, company_id, user_id),
            )
            connection.commit()
        return self.get_call(user_id, call_id)

    def delete_call(self, user_id: str, call_id: str) -> None:
        with connect(self.path) as connection:
            existing = connection.execute(
                "SELECT id, company_id FROM business_calls WHERE id = ? AND user_id = ?",
                (call_id, user_id),
            ).fetchone()
            if not existing:
                raise BusinessNotFound("Call not found.")
            connection.execute("DELETE FROM business_calls WHERE id = ? AND user_id = ?", (call_id, user_id))
            connection.execute(
                "UPDATE business_companies SET last_touched_at = ? WHERE id = ? AND user_id = ?",
                (_now(), existing["company_id"], user_id),
            )
            connection.commit()

    # ------------------------------------------------------------- follow-ups
    def mark_follow_up_handled(self, user_id: str, call_id: str) -> bool:
        """Clear a due follow-up after real email activity handled it."""
        now = _now()
        with connect(self.path) as connection:
            row = connection.execute(
                "SELECT company_id, next_follow_up FROM business_calls"
                " WHERE id = ? AND user_id = ?",
                (str(call_id), user_id),
            ).fetchone()
            if not row or not str(row["next_follow_up"] or "").strip():
                return False
            cursor = connection.execute(
                "UPDATE business_calls SET next_follow_up = NULL,"
                " check_follow_up_required = 0"
                " WHERE id = ? AND user_id = ?",
                (str(call_id), user_id),
            )
            if cursor.rowcount:
                connection.execute(
                    "UPDATE business_companies SET last_touched_at = ?"
                    " WHERE id = ? AND user_id = ?",
                    (now, row["company_id"], user_id),
                )
            connection.commit()
        return bool(cursor.rowcount)

    def list_follow_ups(
        self,
        user_id: str = OWNER,
        today: str | None = None,
        *,
        connection: sqlite3.Connection | None = None,
    ) -> list[dict[str, Any]]:
        today_date = date.fromisoformat(_clean_date(today, "Today") or date.today().isoformat())
        follow_up_sql = """
            SELECT c.id AS call_id, c.company_id, c.outcome,
                   c.called_at AS called_at,
                   c.next_follow_up AS due_date,
                   c.caller_id AS call_caller_id,
                   COALESCE(tc.name, c.caller_name) AS call_caller_name,
                   co.company_name, co.status AS company_status
              FROM business_calls c
              JOIN business_companies co
                ON co.id = c.company_id AND co.user_id = c.user_id
              LEFT JOIN business_team tc
                ON tc.id = c.caller_id AND tc.user_id = c.user_id
             WHERE c.user_id = ?
               AND c.id = (
                   SELECT c2.id FROM business_calls c2
                    WHERE c2.company_id = c.company_id AND c2.user_id = c.user_id
                    ORDER BY c2.called_at DESC, c2.created_at DESC, c2.rowid DESC
                    LIMIT 1
               )
               AND c.next_follow_up IS NOT NULL AND c.next_follow_up != ''
               AND co.status NOT IN ('sold', 'lost')
             ORDER BY c.next_follow_up ASC, co.company_name COLLATE NOCASE ASC
        """
        if connection is None:
            with connect(self.path) as owned:
                rows = owned.execute(follow_up_sql, (user_id,)).fetchall()
        else:
            rows = connection.execute(follow_up_sql, (user_id,)).fetchall()
        items: list[dict[str, Any]] = []
        for row in rows:
            due_raw = row["due_date"]
            try:
                due_date = date.fromisoformat(str(due_raw)[:10])
            except ValueError:
                continue
            overdue = due_date < today_date
            caller_id = row["call_caller_id"]
            caller_name = row["call_caller_name"] or "Unassigned"
            items.append(
                {
                    "call_id": row["call_id"],
                    "company_id": row["company_id"],
                    "company_name": row["company_name"],
                    "company_status": row["company_status"],
                    "caller_id": caller_id,
                    "caller_name": caller_name,
                    "last_caller_name": caller_name,
                    "outcome": row["outcome"],
                    "called_at": row["called_at"],
                    "due_date": due_date.isoformat(),
                    "overdue": overdue,
                    "days_overdue": max(0, (today_date - due_date).days),
                }
            )
        return items

    # --------------------------------------------------------------- payments
    def _clean_payment_fields(self, data: dict[str, Any], *, partial: bool) -> dict[str, Any]:
        fields: dict[str, Any] = {}
        if "company_id" in data or not partial:
            fields["company_id"] = _text(data.get("company_id"), "Company", 64, required=True)
        if "project_name" in data or not partial:
            fields["project_name"] = _text(data.get("project_name"), "Project", 200, required=True)
        if "amount_cents" in data or not partial:
            amount = data.get("amount_cents")
            if isinstance(amount, bool) or not isinstance(amount, int):
                raise ValueError("Amount must be a whole number of cents.")
            if amount < 0 or amount > 10**12:
                raise ValueError("Amount must be zero or more.")
            fields["amount_cents"] = amount
        if "status" in data or not partial:
            fields["status"] = _choice(data.get("status", "expected"), "Payment status", PAYMENT_STATUSES)
        if "payment_date" in data or not partial:
            fields["payment_date"] = _clean_date(data.get("payment_date"), "Payment date", required=True)
        if "note" in data:
            fields["note"] = _text(data.get("note"), "Note", 2000, multiline=True)
        return fields

    def _payment_select(self) -> str:
        return """
            SELECT p.*, co.company_name
              FROM business_payments p
              JOIN business_companies co
                ON co.id = p.company_id AND co.user_id = p.user_id
        """

    def list_payments(
        self,
        user_id: str = OWNER,
        *,
        company_id: str | None = None,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        query = self._payment_select() + " WHERE p.user_id = ?"
        params: list[Any] = [user_id]
        if company_id:
            query += " AND p.company_id = ?"
            params.append(str(company_id))
        if status:
            query += " AND p.status = ?"
            params.append(_choice(status, "Payment status", PAYMENT_STATUSES))
        query += " ORDER BY p.payment_date DESC, p.created_at DESC, p.rowid DESC"
        with connect(self.path) as connection:
            rows = connection.execute(query, tuple(params)).fetchall()
        return [dict(row) for row in rows]

    def get_payment(self, user_id: str, payment_id: str) -> dict[str, Any]:
        with connect(self.path) as connection:
            row = connection.execute(
                self._payment_select() + " WHERE p.user_id = ? AND p.id = ?",
                (user_id, str(payment_id)),
            ).fetchone()
        if not row:
            raise BusinessNotFound("Payment not found.")
        return dict(row)

    def create_payment(self, user_id: str, data: dict[str, Any]) -> dict[str, Any]:
        fields = self._clean_payment_fields(data, partial=False)
        payment_id = __import__("uuid").uuid4().hex
        now = _now()
        with connect(self.path) as connection:
            company = connection.execute(
                "SELECT id FROM business_companies WHERE id = ? AND user_id = ?",
                (fields["company_id"], user_id),
            ).fetchone()
            if not company:
                raise BusinessNotFound("Company not found.")
            fields.setdefault("note", "")
            columns = ", ".join(["id", "user_id", *fields.keys(), "created_at", "updated_at"])
            placeholders = ", ".join(["?"] * (len(fields) + 4))
            connection.execute(
                f"INSERT INTO business_payments ({columns}) VALUES ({placeholders})",
                (payment_id, user_id, *fields.values(), now, now),
            )
            connection.execute(
                "UPDATE business_companies SET last_touched_at = ? WHERE id = ? AND user_id = ?",
                (now, fields["company_id"], user_id),
            )
            connection.commit()
        return self.get_payment(user_id, payment_id)

    def update_payment(self, user_id: str, payment_id: str, changes: dict[str, Any]) -> dict[str, Any]:
        current = self.get_payment(user_id, payment_id)
        fields = self._clean_payment_fields(changes, partial=True)
        if not fields:
            return current
        now = _now()
        with connect(self.path) as connection:
            if "company_id" in fields:
                company = connection.execute(
                    "SELECT id FROM business_companies WHERE id = ? AND user_id = ?",
                    (fields["company_id"], user_id),
                ).fetchone()
                if not company:
                    raise BusinessNotFound("Company not found.")
            assignments = ", ".join(f"{column} = ?" for column in fields)
            connection.execute(
                f"UPDATE business_payments SET {assignments}, updated_at = ? WHERE id = ? AND user_id = ?",
                (*fields.values(), now, payment_id, user_id),
            )
            connection.execute(
                "UPDATE business_companies SET last_touched_at = ? WHERE id = ? AND user_id = ?",
                (now, fields.get("company_id", current["company_id"]), user_id),
            )
            connection.commit()
        return self.get_payment(user_id, payment_id)

    def delete_payment(self, user_id: str, payment_id: str) -> None:
        with connect(self.path) as connection:
            existing = connection.execute(
                "SELECT id, company_id FROM business_payments WHERE id = ? AND user_id = ?",
                (payment_id, user_id),
            ).fetchone()
            if not existing:
                raise BusinessNotFound("Payment not found.")
            connection.execute("DELETE FROM business_payments WHERE id = ? AND user_id = ?", (payment_id, user_id))
            connection.execute(
                "UPDATE business_companies SET last_touched_at = ? WHERE id = ? AND user_id = ?",
                (_now(), existing["company_id"], user_id),
            )
            connection.commit()

    # ----------------------------------------------------------------- quotes
    def _clean_quote_fields(self, data: dict[str, Any]) -> dict[str, str]:
        name = _text(data.get("name"), "Name", 120, required=True)
        email = _text(data.get("email"), "Email", 254, required=True).lower()
        if not _EMAIL_PATTERN.match(email):
            raise ValueError("Enter a valid email address.")
        business_name = _text(data.get("business_name"), "Business name", 160, required=True)
        need = _text(data.get("need"), "What you need", 4000, required=True, multiline=True)
        budget = _text(data.get("budget"), "Budget range", 120)
        phone = _text(data.get("phone"), "Phone", 80)
        return {
            "name": name,
            "email": email,
            "business_name": business_name,
            "need": need,
            "budget": budget,
            "phone": phone,
        }

    def _quote_select(self) -> str:
        return """
            SELECT q.*, COALESCE(co.company_name, q.business_name) AS company_name,
                   COALESCE(bs.draft, 0) AS built_site_draft
              FROM business_quotes q
              LEFT JOIN business_companies co
                ON co.id = q.company_id AND co.user_id = q.user_id
              LEFT JOIN built_sites bs
                ON bs.id = q.built_site_id AND bs.user_id = q.user_id
        """

    def _quote_from_row(self, row: Any) -> dict[str, Any]:
        quote = dict(row)
        quote["built_site_draft"] = bool(quote.get("built_site_draft"))
        try:
            activity = json.loads(str(quote.get("activity_json") or "[]"))
        except (TypeError, ValueError):
            activity = []
        quote["activity"] = (
            [item for item in activity if isinstance(item, dict)]
            if isinstance(activity, list)
            else []
        )
        quote.pop("activity_json", None)
        try:
            reasons = json.loads(str(quote.pop("price_reasons_json", "[]") or "[]"))
        except (TypeError, ValueError):
            reasons = []
        quote["price_reasons"] = (
            [str(item) for item in reasons if str(item).strip()]
            if isinstance(reasons, list)
            else []
        )
        try:
            scope = json.loads(str(quote.pop("price_scope_json", "{}") or "{}"))
        except (TypeError, ValueError):
            scope = {}
        quote["price_scope"] = scope if isinstance(scope, dict) else {}
        quote.setdefault("source", "tzhhmsites quote form")
        quote.setdefault("price_status", "pending")
        quote.setdefault("price_currency", "CAD")
        quote.setdefault("price_confidence", "")
        quote.setdefault("price_confidence_note", "")
        quote.setdefault("price_error", "")
        quote.setdefault("price_source", "")
        quote.setdefault("accepted_price_note", "")
        return quote

    def find_quote_by_source_ref(self, user_id: str, source_ref: str) -> dict[str, Any] | None:
        ref = _text(source_ref, "Source ref", 200)
        if not ref:
            return None
        with connect(self.path) as connection:
            row = connection.execute(
                self._quote_select()
                + " WHERE q.user_id = ? AND q.source_ref = ? ORDER BY q.created_at ASC LIMIT 1",
                (user_id, ref),
            ).fetchone()
        return self._quote_from_row(row) if row else None

    def create_quote(self, user_id: str, data: dict[str, Any]) -> dict[str, Any]:
        fields = self._clean_quote_fields(data)
        source = _text(data.get("source") or "tzhhmsites quote form", "Source", 160)
        source_ref = _text(data.get("source_ref") or "", "Source ref", 200)
        quote_id = uuid4().hex
        now = _now()
        with connect(self.path) as connection:
            company = connection.execute(
                "SELECT id, email, phone, services FROM business_companies"
                " WHERE user_id = ? AND lower(company_name) = lower(?)",
                (user_id, fields["business_name"]),
            ).fetchone()
            if company:
                company_id = str(company["id"])
                updates = ["last_touched_at = ?"]
                params: list[Any] = [now]
                if not str(company["email"] or "").strip() and fields["email"]:
                    updates.append("email = ?")
                    params.append(fields["email"])
                if not str(company["phone"] or "").strip() and fields["phone"]:
                    updates.append("phone = ?")
                    params.append(fields["phone"])
                if not str(company["services"] or "").strip():
                    updates.append("services = ?")
                    params.append(fields["need"][:1000])
                params.extend([company_id, user_id])
                connection.execute(
                    f"UPDATE business_companies SET {', '.join(updates)}"
                    " WHERE id = ? AND user_id = ?",
                    tuple(params),
                )
            else:
                company_id = uuid4().hex
                connection.execute(
                    "INSERT INTO business_companies"
                    " (id, user_id, company_name, location, services, website_status,"
                    "  social_google, social_instagram, social_facebook, phone, email,"
                    "  source, status, assigned_to, notes, research_profile,"
                    "  created_at, last_touched_at)"
                    " VALUES (?, ?, ?, '', ?, 'none', '', '', '', ?, ?,"
                    "  'tzhhmsites quote form', 'new', NULL, ?, '{}', ?, ?)",
                    (
                        company_id,
                        user_id,
                        fields["business_name"],
                        fields["need"][:1000],
                        fields["phone"],
                        fields["email"],
                        f"Quote request: {fields['need']}"[:10_000],
                        now,
                        now,
                    ),
                )
            connection.execute(
                "INSERT INTO business_quotes"
                " (id, user_id, company_id, name, email, business_name, need, budget,"
                "  phone, status, source, source_ref, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'new', ?, ?, ?, ?)",
                (
                    quote_id,
                    user_id,
                    company_id,
                    fields["name"],
                    fields["email"],
                    fields["business_name"],
                    fields["need"],
                    fields["budget"],
                    fields["phone"],
                    source,
                    source_ref,
                    now,
                    now,
                ),
            )
            connection.commit()
        return self.get_quote(user_id, quote_id)

    def list_quotes(self, user_id: str = OWNER, *, limit: int = 100) -> list[dict[str, Any]]:
        with connect(self.path) as connection:
            rows = connection.execute(
                self._quote_select()
                + " WHERE q.user_id = ? ORDER BY q.created_at DESC, q.rowid DESC LIMIT ?",
                (user_id, max(1, min(int(limit), 500))),
            ).fetchall()
        return [self._quote_from_row(row) for row in rows]

    def get_quote(self, user_id: str, quote_id: str) -> dict[str, Any]:
        with connect(self.path) as connection:
            row = connection.execute(
                self._quote_select() + " WHERE q.user_id = ? AND q.id = ?",
                (user_id, str(quote_id)),
            ).fetchone()
        if not row:
            raise BusinessNotFound("Quote not found.")
        return self._quote_from_row(row)

    def add_quote_activity(
        self,
        user_id: str,
        quote_id: str,
        action: str,
        detail: str,
        *,
        status: str = "ok",
        at: str | None = None,
    ) -> dict[str, Any]:
        with connect(self.path) as connection:
            row = connection.execute(
                "SELECT activity_json FROM business_quotes WHERE id = ? AND user_id = ?",
                (str(quote_id), user_id),
            ).fetchone()
            if not row:
                raise BusinessNotFound("Quote not found.")
            try:
                activity = json.loads(str(row["activity_json"] or "[]"))
            except (TypeError, ValueError):
                activity = []
            if not isinstance(activity, list):
                activity = []
            entry = {
                "at": at or _now(),
                "action": _text(action, "Activity action", 160, required=True),
                "detail": _text(detail, "Activity detail", 1000, multiline=True),
                "status": status if status in ("ok", "failed", "info") else "ok",
            }
            activity.append(entry)
            connection.execute(
                "UPDATE business_quotes SET activity_json = ?, updated_at = ?"
                " WHERE id = ? AND user_id = ?",
                (
                    json.dumps(activity[-60:], ensure_ascii=True, separators=(",", ":")),
                    _now(),
                    str(quote_id),
                    user_id,
                ),
            )
            connection.commit()
        return self.get_quote(user_id, quote_id)

    def update_quote_notification(
        self,
        user_id: str,
        quote_id: str,
        *,
        status: str,
        error: str = "",
        message_id: str = "",
    ) -> dict[str, Any]:
        cleaned = _choice(status, "Notification status", QUOTE_NOTIFICATION_STATUSES)
        with connect(self.path) as connection:
            cursor = connection.execute(
                "UPDATE business_quotes SET notification_status = ?,"
                " notification_error = ?, notification_message_id = ?, updated_at = ?"
                " WHERE id = ? AND user_id = ?",
                (
                    cleaned,
                    _text(error, "Notification error", 1000, multiline=True),
                    _text(message_id, "Notification message id", 200),
                    _now(),
                    str(quote_id),
                    user_id,
                ),
            )
            if cursor.rowcount == 0:
                raise BusinessNotFound("Quote not found.")
            connection.commit()
        return self.get_quote(user_id, quote_id)

    def update_quote_reply(
        self,
        user_id: str,
        quote_id: str,
        *,
        status: str,
        body: str = "",
        message_id: str = "",
        error: str = "",
    ) -> dict[str, Any]:
        cleaned = _choice(status, "Reply status", QUOTE_REPLY_STATUSES)
        with connect(self.path) as connection:
            cursor = connection.execute(
                "UPDATE business_quotes SET reply_status = ?, reply_error = ?,"
                " reply_body = ?, reply_message_id = ?,"
                " status = CASE WHEN ? = 'sent' AND status = 'new' THEN 'replied' ELSE status END,"
                " updated_at = ? WHERE id = ? AND user_id = ?",
                (
                    cleaned,
                    _text(error, "Reply error", 1000, multiline=True),
                    _text(body, "Reply body", 8000, multiline=True),
                    _text(message_id, "Reply message id", 200),
                    cleaned,
                    _now(),
                    str(quote_id),
                    user_id,
                ),
            )
            if cursor.rowcount == 0:
                raise BusinessNotFound("Quote not found.")
            connection.commit()
        return self.get_quote(user_id, quote_id)

    def update_quote_price_suggestion(
        self,
        user_id: str,
        quote_id: str,
        *,
        status: str,
        recommended_cents: int | None = None,
        low_cents: int | None = None,
        high_cents: int | None = None,
        currency: str = "CAD",
        reasons: list[str] | None = None,
        confidence: str = "",
        confidence_note: str = "",
        scope: dict[str, Any] | None = None,
        error: str = "",
        source: str = "",
        suggested_at: str | None = None,
    ) -> dict[str, Any]:
        cleaned = _choice(status, "Price status", PRICE_STATUSES)
        clean_reasons = [
            _text(item, "Price reason", 240)
            for item in (reasons or [])
            if str(item or "").strip()
        ][:5]
        confidence_value = confidence if confidence in PRICE_CONFIDENCES else ""
        with connect(self.path) as connection:
            cursor = connection.execute(
                "UPDATE business_quotes SET price_status = ?,"
                " price_recommended_cents = ?,"
                " price_low_cents = ?,"
                " price_high_cents = ?,"
                " price_currency = ?,"
                " price_reasons_json = ?,"
                " price_confidence = ?,"
                " price_confidence_note = ?,"
                " price_scope_json = ?,"
                " price_error = ?,"
                " price_source = ?,"
                " price_suggested_at = ?,"
                " updated_at = ? WHERE id = ? AND user_id = ?",
                (
                    cleaned,
                    int(recommended_cents) if recommended_cents is not None else None,
                    int(low_cents) if low_cents is not None else None,
                    int(high_cents) if high_cents is not None else None,
                    _text(currency or "CAD", "Currency", 8),
                    json.dumps(clean_reasons, ensure_ascii=True, separators=(",", ":")),
                    confidence_value,
                    _text(confidence_note, "Confidence note", 400, multiline=True),
                    json.dumps(scope or {}, ensure_ascii=True, separators=(",", ":")),
                    _text(error, "Price error", 1000, multiline=True),
                    _text(source, "Price source", 200),
                    suggested_at or _now(),
                    _now(),
                    str(quote_id),
                    user_id,
                ),
            )
            if cursor.rowcount == 0:
                raise BusinessNotFound("Quote not found.")
            connection.commit()
        return self.get_quote(user_id, quote_id)

    def accept_quote_price(
        self,
        user_id: str,
        quote_id: str,
        *,
        amount_cents: int,
        note: str = "",
    ) -> dict[str, Any]:
        """Save the owner's accepted price on the quote and its company."""
        try:
            cents = int(amount_cents)
        except (TypeError, ValueError) as exc:
            raise ValueError("Price must be a whole number of cents.") from exc
        if cents < 0 or cents > 10**12:
            raise ValueError("Price must be zero or more.")
        clean_note = _text(note, "Price note", 2000, multiline=True)
        now = _now()
        with connect(self.path) as connection:
            row = connection.execute(
                "SELECT id, company_id FROM business_quotes WHERE id = ? AND user_id = ?",
                (str(quote_id), user_id),
            ).fetchone()
            if not row:
                raise BusinessNotFound("Quote not found.")
            connection.execute(
                "UPDATE business_quotes SET accepted_price_cents = ?,"
                " accepted_price_note = ?, accepted_price_at = ?, updated_at = ?"
                " WHERE id = ? AND user_id = ?",
                (cents, clean_note, now, now, str(quote_id), user_id),
            )
            if row["company_id"]:
                connection.execute(
                    "UPDATE business_companies SET accepted_price_cents = ?,"
                    " accepted_price_note = ?, accepted_price_currency = 'CAD',"
                    " accepted_price_at = ?, last_touched_at = ?"
                    " WHERE id = ? AND user_id = ?",
                    (cents, clean_note, now, now, str(row["company_id"]), user_id),
                )
            connection.commit()
        self.add_quote_activity(
            user_id,
            quote_id,
            "Accepted quote price",
            f"${cents // 100:,} CAD" + (f". Note: {clean_note}" if clean_note else "."),
            status="ok",
        )
        return self.get_quote(user_id, quote_id)

    def update_quote_draft(
        self,
        user_id: str,
        quote_id: str,
        *,
        status: str,
        built_site_id: str | None = None,
        error: str = "",
    ) -> dict[str, Any]:
        cleaned = _choice(status, "Draft status", QUOTE_DRAFT_STATUSES)
        with connect(self.path) as connection:
            cursor = connection.execute(
                "UPDATE business_quotes SET draft_status = ?, draft_error = ?,"
                " built_site_id = COALESCE(?, built_site_id),"
                " status = CASE WHEN ? = 'started' THEN 'draft_started' ELSE status END,"
                " updated_at = ? WHERE id = ? AND user_id = ?",
                (
                    cleaned,
                    _text(error, "Draft error", 1000, multiline=True),
                    _text(built_site_id, "Built site id", 64) or None,
                    cleaned,
                    _now(),
                    str(quote_id),
                    user_id,
                ),
            )
            if cursor.rowcount == 0:
                raise BusinessNotFound("Quote not found.")
            connection.commit()
        return self.get_quote(user_id, quote_id)

    # ---------------------------------------------------------------- revenue
    def revenue_summary(self, user_id: str = OWNER, month: str | None = None) -> dict[str, Any]:
        month = _clean_month(month)
        last_month = _previous_month(month)
        with connect(self.path) as connection:
            row = connection.execute(
                """
                SELECT
                    COALESCE(SUM(CASE WHEN status = 'paid' AND substr(payment_date, 1, 7) = ? THEN amount_cents ELSE 0 END), 0) AS this_month_cents,
                    COALESCE(SUM(CASE WHEN status = 'paid' AND substr(payment_date, 1, 7) = ? THEN amount_cents ELSE 0 END), 0) AS last_month_cents,
                    COALESCE(SUM(CASE WHEN status IN ('expected', 'invoiced') THEN amount_cents ELSE 0 END), 0) AS unpaid_cents,
                    COALESCE(SUM(CASE WHEN status = 'expected' THEN amount_cents ELSE 0 END), 0) AS expected_cents,
                    COALESCE(SUM(CASE WHEN status = 'invoiced' THEN amount_cents ELSE 0 END), 0) AS invoiced_cents
                  FROM business_payments
                 WHERE user_id = ?
                """,
                (month, last_month, user_id),
            ).fetchone()
        return {
            "month": month,
            "last_month": last_month,
            "this_month_cents": int(row["this_month_cents"] or 0),
            "last_month_cents": int(row["last_month_cents"] or 0),
            "unpaid_cents": int(row["unpaid_cents"] or 0),
            "expected_cents": int(row["expected_cents"] or 0),
            "invoiced_cents": int(row["invoiced_cents"] or 0),
        }

    def dashboard(self, user_id: str = OWNER, today: str | None = None) -> dict[str, Any]:
        today = _clean_date(today, "Today") or date.today().isoformat()
        month = today[:7]
        with connect(self.path) as connection:
            pipeline_rows = connection.execute(
                "SELECT status, COUNT(*) AS total FROM business_companies WHERE user_id = ? GROUP BY status",
                (user_id,),
            ).fetchall()
            lead_rows = connection.execute(
                """
                SELECT co.id, co.company_name, co.location, co.status,
                       co.assigned_to, co.created_at, co.last_touched_at,
                       t.name AS assigned_to_name
                  FROM business_companies co
                  LEFT JOIN business_team t
                    ON t.id = co.assigned_to AND t.user_id = co.user_id
                 WHERE co.user_id = ? AND co.status = 'new'
                   AND NOT EXISTS (
                       SELECT 1 FROM business_calls c
                        WHERE c.company_id = co.id AND c.user_id = co.user_id
                   )
                 ORDER BY co.created_at ASC, co.rowid ASC
                """,
                (user_id,),
            ).fetchall()
        pipeline = {status: 0 for status in COMPANY_STATUSES}
        total = 0
        for row in pipeline_rows:
            if row["status"] in pipeline:
                pipeline[row["status"]] = int(row["total"] or 0)
                total += int(row["total"] or 0)
        pipeline["total"] = total

        follow_ups = self.list_follow_ups(user_id, today)
        due_follow_ups = [item for item in follow_ups if item["due_date"] <= today]
        overdue_count = sum(1 for item in due_follow_ups if item["overdue"])

        unpaid_payments = self.list_payments(user_id)
        unpaid_payments = [item for item in unpaid_payments if item["status"] in ("expected", "invoiced")]
        unpaid_payments.sort(key=lambda item: (item["payment_date"], item["created_at"]))

        new_leads = [dict(row) for row in lead_rows]
        team = self.list_team(user_id, today)
        return {
            "today": today,
            "month": month,
            "due_follow_ups": due_follow_ups,
            "overdue_follow_up_count": overdue_count,
            "new_leads_no_call": new_leads,
            "unpaid_payments": unpaid_payments,
            "pipeline": pipeline,
            "revenue": self.revenue_summary(user_id, month),
            "team": team,
        }
