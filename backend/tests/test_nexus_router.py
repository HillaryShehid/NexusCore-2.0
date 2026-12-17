"""Tests for the headless routing engine: rotation, failover, compression,
vision, audio, video payloads, image generation and .env keys."""

from __future__ import annotations

import logging

import pytest

from app.services import nexus_router
from app.services.nexus_router import (
    NexusRouter,
    RouterCooldownError,
    RouterError,
    compress_messages,
    slim_text,
)

MESSAGES = [{"role": "user", "content": "Hello"}]
GOOD_HTML = "<!DOCTYPE html><html><body><h1>Maple Bean</h1></body></html>"


class FakeRouter(NexusRouter):
    """Answers from a script and records the key it would have used."""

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
        status, data, detail = self.script.pop(0)
        return status, data, detail


def ok(text: str = "OK", tokens: int = 10):
    return 200, {"choices": [{"message": {"content": text}}], "usage": {"total_tokens": tokens}}, None


def add(pool: NexusRouter, label: str, provider: str, key: str, **kwargs) -> dict:
    return pool.add_key(label, provider, key, **kwargs)


# ---------------------------------------------------------------- rotation


def test_round_robin_spreads_requests_across_every_key(tmp_path) -> None:
    pool = FakeRouter(tmp_path / "keys.json", [ok() for _ in range(3)])
    for index in range(3):
        add(pool, f"Groq {index}", "groq", f"gsk_same_provider_key_{index}0000")

    for _ in range(3):
        pool.chat(MESSAGES)

    used = {call["key"] for call in pool.calls}
    assert len(used) == 3


def test_server_error_and_timeout_cool_the_key_down(tmp_path) -> None:
    pool = FakeRouter(
        tmp_path / "keys.json",
        [(503, None, "server exploded"), ok(), ok()],
    )
    add(pool, "Broken", "groq", "gsk_broken_key_123456789")
    add(pool, "Gemini", "gemini", "AIzaWorkingKey1234567")

    result = pool.chat(MESSAGES, mode="fast")

    assert result["provider"] == "gemini"
    stats = pool.get_dashboard_stats()
    cooled = [key for key in stats["keys"] if key["status"] == "cooldown"]
    assert len(cooled) == 1
    assert cooled[0]["cooldown_remaining"] > 0

    pool.chat(MESSAGES, mode="fast")
    # The cooling key is skipped, so only the working key is contacted again.
    assert [call["provider"] for call in pool.calls] == ["groq", "gemini", "gemini"]


def test_keyless_free_limit_cools_and_reports_the_seconds(tmp_path) -> None:
    detail = (
        "Free limit reached: 1 reply every 45 seconds per IP. "
        "Retry after 37s, or get unlimited replies with a Pollinations API key."
    )
    pool = FakeRouter(
        tmp_path / "keys.json", [(402, None, detail)], keyless=True
    )

    with pytest.raises(RouterCooldownError) as first:
        pool.chat(MESSAGES)

    assert str(first.value) == "Keyless limit reached."
    assert 35 <= first.value.retry_after <= 37

    # The next message inside the window does not hit the provider again.
    with pytest.raises(RouterCooldownError) as second:
        pool.chat(MESSAGES)

    assert 0 < second.value.retry_after <= 37
    assert len(pool.calls) == 1


def test_timeout_status_zero_also_cools(tmp_path) -> None:
    pool = FakeRouter(tmp_path / "keys.json", [(0, None, "timeout"), ok()])
    add(pool, "Slow", "groq", "gsk_slow_key_1234567890")
    add(pool, "Fast", "cerebras", "csk_fast_key_1234567890")

    result = pool.chat(MESSAGES, mode="fast")

    assert result["provider"] == "cerebras"
    assert pool.get_dashboard_stats()["keys"][0]["status"] == "cooldown"


def test_providers_take_turns_in_fast_mode(tmp_path) -> None:
    pool = FakeRouter(tmp_path / "keys.json", [ok() for _ in range(5)])
    add(pool, "Groq", "groq", "gsk_groq_key_123456789")
    add(pool, "Cerebras", "cerebras", "csk_cerebras_key_123456")

    for _ in range(5):
        pool.chat(MESSAGES, mode="fast")

    providers = [call["provider"] for call in pool.calls]
    # Fast weights: Groq 3 turns, Cerebras 2 turns. Neither key starves.
    assert providers.count("groq") == 3
    assert providers.count("cerebras") == 2


# -------------------------------------------------------------- compression


def test_slim_text_drops_filler_and_keeps_code() -> None:
    text = (
        "Please note that I would like you to just really fix this bug.\n\n\n\n"
        "```python\nprint('just really keep me')\n```"
    )

    slimmed = slim_text(text)

    assert "Please note that" not in slimmed
    assert "I would like you to" not in slimmed
    assert " just " not in slimmed
    assert "```python\nprint('just really keep me')\n```" in slimmed
    assert "\n\n\n" not in slimmed


def test_short_filler_prompts_still_shrink() -> None:
    text = "Please note that I would like you to just really fix this bug."

    assert slim_text(text) == "Fix this bug." or slim_text(text) == "fix this bug."


def test_compression_keeps_phrases_that_change_meaning() -> None:
    # "kind of roof" is a question about a roof type, not filler.
    assert "kind of" in slim_text("What kind of roof do you want for the shop?")


def test_compression_keeps_system_messages_and_newest_user_message() -> None:
    system_a = "You are a helpful assistant. " * 3
    system_b = "You are a helpful assistant. " * 3
    newest = "Please note that I just really want the report."
    messages = [
        {"role": "system", "content": system_a},
        {"role": "system", "content": system_b},
        {
            "role": "user",
            "content": "Please note that this is basically very important: in order to ship, test the code.",
        },
        {"role": "assistant", "content": "Sure!"},
        {"role": "user", "content": newest},
    ]

    compressed, stats = compress_messages(messages, task="coding")

    assert [m for m in compressed if m["role"] == "system"] == [
        {"role": "system", "content": system_a},
        {"role": "system", "content": system_b},
    ]
    assert compressed[-1] == {"role": "user", "content": newest}
    assert all(m["content"] != "Sure!" for m in compressed)
    earlier = next(m for m in compressed if m["role"] == "user" and m["content"] != newest)
    assert "basically" not in earlier["content"]
    assert "in order to" not in earlier["content"]
    assert stats["saved_percent"] > 0
    assert stats["mode"] == "strong"


def test_chat_applies_compression_before_sending(tmp_path) -> None:
    pool = FakeRouter(tmp_path / "keys.json", [ok()])
    add(pool, "Groq", "groq", "gsk_compress_key_1234567")
    last_user = "Please note that I just really want the Python function fixed in src/app.py."
    messages = [
        {
            "role": "user",
            "content": "Please note that this is basically very important: in order to ship, fix the Python code.",
        },
        {"role": "assistant", "content": "Sure!"},
        {"role": "user", "content": last_user},
    ]

    result = pool.chat(messages)

    sent = pool.calls[0]["messages"]
    assert sent[-1] == {"role": "user", "content": last_user}
    assert all(message["content"] != "Sure!" for message in sent)
    assert "basically" not in sent[0]["content"]
    assert result["compression"]["saved_percent"] > 0
    assert result["compression"]["mode"] == "strong"


# ------------------------------------------------------------------- vision


def test_vision_sends_image_blocks_to_a_vision_model(tmp_path) -> None:
    pool = FakeRouter(tmp_path / "keys.json", [ok("A blue orb.")])
    add(pool, "Gemini", "gemini", "AIzaVisionKey12345678")

    result = pool.vision("What is this?", ["https://example.test/shot.png"])

    call = pool.calls[0]
    content = call["messages"][0]["content"]
    assert content[0]["type"] == "text"
    assert content[1] == {
        "type": "image_url",
        "image_url": {"url": "https://example.test/shot.png"},
    }
    assert call["model"] == "gemini-3.8-flash"
    assert result["reply"] == "A blue orb."


def test_a_local_image_is_sent_as_a_data_uri(tmp_path) -> None:
    image = tmp_path / "shot.png"
    image.write_bytes(b"\x89PNG\r\n\x1a\nfake")
    pool = FakeRouter(tmp_path / "keys.json", [ok("Seen.")])
    add(pool, "Mistral", "mistral", "mistral_vision_key_12345")

    pool.vision("Describe it", [str(image)])

    url = pool.calls[0]["messages"][0]["content"][1]["image_url"]["url"]
    assert url.startswith("data:image/png;base64,")
    assert pool.calls[0]["model"] == "pixtral-12b-2409"


def test_vision_chat_keeps_history_and_selects_a_vision_model(tmp_path) -> None:
    pool = FakeRouter(tmp_path / "keys.json", [ok("It is a roof.")])
    add(pool, "Gemini", "gemini", "AIzaVisionChatKey12345")
    messages = [
        {"role": "system", "content": "You are Nexus."},
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "What is this?"},
                {"type": "image_url", "image_url": {"url": "data:image/png;base64,abc"}},
            ],
        },
    ]

    result = pool.vision_chat(messages)

    assert result["reply"] == "It is a roof."
    assert pool.calls[0]["model"] == "gemini-3.8-flash"
    assert pool.calls[0]["messages"][0]["content"] == "You are Nexus."


def test_vision_without_a_capable_key_is_clear(tmp_path) -> None:
    pool = FakeRouter(tmp_path / "keys.json", [])
    add(pool, "Cerebras", "cerebras", "csk_visionless_key_12345")

    with pytest.raises(RouterError, match="vision"):
        pool.vision("Look", ["https://example.test/a.png"])


def test_a_webm_recording_is_treated_as_audio(tmp_path) -> None:
    clip = tmp_path / "note.webm"
    clip.write_bytes(b"webm-audio")
    pool = FakeRouter(tmp_path / "keys.json", [ok("Done.")])
    add(pool, "Groq", "groq", "gsk_webm_key_1234567890")

    def fake_audio(provider, base_url, api_key, model, path, mime):
        return 200, {"text": "A browser recording."}, None

    pool._post_audio = fake_audio  # type: ignore[method-assign]

    result = pool.video_or_audio("Summarise it", clip)

    assert result["media"] == "audio"
    assert result["transcript"] == "A browser recording."


# -------------------------------------------------------------------- audio


def test_audio_is_transcribed_then_summarised(tmp_path) -> None:
    audio = tmp_path / "note.mp3"
    audio.write_bytes(b"ID3fake")
    pool = FakeRouter(tmp_path / "keys.json", [ok("Short summary.")])
    add(pool, "Groq", "groq", "gsk_whisper_key_123456789")

    def fake_audio(provider, base_url, api_key, model, path, mime):
        assert provider == "groq"
        assert model == "whisper-large-v3-turbo"
        return 200, {"text": "We need to call back Maple Roofing."}, None

    pool._post_audio = fake_audio  # type: ignore[method-assign]

    result = pool.video_or_audio("What did they ask for?", audio)

    assert result["transcript"] == "We need to call back Maple Roofing."
    assert result["media"] == "audio"
    assert result["reply"] == "Short summary."
    assert "Maple Roofing" in pool.calls[0]["messages"][0]["content"]


# -------------------------------------------------------------------- video


def test_video_goes_to_gemini_with_inline_data(tmp_path, monkeypatch) -> None:
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"fake-video-bytes")
    pool = FakeRouter(tmp_path / "keys.json", [])
    add(pool, "Gemini", "gemini", "AIzaVideoKey123456789")

    captured: dict = {}

    class FakeResponse:
        status_code = 200
        headers = {"content-type": "application/json"}

        def json(self):
            return {
                "candidates": [
                    {"content": {"parts": [{"text": "A cat jumps."}]}}
                ]
            }

    def fake_post(url, params=None, json=None, timeout=None, headers=None):
        captured.update(url=url, params=params, json=json, headers=headers)
        return FakeResponse()

    monkeypatch.setattr(nexus_router.httpx, "post", fake_post)

    result = pool.video_or_audio("Describe the clip", video)

    assert result["reply"] == "A cat jumps."
    assert ":generateContent" in captured["url"]
    assert captured["params"] is None
    assert captured["headers"]["x-goog-api-key"] == "AIzaVideoKey123456789"
    assert "Authorization" not in captured["headers"]
    parts = captured["json"]["contents"][0]["parts"]
    assert parts[1]["inline_data"]["mime_type"] == "video/mp4"
    assert parts[1]["inline_data"]["data"]


# -------------------------------------------------------------------- image


def test_image_generation_returns_bytes(tmp_path, monkeypatch) -> None:
    class FakeResponse:
        status_code = 200
        headers = {"content-type": "image/jpeg"}
        content = b"\xff\xd8\xff\xe0fake-jpeg"

    monkeypatch.setattr(nexus_router.httpx, "get", lambda *args, **kwargs: FakeResponse())

    pool = NexusRouter(tmp_path / "keys.json", env={})
    result = pool.generate_image("a blue hologram orb", 512, 512)

    assert result["mime_type"] == "image/jpeg"
    assert result["image_bytes"].startswith(b"\xff\xd8")
    assert result["provider"] == "pollinations"


def test_image_prompt_slashes_are_encoded(tmp_path, monkeypatch) -> None:
    captured: dict = {}

    class FakeResponse:
        status_code = 200
        headers = {"content-type": "image/png"}
        content = b"\x89PNG"

    def fake_get(url, params=None, timeout=None):
        captured["url"] = url
        return FakeResponse()

    monkeypatch.setattr(nexus_router.httpx, "get", fake_get)

    pool = NexusRouter(tmp_path / "keys.json", env={})
    pool.generate_image("roof/wall close-up")

    assert "/prompt/roof%2Fwall" in captured["url"]


def test_image_service_errors_are_clear(tmp_path, monkeypatch) -> None:
    class FakeResponse:
        status_code = 500
        headers = {"content-type": "text/html"}
        content = b"no"

    monkeypatch.setattr(nexus_router.httpx, "get", lambda *args, **kwargs: FakeResponse())

    pool = NexusRouter(tmp_path / "keys.json", env={})
    with pytest.raises(RouterError, match="500"):
        pool.generate_image("orb")


# --------------------------------------------------------------- env + custom


def test_env_keys_are_used_and_never_written_to_the_file(tmp_path) -> None:
    pool = FakeRouter(
        tmp_path / "keys.json",
        [ok()],
    )
    pool._env = {"GEMINI_API_KEY": "AIzaEnvOnlyKey123456789"}

    stats = pool.get_dashboard_stats()
    assert stats["total_keys"] == 1
    assert stats["keys"][0]["read_only"] is True
    assert stats["keys"][0]["provider"] == "gemini"

    result = pool.chat(MESSAGES)
    assert result["provider"] == "gemini"
    assert not (tmp_path / "keys.json").exists()
    assert pool.delete_key("env_gemini") is False
    assert pool.remove_key("Google Gemini (.env)") is False


def test_custom_endpoint_needs_a_url_and_model(tmp_path, monkeypatch) -> None:
    pool = NexusRouter(tmp_path / "keys.json", env={})

    with pytest.raises(ValueError, match="base URL"):
        add(pool, "Local", "custom", "local-key-123456")

    entry = add(
        pool,
        "FreeLLMAPI",
        "custom",
        "local-key-123456",
        base_url="http://127.0.0.1:8100/v1",
        model="llama-3.1-8b",
    )
    assert entry["provider"] == "custom"

    sent: dict = {}

    def fake_send(self, provider, base_url, api_key, model, messages):
        sent.update(base_url=base_url, model=model)
        return ok()

    monkeypatch.setattr(NexusRouter, "_send", fake_send)
    result = pool.chat(MESSAGES)

    assert result["provider"] == "custom"
    assert sent["base_url"] == "http://127.0.0.1:8100/v1"
    assert sent["model"] == "llama-3.1-8b"


def test_management_helpers_list_and_remove_by_label(tmp_path) -> None:
    pool = NexusRouter(tmp_path / "keys.json", env={})
    add(pool, "Mine", "groq", "gsk_manage_key_12345678")

    listed = pool.list_keys()
    assert len(listed) == 1
    assert listed[0]["label"] == "Mine"
    assert "gsk_manage_key_12345678" not in str(listed)

    assert pool.remove_key("Mine") is True
    assert pool.list_keys() == []
    assert pool.remove_key("Mine") is False


# ----------------------------------------------------------------- streaming


def test_streaming_yields_text_chunks(tmp_path, monkeypatch) -> None:
    pool = NexusRouter(tmp_path / "keys.json", env={})
    add(pool, "Groq", "groq", "gsk_stream_key_123456789")

    class FakeStream:
        status_code = 200

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def iter_lines(self):
            return iter(
                [
                    'data: {"choices":[{"delta":{"content":"Nexus"}}]}',
                    "",
                    'data: {"choices":[{"delta":{"content":" online"}}]}',
                    "data: [DONE]",
                ]
            )

    monkeypatch.setattr(nexus_router.httpx, "stream", lambda *args, **kwargs: FakeStream())

    chunks = pool.chat(MESSAGES, stream=True)
    assert "".join(chunks) == "Nexus online"


def test_streaming_reports_an_empty_pool(tmp_path) -> None:
    pool = NexusRouter(tmp_path / "keys.json", env={})
    with pytest.raises(RouterError, match="empty"):
        list(pool.chat(MESSAGES, stream=True))


# --------------------------------------------------------------------- http


def test_groq_request_uses_max_completion_tokens_and_returns_finish_reason(
    tmp_path, monkeypatch
) -> None:
    captured: dict = {}

    class FakeResponse:
        status_code = 200

        def json(self):
            return {
                "choices": [
                    {
                        "message": {"content": "<!DOCTYPE html><html><body>cut"},
                        "finish_reason": "length",
                    }
                ],
                "usage": {"prompt_tokens": 100, "completion_tokens": 1024, "total_tokens": 1124},
            }

    def fake_post(url, headers=None, json=None, timeout=None):
        captured["url"] = url
        captured["json"] = json
        return FakeResponse()

    monkeypatch.setattr(nexus_router.httpx, "post", fake_post)
    pool = NexusRouter(tmp_path / "keys.json", env={})
    add(pool, "Groq", "groq", "gsk_live_key_1234567890")
    monkeypatch.setattr(pool, "_refresh_live_models_from_entries", lambda entries: None)

    result = pool.chat(MESSAGES, max_tokens=32768)

    assert result["provider"] == "groq"
    assert result["finish_reason"] == "length"
    assert result["reply_length"] == len(result["reply"])
    assert captured["url"].startswith("https://api.groq.com/openai/v1/")
    assert captured["json"]["max_completion_tokens"] == 32768
    assert "max_tokens" not in captured["json"]


def test_other_providers_receive_max_tokens(tmp_path, monkeypatch) -> None:
    captured: dict = {}

    class FakeResponse:
        status_code = 200

        def json(self):
            return {
                "choices": [
                    {"message": {"content": "<!DOCTYPE html><html></html>"}, "finish_reason": "stop"}
                ]
            }

    def fake_post(url, headers=None, json=None, timeout=None):
        captured["url"] = url
        captured["json"] = json
        return FakeResponse()

    monkeypatch.setattr(nexus_router.httpx, "post", fake_post)
    pool = NexusRouter(tmp_path / "keys.json", env={})
    add(pool, "OpenRouter", "openrouter", "sk-or-v1-live-key-1234567890")
    monkeypatch.setattr(pool, "_refresh_live_models_from_entries", lambda entries: None)

    result = pool.chat(MESSAGES, mode="fast", max_tokens=32768)

    assert result["provider"] == "openrouter"
    assert captured["json"]["max_tokens"] == 32768
    assert "max_completion_tokens" not in captured["json"]


def test_groq_empty_length_reply_is_reported_as_output_limit(
    tmp_path, monkeypatch, caplog
) -> None:
    class FakeResponse:
        status_code = 200

        def json(self):
            return {
                "choices": [{"message": {"content": ""}, "finish_reason": "length"}]
            }

    monkeypatch.setattr(
        nexus_router.httpx, "post", lambda *args, **kwargs: FakeResponse()
    )
    pool = NexusRouter(tmp_path / "keys.json", env={})
    add(pool, "Groq", "groq", "gsk_live_key_1234567890")
    monkeypatch.setattr(pool, "_refresh_live_models_from_entries", lambda entries: None)

    with caplog.at_level(logging.WARNING), pytest.raises(
        RouterError, match="output token limit"
    ):
        pool.chat(MESSAGES, max_tokens=32768)
    messages = " ".join(record.getMessage() for record in caplog.records)
    assert "finish_reason=length" in messages
    assert "reply_len=0" in messages
    assert "gpt-oss-120b" in messages


def test_provider_token_limit_413_retries_with_smaller_budget(
    tmp_path, monkeypatch
) -> None:
    payloads: list[dict] = []

    class TooLarge:
        status_code = 413

        def json(self):
            return {
                "error": {
                    "message": (
                        "Request too large for model openai/gpt-oss-120b on tokens per "
                        "minute (TPM): Limit 8000, Requested 35000, please reduce."
                    )
                }
            }

    class Ok:
        status_code = 200

        def json(self):
            return {
                "choices": [
                    {"message": {"content": GOOD_HTML}, "finish_reason": "stop"}
                ]
            }

    def fake_post(url, headers=None, json=None, timeout=None):
        payloads.append(dict(json))
        return TooLarge() if len(payloads) == 1 else Ok()

    monkeypatch.setattr(nexus_router.httpx, "post", fake_post)
    pool = NexusRouter(tmp_path / "keys.json", env={})
    add(pool, "Groq", "groq", "gsk_live_key_1234567890")
    monkeypatch.setattr(pool, "_refresh_live_models_from_entries", lambda entries: None)

    result = pool.chat(MESSAGES, max_tokens=32768)

    assert result["reply"] == GOOD_HTML.strip()
    assert len(payloads) == 2
    assert payloads[0]["max_completion_tokens"] == 32768
    retried = payloads[1]["max_completion_tokens"]
    assert 1024 <= retried < 8000
    assert "max_tokens" not in payloads[1]


def test_reply_budget_is_clamped_for_smaller_output_models() -> None:
    assert (
        nexus_router.clamp_reply_budget(
            "groq", "meta-llama/llama-4-scout-17b-16e-instruct", 32768
        )
        == 8192
    )
    assert (
        nexus_router.clamp_reply_budget("groq", "openai/gpt-oss-120b", 32768)
        == 32768
    )
    assert nexus_router.clamp_reply_budget("groq", "some-model", None) is None


def test_token_limit_field_follows_provider() -> None:
    assert (
        nexus_router._token_limit_field("groq", "openai/gpt-oss-120b")
        == "max_completion_tokens"
    )
    assert (
        nexus_router._token_limit_field("openrouter", "qwen/qwen3-coder:free")
        == "max_tokens"
    )


def test_provider_config_merge_keeps_catalog_flags(tmp_path, monkeypatch) -> None:
    from app.services import omniroute_catalog

    pool = NexusRouter(tmp_path / "keys.json", env={})
    assert pool._provider_config("pollinations")["no_tools"] is True
    assert omniroute_catalog.get_catalog_provider("pollinations")["no_tools"] is True

    monkeypatch.setattr(
        pool,
        "_catalog_provider",
        lambda provider: {
            "id": "groq",
            "name": "Groq Relay",
            "no_tools": True,
            "timeout_seconds": 15,
            "anonymous_key": "anon-key",
        },
    )
    config = pool._provider_config("groq")

    assert config["name"] == "Groq Relay"
    assert config["no_tools"] is True
    assert config["timeout_seconds"] == 15.0
    assert config["anonymous_key"] == "anon-key"
    assert config["base_url"].startswith("https://api.groq.com")


def test_pollinations_request_body_has_no_tools(tmp_path, monkeypatch) -> None:
    captured: dict = {}

    class FakeResponse:
        status_code = 200
        headers = {"content-type": "application/json"}

        def json(self):
            return {"choices": [{"message": {"content": "Plain answer."}}]}

    def fake_post(url, headers=None, json=None, timeout=None):
        captured.update(json or {})
        return FakeResponse()

    monkeypatch.setattr(nexus_router.httpx, "post", fake_post)
    pool = NexusRouter(tmp_path / "keys.json", env={}, keyless=True)
    tools = [
        {
            "type": "function",
            "function": {"name": "web_search", "parameters": {"type": "object"}},
        }
    ]

    result = pool.chat(MESSAGES, compress=False, tools=tools)

    assert result["provider"] == "pollinations"
    assert result["reply"] == "Plain answer."
    assert result["tool_calls"] == []
    assert "tools" not in captured
    assert "tool_choice" not in captured


def test_http_errors_are_reported_with_the_provider_message(tmp_path, monkeypatch) -> None:
    pool = NexusRouter(tmp_path / "keys.json", env={})
    add(pool, "Groq", "groq", "gsk_http_key_1234567890")

    class FakeResponse:
        status_code = 400
        headers = {"content-type": "application/json"}

        def json(self):
            return {"error": {"message": "bad parameter"}}

    monkeypatch.setattr(nexus_router.httpx, "post", lambda *args, **kwargs: FakeResponse())

    with pytest.raises(RouterError, match="bad parameter"):
        pool.chat(MESSAGES)
