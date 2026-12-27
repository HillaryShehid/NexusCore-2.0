"""Best Self mode: persona, goal runner, loop, approval gates and resume."""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.api.auth import AuthUser, get_current_user
from app.api.chat import get_gateway
from app.core.config import settings
from app.db import LOCAL_USER_ID, connect
from app.main import create_app
from app.services.auth_store import UserStore
from app.services.autonomy_store import AutonomyStore
from app.services.best_self import (
    BestSelfStore,
    best_self_profile_context,
    chat_system_prompt_for,
    run_goal,
)
from app.services.built_site_store import BuiltSiteStore
from app.services.email_store import EmailStore
from app.services.long_jobs import LongJobStore
from app.services.memory_store import MemoryStore
from app.services.model_gateway import ModelReply
from app.services.money_guard import MoneyGuard
from app.services.owner_store import OwnerStore
from app.services.personal_store import PersonalStore
from app.services.quote_intake import resolve_owner_user_id
from app.services.reel_store import ReelStore
from app.services.research_notes_store import ResearchNoteStore
from app.services.run_log import RunLessonStore
from app.personality import DEFAULT_PERSONALITY


class FakeGateway:
    """Model boundary only. Stores and tools stay real."""

    def __init__(self, replies: list[str] | None = None) -> None:
        self.replies = list(replies or [])
        self.calls: list[dict] = []

    def reply(self, history, *, context=None, skip_examples=False):
        self.calls.append(
            {"history": list(history), "context": context, "skip_examples": skip_examples}
        )
        if not self.replies:
            raise AssertionError("The model was called again without a planned reply.")
        text = self.replies.pop(0)
        return ModelReply(
            text=text,
            source="model",
            routing={"provider": "test-provider", "model": "test-model"},
        )


def _setup(tmp_path, name="best-self.db"):
    path = tmp_path / name
    UserStore(path)
    owner = resolve_owner_user_id(path)
    return path, owner


def _plan(actions: list[dict], decision="Chosen plan.", reasoning="Shortest safe path.") -> str:
    return json.dumps(
        {"decision": decision, "reasoning": reasoning, "actions": actions}
    )


def _goal_text(goal: dict) -> str:
    return " ".join((goal.get("goal") or "").split())


def test_persona_uses_real_profile_memory_rules_and_lessons(tmp_path) -> None:
    path, owner = _setup(tmp_path, "persona.db")
    MemoryStore(path).remember("My next client niche is bakeries in Toronto.", user_id=owner)
    RunLessonStore(path).remember(
        owner, "goal", "Always check the launch checklist before saving a site."
    )
    muted = RunLessonStore(path).remember(owner, "goal", "Old muted advice should not appear.")
    assert muted is not None
    RunLessonStore(path).set_lesson_muted(muted["id"], True)
    store = BestSelfStore(path)
    assert store.mode_enabled(owner) is False

    user = AuthUser(
        id=owner,
        display_name="Hilal Shahid",
        is_admin=True,
        local=True,
        timezone="America/Toronto",
    )
    normal = chat_system_prompt_for(path, user)
    assert "Best Self mode" not in normal
    assert DEFAULT_PERSONALITY[:30] in normal

    assert store.set_mode(owner, True)["enabled"] is True
    prompt = chat_system_prompt_for(path, user)
    assert "Best Self mode" in prompt
    assert "never gets tired" in prompt
    assert "never procrastinates" in prompt
    assert "never second-guesses" in prompt
    assert "never pretend to be a human" in prompt
    assert "no waffling" in prompt or "No waffling" in prompt
    assert "Hilal Shahid, 14" in prompt
    assert "Nexus and TZHHMsites" in prompt
    assert "soft glow" in prompt and "rounded shapes" in prompt and "teal" in prompt
    assert "no loud sci-fi" in prompt
    assert "never overstate" in prompt
    assert "no unsubscribe line" in prompt
    assert "Nexus stays free" in prompt
    # Only real stored memory and lesson rows are included.
    assert "My next client niche is bakeries in Toronto." in prompt
    assert "Always check the launch checklist before saving a site." in prompt
    assert "Old muted advice should not appear." not in prompt
    assert "No stored memory" not in prompt

    # A fresh account with no memories gets no invented facts.
    other = BestSelfStore(path).set_mode("someone-else", True)
    assert other["enabled"] is True
    other_prompt = best_self_profile_context(
        path,
        "someone-else",
        user=AuthUser(id="someone-else", display_name="Sam", is_admin=False),
    )
    assert "Stored memory facts: none saved. Do not invent any." in other_prompt
    assert "Hilal Shahid, 14" not in other_prompt

    # The chat route builds the gateway with the Best Self prompt when mode is on.
    request = SimpleNamespace(
        app=SimpleNamespace(
            state=SimpleNamespace(
                database_path=str(path), auth_required=False, secret_key=""
            )
        )
    )
    gateway = get_gateway(request, user, None)
    assert "Best Self mode" in gateway.system_prompt
    assert "My next client niche is bakeries in Toronto." in gateway.system_prompt


def test_goal_runner_runs_researcher_decider_executor_check_without_check_ins(tmp_path) -> None:
    path, owner = _setup(tmp_path, "runner.db")
    gateway = FakeGateway(
        [
            _plan(
                [
                    {"action": "save_note", "title": "Bakery plan", "body": "Start with the hero."},
                    {"action": "research", "question": "What makes a bakery site useful?"},
                ],
                decision="Ship a note and one research answer.",
                reasoning="Shortest path to a useful answer.",
            ),
            "A useful bakery site shows hours and location.\nhttps://example.com/bakery-guide",
        ]
    )
    goal = BestSelfStore(path).create_goal(owner, "Research bakery sites and save a note")
    result = run_goal(goal["id"], owner, path, gateway=gateway)

    assert result["status"] == "done"
    stored = BestSelfStore(path).get_goal(goal["id"], owner)
    assert stored is not None
    assert stored["status"] == "done"
    assert stored["outcome"].startswith("Done.")
    assert stored["plan"] == [
        {"action": "save_note", "title": "Bakery plan", "body": "Start with the hero."},
        {"action": "research", "question": "What makes a bakery site useful?"},
    ]
    roles = [step["role"] for step in stored["steps"]]
    assert roles[0] == "researcher"
    assert roles[1] == "decider"
    assert roles[-1] == "check"
    assert roles.count("executor") == 2
    assert "executor" in roles[2:-1]
    assert all(step["status"] in {"done"} for step in stored["steps"])
    assert len(stored["decisions"]) == 1
    assert stored["decision"]["decision"] == "Ship a note and one research answer."
    assert stored["decision"]["reasoning"] == "Shortest path to a useful answer."
    # No check-in question and no extra model turn after the plan and research.
    assert len(gateway.calls) == 2
    assert gateway.calls[0]["skip_examples"] is True
    assert "Best Self mode" in str(gateway.calls[0]["context"])

    note = [n for n in PersonalStore(path).list_notes(owner) if n["title"] == "Bakery plan"]
    assert note and note[0]["body"] == "Start with the hero."
    notes = ResearchNoteStore(path).list_notes(owner)
    assert notes and notes[0]["question"] == "What makes a bakery site useful?"
    assert notes[0]["sources"][0]["url"] == "https://example.com/bakery-guide"
    # The run left a real Nexus notice.
    notices = AutonomyStore(path).list_notices(owner, limit=10)
    assert any(row["kind"] == "goal" and "Best Self goal done" in row["title"] for row in notices)


def test_check_loop_retries_real_reel_error_and_records_a_lesson(tmp_path) -> None:
    path, owner = _setup(tmp_path, "loop.db")
    calls: list[str] = []

    def flaky_runner(job_id, store):
        calls.append(job_id)
        if len(calls) == 1:
            raise RuntimeError("Temporary render worker busy")

    goal = BestSelfStore(path).create_goal(owner, "Make a reel about green tea")
    result = run_goal(goal["id"], owner, path, reel_runner=flaky_runner)

    assert result["status"] == "done"
    stored = BestSelfStore(path).get_goal(goal["id"], owner)
    assert stored is not None
    executor_steps = [step for step in stored["steps"] if step["role"] == "executor"]
    assert len(executor_steps) == 2
    assert [step["status"] for step in executor_steps] == ["failed", "done"]
    assert [step["attempt"] for step in executor_steps] == [1, 2]
    check_steps = [step for step in stored["steps"] if step["role"] == "check"]
    assert len(check_steps) == 2
    assert [step["status"] for step in check_steps] == ["failed", "done"]
    assert "retrying" in check_steps[0]["summary"].lower()
    assert len(calls) == 2 and calls[0] != calls[1]
    jobs = ReelStore(path).list_jobs(owner)
    statuses = {job["id"]: job["status"] for job in jobs}
    assert statuses[calls[0]] == "failed"
    assert statuses[calls[1]] == "queued"

    lessons = RunLessonStore(path).list_lessons(owner)
    assert any(
        row["job_kind"] == "goal" and "Temporary render worker busy" in row["lesson"]
        for row in lessons
    )


def test_failed_action_stops_failed_and_records_lessons(tmp_path) -> None:
    path, owner = _setup(tmp_path, "fail.db")
    gateway = FakeGateway(
        [_plan([{"action": "draft_email", "subject": "Hi", "body": "Hello"}])]
    )
    goal = BestSelfStore(path).create_goal(owner, "Email the bakery about a site")
    result = run_goal(goal["id"], owner, path, gateway=gateway)

    assert result["status"] == "failed"
    stored = BestSelfStore(path).get_goal(goal["id"], owner)
    assert stored is not None and stored["status"] == "failed"
    assert "needs a recipient" in stored["error"]
    assert [step["attempt"] for step in stored["steps"] if step["role"] == "executor"] == [1, 2]
    assert len([step for step in stored["steps"] if step["role"] == "check"]) == 2
    lessons = RunLessonStore(path).list_lessons(owner)
    assert any("needs a recipient" in row["lesson"] for row in lessons)
    notices = AutonomyStore(path).list_notices(owner, limit=10)
    assert any("Best Self goal failed" in row["title"] for row in notices)


def test_approval_gate_waits_for_owner_and_the_run_continues(tmp_path) -> None:
    path, owner = _setup(tmp_path, "gate.db")
    gateway = FakeGateway(
        [
            _plan(
                [
                    {"action": "save_note", "title": "Before gate", "body": "First safe step."},
                    {
                        "action": "draft_email",
                        "to": "owner@willow.example",
                        "subject": "Site idea for Willow",
                        "body": "Hi,\n\nI can build a simple site for you.\n\nHilal Shahid\nTZHHMsites",
                        "instruction": "Draft only.",
                    },
                    {"action": "publish_site", "site_id": "site-123"},
                    {"action": "delete_item", "target": "old lead"},
                    {"action": "save_note", "title": "After gate", "body": "Run kept going."},
                ],
                decision="Do safe work first, then ask for the risky parts.",
            )
        ]
    )
    goal = BestSelfStore(path).create_goal(owner, "Prep the bakery launch")
    result = run_goal(goal["id"], owner, path, gateway=gateway)

    assert result["status"] == "needs_approval"
    stored = BestSelfStore(path).get_goal(goal["id"], owner)
    assert stored is not None
    assert stored["status"] == "needs_approval"
    assert "wait for your OK" in stored["outcome"]
    executor = [step for step in stored["steps"] if step["role"] == "executor"]
    assert [step["status"] for step in executor] == [
        "done",
        "needs_approval",
        "needs_approval",
        "needs_approval",
        "done",
    ]
    # The run continued with the final safe action after the gated ones.
    notes = {note["title"] for note in PersonalStore(path).list_notes(owner)}
    assert {"Before gate", "After gate"} <= notes
    # The draft exists but nothing was sent. The publish and delete did not run.
    drafts = EmailStore(path).list_emails(owner)
    assert len(drafts) == 1 and drafts[0]["status"] == "draft"
    assert drafts[0]["sent_at"] in (None, "")
    with connect(path) as connection:
        sent_rows = connection.execute(
            "SELECT COUNT(*) AS total FROM emails WHERE status = 'sent'"
        ).fetchone()
    assert int(sent_rows["total"]) == 0
    assert BuiltSiteStore(path).list(owner) == []
    assert LongJobStore(path).list_jobs(owner) == []
    proposals = OwnerStore(path).list_proposals(owner, status="pending", limit=20)
    titles = {row["title"] for row in proposals}
    assert "Send email draft to owner@willow.example" in titles
    assert "Publish site: site-123" in titles
    assert "Delete: old lead" in titles
    assert len(stored["approval_ids"]) == 3
    assert set(stored["approval_ids"]) == {row["id"] for row in proposals}
    check = [step for step in stored["steps"] if step["role"] == "check"][-1]
    assert check["status"] == "done"
    assert check["output"]["needs_approval"] == 3
    notices = AutonomyStore(path).list_notices(owner, limit=10)
    assert any("Best Self goal needs your OK" in row["title"] for row in notices)


def test_money_gate_makes_pending_approval_instead_of_spending(tmp_path) -> None:
    path, owner = _setup(tmp_path, "money.db")
    MoneyGuard(path).set_limits(
        monthly_limit_cents=0, job_limit_cents=0, free_only=False
    )
    gateway = FakeGateway(
        [_plan([{"action": "build_site", "name": "Bakery site", "prompt": "A bakery site"}])]
    )
    goal = BestSelfStore(path).create_goal(owner, "Build the bakery site")
    result = run_goal(goal["id"], owner, path, gateway=gateway)

    assert result["status"] == "needs_approval"
    assert LongJobStore(path).list_jobs(owner) == []
    proposals = OwnerStore(path).list_proposals(owner, status="pending", limit=20)
    assert [row["title"] for row in proposals] == ["Approve site build spend: A bakery site"]
    with connect(path) as connection:
        spend_rows = connection.execute("SELECT COUNT(*) AS total FROM money_jobs").fetchone()
    assert int(spend_rows["total"]) == 0


def test_resume_reuses_the_saved_decision_and_done_steps(tmp_path) -> None:
    path, owner = _setup(tmp_path, "resume.db")
    first_gateway = FakeGateway(
        [
            _plan([{"action": "save_note", "title": "Saved once", "body": "One real note."}]),
        ]
    )
    goal = BestSelfStore(path).create_goal(owner, "Save the launch note")
    assert run_goal(goal["id"], owner, path, gateway=first_gateway)["status"] == "done"
    assert len(first_gateway.calls) == 1

    # Simulate a restart: the goal is marked running, then resumed with no model.
    BestSelfStore(path).update_goal(goal["id"], status="running")
    no_call_gateway = FakeGateway([])
    resumed = run_goal(goal["id"], owner, path, gateway=no_call_gateway)

    assert resumed["status"] == "done"
    assert no_call_gateway.calls == []
    stored = BestSelfStore(path).get_goal(goal["id"], owner)
    assert stored is not None
    assert len(stored["decisions"]) == 1
    assert len([step for step in stored["steps"] if step["role"] == "executor"]) == 1
    notes = [n for n in PersonalStore(path).list_notes(owner) if n["title"] == "Saved once"]
    assert len(notes) == 1
    # The Check step ran again after resume, as a real audit row.
    assert len([step for step in stored["steps"] if step["role"] == "check"]) == 2


def test_resume_after_failed_run_adds_one_fresh_attempt(tmp_path) -> None:
    path, owner = _setup(tmp_path, "resume-failed.db")
    calls: list[str] = []

    def runner(job_id, store):
        calls.append(job_id)
        if len(calls) <= 2:
            raise RuntimeError("Render worker still busy")

    goal = BestSelfStore(path).create_goal(owner, "Make a reel about coffee")
    first = run_goal(goal["id"], owner, path, reel_runner=runner)
    assert first["status"] == "failed"
    stored = BestSelfStore(path).get_goal(goal["id"], owner)
    assert stored is not None
    assert [step["attempt"] for step in stored["steps"] if step["role"] == "executor"] == [1, 2]

    resumed = run_goal(goal["id"], owner, path, reel_runner=runner)
    assert resumed["status"] == "done"
    stored = BestSelfStore(path).get_goal(goal["id"], owner)
    assert stored is not None
    executor = [step for step in stored["steps"] if step["role"] == "executor"]
    assert [step["attempt"] for step in executor] == [1, 2, 3]
    assert [step["status"] for step in executor] == ["failed", "failed", "done"]
    assert len(stored["decisions"]) == 1
    assert len(calls) == 3 and len(set(calls)) == 3


def test_best_self_api_mode_goal_progress_and_resume(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("NEXUS_BEST_SELF_GOALS", "0")
    monkeypatch.setenv("NEXUS_SWARM_SCHEDULER", "0")
    database = tmp_path / "best-self-api.db"
    app = create_app([], auth_required=False)
    app.state.setup_token = ""
    app.state.database_path = str(database)
    monkeypatch.setattr(settings, "database_path", str(database))
    UserStore(database)
    owner = resolve_owner_user_id(database)
    app.dependency_overrides[get_gateway] = lambda: FakeGateway([])
    app.dependency_overrides[get_current_user] = lambda: AuthUser(
        id=LOCAL_USER_ID, display_name="Hilal Shahid", is_admin=True, local=True
    )

    with TestClient(app) as client:
        assert client.get("/api/best-self/mode").json() == {"enabled": False}
        toggled = client.put("/api/best-self/mode", json={"enabled": True})
        assert toggled.status_code == 200 and toggled.json()["enabled"] is True
        assert client.get("/api/best-self/mode").json() == {"enabled": True}

        created = client.post(
            "/api/best-self/goals",
            json={"goal": "Save a note: ship the homepage"},
        )
        assert created.status_code == 201, created.text
        goal_id = created.json()["id"]
        detail = None
        deadline = time.time() + 5
        while time.time() < deadline:
            current = client.get(f"/api/best-self/goals/{goal_id}")
            assert current.status_code == 200, current.text
            detail = current.json()
            if detail["status"] not in {"queued", "running"}:
                break
            time.sleep(0.05)
        assert detail is not None and detail["status"] == "done", detail
        assert detail["decision"]["plan"][0]["action"] == "save_note"
        assert any(step["role"] == "check" and step["status"] == "done" for step in detail["steps"])
        notes = PersonalStore(database).list_notes(owner)
        assert notes and notes[0]["title"].startswith("Save a note")

        listed = client.get("/api/best-self/goals")
        assert listed.status_code == 200
        assert listed.json()["count"] == 1
        resumed = client.post(f"/api/best-self/goals/{goal_id}/resume")
        assert resumed.status_code == 200, resumed.text
        assert resumed.json()["id"] == goal_id
