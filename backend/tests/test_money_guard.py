"""Money guard: free, under-limit, over-limit, one-job approval, limits, month reset."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.auth import get_user_store
from app.api.chat import get_gateway, get_memory_store, get_store
from app.api.status import get_status_gateway
from app.core.config import settings
from app.main import create_app
from app.services.auth_store import UserStore
from app.services.chat_store import ChatStore
from app.services.memory_store import MemoryStore
from app.services.model_gateway import ModelGateway, ModelReply, ProviderError
from app.services.money_guard import (
    DEFAULT_JOB_LIMIT_CENTS,
    DEFAULT_MONTHLY_LIMIT_CENTS,
    MoneyGuard,
    estimate_chat_cost,
    estimate_job,
    format_usd,
)


class RecordingGateway:
    """No provider configuration: a free/mock route."""

    def __init__(self, text: str = "Free answer.") -> None:
        self.text = text
        self.calls = 0

    def reply(self, history, *, context=None, image=None):
        self.calls += 1
        return ModelReply(text=self.text, source="model")


class PaidGateway:
    """Configured paid provider route with reported usage tokens."""

    configured = True
    base_url = "https://api.openai.com/v1"
    model = "gpt-4o-mini"

    def __init__(self) -> None:
        self.calls = 0

    def reply(self, history, *, context=None, image=None):
        self.calls += 1
        return ModelReply(
            text="Paid answer.",
            source="model",
            routing={"provider": "openai", "model": "gpt-4o-mini"},
            usage=[
                {
                    "provider": "openai",
                    "model": "gpt-4o-mini",
                    "tokens_in": 1200,
                    "tokens_out": 600,
                }
            ],
        )


class FailingPaidGateway(PaidGateway):
    def reply(self, history, *, context=None, image=None):
        self.calls += 1
        raise ProviderError("provider down")


def build_hosted(tmp_path: Path, gateway):
    app = create_app([], auth_required=True)
    app.state.setup_token = "test-setup-code"
    app.state.keys_dir = str(tmp_path / "keys")
    database = tmp_path / "money-guard.db"
    app.state.database_path = str(database)
    store = ChatStore(database)
    memory = MemoryStore(database)
    app.dependency_overrides[get_store] = lambda: store
    app.dependency_overrides[get_memory_store] = lambda: memory
    app.dependency_overrides[get_gateway] = lambda: gateway
    app.dependency_overrides[get_user_store] = lambda: UserStore(database)
    app.dependency_overrides[get_status_gateway] = lambda: ModelGateway(
        base_url="", api_key="", model=""
    )
    return app, database, gateway


def client_for(app) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def signup(client: AsyncClient, email: str) -> dict:
    response = await client.post(
        "/api/auth/signup",
        json={
            "email": email,
            "password": "a-good-password",
            "setup_token": "test-setup-code",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(autouse=True)
def _isolated_pools(tmp_path, monkeypatch):
    from app.services import nexus_router

    monkeypatch.setattr(settings, "keys_path", str(tmp_path / "legacy-keys.json"))
    nexus_router._user_pools.clear()
    yield
    nexus_router._user_pools.clear()


def test_free_route_estimate_is_zero_and_does_not_warn(tmp_path) -> None:
    guard = MoneyGuard(tmp_path / "free.db")
    assert estimate_chat_cost(RecordingGateway(), "Hello there", image=False) == 0
    decision = guard.start(
        user_id="owner-a",
        kind="paid_model_call",
        label="Chat model call",
        estimate_cents=0,
    )
    assert decision["run"] is True
    assert decision["outcome"] == "free"
    assert decision["line"] is None
    assert decision["question"] is None
    assert decision["job_id"] is None
    assert guard.state()["spent_cents"] == 0
    assert guard.state()["jobs"] == []


def test_free_only_guard_stops_paid_jobs_even_with_approval_and_allows_free_jobs(
    tmp_path,
) -> None:
    guard = MoneyGuard(tmp_path / "free-only.db")
    assert guard.state()["free_only"] is False
    state = guard.set_limits(free_only=True)
    assert state["free_only"] is True

    free = guard.start(
        user_id="owner-a",
        kind="paid_model_call",
        label="Chat model call",
        estimate_cents=0,
    )
    assert free["run"] is True
    assert free["outcome"] == "free"

    for approve in (False, True):
        stopped = guard.start(
            user_id="owner-a",
            kind="paid_model_call",
            label="Chat model call",
            estimate_cents=4,
            service="openai/gpt-4o-mini",
            approve=approve,
        )
        assert stopped["run"] is False
        assert stopped["outcome"] == "free_only"
        assert stopped["requires_approval"] is False
        assert stopped["job_id"] is None
        assert "free-only guard is on" in stopped["question"]
        assert "$0.04" in stopped["question"]
    assert guard.state()["jobs"] == []
    assert guard.state()["spent_cents"] == 0

    # Turning the guard off allows the same paid job again.
    guard.set_free_only(False)
    allowed = guard.start(
        user_id="owner-a",
        kind="paid_model_call",
        label="Chat model call",
        estimate_cents=4,
    )
    assert allowed["run"] is True
    assert allowed["outcome"] == "under"


def test_under_limit_has_short_cost_line_and_runs(tmp_path) -> None:
    guard = MoneyGuard(tmp_path / "under.db")
    guard.set_limits(monthly_limit_cents=500, job_limit_cents=100)
    decision = guard.start(
        user_id="owner-a",
        kind="paid_model_call",
        label="Chat model call",
        estimate_cents=4,
        service="openai/gpt-4o-mini",
    )
    assert decision["run"] is True
    assert decision["outcome"] == "under"
    assert decision["line"] == "This job may cost about $0.04"
    assert decision["question"] is None
    assert decision["job_id"] is not None
    guard.finish(decision["job_id"], actual_cents=3)
    state = guard.state()
    assert state["spent_cents"] == 3
    assert state["left_cents"] == 497
    job = state["jobs"][0]
    assert job["estimate_cents"] == 4
    assert job["actual_cents"] == 3
    assert job["cost_cents"] == 3
    assert job["service"] == "openai/gpt-4o-mini"
    assert job["status"] == "succeeded"


def test_over_limit_stops_with_plain_question_and_approval_is_one_job(tmp_path) -> None:
    guard = MoneyGuard(tmp_path / "over.db")
    guard.set_limits(monthly_limit_cents=500, job_limit_cents=100)
    stopped = guard.start(
        user_id="owner-a",
        kind="paid_model_call",
        label="Big job",
        estimate_cents=120,
    )
    assert stopped["run"] is False
    assert stopped["outcome"] == "over"
    assert stopped["requires_approval"] is True
    assert stopped["job_id"] is None
    assert stopped["question"] == (
        "This job may cost about $1.20, and your limit is $1.00. Run it anyway?"
    )
    # Nothing was spent by the stopped job.
    assert guard.state()["spent_cents"] == 0
    assert guard.state()["jobs"] == []

    approved = guard.start(
        user_id="owner-a",
        kind="paid_model_call",
        label="Big job",
        estimate_cents=120,
        approve=True,
    )
    assert approved["run"] is True
    assert approved["outcome"] == "approved"
    assert approved["line"] == "This job may cost about $1.20"
    guard.finish(approved["job_id"])
    assert guard.state()["spent_cents"] == 120

    # The next job is asked again; approval was not remembered.
    again = guard.start(
        user_id="owner-a",
        kind="paid_model_call",
        label="Big job",
        estimate_cents=120,
    )
    assert again["run"] is False
    assert again["question"] == stopped["question"]


def test_monthly_limit_math_and_month_reset(tmp_path) -> None:
    guard = MoneyGuard(tmp_path / "month.db")
    assert guard.limits() == (DEFAULT_MONTHLY_LIMIT_CENTS, DEFAULT_JOB_LIMIT_CENTS)
    guard.set_limits(monthly_limit_cents=100, job_limit_cents=100)
    november = datetime(2026, 11, 30, 23, 30, tzinfo=timezone.utc)
    december = datetime(2026, 12, 1, 0, 5, tzinfo=timezone.utc)

    first = guard.start(
        user_id="owner-a",
        kind="paid_model_call",
        label="November job",
        estimate_cents=60,
        now=november,
    )
    assert first["run"] is True
    guard.finish(first["job_id"], actual_cents=40, now=november)
    nov_state = guard.state(now=november)
    assert nov_state["month"] == "2026-11"
    assert nov_state["spent_cents"] == 40
    assert nov_state["left_cents"] == 60

    # A new month starts at zero, so the November job does not count.
    dec_state = guard.state(now=december)
    assert dec_state["month"] == "2026-12"
    assert dec_state["spent_cents"] == 0
    assert dec_state["left_cents"] == 100

    dec_job = guard.start(
        user_id="owner-a",
        kind="paid_model_call",
        label="December job",
        estimate_cents=70,
        now=december,
    )
    assert dec_job["run"] is True
    guard.finish(dec_job["job_id"], now=december)
    assert guard.state(now=december)["spent_cents"] == 70
    assert guard.state(now=december)["left_cents"] == 30

    # 70 spent + 40 more would pass the monthly limit ($1.00).
    stopped = guard.start(
        user_id="owner-a",
        kind="paid_model_call",
        label="Too much this month",
        estimate_cents=40,
        now=december,
    )
    assert stopped["run"] is False
    assert stopped["question"] == (
        "This job may cost about $0.40, and your monthly limit is $1.00. "
        "Run it anyway?"
    )
    assert guard.state(now=december)["spent_cents"] == 70


def test_failed_job_costs_nothing_and_says_so(tmp_path) -> None:
    guard = MoneyGuard(tmp_path / "failed.db")
    decision = guard.start(
        user_id="owner-a",
        kind="site_deploy",
        label="Publish site",
        estimate_cents=5,
        service="Cloudflare Workers",
    )
    assert decision["run"] is True
    with pytest.raises(RuntimeError):
        with guard.tracking(decision):
            raise RuntimeError("Cloudflare said no")
    state = guard.state()
    assert state["spent_cents"] == 0
    job = state["jobs"][0]
    assert job["status"] == "failed"
    assert job["failed"] is True
    assert job["estimate_cents"] == 5
    assert job["actual_cents"] == 0
    assert job["cost_cents"] == 0
    assert job["error"] == "Cloudflare said no"


def test_fixed_job_price_table_and_formatting() -> None:
    assert format_usd(0) == "$0.00"
    assert format_usd(4) == "$0.04"
    assert format_usd(120) == "$1.20"
    assert estimate_job("site_deploy") == 5
    assert estimate_job("custom_domain") == 10
    assert estimate_job("outbound_email", 3) == 3
    assert estimate_job("hosted_browser", 2) == 4
    assert estimate_job("hosted_crawl", 2) == 4
    assert estimate_job("unknown") == 0


@pytest.mark.anyio
async def test_chat_paid_job_under_limit_shows_cost_line_and_tracks_spend(tmp_path) -> None:
    gateway = PaidGateway()
    app, database, _ = build_hosted(tmp_path, gateway)
    async with client_for(app) as client:
        owner = await signup(client, "owner@example.com")
        response = await client.post(
            "/api/chat",
            headers=bearer(owner["token"]),
            json={"message": "Hello there"},
        )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["reply"] == "Paid answer."
    assert body["cost"]["estimate_cents"] > 0
    assert body["cost"]["outcome"] == "under"
    assert body["cost"]["line"].startswith("This job may cost about $0.")
    assert body["routing"]["cost_line"] == body["cost"]["line"]

    state = MoneyGuard(database).state()
    assert state["spent_cents"] == body["cost"]["cost_cents"]
    assert len(state["jobs"]) == 1
    job = state["jobs"][0]
    assert job["kind"] == "paid_model_call"
    assert job["status"] == "succeeded"
    assert job["service"] == "openai/gpt-4o-mini"
    assert job["actual_cents"] is not None


@pytest.mark.anyio
async def test_chat_paid_job_over_limit_stops_then_runs_once_and_asks_again(tmp_path) -> None:
    gateway = PaidGateway()
    app, database, _ = build_hosted(tmp_path, gateway)
    MoneyGuard(database).set_limits(monthly_limit_cents=500, job_limit_cents=0)
    async with client_for(app) as client:
        owner = await signup(client, "owner@example.com")
        headers = bearer(owner["token"])
        stopped = await client.post(
            "/api/chat", headers=headers, json={"message": "Hello there"}
        )
        assert stopped.status_code == 409, stopped.text
        detail = stopped.json()["detail"]
        assert detail["code"] == "cost_guard"
        assert detail["message"].endswith(
            "and your limit is $0.00. Run it anyway?"
        )
        assert gateway.calls == 0
        assert MoneyGuard(database).state()["jobs"] == []

        approved = await client.post(
            "/api/chat",
            headers=headers,
            json={"message": "Hello there", "approve_cost": True},
        )
        assert approved.status_code == 200, approved.text
        assert gateway.calls == 1
        assert approved.json()["cost"]["outcome"] == "approved"

        next_question = await client.post(
            "/api/chat", headers=headers, json={"message": "One more thing"}
        )
        assert next_question.status_code == 409
        assert next_question.json()["detail"]["code"] == "cost_guard"
        assert gateway.calls == 1

    state = MoneyGuard(database).state()
    assert len(state["jobs"]) == 1
    assert state["jobs"][0]["status"] == "succeeded"


@pytest.mark.anyio
async def test_chat_free_route_never_warns_or_records_spend(tmp_path) -> None:
    gateway = RecordingGateway()
    app, database, _ = build_hosted(tmp_path, gateway)
    async with client_for(app) as client:
        owner = await signup(client, "owner@example.com")
        response = await client.post(
            "/api/chat",
            headers=bearer(owner["token"]),
            json={"message": "Hello there"},
        )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["cost"] is None
    assert "cost_line" not in (body.get("routing") or {})
    assert gateway.calls == 1
    state = MoneyGuard(database).state()
    assert state["spent_cents"] == 0
    assert state["jobs"] == []


@pytest.mark.anyio
async def test_failed_paid_chat_costs_nothing_and_says_so(tmp_path) -> None:
    gateway = FailingPaidGateway()
    app, database, _ = build_hosted(tmp_path, gateway)
    async with client_for(app) as client:
        owner = await signup(client, "owner@example.com")
        response = await client.post(
            "/api/chat",
            headers=bearer(owner["token"]),
            json={"message": "Hello there"},
        )
    assert response.status_code == 502
    assert "provider down" in response.json()["detail"]
    assert "This job failed, so it cost nothing." in response.json()["detail"]
    state = MoneyGuard(database).state()
    assert state["spent_cents"] == 0
    assert state["jobs"][0]["failed"] is True
    assert state["jobs"][0]["cost_cents"] == 0


@pytest.mark.anyio
async def test_owner_money_settings_are_owner_only_and_show_last_ten_jobs(tmp_path) -> None:
    gateway = RecordingGateway()
    app, database, _ = build_hosted(tmp_path, gateway)
    async with client_for(app) as first:
        owner = await signup(first, "owner@example.com")
    async with client_for(app) as second:
        jane = await signup(second, "jane@example.com")

    guard = MoneyGuard(database)
    for index in range(12):
        decision = guard.start(
            user_id=owner["user"]["id"],
            kind="paid_model_call",
            label=f"Job {index + 1}",
            estimate_cents=10,
            service="openai/gpt-4o-mini",
        )
        guard.finish(decision["job_id"], actual_cents=10)
    failed = guard.start(
        user_id=owner["user"]["id"],
        kind="site_deploy",
        label="Failed publish",
        estimate_cents=5,
        service="Cloudflare Workers",
    )
    guard.finish(failed["job_id"], status="failed", error="no")

    async with client_for(app) as client:
        refused = await client.get(
            "/api/admin/money", headers=bearer(jane["token"])
        )
        state_response = await client.get(
            "/api/admin/money", headers=bearer(owner["token"])
        )
        updated = await client.put(
            "/api/admin/money",
            headers=bearer(owner["token"]),
            json={"monthly_limit_cents": 800, "job_limit_cents": 150},
        )

    assert refused.status_code == 403
    assert state_response.status_code == 200
    state = state_response.json()
    assert state["monthly_limit_cents"] == 500
    assert state["job_limit_cents"] == 100
    assert state["free_only"] is False
    assert state["spent_cents"] == 120
    assert state["left_cents"] == 380
    assert len(state["jobs"]) == 10
    assert state["jobs"][0]["label"] == "Failed publish"
    assert state["jobs"][0]["failed"] is True
    assert state["jobs"][0]["cost_cents"] == 0
    assert state["jobs"][-1]["label"] == "Job 4"
    serialized = str(state)
    assert "owner@example.com" not in serialized
    assert "jane@example.com" not in serialized

    assert updated.status_code == 200
    assert updated.json()["monthly_limit_cents"] == 800
    assert updated.json()["job_limit_cents"] == 150
    assert updated.json()["left_cents"] == 680

    async with client_for(app) as client:
        enabled = await client.put(
            "/api/admin/money",
            headers=bearer(owner["token"]),
            json={"free_only": True},
        )
    assert enabled.status_code == 200
    assert enabled.json()["free_only"] is True
    assert enabled.json()["monthly_limit_cents"] == 800
    assert MoneyGuard(database).free_only() is True


@pytest.mark.anyio
async def test_free_only_guard_stops_paid_chat_before_the_model_is_called(
    tmp_path,
) -> None:
    gateway = PaidGateway()
    app, database, _ = build_hosted(tmp_path, gateway)
    async with client_for(app) as client:
        owner = await signup(client, "owner@example.com")
        token = bearer(owner["token"])
        enabled = await client.put(
            "/api/admin/money", headers=token, json={"free_only": True}
        )
        assert enabled.status_code == 200
        stopped = await client.post(
            "/api/chat",
            headers=token,
            json={"message": "Hello there"},
        )
        assert stopped.status_code == 409
        detail = stopped.json()["detail"]
        assert detail["cost"]["outcome"] == "free_only"
        assert "free-only guard is on" in detail["message"]
        # The paid model was never called and nothing was recorded as spend.
        assert gateway.calls == 0
        state = MoneyGuard(database).state()
        assert state["spent_cents"] == 0
        assert state["jobs"] == []

        # With the guard off the same chat goes through.
        await client.put(
            "/api/admin/money", headers=token, json={"free_only": False}
        )
        allowed = await client.post(
            "/api/chat",
            headers=token,
            json={"message": "Hello there"},
        )
        assert allowed.status_code == 200, allowed.text
        assert gateway.calls == 1


def test_hosted_crawl_job_stops_with_plain_question_when_over_limit(
    tmp_path, monkeypatch
) -> None:
    from app.services import web_tools

    guard = MoneyGuard(tmp_path / "crawl.db")
    guard.set_limits(monthly_limit_cents=500, job_limit_cents=0)
    monkeypatch.setattr(web_tools, "_web_settings", lambda: ("tvly-test-key", ""))
    toolbox = web_tools.WebToolbox(
        user_id="owner-a",
        conversation_id=None,
        run_store=None,
        money_guard=guard,
    )
    result = toolbox.execute("web_search", {"query": "harbor coffee"})
    assert result.ok is False
    assert result.status == "blocked"
    assert result.content == (
        "This job may cost about $0.02, and your limit is $0.00. Run it anyway?"
    )
    assert guard.state()["jobs"] == []
    assert guard.state()["spent_cents"] == 0


@pytest.mark.anyio
async def test_site_publish_stops_over_limit_and_runs_once_with_approval(tmp_path) -> None:
    from tests.test_built_sites import (
        GOOD_HTML,
        FakeGateway as SiteGateway,
        build_app as build_site_app,
        client_for as site_client,
    )

    app, _, _, database = build_site_app(
        tmp_path, gateway=SiteGateway([GOOD_HTML])
    )
    async with site_client(app) as client:
        created = await client.post(
            "/api/built-sites", json={"prompt": "A coffee site"}
        )
        assert created.status_code == 201, created.text
        site_id = created.json()["id"]
        from app.services.built_site_store import BuiltSiteStore

        BuiltSiteStore(database).set_approval(site_id, approved=True, approved_by="local-owner")
        guard = MoneyGuard(database)
        guard.set_limits(monthly_limit_cents=500, job_limit_cents=0)

        stopped = await client.post(f"/api/built-sites/{site_id}/publish")
        assert stopped.status_code == 409, stopped.text
        detail = stopped.json()["detail"]
        assert detail["code"] == "cost_guard"
        assert detail["message"] == (
            "This job may cost about $0.05, and your limit is $0.00. Run it anyway?"
        )
        assert guard.state()["jobs"] == []

        approved = await client.post(
            f"/api/built-sites/{site_id}/publish",
            json={"approve_cost": True},
        )
        assert approved.status_code == 200, approved.text
        body = approved.json()
        assert body["published"] is True
        assert body["cost"]["estimate_cents"] == 5
        assert body["cost"]["line"] == "This job may cost about $0.05"
        state = guard.state()
        assert state["spent_cents"] == 5
        assert state["jobs"][0]["kind"] == "site_deploy"
        assert state["jobs"][0]["status"] == "succeeded"

        await client.post(f"/api/built-sites/{site_id}/unpublish")
        again = await client.post(f"/api/built-sites/{site_id}/publish")
        assert again.status_code == 409
        assert again.json()["detail"]["message"] == detail["message"]
