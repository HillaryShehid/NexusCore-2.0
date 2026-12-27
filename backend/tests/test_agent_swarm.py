"""Agent swarm: review, safe fix, approval gates, lesson reuse and the report."""

from __future__ import annotations

from contextlib import closing
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.api.auth import AuthUser, get_current_user
from app.core.config import settings
from app.db import LOCAL_USER_ID, connect
from app.main import create_app
from app.services.agent_swarm import (
    AgentSwarmStore,
    report_date_for,
    run_swarm_sweep,
    should_auto_sweep,
)
from app.services.auth_store import UserStore
from app.services.autonomy_store import AutonomyStore
from app.services.built_site_store import BuiltSiteStore
from app.services.launch_checklist import evaluate_build
from app.services.long_jobs import LongJobStore
from app.services.owner_store import OwnerStore
from app.services.quote_intake import resolve_owner_user_id
from app.services.reel_store import ReelStore
from app.services.researcher_store import ResearcherStore
from app.services.run_log import RunLessonStore, RunLogStore
from app.services.site_builder import build_prompt
from app.services.site_review import SiteLessonStore
from tests.guide_fixture import GUIDE_SITE_HTML

UTC = timezone.utc


def _setup(tmp_path, name: str):
    path = tmp_path / name
    UserStore(path)
    owner = resolve_owner_user_id(path)
    return path, owner


def _review_for(store: AgentSwarmStore, owner: str, source: str, source_id: str):
    rows = store.list_reviews(owner, limit=200, source=source)
    return [row for row in rows if row["source_id"] == source_id][0]


def test_site_review_flags_problems_and_safe_fix_clears_the_checklist(tmp_path) -> None:
    path, owner = _setup(tmp_path, "swarm-site.db")
    assert evaluate_build(GUIDE_SITE_HTML, kind="site")["required_failed"]
    site = BuiltSiteStore(path).create(
        prompt="A coffee roaster site",
        title="Harbor Coffee",
        html=GUIDE_SITE_HTML,
        user_id=owner,
    )
    now = datetime.now(UTC)

    result = run_swarm_sweep(path, user_id=owner, now=now)

    assert result["status"] == "ran"
    assert result["fixed"] >= 1
    store = AgentSwarmStore(path)
    review = _review_for(store, owner, "built_site", site["id"])
    assert review["verdict"] == "weak"
    assert review["status"] == "fixed"
    assert review["fix_id"]
    assert review["lesson_id"]
    assert review["problems"]
    assert any("Checklist:" in item for item in review["problems"])
    updated = BuiltSiteStore(path).get(site["id"], owner)
    assert updated is not None
    assert updated["html"] != GUIDE_SITE_HTML
    assert updated["checklist"]["required_failed"] == []
    assert updated["launch_ready"] is True

    report = result["report"]
    assert report["report_date"] == report_date_for(now)
    assert any(item["review_id"] == review["id"] for item in report["broke"])
    fixed = [item for item in report["fixed"] if item["review_id"] == review["id"]]
    assert fixed and fixed[0]["action"] == "site_adjust"
    assert "needs" not in report["summary"] or "0 need" in report["summary"]
    # The report is stored for Nexus and the morning notice exists once.
    saved = store.get_report(owner)
    assert saved is not None and saved["summary"] == report["summary"]
    notices = AutonomyStore(path).list_notices(owner, limit=20)
    assert any(row["kind"] == "swarm_report" for row in notices)


def test_reel_safe_fix_retries_a_transient_failure_only_once(tmp_path) -> None:
    path, owner = _setup(tmp_path, "swarm-reel.db")
    reels = ReelStore(path)
    source = reels.create_job(
        owner,
        {
            "title": "Tea reel",
            "kind": "reel",
            "source_type": "topic",
            "topic": "Green tea in 30 seconds",
            "phase": "preview",
        },
    )
    reels.update_job(
        source["id"],
        status="failed",
        stage="failed",
        error="ffmpeg exited with code 1 after a temporary device error",
    )
    calls: list[str] = []

    def fake_runner(job_id, store):
        calls.append(job_id)

    now = datetime.now(UTC)
    result = run_swarm_sweep(path, user_id=owner, now=now, reel_runner=fake_runner)
    assert result["status"] == "ran"
    assert len(calls) == 1
    retry_id = calls[0]
    assert retry_id != source["id"]
    retry = reels.get_job(retry_id, owner)
    assert retry is not None and retry["status"] == "queued"

    store = AgentSwarmStore(path)
    review = _review_for(store, owner, "reel_job", source["id"])
    assert review["verdict"] == "fail"
    assert review["status"] == "fixed"
    assert any("ffmpeg" in item for item in review["problems"])
    fixed = [item for item in result["report"]["fixed"] if item["review_id"] == review["id"]]
    assert fixed and fixed[0]["action"] == "retry_reel"

    # A second sweep sees the same failed source and does not retry it again.
    second = run_swarm_sweep(
        path, user_id=owner, now=now + timedelta(minutes=5), reel_runner=fake_runner
    )
    assert second["status"] == "ran"
    assert calls == [retry_id]
    assert second["reviewed"] == 0


def test_outreach_failure_is_gated_and_never_sends(tmp_path) -> None:
    path, owner = _setup(tmp_path, "swarm-outreach.db")
    leads = ResearcherStore(path)
    lead = leads.create_lead(
        owner,
        {
            "name": "Willow Cafe",
            "category": "Cafe",
            "address": "1 Main St",
            "website": "https://willow.example",
            "suggested_email": "hello@willow.example",
            "score": 80,
        },
        company_id=None,
        query="cafes",
        niche="cafe",
        place="Toronto",
    )
    leads.update_lead(
        owner,
        lead["id"],
        status="failed",
        outreach_error="AgentMail is not configured. Set AGENTMAIL_API_KEY.",
        send_failure_count=1,
    )

    result = run_swarm_sweep(path, user_id=owner, now=datetime.now(UTC))

    assert result["status"] == "ran"
    store = AgentSwarmStore(path)
    review = _review_for(store, owner, "outreach", lead["id"])
    assert review["verdict"] == "fail"
    assert review["status"] == "needs_owner"
    assert any("AgentMail" in item for item in review["problems"])
    fixed_row = [
        item for item in result["report"]["needs_owner"] if item["review_id"] == review["id"]
    ]
    assert fixed_row and fixed_row[0]["action"] == "retry_outreach"
    assert "did not send" in fixed_row[0]["detail"]
    # The lead was not sent, approved or changed by the swarm.
    after = leads.get_lead(owner, lead["id"])
    assert after["status"] == "failed"
    assert after["sent_at"] in (None, "")
    assert after["outreach_error"] == "AgentMail is not configured. Set AGENTMAIL_API_KEY."
    with closing(connect(path)) as connection:
        sent = connection.execute(
            "SELECT COUNT(*) AS total FROM researcher_outreach_sends WHERE lead_id = ?",
            (lead["id"],),
        ).fetchone()
    assert int(sent["total"]) == 0
    # The risky change is a pending owner proposal, not an action.
    proposals = OwnerStore(path).list_proposals(owner, status="pending", limit=20)
    assert any(row["title"] == "Retry outreach email: Willow Cafe" for row in proposals)
    assert review["proposal_id"].startswith("fix_")
    # The learner saved an email lesson from the failure.
    lessons = RunLessonStore(path).list_lessons(owner)
    assert any(
        row["job_kind"] == "email" and "Outreach check" in row["lesson"] for row in lessons
    )


def test_money_blocked_run_and_failed_build_wait_for_owner(tmp_path) -> None:
    path, owner = _setup(tmp_path, "swarm-gates.db")
    site = BuiltSiteStore(path).create(
        prompt="A bakery site",
        title="Broken Bakery",
        status="failed",
        error="The model timed out.",
        user_id=owner,
    )
    run = RunLogStore(path).record_run(
        owner,
        "site_build",
        outcome="blocked",
        title="Paid landing build",
        error="Spend limit reached.",
        summary="Spend limit reached.",
    )
    assert run is not None

    result = run_swarm_sweep(path, user_id=owner, now=datetime.now(UTC))

    assert result["status"] == "ran"
    store = AgentSwarmStore(path)
    site_review = _review_for(store, owner, "built_site", site["id"])
    assert site_review["verdict"] == "fail"
    assert site_review["status"] == "needs_owner"
    run_review = _review_for(store, owner, "run", run["id"])
    assert run_review["verdict"] == "blocked"
    assert run_review["status"] == "needs_owner"
    assert any("money guard" in item.lower() for item in run_review["problems"])
    needs = result["report"]["needs_owner"]
    money = [item for item in needs if item["review_id"] == run_review["id"]]
    assert money and money[0]["action"] == "approve_spend"
    assert "cannot spend money or raise limits" in money[0]["detail"]
    rebuild = [item for item in needs if item["review_id"] == site_review["id"]]
    assert rebuild and rebuild[0]["action"] == "rebuild_site"
    assert "needs your OK" in rebuild[0]["detail"]
    # Neither risky action ran: the failed site is still empty and no new site exists.
    same_site = BuiltSiteStore(path).get(site["id"], owner)
    assert same_site["status"] == "failed" and same_site["html"] == ""
    assert len(BuiltSiteStore(path).list(owner)) == 1
    proposals = OwnerStore(path).list_proposals(owner, status="pending", limit=20)
    titles = {row["title"] for row in proposals}
    assert "Review blocked run: Paid landing build" in titles
    assert "Rebuild failed site: Broken Bakery" in titles


def test_safe_long_job_retry_resumes_research_but_not_outreach(tmp_path) -> None:
    path, owner = _setup(tmp_path, "swarm-long.db")
    long_jobs = LongJobStore(path)
    safe_job = long_jobs.create_job(
        owner,
        "research_sweep",
        "Sweep cafes",
        steps=[{"key": "research", "title": "Research"}],
        status="paused",
    )
    risky_job = long_jobs.create_job(
        owner,
        "outreach_batch",
        "Send emails",
        steps=[{"key": "send:1", "title": "Send"}],
        status="paused",
    )
    runs = RunLogStore(path)
    safe_run = runs.record_run(
        owner,
        "research",
        outcome="failed",
        job_ref=safe_job["id"],
        title="Sweep cafes",
        steps=[
            {
                "index": 0,
                "key": "research",
                "title": "Research",
                "status": "failed",
                "error": "Connection reset by peer",
            }
        ],
        error="Connection reset by peer",
    )
    risky_run = runs.record_run(
        owner,
        "email",
        outcome="failed",
        job_ref=risky_job["id"],
        title="Send emails",
        steps=[
            {
                "index": 0,
                "key": "send:1",
                "title": "Send",
                "status": "failed",
                "error": "AgentMail is not configured.",
            }
        ],
        error="AgentMail is not configured.",
    )
    assert safe_run and risky_run
    calls: list[str] = []

    def fake_runner(job_id, user_id, database_path):
        calls.append(job_id)

    result = run_swarm_sweep(
        path, user_id=owner, now=datetime.now(UTC), job_runner=fake_runner
    )

    assert result["status"] == "ran"
    assert calls == [safe_job["id"]]
    assert LongJobStore(path).get_job(safe_job["id"], owner)["status"] == "running"
    assert LongJobStore(path).get_job(risky_job["id"], owner)["status"] == "paused"
    store = AgentSwarmStore(path)
    safe_review = _review_for(store, owner, "run", safe_run["id"])
    risky_review = _review_for(store, owner, "run", risky_run["id"])
    assert safe_review["status"] == "fixed"
    assert risky_review["status"] == "needs_owner"
    risky_fix = [
        item for item in result["report"]["needs_owner"] if item["review_id"] == risky_review["id"]
    ]
    assert risky_fix and risky_fix[0]["action"] == "resume_outreach_job"
    assert "did not resume" in risky_fix[0]["detail"]
    proposals = OwnerStore(path).list_proposals(owner, status="pending", limit=20)
    assert any(row["title"] == "Resume outreach job: Send emails" for row in proposals)


def test_lesson_is_saved_and_reused_by_the_next_site_prompt(tmp_path) -> None:
    path, owner = _setup(tmp_path, "swarm-lesson.db")
    BuiltSiteStore(path).create(
        prompt="A coffee roaster site",
        title="Harbor Coffee",
        html=GUIDE_SITE_HTML,
        user_id=owner,
    )

    run_swarm_sweep(path, user_id=owner, now=datetime.now(UTC))

    lessons = RunLessonStore(path).list_lessons(owner)
    saved = [row for row in lessons if "Site check:" in row["lesson"]]
    assert saved
    lesson_text = saved[0]["lesson"]
    assert saved[0]["job_kind"] == "site_build"

    # The next site build reads site lessons plus run lessons from the same store.
    served = SiteLessonStore(path).relevant_lessons(owner, site_type_key="restaurant")
    assert any(lesson_text in row["lesson"] for row in served)
    prompt = build_prompt("Another coffee shop", "restaurant", None, kind="site", lessons=served)
    assert lesson_text in prompt
    # Reading the lesson for the next job counts as reuse.
    reused = RunLessonStore(path).list_lessons(owner)
    assert any(
        row["lesson"] == lesson_text and int(row["hit_count"]) >= 2 for row in reused
    )


def test_auto_sweep_runs_only_overnight_and_not_too_often(tmp_path) -> None:
    path, owner = _setup(tmp_path, "swarm-schedule.db")
    # December in Toronto is UTC-5: 08:00 UTC is 03:00 local, 15:00 UTC is 10:00 local.
    night = datetime(2026, 12, 17, 8, 0, tzinfo=UTC)
    day = datetime(2026, 12, 17, 15, 0, tzinfo=UTC)
    assert should_auto_sweep(path, owner, night) is True
    assert should_auto_sweep(path, owner, day) is False
    assert report_date_for(night) == "2026-12-17"
    # 23:30 local on Dec 17 belongs to the Dec 18 morning report.
    late = datetime(2026, 12, 18, 4, 30, tzinfo=UTC)
    assert report_date_for(late) == "2026-12-18"
    AgentSwarmStore(path).set_last_auto_sweep(owner, night)
    assert should_auto_sweep(path, owner, night + timedelta(hours=1)) is False
    assert should_auto_sweep(path, owner, night + timedelta(hours=3)) is True


def test_swarm_api_sweep_report_reviews_and_status(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("NEXUS_SWARM_SCHEDULER", "0")
    database = tmp_path / "swarm-api.db"
    app = create_app([], auth_required=False)
    app.state.setup_token = ""
    app.state.database_path = str(database)
    monkeypatch.setattr(settings, "database_path", str(database))
    UserStore(database)
    owner = resolve_owner_user_id(database)
    BuiltSiteStore(database).create(
        prompt="A coffee roaster site",
        title="Harbor Coffee",
        html=GUIDE_SITE_HTML,
        user_id=owner,
    )
    app.dependency_overrides[get_current_user] = lambda: AuthUser(
        id=LOCAL_USER_ID, display_name="Owner", is_admin=True, local=True
    )

    with TestClient(app) as client:
        swept = client.post("/api/swarm/sweep", json={"force": True})
        assert swept.status_code == 200, swept.text
        body = swept.json()
        assert body["status"] == "ran"
        assert body["fixed"] >= 1
        assert body["trigger"] == "manual"

        report = client.get("/api/swarm/report")
        assert report.status_code == 200, report.text
        payload = report.json()["report"]
        assert payload is not None
        assert payload["report_date"] == body["report_date"]
        assert payload["fixed"]

        reviews = client.get("/api/swarm/reviews?source=built_site")
        assert reviews.status_code == 200, reviews.text
        items = reviews.json()["items"]
        assert items and items[0]["problems"]

        status = client.get("/api/swarm/status")
        assert status.status_code == 200, status.text
        assert status.json()["report_date"] == body["report_date"]
