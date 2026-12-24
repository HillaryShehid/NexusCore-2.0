"""Dataset builder for the small local AI tasks.

No model call is made here. The builder reads what Nexus already logs (run log,
run lessons, pastes, guide misses and site review rows), scrubs secrets and
private contact details, labels each row with a deterministic rule, splits by
time and writes JSONL files under a data folder.
"""

from __future__ import annotations

import json
import os
import re
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.db import connect, initialize
from app.services.local_ai.tasks import (
    TASK_INSTRUCTIONS,
    TASK_JUDGE_FAIL,
    TASK_LESSON_PICK,
    TASK_PASTE_SORT,
    TASK_ROUTE_PICK,
    TASK_TITLES,
    TASKS,
)
from app.services.run_log import kind_label, normalize_kind

DEFAULT_DATA_DIRNAME = "local_ai"
MANIFEST_NAME = "manifest.json"
MAX_PROMPT_CHARS = 1200
MAX_PASTE_CHARS = 900

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
_BEARER_RE = re.compile(r"(?i)\b(bearer\s+)[A-Za-z0-9._~+/=\-]{6,}")
_ASSIGN_RE = re.compile(
    r"(?i)\b((?:api[\s_-]?key|apikey|access[\s_-]?token|auth[\s_-]?token|"
    r"refresh[\s_-]?token|token|secret|password|passwd|pwd|passcode|"
    r"authorization|credential|client[\s_-]?secret)\s*[:=]\s*)[^\s,;\"']+"
)
_PASSWORD_PHRASE_RE = re.compile(
    r"(?i)\b(password|passcode|secret|token)\s+(?:is|was)\s+[^\s,;]+"
)
_KEY_PREFIX_RE = re.compile(
    r"\b(?:sk|gsk|pk|rk|xoxb|xoxp|ghp|gho|ghu|glpat|re|nxk|shpat|dop_v1|pypi)"
    r"[_-][A-Za-z0-9._\-]{4,}\b"
)
_CLOUD_KEY_RE = re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")
_GOOGLE_KEY_RE = re.compile(r"\b(?:AIza|ya29\.)[A-Za-z0-9._\-]{8,}\b")
_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{4,}\b")
_LONG_TOKEN_RE = re.compile(
    r"\b(?=[A-Za-z0-9_+/=\-]{24,}\b)(?=.*[A-Za-z])(?=.*[0-9])[A-Za-z0-9_+/=\-]{24,}\b"
)
_PHONE_RE = re.compile(
    r"(?<!\w)(?:\+?1[\s.\-]?)?(?:\(?\d{3}\)?[\s.\-]?)\d{3}[\s.\-]?\d{4}(?!\w)"
)
_CARD_RE = re.compile(r"\b(?:\d[ \-]?){13,19}\b")
_HTML_RE = re.compile(r"(?is)<(?:!doctype|html|head|body|script|style)\b.*")


def scrub_text(value: Any, limit: int = MAX_PROMPT_CHARS) -> str:
    """Remove secrets, emails, phone numbers and card-like numbers from text."""
    text = _HTML_RE.sub(" ", str(value or ""))
    text = text.replace("\x00", " ")
    text = _BEARER_RE.sub(lambda match: match.group(1) + "[secret]", text)
    text = _ASSIGN_RE.sub(lambda match: match.group(1) + "[secret]", text)
    text = _PASSWORD_PHRASE_RE.sub(lambda match: match.group(1) + " is [secret]", text)
    text = _JWT_RE.sub("[secret]", text)
    text = _KEY_PREFIX_RE.sub("[secret]", text)
    text = _CLOUD_KEY_RE.sub("[secret]", text)
    text = _GOOGLE_KEY_RE.sub("[secret]", text)
    text = _LONG_TOKEN_RE.sub("[secret]", text)
    text = _EMAIL_RE.sub("[email]", text)
    text = _CARD_RE.sub("[number]", text)
    text = _PHONE_RE.sub("[phone]", text)
    text = " ".join(text.split())
    return text[:limit]


def _stamp(value: Any) -> str:
    raw = str(value or "").strip()
    if not raw:
        return "1970-01-01T00:00:00+00:00"
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return raw
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat(timespec="seconds")


def _raw_json(value: Any, fallback: Any) -> Any:
    if isinstance(value, (list, dict)):
        return value
    try:
        return json.loads(str(value or ""))
    except (TypeError, ValueError):
        return fallback


def _row(
    task: str,
    *,
    row_id: str,
    prompt: str,
    expected: str,
    source: str,
    source_at: Any,
) -> dict[str, Any]:
    return {
        "id": row_id,
        "task": task,
        "instruction": TASK_INSTRUCTIONS[task],
        "prompt": scrub_text(prompt),
        "expected": str(expected).strip().lower(),
        "source": source,
        "source_at": _stamp(source_at),
    }


def _route_for_kind(kind: Any) -> str:
    key = normalize_kind(kind)
    if key in {"site_build", "email", "research", "web", "profile", "chat"}:
        return key
    return "other"


def _judge_label(
    *,
    outcome: str,
    error: str,
    review: str,
    summary: str,
    steps: list[dict[str, Any]],
    guide_missing: bool = False,
) -> str:
    low = " ".join([outcome, error, review, summary]).lower()
    if guide_missing:
        return "guide_miss"
    failed_steps = [step for step in steps if isinstance(step, dict) and step.get("status") == "failed"]
    step_text = " ".join(
        f"{step.get('key', '')} {step.get('title', '')} {step.get('summary', '')} {step.get('error', '')}"
        for step in failed_steps
    ).lower()
    guide_steps = [
        step
        for step in steps
        if isinstance(step, dict)
        and "guide" in f"{step.get('key', '')} {step.get('title', '')}".lower()
    ]
    if (
        "guide" in step_text
        or "checklist" in step_text
        or "guide" in low
        or "checklist" in low
        or any(step.get("status") == "failed" for step in guide_steps)
    ):
        return "guide_miss"
    if str(outcome).lower() == "blocked" or any(
        word in low
        for word in ("budget", "money guard", "money_guard", "cost guard", "limit", "cap reached", "approval")
    ):
        return "budget_stop"
    if failed_steps or error:
        return "step_failure"
    return "generic_failure"


def _paste_label(text: str) -> str:
    low = text.lower()
    if _EMAIL_RE.search(text) or _PHONE_RE.search(text) or any(
        word in low for word in ("contact", "phone", "email:", "address:")
    ):
        return "contact"
    if any(word in low for word in ("invoice", "amount due", "total due", "receipt", "bill to")) or re.search(
        r"\$\s?\d", text
    ):
        return "invoice"
    if re.search(r"https?://|www\.", text, re.IGNORECASE):
        return "link"
    if any(word in low for word in ("todo", "to do", "follow up", "follow-up", "deadline", "due ", "remind")):
        return "task"
    return "note"


def _collect_rows(path: Path, user_id: str | None) -> tuple[dict[str, list[dict[str, Any]]], list[str]]:
    initialize(path)
    clauses = ""
    params: tuple[Any, ...] = ()
    if user_id:
        clauses = " WHERE user_id = ?"
        params = (user_id,)
    run_rows: list[dict[str, Any]] = []
    lesson_rows: list[dict[str, Any]] = []
    paste_rows: list[dict[str, Any]] = []
    site_lesson_rows: list[dict[str, Any]] = []
    with closing(connect(path)) as connection:
        run_rows = [
            dict(row)
            for row in connection.execute(
                "SELECT * FROM run_log" + clauses + " ORDER BY started_at ASC, id ASC", params
            ).fetchall()
        ]
        lesson_rows = [
            dict(row)
            for row in connection.execute(
                "SELECT * FROM run_lessons" + clauses + " ORDER BY created_at ASC, id ASC", params
            ).fetchall()
        ]
        paste_rows = [
            dict(row)
            for row in connection.execute(
                "SELECT * FROM pastes" + clauses + " ORDER BY created_at ASC, id ASC", params
            ).fetchall()
        ]
        site_lesson_rows = [
            dict(row)
            for row in connection.execute(
                "SELECT * FROM site_lessons" + clauses + " ORDER BY created_at ASC, id ASC", params
            ).fetchall()
        ]

    rows: dict[str, list[dict[str, Any]]] = {task: [] for task in TASKS}
    warnings: list[str] = []

    # route_pick and judge_fail from run_log.
    for item in run_rows:
        run_id = str(item.get("id") or "")
        kind = str(item.get("kind") or "")
        title = scrub_text(item.get("title"), 240)
        summary = scrub_text(item.get("summary"), 360)
        review = scrub_text(item.get("review"), 360)
        error = scrub_text(item.get("error"), 300)
        steps = _raw_json(item.get("steps_json"), [])
        if not isinstance(steps, list):
            steps = []
        request_text = " ".join(part for part in (title, summary or review or error) if part).strip()
        if request_text:
            rows[TASK_ROUTE_PICK].append(
                _row(
                    TASK_ROUTE_PICK,
                    row_id=f"run:{run_id}:route",
                    prompt=f"Request: {request_text}",
                    expected=_route_for_kind(kind),
                    source=f"run_log:{run_id}",
                    source_at=item.get("started_at") or item.get("created_at"),
                )
            )
        outcome = str(item.get("outcome") or "").lower()
        failed_step_text = " ".join(
            str(step.get("error") or step.get("summary") or "")
            for step in steps
            if isinstance(step, dict) and step.get("status") == "failed"
        )
        if outcome in {"failed", "stopped", "blocked"} or error or failed_step_text:
            label = _judge_label(
                outcome=outcome,
                error=error,
                review=review,
                summary=summary,
                steps=steps,
            )
            detail = " | ".join(
                part
                for part in (
                    f"Kind: {kind_label(kind)}",
                    f"Outcome: {outcome or 'unknown'}",
                    f"Request: {title}" if title else "",
                    f"Summary: {summary}" if summary else "",
                    f"Error: {error}" if error else "",
                    f"Failed step: {scrub_text(failed_step_text, 260)}" if failed_step_text else "",
                    f"Review: {review}" if review and review != summary else "",
                )
                if part
            )
            rows[TASK_JUDGE_FAIL].append(
                _row(
                    TASK_JUDGE_FAIL,
                    row_id=f"run:{run_id}:judge",
                    prompt=detail,
                    expected=label,
                    source=f"run_log:{run_id}",
                    source_at=item.get("started_at") or item.get("created_at"),
                )
            )

    # guide misses and site review rows from site_lessons.
    for item in site_lesson_rows:
        lesson_id = str(item.get("id") or "")
        guide_missing = _raw_json(item.get("guide_missing_json"), [])
        if not isinstance(guide_missing, list):
            guide_missing = []
        guide = _raw_json(item.get("guide_json"), {})
        guide_passed = bool(item.get("guide_passed"))
        if guide_missing or not guide_passed:
            missing_text = ", ".join(scrub_text(entry, 120) for entry in guide_missing[:8])
            lesson_text = scrub_text(item.get("lesson"), 300)
            site_name = scrub_text(item.get("site_name"), 120)
            site_type = scrub_text(item.get("site_type"), 80)
            prompt = " | ".join(
                part
                for part in (
                    "Source: site review",
                    f"Site: {site_name}" if site_name else "",
                    f"Site type: {site_type}" if site_type else "",
                    f"Guide passed: {'yes' if guide_passed else 'no'}",
                    f"Guide missing: {missing_text}" if missing_text else "",
                    f"Lesson: {lesson_text}" if lesson_text else "",
                    f"Guide detail: {scrub_text(json.dumps(guide, ensure_ascii=False), 240)}" if guide else "",
                )
                if part
            )
            rows[TASK_JUDGE_FAIL].append(
                _row(
                    TASK_JUDGE_FAIL,
                    row_id=f"site_lesson:{lesson_id}:judge",
                    prompt=prompt,
                    expected="guide_miss",
                    source=f"site_lessons:{lesson_id}",
                    source_at=item.get("created_at") or item.get("day"),
                )
            )

    # lesson_pick from run_lessons. The target lesson is shuffled into a small
    # numbered candidate list; the expected answer is the winning number.
    run_by_id = {str(row.get("id") or ""): row for row in run_rows}
    clean_lessons: list[dict[str, Any]] = []
    for item in lesson_rows:
        if int(item.get("muted") or 0):
            continue
        lesson_text = scrub_text(item.get("lesson"), 300)
        if not lesson_text:
            continue
        clean_lessons.append(
            {
                "id": int(item.get("id") or 0),
                "kind": normalize_kind(item.get("job_kind")),
                "lesson": lesson_text,
                "source_run_id": str(item.get("source_run_id") or ""),
                "created_at": item.get("created_at"),
                "user_id": str(item.get("user_id") or ""),
            }
        )
    for index, target in enumerate(clean_lessons):
        candidates = [target]
        for offset in range(1, len(clean_lessons)):
            other = clean_lessons[(index + offset) % len(clean_lessons)]
            if other["lesson"] != target["lesson"]:
                candidates.append(other)
            if len(candidates) >= 3:
                break
        others = [row for row in candidates if row["id"] != target["id"]]
        position = (target["id"] + index) % (len(others) + 1)
        ordered = others[:position] + [target] + others[position:]
        expected = str(position + 1)
        source_run = run_by_id.get(target["source_run_id"], {})
        request = scrub_text(
            source_run.get("title") or source_run.get("summary") or source_run.get("review"),
            280,
        )
        candidate_lines = "\n".join(
            f"{number}. {row['lesson']}" for number, row in enumerate(ordered, start=1)
        )
        prompt = (
            f"Job kind: {kind_label(target['kind'])}\n"
            f"New request: {request or 'A new job of this kind.'}\n"
            f"Candidate lessons:\n{candidate_lines}\n"
            "Which lesson fits? Answer with only the number."
        )
        rows[TASK_LESSON_PICK].append(
            _row(
                TASK_LESSON_PICK,
                row_id=f"lesson:{target['id']}:pick",
                prompt=prompt,
                expected=str(expected),
                source=f"run_lessons:{target['id']}",
                source_at=target["created_at"],
            )
        )

    # paste_sort from pastes.
    for item in paste_rows:
        paste_id = str(item.get("id") or "")
        body = scrub_text(item.get("body"), MAX_PASTE_CHARS)
        if not body:
            continue
        title = scrub_text(item.get("title"), 160)
        note = scrub_text(item.get("note"), 200)
        text = f"Title: {title}\n{body}" if title else body
        if note:
            text += f"\nNote: {note}"
        rows[TASK_PASTE_SORT].append(
            _row(
                TASK_PASTE_SORT,
                row_id=f"paste:{paste_id}:sort",
                prompt=text,
                expected=_paste_label(text),
                source=f"pastes:{paste_id}",
                source_at=item.get("created_at") or item.get("updated_at"),
            )
        )

    return rows, warnings


def split_rows_by_time(rows: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Chronological 70/15/15 split with at least one train and one test row."""
    ordered = sorted(rows, key=lambda row: (str(row.get("source_at") or ""), str(row.get("id") or "")))
    n = len(ordered)
    if n == 0:
        return {"train": [], "val": [], "test": []}
    if n == 1:
        return {"train": ordered, "val": [], "test": []}
    if n == 2:
        return {"train": ordered[:1], "val": [], "test": ordered[1:]}
    test_n = max(1, round(n * 0.15))
    val_n = max(1, round(n * 0.15))
    while test_n + val_n >= n:
        if test_n > 1:
            test_n -= 1
        elif val_n > 1:
            val_n -= 1
        else:
            break
    train_n = max(1, n - test_n - val_n)
    train = ordered[:train_n]
    val = ordered[train_n : train_n + val_n]
    test = ordered[train_n + val_n :]
    return {"train": train, "val": val, "test": test}


def default_data_dir() -> Path:
    configured = (
        os.environ.get("NEXUS_LOCAL_AI_DATA_DIR")
        or os.environ.get("LOCAL_AI_DATA_DIR")
        or ""
    ).strip()
    if configured:
        return Path(configured).expanduser()
    return Path(__file__).resolve().parents[3] / "data" / DEFAULT_DATA_DIRNAME


def _write_jsonl(target: Path, rows: list[dict[str, Any]]) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")


def build_dataset(
    database_path: str | Path,
    data_dir: str | Path | None = None,
    *,
    user_id: str | None = None,
) -> dict[str, Any]:
    """Build clean JSONL files per task and return counts per task."""
    path = Path(database_path)
    folder = Path(data_dir) if data_dir else default_data_dir()
    initialize(path)
    rows_by_task, warnings = _collect_rows(path, user_id)
    folder.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    tasks: dict[str, dict[str, Any]] = {}
    total = 0
    files: dict[str, dict[str, str]] = {}
    for task in TASKS:
        rows = rows_by_task.get(task, [])
        splits = split_rows_by_time(rows)
        counts = {
            "train": len(splits["train"]),
            "val": len(splits["val"]),
            "test": len(splits["test"]),
            "total": len(rows),
        }
        total += len(rows)
        task_dir = folder / task
        _write_jsonl(task_dir / "all.jsonl", rows)
        for split_name, split_rows in splits.items():
            _write_jsonl(task_dir / f"{split_name}.jsonl", split_rows)
        files[task] = {
            "all": str(task_dir / "all.jsonl"),
            "train": str(task_dir / "train.jsonl"),
            "val": str(task_dir / "val.jsonl"),
            "test": str(task_dir / "test.jsonl"),
        }
        tasks[task] = {
            "task": task,
            "title": TASK_TITLES.get(task, task),
            "counts": counts,
            "total": len(rows),
            "train": len(splits["train"]),
            "val": len(splits["val"]),
            "test": len(splits["test"]),
            "train_start": splits["train"][0]["source_at"] if splits["train"] else "",
            "train_end": splits["train"][-1]["source_at"] if splits["train"] else "",
            "val_start": splits["val"][0]["source_at"] if splits["val"] else "",
            "test_start": splits["test"][0]["source_at"] if splits["test"] else "",
            "test_end": splits["test"][-1]["source_at"] if splits["test"] else "",
            "files": files[task],
        }
    manifest = {
        "built_at": now,
        "data_dir": str(folder),
        "total_rows": total,
        "tasks": tasks,
        "counts": {task: tasks[task]["counts"] for task in TASKS},
        "split": "train / val / test by time (oldest first)",
        "warnings": warnings,
    }
    (folder / MANIFEST_NAME).write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return manifest


def read_manifest(data_dir: str | Path | None = None) -> dict[str, Any] | None:
    folder = Path(data_dir) if data_dir else default_data_dir()
    target = folder / MANIFEST_NAME
    if not target.is_file():
        return None
    try:
        parsed = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return parsed if isinstance(parsed, dict) else None


def dataset_stats(data_dir: str | Path | None = None) -> dict[str, Any]:
    """Return saved dataset counts, or an empty shape before the first build."""
    folder = Path(data_dir) if data_dir else default_data_dir()
    manifest = read_manifest(folder)
    if manifest is None:
        tasks = {
            task: {
                "task": task,
                "title": TASK_TITLES.get(task, task),
                "counts": {"train": 0, "val": 0, "test": 0, "total": 0},
                "total": 0,
                "train": 0,
                "val": 0,
                "test": 0,
            }
            for task in TASKS
        }
        return {
            "built": False,
            "built_at": "",
            "data_dir": str(folder),
            "total_rows": 0,
            "tasks": tasks,
            "counts": {task: tasks[task]["counts"] for task in TASKS},
            "message": "No dataset built yet. Build the dataset from logged runs, lessons, pastes and guide misses.",
        }
    return {
        "built": True,
        "built_at": str(manifest.get("built_at") or ""),
        "data_dir": str(manifest.get("data_dir") or folder),
        "total_rows": int(manifest.get("total_rows") or 0),
        "tasks": manifest.get("tasks") or {},
        "counts": manifest.get("counts") or {},
        "split": manifest.get("split") or "",
        "message": "Dataset is ready.",
    }


def load_split_rows(
    data_dir: str | Path | None,
    task: str,
    split: str = "test",
) -> list[dict[str, Any]]:
    folder = Path(data_dir) if data_dir else default_data_dir()
    if split not in {"train", "val", "test", "all"}:
        raise ValueError("Choose train, val, test or all.")
    target = folder / task / f"{split}.jsonl"
    if not target.is_file():
        return []
    rows: list[dict[str, Any]] = []
    for line in target.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict):
            rows.append(item)
    return rows


__all__ = [
    "DEFAULT_DATA_DIRNAME",
    "MANIFEST_NAME",
    "build_dataset",
    "dataset_stats",
    "default_data_dir",
    "load_split_rows",
    "read_manifest",
    "scrub_text",
    "split_rows_by_time",
]
