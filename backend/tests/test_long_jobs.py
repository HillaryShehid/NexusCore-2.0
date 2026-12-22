"""Long jobs: step saving, resume, stop, duplicate outreach guard, scoping."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.api.auth import AuthUser, get_current_user
from app.api.jobs import get_long_job_store
from app.main import app
from app.services.long_job_runners import build_handlers
from app.services.long_jobs import LongJobStore, run_job
from app.services.researcher_store import ResearcherStore


def _steps(count: int) -> list[dict[str, str]]:
    return [
        {"key": f"s{index}", "title": f"Step {index + 1}"} for index in range(count)
    ]


def test_step_saving_keeps_result_small_and_never_saves_page_html(tmp_path: Path):
    store = LongJobStore(tmp_path / "jobs.db")
    job = store.create_job(
        "alice",
        "site_build",
        "Bakery site",
        prompt="Build a bakery site",
        customer="Northwind Bakery",
        steps=_steps(3),
    )
    store.mark_step_done(
        job["id"],
        "alice",
        index=0,
        result={
            "summary": "draft ready",
            "html": "<!DOCTYPE html><html><body>" + "x" * 5000 + "</body></html>",
            "chars": 5000,
        },
        summary="Page draft ready.",
    )
    saved = store.get_job(job["id"], "alice")
    assert saved is not None
    assert saved["steps_done"] == 1
    assert saved["progress_label"] == "Running step 2 of 3"
    step = saved["steps"][0]
    assert step["status"] == "done"
    assert step["summary"] == "Page draft ready."
    assert step["result"]["chars"] == 5000
    assert "<html" not in str(step["result"]).lower()
    assert "x" * 1000 not in str(step["result"])
    assert saved["customer"] == "Northwind Bakery"
    assert saved["kind_label"] == "Site build"


def test_run_job_resumes_at_next_unfinished_step_without_repeating(tmp_path: Path):
    path = tmp_path / "jobs.db"
    store = LongJobStore(path)
    job = store.create_job("alice", "research_sweep", "Sweep", steps=_steps(4))
    # Steps 0 and 1 already finished before a crash/closed tab.
    store.mark_step_done(job["id"], "alice", index=0, result={"ok": True}, summary="One")
    store.mark_step_done(job["id"], "alice", index=1, result={"ok": True}, summary="Two")
    calls: list[str] = []

    def handler(job_row, step):
        calls.append(step["key"])
        return {"result": {"key": step["key"]}, "summary": f"{step['key']} done"}

    finished = run_job(
        job["id"],
        "alice",
        {f"s{index}": handler for index in range(4)},
        database_path=path,
    )
    assert calls == ["s2", "s3"]
    assert finished is not None
    assert finished["status"] == "finished"
    assert finished["steps_done"] == 4
    assert finished["progress_label"] == "Finished 4 of 4"


def test_real_failure_pauses_with_plain_reason_and_retries_alone(tmp_path: Path):
    path = tmp_path / "jobs.db"
    store = LongJobStore(path)
    job = store.create_job("alice", "contact_sweep", "Contacts", steps=_steps(3))
    calls: list[str] = []
    fail = {"enabled": True}

    def handler(job_row, step):
        calls.append(step["key"])
        if step["key"] == "s1" and fail["enabled"]:
            raise ValueError("The source page is missing. Add the lead again.")
        return {"result": {"key": step["key"]}, "summary": f"{step['key']} done"}

    paused = run_job(
        job["id"],
        "alice",
        {f"s{index}": handler for index in range(3)},
        database_path=path,
    )
    assert calls == ["s0", "s1"]
    assert paused is not None
    assert paused["status"] == "paused"
    assert paused["progress_label"] == "Paused after step 1 of 3"
    assert paused["failed_step"] == 1
    assert paused["error"] == "The source page is missing. Add the lead again."
    assert paused["next_attempt_at"] is None
    assert paused["steps"][1]["error"] == "The source page is missing. Add the lead again."

    fail["enabled"] = False
    retried = store.retry_step(job["id"], "alice", 1)
    assert retried is not None and retried["status"] == "running"
    finished = run_job(
        job["id"],
        "alice",
        {f"s{index}": handler for index in range(3)},
        database_path=path,
    )
    assert calls == ["s0", "s1", "s1", "s2"]
    assert finished is not None
    assert finished["status"] == "finished"
    assert finished["steps_done"] == 3


def test_stop_pauses_after_current_step_and_resume_keeps_steps(tmp_path: Path):
    path = tmp_path / "jobs.db"
    store = LongJobStore(path)
    job = store.create_job("alice", "clone_3d", "3D build", steps=_steps(3))
    calls: list[str] = []

    def stopping_handler(job_row, step):
        calls.append(step["key"])
        store.request_stop(job["id"], "alice")
        return {"result": {"key": step["key"]}, "summary": f"{step['key']} done"}

    paused = run_job(
        job["id"],
        "alice",
        {"*": stopping_handler},
        database_path=path,
    )
    assert calls == ["s0"]
    assert paused is not None
    assert paused["status"] == "paused"
    assert paused["steps_done"] == 1
    assert paused["progress_label"] == "Paused after step 1 of 3"
    assert paused["steps"][0]["status"] == "done"

    store.resume_job(job["id"], "alice")

    def normal_handler(job_row, step):
        calls.append(step["key"])
        return {"result": {"key": step["key"]}, "summary": f"{step['key']} done"}

    finished = run_job(
        job["id"],
        "alice",
        {"*": normal_handler},
        database_path=path,
    )
    assert calls == ["s0", "s1", "s2"]
    assert finished is not None
    assert finished["status"] == "finished"
    assert finished["steps_done"] == 3


def test_resumed_outreach_never_emails_same_business_twice(tmp_path: Path):
    path = tmp_path / "outreach.db"
    store = LongJobStore(path)
    researcher = ResearcherStore(path)
    lead = researcher.create_lead(
        "alice",
        {
            "name": "Northwind Bakery",
            "email": "hello@northwind.test",
            "phone": "+1 416 555 0100",
            "website_status": "none",
        },
        company_id=None,
        query="bakeries in Toronto",
        niche="bakeries",
        place="Toronto",
    )
    researcher.update_lead("alice", lead["id"], status="approved")
    job = store.create_job(
        "alice",
        "outreach_batch",
        "Outreach: Northwind Bakery",
        customer="Northwind Bakery",
        steps=[
            {
                "key": f"outreach:{lead['id']}",
                "title": "Email Northwind Bakery",
                "dedupe_key": "hello@northwind.test",
            },
            {
                "key": f"outreach:{lead['id']}",
                "title": "Email Northwind Bakery again",
                "dedupe_key": "hello@northwind.test",
            },
        ],
        meta={"lead_ids": [lead["id"]]},
    )
    sent: list[dict] = []

    def fake_mailer(*, recipients, subject, body):
        sent.append({"recipients": recipients, "subject": subject})
        return {"message_id": "msg-1", "thread_id": "thread-1"}

    handlers = build_handlers(job["id"], "alice", path, mailer=fake_mailer)
    base = handlers["*"]

    def stop_after_first(job_row, step):
        outcome = base(job_row, step)
        if step["index"] == 0:
            store.request_stop(job["id"], "alice")
        return outcome

    paused = run_job(
        job["id"],
        "alice",
        {"*": stop_after_first},
        database_path=path,
    )
    assert paused is not None
    assert paused["status"] == "paused"
    assert paused["steps_done"] == 1
    assert len(sent) == 1

    store.resume_job(job["id"], "alice")
    finished = run_job(
        job["id"],
        "alice",
        build_handlers(job["id"], "alice", path, mailer=fake_mailer),
        database_path=path,
    )
    assert finished is not None
    assert finished["status"] == "finished"
    assert finished["steps_done"] == 2
    assert len(sent) == 1
    assert "already emailed" in str(finished["steps"][1]["summary"]).lower()


def test_jobs_are_scoped_per_account_and_owner_sees_all_with_count(tmp_path: Path):
    path = tmp_path / "api-jobs.db"
    store = LongJobStore(path)
    alice_job = store.create_job("alice", "site_build", "Alice site", steps=_steps(1))
    bob_job = store.create_job("bob", "outreach_batch", "Bob outreach", steps=_steps(1))
    holder = {"user": AuthUser(id="alice", display_name="Alice")}
    app.dependency_overrides[get_long_job_store] = lambda: store
    app.dependency_overrides[get_current_user] = lambda: holder["user"]
    client = TestClient(app)
    try:
        own = client.get("/api/jobs?scope=builder")
        assert own.status_code == 200, own.text
        body = own.json()
        assert body["count"] == 1
        assert [item["id"] for item in body["items"]] == [alice_job["id"]]

        other = client.get(f"/api/jobs/{bob_job['id']}")
        assert other.status_code == 404
        assert client.post(f"/api/jobs/{bob_job['id']}/stop").status_code == 404
        assert client.post(f"/api/jobs/{bob_job['id']}/resume").status_code == 404
        assert client.delete(f"/api/jobs/{bob_job['id']}").status_code == 404

        holder["user"] = AuthUser(id="bob", display_name="Bob")
        bob_list = client.get("/api/jobs")
        assert bob_list.status_code == 200
        assert bob_list.json()["count"] == 1
        assert bob_list.json()["items"][0]["id"] == bob_job["id"]

        holder["user"] = AuthUser(id="owner", display_name="Owner", is_admin=True)
        all_jobs = client.get("/api/jobs")
        assert all_jobs.status_code == 200
        data = all_jobs.json()
        assert data["all"] is True
        assert data["count"] == 2
        assert data["total"] == 2
        assert {item["id"] for item in data["items"]} == {
            alice_job["id"],
            bob_job["id"],
        }
    finally:
        app.dependency_overrides.pop(get_long_job_store, None)
        app.dependency_overrides.pop(get_current_user, None)
