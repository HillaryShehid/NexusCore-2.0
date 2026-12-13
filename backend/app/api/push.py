"""Web Push subscription endpoints.

Both the public key and the subscription changes require the existing account
session. The public key is still safe to expose; the session check keeps the
feature scoped to the signed-in person and matches the rest of the API.
"""

from __future__ import annotations

from functools import lru_cache

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator

from app.api.auth import AuthUser, get_current_user
from app.core.config import settings
from app.services.push_service import public_push_key, push_enabled
from app.services.push_store import PushStore

router = APIRouter(prefix="/push", tags=["push"])


@lru_cache(maxsize=8)
def _store_for(path: str) -> PushStore:
    return PushStore(path)


def get_push_store() -> PushStore:
    return _store_for(settings.database_path)


class PushKeyOut(BaseModel):
    enabled: bool
    public_key: str | None = None


class PushEndpointIn(BaseModel):
    endpoint: str = Field(min_length=1, max_length=2048)

    @field_validator("endpoint")
    @classmethod
    def must_be_https(cls, value: str) -> str:
        if not value.startswith("https://"):
            raise ValueError("A push endpoint must be an https:// URL.")
        return value


class PushKeysIn(BaseModel):
    p256dh: str = Field(min_length=1, max_length=200)
    auth: str = Field(min_length=1, max_length=100)


class PushSubscriptionIn(PushEndpointIn):
    keys: PushKeysIn


@router.get("/public-key", response_model=PushKeyOut)
def get_public_key(user: AuthUser = Depends(get_current_user)) -> PushKeyOut:
    return PushKeyOut(enabled=push_enabled(), public_key=public_push_key())


@router.post("/subscribe", status_code=204)
def subscribe(
    payload: PushSubscriptionIn,
    user: AuthUser = Depends(get_current_user),
    store: PushStore = Depends(get_push_store),
) -> None:
    if not push_enabled():
        raise HTTPException(
            status_code=503,
            detail="Phone ringing is not configured on this server.",
        )
    store.save(
        user_id=user.id,
        endpoint=payload.endpoint,
        p256dh=payload.keys.p256dh,
        auth=payload.keys.auth,
    )


@router.delete("/subscribe", status_code=204)
def unsubscribe(
    payload: PushEndpointIn,
    user: AuthUser = Depends(get_current_user),
    store: PushStore = Depends(get_push_store),
) -> None:
    store.delete(payload.endpoint, user.id)
