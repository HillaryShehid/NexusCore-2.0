"""Background worker: claims, leases, stale recovery, restart, account limit, retry."""

from __future__ import annotations

import time
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from app.api.auth import AuthUser, get_current_user
from app.api.jobs import get_long_job_store
from app.db import connect
from app.main import app
from app.services.long_job_worker import process_long_jobs_once
from app.services.long_jobs import LongJobStore, TemporaryStepError

UTC = timezone.utc


def _steps(count: int) -> list[dict[str, str]]:
    return [{"key": f"s{index}", "title": f"Step {index + 1}"} for index in range(count)]


def _stamp(value: datetime) -> str:
    return value.astimezone(UTC).isoformat(timespec="seconds")


def _raw_update(path: Path, sql: str, params: tuple) -> None:
    with closing(connect(path)) as connection:
        connection.execute(sql, params)
        connection.commit()


def _force_due(path: Path, job_id: str) -> None:
    _raw_update(
        path,
        "UPDATE long_jobs SET next_attempt_at = ? WHERE id = ?",
        ("2000-01-01T00:00:00+00:00", job_id),
    )


def _handlers(calls: list[str], *, fail_key: str | None = None):
    def handler(job_row, step):
        calls.append(step["key"])
        if fail_key == step["key"]:
            raise ValueError("The source page is missing. Add the lead again.")
        return {"result": {"key": step["key"]}, "summary": f"{step['key']} done"}

    return handler


def test_claim_and_lease_block_a_second_worker_and_renew(tmp_path: Path):
    path = tmp_path / "jobs.db"
    store = LongJobStore(path)
    job = store.create_job("alice", "site_build", "Bakery site", steps=_steps(2))
    start = datetime(2026, 12, 22, 12, 0, 0, tzinfo=UTC)

    claimed = store.claim_next_job(
        worker_id="worker-a", lease_seconds=60, now=_stamp(start)
    )
    assert claimed is not None
    assert claimed["id"] == job["id"]
    assert claimed["status"] == "running"
    assert claimed["worker_id"] == "worker-a"
    assert claimed["lease_expires_at"] == _stamp(start + timedelta(seconds=60))
    token = str(claimed["_lease_token"])
    assert token

    # The same job is not handed to a second worker while the lease is fresh.
    second = store.claim_next_job(
        worker_id="worker-b",
        lease_seconds=60,
        now=_stamp(start + timedelta(seconds=10)),
    )
    assert second is None

    # Only the holder's token can renew the lease.
    assert (
        store.renew_lease(
            job["id"],
            "not-the-token",
            lease_seconds=60,
            now=_stamp(start + timedelta(seconds=20)),
        )
        is False
    )
    assert (
        store.renew_lease(
            job["id"],
            token,
            lease_seconds=60,
            now=_stamp(start + timedelta(seconds=20)),
        )
        is True
    )
    renewed = store.get_job(job["id"], "alice")
    assert renewed is not None
    assert renewed["status"] == "running"
    assert renewed["lease_expires_at"] == _stamp(start + timedelta(seconds=80))


def test_lease_is_renewed_while_a_step_runs(tmp_path: Path):
    path = tmp_path / "jobs.db"
    store = LongJobStore(path)
    job = store.create_job("alice", "contact_sweep", "Contacts", steps=_steps(1))
    seen: list[tuple[str, str]] = []

    def handler(job_row, step):
        first = str((store.get_job(job["id"], "alice") or {}).get("lease_expires_at") or "")
        time.sleep(1.1)
        second = str((store.get_job(job["id"], "alice") or {}).get("lease_expires_at") or "")
        seen.append((first, second))
        return {"result": {"ok": True}, "summary": "Done"}

    process_long_jobs_once(
        path,
        worker_id="worker-a",
        handlers_factory=lambda _job: {"*": handler},
        lease_seconds=5,
        renew_interval=0.05,
    )
    assert len(seen) == 1
    first, second = seen[0]
    assert first and second
    assert second > first
    finished = store.get_job(job["id"], "alice")
    assert finished is not None and finished["status"] == "finished"


def test_stale_lease_goes_back_to_paused_and_can_be_claimed_again(tmp_path: Path):
    path = tmp_path / "jobs.db"
    store = LongJobStore(path)
    job = store.create_job("alice", "research_sweep", "Sweep", steps=_steps(2))
    start = datetime(2026, 12, 22, 12, 0, 0, tzinfo=UTC)

    claimed = store.claim_next_job(
        worker_id="worker-a", lease_seconds=30, now=_stamp(start)
    )
    assert claimed is not None
    store.mark_step_done(job["id"], "alice", index=0, result={"ok": True}, summary="One")

    # A fresh lease is left alone.
    assert store.recover_stalled(set(), now=_stamp(start + timedelta(seconds=10))) == 0
    assert (store.get_job(job["id"], "alice") or {})["status"] == "running"

    # After the timeout the job comes back as Paused with its saved step.
    later = _stamp(start + timedelta(seconds=45))
    assert store.recover_stalled(set(), now=later) == 1
    paused = store.get_job(job["id"], "alice")
    assert paused is not None
    assert paused["status"] == "paused"
    assert paused["worker_id"] == ""
    assert paused["lease_expires_at"] is None
    assert paused["next_attempt_at"] == later
    assert paused["steps_done"] == 1
    assert paused["steps"][0]["status"] == "done"
    assert "worker stopped" in paused["error"].lower()

    # Another worker can claim it after the timeout and continues from step 2.
    reclaimed = store.claim_next_job(
        worker_id="worker-b",
        lease_seconds=30,
        now=_stamp(start + timedelta(seconds=46)),
    )
    assert reclaimed is not None
    assert reclaimed["id"] == job["id"]
    assert reclaimed["worker_id"] == "worker-b"


def test_job_survives_a_simulated_restart_as_paused_and_finishes_from_saved_steps(
    tmp_path: Path,
):
    path = tmp_path / "jobs.db"
    store = LongJobStore(path)
    job = store.create_job("alice", "site_build", "Bakery site", steps=_steps(3))
    store.mark_step_done(job["id"], "alice", index=0, result={"brief": "ready"}, summary="One")
    claimed = store.claim_next_job(worker_id="old-worker", lease_seconds=90)
    assert claimed is not None

    # A new process has no live worker. Startup recovery brings the running job
    # back as Paused with the saved step still in place.
    restarted = LongJobStore(path)
    assert restarted.recover_on_startup() == 1
    paused = restarted.get_job(job["id"], "alice")
    assert paused is not None
    assert paused["status"] == "paused"
    assert paused["steps_done"] == 1
    assert paused["steps"][0]["result"] == {"brief": "ready"}
    assert paused["worker_id"] == ""
    assert paused["lease_expires_at"] is None
    assert paused["next_attempt_at"] is not None
    assert "restarted" in paused["error"].lower()

    # The worker picks it up and never repeats the finished step.
    calls: list[str] = []
    _force_due(path, job["id"])
    process_long_jobs_once(
        path,
        worker_id="new-worker",
        handlers_factory=lambda _job: {
            f"s{index}": _handlers(calls) for index in range(3)
        },
    )
    finished = restarted.get_job(job["id"], "alice")
    assert calls == ["s1", "s2"]
    assert finished is not None
    assert finished["status"] == "finished"
    assert finished["steps_done"] == 3


def test_one_job_at_a_time_per_account_but_other_accounts_can_run(tmp_path: Path):
    path = tmp_path / "jobs.db"
    store = LongJobStore(path)
    start = datetime(2026, 12, 22, 12, 0, 0, tzinfo=UTC)
    first = store.create_job("alice", "contact_sweep", "Alice one", steps=_steps(1))
    second = store.create_job("alice", "contact_sweep", "Alice two", steps=_steps(1))
    bob = store.create_job("bob", "contact_sweep", "Bob one", steps=_steps(1))
    _raw_update(
        path,
        "UPDATE long_jobs SET updated_at = ? WHERE id = ?",
        (_stamp(start), first["id"]),
    )
    _raw_update(
        path,
        "UPDATE long_jobs SET updated_at = ? WHERE id = ?",
        (_stamp(start + timedelta(seconds=1)), second["id"]),
    )
    _raw_update(
        path,
        "UPDATE long_jobs SET updated_at = ? WHERE id = ?",
        (_stamp(start + timedelta(seconds=2)), bob["id"]),
    )

    claimed = store.claim_next_job(worker_id="w1", lease_seconds=60, now=_stamp(start))
    assert claimed is not None and claimed["id"] == first["id"]

    # Alice's second job is blocked, but Bob's job can run at the same time.
    other_account = store.claim_next_job(
        worker_id="w2", lease_seconds=60, now=_stamp(start)
    )
    assert other_account is not None and other_account["id"] == bob["id"]
    assert (
        store.claim_next_job(worker_id="w3", lease_seconds=60, now=_stamp(start))
        is None
    )

    # When Alice's first job finishes, her second one becomes claimable.
    store.mark_step_done(first["id"], "alice", index=0, result={"ok": True}, summary="Done")
    store.finish_job(first["id"], "alice")
    next_job = store.claim_next_job(
        worker_id="w4", lease_seconds=60, now=_stamp(start)
    )
    assert next_job is not None and next_job["id"] == second["id"]


def test_temporary_failure_backs_off_retries_then_pauses(tmp_path: Path):
    path = tmp_path / "jobs.db"
    store = LongJobStore(path)
    job = store.create_job("alice", "outreach_batch", "Batch", steps=_steps(2))
    calls: list[str] = []
    attempts: dict[str, int] = {}

    def handler(job_row, step):
        calls.append(step["key"])
        if step["key"] == "s1":
            attempts["s1"] = attempts.get("s1", 0) + 1
            raise TemporaryStepError("Provider timed out. Try again.")
        return {"result": {"key": step["key"]}, "summary": "s0 done"}

    handlers_factory = lambda _job: {
        f"s{index}": handler for index in range(2)
    }

    # First try: step 0 finishes, step 1 backs off and the job waits as Paused.
    process_long_jobs_once(
        path,
        worker_id="worker-a",
        handlers_factory=handlers_factory,
        retry_base_seconds=5,
        retry_max_seconds=60,
    )
    waiting = store.get_job(job["id"], "alice")
    assert waiting is not None
    assert waiting["status"] == "paused"
    assert waiting["steps_done"] == 1
    assert waiting["steps"][1]["status"] == "pending"
    assert waiting["steps"][1]["attempts"] == 1
    assert waiting["next_attempt_at"] is not None
    assert waiting["next_attempt_at"] > str(waiting["updated_at"])
    delay = datetime.fromisoformat(waiting["next_attempt_at"]) - datetime.fromisoformat(
        str(waiting["updated_at"])
    )
    assert timedelta(seconds=3) <= delay <= timedelta(seconds=6)
    assert "temporary" in waiting["error"].lower()

    # Before its retry time, no worker claims it.
    before_due = process_long_jobs_once(path, worker_id="worker-b")
    assert before_due == []

    # Retry two more times with a growing backoff, then stop as Paused.
    for expected in (2, 3):
        _force_due(path, job["id"])
        process_long_jobs_once(
            path,
            worker_id="worker-b",
            handlers_factory=handlers_factory,
            retry_base_seconds=5,
            retry_max_seconds=60,
            max_attempts=3,
        )
        state = store.get_job(job["id"], "alice")
        assert state is not None
        assert state["status"] == "paused"
        assert state["steps"][1]["attempts"] == expected
        if expected == 2:
            assert state["steps"][1]["status"] == "pending"
            assert state["next_attempt_at"] is not None
        else:
            assert state["steps"][1]["status"] == "failed"
            assert state["next_attempt_at"] is None
            assert state["failed_step"] == 1
            assert "Provider timed out. Try again." in state["error"]
            assert "3 tries" in state["error"]

    # A real pause never loops: no worker can pick it up again.
    assert process_long_jobs_once(path, worker_id="worker-c") == []
    assert calls == ["s0", "s1", "s1", "s1"]


def test_background_setting_is_per_account_and_on_by_default(tmp_path: Path):
    path = tmp_path / "jobs.db"
    store = LongJobStore(path)
    assert store.background_enabled("alice") is True
    assert store.set_background_enabled("alice", False) is False
    assert store.background_enabled("alice") is False
    assert store.background_enabled("bob") is True

    job = store.create_job("alice", "contact_sweep", "Contacts", steps=_steps(1))
    calls: list[str] = []
    assert (
        process_long_jobs_once(
            path,
            worker_id="worker-a",
            handlers_factory=lambda _job: {"*": _handlers(calls)},
        )
        == []
    )
    assert calls == []
    still = store.get_job(job["id"], "alice")
    assert still is not None and still["status"] == "running"
    assert still["worker_id"] == ""
    assert still["tab_closed_label"] == ""

    store.set_background_enabled("alice", True)
    results = process_long_jobs_once(
        path,
        worker_id="worker-a",
        handlers_factory=lambda _job: {"*": _handlers(calls)},
    )
    assert len(results) == 1
    finished = results[0]
    assert finished is not None and finished["status"] == "finished"
    assert calls == ["s0"]


def test_jobs_api_exposes_background_setting_and_run_label(tmp_path: Path):
    path = tmp_path / "api-jobs.db"
    store = LongJobStore(path)
    job = store.create_job("alice", "clone_3d", "3D build", steps=_steps(2))
    holder = {"user": AuthUser(id="alice", display_name="Alice")}
    app.dependency_overrides[get_long_job_store] = lambda: store
    app.dependency_overrides[get_current_user] = lambda: holder["user"]
    client = TestClient(app)
    try:
        initial = client.get("/api/jobs/settings")
        assert initial.status_code == 200, initial.text
        assert initial.json() == {"run_in_background": True}

        saved = client.put("/api/jobs/settings", json={"run_in_background": False})
        assert saved.status_code == 200, saved.text
        assert saved.json() == {"run_in_background": False}
        assert client.get("/api/jobs/settings").json() == {"run_in_background": False}

        listed = client.get("/api/jobs")
        assert listed.status_code == 200, listed.text
        row = listed.json()["items"][0]
        assert row["id"] == job["id"]
        assert row["run_in_background"] is False
        assert row["tab_closed_label"] == ""
        assert "last_step_at" in row

        client.put("/api/jobs/settings", json={"run_in_background": True})
        running = client.get(f"/api/jobs/{job['id']}").json()
        assert running["run_in_background"] is True
        assert running["tab_closed_label"] == "Running without the tab open"
    finally:
        app.dependency_overrides.pop(get_long_job_store, None)
        app.dependency_overrides.pop(get_current_user, None)
