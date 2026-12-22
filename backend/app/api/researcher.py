"""Researcher API inside Nexus Business.

Routes live under /api/business/researcher and are scoped to the signed-in
owner account. The existing /api/research lead finder stays unchanged.
"""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from app.api.auth import AuthUser, get_current_user
from app.api.built_sites import get_built_site_store
from app.api.business import get_business_store
from app.core.config import settings
from app.services.built_site_store import BuiltSiteStore
from app.services.business_foundation_store import BusinessFoundationStore
from app.services import agentmail_service
from app.services.money_guard import (
    MoneyGuard,
    cost_guard_detail,
    estimate_job,
    public_cost,
)
from app.services.overpass import OverpassError
from app.services.researcher_outreach import (
    OutreachError,
    build_draft_for_lead,
    overview,
    refresh_lead_contacts,
    run_research,
    send_outreach,
)
from app.services.researcher_store import ResearcherStore

_EMAIL_PATTERN = re.compile(r"^[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+$")


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(
    prefix="/business/researcher",
    tags=["researcher"],
    dependencies=[Depends(get_current_user), Depends(_no_store)],
)


@lru_cache(maxsize=4)
def _store_for(path: str) -> ResearcherStore:
    return ResearcherStore(path)


def get_researcher_store() -> ResearcherStore:
    return _store_for(settings.database_path)


class RunIn(BaseModel):
    query: str = Field(min_length=3, max_length=200)
    limit: int = Field(default=5, ge=1, le=25)


class LeadEmailIn(BaseModel):
    email: str = Field(default="", max_length=254)


class OutreachIn(BaseModel):
    lead_ids: list[str] | None = None
    approve_cost: bool = False


@router.get("/leads")
def list_researcher_leads(
    store: ResearcherStore = Depends(get_researcher_store),
    built_store: BuiltSiteStore = Depends(get_built_site_store),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    return overview(user.id, store=store, built_store=built_store)


@router.post("/runs")
def start_research_run(
    payload: RunIn,
    store: ResearcherStore = Depends(get_researcher_store),
    business_store: BusinessFoundationStore = Depends(get_business_store),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        return run_research(
            user.id,
            payload.query,
            limit=payload.limit,
            database_path=store.path,
            store=store,
            business_store=business_store,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except OverpassError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/leads/approve-all")
def approve_all_leads(
    store: ResearcherStore = Depends(get_researcher_store),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    approved = store.approve_all(user.id)
    result = overview(user.id, store=store)
    result["approved"] = approved
    return result


@router.post("/leads/{lead_id}/approve")
def approve_lead(
    lead_id: str,
    store: ResearcherStore = Depends(get_researcher_store),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        return store.approve_lead(user.id, lead_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/leads/{lead_id}/remove")
def remove_lead(
    lead_id: str,
    store: ResearcherStore = Depends(get_researcher_store),
    business_store: BusinessFoundationStore = Depends(get_business_store),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        lead = store.get_lead(user.id, lead_id)
        removed = store.remove_lead(user.id, lead_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if lead.get("company_id"):
        try:
            company = business_store.get_company(user.id, str(lead["company_id"]))
            if company.get("status") == "new":
                business_store.update_company(
                    user.id, str(lead["company_id"]), {"status": "lost"}
                )
        except Exception:  # noqa: BLE001 - the lead is already removed
            pass
    return removed


@router.patch("/leads/{lead_id}")
def update_lead_email(
    lead_id: str,
    payload: LeadEmailIn,
    store: ResearcherStore = Depends(get_researcher_store),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    email = payload.email.strip().lower()
    if email and not _EMAIL_PATTERN.match(email):
        raise HTTPException(status_code=422, detail="Enter a valid email address.")
    try:
        return store.update_lead(user.id, lead_id, email=email)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/leads/{lead_id}/contacts")
def refresh_lead_contact_details(
    lead_id: str,
    store: ResearcherStore = Depends(get_researcher_store),
    business_store: BusinessFoundationStore = Depends(get_business_store),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    """Search public sources again for one lead's contact details."""
    try:
        return refresh_lead_contacts(
            user.id,
            lead_id,
            database_path=store.path,
            store=store,
            business_store=business_store,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/outreach")
def start_outreach(
    payload: OutreachIn,
    store: ResearcherStore = Depends(get_researcher_store),
    business_store: BusinessFoundationStore = Depends(get_business_store),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    candidates: list[dict[str, Any]] = []
    if payload.lead_ids:
        for lead_id in payload.lead_ids:
            try:
                lead = store.get_lead(user.id, lead_id)
            except LookupError:
                continue
            if lead.get("status") in {"approved", "queued"}:
                candidates.append(lead)
    else:
        candidates = store.list_leads(
            user.id, statuses=("approved", "queued"), limit=200
        )
    email_count = sum(
        1
        for lead in candidates
        if str(lead.get("email") or "").strip()
    )
    guard = MoneyGuard(store.path)
    decision: dict[str, Any] | None = None
    if email_count > 0 and agentmail_service.agentmail_configured():
        decision = guard.start(
            user_id=user.id,
            kind="outbound_email",
            label=f"Send {email_count} outreach email{'s' if email_count != 1 else ''}",
            estimate_cents=estimate_job("outbound_email", email_count),
            service="AgentMail",
            approve=bool(payload.approve_cost),
        )
        if not decision["run"]:
            raise HTTPException(status_code=409, detail=cost_guard_detail(decision))
    try:
        if decision is not None:
            with guard.tracking(decision) as job:
                result = send_outreach(
                    user.id,
                    payload.lead_ids,
                    database_path=store.path,
                    store=store,
                    business_store=business_store,
                )
                sent = int(result.get("sent") or 0)
                job["actual_cents"] = sent * 1
        else:
            result = send_outreach(
                user.id,
                payload.lead_ids,
                database_path=store.path,
                store=store,
                business_store=business_store,
            )
    except OutreachError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if decision is not None:
        result["cost"] = public_cost(
            {**decision, "status": "succeeded"},
            actual_cents=int(result.get("sent") or 0),
        )
    return result


@router.post("/leads/{lead_id}/build")
def build_from_lead(
    lead_id: str,
    store: ResearcherStore = Depends(get_researcher_store),
    business_store: BusinessFoundationStore = Depends(get_business_store),
    built_store: BuiltSiteStore = Depends(get_built_site_store),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        return build_draft_for_lead(
            user.id,
            lead_id,
            database_path=store.path,
            store=store,
            business_store=business_store,
            built_store=built_store,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/leads/{lead_id}/ack")
def acknowledge_alert(
    lead_id: str,
    store: ResearcherStore = Depends(get_researcher_store),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        return store.update_lead(user.id, lead_id, reply_alert="")
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
