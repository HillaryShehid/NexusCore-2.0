"""Researcher flow: public profiles, review queue, outreach limits, replies, handoff."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.built_sites import get_built_site_store
from app.api.business import get_business_store
from app.api.researcher import get_researcher_store
from app.main import app
from app.services import agentmail_service, researcher_outreach
from app.services.agentmail_service import AgentMailRateLimitError
from app.services.built_site_store import BuiltSiteStore
from app.services.business_foundation_store import BusinessFoundationStore
from app.services.email_inbox_store import EmailInboxStore
from app.services.email_store import EmailStore
from app.services.overpass import Business
from app.services.researcher import Lead, build_profile, research_leads
from app.services.researcher_outreach import (
    build_draft_for_lead,
    classify_reply,
    handle_outreach_reply,
    overview,
    parse_search_query,
    run_research,
    send_outreach,
)
from app.services.researcher_store import ResearcherStore


def make_lead(
    name: str = "Northwind Bakery",
    *,
    email: str | None = None,
    website: str | None = None,
    problems: tuple[str, ...] = ("No website listed",),
    socials: dict[str, str] | None = None,
) -> Lead:
    return Lead(
        name=name,
        website=website,
        phone="+1 416 555 0100",
        address="12 Main St, Toronto",
        score=90 if website is None else 85,
        problems=problems,
        source="node/42",
        category="Bakery",
        email=email,
        socials=socials or {},
        offerings=("Cakes", "Bread"),
        source_url="https://www.openstreetmap.org/node/42",
        website_status="none" if website is None else "needs_work",
    )


def test_parse_search_query_reads_niche_and_place():
    assert parse_search_query("bakeries in Toronto") == ("Toronto", "bakeries")
    assert parse_search_query("roofers near Calgary") == ("Calgary", "roofers")
    with pytest.raises(ValueError, match="niche in place"):
        parse_search_query("bakeries")


def test_build_profile_uses_public_facts_and_writes_a_personal_email():
    lead = make_lead(socials={"facebook": "https://facebook.com/northwind"})

    profile = build_profile(lead, "Toronto", "bakeries")

    assert profile["name"] == "Northwind Bakery"
    assert profile["category"] == "Bakery"
    assert profile["address"] == "12 Main St, Toronto"
    assert profile["phone"] == "+1 416 555 0100"
    assert profile["email"] == ""
    assert profile["what_they_offer"] == ["Cakes", "Bread"]
    assert "No website listed" in profile["missing_online"]
    assert "No public email listed" in profile["missing_online"]
    assert {item["label"] for item in profile["source_links"]} == {
        "OpenStreetMap listing",
        "Facebook",
    }
    assert "Northwind Bakery" in profile["suggested_email_body"]
    lowered = profile["suggested_email_body"].lower()
    assert "unsubscribe" not in lowered
    assert "stop sending" not in lowered
    assert "opt out" not in lowered and "opt-out" not in lowered
    assert "reply stop" not in lowered
    assert profile["suggested_email"] == ""


def test_parse_businesses_keeps_public_contact_and_offerings():
    from app.services.overpass import parse_businesses

    [business] = parse_businesses(
        {
            "elements": [
                {
                    "type": "node",
                    "id": 9,
                    "tags": {
                        "name": "Maple Bakery",
                        "shop": "bakery",
                        "email": "hello@maplebakery.ca",
                        "contact:instagram": "https://instagram.com/maplebakery",
                        "website": "https://facebook.com/maplebakery",
                        "cuisine": "cakes",
                        "opening_hours": "Mo-Fr 08:00-18:00",
                    },
                }
            ]
        }
    )

    assert business.category == "Bakery"
    assert business.email == "hello@maplebakery.ca"
    assert business.website is None
    assert business.socials["facebook"] == "https://facebook.com/maplebakery"
    assert business.socials["instagram"] == "https://instagram.com/maplebakery"
    assert "Cuisine: cakes" in business.offerings
    assert "Hours: Mo-Fr 08:00-18:00" in business.offerings
    assert business.source_url == "https://www.openstreetmap.org/node/9"


def test_run_research_saves_weak_leads_and_company_once(tmp_path: Path, monkeypatch):
    path = tmp_path / "researcher.db"
    store = ResearcherStore(path)
    business_store = BusinessFoundationStore(path)
    weak = make_lead()
    current = make_lead("Modern Bakery", website="https://modern.ca", problems=())
    monkeypatch.setattr(
        researcher_outreach,
        "research_leads",
        lambda city, niche, limit=10: ([weak, current], 2),
    )

    first = run_research(
        "local-owner",
        "bakeries in Toronto",
        limit=5,
        database_path=path,
        store=store,
        business_store=business_store,
    )

    assert first["found"] == 2
    assert first["weak_found"] == 1
    assert first["created"] == 1
    assert first["existing"] == 0
    lead = first["leads"][0]
    assert lead["status"] == "review"
    assert lead["name"] == "Northwind Bakery"
    assert lead["sources"][0]["url"] == "https://www.openstreetmap.org/node/42"
    assert lead["profile"]["what_they_offer"] == ["Cakes", "Bread"]
    assert lead["suggested_email_body"]
    company = business_store.get_company("local-owner", lead["company_id"])
    assert company["source"] == "Researcher · OpenStreetMap"
    assert company["status"] == "new"
    assert company["research_profile"]["name"] == "Northwind Bakery"

    second = run_research(
        "local-owner",
        "bakeries in Toronto",
        limit=5,
        database_path=path,
        store=store,
        business_store=business_store,
    )
    assert second["created"] == 0
    assert second["existing"] == 1
    assert len(store.list_leads("local-owner")) == 1


def test_run_research_saves_company_when_website_was_found_online(
    tmp_path: Path, monkeypatch
):
    path = tmp_path / "found-site.db"
    store = ResearcherStore(path)
    business_store = BusinessFoundationStore(path)
    found = replace(
        make_lead(
            "Found Bakery",
            website="https://foundbakery.example",
            problems=("No website linked in public listing",),
        ),
        website_status="found",
    )
    monkeypatch.setattr(
        researcher_outreach,
        "research_leads",
        lambda city, niche, limit=10: ([found], 1),
    )

    result = run_research(
        "local-owner",
        "bakeries in Toronto",
        limit=3,
        database_path=path,
        store=store,
        business_store=business_store,
    )

    assert result["created"] == 1
    lead = result["leads"][0]
    assert lead["website_status"] == "found"
    company = business_store.get_company("local-owner", lead["company_id"])
    assert company["website_status"] == "needs_work"


def _approved_lead(
    store: ResearcherStore, name: str, email: str, user_id: str = "local-owner"
) -> dict:
    profile = build_profile(make_lead(name, email=email), "Toronto", "bakeries")
    lead = store.create_lead(
        user_id,
        profile,
        company_id=None,
        query="bakeries in Toronto",
        niche="bakeries",
        place="Toronto",
    )
    return store.update_lead(user_id, lead["id"], status="approved")


def _manual_lead(
    store: ResearcherStore,
    name: str,
    *,
    contact_form_url: str = "",
    phone: str | None = "+1 416 555 0100",
    user_id: str = "local-owner",
) -> dict:
    lead = replace(
        make_lead(name),
        phone=phone,
        contact_form_url=contact_form_url,
    )
    profile = build_profile(lead, "Toronto", "bakeries")
    stored = store.create_lead(
        user_id,
        profile,
        company_id=None,
        query="bakeries in Toronto",
        niche="bakeries",
        place="Toronto",
    )
    return store.update_lead(user_id, stored["id"], status="approved")


def test_send_outreach_marks_no_email_leads_with_contact_routes_as_contact_ready(
    tmp_path: Path,
):
    path = tmp_path / "manual.db"
    store = ResearcherStore(path)
    form_lead = _manual_lead(
        store,
        "Form Bakery",
        contact_form_url="https://formbakery.example/contact",
    )
    phone_lead = _manual_lead(store, "Phone Bakery")
    bare_lead = replace(make_lead("Bare Bakery"), phone=None, email=None, socials={})
    bare_profile = build_profile(bare_lead, "Toronto", "bakeries")
    bare = store.create_lead(
        "local-owner",
        bare_profile,
        company_id=None,
        query="bakeries in Toronto",
        niche="bakeries",
        place="Toronto",
    )
    bare = store.update_lead("local-owner", bare["id"], status="approved")

    calls: list[dict] = []

    def fake_mailer(*, recipients, subject, body):
        calls.append({"recipients": recipients})
        return {"message_id": "msg-1", "thread_id": "thread-1"}

    result = send_outreach(
        "local-owner",
        database_path=path,
        mailer=fake_mailer,
        now=datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc),
        store=store,
    )

    assert calls == []
    assert result["sent"] == 0
    assert result["manual"] == 2
    assert result["failed"] == 1
    assert store.get_lead("local-owner", form_lead["id"])["status"] == "contact_ready"
    assert store.get_lead("local-owner", phone_lead["id"])["status"] == "contact_ready"
    failed = store.get_lead("local-owner", bare["id"])
    assert failed["status"] == "failed"
    assert "Find contact info" in failed["outreach_error"]


def test_send_outreach_respects_ramp_limits_and_never_double_sends(tmp_path: Path):
    path = tmp_path / "outreach.db"
    store = ResearcherStore(path)
    leads = [
        _approved_lead(store, f"Bakery {index}", f"bakery{index}@example.test")
        for index in range(4)
    ]
    calls: list[dict] = []

    def fake_mailer(*, recipients, subject, body):
        calls.append({"recipients": recipients, "subject": subject, "body": body})
        return {"message_id": f"msg-{len(calls)}", "thread_id": f"thread-{len(calls)}"}

    now = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
    result = send_outreach(
        "local-owner",
        database_path=path,
        mailer=fake_mailer,
        now=now,
        store=store,
    )

    assert result["sent"] == 3
    assert result["queued"] == 1
    assert "limit" in result["note"].lower()
    assert len(calls) == 3
    for call in calls:
        lowered = call["body"].lower()
        assert "unsubscribe" not in lowered
        assert "stop sending" not in lowered
        assert "opt out" not in lowered and "opt-out" not in lowered
        assert "reply stop" not in lowered
    statuses = {lead["id"]: lead["status"] for lead in store.list_leads("local-owner")}
    assert list(statuses.values()).count("sent") == 3
    assert list(statuses.values()).count("queued") == 1

    # Calling Start outreach again in the same window sends nothing new.
    again = send_outreach(
        "local-owner",
        database_path=path,
        mailer=fake_mailer,
        now=now,
        store=store,
    )
    assert again["sent"] == 0
    assert len(calls) == 3

    # After the first hour, the first-day limit allows the queued lead.
    later = now + timedelta(hours=1, minutes=1)
    next_result = send_outreach(
        "local-owner",
        database_path=path,
        mailer=fake_mailer,
        now=later,
        store=store,
    )
    assert next_result["sent"] == 1
    assert len(calls) == 4
    assert store.counts("local-owner")["sent"] == 4
    assert store.counts("local-owner")["queued"] == 0


def test_send_outreach_skips_duplicate_recipient(tmp_path: Path):
    path = tmp_path / "dupes.db"
    store = ResearcherStore(path)
    _approved_lead(store, "First Bakery", "same@example.test")
    _approved_lead(store, "Second Bakery", "same@example.test")
    calls: list[dict] = []

    def fake_mailer(*, recipients, subject, body):
        calls.append({"recipients": recipients})
        return {"message_id": f"msg-{len(calls)}", "thread_id": f"thread-{len(calls)}"}

    result = send_outreach(
        "local-owner",
        database_path=path,
        mailer=fake_mailer,
        now=datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc),
        store=store,
    )

    assert result["sent"] == 1
    assert result["skipped"] == 1
    assert len(calls) == 1
    assert store.counts("local-owner")["skipped"] == 1


def test_shared_mailbox_blocks_duplicate_recipient_across_accounts(tmp_path: Path):
    path = tmp_path / "shared-dupe.db"
    store = ResearcherStore(path)
    _approved_lead(store, "First Bakery", "shared@example.test", "owner-a")
    _approved_lead(store, "Second Bakery", "shared@example.test", "owner-b")
    calls: list[dict] = []

    def fake_mailer(*, recipients, subject, body):
        calls.append({"recipients": recipients})
        return {"message_id": f"msg-{len(calls)}", "thread_id": f"thread-{len(calls)}"}

    now = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
    first = send_outreach("owner-a", database_path=path, mailer=fake_mailer, now=now, store=store)
    second = send_outreach("owner-b", database_path=path, mailer=fake_mailer, now=now, store=store)

    assert first["sent"] == 1
    assert second["sent"] == 0
    assert second["skipped"] == 1
    assert len(calls) == 1


def test_shared_mailbox_ramp_counts_sends_from_other_accounts(tmp_path: Path):
    path = tmp_path / "shared-ramp.db"
    store = ResearcherStore(path)
    for index in range(3):
        _approved_lead(store, f"Bakery A{index}", f"a{index}@example.test", "owner-a")
    _approved_lead(store, "Bakery B", "b@example.test", "owner-b")
    calls: list[dict] = []

    def fake_mailer(*, recipients, subject, body):
        calls.append({"recipients": recipients})
        return {"message_id": f"msg-{len(calls)}", "thread_id": f"thread-{len(calls)}"}

    now = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
    send_outreach("owner-a", database_path=path, mailer=fake_mailer, now=now, store=store)
    blocked = send_outreach("owner-b", database_path=path, mailer=fake_mailer, now=now, store=store)

    assert blocked["sent"] == 0
    assert blocked["queued"] == 1
    assert len(calls) == 3
    assert store.quota("owner-b")["used"] == 3

    later = now + timedelta(hours=1, minutes=1)
    resumed = send_outreach("owner-b", database_path=path, mailer=fake_mailer, now=later, store=store)
    assert resumed["sent"] == 1
    assert len(calls) == 4


def test_send_outreach_queues_on_agentmail_rate_limit(tmp_path: Path):
    path = tmp_path / "rate.db"
    store = ResearcherStore(path)
    _approved_lead(store, "First Bakery", "first@example.test")
    _approved_lead(store, "Second Bakery", "second@example.test")

    def limited_mailer(*, recipients, subject, body):
        raise AgentMailRateLimitError("AgentMail's send limit is reached.")

    result = send_outreach(
        "local-owner",
        database_path=path,
        mailer=limited_mailer,
        now=datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc),
        store=store,
    )

    assert result["sent"] == 0
    assert result["queued"] == 2
    assert "limit" in result["note"].lower()
    assert store.counts("local-owner")["queued"] == 2


def test_build_draft_hands_full_profile_to_builder_and_links_lead(tmp_path: Path):
    path = tmp_path / "draft.db"
    store = ResearcherStore(path)
    business_store = BusinessFoundationStore(path)
    built_store = BuiltSiteStore(path)
    lead = _approved_lead(store, "Northwind Bakery", "hello@example.test")
    store.update_lead("local-owner", lead["id"], email_thread_id="thread-9")

    result = build_draft_for_lead(
        "local-owner",
        lead["id"],
        database_path=path,
        store=store,
        business_store=business_store,
        built_store=built_store,
    )

    assert result["created"] is True
    site = result["site"]
    assert site["draft"] is True
    assert site["source_lead_id"] == lead["id"]
    assert site["source_thread_id"] == "thread-9"
    assert "Northwind Bakery" in site["prompt"]
    assert "12 Main St, Toronto" in site["prompt"]
    assert "+1 416 555 0100" in site["prompt"]
    assert "Cakes; Bread" in site["prompt"]
    assert "Do not invent" in site["prompt"]
    assert result["lead"]["built_site_id"] == site["id"]
    assert result["lead"]["draft_status"] == "started"

    again = build_draft_for_lead(
        "local-owner",
        lead["id"],
        database_path=path,
        store=store,
        business_store=business_store,
        built_store=built_store,
    )
    assert again["created"] is False
    assert again["site"]["id"] == site["id"]


def test_classify_reply_handles_interest_decisions_and_unsubscribe():
    assert classify_reply("Yes, I am interested. Tell me more.") == "interested"
    assert classify_reply("How much would a website cost?") == "needs_decision"
    assert classify_reply("Please call me tomorrow") == "needs_decision"
    assert classify_reply("Not interested, thanks") == "not_interested"
    assert classify_reply("Please unsubscribe me") == "unsubscribe"
    assert classify_reply("Please stop.") == "unsubscribe"
    assert classify_reply("STOP") == "unsubscribe"
    assert classify_reply("Do not contact us again") == "unsubscribe"
    assert classify_reply("Please remove us from your list") == "unsubscribe"
    assert classify_reply("What is your address?") == "question"


def test_builder_and_reply_facts_keep_public_email_separate_from_send_to(tmp_path: Path):
    path = tmp_path / "public-email.db"
    store = ResearcherStore(path)
    business_store = BusinessFoundationStore(path)
    built_store = BuiltSiteStore(path)
    lead = _approved_lead(store, "Northwind Bakery", "public@example.test")
    store.update_lead(
        "local-owner",
        lead["id"],
        email="owner-test@agentmail.to",
        email_thread_id="thread-public",
    )

    built = build_draft_for_lead(
        "local-owner",
        lead["id"],
        database_path=path,
        store=store,
        business_store=business_store,
        built_store=built_store,
    )
    assert "public@example.test" in built["site"]["prompt"]
    assert "owner-test@agentmail.to" not in built["site"]["prompt"]

    reply = handle_outreach_reply(
        path,
        {
            "thread_id": "thread-public",
            "from_email": "owner-test@agentmail.to",
            "body": "What is your address?",
        },
        {},
        store=store,
        business_store=business_store,
        built_store=built_store,
    )
    assert "public@example.test" in reply["profile_context"]
    assert "owner-test@agentmail.to" not in reply["profile_context"]


def test_deleting_draft_clears_lead_link_and_allows_a_new_draft(tmp_path: Path):
    path = tmp_path / "deleted-draft.db"
    store = ResearcherStore(path)
    business_store = BusinessFoundationStore(path)
    built_store = BuiltSiteStore(path)
    lead = _approved_lead(store, "Northwind Bakery", "hello@example.test")
    store.update_lead(
        "local-owner",
        lead["id"],
        status="sent",
        sent_at="2026-12-17T12:00:00+00:00",
        email_thread_id="thread-10",
    )
    built = build_draft_for_lead(
        "local-owner",
        lead["id"],
        database_path=path,
        store=store,
        business_store=business_store,
        built_store=built_store,
    )
    site_id = built["site"]["id"]
    app.dependency_overrides[get_researcher_store] = lambda: store
    app.dependency_overrides[get_built_site_store] = lambda: built_store
    client = TestClient(app)
    try:
        deleted = client.delete(f"/api/built-sites/{site_id}")
        assert deleted.status_code == 204, deleted.text
    finally:
        app.dependency_overrides.pop(get_researcher_store, None)
        app.dependency_overrides.pop(get_built_site_store, None)

    updated = store.get_lead("local-owner", lead["id"])
    assert updated["built_site_id"] is None
    assert updated["draft_status"] == "none"
    assert updated["status"] == "sent"

    replacement = build_draft_for_lead(
        "local-owner",
        lead["id"],
        database_path=path,
        store=store,
        business_store=business_store,
        built_store=built_store,
    )
    assert replacement["created"] is True
    assert replacement["site"]["id"] != site_id


def test_overview_clears_a_stale_draft_pointer(tmp_path: Path):
    path = tmp_path / "stale-draft.db"
    store = ResearcherStore(path)
    business_store = BusinessFoundationStore(path)
    built_store = BuiltSiteStore(path)
    lead = _approved_lead(store, "Northwind Bakery", "hello@example.test")
    store.update_lead(
        "local-owner",
        lead["id"],
        status="sent",
        sent_at="2026-12-17T12:00:00+00:00",
    )
    built = build_draft_for_lead(
        "local-owner",
        lead["id"],
        database_path=path,
        store=store,
        business_store=business_store,
        built_store=built_store,
    )
    built_store.delete(built["site"]["id"], "local-owner")

    body = overview("local-owner", database_path=path, store=store, built_store=built_store)
    refreshed = next(item for item in body["leads"] if item["id"] == lead["id"])
    assert refreshed["built_site_id"] is None
    assert refreshed["draft_status"] == "none"
    assert refreshed["status"] == "sent"


def test_auto_reply_respects_shared_mailbox_ramp_limit(tmp_path: Path, monkeypatch):
    from app.services.email_inbox import _mailbox_allows_auto_reply, deliver_inbound_reply

    path = tmp_path / "auto-reply-quota.db"
    store = ResearcherStore(path)
    for index in range(3):
        _approved_lead(store, f"Bakery {index}", f"known{index}@example.test")

    def fake_mailer(*, recipients, subject, body):
        return {"message_id": f"msg-{recipients[0]}", "thread_id": f"thread-{recipients[0]}"}

    send_outreach(
        "local-owner",
        database_path=path,
        mailer=fake_mailer,
        now=datetime.now(timezone.utc),
        store=store,
    )
    inbox_store = EmailInboxStore(path)
    stored, created = inbox_store.record_inbound(
        {
            "message_id": "in-new-sender",
            "thread_id": "thread-new-sender",
            "from_email": "new-sender@example.test",
            "from_name": "New Sender",
            "to": ["tzhhmsites@agentmail.to"],
            "subject": "Hello",
            "body": "What is your address?",
            "preview": "What is your address?",
            "timestamp": "2026-12-17T12:06:00+00:00",
            "in_reply_to": None,
            "labels": [],
            "headers": {},
        },
        {},
        auto_reply_status="pending",
    )
    assert created
    assert _mailbox_allows_auto_reply(path, "known0@example.test")[0] is True
    assert _mailbox_allows_auto_reply(path, "new-sender@example.test")[0] is False

    sent: list[dict] = []
    monkeypatch.setattr(
        agentmail_service,
        "reply_to_message",
        lambda **kwargs: sent.append(kwargs) or {"message_id": "reply-x", "thread_id": "thread-x"},
    )
    result = deliver_inbound_reply(
        EmailStore(path),
        inbox_store,
        stored,
        _FakeGateway(),
        enforce_mailbox_quota=True,
    )
    assert result["auto_reply_status"] == "skipped"
    assert sent == []


def test_interested_reply_alerts_owner_and_starts_draft(tmp_path: Path):
    path = tmp_path / "reply.db"
    store = ResearcherStore(path)
    business_store = BusinessFoundationStore(path)
    built_store = BuiltSiteStore(path)
    lead = _approved_lead(store, "Northwind Bakery", "hello@example.test")
    store.update_lead(
        "local-owner", lead["id"], status="sent", email_thread_id="thread-1"
    )

    result = handle_outreach_reply(
        path,
        {
            "thread_id": "thread-1",
            "from_email": "hello@example.test",
            "body": "Yes, I'm interested. Tell me more.",
        },
        {"company_id": None},
        store=store,
        business_store=business_store,
        built_store=built_store,
    )

    assert result["matched"] is True
    assert result["classification"] == "interested"
    assert result["skip_auto_reply"] is True
    updated = store.get_lead("local-owner", lead["id"])
    assert updated["status"] == "interested"
    assert updated["reply_alert"] == "interested"
    assert updated["built_site_id"]
    site = built_store.get(updated["built_site_id"], "local-owner")
    assert site is not None
    assert site["source_lead_id"] == lead["id"]
    assert site["source_thread_id"] == "thread-1"


def test_needs_decision_reply_alerts_without_auto_reply(tmp_path: Path):
    path = tmp_path / "decision.db"
    store = ResearcherStore(path)
    lead = _approved_lead(store, "Northwind Bakery", "hello@example.test")
    store.update_lead(
        "local-owner", lead["id"], status="sent", email_thread_id="thread-2"
    )

    result = handle_outreach_reply(
        path,
        {
            "thread_id": "thread-2",
            "from_email": "hello@example.test",
            "body": "How much would a website cost?",
        },
        {},
        store=store,
    )

    assert result["classification"] == "needs_decision"
    assert result["skip_auto_reply"] is True
    updated = store.get_lead("local-owner", lead["id"])
    assert updated["reply_alert"] == "needs_decision"
    assert updated["built_site_id"] is None


def test_question_reply_can_be_answered_from_profile(tmp_path: Path):
    path = tmp_path / "question.db"
    store = ResearcherStore(path)
    lead = _approved_lead(store, "Northwind Bakery", "hello@example.test")
    store.update_lead(
        "local-owner", lead["id"], status="sent", email_thread_id="thread-3"
    )

    result = handle_outreach_reply(
        path,
        {
            "thread_id": "thread-3",
            "from_email": "hello@example.test",
            "body": "What is your address?",
        },
        {},
        store=store,
    )

    assert result["classification"] == "question"
    assert result["category"] == "question"
    assert result["skip_auto_reply"] is True
    assert "12 Main St, Toronto" in result["profile_context"]
    assert "Hilal Shahid" in result["reply_draft"]
    updated = store.get_lead("local-owner", lead["id"])
    assert updated["status"] == "replied"
    assert updated["reply_alert"] == "needs_decision"
    assert updated["reply_draft"]


def test_unsubscribe_reply_marks_lead_not_interested(tmp_path: Path):
    path = tmp_path / "unsub.db"
    store = ResearcherStore(path)
    business_store = BusinessFoundationStore(path)
    lead = _approved_lead(store, "Northwind Bakery", "hello@example.test")
    store.update_lead(
        "local-owner", lead["id"], status="sent", email_thread_id="thread-4"
    )

    result = handle_outreach_reply(
        path,
        {
            "thread_id": "thread-4",
            "from_email": "hello@example.test",
            "body": "Please unsubscribe me.",
        },
        {},
        store=store,
        business_store=business_store,
    )

    assert result["classification"] == "unsubscribe"
    assert result["skip_auto_reply"] is True
    updated = store.get_lead("local-owner", lead["id"])
    assert updated["status"] == "not_interested"
    assert updated["reply_alert"] == ""


def test_api_run_approve_outreach_and_build(tmp_path: Path, monkeypatch):
    path = tmp_path / "api.db"
    store = ResearcherStore(path)
    business_store = BusinessFoundationStore(path)
    built_store = BuiltSiteStore(path)
    app.dependency_overrides[get_researcher_store] = lambda: store
    app.dependency_overrides[get_business_store] = lambda: business_store
    app.dependency_overrides[get_built_site_store] = lambda: built_store
    weak = make_lead(email="owner-test@example.test")
    monkeypatch.setattr(
        researcher_outreach,
        "research_leads",
        lambda city, niche, limit=10: ([weak], 1),
    )
    calls: list[dict] = []

    def fake_mailer(*, recipients, subject, body):
        calls.append({"recipients": recipients, "subject": subject, "body": body})
        return {"message_id": "msg-1", "thread_id": "thread-1"}

    monkeypatch.setattr(agentmail_service, "agentmail_configured", lambda: True)
    monkeypatch.setattr(agentmail_service, "send_message", fake_mailer)
    client = TestClient(app)
    try:
        run = client.post(
            "/api/business/researcher/runs",
            json={"query": "bakeries in Toronto", "limit": 3},
        )
        assert run.status_code == 200, run.text
        lead = run.json()["leads"][0]
        assert lead["status"] == "review"

        approved = client.post("/api/business/researcher/leads/approve-all")
        assert approved.status_code == 200, approved.text
        assert approved.json()["approved"] == 1

        outreach = client.post("/api/business/researcher/outreach", json={})
        assert outreach.status_code == 200, outreach.text
        assert outreach.json()["sent"] == 1
        assert len(calls) == 1
        assert calls[0]["recipients"] == ["owner-test@example.test"]

        built = client.post(f"/api/business/researcher/leads/{lead['id']}/build")
        assert built.status_code == 200, built.text
        assert built.json()["site"]["source_lead_id"] == lead["id"]
        assert built.json()["site"]["draft"] is True

        overview = client.get("/api/business/researcher/leads")
        assert overview.status_code == 200
        body = overview.json()
        assert body["leads"][0]["email_thread_id"] == "thread-1"
        assert body["quota"]["used"] == 1
    finally:
        app.dependency_overrides.pop(get_researcher_store, None)
        app.dependency_overrides.pop(get_business_store, None)
        app.dependency_overrides.pop(get_built_site_store, None)


class _FakeReply:
    def __init__(self, text: str) -> None:
        self.text = text
        self.is_mock = False
        self.source = "model"
        self.routing = {"provider": "test", "model": "test"}


class _FakeGateway:
    def __init__(self) -> None:
        self.prompts: list[str] = []

    def reply(self, messages, **kwargs):
        self.prompts.append(messages[0]["content"])
        return _FakeReply(
            '{"subject": "Re: Your question", "body": "Hi, our address is 12 Main St, Toronto."}'
        )


def test_inbox_poll_skips_auto_reply_for_interested_outreach_reply(tmp_path: Path, monkeypatch):
    from app.services.email_inbox import sync_agentmail_inbox

    path = tmp_path / "inbox.db"
    store = ResearcherStore(path)
    business_store = BusinessFoundationStore(path)
    built_store = BuiltSiteStore(path)
    lead = _approved_lead(store, "Northwind Bakery", "hello@example.test")
    store.update_lead(
        "local-owner", lead["id"], status="sent", email_thread_id="thread-1"
    )
    monkeypatch.setattr(agentmail_service, "agentmail_configured", lambda: True)
    monkeypatch.setattr(agentmail_service, "agentmail_api_key", lambda: "test-key")
    monkeypatch.setattr(
        agentmail_service,
        "list_messages",
        lambda **kwargs: {
            "messages": [
                {
                    "message_id": "in-1",
                    "thread_id": "thread-1",
                    "from": "Northwind Bakery <hello@example.test>",
                    "subject": "Re: Quick question about Northwind Bakery",
                    "timestamp": "2026-12-17T12:05:00+00:00",
                }
            ]
        },
    )
    monkeypatch.setattr(
        agentmail_service,
        "get_message",
        lambda message_id, **kwargs: {
            "message_id": "in-1",
            "thread_id": "thread-1",
            "from": "Northwind Bakery <hello@example.test>",
            "to": ["tzhhmsites@agentmail.to"],
            "subject": "Re: Quick question about Northwind Bakery",
            "text": "Yes, I'm interested. Tell me more.",
            "timestamp": "2026-12-17T12:05:00+00:00",
        },
    )
    sent: list[dict] = []
    monkeypatch.setattr(
        agentmail_service,
        "reply_to_message",
        lambda **kwargs: sent.append(kwargs) or {"message_id": "reply-1", "thread_id": "thread-1"},
    )
    gateway = _FakeGateway()

    result = sync_agentmail_inbox(path, gateway=gateway, auto_reply=True)

    assert result["new_messages"] == 1
    assert result["auto_replied"] == 0
    assert sent == []
    updated = store.get_lead("local-owner", lead["id"])
    assert updated["status"] == "interested"
    assert updated["reply_alert"] == "interested"
    assert updated["built_site_id"]
    assert built_store.get(updated["built_site_id"], "local-owner")["source_lead_id"] == lead["id"]


def test_inbox_poll_answers_question_with_profile_facts(tmp_path: Path, monkeypatch):
    from app.services.email_inbox import sync_agentmail_inbox

    path = tmp_path / "inbox-question.db"
    store = ResearcherStore(path)
    lead = _approved_lead(store, "Northwind Bakery", "hello@example.test")
    store.update_lead(
        "local-owner", lead["id"], status="sent", email_thread_id="thread-2"
    )
    monkeypatch.setattr(agentmail_service, "agentmail_configured", lambda: True)
    monkeypatch.setattr(agentmail_service, "agentmail_api_key", lambda: "test-key")
    monkeypatch.setattr(
        agentmail_service,
        "list_messages",
        lambda **kwargs: {
            "messages": [
                {
                    "message_id": "in-2",
                    "thread_id": "thread-2",
                    "from": "hello@example.test",
                    "subject": "Re: Quick question",
                    "timestamp": "2026-12-17T12:06:00+00:00",
                }
            ]
        },
    )
    monkeypatch.setattr(
        agentmail_service,
        "get_message",
        lambda message_id, **kwargs: {
            "message_id": "in-2",
            "thread_id": "thread-2",
            "from": "hello@example.test",
            "to": ["tzhhmsites@agentmail.to"],
            "subject": "Re: Quick question",
            "text": "What is your address?",
            "timestamp": "2026-12-17T12:06:00+00:00",
        },
    )
    sent: list[dict] = []
    monkeypatch.setattr(
        agentmail_service,
        "reply_to_message",
        lambda **kwargs: sent.append(kwargs) or {"message_id": "reply-2", "thread_id": "thread-2"},
    )
    gateway = _FakeGateway()

    result = sync_agentmail_inbox(path, gateway=gateway, auto_reply=True)

    assert result["new_messages"] == 1
    assert result["auto_replied"] == 0
    assert sent == []
    updated = store.get_lead("local-owner", lead["id"])
    assert updated["status"] == "replied"
    assert updated["reply_alert"] == "needs_decision"
    assert "12 Main St, Toronto" not in updated["reply_draft"]
    assert "Hilal Shahid" in updated["reply_draft"]
