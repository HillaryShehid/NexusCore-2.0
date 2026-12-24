"""API keys for other apps that call the Nexus assistant.

The raw secret is generated once and returned only at creation. The database
stores a SHA-256 hash and a short prefix. Each key has plain-word scopes and
stored per-minute and per-day request limits. Every authenticated call writes a
usage row with the key id, scope used and outcome.
"""

from __future__ import annotations

import hashlib
import json
import secrets
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.db import connect, initialize

KEY_PREFIX = "nxk_live_"
VALID_SCOPES = ("chat", "jobs", "sites", "email", "read")
DEFAULT_SCOPES = ("chat", "read")
DEFAULT_REQUESTS_PER_MINUTE = 30
DEFAULT_REQUESTS_PER_DAY = 500
MAX_REQUESTS_PER_MINUTE = 600
MAX_REQUESTS_PER_DAY = 100000
MAX_KEYS_PER_USER = 20
NAME_LIMIT = 80


class ApiKeyError(ValueError):
    """A plain reason a key cannot be created or changed."""


def _now(now: datetime | None = None) -> datetime:
    value = now or datetime.now(timezone.utc)
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _stamp(now: datetime | None = None) -> str:
    return _now(now).isoformat(timespec="seconds")


def _hash(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def normalize_scopes(value: Any) -> list[str]:
    """Accept plain scope words, in any order, without duplicates."""
    if isinstance(value, str):
        items = [part.strip().lower() for part in value.replace(" ", ",").split(",")]
    elif isinstance(value, (list, tuple, set)):
        items = [str(part).strip().lower() for part in value]
    else:
        items = []
    cleaned: list[str] = []
    for item in items:
        if not item:
            continue
        if item not in VALID_SCOPES:
            raise ApiKeyError(
                "Use these scopes only: " + ", ".join(VALID_SCOPES) + "."
            )
        if item not in cleaned:
            cleaned.append(item)
    return cleaned or list(DEFAULT_SCOPES)


def _scopes_from_row(row: Any) -> list[str]:
    raw = str(row["scopes"] or "")
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        parsed = [part.strip() for part in raw.split(",")]
    if not isinstance(parsed, list):
        parsed = []
    return [str(item).strip().lower() for item in parsed if str(item).strip()]


def _public_row(row: Any, *, include_usage: bool = False) -> dict[str, Any]:
    data = dict(row)
    data.pop("key_hash", None)
    scopes = _scopes_from_row(row)
    prefix = str(row["prefix"] or "")
    revoked = data.get("revoked_at")
    item: dict[str, Any] = {
        "id": data["id"],
        "user_id": data["user_id"],
        "account_label": data.get("account_label") or data["user_id"],
        "name": data["name"],
        "prefix": prefix,
        "masked_key": f"{prefix}…" if prefix else "••••",
        "scopes": scopes,
        "requests_per_minute": int(data.get("requests_per_minute") or 0),
        "requests_per_day": int(data.get("requests_per_day") or 0),
        "created_at": data.get("created_at") or "",
        "last_used_at": data.get("last_used_at"),
        "revoked_at": revoked,
        "revoked": bool(revoked),
        "active": not bool(revoked),
    }
    if include_usage:
        item["usage"] = data.get("usage") or {}
    return item


class AssistantApiKeyStore:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        initialize(self.path)

    def create(
        self,
        user_id: str,
        name: str,
        *,
        scopes: Any = None,
        requests_per_minute: int = DEFAULT_REQUESTS_PER_MINUTE,
        requests_per_day: int = DEFAULT_REQUESTS_PER_DAY,
    ) -> dict[str, Any]:
        cleaned = " ".join(str(name or "").split())[:NAME_LIMIT]
        if not cleaned:
            raise ApiKeyError("Give the API key a name so you know where it is used.")
        clean_scopes = normalize_scopes(scopes)
        try:
            per_minute = int(requests_per_minute)
            per_day = int(requests_per_day)
        except (TypeError, ValueError) as exc:
            raise ApiKeyError("Enter whole numbers for the request limits.") from exc
        if per_minute < 1 or per_minute > MAX_REQUESTS_PER_MINUTE:
            raise ApiKeyError(
                f"Requests per minute must be between 1 and {MAX_REQUESTS_PER_MINUTE}."
            )
        if per_day < 1 or per_day > MAX_REQUESTS_PER_DAY:
            raise ApiKeyError(
                f"Requests per day must be between 1 and {MAX_REQUESTS_PER_DAY}."
            )
        timestamp = _stamp()
        key_id = f"nak_{uuid4().hex[:16]}"
        raw = f"{KEY_PREFIX}{secrets.token_urlsafe(24)}"
        prefix = raw[:16]
        with closing(connect(self.path)) as connection:
            active = connection.execute(
                "SELECT COUNT(*) AS total FROM nexus_api_keys"
                " WHERE user_id = ? AND revoked_at IS NULL",
                (user_id,),
            ).fetchone()
            if active is not None and int(active["total"] or 0) >= MAX_KEYS_PER_USER:
                raise ApiKeyError(
                    f"An account can have up to {MAX_KEYS_PER_USER} active assistant keys."
                )
            connection.execute(
                "INSERT INTO nexus_api_keys"
                " (id, user_id, name, prefix, key_hash, scopes,"
                "  requests_per_minute, requests_per_day, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    key_id,
                    user_id,
                    cleaned,
                    prefix,
                    _hash(raw),
                    json.dumps(clean_scopes),
                    per_minute,
                    per_day,
                    timestamp,
                ),
            )
            connection.commit()
            row = connection.execute(
                "SELECT k.*, COALESCE(u.name, u.email, k.user_id) AS account_label"
                " FROM nexus_api_keys k LEFT JOIN users u ON u.id = k.user_id"
                " WHERE k.id = ?",
                (key_id,),
            ).fetchone()
        item = _public_row(row)
        # The raw secret exists only in this response. It is never stored.
        item["secret"] = raw
        return item

    def list_keys(
        self,
        user_id: str,
        *,
        include_all: bool = False,
    ) -> list[dict[str, Any]]:
        clause = "" if include_all else " WHERE k.user_id = ?"
        params: tuple[Any, ...] = () if include_all else (user_id,)
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT k.*, COALESCE(u.name, u.email, k.user_id) AS account_label"
                " FROM nexus_api_keys k LEFT JOIN users u ON u.id = k.user_id"
                + clause
                + " ORDER BY k.created_at DESC, k.id DESC",
                params,
            ).fetchall()
            items = []
            for row in rows:
                item = _public_row(row, include_usage=True)
                item["usage"] = self._usage_summary(connection, str(row["id"]))
                items.append(item)
        return items

    def get_key(
        self,
        key_id: str,
        user_id: str,
        *,
        include_all: bool = False,
    ) -> dict[str, Any] | None:
        clause = " WHERE k.id = ?" if include_all else " WHERE k.id = ? AND k.user_id = ?"
        params: tuple[Any, ...] = (key_id,) if include_all else (key_id, user_id)
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT k.*, COALESCE(u.name, u.email, k.user_id) AS account_label"
                " FROM nexus_api_keys k LEFT JOIN users u ON u.id = k.user_id"
                + clause,
                params,
            ).fetchone()
            if row is None:
                return None
            return _public_row(row, include_usage=True)

    def revoke(
        self,
        key_id: str,
        user_id: str,
        *,
        include_all: bool = False,
    ) -> dict[str, Any] | None:
        timestamp = _stamp()
        clause = " WHERE id = ?" if include_all else " WHERE id = ? AND user_id = ?"
        params: tuple[Any, ...] = (key_id,) if include_all else (key_id, user_id)
        with closing(connect(self.path)) as connection:
            cursor = connection.execute(
                "UPDATE nexus_api_keys SET revoked_at = ?" + clause + " AND revoked_at IS NULL",
                (timestamp, *params),
            )
            connection.commit()
            if int(cursor.rowcount or 0) <= 0:
                return None
        return self.get_key(key_id, user_id, include_all=include_all)

    def authenticate(self, raw_key: str) -> dict[str, Any] | None:
        """Return the active key row for a raw secret, or None."""
        value = (raw_key or "").strip()
        if not value.startswith(KEY_PREFIX) or len(value) <= len(KEY_PREFIX) + 8:
            return None
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT k.*, COALESCE(u.name, u.email, k.user_id) AS account_label"
                " FROM nexus_api_keys k LEFT JOIN users u ON u.id = k.user_id"
                " WHERE k.key_hash = ? AND k.revoked_at IS NULL",
                (_hash(value),),
            ).fetchone()
        if row is None:
            return None
        return _public_row(row)

    def has_scope(self, key: dict[str, Any], scope: str) -> bool:
        return scope in set(key.get("scopes") or [])

    def _usage_summary(self, connection: Any, key_id: str, now: datetime | None = None) -> dict[str, Any]:
        moment = _now(now)
        minute_cut = (moment - timedelta(seconds=60)).isoformat(timespec="seconds")
        day_cut = moment.date().isoformat()
        row = connection.execute(
            "SELECT"
            " COALESCE(SUM(CASE WHEN is_request = 1 THEN 1 ELSE 0 END), 0) AS total,"
            " COALESCE(SUM(CASE WHEN is_request = 1 AND created_at >= ? THEN 1 ELSE 0 END), 0) AS last_minute,"
            " COALESCE(SUM(CASE WHEN is_request = 1 AND substr(created_at, 1, 10) = ? THEN 1 ELSE 0 END), 0) AS last_day"
            " FROM nexus_api_key_usage WHERE key_id = ?",
            (minute_cut, day_cut, key_id),
        ).fetchone()
        return {
            "total": int(row["total"] or 0) if row else 0,
            "last_minute": int(row["last_minute"] or 0) if row else 0,
            "last_day": int(row["last_day"] or 0) if row else 0,
        }

    def usage(
        self,
        key_id: str,
        user_id: str,
        *,
        include_all: bool = False,
        limit: int = 20,
        now: datetime | None = None,
    ) -> dict[str, Any] | None:
        key = self.get_key(key_id, user_id, include_all=include_all)
        if key is None:
            return None
        with closing(connect(self.path)) as connection:
            summary = self._usage_summary(connection, key_id, now=now)
            rows = connection.execute(
                "SELECT id, key_id, user_id, scope, outcome, detail, is_request, created_at"
                " FROM nexus_api_key_usage WHERE key_id = ?"
                " ORDER BY id DESC LIMIT ?",
                (key_id, max(1, min(int(limit), 100))),
            ).fetchall()
        return {
            "key": key,
            **summary,
            "recent": [dict(row) for row in rows],
        }

    def check_rate_limit(
        self,
        key: dict[str, Any],
        *,
        now: datetime | None = None,
    ) -> tuple[bool, str, int]:
        """Return (allowed, reason, retry_after_seconds) using stored usage."""
        moment = _now(now)
        minute_cut = (moment - timedelta(seconds=60)).isoformat(timespec="seconds")
        day_cut = moment.date().isoformat()
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT"
                " COALESCE(SUM(CASE WHEN is_request = 1 AND created_at >= ? THEN 1 ELSE 0 END), 0) AS minute_count,"
                " COALESCE(SUM(CASE WHEN is_request = 1 AND substr(created_at, 1, 10) = ? THEN 1 ELSE 0 END), 0) AS day_count"
                " FROM nexus_api_key_usage WHERE key_id = ?",
                (minute_cut, day_cut, str(key["id"])),
            ).fetchone()
            minute_count = int(row["minute_count"] or 0) if row else 0
            day_count = int(row["day_count"] or 0) if row else 0
            per_minute = max(1, int(key.get("requests_per_minute") or DEFAULT_REQUESTS_PER_MINUTE))
            per_day = max(1, int(key.get("requests_per_day") or DEFAULT_REQUESTS_PER_DAY))
            if day_count >= per_day:
                return False, f"This key is over its limit of {per_day} requests per day.", 3600
            if minute_count >= per_minute:
                oldest = connection.execute(
                    "SELECT created_at FROM nexus_api_key_usage"
                    " WHERE key_id = ? AND is_request = 1 AND created_at >= ?"
                    " ORDER BY created_at ASC LIMIT 1",
                    (str(key["id"]), minute_cut),
                ).fetchone()
                retry = 60
                if oldest is not None:
                    try:
                        then = datetime.fromisoformat(str(oldest["created_at"]).replace("Z", "+00:00"))
                        if then.tzinfo is None:
                            then = then.replace(tzinfo=timezone.utc)
                        retry = max(1, int(60 - (moment - then.astimezone(timezone.utc)).total_seconds()))
                    except ValueError:
                        retry = 60
                return (
                    False,
                    f"This key is over its limit of {per_minute} requests per minute.",
                    min(60, retry),
                )
        return True, "", 0

    def record_usage(
        self,
        key_id: str,
        user_id: str,
        scope: str,
        outcome: str,
        *,
        detail: str = "",
        is_request: bool = True,
        now: datetime | None = None,
    ) -> None:
        stamp = _stamp(now)
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO nexus_api_key_usage"
                " (key_id, user_id, scope, outcome, detail, is_request, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    key_id,
                    user_id,
                    " ".join(str(scope or "").split())[:40],
                    " ".join(str(outcome or "").split())[:40],
                    " ".join(str(detail or "").split())[:240],
                    1 if is_request else 0,
                    stamp,
                ),
            )
            connection.execute(
                "UPDATE nexus_api_keys SET last_used_at = ? WHERE id = ?",
                (stamp, key_id),
            )
            connection.commit()


__all__ = [
    "ApiKeyError",
    "AssistantApiKeyStore",
    "DEFAULT_SCOPES",
    "KEY_PREFIX",
    "MAX_KEYS_PER_USER",
    "VALID_SCOPES",
    "normalize_scopes",
]
