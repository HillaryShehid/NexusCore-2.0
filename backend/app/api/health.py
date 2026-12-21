"""A health answer that always arrives.

A host health check must be able to tell the new build from an older one, so
this endpoint always answers HTTP 200 with the database backend, whether it is
reachable, and how many accounts exist. It never returns a secret.
"""

import logging
from typing import Any

from fastapi import APIRouter

from app import db
from app.core.config import settings

logger = logging.getLogger("nexuscore.health")

router = APIRouter()


@router.get("/health", tags=["health"], response_model=None)
def health_check() -> dict[str, Any]:
    try:
        status, accounts = db.database_health_snapshot(settings.database_path)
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
