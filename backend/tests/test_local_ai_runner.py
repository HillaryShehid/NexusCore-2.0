"""Local runner lane: agent queue, honest online/offline state, no fake model."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from contextlib import closing

from fastapi.testclient import TestClient

from app.api.auth import AuthUser, get_current_user
from app.core.config import settings
from app.db import LOCAL_USER_ID, connect
from app.main import create_app
from app.services.auth_store import UserStore


def _setup(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_BEST_SELF_GOALS", "0")
    monkeypatch.setenv("NEXUS_SWARM_SCHEDULER", "0")
    db = tmp_path / "local-runner-ai.db"
    app = create_app([], auth_required=False)
    app.state.setup_token = ""
    app.state.database_path = str(db)
    monkeypatch.setattr(settings, "database_path", str(db))
    UserStore(db)
    app.dependency_overrides[get_current_user] = lambda: AuthUser(
        id=LOCAL_USER_ID, display_name="Hilal Shahid", is_admin=True, local=True
    )
    return app, db


def test_agent_workflow_requires_prompt_and_reports_online_state(tmp_path, monkeypatch) -> None:
    app, db = _setup(tmp_path, monkeypatch)
    with TestClient(app) as client:
        initial = client.get("/api/local-runner/status").json()
        assert initial["paired"] is False and initial["online"] is False
        assert initial["state"] == "not_paired"

        token = client.post("/api/local-runner/token").json()["token"]
        bad = client.post(
            "/api/local-runner/workflows",
            json={"title": "Agent", "kind": "agent", "payload": {}},
        )
        assert bad.status_code == 422
        queued = client.post(
            "/api/local-runner/workflows",
            json={
                "title": "Local agent",
                "kind": "agent",
                "payload": {"prompt": "hello", "model_path": "/models/x.gguf"},
            },
        )
        assert queued.status_code == 201
        job = queued.json()
        assert job["kind"] == "agent"
        assert job["payload"]["prompt"] == "hello"

        # A claim with the runner token marks it online and claims the job.
        claimed = client.post(
            "/api/local-runner/runner/claim", headers={"X-Runner-Token": token}
        ).json()
        assert claimed["job"]["id"] == job["id"]
        status = client.get("/api/local-runner/status").json()
        assert status["online"] is True and status["state"] == "online"

        # An old last_seen time must read as offline, not online.
        old = (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat(timespec="seconds")
        with closing(connect(db)) as connection:
            connection.execute(
                "UPDATE local_runner_tokens SET last_seen_at = ? WHERE user_id = ?",
                (old, LOCAL_USER_ID),
            )
            connection.commit()
        offline = client.get("/api/local-runner/status").json()
        assert offline["online"] is False and offline["state"] == "offline"

        listed = client.get("/api/local-runner/workflows").json()["items"]
        assert listed[0]["kind"] == "agent"


def test_local_agent_runner_fails_honestly_without_a_real_model() -> None:
    import importlib.util

    script = Path(__file__).resolve().parents[2] / "scripts" / "nexus_local_runner.py"
    spec = importlib.util.spec_from_file_location("nexus_local_runner_test", script)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    try:
        module._run_local_agent({"prompt": "hello"})
        raise AssertionError("an agent run without a model must fail")
    except RuntimeError as exc:
        assert "No local model path" in str(exc)
        assert "does not pretend" in str(exc)
    try:
        module._run_local_agent({"prompt": "hello", "model_path": "/missing/model.gguf"})
        raise AssertionError("a missing model file must fail")
    except RuntimeError as exc:
        assert "No local model file" in str(exc)
