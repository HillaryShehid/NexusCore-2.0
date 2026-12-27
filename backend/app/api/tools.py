"""Owner settings and health checks for self-hosted GPU tools."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from app.api.auth import AuthUser, get_current_user
from app.core.config import settings
from app.services import omnivoice

router = APIRouter(prefix="/tools", tags=["tools"])


def _path(request: Request) -> str:
    return str(getattr(request.app.state, "database_path", None) or settings.database_path)


class OmniSettingsIn(BaseModel):
    url: str = Field(default="", max_length=500)
    api_key: str | None = Field(default=None, max_length=300)


@router.get("/omni/voice/status")
def omni_status(request: Request, response: Response, user: AuthUser = Depends(get_current_user)) -> dict:
    response.headers["Cache-Control"] = "no-store"
    return omnivoice.status(_path(request), user.id)


@router.put("/omni/voice/settings")
def omni_settings(
    payload: OmniSettingsIn,
    request: Request,
    response: Response,
    user: AuthUser = Depends(get_current_user),
) -> dict:
    response.headers["Cache-Control"] = "no-store"
    try:
        return omnivoice.save(
            _path(request), user.id, url=payload.url, api_key=payload.api_key
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/omni/voice/health")
def omni_health(request: Request, response: Response, user: AuthUser = Depends(get_current_user)) -> dict:
    response.headers["Cache-Control"] = "no-store"
    return omnivoice.status(_path(request), user.id, check=True)


@router.get("/omni/voice/audio/{clip_id}")
def omni_audio(
    clip_id: str,
    request: Request,
    user: AuthUser = Depends(get_current_user),
) -> Response:
    clip: dict[str, Any] | None = omnivoice.get_clip(_path(request), user.id, clip_id)
    if clip is None:
        raise HTTPException(status_code=404, detail="That voice clip was not found.")
    return Response(
        content=bytes(clip.get("content") or b""),
        media_type=str(clip.get("mime_type") or "audio/mpeg"),
        headers={"Cache-Control": "private, max-age=3600"},
    )
