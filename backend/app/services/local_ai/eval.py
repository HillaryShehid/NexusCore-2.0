"""Eval harness: compare LocalSlot with NexusRouteSlot on fixed test rows.

The test split is built once by the dataset builder and never changes until a
new dataset is built. Local cost is always 0 cents. Borrowed cost is an
estimate at 1 cent per call unless the reply reports its own cost.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from app.services.assistant.slot import LocalSlot, ModelSlot, NexusRouteSlot, SlotError, slot_info
from app.services.local_ai.dataset import (
    dataset_stats,
    default_data_dir,
    load_split_rows,
)
from app.services.local_ai.store import (
    LocalAiError,
    LocalAiEvalStore,
    read_config,
)
from app.services.local_ai.tasks import TASK_LABELS, TASK_TITLES, TASKS, parse_label

BORROWED_CALL_COST_CENTS = 1
SPEED_TIE_RATIO = 0.8
COST_NOTE = "Local cost is 0. Borrowed cost is an estimate at 1 cent per call."


def _resolve_artifact(path: str | Path, artifact_path: str | None) -> str:
    candidate = str(artifact_path or "").strip()
    if not candidate:
        candidate = read_config(path)["model_path"]
    if not candidate:
        info = slot_info(path)
        candidate = str(info.get("local_model_path") or "").strip()
    return candidate


def _artifact_ready(value: str) -> bool:
    if not value:
        return False
    target = Path(value).expanduser()
    try:
        return target.is_file() and target.stat().st_size > 0
    except OSError:
        return False


def _reply_cost_cents(reply: Any) -> int:
    routing = getattr(reply, "routing", None)
    if isinstance(routing, dict):
        for field in ("cost_cents", "estimated_cost_cents"):
            value = routing.get(field)
            if isinstance(value, (int, float)) and value >= 0:
                return int(value)
    return BORROWED_CALL_COST_CENTS


def _run_rows(
    slot: ModelSlot,
    task: str,
    rows: list[dict[str, Any]],
) -> dict[str, Any]:
    allowed = list(TASK_LABELS.get(task) or [])
    correct = 0
    errors = 0
    cost_cents = 0
    started = time.perf_counter()
    for row in rows:
        expected = str(row.get("expected") or "").strip().lower()
        prompt = str(row.get("prompt") or "")
        try:
            reply = slot.run_task(task, prompt)
            text = str(getattr(reply, "text", "") or "")
            if not isinstance(slot, LocalSlot):
                cost_cents += _reply_cost_cents(reply)
            label = parse_label(task, text, allowed=allowed or None)
            if label.lower() == expected:
                correct += 1
        except (SlotError, ValueError, RuntimeError):
            errors += 1
    elapsed_ms = round((time.perf_counter() - started) * 1000.0, 3)
    total = len(rows)
    return {
        "correct": correct,
        "total": total,
        "accuracy": round(correct / total, 4) if total else 0.0,
        "errors": errors,
        "cost_cents": cost_cents,
        "ms": elapsed_ms,
        "average_ms": round(elapsed_ms / total, 3) if total else 0.0,
    }


def promotion_passed(
    *,
    local_correct: int,
    borrowed_correct: int,
    local_ms: float,
    borrowed_ms: float,
    total: int,
) -> tuple[bool, str]:
    """Local beats borrowed on accuracy, or ties it and is clearly faster."""
    if total <= 0:
        return False, "No held-out rows for this task."
    if local_correct > borrowed_correct:
        return True, "Local accuracy is higher than NexusRoute."
    if local_correct < borrowed_correct:
        return False, "Local accuracy is lower than NexusRoute."
    if local_correct <= 0:
        return False, "Both paths scored zero, so a tie does not prove the local model."
    if borrowed_ms <= 0:
        return False, "Speed tie cannot be measured."
    if local_ms <= borrowed_ms * SPEED_TIE_RATIO:
        return True, "Accuracy ties and local is clearly faster (at least 20% faster)."
    return False, "Accuracy ties but local is not clearly faster."


def run_eval(
    database_path: str | Path,
    *,
    data_dir: str | Path | None = None,
    user_id: str = "local-owner",
    local_slot: ModelSlot | None = None,
    borrowed_slot: ModelSlot | None = None,
    artifact_path: str | None = None,
    gateway: Any = None,
) -> dict[str, Any]:
    """Run local and borrowed slots on the same held-out rows and store numbers."""
    path = Path(database_path)
    folder = Path(data_dir) if data_dir else default_data_dir()
    stats = dataset_stats(folder)
    if not stats.get("built"):
        raise LocalAiError(
            "No dataset found. Build the dataset from logged runs first, then run the eval."
        )
    all_test_rows = {task: load_split_rows(folder, task, "test") for task in TASKS}
    total_rows = sum(len(rows) for rows in all_test_rows.values())
    if total_rows == 0:
        raise LocalAiError(
            "No held-out test rows found. Build the dataset with enough logged rows first."
        )

    chosen_artifact = _resolve_artifact(path, artifact_path)
    if local_slot is None:
        if not chosen_artifact:
            raise LocalAiError(
                "No local model artifact found. Train a model, put the file on the server, and set its path first."
            )
        if not _artifact_ready(chosen_artifact):
            raise LocalAiError(
                f"No model artifact found at {chosen_artifact}. Put the trained model file on the server first."
            )
        local_slot = LocalSlot(chosen_artifact)

    if borrowed_slot is None:
        if gateway is not None:
            borrowed_slot = NexusRouteSlot(gateway)
        else:
            from app.services.assistant.slot import _default_gateway_factory

            borrowed_slot = NexusRouteSlot(
                gateway_factory=lambda: _default_gateway_factory(user_id, app=None)
            )

    task_results: list[dict[str, Any]] = []
    total_local_correct = 0
    total_borrowed_correct = 0
    total_local_ms = 0.0
    total_borrowed_ms = 0.0
    total_local_cost = 0
    total_borrowed_cost = 0
    eligible_tasks: list[str] = []

    for task in TASKS:
        rows = all_test_rows.get(task) or []
        local_result = _run_rows(local_slot, task, rows)
        borrowed_result = _run_rows(borrowed_slot, task, rows)
        passed, reason = promotion_passed(
            local_correct=int(local_result["correct"]),
            borrowed_correct=int(borrowed_result["correct"]),
            local_ms=float(local_result["ms"]),
            borrowed_ms=float(borrowed_result["ms"]),
            total=len(rows),
        )
        if passed:
            eligible_tasks.append(task)
        total_local_correct += int(local_result["correct"])
        total_borrowed_correct += int(borrowed_result["correct"])
        total_local_ms += float(local_result["ms"])
        total_borrowed_ms += float(borrowed_result["ms"])
        total_local_cost += 0
        total_borrowed_cost += int(borrowed_result["cost_cents"])
        task_results.append(
            {
                "task": task,
                "title": TASK_TITLES.get(task, task),
                "total": len(rows),
                "local_correct": int(local_result["correct"]),
                "local_accuracy": float(local_result["accuracy"]),
                "local_cost_cents": 0,
                "local_ms": float(local_result["ms"]),
                "local_average_ms": float(local_result["average_ms"]),
                "local_errors": int(local_result["errors"]),
                "borrowed_correct": int(borrowed_result["correct"]),
                "borrowed_accuracy": float(borrowed_result["accuracy"]),
                "borrowed_cost_cents": int(borrowed_result["cost_cents"]),
                "borrowed_ms": float(borrowed_result["ms"]),
                "borrowed_average_ms": float(borrowed_result["average_ms"]),
                "borrowed_errors": int(borrowed_result["errors"]),
                "passed": bool(passed),
                "reason": reason,
            }
        )

    overall = {
        "total": total_rows,
        "local_correct": total_local_correct,
        "local_accuracy": round(total_local_correct / total_rows, 4) if total_rows else 0.0,
        "local_cost_cents": 0,
        "local_ms": round(total_local_ms, 3),
        "borrowed_correct": total_borrowed_correct,
        "borrowed_accuracy": round(total_borrowed_correct / total_rows, 4) if total_rows else 0.0,
        "borrowed_cost_cents": total_borrowed_cost,
        "borrowed_ms": round(total_borrowed_ms, 3),
        "eligible": bool(eligible_tasks),
        "eligible_tasks": eligible_tasks,
        "tasks_total": len(task_results),
        "cost_note": COST_NOTE,
        "rule": "Promote only when local beats NexusRoute on accuracy, or ties it and is at least 20% faster.",
    }
    store = LocalAiEvalStore(path)
    return store.record_eval(
        user_id,
        artifact_path=chosen_artifact,
        dataset_built_at=str(stats.get("built_at") or ""),
        data_dir=str(folder),
        local_label=str(getattr(local_slot, "name", "") or "local model"),
        borrowed_label=str(getattr(borrowed_slot, "name", "") or "NexusRoute"),
        overall=overall,
        tasks=task_results,
    )


__all__ = [
    "BORROWED_CALL_COST_CENTS",
    "COST_NOTE",
    "promotion_passed",
    "run_eval",
]
