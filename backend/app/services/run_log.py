"""Run log, plain review and reusable review lessons.

Every job run writes one short record: kind, job reference, times, outcome,
short step lines, an error line, a cost estimate and whether a clone ran it.
When the run ends a plain review is built from the step results, the error and
any guide check result. No model call is needed and no cost is added. The review
picks one short lesson; lessons are stored per account and job kind with a
dedupe key, a small cap and a hit counter. Lessons never change settings, keys,
prompts or code. They are only passed to the next matching job.
"""

from __future__ import annotations

import json
import re
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.db import connect, initialize

OUTCOMES = ("succeeded", "failed", "stopped", "blocked")
RUNNING_OUTCOME = "running"
TITLE_LIMIT = 140
JOB_REF_LIMIT = 120
ERROR_LIMIT = 240
SUMMARY_LIMIT = 220
STEP_TEXT_LIMIT = 160
STEP_COUNT_LIMIT = 24
REVIEW_LIMIT = 420
LESSON_LIMIT = 200
REVIEW_MODEL_LIMIT = 80
LESSON_CAP_PER_KIND = 8
LESSON_CAP_PER_ACCOUNT = 24
LESSON_PROMPT_LIMIT = 3
RUN_LIST_LIMIT = 100

RUN_KIND_LABELS = {
    "site_build": "Site build",
    "clone_3d": "3D build",
    "clone": "Clone run",
    "research": "Research",
    "profile": "Profile search",
    "email": "Outreach email",
    "chat": "Chat",
    "site_deploy": "Site publish",
    "custom_domain": "Custom domain",
    "web": "Web task",
    "assistant": "Nexus assistant",
    "local_ai": "Local AI",
}

_JOB_KIND_MAP = {
    "site_build": "site_build",
    "clone_3d": "clone_3d",
    "research_sweep": "research",
    "contact_sweep": "profile",
    "outreach_batch": "email",
    "outbound_email": "email",
    "outbound_email_batch": "email",
    "email_batch": "email",
    "paid_model_call": "chat",
    "model_call": "chat",
    "chat": "chat",
    "hosted_action": "web",
    "hosted_browser": "web",
    "browser": "web",
    "hosted_crawl": "web",
    "crawl": "web",
}

_SECRET_PATTERNS = (
    re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]{6,}"),
    re.compile(r"(?i)((?:api[_-]?key|access[_-]?token|auth[_-]?token|token|secret|password|authorization)\s*[:=]\s*)[^\s,;]+"),
    re.compile(r"\b(?:sk|gsk|pk|rk|xoxb|xoxp|ghp|gho|ghu|glpat|re)[_-][A-Za-z0-9._-]{6,}\b"),
    re.compile(r"\bAQ\.[A-Za-z0-9_-]{6,}\b"),
    re.compile(r"\b(?:AIza|ya29\.)[A-Za-z0-9._-]{8,}\b"),
)
_HTML_MARKERS = ("<!doctype html", "<html", "<head", "<body", "<script", "<style")


def _stamp(now: datetime | str | None = None) -> str:
    if isinstance(now, str) and now.strip():
        return now.strip()
    value = now if isinstance(now, datetime) else datetime.now(timezone.utc)
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat(timespec="seconds")


def _raw(value: Any, limit: int) -> str:
    raw = "" if value is None else str(value)
    return raw.replace("\x00", "").strip()[:limit]


def _one_line(value: Any, limit: int) -> str:
    return " ".join(_raw(value, max(limit * 3, limit)).split())[:limit]


def sanitize(value: Any, limit: int) -> str:
    """Bound text, collapse whitespace, redact secrets and drop page HTML."""
    text = _one_line(value, max(limit * 2, limit))
    lower = text.lower()
    if any(marker in lower for marker in _HTML_MARKERS) or len(text) > limit * 2:
        # Never keep a full page or a long raw response in the run log.
        if any(marker in lower for marker in _HTML_MARKERS):
            return "[page output omitted]"
    for pattern in _SECRET_PATTERNS:
        text = pattern.sub(
            lambda match: (match.group(1) if match.lastindex else "") + "[redacted]",
            text,
        )
    return text[:limit]


def normalize_kind(value: Any) -> str:
    key = _one_line(value, 60).lower().replace("-", "_").replace(" ", "_")
    if not key:
        return "job"
    return _JOB_KIND_MAP.get(key, key)


kind_for_job = normalize_kind


def kind_label(kind: str) -> str:
    key = normalize_kind(kind)
    if key in RUN_KIND_LABELS:
        return RUN_KIND_LABELS[key]
    return " ".join(word.capitalize() for word in key.split("_") if word) or "Job"


def outcome_label(outcome: str) -> str:
    labels = {
        "succeeded": "Succeeded",
        "failed": "Failed",
        "stopped": "Stopped",
        "blocked": "Blocked",
        "running": "Running",
    }
    return labels.get(str(outcome or "").lower(), str(outcome or "Unknown"))


def estimate_for_job(
    kind: str, job: dict[str, Any] | None, *, is_clone: bool = False, clone_budget_cents: int | None = None
) -> int | None:
    """Cost estimate in cents when a money-guard price is known."""
    if is_clone and clone_budget_cents is not None:
        return max(0, int(clone_budget_cents))
    key = normalize_kind(kind)
    if key in {"site_build", "clone_3d"}:
        return 1
    if key == "email":
        steps = (job or {}).get("steps") or []
        return max(1, len(steps))
    if key == "clone":
        return clone_budget_cents if clone_budget_cents is not None else None
    return 0


def steps_from_job(job: dict[str, Any] | None) -> list[dict[str, Any]]:
    steps: list[dict[str, Any]] = []
    for index, step in enumerate(list((job or {}).get("steps") or [])[:STEP_COUNT_LIMIT]):
        if not isinstance(step, dict):
            continue
        steps.append(
            {
                "index": int(step.get("index", index) if step.get("index") is not None else index),
                "key": _one_line(step.get("key"), 80),
                "title": sanitize(step.get("title"), STEP_TEXT_LIMIT),
                "status": _one_line(step.get("status") or "pending", 20),
                "summary": sanitize(step.get("summary"), STEP_TEXT_LIMIT),
                "error": sanitize(step.get("error"), STEP_TEXT_LIMIT),
            }
        )
    return steps


def outcome_for_job(job: dict[str, Any] | None) -> tuple[str, str]:
    """Map a finished or paused job to one run-log outcome and error line."""
    if not job:
        return "failed", "The job was not found."
    status = str(job.get("status") or "").lower()
    error = str(job.get("error") or "")
    if not error:
        failed = next(
            (
                step
                for step in (job.get("steps") or [])
                if isinstance(step, dict) and step.get("status") == "failed"
            ),
            None,
        )
        if failed:
            error = str(failed.get("error") or failed.get("summary") or "")
    if status == "finished":
        return "succeeded", ""
    if status == "failed":
        return "failed", error
    if status == "paused":
        lower = error.lower()
        if job.get("stop_requested") or "stopped" in lower or "killed" in lower:
            return "stopped", error
        if "budget" in lower:
            return "stopped", error
        if "waiting to try again" in lower or "temporary" in lower:
            return "stopped", error
        return "failed", error
    if status == "running":
        return "stopped", "The run stopped before it finished."
    return "failed", error


def _pick_lesson(
    kind: str,
    outcome: str,
    steps: list[dict[str, Any]],
    error: str,
    label: str,
) -> str:
    low = error.lower()
    failed_steps = [step for step in steps if step.get("status") == "failed"]
    failed_text = " ".join(
        f"{step.get('key', '')} {step.get('title', '')} {step.get('summary', '')} {step.get('error', '')}"
        for step in failed_steps
    ).lower()
    guide_failed = "guide" in failed_text or "guide" in low or "checklist" in low or "launch" in low
    if outcome == "blocked" or any(
        word in low for word in ("limit", "money guard", "budget", "cost guard", "approve")
    ):
        if "budget" in low and outcome != "blocked":
            return "Keep each job inside its budget or split it into smaller steps."
        return "Raise the limit only if the job is worth it, or split the work into smaller steps."
    if guide_failed:
        return "Run the guide check before saving and fix every missing point first."
    if "agentmail" in low or "smtp" in low or "sending account" in low:
        return "Check the sending account and keys before starting an outreach batch."
    if "another job is already running" in low or "already running" in low:
        return "Wait for the running job to finish before starting another job for this account."
    if any(
        word in low
        for word in (
            "temporary",
            "timed out",
            "timeout",
            "rate limit",
            "unavailable",
            "connection",
            "network",
            "try again",
        )
    ):
        return "Temporary failures can be retried; saved steps continue from the next unfinished step."
    if outcome == "stopped":
        return "Paused jobs resume from the saved step. Stop a job only when it is no longer needed."
    if outcome == "succeeded":
        if kind in {"site_build", "clone_3d", "clone"}:
            return "A clear brief and a saved draft help the next build pass the guide check."
        if kind == "research":
            return "A small, specific search area gives cleaner research leads."
        if kind == "profile":
            return "Check the public site and contact page for a complete contact route."
        if kind == "email":
            return "Check each recipient and use a short, clear message before sending."
        if kind == "site_deploy":
            return "Approve the site and pass the launch checklist before publishing."
        if kind == "custom_domain":
            return "Verify the domain records before connecting a customer domain."
        return "Keep the same clear inputs for the next job of this kind."
    if kind in {"site_build", "clone_3d", "clone"}:
        return "Read the failed step, fix the cause, then resume from the saved step."
    if kind == "research":
        return "Read the search error, narrow the area, then try the research again."
    if kind in {"profile", "email"}:
        return "Fix the lead or sending account, then resume from the saved step."
    return "Read the failed step, fix the cause, then resume from the saved step."


def build_review(
    kind: str,
    outcome: str,
    steps: list[dict[str, Any]] | None = None,
    error: str = "",
    *,
    is_clone: bool = False,
) -> tuple[str, str]:
    """Build a plain review and one short lesson with zero model calls."""
    key = normalize_kind(kind)
    label = kind_label(key)
    outcome = str(outcome or "").lower()
    clean_error = sanitize(error, ERROR_LIMIT)
    rows = list(steps or [])
    total = len(rows)
    done = sum(1 for step in rows if step.get("status") == "done")
    failed = next((step for step in rows if step.get("status") == "failed"), None)
    guide_done = any(
        step.get("key") == "guide" and step.get("status") == "done"
        for step in rows
    )
    if outcome == "succeeded":
        if is_clone:
            what = f"Clone run finished all {max(total, done)} steps for {label.lower()}."
        elif guide_done:
            what = f"The {label.lower()} finished {max(total, done)} steps and the guide check passed."
        elif total:
            what = f"The {label.lower()} finished all {total} steps without a failed step."
        else:
            what = f"The {label.lower()} finished."
    elif outcome == "blocked":
        detail = clean_error or "the money guard limit was reached"
        what = f"Blocked before starting: {detail}."
    elif outcome == "stopped":
        lower = clean_error.lower()
        if "budget" in lower:
            what = (
                f"Stopped after {done} of {total} steps when the budget ran out."
                if total
                else "Stopped when the budget ran out."
            )
        elif "stopped" in lower or "killed" in lower:
            what = (
                f"Stopped by the owner after {done} of {total} steps. Saved steps are kept."
                if total
                else "Stopped by the owner. Saved steps are kept."
            )
        else:
            what = (
                f"Stopped after {done} of {total} steps. Saved steps are kept."
                if total
                else "Stopped before it finished. Saved steps are kept."
            )
    else:
        if failed is not None:
            step_title = failed.get("title") or failed.get("key") or "A step"
            detail = clean_error or failed.get("error") or failed.get("summary") or "failed"
            what = f"What went wrong: {step_title} failed: {detail}."
        elif clean_error:
            what = f"What went wrong: {clean_error}."
        elif total and done:
            what = f"Completed {done} of {total} steps before the run failed."
        else:
            what = f"The {label.lower()} failed."
    if outcome != "succeeded" and done and outcome in {"failed", "stopped"} and total and "Completed" not in what:
        # Keep one short line about the saved work that still helps.
        what = f"Completed {done} of {total} steps. {what}"
    lesson = _pick_lesson(key, outcome, rows, clean_error, label)
    review = sanitize(f"{what} Lesson: {lesson}", REVIEW_LIMIT)
    return review, lesson


def _run_row(row: Any, *, include_steps: bool = True) -> dict[str, Any]:
    data = dict(row)
    try:
        steps = json.loads(str(data.pop("steps_json", "[]") or "[]"))
    except ValueError:
        steps = []
    if not isinstance(steps, list):
        steps = []
    data["steps"] = steps if include_steps else []
    data["run_id"] = data.get("id")
    data["kind"] = normalize_kind(data.get("kind"))
    data["kind_label"] = kind_label(data["kind"])
    data["outcome_label"] = outcome_label(str(data.get("outcome") or ""))
    data["account_label"] = str(
        data.pop("account_label", "") or data.get("account") or data.get("user_id") or ""
    )
    data["account"] = data["account_label"]
    data["error_line"] = str(data.get("error") or "")
    data["is_clone"] = bool(data.get("is_clone"))
    data["clone"] = data["is_clone"]
    for key in ("cost_estimate_cents", "cost_actual_cents"):
        if key in data and data[key] is not None:
            try:
                data[key] = int(data[key])
            except (TypeError, ValueError):
                data[key] = None
    estimate = data.get("cost_estimate_cents")
    data["cost_estimate"] = (
        f"${max(0, int(estimate)) / 100:.2f}" if estimate is not None else ""
    )
    data["duration_seconds"] = _duration_seconds(
        str(data.get("started_at") or ""), str(data.get("ended_at") or "")
    )
    return data


def _duration_seconds(started: str, ended: str) -> int:
    if not started or not ended:
        return 0
    try:
        start = datetime.fromisoformat(started.replace("Z", "+00:00"))
        end = datetime.fromisoformat(ended.replace("Z", "+00:00"))
    except ValueError:
        return 0
    if start.tzinfo is None:
        start = start.replace(tzinfo=timezone.utc)
    if end.tzinfo is None:
        end = end.replace(tzinfo=timezone.utc)
    return max(0, int((end - start).total_seconds()))


class RunLessonStore:
    """Per-account review lessons with dedupe, a small cap and hit counter."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        initialize(self.path)

    def _row(self, row: Any) -> dict[str, Any]:
        data = dict(row)
        data["muted"] = bool(data.get("muted"))
        data["hit_count"] = int(data.get("hit_count") or 0)
        data["job_kind"] = normalize_kind(data.get("job_kind"))
        data["kind_label"] = kind_label(data["job_kind"])
        data["account"] = str(data.get("account_label") or data.get("user_id") or "")
        data.pop("lesson_key", None)
        return data

    def remember(
        self,
        user_id: str,
        job_kind: str,
        lesson: str,
        *,
        source_run_id: str = "",
        now: str | datetime | None = None,
    ) -> dict[str, Any] | None:
        cleaned = sanitize(lesson, LESSON_LIMIT)
        if not cleaned:
            return None
        kind = normalize_kind(job_kind)
        key = " ".join(cleaned.lower().split())[:240]
        stamp = _stamp(now)
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO run_lessons"
                " (user_id, job_kind, lesson_key, lesson, source_run_id,"
                "  hit_count, muted, created_at, updated_at, last_used_at)"
                " VALUES (?, ?, ?, ?, ?, 1, 0, ?, ?, NULL)"
                " ON CONFLICT(user_id, job_kind, lesson_key) DO UPDATE SET"
                "  hit_count = hit_count + 1,"
                "  source_run_id = CASE WHEN excluded.source_run_id <> ''"
                "    THEN excluded.source_run_id ELSE source_run_id END,"
                "  updated_at = excluded.updated_at",
                (
                    user_id,
                    kind,
                    key,
                    cleaned,
                    _one_line(source_run_id, 80),
                    stamp,
                    stamp,
                ),
            )
            # Small cap per account and job kind.
            rows = connection.execute(
                "SELECT id FROM run_lessons WHERE user_id = ? AND job_kind = ?"
                " ORDER BY updated_at DESC, id DESC",
                (user_id, kind),
            ).fetchall()
            for row in rows[LESSON_CAP_PER_KIND:]:
                connection.execute("DELETE FROM run_lessons WHERE id = ?", (int(row["id"]),))
            # Small total cap per account.
            rows = connection.execute(
                "SELECT id FROM run_lessons WHERE user_id = ?"
                " ORDER BY updated_at DESC, id DESC",
                (user_id,),
            ).fetchall()
            for row in rows[LESSON_CAP_PER_ACCOUNT:]:
                connection.execute("DELETE FROM run_lessons WHERE id = ?", (int(row["id"]),))
            connection.commit()
            row = connection.execute(
                "SELECT l.*, COALESCE(u.name, u.email, l.user_id) AS account_label"
                " FROM run_lessons l LEFT JOIN users u ON u.id = l.user_id"
                " WHERE l.user_id = ? AND l.job_kind = ? AND l.lesson_key = ?",
                (user_id, kind, key),
            ).fetchone()
        return self._row(row) if row is not None else None

    def relevant_lessons(
        self,
        user_id: str,
        job_kind: str,
        *,
        limit: int = LESSON_PROMPT_LIMIT,
        mark_used: bool = True,
        now: str | datetime | None = None,
    ) -> list[dict[str, Any]]:
        """Newest unmuted lessons for this account and kind, capped at 3."""
        kind = normalize_kind(job_kind)
        capped = max(1, min(int(limit), LESSON_PROMPT_LIMIT))
        stamp = _stamp(now)
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT l.*, COALESCE(u.name, u.email, l.user_id) AS account_label"
                " FROM run_lessons l LEFT JOIN users u ON u.id = l.user_id"
                " WHERE l.user_id = ? AND l.job_kind = ? AND l.muted = 0"
                " ORDER BY l.updated_at DESC, l.id DESC LIMIT ?",
                (user_id, kind, capped),
            ).fetchall()
            if mark_used and rows:
                for row in rows:
                    connection.execute(
                        "UPDATE run_lessons SET hit_count = hit_count + 1,"
                        " last_used_at = ? WHERE id = ?",
                        (stamp, int(row["id"])),
                    )
                connection.commit()
        result = []
        for row in rows:
            item = self._row(row)
            if mark_used:
                item["hit_count"] = int(item.get("hit_count") or 0) + 1
                item["last_used_at"] = stamp
            result.append(item)
        return result

    def list_lessons(
        self,
        user_id: str,
        *,
        include_all: bool = False,
        limit: int = RUN_LIST_LIMIT,
        include_muted: bool = True,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if not include_all:
            clauses.append("l.user_id = ?")
            params.append(user_id)
        if not include_muted:
            clauses.append("l.muted = 0")
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(max(1, min(int(limit), 500)))
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT l.*, COALESCE(u.name, u.email, l.user_id) AS account_label"
                " FROM run_lessons l LEFT JOIN users u ON u.id = l.user_id "
                + where
                + " ORDER BY l.muted ASC, l.updated_at DESC, l.id DESC LIMIT ?",
                tuple(params),
            ).fetchall()
        return [self._row(row) for row in rows]

    def delete_lesson(self, lesson_id: int) -> bool:
        with closing(connect(self.path)) as connection:
            cursor = connection.execute(
                "DELETE FROM run_lessons WHERE id = ?", (int(lesson_id),)
            )
            connection.commit()
        return cursor.rowcount > 0

    def set_lesson_muted(self, lesson_id: int, muted: bool) -> dict[str, Any] | None:
        stamp = _stamp()
        with closing(connect(self.path)) as connection:
            cursor = connection.execute(
                "UPDATE run_lessons SET muted = ?, updated_at = ? WHERE id = ?",
                (1 if muted else 0, stamp, int(lesson_id)),
            )
            connection.commit()
            if cursor.rowcount <= 0:
                return None
            row = connection.execute(
                "SELECT l.*, COALESCE(u.name, u.email, l.user_id) AS account_label"
                " FROM run_lessons l LEFT JOIN users u ON u.id = l.user_id"
                " WHERE l.id = ?",
                (int(lesson_id),),
            ).fetchone()
        return self._row(row) if row is not None else None


class RunLogStore:
    """Run records, plain reviews, stats and lesson hookup."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        initialize(self.path)

    def start_run(
        self,
        user_id: str,
        kind: str,
        *,
        job_ref: str = "",
        title: str = "",
        is_clone: bool = False,
        clone_id: str = "",
        cost_estimate_cents: int | None = None,
        started_at: str | datetime | None = None,
        summary: str = "",
    ) -> str:
        run_id = f"run-{uuid4().hex[:16]}"
        stamp = _stamp(started_at)
        estimate = (
            max(0, int(cost_estimate_cents))
            if cost_estimate_cents is not None
            else None
        )
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO run_log"
                " (id, user_id, kind, job_ref, title, started_at, ended_at,"
                "  outcome, summary, steps_json, error, review, lesson,"
                "  lesson_kind, cost_estimate_cents, cost_actual_cents,"
                "  is_clone, clone_id, review_model, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, '', ?, ?, '[]', '', '', '', '',"
                "  ?, NULL, ?, ?, '', ?, ?)",
                (
                    run_id,
                    user_id,
                    normalize_kind(kind),
                    _one_line(job_ref, JOB_REF_LIMIT),
                    sanitize(title, TITLE_LIMIT),
                    stamp,
                    RUNNING_OUTCOME,
                    sanitize(summary, SUMMARY_LIMIT),
                    estimate,
                    1 if is_clone else 0,
                    _one_line(clone_id, 80),
                    stamp,
                    stamp,
                ),
            )
            connection.commit()
        return run_id

    def finish_run(
        self,
        run_id: str,
        *,
        outcome: str,
        steps: list[dict[str, Any]] | None = None,
        error: str = "",
        summary: str = "",
        review: str | None = None,
        lesson: str | None = None,
        lesson_kind: str | None = None,
        cost_estimate_cents: int | None = None,
        cost_actual_cents: int | None = None,
        ended_at: str | datetime | None = None,
        review_model: str = "",
        remember_lesson: bool = True,
    ) -> dict[str, Any] | None:
        stamp = _stamp(ended_at)
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT * FROM run_log WHERE id = ?", (run_id,)
            ).fetchone()
        if row is None:
            return None
        existing = dict(row)
        clean_outcome = normalize_outcome(outcome)
        clean_steps = _bound_steps(steps or [])
        clean_error = sanitize(error, ERROR_LIMIT)
        built_review, built_lesson = build_review(
            str(existing.get("kind") or ""),
            clean_outcome,
            clean_steps,
            clean_error,
            is_clone=bool(existing.get("is_clone")),
        )
        final_review = sanitize(review, REVIEW_LIMIT) if review else built_review
        final_lesson = sanitize(lesson, LESSON_LIMIT) if lesson is not None else built_lesson
        final_summary = sanitize(summary, SUMMARY_LIMIT) if summary else (
            final_review.split(" Lesson:", 1)[0][:SUMMARY_LIMIT]
        )
        estimate = (
            max(0, int(cost_estimate_cents))
            if cost_estimate_cents is not None
            else existing.get("cost_estimate_cents")
        )
        actual = (
            max(0, int(cost_actual_cents))
            if cost_actual_cents is not None
            else existing.get("cost_actual_cents")
        )
        kind = str(existing.get("kind") or "")
        target_lesson_kind = normalize_kind(lesson_kind or existing.get("lesson_kind") or kind)
        with closing(connect(self.path)) as connection:
            connection.execute(
                "UPDATE run_log SET ended_at = ?, outcome = ?, summary = ?,"
                " steps_json = ?, error = ?, review = ?, lesson = ?,"
                " lesson_kind = ?, cost_estimate_cents = ?,"
                " cost_actual_cents = ?, review_model = ?, updated_at = ?"
                " WHERE id = ?",
                (
                    stamp,
                    clean_outcome,
                    final_summary,
                    json.dumps(clean_steps, ensure_ascii=False),
                    clean_error,
                    final_review,
                    final_lesson,
                    target_lesson_kind,
                    estimate,
                    actual,
                    _one_line(review_model, REVIEW_MODEL_LIMIT),
                    stamp,
                    run_id,
                ),
            )
            connection.commit()
        if remember_lesson and final_lesson:
            RunLessonStore(self.path).remember(
                str(existing.get("user_id") or ""),
                target_lesson_kind,
                final_lesson,
                source_run_id=run_id,
                now=stamp,
            )
        # A finished real run moves any matching improvement trial forward.
        if normalize_kind(kind) != "improvement":
            try:
                from app.services.improvement_store import ImprovementStore

                ImprovementStore(self.path).evaluate_trials()
            except Exception:  # noqa: BLE001 - learning must not undo a run
                pass
        return self.get_run(run_id, include_all=True, include_steps=True)

    def record_run(
        self,
        user_id: str,
        kind: str,
        *,
        outcome: str,
        job_ref: str = "",
        title: str = "",
        steps: list[dict[str, Any]] | None = None,
        error: str = "",
        summary: str = "",
        cost_estimate_cents: int | None = None,
        cost_actual_cents: int | None = None,
        is_clone: bool = False,
        clone_id: str = "",
        started_at: str | datetime | None = None,
        ended_at: str | datetime | None = None,
        review: str | None = None,
        lesson: str | None = None,
        lesson_kind: str | None = None,
        review_model: str = "",
        now: str | datetime | None = None,
    ) -> dict[str, Any] | None:
        start = started_at or now
        end = ended_at or now
        run_id = self.start_run(
            user_id,
            kind,
            job_ref=job_ref,
            title=title,
            is_clone=is_clone,
            clone_id=clone_id,
            cost_estimate_cents=cost_estimate_cents,
            started_at=start,
            summary=summary,
        )
        return self.finish_run(
            run_id,
            outcome=outcome,
            steps=steps,
            error=error,
            summary=summary,
            review=review,
            lesson=lesson,
            lesson_kind=lesson_kind,
            cost_estimate_cents=cost_estimate_cents,
            cost_actual_cents=cost_actual_cents,
            ended_at=end,
            review_model=review_model,
        )

    def record_job_run(
        self,
        user_id: str,
        job: dict[str, Any] | None,
        *,
        run_kind: str | None = None,
        outcome: str | None = None,
        error: str | None = None,
        is_clone: bool = False,
        clone_id: str = "",
        job_ref: str | None = None,
        cost_estimate_cents: int | None = None,
        cost_actual_cents: int | None = None,
        started_at: str | datetime | None = None,
        ended_at: str | datetime | None = None,
        now: str | datetime | None = None,
    ) -> dict[str, Any] | None:
        if not job:
            return None
        base_kind = kind_for_job(job.get("kind"))
        kind = "clone" if is_clone else normalize_kind(run_kind or base_kind)
        final_outcome, derived_error = outcome_for_job(job)
        if outcome:
            final_outcome = normalize_outcome(outcome)
        final_error = error if error is not None else derived_error
        steps = steps_from_job(job)
        estimate = cost_estimate_cents
        if estimate is None:
            estimate = estimate_for_job(kind, job, is_clone=is_clone)
        start = started_at or job.get("created_at") or now
        end = ended_at or now
        return self.record_run(
            user_id,
            kind,
            outcome=final_outcome,
            job_ref=job_ref or str(job.get("id") or ""),
            title=str(job.get("name") or job.get("customer") or kind_label(kind)),
            steps=steps,
            error=final_error,
            cost_estimate_cents=estimate,
            cost_actual_cents=cost_actual_cents,
            is_clone=is_clone,
            clone_id=clone_id,
            started_at=start,
            ended_at=end,
            lesson_kind=base_kind,
            now=now,
        )

    def record_blocked(
        self,
        user_id: str,
        *,
        kind: str,
        label: str,
        error: str,
        estimate_cents: int = 0,
        service: str = "",
        now: str | datetime | None = None,
    ) -> dict[str, Any] | None:
        mapped = normalize_kind(kind)
        title = sanitize(label or kind_label(mapped), TITLE_LIMIT)
        detail = sanitize(error or "The money guard did not allow this run.", ERROR_LIMIT)
        return self.record_run(
            user_id,
            mapped,
            outcome="blocked",
            job_ref=_one_line(service or mapped, JOB_REF_LIMIT),
            title=title,
            steps=[],
            error=detail,
            summary=detail,
            cost_estimate_cents=max(0, int(estimate_cents or 0)),
            now=now,
        )

    def list_runs(
        self,
        user_id: str,
        *,
        include_all: bool = False,
        limit: int = 50,
        offset: int = 0,
        kind: str | None = None,
        outcome: str | None = None,
    ) -> dict[str, Any]:
        clauses: list[str] = []
        params: list[Any] = []
        if not include_all:
            clauses.append("r.user_id = ?")
            params.append(user_id)
        if kind and str(kind).strip() and str(kind).strip().lower() != "all":
            clauses.append("r.kind = ?")
            params.append(normalize_kind(kind))
        if outcome and str(outcome).strip() and str(outcome).strip().lower() != "all":
            clauses.append("r.outcome = ?")
            params.append(normalize_outcome(outcome))
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sized = max(1, min(int(limit), 200))
        start = max(0, int(offset))
        with closing(connect(self.path)) as connection:
            total = int(
                connection.execute(
                    "SELECT COUNT(*) AS total FROM run_log r " + where,
                    tuple(params),
                ).fetchone()["total"]
            )
            rows = connection.execute(
                "SELECT r.*, COALESCE(u.name, u.email, r.user_id) AS account_label"
                " FROM run_log r LEFT JOIN users u ON u.id = r.user_id "
                + where
                + " ORDER BY r.started_at DESC, r.id DESC LIMIT ? OFFSET ?",
                tuple([*params, sized, start]),
            ).fetchall()
        items = [_run_row(row, include_steps=False) for row in rows]
        return {
            "items": items,
            "count": len(items),
            "total": total,
            "all": bool(include_all),
            "limit": sized,
            "offset": start,
        }

    def get_run(
        self,
        run_id: str,
        *,
        user_id: str | None = None,
        include_all: bool = False,
        include_steps: bool = True,
    ) -> dict[str, Any] | None:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT r.*, COALESCE(u.name, u.email, r.user_id) AS account_label"
                " FROM run_log r LEFT JOIN users u ON u.id = r.user_id"
                " WHERE r.id = ?",
                (str(run_id),),
            ).fetchone()
        if row is None:
            return None
        data = dict(row)
        if not include_all and user_id is not None and str(data.get("user_id")) != user_id:
            return None
        return _run_row(row, include_steps=include_steps)

    def stats(
        self,
        user_id: str,
        *,
        include_all: bool = False,
        days: int = 7,
        now: str | datetime | None = None,
    ) -> dict[str, Any]:
        requested = max(1, min(int(days or 7), 90))
        stamp = _stamp(now)
        try:
            anchor = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        except ValueError:
            anchor = datetime.now(timezone.utc)
        if anchor.tzinfo is None:
            anchor = anchor.replace(tzinfo=timezone.utc)

        def window(span: int) -> dict[str, Any]:
            cutoff = (anchor - timedelta(days=span - 1)).date().isoformat()
            clauses = ["substr(r.started_at, 1, 10) >= ?"]
            params: list[Any] = [cutoff]
            if not include_all:
                clauses.append("r.user_id = ?")
                params.append(user_id)
            where = " AND ".join(clauses)
            with closing(connect(self.path)) as connection:
                total_row = connection.execute(
                    "SELECT COUNT(*) AS total FROM run_log r WHERE " + where,
                    tuple(params),
                ).fetchone()
                kind_rows = connection.execute(
                    "SELECT r.kind AS kind, COUNT(*) AS total FROM run_log r"
                    " WHERE " + where + " GROUP BY r.kind ORDER BY total DESC, r.kind",
                    tuple(params),
                ).fetchall()
                outcome_rows = connection.execute(
                    "SELECT r.outcome AS outcome, COUNT(*) AS total FROM run_log r"
                    " WHERE " + where + " GROUP BY r.outcome ORDER BY total DESC, r.outcome",
                    tuple(params),
                ).fetchall()
            counts = {row["kind"]: int(row["total"]) for row in kind_rows}
            outcome_counts = {
                row["outcome"]: int(row["total"]) for row in outcome_rows
            }
            by_kind = [
                {"kind": key, "label": kind_label(key), "count": count}
                for key, count in counts.items()
            ]
            by_outcome = [
                {"outcome": key, "label": outcome_label(key), "count": count}
                for key, count in outcome_counts.items()
            ]
            return {
                "days": span,
                "since": cutoff,
                "total": int(total_row["total"]) if total_row is not None else 0,
                "by_kind": by_kind,
                "by_outcome": by_outcome,
                "counts_by_kind": counts,
                "counts_by_outcome": outcome_counts,
            }

        windows = {"7": window(7), "30": window(30)}
        top = windows.get(str(requested)) or window(requested)
        return {
            "generated_at": stamp,
            "days": requested,
            "since": top["since"],
            "total": top["total"],
            "by_kind": top["by_kind"],
            "by_outcome": top["by_outcome"],
            "counts_by_kind": top["counts_by_kind"],
            "counts_by_outcome": top["counts_by_outcome"],
            "windows": windows,
            "all": bool(include_all),
        }


def normalize_outcome(value: Any) -> str:
    key = _one_line(value, 30).lower()
    mapping = {
        "succeeded": "succeeded",
        "finished": "succeeded",
        "success": "succeeded",
        "ok": "succeeded",
        "failed": "failed",
        "error": "failed",
        "paused": "stopped",
        "killed": "stopped",
        "budget": "stopped",
        "stale": "stopped",
        "cancelled": "stopped",
        "canceled": "stopped",
        "stopped": "stopped",
        "blocked": "blocked",
        "running": "failed",
    }
    return mapping.get(key, "failed")


def _bound_steps(steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    bounded: list[dict[str, Any]] = []
    for index, step in enumerate(list(steps)[:STEP_COUNT_LIMIT]):
        if not isinstance(step, dict):
            continue
        bounded.append(
            {
                "index": int(step.get("index", index) if step.get("index") is not None else index),
                "key": _one_line(step.get("key"), 80),
                "title": sanitize(step.get("title"), STEP_TEXT_LIMIT),
                "status": _one_line(step.get("status") or "pending", 20),
                "summary": sanitize(step.get("summary"), STEP_TEXT_LIMIT),
                "error": sanitize(step.get("error"), STEP_TEXT_LIMIT),
            }
        )
    return bounded


__all__ = [
    "LESSON_CAP_PER_ACCOUNT",
    "LESSON_CAP_PER_KIND",
    "OUTCOMES",
    "RunLessonStore",
    "RunLogStore",
    "build_review",
    "estimate_for_job",
    "kind_for_job",
    "kind_label",
    "normalize_kind",
    "normalize_outcome",
    "outcome_for_job",
    "outcome_label",
    "sanitize",
    "steps_from_job",
]
