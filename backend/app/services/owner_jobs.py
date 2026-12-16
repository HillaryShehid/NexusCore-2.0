"""Background worker for the owner's small safe job queue.

Only two allowlisted job kinds exist. A job never edits code, changes a
provider key or touches another account. The scheduler asks for queued jobs at
a short interval, so a retried job is picked up without a manual restart.
"""

from __future__ import annotations

import logging
import threading
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app import db
from app.db import connect
from app.services.knowledge_store import knowledge_store_for
from app.services.owner_store import OwnerStore

logger = logging.getLogger(__name__)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _run_health_check(_job: dict[str, Any]) -> dict[str, Any]:
    status = db.database_health()
    if not status.connected:
        raise RuntimeError(status.detail or "The database is not reachable.")
    with closing(connect(_job.get("database_path", ""))) as connection:
        connection.execute("SELECT 1").fetchone()
    return {
        "checked_at": _now(),
        "backend": status.backend,
        "database_connected": True,
    }


def _run_refresh_knowledge(job: dict[str, Any], database_path: str) -> dict[str, Any]:
    store = knowledge_store_for(database_path)
    documents = store.list_documents(job["user_id"])
    return {
        "refreshed_at": _now(),
        "documents": len(documents),
        "slugs": [row["slug"] for row in documents],
    }


def _run_job(job: dict[str, Any], database_path: str) -> dict[str, Any]:
    kind = job.get("kind")
    if kind == "health_check":
        return _run_health_check({**job, "database_path": database_path})
    if kind == "refresh_knowledge":
        return _run_refresh_knowledge(job, database_path)
    raise RuntimeError(f"Unsupported job kind: {kind}")


def process_owner_jobs(
    database_path: str | Path,
    *,
    limit: int = 5,
    store: OwnerStore | None = None,
) -> list[dict[str, Any]]:
    """Run up to `limit` queued jobs once and return the finished rows."""
    path = str(database_path)
    store = store or OwnerStore(path)
    finished: list[dict[str, Any]] = []
    for job in store.claim_jobs(limit=limit):
        try:
            result = _run_job(job, path)
        except Exception as exc:  # noqa: BLE001 - a failed job must not stop the worker
            logger.warning("Owner job %s failed: %s", job.get("id"), type(exc).__name__)
            row = store.finish_job(
                job["id"], ok=False, error=str(exc) or type(exc).__name__
            )
        else:
            row = store.finish_job(job["id"], ok=True, result=result)
        if row is not None:
            finished.append(row)
    return finished


def run_owner_job_scheduler(
    stop: threading.Event,
    database_path: str | Path,
    *,
    interval: float = 5.0,
) -> None:
    """Poll the small safe queue until the app shuts down."""
    store: OwnerStore | None = None
    while not stop.is_set():
        try:
            # Create the store once so an idle poll never reruns schema DDL.
            if store is None:
                store = OwnerStore(database_path)
            process_owner_jobs(database_path, store=store)
        except Exception:  # pragma: no cover - worker must keep running
            logger.exception("Owner job worker pass failed.")
        stop.wait(max(0.5, float(interval)))
