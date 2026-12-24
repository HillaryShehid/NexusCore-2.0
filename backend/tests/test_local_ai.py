"""H6 own free AI: dataset, eval, local slot, promote/revert and API."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.api.auth import AuthUser, get_current_user
from app.core.config import settings
from app.db import connect, initialize
from app.main import app
from app.services.assistant.slot import LocalSlot, NexusRouteSlot, SlotError, SlotReply
from app.services.local_ai.dataset import (
    build_dataset,
    dataset_stats,
    load_split_rows,
    scrub_text,
)
from app.services.local_ai.eval import promotion_passed, run_eval
from app.services.local_ai.service import (
    promote_local_model,
    revert_local_model,
    run_task_for_user,
)
from app.services.local_ai.store import (
    LocalAiError,
    LocalAiEvalStore,
    read_local_ai_settings,
    task_status,
    write_local_ai_settings,
)
from app.services.assistant.slot import read_assistant_settings
from app.services.run_log import RunLogStore
from app.services.undo_store import list_undo, undo_action


def seed_logged_rows(path: Path) -> None:
    initialize(path)
    with connect(path) as connection:
        run_rows = [
            ("r1", "site_build", "succeeded", "Build site for Maple Bean", "Owner owner@example.com phone 416-555-0123", "", "[]", "2026-01-01T10:00:00+00:00"),
            ("r2", "email", "failed", "Draft follow-up to Sam", "api_key=sk-secret1234567890 password=hunter2", "api_key=sk-secret1234567890 rejected", "[]", "2026-01-02T10:00:00+00:00"),
            ("r3", "site_build", "failed", "Build bakery site", "guide check missed phone and hours", "The guide check missed 2 items", json.dumps([{"index": 0, "key": "guide", "title": "Guide check", "status": "failed", "summary": "Missing phone", "error": "guide miss"}]), "2026-01-03T10:00:00+00:00"),
            ("r4", "research", "blocked", "Research bakeries", "Money guard budget limit reached", "Budget limit reached", "[]", "2026-01-04T10:00:00+00:00"),
            ("r5", "web", "failed", "Fill supplier form", "Timeout on page", "Timeout on page", "[]", "2026-01-05T10:00:00+00:00"),
            ("r6", "site_build", "succeeded", "Build site for Harbor", "Simple site brief", "", "[]", "2026-01-06T10:00:00+00:00"),
            ("r7", "email", "succeeded", "Email draft to Pat", "Short clear message", "", "[]", "2026-01-07T10:00:00+00:00"),
            ("r8", "chat", "succeeded", "Check my schedule", "Morning schedule", "", "[]", "2026-01-08T10:00:00+00:00"),
            ("r9", "research", "succeeded", "Find cafes", "Search area: Queen West", "", "[]", "2026-01-09T10:00:00+00:00"),
            ("r10", "profile", "failed", "Check contact page", "Could not find contact page", "Could not find contact page", "[]", "2026-01-10T10:00:00+00:00"),
        ]
        for run_id, kind, outcome, title, summary, error, steps, started in run_rows:
            connection.execute(
                "INSERT INTO run_log (id, user_id, kind, job_ref, title, started_at, ended_at, outcome, summary, steps_json, error, review, lesson, lesson_kind, created_at, updated_at)"
                " VALUES (?, 'hilal', ?, '', ?, ?, ?, ?, ?, ?, ?, '', '', '', ?, ?)",
                (run_id, kind, title, started, started, outcome, summary, steps, error, started, started),
            )
        lessons = [
            (1, "site_build", "a clear brief and a saved draft help the next build pass the guide check.", "r3", "2026-01-03T11:00:00+00:00"),
            (2, "site_build", "read the failed guide step, fix the cause, then resume from the saved step.", "r3", "2026-01-04T11:00:00+00:00"),
            (3, "email", "check each recipient and use a short clear message before sending.", "r7", "2026-01-05T11:00:00+00:00"),
            (4, "research", "a small specific search area gives cleaner research leads.", "r9", "2026-01-06T11:00:00+00:00"),
            (5, "site_build", "clear headings help the guide check pass on mobile.", "r6", "2026-01-07T11:00:00+00:00"),
            (6, "email", "check the sending account and keys before starting an outreach batch.", "r2", "2026-01-08T11:00:00+00:00"),
        ]
        for lesson_id, kind, lesson, source_run, created in lessons:
            key = " ".join(lesson.lower().split())[:240]
            connection.execute(
                "INSERT INTO run_lessons (id, user_id, job_kind, lesson_key, lesson, source_run_id, hit_count, muted, created_at, updated_at)"
                " VALUES (?, 'hilal', ?, ?, ?, ?, 1, 0, ?, ?)",
                (lesson_id, kind, key, lesson, source_run, created, created),
            )
        pastes = [
            ("p1", "Maple Bean contact", "Maria at maria@example.com or +1 416-555-0199", "manual", "2026-01-01T09:00:00+00:00"),
            ("p2", "Invoice for Harbor", "Invoice #22. Total due $120.00. Bill to Harbor Cafe.", "manual", "2026-01-02T09:00:00+00:00"),
            ("p3", "Supplier portal", "Open the portal at https://portal.example.com/login", "manual", "2026-01-03T09:00:00+00:00"),
            ("p4", "Todo list", "Todo: follow up with Sam on Friday. Deadline is Monday.", "manual", "2026-01-04T09:00:00+00:00"),
            ("p5", "Random notes", "The bakery likes warm colours and simple photos.", "manual", "2026-01-05T09:00:00+00:00"),
        ]
        for paste_id, title, body, source, created in pastes:
            connection.execute(
                "INSERT INTO pastes (id, user_id, title, note, body, source, created_at, updated_at) VALUES (?, 'hilal', ?, '', ?, ?, ?, ?)",
                (paste_id, title, body, source, created, created),
            )
        site_lessons = [
            (1, "Maple Bean", "bakery", 0, "{}", '["phone number", "hours"]', "Check the contact page has a phone number and hours.", "2026-01-11T09:00:00+00:00"),
            (2, "Harbor", "cafe", 0, "{}", '["menu"]', "Add a clear menu section.", "2026-01-12T09:00:00+00:00"),
        ]
        for lesson_id, name, site_type, passed, guide_json, missing_json, lesson, created in site_lessons:
            connection.execute(
                "INSERT INTO site_lessons (id, user_id, site_id, site_name, customer, customer_key, site_type, site_type_key, guide_passed, guide_json, guide_missing_json, lesson, day, created_at)"
                " VALUES (?, 'hilal', ?, ?, '', '', ?, ?, ?, ?, ?, ?, '2026-01-11', ?)",
                (lesson_id, f"site-{lesson_id}", name, site_type, site_type, passed, guide_json, missing_json, lesson, created),
            )
        connection.commit()


class TaskSlot:
    def __init__(
        self,
        table: dict[tuple[str, str], str],
        *,
        name: str = "fake local",
        correct: bool = True,
        delay: float = 0.0,
        error: str | None = None,
        answer: str | None = None,
    ) -> None:
        self.table = table
        self._name = name
        self.correct = correct
        self.delay = delay
        self.error = error
        self.answer = answer
        self.calls: list[tuple[str, str]] = []

    @property
    def name(self) -> str:
        return self._name

    def chat(self, messages: Any, tools: Any = None) -> SlotReply:
        return SlotReply(text="no")

    def embed(self, text: str) -> list[float] | None:
        return None

    def run_task(self, task: str, prompt: str) -> SlotReply:
        self.calls.append((task, prompt))
        if self.delay:
            time.sleep(self.delay)
        if self.error:
            raise SlotError(self.error)
        if self.answer is not None:
            return SlotReply(text=self.answer)
        if not self.correct:
            return SlotReply(text="wrong")
        return SlotReply(text=self.table.get((task, prompt), "wrong"))


def test_dataset_scrubs_private_data_and_splits_by_time(tmp_path: Path):
    path = tmp_path / "dataset.db"
    seed_logged_rows(path)
    data_dir = tmp_path / "dataset"
    manifest = build_dataset(path, data_dir)
    assert manifest["total_rows"] > 0
    assert set(manifest["counts"]) == {"route_pick", "lesson_pick", "judge_fail", "paste_sort"}
    for task in manifest["counts"]:
        counts = manifest["counts"][task]
        assert counts["total"] >= 4, task
        assert counts["train"] >= 1 and counts["test"] >= 1, task
        assert counts["train"] + counts["val"] + counts["test"] == counts["total"]
        assert (data_dir / task / "train.jsonl").is_file()
        assert (data_dir / task / "test.jsonl").is_file()
        train = load_split_rows(data_dir, task, "train")
        val = load_split_rows(data_dir, task, "val")
        test = load_split_rows(data_dir, task, "test")
        assert max(row["source_at"] for row in train) <= min(row["source_at"] for row in test)
        if val:
            assert max(row["source_at"] for row in train) <= min(row["source_at"] for row in val)
            assert max(row["source_at"] for row in val) <= min(row["source_at"] for row in test)

    # Secrets, emails, phones and passwords are gone from every saved row.
    joined = "\n".join(
        (data_dir / task / f"{split}.jsonl").read_text(encoding="utf-8")
        for task in manifest["counts"]
        for split in ("train", "val", "test")
    )
    for sensitive in (
        "owner@example.com",
        "maria@example.com",
        "416-555-0123",
        "416-555-0199",
        "sk-secret1234567890",
        "hunter2",
    ):
        assert sensitive not in joined
    assert "[email]" in joined
    assert "[phone]" in joined
    assert "[secret]" in joined
    scrubbed = scrub_text("api_key=abc123 password=hunter2 mail a@b.co phone 416-555-0100")
    assert "abc123" not in scrubbed and "hunter2" not in scrubbed
    assert "a@b.co" not in scrubbed and "416-555-0100" not in scrubbed
    assert "[secret]" in scrubbed and "[email]" in scrubbed and "[phone]" in scrubbed

    stats = dataset_stats(data_dir)
    assert stats["built"] is True
    assert stats["counts"] == manifest["counts"]
    # No dataset files exist before the build.
    empty = dataset_stats(tmp_path / "nothing")
    assert empty["built"] is False and empty["total_rows"] == 0


def test_promotion_rule_never_promotes_a_worse_model():
    assert promotion_passed(local_correct=6, borrowed_correct=5, local_ms=200, borrowed_ms=10, total=10)[0] is True
    assert promotion_passed(local_correct=4, borrowed_correct=6, local_ms=1, borrowed_ms=500, total=10)[0] is False
    assert promotion_passed(local_correct=5, borrowed_correct=5, local_ms=50, borrowed_ms=100, total=10)[0] is True
    assert promotion_passed(local_correct=5, borrowed_correct=5, local_ms=90, borrowed_ms=100, total=10)[0] is False
    assert promotion_passed(local_correct=0, borrowed_correct=0, local_ms=1, borrowed_ms=100, total=10)[0] is False
    assert promotion_passed(local_correct=0, borrowed_correct=0, local_ms=1, borrowed_ms=100, total=0)[0] is False


def test_eval_stores_numbers_and_worse_model_is_refused_then_revert_and_undo(tmp_path: Path):
    path = tmp_path / "eval.db"
    seed_logged_rows(path)
    data_dir = tmp_path / "data"
    manifest = build_dataset(path, data_dir)
    table: dict[tuple[str, str], str] = {}
    for task in manifest["counts"]:
        for row in load_split_rows(data_dir, task, "test"):
            table[(task, row["prompt"])] = row["expected"]
    artifact = tmp_path / "nexus-small.gguf"
    artifact.write_bytes(b"fake local weights for tests")

    # Worse model: local always wrong, borrowed always right -> not eligible.
    worse = run_eval(
        path,
        data_dir=data_dir,
        user_id="hilal",
        local_slot=TaskSlot(table, name="local model", correct=False),
        borrowed_slot=TaskSlot(table, name="NexusRoute", correct=True, delay=0.002),
        artifact_path=str(artifact),
    )
    assert worse["eligible"] is False
    assert worse["local_accuracy"] == 0.0
    assert worse["borrowed_accuracy"] == 1.0
    assert worse["local_cost_cents"] == 0
    assert worse["borrowed_cost_cents"] > 0
    for task in worse["tasks"]:
        assert task["local_cost_cents"] == 0
        assert task["passed"] is False
    with pytest.raises(LocalAiError):
        promote_local_model(path, "hilal", eval_id=worse["id"])
    config = read_local_ai_settings(path)
    assert all(value is False for value in config["tasks"].values())
    assert config["promoted_eval_id"] == ""

    # Tie on accuracy and clearly faster -> eligible and promoted.
    tied = run_eval(
        path,
        data_dir=data_dir,
        user_id="hilal",
        local_slot=TaskSlot(table, name="local model", correct=True, delay=0.0),
        borrowed_slot=TaskSlot(table, name="NexusRoute", correct=True, delay=0.004),
        artifact_path=str(artifact),
    )
    assert tied["eligible"] is True
    assert tied["local_accuracy"] == tied["borrowed_accuracy"]
    assert tied["local_ms"] < tied["borrowed_ms"]
    assert tied["eligible_tasks"] == ["route_pick", "lesson_pick", "judge_fail", "paste_sort"]
    assert len(LocalAiEvalStore(path).list_evals()) == 2

    promoted = promote_local_model(path, "hilal", eval_id=tied["id"])
    assert set(promoted["promoted_tasks"]) == set(tied["eligible_tasks"])
    settings = promoted["settings"]
    assert all(settings["tasks"][task] is True for task in tied["eligible_tasks"])
    assert settings["model_path"] == str(artifact)
    assert settings["promoted_eval_id"] == tied["id"]
    status = task_status(path)
    assert all(row["active_slot"] == "local" for row in status["tasks"])

    # Promote writes both the run log and the undo record.
    runs = RunLogStore(path).list_runs("hilal", kind="local_ai", limit=20)
    assert runs["count"] >= 1
    assert any(row["title"] == "Promote local model" for row in runs["items"])
    undo_rows = list_undo("hilal", path, limit=10)
    assert undo_rows and undo_rows[0]["entity_id"] == "local_ai_config"
    assert "Local AI" in undo_rows[0]["where"]

    # Existing undo puts the earlier switches back.
    undone = undo_action("hilal", path, undo_rows[0]["id"])
    assert undone["ok"] is True
    after_undo = read_local_ai_settings(path)
    assert all(value is False for value in after_undo["tasks"].values())
    assert after_undo["promoted_eval_id"] == ""

    # Promote again, then revert takes every task back to NexusRoute at once.
    promote_local_model(path, "hilal", eval_id=tied["id"])
    assert all(value is True for value in read_local_ai_settings(path)["tasks"].values())
    reverted = revert_local_model(path, "hilal")
    assert reverted["changed"] is True
    after_revert = read_local_ai_settings(path)
    assert all(value is False for value in after_revert["tasks"].values())
    assert after_revert["active_slot"] == "nexusroute"
    assert after_revert["promoted_eval_id"] == ""
    assert len(LocalAiEvalStore(path).list_evals()) == 2
    runs = RunLogStore(path).list_runs("hilal", kind="local_ai", limit=20)
    assert any(row["title"] == "Revert Local AI to NexusRoute" for row in runs["items"])
    undo_rows = list_undo("hilal", path, limit=10)
    assert undo_rows[0]["action"] == "Revert Local AI to NexusRoute"

    # A missing artifact is a plain refusal and changes nothing.
    artifact.unlink()
    with pytest.raises(LocalAiError, match="No model artifact found"):
        promote_local_model(path, "hilal", eval_id=tied["id"])


def test_local_slot_nothing_installed_plain_message_and_fallback_logs(tmp_path: Path):
    path = tmp_path / "slot.db"
    empty = LocalSlot(tmp_path / "missing-model.gguf")
    assert empty.installed is False
    chat_answer = empty.chat([{"role": "user", "content": "hello"}], [])
    assert "no local model installed" in chat_answer.text.lower()
    task_answer = empty.run_task("route_pick", "Build a site")
    assert "no local model installed" in task_answer.text.lower()

    artifact = tmp_path / "model.gguf"
    artifact.write_bytes(b"fake weights")
    borrowed = TaskSlot({}, name="NexusRoute", answer="site_build")
    broken = LocalSlot(
        artifact,
        task_runner=lambda task, prompt: (_ for _ in ()).throw(RuntimeError("runtime broke sk-secret1234567890")),
        fallback=borrowed,
        database_path=path,
        user_id="hilal",
    )
    assert broken.installed is True
    answer = broken.run_task("route_pick", "Build a site for Maple Bean")
    assert answer.text == "site_build"
    assert borrowed.calls[0][0] == "route_pick"
    runs = RunLogStore(path).list_runs("hilal", kind="local_ai", limit=10)
    assert runs["count"] == 1
    assert "fallback" in str(runs["items"][0]["title"]).lower()
    detail = RunLogStore(path).get_run(runs["items"][0]["id"], user_id="hilal")
    assert detail is not None
    assert "runtime broke" in detail["error"]
    assert "sk-secret1234567890" not in json.dumps(detail)

    # A working fake local model answers a task and refuses open chat.
    working = LocalSlot(
        artifact,
        task_runner=lambda task, prompt: SlotReply(text="email"),
        database_path=path,
        user_id="hilal",
    )
    assert working.run_task("route_pick", "Draft a message").text == "email"
    refuse = working.chat([{"role": "user", "content": "Tell me a story"}], [])
    assert "only handles" in refuse.text.lower()
    with pytest.raises(SlotError):
        working.run_task("open_chat", "hello")


def test_tasks_default_off_and_per_task_switch_routes_work(tmp_path: Path, monkeypatch):
    path = tmp_path / "switch.db"
    assert read_assistant_settings(path)["slot"] == "nexusroute"
    settings = read_local_ai_settings(path)
    assert settings["tasks"] == {
        "route_pick": False,
        "lesson_pick": False,
        "judge_fail": False,
        "paste_sort": False,
    }
    assert all(row["active_slot"] == "nexusroute" for row in task_status(path)["tasks"])

    class Gateway:
        def __init__(self) -> None:
            self.calls: list[dict[str, Any]] = []

        def reply(self, history: Any, *, context: str | None = None, max_tokens: int | None = None) -> Any:
            self.calls.append({"history": list(history), "context": context, "max_tokens": max_tokens})
            from app.services.model_gateway import ModelReply

            return ModelReply(text="site_build", source="model", routing={"provider": "fake"})

    gateway = Gateway()
    default = run_task_for_user(path, "hilal", "route_pick", "Build a site", gateway=gateway)
    assert default.text == "site_build"
    assert len(gateway.calls) == 1

    # Switch on, but no local model on disk: falls back quietly and logs it.
    write_local_ai_settings(path, tasks={"route_pick": True}, model_path=str(tmp_path / "missing.gguf"))
    fallback = run_task_for_user(path, "hilal", "route_pick", "Build another site", gateway=gateway)
    assert fallback.text == "site_build"
    assert len(gateway.calls) == 2
    runs = RunLogStore(path).list_runs("hilal", kind="local_ai", limit=10)
    assert any("fallback" in str(row["title"]).lower() for row in runs["items"])

    # Switch on with a working fake local slot uses local only for that task.
    artifact = tmp_path / "local.gguf"
    artifact.write_bytes(b"fake")
    write_local_ai_settings(path, tasks={"route_pick": True}, model_path=str(artifact))
    local = LocalSlot(
        artifact,
        task_runner=lambda task, prompt: SlotReply(text="other"),
        fallback=NexusRouteSlot(gateway),
        database_path=path,
        user_id="hilal",
    )
    monkeypatch.setattr(
        "app.services.local_ai.service.build_local_ai_task_slot",
        lambda *args, **kwargs: local,
    )
    enabled = run_task_for_user(path, "hilal", "route_pick", "Something else")
    assert enabled.text == "other"
    assert len(gateway.calls) == 2
    # Other tasks stay on NexusRoute.
    other = run_task_for_user(path, "hilal", "judge_fail", "Failed run", gateway=gateway)
    assert other.text == "site_build"
    assert len(gateway.calls) == 3


def test_local_ai_api_owner_only_build_eval_promote_revert(tmp_path: Path, monkeypatch):
    path = tmp_path / "api.db"
    data_dir = tmp_path / "data"
    monkeypatch.setattr(settings, "database_path", str(path))
    monkeypatch.setenv("NEXUS_LOCAL_AI_DATA_DIR", str(data_dir))
    seed_logged_rows(path)
    holder = {"user": AuthUser(id="alice", display_name="Alice", is_admin=False)}
    app.dependency_overrides[get_current_user] = lambda: holder["user"]
    client = TestClient(app)
    try:
        # Member can read task status only.
        member_tasks = client.get("/api/local-ai/tasks")
        assert member_tasks.status_code == 200, member_tasks.text
        assert all(row["enabled"] is False for row in member_tasks.json()["tasks"])
        assert client.get("/api/local-ai/dataset").status_code == 403
        assert client.get("/api/local-ai/settings").status_code == 403
        assert client.get("/api/local-ai/evals").status_code == 403
        assert client.post("/api/local-ai/dataset/build").status_code == 403
        assert client.put("/api/local-ai/settings", json={"tasks": {"route_pick": True}}).status_code == 403
        assert client.post("/api/local-ai/promote", json={}).status_code == 403
        assert client.post("/api/local-ai/revert").status_code == 403

        holder["user"] = AuthUser(id="hilal", display_name="Hilal", is_admin=True)
        assert client.get("/api/local-ai/dataset").json()["built"] is False
        assert client.get("/api/local-ai/settings").status_code == 200
        evals = client.get("/api/local-ai/evals")
        assert evals.status_code == 200 and evals.json()["count"] == 0

        # No eval / no artifact refusals are plain.
        no_eval = client.post("/api/local-ai/promote", json={})
        assert no_eval.status_code == 400
        assert "No eval run found" in no_eval.json()["detail"]
        assert client.get("/api/local-ai/evals/not-there").status_code == 404

        built = client.post("/api/local-ai/dataset/build")
        assert built.status_code == 200, built.text
        body = built.json()
        assert body["ok"] is True
        assert body["stats"]["built"] is True
        assert body["stats"]["total_rows"] > 0
        assert client.get("/api/local-ai/dataset").json()["counts"] == body["manifest"]["counts"]

        # Seed an eligible eval run with a fake local model and fake artifact.
        manifest = body["manifest"]
        table: dict[tuple[str, str], str] = {}
        for task in manifest["counts"]:
            for row in load_split_rows(data_dir, task, "test"):
                table[(task, row["prompt"])] = row["expected"]
        artifact = tmp_path / "trained.gguf"
        artifact.write_bytes(b"fake weights for tests")
        evaluated = run_eval(
            path,
            data_dir=data_dir,
            user_id="hilal",
            local_slot=TaskSlot(table, name="local model", correct=True, delay=0.0),
            borrowed_slot=TaskSlot(table, name="NexusRoute", correct=True, delay=0.004),
            artifact_path=str(artifact),
        )
        listed = client.get("/api/local-ai/evals")
        assert listed.status_code == 200
        assert listed.json()["count"] == 1
        detail = client.get(f"/api/local-ai/evals/{evaluated['id']}")
        assert detail.status_code == 200
        assert detail.json()["tasks"][0]["local_cost_cents"] == 0
        assert detail.json()["overall"]["borrowed_cost_cents"] > 0

        # Per-task switch via settings GET/PUT, then promote overrides passed tasks.
        switched = client.put("/api/local-ai/settings", json={"tasks": {"paste_sort": True}})
        assert switched.status_code == 200, switched.text
        assert switched.json()["tasks"]["paste_sort"] is True
        assert switched.json()["tasks"]["route_pick"] is False
        bad = client.put("/api/local-ai/settings", json={"tasks": {"not_a_task": True}})
        assert bad.status_code == 400 and "Unknown local AI task" in bad.json()["detail"]

        promoted = client.post("/api/local-ai/promote", json={"eval_id": evaluated["id"]})
        assert promoted.status_code == 200, promoted.text
        assert set(promoted.json()["promoted_tasks"]) == set(evaluated["eligible_tasks"])
        assert promoted.json()["settings"]["promoted_eval_id"] == evaluated["id"]
        assert all(row["enabled"] for row in client.get("/api/local-ai/tasks").json()["tasks"])

        reverted = client.post("/api/local-ai/revert")
        assert reverted.status_code == 200, reverted.text
        assert all(value is False for value in reverted.json()["settings"]["tasks"].values())
        assert client.get("/api/local-ai/evals").json()["count"] == 1
        assert client.get("/api/local-ai/evals/" + evaluated["id"]).status_code == 200
        holder["user"] = AuthUser(id="alice", display_name="Alice", is_admin=False)
        member_after = client.get("/api/local-ai/tasks").json()
        assert member_after["enabled_count"] == 0
        assert member_after["tasks"][0]["active_slot"] == "nexusroute"
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        client.close()
