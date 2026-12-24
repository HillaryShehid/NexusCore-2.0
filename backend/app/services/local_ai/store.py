"""Local AI settings, eval history and promotion helpers.

All per-task switches live in one app setting so promote, revert and the
existing undo record can restore the whole state in one step. The default is
off for every task: NexusRoute answers until the owner promotes a model.
"""

from __future__ import annotations

import json
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.db import connect, initialize
from app.services.local_ai.tasks import (
    TASK_DESCRIPTIONS,
    TASK_TITLES,
    TASKS,
)

SETTING_CONFIG = "local_ai_config"


class LocalAiError(ValueError):
    """A plain refusal. Nothing was changed."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _default_config() -> dict[str, Any]:
    return {
        "tasks": {task: False for task in TASKS},
        "model_path": "",
        "promoted_eval_id": "",
        "promoted_at": "",
        "updated_at": "",
    }


def _normalize_config(raw: Any) -> dict[str, Any]:
    base = _default_config()
    if not isinstance(raw, dict):
        return base
    tasks_raw = raw.get("tasks") if isinstance(raw.get("tasks"), dict) else {}
    for task in TASKS:
        base["tasks"][task] = bool(tasks_raw.get(task, False))
    for field in ("model_path", "promoted_eval_id", "promoted_at", "updated_at"):
        value = raw.get(field)
        base[field] = str(value or "").strip()
    return base


def _read_setting_state(path: Path) -> tuple[bool, str, str]:
    with closing(connect(path)) as connection:
        row = connection.execute(
            "SELECT value, updated_at FROM app_settings WHERE name = ?",
            (SETTING_CONFIG,),
        ).fetchone()
    if row is None:
        return False, "", ""
    return True, str(row["value"] or ""), str(row["updated_at"] or "")


def read_config(path: str | Path) -> dict[str, Any]:
    database = Path(path)
    initialize(database)
    exists, raw, _ = _read_setting_state(database)
    if not exists:
        return _default_config()
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        parsed = None
    config = _normalize_config(parsed)
    config["tasks"] = {task: bool(config["tasks"].get(task, False)) for task in TASKS}
    return config


def _write_config(path: Path, config: dict[str, Any]) -> str:
    stamp = _now()
    config["updated_at"] = stamp
    raw = json.dumps(config, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    with closing(connect(path)) as connection:
        connection.execute(
            "INSERT INTO app_settings (name, value, updated_at) VALUES (?, ?, ?)"
            " ON CONFLICT(name) DO UPDATE SET value = excluded.value,"
            " updated_at = excluded.updated_at",
            (SETTING_CONFIG, raw, stamp),
        )
        connection.commit()
    return raw


def _local_file_ready(value: str) -> bool:
    if not value:
        return False
    candidate = Path(value).expanduser()
    try:
        return candidate.is_file() and candidate.stat().st_size > 0
    except OSError:
        return False


def task_rows(config: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for task in TASKS:
        enabled = bool(config["tasks"].get(task, False))
        rows.append(
            {
                "task": task,
                "title": TASK_TITLES.get(task, task),
                "description": TASK_DESCRIPTIONS.get(task, ""),
                "enabled": enabled,
                "active_slot": "local" if enabled else "nexusroute",
                "active_label": "local model" if enabled else "NexusRoute",
                "default_off": True,
            }
        )
    return rows


def task_status(path: str | Path) -> dict[str, Any]:
    """Member-safe view: which small tasks use local and which use NexusRoute."""
    config = read_config(path)
    rows = task_rows(config)
    return {
        "tasks": rows,
        "default_off": True,
        "enabled_count": sum(1 for row in rows if row["enabled"]),
        "enabled_tasks": [row["task"] for row in rows if row["enabled"]],
        "promoted_eval_id": config["promoted_eval_id"],
        "promoted_at": config["promoted_at"],
        "has_local_model": _local_file_ready(config["model_path"]),
        "local_ready": bool(config["model_path"]) and _local_file_ready(config["model_path"]),
    }


def read_local_ai_settings(path: str | Path) -> dict[str, Any]:
    config = read_config(path)
    rows = task_rows(config)
    return {
        "tasks": dict(config["tasks"]),
        "switches": dict(config["tasks"]),
        "task_list": rows,
        "model_path": config["model_path"],
        "artifact_path": config["model_path"],
        "promoted_eval_id": config["promoted_eval_id"],
        "promoted_at": config["promoted_at"],
        "updated_at": config["updated_at"],
        "default_off": True,
        "has_artifact": _local_file_ready(config["model_path"]),
        "local_ready": bool(config["model_path"]) and _local_file_ready(config["model_path"]),
        "active_slot": "local" if any(row["enabled"] for row in rows) else "nexusroute",
    }


def write_local_ai_settings(
    path: str | Path,
    *,
    tasks: dict[str, Any] | None = None,
    model_path: str | None = None,
) -> dict[str, Any]:
    database = Path(path)
    initialize(database)
    config = read_config(database)
    if tasks is not None:
        if not isinstance(tasks, dict):
            raise LocalAiError("Send tasks as a map of task name to on or off.")
        unknown = [key for key in tasks if key not in TASKS]
        if unknown:
            raise LocalAiError(
                "Unknown local AI task: " + ", ".join(sorted(str(item) for item in unknown)) + "."
            )
        for task in TASKS:
            if task in tasks:
                config["tasks"][task] = bool(tasks[task])
    if model_path is not None:
        cleaned = str(model_path).strip()
        if len(cleaned) > 500:
            raise LocalAiError("Keep the local model path under 500 characters.")
        config["model_path"] = cleaned
    _write_config(database, config)
    return read_local_ai_settings(database)


def _eval_row(row: Any, *, include_tasks: bool = True) -> dict[str, Any]:
    data = dict(row)
    try:
        overall = json.loads(str(data.pop("overall_json", "{}") or "{}"))
    except (TypeError, ValueError):
        overall = {}
    try:
        tasks = json.loads(str(data.pop("tasks_json", "[]") or "[]"))
    except (TypeError, ValueError):
        tasks = []
    try:
        eligible_tasks = json.loads(str(data.pop("eligible_tasks_json", "[]") or "[]"))
    except (TypeError, ValueError):
        eligible_tasks = []
    if not isinstance(overall, dict):
        overall = {}
    if not isinstance(tasks, list):
        tasks = []
    if not isinstance(eligible_tasks, list):
        eligible_tasks = []
    result = {
        "id": data.get("id", ""),
        "user_id": data.get("user_id", ""),
        "created_at": data.get("created_at", ""),
        "artifact_path": data.get("artifact_path", ""),
        "dataset_built_at": data.get("dataset_built_at", ""),
        "data_dir": data.get("data_dir", ""),
        "local_label": data.get("local_label", "local model"),
        "borrowed_label": data.get("borrowed_label", "NexusRoute"),
        "local_accuracy": float(data.get("local_accuracy") or 0.0),
        "borrowed_accuracy": float(data.get("borrowed_accuracy") or 0.0),
        "local_ms": float(data.get("local_ms") or 0.0),
        "borrowed_ms": float(data.get("borrowed_ms") or 0.0),
        "local_cost_cents": int(data.get("local_cost_cents") or 0),
        "borrowed_cost_cents": int(data.get("borrowed_cost_cents") or 0),
        "eligible": bool(data.get("eligible")),
        "eligible_tasks": eligible_tasks,
        "promoted_at": data.get("promoted_at"),
        "promoted_by": data.get("promoted_by", ""),
        "overall": overall,
        "tasks": tasks,
    }
    if not include_tasks:
        result["tasks"] = [
            {key: value for key, value in task.items() if key in {
                "task", "title", "total", "local_accuracy", "borrowed_accuracy",
                "local_ms", "borrowed_ms", "local_cost_cents", "borrowed_cost_cents",
                "passed", "reason",
            }}
            for task in tasks
            if isinstance(task, dict)
        ]
    return result


class LocalAiEvalStore:
    """Stores every eval run with numbers so the owner can see the history."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        initialize(self.path)

    def record_eval(
        self,
        user_id: str,
        *,
        artifact_path: str = "",
        dataset_built_at: str = "",
        data_dir: str = "",
        local_label: str = "local model",
        borrowed_label: str = "NexusRoute",
        overall: dict[str, Any] | None = None,
        tasks: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        overall = dict(overall or {})
        task_rows_list = list(tasks or [])
        eligible_tasks = [
            str(row.get("task")) for row in task_rows_list if isinstance(row, dict) and row.get("passed")
        ]
        eval_id = uuid4().hex
        stamp = _now()
        overall.setdefault("eligible", bool(eligible_tasks))
        overall.setdefault("eligible_tasks", eligible_tasks)
        overall.setdefault("tasks_total", len(task_rows_list))
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO local_ai_evals"
                " (id, user_id, created_at, artifact_path, dataset_built_at, data_dir,"
                "  local_label, borrowed_label, overall_json, tasks_json,"
                "  local_accuracy, borrowed_accuracy, local_ms, borrowed_ms,"
                "  local_cost_cents, borrowed_cost_cents, eligible, eligible_tasks_json)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    eval_id,
                    user_id,
                    stamp,
                    str(artifact_path or "")[:500],
                    str(dataset_built_at or "")[:60],
                    str(data_dir or "")[:500],
                    str(local_label or "local model")[:80],
                    str(borrowed_label or "NexusRoute")[:80],
                    json.dumps(overall, ensure_ascii=False, separators=(",", ":")),
                    json.dumps(task_rows_list, ensure_ascii=False, separators=(",", ":")),
                    float(overall.get("local_accuracy") or 0.0),
                    float(overall.get("borrowed_accuracy") or 0.0),
                    float(overall.get("local_ms") or 0.0),
                    float(overall.get("borrowed_ms") or 0.0),
                    int(overall.get("local_cost_cents") or 0),
                    int(overall.get("borrowed_cost_cents") or 0),
                    1 if eligible_tasks else 0,
                    json.dumps(eligible_tasks, ensure_ascii=False, separators=(",", ":")),
                ),
            )
            connection.commit()
        row = self.get_eval(eval_id)
        if row is None:  # pragma: no cover - insert just succeeded
            raise RuntimeError("The eval row could not be read after saving.")
        return row

    def list_evals(self, *, limit: int = 20) -> list[dict[str, Any]]:
        sized = max(1, min(int(limit or 20), 100))
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT * FROM local_ai_evals ORDER BY created_at DESC, id DESC LIMIT ?",
                (sized,),
            ).fetchall()
        return [_eval_row(row, include_tasks=False) for row in rows]

    def get_eval(self, eval_id: str) -> dict[str, Any] | None:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT * FROM local_ai_evals WHERE id = ?",
                (str(eval_id or ""),),
            ).fetchone()
        if row is None:
            return None
        return _eval_row(row, include_tasks=True)

    def latest_eval(self) -> dict[str, Any] | None:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT * FROM local_ai_evals ORDER BY created_at DESC, id DESC LIMIT 1"
            ).fetchone()
        if row is None:
            return None
        return _eval_row(row, include_tasks=True)

    def mark_promoted(self, eval_id: str, user_id: str) -> None:
        stamp = _now()
        with closing(connect(self.path)) as connection:
            connection.execute(
                "UPDATE local_ai_evals SET promoted_at = ?, promoted_by = ? WHERE id = ?",
                (stamp, str(user_id), str(eval_id)),
            )
            connection.commit()


__all__ = [
    "LocalAiError",
    "LocalAiEvalStore",
    "SETTING_CONFIG",
    "read_config",
    "read_local_ai_settings",
    "task_rows",
    "task_status",
    "write_local_ai_settings",
]
