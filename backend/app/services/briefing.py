"""Nexus speaks first.

The original Nexus opened its mouth because something happened, not because
someone typed a command: a durable event woke it, and a scheduled check asked
"what needs attention right now?". This is the smallest honest version of that
idea. The greeting is composed only from state that already exists — the clock,
where the last conversation stopped, and what Nexus remembers — so it needs no
model and cannot invent anything.

Being able to say something true before being asked is the difference between a
friend in the room and a search box.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

NAME = "Hilal"


@dataclass(frozen=True)
class Greeting:
    text: str
    # Which state produced it, so tests and callers can tell an empty greeting
    # from one grounded in a conversation or memory.
    reason: str


def part_of_day(hour: int) -> str:
    if 5 <= hour < 12:
        return "Morning"
    if 12 <= hour < 17:
        return "Afternoon"
    if 17 <= hour < 22:
        return "Evening"
    return "Still up"


def _moment(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _recall_line(now: datetime, conversation: Mapping[str, Any]) -> str | None:
    title = " ".join(str(conversation.get("title") or "").split())
    if not title:
        return None

    when = _moment(conversation.get("updated_at"))
    if when is None:
        return f"Last time we talked it was about “{title}”."
    if when.tzinfo is not None and now.tzinfo is not None:
        when = when.astimezone(now.tzinfo)

    days = (now.date() - when.date()).days
    if days <= 0:
        return f"We left off on “{title}” earlier today."
    if days == 1:
        return f"Yesterday we were on “{title}”."
    return f"Last time we talked it was about “{title}”, {days} days ago."


def compose_greeting(
    *,
    now: datetime,
    memories: Sequence[Mapping[str, Any]] = (),
    last_conversation: Mapping[str, Any] | None = None,
    name: str = NAME,
) -> Greeting:
    """Return what Nexus would say to this person right now, and why."""
    lines = [f"{part_of_day(now.hour)}, {name}."]
    reason = "clock"

    recall = _recall_line(now, last_conversation) if last_conversation else None
    if recall:
        lines.append(recall)
        reason = "conversation"

    if memories:
        count = len(memories)
        noun = "thing" if count == 1 else "things"
        # Facts are stored with their own full stop; the sentence supplies another.
        latest = " ".join(str(memories[0].get("fact") or "").split()).rstrip(".")
        if latest:
            lines.append(f"I've still got {count} {noun} you told me — “{latest}”.")
            reason = "conversation+memory" if recall else "memory"

    if len(lines) == 1:
        lines.append(
            "Nothing on the shelf yet: no conversations, nothing remembered. "
            "Tell me something worth keeping."
        )
        reason = "empty"

    return Greeting(text=" ".join(lines), reason=reason)
