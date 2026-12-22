"""Watch mode: page fingerprint, first-look baseline, no-repeat, mailbox privacy, pause."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.auth import get_user_store
from app.api.chat import get_gateway, get_memory_store, get_store
from app.api.status import get_status_gateway
from app.core.config import settings
from app.main import create_app
from app.services.auth_store import UserStore
from app.services.autonomy_store import AutonomyStore
from app.services.chat_store import ChatStore
from app.services.memory_store import MemoryStore
from app.services.model_gateway import ModelGateway, ModelReply
from app.services.watch_mode import (
    WatchStore,
    fingerprint_text,
    normalize_readable_text,
    run_due_watches,
)

OWNER = "owner-watch"
PAGE_HTML = """<!DOCTYPE html>
<html><head><title>Harbor Coffee</title></head>
<body>
<main>
  <article>
    <h1>Harbor Coffee Roasters</h1>
    <p>Open daily from 8am at 14 Harbor Lane.</p>
    <p>House filter and oat cortado.</p>
  </article>
</main>
</body></html>
"""
PAGE_HTML_CHANGED = PAGE_HTML.replace(
    "House filter and oat cortado.",
    "New line: fresh pastries every Friday.",
)


def _watch_db(tmp_path: Path) -> Path:
    return tmp_path / "watch-mode.db"


def _page_watch(tmp_path: Path) -> tuple[Path, WatchStore, AutonomyStore, dict]:
    path = _watch_db(tmp_path)
    store = WatchStore(path)
    notices = AutonomyStore(path)
    watch = store.add_watch(
        OWNER,
        kind="page",
        value="https://example.com/coffee",
        name="Harbor page",
        interval="15m",
    )
    return path, store, notices, watch


def _titles(notices: AutonomyStore) -> list[str]:
    return [row["title"] for row in notices.list_notices(OWNER, limit=50)]


def test_page_first_look_sets_a_baseline_with_no_notice(tmp_path) -> None:
    path, store, notices, watch = _page_watch(tmp_path)
    now = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
    results = run_due_watches(path, now=now, page_fetcher=lambda _url: PAGE_HTML)

    assert len(results) == 1
    assert results[0]["status"] == "baseline"
    assert results[0]["notice"] is None
    assert _titles(notices) == []
    saved = store.get_watch(watch["id"], OWNER)
    assert saved is not None
    assert saved["baseline_set"] is True
    assert saved["last_change_text"] == ""
    assert saved["failure_count"] == 0


def test_page_real_text_change_gives_one_notice_with_first_changed_line_and_never_repeats(
    tmp_path,
) -> None:
    path, store, notices, watch = _page_watch(tmp_path)
    noon = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
    run_due_watches(path, now=noon, page_fetcher=lambda _url: PAGE_HTML)

    changed = run_due_watches(
        path,
        now=noon + timedelta(minutes=15),
        force=True,
        page_fetcher=lambda _url: PAGE_HTML_CHANGED,
    )
    assert changed[0]["status"] == "changed"
    assert _titles(notices) == [
        "page changed: Harbor page: New line: fresh pastries every Friday."
    ]
    saved = store.get_watch_row(watch["id"], OWNER)
    assert saved is not None
    assert saved["last_change_text"] == "New line: fresh pastries every Friday."
    first_fingerprint = saved["fingerprint"]
    assert first_fingerprint
    public = store.get_watch(watch["id"], OWNER)
    assert public is not None and "fingerprint" not in public

    repeated = run_due_watches(
        path,
        now=noon + timedelta(minutes=30),
        force=True,
        page_fetcher=lambda _url: PAGE_HTML_CHANGED,
    )
    assert repeated[0]["status"] == "unchanged"
    assert repeated[0]["notice"] is None
    assert len(_titles(notices)) == 1
    assert store.get_watch_row(watch["id"], OWNER)["fingerprint"] == first_fingerprint


def test_timestamps_and_ad_lines_do_not_change_the_page_fingerprint() -> None:
    first = "Harbor Coffee Roasters\nOpen daily from 8am\n10:30 AM\nAdvertisement\nUpdated 3 minutes ago\nHouse filter"
    second = "Harbor Coffee Roasters\nOpen daily from 8am\n4:05 PM\nSponsored\nUpdated 9 hours ago\nHouse filter"
    assert normalize_readable_text(first) == (
        "Harbor Coffee Roasters\nOpen daily from 8am\nHouse filter"
    )
    assert fingerprint_text(first) == fingerprint_text(second)


def test_repo_first_look_sets_baseline_and_new_issue_is_reported_once(tmp_path) -> None:
    path = _watch_db(tmp_path)
    store = WatchStore(path)
    notices = AutonomyStore(path)
    watch = store.add_watch(
        OWNER,
        kind="repo",
        value="HillaryShehid/NexusCore-2.0",
        name="Nexus repo",
        interval="1h",
    )
    data = {
        "issues": [
            {"id": 1, "number": 1, "title": "Slow first reply"},
            {"id": 2, "number": 2, "title": "Pull request", "pull_request": {}},
        ],
        "commits": [{"sha": "aaa111", "commit": {"message": "Initial commit\n\nBody"}}],
        "releases": [{"id": 10, "tag_name": "v1.0.0", "name": "First release"}],
    }

    def github_get(url: str, _params):
        if url.endswith("/issues"):
            return list(data["issues"])
        if url.endswith("/commits"):
            return list(data["commits"])
        if url.endswith("/releases"):
            return list(data["releases"])
        raise AssertionError(url)

    noon = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
    baseline = run_due_watches(path, now=noon, github_get=github_get)
    assert baseline[0]["status"] == "baseline"
    assert _titles(notices) == []

    data["issues"].insert(
        0, {"id": 3, "number": 3, "title": "phone layout breaks at 360px"}
    )
    reported = run_due_watches(
        path, now=noon + timedelta(hours=1), force=True, github_get=github_get
    )
    assert reported[0]["status"] == "changed"
    assert _titles(notices) == [
        "new issue in HillaryShehid/NexusCore-2.0: phone layout breaks at 360px"
    ]
    assert store.get_watch(watch["id"], OWNER)["last_change_text"] == (
        "new issue in HillaryShehid/NexusCore-2.0: phone layout breaks at 360px"
    )

    again = run_due_watches(
        path, now=noon + timedelta(hours=2), force=True, github_get=github_get
    )
    assert again[0]["status"] == "unchanged"
    assert len(_titles(notices)) == 1

    data["commits"].insert(
        0, {"sha": "bbb222", "commit": {"message": "Fix phone layout\n\nDetails"}}
    )
    commit_result = run_due_watches(
        path, now=noon + timedelta(hours=3), force=True, github_get=github_get
    )
    assert commit_result[0]["notice"] == (
        "new commit in HillaryShehid/NexusCore-2.0: Fix phone layout"
    )

    data["releases"].insert(
        0, {"id": 11, "tag_name": "v1.1.0", "name": "Phone fix release"}
    )
    release_result = run_due_watches(
        path, now=noon + timedelta(hours=4), force=True, github_get=github_get
    )
    assert release_result[0]["notice"] == (
        "new release in HillaryShehid/NexusCore-2.0: Phone fix release"
    )
    assert len(_titles(notices)) == 3


def test_mailbox_shows_sender_and_subject_only_and_never_repeats(tmp_path) -> None:
    path = _watch_db(tmp_path)
    store = WatchStore(path)
    notices = AutonomyStore(path)
    watch = store.add_watch(
        OWNER,
        kind="mailbox",
        value="",
        name="Nexus inbox",
        interval="15m",
    )
    messages = [
        {
            "message_id": "m1",
            "from": "Hana Sato <hana@example.com>",
            "subject": "Wholesale question",
            "body": "PRIVATE BODY ONE",
            "attachments": [{"filename": "private-one.pdf"}],
        }
    ]

    def lister(**_kwargs):
        return {"messages": list(messages)}

    noon = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
    baseline = run_due_watches(path, now=noon, mailbox_lister=lister)
    assert baseline[0]["status"] == "baseline"
    assert _titles(notices) == []

    messages.insert(
        0,
        {
            "message_id": "m2",
            "from": "Sam Customer <sam@example.com>",
            "subject": "Question about the quote",
            "body": "SECRET BODY TEXT",
            "attachments": [{"filename": "secret-contract.pdf"}],
        },
    )
    changed = run_due_watches(
        path, now=noon + timedelta(minutes=15), force=True, mailbox_lister=lister
    )
    assert changed[0]["notice"] == (
        "new mail in mailbox: Sam Customer - Question about the quote"
    )
    titles = _titles(notices)
    assert titles == ["new mail in mailbox: Sam Customer - Question about the quote"]
    assert "SECRET BODY TEXT" not in json.dumps(changed)
    assert "secret-contract.pdf" not in json.dumps(titles)
    saved = store.get_watch(watch["id"], OWNER)
    assert saved is not None
    assert saved["last_change_text"] == (
        "new mail in mailbox: Sam Customer - Question about the quote"
    )

    again = run_due_watches(
        path, now=noon + timedelta(minutes=30), force=True, mailbox_lister=lister
    )
    assert again[0]["status"] == "unchanged"
    assert len(_titles(notices)) == 1


def test_watch_pauses_after_three_failures_and_tells_the_owner_once(tmp_path) -> None:
    path, store, notices, watch = _page_watch(tmp_path)
    calls = {"count": 0}

    def failing_fetch(_url: str) -> str:
        calls["count"] += 1
        raise RuntimeError("The page returned HTTP 503.")

    start = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
    for index in range(2):
        result = run_due_watches(
            path,
            now=start + timedelta(minutes=15 * index),
            force=True,
            page_fetcher=failing_fetch,
        )
        assert result[0]["status"] == "failed"
        assert result[0]["notice"] is None
        saved = store.get_watch(watch["id"], OWNER)
        assert saved is not None
        assert saved["paused"] is False
        assert saved["failure_count"] == index + 1
        assert _titles(notices) == []

    third = run_due_watches(
        path,
        now=start + timedelta(minutes=30),
        force=True,
        page_fetcher=failing_fetch,
    )
    assert third[0]["status"] == "paused"
    assert third[0]["notice"] == "watch paused after 3 failed checks: Harbor page"
    assert _titles(notices) == ["watch paused after 3 failed checks: Harbor page"]
    saved = store.get_watch(watch["id"], OWNER)
    assert saved is not None
    assert saved["paused"] is True
    assert saved["failure_count"] == 3

    fourth = run_due_watches(
        path,
        now=start + timedelta(minutes=45),
        force=True,
        page_fetcher=failing_fetch,
    )
    assert fourth == []
    assert calls["count"] == 3
    assert _titles(notices) == ["watch paused after 3 failed checks: Harbor page"]


@pytest.mark.anyio
async def test_owner_watch_routes_are_owner_only_and_validate_values(tmp_path) -> None:
    app = create_app([], auth_required=True)
    app.state.setup_token = "test-setup-code"
    app.state.keys_dir = str(tmp_path / "keys")
    database = tmp_path / "watch-api.db"
    app.state.database_path = str(database)
    chat = ChatStore(database)
    memory = MemoryStore(database)
    app.dependency_overrides[get_store] = lambda: chat
    app.dependency_overrides[get_memory_store] = lambda: memory
    app.dependency_overrides[get_user_store] = lambda: UserStore(database)
    app.dependency_overrides[get_gateway] = lambda: RecordingGateway()
    app.dependency_overrides[get_status_gateway] = lambda: ModelGateway(
        base_url="", api_key="", model=""
    )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        owner = await client.post(
            "/api/auth/signup",
            json={
                "email": "owner@example.com",
                "password": "a-good-password",
                "setup_token": "test-setup-code",
            },
        )
        jane = await client.post(
            "/api/auth/signup",
            json={
                "email": "jane@example.com",
                "password": "a-good-password",
                "setup_token": "test-setup-code",
            },
        )
        owner_headers = {"Authorization": f"Bearer {owner.json()['token']}"}
        jane_headers = {"Authorization": f"Bearer {jane.json()['token']}"}

        assert (await client.get("/api/admin/watches", headers=jane_headers)).status_code == 403
        empty = await client.get("/api/admin/watches", headers=owner_headers)
        assert empty.status_code == 200
        assert empty.json() == []

        added = await client.post(
            "/api/admin/watches",
            headers=owner_headers,
            json={
                "kind": "page",
                "name": "Harbor page",
                "value": "https://example.com/coffee",
                "interval": "15m",
            },
        )
        assert added.status_code == 201, added.text
        watch = added.json()
        assert watch["kind"] == "page"
        assert watch["interval"] == "15m"
        assert watch["enabled"] is True
        assert watch["baseline_set"] is False
        assert watch["last_change_text"] == ""

        bad = await client.post(
            "/api/admin/watches",
            headers=owner_headers,
            json={"kind": "repo", "value": "not a repo", "interval": "1h"},
        )
        assert bad.status_code == 422
        assert "owner/name" in bad.json()["detail"]

        listed = await client.get("/api/admin/watches", headers=owner_headers)
        assert [row["id"] for row in listed.json()] == [watch["id"]]

        off = await client.patch(
            f"/api/admin/watches/{watch['id']}",
            headers=owner_headers,
            json={"enabled": False},
        )
        assert off.status_code == 200
        assert off.json()["enabled"] is False

        removed = await client.delete(
            f"/api/admin/watches/{watch['id']}", headers=owner_headers
        )
        assert removed.status_code == 204
        assert (await client.get("/api/admin/watches", headers=owner_headers)).json() == []
        missing = await client.delete(
            f"/api/admin/watches/{watch['id']}", headers=owner_headers
        )
        assert missing.status_code == 404


class RecordingGateway:
    def reply(self, history, *, context=None, image=None):
        return ModelReply(text="Hi.", source="mock")
