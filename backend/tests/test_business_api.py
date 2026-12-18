"""Nexus Business API tests: real records, account scope, follow-ups, money."""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.api import business as business_api
from app.api.auth import get_user_store
from app.api.business import get_business_store
from app.db import initialize
from app.main import create_app
from app.services.auth_store import UserStore
from app.services.business_foundation_store import BusinessFoundationStore


def build_hosted(tmp_path: Path, name: str = "business.db"):
    app = create_app([], auth_required=True)
    app.state.setup_token = ""
    app.state.keys_dir = str(tmp_path / "keys")
    database = tmp_path / name
    app.state.database_path = str(database)
    users = UserStore(database)
    store = BusinessFoundationStore(database)
    app.dependency_overrides[get_user_store] = lambda: users
    app.dependency_overrides[get_business_store] = lambda: store
    return app, users, store, database


def client_for(app) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def signup(client: AsyncClient, email: str) -> None:
    response = await client.post(
        "/api/auth/signup",
        json={"email": email, "password": "a-good-password"},
    )
    assert response.status_code == 201, response.text


def previous_month(day: date) -> str:
    first = day.replace(day=1)
    return (first - timedelta(days=1)).strftime("%Y-%m")


@pytest.mark.anyio
async def test_business_foundation_owner_flow_is_scoped_and_totalled(tmp_path) -> None:
    app, _, _, _ = build_hosted(tmp_path)
    today = "2026-12-15"
    overdue_day = "2026-12-13"

    async with client_for(app) as owner, client_for(app) as jane, client_for(app) as anon:
        await signup(owner, "owner@example.com")
        await signup(jane, "jane@example.com")

        assert (await anon.get("/api/business/dashboard")).status_code == 401
        assert (await anon.post("/api/business/companies", json={"company_name": "X"})).status_code == 401

        # Empty state is honest: no seeded companies or fake revenue.
        empty = await owner.get(f"/api/business/dashboard?today={today}")
        assert empty.status_code == 200, empty.text
        assert empty.headers["cache-control"] == "no-store"
        empty_body = empty.json()
        assert empty_body["pipeline"]["total"] == 0
        assert empty_body["revenue"]["this_month_cents"] == 0
        assert empty_body["due_follow_ups"] == []
        assert (await owner.get("/api/business/companies")).json() == []

        # Team member.
        team_response = await owner.post(
            "/api/business/team",
            json={"name": "Sam Rivera", "email": "sam@example.com"},
        )
        assert team_response.status_code == 201, team_response.text
        sam = team_response.json()
        assert sam["open_follow_up_count"] == 0
        duplicate_team = await owner.post("/api/business/team", json={"name": "sam rivera"})
        assert duplicate_team.status_code == 409

        # Company record with every requested field plus room for research later.
        company_payload = {
            "company_name": "Northwind Bakery",
            "location": "Halifax, NS",
            "services": "Bread, pastries, custom cakes",
            "website_status": "old",
            "social_google": "https://maps.google.com/northwind",
            "social_instagram": "https://instagram.com/northwind",
            "social_facebook": "https://facebook.com/northwind",
            "phone": "+1 902 555 0100",
            "email": "hello@northwind.example",
            "source": "Walk-in",
            "status": "new",
            "notes": "Owner is Maya. Prefers a morning call.",
            "research_profile": {"summary": "Neighbourhood bakery", "review_count": 84},
        }
        created = await owner.post("/api/business/companies", json=company_payload)
        assert created.status_code == 201, created.text
        company = created.json()
        company_id = company["id"]
        assert company["company_name"] == "Northwind Bakery"
        assert company["location"] == "Halifax, NS"
        assert company["services"] == "Bread, pastries, custom cakes"
        assert company["website_status"] == "old"
        assert company["social_google"].endswith("northwind")
        assert company["phone"] == "+1 902 555 0100"
        assert company["email"] == "hello@northwind.example"
        assert company["source"] == "Walk-in"
        assert company["status"] == "new"
        assert company["notes"].startswith("Owner is Maya")
        assert company["research_profile"] == {"summary": "Neighbourhood bakery", "review_count": 84}
        assert company["created_at"]
        assert company["last_touched_at"]
        assert company["call_count"] == 0

        assert (await owner.post("/api/business/companies", json={"company_name": "northwind bakery"})).status_code == 409
        assert (
            await owner.post("/api/business/companies", json={"company_name": "Bad Site", "website_status": "broken"})
        ).status_code == 422
        assert (await owner.post("/api/business/companies", json={"company_name": "   "})).status_code == 422

        # Assign the company to Sam and update status/notes.
        patched = await owner.patch(
            f"/api/business/companies/{company_id}",
            json={"assigned_to": sam["id"], "website_status": "needs_work", "notes": "Call before noon."},
        )
        assert patched.status_code == 200, patched.text
        assert patched.json()["assigned_to"] == sam["id"]
        assert patched.json()["assigned_to_name"] == "Sam Rivera"
        assert patched.json()["website_status"] == "needs_work"

        # Two more companies: one will get a due-today call, one stays a new lead with no call.
        second = await owner.post(
            "/api/business/companies",
            json={"company_name": "Harbour Dental", "location": "Dartmouth, NS", "source": "Referral"},
        )
        second_id = second.json()["id"]
        fresh = await owner.post(
            "/api/business/companies",
            json={"company_name": "Fresh Lead Co", "location": "Moncton, NB", "status": "new"},
        )
        fresh_id = fresh.json()["id"]

        # Countdown: calls need company, caller, time, outcome, notes, follow-up, checklist.
        first_call = await owner.post(
            "/api/business/calls",
            json={
                "company_id": company_id,
                "caller_id": sam["id"],
                "called_at": "2026-12-12T09:30",
                "outcome": "interested",
                "notes": "Maya wants a site refresh before spring.",
                "next_follow_up": overdue_day,
                "checklist": {
                    "contacted": True,
                    "decision_maker_reached": True,
                    "interested": True,
                    "price_discussed": False,
                    "follow_up_required": True,
                    "sold": False,
                },
            },
        )
        assert first_call.status_code == 201, first_call.text
        call = first_call.json()
        assert call["company_name"] == "Northwind Bakery"
        assert call["caller_id"] == sam["id"]
        assert call["caller_name"] == "Sam Rivera"
        assert call["called_at"] == "2026-12-12T09:30"
        assert call["outcome"] == "interested"
        assert call["checklist"] == {
            "contacted": True,
            "decision_maker_reached": True,
            "interested": True,
            "price_discussed": False,
            "follow_up_required": True,
            "sold": False,
        }

        second_call = await owner.post(
            "/api/business/calls",
            json={
                "company_id": second_id,
                "caller_id": sam["id"],
                "called_at": "2026-12-14T14:00",
                "outcome": "follow_up",
                "notes": "Front desk asked for a callback today.",
                "next_follow_up": today,
                "checklist": {
                    "contacted": True,
                    "decision_maker_reached": False,
                    "interested": False,
                    "price_discussed": False,
                    "follow_up_required": True,
                    "sold": False,
                },
            },
        )
        assert second_call.status_code == 201, second_call.text
        assert second_call.json()["caller_name"] == "Sam Rivera"

        # Pipeline moved by calls; the call also stores the outcome on the company.
        northwind_after = (await owner.get(f"/api/business/companies/{company_id}")).json()
        assert northwind_after["status"] == "interested"
        assert northwind_after["call_count"] == 1
        assert northwind_after["last_called_at"] == "2026-12-12T09:30"
        assert northwind_after["next_follow_up"] == overdue_day
        assert northwind_after["follow_up_overdue"] is True
        assert (await owner.get(f"/api/business/companies/{second_id}")).json()["status"] == "interested"

        # Follow-ups due today or overdue, newest call per company only.
        dashboard = (await owner.get(f"/api/business/dashboard?today={today}")).json()
        due = dashboard["due_follow_ups"]
        assert [item["company_id"] for item in due] == [company_id, second_id]
        assert due[0]["overdue"] is True
        assert due[0]["days_overdue"] == 2
        assert due[0]["caller_name"] == "Sam Rivera"
        assert due[0]["company_name"] == "Northwind Bakery"
        assert due[1]["overdue"] is False
        assert due[1]["days_overdue"] == 0
        assert dashboard["overdue_follow_up_count"] == 1

        # Open follow-ups for team member, and only new leads without a call.
        team = (await owner.get(f"/api/business/team?today={today}")).json()
        assert team[0]["open_follow_up_count"] == 2
        assert {item["company_name"] for item in team[0]["open_follow_ups"]} == {
            "Northwind Bakery",
            "Harbour Dental",
        }
        assert [lead["company_name"] for lead in dashboard["new_leads_no_call"]] == ["Fresh Lead Co"]
        assert dashboard["new_leads_no_call"][0]["id"] == fresh_id
        assert dashboard["pipeline"] == {
            "new": 1,
            "interested": 2,
            "call_booked": 0,
            "sold": 0,
            "lost": 0,
            "total": 3,
        }

        # Follow-up list route, both scopes.
        open_follow_ups = (await owner.get(f"/api/business/follow-ups?today={today}")).json()
        assert len(open_follow_ups) == 2
        due_only = (await owner.get(f"/api/business/follow-ups?today={today}&scope=due")).json()
        assert [item["company_id"] for item in due_only] == [company_id, second_id]

        # Money: expected/invoiced/paid, with this month, last month, and unpaid totals.
        this_month = today[:7]
        last_month = previous_month(date(2026, 12, 15))
        payments = [
            {"company_id": company_id, "project_name": "Site refresh", "amount_cents": 200000, "status": "paid", "payment_date": "2026-12-08", "note": "Final invoice paid"},
            {"company_id": company_id, "project_name": "Care plan", "amount_cents": 50000, "status": "paid", "payment_date": "2026-11-15", "note": "Monthly"},
            {"company_id": company_id, "project_name": "Brand photos", "amount_cents": 100000, "status": "paid", "payment_date": "2026-10-10", "note": "Old month, not counted"},
            {"company_id": second_id, "project_name": "Booking page", "amount_cents": 120000, "status": "expected", "payment_date": "2026-12-05", "note": "Waiting on deposit"},
            {"company_id": second_id, "project_name": "Booking page phase 2", "amount_cents": 50000, "status": "invoiced", "payment_date": "2026-11-20", "note": "Invoice sent"},
        ]
        payment_rows = []
        for payload in payments:
            response = await owner.post("/api/business/payments", json=payload)
            assert response.status_code == 201, response.text
            payment_rows.append(response.json())
        assert payment_rows[0]["company_name"] == "Northwind Bakery"
        assert payment_rows[0]["amount_cents"] == 200000
        assert payment_rows[0]["project_name"] == "Site refresh"

        assert (
            await owner.post(
                "/api/business/payments",
                json={"company_id": company_id, "project_name": "", "amount_cents": 100, "payment_date": today},
            )
        ).status_code == 422
        assert (
            await owner.post(
                "/api/business/payments",
                json={"company_id": company_id, "project_name": "Bad", "amount_cents": -1, "payment_date": today},
            )
        ).status_code == 422
        assert (
            await owner.post(
                "/api/business/payments",
                json={"company_id": company_id, "project_name": "Bad date", "amount_cents": 100, "payment_date": "12/15/2026"},
            )
        ).status_code == 422

        revenue = (await owner.get(f"/api/business/revenue?month={this_month}")).json()
        assert revenue == {
            "month": this_month,
            "last_month": last_month,
            "this_month_cents": 200000,
            "last_month_cents": 50000,
            "unpaid_cents": 170000,
            "expected_cents": 120000,
            "invoiced_cents": 50000,
        }

        # Marking an expected payment paid moves it into revenue and out of unpaid.
        expected_payment_id = payment_rows[3]["id"]
        marked_paid = await owner.patch(
            f"/api/business/payments/{expected_payment_id}",
            json={"status": "paid", "payment_date": "2026-12-12", "note": "Deposit received"},
        )
        assert marked_paid.status_code == 200, marked_paid.text
        assert marked_paid.json()["status"] == "paid"
        assert marked_paid.json()["note"] == "Deposit received"

        revenue_after = (await owner.get(f"/api/business/revenue?month={this_month}")).json()
        assert revenue_after["this_month_cents"] == 320000
        assert revenue_after["unpaid_cents"] == 50000

        dashboard_money = (await owner.get(f"/api/business/dashboard?today={today}")).json()
        assert dashboard_money["revenue"]["this_month_cents"] == 320000
        assert dashboard_money["revenue"]["last_month_cents"] == 50000
        assert dashboard_money["revenue"]["unpaid_cents"] == 50000
        assert [item["project_name"] for item in dashboard_money["unpaid_payments"]] == ["Booking page phase 2"]

        # Calls advance to sold and clear follow-ups.
        sold_call = await owner.post(
            "/api/business/calls",
            json={
                "company_id": second_id,
                "caller_id": sam["id"],
                "called_at": "2026-12-15T10:00",
                "outcome": "sold",
                "notes": "Signed for booking page.",
                "next_follow_up": "2026-12-20",
                "checklist": {"sold": True},
            },
        )
        assert sold_call.status_code == 201, sold_call.text
        assert sold_call.json()["next_follow_up"] is None
        assert sold_call.json()["checklist"]["sold"] is True
        second_after_sale = (await owner.get(f"/api/business/companies/{second_id}")).json()
        assert second_after_sale["status"] == "sold"
        after_sale_due = (await owner.get(f"/api/business/dashboard?today={today}")).json()["due_follow_ups"]
        assert [item["company_id"] for item in after_sale_due] == [company_id]

        # Account isolation: another signed-in account sees nothing and cannot change owner rows.
        assert (await jane.get("/api/business/companies")).json() == []
        assert (await jane.get("/api/business/calls")).json() == []
        assert (await jane.get("/api/business/payments")).json() == []
        jane_dashboard = (await jane.get(f"/api/business/dashboard?today={today}")).json()
        assert jane_dashboard["pipeline"]["total"] == 0
        assert jane_dashboard["revenue"]["this_month_cents"] == 0
        assert (await jane.get(f"/api/business/companies/{company_id}")).status_code == 404
        assert (await jane.patch(f"/api/business/companies/{company_id}", json={"notes": "hack"})).status_code == 404
        assert (await jane.post("/api/business/calls", json={"company_id": company_id, "outcome": "no_answer"})).status_code == 404
        assert (await jane.post("/api/business/payments", json={"company_id": company_id, "project_name": "X", "amount_cents": 1, "payment_date": today})).status_code == 404
        assert (await jane.delete(f"/api/business/companies/{company_id}")).status_code == 404
        assert (await owner.get(f"/api/business/companies/{company_id}")).json()["notes"] == "Call before noon."

        # Deleting a call removes its follow-up; deleting a member clears assignments.
        assert (await owner.delete(f"/api/business/calls/{call['id']}")).status_code == 204
        assert (await owner.get(f"/api/business/follow-ups?today={today}")).json() == []
        member_delete = await owner.delete(f"/api/business/team/{sam['id']}")
        assert member_delete.status_code == 204
        assert (await owner.get(f"/api/business/companies/{company_id}")).json()["assigned_to"] is None
        assert (await owner.get(f"/api/business/team?today={today}")).json() == []

        # Payments update and delete.
        reverted = await owner.patch(f"/api/business/payments/{expected_payment_id}", json={"status": "expected"})
        assert reverted.status_code == 200
        assert (await owner.delete(f"/api/business/payments/{expected_payment_id}")).status_code == 204
        assert (await owner.delete(f"/api/business/payments/{expected_payment_id}")).status_code == 404

        # Deleting a company removes its calls and payments, leaving other companies intact.
        assert (await owner.delete(f"/api/business/companies/{company_id}")).status_code == 204
        assert (await owner.get(f"/api/business/companies/{company_id}")).status_code == 404
        remaining_payments = (await owner.get("/api/business/payments")).json()
        assert all(item["company_id"] != company_id for item in remaining_payments)
        assert (await owner.get(f"/api/business/companies/{fresh_id}")).status_code == 200


def test_follow_up_uses_latest_call_and_ignores_closed_companies(tmp_path) -> None:
    store = BusinessFoundationStore(tmp_path / "followups.db")
    owner = "owner-1"
    company = store.create_company(owner, {"company_name": "Lakeview Spa"})
    other = store.create_company(owner, {"company_name": "Pine Studio"})
    lost = store.create_company(owner, {"company_name": "Closed Doors"})

    first = store.create_call(
        owner,
        {
            "company_id": company["id"],
            "outcome": "follow_up",
            "called_at": "2026-12-01T09:00",
            "next_follow_up": "2026-12-02",
            "checklist": {"follow_up_required": True},
        },
    )
    assert len(store.list_follow_ups(owner, "2026-12-15")) == 1
    assert store.list_follow_ups(owner, "2026-12-15")[0]["overdue"] is True

    # A newer call without a follow-up date closes the old reminder.
    store.create_call(
        owner,
        {
            "company_id": company["id"],
            "outcome": "decision_maker_reached",
            "called_at": "2026-12-10T09:00",
        },
    )
    assert store.list_follow_ups(owner, "2026-12-15") == []
    assert store.get_call(owner, first["id"])["called_at"] == "2026-12-01T09:00"

    # A call for a lost company does not create an open follow-up.
    store.create_call(
        owner,
        {
            "company_id": lost["id"],
            "outcome": "not_interested",
            "called_at": "2026-12-10T10:00",
            "next_follow_up": "2026-12-11",
        },
    )
    assert store.get_company(owner, lost["id"])["status"] == "lost"
    assert store.list_follow_ups(owner, "2026-12-15") == []

    # A sold company stays sold even if a later call says not interested.
    store.create_call(
        owner,
        {"company_id": other["id"], "outcome": "sold", "called_at": "2026-12-10T11:00"},
    )
    store.create_call(
        owner,
        {"company_id": other["id"], "outcome": "not_interested", "called_at": "2026-12-11T11:00"},
    )
    assert store.get_company(owner, other["id"])["status"] == "sold"

    # The follow-up belongs to the person who made the call, not the company owner.
    member = store.create_team_member(owner, name="Avery", email="avery@example.com")
    second = store.create_company(owner, {"company_name": "Cedar Cafe", "assigned_to": member["id"]})
    outside = store.create_call(
        owner,
        {"company_id": second["id"], "caller_name": "Outside caller", "outcome": "follow_up", "called_at": "2026-12-14T08:00", "next_follow_up": "2026-12-15"},
    )
    assert outside["checklist"]["contacted"] is True
    assert outside["checklist"]["follow_up_required"] is True
    follow_ups = store.list_follow_ups(owner, "2026-12-15")
    assert follow_ups[0]["caller_id"] is None
    assert follow_ups[0]["caller_name"] == "Outside caller"
    assert follow_ups[0]["last_caller_name"] == "Outside caller"
    avery = store.list_team(owner, "2026-12-15")[0]
    assert avery["open_follow_up_count"] == 0
    assert avery["open_follow_ups"] == []

    # The person who made the call sees the follow-up on their own list.
    store.create_call(
        owner,
        {"company_id": second["id"], "caller_id": member["id"], "outcome": "follow_up", "called_at": "2026-12-15T08:00", "next_follow_up": "2026-12-16"},
    )
    avery = store.list_team(owner, "2026-12-15")[0]
    assert avery["open_follow_ups"][0]["company_name"] == "Cedar Cafe"


def test_business_tables_migrate_safely_and_survive_restart(tmp_path) -> None:
    database = tmp_path / "legacy.db"
    # Simulate an older database with legacy tables and real rows already present.
    connection = sqlite3.connect(database)
    connection.executescript(
        """
        CREATE TABLE businesses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            website TEXT,
            notes TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE calls (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            business_id INTEGER,
            outcome TEXT NOT NULL DEFAULT ''
        );
        INSERT INTO businesses (name, website) VALUES ('Legacy Row', 'https://legacy.example');
        INSERT INTO calls (business_id, outcome) VALUES (1, 'old outcome');
        """
    )
    connection.commit()
    connection.close()

    initialize(database)
    initialize(database)  # safe when run again on boot

    connection = sqlite3.connect(database)
    tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert {
        "businesses",
        "calls",
        "business_companies",
        "business_team",
        "business_calls",
        "business_payments",
    } <= tables
    legacy = connection.execute("SELECT name, website FROM businesses WHERE id = 1").fetchone()
    assert legacy == ("Legacy Row", "https://legacy.example")
    legacy_call = connection.execute("SELECT outcome FROM calls WHERE id = 1").fetchone()
    assert legacy_call == ("old outcome",)
    connection.close()

    owner = "restart-owner"
    first = BusinessFoundationStore(database)
    member = first.create_team_member(owner, name="Jordan", email="jordan@example.com")
    company = first.create_company(
        owner,
        {
            "company_name": "Restart Roofing",
            "location": "Fredericton, NB",
            "website_status": "none",
            "assigned_to": member["id"],
            "research_profile": {"stage": "notes only"},
        },
    )
    first.create_call(
        owner,
        {
            "company_id": company["id"],
            "caller_id": member["id"],
            "called_at": "2026-12-14T15:00",
            "outcome": "follow_up",
            "next_follow_up": "2026-12-16",
            "checklist": {"contacted": True, "follow_up_required": True},
        },
    )
    first.create_payment(
        owner,
        {
            "company_id": company["id"],
            "project_name": "Roof inspection landing page",
            "amount_cents": 85000,
            "status": "invoiced",
            "payment_date": "2026-12-14",
            "note": "Net 14",
        },
    )

    # Fresh store instance simulates a backend restart.
    restarted = BusinessFoundationStore(database)
    restored = restarted.get_company(owner, company["id"], today="2026-12-15")
    assert restored["company_name"] == "Restart Roofing"
    assert restored["assigned_to_name"] == "Jordan"
    assert restored["research_profile"] == {"stage": "notes only"}
    assert restored["next_follow_up"] == "2026-12-16"
    assert restarted.list_follow_ups(owner, "2026-12-15")[0]["caller_name"] == "Jordan"
    assert restarted.list_team(owner, "2026-12-15")[0]["open_follow_up_count"] == 1
    assert restarted.revenue_summary(owner, "2026-12")["unpaid_cents"] == 85000
    assert restarted.list_calls(owner)[0]["checklist"]["contacted"] is True


def test_business_store_rejects_bad_input_and_isolates_accounts(tmp_path) -> None:
    store = BusinessFoundationStore(tmp_path / "bad.db")
    company = store.create_company("alice", {"company_name": "Alice's Bakery"})
    assert store.get_company("alice", company["id"])["company_name"] == "Alice's Bakery"
    assert store.list_companies("bob") == []
    with pytest.raises(LookupError):
        store.get_company("bob", company["id"])
    with pytest.raises(ValueError):
        store.create_company("alice", {"company_name": ""})
    with pytest.raises(ValueError):
        store.create_company("alice", {"company_name": "Bad", "assigned_to": "missing"})
    with pytest.raises(ValueError):
        store.create_call("alice", {"company_id": company["id"], "outcome": "maybe"})
    with pytest.raises(ValueError):
        store.create_call("alice", {"company_id": company["id"], "outcome": "no_answer", "next_follow_up": "tomorrow"})
    with pytest.raises(ValueError, match="next follow-up date"):
        store.create_call("alice", {"company_id": company["id"], "outcome": "follow_up"})
    with pytest.raises(ValueError, match="next follow-up date"):
        store.create_call(
            "alice",
            {"company_id": company["id"], "outcome": "no_answer", "checklist": {"follow_up_required": True}},
        )
    with pytest.raises(ValueError):
        store.create_team_member("alice", name="Bad Email", email="not-an-email")
    with pytest.raises(ValueError):
        store.revenue_summary("alice", "2026-13")
    with pytest.raises(LookupError):
        store.delete_payment("bob", "missing")


@pytest.mark.anyio
async def test_follow_up_date_rules_and_outcome_checklist_defaults(tmp_path) -> None:
    app, _, _, _ = build_hosted(tmp_path, "rules.db")
    today = "2026-12-20"
    async with client_for(app) as owner:
        await signup(owner, "rules@example.com")
        company = (
            await owner.post("/api/business/companies", json={"company_name": "Cedar Cafe"})
        ).json()

        # A follow-up outcome, or a checked follow-up box, needs a date.
        missing = await owner.post(
            "/api/business/calls",
            json={
                "company_id": company["id"],
                "outcome": "follow_up",
                "called_at": "2026-12-18T09:00",
            },
        )
        assert missing.status_code == 422
        assert "next follow-up date" in missing.json()["detail"]
        checked_missing = await owner.post(
            "/api/business/calls",
            json={
                "company_id": company["id"],
                "outcome": "no_answer",
                "called_at": "2026-12-18T09:10",
                "checklist": {"follow_up_required": True},
            },
        )
        assert checked_missing.status_code == 422

        # Without a checklist, the outcome fills sensible boxes.
        defaulted = await owner.post(
            "/api/business/calls",
            json={
                "company_id": company["id"],
                "outcome": "decision_maker_reached",
                "called_at": "2026-12-18T09:20",
            },
        )
        assert defaulted.status_code == 201, defaulted.text
        checklist = defaulted.json()["checklist"]
        assert checklist["contacted"] is True
        assert checklist["decision_maker_reached"] is True
        assert checklist["follow_up_required"] is False

        follow = await owner.post(
            "/api/business/calls",
            json={
                "company_id": company["id"],
                "outcome": "follow_up",
                "called_at": "2026-12-19T09:00",
                "next_follow_up": today,
            },
        )
        assert follow.status_code == 201, follow.text
        assert follow.json()["checklist"]["contacted"] is True
        assert follow.json()["checklist"]["follow_up_required"] is True
        due = (await owner.get(f"/api/business/dashboard?today={today}")).json()["due_follow_ups"]
        assert [item["company_name"] for item in due] == ["Cedar Cafe"]

        # A sold call closes the follow-up and needs no date.
        sold = await owner.post(
            "/api/business/calls",
            json={
                "company_id": company["id"],
                "outcome": "sold",
                "called_at": "2026-12-20T09:00",
            },
        )
        assert sold.status_code == 201, sold.text
        assert sold.json()["next_follow_up"] is None
        assert sold.json()["checklist"]["sold"] is True
        assert (await owner.get(f"/api/business/dashboard?today={today}")).json()["due_follow_ups"] == []


@pytest.mark.anyio
async def test_quote_retry_restarts_only_unfinished_steps(tmp_path, monkeypatch) -> None:
    app, _, store, _ = build_hosted(tmp_path)
    started: list[tuple[str, str]] = []
    monkeypatch.setattr(
        business_api,
        "start_quote_processing",
        lambda quote_id, user_id, **kwargs: started.append((quote_id, user_id)),
    )

    async with client_for(app) as owner:
        await signup(owner, "owner@example.com")
        quote = store.create_quote(
            "local-owner",
            {
                "name": "Hana Sato",
                "email": "hana@example.com",
                "business_name": "Willow & Stone Coffee",
                "need": "A wholesale ordering page.",
            },
        )
        store.update_quote_notification(
            "local-owner", quote["id"], status="sent", message_id="msg-1"
        )
        store.update_quote_reply(
            "local-owner", quote["id"], status="sent", body="Hi Hana", message_id="msg-2"
        )
        store.update_quote_draft(
            "local-owner", quote["id"], status="started", built_site_id="site-1"
        )

        done = await owner.post(f"/api/business/quotes/{quote['id']}/retry")
        assert done.status_code == 200, done.text
        assert started == []

        store.update_quote_reply(
            "local-owner", quote["id"], status="failed", error="Mailbox unavailable"
        )
        retry = await owner.post(f"/api/business/quotes/{quote['id']}/retry")
        assert retry.status_code == 200, retry.text
        assert started == [(quote["id"], "local-owner")]


@pytest.mark.anyio
async def test_quote_price_suggestion_accept_and_edit_saves_quote_and_company(tmp_path) -> None:
    app, _, store, _ = build_hosted(tmp_path)
    async with client_for(app) as owner, client_for(app) as other:
        await signup(owner, "owner@example.com")
        await signup(other, "other@example.com")
        quote = store.create_quote(
            "local-owner",
            {
                "name": "Hana Sato",
                "email": "hana@example.com",
                "business_name": "Willow & Stone Coffee",
                "need": "A 4-page website with online ordering and a contact form.",
                "source": "Email",
            },
        )
        store.update_quote_price_suggestion(
            "local-owner",
            quote["id"],
            status="ready",
            recommended_cents=340000,
            low_cents=280000,
            high_cents=420000,
            reasons=["Online ordering adds product and checkout work.", "Four pages need real copy."],
            confidence="medium",
            confidence_note="Confirm the number of products.",
            scope={"kind": "site", "pages": 4, "vague": False},
        )
        fetched = await owner.get(f"/api/business/quotes/{quote['id']}")
        assert fetched.status_code == 200, fetched.text
        body = fetched.json()
        assert body["price_status"] == "ready"
        assert body["price_recommended_cents"] == 340000
        assert body["price_low_cents"] == 280000
        assert body["price_high_cents"] == 420000
        assert len(body["price_reasons"]) == 2
        assert body["price_confidence"] == "medium"
        assert body["price_confidence_note"] == "Confirm the number of products."
        assert body["source"] == "Email"

        # Only the owner can accept or edit the price.
        denied = await other.patch(
            f"/api/business/quotes/{quote['id']}/price",
            json={"amount_cents": 100, "note": "no"},
        )
        assert denied.status_code == 404

        accepted = await owner.patch(
            f"/api/business/quotes/{quote['id']}/price",
            json={"amount_cents": 350000, "note": "Includes online ordering."},
        )
        assert accepted.status_code == 200, accepted.text
        saved = accepted.json()
        assert saved["price_recommended_cents"] == 340000
        assert saved["accepted_price_cents"] == 350000
        assert saved["accepted_price_note"] == "Includes online ordering."
        assert saved["accepted_price_at"]
        assert any(item["action"] == "Accepted quote price" for item in saved["activity"])

        company = await owner.get(f"/api/business/companies/{quote['company_id']}")
        assert company.status_code == 200
        assert company.json()["accepted_price_cents"] == 350000
        assert company.json()["accepted_price_note"] == "Includes online ordering."

        edited = await owner.patch(
            f"/api/business/quotes/{quote['id']}/price",
            json={"amount_cents": 325000, "note": "Owner edited the scope."},
        )
        assert edited.status_code == 200, edited.text
        assert edited.json()["accepted_price_cents"] == 325000
        company = await owner.get(f"/api/business/companies/{quote['company_id']}")
        assert company.json()["accepted_price_cents"] == 325000
        assert company.json()["accepted_price_note"] == "Owner edited the scope."
