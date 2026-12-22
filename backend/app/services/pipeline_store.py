"""Storage helpers for the autonomous acquisition pipeline.

Three small pieces live here so every service can use them without a cycle:
settings in ``app_settings``, the pipeline job log, and do-not-contact
suppressions. All dates are ISO 8601 UTC strings.
"""

from __future__ import annotations

import json
import threading
import time as time_module
from contextlib import closing
from datetime import datetime, time, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

from app.db import LOCAL_USER_ID, connect, initialize
from app.services.undo_store import record_undo as write_undo

PIPELINE_PAUSED = "pipeline_paused"
PIPELINE_SENDING_PAUSED = "pipeline_sending_paused"
PIPELINE_DAILY_SEND_CAP = "pipeline_daily_send_cap"
DEFAULT_DAILY_SEND_CAP = 10
MAX_DAILY_SEND_CAP = 100
SETTINGS_CACHE_TTL_SECONDS = 2.0
_SETTINGS_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_SETTINGS_LOCK = threading.Lock()
TORONTO = ZoneInfo("America/Toronto")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _decode_setting(value: Any, default: str = "") -> str:
    if value is None:
        return default
    if isinstance(value, str) and len(value) >= 2 and value[0] == value[-1] == '"':
        try:
            decoded = json.loads(value)
            if isinstance(decoded, str):
                return decoded
        except ValueError:
            pass
    return str(value)


def _raw_setting(path: str | Path, name: str, default: str = "") -> str:
    initialize(Path(path))
    with closing(connect(Path(path))) as connection:
        row = connection.execute(
            "SELECT value FROM app_settings WHERE name = ?", (name,)
        ).fetchone()
    if row is None:
        return default
    return _decode_setting(row["value"], default)


def _invalidate_settings_cache(path: str | Path) -> None:
    with _SETTINGS_LOCK:
        _SETTINGS_CACHE.pop(str(Path(path)), None)


def _write_setting(path: str | Path, name: str, value: str) -> None:
    initialize(Path(path))
    stamp = _now()
    with closing(connect(Path(path))) as connection:
        connection.execute(
            "INSERT INTO app_settings (name, value, updated_at) VALUES (?, ?, ?)"
            " ON CONFLICT(name) DO UPDATE SET value = excluded.value,"
            " updated_at = excluded.updated_at",
            (name, value, stamp),
        )
        connection.commit()


def _as_bool(value: Any) -> bool:
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def _normalized_settings(raw: dict[str, str]) -> dict[str, Any]:
    try:
        cap = int(str(raw.get(PIPELINE_DAILY_SEND_CAP, DEFAULT_DAILY_SEND_CAP)).strip())
    except (TypeError, ValueError):
        cap = DEFAULT_DAILY_SEND_CAP
    cap = max(1, min(MAX_DAILY_SEND_CAP, cap))
    return {
        "paused": _as_bool(raw.get(PIPELINE_PAUSED, "0")),
        "sending_paused": _as_bool(raw.get(PIPELINE_SENDING_PAUSED, "0")),
        "daily_send_cap": cap,
    }


def get_pipeline_settings(path: str | Path) -> dict[str, Any]:
    """Read pipeline switches once per short TTL, not on every check."""
    target = Path(path)
    key = str(target)
    now = time_module.monotonic()
    with _SETTINGS_LOCK:
        cached = _SETTINGS_CACHE.get(key)
        if cached is not None and now - cached[0] < SETTINGS_CACHE_TTL_SECONDS:
            return dict(cached[1])
    initialize(target)
    names = (PIPELINE_PAUSED, PIPELINE_SENDING_PAUSED, PIPELINE_DAILY_SEND_CAP)
    with closing(connect(target)) as connection:
        rows = connection.execute(
            "SELECT name, value FROM app_settings WHERE name IN (?, ?, ?)", names
        ).fetchall()
    raw = {
        str(row["name"]): _decode_setting(row["value"])
        for row in rows
    }
    settings = _normalized_settings(raw)
    with _SETTINGS_LOCK:
        _SETTINGS_CACHE[key] = (time_module.monotonic(), dict(settings))
    return dict(settings)


def set_pipeline_settings(path: str | Path, changes: dict[str, Any]) -> dict[str, Any]:
    updates: list[tuple[str, str]] = []
    if "paused" in changes and changes["paused"] is not None:
        updates.append((PIPELINE_PAUSED, "1" if _as_bool(changes["paused"]) else "0"))
    if "sending_paused" in changes and changes["sending_paused"] is not None:
        updates.append(
            (
                PIPELINE_SENDING_PAUSED,
                "1" if _as_bool(changes["sending_paused"]) else "0",
            )
        )
    if "daily_send_cap" in changes and changes["daily_send_cap"] is not None:
        try:
            cap = int(changes["daily_send_cap"])
        except (TypeError, ValueError) as exc:
            raise ValueError("Daily send cap must be a whole number.") from exc
        if cap < 1 or cap > MAX_DAILY_SEND_CAP:
            raise ValueError(
                f"Daily send cap must be between 1 and {MAX_DAILY_SEND_CAP}."
            )
        updates.append((PIPELINE_DAILY_SEND_CAP, str(cap)))
    if updates:
        target = Path(path)
        initialize(target)
        stamp = _now()
        old_states: dict[str, dict[str, Any]] = {}
        with closing(connect(target)) as connection:
            for name, value in updates:
                existing = connection.execute(
                    "SELECT value, updated_at FROM app_settings WHERE name = ?",
                    (name,),
                ).fetchone()
                if existing is None:
                    old_states[name] = {"exists": False}
                else:
                    old_states[name] = {
                        "exists": True,
                        "value": existing["value"],
                        "updated_at": existing["updated_at"],
                    }
                connection.execute(
                    "INSERT INTO app_settings (name, value, updated_at) VALUES (?, ?, ?)"
                    " ON CONFLICT(name) DO UPDATE SET value = excluded.value,"
                    " updated_at = excluded.updated_at",
                    (name, value, stamp),
                )
            connection.commit()
        for name, value in updates:
            old_state = old_states.get(name) or {"exists": False}
            if old_state.get("exists") and str(old_state.get("value")) == value:
                continue
            write_undo(
                LOCAL_USER_ID,
                target,
                entity_type="app_setting",
                entity_id=name,
                action=f"Changed the {name.replace('_', ' ')} setting",
                old_state=old_state,
                new_state={"exists": True, "value": value, "updated_at": stamp},
                where="Pipeline settings",
            )
        _invalidate_settings_cache(target)
    return get_pipeline_settings(path)


def pipeline_paused(path: str | Path) -> bool:
    return bool(get_pipeline_settings(path)["paused"])


def sending_paused(path: str | Path) -> bool:
    return bool(get_pipeline_settings(path)["sending_paused"])


def local_day_start(moment: datetime) -> datetime:
    current = moment
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    local = current.astimezone(TORONTO)
    start = datetime.combine(local.date(), time.min, tzinfo=TORONTO)
    return start.astimezone(timezone.utc)


def sent_today(path: str | Path, user_id: str, *, now: datetime | None = None) -> int:
    """Count outbound outreach sends for this account since local midnight."""
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    start = local_day_start(current).isoformat(timespec="seconds")
    initialize(Path(path))
    with closing(connect(Path(path))) as connection:
        row = connection.execute(
            "SELECT COUNT(*) AS total FROM researcher_outreach_sends"
            " WHERE user_id = ? AND sent_at >= ?",
            (user_id, start),
        ).fetchone()
    return int(row["total"] or 0)


def add_suppression(
    path: str | Path,
    user_id: str,
    email: str,
    *,
    reason: str = "",
    lead_id: str | None = None,
) -> None:
    cleaned = (email or "").strip().lower()
    if not cleaned:
        return
    initialize(Path(path))
    with closing(connect(Path(path))) as connection:
        connection.execute(
            "INSERT INTO outreach_suppressions"
            " (user_id, email, reason, lead_id, created_at) VALUES (?, ?, ?, ?, ?)"
            " ON CONFLICT(user_id, email) DO UPDATE SET reason = excluded.reason,"
            " lead_id = COALESCE(excluded.lead_id, outreach_suppressions.lead_id)",
            (
                user_id or LOCAL_USER_ID,
                cleaned,
                (reason or "do not contact")[:500],
                lead_id,
                _now(),
            ),
        )
        connection.commit()


def is_suppressed(path: str | Path, user_id: str, email: str) -> bool:
    cleaned = (email or "").strip().lower()
    if not cleaned:
        return False
    initialize(Path(path))
    with closing(connect(Path(path))) as connection:
        row = connection.execute(
            "SELECT 1 FROM outreach_suppressions WHERE user_id = ? AND email = ?",
            (user_id or LOCAL_USER_ID, cleaned),
        ).fetchone()
    return row is not None


def log_job(
    path: str | Path,
    user_id: str,
    job_type: str,
    title: str,
    status: str,
    summary: str,
    *,
    detail: dict[str, Any] | None = None,
    lead_id: str | None = None,
    error: str = "",
    created_at: str | None = None,
    finished_at: str | None = None,
) -> dict[str, Any]:
    initialize(Path(path))
    job_id = uuid4().hex
    stamp = created_at or _now()
    done = finished_at or stamp
    with closing(connect(Path(path))) as connection:
        connection.execute(
            "INSERT INTO pipeline_jobs"
            " (id, user_id, job_type, title, status, summary, detail_json,"
            "  lead_id, error, created_at, finished_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                job_id,
                user_id or LOCAL_USER_ID,
                job_type[:40],
                title[:200],
                status[:20],
                summary[:2000],
                json.dumps(detail or {}, ensure_ascii=True, default=str),
                lead_id,
                (error or "")[:1000],
                stamp,
                done,
            ),
        )
        connection.commit()
    return {
        "id": job_id,
        "user_id": user_id or LOCAL_USER_ID,
        "job_type": job_type,
        "title": title,
        "status": status,
        "summary": summary,
        "detail": detail or {},
        "lead_id": lead_id,
        "error": error,
        "created_at": stamp,
        "finished_at": done,
    }


def list_jobs(
    path: str | Path, user_id: str = LOCAL_USER_ID, *, limit: int = 50
) -> list[dict[str, Any]]:
    initialize(Path(path))
    with closing(connect(Path(path))) as connection:
        rows = connection.execute(
            "SELECT * FROM pipeline_jobs WHERE user_id = ?"
            " ORDER BY created_at DESC, rowid DESC LIMIT ?",
            (user_id or LOCAL_USER_ID, max(1, min(int(limit), 200))),
        ).fetchall()
    jobs: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        raw = item.pop("detail_json", "{}")
        try:
            detail = json.loads(raw or "{}")
        except ValueError:
            detail = {}
        item["detail"] = detail if isinstance(detail, dict) else {}
        jobs.append(item)
    return jobs


def count_jobs(path: str | Path, user_id: str, job_type: str) -> int:
    initialize(Path(path))
    with closing(connect(Path(path))) as connection:
        row = connection.execute(
            "SELECT COUNT(*) AS total FROM pipeline_jobs"
            " WHERE user_id = ? AND job_type = ?",
            (user_id or LOCAL_USER_ID, job_type),
        ).fetchone()
    return int(row["total"] or 0)
