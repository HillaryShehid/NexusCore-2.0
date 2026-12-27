"""The autonomous 15-minute Nexus pass.

One call checks the existing Nexus records, takes only safe actions, writes a
short pass-log row, and creates deduped owner notices. An external scheduler
(Cloudflare Worker cron) calls the authenticated endpoint so the pass still
fires after Render sleeps.

Safety rules enforced here:
- never publishes a site, deletes data, spends or sends money;
- outreach goes only through the existing approved/queued AgentMail ramp path;
- customer replies use the existing safe auto-reply path;
- risky or unclear items become a one-line "needs you" notice;
- overlapping passes are skipped by an atomic lock.
"""

from __future__ import annotations

import hashlib
import logging
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4
from zoneinfo import ZoneInfo

from app.core.config import settings
from app.db import connect, is_transient_database_error
from app.services import account_dials, agentmail_service
from app.services.agentmail_service import AGENTMAIL_INBOX_ID
from app.services import pipeline_store
from app.services.auto_pipeline import build_site_for_lead, run_pipeline_pass
from app.services.autonomy_store import AutonomyStore
from app.services.built_site_store import BuiltSiteStore
from app.services.business_foundation_store import BusinessFoundationStore
from app.services.email_inbox import sync_agentmail_inbox
from app.services.email_inbox_store import EmailInboxStore
from app.services.email_store import EmailStore
from app.services.owner_store import OwnerStore
from app.services.push_service import PushService
from app.services.quote_intake import resolve_owner_user_id
from app.services.researcher_outreach import build_draft_for_lead, send_outreach
from app.services.researcher_store import ResearcherStore
from app.services.sale_watch import build_gateway_for_user, check_site_watches
from app.services.tool_run_store import ToolRunStore

logger = logging.getLogger(__name__)

TORONTO = ZoneInfo("America/Toronto")
QUIET_START_HOUR = 22
QUIET_END_HOUR = 7
RECENT_WINDOW = timedelta(minutes=20)
NEW_ITEM_WINDOW = timedelta(hours=24)
DRAFT_SITTING_AGE = timedelta(minutes=30)
MAX_NEW_NOTICES_PER_PASS = 40
# A read-only check retries a short Turso hiccup before it tells the owner.
PASS_RETRY_DELAYS_SECONDS = (0.5, 1.5)

_AUTOMATED_SKIP_PHRASES = (
    "automated",
    "label that disables",
    "auto-submitted",
    "no readable text",
    "nexus mailbox",
    "sender address is missing",
)
_OWNER_SKIP_PHRASES = (
    "owner",
    "decision",
    "waiting",
    "quota",
    "limit",
    "interested",
)


def _utc_now(now: datetime | None = None) -> datetime:
    if now is None:
        return datetime.now(timezone.utc)
    if now.tzinfo is None:
        return now.replace(tzinfo=timezone.utc)
    return now.astimezone(timezone.utc)


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat(timespec="seconds")


def _parse_time(value: Any) -> datetime | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _short(value: Any, limit: int = 180) -> str:
    text = " ".join(str(value or "").split())
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 3)].rstrip() + "..."


def _hash(value: Any) -> str:
    return hashlib.sha256(str(value or "").encode("utf-8")).hexdigest()[:16]


def _is_quiet_hours(moment: datetime) -> bool:
    local = moment.astimezone(TORONTO)
    return local.hour >= QUIET_START_HOUR or local.hour < QUIET_END_HOUR


def _money(cents: Any) -> str:
    try:
        amount = int(cents) / 100.0
    except (TypeError, ValueError):
        return "$0"
    if amount.is_integer():
        return f"${amount:,.0f}"
    return f"${amount:,.2f}"


def _is_automated_skip(error: str) -> bool:
    lowered = (error or "").lower()
    return any(phrase in lowered for phrase in _AUTOMATED_SKIP_PHRASES)


def _needs_owner_skip(error: str) -> bool:
    lowered = (error or "").lower()
    return any(phrase in lowered for phrase in _OWNER_SKIP_PHRASES)


def _addresses_match(message: dict[str, Any], email: str) -> bool:
    target = (email or "").strip().lower()
    if not target:
        return False
    if str(message.get("from_email") or "").strip().lower() == target:
        return True
    for item in message.get("to") or []:
        if str(item or "").strip().lower() == target:
            return True
    return False


def _gateway_for(app: Any, user_id: str) -> Any:
    if app is None:
        return None
    try:
        return build_gateway_for_user(app, user_id)
    except Exception:  # noqa: BLE001 - model options are optional for checks
        logger.exception("Could not build a model gateway for the Nexus pass.")
        return None


def _deliver_push(
    push: PushService,
    store: AutonomyStore,
    user_id: str,
    notice: dict[str, Any],
    moment: datetime,
) -> None:
    notice_id = int(notice["id"])
    # A notice that already went out is never pushed a second time.
    if notice.get("push_status") == "sent" or notice.get("pushed_at"):
        return
    if notice.get("seen_at"):
        store.set_push_status(notice_id, user_id, "skipped")
        return
    if not getattr(push, "enabled", False):
        store.set_push_status(notice_id, user_id, "skipped")
        return
    try:
        subscriptions = push.store.count(user_id)
    except Exception:  # noqa: BLE001 - push is optional
        subscriptions = 0
    if subscriptions <= 0:
        store.set_push_status(notice_id, user_id, "skipped")
        return
    try:
        sent = int(push.send_notice(notice) or 0)
    except Exception:  # noqa: BLE001 - one notice must not break the pass
        logger.exception("Push delivery failed for Nexus notice %s.", notice_id)
        sent = 0
    if sent > 0:
        store.set_push_status(notice_id, user_id, "sent", pushed_at=_iso(moment))
    else:
        store.set_push_status(notice_id, user_id, "failed")


def _deliver_notifications(
    push: PushService,
    store: AutonomyStore,
    user_id: str,
    new_notices: list[dict[str, Any]],
    *,
    quiet: bool,
    moment: datetime,
) -> None:
    for notice in new_notices:
        if notice.get("push_status") == "quiet":
            continue
        _deliver_push(push, store, user_id, notice, moment)
    if quiet:
        return
    since_iso = _iso(moment - NEW_ITEM_WINDOW)
    try:
        pending = store.quiet_notices(user_id, since_iso=since_iso)
    except Exception:  # noqa: BLE001 - never fail a pass for optional push
        logger.exception("Could not read quiet Nexus notices.")
        return
    for notice in pending:
        _deliver_push(push, store, user_id, notice, moment)


def run_autonomy_pass(
    app: Any,
    *,
    trigger: str = "cron",
    now: datetime | None = None,
    database_path: str | Path | None = None,
    owner_id: str | None = None,
    push_service: PushService | None = None,
) -> dict[str, Any]:
    """Run one pass under a cross-instance lock and write a job-log row."""
    state_path = getattr(getattr(app, "state", None), "database_path", None)
    path = Path(database_path or state_path or settings.database_path)
    owner = owner_id or resolve_owner_user_id(path)
    store = AutonomyStore(path)
    moment = _utc_now(now)
    token = uuid4().hex
    if not store.claim_lock(owner, token, moment.timestamp()):
        return {
            "status": "skipped",
            "reason": "A Nexus pass is already running.",
            "pass": None,
        }
    started_at = _iso(moment)
    push = push_service or PushService(path)
    try:
        checked, did, needs, new_notices, summary = _run_pass(
            app,
            path,
            owner,
            store,
            moment,
            push,
        )
        quiet = _is_quiet_hours(moment)
        _deliver_notifications(
            push,
            store,
            owner,
            new_notices,
            quiet=quiet,
            moment=moment,
        )
        finished = moment if now is not None else _utc_now()
        record = store.record_pass(
            owner,
            trigger=trigger,
            started_at=started_at,
            finished_at=_iso(finished),
            checked=checked,
            did=did,
            needs=needs,
            notified=len(new_notices),
            status="ok",
            summary=summary,
        )
        return {
            "status": "ran",
            "pass": record,
            "quiet": quiet,
            "reason": "",
        }
    except Exception as exc:  # noqa: BLE001 - always leave a readable row
        logger.exception("Autonomous Nexus pass failed.")
        finished = moment if now is not None else _utc_now()
        try:
            record = store.record_pass(
                owner,
                trigger=trigger,
                started_at=started_at,
                finished_at=_iso(finished),
                checked={},
                did=[],
                needs=["The pass stopped early. Open the backend log for details."],
                notified=0,
                status="error",
                summary=f"Pass failed: {_short(exc, 120)}",
            )
        except Exception:  # noqa: BLE001 - release the lock in finally
            logger.exception("Could not write the failed Nexus pass row.")
            record = None
        return {
            "status": "error",
            "pass": record,
            "reason": _short(exc, 200),
        }
    finally:
        try:
            store.release_lock(owner, token)
        except Exception:  # noqa: BLE001 - lock TTL recovers if release fails
            logger.exception("Could not release the Nexus pass lock.")


def _run_pass(
    app: Any,
    path: Path,
    user_id: str,
    store: AutonomyStore,
    moment: datetime,
    push: PushService,
) -> tuple[
    dict[str, int],
    list[str],
    list[str],
    list[dict[str, Any]],
    str,
]:
    autonomy_on = account_dials.autonomy_enabled(path, user_id)
    business = BusinessFoundationStore(path)
    researcher = ResearcherStore(path)
    built_store = BuiltSiteStore(path)
    inbox = EmailInboxStore(path)
    email_store = EmailStore(path)
    tool_store = ToolRunStore(path)
    owner_store = OwnerStore(path)

    checked: dict[str, int] = {
        "quotes": 0,
        "researcher_leads": 0,
        "follow_ups": 0,
        "emails": 0,
        "drafts": 0,
        "built_sites": 0,
        "payments": 0,
        "watches": 0,
        "errors": 0,
    }
    did: list[str] = []
    needs: list[str] = []
    new_notices: list[dict[str, Any]] = []
    need_keys: set[str] = set()
    quiet = _is_quiet_hours(moment)
    gateway_box: dict[str, Any] = {"value": None}

    def gateway() -> Any:
        if gateway_box["value"] is None:
            gateway_box["value"] = _gateway_for(app, user_id)
        return gateway_box["value"]

    def _add_notice(
        dedupe_key: str,
        *,
        kind: str,
        priority: str,
        title: str,
        body: str = "",
        action_url: str = "",
        action_label: str = "",
    ) -> dict[str, Any] | None:
        if len(new_notices) >= MAX_NEW_NOTICES_PER_PASS:
            return None
        push_status = "quiet" if quiet and priority != "urgent" else "pending"
        notice, created = store.add_notice(
            user_id,
            dedupe_key,
            kind=kind,
            priority=priority,
            title=title,
            body=body,
            action_url=action_url,
            action_label=action_label,
            push_status=push_status,
            created_at=_iso(moment),
        )
        if created and notice is not None:
            new_notices.append(notice)
        return notice

    def notify(
        dedupe_key: str,
        *,
        kind: str,
        priority: str,
        title: str,
        body: str = "",
        action_url: str = "",
        action_label: str = "",
    ) -> dict[str, Any] | None:
        return _add_notice(
            dedupe_key,
            kind=kind,
            priority=priority,
            title=title,
            body=body,
            action_url=action_url,
            action_label=action_label,
        )

    def need(
        dedupe_key: str,
        *,
        kind: str,
        priority: str,
        title: str,
        body: str = "",
        action_url: str = "",
        action_label: str = "",
    ) -> dict[str, Any] | None:
        if dedupe_key not in need_keys:
            need_keys.add(dedupe_key)
            needs.append(f"{title}: {body}" if body else title)
        return _add_notice(
            dedupe_key,
            kind=kind,
            priority=priority,
            title=title,
            body=body,
            action_url=action_url,
            action_label=action_label,
        )

    def guard(
        area: str,
        label: str,
        fn: Callable[[], None],
        *,
        retry_safe: bool = True,
    ) -> None:
        attempts = len(PASS_RETRY_DELAYS_SECONDS) + 1 if retry_safe else 1
        for attempt in range(attempts):
            try:
                fn()
            except Exception as exc:  # noqa: BLE001 - one check must not stop the pass
                if (
                    attempt < attempts - 1
                    and is_transient_database_error(exc)
                ):
                    logger.warning(
                        "Autonomous pass check hit a short database error (%s); "
                        "retrying attempt %s of %s.",
                        area,
                        attempt + 2,
                        attempts,
                    )
                    time.sleep(PASS_RETRY_DELAYS_SECONDS[attempt])
                    continue
                logger.exception("Autonomous pass check failed: %s", area)
                need(
                    f"pass:{area}",
                    kind="error",
                    priority="normal",
                    title=f"Nexus could not check {label}",
                    body=_short(str(exc) or "The check failed.", 180),
                    action_url="/",
                    action_label="Open Overview",
                )
                return
            # The area is healthy again: clear an older alert for it so a later
            # real failure can notify once more.
            try:
                store.clear_notices(user_id, f"pass:{area}")
            except Exception:  # noqa: BLE001 - cleanup must not fail the pass
                logger.exception("Could not clear the old %s pass notice.", area)
            return

    # --------------------------------------------------------------- quotes
    def check_quotes() -> None:
        quotes = business.list_quotes(user_id, limit=100)
        checked["quotes"] = len(quotes)
        for quote in quotes:
            # A quote created from email or a lead with no model yet gets its
            # price suggestion on the next pass with a real gateway.
            if (
                quote.get("price_status") == "pending"
                and quote.get("accepted_price_cents") is None
                and gateway() is not None
            ):
                try:
                    from app.services.quote_pricing import (
                        suggest_quote_price_for_quote,
                    )

                    suggest_quote_price_for_quote(
                        user_id,
                        quote["id"],
                        database_path=path,
                        store=business,
                        gateway=gateway(),
                    )
                except Exception:  # noqa: BLE001 - pricing is best effort per pass
                    logger.exception(
                        "Could not suggest a price for quote %s during a pass.",
                        quote.get("id"),
                    )
            business_name = quote.get("business_name") or "a business"
            created = _parse_time(quote.get("created_at"))
            # Leads already get an "Interested lead" notice; do not send a
            # second notice for the quote that was handed off from that lead.
            if (
                quote.get("source") != "Researcher lead"
                and created
                and moment - created <= NEW_ITEM_WINDOW
            ):
                need(
                    f"quote:{quote['id']}:new",
                    kind="quote",
                    priority="normal",
                    title=f"New quote request: {business_name}",
                    body=(
                        f"{quote.get('name') or 'Someone'} asked about "
                        f"{_short(quote.get('need'), 120)}. Review it in Business."
                    ),
                    action_url="/business",
                    action_label="Open Business",
                )
            for step in ("notification", "reply", "draft"):
                status = str(quote.get(f"{step}_status") or "")
                if status != "failed":
                    continue
                error = str(quote.get(f"{step}_error") or "The step failed.")
                need(
                    f"quote:{quote['id']}:{step}_failed:{_hash(error)}",
                    kind="error",
                    priority="normal",
                    title=f"Quote {step} failed: {business_name}",
                    body=_short(error, 180),
                    action_url="/business",
                    action_label="Open Business",
                )

    guard("quotes", "quotes", check_quotes)

    # ------------------------------------------------------------ researcher
    def check_researcher() -> None:
        leads = researcher.list_leads(user_id, limit=500)
        checked["researcher_leads"] = len(leads)
        interested = [
            lead
            for lead in leads
            if lead.get("status") == "interested"
            or lead.get("reply_alert") == "interested"
        ]
        interested_ids = {str(lead["id"]) for lead in interested}
        for lead in interested:
            name = str(lead.get("name") or "Lead")
            lead_id = str(lead["id"])
            built_id = lead.get("built_site_id")
            existing_site = None
            if built_id:
                try:
                    existing_site = built_store.get(str(built_id), user_id)
                except Exception:  # noqa: BLE001 - lookup is best effort
                    existing_site = None
            if autonomy_on and existing_site is None:
                try:
                    result = build_draft_for_lead(
                        user_id,
                        lead_id,
                        database_path=path,
                        store=researcher,
                        business_store=business,
                        built_store=built_store,
                        gateway=gateway(),
                    )
                    lead = result["lead"]
                    if result.get("created"):
                        did.append(f"Started a Builder draft for {name}.")
                    else:
                        did.append(f"Linked the existing Builder draft for {name}.")
                except Exception as exc:  # noqa: BLE001 - keep checking other leads
                    error = str(exc) or "The Builder draft could not start."
                    need(
                        f"lead:{lead_id}:draft_failed:{_hash(error)}",
                        kind="job",
                        priority="urgent",
                        title=f"Builder draft failed: {name}",
                        body=_short(error, 180),
                        action_url="/research",
                        action_label="Open Researcher",
                    )
            site_gateway = gateway()
            site_configured = bool(getattr(site_gateway, "configured", False))
            if (
                autonomy_on
                and lead.get("built_site_id")
                and site_configured
                and not pipeline_store.pipeline_paused(path)
            ):
                linked = built_store.get(str(lead.get("built_site_id")), user_id)
                if linked is not None and linked.get("status") != "ready":
                    try:
                        built_outcome = build_site_for_lead(
                            path,
                            user_id,
                            lead_id,
                            gateway=site_gateway,
                            now=moment,
                            built_store=built_store,
                        )
                        if built_outcome.get("built"):
                            lead = built_outcome.get("lead") or lead
                            site = built_outcome.get("site") or {}
                            did.append(f"Built a review website for {name}.")
                            _add_notice(
                                f"lead:{lead_id}:site_built:{site.get('id')}",
                                kind="lead",
                                priority="normal",
                                title=f"Website built for review: {name}",
                                body=(
                                    "Checklist passed. Not published. Open the site and approve it before publishing."
                                    if (site.get("checklist") or {}).get("launch_ready")
                                    else "Required checklist points need fixes. Not published. Open the site to review and fix before publishing."
                                ),
                                action_url="/websites",
                                action_label="Review site",
                            )
                    except Exception as exc:  # noqa: BLE001 - keep checking other leads
                        logger.exception("Builder handoff failed for lead %s", lead_id)
                        _add_notice(
                            f"lead:{lead_id}:build_failed:{_hash(str(exc))}",
                            kind="error",
                            priority="urgent",
                            title=f"Website build failed: {name}",
                            body=_short(str(exc), 180),
                            action_url="/websites",
                            action_label="Open Websites",
                        )
            has_draft = bool(lead.get("built_site_id"))
            need(
                f"lead:{lead_id}:interested",
                kind="lead",
                priority="normal",
                title=f"Interested lead: {name}",
                body=(
                    "They replied with interest. A Builder draft is ready for you to review."
                    if has_draft
                    else "They replied with interest. Open Researcher to check the lead."
                ),
                action_url="/research",
                action_label="Open Researcher",
            )
            if lead.get("draft_status") == "failed":
                error = str(lead.get("draft_error") or "The Builder draft failed.")
                need(
                    f"lead:{lead_id}:draft_failed:{_hash(error)}",
                    kind="job",
                    priority="urgent",
                    title=f"Builder draft failed: {name}",
                    body=_short(error, 180),
                    action_url="/research",
                    action_label="Open Researcher",
                )
        for lead in leads:
            name = str(lead.get("name") or "Lead")
            lead_id = str(lead["id"])
            if lead.get("status") == "review":
                need(
                    f"lead:{lead_id}:review",
                    kind="lead",
                    priority="low",
                    title=f"New lead ready for review: {name}",
                    body="Approve or skip it in Researcher.",
                    action_url="/research",
                    action_label="Open Researcher",
                )
            if lead.get("reply_alert") == "needs_decision":
                need(
                    f"lead:{lead_id}:decision",
                    kind="lead",
                    priority="normal",
                    title=f"A reply needs your call: {name}",
                    body=(
                        f"{_short(lead.get('reply_body'), 130)} "
                        + (
                            f"Draft reply ready: {_short(lead.get('reply_draft'), 260)} "
                            if lead.get("reply_draft")
                            else ""
                        )
                        + "Open Researcher to approve or edit before sending."
                    ),
                    action_url="/research",
                    action_label="Open Researcher",
                )
            if lead.get("draft_status") == "failed" and lead_id not in interested_ids:
                error = str(lead.get("draft_error") or "The Builder draft failed.")
                need(
                    f"lead:{lead_id}:draft_failed:{_hash(error)}",
                    kind="job",
                    priority="urgent",
                    title=f"Builder draft failed: {name}",
                    body=_short(error, 180),
                    action_url="/research",
                    action_label="Open Researcher",
                )

        def report_failed_leads(items: list[dict[str, Any]]) -> None:
            for lead in items:
                if lead.get("status") != "failed":
                    continue
                name = str(lead.get("name") or "Lead")
                lead_id = str(lead["id"])
                error = str(lead.get("outreach_error") or "Outreach failed.")
                updated = _parse_time(lead.get("updated_at"))
                if updated and moment - updated <= RECENT_WINDOW:
                    need(
                        f"lead:{lead_id}:outreach_failed:{_hash(error)}",
                        kind="error",
                        priority="normal",
                        title=f"Outreach failed: {name}",
                        body=_short(error, 180),
                        action_url="/research",
                        action_label="Open Researcher",
                    )

        waiting = [lead for lead in leads if lead.get("status") in {"approved", "queued"}]
        checked["leads_no_outreach"] = len(waiting)
        if waiting and (
            pipeline_store.pipeline_paused(path) or pipeline_store.sending_paused(path)
        ):
            waiting = []
        if waiting and autonomy_on:
            try:
                result = send_outreach(
                    user_id,
                    database_path=path,
                    now=moment,
                    store=researcher,
                    business_store=business,
                )
                sent = int(result.get("sent") or 0)
                queued = int(result.get("queued") or 0)
                failed = int(result.get("failed") or 0)
                if sent:
                    did.append(
                        f"Sent {sent} approved outreach email"
                        f"{'s' if sent != 1 else ''}."
                    )
                if queued:
                    did.append(
                        f"Queued {queued} approved outreach email"
                        f"{'s' if queued != 1 else ''} for the next AgentMail window."
                    )
                if failed:
                    did.append(
                        f"{failed} approved outreach email"
                        f"{'s' if failed != 1 else ''} could not send; review the lead error."
                    )
            except Exception as exc:  # noqa: BLE001 - report once, keep the pass going
                error = str(exc) or "Approved outreach is waiting."
                need(
                    f"outreach:blocked:{_hash(error)}",
                    kind="job",
                    priority="normal",
                    title="Approved outreach is waiting",
                    body=_short(error, 180),
                    action_url="/research",
                    action_label="Open Researcher",
                )
        # Refresh after outreach so a send failure is reported in this same pass.
        report_failed_leads(researcher.list_leads(user_id, limit=500))

    # ---------------------------------------------------------------- email
    threads: list[dict[str, Any]] = []

    def check_email() -> None:
        nonlocal threads
        configured = agentmail_service.agentmail_configured()
        if configured:
            try:
                sync_result = sync_agentmail_inbox(
                    path,
                    gateway=gateway(),
                    auto_reply=gateway() is not None and autonomy_on,
                )
                auto_replied = int(sync_result.get("auto_replied") or 0)
                checked["emails"] = int(sync_result.get("checked") or 0)
                pipeline_store.log_job(
                    path,
                    user_id,
                    "replies",
                    "Inbox poll",
                    "ok",
                    (
                        f"Checked inbox: {int(sync_result.get('new_messages') or 0)} new message(s); "
                        "matched replies were classified and logged. Nothing auto-replied without approval."
                    ),
                    detail={
                        "new_messages": int(sync_result.get("new_messages") or 0),
                        "checked": int(sync_result.get("checked") or 0),
                        "errors": sync_result.get("errors") or [],
                    },
                    created_at=_iso(moment),
                    finished_at=_iso(moment),
                )
                if auto_replied:
                    did.append(
                        f"Answered {auto_replied} simple customer email"
                        f"{'s' if auto_replied != 1 else ''} automatically."
                    )
                for error in sync_result.get("errors") or []:
                    text = str(error)
                    need(
                        f"email:sync_error:{_hash(text)}",
                        kind="error",
                        priority="normal",
                        title="Email check had a problem",
                        body=_short(text, 180),
                        action_url="/email",
                        action_label="Open Email",
                    )
            except Exception as exc:  # noqa: BLE001 - keep inspecting stored mail
                error = str(exc) or "The shared inbox sync failed."
                need(
                    f"email:sync_error:{_hash(error)}",
                    kind="error",
                    priority="normal",
                    title="Email check had a problem",
                    body=_short(error, 180),
                    action_url="/email",
                    action_label="Open Email",
                )
        threads = inbox.list_threads(limit=100)
        checked["emails"] = max(checked["emails"], len(threads))
        recent = inbox.recent_messages(limit=200)

        def lead_for(message: dict[str, Any]) -> dict[str, Any] | None:
            try:
                return researcher.find_lead_for_reply(
                    thread_id=str(message.get("thread_id") or ""),
                    company_id=message.get("matched_company_id"),
                    email=str(message.get("from_email") or ""),
                )
            except Exception:  # noqa: BLE001 - matching is best effort
                return None

        def subject_for(message: dict[str, Any], thread: dict[str, Any] | None = None) -> str:
            return _short(
                message.get("subject")
                or (thread or {}).get("subject")
                or message.get("from_name")
                or message.get("from_email")
                or "a customer",
                60,
            )

        def sender_for(message: dict[str, Any]) -> str:
            return str(
                message.get("from_name")
                or message.get("from_email")
                or "A customer"
            )

        # Recent inbound messages: every new customer reply gets one notice,
        # and unanswered/failed ones become "needs you" items.
        for message in recent:
            if str(message.get("direction") or "") != "inbound":
                continue
            if str(message.get("from_email") or "").lower() == AGENTMAIL_INBOX_ID.lower():
                continue
            status = str(message.get("auto_reply_status") or "pending")
            error = str(message.get("auto_reply_error") or "")
            if status == "skipped" and _is_automated_skip(error):
                continue
            stamp = (
                _parse_time(message.get("timestamp"))
                or _parse_time(message.get("created_at"))
            )
            if not stamp or moment - stamp > NEW_ITEM_WINDOW:
                continue
            msg_id = str(message.get("id") or message.get("message_id") or "")
            if not msg_id:
                continue
            lead = lead_for(message)
            title = f"New customer reply: {subject_for(message)}"
            preview = _short(
                message.get("preview") or message.get("body") or "No preview.",
                140,
            )
            key = f"email:{msg_id}:customer_reply"
            if status == "replied":
                notify(
                    key,
                    kind="email",
                    priority="normal",
                    title=title,
                    body=f"{sender_for(message)}: {preview} Nexus replied automatically.",
                    action_url="/email",
                    action_label="Open Email",
                )
                continue
            if status in {"failed", "pending", "processing"}:
                if lead is None or status != "skipped":
                    body = f"{sender_for(message)}: {preview}"
                    if error:
                        body += f" ({_short(error, 90)})"
                    else:
                        body += " Nexus has not answered yet."
                    need(
                        key,
                        kind="email",
                        priority="normal",
                        title=f"Customer reply waiting: {subject_for(message)}",
                        body=body,
                        action_url="/email",
                        action_label="Open Email",
                    )
            elif status == "skipped" and _needs_owner_skip(error):
                if lead is not None and (
                    "interested" in error.lower() or "decision" in error.lower()
                ):
                    continue
                need(
                    key,
                    kind="email",
                    priority="normal",
                    title=f"Customer reply needs you: {subject_for(message)}",
                    body=f"{sender_for(message)}: {preview} ({_short(error, 100)})",
                    action_url="/email",
                    action_label="Open Email",
                )

        # Latest message in any thread still inbound and unanswered: older
        # messages must also surface, not only mail from the last 24 hours.
        for thread in threads:
            messages = thread.get("messages") or []
            if not messages:
                continue
            latest = messages[-1]
            if str(latest.get("direction") or "") != "inbound":
                continue
            if str(latest.get("from_email") or "").lower() == AGENTMAIL_INBOX_ID.lower():
                continue
            status = str(latest.get("auto_reply_status") or "pending")
            error = str(latest.get("auto_reply_error") or "")
            if status == "skipped" and _is_automated_skip(error):
                continue
            actionable = status in {"failed", "pending", "processing"} or (
                status == "skipped" and _needs_owner_skip(error)
            )
            if not actionable:
                continue
            msg_id = str(latest.get("id") or latest.get("message_id") or "")
            if not msg_id:
                continue
            lead = lead_for(latest)
            if lead is not None and (
                status == "skipped"
                and ("interested" in error.lower() or "decision" in error.lower())
            ):
                continue
            preview = _short(
                latest.get("preview") or latest.get("body") or "No preview.",
                140,
            )
            body = f"{sender_for(latest)}: {preview}"
            if error:
                body += f" ({_short(error, 90)})"
            else:
                body += " Nexus has not answered yet."
            need(
                f"email:{msg_id}:customer_reply",
                kind="email",
                priority="normal",
                title=f"Customer reply waiting: {subject_for(latest, thread)}",
                body=body,
                action_url="/email",
                action_label="Open Email",
            )

        # Drafts sitting unsent for more than half an hour.
        emails = email_store.list_emails(user_id, limit=100)
        drafts = [item for item in emails if item.get("status") == "draft"]
        checked["drafts"] = len(drafts)
        for draft in drafts:
            updated = _parse_time(draft.get("updated_at") or draft.get("created_at"))
            if updated and moment - updated < DRAFT_SITTING_AGE:
                continue
            draft_id = str(draft.get("id") or "")
            if not draft_id:
                continue
            need(
                f"email_draft:{draft_id}:unsent",
                kind="email_draft",
                priority="low",
                title=f"Draft still unsent: {_short(draft.get('subject') or 'No subject', 60)}",
                body=(
                    f"To {draft.get('to') or 'no recipient'}. "
                    "Open Email to review and send it."
                ),
                action_url="/email",
                action_label="Open Email",
            )
        # Recent failed non-automatic email sends.
        for item in emails:
            if item.get("status") != "failed" or item.get("auto_sent"):
                continue
            updated = _parse_time(item.get("updated_at") or item.get("created_at"))
            if not updated or moment - updated > RECENT_WINDOW:
                continue
            email_id = str(item.get("id") or "")
            if not email_id:
                continue
            error = str(item.get("error") or "The email did not send.")
            need(
                f"email_send:{email_id}:failed:{_hash(error)}",
                kind="error",
                priority="normal",
                title=f"Email send failed: {_short(item.get('subject') or 'No subject', 60)}",
                body=_short(error, 180),
                action_url="/email",
                action_label="Open Email",
            )

    # Email and researcher can send real messages, so only individual database
    # calls retry there; they are never re-run as a whole after a failure.
    guard("email", "email", check_email, retry_safe=False)

    def check_pipeline() -> None:
        if not autonomy_on:
            checked["pipeline_status"] = "off"
            return
        result = run_pipeline_pass(
            path,
            user_id=user_id,
            now=moment,
            gateway=gateway(),
            notify=notify,
            poll_replies=False,
            discover=False,
            send=True,
            build=False,
            sync_partners=True,
        )
        checked["pipeline_status"] = result.get("status")
        sends = (result.get("outreach") or {}).get("sent") or 0
        if sends:
            did.append(
                f"Auto pipeline sent {sends} outreach email{'s' if sends != 1 else ''}."
            )
        discovery = result.get("discovery") or {}
        if discovery.get("job"):
            saved = len(discovery.get("created") or [])
            if saved:
                did.append(
                    f"Auto pipeline saved {saved} new lead{'s' if saved != 1 else ''}."
                )

    # The auto pipeline runs after inbox sync and before the lead review check.
    guard("pipeline", "auto pipeline", check_pipeline, retry_safe=False)
    # Researcher runs after email sync so replies and new leads are seen in this pass.
    guard("researcher", "leads and outreach", check_researcher, retry_safe=False)

    # ----------------------------------------------------------- follow-ups
    def check_follow_ups() -> None:
        today_local = moment.astimezone(TORONTO).date()
        follow_ups = business.list_follow_ups(user_id, today_local.isoformat())
        checked["follow_ups"] = len(follow_ups)
        all_messages = [
            message
            for thread in threads
            for message in (thread.get("messages") or [])
        ]
        handled_any = False
        remaining: list[dict[str, Any]] = []
        for item in follow_ups:
            company = None
            try:
                company = business.get_company(user_id, str(item["company_id"]))
            except Exception:  # noqa: BLE001 - a missing company leaves the follow-up due
                company = None
            email = str((company or {}).get("email") or "").strip().lower()
            if email:
                threshold = _parse_time(item.get("called_at"))
                if threshold is None:
                    try:
                        due_day = date.fromisoformat(str(item["due_date"])[:10])
                    except ValueError:
                        due_day = today_local
                    threshold = datetime(
                        due_day.year,
                        due_day.month,
                        due_day.day,
                        tzinfo=TORONTO,
                    ).astimezone(timezone.utc)
                handled_by_email = False
                for message in all_messages:
                    if str(message.get("direction") or "") != "outbound":
                        continue
                    stamp = _parse_time(message.get("timestamp"))
                    if (
                        stamp is not None
                        and stamp >= threshold
                        and _addresses_match(message, email)
                    ):
                        handled_by_email = True
                        break
                if handled_by_email:
                    if business.mark_follow_up_handled(user_id, str(item["call_id"])):
                        did.append(
                            f"Marked the follow-up for {item['company_name']} handled after email activity."
                        )
                        handled_any = True
                        continue
            remaining.append(item)
        if handled_any:
            checked["follow_ups"] = len(remaining)
        for item in remaining:
            days = int(item.get("days_overdue") or 0)
            timing = (
                f"overdue by {days} day{'s' if days != 1 else ''}"
                if item.get("overdue")
                else f"due {item['due_date']}"
            )
            need(
                f"followup:{item['call_id']}:{item['due_date']}",
                kind="followup",
                priority="normal",
                title=f"Follow-up {timing}: {item['company_name']}",
                body=(
                    f"Last outcome: {item.get('outcome')}. "
                    f"Caller: {item.get('caller_name')}."
                ),
                action_url="/business",
                action_label="Open Business",
            )

    guard("follow_ups", "follow-ups", check_follow_ups)

    # ----------------------------------------------------------------- jobs
    def check_jobs() -> None:
        sites = built_store.list(user_id)
        checked["built_sites"] = len(sites)
        for site in sites:
            site_id = str(site.get("id") or "")
            title = str(site.get("title") or "Untitled site")
            error = str(site.get("error") or "")
            updated = _parse_time(site.get("updated_at") or site.get("created_at"))
            stuck_draft = (
                bool(site.get("draft"))
                and site.get("status") == "failed"
                and "draft" in error.lower()
            )
            if stuck_draft:
                if updated and moment - updated >= timedelta(minutes=60):
                    need(
                        f"site:{site_id}:stuck_draft",
                        kind="job",
                        priority="low",
                        title=f"Builder draft waiting: {title}",
                        body="Open it in Builder to finish the draft.",
                        action_url="/websites",
                        action_label="Open Builder",
                    )
            else:
                store.clear_notices(user_id, f"site:{site_id}:stuck_draft")
                if site.get("status") == "failed":
                    if updated and moment - updated <= RECENT_WINDOW:
                        need(
                            f"site:{site_id}:build_failed:{_iso(updated)}",
                            kind="job",
                            priority="urgent",
                            title=f"Builder run failed: {title}",
                            body=_short(error or "The build failed.", 180),
                            action_url="/websites",
                            action_label="Open Builder",
                        )
            publish_error = str(site.get("publish_error") or "")
            if site.get("publish_status") == "failed" or publish_error:
                if not publish_error:
                    publish_error = "The publish did not finish."
                need(
                    f"site:{site_id}:publish_failed:{_hash(publish_error)}",
                    kind="site",
                    priority="urgent",
                    title=f"Publish failed: {title}",
                    body=_short(publish_error, 180),
                    action_url="/websites",
                    action_label="Open Builder",
                )
            else:
                store.clear_notices(user_id, f"site:{site_id}:publish_failed:")
            sale_error = str(site.get("sale_watch_error") or "")
            retry_key = f"site:{site_id}:sale_watch_retry"
            if not sale_error:
                store.clear_once(user_id, retry_key)
                store.clear_notices(user_id, f"site:{site_id}:sale_watch:")
            if sale_error:
                err_hash = _hash(sale_error)
                if store.claim_once(user_id, retry_key):
                    did.append(f"Retried the sale-watch check for {title} once.")
                    try:
                        # A pass never publishes: any product change needs the owner.
                        result = check_site_watches(
                            built_store,
                            site_id,
                            user_id,
                            gateway=gateway(),
                            allow_republish=False,
                        )
                        fresh = built_store.get(site_id, user_id) or {}
                        fresh_error = str(fresh.get("sale_watch_error") or "")
                        result_errors = result.get("errors") or []
                        if not fresh_error and not result_errors:
                            sale_error = ""
                        else:
                            sale_error = fresh_error or str(result_errors[0])
                            err_hash = _hash(sale_error)
                    except Exception as exc:  # noqa: BLE001 - report the retry failure
                        sale_error = str(exc) or "The sale-watch retry failed."
                        err_hash = _hash(sale_error)
                if sale_error:
                    need(
                        f"site:{site_id}:sale_watch:{err_hash}",
                        kind="job",
                        priority="normal",
                        title=f"Sale-watch check failed: {title}",
                        body=_short(sale_error, 180),
                        action_url="/websites",
                        action_label="Open Builder",
                    )
                else:
                    store.clear_notices(user_id, f"site:{site_id}:sale_watch:")

    guard("jobs", "sites and jobs", check_jobs)

    # ---------------------------------------------------------------- money
    def check_money() -> None:
        payments = business.list_payments(user_id)
        checked["payments"] = len(payments)
        today_local = moment.astimezone(TORONTO).date()
        soon = today_local + timedelta(days=7)
        for payment in payments:
            payment_id = str(payment.get("id") or "")
            status = str(payment.get("status") or "")
            company = str(payment.get("company_name") or "a customer")
            project = str(payment.get("project_name") or "Project")
            amount = _money(payment.get("amount_cents"))
            date_raw = str(payment.get("payment_date") or "")[:10]
            try:
                pay_date = date.fromisoformat(date_raw)
            except ValueError:
                pay_date = None
            updated = _parse_time(payment.get("updated_at") or payment.get("created_at"))
            if status in {"expected", "invoiced"} and pay_date is not None:
                if pay_date <= soon:
                    timing = (
                        f"overdue since {date_raw}"
                        if pay_date < today_local
                        else f"due {date_raw}"
                    )
                    need(
                        f"payment:{payment_id}:{status}:{date_raw}",
                        kind="money",
                        priority="normal",
                        title=f"Payment {status}: {amount} from {company}",
                        body=f"{project} is {timing}. Open Payments to review it.",
                        action_url="/payments",
                        action_label="Open Payments",
                    )
                    continue
            if (
                updated
                and moment - updated <= NEW_ITEM_WINDOW
                and status == "paid"
            ):
                notify(
                    f"payment:{payment_id}:paid:{_hash(payment.get('updated_at'))}",
                    kind="money",
                    priority="normal",
                    title=f"Payment recorded: {amount} from {company}",
                    body=f"{project} is marked paid for {date_raw}.",
                    action_url="/payments",
                    action_label="Open Payments",
                )
            elif updated and moment - updated <= NEW_ITEM_WINDOW:
                notify(
                    f"payment:{payment_id}:changed:{_hash(payment.get('updated_at'))}:{status}",
                    kind="money",
                    priority="normal",
                    title=f"Payment updated: {amount} from {company}",
                    body=f"{project} is marked {status} for {date_raw}.",
                    action_url="/payments",
                    action_label="Open Payments",
                )

    guard("money", "money", check_money)

    # --------------------------------------------------------------- watches
    def check_watches() -> None:
        from app.services.watch_mode import run_due_watches

        results = run_due_watches(
            path,
            now=moment,
            notice_store=store,
        )
        checked["watches"] = len(results)
        for result in results:
            notice_line = result.get("notice")
            if notice_line:
                did.append(str(notice_line))

    guard("watches", "watches", check_watches)

    # --------------------------------------------------------------- errors
    def check_errors() -> None:
        recent_errors = 0
        runs = tool_store.recent(user_id, limit=100)
        for run in runs:
            status = str(run.get("status") or "").lower()
            if status not in {"error", "failed", "blocked", "limit", "rate_limited"}:
                continue
            created = _parse_time(run.get("created_at"))
            if not created or moment - created > RECENT_WINDOW:
                continue
            recent_errors += 1
            detail = str(run.get("detail") or run.get("query") or "A recent tool failed.")
            need(
                f"tool:{run.get('id')}:error",
                kind="error",
                priority="normal",
                title=f"Tool error: {run.get('tool') or 'Nexus tool'}",
                body=_short(detail, 180),
                action_url="/",
                action_label="Open Overview",
            )
        failed_jobs = owner_store.list_jobs(user_id, limit=30, failed_only=True)
        for job in failed_jobs:
            stamp = _parse_time(
                job.get("finished_at") or job.get("updated_at") or job.get("created_at")
            )
            if not stamp or moment - stamp > RECENT_WINDOW:
                continue
            recent_errors += 1
            need(
                f"owner_job:{job.get('id')}:{_hash(job.get('updated_at'))}",
                kind="error",
                priority="normal",
                title=f"Owner job failed: {job.get('title') or job.get('kind') or 'Job'}",
                body=_short(job.get("last_error") or "The job failed.", 180),
                action_url="/owner",
                action_label="Open Owner tools",
            )
        checked["errors"] = recent_errors

    guard("errors", "errors", check_errors)

    # ------------------------------------------------------- self-improvement
    def check_improvements() -> None:
        from app.services.improvement_store import run_improvement_pass

        result = run_improvement_pass(path, now=moment)
        generated = list(result.get("generated") or [])
        evaluated = list(result.get("evaluated") or [])
        if not generated and not evaluated:
            return
        checked["improvement_proposals"] = len(generated)
        checked["improvement_trials"] = len(evaluated)
        for proposal in generated:
            if proposal.get("status") == "awaiting_owner":
                need(
                    f"improvement:{proposal.get('id')}:owner",
                    kind="improvement",
                    priority="normal",
                    title=f"Change needs your OK: {proposal.get('title')}",
                    body=_short(
                        f"{proposal.get('what_changes')} It changes a core or risky area, "
                        "so it will not run until you approve it.",
                        220,
                    ),
                    action_url="/builder",
                    action_label="Review Self-improvement",
                )
            else:
                did.append(f"Started a small trial for: {proposal.get('title')}.")
        for item in evaluated:
            verdict = str(item.get("verdict") or "")
            if verdict == "kept":
                did.append(f"Kept a proven self-improvement after {item.get('sample', 0)} runs.")
            elif verdict == "reverted":
                did.append(
                    f"Reverted a self-improvement that missed its target after "
                    f"{item.get('sample', 0)} runs and saved the lesson."
                )

    guard("improvement", "self-improvement", check_improvements)

    if not did and not needs and not new_notices:
        summary = "Quiet pass. Nothing needed you."
    else:
        parts: list[str] = []
        if did:
            parts.append(
                f"{len(did)} action{'s' if len(did) != 1 else ''} taken"
            )
        if needs:
            parts.append(
                f"{len(needs)} item{'s' if len(needs) != 1 else ''} need"
                f"{'' if len(needs) != 1 else 's'} you"
            )
        if not did and not needs and new_notices:
            count = len(new_notices)
            parts.append(
                f"{count} notice{'s' if count != 1 else ''} sent"
            )
        summary = "Nexus checked everything. " + ", ".join(parts) + "."
    return checked, did, needs, new_notices, summary
