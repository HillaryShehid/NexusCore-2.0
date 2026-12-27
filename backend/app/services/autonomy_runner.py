"""Master autonomy switch: a real per-account background pipeline loop.

The switch is stored in ``account_dials.autonomy_enabled``. Turning it on starts
one daemon thread for that account. The thread runs the existing no-prompt
pipeline (discover, contacts, outreach, replies, Partners and Builder handoff)
under the current dial caps, then repeats every 15 minutes while the switch is
still on. Turning it off stops the next pass; a pass already running is allowed
to finish. Nothing here fakes work: if AgentMail or a model gateway is missing,
the status endpoint reports it and the pipeline logs the honest reason.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from datetime import datetime, timezone
from typing import Any

from app.services import account_dials, agentmail_service, pipeline_store
from app.services.auto_pipeline import run_pipeline_pass

logger = logging.getLogger(__name__)

DEFAULT_INTERVAL_SECONDS = 900.0


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _interval_seconds() -> float:
    try:
        value = float(os.environ.get("NEXUS_AUTONOMY_INTERVAL_SECONDS", DEFAULT_INTERVAL_SECONDS))
    except (TypeError, ValueError):
        value = DEFAULT_INTERVAL_SECONDS
    return max(2.0, min(value, 6 * 3600.0))


def _threads(app: Any) -> dict[str, threading.Thread]:
    threads = getattr(app.state, "autonomy_threads", None)
    if threads is None:
        threads = {}
        app.state.autonomy_threads = threads
    return threads


def _running(app: Any) -> set[str]:
    running = getattr(app.state, "autonomy_running", None)
    if running is None:
        running = set()
        app.state.autonomy_running = running
    return running


def _started(app: Any) -> dict[str, str]:
    started = getattr(app.state, "autonomy_started", None)
    if started is None:
        started = {}
        app.state.autonomy_started = started
    return started


def _last_result(app: Any) -> dict[str, dict[str, Any]]:
    last = getattr(app.state, "autonomy_last_result", None)
    if last is None:
        last = {}
        app.state.autonomy_last_result = last
    return last


def _gateway(app: Any, user_id: str) -> Any:
    try:
        from app.services.sale_watch import build_gateway_for_user

        return build_gateway_for_user(app, user_id)
    except Exception:  # noqa: BLE001 - discovery and email still run without a model
        logger.exception("Could not build a model gateway for the autonomy loop.")
        return None


def _loop(app: Any, path: str, user_id: str, *, first_force_discovery: bool) -> None:
    running = _running(app)
    started = _started(app)
    last = _last_result(app)
    first = first_force_discovery
    try:
        while account_dials.autonomy_enabled(path, user_id):
            started[user_id] = _now()
            try:
                settings = pipeline_store.get_pipeline_settings(path)
                if settings.get("paused"):
                    last[user_id] = {
                        "at": _now(),
                        "status": "paused",
                        "summary": "The pipeline is paused in settings. No jobs ran.",
                    }
                else:
                    summary = run_pipeline_pass(
                        path,
                        user_id=user_id,
                        gateway=_gateway(app, user_id),
                        discover=True,
                        force_discovery=first,
                        poll_replies=True,
                        send=True,
                        build=True,
                        sync_partners=True,
                    )
                    first = False
                    last[user_id] = {
                        "at": _now(),
                        "status": str(summary.get("status") or "ran"),
                        "summary": "One full autonomous pass finished.",
                    }
            except Exception as exc:  # noqa: BLE001 - one bad pass must not kill the switch
                logger.exception("Autonomous pass failed for %s", user_id)
                last[user_id] = {
                    "at": _now(),
                    "status": "error",
                    "summary": str(exc)[:200] or "The pass failed.",
                }
            deadline = time.monotonic() + _interval_seconds()
            while time.monotonic() < deadline:
                if not account_dials.autonomy_enabled(path, user_id):
                    break
                time.sleep(min(1.0, max(0.0, deadline - time.monotonic())))
    finally:
        running.discard(user_id)
        started.pop(user_id, None)
        threads = _threads(app)
        if threads.get(user_id) is threading.current_thread():
            threads.pop(user_id, None)


def start_loop(
    app: Any,
    path: str,
    user_id: str,
    *,
    first_force_discovery: bool = True,
) -> bool:
    """Start the account loop if it is not already running."""
    threads = _threads(app)
    existing = threads.get(user_id)
    if existing is not None and existing.is_alive():
        return False
    thread = threading.Thread(
        target=_loop,
        args=(app, str(path), user_id),
        kwargs={"first_force_discovery": first_force_discovery},
        daemon=True,
        name=f"nexus-autonomy-{user_id[:12]}",
    )
    threads[user_id] = thread
    _running(app).add(user_id)
    thread.start()
    return True


def set_enabled(app: Any, path: str, user_id: str, enabled: bool) -> dict[str, Any]:
    """Persist the switch and start the loop when it turns on."""
    saved = account_dials.save_dials(path, user_id, autonomy_enabled=bool(enabled))
    if enabled:
        start_loop(app, path, user_id)
    return saved


def resume_enabled(app: Any, path: str) -> int:
    """On backend startup, resume every account whose switch is still on."""
    started = 0
    try:
        users = account_dials.autonomy_enabled_users(path)
    except Exception:  # noqa: BLE001 - startup must continue
        return 0
    for user_id in users:
        try:
            if start_loop(app, path, user_id, first_force_discovery=False):
                started += 1
        except Exception:  # noqa: BLE001 - one account must not stop startup
            logger.exception("Could not resume autonomy for %s", user_id)
    return started


def status(app: Any, path: str, user_id: str) -> dict[str, Any]:
    """Return the honest live state for the master switch panel."""
    dials = account_dials.get_dials(path, user_id)
    enabled = bool(dials["autonomy_enabled"])
    thread = _threads(app).get(user_id)
    running = bool(
        user_id in _running(app) and thread is not None and thread.is_alive()
    )
    jobs = pipeline_store.list_jobs(path, user_id, limit=10)
    settings = pipeline_store.get_pipeline_settings(path)
    current_job = jobs[0] if jobs else None
    last_sent = 0
    try:
        last_sent = int(pipeline_store.sent_today(path, user_id))
    except Exception:  # noqa: BLE001 - honest zero if the table is not ready
        last_sent = 0
    gateway_ready = False
    try:
        gateway = _gateway(app, user_id)
        gateway_ready = bool(gateway is not None and getattr(gateway, "configured", False))
    except Exception:  # noqa: BLE001
        gateway_ready = False
    email_ready = bool(agentmail_service.agentmail_configured())
    unavailable: list[str] = []
    if not email_ready:
        unavailable.append(
            "Outreach email cannot send: AgentMail is not configured on this server."
        )
    if not gateway_ready:
        unavailable.append(
            "Draft writing and Builder handoff need a configured model gateway."
        )
    if settings.get("paused"):
        unavailable.append("The pipeline is paused in Pipeline settings.")
    elif settings.get("sending_paused"):
        unavailable.append("Outreach sending is paused in Pipeline settings.")
    return {
        "enabled": enabled,
        "running": running,
        "state": "on" if enabled else "off",
        "started_at": _started(app).get(user_id, "") if running else "",
        "last_result": _last_result(app).get(user_id),
        "current_job": current_job,
        "activity": [
            {
                "id": job.get("id"),
                "job_type": job.get("job_type"),
                "title": job.get("title"),
                "status": job.get("status"),
                "summary": job.get("summary"),
                "created_at": job.get("created_at"),
            }
            for job in jobs
        ],
        "caps": {
            "work_level": dials["work_level"],
            "work_label": dials["work"]["label"],
            "work_note": dials["work"]["note"],
            "money_cap_usd": dials["money_cap_usd"],
            "people_cap": dials["people_cap"],
            "sent_today": last_sent,
            "pipeline_daily_cap": settings.get("daily_send_cap"),
        },
        "checks": {
            "email_ready": email_ready,
            "gateway_ready": gateway_ready,
            "pipeline_paused": bool(settings.get("paused")),
            "sending_paused": bool(settings.get("sending_paused")),
        },
        "unavailable": unavailable,
        "interval_seconds": int(_interval_seconds()),
        "note": (
            "The switch runs the existing no-prompt pipeline on this server. "
            "Money above your cap still waits for your approval; templates that need a "
            "missing service are listed above."
        ),
    }
