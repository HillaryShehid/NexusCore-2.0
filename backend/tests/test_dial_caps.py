"""Money and people dial caps stop work and leave an owner notice."""

from __future__ import annotations

from contextlib import closing

from fastapi.testclient import TestClient

from app.api.auth import AuthUser, get_current_user
from app.core.config import settings
from app.db import LOCAL_USER_ID, connect, initialize
from app.main import create_app
from app.services import account_dials
from app.services.auth_store import UserStore
from app.services.autonomy_store import AutonomyStore
from app.services.money_guard import MoneyGuard
from app.services.researcher_outreach import send_outreach


def _setup(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_BEST_SELF_GOALS", "0")
    monkeypatch.setenv("NEXUS_SWARM_SCHEDULER", "0")
    db = tmp_path / "dial-caps.db"
    app = create_app([], auth_required=False)
    app.state.setup_token = ""
    app.state.database_path = str(db)
    monkeypatch.setattr(settings, "database_path", str(db))
    UserStore(db)
    app.dependency_overrides[get_current_user] = lambda: AuthUser(
        id=LOCAL_USER_ID, display_name="Hilal Shahid", is_admin=True, local=True
    )
    return app, db


def _add_leads(db, count: int = 2) -> None:
    initialize(db)
    with closing(connect(db)) as connection:
        for i in range(count):
            connection.execute(
                "INSERT OR IGNORE INTO researcher_leads"
                " (id, user_id, name, email, status, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, 'approved', '2026-12-27T00:00:00+00:00',"
                " '2026-12-27T00:00:00+00:00')",
                (f"lead{i}", LOCAL_USER_ID, f"Lead {i}", f"lead{i}@example.com"),
            )
        connection.commit()


def test_job_over_money_cap_is_blocked_and_notices_owner(tmp_path, monkeypatch) -> None:
    _app, db = _setup(tmp_path, monkeypatch)
    account_dials.save_dials(db, LOCAL_USER_ID, money_cap_usd=0.05)
    guard = MoneyGuard(db)
    decision = guard.start(
        user_id=LOCAL_USER_ID,
        kind="site_build",
        label="Big site build",
        estimate_cents=10,
        service="Builder",
        approve=True,
    )
    assert decision["run"] is False
    assert decision["requires_approval"] is True
    assert decision["dial_cap_cents"] == 5
    assert "cap" in decision["question"].lower()

    notices = AutonomyStore(db).list_notices(LOCAL_USER_ID, limit=20)
    money_notices = [n for n in notices if n["kind"] == "money_guard"]
    assert money_notices
    assert "Money dial cap" in money_notices[0]["title"]
    assert "cap" in money_notices[0]["body"].lower()


def test_outreach_over_people_cap_is_blocked_and_notices_owner(tmp_path, monkeypatch) -> None:
    app, db = _setup(tmp_path, monkeypatch)
    _add_leads(db, 2)
    account_dials.save_dials(db, LOCAL_USER_ID, people_cap=1)
    with TestClient(app) as client:
        blocked = client.post(
            "/api/business/researcher/outreach",
            json={"lead_ids": ["lead0", "lead1"]},
        )
    assert blocked.status_code == 409
    assert "People dial cap" in blocked.text

    notices = AutonomyStore(db).list_notices(LOCAL_USER_ID, limit=20)
    people_notices = [n for n in notices if n["kind"] == "people_cap"]
    assert people_notices
    assert "People dial cap" in people_notices[0]["title"]
    assert "People dial cap" in people_notices[0]["body"]


def test_service_level_outreach_over_people_cap_never_calls_mailer(tmp_path, monkeypatch) -> None:
    _app, db = _setup(tmp_path, monkeypatch)
    _add_leads(db, 2)
    account_dials.save_dials(db, LOCAL_USER_ID, people_cap=1)
    calls: list[dict] = []

    def fake_mailer(**kwargs):
        calls.append(kwargs)
        return {"id": "sent"}

    result = send_outreach(
        LOCAL_USER_ID,
        ["lead0", "lead1"],
        database_path=db,
        mailer=fake_mailer,
    )
    assert calls == []
    assert result["sent"] == 0
    assert result.get("people_cap_reached") is True
    assert "People dial cap" in result["note"]
    notices = AutonomyStore(db).list_notices(LOCAL_USER_ID, limit=20)
    assert any(n["kind"] == "people_cap" for n in notices)
