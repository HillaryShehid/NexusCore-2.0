"""Call sheets: build from company records, missing fields, and do-not-call."""

from __future__ import annotations

from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.auth import get_user_store
from app.api.business import get_business_store
from app.db import LOCAL_USER_ID
from app.main import create_app
from app.services.auth_store import UserStore
from app.services.built_site_store import BuiltSiteStore
from app.services.business_foundation_store import BusinessFoundationStore
from app.services.call_sheets import (
    DoNotCallError,
    build_call_sheet,
    list_call_sheets,
    save_call_sheet_outcome,
)
from app.services.researcher_store import ResearcherStore

pytestmark = pytest.mark.anyio


def make_app(tmp_path: Path):
    app = create_app([], auth_required=False)
    app.state.setup_token = ""
    database = tmp_path / "call-sheets.db"
    app.state.database_path = str(database)
    store = BusinessFoundationStore(database)
    users = UserStore(database)
    app.dependency_overrides[get_business_store] = lambda: store
    app.dependency_overrides[get_user_store] = lambda: users
    return app, store, database


async def test_sheet_builds_from_company_records_and_redacts_secrets(tmp_path) -> None:
    app, store, database = make_app(tmp_path)
    company = store.create_company(
        LOCAL_USER_ID,
        {
            "company_name": "Willow & Stone Coffee",
            "location": "Portland, OR",
            "phone": "+1 503-555-0187",
            "source": "Researcher · OpenStreetMap",
            "status": "interested",
        },
    )
    quote = store.create_quote(
        LOCAL_USER_ID,
        {
            "name": "Hana Sato",
            "email": "hana@willowandstone.example",
            "business_name": "Willow & Stone Coffee",
            "need": "Online ordering for wholesale beans; card 4111 1111 1111 1111 on file.",
            "phone": "+1 503-555-0187",
            "source": "tzhhmsites quote form",
        },
    )
    store.accept_quote_price(LOCAL_USER_ID, quote["id"], amount_cents=60000, note="Deposit due")
    lead = ResearcherStore(database).create_lead(
        LOCAL_USER_ID,
        {
            "name": "Willow & Stone Coffee",
            "phone": "+1 503-555-0187",
            "owner_name": "Hana Sato",
            "website_status": "old",
        },
        company_id=company["id"],
        query="coffee shops in Portland",
        niche="coffee shops",
        place="Portland",
    )
    ResearcherStore(database).record_reply(
        LOCAL_USER_ID,
        lead["id"],
        body="Yes, we want online ordering before the spring roast.",
        classification="interested",
        alert="",
        status="interested",
        replied_at="2026-12-20T14:00:00+00:00",
    )
    built = BuiltSiteStore(database)
    site = built.create(
        prompt="A coffee site",
        title="Willow & Stone Coffee",
        html="<!DOCTYPE html><html><body>Coffee</body></html>",
        model="test-model",
        provider="test-provider",
        status="ready",
        source_quote_id=quote["id"],
    )
    built.publish(site["id"])
    built.record_publish(
        site["id"],
        LOCAL_USER_ID,
        provider="cloudflare_worker",
        worker_name="willow-stone-coffee",
        worker_url="https://willow-stone-coffee.hilalinventions.workers.dev",
        status="live",
        error=None,
    )
    store.create_call(
        LOCAL_USER_ID,
        {
            "company_id": company["id"],
            "caller_name": "Owner",
            "outcome": "follow_up",
            "called_at": "2026-12-19T10:00",
            "notes": "Call back before lunch. Key sk-abcdefghijklmnopqrstuvwx",
            "next_follow_up": "2026-12-23",
        },
    )

    sheet = build_call_sheet(database, LOCAL_USER_ID, company["id"])
    assert sheet["company_name"] == "Willow & Stone Coffee"
    assert sheet["contact_name"] == "Hana Sato"
    assert sheet["phone"] == "+1 503-555-0187"
    assert sheet["source"] == "Replied interested"
    assert sheet["site_built"] is True
    assert "Built and published" in sheet["site_status"]
    assert sheet["site_url"].startswith("https://")
    assert sheet["price_quoted"] == "Quoted $600 CAD"
    assert sheet["price_quoted_cents"] == 60000
    assert sheet["next_call_date"] == "2026-12-23"
    assert "2026-12-23" in sheet["next_step"]
    assert sheet["last_message"]
    assert len(sheet["last_message_day"]) == 10
    assert "2026-12-" in sheet["last_message_day"]
    assert 3 <= len(sheet["talking_points"]) <= 5
    points = " ".join(sheet["talking_points"])
    assert "online ordering" in points.lower()
    assert "You quoted $600 CAD. Confirm the deposit." in sheet["talking_points"]
    assert "4111" not in str(sheet)
    assert "sk-abcdef" not in str(sheet)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        listing = await client.get("/api/business/call-sheets")
        assert listing.status_code == 200, listing.text
        body = listing.json()
        assert [item["company_id"] for item in body["items"]] == [company["id"]]
        assert body["hidden"] == []
        one = await client.get(f"/api/business/call-sheets/{company['id']}")
        assert one.status_code == 200, one.text
        assert one.json()["talking_points"] == sheet["talking_points"]


async def test_missing_phone_asks_for_the_number_and_gives_3_to_5_points(
    tmp_path,
) -> None:
    _app, store, database = make_app(tmp_path)
    company = store.create_company(
        LOCAL_USER_ID,
        {"company_name": "Sparse Bakery"},
    )

    sheet = build_call_sheet(database, LOCAL_USER_ID, company["id"])
    assert sheet["phone"] == ""
    assert sheet["contact_name"] == ""
    assert sheet["source"] == "Source not recorded"
    assert sheet["site_built"] is False
    assert sheet["site_status"] == "Not built yet"
    assert sheet["price_quoted"] == "Not quoted yet"
    assert sheet["last_message"] == "No message yet"
    assert 3 <= len(sheet["talking_points"]) <= 5
    assert (
        "No phone on record. Ask for the number before you call."
        in sheet["talking_points"]
    )
    assert any("No source on record" in point for point in sheet["talking_points"])
    assert sheet["next_step"] == "First call. Ask what they need."


async def test_saving_outcomes_updates_company_and_list_order(tmp_path) -> None:
    app, store, database = make_app(tmp_path)
    waiting = store.create_company(
        LOCAL_USER_ID, {"company_name": "New Lead", "phone": "555-0101"}
    )
    baseline = store.create_company(
        LOCAL_USER_ID, {"company_name": "Old Customer", "status": "sold"}
    )
    replied = store.create_company(
        LOCAL_USER_ID, {"company_name": "Replied Co", "status": "interested", "phone": "555-0102"}
    )

    before = list_call_sheets(database, LOCAL_USER_ID)
    assert [item["company_name"] for item in before["items"]] == [
        "Replied Co",
        "New Lead",
        "Old Customer",
    ]

    result = save_call_sheet_outcome(
        database,
        LOCAL_USER_ID,
        waiting["id"],
        outcome="interested",
        note="Wants the 2 page build.",
        next_date="2027-01-05",
    )
    sheet = result["sheet"]
    assert result["do_not_call"] is False
    assert sheet["next_call_date"] == "2027-01-05"
    assert "2027-01-05" in sheet["next_step"]
    updated = store.get_company(LOCAL_USER_ID, waiting["id"])
    assert updated["status"] == "interested"
    assert updated["call_sheet_note"] == "Wants the 2 page build."
    assert store.list_calls(LOCAL_USER_ID, company_id=waiting["id"])[0]["notes"] == "Wants the 2 page build."

    after = list_call_sheets(database, LOCAL_USER_ID)
    assert [item["company_id"] for item in after["items"]][:2] == [
        waiting["id"],
        replied["id"],
    ]
    assert after["items"][-1]["company_id"] == baseline["id"]

    not_now = save_call_sheet_outcome(
        database,
        LOCAL_USER_ID,
        replied["id"],
        outcome="not_now",
        note="Try again after the holidays.",
        next_date="2027-01-10",
    )
    assert not_now["sheet"]["status"] == "lost"
    assert not_now["sheet"]["next_step"] == "Call back on 2027-01-10."

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(
            f"/api/business/call-sheets/{waiting['id']}/outcome",
            json={"outcome": "not_now", "note": "", "next_date": None},
        )
        assert response.status_code == 200, response.text
        assert response.json()["sheet"]["next_step"] == "They said not now. Try again later."


async def test_do_not_call_company_is_hidden_from_list_and_sheet(tmp_path) -> None:
    app, store, database = make_app(tmp_path)
    company = store.create_company(
        LOCAL_USER_ID, {"company_name": "No Calls Ltd", "phone": "555-0199"}
    )
    other = store.create_company(LOCAL_USER_ID, {"company_name": "Still Calling"})

    result = save_call_sheet_outcome(
        database,
        LOCAL_USER_ID,
        company["id"],
        outcome="do_not_call",
        note="Asked to stop calling.",
    )
    assert result["do_not_call"] is True
    assert result["sheet"] is None
    assert result["hidden_reason"] == "Asked to stop calling."
    stored = store.get_company(LOCAL_USER_ID, company["id"])
    assert stored["do_not_call"] == 1
    assert stored["status"] == "lost"
    assert stored["do_not_call_reason"] == "Asked to stop calling."

    listing = list_call_sheets(database, LOCAL_USER_ID)
    assert [item["company_id"] for item in listing["items"]] == [other["id"]]
    assert listing["hidden"] == [
        {
            "company_id": company["id"],
            "company_name": "No Calls Ltd",
            "reason": "Asked to stop calling.",
            "marked_at": listing["hidden"][0]["marked_at"],
        }
    ]
    assert listing["hidden"][0]["marked_at"]

    with pytest.raises(DoNotCallError):
        build_call_sheet(database, LOCAL_USER_ID, company["id"])

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        listing_api = await client.get("/api/business/call-sheets")
        assert listing_api.status_code == 200
        assert listing_api.json()["items"][0]["company_id"] == other["id"]
        assert listing_api.json()["hidden"][0]["reason"] == "Asked to stop calling."
        blocked = await client.get(f"/api/business/call-sheets/{company['id']}")
        assert blocked.status_code == 409
        assert "Do not call again" in blocked.json()["detail"]
        assert "Asked to stop calling." in blocked.json()["detail"]
        again = await client.post(
            f"/api/business/call-sheets/{company['id']}/outcome",
            json={"outcome": "interested", "note": "Call anyway"},
        )
        assert again.status_code == 409
        assert "Do not call again" in again.json()["detail"]
