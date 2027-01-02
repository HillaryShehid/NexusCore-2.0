"""Design skill pack API: read the pack and run the visual screenshot check."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from app.api.auth import AuthUser, get_current_user
from app.core.config import settings
from app.services.built_site_store import BuiltSiteStore
from app.services.design_skill import (
    public_design_skill,
    run_screenshot_fix_loop,
)

router = APIRouter(prefix="/design-skill", tags=["design-skill"])


def _database_path(request: Request) -> str:
    return str(
        getattr(request.app.state, "database_path", None) or settings.database_path
    )


class CheckIn(BaseModel):
    html: str | None = Field(default=None, max_length=400_000)
    site_id: str | None = Field(default=None, max_length=120)


@router.get("")
def get_design_skill(
    response: Response,
    user: AuthUser = Depends(get_current_user),
) -> dict:
    response.headers["Cache-Control"] = "no-store"
    return public_design_skill()


@router.post("/check")
async def check_design(
    payload: CheckIn,
    request: Request,
    response: Response,
    user: AuthUser = Depends(get_current_user),
) -> dict:
    """Run the real screenshot-and-fix loop on HTML or a saved build."""
    response.headers["Cache-Control"] = "no-store"
    html = payload.html
    site = None
    if payload.site_id:
        site = await run_in_threadpool(
            BuiltSiteStore(_database_path(request)).get,
            payload.site_id,
            user.id,
        )
        if site is None:
            raise HTTPException(status_code=404, detail="Built site not found.")
        html = str(site.get("html") or "")
    if not html or not html.strip():
        raise HTTPException(status_code=422, detail="Provide site_id or html to check.")
    report = await run_in_threadpool(run_screenshot_fix_loop, html)
    result = {key: value for key, value in report.items() if key != "fixed_html"}
    result["changed"] = report.get("fixed_html") != html
    result["fixed_html"] = report.get("fixed_html") if result["changed"] else None
    result["site_id"] = payload.site_id or ""
    return result
