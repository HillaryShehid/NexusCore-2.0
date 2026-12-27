"""Home summary, control dials that cap real behaviour, and Spotify honesty."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.api.auth import AuthUser, get_current_user
from app.core.config import settings
from app.db import LOCAL_USER_ID, initialize
from app.main import create_app
from app.services import account_dials, music
from app.services.auth_store import UserStore
from app.services.money_guard import MoneyGuard


def _setup(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_BEST_SELF_GOALS", "0")
    monkeypatch.setenv("NEXUS_SWARM_SCHEDULER", "0")
    db = tmp_path / "home.db"
    app = create_app([], auth_required=False)
    app.state.setup_token = ""
    app.state.database_path = str(db)
    monkeypatch.setattr(settings, "database_path", str(db))
    UserStore(db)
    app.dependency_overrides[get_current_user] = lambda: AuthUser(
        id=LOCAL_USER_ID, display_name="Hilal Shahid", is_admin=True, local=True
    )
    return app, db


def test_home_summary_is_real_and_honest_when_empty(tmp_path, monkeypatch) -> None:
    app, db = _setup(tmp_path, monkeypatch)
    with TestClient(app) as client:
        body = client.get("/api/home/summary").json()
        assert body["greeting"].startswith(("Good Morning", "Good Afternoon", "Good Evening"))
        assert "Hilal" in body["greeting"]
        assert body["hero"]["value"] == 0 and body["hero"]["has_data"] is False
        assert all(row["value"] == 0 and "None yet" in row["line"] for row in body["how"])
        assert body["activity"] == [] and body["conversations"] == []
        assert len(body["hero"]["spark"]) == 7 and all(day["value"] == 0 for day in body["hero"]["spark"])
        # Insert a real conversation and check the summary reads it.
        with __import__("contextlib").closing(__import__("app.db", fromlist=["connect"]).connect(db)) as conn:
            conn.execute("INSERT INTO conversations (id, user_id, title, created_at, updated_at) VALUES ('c1', ?, 'First chat', '2026-12-27T01:00:00+00:00', '2026-12-27T01:00:00+00:00')", (LOCAL_USER_ID,))
            conn.execute("INSERT INTO messages (conversation_id, role, content, created_at) VALUES ('c1', 'assistant', 'Hello', '2026-12-27T01:00:00+00:00')")
            conn.commit()
        body = client.get("/api/home/summary").json()
        assert body["conversations"][0]["title"] == "First chat"
        assert body["side"][1]["value"] == 1


def test_dials_save_per_account_and_cap_money_and_people(tmp_path, monkeypatch) -> None:
    app, db = _setup(tmp_path, monkeypatch)
    with TestClient(app) as client:
        initial = client.get("/api/dials").json()["dials"]
        assert initial["work_level"] == "normal"
        bad = client.patch("/api/dials", json={"work_level": "turbo"})
        assert bad.status_code == 422
        saved = client.patch("/api/dials", json={"work_level": "light", "money_cap_usd": 0.05, "people_cap": 1}).json()["dials"]
        assert saved["work_level"] == "light" and saved["work"]["retries"] == 0 and saved["work"]["agents"] == 1
        assert saved["money_cap_cents"] == 5 and saved["people_cap"] == 1
        assert account_dials.work_profile(db, LOCAL_USER_ID)["tool_calls"] == 2
        assert account_dials.work_profile(db, "someone-else")["tool_calls"] == 4  # per account
        # Money dial cap stops a job that would go over it and asks.
        guard = MoneyGuard(db)
        decision = guard.start(user_id=LOCAL_USER_ID, kind="outbound_email", label="Batch", estimate_cents=10, approve=True)
        assert decision["run"] is False and decision["requires_approval"] is True
        assert "cap" in decision["question"].lower() and decision["dial_cap_cents"] == 5
        # Raising the cap lets an otherwise allowed small job run.
        client.patch("/api/dials", json={"money_cap_usd": 5})
        decision = guard.start(user_id=LOCAL_USER_ID, kind="outbound_email", label="Batch", estimate_cents=10, approve=True)
        assert decision["run"] is True
        # People cap blocks a campaign that would contact more people than allowed.
        with __import__("contextlib").closing(__import__("app.db", fromlist=["connect"]).connect(db)) as conn:
            for i in range(2):
                conn.execute(
                    "INSERT INTO researcher_leads (id, user_id, name, email, status, created_at, updated_at)"
                    " VALUES (?, ?, ?, ?, 'approved', '2026-12-27T00:00:00+00:00', '2026-12-27T00:00:00+00:00')",
                    (f"lead{i}", LOCAL_USER_ID, f"Lead {i}", f"lead{i}@example.com"),
                )
            conn.commit()
        blocked = client.post("/api/business/researcher/outreach", json={"lead_ids": ["lead0", "lead1"]})
        assert blocked.status_code == 409 and "People dial cap" in blocked.text


def test_spotify_is_honest_until_connected_and_state_is_signed(tmp_path, monkeypatch) -> None:
    app, db = _setup(tmp_path, monkeypatch)
    monkeypatch.delenv("SPOTIFY_CLIENT_ID", raising=False)
    monkeypatch.delenv("SPOTIFY_CLIENT_SECRET", raising=False)
    with TestClient(app) as client:
        status = client.get("/api/music/status").json()
        assert status["connected"] is False and status["track"] is None and "error" in status
        login = client.post("/api/music/login-url").json()
        assert login["configured"] is False and login["url"] == ""
        bad = client.post("/api/music/control", json={"action": "play"}).json()
        assert bad["ok"] is False and bad["status"] == "not_connected"
        # Signed state round trip and tamper rejection.
        signed = music.sign_state(LOCAL_USER_ID)
        assert music.verify_state(signed) == LOCAL_USER_ID
        assert music.verify_state(signed + "x") is None
        assert client.get("/api/music/callback", params={"state": "bad", "code": "x"}, follow_redirects=False).status_code == 302
