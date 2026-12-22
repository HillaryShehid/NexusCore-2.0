"""One small shared undo log for changes Nexus makes on its own.

Every autonomous change writes one row through :func:`record_undo`: what
changed, where, when, and the old state needed for an exact inverse. The table
is deliberately small and never stores provider keys or parts of keys. For key
pool rows it keeps only the locator, label and model list.

Undo is one-use and expires after :data:`UNDO_WINDOW_DAYS` days. An inverse is
applied inside one database transaction after a strict check that the current
state is still the state Nexus left behind. If anything does not match, the
undo refuses with a plain message and changes nothing. Undoing an undo is not
possible because an undo never writes another undo row.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

from app.db import connect, initialize

logger = logging.getLogger(__name__)

UNDO_WINDOW_DAYS = 30
UNDO_WINDOW_LABEL = f"{UNDO_WINDOW_DAYS} days"
UNDO_LIMIT_DEFAULT = 8
UNDO_LIMIT_MAX = 30
TORONTO = ZoneInfo("America/Toronto")

ENTITY_TYPES = {
    "user_setting",
    "app_setting",
    "built_site",
    "key_pool",
    "partner",
    "owner_job",
    "pipeline_job",
}

DEFAULT_WHERE = {
    "user_setting": "Account settings",
    "app_setting": "Settings",
    "built_site": "Websites",
    "key_pool": "NexusRoute key pool",
    "partner": "Partners",
    "owner_job": "Owner jobs",
    "pipeline_job": "Pipeline",
}

SETTING_LABELS = {
    "name": "display name",
    "display_name": "display name",
    "timezone": "timezone",
    "personality": "personality",
    "pipeline_paused": "pipeline pause",
    "pipeline_sending_paused": "outreach sending pause",
    "pipeline_daily_send_cap": "daily send cap",
}

_SECRET_KEY_PARTS = (
    "api_key",
    "apikey",
    "masked_key",
    "key_hash",
    "password",
    "passwd",
    "secret",
    "token",
    "authorization",
    "cookie",
    "credential",
)

_KEY_POOL_FIELDS = ("entry_id", "provider", "label", "models")


class UndoError(ValueError):
    """A plain-language refusal. No target data was changed."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _parse_time(value: Any) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    else:
        raw = str(value or "").strip()
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(raw)
        except ValueError:
            parsed = datetime.now(timezone.utc)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="seconds")


def _clock_label(value: datetime) -> str:
    local = value.astimezone(TORONTO)
    hour = local.hour % 12 or 12
    suffix = "am" if local.hour < 12 else "pm"
    return f"{hour}:{local.minute:02d} {suffix}"


def _label_for(entity_type: str, entity_id: str) -> str:
    if entity_type in {"user_setting", "app_setting"}:
        return SETTING_LABELS.get(entity_id, entity_id.replace("_", " ").strip() or "setting")
    return entity_id


def _sanitize(value: Any) -> Any:
    """Drop secret-looking keys at every depth before anything is stored."""
    if isinstance(value, dict):
        cleaned: dict[str, Any] = {}
        for key, item in value.items():
            lowered = str(key).strip().lower()
            if any(part in lowered for part in _SECRET_KEY_PARTS):
                continue
            cleaned[str(key)] = _sanitize(item)
        return cleaned
    if isinstance(value, list):
        return [_sanitize(item) for item in value]
    if isinstance(value, tuple):
        return [_sanitize(item) for item in value]
    return value


def key_pool_state(pool: Any, entry: dict[str, Any]) -> dict[str, Any]:
    """Safe pool snapshot: locator, provider, label and model list only.

    Never include the API key, masked key, base URL credentials or any part of
    a key. The locator is needed to find the row; the label and models are
    what the owner sees and what an inverse can restore.
    """
    models: list[str] = []
    try:
        getter = getattr(pool, "_entry_models", None)
        raw_models = getter(entry) if callable(getter) else None
    except Exception:  # noqa: BLE001 - keep the snapshot safe and best effort
        raw_models = None
    if not isinstance(raw_models, list):
        raw_models = entry.get("custom_models") or entry.get("models") or []
    if isinstance(raw_models, list):
        seen: set[str] = set()
        for item in raw_models:
            text = str(item or "").strip()
            if text and text not in seen:
                seen.add(text)
                models.append(text)
    return {
        "entry_id": str(entry.get("id") or ""),
        "provider": str(entry.get("provider") or "").strip().lower(),
        "label": str(entry.get("label") or "")[:60],
        "models": models,
    }


def _sanitize_state(entity_type: str, value: Any) -> Any:
    if entity_type == "key_pool":
        if value is None:
            return None
        if not isinstance(value, dict):
            return None
        locator = value.get("entry_id") or value.get("id") or ""
        models = value.get("models") or []
        cleaned_models: list[str] = []
        if isinstance(models, list):
            seen: set[str] = set()
            for item in models:
                text = str(item or "").strip()
                if text and text not in seen:
                    seen.add(text)
                    cleaned_models.append(text)
        return {
            "entry_id": str(locator or ""),
            "provider": str(value.get("provider") or "").strip().lower(),
            "label": str(value.get("label") or "")[:60],
            "models": cleaned_models,
        }
    return _sanitize(value)


def _partner_name(state: Any) -> str:
    if not isinstance(state, dict):
        return "partner"
    partner = state.get("partner") if "partner" in state else state
    if isinstance(partner, dict):
        name = str(partner.get("name") or "").strip()
        if name:
            return name
    return "partner"


def _site_title(state: Any) -> str:
    if not isinstance(state, dict):
        return "site"
    site = state.get("site") if "site" in state else state
    if isinstance(site, dict):
        title = str(site.get("title") or "").strip()
        if title:
            return title
    return "site"


def _job_title(state: Any) -> str:
    if isinstance(state, dict):
        title = str(state.get("title") or "").strip()
        if title:
            return title
    return "job"


def _default_description(
    entity_type: str,
    entity_id: str,
    old: Any,
    new: Any,
    created_at: datetime,
) -> str:
    clock = _clock_label(created_at)
    if entity_type == "built_site":
        if old is None and new is not None:
            return f"Remove the site build Nexus created for {_site_title(new)}"
        return f"Put back the earlier {_site_title(old or new)} site build from {clock}"
    if entity_type == "partner":
        name = _partner_name(old or new)
        if old is None and new is not None:
            return f"Remove the partner record Nexus added for {name}"
        if old is not None and new is None:
            return f"Put back the removed partner record for {name}"
        return f"Put back the earlier partner record for {name}"
    if entity_type == "key_pool":
        state = old or new or {}
        label = str(state.get("label") or entity_id or "pool entry") if isinstance(state, dict) else "pool entry"
        if old is None and new is not None:
            return f"Remove the pool entry Nexus added for {label}"
        if old is not None and new is None:
            return f"Put back the removed pool entry for {label}"
        return f"Put back the earlier model list for {label}"
    if entity_type in {"user_setting", "app_setting"}:
        label = _label_for(entity_type, entity_id)
        if isinstance(old, dict) and "exists" in old and not old.get("exists"):
            return f"Put back the earlier {label} setting (it was not set)"
        return f"Put back the earlier {label} setting"
    if entity_type == "owner_job":
        return f"Put back the earlier state of owner job “{_job_title(old or new)}”"
    if entity_type == "pipeline_job":
        return f"Put back the earlier state of pipeline job “{_job_title(old or new)}”"
    return f"Take back the last change to {_label_for(entity_type, entity_id)}"


def _record_row(row: Any, *, include_detail: bool = False) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "id": row["id"],
        "action": row["action"],
        "description": row["description"],
        "where": row["where_text"],
        "entity_type": row["entity_type"],
        "entity_id": row["entity_id"],
        "created_at": row["created_at"],
        "expires_at": row["expires_at"],
        "status": row["status"],
    }
    if include_detail:
        payload["old_state"] = _loads(row["old_value_json"], None)
        payload["new_state"] = _loads(row["new_value_json"], None)
    return payload


def _loads(raw: Any, fallback: Any) -> Any:
    if raw is None:
        return fallback
    try:
        return json.loads(str(raw))
    except (TypeError, ValueError):
        return fallback


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)


def _prune_expired(connection: Any, now: datetime) -> int:
    cursor = connection.execute(
        "DELETE FROM nexus_undo WHERE expires_at <= ?", (_iso(now),)
    )
    return int(cursor.rowcount or 0)


def record_undo(
    user_id: str,
    database_path: str | Path,
    *,
    entity_type: str,
    entity_id: str,
    action: str,
    old_state: Any,
    new_state: Any,
    where: str = "",
    description: str | None = None,
    created_at: str | datetime | None = None,
) -> dict[str, Any]:
    """Write one undo row. This is the only insert path for ``nexus_undo``."""
    if entity_type not in ENTITY_TYPES:
        raise ValueError(f"Unknown undo entity type: {entity_type}")
    path = Path(database_path)
    initialize(path)
    created_dt = _parse_time(created_at) if created_at is not None else _parse_time(_now())
    created_iso = _iso(created_dt)
    expires_iso = _iso(created_dt + timedelta(days=UNDO_WINDOW_DAYS))
    safe_old = _sanitize_state(entity_type, old_state)
    safe_new = _sanitize_state(entity_type, new_state)
    text = (description or "").strip() or _default_description(
        entity_type, entity_id, safe_old, safe_new, created_dt
    )
    where_text = (where or "").strip() or DEFAULT_WHERE.get(entity_type, "Nexus")
    undo_id = uuid4().hex
    with closing(connect(path)) as connection:
        _prune_expired(connection, _parse_time(_now()))
        connection.execute(
            "INSERT INTO nexus_undo"
            " (id, user_id, entity_type, entity_id, action, description, where_text,"
            "  old_value_json, new_value_json, created_at, expires_at, status)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'available')",
            (
                undo_id,
                user_id,
                entity_type,
                str(entity_id or "")[:200],
                str(action or "Changed something")[:200],
                text[:500],
                where_text[:200],
                _dumps(safe_old),
                _dumps(safe_new),
                created_iso,
                expires_iso,
            ),
        )
        connection.commit()
        row = connection.execute(
            "SELECT * FROM nexus_undo WHERE id = ?", (undo_id,)
        ).fetchone()
    if row is None:  # pragma: no cover - insert just succeeded
        raise RuntimeError("The undo record could not be read after saving.")
    return _record_row(row, include_detail=True)


def list_undo(
    user_id: str,
    database_path: str | Path,
    *,
    limit: int = UNDO_LIMIT_DEFAULT,
) -> list[dict[str, Any]]:
    """Return available undo rows, newest first, dropping expired rows."""
    path = Path(database_path)
    capped = max(1, min(int(limit), UNDO_LIMIT_MAX))
    now = _parse_time(_now())
    with closing(connect(path)) as connection:
        _prune_expired(connection, now)
        rows = connection.execute(
            "SELECT * FROM nexus_undo WHERE user_id = ? AND status = 'available'"
            " AND expires_at > ? ORDER BY created_at DESC, rowid DESC LIMIT ?",
            (user_id, _iso(now), capped),
        ).fetchall()
        connection.commit()
    return [_record_row(row) for row in rows]


# --------------------------------------------------------------- snapshots
def built_site_snapshot(
    connection: Any, user_id: str, site_id: str
) -> dict[str, Any] | None:
    """Raw built-site row plus its checklist history for an exact restore."""
    row = connection.execute(
        "SELECT * FROM built_sites WHERE id = ? AND user_id = ?",
        (site_id, user_id),
    ).fetchone()
    if row is None:
        return None
    checklists = connection.execute(
        "SELECT * FROM built_site_checklists WHERE site_id = ? AND user_id = ?"
        " ORDER BY created_at ASC, rowid ASC",
        (site_id, user_id),
    ).fetchall()
    return {
        "site": dict(row),
        "checklists": [dict(item) for item in checklists],
    }


def partner_snapshot(
    connection: Any, user_id: str, partner_id: str
) -> dict[str, Any] | None:
    """Raw partner row plus interactions for an exact restore."""
    row = connection.execute(
        "SELECT * FROM partners WHERE id = ? AND user_id = ?",
        (partner_id, user_id),
    ).fetchone()
    if row is None:
        return None
    interactions = connection.execute(
        "SELECT * FROM partner_interactions WHERE partner_id = ? AND user_id = ?"
        " ORDER BY occurred_on ASC, rowid ASC",
        (partner_id, user_id),
    ).fetchall()
    return {
        "partner": dict(row),
        "interactions": [dict(item) for item in interactions],
    }


def row_snapshot(
    connection: Any, table: str, user_id: str, row_id: str
) -> dict[str, Any] | None:
    """Raw row snapshot for one of the small job tables."""
    if table not in {"owner_jobs", "pipeline_jobs"}:
        raise ValueError("Unknown snapshot table.")
    row = connection.execute(
        f"SELECT * FROM {table} WHERE id = ? AND user_id = ?",
        (row_id, user_id),
    ).fetchone()
    return dict(row) if row is not None else None


# --------------------------------------------------------------- inverse helpers
def _table_columns(connection: Any, table: str) -> list[str]:
    return [str(row["name"]) for row in connection.execute(f"PRAGMA table_info({table})")]


def _insert_row(connection: Any, table: str, row: dict[str, Any]) -> None:
    columns = [name for name in _table_columns(connection, table) if name in row]
    if not columns:
        raise UndoError("The saved record cannot be restored, so nothing was changed.")
    placeholders = ", ".join("?" for _ in columns)
    connection.execute(
        f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({placeholders})",
        tuple(row[name] for name in columns),
    )


def _update_row(
    connection: Any, table: str, row: dict[str, Any], *, user_id: str
) -> None:
    columns = [
        name
        for name in _table_columns(connection, table)
        if name in row and name not in {"id", "user_id"}
    ]
    if not columns:
        raise UndoError("The saved record has no values to restore, so nothing was changed.")
    assignments = ", ".join(f"{name} = ?" for name in columns)
    cursor = connection.execute(
        f"UPDATE {table} SET {assignments} WHERE id = ? AND user_id = ?",
        (*(row[name] for name in columns), row.get("id"), user_id),
    )
    if cursor.rowcount != 1:
        raise UndoError("That record is no longer there, so nothing was changed.")


def _normalise_partner_snapshot(value: Any) -> dict[str, Any] | None:
    if value is None:
        return None
    if isinstance(value, dict) and "partner" in value:
        partner = value.get("partner")
        if not isinstance(partner, dict):
            return None
        return {
            "partner": partner,
            "interactions": list(value.get("interactions") or []),
        }
    if isinstance(value, dict):
        return {"partner": value, "interactions": []}
    return None


def _setting_state(value: Any) -> tuple[bool, Any, str | None]:
    if value is None:
        return False, None, None
    if isinstance(value, dict):
        if "exists" in value:
            return bool(value.get("exists")), value.get("value"), value.get("updated_at")
        if "value" in value:
            return True, value.get("value"), value.get("updated_at")
    return True, value, None


def _apply_user_setting(
    connection: Any, user_id: str, entity_id: str, old: Any, new: Any
) -> None:
    column = str(entity_id or "").strip()
    if column not in {"name", "timezone", "personality"}:
        raise UndoError("That account setting is not one Nexus can put back, so nothing was changed.")
    old_exists, old_value, _ = _setting_state(old)
    new_exists, new_value, _ = _setting_state(new)
    if not old_exists or not new_exists:
        raise UndoError("That setting record is incomplete, so nothing was changed.")
    row = connection.execute(
        f"SELECT {column} FROM users WHERE id = ?", (user_id,)
    ).fetchone()
    if row is None:
        raise UndoError("The account for this step is gone, so nothing was changed.")
    current = row[column]
    if str(current or "") != str(new_value or ""):
        raise UndoError(
            "That setting changed again after Nexus touched it, so Nexus will not overwrite it."
        )
    connection.execute(
        f"UPDATE users SET {column} = ? WHERE id = ?",
        (str(old_value or ""), user_id),
    )


def _apply_app_setting(
    connection: Any, entity_id: str, old: Any, new: Any
) -> None:
    name = str(entity_id or "").strip()
    if not name:
        raise UndoError("That setting name is missing, so nothing was changed.")
    old_exists, old_value, old_updated = _setting_state(old)
    new_exists, new_value, _ = _setting_state(new)
    row = connection.execute(
        "SELECT value FROM app_settings WHERE name = ?", (name,)
    ).fetchone()
    current_exists = row is not None
    current_value = row["value"] if row is not None else None
    if current_exists != new_exists or (
        current_exists and str(current_value or "") != str(new_value or "")
    ):
        raise UndoError(
            "That setting changed again after Nexus touched it, so Nexus will not overwrite it."
        )
    if old_exists:
        connection.execute(
            "INSERT INTO app_settings (name, value, updated_at) VALUES (?, ?, ?)"
            " ON CONFLICT(name) DO UPDATE SET value = excluded.value,"
            " updated_at = excluded.updated_at",
            (name, str(old_value or ""), old_updated or _now()),
        )
    else:
        connection.execute("DELETE FROM app_settings WHERE name = ?", (name,))


def _apply_built_site(
    connection: Any, user_id: str, site_id: str, old: Any, new: Any
) -> None:
    current = built_site_snapshot(connection, user_id, site_id)
    old_snap = old if isinstance(old, dict) and isinstance(old.get("site"), dict) else None
    new_snap = new if isinstance(new, dict) and isinstance(new.get("site"), dict) else None
    if old_snap is None and new_snap is None:
        raise UndoError("That site record is incomplete, so nothing was changed.")

    if new_snap is None:
        # Undo of a delete: put the removed row back only if the spot is free.
        if old_snap is None:
            raise UndoError("That site build could not be restored, so nothing was changed.")
        if current is not None:
            raise UndoError(
                "A site build with that id is already there, so Nexus did not overwrite it."
            )
        _insert_row(connection, "built_sites", old_snap["site"])
        connection.execute(
            "DELETE FROM built_site_checklists WHERE site_id = ? AND user_id = ?",
            (site_id, user_id),
        )
        for checklist in old_snap.get("checklists") or []:
            _insert_row(connection, "built_site_checklists", checklist)
        return

    if current is None:
        raise UndoError("That site build is no longer there, so nothing was changed.")
    if current != new_snap:
        raise UndoError(
            "That site build changed again after this step, so Nexus will not overwrite it."
        )
    if old_snap is None:
        # Undo of a create: remove the build Nexus added.
        connection.execute(
            "DELETE FROM built_site_watch_changes WHERE site_id = ? AND user_id = ?",
            (site_id, user_id),
        )
        connection.execute(
            "DELETE FROM built_site_watches WHERE site_id = ? AND user_id = ?",
            (site_id, user_id),
        )
        connection.execute(
            "DELETE FROM built_site_checklists WHERE site_id = ? AND user_id = ?",
            (site_id, user_id),
        )
        cursor = connection.execute(
            "DELETE FROM built_sites WHERE id = ? AND user_id = ?",
            (site_id, user_id),
        )
        if cursor.rowcount != 1:
            raise UndoError("That site build is no longer there, so nothing was changed.")
        return

    _update_row(connection, "built_sites", old_snap["site"], user_id=user_id)
    connection.execute(
        "DELETE FROM built_site_checklists WHERE site_id = ? AND user_id = ?",
        (site_id, user_id),
    )
    for checklist in old_snap.get("checklists") or []:
        _insert_row(connection, "built_site_checklists", checklist)


def _apply_partner(
    connection: Any, user_id: str, partner_id: str, old: Any, new: Any
) -> None:
    current = partner_snapshot(connection, user_id, partner_id)
    old_snap = _normalise_partner_snapshot(old)
    new_snap = _normalise_partner_snapshot(new)
    if old_snap is None and new_snap is None:
        raise UndoError("That partner record is incomplete, so nothing was changed.")

    if new_snap is None:
        if old_snap is None:
            raise UndoError("That partner record could not be restored, so nothing was changed.")
        if current is not None:
            raise UndoError(
                "A partner record with that id is already there, so Nexus did not overwrite it."
            )
        _insert_row(connection, "partners", old_snap["partner"])
        connection.execute(
            "DELETE FROM partner_interactions WHERE partner_id = ? AND user_id = ?",
            (partner_id, user_id),
        )
        for interaction in old_snap.get("interactions") or []:
            _insert_row(connection, "partner_interactions", interaction)
        return

    if current is None:
        raise UndoError("That partner record is no longer there, so nothing was changed.")
    if current != new_snap:
        raise UndoError(
            "That partner record changed again after this step, so Nexus will not overwrite it."
        )
    if old_snap is None:
        connection.execute(
            "DELETE FROM partner_interactions WHERE partner_id = ? AND user_id = ?",
            (partner_id, user_id),
        )
        cursor = connection.execute(
            "DELETE FROM partners WHERE id = ? AND user_id = ?",
            (partner_id, user_id),
        )
        if cursor.rowcount != 1:
            raise UndoError("That partner record is no longer there, so nothing was changed.")
        return

    _update_row(connection, "partners", old_snap["partner"], user_id=user_id)
    connection.execute(
        "DELETE FROM partner_interactions WHERE partner_id = ? AND user_id = ?",
        (partner_id, user_id),
    )
    for interaction in old_snap.get("interactions") or []:
        _insert_row(connection, "partner_interactions", interaction)


def _apply_key_pool(
    connection: Any, user_id: str, record: dict[str, Any], old: Any, new: Any, pool: Any
) -> None:
    if pool is None:
        raise UndoError(
            "The key pool is not available right now, so nothing was changed."
        )
    old_snap = _sanitize_state("key_pool", old) if old is not None else None
    new_snap = _sanitize_state("key_pool", new) if new is not None else None
    entry_id = str(
        record.get("entity_id")
        or (old_snap or {}).get("entry_id")
        or (new_snap or {}).get("entry_id")
        or ""
    )
    if not entry_id:
        raise UndoError("That pool entry could not be found, so nothing was changed.")
    if new_snap is None:
        raise UndoError(
            "Nexus does not store provider keys in undo records, so a removed pool entry cannot be restored. Nothing was changed."
        )
    lock = getattr(pool, "_lock", None)
    if lock is None:
        raise UndoError("The key pool is not available right now, so nothing was changed.")
    with lock:
        state = pool._read()
        entry = next(
            (item for item in state.get("keys", []) if str(item.get("id")) == entry_id),
            None,
        )
        if entry is None:
            if old_snap is None:
                raise UndoError("That pool entry is already gone, so nothing was changed.")
            raise UndoError(
                "That pool entry is gone, and Nexus does not store provider keys in undo records, so it cannot be put back. Nothing was changed."
            )
        current_snap = key_pool_state(pool, entry)
        if current_snap != new_snap:
            raise UndoError(
                "That pool entry changed again after this step, so Nexus will not overwrite it."
            )
        if old_snap is None:
            state["keys"] = [
                item for item in state.get("keys", []) if str(item.get("id")) != entry_id
            ]
            pool._write(state)
            return
        models = list(old_snap.get("models") or [])
        if isinstance(entry.get("custom_models"), list):
            entry["custom_models"] = models
        elif isinstance(entry.get("models"), list):
            entry["models"] = models
        else:
            entry["custom_models"] = models
        pool._write(state)


def _apply_table_snapshot(
    connection: Any,
    table: str,
    user_id: str,
    row_id: str,
    old: Any,
    new: Any,
) -> None:
    old_row = old if isinstance(old, dict) else None
    new_row = new if isinstance(new, dict) else None
    if old_row is None and new_row is None:
        raise UndoError("That job record is incomplete, so nothing was changed.")
    current = row_snapshot(connection, table, user_id, row_id)
    if new_row is None:
        if old_row is None:
            raise UndoError("That job record could not be restored, so nothing was changed.")
        if current is not None:
            raise UndoError(
                "A job record with that id is already there, so Nexus did not overwrite it."
            )
        _insert_row(connection, table, old_row)
        return
    if current is None:
        raise UndoError("That job record is no longer there, so nothing was changed.")
    if current != new_row:
        raise UndoError(
            "That job record changed again after this step, so Nexus will not overwrite it."
        )
    if old_row is None:
        cursor = connection.execute(
            f"DELETE FROM {table} WHERE id = ? AND user_id = ?",
            (row_id, user_id),
        )
        if cursor.rowcount != 1:
            raise UndoError("That job record is no longer there, so nothing was changed.")
        return
    _update_row(connection, table, old_row, user_id=user_id)


def undo_action(
    user_id: str,
    database_path: str | Path,
    undo_id: str,
    *,
    pool: Any = None,
) -> dict[str, Any]:
    """Apply one recorded inverse exactly, once, or refuse and change nothing."""
    path = Path(database_path)
    initialize(path)
    now = _parse_time(_now())
    with closing(connect(path)) as connection:
        row = connection.execute(
            "SELECT * FROM nexus_undo WHERE id = ? AND user_id = ?",
            (str(undo_id or ""), user_id),
        ).fetchone()
        if row is None:
            raise UndoError("That undo step was not found, so nothing was changed.")
        if row["status"] != "available":
            raise UndoError(
                "That undo step was already used, so nothing was changed."
            )
        expiry = _parse_time(row["expires_at"])
        if expiry <= now:
            connection.execute("DELETE FROM nexus_undo WHERE id = ?", (row["id"],))
            connection.commit()
            raise UndoError(
                f"That undo step expired after {UNDO_WINDOW_LABEL}, so nothing was changed."
            )
        record = dict(row)
        entity_type = str(record["entity_type"])
        entity_id = str(record["entity_id"])
        old_state = _loads(record["old_value_json"], None)
        new_state = _loads(record["new_value_json"], None)
        try:
            if entity_type == "user_setting":
                _apply_user_setting(connection, user_id, entity_id, old_state, new_state)
            elif entity_type == "app_setting":
                _apply_app_setting(connection, entity_id, old_state, new_state)
            elif entity_type == "built_site":
                _apply_built_site(connection, user_id, entity_id, old_state, new_state)
            elif entity_type == "partner":
                _apply_partner(connection, user_id, entity_id, old_state, new_state)
            elif entity_type == "key_pool":
                _apply_key_pool(
                    connection, user_id, record, old_state, new_state, pool
                )
            elif entity_type == "owner_job":
                _apply_table_snapshot(
                    connection, "owner_jobs", user_id, entity_id, old_state, new_state
                )
            elif entity_type == "pipeline_job":
                _apply_table_snapshot(
                    connection, "pipeline_jobs", user_id, entity_id, old_state, new_state
                )
            else:
                raise UndoError(
                    "That kind of change cannot be undone, so nothing was changed."
                )
            cursor = connection.execute(
                "UPDATE nexus_undo SET status = 'used', undone_at = ?,"
                " undone_result_json = ? WHERE id = ? AND user_id = ?"
                " AND status = 'available'",
                (
                    _iso(now),
                    _dumps({"ok": True}),
                    record["id"],
                    user_id,
                ),
            )
            if cursor.rowcount != 1:
                connection.rollback()
                raise UndoError(
                    "That undo step was already used, so nothing was changed."
                )
            connection.commit()
        except UndoError:
            connection.rollback()
            raise
        except sqlite3.IntegrityError:
            connection.rollback()
            raise UndoError(
                "That undo conflicts with a newer record, so nothing was changed."
            ) from None
        except Exception:  # noqa: BLE001 - never leak details or half-apply
            connection.rollback()
            logger.exception("Nexus undo failed for record %s", record.get("id"))
            raise UndoError(
                "Nexus could not apply that undo, so nothing was changed."
            ) from None

    if entity_type == "app_setting":
        try:
            from app.services import pipeline_store

            pipeline_store._invalidate_settings_cache(path)
        except Exception:  # noqa: BLE001 - cache hint only
            pass

    return {
        "ok": True,
        "message": f"Took back: {record['action']}.",
        "undone_id": record["id"],
        "description": record["description"],
    }
