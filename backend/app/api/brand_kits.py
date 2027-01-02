"""Brand kit API: one sentence to name, logo, handles, posts, mockups and site."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from app.api.auth import AuthUser, get_current_user
from app.api.chat import get_gateway
from app.core.config import settings
from app.services.brand_kits import BrandKitStore, create_brand_kit
from app.services.plugins import ensure_plugin_enabled

router = APIRouter(prefix="/brand-kits", tags=["brand-kits"])


def _database_path(request: Request) -> str:
    return str(
        getattr(request.app.state, "database_path", None) or settings.database_path
    )


class BrandKitIn(BaseModel):
    one_liner: str = Field(min_length=3, max_length=300)


@router.get("")
def list_brand_kits(
    request: Request,
    response: Response,
    user: AuthUser = Depends(get_current_user),
) -> dict:
    response.headers["Cache-Control"] = "no-store"
    items = BrandKitStore(_database_path(request)).list_kits(user.id)
    return {"items": items, "count": len(items)}


@router.get("/{kit_id}")
def get_brand_kit(
    kit_id: str,
    request: Request,
    response: Response,
    user: AuthUser = Depends(get_current_user),
) -> dict:
    response.headers["Cache-Control"] = "no-store"
    kit = BrandKitStore(_database_path(request)).get_kit(kit_id, user.id)
    if kit is None:
        raise HTTPException(status_code=404, detail="Brand kit not found.")
    return kit


@router.post("", status_code=status.HTTP_201_CREATED)
async def make_brand_kit(
    payload: BrandKitIn,
    request: Request,
    response: Response,
    gateway=Depends(get_gateway),
    user: AuthUser = Depends(get_current_user),
) -> dict:
    response.headers["Cache-Control"] = "no-store"
    path = _database_path(request)
    await run_in_threadpool(ensure_plugin_enabled, path, user.id, "brand_kits")
    base = str(request.base_url).rstrip("/")
    try:
        return await run_in_threadpool(
            create_brand_kit,
            path,
            user.id,
            payload.one_liner,
            gateway=gateway,
            base_url=base,
        )
    except ValueError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
