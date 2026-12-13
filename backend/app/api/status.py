"""One honest answer to "is a model connected?".

The dashboard used to hard-code "gateway not connected" while the panel could
answer with a real model. This endpoint reports what the backend actually
knows: whether the key pool has usable keys, whether the single gateway in
.env is configured, and which one would answer.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from app.api.auth import AuthUser, get_current_user
from app.core.config import load_gateway_settings
from app.db import LOCAL_USER_ID
from app.services.nexus_router import NexusRouter, get_key_pool
from app.services.model_gateway import ModelGateway

router = APIRouter(tags=["status"])


def get_status_gateway(
    request: Request, user: AuthUser = Depends(get_current_user)
) -> ModelGateway:
    config = load_gateway_settings()
    local_owner = user.id == LOCAL_USER_ID and not request.app.state.auth_required
    return ModelGateway(
        base_url=config.base_url,
        api_key=config.api_key if local_owner else "",
        model=config.model,
        timeout_seconds=config.timeout_seconds,
    )


class StatusOut(BaseModel):
    model_connected: bool
    source: Literal["key_pool", "gateway", "none"]
    gateway_configured: bool
    active_keys: int
    total_keys: int
    last_provider: str | None


@router.get("/status", response_model=StatusOut)
def model_status(
    pool: NexusRouter = Depends(get_key_pool),
    gateway: ModelGateway = Depends(get_status_gateway),
) -> StatusOut:
    stats = pool.get_dashboard_stats()
    if stats["active_keys"] > 0:
        source: Literal["key_pool", "gateway", "none"] = "key_pool"
    elif gateway.configured:
        source = "gateway"
    elif pool.has_usable_keys():
        # Cooling keys are still keys: the next request can work.
        source = "key_pool"
    else:
        source = "none"

    return StatusOut(
        model_connected=source != "none",
        source=source,
        gateway_configured=gateway.configured,
        active_keys=stats["active_keys"],
        total_keys=stats["total_keys"],
        last_provider=stats["last_provider"],
    )
