"""Phase 2 routing brain tests: classifier, task picks, breakers and streaming."""

from __future__ import annotations

import json
import time

import httpx
import pytest

from app.services import nexus_router, routing_brain
from app.services.model_gateway import ModelGateway
from app.services.nexus_router import NexusRouter, RouterError

MESSAGES = [{"role": "user", "content": "Hello"}]


def ok(text: str = "OK", tokens: int = 12):
    return (
        200,
        {"choices": [{"message": {"content": text}}], "usage": {"total_tokens": tokens}},
        None,
    )


class ScriptRouter(NexusRouter):
    def __init__(self, keys_file, script=(), **kwargs):
        super().__init__(keys_file, env={}, **kwargs)
        self.script = list(script)
        self.calls: list[tuple[str, str]] = []

    def _send(self, provider, base_url, api_key, model, messages, tools=None):
        self.calls.append((provider, model))
        item = self.script.pop(0)
        if callable(item):
            return item(provider, model)
        return item


def make_pool(tmp_path, script=(), **kwargs):
    return ScriptRouter(tmp_path / "keys.json", script, **kwargs)


def add(pool: NexusRouter, provider: str, key: str | None = None, **kwargs):
    keys = {
        "groq": "gsk_routing_key_1234567890",
        "cerebras": "csk_routing_key_1234567890",
        "gemini": "AIzaRoutingKey1234567890",
        "mistral": "mistral_routing_key_123456",
        "openrouter": "sk-or-v1-" + "a" * 40,
        "openai": "sk-openai-routing-key-1234567890",
    }
    return pool.add_key(provider.title(), provider, key or keys[provider], **kwargs)


# ------------------------------------------------------------------ classifier

CLASSIFIER_TABLE = [
    ("Hello, how are you?", "quick_chat"),
    ("Thanks!", "quick_chat"),
    ("What is the capital of France?", "quick_chat"),
    ("Write a Python function that reverses a list", "coding"),
    ("Fix this bug in my React component:\n```tsx\nconst x = 1;\n```", "coding"),
    ("Build a landing page for a roofing company with HTML and CSS", "website"),
    ("Make me a responsive homepage with a navbar", "website"),
    ("Draft a polite email to a client about a late invoice", "writing"),
    ("Write a blog post about small business SEO", "writing"),
    ("Write a Python script to scrape a website", "coding"),
    ("Research the latest AI chip trends and cite sources", "research"),
    ("Compare these two long documents and summarize them", "research"),
    ("Calculate the integral of x^2 from 0 to 3 step by step", "reasoning"),
    ("Prove that the square root of 2 is irrational", "reasoning"),
    ("What is 17 * 24 + 9?", "reasoning"),
]


@pytest.mark.parametrize("text, expected", CLASSIFIER_TABLE)
def test_classifier_table(text: str, expected: str) -> None:
    decision = routing_brain.classify_task([{"role": "user", "content": text}])

    assert decision["task"] == expected
    assert decision["label"]
    assert decision["reason"]
    assert decision["duration_ms"] >= 0


def test_classifier_detects_images_long_context_and_tools() -> None:
    image_messages = [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "What is wrong in this screenshot?"},
                {"type": "image_url", "image_url": {"url": "data:image/png;base64,abc"}},
            ],
        }
    ]
    assert routing_brain.classify_task(image_messages)["task"] == "vision"
    assert routing_brain.classify_task(MESSAGES, has_image=True)["task"] == "vision"
    long_text = "Please compare these notes. " + ("word " * 600)
    assert routing_brain.classify_task([{"role": "user", "content": long_text}])["task"] == "research"
    plain = routing_brain.classify_task([{"role": "user", "content": "Look up the score"}])
    with_tools = routing_brain.classify_task(
        [{"role": "user", "content": "Look up the score"}], tools=True
    )
    assert with_tools["scores"].get("research", 0) > plain["scores"].get("research", 0)
    assert routing_brain.classify_task(
        [{"role": "user", "content": "Who won the Super Bowl last year?"}], tools=True
    )["task"] == "research"
    assert routing_brain.classify_task(
        [{"role": "user", "content": "What's the score of the Lakers game right now?"}], tools=True
    )["task"] == "research"
    assert routing_brain.classify_task(
        [
            {
                "role": "user",
                "content": "If all bloops are razzies and all razzies are lazzies, are all bloops lazzies?",
            }
        ]
    )["task"] == "reasoning"
    assert routing_brain.classify_task(
        [{"role": "user", "content": "Do the thing"}], needs_tools=True
    )["task"] == "research"


def test_classifier_never_throws_and_is_fast() -> None:
    malformed = [
        None,
        "not a message list",
        [None, 42, {"role": "user", "content": None}],
        [{"role": "user", "content": [{"type": "unknown"}, {"type": "text", "text": "hi"}]}],
        [{"role": "user", "content": [{"type": "image_url"}]}],
    ]
    for messages in malformed:
        assert routing_brain.classify_task(messages)["task"] in routing_brain.TASKS

    started = time.perf_counter()
    for _ in range(200):
        decision = routing_brain.classify_task(
            [{"role": "user", "content": "Write a Python function that parses JSON"}]
        )
        assert decision["task"] == "coding"
    elapsed = time.perf_counter() - started
    assert elapsed / 200 < 0.005


# ------------------------------------------------------------- task-aware pick


def test_each_task_picks_its_preferred_model_and_exposes_metadata(tmp_path) -> None:
    pool = make_pool(tmp_path, [ok("answer") for _ in range(10)])
    for provider in ("groq", "cerebras", "gemini", "openrouter", "mistral"):
        add(pool, provider)

    cases = [
        ("Write a Python function that reverses a list", "coding", "openrouter", "z-ai/glm-5.3:free"),
        ("Build a landing page with HTML and CSS", "website", "openrouter", "z-ai/glm-5.3:free"),
        ("Draft a polite email to a client about a late invoice", "writing", "gemini", "gemini-3.5-flash-lite"),
        ("Hello there", "quick_chat", "groq", "llama-3.1-8b-instant"),
        ("Research the latest trends in solar panels and cite sources", "research", "gemini", "gemini-3.5-flash-lite"),
        ("Calculate the integral of x^2 from 0 to 3 step by step", "reasoning", "gemini", "gemini-3.5-flash-lite"),
    ]
    for prompt, task, provider, model in cases:
        result = pool.chat(
            [{"role": "user", "content": prompt}], compress=False
        )
        assert result["task"] == task
        assert result["provider"] == provider
        assert result["model"] == model
        routing = result["routing"]
        assert routing["task"] == task
        assert routing["strategy"] == "task"
        assert routing["provider"] == provider
        assert routing["model"] == model
        assert routing["task_reason"]
        assert routing["task_duration_ms"] < 50
        assert result["mode"] == "task"

    vision = pool.vision("What is this?", ["https://example.test/a.png"])
    assert vision["task"] == "vision"
    assert vision["provider"] == "gemini"
    assert vision["model"] == "gemini-3.8-flash"
    assert vision["routing"]["capability"] == "vision"
    assert vision["routing"]["fallback_used"] is False


def test_vision_never_routes_images_to_a_text_only_model(tmp_path) -> None:
    pool = make_pool(tmp_path, [ok("I see it.")], keyless=False)
    add(pool, "cerebras")
    pool.add_key(
        "Local text",
        "custom",
        "local-text-key-123456",
        base_url="https://local.example.test/v1",
        model="text-only-model",
    )
    image_messages = [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "What is in this picture?"},
                {"type": "image_url", "image_url": {"url": "data:image/png;base64,abc"}},
            ],
        }
    ]
    with pytest.raises(RouterError, match="vision"):
        pool.chat(image_messages, compress=False)
    assert pool.calls == []

    add(pool, "groq")
    result = pool.chat(image_messages, compress=False)
    assert result["task"] == "vision"
    assert result["provider"] == "groq"
    assert result["model"] == "meta-llama/llama-4-scout-17b-16e-instruct"
    assert all(provider != "cerebras" and provider != "custom" for provider, _ in pool.calls)

    # Falling back stays on vision-capable models.
    pool2 = make_pool(tmp_path / "second", [(400, None, "vision model down"), ok("seen")], keyless=False)
    add(pool2, "gemini")
    add(pool2, "mistral")
    add(pool2, "cerebras")
    result = pool2.vision("What is this?", ["https://example.test/b.png"])
    assert result["provider"] == "mistral"
    assert result["model"] == "pixtral-12b-2409"
    assert pool2.calls[0] == ("gemini", "gemini-3.8-flash")
    assert all(provider != "cerebras" for provider, _ in pool2.calls)


# ---------------------------------------------------------------- fallbacks


def test_fallback_goes_to_next_best_then_any_connected_then_keyless(tmp_path) -> None:
    pool = make_pool(
        tmp_path,
        [
            (400, None, "model unavailable"),
            (400, None, "model unavailable"),
            (400, None, "model unavailable"),
            (400, None, "model unavailable"),
            ok("fallback worked"),
        ],
    )
    add(pool, "openrouter")
    add(pool, "cerebras")
    result = pool.chat(
        [{"role": "user", "content": "Write a Python function that reverses a list"}],
        compress=False,
    )

    assert pool.calls == [
        ("openrouter", "z-ai/glm-5.3:free"),
        ("cerebras", "qwen-3.8-27b"),
        ("openrouter", "nvidia/nemotron-3-ultra-550b-a55b:free"),
        ("openrouter", "nvidia/nemotron-3.5-lightning:free"),
        ("cerebras", "gpt-oss-120b"),
    ]
    assert result["provider"] == "cerebras"
    assert result["model"] == "gpt-oss-120b"
    assert result["routing"]["attempts"] == 5
    assert result["routing"]["fallback_used"] is True


def test_keyless_fallback_keeps_chat_working_when_every_key_fails(tmp_path) -> None:
    def script(provider, model):
        if provider == "pollinations":
            return ok("keyless answer")
        return 400, None, "provider down"

    pool = make_pool(tmp_path, [script for _ in range(8)], keyless=True)
    add(pool, "openrouter")
    result = pool.chat(
        [{"role": "user", "content": "Write a Python function that reverses a list"}],
        compress=False,
    )

    assert result["provider"] == "pollinations"
    assert result["model"] == "openai"
    assert result["reply"] == "keyless answer"
    assert pool.calls[-1][0] == "pollinations"
    assert result["routing"]["fallback_used"] is True


def test_keyless_task_pick_uses_task_model_before_smart_model(tmp_path) -> None:
    pool = make_pool(tmp_path, [ok("gemma site")], keyless=True)
    pool.enable_keyless_provider("ovh")
    coding = [{"role": "user", "content": "Build a landing page with HTML and CSS"}]

    result = pool.chat(coding, compress=False)

    assert result["provider"] == "ovh"
    assert result["model"] == "gemma-4-26b-a4b"
    assert pool.calls[0] == ("ovh", "gemma-4-26b-a4b")


def test_keyless_provider_serves_any_listed_model_when_requested(tmp_path) -> None:
    pool = make_pool(tmp_path, [ok("gemma site"), ok("legacy gemma")], keyless=True)
    pool.enable_keyless_provider("ovh")
    coding = [{"role": "user", "content": "Build a landing page with HTML and CSS"}]

    for mode in ("task", "fast"):
        result = pool.chat(
            coding,
            mode=mode,
            compress=False,
            requested_model="gemma-4-26b-a4b",
        )
        assert result["provider"] == "ovh"
        assert result["model"] == "gemma-4-26b-a4b"
        assert pool.calls[-1] == ("ovh", "gemma-4-26b-a4b")


# ------------------------------------------------------------------ breakers


def test_breaker_opens_cools_down_allows_one_trial_and_fails_open_metrics(tmp_path) -> None:
    pool = make_pool(
        tmp_path,
        [
            (400, None, "model error"), ok("gemini 1"),
            (400, None, "model error"), ok("gemini 2"),
            (400, None, "model error"), ok("gemini 3"),
            ok("gemini 4"),
            ok("groq trial works"),
            (400, None, "model error"), ok("gemini 5"),
            (400, None, "model error"), ok("gemini 6"),
            (400, None, "model error"), ok("gemini 7"),
            (400, None, "trial fails"), ok("gemini fallback"),
        ],
    )
    add(pool, "groq")
    add(pool, "gemini")

    for _ in range(3):
        assert pool.chat(MESSAGES, compress=False)["provider"] == "gemini"
    health = pool.get_provider_health("groq")
    assert health["state"] == "open"
    assert health["failures"] == 3
    assert health["consecutive_failures"] == 3
    assert health["cooldown_remaining"] > 0
    assert health["last_failure_at"]
    assert health["last_success_at"] is None
    groq_calls_before = sum(1 for provider, _ in pool.calls if provider == "groq")

    # During the cooldown the open provider is skipped completely.
    assert pool.chat(MESSAGES, compress=False)["provider"] == "gemini"
    assert sum(1 for provider, _ in pool.calls if provider == "groq") == groq_calls_before
    catalog = pool.get_provider_catalog()
    groq_row = next(row for row in catalog["providers"] if row["id"] == "groq")
    assert groq_row["health"]["label"] == "Cooling down"
    assert groq_row["health"]["state"] == "cooling_down"

    # Cooldown ends: exactly one trial request is allowed and success closes it.
    pool._health["groq"]["breaker_until"] = time.time() - 1
    assert pool.get_provider_health("groq")["state"] == "half_open"
    assert pool.chat(MESSAGES, compress=False)["provider"] == "groq"
    assert pool.get_provider_health("groq")["state"] == "closed"
    assert pool.get_provider_health("groq")["consecutive_failures"] == 0
    assert pool.get_provider_health("groq")["successes"] == 1
    assert pool.get_provider_health("groq")["last_success_at"]

    # A failed trial immediately reopens the breaker and falls back once.
    for _ in range(3):
        assert pool.chat(MESSAGES, compress=False)["provider"] == "gemini"
    pool._health["groq"]["breaker_until"] = time.time() - 1
    calls_before = sum(1 for provider, _ in pool.calls if provider == "groq")
    result = pool.chat(MESSAGES, compress=False)
    assert result["provider"] == "gemini"
    assert sum(1 for provider, _ in pool.calls if provider == "groq") == calls_before + 1
    assert pool.get_provider_health("groq")["state"] == "open"
    assert pool.get_provider_health("groq")["cooldown_remaining"] > 0


def test_rate_limit_429_skips_provider_without_retry_loop(tmp_path) -> None:
    pool = make_pool(
        tmp_path,
        [
            (429, None, "slow down; retry after 30s"),
            ok("gemini answer"),
            ok("gemini answer two"),
        ],
    )
    add(pool, "groq")
    add(pool, "gemini")

    first = pool.chat(MESSAGES, compress=False)
    assert first["provider"] == "gemini"
    assert first["routing"]["fallback_used"] is True
    assert pool.calls == [
        ("groq", "llama-3.1-8b-instant"),
        ("gemini", "gemini-3.5-flash-lite"),
    ]
    health = pool.get_provider_health("groq")
    assert health["state"] == "rate_limited"
    assert health["rate_limits"] == 1
    assert health["failures"] == 0
    assert health["last_rate_limit_at"]
    assert health["cooldown_remaining"] > 0

    second = pool.chat(MESSAGES, compress=False)
    assert second["provider"] == "gemini"
    assert [provider for provider, _ in pool.calls].count("groq") == 1


def test_breakers_and_strategy_are_isolated_between_accounts(tmp_path) -> None:
    alice = make_pool(
        tmp_path / "alice",
        [(400, None, "bad model"), ok(), (400, None, "bad model"), ok(), (400, None, "bad model"), ok()],
    )
    bob = make_pool(tmp_path / "bob", [ok("bob okay")])
    for pool in (alice, bob):
        add(pool, "groq")
        add(pool, "gemini")

    for _ in range(3):
        assert alice.chat(MESSAGES, compress=False)["provider"] == "gemini"
    alice.set_mode("cheapest")
    assert alice.get_provider_health("groq")["state"] == "open"
    assert bob.get_provider_health("groq")["state"] == "closed"

    result = bob.chat(MESSAGES, compress=False)
    assert result["provider"] == "groq"
    assert result["mode"] == "task"
    assert alice.set_mode("priority") == "priority"
    assert bob.get_dashboard_stats()["mode"] == "task"


# ----------------------------------------------------------------- strategies


def test_account_strategies_priority_cheapest_and_round_robin(tmp_path) -> None:
    priority = make_pool(tmp_path / "priority", [ok()])
    add(priority, "groq")
    add(priority, "gemini")
    priority.set_mode("priority")
    result = priority.chat(
        [{"role": "user", "content": "Write a Python function"}], compress=False
    )
    assert result["provider"] == "groq"
    assert result["mode"] == "priority"
    assert result["routing"]["strategy"] == "priority"

    cheapest = make_pool(tmp_path / "cheapest", [ok(), ok()])
    add(cheapest, "openai")
    add(cheapest, "mistral")
    task_pick = cheapest.chat(
        [{"role": "user", "content": "Write a Python function"}], compress=False
    )
    assert task_pick["provider"] == "mistral"
    assert task_pick["model"] == "devstral-2512"
    cheapest.set_mode("cheapest")
    cheap_pick = cheapest.chat(
        [{"role": "user", "content": "Write a Python function"}], compress=False
    )
    assert cheap_pick["provider"] == "mistral"
    assert cheap_pick["mode"] == "cheapest"

    rr = make_pool(tmp_path / "rr", [ok(), ok(), ok()])
    add(rr, "groq")
    add(rr, "gemini")
    rr.set_mode("round_robin")
    providers = [
        rr.chat(MESSAGES, compress=False)["provider"] for _ in range(3)
    ]
    assert providers == ["groq", "gemini", "groq"]


# -------------------------------------------------------- metadata and overview


def test_gateway_and_router_overview_expose_task_choice_and_health(tmp_path) -> None:
    pool = make_pool(tmp_path, [ok("done") for _ in range(4)])
    for provider in ("groq", "cerebras", "gemini", "openrouter", "mistral"):
        add(pool, provider)
    gateway = ModelGateway(
        base_url="", api_key="", model="", key_router=pool, compress=False
    )
    reply = gateway.reply(
        [
            {
                "role": "user",
                "content": "Write a Python function that reverses a list",
            }
        ]
    )
    assert reply.source == "model"
    assert reply.routing is not None
    assert reply.routing["task"] == "coding"
    assert reply.routing["provider"] == "openrouter"
    assert reply.routing["model"] == "z-ai/glm-5.3:free"

    stats = pool.get_dashboard_stats()
    assert stats["mode"] == "task"
    assert stats["routing"]["strategy"] == "task"
    assert stats["routing"]["strategy_label"] == "Task-aware"
    assert [item["id"] for item in stats["routing"]["strategies"]] == [
        "task",
        "priority",
        "cheapest",
        "round_robin",
    ]
    picks = {item["id"]: item for item in stats["routing"]["tasks"]}
    assert set(picks) == set(routing_brain.TASKS)
    assert picks["coding"]["provider"] == "openrouter"
    assert picks["coding"]["model"] == "z-ai/glm-5.3:free"
    assert picks["quick_chat"]["model"] == "llama-3.1-8b-instant"
    assert picks["vision"]["model"] == "gemini-3.8-flash"
    assert "OpenRouter" in picks["coding"]["summary"]

    catalog = pool.get_provider_catalog()
    assert catalog["routing"]["strategy"] == "task"
    assert len(catalog["routing"]["tasks"]) == len(routing_brain.TASKS)
    groq_row = next(row for row in catalog["providers"] if row["id"] == "groq")
    assert groq_row["health"]["state"] == "healthy"
    assert groq_row["health"]["label"] == "Healthy"


# ------------------------------------------------------------------- streaming


def test_stream_switches_before_first_token_but_never_after(tmp_path, monkeypatch) -> None:
    pool = make_pool(tmp_path, [])
    add(pool, "groq")
    add(pool, "gemini")
    calls: list[str] = []

    class FakeStream:
        def __init__(self, lines, error=None):
            self.lines = lines
            self.error = error
            self.status_code = 200

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def iter_lines(self):
            for line in self.lines:
                yield line
            if self.error is not None:
                raise self.error

    def fake_stream(method, url, headers=None, json=None, **kwargs):
        model = json["model"]
        calls.append(model)
        if len(calls) == 1:
            # Fails before any token: switching models is allowed.
            return FakeStream([], httpx.ReadError("connection reset"))
        return FakeStream(
            ['data: {"choices":[{"delta":{"content":"Fallback"}}]}', "data: [DONE]"],
        )

    monkeypatch.setattr(nexus_router.httpx, "stream", fake_stream)
    chunks = list(pool.chat(MESSAGES, stream=True, compress=False))
    assert "".join(chunks) == "Fallback"
    assert calls == ["llama-3.1-8b-instant", "gemini-3.5-flash-lite"]

    # Now fail after the first visible token: no second provider may restart it.
    pool_after = make_pool(tmp_path / "after", [])
    add(pool_after, "groq")
    add(pool_after, "gemini")
    calls.clear()

    def fake_stream_after_token(method, url, headers=None, json=None, **kwargs):
        calls.append(json["model"])
        if len(calls) == 1:
            return FakeStream(
                ['data: {"choices":[{"delta":{"content":"Hel"}}]}'],
                httpx.ReadError("connection reset"),
            )
        return FakeStream(
            ['data: {"choices":[{"delta":{"content":"Restarted"}}]}', "data: [DONE]"],
        )

    monkeypatch.setattr(nexus_router.httpx, "stream", fake_stream_after_token)
    received: list[str] = []
    generator = pool_after.chat(MESSAGES, stream=True, compress=False)
    with pytest.raises(RouterError, match="stopped early"):
        for chunk in generator:
            received.append(chunk)
    assert received == ["Hel"]
    assert calls == ["llama-3.1-8b-instant"]
    assert pool_after.get_provider_health("groq")["timeouts"] == 1


def test_breaker_fail_open_tries_one_open_provider_when_nothing_else_is_left(tmp_path) -> None:
    pool = make_pool(
        tmp_path,
        [(400, None, "down")] * 6 + [ok("open trial works")],
        keyless=False,
    )
    add(pool, "groq")
    add(pool, "gemini")

    with pytest.raises(RouterError):
        pool.chat(MESSAGES, compress=False)
    assert pool.get_provider_health("groq")["state"] == "open"
    assert pool.get_provider_health("gemini")["state"] == "open"

    # No keyless fallback is configured, so the pool fails open with one try.
    result = pool.chat(MESSAGES, compress=False)
    assert result["provider"] == "groq"
    assert result["reply"] == "open trial works"
    assert len(pool.calls) == 7
    assert pool.get_provider_health("groq")["state"] == "closed"


def test_phase1_fast_mode_migrates_to_task_aware_and_explicit_legacy_stays(tmp_path) -> None:
    keys_file = tmp_path / "keys.json"
    keys_file.write_text(
        json.dumps({"mode": "fast", "last_provider": None, "keys": []}), encoding="utf-8"
    )
    pool = make_pool(tmp_path, [ok("task mode"), ok("legacy smart")])
    add(pool, "groq")
    add(pool, "gemini")

    assert pool.get_dashboard_stats()["mode"] == "task"
    result = pool.chat(
        [{"role": "user", "content": "Write a Python function that reverses a list"}],
        compress=False,
    )
    assert result["mode"] == "task"
    assert result["provider"] == "groq"
    assert result["model"] == "openai/gpt-oss-120b"

    pool.set_mode("smart")
    legacy = pool.chat(MESSAGES, compress=False)
    assert legacy["mode"] == "smart"
    assert legacy["provider"] == "gemini"
    assert legacy["model"] == "gemini-3.8-flash"


def test_cheapest_orders_free_and_keyless_before_paid_and_overview_matches(tmp_path) -> None:
    coding = [{"role": "user", "content": "Write a Python function that reverses a list"}]

    paid_and_keyless = make_pool(tmp_path / "a", [ok()], keyless=True)
    add(paid_and_keyless, "openai")
    paid_and_keyless.set_mode("cheapest")
    coding_pick = next(
        item for item in paid_and_keyless.get_routing_overview()["tasks"] if item["id"] == "coding"
    )
    assert coding_pick["provider"] == "pollinations"
    assert "Pollinations" in coding_pick["summary"]
    result = paid_and_keyless.chat(coding, compress=False)
    assert result["provider"] == "pollinations"
    assert result["routing"]["strategy"] == "cheapest"

    free_and_paid = make_pool(tmp_path / "b", [ok()], keyless=True)
    add(free_and_paid, "groq")
    add(free_and_paid, "openai")
    free_and_paid.set_mode("cheapest")
    coding_pick = next(
        item for item in free_and_paid.get_routing_overview()["tasks"] if item["id"] == "coding"
    )
    assert coding_pick["provider"] == "groq"
    assert free_and_paid.chat(coding, compress=False)["provider"] == "groq"

    free_and_paid_2 = make_pool(tmp_path / "c", [ok()], keyless=False)
    add(free_and_paid_2, "openai")
    add(free_and_paid_2, "mistral")
    free_and_paid_2.set_mode("cheapest")
    coding_pick = next(
        item for item in free_and_paid_2.get_routing_overview()["tasks"] if item["id"] == "coding"
    )
    assert coding_pick["provider"] == "mistral"
    result = free_and_paid_2.chat(coding, compress=False)
    assert result["provider"] == "mistral"
    assert result["model"] == coding_pick["model"]

    empty = make_pool(tmp_path / "d", [ok()], keyless=True)
    picks = {item["id"]: item for item in empty.get_routing_overview()["tasks"]}
    assert picks["quick_chat"]["provider"] == "pollinations"
    assert "Pollinations" in picks["quick_chat"]["summary"]
    assert picks["vision"]["model"] is None
