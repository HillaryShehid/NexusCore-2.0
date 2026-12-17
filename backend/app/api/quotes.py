"""Public quote intake endpoint for the tzhhmsites website.

The endpoint is intentionally public and unauthenticated. It validates the
form, drops honeypot spam silently, applies a small per-IP and per-email rate
limit, saves a Business company and quote row for the owner, then starts the
background Nexus handling path (notification, customer reply, built-site draft).
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from app.api.business import get_business_store
from app.services.business_foundation_store import BusinessFoundationStore
from app.services.quote_intake import (
    clean_quote_payload,
    quote_rate_limiter,
    resolve_owner_user_id,
    start_quote_processing,
)

router = APIRouter(prefix="/quotes", tags=["quotes"])


class QuoteIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    email: str = Field(min_length=3, max_length=254)
    business_name: str = Field(min_length=1, max_length=160)
    need: str = Field(min_length=1, max_length=4000)
    budget: str | None = Field(default=None, max_length=120)
    phone: str | None = Field(default=None, max_length=80)
    # Honeypot: real visitors never see or fill this field.
    website: str | None = Field(default=None, max_length=200)


class QuoteSubmitOut(BaseModel):
    ok: bool = True
    id: str | None = None
    status: Literal["new", "ignored"] = "new"
    message: str


def _client_ip(request: Request) -> str:
    forwarded = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
    if forwarded:
        return forwarded
    return request.client.host if request.client else "unknown"


@router.post("", response_model=QuoteSubmitOut, status_code=201)
def submit_quote(
    payload: QuoteIn,
    request: Request,
    response: Response,
    store: BusinessFoundationStore = Depends(get_business_store),
) -> QuoteSubmitOut:
    response.headers["Cache-Control"] = "no-store"
    if (payload.website or "").strip():
        # Pretend success so bots do not learn what tripped the guard.
        return QuoteSubmitOut(
            ok=True,
            id=None,
            status="ignored",
            message="Thanks. Your quote request is in.",
        )
    try:
        cleaned = clean_quote_payload(payload.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    allowed, retry_after = quote_rate_limiter().allow(_client_ip(request), cleaned["email"])
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail="Too many quote requests. Please wait a few minutes and try again.",
            headers={"Retry-After": str(retry_after)},
        )

    owner_id = resolve_owner_user_id(store.path)
    quote = store.create_quote(owner_id, cleaned)
    start_quote_processing(quote["id"], owner_id, app=request.app)
    return QuoteSubmitOut(
        ok=True,
        id=quote["id"],
        status="new",
        message="Thanks. Your quote request is in. Nexus will reply by email shortly.",
    )
