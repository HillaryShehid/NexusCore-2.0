"""Morning control room: real revenue/site/backend/swarm data and rollback gating."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi.testclient import TestClient

from app.api.auth import AuthUser, get_current_user
from app.core.config import settings
from app.db import LOCAL_USER_ID
from app.main import create_app
from app.services.auth_store import UserStore
from app.services.ledger_store import LedgerStore
from app.services.owner_store import OwnerStore
from app.services.website_store import WebsiteStore


def _client(tmp_path, monkeypatch, *, admin: bool = True):
    monkeypatch.setenv("NEXUS_BEST_SELF_GOALS", "0")
    monkeypatch.setenv("NEXUS_SWARM_SCHEDULER", "0")
    database = tmp_path / "control.db"
    app = create_app([], auth_required=False)
    app.state.setup_token = ""
    app.state.database_path = str(database)
    monkeypatch.setattr(settings, "database_path", str(database))
    UserStore(database)
    app.dependency_overrides[get_current_user] = lambda: AuthUser(
        id=LOCAL_USER_ID, display_name="Hilal Shahid", is_admin=admin, local=True
    )
    return TestClient(app), database


def test_control_room_reports_real_today_numbers_and_rollback_waits(tmp_path, monkeypatch) -> None:
    client, database = _client(tmp_path, monkeypatch)
    today = datetime.now(timezone.utc).date().isoformat()
    ledger = LedgerStore(database)
    ledger.create_entry(
        user_id=LOCAL_USER_ID, entry_date=today, label="Client deposit", amount_cents=25000, kind="revenue"
    )
    ledger.create_entry(
        user_id=LOCAL_USER_ID, entry_date="2020-01-01", label="Old", amount_cents=99900, kind="revenue"
    )
    ledger.create_payment(
        user_id=LOCAL_USER_ID,
        entry_date=today,
        counterparty="Client A",
        direction="in",
        amount_cents=12000,
        currency="USD",
        status="paid",
    )
    sites = WebsiteStore(database)
    sites.create(user_id=LOCAL_USER_ID, name="Main site", url="https://example.com")
    owner = OwnerStore(database)

    with client:
        room = client.get("/api/control-room")
        assert room.status_code == 200, room.text
        data = room.json()
        assert data["date"] == today
        assert data["revenue"]["ledger_revenue_cents"] == 25000
        assert data["revenue"]["ledger_entries"] == 1
        assert data["revenue"]["payments_in"] == [{"currency": "USD", "amount_cents": 12000}]
        assert data["visitors"]["connected"] is False and data["visitors"]["page_opens_today"] is None
        assert "No visitor counter" in data["visitors"]["note"]
        assert data["sites"]["total"] == 1 and data["sites"]["not_checked"] == 1
        assert data["backend"]["status"] in {"ok", "degraded"}
        assert data["backend"]["route_count"] > 0
        assert data["swarm"]["report"] is None
        assert data["rollback_proposals"] == []

        # A rollback request becomes a pending proposal. Nothing runs before approval.
        before = len(owner.list_proposals(LOCAL_USER_ID, status="approved"))
        created = client.post(
            "/api/control-room/rollback-request",
            json={"target": "worker", "version": "c82c8c5c-3910-4666-a8a0-a1644c2f6243", "reason": "New deploy is broken."},
        )
        assert created.status_code == 201, created.text
        body = created.json()
        assert body["waits_for_approval"] is True
        assert body["proposal"]["status"] == "pending"
        assert body["proposal"]["risk"] == "high"
        assert "wrangler rollback c82c8c5c-3910-4666-a8a0-a1644c2f6243" in body["proposal"]["exact_change"]
        assert len(owner.list_proposals(LOCAL_USER_ID, status="approved")) == before
        assert "never runs by itself" in data["rollback_note"].lower()

        railway = client.post(
            "/api/control-room/rollback-request",
            json={"target": "railway", "version": "deploy-123", "reason": "Backend restart loop."},
        )
        assert railway.status_code == 201
        assert "Railway" in railway.json()["proposal"]["exact_change"]

        listed = client.get("/api/control-room").json()["rollback_proposals"]
        assert len(listed) == 2 and all(item["status"] == "pending" for item in listed)

        # Approving records the owner's OK; the code never auto-deploys a rollback.
        approved = client.post(
            f"/api/fix-proposals/{body['proposal']['id']}/approve",
            json={"note": "OK to roll back."},
        )
        assert approved.status_code == 200, approved.text
        statuses = {item["id"]: item["status"] for item in client.get("/api/control-room").json()["rollback_proposals"]}
        assert statuses[body["proposal"]["id"]] == "approved"

        rejected_target = client.post(
            "/api/control-room/rollback-request", json={"target": "shell", "reason": "x"}
        )
        assert rejected_target.status_code == 422


def test_control_room_is_owner_only(tmp_path, monkeypatch) -> None:
    client, _ = _client(tmp_path, monkeypatch, admin=False)
    # local=True still marks the local owner; test a real non-admin account path.
    app = create_app([], auth_required=False)
    app.dependency_overrides[get_current_user] = lambda: AuthUser(
        id="friend-1", display_name="Friend", is_admin=False, local=False
    )
    with TestClient(app) as guest:
        assert guest.get("/api/control-room").status_code == 403
        assert guest.post("/api/control-room/rollback-request", json={"target": "worker"}).status_code == 403
    client.close()
