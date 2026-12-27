"""Autonomous 15-minute Nexus pass: checks, safe actions, dedupe, quiet and API."""

from __future__ import annotations

import time
from datetime import datetime, timezone
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.auth import get_user_store
from app.core.config import settings
from app.db import LOCAL_USER_ID, connect
from app.libsql_adapter import DatabaseUnavailable
from app.main import create_app
from app.services import account_dials, autonomy
from app.services.autonomy import run_autonomy_pass
from app.services.autonomy_store import AutonomyStore
from app.services.auth_store import UserStore
from app.services.built_site_store import BuiltSiteStore
from app.services.business_foundation_store import BusinessFoundationStore
from app.services.email_inbox_store import EmailInboxStore
from app.services.email_store import EmailStore
from app.services.push_service import PushService
from app.services.push_store import PushStore
from app.services.quote_intake import resolve_owner_user_id
from app.services.researcher_store import ResearcherStore

GOOD_HTML = (
    "<!DOCTYPE html><html><head><title>Shop</title></head>"
    "<body><h1>Shop</h1><p>Hello.</p></body></html>"
)
QUOTE_PAYLOAD = {
    "name": "Hana Sato",
    "email": "hana@willow.example",
    "business_name": "Willow & Stone Coffee",
    "need": "A wholesale ordering page with a simple checkout.",
    "budget": "$2,500",
    "phone": "+1 503-555-0187",
}
OWNER = LOCAL_USER_ID


def enable_autonomy(path: Path, owner: str = OWNER) -> None:
    """Turn the master switch on for tests that exercise autonomous actions."""
    account_dials.save_dials(path, owner, autonomy_enabled=True)


def _set_quote_time(path: Path, quote_id: str, iso: str) -> None:
    with connect(path) as connection:
        connection.execute(
            "UPDATE business_quotes SET created_at = ?, updated_at = ? WHERE id = ?",
            (iso, iso, quote_id),
        )
        connection.commit()


def _set_site_time(path: Path, site_id: str, iso: str) -> None:
    with connect(path) as connection:
        connection.execute(
            "UPDATE built_sites SET updated_at = ? WHERE id = ?", (iso, site_id)
        )
        connection.commit()


def push_ready(monkeypatch):
    monkeypatch.setattr(settings, "vapid_public_key", "public-key")
    monkeypatch.setattr(settings, "vapid_private_key", "private-key")
    monkeypatch.setattr(settings, "vapid_subject", "mailto:test@example.com")
    calls: list[dict] = []

    def fake_webpush(**kwargs):
        calls.append(kwargs)

    monkeypatch.setattr("app.services.push_service.webpush", fake_webpush)
    return calls


def add_push_subscription(path: Path, user_id: str) -> None:
    PushStore(path).save(
        user_id=user_id,
        endpoint="https://push.example/subscription",
        p256dh="test-p256dh",
        auth="test-auth",
    )


def test_quiet_pass_writes_a_row_and_sends_nothing(tmp_path, monkeypatch) -> None:
    database = tmp_path / "quiet.db"
    UserStore(database)
    owner = resolve_owner_user_id(database)
    calls = push_ready(monkeypatch)
    add_push_subscription(database, owner)

    result = run_autonomy_pass(None, database_path=database, now=datetime.now(timezone.utc))

    assert result["status"] == "ran"
    row = result["pass"]
    assert row["summary"] == "Quiet pass. Nothing needed you."
    assert row["did"] == []
    assert row["needs"] == []
    assert row["notified"] == 0
    assert calls == []
    assert AutonomyStore(database).list_passes(owner, limit=5)[0]["id"] == row["id"]


def test_new_quote_is_picked_up_once_and_logged(tmp_path) -> None:
    database = tmp_path / "quote.db"
    UserStore(database)
    owner = resolve_owner_user_id(database)
    quote = BusinessFoundationStore(database).create_quote(owner, QUOTE_PAYLOAD)

    first = run_autonomy_pass(None, database_path=database)
    assert first["status"] == "ran"
    assert first["pass"]["checked"]["quotes"] == 1
    assert any("New quote request: Willow & Stone Coffee" in line for line in first["pass"]["needs"])
    assert first["pass"]["notified"] == 1

    notices = AutonomyStore(database).list_notices(owner, limit=10)
    assert len(notices) == 1
    assert notices[0]["kind"] == "quote"
    assert notices[0]["title"] == "New quote request: Willow & Stone Coffee"

    second = run_autonomy_pass(None, database_path=database)
    assert second["status"] == "ran"
    assert second["pass"]["notified"] == 0
    assert len(AutonomyStore(database).list_notices(owner, limit=10)) == 1
    # The unresolved item still belongs in the digest, but it is not re-sent.
    assert any("New quote request" in line for line in second["pass"]["needs"])
    assert quote["id"]


def test_new_notice_pushes_and_dedupe_prevents_a_second_push(tmp_path, monkeypatch) -> None:
    database = tmp_path / "push.db"
    UserStore(database)
    owner = resolve_owner_user_id(database)
    calls = push_ready(monkeypatch)
    add_push_subscription(database, owner)
    BusinessFoundationStore(database).create_quote(owner, QUOTE_PAYLOAD)
    day = datetime(2026, 12, 17, 15, 0, tzinfo=timezone.utc)

    first = run_autonomy_pass(None, database_path=database, now=day)
    assert first["status"] == "ran"
    assert len(calls) == 1
    payload = calls[0]["data"]
    assert "New quote request: Willow & Stone Coffee" in payload
    assert calls[0]["headers"] == {"Urgency": "low"}
    notices = AutonomyStore(database).list_notices(owner, limit=5)
    assert notices[0]["push_status"] == "sent"
    assert notices[0]["pushed_at"]

    second = run_autonomy_pass(None, database_path=database, now=day)
    assert second["pass"]["notified"] == 0
    assert len(calls) == 1


def test_quiet_hours_hold_low_priority_push_but_urgent_failure_still_goes(
    tmp_path, monkeypatch
) -> None:
    database = tmp_path / "quiet-hours.db"
    UserStore(database)
    owner = resolve_owner_user_id(database)
    calls = push_ready(monkeypatch)
    add_push_subscription(database, owner)
    night = datetime(2026, 12, 17, 8, 0, tzinfo=timezone.utc)  # 03:00 in Toronto
    day = datetime(2026, 12, 17, 15, 0, tzinfo=timezone.utc)  # 10:00 in Toronto

    store = BusinessFoundationStore(database)
    quote = store.create_quote(owner, QUOTE_PAYLOAD)
    _set_quote_time(database, quote["id"], night.isoformat())

    night_result = run_autonomy_pass(None, database_path=database, now=night)
    assert night_result["status"] == "ran"
    assert night_result["quiet"] is True
    assert calls == []
    notice = AutonomyStore(database).list_notices(owner, limit=10)[0]
    assert notice["push_status"] == "quiet"

    day_result = run_autonomy_pass(None, database_path=database, now=day)
    assert day_result["status"] == "ran"
    assert day_result["quiet"] is False
    assert len(calls) == 1
    assert AutonomyStore(database).list_notices(owner, limit=10)[0]["push_status"] == "sent"

    # An urgent failure can still push at night.
    built = BuiltSiteStore(database).create(
        prompt="Landing page",
        title="Broken build",
        status="failed",
        error="The model timed out.",
        user_id=owner,
    )
    _set_site_time(database, built["id"], night.isoformat())
    urgent = run_autonomy_pass(None, database_path=database, now=night)
    assert urgent["status"] == "ran"
    assert len(calls) == 2
    urgent_payload = calls[-1]["data"]
    assert "Builder run failed: Broken build" in urgent_payload
    assert calls[-1]["headers"] == {"Urgency": "high"}
    urgent_notice = [
        item
        for item in AutonomyStore(database).list_notices(owner, limit=10)
        if item["kind"] == "job"
    ][0]
    assert urgent_notice["priority"] == "urgent"
    assert urgent_notice["push_status"] == "sent"


def test_auto_reply_path_runs_and_unanswered_reply_and_old_draft_notify_once(
    tmp_path, monkeypatch
) -> None:
    database = tmp_path / "email-pass.db"
    UserStore(database)
    owner = resolve_owner_user_id(database)
    enable_autonomy(database, owner)
    now = datetime(2026, 12, 17, 15, 0, tzinfo=timezone.utc)
    calls: list[dict] = []

    def fake_sync(path, **kwargs):
        calls.append(kwargs)
        return {
            "ok": True,
            "configured": True,
            "checked": 1,
            "new_messages": 1,
            "auto_replied": 1,
            "errors": [],
        }

    monkeypatch.setattr("app.services.agentmail_service.agentmail_configured", lambda: True)
    monkeypatch.setattr(autonomy, "sync_agentmail_inbox", fake_sync)
    monkeypatch.setattr(autonomy, "_gateway_for", lambda app, user_id: object())
    EmailInboxStore(database).record_inbound(
        {
            "message_id": "inbound-1",
            "thread_id": "thread-1",
            "from_email": "customer@example.com",
            "from_name": "Casey",
            "to": ["tzhhmsites@agentmail.to"],
            "subject": "Question about a quote",
            "body": "Can you tell me more?",
            "preview": "Can you tell me more?",
            "timestamp": (now.replace(hour=14)).isoformat(),
        },
        {"user_id": owner},
        auto_reply_status="pending",
    )
    draft = EmailStore(database).create_draft(
        instruction="Draft a reply",
        recipient="old@example.com",
        subject="Unsent draft",
        body="Hello",
        user_id=owner,
    )
    with connect(database) as connection:
        connection.execute(
            "UPDATE emails SET updated_at = ? WHERE id = ?",
            ("2026-12-17T10:00:00+00:00", draft["id"]),
        )
        connection.commit()

    result = run_autonomy_pass(object(), database_path=database, now=now)
    assert result["status"] == "ran"
    assert len(calls) == 1
    assert calls[0]["gateway"] is not None
    assert calls[0]["auto_reply"] is True
    assert any(
        "Answered 1 simple customer email automatically." in line
        for line in result["pass"]["did"]
    )
    assert any("Customer reply waiting" in line for line in result["pass"]["needs"])
    assert any("Draft still unsent: Unsent draft" in line for line in result["pass"]["needs"])
    assert result["pass"]["notified"] == 2
    notices = AutonomyStore(database).list_notices(owner, limit=10)
    assert len(notices) == 2

    second = run_autonomy_pass(object(), database_path=database, now=now)
    assert second["pass"]["notified"] == 0
    assert len(AutonomyStore(database).list_notices(owner, limit=10)) == 2


def test_follow_up_is_marked_handled_after_email_activity(tmp_path) -> None:
    database = tmp_path / "followup.db"
    UserStore(database)
    owner = resolve_owner_user_id(database)
    business = BusinessFoundationStore(database)
    company = business.create_company(
        owner,
        {"company_name": "Willow & Stone Coffee", "email": "owner@willow.example"},
    )
    business.create_call(
        owner,
        {
            "company_id": company["id"],
            "outcome": "follow_up",
            "called_at": "2026-12-08T15:00:00+00:00",
            "next_follow_up": "2026-12-10",
            "caller_name": "Hill",
        },
    )
    EmailInboxStore(database).record_outbound(
        thread_id="thread-follow",
        message_id="msg-follow",
        from_email="tzhhmsites@agentmail.to",
        to=["owner@willow.example"],
        subject="Checking in",
        body="Hi, following up on our chat.",
        timestamp="2026-12-11T15:00:00+00:00",
        company_id=company["id"],
        company_name=company["company_name"],
        user_id=owner,
    )

    result = run_autonomy_pass(
        None, database_path=database, now=datetime(2026, 12, 17, 15, 0, tzinfo=timezone.utc)
    )
    assert result["status"] == "ran"
    assert any(
        "Marked the follow-up for Willow & Stone Coffee handled after email activity." in line
        for line in result["pass"]["did"]
    )
    assert not any("Follow-up" in line for line in result["pass"]["needs"])
    assert business.list_follow_ups(owner, "2026-12-17") == []


def test_follow_up_before_due_date_counts_outbound_only(tmp_path) -> None:
    database = tmp_path / "followup-early.db"
    UserStore(database)
    owner = resolve_owner_user_id(database)
    business = BusinessFoundationStore(database)
    inbox = EmailInboxStore(database)
    early = business.create_company(
        owner, {"company_name": "Early Email Co", "email": "owner@early.example"}
    )
    business.create_call(
        owner,
        {
            "company_id": early["id"],
            "outcome": "follow_up",
            "called_at": "2026-12-07T15:00:00+00:00",
            "next_follow_up": "2026-12-10",
            "caller_name": "Hill",
        },
    )
    inbox.record_outbound(
        thread_id="thread-early",
        message_id="msg-early",
        from_email="tzhhmsites@agentmail.to",
        to=["owner@early.example"],
        subject="Following up",
        body="Hi, just checking in.",
        timestamp="2026-12-09T15:00:00+00:00",
        company_id=early["id"],
        company_name=early["company_name"],
        user_id=owner,
    )
    inbound_only = business.create_company(
        owner, {"company_name": "Inbound Only Co", "email": "hello@inbound.example"}
    )
    business.create_call(
        owner,
        {
            "company_id": inbound_only["id"],
            "outcome": "follow_up",
            "called_at": "2026-12-07T15:00:00+00:00",
            "next_follow_up": "2026-12-10",
            "caller_name": "Hill",
        },
    )
    EmailInboxStore(database).record_inbound(
        {
            "message_id": "msg-inbound-only",
            "thread_id": "thread-inbound-only",
            "from_email": "hello@inbound.example",
            "from_name": "Auto Reply",
            "to": ["tzhhmsites@agentmail.to"],
            "subject": "Automatic reply",
            "body": "I am away.",
            "timestamp": "2026-12-09T16:00:00+00:00",
            "labels": ["auto-replied"],
        },
        {"company_id": inbound_only["id"], "company_name": inbound_only["company_name"], "user_id": owner},
        auto_reply_status="skipped",
    )

    now = datetime(2026, 12, 17, 15, 0, tzinfo=timezone.utc)
    result = run_autonomy_pass(None, database_path=database, now=now)
    assert any(
        "Marked the follow-up for Early Email Co handled after email activity." in line
        for line in result["pass"]["did"]
    )
    assert any("Inbound Only Co" in line for line in result["pass"]["needs"])
    remaining = business.list_follow_ups(owner, "2026-12-17")
    assert [item["company_name"] for item in remaining] == ["Inbound Only Co"]


def test_lead_auto_replied_message_still_notifies_owner(tmp_path) -> None:
    database = tmp_path / "lead-reply.db"
    UserStore(database)
    owner = resolve_owner_user_id(database)
    researcher = ResearcherStore(database)
    lead = researcher.create_lead(
        owner,
        {"name": "Birch Studio", "email": "hello@birch.example"},
        company_id=None,
        query="studio",
        niche="Studio",
        place="Toronto",
    )
    researcher.update_lead(owner, lead["id"], status="sent")
    now = datetime(2026, 12, 17, 15, 0, tzinfo=timezone.utc)
    EmailInboxStore(database).record_inbound(
        {
            "message_id": "lead-reply-1",
            "thread_id": "lead-thread-1",
            "from_email": "hello@birch.example",
            "from_name": "Birch Studio",
            "to": ["tzhhmsites@agentmail.to"],
            "subject": "Re: Quick question",
            "body": "Thanks, tell me more.",
            "preview": "Thanks, tell me more.",
            "timestamp": now.replace(hour=14).isoformat(),
        },
        {"user_id": owner},
        auto_reply_status="replied",
    )

    result = run_autonomy_pass(None, database_path=database, now=now)
    assert result["pass"]["notified"] == 1
    notices = AutonomyStore(database).list_notices(owner, limit=5)
    assert notices[0]["kind"] == "email"
    assert "Re: Quick question" in notices[0]["title"]


def test_sync_runs_before_lead_check_so_new_interest_is_drafted_same_pass(
    tmp_path, monkeypatch
) -> None:
    database = tmp_path / "sync-order.db"
    UserStore(database)
    owner = resolve_owner_user_id(database)
    enable_autonomy(database, owner)
    now = datetime(2026, 12, 17, 15, 0, tzinfo=timezone.utc)

    def fake_sync(path, **kwargs):
        researcher = ResearcherStore(path)
        lead = researcher.create_lead(
            owner,
            {"name": "Fresh Reply Cafe", "email": "hello@freshreply.example"},
            company_id=None,
            query="cafe",
            niche="Cafe",
            place="Toronto",
        )
        researcher.update_lead(owner, lead["id"], status="interested", reply_alert="interested")
        return {
            "ok": True,
            "configured": True,
            "checked": 1,
            "new_messages": 1,
            "auto_replied": 0,
            "errors": [],
        }

    monkeypatch.setattr("app.services.agentmail_service.agentmail_configured", lambda: True)
    monkeypatch.setattr(autonomy, "sync_agentmail_inbox", fake_sync)
    monkeypatch.setattr(autonomy, "_gateway_for", lambda app, user_id: object())

    result = run_autonomy_pass(object(), database_path=database, now=now)
    assert result["status"] == "ran"
    assert any(
        "Started a Builder draft for Fresh Reply Cafe." in line
        for line in result["pass"]["did"]
    )
    assert any(
        "Interested lead: Fresh Reply Cafe" in line
        for line in result["pass"]["needs"]
    )
    assert len(BuiltSiteStore(database).list(owner)) == 1


def test_failed_outreach_is_reported_in_same_pass(tmp_path, monkeypatch) -> None:
    database = tmp_path / "outreach-fail.db"
    UserStore(database)
    owner = resolve_owner_user_id(database)
    enable_autonomy(database, owner)
    researcher = ResearcherStore(database)
    lead = researcher.create_lead(
        owner,
        {"name": "Oak Studio", "email": "hello@oak.example"},
        company_id=None,
        query="studio",
        niche="Studio",
        place="Toronto",
    )
    researcher.update_lead(owner, lead["id"], status="approved")

    def fake_send_outreach(user_id, **kwargs):
        researcher.update_lead(
            user_id,
            lead["id"],
            status="failed",
            outreach_error="AgentMail quota reached.",
        )
        return {"sent": 0, "queued": 0, "failed": 1, "skipped": 0}

    monkeypatch.setattr(autonomy, "send_outreach", fake_send_outreach)
    result = run_autonomy_pass(None, database_path=database)
    assert any("Outreach failed: Oak Studio" in line for line in result["pass"]["needs"])
    assert any(
        "Outreach failed: Oak Studio" in notice["title"]
        for notice in AutonomyStore(database).list_notices(owner, limit=5)
    )


def test_informational_notice_means_pass_is_not_summarized_as_quiet(tmp_path) -> None:
    database = tmp_path / "paid.db"
    UserStore(database)
    owner = resolve_owner_user_id(database)
    business = BusinessFoundationStore(database)
    company = business.create_company(owner, {"company_name": "Paid Co"})
    business.create_payment(
        owner,
        {
            "company_id": company["id"],
            "project_name": "Landing page",
            "amount_cents": 125000,
            "status": "paid",
            "payment_date": "2026-12-17",
        },
    )
    result = run_autonomy_pass(None, database_path=database)
    assert result["pass"]["notified"] == 1
    assert result["pass"]["needs"] == []
    assert result["pass"]["summary"] == "Nexus checked everything. 1 notice sent."


def test_fixed_publish_failure_rearms_notice_for_a_later_failure(tmp_path) -> None:
    database = tmp_path / "rearm.db"
    UserStore(database)
    owner = resolve_owner_user_id(database)
    built_store = BuiltSiteStore(database)
    site = built_store.create(
        prompt="Coffee shop website",
        title="Coffee Shop",
        html=GOOD_HTML,
        status="ready",
        user_id=owner,
    )
    now = datetime(2026, 12, 17, 15, 0, tzinfo=timezone.utc)

    def set_publish(state: str, error: str) -> None:
        with connect(database) as connection:
            connection.execute(
                "UPDATE built_sites SET publish_status = ?, publish_error = ?, updated_at = ?"
                " WHERE id = ?",
                (state, error, now.isoformat(), site["id"]),
            )
            connection.commit()

    set_publish("failed", "The Worker timed out.")
    first = run_autonomy_pass(None, database_path=database, now=now)
    assert first["pass"]["notified"] == 1
    first_notice = AutonomyStore(database).list_notices(owner, limit=5)[0]
    assert first_notice["title"] == "Publish failed: Coffee Shop"

    set_publish("live", "")
    run_autonomy_pass(None, database_path=database, now=now)
    assert AutonomyStore(database).list_notices(owner, limit=5) == []

    set_publish("failed", "The Worker timed out.")
    healed = run_autonomy_pass(None, database_path=database, now=now)
    assert healed["pass"]["notified"] == 1
    assert AutonomyStore(database).list_notices(owner, limit=5)[0]["id"] != first_notice["id"]


def test_unhandled_overdue_follow_up_notifies_once(tmp_path) -> None:
    database = tmp_path / "followup-due.db"
    UserStore(database)
    owner = resolve_owner_user_id(database)
    business = BusinessFoundationStore(database)
    company = business.create_company(
        owner, {"company_name": "Maple Dental", "email": "hello@maple.example"}
    )
    business.create_call(
        owner,
        {
            "company_id": company["id"],
            "outcome": "follow_up",
            "called_at": "2026-12-08T15:00:00+00:00",
            "next_follow_up": "2026-12-10",
            "caller_name": "Hill",
        },
    )
    now = datetime(2026, 12, 17, 15, 0, tzinfo=timezone.utc)
    first = run_autonomy_pass(None, database_path=database, now=now)
    assert any("Follow-up overdue" in line for line in first["pass"]["needs"])
    assert first["pass"]["notified"] == 1
    second = run_autonomy_pass(None, database_path=database, now=now)
    assert second["pass"]["notified"] == 0
    assert len(AutonomyStore(database).list_notices(owner, limit=10)) == 1


def test_interested_lead_gets_builder_draft_once(tmp_path) -> None:
    database = tmp_path / "lead.db"
    UserStore(database)
    owner = resolve_owner_user_id(database)
    enable_autonomy(database, owner)
    researcher = ResearcherStore(database)
    lead = researcher.create_lead(
        owner,
        {"name": "Cedar Bakery", "email": "hello@cedar.example", "category": "Bakery"},
        company_id=None,
        query="bakery website",
        niche="Bakery",
        place="Toronto",
    )
    researcher.update_lead(owner, lead["id"], status="interested")

    first = run_autonomy_pass(None, database_path=database)
    assert first["status"] == "ran"
    assert any("Started a Builder draft for Cedar Bakery." in line for line in first["pass"]["did"])
    assert any("Interested lead: Cedar Bakery" in line for line in first["pass"]["needs"])
    assert first["pass"]["notified"] == 1

    updated = researcher.get_lead(owner, lead["id"])
    assert updated["built_site_id"]
    assert updated["draft_status"] == "started"
    sites = BuiltSiteStore(database).list(owner)
    assert len(sites) == 1
    assert sites[0]["source_lead_id"] == lead["id"]
    assert sites[0]["draft"] is True
    assert sites[0]["status"] == "failed"
    assert "Draft from Researcher" in (sites[0]["error"] or "")

    second = run_autonomy_pass(None, database_path=database)
    assert second["status"] == "ran"
    assert second["pass"]["did"] == []
    assert second["pass"]["notified"] == 0
    assert len(BuiltSiteStore(database).list(owner)) == 1
    assert len(AutonomyStore(database).list_notices(owner, limit=10)) == 1


def test_approved_outreach_is_sent_through_existing_path(tmp_path, monkeypatch) -> None:
    database = tmp_path / "outreach.db"
    UserStore(database)
    owner = resolve_owner_user_id(database)
    enable_autonomy(database, owner)
    researcher = ResearcherStore(database)
    lead = researcher.create_lead(
        owner,
        {"name": "Oak Studio", "email": "hello@oak.example"},
        company_id=None,
        query="studio website",
        niche="Studio",
        place="Toronto",
    )
    researcher.update_lead(owner, lead["id"], status="approved")
    calls: list[dict] = []

    def fake_send_outreach(user_id, **kwargs):
        calls.append({"user_id": user_id, **kwargs})
        researcher.update_lead(user_id, lead["id"], status="sent")
        return {"sent": 1, "queued": 0, "failed": 0, "skipped": 0}

    monkeypatch.setattr(autonomy, "send_outreach", fake_send_outreach)

    first = run_autonomy_pass(None, database_path=database)
    assert len(calls) == 1
    assert calls[0]["user_id"] == owner
    assert any("Sent 1 approved outreach email." in line for line in first["pass"]["did"])
    assert researcher.get_lead(owner, lead["id"])["status"] == "sent"

    second = run_autonomy_pass(None, database_path=database)
    assert len(calls) == 1
    assert second["status"] == "ran"


def test_failed_sale_watch_is_retried_once_then_notified(tmp_path, monkeypatch) -> None:
    database = tmp_path / "sale-watch.db"
    UserStore(database)
    owner = resolve_owner_user_id(database)
    built_store = BuiltSiteStore(database)
    site = built_store.create(
        prompt="Coffee shop website",
        title="Coffee Shop",
        html=GOOD_HTML,
        status="ready",
        user_id=owner,
    )
    now = datetime(2026, 12, 17, 15, 0, tzinfo=timezone.utc)
    built_store.set_site_watch_status(
        site["id"], owner, checked_at=now.isoformat(), error="Product page timed out."
    )
    retries: list[str] = []
    check_kwargs: list[dict] = []

    def fake_check(store, site_id, user_id, **kwargs):
        retries.append(site_id)
        check_kwargs.append(kwargs)
        store.set_site_watch_status(
            site_id, user_id, checked_at=now.isoformat(), error="Still unreachable."
        )
        return {"errors": ["Still unreachable."], "failed": 1}

    monkeypatch.setattr(autonomy, "check_site_watches", fake_check)

    first = run_autonomy_pass(None, database_path=database, now=now)
    assert retries == [site["id"]]
    assert check_kwargs[0]["allow_republish"] is False
    assert any(
        "Retried the sale-watch check for Coffee Shop once." in line
        for line in first["pass"]["did"]
    )
    assert any("Sale-watch check failed: Coffee Shop" in line for line in first["pass"]["needs"])

    second = run_autonomy_pass(None, database_path=database, now=now)
    assert retries == [site["id"]]
    assert second["pass"]["notified"] == 0
    assert len(AutonomyStore(database).list_notices(owner, limit=10)) == 1


def test_pass_lock_makes_overlapping_passes_safe(tmp_path) -> None:
    database = tmp_path / "lock.db"
    UserStore(database)
    owner = resolve_owner_user_id(database)
    store = AutonomyStore(database)
    assert store.claim_lock(owner, "first-pass", time.time()) is True
    assert store.claim_lock(owner, "second-pass", time.time()) is False
    skipped = run_autonomy_pass(None, database_path=database)
    assert skipped["status"] == "skipped"
    assert skipped["pass"] is None
    assert store.list_passes(owner, limit=5) == []

    store.release_lock(owner, "first-pass")
    ran = run_autonomy_pass(None, database_path=database)
    assert ran["status"] == "ran"
    assert len(store.list_passes(owner, limit=5)) == 1


def test_push_notice_payload_uses_priority_and_action_url(tmp_path, monkeypatch) -> None:
    database = tmp_path / "notice-push.db"
    UserStore(database)
    calls = push_ready(monkeypatch)
    add_push_subscription(database, OWNER)
    service = PushService(database)
    urgent = service.send_notice(
        {
            "id": 9,
            "user_id": OWNER,
            "priority": "urgent",
            "title": "Publish failed: Shop",
            "body": "The publish timed out.",
            "action_url": "/websites",
        }
    )
    normal = service.send_notice(
        {
            "id": 10,
            "user_id": OWNER,
            "priority": "normal",
            "title": "New customer reply",
            "body": "Can you help?",
            "action_url": "/email",
        }
    )
    assert urgent == 1
    assert normal == 1
    import json

    urgent_payload = json.loads(calls[0]["data"])
    assert urgent_payload["title"] == "Publish failed: Shop"
    assert urgent_payload["url"] == "/websites"
    assert urgent_payload["requireInteraction"] is True
    assert calls[0]["headers"] == {"Urgency": "high"}
    normal_payload = json.loads(calls[1]["data"])
    assert normal_payload["requireInteraction"] is False
    assert normal_payload["renotify"] is False
    assert urgent_payload["renotify"] is True
    assert calls[1]["headers"] == {"Urgency": "low"}


IDLE_STREAM_ERROR = (
    "Turso database is not reachable. Hrana: stream error: SQLite error: "
    "interactive transaction was rolled back because the stream was idle for too long"
)


def test_transient_turso_error_in_a_check_is_retried_and_not_notified(
    tmp_path, monkeypatch
) -> None:
    database = tmp_path / "pass-retry.db"
    UserStore(database)
    owner = resolve_owner_user_id(database)
    now = datetime(2026, 12, 17, 15, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(autonomy, "PASS_RETRY_DELAYS_SECONDS", (0.0, 0.0))
    original_list = BuiltSiteStore.list
    attempts = {"n": 0}

    def flaky_list(self, user_id):
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise DatabaseUnavailable(IDLE_STREAM_ERROR)
        return original_list(self, user_id)

    monkeypatch.setattr(BuiltSiteStore, "list", flaky_list)

    result = run_autonomy_pass(None, database_path=database, now=now)

    assert result["status"] == "ran"
    assert attempts["n"] == 2
    assert result["pass"]["needs"] == []
    assert AutonomyStore(database).list_notices(owner, limit=10) == []


def test_confirmed_turso_failure_notifies_once_rearms_after_recovery(
    tmp_path, monkeypatch
) -> None:
    database = tmp_path / "pass-failed.db"
    UserStore(database)
    owner = resolve_owner_user_id(database)
    now = datetime(2026, 12, 17, 15, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(autonomy, "PASS_RETRY_DELAYS_SECONDS", (0.0, 0.0))
    original_list = BuiltSiteStore.list

    def always_fail(self, user_id):
        raise DatabaseUnavailable(IDLE_STREAM_ERROR)

    def fail_with_other_text(self, user_id):
        raise DatabaseUnavailable(
            "Turso database is not reachable. Hrana: stream error: connection reset"
        )

    def guard_notices() -> list[dict]:
        return [
            notice
            for notice in AutonomyStore(database).list_notices(owner, limit=20)
            if notice["title"] == "Nexus could not check sites and jobs"
        ]

    monkeypatch.setattr(BuiltSiteStore, "list", always_fail)
    first = run_autonomy_pass(None, database_path=database, now=now)
    assert first["status"] == "ran"
    notices = guard_notices()
    assert len(notices) == 1
    assert notices[0]["body"] == IDLE_STREAM_ERROR[:180]
    first_id = notices[0]["id"]

    # A different error text for the same area must not create a second notice.
    monkeypatch.setattr(BuiltSiteStore, "list", fail_with_other_text)
    second = run_autonomy_pass(None, database_path=database, now=now)
    assert second["status"] == "ran"
    assert [notice["id"] for notice in guard_notices()] == [first_id]

    # Recovery clears the old alert, so a later real failure can alert again.
    monkeypatch.setattr(BuiltSiteStore, "list", original_list)
    run_autonomy_pass(None, database_path=database, now=now)
    assert guard_notices() == []

    monkeypatch.setattr(BuiltSiteStore, "list", always_fail)
    run_autonomy_pass(None, database_path=database, now=now)
    assert len(guard_notices()) == 1


def test_notice_already_sent_is_never_pushed_again(tmp_path, monkeypatch) -> None:
    database = tmp_path / "no-resend.db"
    UserStore(database)
    calls = push_ready(monkeypatch)
    add_push_subscription(database, OWNER)
    store = AutonomyStore(database)
    notice, created = store.add_notice(
        OWNER,
        "already-sent",
        kind="error",
        priority="normal",
        title="Old failure",
        body="The real error.",
        push_status="sent",
    )
    assert created is True and notice is not None
    store.set_push_status(
        notice["id"], OWNER, "sent", pushed_at="2026-12-20T02:15:25+00:00"
    )
    saved = store.list_notices(OWNER, limit=1)[0]

    autonomy._deliver_push(
        PushService(database), store, OWNER, saved, datetime.now(timezone.utc)
    )

    assert calls == []
    assert store.list_notices(OWNER, limit=1)[0]["push_status"] == "sent"


def _hosted_app(path: Path):
    app = create_app([], auth_required=True)
    app.state.setup_token = ""
    app.state.database_path = str(path)
    users = UserStore(path)
    app.dependency_overrides[get_user_store] = lambda: users
    return app


async def _signup(client: AsyncClient, email: str) -> dict:
    response = await client.post(
        "/api/auth/signup",
        json={"email": email, "password": "a-good-password"},
    )
    assert response.status_code == 201, response.text
    return response.json()


@pytest.mark.anyio
async def test_pass_endpoint_requires_owner_or_cron_secret_and_activity_is_owner_only(
    tmp_path, monkeypatch
) -> None:
    database = tmp_path / "autonomy-api.db"
    app = _hosted_app(database)
    monkeypatch.setattr(settings, "nexus_cron_secret", "test-cron-secret")
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as owner_client, AsyncClient(
        transport=transport, base_url="http://test"
    ) as caller_client, AsyncClient(transport=transport, base_url="http://test") as anon:
        owner_session = await _signup(owner_client, "owner@example.com")
        await _signup(caller_client, "caller@example.com")
        owner_headers = {"Authorization": f"Bearer {owner_session['token']}"}
        # Sign in separately for a clean token, since signup cookies belong to another client.
        caller_signin = await caller_client.post(
            "/api/auth/signin",
            json={"email": "caller@example.com", "password": "a-good-password"},
        )
        assert caller_signin.status_code == 200, caller_signin.text
        caller_token = caller_signin.json()["token"]
        caller_headers = {"Authorization": f"Bearer {caller_token}"}

        assert (await anon.post("/api/autonomy/pass")).status_code == 401
        assert (
            await caller_client.post("/api/autonomy/pass", headers=caller_headers)
        ).status_code == 403
        assert (
            await anon.post(
                "/api/autonomy/pass", headers={"X-Nexus-Cron-Secret": "wrong"}
            )
        ).status_code == 401

        manual = await owner_client.post(
            "/api/autonomy/pass", headers=owner_headers, json={"trigger": "manual"}
        )
        assert manual.status_code == 200, manual.text
        assert manual.json()["status"] == "ran"
        assert manual.json()["pass"]["trigger"] == "manual"

        cron = await anon.post(
            "/api/autonomy/pass", headers={"X-Nexus-Cron-Secret": "test-cron-secret"}
        )
        assert cron.status_code == 200, cron.text
        assert cron.json()["status"] == "ran"
        assert cron.json()["pass"]["trigger"] == "cron"

        owner_id = owner_session["user"]["id"]
        notice_store = AutonomyStore(database)
        notice_store.add_notice(
            owner_id,
            "api-test-notice",
            kind="info",
            priority="normal",
            title="Test notice",
            body="Read me.",
        )
        activity = await owner_client.get("/api/autonomy/activity", headers=owner_headers)
        assert activity.status_code == 200, activity.text
        body = activity.json()
        assert body["timezone"] == "America/Toronto"
        assert len(body["passes"]) == 2
        assert body["passes"][0]["trigger"] == "cron"
        assert body["passes"][0]["summary"] == "Quiet pass. Nothing needed you."
        assert body["notices"][0]["title"] == "Test notice"
        # Reading is read-only; a separate explicit POST marks notices seen.
        assert notice_store.list_notices(owner_id, limit=5)[0]["seen_at"] is None

        seen = await owner_client.post("/api/autonomy/activity/seen", headers=owner_headers)
        assert seen.status_code == 200, seen.text
        assert seen.json() == {"ok": True, "seen": 1}
        assert notice_store.list_notices(owner_id, limit=5)[0]["seen_at"] is not None

        assert (
            await caller_client.get("/api/autonomy/activity", headers=caller_headers)
        ).status_code == 403
        assert (
            await caller_client.post("/api/autonomy/activity/seen", headers=caller_headers)
        ).status_code == 403
        assert (await anon.get("/api/autonomy/activity")).status_code == 401
        assert (await anon.post("/api/autonomy/activity/seen")).status_code == 401
