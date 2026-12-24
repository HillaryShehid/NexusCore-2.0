"""Run log and learning: records, plain review, lessons, scope and secrets."""

from __future__ import annotations

from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient

from app.api.auth import AuthUser, get_current_user
from app.api.built_sites import get_built_site_store
from app.api.chat import get_gateway
from app.api.runs import get_run_lesson_store, get_run_log_store
from app.db import LOCAL_USER_ID, connect
from app.main import app, create_app
from app.services.auth_store import UserStore
from app.services.built_site_store import BuiltSiteStore
from app.services.clone_workers import CloneWorkerStore, run_clone_job
from app.services.long_jobs import LongJobStore, run_job
from app.services.money_guard import MoneyGuard
from app.services.run_log import (
    LESSON_CAP_PER_KIND,
    RunLessonStore,
    RunLogStore,
    build_review,
)
from app.services.site_review import SiteLessonStore
from tests.guide_fixture import GUIDE_SITE_HTML

UTC = timezone.utc


def _iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat(timespec="seconds")


def _steps(*keys: str) -> list[dict[str, str]]:
    return [{"key": key, "title": key.title()} for key in keys]


class FakeGateway:
    def __init__(self, replies: list[object]) -> None:
        self.replies = list(replies)
        self.calls: list[dict] = []

    def reply(
        self,
        history,
        *,
        context=None,
        image=None,
        skip_examples=False,
        compress_enabled=True,
        max_tokens=None,
        requested_model=None,
    ):
        from app.services.model_gateway import ModelReply

        self.calls.append(
            {"history": [dict(item) for item in history], "context": context}
        )
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        return ModelReply(
            text=str(reply),
            source="model",
            routing={"provider": "test-provider", "model": "test-model"},
        )


def _make_app(tmp_path: Path, gateway: FakeGateway | None = None):
    test_app = create_app([], auth_required=False)
    test_app.state.setup_token = ""
    database = tmp_path / "run-log-api.db"
    test_app.state.database_path = str(database)
    store = BuiltSiteStore(database)
    users = UserStore(database)
    test_app.dependency_overrides[get_built_site_store] = lambda: store
    test_app.dependency_overrides[get_run_log_store] = lambda: RunLogStore(database)
    test_app.dependency_overrides[get_run_lesson_store] = lambda: RunLessonStore(database)
    test_app.dependency_overrides[get_current_user] = lambda: AuthUser(
        id=LOCAL_USER_ID, display_name="Owner", is_admin=True
    )
    if gateway is not None:
        test_app.dependency_overrides[get_gateway] = lambda: gateway
    return test_app, database


def test_run_job_writes_success_and_failed_records_with_plain_review(tmp_path):
    path = tmp_path / "runs.db"
    jobs = LongJobStore(path)
    runs = RunLogStore(path)

    done_job = jobs.create_job(
        "alice", "site_build", "Alice bakery", steps=_steps("read", "guide", "save")
    )
    run_job(
        done_job["id"],
        "alice",
        {
            "read": lambda job, step: {"summary": "Brief ready."},
            "guide": lambda job, step: {"summary": "Guide check passed."},
            "save": lambda job, step: {"summary": "Site saved."},
        },
        database_path=path,
    )
    done_rows = runs.list_runs("alice")["items"]
    assert len(done_rows) == 1
    done = runs.get_run(done_rows[0]["id"])
    assert done is not None
    assert done["kind"] == "site_build"
    assert done["outcome"] == "succeeded"
    assert done["job_ref"] == done_job["id"]
    assert done["started_at"] and done["ended_at"]
    assert done["is_clone"] is False
    assert done["steps"]
    assert all(len(step["summary"]) <= 160 for step in done["steps"])
    assert "guide check passed" in done["review"].lower()
    assert "Lesson:" in done["review"]
    assert done["lesson"]
    assert done["cost_estimate_cents"] == 1

    failed_job = jobs.create_job(
        "alice", "site_build", "Alice failing site", steps=_steps("draft", "guide")
    )

    def fail_guide(job, step):
        raise ValueError("Guide check failed: missing legal page.")

    run_job(
        failed_job["id"],
        "alice",
        {
            "draft": lambda job, step: {"summary": "Draft done."},
            "guide": fail_guide,
        },
        database_path=path,
    )
    rows = runs.list_runs("alice")["items"]
    assert len(rows) == 2
    failed = next(row for row in rows if row["job_ref"] == failed_job["id"])
    detail = runs.get_run(failed["id"])
    assert detail is not None
    assert detail["outcome"] == "failed"
    assert "Guide check failed" in detail["error"]
    assert "Lesson:" in detail["review"]
    assert "guide check" in detail["lesson"].lower()
    failed_steps = [step for step in detail["steps"] if step["status"] == "failed"]
    assert failed_steps and "missing legal page" in failed_steps[0]["error"]


def test_blocked_money_guard_run_is_written(tmp_path):
    path = tmp_path / "blocked.db"
    guard = MoneyGuard(path)
    guard.set_limits(monthly_limit_cents=100, job_limit_cents=5)
    decision = guard.start(
        user_id="alice",
        kind="outbound_email",
        label="Send 9 outreach emails",
        estimate_cents=9,
        service="AgentMail",
        approve=False,
    )
    assert decision["run"] is False
    rows = RunLogStore(path).list_runs("alice")["items"]
    assert len(rows) == 1
    blocked = RunLogStore(path).get_run(rows[0]["id"])
    assert blocked is not None
    assert blocked["outcome"] == "blocked"
    assert blocked["kind"] == "email"
    assert blocked["error"]
    assert blocked["review"]
    assert "blocked" in blocked["review"].lower()
    assert "Lesson:" in blocked["review"]
    assert blocked["cost_estimate_cents"] == 9
    assert RunLogStore(path).stats("alice")["counts_by_outcome"] == {"blocked": 1}


def test_review_works_without_any_model_call(monkeypatch):
    calls: list[str] = []

    def fail_network(*args, **kwargs):  # pragma: no cover - guard
        calls.append("network")
        raise AssertionError("No model or network call is allowed for a plain review.")

    monkeypatch.setattr("httpx.AsyncClient.post", fail_network)
    monkeypatch.setattr("httpx.post", fail_network)
    steps = [
        {"key": "draft", "title": "Draft", "status": "done", "summary": "Draft done."},
        {
            "key": "guide",
            "title": "Guide check",
            "status": "failed",
            "summary": "",
            "error": "Missing real 3D product.",
        },
    ]
    review, lesson = build_review(
        "site_build", "failed", steps, "Guide check failed: missing real 3D product."
    )
    assert "What went wrong" in review
    assert "Guide check failed" in review
    assert "Lesson:" in review
    assert "guide check" in lesson.lower()
    assert calls == []

    ok_review, ok_lesson = build_review(
        "site_build",
        "succeeded",
        [
            {"key": "guide", "title": "Guide", "status": "done", "summary": "Guide check passed."}
        ],
        "",
    )
    assert "guide check passed" in ok_review.lower()
    assert ok_lesson
    stopped_review, stopped_lesson = build_review(
        "clone",
        "stopped",
        [{"key": "draft", "title": "Draft", "status": "done"}],
        "Budget ran out.",
        is_clone=True,
    )
    assert "budget" in stopped_review.lower()
    assert stopped_lesson


def test_lesson_dedupe_cap_hit_counter_and_mute(tmp_path):
    path = tmp_path / "lessons.db"
    lessons = RunLessonStore(path)
    first = lessons.remember("alice", "site_build", "Fix the guide check before saving.")
    assert first is not None
    again = lessons.remember("alice", "site_build", "  fix the GUIDE check before saving. ")
    assert again is not None
    assert again["id"] == first["id"]
    assert again["hit_count"] == 2
    assert len(lessons.list_lessons("alice")) == 1

    for index in range(LESSON_CAP_PER_KIND + 4):
        lessons.remember("alice", "site_build", f"Distinct site lesson {index}.")
    rows = lessons.list_lessons("alice")
    assert len(rows) == LESSON_CAP_PER_KIND
    assert all(row["lesson"] != "Fix the guide check before saving." for row in rows)

    # The hit counter rises when a lesson is fed into the next run.
    newest = rows[0]
    before = newest["hit_count"]
    served = lessons.relevant_lessons("alice", "site_build", limit=3, mark_used=True)
    assert len(served) == 3
    assert served[0]["id"] == newest["id"]
    assert served[0]["hit_count"] == before + 1
    stored = lessons.list_lessons("alice")[0]
    assert stored["hit_count"] == before + 1
    assert stored["last_used_at"]

    # A muted lesson is still listed for the owner but is not fed to a run.
    muted = lessons.set_lesson_muted(newest["id"], True)
    assert muted is not None and muted["muted"] is True
    fed = lessons.relevant_lessons("alice", "site_build", limit=3, mark_used=True)
    assert newest["id"] not in [row["id"] for row in fed]
    assert lessons.delete_lesson(newest["id"]) is True
    assert lessons.delete_lesson(newest["id"]) is False


def test_run_review_lessons_are_fed_into_next_site_build(tmp_path):
    gateway = FakeGateway([GUIDE_SITE_HTML, GUIDE_SITE_HTML])
    test_app, database = _make_app(tmp_path, gateway)
    lessons = RunLessonStore(database)
    lessons.remember(
        "local-owner",
        "site_build",
        "Run lesson: show the real product in the first screen.",
    )
    payload = {"prompt": "A coffee site", "preset": "restaurant"}
    with TestClient(test_app) as client:
        first = client.post("/api/built-sites", json=payload)
        assert first.status_code == 201, first.text
        runs = RunLogStore(database).list_runs("local-owner")["items"]
        assert len(runs) == 1
        run = RunLogStore(database).get_run(runs[0]["id"])
        assert run is not None
        assert run["kind"] == "site_build"
        assert run["outcome"] == "succeeded"
        assert run["review"]
        assert run["lesson"]

        prompt_text = gateway.calls[-1]["history"][-1]["content"]
        assert "Lessons from rejected sites and past runs" in prompt_text
        assert "Run lesson: show the real product in the first screen." in prompt_text
        served = [
            row
            for row in lessons.list_lessons("local-owner")
            if "show the real product" in row["lesson"]
        ]
        assert served and served[0]["hit_count"] == 2

        # The first build's own review lesson also goes into the next build.
        second = client.post("/api/built-sites", json=payload)
        assert second.status_code == 201, second.text
        second_prompt = gateway.calls[-1]["history"][-1]["content"]
        assert run["lesson"] in second_prompt
        # Site rejection lessons still use the same path.
        SiteLessonStore(database).add_lesson(
            "local-owner",
            site={"id": "old", "title": "Old"},
            customer="Old Customer",
            customer_key="old customer",
            site_type="Restaurant",
            site_type_key="restaurant",
            guide={"passed": False, "missing": ["Missing 3D."]},
            lesson="Rejection lesson: keep the hero bright.",
        )
        third = client.post("/api/built-sites", json=payload)
        assert third.status_code == 201, third.text
        third_prompt = gateway.calls[-1]["history"][-1]["content"]
        assert "Rejection lesson: keep the hero bright." in third_prompt
        assert "Run lesson: show the real product in the first screen." in third_prompt


def test_clone_worker_run_is_logged_as_a_clone_run(tmp_path):
    path = tmp_path / "clone-run.db"
    jobs = LongJobStore(path)
    clones = CloneWorkerStore(path)
    job = jobs.create_job("alice", "site_build", "Alice clone site", steps=_steps("read"))
    claimed = jobs.claim_next_job(
        worker_id="clone-alice", lease_seconds=60, kinds=("site_build",)
    )
    assert claimed is not None and claimed["id"] == job["id"]
    token = str(claimed["_lease_token"])
    now = datetime.now(UTC)
    clone = clones.create_clone(
        worker_id="clone-alice", owner_id="alice", job_name="Alice clone site", budget_cents=100
    )
    clones.mark_running(
        clone["id"],
        job_id=job["id"],
        user_id="alice",
        job_name="Alice clone site",
        lease_token=token,
        lease_expires_at=_iso(now + timedelta(seconds=60)),
    )
    result = run_clone_job(
        path,
        clone["id"],
        claimed,
        token,
        handlers_factory=lambda row: {
            "read": lambda job_row, step: {"summary": "Brief ready."}
        },
    )
    assert result is not None and result["outcome"] == "finished"
    runs = RunLogStore(path).list_runs("alice")["items"]
    assert len(runs) == 1
    run = RunLogStore(path).get_run(runs[0]["id"])
    assert run is not None
    assert run["kind"] == "clone"
    assert run["is_clone"] is True
    assert run["clone_id"] == clone["id"]
    assert run["outcome"] == "succeeded"
    assert run["cost_estimate_cents"] == 100
    assert "Clone run" in run["review"]
    # The lesson attaches to the underlying site_build kind for the next build.
    lesson_rows = RunLessonStore(path).list_lessons("alice")
    assert lesson_rows and lesson_rows[0]["job_kind"] == "site_build"


def test_run_api_scoping_stats_delete_and_mute_owner_only(tmp_path):
    path = tmp_path / "api-runs.db"
    store = RunLogStore(path)
    lessons = RunLessonStore(path)
    now = datetime.now(UTC)
    alice_run = store.record_job_run(
        "alice",
        {
            "id": "job-a",
            "user_id": "alice",
            "kind": "research_sweep",
            "name": "Alice research",
            "status": "finished",
            "steps": [
                {"key": "research", "title": "Find leads", "status": "done", "summary": "Found 2 leads."}
            ],
        },
        started_at=_iso(now - timedelta(days=2)),
        ended_at=_iso(now - timedelta(days=2, minutes=-1)),
        now=_iso(now),
    )
    old_run = store.record_run(
        "alice",
        "email",
        outcome="failed",
        job_ref="job-old",
        title="Old outreach",
        error="AgentMail is not configured.",
        started_at=_iso(now - timedelta(days=15)),
        ended_at=_iso(now - timedelta(days=15, minutes=-1)),
        now=_iso(now),
    )
    bob_run = store.record_run(
        "bob",
        "site_build",
        outcome="stopped",
        job_ref="job-b",
        title="Bob site",
        error="Stopped by choice.",
        started_at=_iso(now),
        ended_at=_iso(now),
        now=_iso(now),
    )
    assert alice_run and old_run and bob_run
    alice_lesson = lessons.remember("alice", "research", "Use a narrow search area.")
    bob_lesson = lessons.remember("bob", "site_build", "Bob private lesson.")
    assert alice_lesson and bob_lesson

    holder = {"user": AuthUser(id="alice", display_name="Alice")}
    app.dependency_overrides[get_run_log_store] = lambda: store
    app.dependency_overrides[get_run_lesson_store] = lambda: lessons
    app.dependency_overrides[get_current_user] = lambda: holder["user"]
    client = TestClient(app)
    try:
        listed = client.get("/api/runs")
        assert listed.status_code == 200, listed.text
        body = listed.json()
        assert body["all"] is False
        assert {item["id"] for item in body["items"]} == {alice_run["id"], old_run["id"]}
        detail = client.get(f"/api/runs/{alice_run['id']}")
        assert detail.status_code == 200, detail.text
        assert detail.json()["steps"][0]["summary"] == "Found 2 leads."
        assert detail.json()["review"]
        assert client.get(f"/api/runs/{bob_run['id']}").status_code == 404

        stats = client.get("/api/runs/stats")
        assert stats.status_code == 200, stats.text
        data = stats.json()
        assert data["days"] == 7
        assert data["total"] == 1
        assert data["windows"]["7"]["total"] == 1
        assert data["windows"]["30"]["total"] == 2
        assert data["counts_by_kind"] == {"research": 1}
        assert data["counts_by_outcome"] == {"succeeded": 1}
        assert data["windows"]["30"]["counts_by_outcome"] == {
            "succeeded": 1,
            "failed": 1,
        }

        own_lessons = client.get("/api/runs/lessons").json()["items"]
        assert alice_lesson["id"] in [row["id"] for row in own_lessons]
        assert all(row["user_id"] == "alice" for row in own_lessons)
        assert bob_lesson["id"] not in [row["id"] for row in own_lessons]
        assert (
            client.delete(f"/api/runs/lessons/{alice_lesson['id']}").status_code == 403
        )
        assert (
            client.patch(
                f"/api/runs/lessons/{alice_lesson['id']}", json={"muted": True}
            ).status_code
            == 403
        )

        holder["user"] = AuthUser(id="owner", display_name="Owner", is_admin=True)
        all_runs = client.get("/api/runs").json()
        assert all_runs["all"] is True
        assert len(all_runs["items"]) == 3
        assert client.get(f"/api/runs/{bob_run['id']}").status_code == 200
        assert client.get("/api/runs/stats?days=30").json()["total"] == 3
        all_lessons = client.get("/api/runs/lessons").json()["items"]
        all_ids = {row["id"] for row in all_lessons}
        assert {alice_lesson["id"], bob_lesson["id"]} <= all_ids
        assert {row["user_id"] for row in all_lessons} == {"alice", "bob"}
        muted = client.patch(
            f"/api/runs/lessons/{bob_lesson['id']}", json={"muted": True}
        )
        assert muted.status_code == 200, muted.text
        assert muted.json()["muted"] is True
        unmuted = client.patch(
            f"/api/runs/lessons/{bob_lesson['id']}", json={"muted": False}
        )
        assert unmuted.json()["muted"] is False
        deleted = client.delete(f"/api/runs/lessons/{alice_lesson['id']}")
        assert deleted.status_code == 204
        assert client.delete(f"/api/runs/lessons/{alice_lesson['id']}").status_code == 404
    finally:
        app.dependency_overrides.pop(get_run_log_store, None)
        app.dependency_overrides.pop(get_run_lesson_store, None)
        app.dependency_overrides.pop(get_current_user, None)
        client.close()


def test_secrets_and_full_pages_are_never_stored(tmp_path):
    path = tmp_path / "secrets.db"
    store = RunLogStore(path)
    run = store.record_run(
        "alice",
        "site_build",
        outcome="failed",
        job_ref="job-secret",
        title="Secret test",
        steps=[
            {
                "key": "draft",
                "title": "Draft",
                "status": "failed",
                "summary": "api_key=supersecretvalue failed",
                "error": "Authorization: Bearer sk-live-secret123456789",
            }
        ],
        error="Provider failed with sk-live-secret123456789 and api_key=supersecretvalue",
        summary="<html><body><script>secret page</script></body></html>",
    )
    assert run is not None
    with closing(connect(path)) as connection:
        raw_row = connection.execute(
            "SELECT * FROM run_log WHERE id = ?", (run["id"],)
        ).fetchone()
        raw_lessons = connection.execute("SELECT * FROM run_lessons").fetchall()
    dumped = " ".join(str(value) for value in dict(raw_row).values())
    dumped += " " + " ".join(
        " ".join(str(value) for value in dict(row).values()) for row in raw_lessons
    )
    assert "sk-live-secret" not in dumped
    assert "supersecretvalue" not in dumped
    assert "secret page" not in dumped
    assert "[redacted]" in dumped
    detail = store.get_run(run["id"], include_all=True)
    assert detail is not None
    assert len(detail["error"]) <= 240
    assert len(detail["review"]) <= 420
    assert all(len(step["summary"]) <= 160 for step in detail["steps"])
