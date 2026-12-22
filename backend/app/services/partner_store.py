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
from app.services.undo_store import (
    partner_snapshot,
    record_undo as write_undo,
)

STATUSES = ("active", "paused", "ended")
STAGES = ("", "interested", "customer")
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
    keys = set(row.keys()) if hasattr(row, "keys") else set()
    def opt(name: str, default: Any = None) -> Any:
        return row[name] if name in keys else default
    return {
        "id": row["id"],
        "name": row["name"],
        "role": row["role"],
        "contact": row["contact"],
        "status": row["status"],
        "stage": opt("stage", "") or "",
        "email": opt("email", "") or "",
        "city": opt("city", "") or "",
        "lead_id": opt("lead_id"),
        "last_contact_at": opt("last_contact_at"),
        "sent_summary": opt("sent_summary", "") or "",
        "built_site_id": opt("built_site_id"),
        "built_site_url": opt("built_site_url", "") or "",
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
        stage: str = "",
        email: str = "",
        city: str = "",
        company_id: str | None = None,
        lead_id: str | None = None,
        last_contact_at: str | None = None,
        sent_summary: str = "",
        built_site_id: str | None = None,
        built_site_url: str = "",
        user_id: str = LOCAL_USER_ID,
    ) -> dict[str, Any]:
        partner_id = uuid4().hex
        timestamp = _now()
        cleaned_stage = (stage or "").strip().lower()
        if cleaned_stage not in STAGES:
            raise ValueError("Partner stage must be interested or customer.")
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO partners"
                " (id, user_id, name, role, contact, status, stage, email, city,"
                "  company_id, lead_id, last_contact_at, sent_summary,"
                "  built_site_id, built_site_url, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    partner_id,
                    user_id,
                    _clean(name, "name", NAME_MAX),
                    _clean(role, "role", ROLE_MAX),
                    _clean(contact, "contact", CONTACT_MAX),
                    _clean_status(status),
                    cleaned_stage,
                    (email or "").strip().lower()[:200],
                    (city or "").strip()[:120],
                    company_id,
                    lead_id,
                    last_contact_at,
                    (sent_summary or "").strip()[:2000],
                    built_site_id,
                    (built_site_url or "").strip()[:500],
                    timestamp,
                    timestamp,
                ),
            )
            after_snapshot = partner_snapshot(connection, user_id, partner_id)
            connection.commit()
        if after_snapshot is not None:
            write_undo(
                user_id,
                self.path,
                entity_type="partner",
                entity_id=partner_id,
                action="Added a partner record",
                old_state=None,
                new_state=after_snapshot,
                where="Partners",
            )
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
            before_snapshot = partner_snapshot(connection, user_id, partner_id)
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
            after_snapshot = partner_snapshot(connection, user_id, partner_id)
            connection.commit()
        if (
            before_snapshot is not None
            and after_snapshot is not None
            and before_snapshot != after_snapshot
        ):
            write_undo(
                user_id,
                self.path,
                entity_type="partner",
                entity_id=partner_id,
                action="Updated a partner record",
                old_state=before_snapshot,
                new_state=after_snapshot,
                where="Partners",
            )
        return self.get_partner(partner_id, user_id)  # type: ignore[return-value]

    def delete_partner(self, partner_id: str, user_id: str = LOCAL_USER_ID) -> bool:
        with closing(connect(self.path)) as connection:
            before_snapshot = partner_snapshot(connection, user_id, partner_id)
            cursor = connection.execute(
                "DELETE FROM partners WHERE id = ? AND user_id = ?",
                (partner_id, user_id),
            )
            connection.commit()
        if cursor.rowcount > 0 and before_snapshot is not None:
            write_undo(
                user_id,
                self.path,
                entity_type="partner",
                entity_id=partner_id,
                action="Removed a partner record",
                old_state=before_snapshot,
                new_state=None,
                where="Partners",
            )
        return cursor.rowcount > 0

    def _find_pipeline_partner(
        self,
        connection: Any,
        user_id: str,
        *,
        name: str,
        email: str = "",
        city: str = "",
        company_id: str | None = None,
        lead_id: str | None = None,
        contact: str = "",
    ) -> Any:
        cleaned_email = (email or "").strip().lower()
        cleaned_contact = (contact or "").strip().lower()
        cleaned_city = (city or "").strip()
        if lead_id:
            row = connection.execute(
                "SELECT * FROM partners WHERE user_id = ? AND lead_id = ?"
                " ORDER BY rowid LIMIT 1",
                (user_id, lead_id),
            ).fetchone()
            if row is not None:
                return row
        if company_id:
            row = connection.execute(
                "SELECT * FROM partners WHERE user_id = ? AND company_id = ?"
                " ORDER BY rowid LIMIT 1",
                (user_id, company_id),
            ).fetchone()
            if row is not None:
                return row
        for candidate in (cleaned_email, cleaned_contact):
            if not candidate:
                continue
            row = connection.execute(
                "SELECT * FROM partners WHERE user_id = ? AND ("
                " lower(email) = ? OR lower(contact) = ?)"
                " ORDER BY rowid LIMIT 1",
                (user_id, candidate, candidate),
            ).fetchone()
            if row is not None:
                return row
        if name and cleaned_city:
            row = connection.execute(
                "SELECT * FROM partners WHERE user_id = ?"
                " AND lower(name) = lower(?) AND lower(city) = lower(?)"
                " ORDER BY rowid LIMIT 1",
                (user_id, name, cleaned_city),
            ).fetchone()
            if row is not None:
                return row
        if name:
            row = connection.execute(
                "SELECT * FROM partners WHERE user_id = ? AND lower(name) = lower(?)"
                " ORDER BY rowid LIMIT 1",
                (user_id, name),
            ).fetchone()
            if row is not None:
                return row
        return None

    def _ensure_interaction(
        self,
        connection: Any,
        user_id: str,
        partner_id: str,
        occurred_on: str,
        summary: str,
    ) -> None:
        cleaned = (summary or "").strip()[:SUMMARY_MAX]
        if not cleaned:
            return
        existing = connection.execute(
            "SELECT 1 FROM partner_interactions WHERE user_id = ? AND partner_id = ?"
            " AND occurred_on = ? AND summary = ? LIMIT 1",
            (user_id, partner_id, occurred_on, cleaned),
        ).fetchone()
        if existing is not None:
            return
        connection.execute(
            "INSERT INTO partner_interactions"
            " (id, user_id, partner_id, occurred_on, summary, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (uuid4().hex, user_id, partner_id, occurred_on, cleaned, _now()),
        )

    def record_interested_lead(
        self,
        user_id: str,
        lead: dict[str, Any],
        *,
        reply: str = "",
        occurred_on: str | None = None,
        sent_summary: str = "",
        built_site_id: str | None = None,
        built_site_url: str = "",
    ) -> dict[str, Any]:
        """Add one Partners row for an interested lead, or update that row."""
        name = str(lead.get("name") or "Lead")[:NAME_MAX]
        email = str(lead.get("email") or "").strip().lower()
        city = str(lead.get("place") or "").strip()[:120]
        phone = str(lead.get("phone") or "").strip()
        contact = (email or phone or "No contact yet")[:CONTACT_MAX]
        stamp = _now()
        today = occurred_on or datetime.now(timezone.utc).date().isoformat()
        lead_id = str(lead.get("id") or "") or None
        site_id = built_site_id or lead.get("built_site_id")
        site_url = built_site_url or (f"/websites?site={site_id}" if site_id else "")
        subject = str(lead.get("suggested_email_subject") or "").strip()
        body = str(lead.get("suggested_email_body") or "").strip()
        sent = (sent_summary or "").strip()
        if not sent and subject:
            sent = f"{subject} — {' '.join(body.split())[:300]}" if body else subject
        summary = "Replied interested"
        if reply:
            summary += f": {' '.join(reply.split())[:800]}"
        with closing(connect(self.path)) as connection:
            existing = self._find_pipeline_partner(
                connection,
                user_id,
                name=name,
                email=email,
                city=city,
                lead_id=lead_id,
                contact=contact,
            )
            if existing is None:
                partner_id = uuid4().hex
                before_snapshot = None
                connection.execute(
                    "INSERT INTO partners"
                    " (id, user_id, name, role, contact, status, stage, email, city,"
                    "  company_id, lead_id, last_contact_at, sent_summary,"
                    "  built_site_id, built_site_url, created_at, updated_at)"
                    " VALUES (?, ?, ?, ?, ?, 'active', 'interested', ?, ?, NULL, ?,"
                    "         ?, ?, ?, ?, ?, ?)",
                    (
                        partner_id,
                        user_id,
                        name,
                        "Website lead",
                        contact,
                        email[:200],
                        city,
                        lead_id,
                        stamp,
                        sent[:2000],
                        site_id,
                        site_url[:500],
                        stamp,
                        stamp,
                    ),
                )
                self._ensure_interaction(connection, user_id, partner_id, today, summary)
            else:
                partner_id = str(existing["id"])
                before_snapshot = partner_snapshot(connection, user_id, partner_id)
                existing_stage = str(existing["stage"] or "")
                stage = "customer" if existing_stage == "customer" else "interested"
                connection.execute(
                    "UPDATE partners SET stage = ?, email = COALESCE(NULLIF(email, ''), ?),"
                    " city = COALESCE(NULLIF(city, ''), ?),"
                    " contact = COALESCE(NULLIF(contact, ''), ?),"
                    " lead_id = COALESCE(lead_id, ?), last_contact_at = ?,"
                    " sent_summary = CASE WHEN ? != '' THEN ? ELSE sent_summary END,"
                    " built_site_id = COALESCE(?, built_site_id),"
                    " built_site_url = CASE WHEN ? != '' THEN ? ELSE built_site_url END,"
                    " updated_at = ? WHERE id = ? AND user_id = ?",
                    (
                        stage,
                        email[:200],
                        city,
                        contact,
                        lead_id,
                        stamp,
                        sent[:2000],
                        sent[:2000],
                        site_id,
                        site_url[:500],
                        site_url[:500],
                        stamp,
                        partner_id,
                        user_id,
                    ),
                )
                if stage != existing_stage or not sent_summary:
                    self._ensure_interaction(
                        connection, user_id, partner_id, today, summary
                    )
            after_snapshot = partner_snapshot(connection, user_id, partner_id)
            connection.commit()
        if after_snapshot is not None and before_snapshot != after_snapshot:
            write_undo(
                user_id,
                self.path,
                entity_type="partner",
                entity_id=partner_id,
                action=(
                    "Added a partner record from an interested lead"
                    if before_snapshot is None
                    else "Updated a partner record from an interested lead"
                ),
                old_state=before_snapshot,
                new_state=after_snapshot,
                where="Partners",
            )
        partner = self.get_partner(partner_id, user_id)
        return partner  # type: ignore[return-value]

    def record_customer_purchase(
        self,
        user_id: str,
        *,
        company_name: str,
        email: str = "",
        city: str = "",
        company_id: str | None = None,
        amount_cents: int | None = None,
        currency: str = "CAD",
        occurred_on: str | None = None,
        note: str = "",
    ) -> dict[str, Any]:
        """Move the same Partner row to customer, or add one customer row."""
        name = (company_name or "Customer").strip()[:NAME_MAX]
        cleaned_email = (email or "").strip().lower()
        cleaned_city = (city or "").strip()[:120]
        contact = (cleaned_email or name or "No contact yet")[:CONTACT_MAX]
        stamp = _now()
        today = occurred_on or datetime.now(timezone.utc).date().isoformat()
        details = "Purchase / invoice marked paid"
        if amount_cents is not None:
            try:
                details += f": {currency} {int(amount_cents) / 100:.2f}"
            except (TypeError, ValueError):
                pass
        if note:
            details += f" — {' '.join(note.split())[:400]}"
        with closing(connect(self.path)) as connection:
            existing = self._find_pipeline_partner(
                connection,
                user_id,
                name=name,
                email=cleaned_email,
                city=cleaned_city,
                company_id=company_id,
                contact=cleaned_email,
            )
            if existing is None:
                partner_id = uuid4().hex
                before_snapshot = None
                connection.execute(
                    "INSERT INTO partners"
                    " (id, user_id, name, role, contact, status, stage, email, city,"
                    "  company_id, lead_id, last_contact_at, sent_summary,"
                    "  built_site_id, built_site_url, created_at, updated_at)"
                    " VALUES (?, ?, ?, 'Customer', ?, 'active', 'customer', ?, ?, ?,"
                    "         NULL, ?, '', NULL, '', ?, ?)",
                    (
                        partner_id,
                        user_id,
                        name,
                        contact,
                        cleaned_email[:200],
                        cleaned_city,
                        company_id,
                        stamp,
                        stamp,
                        stamp,
                    ),
                )
            else:
                partner_id = str(existing["id"])
                before_snapshot = partner_snapshot(connection, user_id, partner_id)
                connection.execute(
                    "UPDATE partners SET stage = 'customer',"
                    " email = COALESCE(NULLIF(email, ''), ?),"
                    " city = COALESCE(NULLIF(city, ''), ?),"
                    " company_id = COALESCE(company_id, ?),"
                    " contact = COALESCE(NULLIF(contact, ''), ?),"
                    " last_contact_at = ?, updated_at = ?"
                    " WHERE id = ? AND user_id = ?",
                    (
                        cleaned_email[:200],
                        cleaned_city,
                        company_id,
                        contact,
                        stamp,
                        stamp,
                        partner_id,
                        user_id,
                    ),
                )
            self._ensure_interaction(connection, user_id, partner_id, today, details)
            after_snapshot = partner_snapshot(connection, user_id, partner_id)
            connection.commit()
        if after_snapshot is not None and before_snapshot != after_snapshot:
            write_undo(
                user_id,
                self.path,
                entity_type="partner",
                entity_id=partner_id,
                action=(
                    "Added a partner record from a customer purchase"
                    if before_snapshot is None
                    else "Updated a partner record from a customer purchase"
                ),
                old_state=before_snapshot,
                new_state=after_snapshot,
                where="Partners",
            )
        return self.get_partner(partner_id, user_id)  # type: ignore[return-value]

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
