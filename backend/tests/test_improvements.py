"""Self-improvement loop: generation, cap, trials, reverts, core gate and APIs."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.auth import AuthUser, get_current_user
from app.api.improvements import get_improvement_store
from app.main import app
from app.services.improvement_store import (
    LOOP_SETTING,
    MAX_OPEN_PROPOSALS,
    ImprovementStore,
    is_core_change,
    run_improvement_pass,
)
from app.services.run_log import RunLessonStore, RunLogStore

UTC = timezone.utc


def _failed_site_run(
    store: RunLogStore,
    user_id: str,
    *,
    error: str = "Guide check failed: missing real 3D product.",
    step_key: str = "guide",
    outcome: str = "failed",
    marker: str = "",
) -> dict:
    run = store.record_job_run(
        user_id,
        {
            "id": f"job-{step_key}-{abs(hash(error + marker)) % 100000}",
            "user_id": user_id,
            "kind": "site_build",
            "name": f"Site {step_key}",
            "status": "failed" if outcome != "stopped" else "paused",
            "stop_requested": outcome == "stopped",
            "error": error,
            "steps": [
                {"key": "draft", "title": "Draft", "status": "done", "summary": "Draft ready."},
                {
                    "key": step_key,
                    "title": f"{step_key.title()} step",
                    "status": "failed",
                    "summary": "",
                    "error": error,
                },
            ],
        },
    )
    assert run is not None
    return run


def _ok_site_run(store: RunLogStore, user_id: str, marker: str = "") -> dict:
    run = store.record_job_run(
        user_id,
        {
            "id": f"job-ok-{abs(hash(marker)) % 100000}",
            "user_id": user_id,
            "kind": "site_build",
            "name": "Good site",
            "status": "finished",
            "error": "",
            "steps": [
                {"key": "draft", "title": "Draft", "status": "done", "summary": "Draft ready."},
                {"key": "guide", "title": "Guide", "status": "done", "summary": "Guide check passed."},
            ],
        },
    )
    assert run is not None
    return run


def _email_run(store: RunLogStore, user_id: str, *, outcome: str = "succeeded") -> dict:
    run = store.record_run(
        user_id,
        "email",
        outcome=outcome,
        job_ref="outreach",
        title="Outreach email",
        steps=[
            {
                "index": 0,
                "key": "outreach",
                "title": "Send outreach email",
                "status": "done" if outcome == "succeeded" else "failed",
                "summary": "Sent outreach email." if outcome == "succeeded" else "",
                "error": "" if outcome == "succeeded" else "AgentMail is not configured.",
            }
        ],
        error="" if outcome == "succeeded" else "AgentMail is not configured.",
    )
    assert run is not None
    return run


def test_repeated_failure_generates_one_safe_trial_proposal(tmp_path):
    path = tmp_path / "improve.db"
    runs = RunLogStore(path)
    first = _failed_site_run(runs, "alice")
    second = _failed_site_run(runs, "alice")
    result = run_improvement_pass(path)
    assert result["enabled"] is True
    assert len(result["generated"]) == 1
    proposal = result["generated"][0]
    assert proposal["status"] == "trialling"
    assert proposal["job_kind"] == "site_build"
    assert proposal["core_change"] is False
    assert proposal["risk_level"] == "low"
    assert proposal["change_type"] == "prompt_hint"
    assert proposal["target"]["minimum_sample"] == 3
    assert proposal["target"]["metric"] == "success_rate"
    assert "2 of the next 3" in proposal["target"]["description"]
    assert proposal["evidence"]["pattern"] == "guide_missing"
    assert {first["id"], second["id"]} <= set(proposal["evidence"]["run_ids"])
    assert proposal["why"]
    assert proposal["evidence"]["lessons"]
    assert proposal["before"] == {"hint": "", "active": False}
    assert "guide check" in proposal["after"]["hint"].lower()
    tri = proposal["trial"]
    assert tri is not None and tri["status"] == "running"
    assert tri["baseline"]["sample"] == 2
    assert tri["baseline"]["success_rate"] == 0.0
    assert tri["observed_sample"] == 0
    assert "0 of 3 runs checked" == tri["progress"]

    # Same failure pattern is deduped and does not spam a second proposal.
    again = run_improvement_pass(path)
    assert again["generated"] == []
    listed = ImprovementStore(path).list_proposals("alice")
    assert listed["count"] == 1


def test_budget_stop_and_step_failure_patterns_are_recognized(tmp_path):
    path = tmp_path / "patterns.db"
    runs = RunLogStore(path)
    for _ in range(2):
        runs.record_run(
            "alice",
            "email",
            outcome="stopped",
            job_ref="outreach",
            title="Outreach email",
            error="Budget ran out after 1 of 3 steps. The job is paused.",
            steps=[
                {
                    "index": 0,
                    "key": "outreach:1",
                    "title": "Email lead",
                    "status": "failed",
                    "summary": "",
                    "error": "Budget ran out.",
                }
            ],
        )
    for _ in range(2):
        runs.record_run(
            "bob",
            "research",
            outcome="failed",
            job_ref="research",
            title="Research",
            error="Search provider timed out.",
            steps=[
                {
                    "index": 0,
                    "key": "research",
                    "title": "Find leads",
                    "status": "failed",
                    "summary": "",
                    "error": "Search provider timed out.",
                }
            ],
        )
    result = run_improvement_pass(path)
    generated = result["generated"]
    assert len(generated) == 2
    by_user = {item["user_id"]: item for item in generated}
    assert "budget" in by_user["alice"]["after"]["hint"].lower()
    assert by_user["alice"]["job_kind"] == "email"
    assert by_user["alice"]["evidence"]["pattern"] == "budget_stop"
    assert "reminder" in by_user["bob"]["title"].lower()
    assert by_user["bob"]["job_kind"] == "research"
    assert by_user["bob"]["evidence"]["pattern"] == "step_failure"
    assert by_user["bob"]["evidence"]["step_key"] == "research"
    assert by_user["bob"]["evidence"]["step_title"] == "Find leads"


def test_open_proposal_cap_stops_spam(tmp_path):
    path = tmp_path / "cap.db"
    store = ImprovementStore(path)
    for index in range(MAX_OPEN_PROPOSALS):
        created = store.create_proposal(
            "alice",
            job_kind="site_build",
            title=f"Open proposal {index}",
            what_changes="A small prompt tweak.",
            change_type="prompt_hint",
            change_key=f"hint:open:{index}",
            auto_start=False,
        )
        assert created["status"] == "proposed"
    runs = RunLogStore(path)
    _failed_site_run(runs, "alice")
    _failed_site_run(runs, "alice")
    result = run_improvement_pass(path)
    assert result["generated"] == []
    assert store.list_proposals("alice")["count"] == MAX_OPEN_PROPOSALS


def test_trial_needs_minimum_sample_and_keeps_only_when_target_is_met(tmp_path):
    path = tmp_path / "trial.db"
    store = ImprovementStore(path)
    runs = RunLogStore(path)
    _failed_site_run(runs, "alice")
    _failed_site_run(runs, "alice")
    proposal = run_improvement_pass(path)["generated"][0]
    proposal_id = proposal["id"]

    # One lucky run is never enough.
    _ok_site_run(runs, "alice", "one")
    current = store.get_proposal(proposal_id)
    assert current is not None
    assert current["status"] == "trialling"
    assert current["trial"]["observed_sample"] == 1
    assert current["trial"]["proven"] is False

    _ok_site_run(runs, "alice", "two")
    current = store.get_proposal(proposal_id)
    assert current["status"] == "trialling"
    assert current["trial"]["observed_sample"] == 2

    _ok_site_run(runs, "alice", "three")
    current = store.get_proposal(proposal_id)
    assert current["status"] == "kept"
    assert current["trial"]["status"] == "kept"
    assert current["trial"]["observed_sample"] == 3
    assert current["trial"]["observed_successes"] == 3
    assert current["trial"]["result"]["verdict"] == "kept"
    assert current["trial"]["proven"] is True
    assert current["kept_at"]
    assert store.prompt_hints("alice", "site_build")
    kept_logs = [
        row
        for row in RunLogStore(path).list_runs("alice", limit=100)["items"]
        if row["kind"] == "improvement"
    ]
    assert len(kept_logs) == 1
    assert kept_logs[0]["outcome"] == "succeeded"
    assert "kept" in kept_logs[0]["title"].lower()

    # Owner reverts the kept change and the exact before state returns.
    reverted = store.revert_proposal(proposal_id, "owner")
    assert reverted["status"] == "reverted"
    assert reverted["before"] == {"hint": "", "active": False}
    assert reverted["after"]["hint"] == proposal["after"]["hint"]
    assert store.prompt_hints("alice", "site_build") == []
    logs = [
        row
        for row in RunLogStore(path).list_runs("alice", limit=100)["items"]
        if row["kind"] == "improvement"
    ]
    revert_logs = [row for row in logs if "reverted" in row["title"].lower()]
    assert len(revert_logs) == 1
    assert revert_logs[0]["outcome"] == "stopped"


def test_trial_auto_reverts_when_target_is_not_met_and_writes_lesson(tmp_path):
    path = tmp_path / "auto-revert.db"
    store = ImprovementStore(path)
    runs = RunLogStore(path)
    _failed_site_run(runs, "alice")
    _failed_site_run(runs, "alice")
    proposal = run_improvement_pass(path)["generated"][0]
    proposal_id = proposal["id"]

    _ok_site_run(runs, "alice", "a")
    _failed_site_run(runs, "alice", marker="b")
    _failed_site_run(runs, "alice", marker="c")

    current = store.get_proposal(proposal_id)
    assert current is not None
    assert current["status"] == "reverted"
    assert current["trial"]["status"] == "reverted"
    assert current["trial"]["observed_sample"] == 3
    assert current["trial"]["observed_successes"] == 1
    assert current["trial"]["result"]["verdict"] == "reverted"
    assert current["trial"]["result"]["target_met"] is False
    assert current["reverted_at"]
    assert store.prompt_hints("alice", "site_build") == []
    logs = [
        row
        for row in RunLogStore(path).list_runs("alice", limit=100)["items"]
        if row["kind"] == "improvement"
    ]
    assert len(logs) == 1
    assert logs[0]["outcome"] == "failed"
    assert "reverted" in logs[0]["review"].lower()
    lessons = RunLessonStore(path).list_lessons("alice")
    assert any("did not meet its target" in row["lesson"] for row in lessons)


def test_trial_does_not_keep_when_it_does_not_beat_the_baseline(tmp_path):
    path = tmp_path / "baseline.db"
    runs = RunLogStore(path)
    # A baseline with a similar success rate: the same 2/3 result is not proof.
    _ok_site_run(runs, "alice", "base-1")
    _failed_site_run(runs, "alice")
    _failed_site_run(runs, "alice")
    store = ImprovementStore(path)
    proposal = store.create_proposal(
        "alice",
        job_kind="site_build",
        title="Try a hint",
        what_changes="Adds a hint.",
        change_type="prompt_hint",
        change_key="hint:baseline",
        before={"hint": "", "active": False},
        after={"hint": "Keep it short."},
        target_value=2 / 3,
        target_description="At least 2 of the next 3 site builds must succeed.",
        minimum_sample=3,
        auto_start=True,
    )
    assert proposal["trial"]["baseline"]["sample"] == 3
    _failed_site_run(runs, "alice", marker="new-1")
    _ok_site_run(runs, "alice", "new-2")
    _failed_site_run(runs, "alice", marker="new-3")
    current = store.get_proposal(proposal["id"])
    assert current is not None
    assert current["trial"]["observed_successes"] == 1
    assert current["status"] == "reverted"


def test_core_change_waits_for_owner_and_revert_restores_exact_value(tmp_path):
    path = tmp_path / "core.db"
    store = ImprovementStore(path)
    # Seed a real core setting value first.
    store._write_app_setting("money_guard_job_limit_cents", "100", "2026-12-24T00:00:00+00:00")
    proposal = store.create_proposal(
        "alice",
        job_kind="email",
        title="Raise the job spending limit",
        what_changes="Change the job spending limit from 100 to 250 cents.",
        why="Outreach stopped at the budget limit twice.",
        change_type="core_setting",
        change_key="money_guard_job_limit_cents",
        before={"setting": "money_guard_job_limit_cents", "value": "100"},
        after={"setting": "money_guard_job_limit_cents", "value": "250"},
        target_metric="success_rate",
        target_value=2 / 3,
        target_description="At least 2 of the next 3 email runs must succeed.",
        minimum_sample=3,
        risk_level="high",
        core=True,
    )
    assert proposal["status"] == "awaiting_owner"
    assert proposal["status_label"] == "Waiting for your OK"
    assert proposal["core_change"] is True
    assert proposal["trials"] == []
    assert proposal["can_approve"] is True and proposal["can_reject"] is True
    assert store._read_app_setting("money_guard_job_limit_cents") == "100"
    with pytest.raises(PermissionError):
        store.start_trial(proposal["id"], approved=False)
    assert is_core_change("core_key", "provider_key:openai") is True
    assert is_core_change("prompt_hint", "hint:guide", "low") is False

    holder = {"user": AuthUser(id="alice", display_name="Alice")}
    app.dependency_overrides[get_improvement_store] = lambda: store
    app.dependency_overrides[get_current_user] = lambda: holder["user"]
    client = TestClient(app)
    try:
        denied = client.post(f"/api/improvements/{proposal['id']}/approve")
        assert denied.status_code == 403
        holder["user"] = AuthUser(id="owner", display_name="Owner", is_admin=True)
        approved = client.post(f"/api/improvements/{proposal['id']}/approve")
        assert approved.status_code == 200, approved.text
        body = approved.json()
        assert body["status"] == "trialling"
        assert len(body["trials"]) == 1
        assert body["trials"][0]["status"] == "running"
        assert store._read_app_setting("money_guard_job_limit_cents") == "250"
        assert body["before"] == {
            "setting": "money_guard_job_limit_cents",
            "exists": True,
            "value": "100",
        }
        assert body["after"] == {
            "setting": "money_guard_job_limit_cents",
            "value": "250",
        }

        runs = RunLogStore(path)
        _email_run(runs, "alice")
        _email_run(runs, "alice")
        _email_run(runs, "alice")
        kept = store.get_proposal(proposal["id"])
        assert kept is not None and kept["status"] == "kept"
        assert store._read_app_setting("money_guard_job_limit_cents") == "250"

        reverted = client.post(f"/api/improvements/{proposal['id']}/revert")
        assert reverted.status_code == 200, reverted.text
        assert reverted.json()["status"] == "reverted"
        assert store._read_app_setting("money_guard_job_limit_cents") == "100"
        assert reverted.json()["before"]["value"] == "100"

        # Reject path leaves the setting alone.
        rejected_proposal = store.create_proposal(
            "alice",
            job_kind="email",
            title="Change a core key",
            what_changes="Rotate a provider key.",
            change_type="core_key",
            change_key="provider_key:openai",
            before={"key": "old"},
            after={"key": "new"},
            risk_level="high",
            core=True,
        )
        assert rejected_proposal["status"] == "awaiting_owner"
        rejected = client.post(f"/api/improvements/{rejected_proposal['id']}/reject")
        assert rejected.status_code == 200, rejected.text
        assert rejected.json()["status"] == "rejected"
        assert rejected.json()["trials"] == []
    finally:
        app.dependency_overrides.pop(get_improvement_store, None)
        app.dependency_overrides.pop(get_current_user, None)
        client.close()


def test_api_scoping_owner_only_actions_and_loop_toggle(tmp_path):
    path = tmp_path / "api.db"
    store = ImprovementStore(path)
    alice = store.create_proposal(
        "alice",
        job_kind="site_build",
        title="Alice change",
        what_changes="Adds an alice hint.",
        change_type="prompt_hint",
        change_key="hint:alice",
        auto_start=False,
    )
    bob = store.create_proposal(
        "bob",
        job_kind="site_build",
        title="Bob change",
        what_changes="Adds a bob hint.",
        change_type="prompt_hint",
        change_key="hint:bob",
        auto_start=False,
    )
    core = store.create_proposal(
        "bob",
        job_kind="email",
        title="Bob core change",
        what_changes="Change a core setting.",
        change_type="core_setting",
        change_key="some_core_setting",
        before={"setting": "some_core_setting", "value": "1"},
        after={"setting": "some_core_setting", "value": "2"},
        risk_level="high",
        core=True,
    )
    holder = {"user": AuthUser(id="alice", display_name="Alice")}
    app.dependency_overrides[get_improvement_store] = lambda: store
    app.dependency_overrides[get_current_user] = lambda: holder["user"]
    client = TestClient(app)
    try:
        listed = client.get("/api/improvements")
        assert listed.status_code == 200, listed.text
        body = listed.json()
        assert body["all"] is False
        assert [item["id"] for item in body["items"]] == [alice["id"]]
        assert client.get(f"/api/improvements/{alice['id']}").status_code == 200
        assert client.get(f"/api/improvements/{bob['id']}").status_code == 404
        assert client.post(f"/api/improvements/{bob['id']}/reject").status_code == 403
        assert client.post(f"/api/improvements/{alice['id']}/reject").status_code == 403
        assert client.post(f"/api/improvements/{bob['id']}/revert").status_code == 403
        assert client.get("/api/improvements/settings").status_code == 403
        assert (
            client.put("/api/improvements/settings", json={"enabled": False}).status_code
            == 403
        )

        holder["user"] = AuthUser(id="owner", display_name="Owner", is_admin=True)
        all_body = client.get("/api/improvements").json()
        assert all_body["all"] is True
        assert {item["id"] for item in all_body["items"]} == {
            alice["id"],
            bob["id"],
            core["id"],
        }
        assert all_body["waiting_for_owner"] == 1
        assert client.get(f"/api/improvements/{bob['id']}").status_code == 200
        detail = client.get(f"/api/improvements/{core['id']}")
        assert detail.status_code == 200
        assert detail.json()["status"] == "awaiting_owner"
        assert detail.json()["core_change"] is True

        assert client.get("/api/improvements/settings").json() == {"enabled": True}
        off = client.put("/api/improvements/settings", json={"enabled": False})
        assert off.status_code == 200, off.text
        assert off.json() == {"enabled": False}
        assert store.loop_enabled() is False
        assert client.get("/api/improvements").json()["settings"] == {"enabled": False}
        on = client.put("/api/improvements/settings", json={"enabled": True})
        assert on.json() == {"enabled": True}
    finally:
        app.dependency_overrides.pop(get_improvement_store, None)
        app.dependency_overrides.pop(get_current_user, None)
        client.close()


def test_loop_off_means_no_new_proposals_or_trial_progress(tmp_path):
    path = tmp_path / "off.db"
    store = ImprovementStore(path)
    runs = RunLogStore(path)
    assert store.loop_enabled() is True
    assert store.set_loop_enabled(False) is False
    assert store.loop_enabled() is False
    _failed_site_run(runs, "alice")
    _failed_site_run(runs, "alice")
    result = run_improvement_pass(path)
    assert result["enabled"] is False
    assert result["generated"] == []
    assert result["evaluated"] == []
    assert store.list_proposals("alice")["count"] == 0
    # Turn it back on: the same pattern now gets one proposal.
    store.set_loop_enabled(True)
    result = run_improvement_pass(path)
    assert result["enabled"] is True
    assert len(result["generated"]) == 1
    assert result["generated"][0]["status"] == "trialling"
    assert store.loop_enabled() is True
    assert LOOP_SETTING == "self_improvement_enabled"
