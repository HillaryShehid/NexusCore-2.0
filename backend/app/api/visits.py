"""Private visitor dashboard API and the public first-party hit endpoint."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field

from app.api.auth import AuthUser, get_current_user
from app.core.config import settings
from app.services import site_visits

router = APIRouter(prefix="/visits", tags=["visits"])
public_router = APIRouter(tags=["visits-public"])


def _path(request: Request) -> str:
    return str(getattr(request.app.state, "database_path", None) or settings.database_path)


class VisitHitIn(BaseModel):
    site_id: str = Field(default="", max_length=80)
    worker_name: str = Field(default="", max_length=80)


@public_router.post("/public/visits")
def public_visit_hit(
    payload: VisitHitIn,
    request: Request,
    response: Response,
) -> dict[str, Any]:
    """Count one page load from a published site Worker. No auth, no cookie."""
    response.headers["Cache-Control"] = "no-store"
    recorded = site_visits.record_visit(
        _path(request), site_id=payload.site_id.strip(), worker_name=payload.worker_name.strip()
    )
    if recorded is None:
        return {"recorded": False}
    return {"recorded": True}


@router.get("")
def get_visits(
    request: Request,
    response: Response,
    days: int = 30,
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    return site_visits.summary(_path(request), user.id, days=days)
