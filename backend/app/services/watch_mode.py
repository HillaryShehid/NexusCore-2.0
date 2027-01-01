"""Watch mode: watch a page, a GitHub repo or the shared mailbox.

Checks are free: page checks fetch HTML and extract readable text locally with
no paid reader, repo checks use the public GitHub API, and mailbox checks read
only the existing AgentMail message list (sender and subject). No model is
called. Changes become one plain line in owner notices.

Quiet rules:
- the first good look sets a baseline and creates no notice;
- one notice at most per watch per check;
- a seen page fingerprint or seen item id is never reported twice;
- three failed checks in a row pause the watch and tell the owner once.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping
from urllib.parse import urlsplit

import httpx

from app.db import connect, initialize
from app.services import agentmail_service
from app.services.agentmail_service import AGENTMAIL_INBOX_ID, parse_address
from app.services.autonomy_store import AutonomyStore
from app.services.web_tools import (
    SafeFetcher,
    ToolError,
    extract_page_text,
    validate_public_url,
)

logger = logging.getLogger(__name__)

WATCH_KINDS = ("page", "repo", "mailbox")
WATCH_INTERVALS: dict[str, dict[str, Any]] = {
    "15m": {"label": "Every 15 minutes", "seconds": 15 * 60},
    "1h": {"label": "Every hour", "seconds": 60 * 60},
    "daily": {"label": "Once a day", "seconds": 24 * 60 * 60},
}
WATCH_INTERVAL_ALIASES = {
    "15": "15m",
    "15m": "15m",
    "15min": "15m",
    "15 minutes": "15m",
    "15 mins": "15m",
    "hour": "1h",
    "hourly": "1h",
    "1h": "1h",
    "60m": "1h",
    "1 hour": "1h",
    "daily": "daily",
    "day": "daily",
    "1d": "daily",
    "24h": "daily",
    "once a day": "daily",
}
PAUSE_AFTER_FAILURES = 3
WATCH_NAME_LIMIT = 120
WATCH_VALUE_LIMIT = 2048
PAGE_TEXT_LIMIT = 12_000
SEEN_LIMIT = 200
GITHUB_API_BASE = "https://api.github.com"
GITHUB_HEADERS = {
    "Accept": "application/vnd.github+json",
    "User-Agent": "NexusCore/0.1 (watch mode; +https://nexuscore.local)",
}
REPO_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}$")
GITHUB_URL_PATTERN = re.compile(
    r"^https?://(?:www\.)?github\.com/([^/\s]+)/([^/\s?#]+)/?(?:[?#].*)?$",
    re.IGNORECASE,
)
EMAIL_PATTERN = re.compile(r"^[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+$")

# Lines that are only ads, menus or timestamps must not count as a text change.
_NOISE_EXACT = {
    "advertisement",
    "advertisements",
    "sponsored",
    "sponsored content",
    "ad",
    "ads",
    "skip to content",
    "skip to main content",
    "accept cookies",
    "accept all cookies",
    "cookie settings",
    "manage cookies",
    "privacy policy",
    "terms of service",
    "back to top",
    "share",
    "share this",
    "loading...",
    "loading…",
}
_TIMESTAMP_ONLY = re.compile(
    r"^(?:"
    r"\d{4}[-/.]\d{1,2}[-/.]\d{1,2}"
    r"|\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}"
    r"|\d{1,2}:\d{2}(?::\d{2})?(?:\s*[ap]\.?m\.?)?"
    r"|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+"
    r"\d{1,2},?\s+\d{2,4}"
    r"|\d{1,2}\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?,?\s+\d{2,4}"
    r"|\d+\s+(?:sec|secs|second|seconds|min|mins|minute|minutes|hour|hours|day|days|week|weeks|month|months|year|years)\s+ago"
    r")$",
    re.IGNORECASE,
)
_RELATIVE_TIME_LINE = re.compile(
    r"^(?:updated|published|posted|last modified|modified)\b"
    r".{0,40}\b(?:ago|\d{1,2}:\d{2}|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec))",
    re.IGNORECASE,
)
_READ_TIME_LINE = re.compile(r"^\d+\s*(?:min|minute|min read|minutes? read)$", re.IGNORECASE)
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])")


class WatchError(ValueError):
    """A watch value or setting is not valid; the message is safe to show."""


class WatchCheckError(RuntimeError):
    """One watch check failed; the message is safe to show."""


class _SkipCheck(RuntimeError):
    """A check needs a service/key that is not connected; skip without cost."""


def _utc_now(now: datetime | None = None) -> datetime:
    if now is None:
        return datetime.now(timezone.utc)
    if now.tzinfo is None:
        return now.replace(tzinfo=timezone.utc)
    return now.astimezone(timezone.utc)


def _stamp(now: datetime | None = None) -> str:
    return _utc_now(now).isoformat(timespec="seconds")


def _parse_stamp(value: Any) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _plain_line(value: Any, limit: int = 180) -> str:
    text = " ".join(str(value or "").split())
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 3)].rstrip() + "..."


def clean_kind(value: Any) -> str:
    kind = str(value or "").strip().lower()
    if kind not in WATCH_KINDS:
        raise WatchError("Choose a page, a GitHub repo, or a mailbox.")
    return kind


def clean_interval(value: Any) -> str:
    raw = " ".join(str(value or "").split()).lower()
    key = WATCH_INTERVAL_ALIASES.get(raw or "1h")
    if key is None:
        raise WatchError("Choose every 15 minutes, every hour, or once a day.")
    return key


def clean_page_url(value: Any) -> str:
    raw = str(value or "").strip()
    if not raw:
        raise WatchError("Enter a page URL.")
    try:
        url = validate_public_url(raw, resolve=False)
    except ToolError as exc:
        raise WatchError(str(exc)) from exc
    if len(url) > WATCH_VALUE_LIMIT:
        raise WatchError("That page URL is too long.")
    return url


def clean_repo(value: Any) -> str:
    raw = str(value or "").strip()
    if not raw:
        raise WatchError("Enter a GitHub repo as owner/name.")
    match = GITHUB_URL_PATTERN.match(raw)
    if match:
        raw = f"{match.group(1)}/{match.group(2)}"
    raw = raw.strip().strip("/")
    if raw.lower().endswith(".git"):
        raw = raw[:-4]
    if not REPO_PATTERN.match(raw):
        raise WatchError(
            "Enter a GitHub repo as owner/name, for example HillaryShehid/NexusCore-2.0."
        )
    return raw


def clean_mailbox(value: Any) -> str:
    raw = str(value or "").strip()
    shared = AGENTMAIL_INBOX_ID.strip()
    if not raw or raw.lower() in {"inbox", "mailbox", "agentmail", "agentmail inbox", shared.lower()}:
        return shared
    if EMAIL_PATTERN.match(raw) and raw.lower() == shared.lower():
        return shared
    raise WatchError(
        f"Mailbox watch uses the connected AgentMail inbox ({shared})."
    )


def clean_value(kind: str, value: Any) -> str:
    if kind == "page":
        return clean_page_url(value)
    if kind == "repo":
        return clean_repo(value)
    if kind == "mailbox":
        return clean_mailbox(value)
    raise WatchError("Choose a page, a GitHub repo, or a mailbox.")


def default_name(kind: str, value: str) -> str:
    if kind == "repo":
        return value
    if kind == "mailbox":
        return "AgentMail inbox"
    try:
        parts = urlsplit(value)
    except ValueError:
        return value[:WATCH_NAME_LIMIT]
    label = (parts.hostname or "").lower() + (parts.path.rstrip("/") or "")
    return (label or value)[:WATCH_NAME_LIMIT]


def clean_name(value: Any, fallback: str) -> str:
    cleaned = _plain_line(value, WATCH_NAME_LIMIT)
    return cleaned or fallback[:WATCH_NAME_LIMIT]


# --------------------------------------------------------------- page text


def normalize_readable_text(text: Any) -> str:
    """Keep readable lines only and drop ad labels and timestamp-only lines."""
    lines: list[str] = []
    seen: set[str] = set()
    for raw in str(text or "").splitlines():
        line = " ".join(raw.replace("\u00a0", " ").split())
        if not line:
            continue
        # The extractor can join a whole article into one block. Split it into
        # sentence lines so a changed sentence is the first changed line.
        pieces = _SENTENCE_SPLIT.split(line)
        for piece in pieces:
            piece = piece.strip()
            if not piece:
                continue
            lower = piece.lower()
            if lower in _NOISE_EXACT:
                continue
            if lower.startswith(
                ("advertisement:", "sponsored:", "advertisement -", "sponsored -")
            ):
                continue
            if _TIMESTAMP_ONLY.match(piece) or _RELATIVE_TIME_LINE.match(piece):
                continue
            if _READ_TIME_LINE.match(piece):
                continue
            # A repeated line (for example a repeated date badge) adds no signal.
            if piece in seen:
                continue
            seen.add(piece)
            lines.append(piece[:500])
            if len(lines) >= 500:
                break
    return "\n".join(lines)[:PAGE_TEXT_LIMIT]


def fingerprint_text(text: Any) -> str:
    normalized = normalize_readable_text(text)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:24]


def first_changed_line(old_text: Any, new_text: Any) -> str:
    old_lines = normalize_readable_text(old_text).splitlines()
    new_lines = normalize_readable_text(new_text).splitlines()
    old_set = set(old_lines)
    for line in new_lines:
        if line not in old_set:
            return _plain_line(line, 240)
    new_set = set(new_lines)
    for line in old_lines:
        if line not in new_set:
            return _plain_line(f"Removed: {line}", 240)
    for index, line in enumerate(new_lines):
        if index >= len(old_lines) or old_lines[index] != line:
            return _plain_line(line, 240)
    return _plain_line(new_lines[0] if new_lines else "Page text changed.", 240)


def _fetch_page_html(url: str) -> str:
    """Fetch the public page with no paid reader or key."""
    target = validate_public_url(url)
    _final_url, html, _content_type = SafeFetcher().get(target)
    return html


def page_text_from_html(html: str, url: str = "") -> str:
    text, _title, _method = extract_page_text(html or "", url)
    return normalize_readable_text(text)


# --------------------------------------------------------------- repo check


def _github_get(url: str, params: Mapping[str, Any] | None = None) -> Any:
    headers = dict(GITHUB_HEADERS)
    try:
        from app.services.service_connections import github_token

        token = github_token()
        if token:
            headers["Authorization"] = f"Bearer {token}"
    except Exception:  # noqa: BLE001 - keep public repo checks working
        pass
    try:
        response = httpx.get(
            url,
            headers=headers,
            params=dict(params or {}),
            timeout=15.0,
        )
    except httpx.HTTPError as exc:
        raise WatchCheckError("GitHub could not be reached.") from exc
    if int(response.status_code) >= 400:
        raise WatchCheckError(f"GitHub returned HTTP {response.status_code}.")
    try:
        return response.json()
    except ValueError as exc:
        raise WatchCheckError("GitHub returned an unreadable answer.") from exc


def _as_list(value: Any, label: str) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        raise WatchCheckError(f"GitHub returned an unexpected {label} answer.")
    return [item for item in value if isinstance(item, dict)]


def repo_snapshot(
    repo: str,
    github_get: Callable[[str, Mapping[str, Any]], Any] | None = None,
) -> dict[str, list[dict[str, str]]]:
    getter = github_get or _github_get
    base = f"{GITHUB_API_BASE}/repos/{repo}"
    issues_raw = getter(
        f"{base}/issues",
        {"state": "open", "sort": "created", "direction": "desc", "per_page": 20},
    )
    commits_raw = getter(f"{base}/commits", {"sha": "main", "per_page": 10})
    releases_raw = getter(f"{base}/releases", {"per_page": 10})

    issues: list[dict[str, str]] = []
    for item in _as_list(issues_raw, "issues"):
        if item.get("pull_request"):
            continue
        item_id = str(item.get("id") or item.get("number") or "").strip()
        if not item_id:
            continue
        issues.append(
            {
                "id": item_id,
                "title": _plain_line(item.get("title") or "(untitled issue)", 140),
            }
        )

    commits: list[dict[str, str]] = []
    for item in _as_list(commits_raw, "commits"):
        sha = str(item.get("sha") or "").strip()
        if not sha:
            continue
        commit = item.get("commit") if isinstance(item.get("commit"), dict) else {}
        message = str(commit.get("message") or "").strip()
        summary = message.splitlines()[0] if message else "(no message)"
        commits.append({"id": sha, "summary": _plain_line(summary, 140)})

    releases: list[dict[str, str]] = []
    for item in _as_list(releases_raw, "releases"):
        item_id = str(item.get("id") or item.get("tag_name") or "").strip()
        if not item_id:
            continue
        label = _plain_line(
            item.get("name") or item.get("tag_name") or "(untitled release)", 140
        )
        releases.append({"id": item_id, "label": label})

    return {"issues": issues, "commits": commits, "releases": releases}


def _seen_list(state: Mapping[str, Any], key: str) -> list[str]:
    raw = state.get(key)
    if not isinstance(raw, list):
        return []
    return [str(item) for item in raw if str(item).strip()]


def _merge_seen(old: list[str], current: list[str]) -> list[str]:
    merged: list[str] = []
    seen: set[str] = set()
    for item_id in [*current, *old]:
        if item_id and item_id not in seen:
            seen.add(item_id)
            merged.append(item_id)
        if len(merged) >= SEEN_LIMIT:
            break
    return merged


# ------------------------------------------------------------ mailbox check


def mailbox_snapshot(
    mailbox_lister: Callable[..., Any] | None = None,
) -> list[dict[str, str]]:
    """Return sender and subject only from the inbox list. Never fetch bodies."""
    lister = mailbox_lister or (lambda **kwargs: agentmail_service.list_messages(**kwargs))
    payload = lister(limit=50)
    if isinstance(payload, dict):
        raw_messages = payload.get("messages")
    else:
        raw_messages = payload
    if not isinstance(raw_messages, list):
        raise WatchCheckError("The mailbox returned an unexpected answer.")
    messages: list[dict[str, str]] = []
    for item in raw_messages:
        if not isinstance(item, dict):
            continue
        message_id = str(item.get("message_id") or item.get("id") or "").strip()
        if not message_id:
            continue
        labels = item.get("labels") if isinstance(item.get("labels"), list) else []
        label_set = {str(label).strip().lower() for label in labels}
        if label_set & {"sent", "draft"}:
            continue
        from_name, from_email = parse_address(
            item.get("from") or item.get("sender") or ""
        )
        if not from_email or from_email == AGENTMAIL_INBOX_ID.lower():
            continue
        sender = _plain_line(from_name or from_email, 80)
        subject = _plain_line(item.get("subject") or "(no subject)", 140)
        messages.append({"id": message_id, "sender": sender, "subject": subject})
    return messages


# ------------------------------------------------------------------- store


def _public_row(row: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "kind": row["kind"],
        "name": row["name"],
        "value": row["value"],
        "interval": row["interval_key"],
        "enabled": bool(row["enabled"]),
        "paused": bool(row["paused"]),
        "baseline_set": bool(row["baseline_set"]),
        "last_checked_at": row["last_checked_at"],
        "last_changed_at": row["last_changed_at"],
        "last_change_text": row["last_change_text"],
        "last_error": row["last_error"],
        "failure_count": int(row["failure_count"] or 0),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _load_state(raw: Any) -> dict[str, Any]:
    try:
        value = json.loads(str(raw or "{}"))
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


class WatchStore:
    """SQLite/Turso storage for owner watches."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        initialize(self.path)

    def add_watch(
        self,
        user_id: str,
        *,
        kind: str,
        value: str,
        name: str = "",
        interval: str = "1h",
    ) -> dict[str, Any]:
        clean_kind_value = clean_kind(kind)
        cleaned_value = clean_value(clean_kind_value, value)
        cleaned_interval = clean_interval(interval)
        cleaned_name = clean_name(name, default_name(clean_kind_value, cleaned_value))
        stamp = _stamp()
        with closing(connect(self.path)) as connection:
            cursor = connection.execute(
                "INSERT INTO watch_items"
                " (user_id, kind, name, value, interval_key, enabled, baseline_set,"
                "  fingerprint, baseline_text, state_json, last_checked_at,"
                "  last_changed_at, last_change_text, last_error, failure_count,"
                "  paused, paused_notice_sent, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, 1, 0, '', '', '{}', '', '', '', '', 0, 0, 0, ?, ?)",
                (
                    user_id,
                    clean_kind_value,
                    cleaned_name,
                    cleaned_value,
                    cleaned_interval,
                    stamp,
                    stamp,
                ),
            )
            watch_id = int(cursor.lastrowid)
            connection.commit()
        row = self.get_watch_row(watch_id)
        if row is None:  # pragma: no cover - insert just succeeded
            raise RuntimeError("The watch could not be read after saving.")
        return _public_row(row)

    def get_watch_row(
        self, watch_id: int, user_id: str | None = None
    ) -> dict[str, Any] | None:
        query = "SELECT * FROM watch_items WHERE id = ?"
        params: list[Any] = [int(watch_id)]
        if user_id is not None:
            query += " AND user_id = ?"
            params.append(user_id)
        with closing(connect(self.path)) as connection:
            row = connection.execute(query, tuple(params)).fetchone()
        return dict(row) if row is not None else None

    def get_watch(self, watch_id: int, user_id: str | None = None) -> dict[str, Any] | None:
        row = self.get_watch_row(watch_id, user_id)
        return _public_row(row) if row is not None else None

    def list_watch_rows(self, user_id: str | None = None) -> list[dict[str, Any]]:
        query = "SELECT * FROM watch_items"
        params: list[Any] = []
        if user_id is not None:
            query += " WHERE user_id = ?"
            params.append(user_id)
        query += " ORDER BY id DESC"
        with closing(connect(self.path)) as connection:
            rows = connection.execute(query, tuple(params)).fetchall()
        return [dict(row) for row in rows]

    def list_watches(self, user_id: str | None = None) -> list[dict[str, Any]]:
        return [_public_row(row) for row in self.list_watch_rows(user_id)]

    def set_enabled(
        self, watch_id: int, user_id: str, enabled: bool
    ) -> dict[str, Any] | None:
        row = self.get_watch_row(watch_id, user_id)
        if row is None:
            return None
        stamp = _stamp()
        with closing(connect(self.path)) as connection:
            if enabled:
                connection.execute(
                    "UPDATE watch_items SET enabled = 1, paused = 0, failure_count = 0,"
                    " last_error = '', paused_notice_sent = 0, updated_at = ?"
                    " WHERE id = ? AND user_id = ?",
                    (stamp, int(watch_id), user_id),
                )
            else:
                connection.execute(
                    "UPDATE watch_items SET enabled = 0, updated_at = ?"
                    " WHERE id = ? AND user_id = ?",
                    (stamp, int(watch_id), user_id),
                )
            connection.commit()
        return self.get_watch(watch_id, user_id)

    def delete_watch(self, watch_id: int, user_id: str) -> bool:
        with closing(connect(self.path)) as connection:
            cursor = connection.execute(
                "DELETE FROM watch_items WHERE id = ? AND user_id = ?",
                (int(watch_id), user_id),
            )
            connection.commit()
        return cursor.rowcount > 0

    def record_baseline(
        self,
        watch_id: int,
        *,
        fingerprint: str,
        baseline_text: str,
        state_json: dict[str, Any],
        now: datetime | None = None,
    ) -> dict[str, Any]:
        stamp = _stamp(now)
        with closing(connect(self.path)) as connection:
            connection.execute(
                "UPDATE watch_items SET baseline_set = 1, fingerprint = ?,"
                " baseline_text = ?, state_json = ?, last_checked_at = ?,"
                " last_error = '', failure_count = 0, paused = 0, updated_at = ?"
                " WHERE id = ?",
                (
                    fingerprint[:128],
                    baseline_text[:PAGE_TEXT_LIMIT],
                    json.dumps(state_json, ensure_ascii=True, separators=(",", ":")),
                    stamp,
                    stamp,
                    int(watch_id),
                ),
            )
            connection.commit()
        return self.get_watch_row(watch_id) or {}

    def record_success(
        self,
        watch_id: int,
        *,
        fingerprint: str | None = None,
        baseline_text: str | None = None,
        state_json: dict[str, Any] | None = None,
        changed: bool = False,
        change_text: str = "",
        now: datetime | None = None,
    ) -> dict[str, Any]:
        stamp = _stamp(now)
        current = self.get_watch_row(watch_id)
        if current is None:  # pragma: no cover - caller just read it
            return {}
        sets = [
            "last_checked_at = ?",
            "last_error = ''",
            "failure_count = 0",
            "paused = 0",
            "updated_at = ?",
        ]
        params: list[Any] = [stamp, stamp]
        if fingerprint is not None:
            sets.append("fingerprint = ?")
            params.append(fingerprint[:128])
        if baseline_text is not None:
            sets.append("baseline_text = ?")
            params.append(baseline_text[:PAGE_TEXT_LIMIT])
        if state_json is not None:
            sets.append("state_json = ?")
            params.append(json.dumps(state_json, ensure_ascii=True, separators=(",", ":")))
        if changed:
            sets.append("last_changed_at = ?")
            sets.append("last_change_text = ?")
            params.extend([stamp, _plain_line(change_text, 500)])
        params.append(int(watch_id))
        with closing(connect(self.path)) as connection:
            connection.execute(
                f"UPDATE watch_items SET {', '.join(sets)} WHERE id = ?",
                tuple(params),
            )
            connection.commit()
        return self.get_watch_row(watch_id) or {}

    def record_failure(
        self,
        watch_id: int,
        *,
        error: str,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        current = self.get_watch_row(watch_id)
        if current is None:  # pragma: no cover - caller just read it
            return {}
        stamp = _stamp(now)
        count = int(current.get("failure_count") or 0) + 1
        paused = 1 if count >= PAUSE_AFTER_FAILURES else int(current.get("paused") or 0)
        with closing(connect(self.path)) as connection:
            connection.execute(
                "UPDATE watch_items SET failure_count = ?, paused = ?,"
                " last_checked_at = ?, last_error = ?, updated_at = ? WHERE id = ?",
                (
                    count,
                    paused,
                    stamp,
                    _plain_line(error, 300),
                    stamp,
                    int(watch_id),
                ),
            )
            connection.commit()
        return self.get_watch_row(watch_id) or {}

    def record_skipped(
        self,
        watch_id: int,
        *,
        reason: str,
        now: datetime | None = None,
    ) -> None:
        stamp = _stamp(now)
        with closing(connect(self.path)) as connection:
            connection.execute(
                "UPDATE watch_items SET last_checked_at = ?, last_error = ?,"
                " updated_at = ? WHERE id = ?",
                (stamp, _plain_line(reason, 300), stamp, int(watch_id)),
            )
            connection.commit()

    def mark_paused_notified(self, watch_id: int) -> None:
        with closing(connect(self.path)) as connection:
            connection.execute(
                "UPDATE watch_items SET paused_notice_sent = 1 WHERE id = ?",
                (int(watch_id),),
            )
            connection.commit()


def watch_is_due(watch: Mapping[str, Any], now: datetime | None = None) -> bool:
    if not watch.get("enabled") or watch.get("paused"):
        return False
    last = _parse_stamp(watch.get("last_checked_at"))
    if last is None:
        return True
    interval = str(watch.get("interval_key") or "1h")
    seconds = int(WATCH_INTERVALS.get(interval, WATCH_INTERVALS["1h"])["seconds"])
    # The shared 15-minute cron can run a few seconds early or late. Leave a
    # minute of slack so a 15-minute watch is not skipped to the next tick.
    return (_utc_now(now) - last).total_seconds() >= max(60, seconds - 60)


# ------------------------------------------------------------------ checks


def _emit_notice(
    notice_store: AutonomyStore,
    *,
    user_id: str,
    watch_id: int,
    suffix: str,
    line: str,
    now: datetime,
) -> dict[str, Any] | None:
    title = _plain_line(line, 180)
    notice, _created = notice_store.add_notice(
        user_id,
        f"watch:{watch_id}:{suffix}",
        kind="watch",
        priority="normal",
        title=title,
        body="",
        push_status="skipped",
        created_at=_stamp(now),
    )
    return notice


def _check_page(
    watch: Mapping[str, Any],
    *,
    store: WatchStore,
    notice_store: AutonomyStore,
    page_fetcher: Callable[[str], str] | None,
    now: datetime,
) -> dict[str, Any]:
    fetcher = page_fetcher or _fetch_page_html
    html = fetcher(str(watch["value"]))
    if not isinstance(html, str):
        raise WatchCheckError("The page returned no readable text.")
    text = page_text_from_html(html, str(watch["value"]))
    if not text:
        raise WatchCheckError("No readable text was found on that page.")
    fingerprint = hashlib.sha256(text.encode("utf-8")).hexdigest()[:24]
    watch_id = int(watch["id"])
    if not watch.get("baseline_set"):
        store.record_baseline(
            watch_id,
            fingerprint=fingerprint,
            baseline_text=text,
            state_json={},
            now=now,
        )
        return {
            "watch_id": watch_id,
            "kind": "page",
            "status": "baseline",
            "notice": None,
        }
    if fingerprint == str(watch.get("fingerprint") or ""):
        store.record_success(watch_id, now=now)
        return {
            "watch_id": watch_id,
            "kind": "page",
            "status": "unchanged",
            "notice": None,
        }
    line = first_changed_line(watch.get("baseline_text") or "", text)
    notice_line = f"page changed: {watch['name']}: {line}"
    store.record_success(
        watch_id,
        fingerprint=fingerprint,
        baseline_text=text,
        changed=True,
        change_text=line,
        now=now,
    )
    _emit_notice(
        notice_store,
        user_id=str(watch["user_id"]),
        watch_id=watch_id,
        suffix=f"page:{fingerprint}",
        line=notice_line,
        now=now,
    )
    return {
        "watch_id": watch_id,
        "kind": "page",
        "status": "changed",
        "notice": _plain_line(notice_line, 180),
        "change_text": line,
    }


def _check_repo(
    watch: Mapping[str, Any],
    *,
    store: WatchStore,
    notice_store: AutonomyStore,
    github_get: Callable[[str, Mapping[str, Any]], Any] | None,
    now: datetime,
) -> dict[str, Any]:
    repo = str(watch["value"])
    snapshot = repo_snapshot(repo, github_get=github_get)
    watch_id = int(watch["id"])
    if not watch.get("baseline_set"):
        state = {
            "issues": [item["id"] for item in snapshot["issues"]][:SEEN_LIMIT],
            "commits": [item["id"] for item in snapshot["commits"]][:SEEN_LIMIT],
            "releases": [item["id"] for item in snapshot["releases"]][:SEEN_LIMIT],
        }
        store.record_baseline(
            watch_id,
            fingerprint="",
            baseline_text="",
            state_json=state,
            now=now,
        )
        return {
            "watch_id": watch_id,
            "kind": "repo",
            "status": "baseline",
            "notice": None,
        }

    old_state = _load_state(watch.get("state_json"))
    seen_issues = _seen_list(old_state, "issues")
    seen_commits = _seen_list(old_state, "commits")
    seen_releases = _seen_list(old_state, "releases")
    new_issue = next(
        (item for item in snapshot["issues"] if item["id"] not in seen_issues), None
    )
    new_commit = next(
        (item for item in snapshot["commits"] if item["id"] not in seen_commits), None
    )
    new_release = next(
        (item for item in snapshot["releases"] if item["id"] not in seen_releases), None
    )
    new_state = {
        "issues": _merge_seen(seen_issues, [item["id"] for item in snapshot["issues"]]),
        "commits": _merge_seen(
            seen_commits, [item["id"] for item in snapshot["commits"]]
        ),
        "releases": _merge_seen(
            seen_releases, [item["id"] for item in snapshot["releases"]]
        ),
    }
    line = ""
    suffix = ""
    if new_issue is not None:
        line = f"new issue in {repo}: {new_issue['title']}"
        suffix = f"issue:{new_issue['id']}"
    elif new_commit is not None:
        line = f"new commit in {repo}: {new_commit['summary']}"
        suffix = f"commit:{new_commit['id']}"
    elif new_release is not None:
        line = f"new release in {repo}: {new_release['label']}"
        suffix = f"release:{new_release['id']}"
    if not line:
        store.record_success(watch_id, state_json=new_state, now=now)
        return {
            "watch_id": watch_id,
            "kind": "repo",
            "status": "unchanged",
            "notice": None,
        }
    plain = _plain_line(line, 180)
    store.record_success(
        watch_id,
        state_json=new_state,
        changed=True,
        change_text=plain,
        now=now,
    )
    _emit_notice(
        notice_store,
        user_id=str(watch["user_id"]),
        watch_id=watch_id,
        suffix=suffix,
        line=plain,
        now=now,
    )
    return {
        "watch_id": watch_id,
        "kind": "repo",
        "status": "changed",
        "notice": plain,
        "change_text": plain,
    }


def _check_mailbox(
    watch: Mapping[str, Any],
    *,
    store: WatchStore,
    notice_store: AutonomyStore,
    mailbox_lister: Callable[..., Any] | None,
    now: datetime,
) -> dict[str, Any]:
    if mailbox_lister is None and not agentmail_service.agentmail_configured():
        raise _SkipCheck("AgentMail is not connected, so the mailbox check was skipped.")
    messages = mailbox_snapshot(mailbox_lister)
    watch_id = int(watch["id"])
    if not watch.get("baseline_set"):
        state = {"messages": [item["id"] for item in messages][:SEEN_LIMIT]}
        store.record_baseline(
            watch_id,
            fingerprint="",
            baseline_text="",
            state_json=state,
            now=now,
        )
        return {
            "watch_id": watch_id,
            "kind": "mailbox",
            "status": "baseline",
            "notice": None,
        }
    old_state = _load_state(watch.get("state_json"))
    seen_messages = _seen_list(old_state, "messages")
    new_message = next(
        (item for item in messages if item["id"] not in seen_messages), None
    )
    new_state = {
        "messages": _merge_seen(
            seen_messages, [item["id"] for item in messages]
        )
    }
    if new_message is None:
        store.record_success(watch_id, state_json=new_state, now=now)
        return {
            "watch_id": watch_id,
            "kind": "mailbox",
            "status": "unchanged",
            "notice": None,
        }
    # Sender and subject only. The body and attachments are never read here.
    line = f"new mail in mailbox: {new_message['sender']} - {new_message['subject']}"
    plain = _plain_line(line, 180)
    store.record_success(
        watch_id,
        state_json=new_state,
        changed=True,
        change_text=plain,
        now=now,
    )
    _emit_notice(
        notice_store,
        user_id=str(watch["user_id"]),
        watch_id=watch_id,
        suffix=f"mail:{new_message['id']}",
        line=plain,
        now=now,
    )
    return {
        "watch_id": watch_id,
        "kind": "mailbox",
        "status": "changed",
        "notice": plain,
        "change_text": plain,
    }


def check_watch(
    watch: Mapping[str, Any],
    *,
    store: WatchStore,
    notice_store: AutonomyStore,
    page_fetcher: Callable[[str], str] | None = None,
    github_get: Callable[[str, Mapping[str, Any]], Any] | None = None,
    mailbox_lister: Callable[..., Any] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Run one check and apply the quiet rules for a single watch."""
    moment = _utc_now(now)
    watch_id = int(watch["id"])
    kind = str(watch.get("kind") or "")
    try:
        if not watch.get("enabled") or watch.get("paused"):
            return {
                "watch_id": watch_id,
                "kind": kind,
                "status": "skipped",
                "notice": None,
                "reason": "Watch is off or paused.",
            }
        if kind == "page":
            return _check_page(
                watch,
                store=store,
                notice_store=notice_store,
                page_fetcher=page_fetcher,
                now=moment,
            )
        if kind == "repo":
            return _check_repo(
                watch,
                store=store,
                notice_store=notice_store,
                github_get=github_get,
                now=moment,
            )
        if kind == "mailbox":
            return _check_mailbox(
                watch,
                store=store,
                notice_store=notice_store,
                mailbox_lister=mailbox_lister,
                now=moment,
            )
        raise WatchCheckError("This watch type is not supported.")
    except _SkipCheck as exc:
        reason = _plain_line(exc, 180)
        store.record_skipped(watch_id, reason=reason, now=moment)
        return {
            "watch_id": watch_id,
            "kind": kind,
            "status": "skipped",
            "notice": None,
            "reason": reason,
        }
    except Exception as exc:  # noqa: BLE001 - one failed watch must not stop others
        message = _plain_line(str(exc) or "The check failed.", 300)
        row = store.record_failure(watch_id, error=message, now=moment)
        if (
            row.get("paused")
            and not watch.get("paused")
            and not row.get("paused_notice_sent")
        ):
            line = f"watch paused after 3 failed checks: {watch['name']}"
            plain = _plain_line(line, 180)
            _emit_notice(
                notice_store,
                user_id=str(watch["user_id"]),
                watch_id=watch_id,
                suffix="paused",
                line=plain,
                now=moment,
            )
            store.mark_paused_notified(watch_id)
            return {
                "watch_id": watch_id,
                "kind": kind,
                "status": "paused",
                "notice": plain,
                "error": message,
            }
        return {
            "watch_id": watch_id,
            "kind": kind,
            "status": "failed",
            "notice": None,
            "error": message,
        }


def run_due_watches(
    database_path: str | Path,
    *,
    now: datetime | None = None,
    page_fetcher: Callable[[str], str] | None = None,
    github_get: Callable[[str, Mapping[str, Any]], Any] | None = None,
    mailbox_lister: Callable[..., Any] | None = None,
    store: WatchStore | None = None,
    notice_store: AutonomyStore | None = None,
    force: bool = False,
    user_id: str | None = None,
) -> list[dict[str, Any]]:
    """Check every enabled, unpaused watch that is due now."""
    moment = _utc_now(now)
    watch_store = store or WatchStore(database_path)
    notices = notice_store or AutonomyStore(database_path)
    results: list[dict[str, Any]] = []
    for watch in watch_store.list_watch_rows(user_id):
        if not watch.get("enabled") or watch.get("paused"):
            continue
        if not force and not watch_is_due(watch, moment):
            continue
        try:
            result = check_watch(
                watch,
                store=watch_store,
                notice_store=notices,
                page_fetcher=page_fetcher,
                github_get=github_get,
                mailbox_lister=mailbox_lister,
                now=moment,
            )
        except Exception as exc:  # noqa: BLE001 - keep checking the other watches
            logger.exception("Watch %s failed outside the normal guard.", watch.get("id"))
            result = {
                "watch_id": int(watch["id"]),
                "kind": watch.get("kind"),
                "status": "failed",
                "notice": None,
                "error": _plain_line(str(exc) or "The check failed.", 300),
            }
        results.append(result)
    return results
