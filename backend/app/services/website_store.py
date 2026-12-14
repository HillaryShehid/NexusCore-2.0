"""The account's website list and its real reachability checks.

A new site starts as ``not_checked``. Only ``check_site`` can mark it up or
down, and the timestamp proves when that happened. Nothing here guesses.
"""

from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

from app.db import LOCAL_USER_ID, connect, initialize
from app.services.site_checks import SiteReport, check_site, validate_public_url

NAME_LIMIT = 120
URL_LIMIT = 500
Fetch = Callable[[str, float], "tuple[int, str]"]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _clean_name(value: str) -> str:
    cleaned = " ".join((value or "").split())
    if not cleaned:
        raise ValueError("Give the website a name.")
    if len(cleaned) > NAME_LIMIT:
        raise ValueError(f"Keep the website name under {NAME_LIMIT} characters.")
    return cleaned


def _normalize_url(value: str) -> str:
    cleaned = (value or "").strip()
    if not cleaned:
        raise ValueError("Give the website a URL.")
    if len(cleaned) > URL_LIMIT:
        raise ValueError(f"Keep the URL under {URL_LIMIT} characters.")

    validate_public_url(cleaned, resolve=False)
    return cleaned


def _row(row: Any) -> dict[str, Any]:
    return dict(row)


class WebsiteStore:
    """SQLite or Turso storage for one account's sites."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        initialize(self.path)

    def list(self, user_id: str = LOCAL_USER_ID) -> list[dict[str, Any]]:
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT * FROM websites WHERE user_id = ?"
                " ORDER BY updated_at DESC, rowid DESC LIMIT 200",
                (user_id,),
            ).fetchall()
        return [_row(row) for row in rows]

    def get(self, website_id: str, user_id: str = LOCAL_USER_ID) -> dict[str, Any] | None:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT * FROM websites WHERE id = ? AND user_id = ?",
                (website_id, user_id),
            ).fetchone()
        return _row(row) if row is not None else None

    def create(
        self, *, name: str, url: str, user_id: str = LOCAL_USER_ID
    ) -> dict[str, Any]:
        cleaned_name = _clean_name(name)
        cleaned_url = _normalize_url(url)
        website_id = uuid4().hex
        timestamp = _now()
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO websites"
                " (id, user_id, name, url, status, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, 'not_checked', ?, ?)",
                (website_id, user_id, cleaned_name, cleaned_url, timestamp, timestamp),
            )
            connection.commit()
        return self.get(website_id, user_id)  # type: ignore[return-value]

    def update(
        self,
        website_id: str,
        *,
        user_id: str = LOCAL_USER_ID,
        name: str | None = None,
        url: str | None = None,
    ) -> dict[str, Any]:
        current = self.get(website_id, user_id)
        if current is None:
            raise LookupError("That website is not in your list.")
        if name is None and url is None:
            raise ValueError("Send a name or a URL to change.")

        next_name = current["name"] if name is None else _clean_name(name)
        next_url = current["url"] if url is None else _normalize_url(url)
        url_changed = next_url != current["url"]
        status = "not_checked" if url_changed else current["status"]
        status_code = None if url_changed else current["status_code"]
        checked = None if url_changed else current["last_checked_at"]
        last_error = None if url_changed else current["last_error"]

        with closing(connect(self.path)) as connection:
            connection.execute(
                "UPDATE websites SET name = ?, url = ?, status = ?,"
                " status_code = ?, last_checked_at = ?, last_error = ?, updated_at = ?"
                " WHERE id = ? AND user_id = ?",
                (
                    next_name,
                    next_url,
                    status,
                    status_code,
                    checked,
                    last_error,
                    _now(),
                    website_id,
                    user_id,
                ),
            )
            connection.commit()
        return self.get(website_id, user_id)  # type: ignore[return-value]

    def delete(self, website_id: str, user_id: str = LOCAL_USER_ID) -> bool:
        with closing(connect(self.path)) as connection:
            cursor = connection.execute(
                "DELETE FROM websites WHERE id = ? AND user_id = ?",
                (website_id, user_id),
            )
            connection.commit()
        return cursor.rowcount > 0

    def check(
        self,
        website_id: str,
        *,
        user_id: str = LOCAL_USER_ID,
        fetch: Fetch | None = None,
    ) -> dict[str, Any]:
        website = self.get(website_id, user_id)
        if website is None:
            raise LookupError("That website is not in your list.")

        report: SiteReport = check_site(website["url"], fetch=fetch)
        status = "up" if report.reachable else "down"
        checked_at = _now()
        with closing(connect(self.path)) as connection:
            connection.execute(
                "UPDATE websites SET status = ?, status_code = ?,"
                " last_checked_at = ?, last_error = ?, updated_at = ?"
                " WHERE id = ? AND user_id = ?",
                (
                    status,
                    report.status_code,
                    checked_at,
                    report.error,
                    checked_at,
                    website_id,
                    user_id,
                ),
            )
            connection.commit()
        return self.get(website_id, user_id)  # type: ignore[return-value]
