"""Reminders that let Nexus speak first.

A reminder is parsed from normal chat, stored with its conversation and due
time, and delivered by a small background scheduler. The scheduler writes a
real assistant message into the conversation and marks it unread, so the web
page can show and speak it without any new user message.

Delivery is atomic: a reminder is claimed with a conditional UPDATE inside the
same transaction that inserts the message. Two schedulers, or a scheduler that
runs while the API is also writing, can never deliver the same reminder twice.

A fixed sentence is enough for delivery, so none of this calls a model.
"""

from __future__ import annotations

import logging
import re
import threading
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.db import LOCAL_USER_ID, connect, initialize
from app.services.clock import now_utc as clock_now_utc
from app.services.push_service import PushService

logger = logging.getLogger(__name__)

LATE_AFTER_SECONDS = 10
SCHEDULER_INTERVAL_SECONDS = 5.0

RELATIVE = re.compile(
    r"^remind me in (\d{1,4})\s*(minutes?|mins?|hours?|hrs?)\s+to\s+(.+)$",
    re.IGNORECASE,
)
ABSOLUTE = re.compile(
    r"^remind me(?:\s+(today|tomorrow|next\s+"
    r"(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)))?\s+at\s+"
    r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\s+to\s+(.+)$",
    re.IGNORECASE,
)
WEEKDAYS = {
    "monday": 0,
    "tuesday": 1,
    "wednesday": 2,
    "thursday": 3,
    "friday": 4,
    "saturday": 5,
    "sunday": 6,
}
PLEASE = re.compile(r"^please\s+", re.IGNORECASE)


@dataclass
class ParsedReminder:
    text: str
    due_at: datetime
    timezone: str


def _now_utc() -> datetime:
    return clock_now_utc()


def _as_utc(moment: datetime) -> datetime:
    if moment.tzinfo is None:
        return moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def _iso(moment: datetime) -> str:
    return _as_utc(moment).isoformat(timespec="seconds")


def _clock(moment: datetime) -> str:
    return moment.strftime("%I:%M %p").lstrip("0")


def zone_for(name: str | None) -> ZoneInfo:
    """Return the user's zone, or UTC when the browser sends nothing usable."""
    if name:
        try:
            return ZoneInfo(name)
        except (ZoneInfoNotFoundError, ValueError):
            pass
    return ZoneInfo("UTC")


def looks_like_reminder(text: str) -> bool:
    cleaned = PLEASE.sub("", text.strip())
    return cleaned.casefold().startswith("remind me")


def format_when(local_due: datetime, local_now: datetime) -> str:
    days = (local_due.date() - local_now.date()).days
    if days == 0:
        day = "today"
    elif days == 1:
        day = "tomorrow"
    else:
        day = f"on {local_due:%B} {local_due.day}"
    return f"{day} at {_clock(local_due)}"


def format_late_due(local_due: datetime) -> str:
    return f"{_clock(local_due)} on {local_due:%B} {local_due.day}"


def _clean(text: str) -> str:
    return " ".join(text.split()).strip()


def parse_reminder(
    text: str, now: datetime | None = None, timezone_name: str = "UTC"
) -> ParsedReminder | None:
    """Parse the supported reminder sentences against the real local clock.

    Supported forms:
      remind me in 10 minutes to take the chicken out
      remind me at 6pm to call Sam
      remind me tomorrow at 9am to send the invoice
      remind me tomorrow at 3 to send the invoice
      remind me next friday at 10am to call Sam
    """
    cleaned = PLEASE.sub("", text.strip())
    zone = zone_for(timezone_name)
    now_utc = _as_utc(now or _now_utc())
    local_now = now_utc.astimezone(zone)

    relative = RELATIVE.match(cleaned)
    if relative:
        amount = int(relative.group(1))
        unit = relative.group(2).casefold()
        body = _clean(relative.group(3))
        if not body:
            return None
        minutes = amount * 60 if unit.startswith("h") else amount
        due = now_utc + timedelta(minutes=minutes)
        return ParsedReminder(text=body, due_at=due, timezone=zone.key)

    absolute = ABSOLUTE.match(cleaned)
    if not absolute:
        return None

    day_word = " ".join((absolute.group(1) or "").casefold().split())
    hour = int(absolute.group(2))
    minute = int(absolute.group(3) or 0)
    meridiem = (absolute.group(4) or "").casefold()
    body = _clean(absolute.group(5))
    if not body or minute > 59:
        return None

    if meridiem:
        if hour < 1 or hour > 12:
            return None
        hour = hour % 12 + (12 if meridiem == "pm" else 0)
    elif hour > 23:
        return None

    days_ahead = 0
    if day_word == "tomorrow":
        days_ahead = 1
    elif day_word.startswith("next "):
        target = WEEKDAYS.get(day_word.split(" ", 1)[1])
        if target is None:
            return None
        days_ahead = (target - local_now.weekday()) % 7 or 7

    # A bare hour ("tomorrow at 3") is afternoon/evening for a named day.
    # With no day word, pick the next upcoming occurrence of that hour.
    if not meridiem and 1 <= hour <= 11 and day_word:
        hour += 12

    if not day_word and not meridiem and 1 <= hour <= 11:
        choices: list[datetime] = []
        for day_offset in (0, 1):
            target_date = local_now.date() + timedelta(days=day_offset)
            for candidate_hour in (hour, hour + 12):
                candidate = datetime.combine(
                    target_date, time(candidate_hour, minute), tzinfo=zone
                )
                if candidate > local_now:
                    choices.append(candidate)
        if not choices:
            return None
        candidate = min(choices)
    else:
        target_date = local_now.date() + timedelta(days=days_ahead)
        candidate = datetime.combine(target_date, time(hour, minute), tzinfo=zone)
        if not day_word and candidate <= local_now:
            candidate += timedelta(days=1)
        elif day_word == "today" and candidate <= local_now:
            return None

    return ParsedReminder(
        text=body,
        due_at=candidate.astimezone(timezone.utc),
        timezone=zone.key,
    )


def _late_content(text: str, due_at: datetime, timezone_name: str) -> str:
    local_due = due_at.astimezone(zone_for(timezone_name))
    return (
        f"Reminder: {text}\n\n"
        "This reminder is late. "
        f"It was due at {format_late_due(local_due)}."
    )


class ReminderStore:
    """SQLite-backed reminders and their delivery."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        initialize(self.path)

    def add(
        self,
        conversation_id: str,
        text: str,
        due_at: datetime,
        timezone_name: str,
        user_id: str = LOCAL_USER_ID,
    ) -> dict[str, Any]:
        clean_text = _clean(text)
        timestamp = _iso(_now_utc())
        due_iso = _iso(due_at)
        with closing(connect(self.path)) as connection:
            owner = connection.execute(
                "SELECT user_id FROM conversations WHERE id = ?", (conversation_id,)
            ).fetchone()
            if owner is None or owner["user_id"] != user_id:
                raise LookupError("Conversation not found.")
            cursor = connection.execute(
                "INSERT INTO reminders"
                " (user_id, conversation_id, text, timezone, due_at, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (
                    user_id,
                    conversation_id,
                    clean_text,
                    timezone_name,
                    due_iso,
                    timestamp,
                ),
            )
            connection.commit()
            reminder_id = int(cursor.lastrowid or 0)
        reminder = self.get(reminder_id)
        if reminder is None:  # pragma: no cover - the insert just succeeded
            raise RuntimeError("The reminder could not be read after saving.")
        return reminder

    def get(self, reminder_id: int) -> dict[str, Any] | None:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT * FROM reminders WHERE id = ?", (reminder_id,)
            ).fetchone()
        return dict(row) if row else None

    def list_pending(
        self,
        conversation_id: str | None = None,
        user_id: str = LOCAL_USER_ID,
    ) -> list[dict[str, Any]]:
        query = (
            "SELECT * FROM reminders"
            " WHERE fired_at IS NULL AND cancelled_at IS NULL AND user_id = ?"
        )
        params: tuple[Any, ...] = (user_id,)
        if conversation_id:
            query += " AND conversation_id = ?"
            params += (conversation_id,)
        query += " ORDER BY due_at, id"
        with closing(connect(self.path)) as connection:
            rows = connection.execute(query, params).fetchall()
        return [dict(row) for row in rows]

    def cancel(self, reminder_id: int, user_id: str = LOCAL_USER_ID) -> bool:
        with closing(connect(self.path)) as connection:
            cursor = connection.execute(
                "UPDATE reminders SET cancelled_at = ?"
                " WHERE id = ? AND user_id = ?"
                " AND fired_at IS NULL AND cancelled_at IS NULL",
                (_iso(_now_utc()), reminder_id, user_id),
            )
            connection.commit()
        return cursor.rowcount > 0

    def fire_due(self, now: datetime | None = None) -> list[dict[str, Any]]:
        """Deliver every due reminder exactly once and return what was delivered."""
        now_utc = _as_utc(now or _now_utc())
        now_iso = _iso(now_utc)

        with closing(connect(self.path)) as connection:
            due_ids = [
                int(row["id"])
                for row in connection.execute(
                    "SELECT id FROM reminders"
                    " WHERE fired_at IS NULL AND cancelled_at IS NULL"
                    " AND due_at <= ? ORDER BY due_at, id",
                    (now_iso,),
                ).fetchall()
            ]

        delivered: list[dict[str, Any]] = []
        for reminder_id in due_ids:
            with closing(connect(self.path)) as connection:
                try:
                    # One writer at a time. The conditional UPDATE below is the
                    # second guard: only the transaction that claims the
                    # reminder may insert its message.
                    connection.execute("BEGIN IMMEDIATE")
                    row = connection.execute(
                        "SELECT * FROM reminders WHERE id = ?", (reminder_id,)
                    ).fetchone()
                    if row is None or row["fired_at"] or row["cancelled_at"]:
                        connection.rollback()
                        continue

                    due_at = datetime.fromisoformat(row["due_at"])
                    if due_at.tzinfo is None:
                        due_at = due_at.replace(tzinfo=timezone.utc)
                    if due_at > now_utc:
                        connection.rollback()
                        continue

                    late = (now_utc - due_at).total_seconds() > LATE_AFTER_SECONDS
                    content = (
                        _late_content(row["text"], due_at, row["timezone"])
                        if late
                        else f"Reminder: {row['text']}"
                    )
                    cursor = connection.execute(
                        "INSERT INTO messages"
                        " (conversation_id, role, content, source, unread, created_at)"
                        " VALUES (?, 'assistant', ?, 'reminder', 1, ?)",
                        (row["conversation_id"], content, now_iso),
                    )
                    message_id = int(cursor.lastrowid or 0)
                    claimed = connection.execute(
                        "UPDATE reminders SET fired_at = ?, message_id = ?"
                        " WHERE id = ? AND fired_at IS NULL AND cancelled_at IS NULL",
                        (now_iso, message_id, reminder_id),
                    )
                    if claimed.rowcount != 1:
                        connection.rollback()
                        continue
                    connection.execute(
                        "UPDATE conversations SET updated_at = ? WHERE id = ?",
                        (now_iso, row["conversation_id"]),
                    )
                    connection.commit()
                except Exception:
                    connection.rollback()
                    raise

            delivered.append(
                {
                    **dict(row),
                    "late": late,
                    "content": content,
                    "message_id": message_id,
                    "fired_at": now_iso,
                    "due_at": row["due_at"],
                }
            )

        return delivered


def deliver_due_reminders(
    store: ReminderStore,
    push: PushService,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """Fire due reminders and send each one to the owner's phone."""
    delivered = store.fire_due(now)
    for reminder in delivered:
        try:
            push.send_reminder(reminder)
        except Exception:  # noqa: BLE001 - the reminder is already delivered
            logger.exception(
                "Push delivery failed for reminder %s; the in-page fallback still applies.",
                reminder.get("id"),
            )
    return delivered


def run_reminder_scheduler(
    stop: threading.Event,
    path: str | Path,
    interval: float = SCHEDULER_INTERVAL_SECONDS,
) -> None:
    """Fire due reminders until told to stop. Startup catches up on sleep."""
    store = ReminderStore(path)
    push = PushService(path)
    logger.info("Reminder scheduler started.")
    while not stop.is_set():
        try:
            for reminder in deliver_due_reminders(store, push):
                logger.info(
                    "Reminder %s delivered to conversation %s (late=%s).",
                    reminder["id"],
                    reminder["conversation_id"],
                    reminder["late"],
                )
        except Exception:  # noqa: BLE001 - a scheduler loop must keep running
            logger.exception("Reminder delivery failed; retrying.")
        stop.wait(interval)
