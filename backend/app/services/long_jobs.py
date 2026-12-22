"""Durable long jobs with small, step-level saved results.

A long job survives a closed tab, a sleeping phone or a backend restart. Each
step writes only a short result and summary as soon as it finishes. The job
engine runs in a background daemon thread only when a job starts or resumes;
there is no polling loop. A running job that is no longer active in this
process is marked paused so the next open shows where it stopped.
"""

from __future__ import annotations

import json
import threading
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

from app.db import connect, initialize

KINDS: dict[str, dict[str, str]] = {
    "site_build": {"scope": "builder", "label": "Site build"},
    "clone_3d": {"scope": "builder", "label": "3D build"},
    "research_sweep": {"scope": "researcher", "label": "Research sweep"},
    "contact_sweep": {"scope": "researcher", "label": "Contact sweep"},
    "outreach_batch": {"scope": "researcher", "label": "Outreach batch"},
}
STATUSES = ("running", "paused", "finished", "failed")
_ACTIVE: set[str] = set()
_ACTIVE_LOCK = threading.Lock()
_THREADS: dict[str, threading.Thread] = {}
_THREADS_LOCK = threading.Lock()
_RESULT_TEXT_LIMIT = 400
_RESULT_TOTAL_LIMIT = 1600
_SUMMARY_LIMIT = 180
_ERROR_LIMIT = 300
_HTML_MARKERS = ("<!doctype html", "<html", "<head", "<body", "<script", "<style")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def kind_scope(kind: str) -> str:
    return KINDS.get(kind, {}).get("scope", "researcher")


def kind_label(kind: str) -> str:
    return KINDS.get(kind, {}).get("label", kind.replace("_", " ").title())


def _clean_text(value: Any, limit: int) -> str:
    text = " ".join(str(value or "").split())
    return text[:limit]


def plain_error(cause: Any) -> str:
    if isinstance(cause, BaseException):
        text = str(cause).strip() or cause.__class__.__name__
    else:
        text = str(cause or "").strip() or "The step did not finish."
    text = " ".join(text.split())
    return text[:_ERROR_LIMIT]


def _small_result(value: Any, *, depth: int = 0) -> Any:
    """Keep a step result small and plain; never keep page HTML or a full reply."""
    if depth > 3:
        return ""
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        text = value.strip()
        if any(marker in text.lower() for marker in _HTML_MARKERS):
            return f"[page output omitted: {len(text)} chars]"
        if len(text) > _RESULT_TEXT_LIMIT:
            return text[:_RESULT_TEXT_LIMIT] + "…"
        return text
    if isinstance(value, dict):
        cleaned: dict[str, Any] = {}
        for key, item in list(value.items())[:20]:
            name = str(key)
            lowered = name.lower()
            if any(word in lowered for word in ("html", "reply", "prompt")):
                continue
            cleaned[name] = _small_result(item, depth=depth + 1)
        return cleaned
    if isinstance(value, (list, tuple)):
        return [_small_result(item, depth=depth + 1) for item in list(value)[:20]]
    return _small_result(str(value), depth=depth + 1)


def _encode_result(value: Any) -> str:
    cleaned = _small_result(value)
    text = json.dumps(cleaned, ensure_ascii=False)
    if len(text) > _RESULT_TOTAL_LIMIT:
        # A result that is still too large becomes just a short plain note.
        if isinstance(cleaned, dict):
            pairs = [f"{k}: {v}" for k, v in list(cleaned.items())[:6]]
            text = " ".join(pairs)
        else:
            text = str(cleaned)
        text = text[:_RESULT_TOTAL_LIMIT]
    return text


def _decode_result(text: Any) -> Any:
    raw = str(text or "").strip()
    if not raw:
        return None
    try:
        return json.loads(raw)
    except ValueError:
        return raw


def _clean_summary(value: Any) -> str:
    text = _clean_text(value, _SUMMARY_LIMIT)
    if any(marker in text.lower() for marker in _HTML_MARKERS):
        return "Step finished."
    return text or "Step finished."


def mark_active(job_id: str) -> None:
    with _ACTIVE_LOCK:
        _ACTIVE.add(job_id)


def unmark_active(job_id: str) -> None:
    with _ACTIVE_LOCK:
        _ACTIVE.discard(job_id)


def active_job_ids() -> set[str]:
    with _ACTIVE_LOCK:
        return set(_ACTIVE)


class LongJobStore:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        initialize(self.path)

    # ------------------------------------------------------------- lifecycle
    def create_job(
        self,
        user_id: str,
        kind: str,
        name: str,
        *,
        prompt: str = "",
        customer: str = "",
        steps: list[dict[str, Any]],
        meta: dict[str, Any] | None = None,
        status: str = "running",
    ) -> dict[str, Any]:
        if kind not in KINDS:
            raise ValueError("Choose a supported job kind.")
        timestamp = _now()
        job_id = uuid4().hex
        cleaned_steps = [step for step in steps if isinstance(step, dict)]
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO long_jobs"
                " (id, user_id, kind, scope, name, prompt, customer, status,"
                " stop_requested, total_steps, error, meta_json, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?, '', ?, ?, ?)",
                (
                    job_id,
                    user_id,
                    kind,
                    kind_scope(kind),
                    _clean_text(name, 140) or kind_label(kind),
                    str(prompt or "")[:4000],
                    _clean_text(customer, 140),
                    status if status in STATUSES else "running",
                    len(cleaned_steps),
                    json.dumps(meta or {}, ensure_ascii=False)[:4000],
                    timestamp,
                    timestamp,
                ),
            )
            for index, step in enumerate(cleaned_steps):
                connection.execute(
                    "INSERT INTO long_job_steps"
                    " (job_id, user_id, step_index, step_key, title, dedupe_key,"
                    " status, result, summary, error, attempts, created_at, updated_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, 'pending', '', '', '', 0, ?, ?)",
                    (
                        job_id,
                        user_id,
                        index,
                        _clean_text(step.get("key") or f"step_{index}", 80),
                        _clean_text(step.get("title") or f"Step {index + 1}", 120),
                        _clean_text(step.get("dedupe_key") or "", 254).lower(),
                        timestamp,
                        timestamp,
                    ),
                )
            connection.commit()
        job = self.get_job(job_id, user_id)
        if job is None:  # pragma: no cover - the insert just succeeded
            raise RuntimeError("The job could not be read after saving.")
        return job

    def recover_stalled(self, active_ids: set[str] | None = None) -> None:
        active = active_ids if active_ids is not None else active_job_ids()
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT id FROM long_jobs WHERE status = 'running'"
            ).fetchall()
            for row in rows:
                job_id = str(row["id"])
                if job_id in active:
                    continue
                connection.execute(
                    "UPDATE long_jobs SET status = 'paused', updated_at = ?"
                    " WHERE id = ? AND status = 'running'",
                    (_now(), job_id),
                )
            connection.commit()

    def get_job(
        self,
        job_id: str,
        user_id: str | None = None,
        *,
        include_all: bool = False,
    ) -> dict[str, Any] | None:
        with closing(connect(self.path)) as connection:
            if user_id is not None and not include_all:
                row = connection.execute(
                    "SELECT * FROM long_jobs WHERE id = ? AND user_id = ?",
                    (job_id, user_id),
                ).fetchone()
            else:
                row = connection.execute(
                    "SELECT * FROM long_jobs WHERE id = ?", (job_id,)
                ).fetchone()
            if row is None:
                return None
            steps = connection.execute(
                "SELECT * FROM long_job_steps WHERE job_id = ? ORDER BY step_index ASC",
                (job_id,),
            ).fetchall()
        return self._serialize(dict(row), [dict(step) for step in steps])

    def _owned(
        self, connection: Any, job_id: str, user_id: str, *, include_all: bool = False
    ) -> Any:
        if include_all:
            return connection.execute(
                "SELECT * FROM long_jobs WHERE id = ?", (job_id,)
            ).fetchone()
        return connection.execute(
            "SELECT * FROM long_jobs WHERE id = ? AND user_id = ?", (job_id, user_id)
        ).fetchone()

    def list_jobs(
        self,
        user_id: str,
        *,
        scope: str | None = None,
        include_all: bool = False,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if not include_all:
            clauses.append("user_id = ?")
            params.append(user_id)
        if scope:
            clauses.append("scope = ?")
            params.append(scope)
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT * FROM long_jobs" + where + " ORDER BY updated_at DESC, created_at DESC",
                tuple(params),
            ).fetchall()
            jobs: list[dict[str, Any]] = []
            for row in rows:
                steps = connection.execute(
                    "SELECT * FROM long_job_steps WHERE job_id = ? ORDER BY step_index ASC",
                    (str(row["id"]),),
                ).fetchall()
                jobs.append(self._serialize(dict(row), [dict(step) for step in steps]))
        return jobs

    def count_jobs(self, user_id: str, *, include_all: bool = False, scope: str | None = None) -> int:
        clauses: list[str] = []
        params: list[Any] = []
        if not include_all:
            clauses.append("user_id = ?")
            params.append(user_id)
        if scope:
            clauses.append("scope = ?")
            params.append(scope)
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT COUNT(*) AS total FROM long_jobs" + where, tuple(params)
            ).fetchone()
        return int(row["total"] or 0) if row is not None else 0

    def _serialize(self, row: dict[str, Any], steps: list[dict[str, Any]]) -> dict[str, Any]:
        try:
            meta = json.loads(str(row.get("meta_json") or "{}"))
        except ValueError:
            meta = {}
        total = len(steps) or int(row.get("total_steps") or 0)
        done = sum(1 for step in steps if step.get("status") == "done")
        failed = next((step for step in steps if step.get("status") == "failed"), None)
        status = str(row.get("status") or "paused")
        if status not in STATUSES:
            status = "paused"
        if status == "paused":
            progress = f"Paused after step {done} of {total}"
        elif status == "finished":
            progress = f"Finished {done} of {total}"
        elif status == "failed":
            try:
                number = int(failed["step_index"]) + 1 if failed else min(done + 1, total)
            except (TypeError, ValueError):
                number = done + 1
            progress = f"Failed at step {number} of {total}"
        else:
            progress = f"Running step {min(done + 1, total) if total else 0} of {total}"
        public_steps = []
        for step in steps:
            public_steps.append(
                {
                    "index": int(step.get("step_index") or 0),
                    "key": str(step.get("step_key") or ""),
                    "title": str(step.get("title") or ""),
                    "status": str(step.get("status") or "pending"),
                    "result": _decode_result(step.get("result")),
                    "summary": str(step.get("summary") or ""),
                    "error": str(step.get("error") or ""),
                    "attempts": int(step.get("attempts") or 0),
                    "started_at": step.get("started_at"),
                    "finished_at": step.get("finished_at"),
                }
            )
        kind = str(row.get("kind") or "")
        return {
            "id": str(row.get("id") or ""),
            "user_id": str(row.get("user_id") or ""),
            "kind": kind,
            "kind_label": kind_label(kind),
            "scope": str(row.get("scope") or kind_scope(kind)),
            "name": str(row.get("name") or ""),
            "prompt": str(row.get("prompt") or ""),
            "customer": str(row.get("customer") or ""),
            "status": status,
            "state_label": status.capitalize(),
            "progress_label": progress,
            "steps_done": done,
            "total_steps": total,
            "failed_step": (
                int(failed["step_index"]) if failed is not None else None
            ),
            "error": str(row.get("error") or ""),
            "stop_requested": bool(row.get("stop_requested")),
            "meta": meta if isinstance(meta, dict) else {},
            "steps": public_steps,
            "created_at": row.get("created_at"),
            "updated_at": row.get("updated_at"),
            "finished_at": row.get("finished_at"),
        }

    def update_meta(self, job_id: str, user_id: str, changes: dict[str, Any]) -> None:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT meta_json FROM long_jobs WHERE id = ? AND user_id = ?",
                (job_id, user_id),
            ).fetchone()
            if row is None:
                return
            try:
                meta = json.loads(str(row["meta_json"] or "{}"))
            except ValueError:
                meta = {}
            if not isinstance(meta, dict):
                meta = {}
            meta.update(changes)
            connection.execute(
                "UPDATE long_jobs SET meta_json = ?, updated_at = ?"
                " WHERE id = ? AND user_id = ?",
                (
                    json.dumps(meta, ensure_ascii=False)[:4000],
                    _now(),
                    job_id,
                    user_id,
                ),
            )
            connection.commit()

    def set_artifact(self, job_id: str, user_id: str, key: str, value: str) -> None:
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO long_job_artifacts (job_id, user_id, artifact_key, value, updated_at)"
                " VALUES (?, ?, ?, ?, ?)"
                " ON CONFLICT(job_id, artifact_key) DO UPDATE SET"
                " value = excluded.value, updated_at = excluded.updated_at",
                (job_id, user_id, key[:80], value, _now()),
            )
            connection.commit()

    def get_artifact(self, job_id: str, user_id: str, key: str) -> str:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT value FROM long_job_artifacts"
                " WHERE job_id = ? AND user_id = ? AND artifact_key = ?",
                (job_id, user_id, key[:80]),
            ).fetchone()
        return str(row["value"]) if row is not None else ""

    def delete_artifact(self, job_id: str, user_id: str, key: str) -> None:
        with closing(connect(self.path)) as connection:
            connection.execute(
                "DELETE FROM long_job_artifacts"
                " WHERE job_id = ? AND user_id = ? AND artifact_key = ?",
                (job_id, user_id, key[:80]),
            )
            connection.commit()

    # ----------------------------------------------------------------- steps
    def mark_step_done(
        self,
        job_id: str,
        user_id: str,
        *,
        index: int | None = None,
        key: str | None = None,
        result: Any = None,
        summary: str = "",
        dedupe_key: str | None = None,
    ) -> None:
        timestamp = _now()
        with closing(connect(self.path)) as connection:
            if index is not None:
                step = connection.execute(
                    "SELECT * FROM long_job_steps WHERE job_id = ? AND user_id = ?"
                    " AND step_index = ?",
                    (job_id, user_id, int(index)),
                ).fetchone()
            elif key is not None:
                step = connection.execute(
                    "SELECT * FROM long_job_steps WHERE job_id = ? AND user_id = ?"
                    " AND step_key = ? ORDER BY step_index ASC LIMIT 1",
                    (job_id, user_id, key),
                ).fetchone()
            else:
                step = connection.execute(
                    "SELECT * FROM long_job_steps WHERE job_id = ? AND user_id = ?"
                    " AND status != 'done' ORDER BY step_index ASC LIMIT 1",
                    (job_id, user_id),
                ).fetchone()
            if step is None:
                return
            step_id = int(step["id"])
            changes = [
                "status = 'done'",
                "result = ?",
                "summary = ?",
                "error = ''",
                "attempts = attempts + 1",
                "finished_at = ?",
                "updated_at = ?",
            ]
            values: list[Any] = [
                _encode_result(result),
                _clean_summary(summary),
                timestamp,
                timestamp,
            ]
            if dedupe_key is not None:
                changes.append("dedupe_key = ?")
                values.append(_clean_text(dedupe_key, 254).lower())
            values.extend([step_id, job_id, user_id])
            connection.execute(
                f"UPDATE long_job_steps SET {', '.join(changes)}"
                " WHERE id = ? AND job_id = ? AND user_id = ?",
                tuple(values),
            )
            connection.execute(
                "UPDATE long_jobs SET updated_at = ? WHERE id = ? AND user_id = ?",
                (timestamp, job_id, user_id),
            )
            connection.commit()

    def mark_step_started(
        self, job_id: str, user_id: str, step_id: int
    ) -> None:
        timestamp = _now()
        with closing(connect(self.path)) as connection:
            connection.execute(
                "UPDATE long_job_steps SET started_at = ?, updated_at = ?"
                " WHERE id = ? AND job_id = ? AND user_id = ?",
                (timestamp, timestamp, step_id, job_id, user_id),
            )
            connection.commit()

    def mark_step_failed(
        self,
        job_id: str,
        user_id: str,
        *,
        index: int | None = None,
        key: str | None = None,
        error: str,
    ) -> None:
        timestamp = _now()
        plain = plain_error(error)
        with closing(connect(self.path)) as connection:
            if index is not None:
                step = connection.execute(
                    "SELECT * FROM long_job_steps WHERE job_id = ? AND user_id = ?"
                    " AND step_index = ?",
                    (job_id, user_id, int(index)),
                ).fetchone()
            elif key is not None:
                step = connection.execute(
                    "SELECT * FROM long_job_steps WHERE job_id = ? AND user_id = ?"
                    " AND step_key = ? ORDER BY step_index ASC LIMIT 1",
                    (job_id, user_id, key),
                ).fetchone()
            else:
                step = connection.execute(
                    "SELECT * FROM long_job_steps WHERE job_id = ? AND user_id = ?"
                    " AND status != 'done' ORDER BY step_index ASC LIMIT 1",
                    (job_id, user_id),
                ).fetchone()
            if step is None:
                return
            connection.execute(
                "UPDATE long_job_steps SET status = 'failed', error = ?,"
                " attempts = attempts + 1, finished_at = ?, updated_at = ?"
                " WHERE id = ? AND job_id = ? AND user_id = ?",
                (plain, timestamp, timestamp, int(step["id"]), job_id, user_id),
            )
            connection.execute(
                "UPDATE long_jobs SET status = 'failed', error = ?, updated_at = ?"
                " WHERE id = ? AND user_id = ?",
                (plain, timestamp, job_id, user_id),
            )
            connection.commit()

    def finish_job(self, job_id: str, user_id: str) -> None:
        timestamp = _now()
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT status FROM long_jobs WHERE id = ? AND user_id = ?",
                (job_id, user_id),
            ).fetchone()
            if row is None or str(row["status"]) == "paused":
                return
            pending = connection.execute(
                "SELECT COUNT(*) AS total FROM long_job_steps"
                " WHERE job_id = ? AND user_id = ? AND status != 'done'",
                (job_id, user_id),
            ).fetchone()
            if pending is not None and int(pending["total"] or 0) > 0:
                return
            connection.execute(
                "UPDATE long_jobs SET status = 'finished', stop_requested = 0,"
                " error = '', finished_at = ?, updated_at = ?"
                " WHERE id = ? AND user_id = ?",
                (timestamp, timestamp, job_id, user_id),
            )
            connection.commit()

    def pause_job(self, job_id: str, user_id: str) -> None:
        timestamp = _now()
        with closing(connect(self.path)) as connection:
            connection.execute(
                "UPDATE long_jobs SET status = 'paused', stop_requested = 0,"
                " updated_at = ? WHERE id = ? AND user_id = ? AND status != 'finished'",
                (timestamp, job_id, user_id),
            )
            connection.commit()

    def request_stop(self, job_id: str, user_id: str, *, include_all: bool = False) -> dict[str, Any] | None:
        timestamp = _now()
        with closing(connect(self.path)) as connection:
            row = self._owned(connection, job_id, user_id, include_all=include_all)
            if row is None:
                return None
            if str(row["status"]) == "finished":
                return self._job_from_connection(connection, job_id)
            connection.execute(
                "UPDATE long_jobs SET status = 'paused', stop_requested = 1, updated_at = ?"
                " WHERE id = ?",
                (timestamp, job_id),
            )
            connection.commit()
            return self._job_from_connection(connection, job_id)

    def resume_job(self, job_id: str, user_id: str, *, include_all: bool = False) -> dict[str, Any] | None:
        timestamp = _now()
        with closing(connect(self.path)) as connection:
            row = self._owned(connection, job_id, user_id, include_all=include_all)
            if row is None:
                return None
            if str(row["status"]) == "finished":
                return self._job_from_connection(connection, job_id)
            owner_id = str(row["user_id"])
            # A failed step is retried as part of a resume, on its own first.
            connection.execute(
                "UPDATE long_job_steps SET status = 'pending', error = '', updated_at = ?"
                " WHERE job_id = ? AND user_id = ? AND status = 'failed'",
                (timestamp, job_id, owner_id),
            )
            connection.execute(
                "UPDATE long_jobs SET status = 'running', stop_requested = 0, error = '',"
                " updated_at = ? WHERE id = ?",
                (timestamp, job_id),
            )
            connection.commit()
            return self._job_from_connection(connection, job_id)

    def retry_step(
        self,
        job_id: str,
        user_id: str,
        step_index: int,
        *,
        include_all: bool = False,
    ) -> dict[str, Any] | None:
        timestamp = _now()
        with closing(connect(self.path)) as connection:
            row = self._owned(connection, job_id, user_id, include_all=include_all)
            if row is None:
                return None
            owner_id = str(row["user_id"])
            step = connection.execute(
                "SELECT * FROM long_job_steps WHERE job_id = ? AND user_id = ? AND step_index = ?",
                (job_id, owner_id, int(step_index)),
            ).fetchone()
            if step is None:
                raise LookupError("That step is not part of this job.")
            if str(step["status"]) != "failed":
                raise ValueError("Only a failed step can be retried on its own.")
            connection.execute(
                "UPDATE long_job_steps SET status = 'pending', error = '', updated_at = ?"
                " WHERE id = ?",
                (timestamp, int(step["id"])),
            )
            connection.execute(
                "UPDATE long_jobs SET status = 'running', stop_requested = 0, error = '',"
                " updated_at = ? WHERE id = ?",
                (timestamp, job_id),
            )
            connection.commit()
            return self._job_from_connection(connection, job_id)

    def _job_from_connection(self, connection: Any, job_id: str) -> dict[str, Any] | None:
        row = connection.execute(
            "SELECT * FROM long_jobs WHERE id = ?", (job_id,)
        ).fetchone()
        if row is None:
            return None
        steps = connection.execute(
            "SELECT * FROM long_job_steps WHERE job_id = ? ORDER BY step_index ASC",
            (job_id,),
        ).fetchall()
        return self._serialize(dict(row), [dict(step) for step in steps])

    def delete_job(self, job_id: str, user_id: str, *, include_all: bool = False) -> bool:
        with closing(connect(self.path)) as connection:
            row = self._owned(connection, job_id, user_id, include_all=include_all)
            if row is None:
                return False
            connection.execute("DELETE FROM long_job_steps WHERE job_id = ?", (job_id,))
            connection.execute(
                "DELETE FROM long_job_artifacts WHERE job_id = ?", (job_id,)
            )
            connection.execute("DELETE FROM long_jobs WHERE id = ?", (job_id,))
            connection.commit()
        return True

    def job_has_sent(self, job_id: str, dedupe_key: str) -> bool:
        """Check the job record before an outreach step sends again."""
        cleaned = _clean_text(dedupe_key, 254).lower()
        if not cleaned:
            return False
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT 1 FROM long_job_steps"
                " WHERE job_id = ? AND status = 'done' AND dedupe_key = ?"
                " LIMIT 1",
                (job_id, cleaned),
            ).fetchone()
        return row is not None

    def job_has_sent_different_step(
        self, job_id: str, step_id: int, dedupe_key: str
    ) -> bool:
        cleaned = _clean_text(dedupe_key, 254).lower()
        if not cleaned:
            return False
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT 1 FROM long_job_steps"
                " WHERE job_id = ? AND status = 'done' AND dedupe_key = ? AND id != ?"
                " LIMIT 1",
                (job_id, cleaned, int(step_id)),
            ).fetchone()
        return row is not None


# --------------------------------------------------------------- job engine
def _step_row(store: LongJobStore, job_id: str, user_id: str, step_index: int) -> dict[str, Any] | None:
    with closing(connect(store.path)) as connection:
        row = connection.execute(
            "SELECT * FROM long_job_steps WHERE job_id = ? AND user_id = ? AND step_index = ?",
            (job_id, user_id, int(step_index)),
        ).fetchone()
    return dict(row) if row is not None else None


def _normalize_outcome(outcome: Any) -> tuple[Any, str]:
    if isinstance(outcome, dict) and ("result" in outcome or "summary" in outcome):
        return outcome.get("result"), str(outcome.get("summary") or "")
    return outcome, ""


def run_job(
    job_id: str,
    user_id: str,
    handlers: dict[str, Callable[[dict[str, Any], dict[str, Any]], Any]],
    *,
    database_path: str | Path,
    track_active: bool = True,
) -> dict[str, Any] | None:
    """Run unfinished steps in order. Finished steps are never repeated."""
    store = LongJobStore(database_path)
    if track_active:
        mark_active(job_id)
    try:
        while True:
            job = store.get_job(job_id, user_id)
            if job is None or job["status"] != "running":
                return job
            if job.get("stop_requested"):
                store.pause_job(job_id, user_id)
                return store.get_job(job_id, user_id)
            next_step = next(
                (step for step in job["steps"] if step["status"] != "done"), None
            )
            if next_step is None:
                store.finish_job(job_id, user_id)
                return store.get_job(job_id, user_id)
            index = int(next_step["index"])
            row = _step_row(store, job_id, user_id, index)
            if row is None:
                continue
            store.mark_step_started(job_id, user_id, int(row["id"]))
            key = str(next_step["key"] or "")
            handler = handlers.get(key) or handlers.get("*") or handlers.get(f"step_{index}")
            if handler is None:
                store.mark_step_failed(
                    job_id,
                    user_id,
                    index=index,
                    error="No worker is available for this step.",
                )
                return store.get_job(job_id, user_id)
            try:
                outcome = handler(job, next_step)
            except Exception as exc:  # noqa: BLE001 - keep the plain reason
                store.mark_step_failed(
                    job_id, user_id, index=index, error=plain_error(exc)
                )
                return store.get_job(job_id, user_id)
            result, summary = _normalize_outcome(outcome)
            dedupe_key = None
            if isinstance(result, dict) and result.get("sent"):
                dedupe_key = str(result.get("recipient") or "")
            store.mark_step_done(
                job_id,
                user_id,
                index=index,
                result=result,
                summary=summary,
                dedupe_key=dedupe_key or None,
            )
            # Stop after a step that just finished, never in the middle of one.
            after = store.get_job(job_id, user_id)
            if after is not None and after["status"] != "running":
                store.pause_job(job_id, user_id)
                return store.get_job(job_id, user_id)
    finally:
        if track_active:
            unmark_active(job_id)


def start_job_thread(
    job_id: str,
    user_id: str,
    handlers_factory: Callable[[], dict[str, Callable[[dict[str, Any], dict[str, Any]], Any]]],
    *,
    database_path: str | Path,
) -> threading.Thread:
    """Start one background stepping thread per job. No polling loop."""
    with _THREADS_LOCK:
        existing = _THREADS.get(job_id)
        if existing is not None and existing.is_alive():
            return existing

        def run() -> None:
            store = LongJobStore(database_path)
            try:
                handlers = handlers_factory()
                run_job(
                    job_id,
                    user_id,
                    handlers,
                    database_path=database_path,
                    track_active=True,
                )
            except Exception as exc:  # noqa: BLE001 - a background failure must not crash the server
                import logging

                logging.getLogger("nexuscore.long_jobs").exception(
                    "Long job %s failed in the background.", job_id
                )
                try:
                    job = store.get_job(job_id, user_id)
                    if job and job["status"] == "running":
                        store.pause_job(job_id, user_id)
                except Exception:  # noqa: BLE001
                    pass
            finally:
                with _THREADS_LOCK:
                    if _THREADS.get(job_id) is threading.current_thread():
                        _THREADS.pop(job_id, None)

        thread = threading.Thread(
            target=run,
            daemon=True,
            name=f"nexus-job-{job_id[:8]}",
        )
        _THREADS[job_id] = thread
        thread.start()
        return thread


def has_active_thread(job_id: str) -> bool:
    with _THREADS_LOCK:
        thread = _THREADS.get(job_id)
        return bool(thread is not None and thread.is_alive())


__all__ = [
    "KINDS",
    "LongJobStore",
    "active_job_ids",
    "has_active_thread",
    "kind_label",
    "kind_scope",
    "mark_active",
    "plain_error",
    "run_job",
    "start_job_thread",
    "unmark_active",
]
