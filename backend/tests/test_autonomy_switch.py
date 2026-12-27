"""Master autonomy switch: persisted per account, starts real work, off stops new work."""

from __future__ import annotations

import threading
import time

from fastapi.testclient import TestClient

from app.api.auth import AuthUser, get_current_user
from app.core.config import settings
from app.db import LOCAL_USER_ID
from app.main import create_app
from app.services import account_dials, autonomy_runner, pipeline_store
from app.services.auth_store import UserStore


def _setup(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_BEST_SELF_GOALS", "0")
    monkeypatch.setenv("NEXUS_SWARM_SCHEDULER", "0")
    monkeypatch.setenv("NEXUS_AUTONOMY_INTERVAL_SECONDS", "3600")
    db = tmp_path / "switch.db"
    app = create_app([], auth_required=False)
    app.state.setup_token = ""
    app.state.database_path = str(db)
    monkeypatch.setattr(settings, "database_path", str(db))
    UserStore(db)
    app.dependency_overrides[get_current_user] = lambda: AuthUser(
        id=LOCAL_USER_ID, display_name="Hilal Shahid", is_admin=True, local=True
    )
    return app, db


def test_switch_persists_starts_pipeline_and_off_stops_new_work(tmp_path, monkeypatch) -> None:
    app, db = _setup(tmp_path, monkeypatch)
    calls: list[dict] = []

    def fake_pass(path, **kwargs):
        calls.append(kwargs)
        pipeline_store.log_job(
            path,
            kwargs["user_id"],
            "pipeline",
            "Autonomous pass running",
            "ok",
            "Discovery, outreach and replies checked.",
        )
        return {"status": "ran"}

    monkeypatch.setattr(autonomy_runner, "run_pipeline_pass", fake_pass)
    with TestClient(app) as client:
        status = client.get("/api/autonomy/status").json()
        assert status["enabled"] is False and status["running"] is False

        # Turning it on saves per account, starts the loop, and feeds the dial caps.
        saved = client.patch(
            "/api/dials",
            json={"people_cap": 500, "work_level": "max", "autonomy_enabled": True},
        ).json()["dials"]
        assert saved["autonomy_enabled"] is True
        assert saved["people_cap"] == 500
        assert pipeline_store.get_pipeline_settings(db)["daily_send_cap"] == 500
        deadline = time.time() + 4
        while not calls and time.time() < deadline:
            time.sleep(0.05)
        assert calls, "turning the switch on did not start an autonomous pass"
        assert calls[0]["discover"] is True and calls[0]["send"] is True
        assert calls[0]["poll_replies"] is True and calls[0]["build"] is True

        live = client.get("/api/autonomy/status").json()
        assert live["enabled"] is True and live["running"] is True
        assert live["caps"]["people_cap"] == 500
        assert live["caps"]["work_level"] == "max"
        assert live["current_job"]["title"] == "Autonomous pass running"
        assert live["activity"][0]["title"] == "Autonomous pass running"

        # Turning it off stops new passes but lets the current pass finish.
        off = client.post("/api/autonomy/switch", json={"enabled": False}).json()
        assert off["enabled"] is False
        deadline = time.time() + 4
        while off["running"] and time.time() < deadline:
            time.sleep(0.05)
            off = client.get("/api/autonomy/status").json()
        assert off["running"] is False
        count_after_off = len(calls)
        time.sleep(1.3)
        assert len(calls) == count_after_off

        # Reload keeps the off state, and cron discovery is gated while off.
        assert client.get("/api/dials").json()["dials"]["autonomy_enabled"] is False
        assert account_dials.get_dials(db, LOCAL_USER_ID)["autonomy_enabled"] is False
        skipped = client.post("/api/pipeline/discover").json()
        assert skipped["status"] == "off" and skipped["skipped"] is True

        # Turning it on again persists on and starts a fresh loop.
        on = client.post("/api/autonomy/switch", json={"enabled": True}).json()
        assert on["enabled"] is True
        assert account_dials.get_dials(db, LOCAL_USER_ID)["autonomy_enabled"] is True
        assert on["unavailable"]  # honest blockers are listed, not hidden
        client.post("/api/autonomy/switch", json={"enabled": False})
        deadline = time.time() + 4
        while any(t.is_alive() for t in list(app.state.autonomy_threads.values())):
            if time.time() > deadline:
                break
            time.sleep(0.05)


def test_people_cap_500_is_the_real_daily_outreach_limit(tmp_path, monkeypatch) -> None:
    _app, db = _setup(tmp_path, monkeypatch)
    saved = account_dials.save_dials(db, LOCAL_USER_ID, people_cap=500)
    assert saved["people_cap"] == 500
    assert pipeline_store.set_pipeline_settings(db, {"daily_send_cap": 500})["daily_send_cap"] == 500
    try:
        pipeline_store.set_pipeline_settings(db, {"daily_send_cap": 501})
        raise AssertionError("a daily cap above 500 must be refused")
    except ValueError:
        pass


def test_autonomy_pass_does_not_send_or_build_when_switch_is_off(tmp_path, monkeypatch) -> None:
    from app.services import autonomy

    _app, db = _setup(tmp_path, monkeypatch)
    calls: list[str] = []

    def fake_outreach(*args, **kwargs):
        calls.append("outreach")
        return {"sent": 0}

    def fake_pipeline(*args, **kwargs):
        calls.append("pipeline")
        return {"status": "ran"}

    monkeypatch.setattr(autonomy, "send_outreach", fake_outreach)
    monkeypatch.setattr(autonomy, "run_pipeline_pass", fake_pipeline)
    monkeypatch.setenv("NEXUS_AUTONOMY_SCHEDULER", "0")
    result = autonomy.run_autonomy_pass(None, database_path=db, owner_id=LOCAL_USER_ID)
    assert result["status"] == "ran"
    assert calls == []
