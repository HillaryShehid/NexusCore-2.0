"""Partner records and their interaction log."""

from __future__ import annotations

from functools import lru_cache
from typing import NoReturn

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from app.api.auth import AuthUser, get_current_user
from app.core.config import settings
from app.services.partner_store import PartnerStore

router = APIRouter(tags=["partners"], dependencies=[Depends(get_current_user)])


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


@lru_cache(maxsize=4)
def _store_for(path: str) -> PartnerStore:
    return PartnerStore(path)


def get_partner_store() -> PartnerStore:
    return _store_for(settings.database_path)


class PartnerCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    role: str = Field(min_length=1, max_length=80)
    contact: str = Field(min_length=1, max_length=200)
    status: str = Field(default="active", max_length=10)


class PartnerUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    role: str | None = Field(default=None, min_length=1, max_length=80)
    contact: str | None = Field(default=None, min_length=1, max_length=200)
    status: str | None = Field(default=None, max_length=10)


class PartnerOut(BaseModel):
    id: str
    name: str
    role: str
    contact: str
    status: str
    stage: str = ""
    email: str = ""
    city: str = ""
    lead_id: str | None = None
    last_contact_at: str | None = None
    sent_summary: str = ""
    built_site_id: str | None = None
    built_site_url: str = ""
    interaction_count: int
    last_interaction_on: str | None
    created_at: str
    updated_at: str


class InteractionCreate(BaseModel):
    occurred_on: str = Field(min_length=1, max_length=10)
    summary: str = Field(min_length=1, max_length=2000)


class InteractionOut(BaseModel):
    id: str
    partner_id: str
    occurred_on: str
    summary: str
    created_at: str


class PartnerDetailOut(PartnerOut):
    interactions: list[InteractionOut]


def _raise(exc: Exception) -> NoReturn:
    if isinstance(exc, LookupError):
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/partners", response_model=list[PartnerOut])
def list_partners(
    response: Response,
    store: PartnerStore = Depends(get_partner_store),
    user: AuthUser = Depends(get_current_user),
) -> list[PartnerOut]:
    _no_store(response)
    return [PartnerOut(**partner) for partner in store.list_partners(user.id)]


@router.post("/partners", response_model=PartnerOut, status_code=201)
def add_partner(
    payload: PartnerCreate,
    response: Response,
    store: PartnerStore = Depends(get_partner_store),
    user: AuthUser = Depends(get_current_user),
) -> PartnerOut:
    _no_store(response)
    try:
        partner = store.create_partner(
            name=payload.name,
            role=payload.role,
            contact=payload.contact,
            status=payload.status,
            user_id=user.id,
        )
    except ValueError as exc:
        _raise(exc)
    partner.pop("interactions", None)
    return PartnerOut(**partner)


@router.get("/partners/{partner_id}", response_model=PartnerDetailOut)
def get_partner(
    partner_id: str,
    response: Response,
    store: PartnerStore = Depends(get_partner_store),
    user: AuthUser = Depends(get_current_user),
) -> PartnerDetailOut:
    _no_store(response)
    partner = store.get_partner(partner_id, user.id)
    if partner is None:
        raise HTTPException(status_code=404, detail="That partner is not in your workspace.")
    return PartnerDetailOut(**partner)


@router.patch("/partners/{partner_id}", response_model=PartnerOut)
def change_partner(
    partner_id: str,
    payload: PartnerUpdate,
    response: Response,
    store: PartnerStore = Depends(get_partner_store),
    user: AuthUser = Depends(get_current_user),
) -> PartnerOut:
    _no_store(response)
    if not payload.model_fields_set:
        raise HTTPException(status_code=422, detail="Send something to change.")
    try:
        partner = store.update_partner(
            partner_id,
            name=payload.name,
            role=payload.role,
            contact=payload.contact,
            status=payload.status,
            user_id=user.id,
        )
    except (ValueError, LookupError) as exc:
        _raise(exc)
    partner.pop("interactions", None)
    return PartnerOut(**partner)


@router.delete("/partners/{partner_id}", status_code=204)
def remove_partner(
    partner_id: str,
    response: Response,
    store: PartnerStore = Depends(get_partner_store),
    user: AuthUser = Depends(get_current_user),
) -> None:
    _no_store(response)
    if not store.delete_partner(partner_id, user.id):
        raise HTTPException(status_code=404, detail="That partner is not in your workspace.")


@router.post(
    "/partners/{partner_id}/interactions",
    response_model=InteractionOut,
    status_code=201,
)
def add_interaction(
    partner_id: str,
    payload: InteractionCreate,
    response: Response,
    store: PartnerStore = Depends(get_partner_store),
    user: AuthUser = Depends(get_current_user),
) -> InteractionOut:
    _no_store(response)
    try:
        interaction = store.add_interaction(
            partner_id,
            occurred_on=payload.occurred_on,
            summary=payload.summary,
            user_id=user.id,
        )
    except (ValueError, LookupError) as exc:
        _raise(exc)
    return InteractionOut(**interaction)
