"""Researcher API inside Nexus Business.

Routes live under /api/business/researcher and are scoped to the signed-in
owner account. The existing /api/research lead finder stays unchanged.
"""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Any
from uuid import uuid4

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
from app.services.long_job_runners import build_handlers
from app.services.long_jobs import INLINE_LEASE_SECONDS, LongJobStore, run_job
from app.services.run_log import RunLogStore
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


def _record_inline_run(path: str, user_id: str, job_id: str) -> None:
    """Write one short run record for an inline Researcher job."""
    try:
        job = LongJobStore(path).get_job(job_id, user_id)
        RunLogStore(path).record_job_run(user_id, job)
    except Exception:  # noqa: BLE001 - a run log error must not undo the job
        pass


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
    job_store = LongJobStore(store.path)
    job = job_store.create_job(
        user.id,
        "research_sweep",
        f"Research: {payload.query.strip()[:100]}",
        prompt=payload.query.strip(),
        customer=payload.query.strip()[:140],
        steps=[
            {"key": "research", "title": "Find and save matching leads"},
        ],
        meta={"query": payload.query.strip(), "limit": payload.limit},
    )
    job_id = job["id"]
    if job_store.claim_job(
        job_id,
        worker_id=f"inline-{uuid4().hex[:8]}",
        lease_seconds=INLINE_LEASE_SECONDS,
        require_background=False,
    ) is None:
        job_store.delete_job(job_id, user.id)
        raise HTTPException(
            status_code=409,
            detail="Another job is already running for this account. Wait for it to finish.",
        )
    try:
        result = run_research(
            user.id,
            payload.query,
            limit=payload.limit,
            database_path=store.path,
            store=store,
            business_store=business_store,
        )
        weak = int(result.get("weak_found") or 0)
        created = int(result.get("created") or 0)
        existing = int(result.get("existing") or 0)
        job_store.mark_step_done(
            job_id,
            user.id,
            index=0,
            result={
                "found": int(result.get("found") or 0),
                "weak_found": weak,
                "created": created,
                "existing": existing,
                "blocked": int(result.get("blocked") or 0),
            },
            summary=(
                f"Found {weak} weak or missing websites. Added {created} new lead"
                f"{'s' if created != 1 else ''}; {existing} already saved."
            ),
        )
        job_store.finish_job(job_id, user.id)
        return result
    except ValueError as exc:
        job_store.mark_step_failed(job_id, user.id, index=0, error=str(exc))
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except OverpassError as exc:
        job_store.mark_step_failed(job_id, user.id, index=0, error=str(exc))
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - leave a plain reason on the job
        job_store.mark_step_failed(job_id, user.id, index=0, error=str(exc))
        raise
    finally:
        _record_inline_run(store.path, user.id, job_id)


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
        lead = store.get_lead(user.id, lead_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    job_store = LongJobStore(store.path)
    job = job_store.create_job(
        user.id,
        "contact_sweep",
        f"Contact sweep: {str(lead.get('name') or 'lead')[:100]}",
        customer=str(lead.get("name") or "")[:140],
        steps=[
            {
                "key": f"contact:{lead_id}",
                "title": f"Find contact details for {str(lead.get('name') or 'lead')[:80]}",
            }
        ],
        meta={"lead_id": lead_id},
    )
    job_id = job["id"]
    if job_store.claim_job(
        job_id,
        worker_id=f"inline-{uuid4().hex[:8]}",
        lease_seconds=INLINE_LEASE_SECONDS,
        require_background=False,
    ) is None:
        job_store.delete_job(job_id, user.id)
        raise HTTPException(
            status_code=409,
            detail="Another job is already running for this account. Wait for it to finish.",
        )
    try:
        result = refresh_lead_contacts(
            user.id,
            lead_id,
            database_path=store.path,
            store=store,
            business_store=business_store,
        )
    except LookupError as exc:
        job_store.mark_step_failed(job_id, user.id, index=0, error=str(exc))
        _record_inline_run(store.path, user.id, job_id)
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - leave a plain reason on the job
        job_store.mark_step_failed(job_id, user.id, index=0, error=str(exc))
        _record_inline_run(store.path, user.id, job_id)
        raise
    emails = result.get("emails") or (
        [result.get("email")] if result.get("email") else []
    )
    emails = [item for item in emails if item]
    form = bool(result.get("contact_form_url") or result.get("contact_page_url"))
    if emails:
        summary = f"Found {len(emails)} public email address{'es' if len(emails) != 1 else ''}."
    elif form:
        summary = "No public email found. Contact form is ready on the lead."
    else:
        summary = "No email found yet. Check the other contact routes on the lead."
    job_store.mark_step_done(
        job_id,
        user.id,
        index=0,
        result={"lead_id": lead_id, "emails": len(emails), "contact_form": form},
        summary=summary,
    )
    job_store.finish_job(job_id, user.id)
    _record_inline_run(store.path, user.id, job_id)
    return result


def _aggregate_outreach_job(
    job_store: LongJobStore, store: ResearcherStore, user_id: str, job_id: str
) -> dict[str, Any]:
    job = job_store.get_job(job_id, user_id)
    totals = {
        "sent": 0,
        "queued": 0,
        "failed": 0,
        "skipped": 0,
        "manual": 0,
        "paused": 0,
    }
    failed_errors: list[str] = []
    if job is not None:
        for step in job["steps"]:
            result = step.get("result")
            if isinstance(result, dict):
                counts = result.get("counts") if isinstance(result.get("counts"), dict) else {}
                used = False
                for key in totals:
                    if key in counts:
                        totals[key] += int(counts.get(key) or 0)
                        used = True
                if not used and result.get("skipped"):
                    totals["skipped"] += int(result.get("skipped") or 0)
            if step.get("status") == "failed":
                totals["failed"] += 1
                if step.get("error"):
                    failed_errors.append(str(step["error"]))
    parts: list[str] = []
    if totals["sent"]:
        parts.append(
            f"Sent {totals['sent']} outreach email{'s' if totals['sent'] != 1 else ''}."
        )
    if totals["manual"]:
        verb = "has" if totals["manual"] == 1 else "have"
        parts.append(
            f"{totals['manual']} lead{'s' if totals['manual'] != 1 else ''} {verb} no email; "
            "use the contact form, phone or social page shown on the card."
        )
    if totals["skipped"]:
        parts.append(
            f"{totals['skipped']} address{'es were' if totals['skipped'] != 1 else ' was'} "
            "already emailed."
        )
    if totals["queued"]:
        parts.append(f"{totals['queued']} queued for the next sending window.")
    if totals["failed"]:
        parts.append(
            f"{totals['failed']} email{'s' if totals['failed'] != 1 else ''} failed."
        )
    note = ""
    if job is not None and job["status"] == "paused":
        note = f"Paused after step {job['steps_done']} of {job['total_steps']}."
    if parts:
        joined = " ".join(parts)
        if note:
            note = f"{note} {joined}"
        else:
            note = ("" if totals["sent"] else "No email was sent. ") + joined
    if failed_errors:
        note = f"{note} {failed_errors[0]}".strip()
    return {
        **totals,
        "note": note,
        "quota": store.quota(user_id),
        "leads": store.list_leads(user_id),
    }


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
        candidates = list(
            reversed(
                store.list_leads(user.id, statuses=("approved", "queued"), limit=200)
            )
        )
    email_count = sum(
        1 for lead in candidates if str(lead.get("email") or "").strip()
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
        from app.services.account_dials import people_cap, people_sent_today

        cap = people_cap(store.path, user.id)
        sent_today = people_sent_today(store.path, user.id)
        planned = len(candidates)
        if cap > 0 and sent_today + planned > cap:
            line = (
                f"People dial cap: {sent_today} of {cap} people contacted today, and this campaign "
                f"has {planned} more. Raise the People dial on Overview or pick fewer leads. "
                "Nexus stopped and asks before going over the cap."
            )
            try:
                from app.services.autonomy_store import AutonomyStore

                AutonomyStore(store.path).add_notice(
                    user.id,
                    f"people_cap:outreach:cap-{cap}",
                    kind="people_cap",
                    priority="normal",
                    title="People dial cap stopped outreach",
                    body=line,
                    action_url="/",
                    action_label="Open Overview",
                )
            except Exception:  # noqa: BLE001 - a notice must not hide the 409
                pass
            raise HTTPException(status_code=409, detail=line)
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001 - cap check must not break unrelated failures
        pass
    if not candidates:
        estimate = (
            int(decision.get("estimate_cents") or 0)
            if decision is not None
            else estimate_job("outbound_email", email_count)
        )
        try:
            result = send_outreach(
                user.id,
                payload.lead_ids,
                database_path=store.path,
                store=store,
                business_store=business_store,
            )
        except OutreachError as exc:
            RunLogStore(store.path).record_run(
                user.id,
                "email",
                outcome="failed",
                job_ref="outreach",
                title="Outreach email",
                error=str(exc),
                cost_estimate_cents=estimate,
            )
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        sent = int(result.get("sent") or 0)
        failed_count = int(result.get("failed") or 0)
        queued = int(result.get("queued") or 0)
        skipped = int(result.get("skipped") or 0)
        note = str(result.get("note") or "")
        failed_run = bool(failed_count and not sent and not queued)
        summary = (
            note
            or f"Sent {sent}, queued {queued}, skipped {skipped}, failed {failed_count}."
        )
        RunLogStore(store.path).record_run(
            user.id,
            "email",
            outcome="failed" if failed_run else "succeeded",
            job_ref="outreach",
            title="Outreach email",
            error=note if failed_run else "",
            steps=[
                {
                    "index": 0,
                    "key": "outreach",
                    "title": "Send approved outreach emails",
                    "status": "failed" if failed_run else "done",
                    "summary": summary,
                    "error": note if failed_run else "",
                }
            ],
            cost_estimate_cents=estimate,
            cost_actual_cents=sent,
        )
        if decision is not None:
            result["cost"] = public_cost(
                {**decision, "status": "succeeded"},
                actual_cents=int(result.get("sent") or 0),
            )
        return result
    job_store = LongJobStore(store.path)
    steps = []
    for lead in candidates:
        recipient = str(lead.get("email") or "").strip().lower()
        steps.append(
            {
                "key": f"outreach:{lead['id']}",
                "title": f"Email {str(lead.get('name') or 'business')[:90]}",
                "dedupe_key": recipient,
            }
        )
    if len(candidates) == 1:
        job_name = f"Outreach: {str(candidates[0].get('name') or 'business')[:100]}"
        customer = str(candidates[0].get("name") or "")[:140]
    else:
        job_name = f"Outreach batch ({len(candidates)} businesses)"
        customer = f"{len(candidates)} businesses"
    job = job_store.create_job(
        user.id,
        "outreach_batch",
        job_name,
        prompt="",
        customer=customer,
        steps=steps,
        meta={"lead_ids": [str(lead["id"]) for lead in candidates]},
    )
    job_id = job["id"]
    inline_worker = f"inline-{uuid4().hex[:8]}"
    claimed = job_store.claim_job(
        job_id,
        worker_id=inline_worker,
        lease_seconds=INLINE_LEASE_SECONDS,
        require_background=False,
    )
    if claimed is None:
        job_store.delete_job(job_id, user.id)
        raise HTTPException(
            status_code=409,
            detail="Another job is already running for this account. Wait for it to finish.",
        )
    inline_token = str(claimed.get("_lease_token") or "")

    def run_outreach_steps() -> dict[str, Any]:
        handlers = build_handlers(job_id, user.id, store.path)
        run_job(
            job_id,
            user.id,
            handlers,
            database_path=store.path,
            worker_id=inline_worker,
            lease_token=inline_token,
            require_background=False,
        )
        state = job_store.get_job(job_id, user.id)
        if (
            state is not None
            and state["status"] == "failed"
            and "AgentMail is not configured" in str(state.get("error") or "")
        ):
            raise OutreachError(str(state.get("error") or "AgentMail is not configured."))
        return _aggregate_outreach_job(job_store, store, user.id, job_id)

    try:
        if decision is not None:
            with guard.tracking(decision) as tracked:
                result = run_outreach_steps()
                tracked["actual_cents"] = int(result.get("sent") or 0) * 1
        else:
            result = run_outreach_steps()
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
