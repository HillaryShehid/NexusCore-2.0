"""Clone workers: parallel scope, cap, budget, cleanup, kill and account isolation."""

from __future__ import annotations

import threading
import time
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from app.api.auth import AuthUser, get_current_user
from app.api.jobs import get_clone_worker_store, get_long_job_store
from app.db import connect
from app.main import app
from app.services.clone_workers import (
    BUDGET_MESSAGE,
    CloneWorkerStore,
    spawn_clone_workers,
)
from app.services.long_jobs import LongJobStore
from app.services.long_job_worker import run_long_job_worker
from app.services.memory_store import MemoryStore
from app.services.money_guard import MoneyGuard

UTC = timezone.utc


def _stamp(value: datetime) -> str:
    return value.astimezone(UTC).isoformat(timespec="seconds")


def _raw_update(path: Path, sql: str, params: tuple = ()) -> None:
    with closing(connect(path)) as connection:
        connection.execute(sql, params)
        connection.commit()


def _steps(*keys: str) -> list[dict[str, str]]:
    return [{"key": key, "title": key.title()} for key in keys]


def _ok_handler(calls: list[tuple[str, str]]):
    def handler(job_row, step):
        calls.append((str(job_row["id"]), str(job_row["user_id"])))
        return {"result": {"ok": True}, "summary": f"{step['key']} done"}

    return {"*": handler}


def _wait_for(predicate, timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return bool(predicate())


def _make_older(path: Path, job_id: str) -> None:
    _raw_update(
        path,
        "UPDATE long_jobs SET updated_at = ? WHERE id = ?",
        ("2000-01-01T00:00:00+00:00", job_id),
    )


def _app_settings_rows(path: Path) -> list[tuple[str, str]]:
    with closing(connect(path)) as connection:
        rows = connection.execute(
            "SELECT name, value FROM app_settings ORDER BY name"
        ).fetchall()
    return [(str(row["name"]), str(row["value"])) for row in rows]


def test_background_worker_loop_starts_clones_before_the_main_job(
    tmp_path: Path, monkeypatch
):
    path = tmp_path / "loop.db"
    calls: list[str] = []

    def fake_spawn(database_path, **kwargs):
        calls.append("clone")
        return []

    def fake_main(database_path, **kwargs):
        calls.append("main")
        return []

    monkeypatch.setattr(
        "app.services.clone_workers.spawn_clone_workers", fake_spawn
    )
    monkeypatch.setattr(
        "app.services.long_job_worker.process_long_jobs_once", fake_main
    )
    stop = threading.Event()
    thread = threading.Thread(
        target=run_long_job_worker,
        args=(stop, path),
        kwargs={"interval": 0.05},
        daemon=True,
    )
    thread.start()
    try:
        assert _wait_for(lambda: "clone" in calls and "main" in calls)
    finally:
        stop.set()
        thread.join(timeout=2)
    assert calls.index("clone") < calls.index("main")


def test_clones_start_only_for_real_parallel_build_work(tmp_path: Path):
    path = tmp_path / "clones.db"
    store = LongJobStore(path)
    clone_store = CloneWorkerStore(path)
    alice_one = store.create_job("alice", "site_build", "Alice one", steps=_steps("read"))
    alice_two = store.create_job("alice", "site_build", "Alice two", steps=_steps("read"))

    # Two builds for one account are not parallel work because one job runs
    # at a time for that account.
    assert (
        spawn_clone_workers(
            path,
            handlers_factory=lambda job: _ok_handler([]),
            start_threads=False,
        )
        == []
    )
    assert clone_store.count_active() == 0

    # A ready build for a second account is real parallel work.
    bob = store.create_job("bob", "site_build", "Bob site", steps=_steps("read"))
    calls: list[tuple[str, str]] = []
    spawned = spawn_clone_workers(
        path,
        handlers_factory=lambda job: _ok_handler(calls),
        start_threads=False,
    )
    assert len(spawned) == 1
    clone = spawned[0]
    assert clone["status"] == "deleted"
    assert clone["outcome"] == "finished"
    assert clone["job_id"] in {alice_one["id"], alice_two["id"], bob["id"]}
    assert len(calls) == 1

    # Only one job was taken by the clone. The rest stay queued for workers.
    jobs = {job["id"]: job for job in store.list_jobs("owner", include_all=True)}
    queued = [job for job in jobs.values() if job["status"] == "running"]
    assert len(queued) == 2
    assert all(job["worker_id"] == "" for job in queued)


def test_clone_cap_is_respected_and_clones_run_in_parallel(tmp_path: Path):
    path = tmp_path / "cap.db"
    store = LongJobStore(path)
    clone_store = CloneWorkerStore(path)
    for index in range(5):
        store.create_job(
            f"account-{index}",
            "site_build",
            f"Site {index}",
            steps=_steps("read"),
        )
    clone_store.set_settings(enabled=True, cap=2)
    release = threading.Event()
    seen: list[str] = []

    def blocking(job_row, step):
        seen.append(str(job_row["id"]))
        release.wait(5)
        return {"result": {"ok": True}, "summary": "Done"}

    spawned = spawn_clone_workers(
        path,
        handlers_factory=lambda job: {"*": blocking},
    )
    try:
        assert len(spawned) == 2
        assert clone_store.count_active() == 2
        assert len({item["job_id"] for item in spawned}) == 2
        assert len({item["user_id"] for item in spawned}) == 2
        assert _wait_for(lambda: len(seen) == 2)
        # No pool of extra clones appears while the cap is full.
        assert clone_store.count_active() == 2
        assert spawn_clone_workers(path, handlers_factory=lambda job: {"*": blocking}) == []
    finally:
        release.set()
    assert _wait_for(lambda: clone_store.count_active() == 0)
    listed = clone_store.list_clones("owner", include_all=True)
    assert listed["active_count"] == 0
    assert listed["recent_count"] == 2
    assert all(item["outcome"] == "finished" for item in listed["recent"])
    # The three other queued jobs were left alone.
    jobs = store.list_jobs("owner", include_all=True)
    queued = [job for job in jobs if job["status"] == "running"]
    assert len(queued) == 3


def test_clone_scope_is_one_job_and_cross_account_data_stays_untouched(tmp_path: Path):
    path = tmp_path / "scope.db"
    store = LongJobStore(path)
    clone_store = CloneWorkerStore(path)
    mem = MemoryStore(path)
    alice_memory = mem.remember("Alice prefers morning calls.", user_id="alice")
    bob_memory = mem.remember("Bob sells sourdough bread.", user_id="bob")
    clone_store.set_settings(enabled=True, cap=3)
    settings_before = _app_settings_rows(path)
    with closing(connect(path)) as connection:
        keys_before = connection.execute(
            "SELECT COUNT(*) AS total FROM provider_key_pools"
        ).fetchone()["total"]

    alice = store.create_job("alice", "site_build", "Alice site", steps=_steps("read"))
    bob = store.create_job("bob", "site_build", "Bob site", steps=_steps("read"))
    seen: list[tuple[str, str]] = []
    spawned = spawn_clone_workers(
        path,
        handlers_factory=lambda job: _ok_handler(seen),
        start_threads=False,
    )
    assert len(spawned) == 1
    clone = spawned[0]
    assert clone["scope"] == f"site_build:{clone['job_id']}"
    assert clone["owner_id"] == clone["user_id"]
    assert seen == [(clone["job_id"], clone["user_id"])]

    other_id = bob["id"] if clone["job_id"] == alice["id"] else alice["id"]
    other_user = "bob" if clone["job_id"] == alice["id"] else "alice"
    other = store.get_job(other_id, other_user)
    assert other is not None
    assert other["status"] == "running"
    assert other["worker_id"] == ""
    assert other["steps_done"] == 0
    assert other["steps"][0]["status"] == "pending"

    assert mem.all(user_id="alice") == [alice_memory]
    assert mem.all(user_id="bob") == [bob_memory]
    assert _app_settings_rows(path) == settings_before
    with closing(connect(path)) as connection:
        keys_after = connection.execute(
            "SELECT COUNT(*) AS total FROM provider_key_pools"
        ).fetchone()["total"]
    assert keys_after == keys_before


def test_clone_stops_at_its_budget_and_pauses_the_job(tmp_path: Path):
    path = tmp_path / "budget.db"
    store = LongJobStore(path)
    clone_store = CloneWorkerStore(path)
    MoneyGuard(path).set_limits(monthly_limit_cents=100, job_limit_cents=1)
    alice = store.create_job(
        "alice", "site_build", "Alice site", steps=_steps("draft", "guide")
    )
    _make_older(path, alice["id"])
    store.create_job("bob", "site_build", "Bob site", steps=_steps("draft"))
    calls: list[str] = []

    def handler(job_row, step):
        calls.append(str(step["key"]))
        return {"result": {"ok": True}, "summary": f"{step['key']} done"}

    spawned = spawn_clone_workers(
        path,
        handlers_factory=lambda job: {"*": handler},
        start_threads=False,
    )
    assert len(spawned) == 1
    clone = spawned[0]
    assert clone["job_id"] == alice["id"]
    assert clone["status"] == "deleted"
    assert clone["outcome"] == "budget"
    assert clone["budget_cents"] == 1
    assert clone["budget_used_cents"] == 1
    assert clone["budget_used_cents"] <= clone["budget_cents"]
    assert "budget ran out" in clone["result_line"].lower()
    assert calls == ["draft"]

    paused = store.get_job(alice["id"], "alice")
    assert paused is not None
    assert paused["status"] == "paused"
    assert paused["next_attempt_at"] is None
    assert paused["worker_id"] == ""
    assert paused["steps_done"] == 1
    assert paused["steps"][1]["status"] == "pending"
    assert BUDGET_MESSAGE in paused["error"]
    # The paused alice job is never picked up again on its own. Bob's other
    # queued build can still be claimed.
    next_claimed = store.claim_next_job(worker_id="worker-b")
    assert next_claimed is not None
    assert next_claimed["id"] != alice["id"]
    assert next_claimed["user_id"] == "bob"


def test_clone_marks_itself_deleted_and_removes_ephemeral_steps(tmp_path: Path):
    path = tmp_path / "finish.db"
    store = LongJobStore(path)
    clone_store = CloneWorkerStore(path)
    first = store.create_job(
        "alice", "site_build", "Alice site", steps=_steps("read", "save")
    )
    _make_older(path, first["id"])
    store.create_job("bob", "site_build", "Bob site", steps=_steps("read"))
    calls: list[tuple[str, str]] = []
    spawned = spawn_clone_workers(
        path,
        handlers_factory=lambda job: _ok_handler(calls),
        start_threads=False,
    )
    assert len(spawned) == 1
    clone = spawned[0]
    assert clone["job_id"] == first["id"]
    assert clone["status"] == "deleted"
    assert clone["outcome"] == "finished"
    assert clone["result_line"] == "Finished 2 of 2 steps."
    assert clone["deleted_at"] is not None
    assert clone["lease_expires_at"] is None
    detail = clone_store.get_clone(clone["id"], include_all=True, include_steps=True)
    assert detail is not None
    assert detail["steps"] == []
    with closing(connect(path)) as connection:
        row = connection.execute(
            "SELECT COUNT(*) AS total FROM clone_worker_steps WHERE clone_id = ?",
            (clone["id"],),
        ).fetchone()
    assert int(row["total"]) == 0
    assert clone_store.count_active() == 0
    finished = store.get_job(first["id"], "alice")
    assert finished is not None and finished["status"] == "finished"


def test_killing_a_clone_releases_the_job_back_to_paused(tmp_path: Path):
    path = tmp_path / "kill.db"
    store = LongJobStore(path)
    clone_store = CloneWorkerStore(path)
    alice = store.create_job(
        "alice", "site_build", "Alice site", steps=_steps("read", "draft")
    )
    _make_older(path, alice["id"])
    store.create_job("bob", "site_build", "Bob site", steps=_steps("read"))
    release = threading.Event()
    started = threading.Event()

    def blocking(job_row, step):
        started.set()
        release.wait(5)
        return {"result": {"ok": True}, "summary": "Done"}

    spawned = spawn_clone_workers(
        path,
        handlers_factory=lambda job: {"*": blocking},
    )
    try:
        assert len(spawned) == 1
        clone = spawned[0]
        assert started.wait(3)
        with closing(connect(path)) as connection:
            steps_before = connection.execute(
                "SELECT COUNT(*) AS total FROM clone_worker_steps WHERE clone_id = ?",
                (clone["id"],),
            ).fetchone()["total"]
        assert int(steps_before) >= 1

        killed = clone_store.kill_clone(
            clone["id"], user_id="alice", job_store=store
        )
        assert killed is not None
        assert killed["status"] == "deleted"
        assert killed["outcome"] == "killed"
        assert "paused" in killed["result_line"].lower()
        assert killed["steps"] == []

        job = store.get_job(alice["id"], "alice")
        assert job is not None
        assert job["status"] == "paused"
        assert job["stop_requested"] is True
        assert job["worker_id"] == ""
        assert job["lease_expires_at"] is None
        assert job["steps_done"] == 0

        # The released job can be resumed from the saved state.
        resumed = store.resume_job(alice["id"], "alice")
        assert resumed is not None
        assert resumed["status"] == "running"
        assert resumed["stop_requested"] is False
        assert resumed["steps"][0]["status"] == "pending"
    finally:
        release.set()
    assert _wait_for(lambda: clone_store.count_active() == 0)
    time.sleep(0.05)
    still = clone_store.get_clone(spawned[0]["id"], include_all=True)
    assert still is not None
    assert still["status"] == "deleted"
    assert still["outcome"] == "killed"


def test_stale_clone_lease_cleans_the_clone_and_pauses_the_job(tmp_path: Path):
    path = tmp_path / "stale.db"
    store = LongJobStore(path)
    clone_store = CloneWorkerStore(path)
    start = datetime(2026, 12, 22, 12, 0, 0, tzinfo=UTC)
    job = store.create_job(
        "alice", "site_build", "Alice site", steps=_steps("read", "draft")
    )
    claimed = store.claim_next_job(
        worker_id="clone-stale", lease_seconds=30, now=_stamp(start)
    )
    assert claimed is not None and claimed["id"] == job["id"]
    token = str(claimed["_lease_token"])
    clone = clone_store.create_clone(
        worker_id="clone-stale",
        owner_id="alice",
        job_name="Alice site",
        budget_cents=100,
        now=_stamp(start),
    )
    running = clone_store.mark_running(
        clone["id"],
        job_id=job["id"],
        user_id="alice",
        job_name="Alice site",
        lease_token=token,
        lease_expires_at=_stamp(start + timedelta(seconds=30)),
        now=_stamp(start),
    )
    assert running is not None and running["status"] == "running"
    clone_store.note_step(
        clone["id"],
        job_id=job["id"],
        step_index=0,
        step_key="read",
        status="done",
        summary="Read done.",
        now=_stamp(start),
    )

    # A fresh lease is left alone.
    assert clone_store.recover_stale(
        now=_stamp(start + timedelta(seconds=10)), job_store=store
    ) == 0
    # After the timeout the clone is deleted and its job is Paused.
    assert clone_store.recover_stale(
        now=_stamp(start + timedelta(seconds=45)), job_store=store
    ) == 1
    cleaned = clone_store.get_clone(clone["id"], include_all=True, include_steps=True)
    assert cleaned is not None
    assert cleaned["status"] == "deleted"
    assert cleaned["outcome"] == "stale"
    assert "lease expired" in cleaned["result_line"].lower()
    assert cleaned["steps"] == []
    paused = store.get_job(job["id"], "alice")
    assert paused is not None
    assert paused["status"] == "paused"
    assert paused["worker_id"] == ""
    assert paused["lease_expires_at"] is None
    assert "lease expired" in paused["error"].lower()
    assert clone_store.count_active() == 0


def test_clone_api_scopes_members_and_owner_and_saves_settings(tmp_path: Path):
    path = tmp_path / "api-clones.db"
    store = LongJobStore(path)
    clone_store = CloneWorkerStore(path)
    start = datetime.now(timezone.utc)
    alice_job = store.create_job(
        "alice", "site_build", "Alice site", steps=_steps("read")
    )
    _make_older(path, alice_job["id"])
    bob_job = store.create_job("bob", "site_build", "Bob site", steps=_steps("read"))
    claimed = store.claim_next_job(
        worker_id="clone-alice", lease_seconds=60, now=_stamp(start)
    )
    assert claimed is not None and claimed["id"] == alice_job["id"]
    token = str(claimed["_lease_token"])
    alice_clone = clone_store.create_clone(
        worker_id="clone-alice",
        owner_id="alice",
        job_name="Alice site",
        budget_cents=100,
        now=_stamp(start),
    )
    clone_store.mark_running(
        alice_clone["id"],
        job_id=alice_job["id"],
        user_id="alice",
        job_name="Alice site",
        lease_token=token,
        lease_expires_at=_stamp(start + timedelta(seconds=60)),
        now=_stamp(start),
    )
    bob_clone = clone_store.create_clone(
        worker_id="clone-bob",
        owner_id="bob",
        job_name="Bob site",
        budget_cents=100,
        now=_stamp(start),
    )
    clone_store.complete_clone(
        bob_clone["id"],
        outcome="finished",
        result_line="Finished 1 of 1 steps.",
        now=_stamp(start + timedelta(seconds=5)),
    )

    holder = {"user": AuthUser(id="alice", display_name="Alice")}
    app.dependency_overrides[get_long_job_store] = lambda: store
    app.dependency_overrides[get_clone_worker_store] = lambda: clone_store
    app.dependency_overrides[get_current_user] = lambda: holder["user"]
    client = TestClient(app)
    try:
        own = client.get("/api/jobs/clones")
        assert own.status_code == 200, own.text
        body = own.json()
        assert body["all"] is False
        assert [item["id"] for item in body["active"]] == [alice_clone["id"]]
        assert [item["id"] for item in body["recent"]] == []
        assert body["settings"] == {"enabled": True, "cap": 3}

        assert client.get(f"/api/jobs/clones/{alice_clone['id']}").status_code == 200
        assert client.get(f"/api/jobs/clones/{bob_clone['id']}").status_code == 404
        assert (
            client.post(f"/api/jobs/clones/{bob_clone['id']}/kill").status_code == 404
        )
        assert (
            client.put(
                "/api/jobs/clones/settings", json={"enabled": False, "cap": 2}
            ).status_code
            == 403
        )

        holder["user"] = AuthUser(id="owner", display_name="Owner", is_admin=True)
        all_clones = client.get("/api/jobs/clones")
        assert all_clones.status_code == 200, all_clones.text
        data = all_clones.json()
        assert data["all"] is True
        assert data["active_count"] == 1
        assert data["recent_count"] == 1
        assert {item["id"] for item in data["active"] + data["recent"]} == {
            alice_clone["id"],
            bob_clone["id"],
        }
        assert client.get(f"/api/jobs/clones/{bob_clone['id']}").status_code == 200

        saved = client.put(
            "/api/jobs/clones/settings", json={"enabled": False, "cap": 2}
        )
        assert saved.status_code == 200, saved.text
        assert saved.json() == {"enabled": False, "cap": 2}
        assert client.get("/api/jobs/clones/settings").json() == {
            "enabled": False,
            "cap": 2,
        }

        holder["user"] = AuthUser(id="alice", display_name="Alice")
        killed = client.post(f"/api/jobs/clones/{alice_clone['id']}/kill")
        assert killed.status_code == 200, killed.text
        payload = killed.json()
        assert payload["outcome"] == "killed"
        assert payload["job"]["id"] == alice_job["id"]
        assert payload["job"]["status"] == "paused"
        assert payload["job"]["stop_requested"] is True
        # Bob's job was never changed by the clone or the kill.
        bob_after = store.get_job(bob_job["id"], "bob")
        assert bob_after is not None
        assert bob_after["status"] == "running"
        assert bob_after["worker_id"] == ""
    finally:
        app.dependency_overrides.pop(get_long_job_store, None)
        app.dependency_overrides.pop(get_clone_worker_store, None)
        app.dependency_overrides.pop(get_current_user, None)
