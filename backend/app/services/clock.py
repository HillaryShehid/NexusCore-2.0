"""Real clock and timezone helpers shared by chat, agents and reminders.

The server clock is the single source of truth. Every model request receives a
short clock note with the real local date and time, so Nexus never invents a
date or resolves "today" against the wrong day.
"""

from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

# The local owner and new accounts start here until they choose another zone.
DEFAULT_TIMEZONE = "America/Toronto"


def now_utc() -> datetime:
    """Return the real current moment in UTC."""
    return datetime.now(timezone.utc)


def _as_utc(moment: datetime) -> datetime:
    if moment.tzinfo is None:
        return moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def greeting_word(hour: int) -> str:
    """The one time-of-day greeting used by every page and message."""
    if hour < 12:
        return "Good morning"
    if hour < 18:
        return "Good afternoon"
    return "Good evening"


def valid_timezone(name: str | None) -> str | None:
    """Return a clean IANA zone name, or None when it is not usable."""
    if not isinstance(name, str):
        return None
    cleaned = name.strip()
    if not cleaned or len(cleaned) > 64:
        return None
    try:
        ZoneInfo(cleaned)
    except (ZoneInfoNotFoundError, ValueError):
        return None
    return cleaned


def resolve_timezone(*candidates: str | None, default: str = DEFAULT_TIMEZONE) -> ZoneInfo:
    """Pick the first usable zone from request, account, then app default."""
    for candidate in candidates:
        name = valid_timezone(candidate)
        if name:
            return ZoneInfo(name)
    fallback = valid_timezone(default) or "UTC"
    return ZoneInfo(fallback)


def _local_parts(
    now: datetime | None,
    timezone_name: str | ZoneInfo | None,
) -> tuple[ZoneInfo, datetime, str, str, str, str]:
    utc_now = _as_utc(now or now_utc())
    if isinstance(timezone_name, ZoneInfo):
        zone = timezone_name
    elif timezone_name:
        zone = resolve_timezone(timezone_name)
    else:
        zone = resolve_timezone(DEFAULT_TIMEZONE)
    local = utc_now.astimezone(zone)
    weekday = local.strftime("%A")
    month = local.strftime("%B")
    date_line = f"{weekday}, {month} {local.day}, {local.year}"
    hour12 = local.hour % 12 or 12
    ampm = "AM" if local.hour < 12 else "PM"
    time_line = f"{hour12}:{local.minute:02d} {ampm}"
    offset = local.strftime("%z") or "+0000"
    offset_text = f"UTC{offset[:3]}:{offset[3:]}"
    abbreviation = local.tzname() or zone.key
    return zone, local, date_line, time_line, abbreviation, offset_text


def plain_date_line(
    now: datetime | None = None,
    timezone_name: str | ZoneInfo | None = None,
) -> str:
    """Plain date, local time and zone shown in the chat header."""
    zone, _, date_line, time_line, abbreviation, _ = _local_parts(now, timezone_name)
    return f"{date_line} · {time_line} {abbreviation} · {zone.key}"


def clock_context(
    now: datetime | None = None,
    timezone_name: str | ZoneInfo | None = None,
) -> str:
    """Build the authoritative clock note injected into every model request."""
    zone, _, date_line, time_line, abbreviation, offset_text = _local_parts(
        now, timezone_name
    )
    return (
        "Current date and time from the real server clock (authoritative):\n"
        f"- Date: {date_line}\n"
        f"- Local time: {time_line} ({abbreviation}, {offset_text})\n"
        f"- Timezone: {zone.key}\n"
        "Use this clock for every question about dates, days or times. Never guess "
        "or invent a date. Resolve relative words such as today, tomorrow, tonight, "
        "next Friday or 3pm against this local date and timezone. State the date "
        "plainly when you talk about time."
    )
