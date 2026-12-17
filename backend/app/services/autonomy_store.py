"""Storage for the autonomous 15-minute pass log, notices and safe locks.

Two small tables are added because the pass needs durable state across
requests: a readable job log (``nexus_passes``) and one-owner-notice-per-item
dedupe (``nexus_notices`` with a unique ``(user_id, dedupe_key)``). The pass
lock and one-time action markers reuse the existing ``app_settings`` table.
"""

from __future__ import annotations

import hashlib
import json
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.db import connect, initialize


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _load_json(raw: Any, fallback: Any) -> Any:
    if raw is None or raw == "":
        return fallback
    try:
        value = json.loads(str(raw))
    except (TypeError, ValueError):
        return fallback
    return value if isinstance(value, type(fallback)) else fallback


def _pass_row(row: Any) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "user_id": row["user_id"],
        "trigger": row["trigger"],
        "status": row["status"],
        "started_at": row["started_at"],
        "finished_at": row["finished_at"],
        "checked": _load_json(row["checked_json"], {}),
        "did": _load_json(row["did_json"], []),
        "needs": _load_json(row["needs_json"], []),
        "notified": int(row["notified"] or 0),
        "summary": row["summary"] or "",
    }


def _notice_row(row: Any) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "user_id": row["user_id"],
        "dedupe_key": row["dedupe_key"],
        "kind": row["kind"],
        "priority": row["priority"],
        "title": row["title"],
        "body": row["body"] or "",
        "action_url": row["action_url"] or "",
        "action_label": row["action_label"] or "",
        "push_status": row["push_status"],
        "pushed_at": row["pushed_at"],
        "seen_at": row["seen_at"],
        "created_at": row["created_at"],
    }


class AutonomyStore:
    """SQLite/Turso storage for pass logs, notices and lock rows."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        initialize(self.path)

    # ------------------------------------------------------------------ locks
    def claim_lock(
        self,
        user_id: str,
        token: str,
        now_ts: float,
        *,
        ttl_seconds: float = 600.0,
    ) -> bool:
        """Take the cross-instance pass lock. Stale locks expire safely."""
        name = f"nexus_pass_lock:{user_id}"
        stamp = _now()
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT value, updated_at FROM app_settings WHERE name = ?",
                (name,),
            ).fetchone()
            if row is not None:
                try:
                    current = json.loads(str(row["value"] or "{}"))
                except (TypeError, ValueError):
                    current = {}
                held_at = current.get("at") if isinstance(current, dict) else None
                try:
                    held_ts = float(held_at)
                except (TypeError, ValueError):
                    held_ts = 0.0
                if held_ts > 0 and now_ts - held_ts < ttl_seconds:
                    return False
                value = json.dumps({"token": token, "at": now_ts})
                cursor = connection.execute(
                    "UPDATE app_settings SET value = ?, updated_at = ?"
                    " WHERE name = ? AND value = ?",
                    (value, stamp, name, row["value"]),
                )
                connection.commit()
                return cursor.rowcount == 1
            try:
                connection.execute(
                    "INSERT INTO app_settings (name, value, updated_at) VALUES (?, ?, ?)",
                    (name, json.dumps({"token": token, "at": now_ts}), stamp),
                )
                connection.commit()
                return True
            except Exception:  # noqa: BLE001 - another pass claimed it first
                return False

    def release_lock(self, user_id: str, token: str) -> None:
        name = f"nexus_pass_lock:{user_id}"
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT value FROM app_settings WHERE name = ?", (name,)
            ).fetchone()
            if row is None:
                return
            try:
                current = json.loads(str(row["value"] or "{}"))
            except (TypeError, ValueError):
                current = {}
            if isinstance(current, dict) and current.get("token") == token:
                connection.execute("DELETE FROM app_settings WHERE name = ?", (name,))
                connection.commit()

    def claim_once(self, user_id: str, key: str) -> bool:
        """Return True once for a safe action marker such as a sale-watch retry."""
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:32]
        name = f"nexus_pass_once:{user_id}:{digest}"
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT name FROM app_settings WHERE name = ?", (name,)
            ).fetchone()
            if row is not None:
                return False
            try:
                connection.execute(
                    "INSERT INTO app_settings (name, value, updated_at) VALUES (?, ?, ?)",
                    (name, _now(), _now()),
                )
                connection.commit()
                return True
            except Exception:  # noqa: BLE001 - another instance claimed it
                return False

    def clear_once(self, user_id: str, key: str) -> None:
        """Forget a one-time action marker after the condition is healthy again."""
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:32]
        name = f"nexus_pass_once:{user_id}:{digest}"
        with closing(connect(self.path)) as connection:
            connection.execute("DELETE FROM app_settings WHERE name = ?", (name,))
            connection.commit()

    # ----------------------------------------------------------------- passes
    def record_pass(
        self,
        user_id: str,
        *,
        trigger: str,
        started_at: str,
        finished_at: str,
        checked: dict[str, int],
        did: list[str],
        needs: list[str],
        notified: int,
        status: str = "ok",
        summary: str = "",
    ) -> dict[str, Any]:
        with closing(connect(self.path)) as connection:
            cursor = connection.execute(
                "INSERT INTO nexus_passes"
                " (user_id, trigger, status, started_at, finished_at,"
                "  checked_json, did_json, needs_json, notified, summary)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    user_id,
                    trigger[:24] or "cron",
                    status,
                    started_at,
                    finished_at,
                    json.dumps(checked, ensure_ascii=True, separators=(",", ":")),
                    json.dumps(did, ensure_ascii=True),
                    json.dumps(needs, ensure_ascii=True),
                    int(notified),
                    summary[:500],
                ),
            )
            pass_id = int(cursor.lastrowid or 0)
            connection.commit()
            row = connection.execute(
                "SELECT * FROM nexus_passes WHERE id = ?", (pass_id,)
            ).fetchone()
        if row is None:  # pragma: no cover - insert just succeeded
            raise RuntimeError("The pass log could not be read after saving.")
        return _pass_row(row)

    def list_passes(self, user_id: str, limit: int = 10) -> list[dict[str, Any]]:
        capped = max(1, min(int(limit), 50))
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT * FROM nexus_passes WHERE user_id = ?"
                " ORDER BY id DESC LIMIT ?",
                (user_id, capped),
            ).fetchall()
        return [_pass_row(row) for row in rows]

    # ---------------------------------------------------------------- notices
    def add_notice(
        self,
        user_id: str,
        dedupe_key: str,
        *,
        kind: str,
        priority: str,
        title: str,
        body: str = "",
        action_url: str = "",
        action_label: str = "",
        push_status: str = "pending",
        created_at: str | None = None,
    ) -> tuple[dict[str, Any] | None, bool]:
        """Insert one notice per dedupe key. Returns (notice, created)."""
        timestamp = created_at or _now()
        with closing(connect(self.path)) as connection:
            existing = connection.execute(
                "SELECT * FROM nexus_notices WHERE user_id = ? AND dedupe_key = ?",
                (user_id, dedupe_key[:500]),
            ).fetchone()
            if existing is not None:
                return _notice_row(existing), False
            cursor = connection.execute(
                "INSERT OR IGNORE INTO nexus_notices"
                " (user_id, dedupe_key, kind, priority, title, body, action_url,"
                "  action_label, push_status, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    user_id,
                    dedupe_key[:500],
                    kind[:32] or "info",
                    priority if priority in {"low", "normal", "urgent"} else "normal",
                    title[:180],
                    body[:600],
                    action_url[:300],
                    action_label[:80],
                    push_status,
                    timestamp,
                ),
            )
            notice_id = int(cursor.lastrowid or 0)
            connection.commit()
            row = connection.execute(
                "SELECT * FROM nexus_notices WHERE user_id = ? AND dedupe_key = ?",
                (user_id, dedupe_key[:500]),
            ).fetchone()
        if row is None:  # pragma: no cover - insert just succeeded
            raise RuntimeError("The notice could not be read after saving.")
        created = cursor.rowcount > 0 and int(row["id"]) == notice_id
        return _notice_row(row), created

    def list_notices(self, user_id: str, limit: int = 20) -> list[dict[str, Any]]:
        capped = max(1, min(int(limit), 100))
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT * FROM nexus_notices WHERE user_id = ?"
                " ORDER BY id DESC LIMIT ?",
                (user_id, capped),
            ).fetchall()
        return [_notice_row(row) for row in rows]

    def quiet_notices(self, user_id: str, *, since_iso: str) -> list[dict[str, Any]]:
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT * FROM nexus_notices WHERE user_id = ?"
                " AND push_status = 'quiet' AND seen_at IS NULL AND created_at >= ?"
                " ORDER BY id ASC",
                (user_id, since_iso),
            ).fetchall()
        return [_notice_row(row) for row in rows]

    def set_push_status(
        self,
        notice_id: int,
        user_id: str,
        status: str,
        *,
        pushed_at: str | None = None,
    ) -> None:
        with closing(connect(self.path)) as connection:
            if pushed_at is not None:
                connection.execute(
                    "UPDATE nexus_notices SET push_status = ?, pushed_at = ?"
                    " WHERE id = ? AND user_id = ?",
                    (status, pushed_at, int(notice_id), user_id),
                )
            else:
                connection.execute(
                    "UPDATE nexus_notices SET push_status = ?"
                    " WHERE id = ? AND user_id = ?",
                    (status, int(notice_id), user_id),
                )
            connection.commit()

    def mark_seen(self, user_id: str) -> int:
        stamp = _now()
        with closing(connect(self.path)) as connection:
            cursor = connection.execute(
                "UPDATE nexus_notices SET seen_at = ?,"
                " push_status = CASE WHEN push_status = 'quiet' THEN 'skipped'"
                " ELSE push_status END"
                " WHERE user_id = ? AND seen_at IS NULL",
                (stamp, user_id),
            )
            connection.commit()
            return max(0, int(cursor.rowcount or 0))

    def clear_notices(self, user_id: str, dedupe_prefix: str) -> int:
        """Remove old notices after a site/job is healthy, so a new failure re-alerts."""
        escaped = (
            dedupe_prefix.replace("\\", "\\\\")
            .replace("%", "\\%")
            .replace("_", "\\_")
        )
        with closing(connect(self.path)) as connection:
            cursor = connection.execute(
                "DELETE FROM nexus_notices WHERE user_id = ?"
                " AND dedupe_key LIKE ? ESCAPE '\\'",
                (user_id, escaped + "%"),
            )
            connection.commit()
            return max(0, int(cursor.rowcount or 0))

    def activity(self, user_id: str, limit: int = 10) -> dict[str, Any]:
        return {
            "passes": self.list_passes(user_id, limit=limit),
            "notices": self.list_notices(user_id, limit=limit),
            "timezone": "America/Toronto",
        }
