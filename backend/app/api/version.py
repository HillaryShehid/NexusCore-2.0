"""Read-only facts about the running backend process.

The frontend uses this to notice when the live backend is behind the pushed
code. Nothing here is a secret: only the app version, a short build id from the
host environment, the route count and the process start time.
"""

from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any, Mapping

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel

router = APIRouter(tags=["version"])

APP_VERSION = "0.1.0"
PROCESS_STARTED_AT = datetime.now(timezone.utc).isoformat()

# Host variables that already identify a build or commit. First non-empty wins.
BUILD_ENV_KEYS = (
    "RAILWAY_GIT_COMMIT_SHA",
    "RAILWAY_GIT_COMMIT",
    "RAILWAY_DEPLOYMENT_ID",
    "RENDER_GIT_COMMIT",
    "GIT_COMMIT_SHA",
    "SOURCE_VERSION",
    "HEROKU_SLUG_COMMIT",
    "BUILD_ID",
    "COMMIT_SHA",
)


def running_build_id(environ: Mapping[str, str] | None = None) -> str | None:
    """Return a short build or commit id when the host provides one."""
    source = os.environ if environ is None else environ
    for key in BUILD_ENV_KEYS:
        raw = (source.get(key) or "").strip()
        if raw:
            return raw[:12]
    return None


def _route_count(application: Any) -> int:
    try:
        paths = application.openapi().get("paths", {})
        return len(paths) if isinstance(paths, dict) else 0
    except Exception:  # noqa: BLE001 - a version answer must still arrive
        return 0


class VersionOut(BaseModel):
    app_version: str
    build: str | None
    route_count: int
    started_at: str


@router.get("/version", response_model=VersionOut)
def backend_version(request: Request, response: Response) -> VersionOut:
    response.headers["Cache-Control"] = "no-store"
    route_count = getattr(request.app.state, "route_count", None)
    if not isinstance(route_count, int) or route_count <= 0:
        route_count = _route_count(request.app)
    started_at = getattr(request.app.state, "started_at", PROCESS_STARTED_AT)
    return VersionOut(
        app_version=APP_VERSION,
        build=running_build_id(),
        route_count=route_count,
        started_at=str(started_at),
    )
