"""Owner audit rows, fix proposals and small safe job queue.

Every record is scoped to one user id. Callers check that the user is the
owner before they use these stores; the queries still filter by user id so one
account can never read or change another account's rows.
"""

from __future__ import annotations

import json
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.db import connect, initialize
from app.services.undo_store import record_undo as write_undo

AUDIT_STRING_MAX = 4000
PROPOSAL_RISKS = ("low", "medium", "high")
PROPOSAL_STATUSES = ("pending", "approved", "rejected")
JOB_KINDS = ("health_check", "refresh_knowledge")


class ProposalNotFound(LookupError):
    """No proposal with this id belongs to this account."""


class ProposalConflict(ValueError):
    """The proposal was already approved or rejected."""


class JobNotFound(LookupError):
    """No job with this id belongs to this account."""


class JobConflict(ValueError):
    """The job is not in the state the action needs."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _clean(value: str | None, label: str, limit: int, *, allow_empty: bool = False) -> str:
    cleaned = (value or "").strip()
    if not cleaned and not allow_empty:
        raise ValueError(f"Give the {label} a value.")
    if len(cleaned) > limit:
        raise ValueError(f"Keep the {label} under {limit} characters.")
    return cleaned


def _clamp(value: Any) -> Any:
    if isinstance(value, str):
        if len(value) > AUDIT_STRING_MAX:
            return value[:AUDIT_STRING_MAX] + "… [shortened]"
        return value
    if isinstance(value, dict):
        return {str(key): _clamp(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_clamp(item) for item in value]
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return _clamp(str(value))


def _dump(value: Any) -> str:
    return json.dumps(_clamp(value), ensure_ascii=False, sort_keys=True)


def _load(raw: Any) -> Any:
    if raw is None or raw == "":
        return None
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return None


class OwnerStore:
    """SQLite/libSQL-backed storage for owner actions, proposals and jobs."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        initialize(self.path)

    # ------------------------------------------------------------------ audit

    def audit(
        self,
        user_id: str,
        action: str,
        *,
        target: str = "",
        summary: str = "",
        before: Any = None,
        after: Any = None,
        status: str = "ok",
        created_at: str | None = None,
    ) -> int:
        clean_status = status if status in {"ok", "error", "blocked"} else "ok"
        timestamp = created_at or _now()
        with closing(connect(self.path)) as connection:
            cursor = connection.execute(
                "INSERT INTO owner_audit_log"
                " (user_id, action, target, summary, before_json, after_json,"
                " status, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    user_id,
                    _clean(action, "action", 80),
                    (target or "")[:200],
                    (summary or "")[:1000],
                    _dump(before),
                    _dump(after),
                    clean_status,
                    timestamp,
                ),
            )
            connection.commit()
            return int(cursor.lastrowid or 0)

    def list_audit(
        self, user_id: str, limit: int = 20
    ) -> list[dict[str, Any]]:
        capped = max(1, min(int(limit), 100))
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT id, user_id, action, target, summary, before_json,"
                " after_json, status, created_at"
                " FROM owner_audit_log WHERE user_id = ?"
                " ORDER BY id DESC LIMIT ?",
                (user_id, capped),
            ).fetchall()
        return [
            {
                "id": int(row["id"]),
                "user_id": row["user_id"],
                "action": row["action"],
                "target": row["target"],
                "summary": row["summary"],
                "before": _load(row["before_json"]),
                "after": _load(row["after_json"]),
                "status": row["status"],
                "created_at": row["created_at"],
            }
            for row in rows
        ]

    # -------------------------------------------------------------- proposals

    @staticmethod
    def _proposal(row: Any) -> dict[str, Any]:
        return {
            "id": row["id"],
            "title": row["title"],
            "reason": row["reason"],
            "exact_change": row["exact_change"],
            "risk": row["risk"],
            "status": row["status"],
            "decision_note": row["decision_note"],
            "decided_by": row["decided_by"],
            "decided_at": row["decided_at"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def create_proposal(
        self,
        user_id: str,
        *,
        title: str,
        reason: str,
        exact_change: str,
        risk: str,
    ) -> dict[str, Any]:
        clean_title = _clean(title, "proposal title", 200)
        clean_reason = _clean(reason, "reason", 2000)
        clean_change = _clean(exact_change, "exact change", 4000)
        clean_risk = (risk or "").strip().lower()
        if clean_risk not in PROPOSAL_RISKS:
            raise ValueError("Choose a risk level: low, medium or high.")
        proposal_id = f"fix_{uuid4().hex[:12]}"
        timestamp = _now()
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO fix_proposals"
                " (id, user_id, title, reason, exact_change, risk, status,"
                " decision_note, decided_by, decided_at, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, 'pending', '', NULL, NULL, ?, ?)",
                (
                    proposal_id,
                    user_id,
                    clean_title,
                    clean_reason,
                    clean_change,
                    clean_risk,
                    timestamp,
                    timestamp,
                ),
            )
            connection.commit()
        proposal = self.get_proposal(proposal_id, user_id)
        if proposal is None:  # pragma: no cover - the insert just succeeded
            raise RuntimeError("The proposal could not be read after saving.")
        return proposal

    def get_proposal(
        self, proposal_id: str, user_id: str
    ) -> dict[str, Any] | None:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT id, title, reason, exact_change, risk, status,"
                " decision_note, decided_by, decided_at, created_at, updated_at"
                " FROM fix_proposals WHERE id = ? AND user_id = ?",
                (proposal_id, user_id),
            ).fetchone()
        return self._proposal(row) if row is not None else None

    def list_proposals(
        self, user_id: str, *, status: str | None = None, limit: int = 100
    ) -> list[dict[str, Any]]:
        capped = max(1, min(int(limit), 200))
        query = (
            "SELECT id, title, reason, exact_change, risk, status,"
            " decision_note, decided_by, decided_at, created_at, updated_at"
            " FROM fix_proposals WHERE user_id = ?"
        )
        params: list[Any] = [user_id]
        clean_status = (status or "").strip().lower()
        if clean_status and clean_status != "all":
            if clean_status not in PROPOSAL_STATUSES:
                raise ValueError("Choose pending, approved, rejected or all.")
            query += " AND status = ?"
            params.append(clean_status)
        query += " ORDER BY created_at DESC, id DESC LIMIT ?"
        params.append(capped)
        with closing(connect(self.path)) as connection:
            rows = connection.execute(query, tuple(params)).fetchall()
        return [self._proposal(row) for row in rows]

    def decide_proposal(
        self,
        proposal_id: str,
        user_id: str,
        decision: str,
        *,
        note: str = "",
        decided_by: str | None = None,
    ) -> dict[str, Any]:
        clean_decision = (decision or "").strip().lower()
        if clean_decision not in {"approved", "rejected"}:
            raise ValueError("Choose approved or rejected.")
        clean_note = _clean(note, "decision note", 1000, allow_empty=True)
        current = self.get_proposal(proposal_id, user_id)
        if current is None:
            raise ProposalNotFound("Proposal not found.")
        if current["status"] != "pending":
            raise ProposalConflict(
                f"This proposal is already {current['status']} and cannot be changed."
            )
        timestamp = _now()
        with closing(connect(self.path)) as connection:
            cursor = connection.execute(
                "UPDATE fix_proposals SET status = ?, decision_note = ?,"
                " decided_by = ?, decided_at = ?, updated_at = ?"
                " WHERE id = ? AND user_id = ? AND status = 'pending'",
                (
                    clean_decision,
                    clean_note,
                    decided_by or user_id,
                    timestamp,
                    timestamp,
                    proposal_id,
                    user_id,
                ),
            )
            connection.commit()
        if cursor.rowcount != 1:
            raise ProposalConflict("This proposal was already decided.")
        updated = self.get_proposal(proposal_id, user_id)
        if updated is None:  # pragma: no cover - the update just succeeded
            raise ProposalNotFound("Proposal not found.")
        return updated

    # ------------------------------------------------------------------- jobs

    @staticmethod
    def _job(row: Any) -> dict[str, Any]:
        return {
            "id": row["id"],
            "user_id": row["user_id"],
            "kind": row["kind"],
            "title": row["title"],
            "status": row["status"],
            "attempts": int(row["attempts"] or 0),
            "last_error": row["last_error"],
            "result": _load(row["result_json"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "started_at": row["started_at"],
            "finished_at": row["finished_at"],
        }

    def create_job(
        self, user_id: str, *, kind: str, title: str = ""
    ) -> dict[str, Any]:
        clean_kind = (kind or "").strip().lower()
        if clean_kind not in JOB_KINDS:
            raise ValueError(
                "Allowed job kinds are: " + ", ".join(JOB_KINDS) + "."
            )
        default_titles = {
            "health_check": "Site health check",
            "refresh_knowledge": "Refresh knowledge documents",
        }
        clean_title = _clean(
            title or default_titles[clean_kind], "job title", 200
        )
        job_id = f"job_{uuid4().hex[:12]}"
        timestamp = _now()
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO owner_jobs"
                " (id, user_id, kind, title, status, attempts, last_error,"
                " result_json, created_at, updated_at, started_at, finished_at)"
                " VALUES (?, ?, ?, ?, 'queued', 0, NULL, 'null', ?, ?, NULL, NULL)",
                (job_id, user_id, clean_kind, clean_title, timestamp, timestamp),
            )
            connection.commit()
        job = self.get_job(job_id, user_id)
        if job is None:  # pragma: no cover - the insert just succeeded
            raise RuntimeError("The job could not be read after saving.")
        return job

    def get_job(self, job_id: str, user_id: str) -> dict[str, Any] | None:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT id, user_id, kind, title, status, attempts, last_error,"
                " result_json, created_at, updated_at, started_at, finished_at"
                " FROM owner_jobs WHERE id = ? AND user_id = ?",
                (job_id, user_id),
            ).fetchone()
        return self._job(row) if row is not None else None

    def list_jobs(
        self, user_id: str, *, limit: int = 20, failed_only: bool = False
    ) -> list[dict[str, Any]]:
        capped = max(1, min(int(limit), 100))
        query = (
            "SELECT id, user_id, kind, title, status, attempts, last_error,"
            " result_json, created_at, updated_at, started_at, finished_at"
            " FROM owner_jobs WHERE user_id = ?"
        )
        params: list[Any] = [user_id]
        if failed_only:
            query += " AND status = 'failed'"
        query += " ORDER BY created_at DESC, id DESC LIMIT ?"
        params.append(capped)
        with closing(connect(self.path)) as connection:
            rows = connection.execute(query, tuple(params)).fetchall()
        return [self._job(row) for row in rows]

    def claim_jobs(self, limit: int = 5) -> list[dict[str, Any]]:
        """Move queued jobs to running and return them for the worker."""
        capped = max(1, min(int(limit), 25))
        claimed: list[dict[str, Any]] = []
        changes: list[tuple[str, dict[str, Any], dict[str, Any]]] = []
        timestamp = _now()
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT id, user_id FROM owner_jobs WHERE status = 'queued'"
                " ORDER BY created_at ASC, id ASC LIMIT ?",
                (capped,),
            ).fetchall()
            for row in rows:
                before_row = connection.execute(
                    "SELECT * FROM owner_jobs WHERE id = ?", (row["id"],)
                ).fetchone()
                before = dict(before_row) if before_row is not None else None
                cursor = connection.execute(
                    "UPDATE owner_jobs SET status = 'running',"
                    " attempts = attempts + 1, started_at = ?, updated_at = ?"
                    " WHERE id = ? AND status = 'queued'",
                    (timestamp, timestamp, row["id"]),
                )
                if cursor.rowcount == 1:
                    detail = connection.execute(
                        "SELECT id, user_id, kind, title, status, attempts,"
                        " last_error, result_json, created_at, updated_at,"
                        " started_at, finished_at FROM owner_jobs WHERE id = ?",
                        (row["id"],),
                    ).fetchone()
                    if detail is not None:
                        claimed.append(self._job(detail))
                        if before is not None:
                            changes.append((str(row["id"]), before, dict(detail)))
            connection.commit()
        for job_id, before, after in changes:
            write_undo(
                str(before.get("user_id") or "local-owner"),
                self.path,
                entity_type="owner_job",
                entity_id=job_id,
                action="Started an owner job",
                old_state=before,
                new_state=after,
                where="Owner jobs",
            )
        return claimed

    def finish_job(
        self,
        job_id: str,
        *,
        ok: bool,
        result: Any = None,
        error: str | None = None,
    ) -> dict[str, Any] | None:
        timestamp = _now()
        clean_error = (error or "")[:1000] or None
        change: tuple[str, str, dict[str, Any], dict[str, Any]] | None = None
        with closing(connect(self.path)) as connection:
            before_row = connection.execute(
                "SELECT * FROM owner_jobs WHERE id = ?", (job_id,)
            ).fetchone()
            before = dict(before_row) if before_row is not None else None
            connection.execute(
                "UPDATE owner_jobs SET status = ?, result_json = ?,"
                " last_error = ?, updated_at = ?, finished_at = ?"
                " WHERE id = ? AND status = 'running'",
                (
                    "done" if ok else "failed",
                    json.dumps(result, ensure_ascii=False) if ok else "null",
                    None if ok else (clean_error or "The job did not complete."),
                    timestamp,
                    timestamp,
                    job_id,
                ),
            )
            row = connection.execute(
                "SELECT * FROM owner_jobs WHERE id = ?", (job_id,)
            ).fetchone()
            after = dict(row) if row is not None else None
            if before is not None and after is not None and before != after:
                change = (
                    str(before.get("user_id") or "local-owner"),
                    "Marked an owner job done" if ok else "Marked an owner job failed",
                    before,
                    after,
                )
            connection.commit()
        if change is not None:
            owner_id, action, before_state, after_state = change
            write_undo(
                owner_id,
                self.path,
                entity_type="owner_job",
                entity_id=job_id,
                action=action,
                old_state=before_state,
                new_state=after_state,
                where="Owner jobs",
            )
        return self._job(row) if row is not None else None

    def retry_job(self, job_id: str, user_id: str) -> dict[str, Any]:
        current = self.get_job(job_id, user_id)
        if current is None:
            raise JobNotFound("Job not found.")
        if current["status"] != "failed":
            raise JobConflict(
                f"Only failed jobs can be retried. This job is {current['status']}."
            )
        timestamp = _now()
        before_change: dict[str, Any] | None = None
        after_change: dict[str, Any] | None = None
        with closing(connect(self.path)) as connection:
            before_row = connection.execute(
                "SELECT * FROM owner_jobs WHERE id = ? AND user_id = ?",
                (job_id, user_id),
            ).fetchone()
            before = dict(before_row) if before_row is not None else None
            cursor = connection.execute(
                "UPDATE owner_jobs SET status = 'queued', last_error = NULL,"
                " result_json = 'null', updated_at = ?, finished_at = NULL"
                " WHERE id = ? AND user_id = ? AND status = 'failed'",
                (timestamp, job_id, user_id),
            )
            after_row = connection.execute(
                "SELECT * FROM owner_jobs WHERE id = ? AND user_id = ?",
                (job_id, user_id),
            ).fetchone()
            after = dict(after_row) if after_row is not None else None
            if before is not None and after is not None and before != after:
                before_change = before
                after_change = after
            connection.commit()
        if cursor.rowcount != 1:
            raise JobConflict("Only failed jobs can be retried.")
        if before_change is not None and after_change is not None:
            write_undo(
                user_id,
                self.path,
                entity_type="owner_job",
                entity_id=job_id,
                action="Requeued an owner job",
                old_state=before_change,
                new_state=after_change,
                where="Owner jobs",
            )
        updated = self.get_job(job_id, user_id)
        if updated is None:  # pragma: no cover
            raise JobNotFound("Job not found.")
        return updated
