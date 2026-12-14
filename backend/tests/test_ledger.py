"""Business ledger and payments: real rows, real totals, strict account scope."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.auth import get_user_store
from app.api.ledger import get_ledger_store
from app.main import create_app
from app.services.auth_store import UserStore
from app.services.ledger_store import LedgerStore


def build_hosted(tmp_path: Path):
    app = create_app([], auth_required=True)
    app.state.setup_token = ""
    app.state.keys_dir = str(tmp_path / "keys")
    database = tmp_path / "ledger.db"
    app.state.database_path = str(database)
    users = UserStore(database)
    ledger = LedgerStore(database)
    app.dependency_overrides[get_user_store] = lambda: users
    app.dependency_overrides[get_ledger_store] = lambda: ledger
    return app, users, ledger, database


def client_for(app) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def signup(client: AsyncClient, email: str) -> dict:
    response = await client.post(
        "/api/auth/signup",
        json={"email": email, "password": "a-good-password"},
    )
    assert response.status_code == 201, response.text
    return response.json()


def previous_month(day: date) -> str:
    first = day.replace(day=1)
    return (first - timedelta(days=1)).strftime("%Y-%m")


@pytest.mark.anyio
async def test_ledger_routes_are_scoped_and_summed_from_rows(tmp_path) -> None:
    app, _, _, _ = build_hosted(tmp_path)
    today = date.today().isoformat()
    last_month = previous_month(date.today())

    async with client_for(app) as owner, client_for(app) as jane, client_for(app) as anon:
        await signup(owner, "owner@example.com")
        await signup(jane, "jane@example.com")

        assert (await anon.get("/api/business/entries")).status_code == 401

        revenue = await owner.post(
            "/api/business/entries",
            json={
                "entry_date": today,
                "label": "Website deposit",
                "amount_cents": 150000,
                "kind": "revenue",
                "note": "First half",
            },
        )
        assert revenue.status_code == 201, revenue.text
        revenue_row = revenue.json()
        assert revenue_row["kind"] == "revenue"
        assert revenue_row["amount_cents"] == 150000

        cost = await owner.post(
            "/api/business/entries",
            json={
                "entry_date": today,
                "label": "Hosting",
                "amount_cents": 2000,
                "kind": "cost",
            },
        )
        assert cost.status_code == 201, cost.text
        old = await owner.post(
            "/api/business/entries",
            json={
                "entry_date": f"{last_month}-10",
                "label": "Last month invoice",
                "amount_cents": 50000,
                "kind": "revenue",
            },
        )
        assert old.status_code == 201, old.text

        listed = await owner.get("/api/business/entries")
        assert listed.status_code == 200
        assert len(listed.json()) == 3
        assert listed.headers["cache-control"] == "no-store"

        summary = await owner.get("/api/business/summary")
        assert summary.status_code == 200, summary.text
        body = summary.json()
        assert body["current_month"] == today[:7]
        assert body["current"]["revenue_cents"] == 150000
        assert body["current"]["cost_cents"] == 2000
        assert body["current"]["net_cents"] == 148000
        assert len(body["months"]) == 4
        assert body["months"][0]["month"] == today[:7]
        assert body["months"][1]["revenue_cents"] == 50000

        # A second account cannot see, change or delete the first account's rows.
        assert (await jane.get("/api/business/entries")).json() == []
        jane_summary = (await jane.get("/api/business/summary")).json()
        assert jane_summary["current"]["entry_count"] == 0
        assert (
            await jane.patch(
                f"/api/business/entries/{revenue_row['id']}",
                json={"label": "Stolen"},
            )
        ).status_code == 404
        assert (
            await jane.delete(f"/api/business/entries/{revenue_row['id']}")
        ).status_code == 404

        updated = await owner.patch(
            f"/api/business/entries/{revenue_row['id']}",
            json={"label": "Website deposit paid", "note": ""},
        )
        assert updated.status_code == 200, updated.text
        assert updated.json()["label"] == "Website deposit paid"
        assert updated.json()["note"] is None

        deleted = await owner.delete(f"/api/business/entries/{cost.json()['id']}")
        assert deleted.status_code == 204
        assert len((await owner.get("/api/business/entries")).json()) == 2

        # A new store reads the same database: this is persistence, not memory.
        owner_id = (await owner.get("/api/auth/me")).json()["id"]
        assert len(LedgerStore(app.state.database_path).list_entries(owner_id)) == 2


@pytest.mark.anyio
async def test_payment_routes_are_scoped_and_totalled_per_currency(tmp_path) -> None:
    app, _, _, _ = build_hosted(tmp_path)
    today = date.today().isoformat()

    async with client_for(app) as owner, client_for(app) as jane:
        await signup(owner, "owner@example.com")
        await signup(jane, "jane@example.com")

        incoming = await owner.post(
            "/api/payments",
            json={
                "entry_date": today,
                "counterparty": "Maple Roofing",
                "direction": "in",
                "amount_cents": 90000,
                "currency": "usd",
                "status": "paid",
            },
        )
        assert incoming.status_code == 201, incoming.text
        payment = incoming.json()
        assert payment["currency"] == "USD"

        outgoing = await owner.post(
            "/api/payments",
            json={
                "entry_date": today,
                "counterparty": "Font licence",
                "direction": "out",
                "amount_cents": 12000,
                "currency": "USD",
                "status": "pending",
            },
        )
        assert outgoing.status_code == 201, outgoing.text

        totals = (await owner.get("/api/payments/summary")).json()
        assert totals["current_month"] == today[:7]
        assert totals["totals"] == [
            {
                "currency": "USD",
                "in_cents": 90000,
                "out_cents": 0,
                "net_cents": 90000,
                "count": 1,
            }
        ]
        assert len((await owner.get("/api/payments")).json()) == 2

        assert (await jane.get("/api/payments")).json() == []
        assert (await jane.get("/api/payments/summary")).json()["totals"] == []
        assert (
            await jane.patch(
                f"/api/payments/{payment['id']}", json={"status": "paid"}
            )
        ).status_code == 404
        assert (await jane.delete(f"/api/payments/{payment['id']}")).status_code == 404

        changed = await owner.patch(
            f"/api/payments/{payment['id']}",
            json={"status": "failed", "counterparty": "Maple Roofing Inc."},
        )
        assert changed.status_code == 200, changed.text
        assert changed.json()["status"] == "failed"
        assert (await owner.get("/api/payments/summary")).json()["totals"] == []

        assert (await owner.delete(f"/api/payments/{payment['id']}")).status_code == 204
        assert len((await owner.get("/api/payments")).json()) == 1


@pytest.mark.anyio
async def test_bad_ledger_and_payment_input_is_refused(tmp_path) -> None:
    app, _, _, _ = build_hosted(tmp_path)

    async with client_for(app) as owner:
        await signup(owner, "owner@example.com")

        bad_date = await owner.post(
            "/api/business/entries",
            json={
                "entry_date": "14/12/2026",
                "label": "Bad date",
                "amount_cents": 100,
                "kind": "revenue",
            },
        )
        assert bad_date.status_code == 422

        negative = await owner.post(
            "/api/business/entries",
            json={
                "entry_date": "2026-12-14",
                "label": "Negative",
                "amount_cents": -1,
                "kind": "revenue",
            },
        )
        assert negative.status_code == 422

        bad_kind = await owner.post(
            "/api/business/entries",
            json={
                "entry_date": "2026-12-14",
                "label": "Kind",
                "amount_cents": 100,
                "kind": "maybe",
            },
        )
        assert bad_kind.status_code == 422

        bad_currency = await owner.post(
            "/api/payments",
            json={
                "entry_date": "2026-12-14",
                "counterparty": "Client",
                "direction": "in",
                "amount_cents": 100,
                "currency": "US",
                "status": "paid",
            },
        )
        assert bad_currency.status_code == 422

        bad_status = await owner.post(
            "/api/payments",
            json={
                "entry_date": "2026-12-14",
                "counterparty": "Client",
                "direction": "in",
                "amount_cents": 100,
                "currency": "USD",
                "status": "maybe",
            },
        )
        assert bad_status.status_code == 422

        bad_month = await owner.get("/api/business/summary?month=not-a-month")
        assert bad_month.status_code == 422
