"""Researcher outreach, reply handling and Builder handoff.

The flow is deliberately plain and auditable:

1. Search OpenStreetMap for local businesses, keep only ones with no website
   or an observed weak website, and save a public-fact profile as a lead.
2. The owner approves leads. Start outreach sends one personal email per
   business from the shared AgentMail mailbox, respecting the mailbox ramp
   limits and queuing the rest for later.
3. The existing inbox poll passes replies here. Nexus answers simple questions
   from the profile, alerts the owner when a reply is interested or needs a
   decision, and starts a Builder draft when a business is interested or the
   owner says "build it".
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from app.core.config import settings
from app.services import agentmail_service
from app.services.agentmail_service import (
    AGENTMAIL_FROM_EMAIL,
    AgentMailRateLimitError,
)
from app.services.built_site_store import BuiltSiteStore
from app.services.business_foundation_store import BusinessFoundationStore
from app.services.email_inbox_store import EmailInboxStore
from app.services.email_store import EmailStore
from app.services.overpass import OverpassError
from app.services.email_service import normalize_email_identity
from app.services.researcher import (
    best_contact_method,
    build_profile,
    enrich_lead_contacts,
    lead_from_record,
    research_leads,
)
from app.services.researcher_store import ResearcherStore

logger = logging.getLogger(__name__)

_EMAIL_PATTERN = re.compile(r"^[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+$")
_QUERY_PATTERN = re.compile(r"^(.*?)\s+(?:in|near)\s+(.+)$", re.IGNORECASE)


class OutreachError(RuntimeError):
    """Outreach cannot start or continue right now."""


def parse_search_query(query: str) -> tuple[str, str]:
    """Turn "bakeries in Toronto" into (city, niche)."""
    cleaned = " ".join((query or "").split())
    if not cleaned:
        raise ValueError("Write what to search, for example 'bakeries in Toronto'.")
    match = _QUERY_PATTERN.match(cleaned)
    if match:
        niche, city = match.group(1).strip(" ,"), match.group(2).strip(" ,")
    elif "," in cleaned:
        niche, city = (part.strip() for part in cleaned.split(",", 1))
    else:
        raise ValueError(
            "Write it as 'niche in place', for example 'bakeries in Toronto'."
        )
    if len(city) < 2 or len(niche) < 2:
        raise ValueError(
            "Write it as 'niche in place', for example 'bakeries in Toronto'."
        )
    return city[:80], niche[:60]


def _now_iso(now: datetime | None = None) -> str:
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    return current.astimezone(timezone.utc).isoformat(timespec="seconds")


def _company_fields(profile: dict[str, Any], place: str) -> dict[str, Any]:
    socials = profile.get("socials") if isinstance(profile.get("socials"), dict) else {}
    offerings = profile.get("what_they_offer") if isinstance(profile.get("what_they_offer"), list) else []
    services = "; ".join(str(item) for item in offerings if str(item).strip())
    if not services:
        services = str(profile.get("category") or "")
    raw_status = str(profile.get("website_status") or "none")
    if raw_status in {"none", "old", "needs_work"}:
        company_status = raw_status
    elif str(profile.get("website") or "").strip():
        # The lead card can say "found" for a discovered site, but the company
        # record only accepts none, old or needs_work.
        company_status = "needs_work"
    else:
        company_status = "none"
    return {
        "company_name": str(profile.get("name") or "").strip(),
        "location": str(profile.get("address") or place or "").strip(),
        "services": services[:1000],
        "website_status": company_status,
        "social_google": str(socials.get("google") or ""),
        "social_instagram": str(socials.get("instagram") or ""),
        "social_facebook": str(socials.get("facebook") or ""),
        "phone": str(profile.get("phone") or ""),
        "email": str(profile.get("email") or "").lower(),
        "source": "Researcher · OpenStreetMap",
        "status": "new",
        "notes": "",
        "research_profile": profile,
    }


def _save_company(
    business_store: BusinessFoundationStore,
    user_id: str,
    profile: dict[str, Any],
    place: str,
) -> str:
    fields = _company_fields(profile, place)
    existing = next(
        (
            company
            for company in business_store.list_companies(user_id, limit=1000)
            if company["company_name"].strip().lower() == fields["company_name"].lower()
        ),
        None,
    )
    if existing is None:
        created = business_store.create_company(user_id, fields)
        return str(created["id"])
    changes: dict[str, Any] = {"research_profile": profile}
    for key in (
        "location",
        "services",
        "social_google",
        "social_instagram",
        "social_facebook",
        "phone",
        "email",
    ):
        if not existing.get(key) and fields.get(key):
            changes[key] = fields[key]
    if not existing.get("source"):
        changes["source"] = fields["source"]
    if existing.get("website_status") in (None, "", "none") and fields["website_status"] != "none":
        changes["website_status"] = fields["website_status"]
    business_store.update_company(user_id, str(existing["id"]), changes)
    return str(existing["id"])


def _refresh_existing_lead(
    store: ResearcherStore,
    user_id: str,
    prior: dict[str, Any],
    profile: dict[str, Any],
) -> dict[str, Any]:
    """Merge newly found contact details into a lead already in the queue."""
    updates: dict[str, Any] = {
        "profile_json": profile,
        "socials_json": profile.get("socials") or {},
        "offerings_json": profile.get("what_they_offer") or [],
        "missing_online_json": profile.get("missing_online") or [],
        "sources_json": profile.get("source_links") or [],
    }
    email = str(profile.get("email") or "").strip().lower()
    found_new_email = bool(email and not prior.get("email"))
    if found_new_email:
        updates["email"] = email
    if profile.get("phone") and not prior.get("phone"):
        updates["phone"] = str(profile["phone"])
    if profile.get("address") and not prior.get("address"):
        updates["address"] = str(profile["address"])
    if profile.get("website") and (
        not prior.get("website") or str(prior.get("website_status") or "") in {"", "none", "found"}
    ):
        updates["website"] = str(profile["website"])
        updates["website_status"] = str(profile.get("website_status") or "none")
    if (
        found_new_email
        and prior.get("status") == "failed"
        and "email" in str(prior.get("outreach_error") or "").lower()
    ):
        updates["status"] = "review"
        updates["outreach_error"] = ""
    try:
        return store.update_lead(user_id, str(prior["id"]), **updates)
    except Exception:  # noqa: BLE001 - keep the old lead if a refresh fails
        logger.exception("Could not refresh contact details for lead %s", prior.get("id"))
        return prior


def run_research(
    user_id: str,
    query: str,
    *,
    limit: int = 5,
    database_path: str | Path | None = None,
    store: ResearcherStore | None = None,
    business_store: BusinessFoundationStore | None = None,
) -> dict[str, Any]:
    """Search public map data, keep weak/no-website businesses, save leads."""
    city, niche = parse_search_query(query)
    path = Path(database_path or settings.database_path)
    store = store or ResearcherStore(path)
    business_store = business_store or BusinessFoundationStore(path)
    leads, found = research_leads(city, niche, limit=max(1, min(int(limit), 25)))
    weak = [lead for lead in leads if lead.problems]
    created: list[dict[str, Any]] = []
    existing: list[dict[str, Any]] = []
    blocked = 0
    for lead in weak:
        profile = build_profile(lead, city, niche)
        company_id = _save_company(business_store, user_id, profile, city)
        email = str(profile.get("email") or "").strip().lower()
        prior = store.find_existing(
            user_id,
            name=lead.name,
            address=lead.address or "",
            company_id=company_id,
            email=email,
            city=city,
        )
        if prior is not None:
            existing.append(_refresh_existing_lead(store, user_id, prior, profile))
            continue
        if (email and store.is_suppressed(user_id, email)) or store.find_recently_emailed(
            user_id, email=email, name=lead.name, city=city, days=90
        ):
            blocked += 1
            continue
        saved = store.create_lead(
            user_id,
            profile,
            company_id=company_id,
            query=f"{niche} in {city}",
            niche=niche,
            place=city,
        )
        created.append(saved)
    return {
        "query": f"{niche} in {city}",
        "city": city,
        "niche": niche,
        "found": found,
        "weak_found": len(weak),
        "created": len(created),
        "existing": len(existing),
        "blocked": blocked,
        "created_leads": created,
        "leads": [*created, *existing],
        "quota": store.quota(user_id),
    }


def refresh_lead_contacts(
    user_id: str,
    lead_id: str,
    *,
    database_path: str | Path | None = None,
    store: ResearcherStore | None = None,
    business_store: BusinessFoundationStore | None = None,
    enricher: Callable[[Any, str, str], Any] | None = None,
) -> dict[str, Any]:
    """Run a fresh public contact lookup for one existing lead."""
    path = Path(database_path or settings.database_path)
    store = store or ResearcherStore(path)
    business_store = business_store or BusinessFoundationStore(path)
    current = store.get_lead(user_id, lead_id)
    lead = lead_from_record(current)
    city = str(current.get("place") or "")
    niche = str(current.get("niche") or "")
    enrich = enricher or enrich_lead_contacts
    enriched = enrich(lead, city, niche)
    profile = build_profile(enriched, city, niche)
    updates: dict[str, Any] = {
        "profile_json": profile,
        "socials_json": profile.get("socials") or {},
        "offerings_json": profile.get("what_they_offer") or [],
        "missing_online_json": profile.get("missing_online") or [],
        "sources_json": profile.get("source_links") or [],
    }
    email = str(profile.get("email") or "").strip().lower()
    if email and not current.get("email"):
        updates["email"] = email
    if profile.get("phone") and not current.get("phone"):
        updates["phone"] = str(profile["phone"])
    if profile.get("address") and not current.get("address"):
        updates["address"] = str(profile["address"])
    if profile.get("website") and (
        not current.get("website")
        or str(current.get("website_status") or "") in {"", "none", "found"}
    ):
        updates["website"] = str(profile["website"])
        updates["website_status"] = str(profile.get("website_status") or "none")
    if current.get("status") == "failed" and "email" in str(current.get("outreach_error") or "").lower():
        if email or best_contact_method(enriched) != "none":
            updates["status"] = "review"
            updates["outreach_error"] = ""
    if not current.get("suggested_email_subject"):
        updates["suggested_email_subject"] = profile["suggested_email_subject"]
    if not current.get("suggested_email_body"):
        updates["suggested_email_body"] = profile["suggested_email_body"]
    updated = store.update_lead(user_id, lead_id, **updates)
    company_id = current.get("company_id")
    if company_id:
        try:
            business_store.update_company(
                user_id, str(company_id), {"research_profile": profile}
            )
        except Exception:  # noqa: BLE001 - the lead refresh already succeeded
            logger.exception("Could not refresh company profile for lead %s", lead_id)
    return updated


def overview(
    user_id: str,
    *,
    database_path: str | Path | None = None,
    store: ResearcherStore | None = None,
    built_store: BuiltSiteStore | None = None,
) -> dict[str, Any]:
    path = Path(database_path or settings.database_path)
    store = store or ResearcherStore(path)
    built_store = built_store or BuiltSiteStore(path)
    leads: list[dict[str, Any]] = []
    for lead in store.list_leads(user_id):
        site_id = lead.get("built_site_id")
        if site_id and built_store.get(str(site_id), user_id) is None:
            lead = store.clear_site_link(user_id, lead["id"])
        leads.append(lead)
    return {
        "leads": leads,
        "alerts": [lead for lead in leads if lead.get("reply_alert")],
        "counts": store.counts(user_id),
        "quota": store.quota(user_id),
    }


def _queue_remaining(
    store: ResearcherStore, user_id: str, candidates: list[dict[str, Any]]
) -> int:
    queued = 0
    for lead in candidates:
        try:
            current = store.get_lead(user_id, lead["id"])
        except LookupError:
            continue
        if current["status"] == "approved":
            store.update_lead(user_id, lead["id"], status="queued")
            queued += 1
    return queued


def _lead_contact_method(lead: dict[str, Any]) -> str:
    profile = lead.get("profile") if isinstance(lead.get("profile"), dict) else {}
    for value in (lead.get("best_contact_method"), profile.get("best_contact_method")):
        if value in {"contact_form", "phone", "social", "website"}:
            return str(value)
    if lead.get("contact_form_url") or lead.get("contact_page_url"):
        return "contact_form"
    if lead.get("phone"):
        return "phone"
    if lead.get("socials"):
        return "social"
    if lead.get("website"):
        return "website"
    return "none"


def send_outreach(
    user_id: str,
    lead_ids: list[str] | None = None,
    *,
    database_path: str | Path | None = None,
    mailer: Callable[..., dict[str, Any]] | None = None,
    now: datetime | None = None,
    store: ResearcherStore | None = None,
    business_store: BusinessFoundationStore | None = None,
    inbox_store: EmailInboxStore | None = None,
    email_store: EmailStore | None = None,
    daily_cap: int | None = None,
) -> dict[str, Any]:
    """Send approved/queued leads once, respecting AgentMail ramp limits."""
    path = Path(database_path or settings.database_path)
    store = store or ResearcherStore(path)
    business_store = business_store or BusinessFoundationStore(path)
    inbox_store = inbox_store if inbox_store is not None else EmailInboxStore(path)
    email_store = email_store if email_store is not None else EmailStore(path)
    if mailer is None:
        if not agentmail_service.agentmail_configured():
            raise OutreachError(
                "AgentMail is not configured. Set AGENTMAIL_API_KEY on the server."
            )
        mailer = agentmail_service.send_message
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    current = current.astimezone(timezone.utc)

    if lead_ids:
        candidates: list[dict[str, Any]] = []
        for lead_id in lead_ids:
            try:
                lead = store.get_lead(user_id, lead_id)
            except LookupError:
                continue
            if lead["status"] in {"approved", "queued"}:
                candidates.append(lead)
    else:
        candidates = list(
            reversed(store.list_leads(user_id, statuses=("approved", "queued"), limit=200))
        )

    sent = queued = failed = skipped = manual = paused = 0
    note = ""
    if not candidates:
        return {
            "sent": 0,
            "queued": 0,
            "failed": 0,
            "skipped": 0,
            "manual": 0,
            "paused": 0,
            "note": "No approved leads are waiting. Approve the leads you want first.",
            "quota": store.quota(user_id, now=current),
            "leads": store.list_leads(user_id),
        }

    # People dial cap: it must stop every path (API, auto pipeline and long
    # jobs), not only the campaign button. Count real email recipients.
    try:
        from app.services.account_dials import people_cap, people_sent_today

        cap = people_cap(path, user_id)
        sent_today = people_sent_today(path, user_id)
        planned = sum(
            1
            for item in candidates
            if _EMAIL_PATTERN.match(str(item.get("email") or "").strip().lower())
        )
        if planned > 0 and (cap <= 0 or sent_today + planned > cap):
            line = (
                f"People dial cap: {sent_today} of {cap} people contacted today, and this batch "
                f"has {planned} more. Nexus stopped before sending. Raise the People dial on "
                "Overview or pick fewer leads."
            )
            try:
                from app.services.autonomy_store import AutonomyStore

                AutonomyStore(path).add_notice(
                    user_id,
                    f"people_cap:outreach:cap-{cap}",
                    kind="people_cap",
                    priority="normal",
                    title="People dial cap stopped outreach",
                    body=line,
                    action_url="/",
                    action_label="Open Overview",
                )
            except Exception:  # noqa: BLE001 - a notice must not undo the cap
                pass
            return {
                "sent": 0,
                "queued": 0,
                "failed": 0,
                "skipped": len(candidates),
                "manual": 0,
                "paused": 0,
                "note": line,
                "people_cap_reached": True,
                "quota": store.quota(user_id, now=current),
                "leads": store.list_leads(user_id),
            }
    except Exception:  # noqa: BLE001 - cap check must not break unrelated sends
        pass

    rate_limited = False
    rate_note = ""
    for index, candidate in enumerate(candidates):
        lead = store.get_lead(user_id, candidate["id"])
        if lead["status"] not in {"approved", "queued"}:
            continue
        recipient = str(lead.get("email") or "").strip().lower()
        if not recipient or not _EMAIL_PATTERN.match(recipient):
            method = _lead_contact_method(lead)
            if method != "none":
                # No email, but the lead card has a real route: a contact form,
                # phone or social page. Do not call this a failed send.
                store.update_lead(
                    user_id,
                    lead["id"],
                    status="contact_ready",
                    outreach_error="",
                )
                manual += 1
            else:
                store.update_lead(
                    user_id,
                    lead["id"],
                    status="failed",
                    outreach_error=(
                        "No contact route found yet. Use Find contact info to search "
                        "again, or add an email and approve the lead again."
                    ),
                )
                failed += 1
            continue
        if store.is_suppressed(user_id, recipient) or lead.get("do_not_contact"):
            store.update_lead(
                user_id,
                lead["id"],
                status="skipped",
                outreach_error="Do not contact: this address asked to stop.",
            )
            skipped += 1
            continue
        if daily_cap is not None:
            from app.services import pipeline_store

            day_start = pipeline_store.local_day_start(current).isoformat(
                timespec="seconds"
            )
            if store.sent_since(user_id, day_start) >= int(daily_cap):
                queued += _queue_remaining(store, user_id, candidates[index:])
                note = (
                    f"Daily send cap reached ({int(daily_cap)} per day). "
                    "The rest are queued for the next day."
                )
                break
        else:
            quota = store.quota(user_id, now=current)
            if quota["limit_reached"]:
                queued += _queue_remaining(store, user_id, candidates[index:])
                note = quota["note"]
                break
        if store.has_sent_to_recipient(user_id, recipient):
            store.update_lead(
                user_id,
                lead["id"],
                status="skipped",
                outreach_error="This address was already emailed. One email per business.",
            )
            skipped += 1
            continue
        if not store.claim_send(user_id, lead["id"]):
            continue
        subject = normalize_email_identity(
            str(lead.get("suggested_email_subject") or "").strip()
        )
        if not subject:
            subject = f"Quick question about {lead['name']}"
        body = normalize_email_identity(
            str(lead.get("suggested_email_body") or "").strip()
        )
        if not body.strip():
            body = normalize_email_identity(
                f"Hi there,\n\nI came across {lead['name']} and would like to help with a simple website.\n\nHilal Shahid\nTZHHMsites"
            )
        try:
            result = mailer(recipients=[recipient], subject=subject, body=body)
        except AgentMailRateLimitError as exc:
            store.update_lead(
                user_id,
                lead["id"],
                status="queued",
                outreach_error=str(exc)[:1000],
            )
            queued += 1
            rate_limited = True
            rate_note = str(exc)
            queued += _queue_remaining(store, user_id, candidates[index + 1 :])
            break
        except Exception as exc:  # noqa: BLE001 - one failed lead must not stop the rest
            updated = store.record_send_failure(
                user_id,
                lead["id"],
                str(exc)[:1000] or "Nexus could not send this email.",
            )
            failed += 1
            if updated.get("status") == "paused":
                paused += 1
            continue
        message_id = str(result.get("message_id") or "").strip()
        thread_id = str(result.get("thread_id") or "").strip()
        sent_at = _now_iso(current)
        store.record_send(
            user_id,
            lead["id"],
            recipient=recipient,
            message_id=message_id,
            thread_id=thread_id,
            sent_at=sent_at,
        )
        try:
            email_store.record_sent(
                instruction=f"Researcher outreach: {subject}",
                recipient=recipient,
                subject=subject,
                body=body,
                provider_message_id=message_id,
                thread_id=thread_id or None,
                provider="agentmail",
                auto_sent=True,
                company_id=lead.get("company_id"),
                company_name=lead.get("name"),
                user_id=user_id,
            )
        except Exception:  # noqa: BLE001 - the email was already sent
            logger.exception("Could not record Researcher outreach in Email history.")
        try:
            inbox_store.record_outbound(
                thread_id=thread_id or message_id,
                message_id=message_id,
                from_email=AGENTMAIL_FROM_EMAIL,
                to=[recipient],
                subject=subject,
                body=body,
                auto_reply=False,
                company_id=lead.get("company_id"),
                company_name=lead.get("name"),
                user_id=user_id,
            )
        except Exception:  # noqa: BLE001 - the email was already sent
            logger.exception("Could not record Researcher outreach in the inbox view.")
        sent += 1

    if rate_limited:
        note = (
            f"{rate_note} The rest are queued and will send automatically when the "
            "AgentMail limit resets."
        )
    elif not note:
        remaining_queued = store.counts(user_id).get("queued", 0)
        if remaining_queued:
            note = (
                f"{sent} sent. {remaining_queued} queued for later because the "
                "AgentMail limit is reached."
            )
        else:
            parts: list[str] = []
            if sent:
                parts.append(f"Sent {sent} outreach email{'s' if sent != 1 else ''}.")
            if manual:
                verb = "has" if manual == 1 else "have"
                parts.append(
                    f"{manual} lead{'s' if manual != 1 else ''} {verb} no email; use the "
                    "contact form, phone or social page shown on the card."
                )
            if failed:
                parts.append(
                    f"{failed} lead{'s' if failed != 1 else ''} still "
                    f"{'needs' if failed == 1 else 'need'} a contact route. Check the error on "
                    "each lead."
                )
            if skipped:
                parts.append(
                    f"{skipped} address{'es were' if skipped != 1 else ' was'} already emailed."
                )
            if parts:
                note = ("" if sent else "No email was sent. ") + " ".join(parts)
    return {
        "sent": sent,
        "queued": queued,
        "failed": failed,
        "skipped": skipped,
        "manual": manual,
        "paused": paused,
        "note": note,
        "quota": store.quota(user_id, now=current),
        "leads": store.list_leads(user_id),
    }


def process_outreach_queue(
    database_path: str | Path | None = None,
    *,
    mailer: Callable[..., dict[str, Any]] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Send queued leads when their AgentMail window opens."""
    path = Path(database_path or settings.database_path)
    store = ResearcherStore(path)
    if mailer is None and not agentmail_service.agentmail_configured():
        return {"users": 0, "sent": 0, "queued": 0, "failed": 0, "skipped": 0, "manual": 0}
    total = {"users": 0, "sent": 0, "queued": 0, "failed": 0, "skipped": 0, "manual": 0, "paused": 0}
    for user_id in store.queued_user_ids():
        try:
            result = send_outreach(
                user_id,
                database_path=path,
                mailer=mailer,
                now=now,
                store=store,
            )
        except Exception:  # noqa: BLE001 - one account must not stop the scheduler
            logger.exception("Researcher outreach queue failed for %s.", user_id)
            continue
        total["users"] += 1
        for key in ("sent", "queued", "failed", "skipped", "manual", "paused"):
            total[key] += int(result.get(key) or 0)
    return total


def researcher_builder_prompt(lead: dict[str, Any]) -> str:
    """Hand the full public-fact profile to Builder without invented details."""
    profile = lead.get("profile") if isinstance(lead.get("profile"), dict) else {}
    socials = profile.get("socials") if isinstance(profile.get("socials"), dict) else lead.get("socials") or {}
    offerings = profile.get("what_they_offer") if isinstance(profile.get("what_they_offer"), list) else lead.get("offerings") or []
    missing = profile.get("missing_online") if isinstance(profile.get("missing_online"), list) else lead.get("missing_online") or []
    sources = profile.get("source_links") if isinstance(profile.get("source_links"), list) else lead.get("sources") or []
    social_text = ", ".join(f"{key}: {value}" for key, value in socials.items() if value) or "none listed"
    offer_text = "; ".join(str(item) for item in offerings if str(item).strip()) or "not listed"
    missing_text = "; ".join(str(item) for item in missing if str(item).strip()) or "not listed"
    source_text = "; ".join(
        f"{item.get('label', 'Source')}: {item.get('url', '')}"
        for item in sources
        if isinstance(item, dict) and item.get("url")
    ) or str(lead.get("source_url") or "not listed")
    prompt = (
        f"Build a complete website for {lead.get('name', '')}, a "
        f"{lead.get('category') or 'local business'} in "
        f"{lead.get('place') or lead.get('address') or 'the local area'}.\n\n"
        "PUBLIC FACTS ONLY. Use only the facts below. Do not invent prices, hours, "
        "testimonials, team names, years, awards, email addresses, phone numbers, "
        "or services. If a fact is missing, omit it or use a neutral section without "
        "making up details.\n"
        f"- Name: {lead.get('name', '')}\n"
        f"- Category: {lead.get('category') or 'not listed'}\n"
        f"- Address/area: {lead.get('address') or lead.get('place') or 'not listed'}\n"
        f"- Phone: {lead.get('phone') or 'not listed'}\n"
        f"- Public email: {profile.get('email') or 'not listed'}\n"
        f"- Website: {lead.get('website') or 'none listed'} (status: {lead.get('website_status') or 'none'})\n"
        f"- Social profiles: {social_text}\n"
        f"- What they offer: {offer_text}\n"
        f"- Public description: {profile.get('description') or lead.get('description') or 'not listed'}\n"
        f"- What is missing online: {missing_text}\n"
        f"- Source links: {source_text}\n"
        f"- Lead source: {lead.get('source') or 'OpenStreetMap'}\n\n"
        "Create a polished, rounded, mobile-friendly website with real copy, clear "
        "calls to action, a services or offerings section, an about section using "
        "only the facts above, and a contact section with the facts above. Use a "
        "palette drawn from the business's own world; never use Nexus teal #5ff0d3, "
        "violet or neon glow. Keep motion calm with gentle hover states only: no "
        "[data-reveal] fades, count-ups or parallax. Use real generated photo slots "
        "instead of hand-drawn decorative SVG scenes, no fake submit-only forms, "
        "never a .test email, no emoji and no placeholder text. Make it feel "
        "hand-crafted and ready for the owner to review and publish."
    )
    return prompt[:3900]


def build_draft_for_lead(
    user_id: str,
    lead_id: str,
    *,
    database_path: str | Path | None = None,
    store: ResearcherStore | None = None,
    business_store: BusinessFoundationStore | None = None,
    built_store: BuiltSiteStore | None = None,
    gateway: Any = None,
) -> dict[str, Any]:
    """Create (or return) the Builder draft linked to a lead and its thread."""
    path = Path(database_path or settings.database_path)
    store = store or ResearcherStore(path)
    business_store = business_store or BusinessFoundationStore(path)
    built_store = built_store or BuiltSiteStore(path)
    lead = store.get_lead(user_id, lead_id)
    existing_id = lead.get("built_site_id")
    if existing_id:
        existing = built_store.get(str(existing_id), user_id)
        if existing is not None:
            return {"lead": lead, "site": existing, "created": False}
        lead = store.clear_site_link(user_id, lead_id)
    title = f"{lead['name']} — website draft"
    prompt = researcher_builder_prompt(lead)
    try:
        site = built_store.create(
            prompt=prompt,
            title=title,
            html="",
            status="failed",
            error="Draft from Researcher — open in Builder to finish.",
            draft=True,
            source_lead_id=lead_id,
            source_thread_id=lead.get("email_thread_id"),
            user_id=user_id,
            record_undo=True,
        )
    except Exception as exc:  # noqa: BLE001 - keep the lead visible with the error
        store.update_lead(
            user_id,
            lead_id,
            draft_status="failed",
            draft_error=str(exc)[:1000],
        )
        raise
    next_status = "interested" if lead["status"] == "interested" else "draft_started"
    updated = store.update_lead(
        user_id,
        lead_id,
        built_site_id=site["id"],
        draft_status="started",
        draft_error="",
        status=next_status,
    )
    if lead.get("company_id"):
        try:
            company = business_store.get_company(user_id, str(lead["company_id"]))
            if company.get("status") == "new":
                business_store.update_company(
                    user_id, str(lead["company_id"]), {"status": "interested"}
                )
        except Exception:  # noqa: BLE001 - the draft still exists
            logger.exception("Could not update company status for lead %s.", lead_id)
    # Hand the interested lead to the Business quote flow once and suggest a
    # price from the known scope. A pricing failure never stops the draft.
    try:
        from app.services.quote_intake import ensure_quote_from_lead
        from app.services.quote_pricing import suggest_quote_price_for_quote

        quote = ensure_quote_from_lead(
            user_id, updated, database_path=path, store=business_store
        )
        if quote is not None and gateway is not None:
            suggest_quote_price_for_quote(
                user_id,
                quote["id"],
                database_path=path,
                store=business_store,
                gateway=gateway,
            )
    except Exception:  # noqa: BLE001 - the Builder draft already exists
        logger.exception("Could not create a quote for lead %s.", lead_id)
    return {"lead": updated, "site": site, "created": True}


def classify_reply(body: str) -> str:
    """Classify an outreach reply with plain keyword rules."""
    text = " ".join((body or "").lower().split())
    if not text:
        return "other"
    if re.fullmatch(
        r"(please\s+)?stop(?:\s+(?:emailing|contacting|sending|messaging)(?:\s+(?:me|us))?)?[\s.!,]*",
        text,
    ) or any(
        phrase in text
        for phrase in (
            "unsubscribe",
            "opt out",
            "opt-out",
            "remove me",
            "remove us",
            "remove my",
            "remove our",
            "take me off",
            "take us off",
            "stop emailing",
            "stop contacting",
            "stop sending",
            "do not contact",
            "don't contact",
            "do not email",
            "don't email",
            "do not message",
            "don't message",
            "never contact",
            "never email",
            "no more emails",
            "no more messages",
            "leave me alone",
            "leave us alone",
        )
    ):
        return "unsubscribe"
    if any(
        phrase in text
        for phrase in (
            "not interested",
            "no thanks",
            "no thank you",
            "not right now",
            "we're good",
            "we are good",
            "no need",
        )
    ):
        return "not_interested"
    if any(
        phrase in text
        for phrase in (
            "how much",
            "price",
            "pricing",
            "cost",
            "quote",
            "budget",
            "timeline",
            "how long",
            "when can you",
            "meeting",
            "schedule a call",
            "phone call",
            "call me",
            "contract",
            "terms",
            "proposal",
            "invoice",
            "payment",
            "availability",
        )
    ):
        return "needs_decision"
    if any(
        phrase in text
        for phrase in (
            "interested",
            "yes",
            "tell me more",
            "more info",
            "more information",
            "details",
            "sounds good",
            "let's talk",
            "lets talk",
            "would like",
            "need a website",
            "want a website",
            "send me",
            "portfolio",
            "examples",
            "i'd like",
            "i would like",
        )
    ):
        return "interested"
    if any(
        phrase in text
        for phrase in (
            "address",
            "where are you",
            "location",
            "phone",
            "hours",
            "open",
            "what do you offer",
            "menu",
            "services",
            "what do you do",
            "who are you",
            "what is this",
        )
    ):
        return "question"
    return "other"


def _profile_context(lead: dict[str, Any]) -> str:
    profile = lead.get("profile") if isinstance(lead.get("profile"), dict) else {}
    socials = profile.get("socials") if isinstance(profile.get("socials"), dict) else lead.get("socials") or {}
    offerings = profile.get("what_they_offer") if isinstance(profile.get("what_they_offer"), list) else lead.get("offerings") or []
    lines = [
        f"Business: {lead.get('name', '')}",
        f"Category: {lead.get('category') or 'not listed'}",
        f"Address/area: {lead.get('address') or lead.get('place') or 'not listed'}",
        f"Phone: {lead.get('phone') or 'not listed'}",
        f"Public email: {profile.get('email') or 'not listed'}",
        f"Website: {lead.get('website') or 'none listed'}",
        f"Social profiles: {', '.join(f'{k}: {v}' for k, v in socials.items() if v) or 'none listed'}",
        f"What they offer: {'; '.join(str(item) for item in offerings) or 'not listed'}",
    ]
    return "\n".join(lines)


def _is_bounced_reply(message: dict[str, Any], body: str) -> bool:
    haystack = " ".join(
        str(message.get(key) or "") for key in ("subject", "from_email", "from", "body")
    ).lower()
    if not body and not str(message.get("subject") or "").strip():
        haystack = haystack + " " + body.lower()
    phrases = (
        "undeliverable",
        "undelivered mail",
        "mail delivery failed",
        "delivery status notification",
        "delivery failure",
        "mailbox not found",
        "address not found",
        "recipient not found",
        "message bounced",
        "returned mail",
    )
    return any(phrase in haystack for phrase in phrases)


def draft_reply_for_lead(
    lead: dict[str, Any], body: str, classification: str
) -> str:
    """Ready-to-send plain reply draft for the owner to approve or edit."""
    name = str(lead.get("name") or "your business")
    greeting = str(lead.get("contact_person") or "").strip() or "there"
    if classification == "question":
        opening = (
            f"Thanks for your question about {name}. "
            "I can share the details you need before we go further."
        )
    else:
        opening = (
            f"Thanks for getting back to me about {name}. "
            "I can answer your question before we go further."
        )
    return (
        f"Hi {greeting},\n\n"
        f"{opening}\n\n"
        "Would you like me to send a few simple website examples and next steps?\n\n"
        "Hilal Shahid\n"
        "TZHHMsites"
    )


def handle_outreach_reply(
    database_path: str | Path,
    message: dict[str, Any],
    match: dict[str, Any] | None = None,
    *,
    store: ResearcherStore | None = None,
    business_store: BusinessFoundationStore | None = None,
    built_store: BuiltSiteStore | None = None,
    gateway: Any = None,
) -> dict[str, Any]:
    """Update the lead from an inbound reply and decide whether Nexus replies."""
    from app.services import pipeline_store
    from app.services.partner_store import PartnerStore

    path = Path(database_path)
    store = store or ResearcherStore(path)
    business_store = business_store or BusinessFoundationStore(path)
    built_store = built_store or BuiltSiteStore(path)
    match = match or {}
    lead = store.find_lead_for_reply(
        thread_id=str(message.get("thread_id") or ""),
        company_id=match.get("company_id"),
        email=str(message.get("from_email") or ""),
    )
    if lead is None:
        return {"matched": False}
    user_id = str(lead.get("user_id") or "local-owner")
    body = str(message.get("body") or "").strip()[:8000]
    if _is_bounced_reply(message, body):
        classification = "bounced"
    else:
        classification = classify_reply(body)
    category = {
        "interested": "interested",
        "not_interested": "not_interested",
        "question": "question",
        "needs_decision": "question",
        "other": "question",
        "unsubscribe": "opt_out",
        "bounced": "bounced",
    }.get(classification, "question")
    skip_auto_reply = True
    reason = ""
    alert = ""
    reply_draft: str | None = None
    if classification == "unsubscribe":
        status = "not_interested"
        reason = "The sender asked not to be contacted."
    elif classification == "not_interested":
        status = "not_interested"
        reason = "The sender is not interested."
    elif classification == "bounced":
        status = "bounced"
        alert = "bounced"
        reason = "The email bounced. The address was suppressed."
    elif classification == "interested":
        status = "interested"
        alert = "interested"
        reason = "Interested reply — the owner was alerted and a Builder draft was started."
    elif classification in {"needs_decision", "question", "other"}:
        status = "replied"
        alert = "needs_decision"
        reply_draft = draft_reply_for_lead(lead, body, classification)
        reason = "A question needs the owner. A draft reply is ready for approval."
    else:
        status = "replied"
        alert = "needs_decision"
        reply_draft = draft_reply_for_lead(lead, body, classification)
        reason = "This reply needs a decision from the owner."
    updated = store.record_reply(
        user_id,
        lead["id"],
        body=body,
        classification=classification,
        alert=alert,
        status=status,
        reply_draft=reply_draft,
    )
    if classification == "unsubscribe":
        updated = store.mark_do_not_contact(
            user_id, lead["id"], "The sender asked not to be contacted."
        )
    elif classification == "bounced":
        email = str(lead.get("email") or "").strip().lower()
        if email:
            pipeline_store.add_suppression(
                path,
                user_id,
                email,
                reason="Email bounced.",
                lead_id=lead["id"],
            )
    if lead.get("company_id"):
        try:
            if classification == "interested":
                business_store.update_company(
                    user_id, str(lead["company_id"]), {"status": "interested"}
                )
            elif classification in {"unsubscribe", "not_interested"}:
                business_store.update_company(
                    user_id, str(lead["company_id"]), {"status": "lost"}
                )
        except Exception:  # noqa: BLE001 - the reply is already saved on the lead
            logger.exception("Could not update company status for reply on lead %s.", lead["id"])
    if classification == "interested":
        try:
            built = build_draft_for_lead(
                user_id,
                lead["id"],
                database_path=path,
                store=store,
                business_store=business_store,
                built_store=built_store,
                gateway=gateway,
            )
            updated = built["lead"]
        except Exception as exc:  # noqa: BLE001 - the alert still reaches the owner
            logger.exception("Could not start Builder draft for interested lead %s.", lead["id"])
            updated = store.update_lead(
                user_id,
                lead["id"],
                draft_status="failed",
                draft_error=str(exc)[:1000],
            )
        try:
            PartnerStore(path).record_interested_lead(
                user_id,
                updated,
                reply=body,
                sent_summary="",
                built_site_id=updated.get("built_site_id"),
                built_site_url=(
                    f"/websites?site={updated.get('built_site_id')}"
                    if updated.get("built_site_id")
                    else ""
                ),
            )
        except Exception:  # noqa: BLE001 - the reply is already saved on the lead
            logger.exception("Could not add interested lead %s to Partners.", lead["id"])
    try:
        pipeline_store.log_job(
            path,
            user_id,
            "reply",
            f"Reply from {lead.get('name') or 'lead'}: {category}",
            "ok",
            f"{lead.get('name') or 'Lead'} replied: {category}",
            detail={
                "lead_id": lead["id"],
                "classification": classification,
                "category": category,
                "from_email": str(message.get("from_email") or ""),
                "subject": str(message.get("subject") or ""),
                "body": body[:1000],
                "reply_draft": reply_draft or "",
                "auto_reply": False,
            },
            lead_id=lead["id"],
        )
    except Exception:  # noqa: BLE001 - logging must not lose the reply
        logger.exception("Could not log reply job for lead %s.", lead["id"])
    return {
        "matched": True,
        "lead": updated,
        "classification": classification,
        "category": category,
        "skip_auto_reply": skip_auto_reply,
        "reason": reason,
        "reply_draft": reply_draft or "",
        "profile_context": _profile_context(updated),
    }
