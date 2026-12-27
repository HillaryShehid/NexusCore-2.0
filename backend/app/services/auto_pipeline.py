"""Autonomous acquisition pipeline: discover, email, read replies, Partners, build.

The pipeline reuses the existing Research role, contact finder, AgentMail path,
reply classifier, Partners table and Builder checklist. It never publishes a
site and never replies to a person without the owner's approval. Every job writes
one row to ``pipeline_jobs`` so the log page shows what was found, sent and
received. Two settings pause the whole pipeline or only sending, and one setting
caps outbound emails per day (default 10).
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from app.core.config import settings
from app.db import LOCAL_USER_ID, initialize
from app.services import agentmail_service, pipeline_store
from app.services.autonomy_store import AutonomyStore
from app.services.built_site_store import BuiltSiteStore
from app.services.business_foundation_store import BusinessFoundationStore
from app.services.partner_store import PartnerStore
from app.services.researcher import best_contact_method, enrich_lead_contacts
from app.services.researcher_outreach import (
    build_draft_for_lead,
    refresh_lead_contacts,
    run_research,
    send_outreach,
)
from app.services.researcher_store import ResearcherStore

logger = logging.getLogger(__name__)

_EMAIL_PATTERN = re.compile(r"^[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+$")
DEFAULT_QUERIES: tuple[str, ...] = (
    "bakeries in Toronto",
    "barbershops in Toronto",
    "cafes in Toronto",
    "plumbers in Toronto",
)
DISCOVERY_INTERVAL_HOURS = 12


def _now_iso(now: datetime | None = None) -> str:
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    return current.astimezone(timezone.utc).isoformat(timespec="seconds")


def _owner_id(path: str | Path, user_id: str | None) -> str:
    if user_id:
        return user_id
    try:
        from app.services.quote_intake import resolve_owner_user_id

        return resolve_owner_user_id(path)
    except Exception:  # noqa: BLE001 - local fallback
        return LOCAL_USER_ID


def _notify(
    path: str | Path,
    user_id: str,
    notify: Callable[..., Any] | None,
    key: str,
    *,
    kind: str,
    priority: str,
    title: str,
    body: str = "",
    action_url: str = "",
    action_label: str = "",
) -> None:
    if notify is not None:
        try:
            notify(
                key,
                kind=kind,
                priority=priority,
                title=title,
                body=body,
                action_url=action_url,
                action_label=action_label,
            )
            return
        except Exception:  # noqa: BLE001 - a notice must not stop the pipeline
            logger.exception("Pipeline notice callback failed for %s", key)
    try:
        AutonomyStore(path).add_notice(
            user_id,
            key,
            kind=kind,
            priority=priority,
            title=title,
            body=body,
            action_url=action_url,
            action_label=action_label,
        )
    except Exception:  # noqa: BLE001 - logging already recorded the job
        logger.exception("Could not save pipeline notice %s", key)


def _lead_detail(lead: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": lead.get("id"),
        "name": lead.get("name"),
        "city": lead.get("place"),
        "contact_person": lead.get("contact_person") or "",
        "email": lead.get("email") or "",
        "phone": lead.get("phone") or "",
        "site_status": lead.get("website_status") or "none",
        "source": lead.get("source") or "",
        "fix_note": lead.get("fix_note") or "",
    }


def _discovery_due(path: str | Path, user_id: str, now: datetime) -> bool:
    jobs = [job for job in pipeline_store.list_jobs(path, user_id, limit=50) if job.get("job_type") == "discovery"]
    if not jobs:
        return True
    raw = str(jobs[0].get("created_at") or "")
    try:
        last = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return True
    if last.tzinfo is None:
        last = last.replace(tzinfo=timezone.utc)
    return now - last >= timedelta(hours=DISCOVERY_INTERVAL_HOURS)


def discover_leads(
    path: str | Path,
    user_id: str,
    *,
    now: datetime | None = None,
    discoverer: Callable[..., Any] | None = None,
    store: ResearcherStore | None = None,
    business_store: BusinessFoundationStore | None = None,
    limit: int = 5,
) -> dict[str, Any]:
    """Run one discovery job, save leads and auto-approve email-ready ones."""
    researcher = store or ResearcherStore(path)
    business = business_store or BusinessFoundationStore(path)
    query = DEFAULT_QUERIES[
        pipeline_store.count_jobs(path, user_id, "discovery") % len(DEFAULT_QUERIES)
    ]
    try:
        if discoverer is not None:
            result = discoverer(query, limit)
        else:
            result = run_research(
                user_id,
                query,
                limit=limit,
                database_path=path,
                store=researcher,
                business_store=business,
            )
    except Exception as exc:  # noqa: BLE001 - discovery failure is a logged job
        logger.exception("Pipeline discovery failed for %s", query)
        job = pipeline_store.log_job(
            path,
            user_id,
            "discovery",
            f"Discovery: {query}",
            "error",
            f"Discovery failed: {str(exc)[:180]}",
            detail={"query": query},
            error=str(exc),
            created_at=_now_iso(now),
            finished_at=_now_iso(now),
        )
        return {"job": job, "created": [], "approved": [], "found": 0, "skipped": 0}

    result = result if isinstance(result, dict) else {}
    created = [
        lead
        for lead in (result.get("created_leads") or [])
        if isinstance(lead, dict) and lead.get("id")
    ]
    if not created and result.get("leads"):
        created = [
            lead
            for lead in result.get("leads", [])
            if isinstance(lead, dict)
            and lead.get("status") == "review"
            and lead.get("id")
        ]
    saved: list[dict[str, Any]] = []
    approved: list[str] = []
    for item in created:
        lead_id = str(item["id"])
        try:
            lead = researcher.get_lead(user_id, lead_id)
        except LookupError:
            continue
        if not lead.get("email") or not lead.get("contact_person"):
            try:
                lead = refresh_lead_contacts(
                    user_id,
                    lead_id,
                    database_path=path,
                    store=researcher,
                    business_store=business,
                    enricher=enrich_lead_contacts,
                )
            except Exception:  # noqa: BLE001 - one contact lookup must not stop the job
                logger.exception("Pipeline contact lookup failed for lead %s", lead_id)
        saved.append(lead)
        email = str(lead.get("email") or "").strip().lower()
        if (
            email
            and _EMAIL_PATTERN.match(email)
            and not lead.get("do_not_contact")
            and not researcher.is_suppressed(user_id, email)
            and not researcher.find_recently_emailed(
                user_id,
                email=email,
                name=str(lead.get("name") or ""),
                city=str(lead.get("place") or ""),
                days=90,
                now=now,
            )
        ):
            try:
                updated = researcher.update_lead(
                    user_id, lead_id, status="approved", outreach_error=""
                )
                approved.append(lead_id)
                for index, existing in enumerate(saved):
                    if existing.get("id") == lead_id:
                        saved[index] = updated
                        break
            except Exception:  # noqa: BLE001 - logged job still shows the lead
                logger.exception("Could not auto-approve lead %s", lead_id)

    found = int(result.get("found") or 0)
    skipped = int(result.get("existing") or 0) + int(result.get("blocked") or 0)
    job = pipeline_store.log_job(
        path,
        user_id,
        "discovery",
        f"Discovery: {query}",
        "ok",
        (
            f"Found {found} business(es); saved {len(saved)} new lead(s); "
            f"skipped {skipped} duplicate(s); {len(approved)} ready to email."
        ),
        detail={
            "query": query,
            "found": found,
            "saved": len(saved),
            "skipped_duplicates": skipped,
            "approved": len(approved),
            "leads": [_lead_detail(lead) for lead in saved],
        },
        created_at=_now_iso(now),
        finished_at=_now_iso(now),
    )
    return {
        "job": job,
        "created": saved,
        "approved": approved,
        "found": found,
        "skipped": skipped,
    }


def send_batch(
    path: str | Path,
    user_id: str,
    *,
    now: datetime | None = None,
    mailer: Callable[..., dict[str, Any]] | None = None,
    store: ResearcherStore | None = None,
    notify: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Send the day's batch under the owner's cap and log one batch job."""
    researcher = store or ResearcherStore(path)
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    stamp = _now_iso(current)
    if pipeline_store.sending_paused(path):
        job = pipeline_store.log_job(
            path,
            user_id,
            "outreach",
            "Outreach batch paused",
            "paused",
            "Sending is paused by the sending setting. No emails were sent.",
            detail={"sending_paused": True},
            created_at=stamp,
            finished_at=stamp,
        )
        return {"job": job, "paused": True, "sent": 0, "result": {}}

    # Retry leads that failed fewer than three sends and now have an address.
    for lead in researcher.list_leads(user_id, limit=500):
        if (
            lead.get("status") == "failed"
            and 0 < int(lead.get("send_failure_count") or 0) < 3
            and _EMAIL_PATTERN.match(str(lead.get("email") or "").strip().lower())
        ):
            researcher.update_lead(user_id, str(lead["id"]), status="approved")

    from app.services.account_dials import people_cap

    cap = min(
        int(pipeline_store.get_pipeline_settings(path)["daily_send_cap"]),
        max(0, int(people_cap(path, user_id))),
    )
    if cap <= 0:
        job = pipeline_store.log_job(
            path,
            user_id,
            "outreach",
            "Outreach batch capped",
            "skipped",
            "The People dial is 0, so Nexus sent no outreach emails.",
            detail={"cap": 0},
            created_at=stamp,
            finished_at=stamp,
        )
        return {"job": job, "paused": False, "sent": 0, "result": {}}
    if mailer is None and not agentmail_service.agentmail_configured():
        job = pipeline_store.log_job(
            path,
            user_id,
            "outreach",
            "Outreach batch waiting",
            "skipped",
            "AgentMail is not configured; no emails were sent.",
            detail={"cap": cap},
            created_at=stamp,
            finished_at=stamp,
        )
        return {"job": job, "paused": False, "sent": 0, "result": {}}
    try:
        result = send_outreach(
            user_id,
            database_path=path,
            mailer=mailer,
            now=current,
            store=researcher,
            daily_cap=cap,
        )
    except Exception as exc:  # noqa: BLE001 - log the failed batch
        logger.exception("Pipeline outreach batch failed")
        job = pipeline_store.log_job(
            path,
            user_id,
            "outreach",
            "Outreach batch",
            "error",
            f"Outreach batch failed: {str(exc)[:180]}",
            detail={"cap": cap},
            error=str(exc),
            created_at=stamp,
            finished_at=stamp,
        )
        return {"job": job, "paused": False, "sent": 0, "result": {}}
    sent = int(result.get("sent") or 0)
    queued = int(result.get("queued") or 0)
    failed = int(result.get("failed") or 0)
    skipped = int(result.get("skipped") or 0)
    paused_leads = int(result.get("paused") or 0)
    status = "partial" if failed or paused_leads else "ok"
    summary = (
        f"Sent {sent}; queued {queued}; skipped {skipped}; failed {failed}; "
        f"paused {paused_leads}; cap {cap}/day."
    )
    job = pipeline_store.log_job(
        path,
        user_id,
        "outreach",
        "Outreach batch",
        status,
        summary,
        detail={
            "cap": cap,
            "sent": sent,
            "queued": queued,
            "skipped": skipped,
            "failed": failed,
            "paused": paused_leads,
            "manual": int(result.get("manual") or 0),
            "note": result.get("note") or "",
        },
        created_at=stamp,
        finished_at=stamp,
    )
    if sent > 0:
        day = current.astimezone(pipeline_store.TORONTO).date().isoformat()
        _notify(
            path,
            user_id,
            notify,
            f"pipeline:batch:{day}:{job['id']}",
            kind="job",
            priority="normal",
            title=f"Outreach batch: {sent} email{'s' if sent != 1 else ''} sent",
            body=(
                f"{summary} {result.get('note') or ''}".strip()
            ),
            action_url="/pipeline",
            action_label="Open pipeline log",
        )
    for lead in researcher.list_leads(user_id, statuses=("paused",), limit=200):
        name = str(lead.get("name") or "Lead")
        _notify(
            path,
            user_id,
            notify,
            f"lead:{lead['id']}:paused",
            kind="error",
            priority="urgent",
            title=f"Lead paused after 3 send failures: {name}",
            body=str(lead.get("outreach_error") or "The email could not be sent.")[:180],
            action_url="/research",
            action_label="Open Research",
        )
    return {"job": job, "paused": False, "sent": sent, "result": result}


def _site_gateway_build(
    path: str | Path,
    user_id: str,
    lead: dict[str, Any],
    *,
    built_store: BuiltSiteStore,
    gateway: Any,
) -> dict[str, Any]:
    """Generate one real site draft with the existing Builder rules and checklist."""
    from app.services.launch_checklist import enforce_launch_checklist
    from app.services.site_builder import (
        BUILD_MAX_TOKENS,
        build_prompt,
        extract_html,
        sanitize_site_html,
    )
    from app.services.site_design import WEBSITE_BUILDING_RULES
    from app.services.site_guide import (
        evaluate_guide,
        guide_failure_message,
        guide_repair_prompt,
    )

    site_id = lead.get("built_site_id")
    if not site_id:
        drafted = build_draft_for_lead(
            user_id,
            str(lead["id"]),
            database_path=path,
            built_store=built_store,
            gateway=gateway,
        )
        site = drafted["site"]
        lead = drafted["lead"]
    else:
        site = built_store.get(str(site_id), user_id)
        if site is None:
            drafted = build_draft_for_lead(
                user_id,
                str(lead["id"]),
                database_path=path,
                built_store=built_store,
                gateway=gateway,
            )
            site = drafted["site"]
            lead = drafted["lead"]
    if site.get("status") == "ready":
        return {"built": False, "already_ready": True, "site": site, "lead": lead}

    prompt = str(site.get("prompt") or "")
    reply = gateway.reply(
        [{"role": "user", "content": build_prompt(prompt, None, None, kind="site")}],
        context=WEBSITE_BUILDING_RULES,
        skip_examples=True,
        max_tokens=BUILD_MAX_TOKENS,
    )
    if bool(getattr(reply, "is_mock", False)) or getattr(reply, "source", None) == "mock":
        return {
            "built": False,
            "reason": "No model provider is configured. The Builder draft is ready.",
            "site": site,
            "lead": lead,
        }
    text = str(getattr(reply, "text", "") or "").strip()
    html = extract_html(text) if text else None
    if not html:
        raise ValueError("The Builder did not return a complete HTML page.")
    html = sanitize_site_html(html, prompt)
    html = enforce_launch_checklist(html, kind="site")
    guide = evaluate_guide(html)
    final_reply = reply
    if not guide["passed"]:
        repair_prompt_text = guide_repair_prompt(
            html, prompt, guide["missing"], mode="build"
        )
        repair_reply = gateway.reply(
            [{"role": "user", "content": repair_prompt_text}],
            context=WEBSITE_BUILDING_RULES,
            skip_examples=True,
            max_tokens=BUILD_MAX_TOKENS,
        )
        if not (
            bool(getattr(repair_reply, "is_mock", False))
            or getattr(repair_reply, "source", None) == "mock"
        ):
            repair_text = str(getattr(repair_reply, "text", "") or "").strip()
            repair_html = extract_html(repair_text) if repair_text else None
            if repair_html:
                html = sanitize_site_html(repair_html, prompt)
                html = enforce_launch_checklist(html, kind="site")
                final_reply = repair_reply
                guide = evaluate_guide(html)
        if not guide["passed"]:
            raise ValueError(guide_failure_message(guide["missing"]))
    routing = getattr(final_reply, "routing", None)
    routing = routing if isinstance(routing, dict) else {}
    provider = str(routing.get("provider") or "")
    model = str(routing.get("model") or "")
    updated_site = built_store.save_revision(
        site["id"],
        user_id,
        html=html,
        provider=provider,
        model=model,
    )
    updated_lead = ResearcherStore(path).update_lead(
        user_id,
        str(lead["id"]),
        built_site_id=updated_site["id"],
        draft_status="built",
        draft_error="",
    )
    return {
        "built": True,
        "site": updated_site,
        "lead": updated_lead,
    }


def build_site_for_lead(
    path: str | Path,
    user_id: str,
    lead_id: str,
    *,
    gateway: Any,
    now: datetime | None = None,
    built_store: BuiltSiteStore | None = None,
) -> dict[str, Any]:
    """Hand one interested lead to the Builder. Never publishes."""
    researcher = ResearcherStore(path)
    built = built_store or BuiltSiteStore(path)
    lead = researcher.get_lead(user_id, lead_id)
    stamp = _now_iso(now)
    if gateway is None:
        return {"built": False, "skipped": True, "reason": "No model gateway."}
    try:
        result = _site_gateway_build(
            path, user_id, lead, built_store=built, gateway=gateway
        )
    except Exception as exc:  # noqa: BLE001 - build failure is a logged job
        logger.exception("Pipeline Builder handoff failed for %s", lead_id)
        researcher.update_lead(
            user_id,
            lead_id,
            draft_status="failed",
            draft_error=str(exc)[:1000],
        )
        job = pipeline_store.log_job(
            path,
            user_id,
            "build",
            f"Builder handoff failed: {lead.get('name') or 'Lead'}",
            "error",
            f"Builder could not finish the site: {str(exc)[:180]}",
            detail={"lead_id": lead_id},
            lead_id=lead_id,
            error=str(exc),
            created_at=stamp,
            finished_at=stamp,
        )
        return {"built": False, "job": job, "error": str(exc)}
    site = result.get("site") or {}
    updated_lead = result.get("lead") or lead
    if result.get("built"):
        try:
            PartnerStore(path).record_interested_lead(
                user_id,
                updated_lead,
                reply=str(updated_lead.get("reply_body") or ""),
                built_site_id=site.get("id"),
                built_site_url=f"/websites?site={site.get('id')}",
            )
        except Exception:  # noqa: BLE001 - site still exists
            logger.exception("Could not link built site to Partner for lead %s", lead_id)
        checklist = site.get("checklist") or {}
        launch_ready = bool(checklist.get("launch_ready"))
        failed_count = len(checklist.get("required_failed") or [])
        job = pipeline_store.log_job(
            path,
            user_id,
            "build",
            f"Website built for review: {updated_lead.get('name') or 'Lead'}",
            "ok",
            (
                f"Built site checklist {'passed' if launch_ready else 'needs fixes'} "
                f"({failed_count} required point(s) failed). Not published; waiting for owner approval."
            ),
            detail={
                "lead_id": lead_id,
                "site_id": site.get("id"),
                "launch_ready": launch_ready,
                "required_failed": checklist.get("required_failed") or [],
                "published": False,
            },
            lead_id=lead_id,
            created_at=stamp,
            finished_at=stamp,
        )
        return {"built": True, "site": site, "lead": updated_lead, "job": job}
    reason = str(result.get("reason") or "")
    job = pipeline_store.log_job(
        path,
        user_id,
        "build",
        f"Builder draft waiting: {lead.get('name') or 'Lead'}",
        "skipped",
        reason or "The Builder draft is ready for review.",
        detail={"lead_id": lead_id, "site_id": site.get("id"), "published": False},
        lead_id=lead_id,
        created_at=stamp,
        finished_at=stamp,
    )
    return {"built": False, "job": job, "reason": reason}


def record_customer_purchase(
    user_id: str,
    payment: dict[str, Any],
    company: dict[str, Any] | None = None,
    *,
    database_path: str | Path | None = None,
    notify: Callable[..., Any] | None = None,
) -> dict[str, Any] | None:
    """Upgrade the business's one Partners row to customer when money is paid."""
    path = Path(database_path or settings.database_path)
    try:
        store = PartnerStore(path)
        company = company or {}
        name = str(
            company.get("name")
            or payment.get("company_name")
            or payment.get("name")
            or "Customer"
        )
        email = str(company.get("email") or payment.get("email") or "").strip().lower()
        city = str(company.get("city") or payment.get("city") or "").strip()
        partner = store.record_customer_purchase(
            user_id,
            company_name=name,
            email=email,
            city=city,
            company_id=str(payment.get("company_id") or company.get("id") or "") or None,
            amount_cents=payment.get("amount_cents"),
            currency=str(payment.get("currency") or "CAD"),
            occurred_on=str(payment.get("payment_date") or "")[:10] or None,
            note=str(payment.get("note") or ""),
        )
        stamp = _now_iso()
        job = pipeline_store.log_job(
            path,
            user_id,
            "partners",
            f"Customer upgrade: {name}",
            "ok",
            f"{name} moved to Partners stage customer from a paid purchase or invoice.",
            detail={
                "partner_id": partner.get("id"),
                "stage": "customer",
                "company_id": payment.get("company_id") or company.get("id"),
                "payment_id": payment.get("id"),
            },
            created_at=stamp,
            finished_at=stamp,
        )
        return {"partner": partner, "job": job}
    except Exception:  # noqa: BLE001 - a payment must never fail because of Partners
        logger.exception("Could not upgrade Partners row for paid payment")
        return None


def _sync_partner_rows(
    path: str | Path,
    user_id: str,
    *,
    business: BusinessFoundationStore,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Idempotently add/refresh interested leads and paid customers in Partners."""
    researcher = ResearcherStore(path)
    partners = PartnerStore(path)
    stamp = _now_iso(now)
    interested = 0
    for lead in researcher.list_leads(user_id, limit=500):
        if lead.get("status") == "interested" or lead.get("reply_alert") == "interested":
            partners.record_interested_lead(
                user_id,
                lead,
                reply=str(lead.get("reply_body") or ""),
                built_site_id=lead.get("built_site_id"),
                built_site_url=(
                    f"/websites?site={lead.get('built_site_id')}"
                    if lead.get("built_site_id")
                    else ""
                ),
            )
            interested += 1
    existing_customers = {
        str(row.get("email") or "").lower()
        for row in partners.list_partners(user_id)
        if row.get("stage") == "customer" and row.get("email")
    }
    existing_customer_names = {
        str(row.get("name") or "").lower()
        for row in partners.list_partners(user_id)
        if row.get("stage") == "customer"
    }
    upgraded = 0
    for payment in business.list_payments(user_id, status="paid"):
        company = None
        try:
            company = business.get_company(user_id, str(payment.get("company_id") or ""))
        except Exception:  # noqa: BLE001 - use payment fields if company is gone
            company = None
        company_name = str((company or {}).get("name") or payment.get("company_name") or "")
        email = str((company or {}).get("email") or payment.get("email") or "").lower()
        if (email and email in existing_customers) or (
            not email and company_name.lower() in existing_customer_names
        ):
            continue
        outcome = record_customer_purchase(
            user_id, payment, company, database_path=path
        )
        if outcome:
            upgraded += 1
    job = pipeline_store.log_job(
        path,
        user_id,
        "partners",
        "Partners sync",
        "ok",
        f"{interested} interested lead(s) linked; {upgraded} paid customer(s) upgraded.",
        detail={"interested": interested, "upgraded": upgraded},
        created_at=stamp,
        finished_at=stamp,
    )
    return {"job": job, "interested": interested, "upgraded": upgraded}


def run_pipeline_pass(
    database_path: str | Path | None = None,
    *,
    user_id: str | None = None,
    now: datetime | None = None,
    mailer: Callable[..., dict[str, Any]] | None = None,
    discoverer: Callable[..., Any] | None = None,
    gateway: Any = None,
    inbox_sync: Callable[..., Any] | None = None,
    notify: Callable[..., Any] | None = None,
    discover: bool = True,
    force_discovery: bool = False,
    poll_replies: bool = True,
    build: bool = True,
    send: bool = True,
    sync_partners: bool = True,
) -> dict[str, Any]:
    """Run one full pipeline pass. Safe to call from cron or the owner API."""
    path = Path(database_path or settings.database_path)
    initialize(path)
    owner = _owner_id(path, user_id)
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    stamp = _now_iso(current)
    config = pipeline_store.get_pipeline_settings(path)
    summary: dict[str, Any] = {
        "status": "ran",
        "user_id": owner,
        "settings": config,
        "discovery": None,
        "outreach": None,
        "replies": None,
        "partners": None,
        "builds": [],
    }
    if config["paused"]:
        job = pipeline_store.log_job(
            path,
            owner,
            "pipeline",
            "Pipeline paused",
            "paused",
            "The pipeline is paused by the whole-pipeline setting. No jobs ran.",
            detail={"paused": True, "sending_paused": config["sending_paused"]},
            created_at=stamp,
            finished_at=stamp,
        )
        summary["status"] = "paused"
        summary["job"] = job
        return summary

    researcher = ResearcherStore(path)
    business = BusinessFoundationStore(path)
    built = BuiltSiteStore(path)

    if discover and (
        force_discovery or discoverer is not None or _discovery_due(path, owner, current)
    ):
        summary["discovery"] = discover_leads(
            path,
            owner,
            now=current,
            discoverer=discoverer,
            store=researcher,
            business_store=business,
        )

    if send:
        summary["outreach"] = send_batch(
            path,
            owner,
            now=current,
            mailer=mailer,
            store=researcher,
            notify=notify,
        )

    if poll_replies and (inbox_sync is not None or agentmail_service.agentmail_configured()):
        try:
            if inbox_sync is not None:
                result = inbox_sync()
            else:
                from app.services.email_inbox import sync_agentmail_inbox

                result = sync_agentmail_inbox(
                    path, gateway=gateway, auto_reply=True
                )
            result = result if isinstance(result, dict) else {}
            job = pipeline_store.log_job(
                path,
                owner,
                "replies",
                "Inbox poll",
                "ok",
                (
                    f"Checked inbox: {int(result.get('new_messages') or 0)} new message(s); "
                    "matched replies were classified and logged. Nothing auto-replied without approval."
                ),
                detail={
                    "new_messages": int(result.get("new_messages") or 0),
                    "checked": result.get("checked"),
                    "errors": result.get("errors") or [],
                },
                created_at=stamp,
                finished_at=stamp,
            )
            summary["replies"] = {"job": job, "result": result}
        except Exception as exc:  # noqa: BLE001 - log failed reply poll
            logger.exception("Pipeline inbox poll failed")
            job = pipeline_store.log_job(
                path,
                owner,
                "replies",
                "Inbox poll",
                "error",
                f"Inbox poll failed: {str(exc)[:180]}",
                detail={},
                error=str(exc),
                created_at=stamp,
                finished_at=stamp,
            )
            summary["replies"] = {"job": job, "error": str(exc)}

    if sync_partners:
        try:
            summary["partners"] = _sync_partner_rows(
                path, owner, business=business, now=current
            )
        except Exception as exc:  # noqa: BLE001 - log partner sync failure
            logger.exception("Pipeline Partners sync failed")
            pipeline_store.log_job(
                path,
                owner,
                "partners",
                "Partners sync",
                "error",
                f"Partners sync failed: {str(exc)[:180]}",
                error=str(exc),
                created_at=stamp,
                finished_at=stamp,
            )

    build_ready = False
    if build and gateway is not None:
        configured = getattr(gateway, "configured", None)
        build_ready = configured is None or bool(configured)
    if build and gateway is not None and build_ready:
        for lead in researcher.list_leads(owner, limit=500):
            if not (
                lead.get("status") == "interested"
                or lead.get("reply_alert") == "interested"
            ):
                continue
            existing_site = None
            if lead.get("built_site_id"):
                existing_site = built.get(str(lead["built_site_id"]), owner)
            if existing_site is not None and existing_site.get("status") == "ready":
                continue
            outcome = build_site_for_lead(
                path,
                owner,
                str(lead["id"]),
                gateway=gateway,
                now=current,
                built_store=built,
            )
            summary["builds"].append(outcome)
            if outcome.get("built") and outcome.get("site"):
                site = outcome["site"]
                checklist = site.get("checklist") or {}
                launch_ready = bool(checklist.get("launch_ready"))
                _notify(
                    path,
                    owner,
                    notify,
                    f"lead:{lead['id']}:site_built:{site.get('id')}",
                    kind="lead",
                    priority="normal",
                    title=f"Website built for review: {lead.get('name') or 'Lead'}",
                    body=(
                        "Checklist passed. Not published. Open the site and approve it before publishing."
                        if launch_ready
                        else "Required checklist points need fixes. Not published. Open the site to review and fix before publishing."
                    ),
                    action_url="/websites",
                    action_label="Review site",
                )
    return summary
