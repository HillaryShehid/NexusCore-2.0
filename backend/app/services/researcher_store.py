"""Storage for Researcher leads, outreach sends and AgentMail ramp limits.

Leads are scoped to the owner account. Each lead keeps the public-fact profile,
review status, suggested email, reply classification and links to the email
thread and Builder draft. Outreach sends have a unique lead id so the same
business can never be emailed twice by this flow.
"""

from __future__ import annotations

import json
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.db import LOCAL_USER_ID, connect, initialize
from app.services.agentmail_service import AGENTMAIL_RAMP_LIMITS

LEAD_STATUSES = (
    "review",
    "approved",
    "queued",
    "contact_ready",
    "sending",
    "sent",
    "replied",
    "interested",
    "not_interested",
    "draft_started",
    "failed",
    "skipped",
    "removed",
    "paused",
    "bounced",
)
DRAFT_STATUSES = ("none", "started", "built", "failed")
_JSON_FIELDS = {
    "socials_json": ("socials", {}),
    "offerings_json": ("offerings", []),
    "missing_online_json": ("missing_online", []),
    "sources_json": ("sources", []),
    "profile_json": ("profile", {}),
}
_JSON_COLUMNS = set(_JSON_FIELDS)
_UPDATABLE = {
    "company_id",
    "email",
    "status",
    "phone",
    "address",
    "website",
    "website_status",
    "source_url",
    "socials_json",
    "offerings_json",
    "missing_online_json",
    "sources_json",
    "profile_json",
    "suggested_email_subject",
    "suggested_email_body",
    "email_thread_id",
    "sent_message_id",
    "sent_at",
    "outreach_error",
    "replied_at",
    "reply_body",
    "reply_classification",
    "reply_alert",
    "built_site_id",
    "draft_status",
    "draft_error",
    "do_not_contact",
    "do_not_contact_at",
    "do_not_contact_reason",
    "send_failure_count",
    "reply_draft",
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _parse_time(value: Any) -> datetime | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _clean(value: Any, limit: int) -> str:
    raw = "" if value is None else str(value)
    return raw.replace("\x00", "").strip()[:limit]


def _json_load(value: Any, fallback: Any) -> Any:
    if isinstance(value, (dict, list)):
        return value
    try:
        parsed = json.loads(str(value or ""))
    except (TypeError, ValueError):
        return fallback
    return parsed if isinstance(parsed, type(fallback)) else fallback


def _row(row: Any) -> dict[str, Any]:
    data = dict(row)
    for column, (name, fallback) in _JSON_FIELDS.items():
        data[name] = _json_load(data.pop(column, None), fallback)
    data["suggested_email"] = data.get("email") or ""
    profile = data.get("profile") if isinstance(data.get("profile"), dict) else {}
    data["contact_person"] = (
        data.get("contact_person")
        or profile.get("contact_person")
        or profile.get("owner_name")
        or ""
    )
    if not data.get("fix_note"):
        data["fix_note"] = profile.get("fix_note") or "; ".join(
            str(item) for item in (data.get("missing_online") or []) if str(item).strip()
        )
    emails = profile.get("emails") if isinstance(profile.get("emails"), list) else []
    if not emails and profile.get("email"):
        emails = [profile["email"]]
    if not emails and data.get("email"):
        emails = [data["email"]]
    phones = profile.get("phones") if isinstance(profile.get("phones"), list) else []
    if not phones and data.get("phone"):
        phones = [data["phone"]]
    data["emails"] = [str(item) for item in emails if str(item).strip()]
    data["phones"] = [str(item) for item in phones if str(item).strip()]
    data["contact_form_url"] = str(
        profile.get("contact_form_url") or ""
    )
    data["contact_page_url"] = str(
        profile.get("contact_page_url") or ""
    )
    data["owner_name"] = str(profile.get("owner_name") or "")
    discovered = profile.get("discovered_websites")
    data["discovered_websites"] = (
        [str(item) for item in discovered if str(item).strip()]
        if isinstance(discovered, list)
        else []
    )
    links = profile.get("contact_links")
    data["contact_links"] = (
        [
            item
            for item in links
            if isinstance(item, dict) and item.get("url")
        ]
        if isinstance(links, list)
        else []
    )
    method = str(profile.get("best_contact_method") or "")
    if not method:
        if data.get("email"):
            method = "email"
        elif data["contact_form_url"] or data["contact_page_url"]:
            method = "contact_form"
        elif data.get("phone"):
            method = "phone"
        elif data.get("socials"):
            method = "social"
        elif data.get("website"):
            method = "website"
        else:
            method = "none"
    data["best_contact_method"] = method
    return data


class ResearcherStore:
    """SQLite/Turso storage for Researcher leads and outreach history."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        initialize(self.path)

    # ------------------------------------------------------------------ leads
    def list_leads(
        self,
        user_id: str = LOCAL_USER_ID,
        *,
        statuses: tuple[str, ...] | None = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        query = "SELECT * FROM researcher_leads WHERE user_id = ?"
        params: list[Any] = [user_id]
        if statuses:
            placeholders = ", ".join("?" for _ in statuses)
            query += f" AND status IN ({placeholders})"
            params.extend(statuses)
        query += " ORDER BY created_at DESC, rowid DESC LIMIT ?"
        params.append(max(1, min(int(limit), 500)))
        with closing(connect(self.path)) as connection:
            rows = connection.execute(query, tuple(params)).fetchall()
        return [_row(row) for row in rows]

    def get_lead(self, user_id: str, lead_id: str) -> dict[str, Any]:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT * FROM researcher_leads WHERE id = ? AND user_id = ?",
                (str(lead_id), user_id),
            ).fetchone()
        if row is None:
            raise LookupError("Lead not found.")
        return _row(row)

    def find_existing(
        self,
        user_id: str,
        *,
        name: str,
        address: str = "",
        company_id: str | None = None,
        email: str = "",
        city: str = "",
    ) -> dict[str, Any] | None:
        cleaned_email = (email or "").strip().lower()
        cleaned_city = (city or "").strip()
        with closing(connect(self.path)) as connection:
            if company_id:
                row = connection.execute(
                    "SELECT * FROM researcher_leads WHERE user_id = ? AND company_id = ?"
                    " ORDER BY created_at DESC LIMIT 1",
                    (user_id, company_id),
                ).fetchone()
                if row is not None:
                    return _row(row)
            if cleaned_email:
                row = connection.execute(
                    "SELECT * FROM researcher_leads WHERE user_id = ?"
                    " AND lower(email) = ? ORDER BY created_at DESC LIMIT 1",
                    (user_id, cleaned_email),
                ).fetchone()
                if row is not None:
                    return _row(row)
            if cleaned_city:
                row = connection.execute(
                    "SELECT * FROM researcher_leads WHERE user_id = ?"
                    " AND lower(name) = lower(?) AND lower(place) = lower(?)"
                    " ORDER BY created_at DESC LIMIT 1",
                    (user_id, name, cleaned_city),
                ).fetchone()
                if row is not None:
                    return _row(row)
            row = connection.execute(
                "SELECT * FROM researcher_leads WHERE user_id = ?"
                " AND lower(name) = lower(?) AND lower(address) = lower(?)"
                " ORDER BY created_at DESC LIMIT 1",
                (user_id, name, address or ""),
            ).fetchone()
        return _row(row) if row is not None else None

    def find_recently_emailed(
        self,
        user_id: str,
        *,
        email: str = "",
        name: str = "",
        city: str = "",
        days: int = 90,
        now: datetime | None = None,
    ) -> dict[str, Any] | None:
        """Return a send from the last N days for this email or name+city."""
        cleaned_email = (email or "").strip().lower()
        cleaned_city = (city or "").strip()
        current = now or datetime.now(timezone.utc)
        if current.tzinfo is None:
            current = current.replace(tzinfo=timezone.utc)
        cutoff = (current.astimezone(timezone.utc) - timedelta(days=days)).isoformat(
            timespec="seconds"
        )
        clauses: list[str] = []
        params: list[Any] = [user_id, cutoff]
        if cleaned_email:
            clauses.append("lower(s.recipient) = ?")
            params.append(cleaned_email)
        if name and cleaned_city:
            clauses.append("(lower(l.name) = lower(?) AND lower(l.place) = lower(?))")
            params.extend([name, cleaned_city])
        if not clauses:
            return None
        query = (
            "SELECT s.* FROM researcher_outreach_sends s"
            " LEFT JOIN researcher_leads l ON l.id = s.lead_id"
            " WHERE s.user_id = ? AND s.sent_at >= ? AND ("
            + " OR ".join(clauses)
            + ") ORDER BY s.sent_at DESC LIMIT 1"
        )
        with closing(connect(self.path)) as connection:
            row = connection.execute(query, tuple(params)).fetchone()
        return dict(row) if row is not None else None

    def create_lead(
        self,
        user_id: str,
        profile: dict[str, Any],
        *,
        company_id: str | None,
        query: str,
        niche: str,
        place: str,
    ) -> dict[str, Any]:
        lead_id = uuid4().hex
        now = _now()
        socials = profile.get("socials") if isinstance(profile.get("socials"), dict) else {}
        offerings = profile.get("what_they_offer") if isinstance(profile.get("what_they_offer"), list) else []
        missing = profile.get("missing_online") if isinstance(profile.get("missing_online"), list) else []
        sources = profile.get("source_links") if isinstance(profile.get("source_links"), list) else []
        email = _clean(profile.get("suggested_email") or profile.get("email"), 254).lower()
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO researcher_leads"
                " (id, user_id, company_id, query, niche, place, name, category,"
                "  address, phone, email, website, website_status, socials_json,"
                "  offerings_json, missing_online_json, sources_json, profile_json,"
                "  source, source_url, score, status, suggested_email_subject,"
                "  suggested_email_body, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,"
                "         'review', ?, ?, ?, ?)",
                (
                    lead_id,
                    user_id,
                    company_id,
                    _clean(query, 200),
                    _clean(niche, 120),
                    _clean(place, 160),
                    _clean(profile.get("name"), 160),
                    _clean(profile.get("category"), 120),
                    _clean(profile.get("address"), 300),
                    _clean(profile.get("phone"), 80),
                    email,
                    _clean(profile.get("website"), 500),
                    _clean(profile.get("website_status") or "none", 20),
                    json.dumps(socials, ensure_ascii=True),
                    json.dumps(offerings[:30], ensure_ascii=True),
                    json.dumps(missing[:30], ensure_ascii=True),
                    json.dumps(sources[:30], ensure_ascii=True),
                    json.dumps(profile, ensure_ascii=True),
                    _clean(profile.get("source"), 120),
                    _clean(profile.get("source_url"), 500),
                    int(profile.get("score") or 0),
                    _clean(profile.get("suggested_email_subject"), 300),
                    _clean(profile.get("suggested_email_body"), 8000),
                    now,
                    now,
                ),
            )
            connection.commit()
        return self.get_lead(user_id, lead_id)

    def update_lead(self, user_id: str, lead_id: str, **changes: Any) -> dict[str, Any]:
        fields: dict[str, Any] = {}
        for key, value in changes.items():
            if key not in _UPDATABLE:
                continue
            if key == "status" and value not in LEAD_STATUSES:
                raise ValueError("Unknown lead status.")
            if key == "draft_status" and value not in DRAFT_STATUSES:
                raise ValueError("Unknown draft status.")
            if key in _JSON_COLUMNS:
                fields[key] = json.dumps(value if value is not None else {}, ensure_ascii=True)
            elif key in {"email"}:
                fields[key] = _clean(value, 254).lower()
            elif key in {"reply_body", "suggested_email_body"}:
                fields[key] = _clean(value, 8000)
            elif key in {"outreach_error", "draft_error"}:
                fields[key] = _clean(value, 1000)
            else:
                fields[key] = _clean(value, 500) if value is not None else None
        if not fields:
            return self.get_lead(user_id, lead_id)
        assignments = ", ".join(f"{column} = ?" for column in fields)
        with closing(connect(self.path)) as connection:
            cursor = connection.execute(
                f"UPDATE researcher_leads SET {assignments}, updated_at = ?"
                " WHERE id = ? AND user_id = ?",
                (*fields.values(), _now(), str(lead_id), user_id),
            )
            if cursor.rowcount == 0:
                raise LookupError("Lead not found.")
            connection.commit()
        return self.get_lead(user_id, lead_id)

    def approve_all(self, user_id: str) -> int:
        with closing(connect(self.path)) as connection:
            cursor = connection.execute(
                "UPDATE researcher_leads SET status = 'approved', updated_at = ?"
                " WHERE user_id = ? AND status = 'review'",
                (_now(), user_id),
            )
            connection.commit()
        return int(cursor.rowcount or 0)

    def approve_lead(self, user_id: str, lead_id: str) -> dict[str, Any]:
        lead = self.get_lead(user_id, lead_id)
        if lead["status"] == "approved":
            return lead
        if lead["status"] not in {"review", "failed", "skipped", "contact_ready"}:
            raise ValueError("Only leads waiting for review, retry or manual contact can be approved.")
        return self.update_lead(
            user_id, lead_id, status="approved", outreach_error=""
        )

    def remove_lead(self, user_id: str, lead_id: str) -> dict[str, Any]:
        lead = self.get_lead(user_id, lead_id)
        if lead["status"] not in {
            "review",
            "approved",
            "queued",
            "contact_ready",
            "failed",
            "skipped",
        }:
            raise ValueError("This lead was already contacted. Keep it for history.")
        return self.update_lead(user_id, lead_id, status="removed")

    def claim_send(self, user_id: str, lead_id: str) -> bool:
        with closing(connect(self.path)) as connection:
            cursor = connection.execute(
                "UPDATE researcher_leads SET status = 'sending', updated_at = ?"
                " WHERE id = ? AND user_id = ? AND status IN ('approved', 'queued')"
                " AND NOT EXISTS (SELECT 1 FROM researcher_outreach_sends s"
                "                 WHERE s.lead_id = researcher_leads.id)",
                (_now(), str(lead_id), user_id),
            )
            connection.commit()
        return cursor.rowcount > 0

    def record_send(
        self,
        user_id: str,
        lead_id: str,
        *,
        recipient: str,
        message_id: str,
        thread_id: str,
        sent_at: str | None = None,
    ) -> dict[str, Any]:
        stamp = sent_at or _now()
        now = _now()
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT OR IGNORE INTO researcher_outreach_sends"
                " (id, lead_id, user_id, recipient, sent_at, message_id, thread_id, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    uuid4().hex,
                    str(lead_id),
                    user_id,
                    _clean(recipient, 254).lower(),
                    stamp,
                    _clean(message_id, 500),
                    _clean(thread_id, 500),
                    now,
                ),
            )
            connection.execute(
                "UPDATE researcher_leads SET status = 'sent', email = ?, sent_at = ?,"
                " email_thread_id = ?, sent_message_id = ?, outreach_error = '',"
                " send_failure_count = 0, updated_at = ? WHERE id = ? AND user_id = ?",
                (
                    _clean(recipient, 254).lower(),
                    stamp,
                    _clean(thread_id, 500) or None,
                    _clean(message_id, 500) or None,
                    now,
                    str(lead_id),
                    user_id,
                ),
            )
            connection.commit()
        return self.get_lead(user_id, lead_id)

    def has_sent_to_recipient(self, user_id: str, recipient: str) -> bool:
        # The AgentMail mailbox is shared by every account, so one business must
        # never get the same outreach from another account either.
        cleaned = _clean(recipient, 254).lower()
        if not cleaned:
            return False
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT 1 FROM researcher_outreach_sends"
                " WHERE lower(recipient) = ? LIMIT 1",
                (cleaned,),
            ).fetchone()
            if row is not None:
                return True
            row = connection.execute(
                "SELECT 1 FROM emails"
                " WHERE provider = 'agentmail' AND status = 'sent'"
                " AND lower(recipient) = ? LIMIT 1",
                (cleaned,),
            ).fetchone()
        return row is not None

    def find_lead_for_reply(
        self, *, thread_id: str = "", company_id: str | None = None, email: str = ""
    ) -> dict[str, Any] | None:
        cleaned_thread = _clean(thread_id, 500)
        cleaned_email = _clean(email, 254).lower()
        with closing(connect(self.path)) as connection:
            if cleaned_thread:
                row = connection.execute(
                    "SELECT * FROM researcher_leads WHERE email_thread_id = ?"
                    " ORDER BY updated_at DESC LIMIT 1",
                    (cleaned_thread,),
                ).fetchone()
                if row is not None:
                    return _row(row)
            if company_id:
                row = connection.execute(
                    "SELECT * FROM researcher_leads WHERE company_id = ?"
                    " ORDER BY updated_at DESC LIMIT 1",
                    (company_id,),
                ).fetchone()
                if row is not None:
                    return _row(row)
            if cleaned_email:
                row = connection.execute(
                    "SELECT * FROM researcher_leads WHERE lower(email) = ?"
                    " ORDER BY updated_at DESC LIMIT 1",
                    (cleaned_email,),
                ).fetchone()
                if row is not None:
                    return _row(row)
        return None

    def record_reply(
        self,
        user_id: str,
        lead_id: str,
        *,
        body: str,
        classification: str,
        alert: str,
        status: str,
        replied_at: str | None = None,
        reply_draft: str | None = None,
    ) -> dict[str, Any]:
        changes: dict[str, Any] = {
            "status": status,
            "reply_body": body,
            "reply_classification": classification,
            "reply_alert": alert,
            "replied_at": replied_at or _now(),
        }
        if reply_draft is not None:
            changes["reply_draft"] = reply_draft
        return self.update_lead(user_id, lead_id, **changes)

    def mark_do_not_contact(
        self, user_id: str, lead_id: str, reason: str = "Contact asked to stop."
    ) -> dict[str, Any]:
        """Mark one lead and its address do-not-contact forever."""
        from app.services import pipeline_store

        lead = self.get_lead(user_id, lead_id)
        email = str(lead.get("email") or "").strip().lower()
        stamp = _now()
        updated = self.update_lead(
            user_id,
            lead_id,
            do_not_contact=1,
            do_not_contact_at=stamp,
            do_not_contact_reason=(reason or "Contact asked to stop.")[:500],
            status="not_interested",
            reply_alert="",
        )
        if email:
            pipeline_store.add_suppression(
                self.path,
                user_id,
                email,
                reason=reason or "Contact asked to stop.",
                lead_id=lead_id,
            )
        return updated

    def is_suppressed(self, user_id: str, email: str) -> bool:
        from app.services import pipeline_store

        return pipeline_store.is_suppressed(self.path, user_id, email)

    def record_send_failure(
        self, user_id: str, lead_id: str, error: str
    ) -> dict[str, Any]:
        """Count a failed send and pause the lead after three failures."""
        lead = self.get_lead(user_id, lead_id)
        count = int(lead.get("send_failure_count") or 0) + 1
        status = "paused" if count >= 3 else "failed"
        return self.update_lead(
            user_id,
            lead_id,
            status=status,
            send_failure_count=count,
            outreach_error=(error or "Nexus could not send this email.")[:1000],
        )

    def sent_since(self, user_id: str, start_iso: str) -> int:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT COUNT(*) AS total FROM researcher_outreach_sends"
                " WHERE user_id = ? AND sent_at >= ?",
                (user_id, start_iso),
            ).fetchone()
        return int(row["total"] or 0)

    def queued_user_ids(self) -> list[str]:
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT DISTINCT user_id FROM researcher_leads WHERE status = 'queued'"
            ).fetchall()
        return [str(row["user_id"]) for row in rows if str(row["user_id"] or "").strip()]

    def counts(self, user_id: str) -> dict[str, int]:
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT status, COUNT(*) AS total FROM researcher_leads"
                " WHERE user_id = ? GROUP BY status",
                (user_id,),
            ).fetchall()
        counts = {status: 0 for status in LEAD_STATUSES}
        for row in rows:
            if row["status"] in counts:
                counts[row["status"]] = int(row["total"] or 0)
        counts["total"] = sum(counts.values())
        return counts

    def clear_site_link(self, user_id: str, lead_id: str) -> dict[str, Any]:
        """Forget a deleted Builder draft and let the lead start a fresh one."""
        lead = self.get_lead(user_id, lead_id)
        changes: dict[str, Any] = {
            "built_site_id": None,
            "draft_status": "none",
            "draft_error": "",
        }
        if lead["status"] == "draft_started":
            changes["status"] = "sent" if lead.get("sent_at") else "review"
        return self.update_lead(user_id, lead_id, **changes)

    def clear_site_links_for_site(self, user_id: str, site_id: str) -> int:
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT id FROM researcher_leads"
                " WHERE user_id = ? AND built_site_id = ?",
                (user_id, str(site_id)),
            ).fetchall()
        for row in rows:
            self.clear_site_link(user_id, str(row["id"]))
        return len(rows)

    # ---------------------------------------------------------------- outreach
    def outreach_activity(self, user_id: str = LOCAL_USER_ID) -> list[tuple[str, datetime]]:
        """Return (recipient, sent_at) for mailbox-wide AgentMail ramp accounting."""
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT lower(recipient) AS recipient, sent_at AS at"
                " FROM researcher_outreach_sends"
            ).fetchall()
            email_rows = connection.execute(
                "SELECT lower(recipient) AS recipient,"
                " COALESCE(sent_at, created_at) AS at"
                " FROM emails WHERE provider = 'agentmail'"
                " AND status = 'sent' AND recipient != ''"
                " AND instruction NOT LIKE 'Researcher outreach:%'"
            ).fetchall()
        activity: list[tuple[str, datetime]] = []
        seen: set[tuple[str, str]] = set()
        for row in [*rows, *email_rows]:
            recipient = str(row["recipient"] or "").strip().lower()
            stamp = _parse_time(row["at"])
            if not recipient or stamp is None:
                continue
            key = (recipient, stamp.isoformat())
            if key in seen:
                continue
            seen.add(key)
            activity.append((recipient, stamp))
        activity.sort(key=lambda item: item[1])
        return activity

    def quota(self, user_id: str, *, now: datetime | None = None) -> dict[str, Any]:
        current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
        activity = self.outreach_activity(user_id)
        limits = dict(AGENTMAIL_RAMP_LIMITS)
        queued = self.counts(user_id).get("queued", 0)
        if not activity:
            window = "first_hour"
            limit = limits["first_hour"]
            used = 0
            next_at: datetime | None = None
        else:
            first = activity[0][1]
            age = (current - first).total_seconds()
            if age < 3600:
                window, limit = "first_hour", limits["first_hour"]
                used = len({r for r, at in activity if at >= first})
                next_at = first + timedelta(hours=1)
            elif age < 86400:
                window, limit = "first_day", limits["first_day"]
                used = len({r for r, at in activity if at >= first})
                next_at = first + timedelta(days=1)
            elif age < 7 * 86400:
                window, limit = "first_week", limits["first_week"]
                used = len({r for r, at in activity if at >= first})
                next_at = first + timedelta(days=7)
            else:
                window, limit = "per_day", limits["per_day"]
                cutoff = current - timedelta(days=1)
                recent = [(r, at) for r, at in activity if at >= cutoff]
                used = len({r for r, _ in recent})
                next_at = (min(at for _, at in recent) + timedelta(days=1)) if recent else None
        remaining = max(0, limit - used)
        reached = used >= limit
        next_text = ""
        if reached and next_at is not None:
            next_text = f" The next window opens at {next_at.isoformat(timespec='minutes')} UTC."
        if reached:
            if window == "first_hour":
                note = (
                    "AgentMail's new-mailbox limit is reached: 3 different recipients "
                    f"in the first hour. The rest are queued and will send automatically.{next_text}"
                )
            elif window == "first_day":
                note = (
                    "AgentMail's new-mailbox limit is reached: 5 different recipients "
                    f"in the first day. The rest are queued and will send automatically.{next_text}"
                )
            elif window == "first_week":
                note = (
                    "AgentMail's new-mailbox limit is reached: 10 different recipients "
                    f"in the first week. The rest are queued and will send automatically.{next_text}"
                )
            else:
                note = (
                    "AgentMail's daily limit is reached: 100 different recipients in 24 hours. "
                    f"The rest are queued and will send automatically.{next_text}"
                )
        else:
            note = (
                "AgentMail limits: 3 different recipients in the first hour, 5 in the "
                "first day, 10 in the first week, then 100 a day. "
                f"{remaining} of {limit} left in this window."
            )
        return {
            "limits": limits,
            "window": window,
            "limit": limit,
            "used": used,
            "remaining": remaining,
            "limit_reached": reached,
            "next_available_at": next_at.isoformat(timespec="seconds") if next_at else None,
            "note": note,
            "queued": queued,
        }
