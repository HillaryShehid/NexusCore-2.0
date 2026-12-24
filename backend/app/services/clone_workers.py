"""Lean clone workers for parallel Builder jobs.

A clone is a small short-lived worker record. It claims exactly one queued
Builder job, gets a narrow scope, a budget from the existing money guard, and
a finish line. When the job finishes or fails, the budget runs out, the lease
expires or the owner kills it, the clone marks itself deleted and removes its
ephemeral step rows. The main Nexus, its settings, keys and memory stay
untouched.
"""

from __future__ import annotations

import logging
import threading
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from uuid import uuid4

from app.db import connect, initialize
from app.services.long_jobs import (
    LEASE_SECONDS,
    LongJobStore,
    StepPausedError,
    active_job_ids,
    _iso,
    _now,
    _parse_time,
    _time_plus,
    plain_error,
    run_job,
)
from app.services.money_guard import MoneyGuard, estimate_job, format_usd

logger = logging.getLogger("nexuscore.clone_workers")

CLONE_KIND = "site_build"
CLONE_SETTING_ENABLED = "clone_workers_enabled"
CLONE_SETTING_CAP = "clone_workers_cap"
DEFAULT_CAP = 3
MIN_CAP = 1
MAX_CAP = 6
ACTIVE_STATUSES = ("created", "running")
CLONE_STATUSES = ("created", "running", "finished", "failed", "deleted")
RECENT_LIMIT = 12
CLONE_ESTIMATE_CENTS = max(1, int(estimate_job("paid_model_call", 1)))
FINISH_LINE = (
    "Finish when this one job finishes or fails, the budget runs out, "
    "or the lease expires."
)
BUDGET_MESSAGE = (
    "Clone budget ran out. Saved steps are kept. Resume the job when you are ready."
)
STALE_MESSAGE = "The clone lease expired. Saved steps are kept."
KILLED_MESSAGE = "Killed by owner. The job is paused and can be resumed."
STALE_RESULT = "Lease expired. The job is paused and can be resumed."
RESTART_RESULT = "The server restarted. The clone is gone; the job is paused and can be resumed."


def _stamp(now: str | datetime | None = None) -> str:
    if isinstance(now, datetime):
        return _iso(now)
    return now or _now()


def _one_line(value: Any, limit: int) -> str:
    text = " ".join(str(value or "").split())
    return text[:limit]


def _clean_outcome(value: Any) -> str:
    text = _one_line(value, 24).lower()
    if text in {"finished", "failed", "budget", "killed", "stale"}:
        return text
    return "failed"


def step_cost_cents(step_key: Any) -> int:
    """Use the money guard estimate for the paid steps of one build."""
    key = str(step_key or "").strip().lower()
    if key in {"draft", "guide"} or key.endswith(":draft") or key.endswith(":guide"):
        return CLONE_ESTIMATE_CENTS
    return 0


class CloneWorkerStore:
    """Stored clone records and their small ephemeral step rows."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        initialize(self.path)

    # ------------------------------------------------------------- settings
    def settings(self) -> dict[str, Any]:
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT name, value FROM app_settings WHERE name IN (?, ?)",
                (CLONE_SETTING_ENABLED, CLONE_SETTING_CAP),
            ).fetchall()
        values = {str(row["name"]): str(row["value"] or "").strip() for row in rows}
        enabled = values.get(CLONE_SETTING_ENABLED, "1").lower() not in {
            "0",
            "false",
            "off",
            "no",
        }
        try:
            cap = int(values.get(CLONE_SETTING_CAP, str(DEFAULT_CAP)))
        except ValueError:
            cap = DEFAULT_CAP
        cap = max(MIN_CAP, min(MAX_CAP, cap))
        return {"enabled": enabled, "cap": cap}

    def set_settings(
        self, *, enabled: bool | None = None, cap: int | None = None
    ) -> dict[str, Any]:
        timestamp = _now()
        updates: list[tuple[str, str]] = []
        if enabled is not None:
            updates.append((CLONE_SETTING_ENABLED, "1" if enabled else "0"))
        if cap is not None:
            try:
                clean_cap = max(MIN_CAP, min(MAX_CAP, int(cap)))
            except (TypeError, ValueError) as exc:
                raise ValueError(
                    f"The clone cap must be a whole number from {MIN_CAP} to {MAX_CAP}."
                ) from exc
            updates.append((CLONE_SETTING_CAP, str(clean_cap)))
        if updates:
            with closing(connect(self.path)) as connection:
                for name, value in updates:
                    connection.execute(
                        "INSERT INTO app_settings (name, value, updated_at)"
                        " VALUES (?, ?, ?)"
                        " ON CONFLICT(name) DO UPDATE SET"
                        " value = excluded.value, updated_at = excluded.updated_at",
                        (name, value, timestamp),
                    )
                connection.commit()
        return self.settings()

    def account_label(self, user_id: str) -> str:
        """A short human label for the account. Never reads keys or memory."""
        cleaned = str(user_id or "").strip()
        if not cleaned:
            return ""
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT name, email FROM users WHERE id = ?", (cleaned,)
            ).fetchone()
        if row is None:
            return cleaned
        name = str(row["name"] or "").strip()
        if name:
            return _one_line(name, 80)
        email = str(row["email"] or "").strip()
        return _one_line(email or cleaned, 80)

    # ------------------------------------------------------------ lifecycle
    def create_clone(
        self,
        *,
        worker_id: str,
        owner_id: str = "",
        job_id: str = "",
        job_name: str = "",
        account_label: str = "",
        budget_cents: int = 0,
        money_job_id: int | None = None,
        finish_line: str = FINISH_LINE,
        lease_seconds: float = LEASE_SECONDS,
        now: str | datetime | None = None,
    ) -> dict[str, Any]:
        timestamp = _stamp(now)
        clone_id = uuid4().hex
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO clone_workers"
                " (id, owner_id, job_id, job_name, account_label, scope, status,"
                " outcome, finish_line, budget_cents, budget_used_cents,"
                " money_job_id, result_line, worker_id, lease_token,"
                " lease_expires_at, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, 'created', '', ?, ?, 0, ?, '', ?, '',"
                " NULL, ?, ?)",
                (
                    clone_id,
                    str(owner_id or ""),
                    str(job_id or ""),
                    _one_line(job_name, 140),
                    _one_line(account_label, 80),
                    f"{CLONE_KIND}:{job_id}" if job_id else CLONE_KIND,
                    _one_line(finish_line or FINISH_LINE, 240),
                    max(0, int(budget_cents or 0)),
                    money_job_id,
                    _one_line(worker_id, 80),
                    timestamp,
                    timestamp,
                ),
            )
            connection.commit()
        clone = self.get_clone(clone_id, include_all=True)
        if clone is None:  # pragma: no cover - the insert just succeeded
            raise RuntimeError("The clone could not be read after saving.")
        return clone

    def mark_running(
        self,
        clone_id: str,
        *,
        job_id: str,
        user_id: str,
        job_name: str,
        account_label: str = "",
        lease_token: str,
        lease_expires_at: str,
        budget_cents: int | None = None,
        money_job_id: int | None = None,
        now: str | datetime | None = None,
    ) -> dict[str, Any] | None:
        timestamp = _stamp(now)
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT budget_cents FROM clone_workers WHERE id = ? AND status = 'created'",
                (clone_id,),
            ).fetchone()
            if row is None:
                return None
            limit = (
                max(0, int(budget_cents))
                if budget_cents is not None
                else int(row["budget_cents"] or 0)
            )
            connection.execute(
                "UPDATE clone_workers SET status = 'running', owner_id = ?, job_id = ?,"
                " job_name = ?, account_label = ?, scope = ?, budget_cents = ?,"
                " money_job_id = COALESCE(?, money_job_id), lease_token = ?,"
                " lease_expires_at = ?, started_at = ?, updated_at = ?"
                " WHERE id = ? AND status = 'created'",
                (
                    str(user_id or ""),
                    str(job_id or ""),
                    _one_line(job_name, 140),
                    _one_line(account_label or str(user_id or ""), 80),
                    f"{CLONE_KIND}:{job_id}",
                    limit,
                    money_job_id,
                    str(lease_token or ""),
                    lease_expires_at or _time_plus(LEASE_SECONDS, now),
                    timestamp,
                    timestamp,
                    clone_id,
                ),
            )
            connection.commit()
        return self.get_clone(clone_id, include_all=True)

    def renew_lease(
        self,
        clone_id: str,
        lease_token: str,
        *,
        lease_seconds: float = LEASE_SECONDS,
        now: str | datetime | None = None,
    ) -> bool:
        if not lease_token:
            return False
        timestamp = _stamp(now)
        expiry = _time_plus(lease_seconds, now)
        with closing(connect(self.path)) as connection:
            connection.execute(
                "UPDATE clone_workers SET lease_expires_at = ?, updated_at = ?"
                " WHERE id = ? AND lease_token = ? AND status = 'running'",
                (expiry, timestamp, clone_id, lease_token),
            )
            row = connection.execute(
                "SELECT 1 FROM clone_workers WHERE id = ? AND lease_token = ?"
                " AND status = 'running' AND lease_expires_at = ?",
                (clone_id, lease_token, expiry),
            ).fetchone()
            connection.commit()
        return row is not None

    def note_step(
        self,
        clone_id: str,
        *,
        job_id: str,
        step_index: int,
        step_key: str,
        status: str,
        summary: str = "",
        now: str | datetime | None = None,
    ) -> None:
        """Write a small ephemeral step row while the clone is active."""
        clean_status = status if status in {"pending", "running", "done", "failed"} else "running"
        timestamp = _stamp(now)
        started = timestamp if clean_status == "running" else None
        finished = timestamp if clean_status in {"done", "failed"} else None
        with closing(connect(self.path)) as connection:
            active = connection.execute(
                "SELECT 1 FROM clone_workers WHERE id = ? AND status = 'running'",
                (clone_id,),
            ).fetchone()
            if active is None:
                return
            connection.execute(
                "INSERT INTO clone_worker_steps"
                " (clone_id, job_id, step_index, step_key, status, summary,"
                " started_at, finished_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT(clone_id, step_index) DO UPDATE SET"
                " status = excluded.status, summary = excluded.summary,"
                " started_at = COALESCE(clone_worker_steps.started_at, excluded.started_at),"
                " finished_at = excluded.finished_at, updated_at = excluded.updated_at",
                (
                    clone_id,
                    str(job_id or ""),
                    max(0, int(step_index or 0)),
                    _one_line(step_key, 80),
                    clean_status,
                    _one_line(summary, 180),
                    started,
                    finished,
                    timestamp,
                ),
            )
            connection.commit()

    def charge_budget(
        self,
        clone_id: str,
        cost_cents: int,
        *,
        lease_token: str | None = None,
    ) -> bool:
        """Reserve a step estimate. False when the clone is gone or the limit is hit."""
        cost = max(0, int(cost_cents or 0))
        timestamp = _now()
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT status, lease_token, budget_cents, budget_used_cents"
                " FROM clone_workers WHERE id = ?",
                (clone_id,),
            ).fetchone()
            if row is None or str(row["status"]) != "running":
                return False
            if lease_token is not None and str(row["lease_token"] or "") != lease_token:
                return False
            used = int(row["budget_used_cents"] or 0)
            limit = int(row["budget_cents"] or 0)
            if used + cost > limit:
                return False
            next_used = used + cost
            connection.execute(
                "UPDATE clone_workers SET budget_used_cents = ?, updated_at = ?"
                " WHERE id = ? AND status = 'running' AND budget_used_cents = ?"
                " AND lease_token = ?",
                (next_used, timestamp, clone_id, used, str(row["lease_token"] or "")),
            )
            check = connection.execute(
                "SELECT budget_used_cents FROM clone_workers WHERE id = ?",
                (clone_id,),
            ).fetchone()
            connection.commit()
        return check is not None and int(check["budget_used_cents"] or 0) == next_used

    def _finish_money_job(
        self, money_job_id: Any, *, outcome: str, budget_used: int, line: str
    ) -> None:
        if money_job_id is None:
            return
        try:
            guard = MoneyGuard(self.path)
            succeeded = outcome in {"finished", "budget"}
            guard.finish(
                int(money_job_id),
                actual_cents=max(0, int(budget_used)) if succeeded else 0,
                status="succeeded" if succeeded else "failed",
                error="" if outcome == "finished" else _one_line(line, 300),
            )
        except Exception:  # noqa: BLE001 - the clone cleanup must still finish
            logger.exception("Could not close the money guard row for clone budget.")

    def complete_clone(
        self,
        clone_id: str,
        *,
        outcome: str,
        result_line: str,
        lease_token: str | None = None,
        now: str | datetime | None = None,
    ) -> dict[str, Any] | None:
        """Mark the clone deleted and remove its ephemeral step rows."""
        clean_outcome = _clean_outcome(outcome)
        timestamp = _stamp(now)
        line = _one_line(result_line, 240) or "Clone finished."
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT status, lease_token, budget_used_cents, money_job_id"
                " FROM clone_workers WHERE id = ?",
                (clone_id,),
            ).fetchone()
            if row is None or str(row["status"]) not in ACTIVE_STATUSES:
                return None
            if lease_token is not None and str(row["lease_token"] or "") != lease_token:
                return None
            budget_used = int(row["budget_used_cents"] or 0)
            money_job_id = row["money_job_id"]
            connection.execute(
                "UPDATE clone_workers SET status = 'deleted', outcome = ?,"
                " result_line = ?, lease_token = '', lease_expires_at = NULL,"
                " finished_at = ?, deleted_at = ?, updated_at = ?"
                " WHERE id = ? AND status IN ('created', 'running')",
                (clean_outcome, line, timestamp, timestamp, timestamp, clone_id),
            )
            connection.execute(
                "DELETE FROM clone_worker_steps WHERE clone_id = ?", (clone_id,)
            )
            connection.commit()
        self._finish_money_job(
            money_job_id,
            outcome=clean_outcome,
            budget_used=budget_used,
            line=line,
        )
        return self.get_clone(clone_id, include_all=True)

    def discard_clone(self, clone_id: str) -> bool:
        """Remove an idle clone row that never claimed a job."""
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT status FROM clone_workers WHERE id = ?", (clone_id,)
            ).fetchone()
            if row is None:
                return False
            if str(row["status"]) != "created":
                return False
            connection.execute(
                "DELETE FROM clone_worker_steps WHERE clone_id = ?", (clone_id,)
            )
            connection.execute("DELETE FROM clone_workers WHERE id = ?", (clone_id,))
            connection.commit()
        return True

    # -------------------------------------------------------------- recovery
    def recover_stale(
        self,
        *,
        now: str | datetime | None = None,
        job_store: LongJobStore | None = None,
        active_ids: set[str] | None = None,
    ) -> int:
        """Clean clones whose lease expired and put their jobs back to Paused."""
        timestamp = _stamp(now)
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT * FROM clone_workers WHERE status = 'running'"
                " AND (lease_expires_at IS NULL OR lease_expires_at = ''"
                " OR lease_expires_at < ?)",
                (timestamp,),
            ).fetchall()
        recovered = 0
        for row in rows:
            job_id = str(row["job_id"] or "")
            owner_id = str(row["owner_id"] or "")
            if active_ids and job_id in active_ids:
                continue
            if job_id and job_store is not None:
                job = job_store.get_job(job_id, owner_id, include_all=True)
                if (
                    job is not None
                    and job["status"] == "running"
                    and str(job.get("worker_id") or "") == str(row["worker_id"] or "")
                ):
                    job_store.pause_job(job_id, owner_id, error=STALE_MESSAGE)
            token = str(row["lease_token"] or "")
            completed = self.complete_clone(
                str(row["id"]),
                outcome="stale",
                result_line=STALE_RESULT,
                lease_token=token or None,
                now=timestamp,
            )
            if completed is not None:
                recovered += 1
        return recovered

    def recover_on_startup(
        self, *, job_store: LongJobStore | None = None, now: str | datetime | None = None
    ) -> int:
        """Clean every clone left active by a backend restart."""
        timestamp = _stamp(now)
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT * FROM clone_workers WHERE status IN ('created', 'running')"
            ).fetchall()
        recovered = 0
        for row in rows:
            job_id = str(row["job_id"] or "")
            owner_id = str(row["owner_id"] or "")
            if job_id and job_store is not None:
                job = job_store.get_job(job_id, owner_id, include_all=True)
                if job is not None and job["status"] == "running":
                    job_store.pause_job(job_id, owner_id, error=RESTART_RESULT)
            completed = self.complete_clone(
                str(row["id"]),
                outcome="stale",
                result_line=RESTART_RESULT,
                lease_token=None,
                now=timestamp,
            )
            if completed is not None:
                recovered += 1
        return recovered

    # ---------------------------------------------------------------- reads
    def count_active(self) -> int:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT COUNT(*) AS total FROM clone_workers"
                " WHERE status IN ('created', 'running')"
            ).fetchone()
        return int(row["total"] or 0) if row is not None else 0

    def _steps_for(self, connection: Any, clone_id: str) -> list[dict[str, Any]]:
        rows = connection.execute(
            "SELECT step_index, step_key, status, summary, started_at, finished_at"
            " FROM clone_worker_steps WHERE clone_id = ? ORDER BY step_index ASC",
            (clone_id,),
        ).fetchall()
        return [
            {
                "index": int(row["step_index"] or 0),
                "key": str(row["step_key"] or ""),
                "status": str(row["status"] or "pending"),
                "summary": str(row["summary"] or ""),
                "started_at": row["started_at"],
                "finished_at": row["finished_at"],
            }
            for row in rows
        ]

    def _serialize(
        self,
        row: dict[str, Any],
        *,
        now: str | datetime | None = None,
        steps: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        status = str(row.get("status") or "created")
        outcome = str(row.get("outcome") or "")
        if status not in CLONE_STATUSES:
            status = "deleted"
        active = status in ACTIVE_STATUSES
        started = _parse_time(row.get("started_at"))
        if active:
            end = (
                now.astimezone(timezone.utc)
                if isinstance(now, datetime)
                else (_parse_time(now) or datetime.now(timezone.utc))
            )
        else:
            end = _parse_time(row.get("finished_at") or row.get("deleted_at"))
        elapsed = (
            int(max(0.0, (end - started).total_seconds()))
            if started is not None and end is not None
            else 0
        )
        labels = {
            "finished": "Finished",
            "failed": "Failed",
            "budget": "Budget reached",
            "killed": "Killed",
            "stale": "Lease expired",
        }
        if active:
            state_label = "Starting" if status == "created" else "Running"
        else:
            state_label = labels.get(outcome, status.capitalize())
        budget = max(0, int(row.get("budget_cents") or 0))
        used = max(0, int(row.get("budget_used_cents") or 0))
        job_id = str(row.get("job_id") or "")
        return {
            "id": str(row.get("id") or ""),
            "user_id": str(row.get("owner_id") or ""),
            "owner_id": str(row.get("owner_id") or ""),
            "account_label": str(row.get("account_label") or row.get("owner_id") or ""),
            "job_id": job_id,
            "job_name": str(row.get("job_name") or ""),
            "scope": str(row.get("scope") or (f"{CLONE_KIND}:{job_id}" if job_id else CLONE_KIND)),
            "status": status,
            "outcome": outcome,
            "state_label": state_label,
            "active": active,
            "finish_line": str(row.get("finish_line") or FINISH_LINE),
            "budget_cents": budget,
            "budget_used_cents": used,
            "budget_line": f"{format_usd(used)} of {format_usd(budget)}",
            "result_line": str(row.get("result_line") or ""),
            "worker_id": str(row.get("worker_id") or ""),
            "lease_expires_at": row.get("lease_expires_at"),
            "created_at": row.get("created_at"),
            "started_at": row.get("started_at"),
            "finished_at": row.get("finished_at"),
            "deleted_at": row.get("deleted_at"),
            "updated_at": row.get("updated_at"),
            "elapsed_seconds": elapsed,
            **({"steps": steps} if steps is not None else {}),
        }

    def get_clone(
        self,
        clone_id: str,
        *,
        user_id: str | None = None,
        include_all: bool = False,
        include_steps: bool = False,
        now: str | datetime | None = None,
    ) -> dict[str, Any] | None:
        with closing(connect(self.path)) as connection:
            if user_id is not None and not include_all:
                row = connection.execute(
                    "SELECT * FROM clone_workers WHERE id = ? AND owner_id = ?",
                    (clone_id, user_id),
                ).fetchone()
            else:
                row = connection.execute(
                    "SELECT * FROM clone_workers WHERE id = ?", (clone_id,)
                ).fetchone()
            if row is None:
                return None
            steps = self._steps_for(connection, clone_id) if include_steps else None
        return self._serialize(dict(row), now=now, steps=steps)

    def list_clones(
        self,
        user_id: str,
        *,
        include_all: bool = False,
        recent_limit: int = RECENT_LIMIT,
        now: str | datetime | None = None,
    ) -> dict[str, Any]:
        with closing(connect(self.path)) as connection:
            if include_all:
                rows = connection.execute(
                    "SELECT * FROM clone_workers ORDER BY updated_at DESC, created_at DESC"
                ).fetchall()
            else:
                rows = connection.execute(
                    "SELECT * FROM clone_workers WHERE owner_id = ?"
                    " ORDER BY updated_at DESC, created_at DESC",
                    (user_id,),
                ).fetchall()
        active = [
            self._serialize(dict(row), now=now)
            for row in rows
            if str(row["status"]) in ACTIVE_STATUSES
        ]
        recent = [
            self._serialize(dict(row), now=now)
            for row in rows
            if str(row["status"]) not in ACTIVE_STATUSES
        ][: max(0, int(recent_limit))]
        return {
            "items": active + recent,
            "active": active,
            "recent": recent,
            "count": len(active),
            "active_count": len(active),
            "recent_count": len(recent),
            "total": len(active) + len(recent),
            "all": include_all,
            "settings": self.settings(),
        }

    def kill_clone(
        self,
        clone_id: str,
        *,
        user_id: str | None = None,
        include_all: bool = False,
        job_store: LongJobStore | None = None,
        now: str | datetime | None = None,
    ) -> dict[str, Any] | None:
        with closing(connect(self.path)) as connection:
            if user_id is not None and not include_all:
                row = connection.execute(
                    "SELECT * FROM clone_workers WHERE id = ? AND owner_id = ?",
                    (clone_id, user_id),
                ).fetchone()
            else:
                row = connection.execute(
                    "SELECT * FROM clone_workers WHERE id = ?", (clone_id,)
                ).fetchone()
        if row is None:
            return None
        if str(row["status"]) not in ACTIVE_STATUSES:
            return self.get_clone(clone_id, include_all=True, include_steps=True)
        job_id = str(row["job_id"] or "")
        owner_id = str(row["owner_id"] or "")
        if job_id:
            store = job_store or LongJobStore(self.path)
            store.request_stop(job_id, owner_id, include_all=True)
        completed = self.complete_clone(
            clone_id,
            outcome="killed",
            result_line=KILLED_MESSAGE,
            lease_token=None,
            now=now,
        )
        if completed is None:
            return self.get_clone(clone_id, include_all=True, include_steps=True)
        return self.get_clone(clone_id, include_all=True, include_steps=True)


# ------------------------------------------------------------ orchestration
def count_parallel_build_jobs(
    job_store: LongJobStore, *, now: str | datetime | None = None
) -> int:
    """How many accounts have a ready Builder build that can run in parallel."""
    timestamp = _stamp(now)
    with closing(connect(job_store.path)) as connection:
        rows = connection.execute(
            "SELECT DISTINCT l.user_id FROM long_jobs l"
            " WHERE l.kind = ? AND l.stop_requested = 0"
            " AND l.status IN ('running', 'paused')"
            " AND (l.worker_id IS NULL OR l.worker_id = ''"
            " OR l.lease_expires_at IS NULL OR l.lease_expires_at < ?)"
            " AND ((l.status = 'running' AND (l.next_attempt_at IS NULL"
            " OR l.next_attempt_at = '' OR l.next_attempt_at <= ?))"
            " OR (l.status = 'paused' AND l.next_attempt_at IS NOT NULL"
            " AND l.next_attempt_at != '' AND l.next_attempt_at <= ?))"
            " AND NOT EXISTS (SELECT 1 FROM long_jobs other"
            " WHERE other.user_id = l.user_id AND other.id != l.id"
            " AND other.status = 'running' AND other.worker_id != ''"
            " AND other.lease_expires_at >= ?)",
            (CLONE_KIND, timestamp, timestamp, timestamp, timestamp),
        ).fetchall()
    return sum(
        1
        for row in rows
        if job_store.background_enabled(str(row["user_id"]))
    )


def _wrap_handlers(
    handlers: dict[str, Callable[[dict[str, Any], dict[str, Any]], Any]],
    *,
    clone_store: CloneWorkerStore,
    clone_id: str,
    job_id: str,
    lease_token: str,
) -> dict[str, Callable[[dict[str, Any], dict[str, Any]], Any]]:
    def wrap(handler: Callable[[dict[str, Any], dict[str, Any]], Any]):
        def wrapped(job_row: dict[str, Any], step: dict[str, Any]) -> Any:
            step_index = int(step.get("index") or 0)
            step_key = str(step.get("key") or "")
            current = clone_store.get_clone(clone_id, include_all=True)
            if current is None or current["status"] != "running":
                raise StepPausedError("The clone stopped. Saved steps are kept.")
            if not clone_store.charge_budget(
                clone_id, step_cost_cents(step_key), lease_token=lease_token
            ):
                raise StepPausedError(BUDGET_MESSAGE)
            clone_store.note_step(
                clone_id,
                job_id=job_id,
                step_index=step_index,
                step_key=step_key,
                status="running",
            )
            try:
                outcome = handler(job_row, step)
            except Exception as exc:
                clone_store.note_step(
                    clone_id,
                    job_id=job_id,
                    step_index=step_index,
                    step_key=step_key,
                    status="failed",
                    summary=plain_error(exc),
                )
                raise
            summary = (
                str(outcome.get("summary") or "")
                if isinstance(outcome, dict)
                else ""
            )
            clone_store.note_step(
                clone_id,
                job_id=job_id,
                step_index=step_index,
                step_key=step_key,
                status="done",
                summary=summary,
            )
            return outcome

        return wrapped

    return {key: wrap(handler) for key, handler in handlers.items()}


def run_clone_job(
    database_path: str | Path,
    clone_id: str,
    claimed: dict[str, Any],
    lease_token: str,
    *,
    app: Any = None,
    handlers_factory: Callable[[dict[str, Any]], dict[str, Callable[..., Any]]] | None = None,
    lease_seconds: float = LEASE_SECONDS,
    renew_interval: float | None = None,
) -> dict[str, Any] | None:
    """Run exactly one claimed Builder job for one clone, then self-delete."""
    path = Path(database_path)
    job_store = LongJobStore(path)
    clone_store = CloneWorkerStore(path)
    clone_id = str(clone_id)
    job_id = str(claimed["id"])
    user_id = str(claimed["user_id"])
    worker_id = str(claimed.get("worker_id") or f"clone-{clone_id[:8]}")
    current = clone_store.get_clone(clone_id, include_all=True)
    if current is None or current["status"] != "running":
        return current
    try:
        if handlers_factory is None:
            from app.services.long_job_runners import build_handlers

            handlers = build_handlers(job_id, user_id, path, app=app)
        else:
            handlers = handlers_factory(claimed)
        wrapped = _wrap_handlers(
            handlers,
            clone_store=clone_store,
            clone_id=clone_id,
            job_id=job_id,
            lease_token=lease_token,
        )

        def renew_clone() -> bool:
            return clone_store.renew_lease(
                clone_id, lease_token, lease_seconds=lease_seconds
            )

        result = run_job(
            job_id,
            user_id,
            wrapped,
            database_path=path,
            track_active=True,
            worker_id=worker_id,
            lease_token=lease_token,
            lease_seconds=lease_seconds,
            renew_interval=renew_interval,
            lease_hook=renew_clone,
            run_kind="clone",
            is_clone=True,
            clone_id=clone_id,
            run_cost_estimate_cents=(
                int(current.get("budget_cents") or 0)
                if current is not None
                else None
            ),
        )
    except Exception as exc:  # noqa: BLE001 - keep the job paused, never loop
        logger.exception("Clone %s failed outside a step.", clone_id)
        try:
            job_store.pause_job(job_id, user_id, error=plain_error(exc))
        except Exception:  # noqa: BLE001
            pass
        result = job_store.get_job(job_id, user_id)

    job = result or job_store.get_job(job_id, user_id)
    status = str(job.get("status") or "") if job else ""
    error = str(job.get("error") or "") if job else ""
    steps_done = int(job.get("steps_done") or 0) if job else 0
    total_steps = int(job.get("total_steps") or 0) if job else 0
    if status == "finished":
        outcome = "finished"
        line = f"Finished {steps_done} of {total_steps} steps."
    elif "budget" in error.lower():
        outcome = "budget"
        line = (
            f"Budget ran out after {steps_done} of {total_steps} steps. "
            "The job is paused."
        )
    elif status == "paused" and job and job.get("stop_requested"):
        outcome = "killed"
        line = KILLED_MESSAGE
    else:
        outcome = "failed"
        line = error or f"Paused after {steps_done} of {total_steps} steps."
    completed = clone_store.complete_clone(
        clone_id,
        outcome=outcome,
        result_line=line,
        lease_token=lease_token,
    )
    if completed is not None:
        return completed
    # The owner killed or cleaned the clone while the step ran. Keep that result.
    return clone_store.get_clone(clone_id, include_all=True)


def spawn_clone_workers(
    database_path: str | Path,
    *,
    app: Any = None,
    max_new: int | None = None,
    lease_seconds: float = LEASE_SECONDS,
    worker_id: str | None = None,
    handlers_factory: Callable[[dict[str, Any]], dict[str, Callable[..., Any]]] | None = None,
    start_threads: bool = True,
    now: str | datetime | None = None,
    store: CloneWorkerStore | None = None,
) -> list[dict[str, Any]]:
    """Create clones only for real parallel Builder work, up to the cap."""
    path = Path(database_path)
    job_store = LongJobStore(path)
    clone_store = store or CloneWorkerStore(path)
    clone_store.recover_stale(
        now=now, job_store=job_store, active_ids=active_job_ids()
    )
    settings = clone_store.settings()
    if not settings["enabled"]:
        return []
    cap = int(settings["cap"])
    slots = max(0, cap - clone_store.count_active())
    if max_new is not None:
        slots = min(slots, max(0, int(max_new)))
    if slots <= 0:
        return []
    parallel = count_parallel_build_jobs(job_store, now=now)
    wanted = min(slots, max(0, parallel - 1))
    if wanted <= 0:
        return []
    base_worker = worker_id or f"clone-{uuid4().hex[:6]}"
    spawned: list[dict[str, Any]] = []
    for _ in range(wanted):
        clone_worker = f"{base_worker}-{uuid4().hex[:4]}"
        claimed = job_store.claim_next_job(
            kinds=(CLONE_KIND,),
            worker_id=clone_worker,
            lease_seconds=lease_seconds,
            now=now,
        )
        if claimed is None:
            break
        job_id = str(claimed["id"])
        user_id = str(claimed["user_id"])
        token = str(claimed.get("_lease_token") or "")
        job_name = str(claimed.get("name") or "Site build")
        guard = MoneyGuard(path)
        decision = guard.start(
            user_id=user_id,
            kind=CLONE_KIND,
            label=f"Clone build: {job_name}",
            estimate_cents=CLONE_ESTIMATE_CENTS,
            service="Builder clone",
        )
        if not decision["run"]:
            job_store.release_lease(job_id, token)
            # The account is over its money guard limit. Leave the job queued.
            break
        budget_cents = max(
            0,
            min(
                int(decision.get("job_limit_cents") or 0),
                int(decision.get("remaining_cents") or 0),
            ),
        )
        account_label = clone_store.account_label(user_id)
        clone = clone_store.create_clone(
            worker_id=clone_worker,
            owner_id=user_id,
            job_id="",
            job_name=job_name,
            account_label=account_label,
            budget_cents=budget_cents,
            money_job_id=decision.get("job_id"),
            finish_line=FINISH_LINE,
            lease_seconds=lease_seconds,
            now=now,
        )
        clone_id = str(clone["id"])
        running = clone_store.mark_running(
            clone_id,
            job_id=job_id,
            user_id=user_id,
            job_name=job_name,
            account_label=account_label,
            lease_token=token,
            lease_expires_at=str(
                claimed.get("lease_expires_at") or _time_plus(lease_seconds, now)
            ),
            budget_cents=budget_cents,
            money_job_id=decision.get("job_id"),
            now=now,
        )
        if running is None:
            job_store.release_lease(job_id, token)
            clone_store.discard_clone(clone_id)
            clone_store._finish_money_job(
                decision.get("job_id"),
                outcome="failed",
                budget_used=0,
                line="The clone could not start.",
            )
            continue
        if start_threads:
            thread = threading.Thread(
                target=run_clone_job,
                args=(path, clone_id, claimed, token),
                kwargs={
                    "app": app,
                    "handlers_factory": handlers_factory,
                    "lease_seconds": lease_seconds,
                },
                daemon=True,
                name=f"nexus-clone-{clone_id[:8]}",
            )
            thread.start()
            spawned.append(running)
        else:
            finished = run_clone_job(
                path,
                clone_id,
                claimed,
                token,
                app=app,
                handlers_factory=handlers_factory,
                lease_seconds=lease_seconds,
            )
            spawned.append(
                finished
                or clone_store.get_clone(clone_id, include_all=True)
                or running
            )
    return spawned


def process_clone_workers(
    database_path: str | Path,
    *,
    app: Any = None,
    max_new: int | None = None,
    lease_seconds: float = LEASE_SECONDS,
    worker_id: str | None = None,
    handlers_factory: Callable[[dict[str, Any]], dict[str, Callable[..., Any]]] | None = None,
    start_threads: bool = True,
    now: str | datetime | None = None,
    store: CloneWorkerStore | None = None,
) -> list[dict[str, Any]]:
    """One worker-loop pass that adapts or starts lean clone workers."""
    return spawn_clone_workers(
        database_path,
        app=app,
        max_new=max_new,
        lease_seconds=lease_seconds,
        worker_id=worker_id,
        handlers_factory=handlers_factory,
        start_threads=start_threads,
        now=now,
        store=store,
    )


__all__ = [
    "ACTIVE_STATUSES",
    "BUDGET_MESSAGE",
    "CLONE_KIND",
    "CLONE_SETTING_CAP",
    "CLONE_SETTING_ENABLED",
    "CloneWorkerStore",
    "DEFAULT_CAP",
    "FINISH_LINE",
    "MAX_CAP",
    "MIN_CAP",
    "count_parallel_build_jobs",
    "process_clone_workers",
    "run_clone_job",
    "spawn_clone_workers",
    "step_cost_cents",
]
