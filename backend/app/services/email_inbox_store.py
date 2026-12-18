"""Shared inbox threads, messages, matching and sync state for AgentMail.

All authenticated accounts read the same Nexus mailbox, so threads and messages
in this store are shared. Drafts and send history in ``emails`` stay scoped to
the account that owns them. Inbound message text is stored only as data.
"""

from __future__ import annotations

import json
from contextlib import closing
from datetime import datetime, timezone
from email.utils import parseaddr
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.db import LOCAL_USER_ID, connect, initialize
from app.services.email_service import OWNER_EMAIL_NAME

AUTO_REPLY_STATUSES = ("pending", "processing", "replied", "failed", "skipped")
SYNC_SETTING_NAME = "email_inbox_sync"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _clean(value: Any, limit: int) -> str:
    raw = "" if value is None else str(value)
    return raw.replace("\x00", "").strip()[:limit]


def _labels(value: Any) -> str:
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except ValueError:
            parsed = [value]
    else:
        parsed = value
    items = [str(item) for item in parsed] if isinstance(parsed, (list, tuple)) else []
    return json.dumps(items[:30], ensure_ascii=True)


def _row_thread(row: Any, messages: list[dict[str, Any]]) -> dict[str, Any]:
    latest_inbound = next(
        (item for item in reversed(messages) if item["direction"] == "inbound"), None
    )
    return {
        "thread_id": row["thread_id"],
        "subject": row["subject"] or "",
        "counterparty_email": row["counterparty_email"] or "",
        "counterparty_name": row["counterparty_name"] or "",
        "matched_company_id": row["matched_company_id"],
        "matched_company_name": row["matched_company_name"],
        "matched_user_id": row["matched_user_id"],
        "last_message_at": row["last_message_at"],
        "last_direction": row["last_direction"] or "",
        "unread_count": int(row["unread_count"] or 0),
        "latest_auto_reply_status": latest_inbound["auto_reply_status"]
        if latest_inbound
        else "not_applicable",
        "latest_auto_reply_error": latest_inbound["auto_reply_error"]
        if latest_inbound
        else None,
        "needs_attention": bool(
            latest_inbound
            and latest_inbound["auto_reply_status"] in {"failed", "pending", "processing"}
        ),
        "messages": messages,
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _row_message(row: Any) -> dict[str, Any]:
    try:
        to_list = json.loads(row["to_emails"] or "[]")
    except (TypeError, ValueError):
        to_list = []
    if not isinstance(to_list, list):
        to_list = []
    try:
        labels = json.loads(row["labels"] or "[]")
    except (TypeError, ValueError):
        labels = []
    if not isinstance(labels, list):
        labels = []
    return {
        "id": row["id"],
        "message_id": row["message_id"],
        "thread_id": row["thread_id"],
        "direction": row["direction"],
        "from_email": row["from_email"] or "",
        "from_name": row["from_name"] or "",
        "to": [str(item) for item in to_list],
        "subject": row["subject"] or "",
        "body": row["body"] or "",
        "preview": row["preview"] or "",
        "timestamp": row["timestamp"],
        "in_reply_to": row["in_reply_to"],
        "auto_reply": bool(row["auto_reply"]),
        "auto_reply_status": row["auto_reply_status"] or "not_applicable",
        "auto_reply_error": row["auto_reply_error"],
        "reply_email_id": row["reply_email_id"],
        "reply_message_id": row["reply_message_id"],
        "matched_company_id": row["matched_company_id"],
        "matched_company_name": row["matched_company_name"],
        "matched_user_id": row["matched_user_id"],
        "labels": [str(item) for item in labels],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


class EmailInboxStore:
    """Shared AgentMail threads, messages, lead matching and sync state."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        initialize(self.path)

    # --------------------------------------------------------------- matching
    @staticmethod
    def _address(value: Any) -> str:
        """Return one normalized email address for exact comparison."""
        raw = str(value or "").strip()
        if not raw:
            return ""
        _, parsed = parseaddr(raw)
        return (parsed or raw).strip().lower()

    def _company_by_email(self, email: str) -> dict[str, Any] | None:
        cleaned = self._address(email)
        if not cleaned:
            return None
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT id, company_name, user_id, email FROM business_companies"
                " ORDER BY last_touched_at DESC, created_at DESC"
            ).fetchall()
        for row in rows:
            if self._address(row["email"]) == cleaned:
                return {
                    "company_id": row["id"],
                    "company_name": row["company_name"] or "",
                    "user_id": row["user_id"] or LOCAL_USER_ID,
                }
        return None

    def _email_match(self, *, thread_id: str | None, recipient: str | None) -> dict[str, Any] | None:
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT user_id, company_id, company_name, thread_id, recipient"
                " FROM emails ORDER BY updated_at DESC"
            ).fetchall()
        cleaned = self._address(recipient)
        for row in rows:
            if thread_id and row["thread_id"] == thread_id:
                return {
                    "company_id": row["company_id"],
                    "company_name": row["company_name"] or "",
                    "user_id": row["user_id"] or LOCAL_USER_ID,
                }
        if cleaned:
            for row in rows:
                if self._address(row["recipient"]) == cleaned:
                    return {
                        "company_id": row["company_id"],
                        "company_name": row["company_name"] or "",
                        "user_id": row["user_id"] or LOCAL_USER_ID,
                    }
        return None

    def match_recipient(self, recipient: str) -> dict[str, Any]:
        """Match an outgoing recipient to a lead/customer record when possible."""
        company = self._company_by_email(recipient)
        if company:
            return company
        prior = self._email_match(thread_id=None, recipient=recipient)
        if prior:
            return prior
        return {"company_id": None, "company_name": "", "user_id": LOCAL_USER_ID}

    def match_inbound(self, *, thread_id: str, from_email: str) -> dict[str, Any]:
        """Match an inbound sender by company email, existing thread or history."""
        # Resolve the sender's company first so an existing unmatched or old
        # thread picks up a lead/customer added after the first email.
        company = self._company_by_email(from_email)
        if company:
            return company
        existing = self.get_thread_row(thread_id)
        if existing is not None and existing["matched_company_id"]:
            return {
                "company_id": existing["matched_company_id"],
                "company_name": existing["matched_company_name"] or "",
                "user_id": existing["matched_user_id"] or LOCAL_USER_ID,
            }
        prior = self._email_match(thread_id=thread_id, recipient=from_email)
        if prior:
            return prior
        if existing is not None and existing["matched_user_id"]:
            return {
                "company_id": None,
                "company_name": "",
                "user_id": existing["matched_user_id"],
            }
        return {"company_id": None, "company_name": "", "user_id": LOCAL_USER_ID}

    # ---------------------------------------------------------------- threads
    def get_thread_row(self, thread_id: str) -> Any:
        with closing(connect(self.path)) as connection:
            return connection.execute(
                "SELECT * FROM email_threads WHERE thread_id = ?", (thread_id,)
            ).fetchone()

    def _upsert_thread(
        self,
        *,
        thread_id: str,
        subject: str,
        counterparty_email: str,
        counterparty_name: str,
        timestamp: str,
        direction: str,
        match: dict[str, Any],
        increment_unread: bool,
    ) -> None:
        now = _now()
        with closing(connect(self.path)) as connection:
            existing = connection.execute(
                "SELECT * FROM email_threads WHERE thread_id = ?", (thread_id,)
            ).fetchone()
            if existing is None:
                connection.execute(
                    "INSERT INTO email_threads"
                    " (thread_id, subject, counterparty_email, counterparty_name,"
                    "  matched_company_id, matched_company_name, matched_user_id,"
                    "  last_message_at, last_direction, unread_count, created_at, updated_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        thread_id,
                        subject[:300],
                        counterparty_email.lower()[:254],
                        counterparty_name[:120],
                        match.get("company_id"),
                        match.get("company_name") or None,
                        match.get("user_id") or LOCAL_USER_ID,
                        timestamp,
                        direction,
                        1 if increment_unread else 0,
                        now,
                        now,
                    ),
                )
                connection.commit()
                return

            newer = (timestamp or "") >= (existing["last_message_at"] or "")
            last_message_at = timestamp if newer else existing["last_message_at"]
            last_direction = direction if newer else existing["last_direction"]
            unread = int(existing["unread_count"] or 0) + (1 if increment_unread else 0)
            subject_value = existing["subject"] or subject[:300]
            counterparty_email_value = existing["counterparty_email"] or counterparty_email.lower()[:254]
            counterparty_name_value = existing["counterparty_name"] or counterparty_name[:120]
            company_id = existing["matched_company_id"] or match.get("company_id")
            company_name = existing["matched_company_name"] or match.get("company_name") or None
            matched_user = existing["matched_user_id"] or match.get("user_id") or LOCAL_USER_ID
            connection.execute(
                "UPDATE email_threads SET subject = ?, counterparty_email = ?,"
                " counterparty_name = ?, matched_company_id = ?, matched_company_name = ?,"
                " matched_user_id = ?, last_message_at = ?, last_direction = ?,"
                " unread_count = ?, updated_at = ? WHERE thread_id = ?",
                (
                    subject_value,
                    counterparty_email_value,
                    counterparty_name_value,
                    company_id,
                    company_name,
                    matched_user,
                    last_message_at,
                    last_direction,
                    unread,
                    now,
                    thread_id,
                ),
            )
            connection.commit()

    # --------------------------------------------------------------- messages
    def get_message(self, message_id: str) -> dict[str, Any] | None:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT * FROM email_messages WHERE message_id = ?", (message_id,)
            ).fetchone()
        return _row_message(row) if row is not None else None

    def record_inbound(
        self,
        message: dict[str, Any],
        match: dict[str, Any],
        *,
        auto_reply_status: str = "pending",
    ) -> tuple[dict[str, Any], bool]:
        """Store one inbound message once. Returns (message row, created)."""
        message_id = _clean(message.get("message_id"), 500)
        if not message_id:
            raise ValueError("An inbound message needs a message id.")
        existing = self.get_message(message_id)
        if existing is not None:
            return existing, False
        thread_id = _clean(message.get("thread_id"), 500) or message_id
        timestamp = _clean(message.get("timestamp"), 80) or _now()
        subject = _clean(message.get("subject"), 300)
        body = _clean(message.get("body"), 20000)
        preview = _clean(message.get("preview"), 500) or body[:200]
        to_list = message.get("to") if isinstance(message.get("to"), list) else []
        now = _now()
        try:
            with closing(connect(self.path)) as connection:
                cursor = connection.execute(
                    "INSERT OR IGNORE INTO email_messages"
                    " (id, message_id, thread_id, direction, from_email, from_name,"
                    "  to_emails, subject, body, preview, timestamp, in_reply_to,"
                    "  auto_reply, auto_reply_status, auto_reply_error, labels,"
                    "  matched_company_id, matched_company_name, matched_user_id,"
                    "  created_at, updated_at)"
                    " VALUES (?, ?, ?, 'inbound', ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, NULL, ?, ?, ?, ?, ?, ?)",
                    (
                        uuid4().hex,
                        message_id,
                        thread_id,
                        _clean(message.get("from_email"), 254).lower(),
                        _clean(message.get("from_name"), 120),
                        json.dumps([str(item) for item in to_list[:50]], ensure_ascii=True),
                        subject,
                        body,
                        preview,
                        timestamp,
                        _clean(message.get("in_reply_to"), 500) or None,
                        auto_reply_status if auto_reply_status in AUTO_REPLY_STATUSES else "pending",
                        _labels(message.get("labels")),
                        match.get("company_id"),
                        match.get("company_name") or None,
                        match.get("user_id") or LOCAL_USER_ID,
                        now,
                        now,
                    ),
                )
                connection.commit()
                if cursor.rowcount == 0:
                    # Another poll inserted the same provider message first.
                    existing = self.get_message(message_id)
                    if existing is not None:
                        return existing, False
        except Exception:
            # A concurrent poll may have inserted the same provider message.
            existing = self.get_message(message_id)
            if existing is not None:
                return existing, False
            raise
        self._upsert_thread(
            thread_id=thread_id,
            subject=subject,
            counterparty_email=_clean(message.get("from_email"), 254).lower(),
            counterparty_name=_clean(message.get("from_name"), 120),
            timestamp=timestamp,
            direction="inbound",
            match=match,
            increment_unread=True,
        )
        saved = self.get_message(message_id)
        if saved is None:  # pragma: no cover - insert just succeeded
            raise RuntimeError("The inbound message could not be read after saving.")
        return saved, True

    def record_outbound(
        self,
        *,
        thread_id: str,
        message_id: str,
        from_email: str,
        to: list[str],
        subject: str,
        body: str,
        timestamp: str | None = None,
        auto_reply: bool = False,
        in_reply_to: str | None = None,
        company_id: str | None = None,
        company_name: str | None = None,
        user_id: str | None = None,
    ) -> dict[str, Any]:
        """Store one outgoing AgentMail message in the shared conversation view."""
        thread = _clean(thread_id, 500)
        provider_id = _clean(message_id, 500)
        if not provider_id:
            raise ValueError("An outbound AgentMail message needs a message id.")
        if not thread:
            thread = provider_id
        existing = self.get_message(provider_id)
        if existing is not None:
            return existing
        stamp = timestamp or _now()
        to_list = [str(item) for item in to if str(item).strip()]
        counterparty = to_list[0] if to_list else ""
        match = {
            "company_id": company_id,
            "company_name": company_name or "",
            "user_id": user_id or LOCAL_USER_ID,
        }
        if not company_id and counterparty:
            matched = self.match_recipient(counterparty)
            company_id = matched.get("company_id")
            company_name = matched.get("company_name") or ""
            match = matched
        now = _now()
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT OR IGNORE INTO email_messages"
                " (id, message_id, thread_id, direction, from_email, from_name,"
                "  to_emails, subject, body, preview, timestamp, in_reply_to,"
                "  auto_reply, auto_reply_status, auto_reply_error, labels,"
                "  matched_company_id, matched_company_name, matched_user_id,"
                "  created_at, updated_at)"
                " VALUES (?, ?, ?, 'outbound', ?, ?, ?, ?, ?, ?, ?, ?, ?, 'not_applicable', NULL, '[]', ?, ?, ?, ?, ?)",
                (
                    uuid4().hex,
                    provider_id,
                    thread,
                    _clean(from_email, 254).lower(),
                    OWNER_EMAIL_NAME,
                    json.dumps(to_list[:50], ensure_ascii=True),
                    _clean(subject, 300),
                    _clean(body, 20000),
                    _clean(body, 500)[:200],
                    stamp,
                    _clean(in_reply_to, 500) or None,
                    1 if auto_reply else 0,
                    company_id,
                    company_name or None,
                    user_id or LOCAL_USER_ID,
                    now,
                    now,
                ),
            )
            connection.commit()
        self._upsert_thread(
            thread_id=thread,
            subject=_clean(subject, 300),
            counterparty_email=counterparty,
            counterparty_name="",
            timestamp=stamp,
            direction="outbound",
            match=match,
            increment_unread=False,
        )
        saved = self.get_message(provider_id)
        if saved is None:  # pragma: no cover
            raise RuntimeError("The outbound message could not be read after saving.")
        return saved

    def messages_for_thread(self, thread_id: str) -> list[dict[str, Any]]:
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT * FROM email_messages WHERE thread_id = ?"
                " ORDER BY timestamp ASC, rowid ASC LIMIT 200",
                (thread_id,),
            ).fetchall()
        return [_row_message(row) for row in rows]

    def get_thread(self, thread_id: str) -> dict[str, Any] | None:
        row = self.get_thread_row(thread_id)
        if row is None:
            return None
        return _row_thread(row, self.messages_for_thread(thread_id))

    def recent_messages(self, limit: int = 200) -> list[dict[str, Any]]:
        """Newest stored inbox messages across threads, for scheduled checks."""
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT * FROM email_messages"
                " ORDER BY updated_at DESC, rowid DESC LIMIT ?",
                (max(1, min(int(limit), 500)),),
            ).fetchall()
        return [_row_message(row) for row in rows]

    def list_threads(self, limit: int = 50) -> list[dict[str, Any]]:
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT * FROM email_threads"
                " ORDER BY last_message_at DESC, updated_at DESC LIMIT ?",
                (max(1, min(int(limit), 100)),),
            ).fetchall()
        return [_row_thread(row, self.messages_for_thread(row["thread_id"])) for row in rows]

    def mark_thread_read(self, thread_id: str) -> None:
        with closing(connect(self.path)) as connection:
            connection.execute(
                "UPDATE email_threads SET unread_count = 0, updated_at = ?"
                " WHERE thread_id = ?",
                (_now(), thread_id),
            )
            connection.commit()

    # ------------------------------------------------------------ auto reply
    def claim_auto_reply(
        self, message_id: str, *, allow_statuses: tuple[str, ...] = ("pending", "failed")
    ) -> bool:
        allowed = tuple(status for status in allow_statuses if status in AUTO_REPLY_STATUSES)
        if not allowed:
            return False
        placeholders = ", ".join("?" for _ in allowed)
        with closing(connect(self.path)) as connection:
            cursor = connection.execute(
                "UPDATE email_messages SET auto_reply_status = 'processing',"
                " auto_reply_error = NULL, updated_at = ?"
                f" WHERE message_id = ? AND direction = 'inbound'"
                f" AND auto_reply_status IN ({placeholders})",
                (_now(), message_id, *allowed),
            )
            connection.commit()
        return cursor.rowcount > 0

    def finish_auto_reply(
        self,
        message_id: str,
        status: str,
        *,
        reply_email_id: str | None = None,
        reply_message_id: str | None = None,
        error: str | None = None,
    ) -> None:
        cleaned_status = status if status in AUTO_REPLY_STATUSES else "failed"
        with closing(connect(self.path)) as connection:
            connection.execute(
                "UPDATE email_messages SET auto_reply_status = ?, auto_reply_error = ?,"
                " reply_email_id = COALESCE(?, reply_email_id),"
                " reply_message_id = COALESCE(?, reply_message_id), updated_at = ?"
                " WHERE message_id = ? AND direction = 'inbound'",
                (
                    cleaned_status,
                    (error or "")[:1000] or None,
                    reply_email_id,
                    reply_message_id,
                    _now(),
                    message_id,
                ),
            )
            connection.commit()

    # ------------------------------------------------------------- sync state
    def get_sync_state(self) -> dict[str, Any]:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT value, updated_at FROM app_settings WHERE name = ?",
                (SYNC_SETTING_NAME,),
            ).fetchone()
        if row is None:
            return {
                "last_checked_at": None,
                "last_error": None,
                "last_new_messages": 0,
                "last_auto_replied": 0,
            }
        try:
            data = json.loads(row["value"])
        except (TypeError, ValueError):
            data = {}
        if not isinstance(data, dict):
            data = {}
        return {
            "last_checked_at": data.get("last_checked_at"),
            "last_error": data.get("last_error"),
            "last_new_messages": int(data.get("last_new_messages") or 0),
            "last_auto_replied": int(data.get("last_auto_replied") or 0),
        }

    def set_sync_state(
        self,
        *,
        last_checked_at: str | None = None,
        last_error: str | None = None,
        last_new_messages: int = 0,
        last_auto_replied: int = 0,
    ) -> dict[str, Any]:
        state = {
            "last_checked_at": last_checked_at,
            "last_error": (last_error or "")[:1000] or None,
            "last_new_messages": int(last_new_messages or 0),
            "last_auto_replied": int(last_auto_replied or 0),
        }
        now = _now()
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO app_settings (name, value, updated_at)"
                " VALUES (?, ?, ?)"
                " ON CONFLICT(name) DO UPDATE SET value = excluded.value,"
                " updated_at = excluded.updated_at",
                (SYNC_SETTING_NAME, json.dumps(state, ensure_ascii=True), now),
            )
            connection.commit()
        return state
