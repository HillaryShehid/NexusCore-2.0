"""Durable long jobs with small, step-level saved results.

A long job survives a closed tab, a sleeping phone or a backend restart. Each
step writes only a short result and summary as soon as it finishes. A small
worker loop claims ready jobs with a status and a lease, renews the lease while
a step runs, and puts a stale lease back to paused after a timeout. One job
runs at a time for each account. A step that fails for a temporary reason is
retried with backoff; a real failure pauses the job with a plain reason.
"""

from __future__ import annotations

import json
import logging
import threading
from contextlib import closing
from datetime import datetime, timedelta, timezone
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
    "hosted_action": {"scope": "builder", "label": "Browser action"},
}
STATUSES = ("running", "paused", "finished", "failed", "awaiting_owner")
LEASE_SECONDS = 90.0
INLINE_LEASE_SECONDS = 600.0
MAX_TEMPORARY_ATTEMPTS = 3
RETRY_BASE_SECONDS = 5.0
RETRY_MAX_SECONDS = 60.0
BACKGROUND_SETTING_PREFIX = "long_jobs_background:"
ACTIVE_JOB_MESSAGE = "The worker stopped. Saved steps are kept. It will continue from the last step."
RESTART_JOB_MESSAGE = "The server restarted. Saved steps are kept."
TEMP_BUSY_MESSAGE = "Another job is already running for this account."
_ACTIVE: set[str] = set()
_ACTIVE_LOCK = threading.Lock()
_THREADS: dict[str, threading.Thread] = {}
_THREADS_LOCK = threading.Lock()
_RESULT_TEXT_LIMIT = 400
_RESULT_TOTAL_LIMIT = 1600
_SUMMARY_LIMIT = 180
_ERROR_LIMIT = 300
_HTML_MARKERS = ("<!doctype html", "<html", "<head", "<body", "<script", "<style")
_TEMP_ERROR_PHRASES = (
    "timed out",
    "timeout",
    "try again",
    "temporarily",
    "temporary",
    "rate limit",
    "too many requests",
    "overloaded",
    "unavailable",
    "connection",
    "network",
    "fetch failed",
    "cold start",
    "waking up",
    "econn",
    "stream closed",
    "stream error",
    "stream disconnected",
    " 429",
    " 502",
    " 503",
    " 504",
)
_REAL_ERROR_PHRASES = (
    "not configured",
    "missing",
    "invalid",
    "no worker",
    "not available",
    "not supported",
    "not part",
    "unauthorized",
    "forbidden",
    "permission",
    "delete this job",
    "already emailed",
)


class TemporaryStepError(RuntimeError):
    """A failure a later retry can recover from, such as a timeout."""


class StepPausedError(RuntimeError):
    """Stop the job as Paused without failing its next step, such as a budget stop."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="seconds")


def _parse_time(value: Any) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _time_plus(seconds: float, now: str | datetime | None = None) -> str:
    if isinstance(now, datetime):
        base = now.astimezone(timezone.utc)
    else:
        base = _parse_time(now) or datetime.now(timezone.utc)
    return _iso(base + timedelta(seconds=max(0.0, float(seconds))))


def is_temporary_error(cause: Any) -> bool:
    """True only for a short outage, timeout or busy answer worth retrying."""
    if isinstance(cause, TemporaryStepError):
        return True
    if isinstance(cause, (TimeoutError, ConnectionError)):
        return True
    if bool(getattr(cause, "transient", False)):
        return True
    text = " " + plain_error(cause).lower() + " "
    if any(phrase in text for phrase in _REAL_ERROR_PHRASES):
        return False
    return any(phrase in text for phrase in _TEMP_ERROR_PHRASES)


def retry_delay_seconds(
    attempt: int,
    *,
    base: float = RETRY_BASE_SECONDS,
    cap: float = RETRY_MAX_SECONDS,
) -> float:
    """Back off after a temporary failure: base, base*2, base*4, up to cap."""
    power = max(0, int(attempt) - 1)
    return min(max(0.0, float(cap)), max(0.0, float(base)) * (2 ** power))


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
        # awaiting_owner is stored as a paused row with an awaiting_kind tag so
        # older databases keep their status CHECK constraint.
        db_status = "paused" if status == "awaiting_owner" else (
            status if status in STATUSES else "running"
        )
        awaiting_kind = "owner" if status == "awaiting_owner" else ""
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO long_jobs"
                " (id, user_id, kind, scope, name, prompt, customer, status,"
                " stop_requested, awaiting_kind, total_steps, error, meta_json,"
                " created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, '', ?, ?, ?)",
                (
                    job_id,
                    user_id,
                    kind,
                    kind_scope(kind),
                    _clean_text(name, 140) or kind_label(kind),
                    str(prompt or "")[:4000],
                    _clean_text(customer, 140),
                    db_status,
                    awaiting_kind,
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

    # ------------------------------------------------------------ settings
    def background_enabled(self, user_id: str) -> bool:
        """Per-account switch. Default is on."""
        name = f"{BACKGROUND_SETTING_PREFIX}{user_id}"
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT value FROM app_settings WHERE name = ?", (name,)
            ).fetchone()
        if row is None:
            return True
        return str(row["value"]).strip().lower() in {"1", "true", "on", "yes"}

    def set_background_enabled(self, user_id: str, enabled: bool) -> bool:
        name = f"{BACKGROUND_SETTING_PREFIX}{user_id}"
        timestamp = _now()
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO app_settings (name, value, updated_at)"
                " VALUES (?, ?, ?)"
                " ON CONFLICT(name) DO UPDATE SET"
                " value = excluded.value, updated_at = excluded.updated_at",
                (name, "1" if enabled else "0", timestamp),
            )
            connection.commit()
        return enabled

    # ------------------------------------------------------- leases and claims
    def recover_stalled(
        self,
        active_ids: set[str] | None = None,
        *,
        now: str | datetime | None = None,
    ) -> int:
        """Put a running job with an expired lease back to paused.

        A queued job (no worker yet) is not touched here. Only a worker that
        held a lease and stopped renewing it becomes paused. A paused job with
        a retry time can be claimed again by the next worker pass.
        """
        active = active_ids if active_ids is not None else active_job_ids()
        timestamp = _iso(now) if isinstance(now, datetime) else (now or _now())
        recovered = 0
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT id, error FROM long_jobs WHERE status = 'running'"
                " AND worker_id != '' AND (lease_expires_at IS NULL OR lease_expires_at < ?)",
                (timestamp,),
            ).fetchall()
            for row in rows:
                job_id = str(row["id"])
                if job_id in active:
                    continue
                current_error = str(row["error"] or "").strip()
                reason = current_error or ACTIVE_JOB_MESSAGE
                cursor = connection.execute(
                    "UPDATE long_jobs SET status = 'paused', worker_id = '',"
                    " lease_token = '', lease_expires_at = NULL, next_attempt_at = ?,"
                    " error = ?, updated_at = ?"
                    " WHERE id = ? AND status = 'running' AND worker_id != ''"
                    " AND (lease_expires_at IS NULL OR lease_expires_at < ?)",
                    (timestamp, reason, timestamp, job_id, timestamp),
                )
                if getattr(cursor, "rowcount", 1) != 0:
                    recovered += 1
            connection.commit()
        return recovered

    def recover_on_startup(self, *, now: str | datetime | None = None) -> int:
        """Bring every job that was running before a restart back as paused.

        Saved steps stay. A job that was not stopped can be picked up again by
        the worker from its next unfinished step.
        """
        timestamp = _iso(now) if isinstance(now, datetime) else (now or _now())
        recovered = 0
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT id, error, stop_requested FROM long_jobs WHERE status = 'running'"
            ).fetchall()
            for row in rows:
                job_id = str(row["id"])
                stopped = bool(row["stop_requested"])
                current_error = str(row["error"] or "").strip()
                reason = current_error or RESTART_JOB_MESSAGE
                cursor = connection.execute(
                    "UPDATE long_jobs SET status = 'paused', worker_id = '',"
                    " lease_token = '', lease_expires_at = NULL,"
                    " next_attempt_at = ?, error = ?, updated_at = ?"
                    " WHERE id = ? AND status = 'running'",
                    (
                        None if stopped else timestamp,
                        reason,
                        timestamp,
                        job_id,
                    ),
                )
                if getattr(cursor, "rowcount", 1) != 0:
                    recovered += 1
            connection.commit()
        return recovered

    def _claim_update(
        self,
        job_id: str,
        *,
        worker_id: str,
        lease_seconds: float,
        now: str | datetime | None,
        only_ready: bool,
    ) -> tuple[str, str] | None:
        timestamp = _iso(now) if isinstance(now, datetime) else (now or _now())
        expiry = _time_plus(lease_seconds, now)
        token = uuid4().hex
        ready_clause = (
            " AND ((status = 'running' AND (next_attempt_at IS NULL OR next_attempt_at = ''"
            " OR next_attempt_at <= ?)) OR (status = 'paused' AND next_attempt_at IS NOT NULL"
            " AND next_attempt_at != '' AND next_attempt_at <= ?))"
        )
        params: list[Any] = [worker_id, token, expiry, timestamp, job_id, timestamp]
        sql = (
            "UPDATE long_jobs SET status = 'running', awaiting_kind = '',"
            " worker_id = ?, lease_token = ?, lease_expires_at = ?,"
            " next_attempt_at = NULL, error = '', updated_at = ?"
            " WHERE id = ? AND stop_requested = 0 AND awaiting_kind = ''"
            " AND (worker_id IS NULL OR worker_id = '' OR lease_expires_at IS NULL"
            " OR lease_expires_at < ?)"
        )
        if only_ready:
            sql += ready_clause
            params.extend([timestamp, timestamp])
        else:
            sql += " AND status = 'running'"
        sql += (
            " AND NOT EXISTS (SELECT 1 FROM long_jobs other"
            " WHERE other.user_id = long_jobs.user_id AND other.id != long_jobs.id"
            " AND other.status = 'running' AND other.worker_id != ''"
            " AND other.lease_expires_at >= ?)"
        )
        params.append(timestamp)
        with closing(connect(self.path)) as connection:
            connection.execute(sql, tuple(params))
            check = connection.execute(
                "SELECT 1 FROM long_jobs WHERE id = ? AND lease_token = ?"
                " AND status = 'running'",
                (job_id, token),
            ).fetchone()
            connection.commit()
        if check is None:
            return None
        return worker_id, token

    def claim_job(
        self,
        job_id: str,
        *,
        worker_id: str,
        lease_seconds: float = LEASE_SECONDS,
        now: str | datetime | None = None,
        require_background: bool = True,
    ) -> dict[str, Any] | None:
        """Claim one known job for a worker. Returns the job with its lease token."""
        row = self.get_job(job_id)
        if row is None:
            return None
        if require_background and not self.background_enabled(row["user_id"]):
            return None
        if row["status"] != "running" or row["stop_requested"]:
            return None
        claimed = self._claim_update(
            job_id,
            worker_id=worker_id,
            lease_seconds=lease_seconds,
            now=now,
            only_ready=False,
        )
        if claimed is None:
            return None
        job = self.get_job(job_id)
        if job is None:
            return None
        job["_lease_token"] = claimed[1]
        return job

    def claim_next_job(
        self,
        *,
        worker_id: str,
        lease_seconds: float = LEASE_SECONDS,
        now: str | datetime | None = None,
        kinds: tuple[str, ...] | None = None,
    ) -> dict[str, Any] | None:
        """Atomically claim one ready job. Never two jobs for one account."""
        timestamp = _iso(now) if isinstance(now, datetime) else (now or _now())
        kind_clause = ""
        params: list[Any] = [timestamp]
        if kinds:
            placeholders = ", ".join("?" for _ in kinds)
            kind_clause = f" AND kind IN ({placeholders})"
            params.extend(kinds)
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT id, user_id FROM long_jobs"
                " WHERE stop_requested = 0 AND awaiting_kind = ''"
                " AND (status IN ('running', 'paused'))"
                " AND (worker_id IS NULL OR worker_id = ''"
                " OR lease_expires_at IS NULL OR lease_expires_at < ?)"
                + kind_clause
                + " ORDER BY updated_at ASC, created_at ASC, id ASC LIMIT 25",
                tuple(params),
            ).fetchall()
        for row in rows:
            job_id = str(row["id"])
            user_id = str(row["user_id"])
            if not self.background_enabled(user_id):
                continue
            # Check readiness in Python too, so real failures and stop pauses
            # (paused with no retry time) are never picked up in a loop.
            job = self.get_job(job_id)
            if job is None or job["status"] not in {"running", "paused"}:
                continue
            if kinds and job["kind"] not in kinds:
                continue
            if job["stop_requested"]:
                continue
            due = job.get("next_attempt_at")
            if job["status"] == "paused":
                if not due or due > timestamp:
                    continue
            elif due and due > timestamp:
                continue
            claimed = self._claim_update(
                job_id,
                worker_id=worker_id,
                lease_seconds=lease_seconds,
                now=timestamp,
                only_ready=True,
            )
            if claimed is None:
                continue
            fresh = self.get_job(job_id)
            if fresh is None:
                continue
            fresh["_lease_token"] = claimed[1]
            return fresh
        return None

    def renew_lease(
        self,
        job_id: str,
        lease_token: str,
        *,
        lease_seconds: float = LEASE_SECONDS,
        now: str | datetime | None = None,
    ) -> bool:
        """Extend a running step's lease. False means the worker lost it."""
        if not lease_token:
            return False
        timestamp = _iso(now) if isinstance(now, datetime) else (now or _now())
        expiry = _time_plus(lease_seconds, now)
        with closing(connect(self.path)) as connection:
            connection.execute(
                "UPDATE long_jobs SET lease_expires_at = ?, updated_at = ?"
                " WHERE id = ? AND lease_token = ? AND status = 'running'"
                " AND stop_requested = 0",
                (expiry, timestamp, job_id, lease_token),
            )
            row = connection.execute(
                "SELECT 1 FROM long_jobs WHERE id = ? AND lease_token = ?"
                " AND status = 'running' AND lease_expires_at = ?",
                (job_id, lease_token, expiry),
            ).fetchone()
            connection.commit()
        return row is not None

    def release_lease(self, job_id: str, lease_token: str) -> None:
        if not lease_token:
            return
        with closing(connect(self.path)) as connection:
            connection.execute(
                "UPDATE long_jobs SET worker_id = '', lease_token = '',"
                " lease_expires_at = NULL WHERE id = ? AND lease_token = ?",
                (job_id, lease_token),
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
        return self._serialize(
            dict(row),
            [dict(step) for step in steps],
            background=self.background_enabled(str(row["user_id"])),
        )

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
            background_by_user: dict[str, bool] = {}
            for row in rows:
                owner = str(row["user_id"])
                if owner not in background_by_user:
                    background_by_user[owner] = self.background_enabled(owner)
                steps = connection.execute(
                    "SELECT * FROM long_job_steps WHERE job_id = ? ORDER BY step_index ASC",
                    (str(row["id"]),),
                ).fetchall()
                jobs.append(
                    self._serialize(
                        dict(row),
                        [dict(step) for step in steps],
                        background=background_by_user[owner],
                    )
                )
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

    def _serialize(
        self,
        row: dict[str, Any],
        steps: list[dict[str, Any]],
        *,
        background: bool | None = None,
    ) -> dict[str, Any]:
        if background is None:
            background = self.background_enabled(str(row.get("user_id") or ""))
        try:
            meta = json.loads(str(row.get("meta_json") or "{}"))
        except ValueError:
            meta = {}
        total = len(steps) or int(row.get("total_steps") or 0)
        done = sum(1 for step in steps if step.get("status") == "done")
        failed = next((step for step in steps if step.get("status") == "failed"), None)
        awaiting_kind = str(row.get("awaiting_kind") or "")
        status = str(row.get("status") or "paused")
        if status == "paused" and awaiting_kind:
            status = "awaiting_owner"
        if status not in STATUSES:
            status = "paused"
        if status == "awaiting_owner":
            progress = f"Waiting for your OK at step {min(done + 1, total) if total else 0} of {total}"
        elif status == "paused":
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
        next_attempt_at = row.get("next_attempt_at") or None
        last_step_at = row.get("last_step_at") or None
        if not last_step_at:
            times = [
                step.get("finished_at") or step.get("started_at") or step.get("updated_at")
                for step in steps
            ]
            times = [str(value) for value in times if value]
            last_step_at = max(times) if times else None
        tab_closed_label = ""
        if background:
            if status == "running":
                tab_closed_label = "Running without the tab open"
            elif status == "paused" and next_attempt_at:
                tab_closed_label = "Trying again without the tab open"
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
            "state_label": (
                "Waiting for your OK"
                if status == "awaiting_owner"
                else status.capitalize()
            ),
            "awaiting_kind": awaiting_kind,
            "can_approve": status == "awaiting_owner" and awaiting_kind == "final_step",
            "can_reject": status == "awaiting_owner",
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
            "last_step_at": last_step_at,
            "next_attempt_at": next_attempt_at,
            "lease_expires_at": row.get("lease_expires_at"),
            "worker_id": str(row.get("worker_id") or ""),
            "run_in_background": bool(background),
            "tab_closed_label": tab_closed_label,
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
                "UPDATE long_jobs SET updated_at = ?, last_step_at = ?"
                " WHERE id = ? AND user_id = ?",
                (timestamp, timestamp, job_id, user_id),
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
            connection.execute(
                "UPDATE long_jobs SET last_step_at = ?, updated_at = ?"
                " WHERE id = ? AND user_id = ?",
                (timestamp, timestamp, job_id, user_id),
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
        """Stop the job as Paused with a plain reason. It never loops alone."""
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
                "UPDATE long_jobs SET status = 'paused', error = ?, next_attempt_at = NULL,"
                " worker_id = '', lease_token = '', lease_expires_at = NULL,"
                " last_step_at = ?, updated_at = ?"
                " WHERE id = ? AND user_id = ?",
                (plain, timestamp, timestamp, job_id, user_id),
            )
            connection.commit()

    def record_step_retry(
        self,
        job_id: str,
        user_id: str,
        *,
        step_id: int,
        error: str,
        next_attempt_at: str,
    ) -> int:
        """Keep the failed step pending and pause the job until its retry time."""
        timestamp = _now()
        plain = plain_error(error)
        message = f"Temporary problem. It will try this step again automatically. {plain}"
        with closing(connect(self.path)) as connection:
            connection.execute(
                "UPDATE long_job_steps SET error = ?, attempts = attempts + 1,"
                " updated_at = ? WHERE id = ? AND job_id = ? AND user_id = ?",
                (plain, timestamp, int(step_id), job_id, user_id),
            )
            connection.execute(
                "UPDATE long_jobs SET status = 'paused', error = ?, next_attempt_at = ?,"
                " worker_id = '', lease_token = '', lease_expires_at = NULL,"
                " last_step_at = ?, updated_at = ?"
                " WHERE id = ? AND user_id = ?",
                (message[: _ERROR_LIMIT], next_attempt_at, timestamp, timestamp, job_id, user_id),
            )
            row = connection.execute(
                "SELECT attempts FROM long_job_steps WHERE id = ?", (int(step_id),)
            ).fetchone()
            connection.commit()
        return int(row["attempts"] or 0) if row is not None else 0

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
                " error = '', next_attempt_at = NULL, worker_id = '', lease_token = '',"
                " lease_expires_at = NULL, finished_at = ?, updated_at = ?"
                " WHERE id = ? AND user_id = ?",
                (timestamp, timestamp, job_id, user_id),
            )
            connection.commit()

    def pause_job(
        self, job_id: str, user_id: str, *, error: str | None = None
    ) -> None:
        timestamp = _now()
        reason = plain_error(error) if error is not None else None
        with closing(connect(self.path)) as connection:
            if reason is None:
                connection.execute(
                    "UPDATE long_jobs SET status = 'paused', stop_requested = 0,"
                    " next_attempt_at = NULL, worker_id = '', lease_token = '',"
                    " lease_expires_at = NULL, updated_at = ?"
                    " WHERE id = ? AND user_id = ? AND status != 'finished'",
                    (timestamp, job_id, user_id),
                )
            else:
                connection.execute(
                    "UPDATE long_jobs SET status = 'paused', stop_requested = 0,"
                    " error = ?, next_attempt_at = NULL, worker_id = '', lease_token = '',"
                    " lease_expires_at = NULL, last_step_at = ?, updated_at = ?"
                    " WHERE id = ? AND user_id = ? AND status != 'finished'",
                    (reason, timestamp, timestamp, job_id, user_id),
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
                "UPDATE long_jobs SET status = 'paused', stop_requested = 1,"
                " awaiting_kind = '', next_attempt_at = NULL, worker_id = '',"
                " lease_token = '', lease_expires_at = NULL, updated_at = ?"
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
                "UPDATE long_job_steps SET status = 'pending', error = '', attempts = 0,"
                " updated_at = ? WHERE job_id = ? AND user_id = ? AND status = 'failed'",
                (timestamp, job_id, owner_id),
            )
            connection.execute(
                "UPDATE long_jobs SET status = 'running', stop_requested = 0, error = '',"
                " awaiting_kind = '', next_attempt_at = NULL, worker_id = '',"
                " lease_token = '', lease_expires_at = NULL, updated_at = ? WHERE id = ?",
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
                "UPDATE long_job_steps SET status = 'pending', error = '', attempts = 0,"
                " finished_at = NULL, updated_at = ? WHERE id = ?",
                (timestamp, int(step["id"])),
            )
            connection.execute(
                "UPDATE long_jobs SET status = 'running', stop_requested = 0, error = '',"
                " awaiting_kind = '', next_attempt_at = NULL, worker_id = '',"
                " lease_token = '', lease_expires_at = NULL, updated_at = ? WHERE id = ?",
                (timestamp, job_id),
            )
            connection.commit()
            return self._job_from_connection(connection, job_id)

    def mark_awaiting_owner(
        self,
        job_id: str,
        user_id: str,
        *,
        kind: str,
        error: str = "",
    ) -> dict[str, Any] | None:
        """Pause a job for the owner with a durable reason (never auto-claimed)."""
        timestamp = _now()
        reason = plain_error(error) if error else ""
        with closing(connect(self.path)) as connection:
            connection.execute(
                "UPDATE long_jobs SET status = 'paused', awaiting_kind = ?,"
                " stop_requested = 0, error = ?, next_attempt_at = NULL,"
                " worker_id = '', lease_token = '', lease_expires_at = NULL,"
                " last_step_at = ?, updated_at = ?"
                " WHERE id = ? AND user_id = ? AND status NOT IN ('finished', 'failed')",
                (plain_error(kind), reason, timestamp, timestamp, job_id, user_id),
            )
            connection.commit()
            return self._job_from_connection(connection, job_id)

    def set_job_outcome(
        self,
        job_id: str,
        user_id: str,
        *,
        status: str = "failed",
        error: str = "",
        include_all: bool = False,
    ) -> dict[str, Any] | None:
        """End a job as finished or failed, such as an owner reject."""
        clean = "finished" if status == "finished" else "failed"
        timestamp = _now()
        with closing(connect(self.path)) as connection:
            row = self._owned(connection, job_id, user_id, include_all=include_all)
            if row is None:
                return None
            connection.execute(
                "UPDATE long_jobs SET status = ?, awaiting_kind = '', stop_requested = 0,"
                " error = ?, next_attempt_at = NULL, worker_id = '', lease_token = '',"
                " lease_expires_at = NULL, finished_at = ?, updated_at = ? WHERE id = ?",
                (clean, plain_error(error) if error else "", timestamp, timestamp, job_id),
            )
            connection.commit()
            return self._job_from_connection(connection, job_id)

    def count_active_jobs(
        self,
        user_id: str,
        *,
        kind: str,
        include_all: bool = False,
    ) -> int:
        """Count jobs of one kind that are running now for the browser cap."""
        clauses = ["kind = ?", "status = 'running'", "awaiting_kind = ''"]
        params: list[Any] = [kind]
        if not include_all:
            clauses.append("user_id = ?")
            params.append(user_id)
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT COUNT(*) AS total FROM long_jobs WHERE " + " AND ".join(clauses),
                tuple(params),
            ).fetchone()
        return int(row["total"] or 0) if row is not None else 0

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


class _LeaseKeeper:
    """Renew one job's lease while a blocking step runs."""

    def __init__(
        self,
        store: LongJobStore,
        job_id: str,
        token: str,
        *,
        lease_seconds: float,
        renew_interval: float | None = None,
        lease_hook: Callable[[], bool] | None = None,
    ) -> None:
        self.store = store
        self.job_id = job_id
        self.token = token
        self.lease_seconds = lease_seconds
        self.lease_hook = lease_hook
        self.interval = max(
            0.1,
            float(renew_interval)
            if renew_interval is not None
            else max(1.0, float(lease_seconds) / 3.0),
        )
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if not self.token:
            return

        def keep() -> None:
            while not self._stop.wait(self.interval):
                try:
                    if not self.store.renew_lease(
                        self.job_id, self.token, lease_seconds=self.lease_seconds
                    ):
                        return
                    if self.lease_hook is not None and not self.lease_hook():
                        return
                except Exception:  # noqa: BLE001 - a short DB hiccup gets another try
                    continue

        self._thread = threading.Thread(
            target=keep,
            daemon=True,
            name=f"nexus-lease-{self.job_id[:8]}",
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=0.5)


def run_job(
    job_id: str,
    user_id: str,
    handlers: dict[str, Callable[[dict[str, Any], dict[str, Any]], Any]],
    *,
    database_path: str | Path,
    track_active: bool = True,
    worker_id: str | None = None,
    lease_token: str | None = None,
    lease_seconds: float = LEASE_SECONDS,
    renew_interval: float | None = None,
    max_attempts: int = MAX_TEMPORARY_ATTEMPTS,
    retry_base_seconds: float = RETRY_BASE_SECONDS,
    retry_max_seconds: float = RETRY_MAX_SECONDS,
    require_background: bool = True,
    lease_hook: Callable[[], bool] | None = None,
    run_kind: str | None = None,
    is_clone: bool = False,
    clone_id: str = "",
    job_ref: str | None = None,
    run_cost_estimate_cents: int | None = None,
) -> dict[str, Any] | None:
    """Run unfinished steps in order under a claim and a renewed lease.

    Finished steps are never repeated. Stop pauses after the current step. A
    temporary failure backs off and retries; a real failure pauses the job.
    Every run writes one bounded record to the run log.
    """
    store = LongJobStore(database_path)
    token = lease_token or ""
    if worker_id is None:
        worker_id = f"runner-{uuid4().hex[:10]}"
        claimed = store.claim_job(
            job_id,
            worker_id=worker_id,
            lease_seconds=lease_seconds,
            require_background=require_background,
        )
        if claimed is None:
            return store.get_job(job_id, user_id)
        token = str(claimed.get("_lease_token") or "")
    if track_active:
        mark_active(job_id)
    run_log_id: str | None = None
    run_log_store = None
    run_lessons: list[dict[str, Any]] = []
    try:
        job_for_lessons = store.get_job(job_id, user_id)
        if job_for_lessons is not None:
            from app.services.run_log import (
                RunLessonStore,
                RunLogStore,
                estimate_for_job,
                kind_for_job,
                normalize_kind,
            )

            base_kind = kind_for_job(job_for_lessons.get("kind"))
            run_log_store = RunLogStore(database_path)
            resolved_kind = "clone" if is_clone else normalize_kind(run_kind or base_kind)
            estimate = (
                run_cost_estimate_cents
                if run_cost_estimate_cents is not None
                else estimate_for_job(resolved_kind, job_for_lessons, is_clone=is_clone)
            )
            run_log_id = run_log_store.start_run(
                user_id,
                resolved_kind,
                job_ref=job_ref or job_id,
                title=str(
                    job_for_lessons.get("name")
                    or job_for_lessons.get("customer")
                    or resolved_kind
                ),
                is_clone=is_clone,
                clone_id=clone_id,
                cost_estimate_cents=estimate,
            )
            # Site builds get their lessons inside the draft prompt through the
            # existing SiteLessonStore path. Other kinds get them before start.
            if base_kind != "site_build":
                run_lessons = RunLessonStore(database_path).relevant_lessons(
                    user_id, base_kind, limit=3, mark_used=True
                )
                try:
                    from app.services.improvement_store import ImprovementStore

                    run_lessons = [
                        *run_lessons,
                        *ImprovementStore(database_path).prompt_hints(
                            user_id, base_kind
                        ),
                    ]
                except Exception:  # noqa: BLE001 - hints are optional
                    pass
        while True:
            job = store.get_job(job_id, user_id)
            if job is None:
                return None
            if run_lessons:
                job["run_lessons"] = run_lessons
                job["meta"] = {
                    **(job.get("meta") or {}),
                    "run_lessons": run_lessons,
                }
            if job["status"] != "running" or job.get("stop_requested"):
                store.release_lease(job_id, token)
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
            keeper = _LeaseKeeper(
                store,
                job_id,
                token,
                lease_seconds=lease_seconds,
                renew_interval=renew_interval,
                lease_hook=lease_hook,
            )
            keeper.start()
            try:
                outcome = handler(job, next_step)
            except Exception as exc:  # noqa: BLE001 - keep the plain reason
                keeper.stop()
                fresh = store.get_job(job_id, user_id)
                if fresh is not None and fresh.get("stop_requested"):
                    # Stop was requested during this step. Keep it paused.
                    store.release_lease(job_id, token)
                    return fresh
                if isinstance(exc, StepPausedError):
                    # A budget or scope stop keeps the next step pending so a
                    # later resume can try it again.
                    store.pause_job(job_id, user_id, error=plain_error(exc))
                    store.release_lease(job_id, token)
                    return store.get_job(job_id, user_id)
                temporary = is_temporary_error(exc)
                used = int(row.get("attempts") or 0) + 1
                plain = plain_error(exc)
                if temporary and used < max(1, int(max_attempts)):
                    delay = retry_delay_seconds(
                        used, base=retry_base_seconds, cap=retry_max_seconds
                    )
                    store.record_step_retry(
                        job_id,
                        user_id,
                        step_id=int(row["id"]),
                        error=plain,
                        next_attempt_at=_time_plus(delay),
                    )
                else:
                    reason = (
                        f"Paused after {used} tries: {plain}" if temporary else plain
                    )
                    store.mark_step_failed(
                        job_id, user_id, index=index, error=reason
                    )
                return store.get_job(job_id, user_id)
            keeper.stop()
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
                store.release_lease(job_id, token)
                return store.get_job(job_id, user_id)
    finally:
        store.release_lease(job_id, token)
        if track_active:
            unmark_active(job_id)
        if run_log_id and run_log_store is not None:
            try:
                from app.services.run_log import (
                    kind_for_job,
                    outcome_for_job,
                    steps_from_job,
                )

                final_job = store.get_job(job_id, user_id)
                final_outcome, final_error = outcome_for_job(final_job)
                run_log_store.finish_run(
                    run_log_id,
                    outcome=final_outcome,
                    steps=steps_from_job(final_job),
                    error=final_error,
                    lesson_kind=(
                        kind_for_job(final_job.get("kind")) if final_job else None
                    ),
                )
            except Exception:  # noqa: BLE001 - a run log error must not undo a job
                logging.getLogger("nexuscore.long_jobs").exception(
                    "Could not finish the run log row for job %s.", job_id
                )


def start_job_thread(
    job_id: str,
    user_id: str,
    handlers_factory: Callable[[], dict[str, Callable[[dict[str, Any], dict[str, Any]], Any]]],
    *,
    database_path: str | Path,
) -> threading.Thread:
    """Start one background stepping thread per ready job, if a claim is free."""
    with _THREADS_LOCK:
        existing = _THREADS.get(job_id)
        if existing is not None and existing.is_alive():
            return existing

        def run() -> None:
            store = LongJobStore(database_path)
            worker = f"thread-{job_id[:8]}-{uuid4().hex[:6]}"
            token = ""
            try:
                claimed = store.claim_job(
                    job_id,
                    worker_id=worker,
                    lease_seconds=LEASE_SECONDS,
                    require_background=True,
                )
                if claimed is None:
                    return
                token = str(claimed.get("_lease_token") or "")
                handlers = handlers_factory()
                run_job(
                    job_id,
                    user_id,
                    handlers,
                    database_path=database_path,
                    track_active=True,
                    worker_id=worker,
                    lease_token=token,
                )
            except Exception as exc:  # noqa: BLE001 - a background failure must not crash the server
                import logging

                logging.getLogger("nexuscore.long_jobs").exception(
                    "Long job %s failed in the background.", job_id
                )
                try:
                    job = store.get_job(job_id, user_id)
                    if job and job["status"] == "running":
                        store.pause_job(job_id, user_id, error=plain_error(exc))
                except Exception:  # noqa: BLE001
                    pass
            finally:
                store.release_lease(job_id, token)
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
    "BACKGROUND_SETTING_PREFIX",
    "INLINE_LEASE_SECONDS",
    "KINDS",
    "LEASE_SECONDS",
    "LongJobStore",
    "MAX_TEMPORARY_ATTEMPTS",
    "RETRY_BASE_SECONDS",
    "RETRY_MAX_SECONDS",
    "StepPausedError",
    "TemporaryStepError",
    "active_job_ids",
    "has_active_thread",
    "is_temporary_error",
    "kind_label",
    "kind_scope",
    "mark_active",
    "plain_error",
    "retry_delay_seconds",
    "run_job",
    "start_job_thread",
    "unmark_active",
]
