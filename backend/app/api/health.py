import logging
from typing import Any

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app import db

logger = logging.getLogger("nexuscore.health")

router = APIRouter()


@router.get("/health", tags=["health"], response_model=None)
def health_check() -> dict[str, Any] | JSONResponse:
    status = db.database_health()
    payload: dict[str, Any] = {
        "status": "ok" if status.connected else "error",
        "database": {
            "backend": status.backend,
            "connected": status.connected,
        },
    }
    if status.detail:
        payload["database"]["detail"] = status.detail

    if not status.connected:
        logger.error(
            "Database health check failed (backend=%s): %s",
            status.backend,
            status.detail,
        )
        return JSONResponse(status_code=503, content=payload)
    return payload
