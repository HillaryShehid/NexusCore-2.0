from __future__ import annotations

import json

import pytest

from app.services import nexus_router
from app.services.nexus_router import NexusRouter, RouterError

MESSAGES = [{"role": "user", "content": "Hello"}]
CUSTOM_KEY = "sk-local-custom-123456789"


class FakeRouter(NexusRouter):
    def __init__(self, keys_file, script, **kwargs):
        super().__init__(keys_file, env={}, **kwargs)
        self.script = list(script)
        self.calls: list[dict] = []

    def _send(self, provider, base_url, api_key, model, messages):
        self.calls.append(
            {
                "provider": provider,
                "base_url": base_url,
                "key": api_key,
                "model": model,
                "messages": messages,
            }
        )
        return self.script.pop(0)


def ok(text: str = "OK", tokens: int = 4):
    return (
        200,
        {
            "choices": [{"message": {"content": text}}],
            "usage": {"total_tokens": tokens},
        },
        None,
    )


def test_custom_provider_is_saved_and_masked(tmp_path) -> None:
    pool = NexusRouter(tmp_path / "keys.json", env={})

    created = pool.add_custom_provider(
        "My FreeLLMAPI",
        "http://localhost:3001/v1/",
        CUSTOM_KEY,
        ["model-a", "model-b"],
    )
    stats = pool.get_dashboard_stats()

    assert created["provider"].startswith("custom_")
    assert created["label"] == "My FreeLLMAPI"
    assert created["base_url"] == "http://localhost:3001/v1"
    assert created["models"] == ["model-a", "model-b"]
    assert created["selected_model"] == "model-a"
    assert created["status"] == "untested"
    assert created["verified"] is False
    assert created["masked_key"] == "sk-l…6789"
    assert CUSTOM_KEY not in json.dumps(created)
    assert CUSTOM_KEY not in json.dumps(stats)
    assert stats["custom_providers"][0]["label"] == "My FreeLLMAPI"
    assert any(
        provider["id"] == created["provider"]
        and provider["name"] == "My FreeLLMAPI"
        and provider["models"] == ["model-a", "model-b"]
        for provider in stats["providers"]
    )


def test_the_selected_custom_model_is_used_first_for_chat(tmp_path) -> None:
    pool = FakeRouter(tmp_path / "keys.json", [ok("Model B")])
    custom = pool.add_custom_provider(
        "Local gateway",
        "http://localhost:3001/v1",
        CUSTOM_KEY,
        ["model-a", "model-b"],
    )
    pool._update(custom["id"], status="active", verified=True)

    changed = pool.set_custom_model(custom["id"], "model-b")
    result = pool.chat(MESSAGES)

    assert changed["selected_model"] == "model-b"
    assert result["model"] == "model-b"
    assert pool.calls[0]["model"] == "model-b"


def test_custom_provider_rejects_a_url_that_is_not_http(tmp_path) -> None:
    pool = NexusRouter(tmp_path / "keys.json", env={})

    with pytest.raises(ValueError, match="http:// or https://"):
        pool.add_custom_provider(
            "Bad", "ftp://example.test/v1", CUSTOM_KEY, ["model-a"]
        )
    with pytest.raises(ValueError, match="http:// or https://"):
        pool.add_custom_provider(
            "Bad", "localhost:3001/v1", CUSTOM_KEY, ["model-a"]
        )


def test_custom_provider_test_uses_the_openai_chat_shape(tmp_path, monkeypatch) -> None:
    captured: dict = {}

    class FakeResponse:
        status_code = 200

        def json(self):
            return {
                "choices": [{"message": {"content": "OK"}}],
                "usage": {"total_tokens": 3},
            }

    def fake_post(url, headers=None, json=None, timeout=None):
        captured.update(url=url, headers=headers, body=json)
        return FakeResponse()

    monkeypatch.setattr(nexus_router.httpx, "post", fake_post)
    pool = NexusRouter(tmp_path / "keys.json", env={})
    created = pool.add_custom_provider(
        "Local gateway",
        "http://127.0.0.1:3001/v1",
        CUSTOM_KEY,
        ["model-a", "model-b"],
    )

    result = pool.test_custom_provider(created["id"])

    assert captured["url"] == "http://127.0.0.1:3001/v1/chat/completions"
    assert captured["headers"]["Authorization"] == f"Bearer {CUSTOM_KEY}"
    assert captured["body"]["model"] == "model-a"
    assert captured["body"]["messages"][0]["role"] == "user"
    assert result["reply"] == "OK"
    state = pool.get_dashboard_stats()
    saved = state["custom_providers"][0]
    assert saved["status"] == "active"
    assert saved["verified"] is True
    assert CUSTOM_KEY not in json.dumps(state)


def test_custom_provider_fails_over_and_cools_down(tmp_path) -> None:
    pool = FakeRouter(tmp_path / "keys.json", [(503, None, "endpoint down"), ok("Built-in OK")])
    custom = pool.add_custom_provider(
        "Local gateway",
        "http://localhost:3001/v1",
        CUSTOM_KEY,
        ["model-a"],
        primary=True,
    )
    pool._update(custom["id"], status="active", verified=True)
    pool.add_key("Groq", "groq", "gsk_builtin_key_123456789")

    result = pool.chat(MESSAGES, mode="fast")

    assert result["provider"] == "groq"
    assert result["reply"] == "Built-in OK"
    assert pool.calls[0]["provider"] == custom["provider"]
    assert pool.calls[0]["model"] == "model-a"
    state = pool.get_dashboard_stats()
    custom_state = state["custom_providers"][0]
    assert custom_state["status"] == "cooldown"
    assert custom_state["cooldown_remaining"] > 0


def test_a_failed_custom_test_is_not_marked_working(tmp_path) -> None:
    pool = FakeRouter(tmp_path / "keys.json", [(503, None, "endpoint down")])
    custom = pool.add_custom_provider(
        "Local gateway",
        "http://localhost:3001/v1",
        CUSTOM_KEY,
        ["model-a"],
    )

    with pytest.raises(RouterError, match="endpoint down"):
        pool.test_custom_provider(custom["id"])

    saved = pool.get_dashboard_stats()["custom_providers"][0]
    assert saved["status"] == "invalid"
    assert saved["verified"] is False
    assert saved["last_error"] == "endpoint down"


def test_a_local_url_is_unreachable_when_hosted(tmp_path) -> None:
    pool = NexusRouter(tmp_path / "keys.json", env={}, hosted=True)
    custom = pool.add_custom_provider(
        "Local gateway",
        "http://localhost:3001/v1",
        CUSTOM_KEY,
        ["model-a"],
    )

    assert custom["status"] == "invalid"
    assert "hosted Nexus" in custom["unreachable_reason"]
    with pytest.raises(RouterError, match="hosted Nexus"):
        pool.test_custom_provider(custom["id"])
    assert pool.get_dashboard_stats()["custom_providers"][0]["status"] == "invalid"


def test_a_custom_provider_that_rejects_streaming_falls_back_to_plain(
    tmp_path, monkeypatch
) -> None:
    pool = NexusRouter(tmp_path / "keys.json", env={})
    custom = pool.add_custom_provider(
        "Local gateway",
        "http://localhost:3001/v1",
        CUSTOM_KEY,
        ["model-a"],
    )
    pool._update(custom["id"], status="active", verified=True)

    class FakeStream:
        status_code = 400

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def json(self):
            return {"error": {"message": "stream unsupported"}}

        def iter_lines(self):
            return iter([])

    monkeypatch.setattr(
        nexus_router.httpx, "stream", lambda *args, **kwargs: FakeStream()
    )
    monkeypatch.setattr(pool, "_send", lambda *args, **kwargs: ok("Plain reply"))

    assert "".join(pool.chat(MESSAGES, stream=True)) == "Plain reply"


def test_a_custom_provider_without_streaming_falls_back_to_a_plain_reply(
    tmp_path, monkeypatch
) -> None:
    pool = NexusRouter(tmp_path / "keys.json", env={})
    custom = pool.add_custom_provider(
        "Local gateway",
        "http://localhost:3001/v1",
        CUSTOM_KEY,
        ["model-a"],
    )
    pool._update(custom["id"], status="active", verified=True)

    class FakeStream:
        status_code = 200

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def iter_lines(self):
            return iter([])

    monkeypatch.setattr(
        nexus_router.httpx, "stream", lambda *args, **kwargs: FakeStream()
    )
    monkeypatch.setattr(pool, "_send", lambda *args, **kwargs: ok("Plain reply"))

    assert "".join(pool.chat(MESSAGES, stream=True)) == "Plain reply"
