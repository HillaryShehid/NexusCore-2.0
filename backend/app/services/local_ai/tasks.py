"""Small, fixed tasks the local model may learn.

The local model never answers open chat. It only handles these four small
classification tasks, one row at a time. The borrowed NexusRoute path answers
the same prompts during evaluation.
"""

from __future__ import annotations

import re
from typing import Any

TASK_ROUTE_PICK = "route_pick"
TASK_LESSON_PICK = "lesson_pick"
TASK_JUDGE_FAIL = "judge_fail"
TASK_PASTE_SORT = "paste_sort"

TASKS = (TASK_ROUTE_PICK, TASK_LESSON_PICK, TASK_JUDGE_FAIL, TASK_PASTE_SORT)

TASK_INSTRUCTIONS: dict[str, str] = {
    TASK_ROUTE_PICK: (
        "You pick the route or task kind for one NexusCore request. "
        "Answer with only one label: site_build, email, research, web, profile, chat, or other."
    ),
    TASK_LESSON_PICK: (
        "You pick the past lesson that fits a new build or job. "
        "Answer with only the number of the best lesson."
    ),
    TASK_JUDGE_FAIL: (
        "You classify a failed NexusCore run. "
        "Answer with only one label: guide_miss, step_failure, budget_stop, or generic_failure."
    ),
    TASK_PASTE_SORT: (
        "You sort pasted text into one record type. "
        "Answer with only one label: contact, invoice, link, task, or note."
    ),
}

TASK_LABELS: dict[str, list[str]] = {
    TASK_ROUTE_PICK: ["site_build", "email", "research", "web", "profile", "chat", "other"],
    TASK_LESSON_PICK: ["1", "2", "3"],
    TASK_JUDGE_FAIL: ["guide_miss", "step_failure", "budget_stop", "generic_failure"],
    TASK_PASTE_SORT: ["contact", "invoice", "link", "task", "note"],
}

TASK_TITLES: dict[str, str] = {
    TASK_ROUTE_PICK: "Route pick",
    TASK_LESSON_PICK: "Lesson pick",
    TASK_JUDGE_FAIL: "Judge failure",
    TASK_PASTE_SORT: "Paste sort",
}

TASK_DESCRIPTIONS: dict[str, str] = {
    TASK_ROUTE_PICK: "Pick which route or task kind a request belongs to.",
    TASK_LESSON_PICK: "Pick which past lesson fits a new build or job.",
    TASK_JUDGE_FAIL: "Sort a failed run into guide miss, step failure, budget stop or generic failure.",
    TASK_PASTE_SORT: "Sort pasted text into contact, invoice, link, task or note.",
}


class TaskLabelError(ValueError):
    """A reply had no usable label for the task."""


def normalize_reply_text(value: Any) -> str:
    return " ".join(str(value or "").strip().lower().split())


def parse_label(
    task: str,
    reply: Any,
    *,
    allowed: list[str] | None = None,
) -> str:
    """Turn a small model reply into one known label, or raise."""
    key = str(task or "").strip().lower()
    raw = normalize_reply_text(reply)
    if not raw:
        raise TaskLabelError("The model sent an empty answer.")
    labels = list(allowed or TASK_LABELS.get(key) or [])
    if not labels:
        raise TaskLabelError(f"Unknown local task: {task}")
    # Exact answer first.
    cleaned = re.sub(r"^[\s\"'`*.:\-]+|[\s\"'`*.:\-]+$", "", raw)
    for label in sorted(labels, key=len, reverse=True):
        if cleaned == label.lower():
            return label
    # JSON answer such as {"label": "email"}.
    if cleaned.startswith("{"):
        import json

        try:
            parsed = json.loads(cleaned)
        except ValueError:
            parsed = None
        if isinstance(parsed, dict):
            for field in ("label", "answer", "task", "route", "kind"):
                candidate = normalize_reply_text(parsed.get(field))
                if candidate in {item.lower() for item in labels}:
                    return next(item for item in labels if item.lower() == candidate)
    # Short answer that contains one label, for example "The label is email.".
    for label in sorted(labels, key=len, reverse=True):
        if re.search(rf"(?<![a-z0-9_]){re.escape(label.lower())}(?![a-z0-9_])", raw):
            return label
    raise TaskLabelError("The model answer did not match a known label.")


def task_prompt(task: str, prompt: str) -> str:
    """Build the small user message. The system line comes from the slot."""
    instruction = TASK_INSTRUCTIONS.get(str(task or "").strip().lower(), "")
    body = str(prompt or "").strip()
    return f"{instruction}\n\n{body}".strip()


__all__ = [
    "TASK_DESCRIPTIONS",
    "TASK_INSTRUCTIONS",
    "TASK_JUDGE_FAIL",
    "TASK_LABELS",
    "TASK_LESSON_PICK",
    "TASK_PASTE_SORT",
    "TASK_ROUTE_PICK",
    "TASK_TITLES",
    "TASKS",
    "TaskLabelError",
    "normalize_reply_text",
    "parse_label",
    "task_prompt",
]
