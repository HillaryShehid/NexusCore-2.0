"""A health answer that always arrives.

A host health check must be able to tell the new build from an older one, so
this endpoint always answers HTTP 200 with the database backend, whether it is
reachable, and how many accounts exist. It never returns a secret.

The database check runs off the event loop with a short deadline. A slow or
stalled database makes this answer ``degraded``; it never makes ``/api/health``
itself hang.
"""

import asyncio
import logging
from typing import Any

from fastapi import APIRouter

from app import db
from app.core.config import settings

logger = logging.getLogger("nexuscore.health")

router = APIRouter()

# The health probe must stay cheaper than any page poll. A stalled database is
# reported as degraded after this short wait instead of holding the request.
HEALTH_DB_TIMEOUT_SECONDS = 2.5


def _snapshot() -> tuple[db.DatabaseStatus, int | None]:
    return db.database_health_snapshot(settings.database_path)


@router.get("/health", tags=["health"], response_model=None)
async def health_check() -> dict[str, Any]:
    try:
        # The executor future can be cancelled without waiting for a stalled
        # DB thread, so a slow database cannot hold this response.
        loop = asyncio.get_running_loop()
        status, accounts = await asyncio.wait_for(
            loop.run_in_executor(None, _snapshot), timeout=HEALTH_DB_TIMEOUT_SECONDS
        )
    except TimeoutError:
        logger.error("The database health check timed out.")
        status = db.DatabaseStatus(
            backend=db.database_backend(),
            connected=False,
            detail="The database health check timed out.",
        )
        accounts = None
    except Exception:  # noqa: BLE001 - health must always answer
        logger.exception("The database health check failed.")
        status = db.DatabaseStatus(
            backend=db.database_backend(),
            connected=False,
            detail="The database health check failed.",
        )
        accounts = None

    healthy = status.connected and accounts is not None
    payload: dict[str, Any] = {
        "status": "ok" if healthy else "degraded",
        "database": {
            "backend": status.backend,
            "connected": status.connected,
        },
        "accounts": accounts,
    }
    if status.detail:
        payload["database"]["detail"] = status.detail

    if not status.connected:
        logger.error(
            "Database health check failed (backend=%s): %s",
            status.backend,
            status.detail,
        )
    return payload
