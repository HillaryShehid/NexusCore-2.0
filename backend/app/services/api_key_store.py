"""Per-account keys for the NexusRoute OpenAI-compatible endpoint.

A key is shown once, at creation. Only a SHA-256 hash and a short masked label
are saved, so a copy of the database cannot be used to call the endpoint. Keys
belong to one account and inherit that account's provider pool, routing
strategy, quotas and compression.
"""

from __future__ import annotations

import hashlib
import math
import secrets
import threading
import time
from collections import deque
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.db import connect, initialize

KEY_PREFIX = "nr_live_"
DEFAULT_RATE_LIMIT_PER_MINUTE = 60
MAX_RATE_LIMIT_PER_MINUTE = 600
MAX_KEYS_PER_ACCOUNT = 20
RATE_WINDOW_SECONDS = 60.0


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return default


def generate_api_key() -> str:
    """Return a new raw NexusRoute key. The caller shows it once."""
    return f"{KEY_PREFIX}{secrets.token_urlsafe(32)}"


def hash_api_key(raw_key: str) -> str:
    """Hash a high-entropy key before storage or lookup."""
    return hashlib.sha256((raw_key or "").encode("utf-8")).hexdigest()


def mask_api_key(raw_key: str) -> str:
    """Show only a short hint of the key, never the whole value."""
    value = (raw_key or "").strip()
    if value.startswith(KEY_PREFIX):
        body = value[len(KEY_PREFIX) :]
        prefix = KEY_PREFIX
    else:
        body = value
        prefix = ""
    if len(body) < 10:
        return "••••••••"
    return f"{prefix}{body[:4]}…{body[-4:]}"


def _public_row(row: Any) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "name": str(row["name"]),
        "masked_key": str(row["masked_key"]),
        "rate_limit_per_minute": _safe_int(
            row["rate_limit_per_minute"], DEFAULT_RATE_LIMIT_PER_MINUTE
        ),
        "requests": _safe_int(row["requests"]),
        "created_at": row["created_at"],
        "last_used_at": row["last_used_at"],
    }


class RouterApiKeyStore:
    """Create, list, revoke and authenticate NexusRoute endpoint keys."""

    def __init__(self, database_path: str | Path) -> None:
        self.database_path = str(database_path)
        initialize(self.database_path)

    def create(
        self,
        user_id: str,
        name: str,
        *,
        rate_limit_per_minute: int = DEFAULT_RATE_LIMIT_PER_MINUTE,
    ) -> dict[str, Any]:
        cleaned = (name or "").strip()[:60]
        if not cleaned:
            raise ValueError("Give the NexusRoute key a name.")
        try:
            limit = int(rate_limit_per_minute)
        except (TypeError, ValueError) as exc:
            raise ValueError("The rate limit must be a whole number.") from exc
        if limit < 1 or limit > MAX_RATE_LIMIT_PER_MINUTE:
            raise ValueError(
                f"Use a rate limit between 1 and {MAX_RATE_LIMIT_PER_MINUTE} requests per minute."
            )
        now = _now_iso()
        key_id = f"nrk_{secrets.token_hex(8)}"
        raw_key = generate_api_key()
        with closing(connect(self.database_path)) as connection:
            active = connection.execute(
                "SELECT COUNT(*) AS count FROM router_api_keys"
                " WHERE user_id = ? AND revoked_at IS NULL",
                (user_id,),
            ).fetchone()
            if active is not None and int(active["count"] or 0) >= MAX_KEYS_PER_ACCOUNT:
                raise ValueError(
                    f"An account can have up to {MAX_KEYS_PER_ACCOUNT} active NexusRoute keys."
                )
            connection.execute(
                "INSERT INTO router_api_keys"
                " (id, user_id, name, key_hash, masked_key, rate_limit_per_minute,"
                " requests, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, 0, ?)",
                (
                    key_id,
                    user_id,
                    cleaned,
                    hash_api_key(raw_key),
                    mask_api_key(raw_key),
                    limit,
                    now,
                ),
            )
            connection.commit()
        return {
            "id": key_id,
            "name": cleaned,
            "masked_key": mask_api_key(raw_key),
            "rate_limit_per_minute": limit,
            "requests": 0,
            "created_at": now,
            "last_used_at": None,
            # Shown once in the create response. It is never stored or listed.
            "key": raw_key,
        }

    def list(self, user_id: str) -> list[dict[str, Any]]:
        with closing(connect(self.database_path)) as connection:
            rows = connection.execute(
                "SELECT id, name, masked_key, rate_limit_per_minute, requests,"
                " created_at, last_used_at"
                " FROM router_api_keys"
                " WHERE user_id = ? AND revoked_at IS NULL"
                " ORDER BY created_at DESC, id DESC",
                (user_id,),
            ).fetchall()
        return [_public_row(row) for row in rows]

    def revoke(self, user_id: str, key_id: str) -> bool:
        with closing(connect(self.database_path)) as connection:
            cursor = connection.execute(
                "UPDATE router_api_keys SET revoked_at = ?"
                " WHERE id = ? AND user_id = ? AND revoked_at IS NULL",
                (_now_iso(), key_id, user_id),
            )
            connection.commit()
            return bool(cursor.rowcount)

    def authenticate(self, raw_key: str) -> dict[str, Any] | None:
        """Return the active key row for a raw Bearer token, or None."""
        value = (raw_key or "").strip()
        if not value.startswith(KEY_PREFIX) or len(value) <= len(KEY_PREFIX):
            return None
        digest = hash_api_key(value)
        now = _now_iso()
        with closing(connect(self.database_path)) as connection:
            row = connection.execute(
                "SELECT id, user_id, name, masked_key, rate_limit_per_minute,"
                " requests, created_at, last_used_at"
                " FROM router_api_keys WHERE key_hash = ? AND revoked_at IS NULL",
                (digest,),
            ).fetchone()
            if row is None:
                return None
            connection.execute(
                "UPDATE router_api_keys"
                " SET last_used_at = ?, requests = requests + 1"
                " WHERE id = ?",
                (now, row["id"]),
            )
            connection.commit()
        payload = _public_row(row)
        payload["user_id"] = str(row["user_id"])
        payload["last_used_at"] = now
        payload["requests"] = payload["requests"] + 1
        return payload


class KeyRateLimiter:
    """Small in-process sliding window, one bucket per NexusRoute key."""

    def __init__(self, window_seconds: float = RATE_WINDOW_SECONDS) -> None:
        self.window_seconds = max(1.0, float(window_seconds))
        self._events: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def check(
        self, key_id: str, limit: int, *, now: float | None = None
    ) -> tuple[bool, int, int]:
        """Return (allowed, remaining, retry_after_seconds)."""
        moment = time.time() if now is None else now
        ceiling = max(1, int(limit))
        cutoff = moment - self.window_seconds
        with self._lock:
            bucket = self._events.setdefault(key_id, deque())
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= ceiling:
                retry_after = max(1, int(math.ceil(bucket[0] + self.window_seconds - moment)))
                return False, 0, retry_after
            bucket.append(moment)
            remaining = max(0, ceiling - len(bucket))
            return True, remaining, int(math.ceil(self.window_seconds))

    def reset(self, key_id: str | None = None) -> None:
        with self._lock:
            if key_id is None:
                self._events.clear()
            else:
                self._events.pop(key_id, None)

    def clear(self) -> None:
        self.reset(None)
