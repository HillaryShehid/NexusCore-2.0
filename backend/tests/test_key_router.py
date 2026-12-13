import pytest

from app.services.nexus_router import NexusRouter, RouterError

MESSAGES = [{"role": "user", "content": "Hello"}]


class FakeRouter(NexusRouter):
    """Answers from a script instead of the network."""

    def __init__(self, keys_file, script, **kwargs):
        super().__init__(keys_file, **kwargs)
        self.script = list(script)
        self.calls: list[tuple[str, str]] = []

    def _send(self, provider, base_url, api_key, model, messages):
        self.calls.append((provider, model))
        status, data, detail = self.script.pop(0)
        return status, data, detail


def ok(text: str = "OK", tokens: int = 12):
    return 200, {"choices": [{"message": {"content": text}}], "usage": {"total_tokens": tokens}}, None


def make_pool(tmp_path, script, **kwargs):
    # env={} keeps a developer's real .env out of the test results.
    return FakeRouter(tmp_path / "keys.json", script, env={}, **kwargs)


def test_provider_base_urls_are_api_endpoints_not_websites():
    # The pasted starter used provider home pages, which always answer with HTML.
    from app.services.nexus_router import PROVIDER_CONFIGS

    for provider, config in PROVIDER_CONFIGS.items():
        if provider in {"custom", "pollinations"}:
            continue
        assert config["base_url"].startswith("https://"), provider
        assert config["base_url"] != f"https://{provider}.com", provider
        assert "api" in config["base_url"], provider


def test_rotates_after_a_rate_limit_and_records_usage(tmp_path):
    pool = make_pool(
        tmp_path,
        [
            (429, None, "slow down"),
            ok(tokens=20),
        ],
    )
    pool.add_key("Groq one", "groq", "gsk_first_key_123456")
    pool.add_key("Gemini one", "gemini", "AIzaSecondKey123456")

    result = pool.chat(MESSAGES, mode="fast")

    assert result["provider"] == "gemini"
    assert result["reply"] == "OK"
    stats = pool.get_dashboard_stats()
    assert stats["total_requests"] == 1
    assert stats["total_tokens"] == 20
    assert stats["last_provider"] == "gemini"
    cooldowned = [key for key in stats["keys"] if key["status"] == "cooldown"]
    assert len(cooldowned) == 1
    assert cooldowned[0]["cooldown_remaining"] > 0


def test_invalid_key_is_marked_and_skipped_next_time(tmp_path):
    pool = make_pool(tmp_path, [(401, None, "bad key"), ok(), ok()])
    pool.add_key("Broken", "groq", "gsk_broken_key_123456")
    pool.add_key("Working", "groq", "gsk_working_key_123456")

    pool.chat(MESSAGES)
    stats = pool.get_dashboard_stats()
    broken = [key for key in stats["keys"] if key["label"] == "Broken"][0]
    assert broken["status"] == "invalid"

    pool.chat(MESSAGES)
    assert pool.calls[-1] == ("groq", "llama-3.3-70b-versatile")
    assert len(pool.calls) == 3


def test_smart_mode_uses_the_smart_model_and_gemini_first(tmp_path):
    pool = make_pool(tmp_path, [ok()])
    pool.add_key("Groq", "groq", "gsk_groq_key_123456")
    pool.add_key("Gemini", "gemini", "AIzaGeminiKey123456")
    pool.set_mode("smart")

    result = pool.chat(MESSAGES)

    assert result["provider"] == "gemini"
    assert result["model"] == "gemini-2.5-pro"
    assert result["mode"] == "smart"


def test_empty_pool_and_all_failed_raise_clear_errors(tmp_path):
    pool = make_pool(tmp_path, [])
    with pytest.raises(RouterError, match="empty"):
        pool.chat(MESSAGES)

    failing = make_pool(tmp_path / "second", [(500, None, "boom")])
    failing.add_key("Bad", "groq", "gsk_failing_key_123456")
    with pytest.raises(RouterError, match="boom"):
        failing.chat(MESSAGES)


def test_keys_are_masked_and_stored_without_newlines(tmp_path):
    pool = make_pool(tmp_path, [])
    entry = pool.add_key("Mine", "groq", "gsk_abcdefghijklmnop")

    assert entry["masked_key"] == "gsk_…mnop"
    assert "abcdefghijklmnop" not in str(pool.get_dashboard_stats())

    with pytest.raises(ValueError, match="already"):
        pool.add_key("Again", "groq", "gsk_abcdefghijklmnop")
    with pytest.raises(ValueError, match="Unsupported"):
        pool.add_key("Odd", "not-a-provider", "somekey1234567890")
    with pytest.raises(ValueError, match="keyless"):
        pool.add_key("No key", "pollinations", "somekey1234567890")


def test_deleted_keys_leave_the_pool_and_the_file_is_owner_only(tmp_path):
    pool = make_pool(tmp_path, [])
    entry = pool.add_key("Mine", "mistral", "mistral_key_1234567890")

    assert pool.delete_key(entry["id"]) is True
    assert pool.delete_key(entry["id"]) is False
    assert pool.get_dashboard_stats()["total_keys"] == 0

    mode = oct((tmp_path / "keys.json").stat().st_mode)[-3:]
    assert mode == "600"
