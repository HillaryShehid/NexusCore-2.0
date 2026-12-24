"""Small backend worker loop for durable long jobs.

One background thread checks the database on a short interval. It claims a job
with a status and a lease, runs its steps, renews the lease while a step runs,
and releases the claim when the pass ends. A stale lease goes back to Paused
after a timeout. One job runs at a time for each account. The browser tab does
not take part, so closing it does not stop the work.
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

from app.services.long_jobs import (
    LEASE_SECONDS,
    MAX_TEMPORARY_ATTEMPTS,
    RETRY_BASE_SECONDS,
    RETRY_MAX_SECONDS,
    LongJobStore,
    active_job_ids,
    plain_error,
    run_job,
)

logger = logging.getLogger("nexuscore.long_jobs")

HandlersFactory = Callable[[dict[str, Any]], dict[str, Callable[..., Any]]]


def process_long_jobs_once(
    database_path: str | Path,
    *,
    app: Any = None,
    worker_id: str = "long-job-worker",
    handlers_factory: HandlersFactory | None = None,
    max_jobs: int = 1,
    lease_seconds: float = LEASE_SECONDS,
    renew_interval: float | None = None,
    now: str | None = None,
    max_attempts: int = MAX_TEMPORARY_ATTEMPTS,
    retry_base_seconds: float = RETRY_BASE_SECONDS,
    retry_max_seconds: float = RETRY_MAX_SECONDS,
    store: LongJobStore | None = None,
    recover_stale: bool = True,
) -> list[dict[str, Any] | None]:
    """Recover stale leases, claim ready jobs and run them in order."""
    job_store = store or LongJobStore(database_path)
    if recover_stale:
        job_store.recover_stalled(active_job_ids(), now=now)
    results: list[dict[str, Any] | None] = []
    for _ in range(max(1, int(max_jobs))):
        claimed = job_store.claim_next_job(
            worker_id=worker_id,
            lease_seconds=lease_seconds,
            now=now,
        )
        if claimed is None:
            break
        job_id = str(claimed["id"])
        user_id = str(claimed["user_id"])
        token = str(claimed.get("_lease_token") or "")
        if handlers_factory is None:
            from app.services.long_job_runners import build_handlers

            handlers = build_handlers(
                job_id, user_id, database_path, app=app
            )
        else:
            handlers = handlers_factory(claimed)
        try:
            if str(claimed.get("kind") or "") == "hosted_action":
                from app.services.browser_actions import run_browser_job

                result = run_browser_job(
                    job_id,
                    user_id,
                    database_path,
                    worker_id=worker_id,
                    lease_token=token,
                )
                results.append(result)
                continue
            result = run_job(
                job_id,
                user_id,
                handlers,
                database_path=database_path,
                track_active=True,
                worker_id=worker_id,
                lease_token=token,
                lease_seconds=lease_seconds,
                renew_interval=renew_interval,
                max_attempts=max_attempts,
                retry_base_seconds=retry_base_seconds,
                retry_max_seconds=retry_max_seconds,
            )
        except Exception as exc:  # noqa: BLE001 - keep the job paused, never loop
            logger.exception("Long job %s failed outside a step.", job_id)
            job_store.pause_job(job_id, user_id, error=plain_error(exc))
            job_store.release_lease(job_id, token)
            result = job_store.get_job(job_id, user_id)
        results.append(result)
    return results


def run_long_job_worker(
    stop: threading.Event,
    database_path: str | Path,
    *,
    app: Any = None,
    interval: float = 5.0,
    lease_seconds: float = LEASE_SECONDS,
    worker_id: str | None = None,
) -> None:
    """Poll for ready jobs until the app shuts down. No browser is needed."""
    name = worker_id or f"worker-{uuid4().hex[:8]}"
    store: LongJobStore | None = None
    clone_store = None
    while not stop.is_set():
        try:
            # Create the store once so an idle check does not rerun schema DDL.
            if store is None:
                store = LongJobStore(database_path)
            from app.services.clone_workers import spawn_clone_workers

            if clone_store is None:
                from app.services.clone_workers import CloneWorkerStore

                clone_store = CloneWorkerStore(database_path)
            spawn_clone_workers(
                database_path,
                app=app,
                lease_seconds=lease_seconds,
                worker_id=name,
                store=clone_store,
            )
            process_long_jobs_once(
                database_path,
                app=app,
                worker_id=name,
                lease_seconds=lease_seconds,
                store=store,
            )
        except Exception:  # pragma: no cover - the loop must keep running
            logger.exception("Long job worker pass failed.")
        stop.wait(max(0.2, float(interval)))


__all__ = ["process_long_jobs_once", "run_long_job_worker"]
