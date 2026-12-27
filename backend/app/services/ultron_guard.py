"""Ultron guard: an approval gate before risky actions and the wake-word setting.

Cloud Nexus cannot move a Windows mouse or install OpenUltron. This module
covers the cloud-safe parts: every risky tool call asks the owner first, and
the browser mic can listen for a wake word (default "ultron").
"""

from __future__ import annotations

import hashlib
import json
import re
from contextlib import closing
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from app.db import connect, initialize

DEFAULT_WAKE_WORD = "ultron"

_RISKY_WORDS = (
    "delete",
    "remove",
    "drop",
    "destroy",
    "send",
    "publish",
    "deploy",
    "pay",
    "purchase",
    "transfer",
    "spend",
    "buy",
    "order",
    "refund",
    "tweet",
    "email",
    "outreach",
    "sms",
    "shell",
    "exec",
    "command",
    "upload",
    "checkout",
    "charge",
    "subscribe",
    "unsubscribe",
)
_RISKY_NAME = re.compile(
    r"(?:^|_)(?:" + "|".join(re.escape(word) for word in _RISKY_WORDS) + r")(?:_|$)",
    re.IGNORECASE,
)
_RISKY_ARG_VALUES = {
    "delete",
    "remove",
    "drop",
    "destroy",
    "send",
    "publish",
    "deploy",
    "pay",
    "purchase",
    "transfer",
    "spend",
    "buy",
    "order",
    "refund",
    "tweet",
    "email",
    "sms",
    "charge",
    "checkout",
    "subscribe",
    "unsubscribe",
}
_RISKY_ARG_KEYS = {"action", "operation", "op", "command", "cmd", "mode"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _raw(value: Any, limit: int = 400) -> str:
    return " ".join(str(value or "").split())[:limit]


def _ensure(path: Any) -> None:
    initialize(path)
    with closing(connect(path)) as connection:
        connection.execute(
            "CREATE TABLE IF NOT EXISTS ultron_approvals ("
            " id TEXT PRIMARY KEY, user_id TEXT NOT NULL, tool TEXT NOT NULL,"
            " action_key TEXT NOT NULL, args_summary TEXT NOT NULL,"
            " reason TEXT NOT NULL, status TEXT NOT NULL,"
            " created_at TEXT NOT NULL, decided_at TEXT NOT NULL DEFAULT '',"
            " consumed_at TEXT NOT NULL DEFAULT '')"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_ultron_approvals_user"
            " ON ultron_approvals (user_id, status, created_at)"
        )
        connection.commit()


def looks_risky(tool: str, arguments: Any = None) -> bool:
    """True for money, external sends, publishing, deletes or shell actions."""
    name = str(tool or "").strip().lower()
    if not name:
        return False
    if name.startswith("mcp__"):
        # Connector tools carry their own risky flag and approval list.
        return False
    if _RISKY_NAME.search(name):
        return True
    data = arguments if isinstance(arguments, dict) else {}
    for key in _RISKY_ARG_KEYS:
        value = str(data.get(key) or "").strip().lower()
        if value in _RISKY_ARG_VALUES:
            return True
    return False


def risk_reason(tool: str, arguments: Any = None) -> str:
    name = str(tool or "action")
    if _RISKY_NAME.search(name):
        return f"“{name}” can change money, send something outside, publish or delete."
    return f"“{name}” asks to run a risky action."


def _settings_key(user_id: str) -> str:
    return f"ultron:settings:{user_id}"


def _read_settings(path: Any, user_id: str) -> dict[str, Any]:
    _ensure(path)
    with closing(connect(path)) as connection:
        row = connection.execute(
            "SELECT value FROM app_settings WHERE name = ?",
            (_settings_key(user_id),),
        ).fetchone()
    data: dict[str, Any] = {}
    if row is not None:
        try:
            parsed = json.loads(str(row["value"] or "{}"))
            if isinstance(parsed, dict):
                data = parsed
        except (TypeError, ValueError):
            data = {}
    wake_word = _raw(data.get("wake_word") or DEFAULT_WAKE_WORD, 30).lower()
    if not re.fullmatch(r"[a-z0-9 ]{2,30}", wake_word):
        wake_word = DEFAULT_WAKE_WORD
    return {
        "wake_word": wake_word,
        "wake_enabled": bool(data.get("wake_enabled")),
    }


def read_settings(path: Any, user_id: str) -> dict[str, Any]:
    return _read_settings(path, user_id)


def save_settings(
    path: Any,
    user_id: str,
    *,
    wake_word: Any = None,
    wake_enabled: Any = None,
) -> dict[str, Any]:
    current = _read_settings(path, user_id)
    if wake_word is not None:
        cleaned = _raw(wake_word, 30).lower()
        if not re.fullmatch(r"[a-z0-9 ]{2,30}", cleaned):
            raise ValueError("Use a wake word with 2 to 30 letters, numbers or spaces.")
        current["wake_word"] = cleaned
    if wake_enabled is not None:
        current["wake_enabled"] = bool(wake_enabled)
    _ensure(path)
    with closing(connect(path)) as connection:
        connection.execute(
            "INSERT INTO app_settings (name, value, updated_at)"
            " VALUES (?, ?, ?)"
            " ON CONFLICT(name) DO UPDATE SET value = excluded.value,"
            " updated_at = excluded.updated_at",
            (_settings_key(user_id), json.dumps(current), _now()),
        )
        connection.commit()
    return current


def _row(row: Any) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "tool": str(row["tool"]),
        "arguments": str(row["args_summary"]),
        "reason": str(row["reason"]),
        "status": str(row["status"]),
        "created_at": str(row["created_at"]),
        "decided_at": str(row["decided_at"] or ""),
        "consumed_at": str(row["consumed_at"] or ""),
    }


class UltronGuard:
    """One-shot owner approval store for risky tool calls."""

    def __init__(self, path: Any, user_id: str) -> None:
        self.path = path
        self.user_id = user_id
        _ensure(path)

    def _action_key(self, tool: str, arguments: Any) -> str:
        try:
            payload = json.dumps(arguments, sort_keys=True, default=str, ensure_ascii=True)
        except (TypeError, ValueError):
            payload = str(arguments)
        return hashlib.sha256(f"{tool}:{payload}".encode("utf-8")).hexdigest()

    def list_approvals(self, status: str = "all", limit: int = 50) -> list[dict[str, Any]]:
        _ensure(self.path)
        capped = max(1, min(int(limit), 200))
        with closing(connect(self.path)) as connection:
            if status in {"pending", "approved", "rejected"}:
                rows = connection.execute(
                    "SELECT * FROM ultron_approvals WHERE user_id = ? AND status = ?"
                    " ORDER BY created_at DESC, id DESC LIMIT ?",
                    (self.user_id, status, capped),
                ).fetchall()
            else:
                rows = connection.execute(
                    "SELECT * FROM ultron_approvals WHERE user_id = ?"
                    " ORDER BY created_at DESC, id DESC LIMIT ?",
                    (self.user_id, capped),
                ).fetchall()
        return [_row(row) for row in rows]

    def pending_count(self) -> int:
        _ensure(self.path)
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT COUNT(*) AS n FROM ultron_approvals"
                " WHERE user_id = ? AND status = 'pending'",
                (self.user_id,),
            ).fetchone()
        return int(row["n"] or 0) if row is not None else 0

    def decide(self, approval_id: str, approve: bool) -> dict[str, Any] | None:
        _ensure(self.path)
        stamp = _now()
        status = "approved" if approve else "rejected"
        with closing(connect(self.path)) as connection:
            cursor = connection.execute(
                "UPDATE ultron_approvals SET status = ?, decided_at = ?"
                " WHERE id = ? AND user_id = ? AND status = 'pending'",
                (status, stamp, approval_id, self.user_id),
            )
            connection.commit()
            if cursor.rowcount == 0:
                return None
            row = connection.execute(
                "SELECT * FROM ultron_approvals WHERE id = ? AND user_id = ?",
                (approval_id, self.user_id),
            ).fetchone()
        return _row(row) if row is not None else None

    def check(self, tool: str, arguments: Any = None) -> dict[str, Any]:
        """Return allowed=True only for safe actions or a one-shot approval."""
        if not looks_risky(tool, arguments):
            return {"allowed": True, "required": False}
        _ensure(self.path)
        key = self._action_key(tool, arguments)
        reason = risk_reason(tool, arguments)
        try:
            summary = _raw(json.dumps(arguments, ensure_ascii=False, default=str), 500)
        except (TypeError, ValueError):
            summary = _raw(arguments, 500)
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT * FROM ultron_approvals WHERE user_id = ? AND action_key = ?"
                " AND status IN ('pending', 'approved') ORDER BY created_at DESC LIMIT 1",
                (self.user_id, key),
            ).fetchone()
            if row is not None and str(row["status"]) == "approved" and not row["consumed_at"]:
                connection.execute(
                    "UPDATE ultron_approvals SET consumed_at = ? WHERE id = ?",
                    (_now(), row["id"]),
                )
                connection.commit()
                return {"allowed": True, "required": True, "approval_id": str(row["id"])}
            if row is not None and str(row["status"]) == "pending":
                connection.commit()
                return {
                    "allowed": False,
                    "required": True,
                    "approval_id": str(row["id"]),
                    "message": (
                        f"Ultron guard asks first: {reason} It is waiting in Ultron approvals "
                        f"({row['id']}). It did not run. Tell the owner to approve it, then ask again."
                    ),
                }
        approval_id = "ult_" + uuid4().hex[:12]
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO ultron_approvals"
                " (id, user_id, tool, action_key, args_summary, reason, status, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, 'pending', ?)",
                (approval_id, self.user_id, _raw(tool, 80), key, summary, reason, _now()),
            )
            connection.commit()
        return {
            "allowed": False,
            "required": True,
            "approval_id": approval_id,
            "message": (
                f"Ultron guard asks first: {reason} It did not run. Approval {approval_id} "
                "is waiting for the owner. Tell the owner to approve it, then ask again."
            ),
        }
