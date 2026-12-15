"""Per-account provider quota and token compression totals.

All reads and writes go through the shared database helper, so the same code
uses local SQLite in tests and Turso in production. Chat endpoints call the
write methods from a FastAPI background task after the response is sent.
"""

from __future__ import annotations

from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from app.db import connect, initialize

WEEK_DAYS = 7


def _now_utc(now: datetime | None = None) -> datetime:
    value = now or datetime.now(timezone.utc)
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _zone(name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo((name or "UTC").strip() or "UTC")
    except Exception:  # noqa: BLE001 - a bad zone name must not break usage
        return ZoneInfo("UTC")


def day_key(timezone_name: str | None = None, now: datetime | None = None) -> str:
    """The account's local calendar day, e.g. 2026-12-15."""
    return _now_utc(now).astimezone(_zone(timezone_name)).date().isoformat()


def minute_key(now: datetime | None = None) -> str:
    """A stable UTC minute bucket for rolling request-rate pressure."""
    return _now_utc(now).strftime("%Y-%m-%dT%H:%M")


def _iso(now: datetime | None = None) -> str:
    return _now_utc(now).isoformat(timespec="seconds")


def _int(value: Any) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


class UsageStore:
    """Daily provider usage, per-minute pressure and compression totals."""

    def __init__(self, database_path: str | Path) -> None:
        self.database_path = str(database_path)
        initialize(self.database_path)

    def record_provider(
        self,
        user_id: str,
        provider: str,
        *,
        day: str,
        minute: str,
        requests: int = 1,
        tokens_in: int = 0,
        tokens_out: int = 0,
        now: datetime | None = None,
    ) -> None:
        provider = (provider or "").strip().lower()
        if not provider or not user_id:
            return
        count = max(0, int(requests))
        tokens_in = max(0, int(tokens_in))
        tokens_out = max(0, int(tokens_out))
        timestamp = _iso(now)
        with closing(connect(self.database_path)) as connection:
            connection.execute(
                "INSERT INTO provider_usage_daily"
                " (user_id, provider, day, requests, tokens_in, tokens_out, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT(user_id, provider, day) DO UPDATE SET"
                " requests = provider_usage_daily.requests + excluded.requests,"
                " tokens_in = provider_usage_daily.tokens_in + excluded.tokens_in,"
                " tokens_out = provider_usage_daily.tokens_out + excluded.tokens_out,"
                " updated_at = excluded.updated_at",
                (user_id, provider, day, count, tokens_in, tokens_out, timestamp),
            )
            if count:
                connection.execute(
                    "INSERT INTO provider_usage_minute"
                    " (user_id, provider, minute, requests)"
                    " VALUES (?, ?, ?, ?)"
                    " ON CONFLICT(user_id, provider, minute) DO UPDATE SET"
                    " requests = provider_usage_minute.requests + excluded.requests",
                    (user_id, provider, minute, count),
                )
            connection.commit()

    def record_compression(
        self,
        user_id: str,
        *,
        day: str,
        mode: str,
        before_tokens: int,
        after_tokens: int,
        requests: int = 1,
        now: datetime | None = None,
    ) -> None:
        mode = (mode or "light").strip().lower()
        if not user_id:
            return
        before = max(0, int(before_tokens))
        after = max(0, int(after_tokens))
        count = max(0, int(requests))
        timestamp = _iso(now)
        with closing(connect(self.database_path)) as connection:
            connection.execute(
                "INSERT INTO compression_usage_daily"
                " (user_id, day, mode, requests, tokens_before, tokens_after, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT(user_id, day, mode) DO UPDATE SET"
                " requests = compression_usage_daily.requests + excluded.requests,"
                " tokens_before = compression_usage_daily.tokens_before + excluded.tokens_before,"
                " tokens_after = compression_usage_daily.tokens_after + excluded.tokens_after,"
                " updated_at = excluded.updated_at",
                (user_id, day, mode, count, before, after, timestamp),
            )
            connection.commit()

    def provider_usage(
        self,
        user_id: str,
        *,
        day: str,
        minute: str | None = None,
    ) -> dict[str, dict[str, int]]:
        """Today's counters for every provider this account has used."""
        rows: dict[str, dict[str, int]] = {}
        with closing(connect(self.database_path)) as connection:
            daily = connection.execute(
                "SELECT provider, requests, tokens_in, tokens_out"
                " FROM provider_usage_daily WHERE user_id = ? AND day = ?",
                (user_id, day),
            ).fetchall()
            for row in daily:
                rows[str(row["provider"])] = {
                    "requests": _int(row["requests"]),
                    "tokens_in": _int(row["tokens_in"]),
                    "tokens_out": _int(row["tokens_out"]),
                    "requests_last_minute": 0,
                }
            if minute:
                per_minute = connection.execute(
                    "SELECT provider, requests FROM provider_usage_minute"
                    " WHERE user_id = ? AND minute = ?",
                    (user_id, minute),
                ).fetchall()
                for row in per_minute:
                    entry = rows.setdefault(
                        str(row["provider"]),
                        {
                            "requests": 0,
                            "tokens_in": 0,
                            "tokens_out": 0,
                            "requests_last_minute": 0,
                        },
                    )
                    entry["requests_last_minute"] = _int(row["requests"])
        return rows

    def reset_provider(self, user_id: str, provider: str, *, day: str) -> bool:
        """Reset today's self-tracked provider counter for this account."""
        provider = (provider or "").strip().lower()
        if not provider or not user_id:
            return False
        with closing(connect(self.database_path)) as connection:
            deleted_daily = connection.execute(
                "DELETE FROM provider_usage_daily"
                " WHERE user_id = ? AND provider = ? AND day = ?",
                (user_id, provider, day),
            ).rowcount
            connection.execute(
                "DELETE FROM provider_usage_minute"
                " WHERE user_id = ? AND provider = ? AND minute LIKE ?",
                (user_id, provider, f"{day}%"),
            )
            connection.commit()
        return bool(deleted_daily)

    def compression_week(
        self,
        user_id: str,
        *,
        today: str | None = None,
        end_day: date | None = None,
    ) -> dict[str, Any]:
        """Rolling seven-day compression totals and per-mode numbers."""
        if end_day is None:
            if today:
                try:
                    end_day = date.fromisoformat(today)
                except ValueError:
                    end_day = _now_utc().date()
            else:
                end_day = _now_utc().date()
        start_day = end_day - timedelta(days=WEEK_DAYS - 1)
        start = start_day.isoformat()
        end = end_day.isoformat()
        with closing(connect(self.database_path)) as connection:
            rows = connection.execute(
                "SELECT mode, requests, tokens_before, tokens_after"
                " FROM compression_usage_daily"
                " WHERE user_id = ? AND day >= ? AND day <= ?",
                (user_id, start, end),
            ).fetchall()

        modes: dict[str, dict[str, int]] = {}
        total_before = 0
        total_after = 0
        total_requests = 0
        for row in rows:
            mode = str(row["mode"] or "light")
            before = _int(row["tokens_before"])
            after = _int(row["tokens_after"])
            requests = _int(row["requests"])
            modes[mode] = {
                "requests": requests,
                "tokens_before": before,
                "tokens_after": after,
                "saved_tokens": max(0, before - after),
                "saved_percent": 0 if before <= 0 else max(0, round((before - after) / before * 100)),
            }
            total_before += before
            total_after += after
            total_requests += requests
        saved = max(0, total_before - total_after)
        percent = 0 if total_before <= 0 else max(0, round(saved / total_before * 100))
        if total_before <= 0:
            sentence = "No token savings recorded yet"
        else:
            sentence = f"Saved {percent}% of tokens this week"
        return {
            "week_start": start,
            "week_end": end,
            "requests": total_requests,
            "tokens_before": total_before,
            "tokens_after": total_after,
            "saved_tokens": saved,
            "saved_percent": percent,
            "sentence": sentence,
            "modes": modes,
        }
