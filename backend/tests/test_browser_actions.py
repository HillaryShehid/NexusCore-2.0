"""Hosted browser actions: stop list, private fields, resume, approval, scoping."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.api.auth import AuthUser, get_current_user
from app.api.browser_actions import get_browser_action_store
from app.main import app
from app.services import browser_actions
from app.services.browser_actions import (
    BrowserActionBlocked,
    BrowserActionConflict,
    BrowserActionError,
    BrowserActionStore,
    BrowserSecretStore,
    is_stop_step,
    normalize_plan,
    run_browser_job,
)
from app.services.long_jobs import LongJobStore
from app.services.money_guard import MoneyGuard
from app.services.run_log import RunLessonStore, RunLogStore
from app.services.image_store import ImageStore

PNG = b"\x89PNG\r\n\x1a\nfake-browser-screenshot"


class FakeDriver:
    """Small in-memory stand-in for Playwright with the same session methods."""

    def __init__(
        self,
        pages: dict[str, dict[str, str]] | None = None,
        *,
        on_action: Any = None,
    ) -> None:
        self.pages = pages or {}
        self.on_action = on_action
        self.calls: list[str] = []
        self.typed: list[tuple[str, str]] = []
        self.clicked: list[str] = []
        self.screenshots: list[str] = []
        self.closed = False
        self.current = {"url": "", "title": "", "text": "Example form page"}

    def open(self, url: str) -> None:
        self.calls.append(f"open:{url}")
        page = self.pages.get(url, {"title": "Example page", "text": "Example form page"})
        self.current = {
            "url": url,
            "title": page.get("title", ""),
            "text": page.get("text", ""),
        }
        if callable(self.on_action):
            self.on_action("open", url, self)

    def page_info(self) -> dict[str, str]:
        return dict(self.current)

    def read_text(self) -> str:
        self.calls.append("read")
        return str(self.current.get("text") or "")

    def find(self, selector: str = "", text: str = "") -> dict[str, str]:
        self.calls.append(f"find:{selector or text}")
        return {
            "selector": selector,
            "text": text or selector,
            "name": selector,
            "tag": "button",
            "type": "",
        }

    def type(self, selector: str = "", value: str = "", label: str = "") -> None:
        self.calls.append(f"type:{selector}")
        self.typed.append((selector, value))

    def click(self, selector: str = "", text: str = "", **_: Any) -> None:
        label = text or selector
        self.calls.append(f"click:{label}")
        self.clicked.append(label)
        if callable(self.on_action):
            self.on_action("click", label, self)

    def wait_for(
        self,
        selector: str = "",
        text: str = "",
        timeout_ms: int | None = None,
    ) -> None:
        self.calls.append(f"wait:{selector or text}")

    def screenshot(self) -> bytes:
        self.screenshots.append(str(self.current.get("url") or ""))
        return PNG

    def close(self) -> None:
        self.closed = True
        self.calls.append("close")


def _plan() -> list[dict[str, Any]]:
    return [
        {"action": "open", "url": "https://example.com/form"},
        {"action": "type", "selector": "#name", "label": "Name", "value": "Hilal"},
        {"action": "click", "text": "Submit"},
    ]


def _new_job(
    path: Path,
    actions: list[dict[str, Any]] | None = None,
    *,
    user_id: str = "alice",
    name: str = "Fill the form",
) -> tuple[BrowserActionStore, dict[str, Any]]:
    store = BrowserActionStore(path)
    job = store.create_job(user_id, name, actions or _plan(), start=False)
    return store, job


def test_stop_list_blocks_every_final_word_and_waits_for_owner(tmp_path: Path):
    for word in ("Submit", "Send", "Pay now", "Buy", "Place order", "Confirm", "Book", "Delete", "Subscribe", "Publish"):
        assert is_stop_step({"action": "click", "text": word}) is True, word
    assert is_stop_step({"action": "click", "selector": "#submit-order"}) is True
    assert is_stop_step({"action": "click", "text": "Continue"}) is False
    assert is_stop_step({"action": "type", "selector": "#confirm_email", "value": "a@b.c"}) is False
    plan, final_index = normalize_plan(_plan())
    assert final_index == 2

    path = tmp_path / "stop.db"
    store, job = _new_job(path)
    fake = FakeDriver()
    result = run_browser_job(job["id"], "alice", path, driver_factory=lambda: fake)
    assert result is not None
    assert result["status"] == "awaiting_owner"
    assert result["awaiting_kind"] == "final_step"
    assert result["can_approve"] is True and result["can_reject"] is True
    assert "Waiting for your OK" in result["awaiting_summary"]
    assert "Submit" in result["awaiting_summary"]
    assert result["final_button"] == "Submit"
    assert result["screenshots"] and result["screenshots"][0]["label"] == "Before final step"
    assert result["filled_fields"][0]["label"] == "Name"
    assert result["filled_fields"][0]["value"] == "Hilal"
    assert fake.clicked == []  # the final button never ran automatically
    assert [step["status"] for step in result["steps"]] == ["done", "done", "pending"]
    assert result["plan"][2]["text"] == "Submit"
    assert store.settings()["max_browsers"] == 1


def test_sensitive_fields_are_refused_and_never_typed(tmp_path: Path):
    fields = [
        ("input[type=password]", "Secret123"),
        ("input[name=card_number]", "4242424242424242"),
        ("#cvv", "123"),
        ("input[name=otp]", "654321"),
    ]
    for index, (selector, value) in enumerate(fields):
        path = tmp_path / f"sensitive-{index}.db"
        actions = [
            {"action": "open", "url": "https://example.com/form"},
            {"action": "type", "selector": selector, "value": value},
            {"action": "click", "text": "Submit"},
        ]
        store, job = _new_job(path, actions)
        fake = FakeDriver()
        result = run_browser_job(job["id"], "alice", path, driver_factory=lambda: fake)
        assert result is not None
        assert result["status"] == "awaiting_owner"
        assert result["awaiting_kind"] == "sensitive_field"
        assert result["can_approve"] is False
        assert result["screenshots"]  # the owner sees what page was reached
        assert fake.typed == []
        assert value not in json.dumps(result)
        runs = RunLogStore(path).list_runs("alice", limit=10)["items"]
        assert runs[0]["outcome"] == "blocked"
        assert "password, card number, CVV or 2FA" in runs[0]["error"]
        lessons = RunLessonStore(path).list_lessons("alice")
        assert any("private" in row["lesson"].lower() for row in lessons)


def test_secret_comes_from_encrypted_store_and_never_appears_in_job_or_log(tmp_path: Path):
    path = tmp_path / "secret.db"
    secret = "S3CRET-PORTAL-CODE"
    BrowserSecretStore(path).save("alice", "portal-code", secret)
    actions = [
        {"action": "open", "url": "https://example.com/form"},
        {
            "action": "type",
            "selector": "#code",
            "label": "Portal code",
            "secret_name": "portal-code",
        },
        {"action": "click", "text": "Submit"},
    ]
    store, job = _new_job(path, actions)
    fake = FakeDriver()
    result = run_browser_job(job["id"], "alice", path, driver_factory=lambda: fake)
    assert result is not None
    assert result["status"] == "awaiting_owner"
    assert fake.typed == [("#code", secret)]
    assert result["filled_fields"][0]["secret"] is True
    assert result["filled_fields"][0]["value"] == "[hidden secret]"
    assert secret not in json.dumps(result)
    raw_job = store.jobs.get_job(job["id"], "alice", include_all=True)
    assert secret not in json.dumps(raw_job)
    plan_raw = store.jobs.get_artifact(job["id"], "alice", "browser_plan")
    assert secret not in str(plan_raw)
    runs = RunLogStore(path).list_runs("alice", limit=10)["items"]
    assert secret not in json.dumps(runs)
    assert result["secret_used"] is True


@pytest.mark.parametrize(
    ("url", "page", "kind", "words"),
    [
        (
            "https://example.com/login",
            {"title": "Sign in", "text": "Sign in to your account with your password."},
            "sign_in_needed",
            ("Sign in needed", "login"),
        ),
        (
            "https://example.com/form",
            {"title": "Check", "text": "Please complete the captcha to continue."},
            "captcha_needed",
            ("captcha", "Sign in needed"),
        ),
    ],
)
def test_login_and_captcha_pages_stop_and_write_a_lesson(
    tmp_path: Path,
    url: str,
    page: dict[str, str],
    kind: str,
    words: tuple[str, ...],
):
    path = tmp_path / f"{kind}.db"
    actions = [
        {"action": "open", "url": url},
        {"action": "type", "selector": "#email", "label": "Email", "value": "a@b.c"},
        {"action": "click", "text": "Submit"},
    ]
    store, job = _new_job(path, actions)
    fake = FakeDriver({url: page})
    result = run_browser_job(job["id"], "alice", path, driver_factory=lambda: fake)
    assert result is not None
    assert result["status"] == "awaiting_owner"
    assert result["awaiting_kind"] == kind
    assert result["can_approve"] is False
    assert result["screenshots"]
    assert all(word.lower() in result["awaiting_summary"].lower() for word in words)
    assert fake.typed == []
    runs = RunLogStore(path).list_runs("alice", limit=10)["items"]
    assert runs[0]["outcome"] == "blocked"
    assert runs[0]["lesson"]
    lessons = RunLessonStore(path).list_lessons("alice")
    assert lessons and any(
        ("sign in" in row["lesson"].lower() or "captcha" in row["lesson"].lower())
        for row in lessons
    )
    # A blocked page cannot be approved; the owner can reject it.
    with pytest.raises(BrowserActionConflict):
        store.approve_job(job["id"], "owner")
    rejected = store.reject_job(job["id"], "owner")
    assert rejected["status"] == "failed"


def test_stop_keeps_finished_steps_and_resume_continues_after_them(tmp_path: Path):
    path = tmp_path / "resume.db"
    actions = [
        {"action": "open", "url": "https://example.com/form"},
        {"action": "read"},
        {"action": "click", "selector": "#next-step"},
        {"action": "click", "selector": "#finish"},
    ]
    store = BrowserActionStore(path)
    holder: dict[str, Any] = {}

    def on_action(kind: str, label: str, _driver: Any) -> None:
        if kind == "click" and label == "#next-step" and holder.get("job_id"):
            store.stop_job(holder["job_id"], "alice")
            holder["stopped"] = True

    fake = FakeDriver(on_action=on_action)
    job = store.create_job("alice", "Fill and finish", actions, start=False)
    holder["job_id"] = job["id"]
    stopped = run_browser_job(job["id"], "alice", path, driver_factory=lambda: fake)
    assert stopped is not None
    assert holder.get("stopped") is True
    assert stopped["status"] == "paused"
    assert stopped["steps_done"] == 3
    assert [step["status"] for step in stopped["steps"]] == ["done", "done", "done", "pending"]
    assert fake.clicked == ["#next-step"]
    assert stopped["screenshots"] == []

    resumed = store.resume_job(
        job["id"], "alice", start=False, driver_factory=lambda: fake
    )
    assert resumed is not None and resumed["status"] == "running"
    fake2 = FakeDriver()
    finished = run_browser_job(job["id"], "alice", path, driver_factory=lambda: fake2)
    assert finished is not None
    assert finished["status"] == "finished"
    assert finished["steps_done"] == 4
    assert [step["status"] for step in finished["steps"]] == ["done"] * 4
    # Only the unfinished final step ran as a step. The page was restored first.
    assert fake2.clicked == ["#finish"]
    assert fake2.calls[0] == "open:https://example.com/form"
    # The two finished steps kept their original results.
    assert finished["steps"][0]["summary"].startswith("Opened")
    assert finished["steps"][1]["summary"].startswith("Read page text")
    assert finished["filled_fields"] == []


def test_owner_approve_runs_only_the_final_step_and_logs_success(tmp_path: Path):
    path = tmp_path / "approve.db"
    store, job = _new_job(path)
    fake = FakeDriver()
    waiting = run_browser_job(job["id"], "alice", path, driver_factory=lambda: fake)
    assert waiting is not None and waiting["status"] == "awaiting_owner"
    assert fake.clicked == []
    assert fake.typed == [("#name", "Hilal")]

    approved = store.approve_job(
        job["id"], "owner", inline=True, driver_factory=lambda: FakeDriver()
    )
    assert approved["status"] == "finished"
    assert [step["status"] for step in approved["steps"]] == ["done", "done", "done"]
    # The live page was reused: no earlier step or field was run again.
    assert fake.clicked == ["Submit"]
    assert fake.typed == [("#name", "Hilal")]
    assert fake.calls.count("open:https://example.com/form") == 1
    labels = [row["label"] for row in approved["screenshots"]]
    assert "Before final step" in labels and "After final step" in labels
    for shot in approved["screenshots"]:
        assert shot["url"].startswith("/s/assets/")
        assert ImageStore(path).get_meta(shot["id"]) is not None
    runs = RunLogStore(path).list_runs("alice", limit=10)["items"]
    assert runs[0]["outcome"] == "succeeded"
    assert runs[0]["kind"] == "web"
    assert "Finished the browser action" in runs[0]["review"]
    # Approving again is a clear conflict.
    with pytest.raises(BrowserActionConflict):
        store.approve_job(job["id"], "owner")


def test_owner_reject_ends_job_and_writes_one_lesson(tmp_path: Path):
    path = tmp_path / "reject.db"
    store, job = _new_job(path)
    fake = FakeDriver()
    waiting = run_browser_job(job["id"], "alice", path, driver_factory=lambda: fake)
    assert waiting is not None and waiting["status"] == "awaiting_owner"

    rejected = store.reject_job(job["id"], "owner")
    assert rejected["status"] == "failed"
    assert rejected["can_approve"] is False and rejected["can_reject"] is False
    assert "Owner rejected" in rejected["error"]
    assert fake.clicked == []  # the final button never ran
    runs = RunLogStore(path).list_runs("alice", limit=10)["items"]
    blocked = [row for row in runs if row["outcome"] == "blocked"]
    assert blocked
    latest = blocked[0]
    assert "Owner rejected the final step" in latest["error"]
    assert "Owner rejected the final step" in latest["lesson"]
    lessons = RunLessonStore(path).list_lessons("alice")
    assert any("Owner rejected the final step" in row["lesson"] for row in lessons)
    with pytest.raises(BrowserActionConflict):
        store.reject_job(job["id"], "owner")


def test_money_guard_blocks_a_browser_job_before_it_starts(tmp_path: Path):
    path = tmp_path / "money.db"
    MoneyGuard(path).set_limits(job_limit_cents=0, monthly_limit_cents=1000)
    store = BrowserActionStore(path)
    with pytest.raises(BrowserActionBlocked) as caught:
        store.create_job("alice", "Paid form", _plan(), start=False)
    assert "limit" in str(caught.value).lower()
    listed = store.list_jobs("alice", include_all=True)
    assert listed["count"] == 0
    runs = RunLogStore(path).list_runs("alice", limit=10)["items"]
    assert runs and runs[0]["outcome"] == "blocked"
    assert "money guard" in runs[0]["review"].lower() or "limit" in runs[0]["review"].lower()


def test_caps_allowed_sites_and_settings(tmp_path: Path):
    path = tmp_path / "caps.db"
    store = BrowserActionStore(path)
    first = store.create_job("alice", "First", _plan(), start=False)
    assert first["status"] == "running"
    with pytest.raises(BrowserActionConflict):
        store.create_job("alice", "Second", _plan(), start=False)

    saved = store.set_settings(enabled=True, max_browsers=2, allowed_sites=["example.com", "*.example.com"])
    assert saved["max_browsers"] == 2
    second = store.create_job("alice", "Second", _plan(), start=False)
    assert second["status"] == "running"
    # A third hits the raised cap.
    with pytest.raises(BrowserActionConflict):
        store.create_job("alice", "Third", _plan(), start=False)
    # Another account has its own cap.
    bob = store.create_job("bob", "Bob form", _plan(), start=False)
    assert bob["status"] == "running"
    # Allowed sites are enforced.
    store.set_settings(allowed_sites=["allowed.test"])
    with pytest.raises(BrowserActionConflict):
        store.create_job("bob", "Wrong site", _plan(), start=False)
    allowed_actions = [{"action": "open", "url": "https://app.allowed.test/form"}]
    allowed = store.create_job("bob", "Allowed", allowed_actions, start=False)
    assert allowed["status"] == "running"
    # Settings validation and the off switch.
    with pytest.raises(BrowserActionError):
        store.set_settings(max_browsers=4)
    with pytest.raises(BrowserActionError):
        normalize_plan([{"action": "open", "url": "ftp://example.com"}])
    with pytest.raises(BrowserActionError):
        normalize_plan(
            [
                {"action": "click", "text": "Submit"},
                {"action": "read"},
            ]
        )
    store.set_settings(enabled=False)
    with pytest.raises(BrowserActionConflict):
        store.create_job("carol", "Off", _plan(), start=False)


def test_api_scoping_owner_only_approve_reject_and_settings(tmp_path: Path, monkeypatch):
    path = tmp_path / "api.db"
    store = BrowserActionStore(path)
    alice_job = store.create_job("alice", "Alice form", _plan(), start=False)
    bob_job = store.create_job("bob", "Bob form", _plan(), start=False)
    fake = FakeDriver()
    waiting = run_browser_job(alice_job["id"], "alice", path, driver_factory=lambda: fake)
    assert waiting is not None and waiting["status"] == "awaiting_owner"
    holder = {"user": AuthUser(id="alice", display_name="Alice")}
    app.dependency_overrides[get_browser_action_store] = lambda: store
    app.dependency_overrides[get_current_user] = lambda: holder["user"]
    client = TestClient(app)
    try:
        listed = client.get("/api/browser-actions")
        assert listed.status_code == 200, listed.text
        body = listed.json()
        assert body["all"] is False
        assert [item["id"] for item in body["items"]] == [alice_job["id"]]
        assert client.get(f"/api/browser-actions/{alice_job['id']}").status_code == 200
        assert client.get(f"/api/browser-actions/{bob_job['id']}").status_code == 404
        assert client.post(f"/api/browser-actions/{alice_job['id']}/approve").status_code == 403
        assert client.post(f"/api/browser-actions/{alice_job['id']}/reject").status_code == 403
        assert client.get("/api/browser-actions/settings").status_code == 403
        assert (
            client.put(
                "/api/browser-actions/settings",
                json={"enabled": False, "max_browsers": 2, "allowed_sites": []},
            ).status_code
            == 403
        )

        holder["user"] = AuthUser(id="owner", display_name="Owner", is_admin=True)
        all_body = client.get("/api/browser-actions").json()
        assert all_body["all"] is True
        assert {item["id"] for item in all_body["items"]} == {
            alice_job["id"],
            bob_job["id"],
        }
        assert all_body["settings"]["max_browsers"] == 1
        assert client.get(f"/api/browser-actions/{bob_job['id']}").status_code == 200

        saved = client.put(
            "/api/browser-actions/settings",
            json={"enabled": True, "max_browsers": 3, "allowed_sites": ["example.com"]},
        )
        assert saved.status_code == 200, saved.text
        assert saved.json() == {
            "enabled": True,
            "max_browsers": 3,
            "allowed_sites": ["example.com"],
        }
        bad = client.put(
            "/api/browser-actions/settings",
            json={"enabled": True, "max_browsers": 9, "allowed_sites": []},
        )
        assert bad.status_code == 422

        # Owner approve runs only the final step through the background seam.
        def inline_start(job_id: str, user_id: str, database_path: Any, *, driver_factory=None):
            return run_browser_job(job_id, user_id, database_path, driver_factory=driver_factory)

        monkeypatch.setattr(
            browser_actions, "start_browser_action_thread", inline_start
        )
        approved = client.post(f"/api/browser-actions/{alice_job['id']}/approve")
        assert approved.status_code == 200, approved.text
        assert approved.json()["status"] == "finished"
        assert fake.clicked == ["Submit"]
        assert fake.typed == [("#name", "Hilal")]

        # Owner reject ends Bob's running job and writes a lesson for Bob.
        rejected = client.post(f"/api/browser-actions/{bob_job['id']}/reject")
        assert rejected.status_code == 200, rejected.text
        assert rejected.json()["status"] == "failed"
        lessons = RunLessonStore(path).list_lessons("bob")
        assert lessons

        # Owner start route calls the service and rejects disallowed sites.
        blocked = client.post(
            "/api/browser-actions",
            json={
                "name": "Wrong site",
                "actions": [{"action": "open", "url": "https://not-allowed.test/"}],
            },
        )
        assert blocked.status_code == 409
        started = client.post(
            "/api/browser-actions",
            json={
                "name": "Good site",
                "actions": _plan(),
            },
        )
        assert started.status_code == 201, started.text
        assert started.json()["kind"] == "hosted_action"
    finally:
        app.dependency_overrides.pop(get_browser_action_store, None)
        app.dependency_overrides.pop(get_current_user, None)
        client.close()


def test_money_guard_api_returns_payment_required(tmp_path: Path):
    path = tmp_path / "api-money.db"
    MoneyGuard(path).set_limits(job_limit_cents=0, monthly_limit_cents=1000)
    store = BrowserActionStore(path)
    app.dependency_overrides[get_browser_action_store] = lambda: store
    app.dependency_overrides[get_current_user] = lambda: AuthUser(
        id="alice", display_name="Alice"
    )
    client = TestClient(app)
    try:
        response = client.post(
            "/api/browser-actions",
            json={"name": "Paid form", "actions": _plan()},
        )
        assert response.status_code == 402, response.text
        assert "limit" in response.json()["detail"].lower()
        assert LongJobStore(path).list_jobs("alice", scope="builder") == []
    finally:
        app.dependency_overrides.pop(get_browser_action_store, None)
        app.dependency_overrides.pop(get_current_user, None)
        client.close()
