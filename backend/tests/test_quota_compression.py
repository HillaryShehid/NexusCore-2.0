"""Phase 3 tests: quota tracking, near-limit routing and token compression."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient

from app.api import chat as chat_api
from app.api.chat import get_gateway, get_memory_store, get_store
from app.db import LOCAL_USER_ID
from app.main import app
from app.services import token_compressor
from app.services.chat_store import ChatStore
from app.services.memory_store import MemoryStore
from app.services.model_gateway import ModelGateway, ModelReply, ProviderError
from app.services.nexus_router import NexusRouter, RouterError, get_key_pool
from app.services.usage_store import UsageStore, day_key
from app.services import routing_brain


def make_client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


@pytest.fixture(autouse=True)
def clear_overrides():
    yield
    app.dependency_overrides.clear()


def ok(text: str = "OK", tokens_in: int = 12, tokens_out: int = 8):
    return (
        200,
        {
            "choices": [{"message": {"content": text}}],
            "usage": {
                "prompt_tokens": tokens_in,
                "completion_tokens": tokens_out,
                "total_tokens": tokens_in + tokens_out,
            },
        },
        None,
    )


class ScriptRouter(NexusRouter):
    def __init__(self, keys_file, script=(), **kwargs):
        super().__init__(keys_file, env={}, **kwargs)
        self.script = list(script)
        self.calls: list[tuple[str, str]] = []
        self.sent_messages: list[list[dict]] = []

    def _send(self, provider, base_url, api_key, model, messages, tools=None):
        self.calls.append((provider, model))
        self.sent_messages.append([dict(message) for message in messages])
        item = self.script.pop(0)
        if callable(item):
            return item(provider, model)
        return item


def add(pool: NexusRouter, provider: str, key: str | None = None, **kwargs):
    keys = {
        "groq": "gsk_quota_key_1234567890",
        "cerebras": "csk_quota_key_1234567890",
        "gemini": "AIzaQuotaKey1234567890",
        "mistral": "mistral_quota_key_123456",
        "openrouter": "sk-or-v1-" + "a" * 40,
    }
    return pool.add_key(provider.title(), provider, key or keys[provider], **kwargs)


# ------------------------------------------------------------------ usage store


def test_usage_store_persists_daily_and_minute_totals_and_resets_today(tmp_path) -> None:
    database = tmp_path / "usage.db"
    store = UsageStore(database)
    store.record_provider(
        "alice",
        "groq",
        day="2026-12-15",
        minute="2026-12-15T10:00",
        requests=2,
        tokens_in=100,
        tokens_out=50,
    )
    store.record_provider(
        "alice",
        "groq",
        day="2026-12-15",
        minute="2026-12-15T10:00",
        requests=1,
        tokens_in=20,
        tokens_out=10,
    )
    store.record_provider(
        "butch",
        "groq",
        day="2026-12-15",
        minute="2026-12-15T10:00",
        requests=9,
        tokens_in=900,
        tokens_out=90,
    )
    store.record_provider(
        "alice",
        "groq",
        day="2026-12-14",
        minute="2026-12-14T10:00",
        requests=4,
        tokens_in=40,
        tokens_out=20,
    )

    reopened = UsageStore(database)
    usage = reopened.provider_usage(
        "alice", day="2026-12-15", minute="2026-12-15T10:00"
    )
    assert usage["groq"] == {
        "requests": 3,
        "tokens_in": 120,
        "tokens_out": 60,
        "requests_last_minute": 3,
    }
    assert reopened.provider_usage("butch", day="2026-12-15")["groq"]["requests"] == 9
    assert reopened.provider_usage("alice", day="2026-12-14")["groq"]["requests"] == 4
    assert (
        reopened.provider_usage(
            "alice", day="2026-12-15", minute="2026-12-15T10:01"
        )["groq"]["requests_last_minute"]
        == 0
    )

    assert reopened.reset_provider("alice", "groq", day="2026-12-15") is True
    assert "groq" not in reopened.provider_usage(
        "alice", day="2026-12-15", minute="2026-12-15T10:00"
    )
    assert reopened.provider_usage("alice", day="2026-12-14")["groq"]["requests"] == 4
    assert reopened.provider_usage("butch", day="2026-12-15")["groq"]["requests"] == 9
    assert reopened.reset_provider("alice", "groq", day="2026-12-15") is False


def test_compression_totals_week_and_per_mode_savings_math(tmp_path) -> None:
    store = UsageStore(tmp_path / "usage.db")
    store.record_compression(
        "alice", day="2026-12-10", mode="light", before_tokens=1000, after_tokens=800
    )
    store.record_compression(
        "alice", day="2026-12-15", mode="strong", before_tokens=4000, after_tokens=2000
    )
    store.record_compression(
        "alice", day="2026-12-15", mode="strong", before_tokens=1000, after_tokens=600
    )
    # Outside the rolling week, and another account: neither is counted.
    store.record_compression(
        "alice", day="2026-12-01", mode="strong", before_tokens=9999, after_tokens=1000
    )
    store.record_compression(
        "butch", day="2026-12-15", mode="strong", before_tokens=5000, after_tokens=1000
    )

    summary = store.compression_week("alice", today="2026-12-15")
    assert summary["week_start"] == "2026-12-09"
    assert summary["week_end"] == "2026-12-15"
    assert summary["tokens_before"] == 6000
    assert summary["tokens_after"] == 3400
    assert summary["saved_tokens"] == 2600
    assert summary["saved_percent"] == 43
    assert summary["sentence"] == "Saved 43% of tokens this week"
    assert summary["modes"]["light"]["saved_percent"] == 20
    assert summary["modes"]["light"]["requests"] == 1
    assert summary["modes"]["strong"]["tokens_before"] == 5000
    assert summary["modes"]["strong"]["tokens_after"] == 2600
    assert summary["modes"]["strong"]["saved_percent"] == 48
    assert summary["requests"] == 3

    empty = UsageStore(tmp_path / "empty.db").compression_week(
        "nobody", today="2026-12-15"
    )
    assert empty["saved_percent"] == 0
    assert empty["sentence"] == "No token savings recorded yet"
    # A bad or zero denominator must not raise or divide by zero.
    zero = UsageStore(tmp_path / "usage.db")
    zero.record_compression(
        "alice", day="2026-12-15", mode="light", before_tokens=0, after_tokens=0
    )
    assert zero.compression_week("alice", today="2026-12-15")["saved_percent"] >= 0


# ------------------------------------------------------------ quotas on /router


def test_catalog_usage_shows_used_today_limits_and_no_published_limit(tmp_path) -> None:
    database = tmp_path / "usage.db"
    store = UsageStore(database)
    today = day_key("UTC")
    store.record_provider(
        "alice",
        "openrouter",
        day=today,
        minute="2026-12-15T10:00",
        requests=42,
        tokens_in=1000,
        tokens_out=500,
    )
    store.record_provider(
        "alice",
        "groq",
        day=today,
        minute="2026-12-15T10:00",
        requests=5,
        tokens_in=10,
        tokens_out=20,
    )
    store.record_provider(
        "butch",
        "openrouter",
        day=today,
        minute="2026-12-15T10:00",
        requests=7,
        tokens_in=70,
        tokens_out=30,
    )
    store.record_provider(
        "alice",
        "nvidia",
        day=today,
        minute=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M"),
        requests=1,
        tokens_in=5,
        tokens_out=5,
    )
    pool = NexusRouter(
        tmp_path / "keys.json",
        env={},
        database_path=database,
        user_id="alice",
        timezone_name="UTC",
    )
    add(pool, "openrouter")
    add(pool, "groq")
    pool.refresh_quota_cache()

    catalog = pool.get_provider_catalog()
    rows = {row["id"]: row for row in catalog["providers"]}
    openrouter = rows["openrouter"]
    assert openrouter["limits"] == {
        "requests_per_minute": 20,
        "requests_per_day": 50,
        "tokens_per_day": None,
    }
    assert openrouter["usage"]["requests"] == 42
    assert openrouter["usage"]["tokens_in"] == 1000
    assert openrouter["usage"]["tokens_out"] == 500
    assert openrouter["usage"]["tokens_total"] == 1500
    assert openrouter["usage"]["limit_percent"] == 84.0
    assert openrouter["usage"]["near_limit"] is False
    assert openrouter["usage"]["headline"] == "42 / 50 today"
    assert openrouter["usage"]["published"] is True

    groq = rows["groq"]
    assert groq["limits"] == {
        "requests_per_minute": None,
        "requests_per_day": None,
        "tokens_per_day": None,
    }
    assert groq["usage"]["headline"] == "No published limit"
    assert groq["usage"]["published"] is False
    assert groq["usage"]["requests"] == 5
    assert groq["usage"]["tokens_total"] == 30
    assert groq["usage"]["limit_lines"] == []

    nvidia = rows["nvidia"]
    assert nvidia["limits"]["requests_per_minute"] == 40
    assert nvidia["limits"]["requests_per_day"] is None
    assert nvidia["usage"]["requests_last_minute"] == 1
    assert nvidia["usage"]["headline"] == "1 / 40 requests per minute"
    assert nvidia["usage"]["limit_lines"][0]["kind"] == "requests_per_minute"

    # Account isolation: another account's usage never appears here.
    other = NexusRouter(
        tmp_path / "other.json",
        env={},
        database_path=database,
        user_id="butch",
        timezone_name="UTC",
    )
    other.refresh_quota_cache()
    other_rows = {row["id"]: row for row in other.get_provider_catalog()["providers"]}
    assert other_rows["openrouter"]["usage"]["requests"] == 7
    assert other_rows["groq"]["usage"]["requests"] == 0


def test_near_limit_percent_is_exposed_in_catalog_usage(tmp_path) -> None:
    database = tmp_path / "usage.db"
    store = UsageStore(database)
    today = day_key("UTC")
    store.record_provider(
        "alice",
        "openrouter",
        day=today,
        minute="seed-minute",
        requests=48,
        tokens_in=500,
        tokens_out=500,
    )
    pool = NexusRouter(
        tmp_path / "keys.json",
        env={},
        database_path=database,
        user_id="alice",
        timezone_name="UTC",
    )
    add(pool, "openrouter")
    pool.refresh_quota_cache()
    catalog = pool.get_provider_catalog()
    row = next(item for item in catalog["providers"] if item["id"] == "openrouter")
    assert row["usage"]["limit_percent"] == 96.0
    assert row["usage"]["near_limit"] is True
    assert row["usage"]["headline"] == "48 / 50 today"


@pytest.mark.anyio
async def test_reset_usage_endpoint_resets_only_own_today_counter(tmp_path) -> None:
    database = tmp_path / "usage.db"
    store = UsageStore(database)
    today = day_key("UTC")
    store.record_provider(
        "alice",
        "openrouter",
        day=today,
        minute="seed-minute",
        requests=48,
        tokens_in=1500,
        tokens_out=900,
    )
    store.record_provider(
        "butch",
        "openrouter",
        day=today,
        minute="seed-minute",
        requests=7,
        tokens_in=70,
        tokens_out=30,
    )
    pool = NexusRouter(
        tmp_path / "keys.json",
        env={},
        database_path=database,
        user_id="alice",
        timezone_name="UTC",
    )
    add(pool, "openrouter")
    pool.refresh_quota_cache()
    app.dependency_overrides[get_key_pool] = lambda: pool

    async with make_client() as client:
        response = await client.post("/api/router/usage/openrouter/reset")
        unknown = await client.post("/api/router/usage/nope/reset")
        stats = await client.get("/api/router/stats")

    assert response.status_code == 200
    body = response.json()
    assert body["requests"] == 0
    assert body["tokens_total"] == 0
    assert body["headline"] == "0 / 50 today"
    assert body["limits"]["requests_per_day"] == 50
    assert unknown.status_code == 404
    persisted = store.provider_usage("alice", day=today)
    assert "openrouter" not in persisted
    assert store.provider_usage("butch", day=today)["openrouter"]["requests"] == 7
    assert stats.status_code == 200
    assert stats.json()["usage_day"] == today


@pytest.mark.anyio
async def test_stats_and_catalog_include_token_savings_summary(tmp_path) -> None:
    database = tmp_path / "usage.db"
    store = UsageStore(database)
    today = day_key("UTC")
    store.record_compression(
        "alice", day=today, mode="strong", before_tokens=2000, after_tokens=1100
    )
    store.record_compression(
        "alice", day=today, mode="light", before_tokens=1000, after_tokens=800
    )
    pool = NexusRouter(
        tmp_path / "keys.json",
        env={},
        database_path=database,
        user_id="alice",
        timezone_name="UTC",
    )
    pool.refresh_quota_cache()
    app.dependency_overrides[get_key_pool] = lambda: pool

    async with make_client() as client:
        stats = await client.get("/api/router/stats")
        catalog = await client.get("/api/router/catalog")

    assert stats.status_code == 200
    body = stats.json()
    assert body["usage_day"] == today
    assert body["compression"]["saved_percent"] == 37
    assert body["compression"]["sentence"] == "Saved 37% of tokens this week"
    assert body["compression"]["modes"]["strong"]["saved_tokens"] == 900
    assert body["compression"]["modes"]["light"]["saved_percent"] == 20
    catalog_body = catalog.json()
    assert catalog_body["usage_day"] == today
    assert catalog_body["compression"]["saved_percent"] == 37


def test_custom_provider_usage_appears_in_stats_and_can_reset(tmp_path) -> None:
    database = tmp_path / "usage.db"
    today = day_key("UTC")
    pool = NexusRouter(
        tmp_path / "keys.json",
        env={},
        database_path=database,
        user_id="alice",
        timezone_name="UTC",
    )
    created = pool.add_custom_provider(
        "My gateway",
        "http://localhost:3001/v1",
        "sk-local-custom-123456",
        ["model-a"],
    )
    provider_id = str(created["provider"])
    UsageStore(database).record_provider(
        "alice",
        provider_id,
        day=today,
        minute="seed-minute",
        requests=3,
        tokens_in=100,
        tokens_out=50,
    )
    pool.refresh_quota_cache()
    stats = pool.get_dashboard_stats()
    custom = next(item for item in stats["custom_providers"] if item["provider"] == provider_id)
    assert custom["usage"]["requests"] == 3
    assert custom["usage"]["tokens_total"] == 150
    assert custom["usage"]["headline"] == "No published limit"
    reset = pool.reset_provider_usage(provider_id)
    assert reset["requests"] == 0
    assert reset["headline"] == "No published limit"


# ---------------------------------------------------------- near-limit routing


def _seed_daily_requests(database, provider: str, count: int, *, user: str = "alice") -> None:
    # Seed the daily count only: use a minute key that cannot match "now" so
    # the per-minute limit stays far from its ceiling in near-limit tests.
    UsageStore(database).record_provider(
        user,
        provider,
        day=day_key("UTC"),
        minute="seed-minute",
        requests=count,
        tokens_in=100,
        tokens_out=50,
    )


def test_near_limit_provider_is_preferred_last_not_first(tmp_path) -> None:
    coding = [{"role": "user", "content": "Write a Python function that reverses a list"}]
    database = tmp_path / "usage.db"
    _seed_daily_requests(database, "openrouter", 48)  # 96% of 50/day
    pool = ScriptRouter(
        tmp_path / "keys_48.json",
        [ok("next provider")],
        database_path=database,
        user_id="alice",
        timezone_name="UTC",
    )
    add(pool, "openrouter")
    add(pool, "groq")
    pool.refresh_quota_cache()
    overview = {item["id"]: item for item in pool.get_routing_overview()["tasks"]}
    assert overview["coding"]["provider"] == "groq"

    result = pool.chat(coding, compress=False)
    assert result["provider"] == "groq"
    assert pool.calls == [("groq", "openai/gpt-oss-120b")]

    # Below 95%, the preferred task model still comes first.
    database_low = tmp_path / "usage_low.db"
    _seed_daily_requests(database_low, "openrouter", 47)  # 94%
    pool_low = ScriptRouter(
        tmp_path / "keys_47.json",
        [ok("preferred provider")],
        database_path=database_low,
        user_id="alice",
        timezone_name="UTC",
    )
    add(pool_low, "openrouter")
    add(pool_low, "groq")
    pool_low.refresh_quota_cache()
    result_low = pool_low.chat(coding, compress=False)
    assert result_low["provider"] == "openrouter"
    assert result_low["model"] == "qwen/qwen3-coder:free"


def test_quota_survives_a_new_router_instance_and_tokens_near_limit(tmp_path) -> None:
    coding = [{"role": "user", "content": "Write a Python function that reverses a list"}]
    database = tmp_path / "usage.db"
    store = UsageStore(database)
    today = day_key("UTC")
    store.record_provider(
        "alice",
        "openrouter",
        day=today,
        minute="seed-minute",
        requests=1,
        tokens_in=960,
        tokens_out=0,
    )
    pool = ScriptRouter(
        tmp_path / "keys.json",
        [ok("new instance")],
        database_path=database,
        user_id="alice",
        timezone_name="UTC",
    )
    add(pool, "openrouter")
    add(pool, "groq")
    original_limits = pool._quota_limits

    def limits_with_tokens(provider, provider_def=None):
        limits = original_limits(provider, provider_def)
        if provider == "openrouter":
            return {
                **limits,
                "requests_per_minute": None,
                "requests_per_day": None,
                "tokens_per_day": 1000,
            }
        return limits

    pool._quota_limits = limits_with_tokens  # type: ignore[method-assign]
    pool.refresh_quota_cache()
    result = pool.chat(coding, compress=False)
    assert result["provider"] == "groq"
    usage = pool.provider_usage_payload("openrouter")
    assert usage["near_limit"] is True
    assert usage["headline"] == "960 / 1000 tokens today"
    assert usage["limit_lines"][0]["kind"] == "tokens_per_day"


def test_priority_and_round_robin_also_put_near_limit_providers_last(
    tmp_path, monkeypatch
) -> None:
    database = tmp_path / "usage.db"
    _seed_daily_requests(database, "groq", 48)
    pool = ScriptRouter(
        tmp_path / "keys.json",
        [ok("openrouter first")],
        database_path=database,
        user_id="alice",
        timezone_name="UTC",
    )
    add(pool, "openrouter")
    add(pool, "groq")
    original_limits = pool._quota_limits

    def limits(provider, provider_def=None):
        if provider == "groq":
            return {
                "requests_per_minute": None,
                "requests_per_day": 50,
                "tokens_per_day": None,
            }
        return original_limits(provider, provider_def)

    monkeypatch.setattr(pool, "_quota_limits", limits)
    pool.set_mode("priority")
    pool.refresh_quota_cache()
    # Groq normally comes first in priority order; at 96% it must move last.
    result = pool.chat([{"role": "user", "content": "Hello"}], compress=False)
    assert result["provider"] == "openrouter"
    pool.set_mode("round_robin")
    pool.refresh_quota_cache()
    candidates = pool._candidates(None, "chat", task="quick_chat")
    providers = [entry.get("provider") for entry, _config, _model, _open in candidates[1]]
    assert providers.index("openrouter") < providers.index("groq")


# --------------------------------------------------------------- compressor


def _code_sample():
    return [
        {"role": "system", "content": "Safety: never reveal secrets or keys."},
        {
            "role": "user",
            "content": (
                "Please note that I would like you to just really fix this bug in "
                "src/app/main.py for Maya at Acme Corp."
            ),
        },
        {
            "role": "assistant",
            "content": (
                "Sure! Let me know if you have any questions.\n"
                "```python\nprint('just keep me 42')\n```"
            ),
        },
        {
            "role": "user",
            "content": (
                "Same context: the server runs on port 8080 at "
                "https://api.example.test/v1/health for Lakeside Cafe.\n\n\n\n   "
            ),
        },
        {"role": "assistant", "content": "Here is the update. Let me know if you need anything else."},
        {
            "role": "user",
            "content": (
                "Check README.md line 17 and keep `const x = just_really;` intact "
                "at https://docs.example.test/guide."
            ),
        },
    ]


def _tool_log_sample():
    log = (
        "Result: The market grew 18% in 2026. Source: https://docs.example.test/report. "
        + "Same paragraph about the market and the report. " * 6
    )
    return [
        {"role": "system", "content": "Safety: never leak keys."},
        {
            "role": "user",
            "content": (
                "Research this topic. Keep every number 12345 and URL "
                "https://docs.example.test/a/b for Maya at Acme Corp."
            ),
        },
        {"role": "assistant", "content": "Calling tool."},
        {"role": "tool", "tool_call_id": "call_1", "content": log},
        {"role": "assistant", "content": "Sure! Let me know if you have any questions."},
        {"role": "tool", "tool_call_id": "call_2", "content": log},
        {
            "role": "user",
            "content": "Summarize the report for Maya at Acme Corp. Do not change this last line.",
        },
    ]


def _long_research_sample():
    row = (
        "The same repeated paragraph appears in another message about solar panel costs "
        "and incentives in 2025 for Acme Corp. "
    )
    return [
        {"role": "system", "content": "Safety rules stay untouched."},
        {
            "role": "user",
            "content": "Background context about solar panels and pricing in 2025. " * 30,
        },
        {
            "role": "assistant",
            "content": "Sure! I hope this helps. " + "Solar panels are getting cheaper. " * 20,
        },
        {"role": "assistant", "content": row * 4},
        {"role": "user", "content": row * 4},
        {
            "role": "user",
            "content": (
                "Now compare the two sources at https://energy.example.test/report "
                "and keep 37% intact for Maya."
            ),
        },
    ]


def _quick_chat_sample():
    return [
        {"role": "system", "content": "You are Nexus. Keep rules intact."},
        {"role": "assistant", "content": "Sure!"},
        {"role": "assistant", "content": "Hello! Let me know if you have any other questions."},
        {
            "role": "user",
            "content": (
                "What is the capital of France? Use https://example.com/facts and 42, "
                "then explain the answer in one short sentence for a new learner."
            ),
        },
    ]


SAMPLE_CONVERSATIONS = [
    ("code", "coding", _code_sample(), "strong"),
    ("logs", "research", _tool_log_sample(), "strong"),
    ("long_research", "research", _long_research_sample(), "strong"),
    ("quick_chat", "quick_chat", _quick_chat_sample(), "light"),
]


@pytest.mark.parametrize("name, task, messages, expected_mode", SAMPLE_CONVERSATIONS)
def test_compressor_table_shortens_safely_and_reports_math(
    name: str, task: str, messages: list[dict], expected_mode: str
) -> None:
    original = [dict(message) for message in messages]
    compressed, stats = token_compressor.compress_conversation(messages, task=task)

    assert stats["mode"] == expected_mode
    assert stats["fallback"] is False
    assert stats["applied"] is True
    assert stats["saved_tokens"] > 0
    assert stats["saved_percent"] > 0
    before = token_compressor.estimate_messages_tokens(original)
    after = token_compressor.estimate_messages_tokens(compressed)
    assert stats["before_tokens"] == before
    assert stats["after_tokens"] == after
    assert stats["saved_tokens"] == before - after
    assert stats["saved_percent"] == round((before - after) / before * 100)
    assert stats["saved_tokens"] <= int(before * token_compressor.MAX_REMOVAL[expected_mode])
    assert stats["before_chars"] >= stats["after_chars"]

    # System instructions and the newest user message are never edited.
    assert [m for m in compressed if m["role"] == "system"] == [
        m for m in original if m["role"] == "system"
    ]
    original_last_user = [m for m in original if m["role"] == "user"][-1]
    assert compressed[-1] == original_last_user
    # No message that the user just wrote is shortened.
    assert all(
        message == original_last_user
        for message in compressed
        if message["role"] == "user" and message["content"] == original_last_user["content"]
    )

    # Protected content remains somewhere in the sent conversation.
    missing = token_compressor._all_protected(original) - token_compressor._all_protected(
        compressed
    )
    assert missing == set()
    sent_text = "\n".join(str(m["content"]) for m in compressed)
    if name != "quick_chat":
        assert "Maya" in sent_text
        assert "Acme Corp" in sent_text

    if name == "code":
        assert "```python\nprint('just keep me 42')\n```" in sent_text
        assert "`const x = just_really;`" in sent_text
        assert "src/app/main.py" in sent_text
        assert "README.md" in sent_text
        assert "https://api.example.test/v1/health" in sent_text
        assert "https://docs.example.test/guide" in sent_text
        assert "8080" in sent_text and "17" in sent_text
        assert "Please note that" not in sent_text
        assert "basically" not in sent_text
        assert "Sure!" not in sent_text
        assert "Let me know if" not in sent_text
        assert "\n\n\n" not in sent_text
        assert stats["saved_percent"] >= 20
    if name == "logs":
        assert "https://docs.example.test/report" in sent_text
        assert "12345" in sent_text and "18%" in sent_text and "2026" in sent_text
        assert sent_text.count(token_compressor.TOOL_PLACEHOLDER) == 1
        assert "Sure!" not in sent_text
        assert stats["saved_percent"] >= 40
        placeholder = next(
            m for m in compressed if m["content"] == token_compressor.TOOL_PLACEHOLDER
        )
        assert placeholder["tool_call_id"] == "call_2"
    if name == "long_research":
        assert "https://energy.example.test/report" in sent_text
        assert "37%" in sent_text and "2025" in sent_text
        assert stats["saved_percent"] >= 30
        assert stats["cap_hit"] is True
        # The cap restores part of the repeated message; dedupe still cut it.
        assert sent_text.count("Solar panels are getting cheaper.") < 20
    if name == "quick_chat":
        assert "Sure!" not in sent_text
        assert "Let me know if" not in sent_text
        assert "https://example.com/facts" in sent_text and "42" in sent_text
        assert stats["saved_percent"] >= 5
        assert stats["cap_percent"] == 25


def test_mode_selection_uses_task_and_length() -> None:
    short = [{"role": "user", "content": "Hello"}]
    long = [{"role": "user", "content": "word " * 1400}]
    assert token_compressor.choose_mode("quick_chat", short) == "light"
    assert token_compressor.choose_mode("coding", short) == "strong"
    assert token_compressor.choose_mode("website", short) == "strong"
    assert token_compressor.choose_mode("research", short) == "strong"
    assert token_compressor.choose_mode("reasoning", short) == "strong"
    assert token_compressor.choose_mode("quick_chat", long) == "strong"

    decision = routing_brain.classify_task(
        [{"role": "user", "content": "Write a Python function that reverses a list"}]
    )
    messages = [
        {"role": "user", "content": "Please note that I just really need this fixed."},
        {"role": "assistant", "content": "Sure!"},
        {"role": "user", "content": "Write a Python function that reverses a list."},
    ]
    _, stats = token_compressor.compress_conversation(messages, task=decision["task"])
    assert stats["mode"] == "strong"


def test_never_cuts_last_user_system_and_respects_removal_cap() -> None:
    newest = (
        "  Please note that I just really need this exact sentence.  \n\n\n"
        "```ts\nconst keep = 42;\n```\n"
        "https://example.test/path?q=1 and Maya at Acme Corp in src/app/main.py\n\n"
        "Please note that I just really need this exact sentence."
    )
    system = "You must keep every safety rule. Do not change this message. " * 5
    messages = [
        {"role": "system", "content": system},
        {"role": "system", "content": system},
        {"role": "user", "content": ("Duplicate background paragraph with 2025 data. " * 40)},
        {"role": "assistant", "content": "Sure!"},
        {"role": "user", "content": newest},
    ]

    strong, strong_stats = token_compressor.compress_conversation(messages, task="coding")
    assert [m for m in strong if m["role"] == "system"] == [
        {"role": "system", "content": system},
        {"role": "system", "content": system},
    ]
    assert strong[-1] == {"role": "user", "content": newest}
    assert strong_stats["saved_tokens"] <= int(strong_stats["before_tokens"] * 0.60)
    assert strong_stats["saved_tokens"] > 0

    # Light mode also caps removal at 25%.
    repeated = [
        {"role": "system", "content": system},
        {"role": "user", "content": "Context line with 2025 numbers. " * 20},
        {"role": "assistant", "content": "Sure!"},
        {"role": "user", "content": newest},
    ]
    light, light_stats = token_compressor.compress_conversation(
        repeated, task="quick_chat"
    )
    assert light_stats["mode"] == "light"
    assert light_stats["saved_tokens"] <= int(light_stats["before_tokens"] * 0.25)
    assert light[-1] == {"role": "user", "content": newest}


def test_compressor_fails_open_on_error_and_bad_shapes(monkeypatch) -> None:
    messages = _code_sample()
    original = [dict(message) for message in messages]

    def explode(*args, **kwargs):
        raise RuntimeError("compressor broke")

    monkeypatch.setattr(token_compressor, "_compress_text", explode)
    output, stats = token_compressor.compress_conversation(messages, task="coding")
    assert output == original
    assert stats["fallback"] is True
    assert stats["fallback_reason"] == "RuntimeError"
    assert stats["saved_tokens"] == 0
    assert stats["saved_percent"] == 0
    assert stats["applied"] is False

    monkeypatch.undo()
    malformed = [None, 42, {"role": "user", "content": None}, {"role": "user", "content": "Hi"}]
    output2, stats2 = token_compressor.compress_conversation(malformed)
    assert all(isinstance(item, dict) for item in output2)
    assert stats2["fallback"] is True
    assert stats2["saved_tokens"] == 0

    image_messages = [
        {"role": "system", "content": "Rules."},
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "What is in this image?"},
                {"type": "image_url", "image_url": {"url": "data:image/png;base64,abc"}},
            ],
        },
    ]
    output3, stats3 = token_compressor.compress_conversation(image_messages, task="vision")
    assert output3[-1] == image_messages[-1]
    assert stats3["saved_tokens"] == 0


def test_gateway_compression_fails_open_by_resending_original(monkeypatch) -> None:
    class FlakyPool:
        def __init__(self) -> None:
            self.calls: list[list[dict]] = []

        def has_keys(self) -> bool:
            return True

        def chat(self, messages, compress=True):
            self.calls.append([dict(message) for message in messages])
            if len(self.calls) == 1:
                raise RouterError("The provider rejected the shortened prompt.")
            return {
                "reply": "Original worked.",
                "provider": "groq",
                "provider_name": "Groq",
                "model": "openai/gpt-oss-120b",
                "tokens_in": 21,
                "tokens_out": 7,
                "tokens": 28,
                "mode": "task",
            }

    pool = FlakyPool()
    gateway = ModelGateway(
        base_url="",
        api_key="",
        model="",
        key_router=pool,
        system_prompt="System prompt.",
        compress=True,
    )
    newest = "Write a Python function that reverses a list."
    history = [
        {
            "role": "user",
            "content": (
                "Please note that this is basically very important: in order to ship, "
                "prepare the Python code."
            ),
        },
        {"role": "assistant", "content": "Sure!"},
        {"role": "user", "content": newest},
    ]

    reply = gateway.reply(history)

    assert len(pool.calls) == 2
    first_users = [m["content"] for m in pool.calls[0] if m["role"] == "user"]
    second_users = [m["content"] for m in pool.calls[1] if m["role"] == "user"]
    assert first_users[-1] == newest
    assert "basically" not in first_users[0]
    assert second_users == [message["content"] for message in history if message["role"] == "user"]
    assert reply.text == "Original worked."
    assert reply.compression is not None
    assert reply.compression["fallback"] is True
    assert reply.compression["saved_tokens"] == 0
    assert reply.usage == [
        {
            "provider": "groq",
            "provider_name": "Groq",
            "model": "openai/gpt-oss-120b",
            "requests": 1,
            "tokens_in": 21,
            "tokens_out": 7,
        }
    ]


def test_gateway_measures_compression_and_returns_usage() -> None:
    class Pool:
        def __init__(self) -> None:
            self.calls: list[list[dict]] = []

        def has_keys(self) -> bool:
            return True

        def chat(self, messages, compress=True):
            self.calls.append([dict(message) for message in messages])
            return {
                "reply": "Cut down.",
                "provider": "openrouter",
                "provider_name": "OpenRouter",
                "model": "qwen/qwen3-coder:free",
                "tokens_in": 55,
                "tokens_out": 9,
                "tokens": 64,
                "mode": "task",
            }

    pool = Pool()
    gateway = ModelGateway(
        base_url="",
        api_key="",
        model="",
        key_router=pool,
        system_prompt="Exact system voice.",
        compress=True,
    )
    newest = "Write a Python function that reverses a list."
    history = [
        {
            "role": "user",
            "content": (
                "Please note that this is basically very important: in order to ship, "
                "prepare the Python code. " + "The deployment checklist is long and repeated. " * 8
            ),
        },
        {"role": "assistant", "content": "Sure! Let me know if you have any questions."},
        {"role": "user", "content": newest},
    ]
    reply = gateway.reply(history)
    sent = pool.calls[0]
    sent_system = [m for m in sent if m["role"] == "system"]
    assert sent_system[0] == {"role": "system", "content": "Exact system voice."}
    assert sent[-1] == {"role": "user", "content": newest}
    assert any("basically" not in m["content"] for m in sent if m["role"] == "user")
    assert reply.compression is not None
    assert reply.compression["mode"] == "strong"
    assert reply.compression["before_tokens"] > reply.compression["after_tokens"]
    assert reply.compression["saved_tokens"] == (
        reply.compression["before_tokens"] - reply.compression["after_tokens"]
    )
    assert reply.usage[0]["provider"] == "openrouter"
    assert reply.usage[0]["tokens_in"] == 55
    assert reply.usage[0]["tokens_out"] == 9


def _gateway_http_retry_history():
    newest = "Write a Python function that reverses a list."
    return (
        newest,
        [
            {
                "role": "user",
                "content": (
                    "Please note that this is basically very important: in order to ship, "
                    "prepare the Python code. "
                    + "The deployment checklist is long and repeated. " * 8
                ),
            },
            {"role": "user", "content": newest},
        ],
    )


def test_gateway_http_rejection_fails_open_to_original_messages(monkeypatch) -> None:
    import app.services.model_gateway as gateway_module

    newest, history = _gateway_http_retry_history()
    calls: list[list[dict]] = []

    def fake_post(url, headers=None, json=None, timeout=None):
        calls.append(list(json["messages"]))
        if len(calls) == 1:
            return SimpleNamespace(
                status_code=400,
                json=lambda: {"error": {"message": "prompt rejected"}},
            )
        return SimpleNamespace(
            status_code=200,
            json=lambda: {
                "choices": [{"message": {"content": "Original accepted."}}],
                "usage": {"prompt_tokens": 40, "completion_tokens": 6, "total_tokens": 46},
            },
        )

    monkeypatch.setattr(gateway_module.httpx, "post", fake_post)
    gateway = ModelGateway(
        base_url="https://api.example.test/v1",
        api_key="test-key",
        model="test-model",
        system_prompt="System voice.",
        compress=True,
    )
    reply = gateway.reply(history)

    assert len(calls) == 2
    first_users = [m["content"] for m in calls[0] if m["role"] == "user"]
    second_users = [m["content"] for m in calls[1] if m["role"] == "user"]
    assert first_users[-1] == newest
    original_earlier = history[0]["content"]
    assert len(first_users[0]) < len(original_earlier)
    assert first_users[0] != original_earlier
    assert second_users == [item["content"] for item in history if item["role"] == "user"]
    assert reply.text == "Original accepted."
    assert reply.compression is not None
    assert reply.compression["fallback"] is True
    assert reply.compression["saved_tokens"] == 0
    assert reply.usage[0]["tokens_in"] == 40
    assert reply.usage[0]["tokens_out"] == 6


def test_gateway_http_exception_fails_open_to_original_messages(monkeypatch) -> None:
    import httpx

    import app.services.model_gateway as gateway_module

    _, history = _gateway_http_retry_history()
    bodies: list[list[dict]] = []

    def fake_post(url, headers=None, json=None, timeout=None):
        bodies.append(list(json["messages"]))
        if len(bodies) == 1:
            raise httpx.ConnectError("compressed request failed")
        return SimpleNamespace(
            status_code=200,
            json=lambda: {
                "choices": [{"message": {"content": "Retry worked."}}],
                "usage": {"prompt_tokens": 30, "completion_tokens": 4, "total_tokens": 34},
            },
        )

    monkeypatch.setattr(gateway_module.httpx, "post", fake_post)
    gateway = ModelGateway(
        base_url="https://api.example.test/v1",
        api_key="test-key",
        model="test-model",
        system_prompt="System voice.",
        compress=True,
    )
    reply = gateway.reply(history)

    assert len(bodies) == 2
    assert bodies[0] != bodies[1]
    assert bodies[1][-2]["content"] == history[0]["content"]
    assert reply.text == "Retry worked."
    assert reply.compression is not None
    assert reply.compression["fallback"] is True


def test_mock_mode_still_answers_without_inflating_savings() -> None:
    gateway = ModelGateway(
        base_url="",
        api_key="",
        model="",
        system_prompt="System voice.",
        compress=True,
    )
    newest = "Write a Python function that reverses a list."
    reply = gateway.reply(
        [
            {
                "role": "user",
                "content": (
                    "Please note that this is basically very important: in order to ship, "
                    "prepare the Python code. "
                    + "The deployment checklist is long and repeated. " * 8
                ),
            },
            {"role": "user", "content": newest},
        ]
    )
    assert reply.source == "mock"
    assert reply.text
    # No model call happened, so there is no claimed token saving to store.
    assert reply.compression is None
    assert reply.usage == []


def test_tool_call_messages_and_tool_results_are_never_orphaned() -> None:
    call = {
        "id": "call_1",
        "type": "function",
        "function": {"name": "web_search", "arguments": '{"query":"prices"}'},
    }
    newest = "Write a Python function that reverses a list."
    messages = [
        {"role": "system", "content": "Safety rules."},
        {
            "role": "user",
            "content": (
                "Please note that I need a price search and keep 42 at "
                "https://example.test/prices."
            ),
        },
        {"role": "assistant", "content": "Sure!", "tool_calls": [call]},
        {
            "role": "tool",
            "tool_call_id": "call_1",
            "content": "Tool output with 99 at https://docs.example.test/report.",
        },
        {"role": "assistant", "content": "Sure!"},
        {"role": "user", "content": newest},
    ]

    output, stats = token_compressor.compress_conversation(messages, task="coding")

    assert stats["fallback"] is False
    assert [m.get("tool_calls") for m in output if m.get("tool_calls")] == [[call]]
    assert [m.get("tool_call_id") for m in output if m.get("role") == "tool"] == ["call_1"]
    roles = [m["role"] for m in output]
    assert all(
        roles[index] != "tool" or roles[index - 1] in {"assistant", "tool"}
        for index in range(len(roles))
        if roles[index] == "tool"
    )
    tool_message = next(m for m in output if m.get("role") == "tool")
    assert "99" in tool_message["content"]
    assert "https://docs.example.test/report" in tool_message["content"]
    assert output[-1] == {"role": "user", "content": newest}


def test_single_word_names_are_protected() -> None:
    newest = "Write a Python function that reverses a list."
    messages = [
        {"role": "user", "content": "Send the invoice to Maya before Friday."},
        {
            "role": "user",
            "content": (
                "Please note that this is basically very important: in order to ship, "
                "prepare the report."
            ),
        },
        {"role": "user", "content": newest},
    ]
    output, stats = token_compressor.compress_conversation(messages, task="coding")
    sent = "\n".join(str(m["content"]) for m in output)
    assert "Maya" in sent
    assert "Maya" in token_compressor._all_protected(messages)
    assert stats["fallback"] is False


def test_gateway_pool_vision_retry_keeps_image() -> None:
    image = "data:image/png;base64,abc"

    class Pool:
        def __init__(self) -> None:
            self.calls: list[list[dict]] = []

        def has_keys(self) -> bool:
            return True

        def vision_chat(self, messages):
            self.calls.append([dict(message) for message in messages])
            if len(self.calls) == 1:
                raise RouterError("rejected shortened vision prompt")
            return {
                "reply": "Vision worked.",
                "provider": "gemini",
                "provider_name": "Google Gemini",
                "model": "gemini-2.5-flash",
                "tokens_in": 20,
                "tokens_out": 5,
                "tokens": 25,
                "mode": "task",
            }

        def chat(self, messages, compress=True):
            raise AssertionError("vision call should not use chat")

    pool = Pool()
    gateway = ModelGateway(
        base_url="",
        api_key="",
        model="",
        key_router=pool,
        system_prompt="System.",
        compress=True,
    )
    newest = "What is in this image?"
    history = [
        {
            "role": "user",
            "content": (
                "Please note that this is basically important: in order to ship, "
                "prepare the Python report."
            ),
        },
        {"role": "user", "content": newest},
    ]
    reply = gateway.reply(history, image=image)

    assert len(pool.calls) == 2
    for call in pool.calls:
        last = call[-1]
        assert isinstance(last["content"], list)
        assert any(
            block.get("type") == "image_url" and block.get("image_url", {}).get("url") == image
            for block in last["content"]
        )
    original_earlier = history[0]["content"]
    assert pool.calls[0][-2]["content"] != original_earlier
    assert pool.calls[1][-2]["content"] == original_earlier
    assert reply.text == "Vision worked."
    assert reply.compression is not None
    assert reply.compression["fallback"] is True
    assert reply.usage[0]["provider"] == "gemini"


def test_gateway_http_retry_keeps_image(monkeypatch) -> None:
    import app.services.model_gateway as gateway_module

    image = "data:image/png;base64,abc"
    bodies: list[list[dict]] = []

    def fake_post(url, headers=None, json=None, timeout=None):
        bodies.append(list(json["messages"]))
        if len(bodies) == 1:
            return SimpleNamespace(
                status_code=400,
                json=lambda: {"error": {"message": "shortened prompt rejected"}},
            )
        return SimpleNamespace(
            status_code=200,
            json=lambda: {
                "choices": [{"message": {"content": "Image seen."}}],
                "usage": {"prompt_tokens": 30, "completion_tokens": 4, "total_tokens": 34},
            },
        )

    monkeypatch.setattr(gateway_module.httpx, "post", fake_post)
    gateway = ModelGateway(
        base_url="https://api.example.test/v1",
        api_key="test-key",
        model="test-model",
        system_prompt="System voice.",
        compress=True,
    )
    history = [
        {
            "role": "user",
            "content": (
                "Please note that this is basically important: in order to ship, "
                "prepare the Python report."
            ),
        },
        {"role": "user", "content": "What is this?"},
    ]
    reply = gateway.reply(history, image=image)

    assert len(bodies) == 2
    for body in bodies:
        last = body[-1]
        assert isinstance(last["content"], list)
        assert any(
            block.get("type") == "image_url" and block.get("image_url", {}).get("url") == image
            for block in last["content"]
        )
    assert bodies[1][-2]["content"] == history[0]["content"]
    assert reply.text == "Image seen."
    assert reply.compression is not None
    assert reply.compression["fallback"] is True


def test_router_direct_chat_fails_open_to_original_messages(tmp_path, monkeypatch) -> None:
    pool = ScriptRouter(tmp_path / "keys.json", [])
    add(pool, "groq")
    newest = "Write a Python function that reverses a list."
    history = [
        {
            "role": "user",
            "content": (
                "Please note that this is basically very important: in order to ship, "
                "prepare the Python code. "
                + "The deployment checklist is long and repeated. " * 8
            ),
        },
        {"role": "user", "content": newest},
    ]
    sent: list[list[dict]] = []

    def fake_attempts(
        prepared, mode, capability, tools=None, decision=None, **kwargs
    ):
        sent.append([dict(message) for message in prepared])
        if len(sent) == 1:
            raise RouterError("shortened prompt rejected")
        return {
            "reply": "Original worked.",
            "provider": "groq",
            "provider_name": "Groq",
            "model": "openai/gpt-oss-120b",
            "tokens_in": 12,
            "tokens_out": 4,
            "tokens": 16,
            "mode": "task",
        }

    monkeypatch.setattr(pool, "_chat_attempts", fake_attempts)
    result = pool.chat(history)

    assert len(sent) == 2
    first_users = [m["content"] for m in sent[0] if m["role"] == "user"]
    second_users = [m["content"] for m in sent[1] if m["role"] == "user"]
    assert first_users[-1] == newest
    assert len(first_users[0]) < len(history[0]["content"])
    assert first_users[0] != history[0]["content"]
    assert second_users == [item["content"] for item in history]
    assert result["reply"] == "Original worked."
    assert result["provider"] == "groq"
    assert result["compression"]["fallback"] is True
    assert result["compression"]["saved_tokens"] == 0


@pytest.mark.anyio
async def test_router_test_endpoint_records_provider_usage_in_background(tmp_path) -> None:
    database = tmp_path / "usage.db"
    pool = ScriptRouter(
        tmp_path / "keys.json",
        [ok("OK", tokens_in=14, tokens_out=6)],
        database_path=database,
        user_id="alice",
        timezone_name="UTC",
    )
    add(pool, "groq")
    app.dependency_overrides[get_key_pool] = lambda: pool

    async with make_client() as client:
        response = await client.post("/api/router/test", json={})

    assert response.status_code == 200
    usage = UsageStore(database).provider_usage("alice", day=day_key("UTC"))
    assert usage["groq"]["requests"] == 1
    assert usage["groq"]["tokens_in"] == 14
    assert usage["groq"]["tokens_out"] == 6


def test_router_usage_extracts_tokens_in_and_out_with_estimate_fallback(tmp_path) -> None:
    pool = ScriptRouter(
        tmp_path / "keys.json",
        [
            (
                200,
                {
                    "choices": [{"message": {"content": "Hi there"}}],
                    "usage": {"prompt_tokens": 31, "completion_tokens": 7, "total_tokens": 38},
                },
                None,
            ),
            (
                200,
                {"choices": [{"message": {"content": "Estimated reply"}}]},
                None,
            ),
        ],
    )
    add(pool, "groq")
    first = pool.chat([{"role": "user", "content": "Hello"}], compress=False)
    assert first["tokens_in"] == 31
    assert first["tokens_out"] == 7
    assert first["tokens"] == 38
    second = pool.chat([{"role": "user", "content": "Hello"}], compress=False)
    assert second["tokens_in"] > 0
    assert second["tokens_out"] > 0
    assert second["usage"]["estimated"] is True


# ------------------------------------------------------------- chat background


@pytest.mark.anyio
async def test_chat_records_quota_and_savings_after_the_response(tmp_path, monkeypatch, caplog) -> None:
    fixed = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(chat_api, "now_utc", lambda: fixed)
    store = ChatStore(tmp_path / "chat.db")
    app.dependency_overrides[get_store] = lambda: store
    app.dependency_overrides[get_memory_store] = lambda: MemoryStore(
        tmp_path / "memory.db"
    )

    class Gateway:
        def reply(self, history, *, context=None, image=None):
            return ModelReply(
                text="Background recorded.",
                source="model",
                routing={"task": "coding", "provider": "openrouter"},
                usage=[
                    {
                        "provider": "openrouter",
                        "provider_name": "OpenRouter",
                        "model": "qwen/qwen3-coder:free",
                        "requests": 1,
                        "tokens_in": 120,
                        "tokens_out": 30,
                    }
                ],
                compression={
                    "mode": "strong",
                    "before_tokens": 100,
                    "after_tokens": 60,
                    "saved_tokens": 40,
                    "saved_percent": 40,
                    "fallback": False,
                },
            )

    app.dependency_overrides[get_gateway] = lambda: Gateway()
    caplog.set_level(logging.INFO, logger="app.api.chat")
    async with make_client() as client:
        response = await client.post(
            "/api/chat",
            json={"message": "Write a Python function that reverses a list"},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["reply"] == "Background recorded."
    assert body["compression"]["mode"] == "strong"
    assert "Token compression mode=strong before=100 after=60 saved=40%" in caplog.text

    usage_store = UsageStore(store.path)
    usage = usage_store.provider_usage(LOCAL_USER_ID, day="2026-12-15")
    assert usage["openrouter"]["requests"] == 1
    assert usage["openrouter"]["tokens_in"] == 120
    assert usage["openrouter"]["tokens_out"] == 30
    summary = usage_store.compression_week(LOCAL_USER_ID, today="2026-12-15")
    assert summary["saved_tokens"] == 40
    assert summary["saved_percent"] == 40
    assert summary["modes"]["strong"]["requests"] == 1
    assert summary["sentence"] == "Saved 40% of tokens this week"


@pytest.mark.anyio
async def test_chat_still_answers_when_usage_write_fails(tmp_path, monkeypatch) -> None:
    store = ChatStore(tmp_path / "chat.db")
    app.dependency_overrides[get_store] = lambda: store
    app.dependency_overrides[get_memory_store] = lambda: MemoryStore(
        tmp_path / "memory.db"
    )

    class Gateway:
        def reply(self, history, *, context=None, image=None):
            return ModelReply(
                text="Still answered.",
                source="model",
                usage=[
                    {
                        "provider": "groq",
                        "requests": 1,
                        "tokens_in": 10,
                        "tokens_out": 5,
                    }
                ],
            )

    class BrokenUsageStore:
        def __init__(self, path) -> None:
            pass

        def record_provider(self, *args, **kwargs):
            raise RuntimeError("database asleep")

        def record_compression(self, *args, **kwargs):
            raise RuntimeError("database asleep")

    app.dependency_overrides[get_gateway] = lambda: Gateway()
    monkeypatch.setattr(chat_api, "UsageStore", BrokenUsageStore)
    async with make_client() as client:
        response = await client.post("/api/chat", json={"message": "Hello"})

    assert response.status_code == 200
    assert response.json()["reply"] == "Still answered."
