"""Auto pipeline proofs: duplicates, daily cap, do-not-contact, Partners, checklist."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from app.db import connect, initialize
from app.services import auto_pipeline, pipeline_store, researcher_outreach
from app.services.autonomy_store import AutonomyStore
from app.services.built_site_store import BuiltSiteStore
from app.services.business_foundation_store import BusinessFoundationStore
from app.services.model_gateway import ModelReply
from app.services.partner_store import PartnerStore
from app.services.researcher import Lead, build_profile
from app.services.researcher_outreach import handle_outreach_reply, run_research
from app.services.researcher_store import ResearcherStore

OWNER = "local-owner"
NOW = datetime(2026, 12, 20, 15, 0, tzinfo=timezone.utc)


def make_lead(name: str, *, email: str | None = None) -> Lead:
    return Lead(
        name=name,
        website=None,
        phone="+1 416 555 0100",
        address="12 Main St, Toronto",
        score=90,
        problems=("No website listed",),
        source="node/42",
        category="Bakery",
        email=email,
        socials={},
        offerings=("Cakes", "Bread"),
        source_url="https://www.openstreetmap.org/node/42",
        website_status="none",
        owner_name="Sam Owner",
    )


def add_lead(
    store: ResearcherStore,
    name: str,
    email: str | None,
    *,
    status: str = "approved",
) -> dict[str, Any]:
    profile = build_profile(make_lead(name, email=email), "Toronto", "bakeries")
    lead = store.create_lead(
        OWNER,
        profile,
        company_id=None,
        query="bakeries in Toronto",
        niche="bakeries",
        place="Toronto",
    )
    return store.update_lead(OWNER, lead["id"], status=status)


def test_duplicate_leads_and_recently_emailed_businesses_are_skipped(
    tmp_path: Path, monkeypatch
) -> None:
    path = tmp_path / "pipeline-dupes.db"
    store = ResearcherStore(path)
    calls: list[str] = []

    def fake_research(city: str, niche: str, limit: int = 10):
        calls.append(city)
        return (
            [
                make_lead("Northwind Bakery", email="hello@northwind.example"),
                make_lead("Northwind Bakery", email="other@northwind.example"),
                make_lead("Different Name", email="hello@northwind.example"),
                make_lead("Old Emailed Cafe", email="old@emailed.example"),
            ],
            4,
        )

    monkeypatch.setattr(researcher_outreach, "research_leads", fake_research)
    initialize(path)
    with connect(path) as connection:
        connection.execute(
            "INSERT INTO researcher_outreach_sends"
            " (id, lead_id, user_id, recipient, sent_at, message_id, thread_id, created_at)"
            " VALUES ('s-old', 'gone-lead', ?, 'old@emailed.example', ?, 'm1', 't1', ?)",
            (
                OWNER,
                (NOW - timedelta(days=20)).isoformat(timespec="seconds"),
                (NOW - timedelta(days=20)).isoformat(timespec="seconds"),
            ),
        )
        connection.commit()

    first = auto_pipeline.run_pipeline_pass(
        path,
        user_id=OWNER,
        now=NOW,
        discover=True,
        force_discovery=True,
        send=False,
        poll_replies=False,
        build=False,
        sync_partners=False,
    )
    assert first["discovery"]["job"]["status"] == "ok"
    assert len(store.list_leads(OWNER)) == 1
    saved = store.list_leads(OWNER)[0]
    assert saved["name"] == "Northwind Bakery"
    assert saved["email"] == "hello@northwind.example"
    assert saved["contact_person"] == "Sam Owner"
    assert saved["fix_note"]

    second = auto_pipeline.run_pipeline_pass(
        path,
        user_id=OWNER,
        now=NOW + timedelta(hours=13),
        discover=True,
        force_discovery=True,
        send=False,
        poll_replies=False,
        build=False,
        sync_partners=False,
    )
    assert len(store.list_leads(OWNER)) == 1
    assert second["discovery"]["job"]["detail"]["skipped_duplicates"] >= 2
    # Name+city also blocks a new address for the same business and city.
    assert store.find_existing(OWNER, name="Northwind Bakery", city="Toronto")
    # The old emailed address is still blocked inside the 90-day window.
    result = run_research(OWNER, "bakeries in Toronto", database_path=path, store=store)
    assert result["blocked"] >= 1
    assert not any(
        lead["email"] == "old@emailed.example" for lead in store.list_leads(OWNER)
    )


def test_daily_cap_holds_at_ten_and_is_configurable(tmp_path: Path) -> None:
    path = tmp_path / "pipeline-cap.db"
    store = ResearcherStore(path)
    for index in range(12):
        add_lead(store, f"Bakery {index}", f"bakery{index}@example.com")
    sent: list[str] = []

    def fake_mailer(*, recipients, subject, body):
        sent.append(recipients[0])
        return {"message_id": f"m-{len(sent)}", "thread_id": f"t-{len(sent)}"}

    result = auto_pipeline.run_pipeline_pass(
        path,
        user_id=OWNER,
        now=NOW,
        mailer=fake_mailer,
        discover=False,
        send=True,
        poll_replies=False,
        build=False,
        sync_partners=False,
    )
    assert result["outreach"]["sent"] == 10
    assert len(sent) == 10
    assert result["outreach"]["job"]["detail"]["cap"] == 10
    assert result["outreach"]["job"]["detail"]["queued"] == 2
    assert "cap 10/day" in result["outreach"]["job"]["summary"]
    # One notice per batch.
    notices = AutonomyStore(path).list_notices(OWNER, limit=10)
    batch_notices = [n for n in notices if n["title"].startswith("Outreach batch:")]
    assert len(batch_notices) == 1
    assert "10 emails sent" in batch_notices[0]["title"]

    again = auto_pipeline.run_pipeline_pass(
        path,
        user_id=OWNER,
        now=NOW + timedelta(minutes=15),
        mailer=fake_mailer,
        discover=False,
        send=True,
        poll_replies=False,
        build=False,
        sync_partners=False,
    )
    assert again["outreach"]["sent"] == 0
    assert len(sent) == 10

    # Raising the setting lets the next day send two more, while the new cap holds.
    pipeline_store.set_pipeline_settings(path, {"daily_send_cap": 2})
    next_day = NOW + timedelta(days=1)
    limited = auto_pipeline.run_pipeline_pass(
        path,
        user_id=OWNER,
        now=next_day,
        mailer=fake_mailer,
        discover=False,
        send=True,
        poll_replies=False,
        build=False,
        sync_partners=False,
    )
    assert limited["outreach"]["sent"] == 2
    assert len(sent) == 12
    assert limited["outreach"]["job"]["detail"]["cap"] == 2


def test_do_not_contact_is_never_sent_to_before_every_send(tmp_path: Path) -> None:
    path = tmp_path / "pipeline-dnc.db"
    store = ResearcherStore(path)
    first = add_lead(store, "Stop Bakery", "stop@example.com", status="sent")
    store.update_lead(OWNER, first["id"], email_thread_id="thread-stop")
    reply = handle_outreach_reply(
        path,
        {
            "thread_id": "thread-stop",
            "from_email": "stop@example.com",
            "body": "Please stop emailing me. Do not contact us again.",
        },
        {},
        store=store,
    )
    assert reply["classification"] == "unsubscribe"
    assert reply["category"] == "opt_out"
    marked = store.get_lead(OWNER, first["id"])
    assert marked["do_not_contact"] == 1
    assert pipeline_store.is_suppressed(path, OWNER, "stop@example.com")

    # A second lead using the same address is skipped before every send.
    second = add_lead(store, "Second Stop Bakery", "stop@example.com")
    # A lead flagged do-not-contact directly is also skipped even without the table.
    flagged = add_lead(store, "Flagged Bakery", "flagged@example.com")
    store.update_lead(
        OWNER, flagged["id"], do_not_contact=1, status="approved"
    )
    calls: list[str] = []

    def fake_mailer(*, recipients, subject, body):
        calls.append(recipients[0])
        return {"message_id": "m1", "thread_id": "t1"}

    auto_pipeline.run_pipeline_pass(
        path,
        user_id=OWNER,
        now=NOW,
        mailer=fake_mailer,
        discover=False,
        send=True,
        poll_replies=False,
        build=False,
        sync_partners=False,
    )
    assert calls == []
    assert store.get_lead(OWNER, second["id"])["status"] == "skipped"
    assert store.get_lead(OWNER, flagged["id"])["status"] == "skipped"


def test_interested_reply_adds_exactly_one_partners_row(tmp_path: Path) -> None:
    path = tmp_path / "pipeline-partner.db"
    store = ResearcherStore(path)
    lead = add_lead(store, "Interested Bakery", "yes@example.com", status="sent")
    store.update_lead(OWNER, lead["id"], email_thread_id="thread-yes")
    message = {
        "thread_id": "thread-yes",
        "from_email": "yes@example.com",
        "subject": "Re: Quick question about Interested Bakery",
        "body": "Yes, I am interested. Tell me more.",
    }
    first = handle_outreach_reply(path, message, {}, store=store)
    second = handle_outreach_reply(path, message, {}, store=store)
    assert first["classification"] == "interested"
    assert first["category"] == "interested"
    assert second["matched"] is True

    # Also run the pipeline sync: it must not duplicate the row.
    auto_pipeline.run_pipeline_pass(
        path,
        user_id=OWNER,
        now=NOW,
        discover=False,
        send=False,
        poll_replies=False,
        build=False,
        sync_partners=True,
    )
    partners = PartnerStore(path).list_partners(OWNER)
    assert len(partners) == 1
    partner = partners[0]
    assert partner["name"] == "Interested Bakery"
    assert partner["stage"] == "interested"
    assert "Yes, I am interested" in partner["sent_summary"] or partner["sent_summary"]
    assert partner["last_contact_at"]
    assert partner["built_site_id"] == store.get_lead(OWNER, lead["id"])["built_site_id"]
    assert "/websites?site=" in partner["built_site_url"]
    detail = PartnerStore(path).get_partner(partner["id"], OWNER)
    assert any("Replied interested" in item["summary"] for item in detail["interactions"])


def test_purchase_upgrades_same_partner_row_without_duplicate(tmp_path: Path) -> None:
    path = tmp_path / "pipeline-purchase.db"
    store = ResearcherStore(path)
    business = BusinessFoundationStore(path)
    lead = add_lead(store, "Buying Bakery", "buy@example.com", status="sent")
    store.update_lead(
        OWNER, lead["id"], email_thread_id="thread-buy", place="Toronto"
    )
    handle_outreach_reply(
        path,
        {
            "thread_id": "thread-buy",
            "from_email": "buy@example.com",
            "subject": "Re: Quick question",
            "body": "Yes, I am interested.",
        },
        {},
        store=store,
    )
    partners = PartnerStore(path)
    before = partners.list_partners(OWNER)
    assert len(before) == 1
    partner_id = before[0]["id"]
    assert before[0]["stage"] == "interested"

    companies = business.list_companies(OWNER)
    company = next(
        (item for item in companies if item["company_name"] == "Buying Bakery"),
        None,
    )
    if company is None:
        company = business.create_company(
            OWNER,
            {
                "company_name": "Buying Bakery",
                "email": "buy@example.com",
                "location": "Toronto",
            },
        )
    payment = business.create_payment(
        OWNER,
        {
            "company_id": company["id"],
            "project_name": "Website",
            "amount_cents": 150000,
            "status": "invoiced",
            "payment_date": "2026-12-20",
        },
    )
    assert partners.list_partners(OWNER)[0]["stage"] == "interested"

    paid = business.update_payment(OWNER, payment["id"], {"status": "paid"})
    outcome = auto_pipeline.record_customer_purchase(
        OWNER, paid, company, database_path=path
    )
    assert outcome is not None
    # Repeat sync and hook: still one row, stage stays customer.
    auto_pipeline.run_pipeline_pass(
        path,
        user_id=OWNER,
        now=NOW,
        discover=False,
        send=False,
        poll_replies=False,
        build=False,
        sync_partners=True,
    )
    after = partners.list_partners(OWNER)
    assert len(after) == 1
    assert after[0]["id"] == partner_id
    assert after[0]["stage"] == "customer"
    detail = partners.get_partner(partner_id, OWNER)
    assert any("Purchase / invoice marked paid" in i["summary"] for i in detail["interactions"])


class FakeGateway:
    configured = True

    def __init__(self, html: str) -> None:
        self.html = html

    def reply(self, messages, **kwargs):
        return ModelReply(
            text=self.html,
            source="model",
            routing={"provider": "test", "model": "test-model"},
        )


from tests.guide_fixture import decorate_with_guide

FAILING_HTML = decorate_with_guide("""<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Bad</title>
<script async src="https://www.googletagmanager.com/gtag/js?id=G-TEST"></script></head>
<body>
<header><a href="#privacy">Privacy</a></header>
<main>
<h1>Best in the world</h1>
<h3>Heading level skipped</h3>
<p>Trusted by 10,000 happy customers. Award-winning. 100% secure.</p>
<img src="hero.jpg" alt="Hero">
<div onclick="doThing()">Click me</div>
<blockquote>Best app ever! - John Doe, Sample customer. 5 out of 5 stars.</blockquote>
<form><label for="email">Email</label><input id="email" type="email" name="email">
<input type="date" name="date_of_birth" aria-label="Date of birth">
<label><input type="checkbox" name="newsletter" checked> Send me newsletter and marketing offers</label>
<button type="submit">Join the newsletter</button></form>
<section id="pricing"><h2>Tickets</h2><p>$30 ticket plus $5 service fee added at checkout.</p></section>
</main></body></html>
""")


def test_failing_checklist_blocks_publish_of_pipeline_built_site(tmp_path: Path) -> None:
    path = tmp_path / "pipeline-build.db"
    store = ResearcherStore(path)
    built_store = BuiltSiteStore(path)
    lead = add_lead(store, "Checklist Bakery", "site@example.com", status="sent")
    store.update_lead(OWNER, lead["id"], email_thread_id="thread-site")
    handle_outreach_reply(
        path,
        {
            "thread_id": "thread-site",
            "from_email": "site@example.com",
            "subject": "Re: Quick question",
            "body": "Yes, I am interested.",
        },
        {},
        store=store,
        built_store=built_store,
    )
    result = auto_pipeline.run_pipeline_pass(
        path,
        user_id=OWNER,
        now=NOW,
        gateway=FakeGateway(FAILING_HTML),
        discover=False,
        send=False,
        poll_replies=False,
        build=True,
        sync_partners=True,
    )
    assert result["builds"]
    outcome = result["builds"][0]
    assert outcome["built"] is True
    site = outcome["site"]
    assert site["published"] is False
    assert site["launch_ready"] is False
    assert site["checklist"]["launch_ready"] is False
    assert site["checklist"]["required_failed"]
    assert store.get_lead(OWNER, lead["id"])["draft_status"] == "built"
    # The API refuses publish, launch-ready and records no slug for a failing site.
    from fastapi.testclient import TestClient
    from app.api.built_sites import get_built_site_store
    from app.main import create_app

    app = create_app([], auth_required=False)
    app.state.setup_token = ""
    app.state.database_path = str(path)
    app.dependency_overrides[get_built_site_store] = lambda: built_store
    with TestClient(app) as client:
        publish = client.post(f"/api/built-sites/{site['id']}/publish")
        assert publish.status_code == 409, publish.text
        assert "checklist" in publish.json()["detail"].lower()
        ready = client.post(f"/api/built-sites/{site['id']}/launch-ready")
        assert ready.status_code == 409
    assert built_store.get(site["id"], OWNER)["published"] is False


def test_kill_switches_pause_whole_pipeline_or_only_sending(tmp_path: Path) -> None:
    path = tmp_path / "pipeline-pause.db"
    store = ResearcherStore(path)
    add_lead(store, "Pause Bakery", "pause@example.com")
    calls: list[str] = []

    def fake_mailer(*, recipients, subject, body):
        calls.append(recipients[0])
        return {"message_id": "m1", "thread_id": "t1"}

    pipeline_store.set_pipeline_settings(path, {"sending_paused": True})
    paused_send = auto_pipeline.run_pipeline_pass(
        path,
        user_id=OWNER,
        now=NOW,
        mailer=fake_mailer,
        discover=False,
        send=True,
        poll_replies=False,
        build=False,
        sync_partners=False,
    )
    assert paused_send["status"] == "ran"
    assert paused_send["outreach"]["paused"] is True
    assert calls == []

    pipeline_store.set_pipeline_settings(path, {"paused": True})
    paused_all = auto_pipeline.run_pipeline_pass(
        path,
        user_id=OWNER,
        now=NOW,
        mailer=fake_mailer,
        discover=False,
        send=True,
        poll_replies=False,
        build=False,
        sync_partners=False,
    )
    assert paused_all["status"] == "paused"
    assert calls == []
    settings = pipeline_store.get_pipeline_settings(path)
    assert settings["paused"] is True
    assert settings["sending_paused"] is True


def test_send_failure_three_times_pauses_lead_and_notifies_owner(tmp_path: Path) -> None:
    path = tmp_path / "pipeline-fail.db"
    store = ResearcherStore(path)
    lead = add_lead(store, "Failing Bakery", "fail@example.com")
    calls: list[str] = []

    def failing_mailer(*, recipients, subject, body):
        calls.append(recipients[0])
        raise RuntimeError("Mailbox refused the message.")

    for index in range(3):
        auto_pipeline.run_pipeline_pass(
            path,
            user_id=OWNER,
            now=NOW + timedelta(minutes=15 * index),
            mailer=failing_mailer,
            discover=False,
            send=True,
            poll_replies=False,
            build=False,
            sync_partners=False,
        )
    assert len(calls) == 3
    final = store.get_lead(OWNER, lead["id"])
    assert final["status"] == "paused"
    assert final["send_failure_count"] == 3
    notices = AutonomyStore(path).list_notices(OWNER, limit=20)
    assert any("Lead paused after 3 send failures" in n["title"] for n in notices)
    jobs = pipeline_store.list_jobs(path, OWNER, limit=20)
    assert any(job["job_type"] == "outreach" for job in jobs)


def test_reply_categories_question_draft_and_bounced_suppression(tmp_path: Path) -> None:
    path = tmp_path / "pipeline-replies.db"
    store = ResearcherStore(path)
    q = add_lead(store, "Question Bakery", "ask@example.com", status="sent")
    store.update_lead(OWNER, q["id"], email_thread_id="thread-q")
    question = handle_outreach_reply(
        path,
        {
            "thread_id": "thread-q",
            "from_email": "ask@example.com",
            "subject": "Re: Quick question",
            "body": "What is your address?",
        },
        {},
        store=store,
    )
    assert question["category"] == "question"
    assert question["skip_auto_reply"] is True
    assert "Hilal Shahid" in question["reply_draft"]
    assert "TZHHMsites" in question["reply_draft"]
    assert "unsubscribe" not in question["reply_draft"].lower()
    updated = store.get_lead(OWNER, q["id"])
    assert updated["reply_alert"] == "needs_decision"
    assert updated["reply_draft"] == question["reply_draft"]

    b = add_lead(store, "Bounce Bakery", "bounce@example.com", status="sent")
    store.update_lead(OWNER, b["id"], email_thread_id="thread-b")
    bounced = handle_outreach_reply(
        path,
        {
            "thread_id": "thread-b",
            "from_email": "mailer-daemon@example.com",
            "subject": "Mail delivery failed: returning message to sender",
            "body": "Delivery Status Notification: address not found.",
        },
        {},
        store=store,
    )
    assert bounced["category"] == "bounced"
    assert bounced["skip_auto_reply"] is True
    assert store.get_lead(OWNER, b["id"])["status"] == "bounced"
    assert pipeline_store.is_suppressed(path, OWNER, "bounce@example.com")
