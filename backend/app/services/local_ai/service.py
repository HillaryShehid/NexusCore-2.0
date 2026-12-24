"""Promote, revert and task routing for the local AI pipeline."""

from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from app.db import connect, initialize
from app.services.assistant.slot import (
    LocalSlot,
    ModelSlot,
    NexusRouteSlot,
    SlotReply,
    build_local_ai_task_slot,
)
from app.services.local_ai.store import (
    LocalAiError,
    LocalAiEvalStore,
    SETTING_CONFIG,
    _write_config,
    read_config,
    read_local_ai_settings,
    write_local_ai_settings,
)
from app.services.local_ai.tasks import TASK_TITLES, TASKS
from app.services.run_log import RunLogStore
from app.services.undo_store import record_undo


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _raw_setting_state(path: Path) -> tuple[bool, str, str]:
    initialize(path)
    with closing(connect(path)) as connection:
        row = connection.execute(
            "SELECT value, updated_at FROM app_settings WHERE name = ?",
            (SETTING_CONFIG,),
        ).fetchone()
    if row is None:
        return False, "", ""
    return True, str(row["value"] or ""), str(row["updated_at"] or "")


def _artifact_file_ready(value: str) -> bool:
    if not value:
        return False
    target = Path(value).expanduser()
    try:
        return target.is_file() and target.stat().st_size > 0
    except OSError:
        return False


def _copy_config(config: dict[str, Any]) -> dict[str, Any]:
    copied = dict(config)
    copied["tasks"] = {task: bool(config["tasks"].get(task, False)) for task in TASKS}
    return copied


def _record_owner_change(
    path: Path,
    user_id: str,
    *,
    old_exists: bool,
    old_raw: str,
    old_updated: str,
    new_config: dict[str, Any],
    new_raw: str,
    action: str,
    summary: str,
    steps: list[dict[str, Any]],
    job_ref: str,
) -> dict[str, Any] | None:
    stamp = str(new_config.get("updated_at") or _now())
    old_state = (
        {"exists": True, "value": old_raw, "updated_at": old_updated or stamp}
        if old_exists
        else {"exists": False}
    )
    new_state = {"exists": True, "value": new_raw, "updated_at": stamp}
    try:
        record_undo(
            user_id,
            path,
            entity_type="app_setting",
            entity_id=SETTING_CONFIG,
            action=action,
            old_state=old_state,
            new_state=new_state,
            where="Local AI",
            description=f"Put back the earlier Local AI configuration before: {action}",
        )
    except Exception:  # noqa: BLE001 - keep the change, report no secret detail
        pass
    try:
        return RunLogStore(path).record_run(
            user_id,
            "local_ai",
            outcome="succeeded",
            job_ref=job_ref,
            title=action,
            steps=steps,
            summary=summary,
            lesson="",
            cost_estimate_cents=0,
        )
    except Exception:  # noqa: BLE001 - a run log error must not undo the change
        return None


def promote_local_model(
    database_path: str | Path,
    user_id: str,
    *,
    eval_id: str | None = None,
) -> dict[str, Any]:
    """Promote the latest (or chosen) eligible eval and turn on passed tasks."""
    path = Path(database_path)
    initialize(path)
    store = LocalAiEvalStore(path)
    run = store.get_eval(eval_id) if eval_id else store.latest_eval()
    if run is None:
        raise LocalAiError(
            "No eval run found. Train a model, run the eval on the held-out rows, then promote it."
        )
    eligible_tasks = [str(task) for task in run.get("eligible_tasks") or []]
    if not run.get("eligible") or not eligible_tasks:
        raise LocalAiError(
            "This model did not beat NexusRoute on accuracy or tie it while clearly faster, so it was not promoted."
        )
    artifact = str(run.get("artifact_path") or read_config(path)["model_path"]).strip()
    if not artifact or not _artifact_file_ready(artifact):
        raise LocalAiError(
            f"No model artifact found at {artifact or '(no path)'}. Put the trained model file on the server first."
        )
    old_exists, old_raw, old_updated = _raw_setting_state(path)
    old_config = read_config(path)
    new_config = _copy_config(old_config)
    for task in eligible_tasks:
        if task in TASKS:
            new_config["tasks"][task] = True
    new_config["model_path"] = artifact
    new_config["promoted_eval_id"] = str(run["id"])
    new_config["promoted_at"] = _now()
    new_raw = _write_config(path, new_config)
    promoted_titles = [TASK_TITLES.get(task, task) for task in eligible_tasks if task in TASKS]
    summary = (
        f"Promoted local model from eval {run['id']} at {artifact}. "
        f"Turned on: {', '.join(promoted_titles) or 'no tasks'}. "
        f"Accuracy local {run.get('local_accuracy')} vs NexusRoute {run.get('borrowed_accuracy')}."
    )
    steps = [
        {
            "index": index,
            "key": task,
            "title": f"Use local model for {TASK_TITLES.get(task, task)}",
            "status": "done",
            "summary": "Per-task switch is now on.",
            "error": "",
        }
        for index, task in enumerate(eligible_tasks)
    ]
    log_row = _record_owner_change(
        path,
        user_id,
        old_exists=old_exists,
        old_raw=old_raw,
        old_updated=old_updated,
        new_config=new_config,
        new_raw=new_raw,
        action="Promote local model",
        summary=summary,
        steps=steps,
        job_ref=str(run["id"]),
    )
    store.mark_promoted(str(run["id"]), user_id)
    return {
        "ok": True,
        "message": (
            f"Promoted local model. Local model now handles: {', '.join(promoted_titles)}. "
            "NexusRoute handles every other task."
        ),
        "promoted_tasks": eligible_tasks,
        "eval": store.get_eval(str(run["id"])),
        "settings": read_local_ai_settings(path),
        "run": {
            "id": (log_row or {}).get("id", ""),
            "title": (log_row or {}).get("title", ""),
        },
    }


def revert_local_model(
    database_path: str | Path,
    user_id: str,
) -> dict[str, Any]:
    """Turn every local task off at once. Eval history is kept."""
    path = Path(database_path)
    initialize(path)
    old_exists, old_raw, old_updated = _raw_setting_state(path)
    old_config = read_config(path)
    new_config = _copy_config(old_config)
    for task in TASKS:
        new_config["tasks"][task] = False
    new_config["promoted_eval_id"] = ""
    new_config["promoted_at"] = ""
    changed = any(bool(old_config["tasks"].get(task)) for task in TASKS) or bool(
        old_config.get("promoted_eval_id")
    )
    new_raw = _write_config(path, new_config)
    run_title = "Revert Local AI to NexusRoute"
    summary = (
        "Reverted every small task to NexusRoute at once. The model path and eval history are kept."
    )
    steps = [
        {
            "index": index,
            "key": task,
            "title": f"Use NexusRoute for {TASK_TITLES.get(task, task)}",
            "status": "done",
            "summary": "Per-task switch is off.",
            "error": "",
        }
        for index, task in enumerate(TASKS)
    ]
    log_row = _record_owner_change(
        path,
        user_id,
        old_exists=old_exists,
        old_raw=old_raw,
        old_updated=old_updated,
        new_config=new_config,
        new_raw=new_raw,
        action=run_title,
        summary=summary,
        steps=steps,
        job_ref="revert",
    )
    return {
        "ok": True,
        "changed": True,
        "message": "Reverted Local AI to NexusRoute. Every task uses NexusRoute now. Eval history is kept.",
        "settings": read_local_ai_settings(path),
        "run": {
            "id": (log_row or {}).get("id", ""),
            "title": (log_row or {}).get("title", ""),
        },
    }


def update_local_ai_settings(
    database_path: str | Path,
    *,
    tasks: dict[str, Any] | None = None,
    model_path: str | None = None,
) -> dict[str, Any]:
    return write_local_ai_settings(database_path, tasks=tasks, model_path=model_path)


def run_task_for_user(
    database_path: str | Path,
    user_id: str,
    task: str,
    prompt: str,
    *,
    app: Any = None,
    account: Mapping[str, Any] | None = None,
    gateway: Any = None,
) -> SlotReply:
    """Run one small task on the chosen path for its per-task switch.

    Default off: NexusRoute answers. When on, LocalSlot answers; a missing
    runtime or model file, or any local error, falls back to NexusRoute and
    writes one run-log row.
    """
    key = str(task or "").strip().lower()
    if key not in TASKS:
        raise LocalAiError(f"Unknown local AI task: {task}")
    config = read_config(database_path)
    enabled = bool(config["tasks"].get(key, False))
    if gateway is not None:
        borrowed: ModelSlot = NexusRouteSlot(gateway)
    else:
        borrowed = build_local_ai_task_slot(
            database_path, user_id, app=app, account=account, gateway=None
        ).fallback or NexusRouteSlot()
    if not enabled:
        return borrowed.run_task(key, prompt)
    local = build_local_ai_task_slot(
        database_path,
        user_id,
        app=app,
        account=account,
        gateway=gateway,
    )
    if not local.installed:
        from app.services.run_log import RunLogStore, sanitize

        try:
            RunLogStore(database_path).record_run(
                user_id,
                "local_ai",
                outcome="succeeded",
                job_ref=sanitize(key, 40),
                title=f"Local model fallback: {sanitize(key, 40)}",
                steps=[
                    {
                        "index": 0,
                        "key": "local",
                        "title": f"Local model: {sanitize(key, 40)}",
                        "status": "failed",
                        "summary": "No local model installed; NexusRoute answered.",
                        "error": "No local model installed.",
                    },
                    {
                        "index": 1,
                        "key": "fallback",
                        "title": "NexusRoute fallback",
                        "status": "done",
                        "summary": "NexusRoute answered the task.",
                        "error": "",
                    },
                ],
                summary=f"No local model installed for {sanitize(key, 40)}; NexusRoute answered.",
                lesson="",
            )
        except Exception:  # noqa: BLE001 - logging must not block the answer
            pass
        return (local.fallback or borrowed).run_task(key, prompt)
    return local.run_task(key, prompt)


__all__ = [
    "promote_local_model",
    "revert_local_model",
    "run_task_for_user",
    "update_local_ai_settings",
]
