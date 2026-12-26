"""Storage and rules for monthly client add-ons.

One client row holds a local business and its add-on settings. The four
add-ons keep their own tables: missed-call text-backs, booked appointments,
review requests and social posts. Every read and write is scoped to one owner
account, except the public widget lookups by the client's random widget key.
"""

from __future__ import annotations

import json
import re
import secrets
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.db import LOCAL_USER_ID, connect, initialize

DEFAULT_MISSED_TEMPLATE = (
    "Hi, this is {business}. Sorry we missed your call. Reply here and we will "
    "help you book a time."
)
REVIEW_STATUSES = ("queued", "sent", "skipped", "failed")
TEXT_STATUSES = ("queued", "sent", "skipped", "failed")
SOCIAL_STATUSES = ("draft", "scheduled", "skipped")
CALL_OUTCOMES = ("in_progress", "booked", "info_given", "asked_for_human", "missed", "failed")
CALL_STATUSES = ("in_progress", "completed")
RECEPTIONIST_VOICES = ("", "edge", "omnivoice", "elevenlabs", "provider")
DEFAULT_BOOKING_RULES = (
    "Book only the open slots from the bookings list. "
    "Hand off urgent calls, complaints and anything off-script to a person."
)
MAX_SLOTS = 40
MAX_POSTS_PER_MONTH = 31
_URL_PATTERN = re.compile(r"^https?://[^\s]+$", re.IGNORECASE)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _clean(value: str | None, limit: int) -> str:
    return " ".join((value or "").split())[:limit]


def _clean_url(value: str | None) -> str:
    url = (value or "").strip()
    if not url:
        return ""
    if not _URL_PATTERN.match(url):
        raise ValueError("The Google review link must start with http:// or https://.")
    return url[:500]


def _clean_slots(value: Any) -> list[str]:
    if isinstance(value, str):
        raw = value.splitlines()
    elif isinstance(value, list):
        raw = [str(item) for item in value]
    else:
        raw = []
    slots: list[str] = []
    seen: set[str] = set()
    for item in raw:
        cleaned = " ".join(str(item).split())[:80]
        if not cleaned:
            continue
        key = cleaned.lower()
        if key in seen:
            continue
        seen.add(key)
        slots.append(cleaned)
        if len(slots) >= MAX_SLOTS:
            break
    return slots


def _slots_from_json(value: Any) -> list[str]:
    try:
        parsed = json.loads(str(value or "[]"))
    except ValueError:
        parsed = []
    if not isinstance(parsed, list):
        return []
    return [str(item) for item in parsed if str(item).strip()]


def _client(row: Any) -> dict[str, Any]:
    data = dict(row)
    data["booking_slots"] = _slots_from_json(data.pop("booking_slots_json", "[]"))
    data["site_id"] = data.get("site_id") or None
    data["widget_key"] = str(data.get("widget_key") or "")
    data["missed_call_template"] = str(
        data.get("missed_call_template") or DEFAULT_MISSED_TEMPLATE
    )
    data["google_review_url"] = str(data.get("google_review_url") or "")
    data["phone"] = str(data.get("phone") or "")
    data["site_info"] = str(data.get("site_info") or "")
    return data


def _new_key() -> str:
    return "cx_" + secrets.token_hex(12)


def _row(row: Any) -> dict[str, Any]:
    return dict(row)


class ClientAddonsStore:
    """SQLite or Turso storage for client add-ons."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        initialize(self.path)

    # ------------------------------------------------------------- clients
    def list_clients(self, user_id: str = LOCAL_USER_ID) -> list[dict[str, Any]]:
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT * FROM addon_clients WHERE user_id = ?"
                " ORDER BY updated_at DESC, rowid DESC LIMIT 200",
                (user_id,),
            ).fetchall()
        return [_client(row) for row in rows]

    def get_client(
        self, client_id: str, user_id: str = LOCAL_USER_ID
    ) -> dict[str, Any] | None:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT * FROM addon_clients WHERE id = ? AND user_id = ?",
                (client_id, user_id),
            ).fetchone()
        return _client(row) if row is not None else None

    def get_client_by_key(self, widget_key: str) -> dict[str, Any] | None:
        key = (widget_key or "").strip()
        if not key:
            return None
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT * FROM addon_clients WHERE widget_key = ?", (key,)
            ).fetchone()
        return _client(row) if row is not None else None

    def create_client(
        self,
        user_id: str = LOCAL_USER_ID,
        *,
        name: str,
        phone: str | None = None,
        google_review_url: str | None = None,
        missed_call_template: str | None = None,
        booking_slots: Any = None,
        site_info: str | None = None,
        site_id: str | None = None,
    ) -> dict[str, Any]:
        cleaned_name = _clean(name, 120)
        if not cleaned_name:
            raise ValueError("A client needs a business name.")
        template = _clean(missed_call_template, 600) or DEFAULT_MISSED_TEMPLATE
        slots = _clean_slots(booking_slots)
        client_id = uuid4().hex
        timestamp = _now()
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO addon_clients (id, user_id, name, site_id, phone,"
                " google_review_url, missed_call_template, booking_slots_json,"
                " site_info, widget_key, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    client_id,
                    user_id,
                    cleaned_name,
                    (site_id or "").strip()[:64] or None,
                    _clean(phone, 40),
                    _clean_url(google_review_url),
                    template,
                    json.dumps(slots, ensure_ascii=False),
                    _clean(site_info, 8000),
                    _new_key(),
                    timestamp,
                    timestamp,
                ),
            )
            connection.commit()
        client = self.get_client(client_id, user_id)
        if client is None:  # pragma: no cover - insert just succeeded
            raise RuntimeError("The client could not be read after saving.")
        return client

    def update_client(
        self, client_id: str, user_id: str = LOCAL_USER_ID, **fields: Any
    ) -> dict[str, Any]:
        current = self.get_client(client_id, user_id)
        if current is None:
            raise LookupError("That client is not in your account.")
        sets: list[str] = []
        values: list[Any] = []

        def add(column: str, value: Any) -> None:
            sets.append(f"{column} = ?")
            values.append(value)

        if "name" in fields and fields["name"] is not None:
            name = _clean(fields["name"], 120)
            if not name:
                raise ValueError("A client needs a business name.")
            add("name", name)
        if "phone" in fields and fields["phone"] is not None:
            add("phone", _clean(fields["phone"], 40))
        if "google_review_url" in fields and fields["google_review_url"] is not None:
            add("google_review_url", _clean_url(fields["google_review_url"]))
        if "missed_call_template" in fields and fields["missed_call_template"] is not None:
            template = _clean(fields["missed_call_template"], 600)
            add("missed_call_template", template or DEFAULT_MISSED_TEMPLATE)
        if "booking_slots" in fields and fields["booking_slots"] is not None:
            add(
                "booking_slots_json",
                json.dumps(_clean_slots(fields["booking_slots"]), ensure_ascii=False),
            )
        if "site_info" in fields and fields["site_info"] is not None:
            add("site_info", _clean(fields["site_info"], 8000))
        if "site_id" in fields and fields["site_id"] is not None:
            add("site_id", (str(fields["site_id"]) or "").strip()[:64] or None)
        if not sets:
            return current
        timestamp = _now()
        sets.append("updated_at = ?")
        values.append(timestamp)
        values.extend([client_id, user_id])
        with closing(connect(self.path)) as connection:
            connection.execute(
                f"UPDATE addon_clients SET {', '.join(sets)}"
                " WHERE id = ? AND user_id = ?",
                tuple(values),
            )
            connection.commit()
        return self.get_client(client_id, user_id)  # type: ignore[return-value]

    def delete_client(self, client_id: str, user_id: str = LOCAL_USER_ID) -> bool:
        with closing(connect(self.path)) as connection:
            connection.execute(
                "DELETE FROM addon_bookings WHERE client_id = ? AND user_id = ?",
                (client_id, user_id),
            )
            connection.execute(
                "DELETE FROM addon_review_requests WHERE client_id = ? AND user_id = ?",
                (client_id, user_id),
            )
            connection.execute(
                "DELETE FROM addon_social_posts WHERE client_id = ? AND user_id = ?",
                (client_id, user_id),
            )
            connection.execute(
                "DELETE FROM addon_calls WHERE client_id = ? AND user_id = ?",
                (client_id, user_id),
            )
            connection.execute(
                "DELETE FROM addon_receptionist_settings"
                " WHERE client_id = ? AND user_id = ?",
                (client_id, user_id),
            )
            connection.execute(
                "UPDATE addon_missed_calls SET client_id = NULL"
                " WHERE client_id = ? AND user_id = ?",
                (client_id, user_id),
            )
            cursor = connection.execute(
                "DELETE FROM addon_clients WHERE id = ? AND user_id = ?",
                (client_id, user_id),
            )
            connection.commit()
        return cursor.rowcount > 0

    # ------------------------------------------------------------ bookings
    def list_bookings(
        self, user_id: str = LOCAL_USER_ID, client_id: str | None = None
    ) -> list[dict[str, Any]]:
        query = "SELECT * FROM addon_bookings WHERE user_id = ?"
        params: list[Any] = [user_id]
        if client_id:
            query += " AND client_id = ?"
            params.append(client_id)
        query += " ORDER BY created_at DESC, rowid DESC LIMIT 200"
        with closing(connect(self.path)) as connection:
            rows = connection.execute(query, tuple(params)).fetchall()
        return [_row(row) for row in rows]

    def available_slots(self, client: dict[str, Any]) -> list[str]:
        booked = {
            str(item["slot"]).strip().lower()
            for item in self.list_bookings(str(client.get("user_id") or ""), client["id"])
            if item.get("status") == "booked"
        }
        return [
            slot
            for slot in _clean_slots(client.get("booking_slots"))
            if slot.lower() not in booked
        ]

    def create_booking(
        self,
        client: dict[str, Any],
        *,
        customer_name: str,
        slot: str,
        customer_phone: str = "",
        customer_email: str = "",
        service: str = "",
        notes: str = "",
    ) -> dict[str, Any]:
        name = _clean(customer_name, 120)
        chosen = _clean(slot, 80)
        if not name:
            raise ValueError("Add your name so the business knows who is coming.")
        if not chosen:
            raise ValueError("Choose an available time first.")
        available = self.available_slots(client)
        if not available:
            raise ValueError("No booking slots are open right now. Please call the business.")
        match = next(
            (item for item in available if item.lower() == chosen.lower()), None
        )
        if match is None:
            raise ValueError("That time is no longer available. Choose another slot.")
        booking_id = uuid4().hex
        timestamp = _now()
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO addon_bookings (id, client_id, user_id, customer_name,"
                " customer_phone, customer_email, service, slot, notes, status,"
                " created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'booked', ?)",
                (
                    booking_id,
                    client["id"],
                    client["user_id"],
                    name,
                    _clean(customer_phone, 40),
                    _clean(customer_email, 200),
                    _clean(service, 160),
                    match,
                    _clean(notes, 1000),
                    timestamp,
                ),
            )
            connection.commit()
            row = connection.execute(
                "SELECT * FROM addon_bookings WHERE id = ?", (booking_id,)
            ).fetchone()
        return _row(row) if row is not None else {}

    # --------------------------------------------------------- missed calls
    def list_missed_calls(
        self, user_id: str = LOCAL_USER_ID, client_id: str | None = None
    ) -> list[dict[str, Any]]:
        query = "SELECT * FROM addon_missed_calls WHERE user_id = ?"
        params: list[Any] = [user_id]
        if client_id:
            query += " AND client_id = ?"
            params.append(client_id)
        query += " ORDER BY created_at DESC, rowid DESC LIMIT 200"
        with closing(connect(self.path)) as connection:
            rows = connection.execute(query, tuple(params)).fetchall()
        return [_row(row) for row in rows]

    def record_missed_call(
        self,
        client: dict[str, Any],
        *,
        provider: str,
        from_number: str,
        to_number: str,
        call_status: str,
        message: str,
        status: str,
        error: str = "",
        provider_message_id: str = "",
    ) -> dict[str, Any]:
        if status not in TEXT_STATUSES:
            raise ValueError("That text-back status is not allowed.")
        call_id = uuid4().hex
        timestamp = _now()
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO addon_missed_calls (id, client_id, user_id, provider,"
                " from_number, to_number, call_status, message, status, error,"
                " provider_message_id, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    call_id,
                    client["id"],
                    client["user_id"],
                    _clean(provider, 40),
                    _clean(from_number, 60),
                    _clean(to_number, 60),
                    _clean(call_status, 40) or "missed",
                    _clean(message, 1000),
                    status,
                    _clean(error, 400),
                    _clean(provider_message_id, 120),
                    timestamp,
                    timestamp,
                ),
            )
            connection.commit()
            row = connection.execute(
                "SELECT * FROM addon_missed_calls WHERE id = ?", (call_id,)
            ).fetchone()
        return _row(row) if row is not None else {}

    # ----------------------------------------------------- review requests
    def list_review_requests(
        self, user_id: str = LOCAL_USER_ID, client_id: str | None = None
    ) -> list[dict[str, Any]]:
        query = "SELECT * FROM addon_review_requests WHERE user_id = ?"
        params: list[Any] = [user_id]
        if client_id:
            query += " AND client_id = ?"
            params.append(client_id)
        query += " ORDER BY created_at DESC, rowid DESC LIMIT 200"
        with closing(connect(self.path)) as connection:
            rows = connection.execute(query, tuple(params)).fetchall()
        return [_row(row) for row in rows]

    def create_review_request(
        self,
        client: dict[str, Any],
        *,
        customer_name: str,
        customer_phone: str,
        job_note: str,
        message: str,
        google_review_url: str,
        status: str,
        error: str = "",
        provider_message_id: str = "",
        sent_at: str | None = None,
    ) -> dict[str, Any]:
        if status not in REVIEW_STATUSES:
            raise ValueError("That review request status is not allowed.")
        request_id = uuid4().hex
        timestamp = _now()
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO addon_review_requests (id, client_id, user_id,"
                " customer_name, customer_phone, job_note, message,"
                " google_review_url, status, error, provider_message_id,"
                " created_at, updated_at, sent_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    request_id,
                    client["id"],
                    client["user_id"],
                    _clean(customer_name, 120),
                    _clean(customer_phone, 40),
                    _clean(job_note, 1000),
                    _clean(message, 1000),
                    google_review_url,
                    status,
                    _clean(error, 400),
                    _clean(provider_message_id, 120),
                    timestamp,
                    timestamp,
                    sent_at,
                ),
            )
            connection.commit()
            row = connection.execute(
                "SELECT * FROM addon_review_requests WHERE id = ?", (request_id,)
            ).fetchone()
        return _row(row) if row is not None else {}

    # --------------------------------------------------------- social posts
    def list_social_posts(
        self, user_id: str = LOCAL_USER_ID, client_id: str | None = None
    ) -> list[dict[str, Any]]:
        query = "SELECT * FROM addon_social_posts WHERE user_id = ?"
        params: list[Any] = [user_id]
        if client_id:
            query += " AND client_id = ?"
            params.append(client_id)
        query += " ORDER BY post_date ASC, rowid ASC LIMIT 200"
        with closing(connect(self.path)) as connection:
            rows = connection.execute(query, tuple(params)).fetchall()
        return [_row(row) for row in rows]

    def save_social_posts(
        self, user_id: str, client_id: str, posts: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        if not posts:
            raise ValueError("There are no posts to save.")
        if len(posts) > MAX_POSTS_PER_MONTH:
            raise ValueError("A month plan can hold at most 31 posts.")
        batch_id = uuid4().hex
        timestamp = _now()
        saved_ids: list[str] = []
        with closing(connect(self.path)) as connection:
            for item in posts:
                post_id = uuid4().hex
                saved_ids.append(post_id)
                connection.execute(
                    "INSERT INTO addon_social_posts (id, client_id, user_id,"
                    " batch_id, post_date, platform, caption, image_prompt,"
                    " status, created_at, updated_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'draft', ?, ?)",
                    (
                        post_id,
                        client_id,
                        user_id,
                        batch_id,
                        str(item.get("post_date") or "")[:10],
                        _clean(item.get("platform"), 40) or "general",
                        _clean(item.get("caption"), 2000),
                        _clean(item.get("image_prompt"), 800),
                        timestamp,
                        timestamp,
                    ),
                )
            connection.commit()
        posts_by_id = {
            item["id"]: item for item in self.list_social_posts(user_id, client_id)
        }
        return [posts_by_id[post_id] for post_id in saved_ids if post_id in posts_by_id]

    def get_social_post(
        self, post_id: str, user_id: str = LOCAL_USER_ID
    ) -> dict[str, Any] | None:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT * FROM addon_social_posts WHERE id = ? AND user_id = ?",
                (post_id, user_id),
            ).fetchone()
        return _row(row) if row is not None else None

    def update_social_post(
        self, post_id: str, user_id: str = LOCAL_USER_ID, **fields: Any
    ) -> dict[str, Any]:
        current = self.get_social_post(post_id, user_id)
        if current is None:
            raise LookupError("That social post is not in your account.")
        sets: list[str] = []
        values: list[Any] = []
        if "caption" in fields and fields["caption"] is not None:
            caption = _clean(fields["caption"], 2000)
            if not caption:
                raise ValueError("A post needs a caption.")
            sets.append("caption = ?")
            values.append(caption)
        if "image_prompt" in fields and fields["image_prompt"] is not None:
            sets.append("image_prompt = ?")
            values.append(_clean(fields["image_prompt"], 800))
        if "post_date" in fields and fields["post_date"] is not None:
            sets.append("post_date = ?")
            values.append(str(fields["post_date"])[:10])
        if "status" in fields and fields["status"] is not None:
            status = str(fields["status"])
            if status not in SOCIAL_STATUSES:
                raise ValueError("That social post status is not allowed.")
            sets.append("status = ?")
            values.append(status)
        if "image_asset_id" in fields and fields["image_asset_id"] is not None:
            sets.append("image_asset_id = ?")
            values.append(str(fields["image_asset_id"])[:80])
        if "image_url" in fields and fields["image_url"] is not None:
            sets.append("image_url = ?")
            values.append(str(fields["image_url"])[:500])
        if "image_error" in fields and fields["image_error"] is not None:
            sets.append("image_error = ?")
            values.append(_clean(fields["image_error"], 400))
        if not sets:
            return current
        timestamp = _now()
        sets.append("updated_at = ?")
        values.append(timestamp)
        values.extend([post_id, user_id])
        with closing(connect(self.path)) as connection:
            connection.execute(
                f"UPDATE addon_social_posts SET {', '.join(sets)}"
                " WHERE id = ? AND user_id = ?",
                tuple(values),
            )
            connection.commit()
        return self.get_social_post(post_id, user_id)  # type: ignore[return-value]

    # ------------------------------------------------- voice receptionist
    def get_receptionist(
        self, client_id: str, user_id: str = LOCAL_USER_ID
    ) -> dict[str, Any] | None:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT * FROM addon_receptionist_settings"
                " WHERE client_id = ? AND user_id = ?",
                (client_id, user_id),
            ).fetchone()
        return _row(row) if row is not None else None

    def list_receptionists(
        self, user_id: str = LOCAL_USER_ID
    ) -> list[dict[str, Any]]:
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT * FROM addon_receptionist_settings"
                " WHERE user_id = ? ORDER BY updated_at DESC",
                (user_id,),
            ).fetchall()
        return [_row(row) for row in rows]

    def upsert_receptionist(
        self,
        client: dict[str, Any],
        *,
        enabled: bool,
        greeting: str | None = None,
        booking_rules: str | None = None,
        voice_provider: str | None = None,
    ) -> dict[str, Any]:
        user_id = str(client.get("user_id") or LOCAL_USER_ID)
        client_id = str(client["id"])
        current = self.get_receptionist(client_id, user_id) or {}
        name = str(client.get("name") or "the business")
        default_greeting = (
            f"Thank you for calling {name}. How can I help you today? "
            "You can ask a question or book an appointment."
        )
        next_greeting = (
            _clean(greeting, 600) if greeting is not None else str(current.get("greeting") or "")
        ) or default_greeting
        next_rules = (
            _clean(booking_rules, 1000)
            if booking_rules is not None
            else str(current.get("booking_rules") or DEFAULT_BOOKING_RULES)
        ) or DEFAULT_BOOKING_RULES
        next_voice = (
            (voice_provider or "").strip().lower()
            if voice_provider is not None
            else str(current.get("voice_provider") or "")
        )
        if next_voice not in RECEPTIONIST_VOICES:
            raise ValueError("That voice provider is not allowed.")
        timestamp = _now()
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO addon_receptionist_settings (client_id, user_id,"
                " enabled, greeting, booking_rules, voice_provider, created_at,"
                " updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT(client_id) DO UPDATE SET enabled = excluded.enabled,"
                " greeting = excluded.greeting, booking_rules = excluded.booking_rules,"
                " voice_provider = excluded.voice_provider,"
                " updated_at = excluded.updated_at",
                (
                    client_id,
                    user_id,
                    1 if enabled else 0,
                    next_greeting,
                    next_rules,
                    next_voice,
                    timestamp,
                    timestamp,
                ),
            )
            connection.commit()
        return self.get_receptionist(client_id, user_id) or {}

    # --------------------------------------------------------- call log
    def _decode_call(self, row: Any) -> dict[str, Any]:
        item = _row(row)
        try:
            transcript = json.loads(str(item.get("transcript_json") or "[]"))
        except json.JSONDecodeError:
            transcript = []
        try:
            state = json.loads(str(item.get("state_json") or "{}"))
        except json.JSONDecodeError:
            state = {}
        item["transcript"] = transcript if isinstance(transcript, list) else []
        item["state"] = state if isinstance(state, dict) else {}
        return item

    def create_call(
        self,
        client: dict[str, Any],
        *,
        provider: str,
        call_sid: str = "",
        caller_number: str = "",
        to_number: str = "",
        outcome: str = "in_progress",
        status: str = "in_progress",
        action_text: str = "",
        transcript: list[dict[str, str]] | None = None,
        state: dict[str, Any] | None = None,
        ended_at: str | None = None,
        error: str = "",
    ) -> dict[str, Any]:
        if outcome not in CALL_OUTCOMES:
            raise ValueError("That call outcome is not allowed.")
        if status not in CALL_STATUSES:
            raise ValueError("That call status is not allowed.")
        call_id = uuid4().hex
        timestamp = _now()
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO addon_calls (id, client_id, user_id, provider, call_sid,"
                " caller_number, to_number, started_at, ended_at, outcome, status,"
                " action_text, transcript_json, state_json, error, created_at,"
                " updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    call_id,
                    client["id"],
                    str(client.get("user_id") or LOCAL_USER_ID),
                    _clean(provider, 20),
                    (call_sid or "").strip()[:120],
                    _clean(caller_number, 40),
                    _clean(to_number, 40),
                    timestamp,
                    ended_at,
                    outcome,
                    status,
                    _clean(action_text, 400),
                    json.dumps(transcript or [], ensure_ascii=False),
                    json.dumps(state or {}, ensure_ascii=False),
                    _clean(error, 400),
                    timestamp,
                    timestamp,
                ),
            )
            connection.commit()
            row = connection.execute(
                "SELECT * FROM addon_calls WHERE id = ?", (call_id,)
            ).fetchone()
        return self._decode_call(row) if row is not None else {}

    def get_call_by_sid(self, call_sid: str) -> dict[str, Any] | None:
        sid = (call_sid or "").strip()
        if not sid:
            return None
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT * FROM addon_calls WHERE call_sid = ?", (sid,)
            ).fetchone()
        return self._decode_call(row) if row is not None else None

    def get_call(
        self, call_id: str, user_id: str = LOCAL_USER_ID
    ) -> dict[str, Any] | None:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT * FROM addon_calls WHERE id = ? AND user_id = ?",
                (call_id, user_id),
            ).fetchone()
        return self._decode_call(row) if row is not None else None

    def list_calls(
        self, user_id: str = LOCAL_USER_ID, client_id: str | None = None
    ) -> list[dict[str, Any]]:
        query = "SELECT * FROM addon_calls WHERE user_id = ?"
        params: list[Any] = [user_id]
        if client_id:
            query += " AND client_id = ?"
            params.append(client_id)
        query += " ORDER BY started_at DESC, rowid DESC LIMIT 200"
        with closing(connect(self.path)) as connection:
            rows = connection.execute(query, tuple(params)).fetchall()
        return [self._decode_call(row) for row in rows]

    def update_call(
        self, call_id: str, user_id: str = LOCAL_USER_ID, **fields: Any
    ) -> dict[str, Any]:
        current = self.get_call(call_id, user_id)
        if current is None:
            raise LookupError("That call is not in your account.")
        sets: list[str] = []
        values: list[Any] = []
        if "outcome" in fields and fields["outcome"] is not None:
            outcome = str(fields["outcome"])
            if outcome not in CALL_OUTCOMES:
                raise ValueError("That call outcome is not allowed.")
            sets.append("outcome = ?")
            values.append(outcome)
        if "status" in fields and fields["status"] is not None:
            status = str(fields["status"])
            if status not in CALL_STATUSES:
                raise ValueError("That call status is not allowed.")
            sets.append("status = ?")
            values.append(status)
        if "caller_number" in fields and fields["caller_number"] is not None:
            sets.append("caller_number = ?")
            values.append(_clean(fields["caller_number"], 40))
        if "ended_at" in fields and fields["ended_at"] is not None:
            sets.append("ended_at = ?")
            values.append(str(fields["ended_at"])[:40])
        if "action_text" in fields and fields["action_text"] is not None:
            sets.append("action_text = ?")
            values.append(_clean(fields["action_text"], 400))
        if "error" in fields and fields["error"] is not None:
            sets.append("error = ?")
            values.append(_clean(fields["error"], 400))
        if "transcript" in fields and fields["transcript"] is not None:
            sets.append("transcript_json = ?")
            values.append(json.dumps(fields["transcript"], ensure_ascii=False))
        if "state" in fields and fields["state"] is not None:
            sets.append("state_json = ?")
            values.append(json.dumps(fields["state"], ensure_ascii=False))
        if not sets:
            return current
        timestamp = _now()
        sets.append("updated_at = ?")
        values.append(timestamp)
        values.extend([call_id, user_id])
        with closing(connect(self.path)) as connection:
            connection.execute(
                f"UPDATE addon_calls SET {', '.join(sets)}"
                " WHERE id = ? AND user_id = ?",
                tuple(values),
            )
            connection.commit()
        return self.get_call(call_id, user_id)  # type: ignore[return-value]
