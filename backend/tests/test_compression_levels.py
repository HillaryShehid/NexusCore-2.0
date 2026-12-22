from app.services import token_compressor
from app.services.model_gateway import ModelGateway


def big_context(last: str) -> list[dict[str, str]]:
    block = "The team shared the layout notes and the design plan for the new site. " * 80
    return [
        {"role": "user", "content": block},
        {"role": "assistant", "content": "Noted."},
        {"role": "user", "content": last},
    ]


def test_empty_input_gets_no_compression() -> None:
    assert token_compressor.pick_compression_level([]) == "none"
    assert token_compressor.pick_compression_level("") == "none"
    assert token_compressor.pick_compression_level([{"role": "user", "content": "   "}]) == "none"


def test_greetings_and_tiny_messages_get_no_compression() -> None:
    for text in ("Hello", "hi there", "Thanks!", "ok"):
        assert token_compressor.pick_compression_level(
            [{"role": "user", "content": text}]
        ) == "none"


def test_normal_question_gets_light_compression() -> None:
    messages = [{"role": "user", "content": "What is the capital of France?"}]
    assert token_compressor.pick_compression_level(messages) == "light"


def test_code_request_is_capped_below_very_high() -> None:
    messages = big_context("Write a Python function that reverses a list.")
    level = token_compressor.pick_compression_level(messages, task="coding")
    assert level == "normal"
    assert level != "very_high"


def test_exact_numbers_quotes_and_addresses_are_capped() -> None:
    messages = big_context(
        "Keep the exact invoice total 1234.56 and the address 42 Main Street word for word."
    )
    level = token_compressor.pick_compression_level(messages, task="website")
    assert level == "normal"
    assert level != "very_high"

    quoted = big_context('Use the exact phrase "ship it today" in the page.')
    assert token_compressor.pick_compression_level(quoted, task="website") == "normal"


def test_build_run_with_workers_and_big_context_gets_very_high() -> None:
    messages = big_context(
        "Several workers are building a 3D website and need to finish this pipeline run."
    )
    level = token_compressor.pick_compression_level(messages, task="website")
    assert level == "very_high"


def test_workers_parameter_counts_as_multi_worker() -> None:
    messages = big_context("Finish the website build for the pipeline.")
    assert (
        token_compressor.pick_compression_level(messages, task="website", workers=3)
        == "very_high"
    )


def test_levels_map_to_existing_router_settings_only() -> None:
    assert token_compressor.level_to_mode("none") is None
    assert token_compressor.level_to_mode("light") == token_compressor.MODE_LIGHT
    assert token_compressor.level_to_mode("normal") == token_compressor.MODE_STRONG
    assert token_compressor.level_to_mode("high") == token_compressor.MODE_STRONG
    assert token_compressor.level_to_mode("very_high") == token_compressor.MODE_STRONG


def test_none_level_leaves_the_conversation_whole() -> None:
    messages = [
        {"role": "user", "content": "Please note that this is basically a long repeated note. " * 10},
        {"role": "user", "content": "Hello"},
    ]
    original = [dict(message) for message in messages]
    compressed, stats = token_compressor.compress_conversation(messages, level="none")
    assert compressed == original
    assert stats["level"] == "none"
    assert stats["mode"] == "none"
    assert stats["applied"] is False
    assert stats["saved_tokens"] == 0


def test_gateway_reports_no_compression_level_for_hello() -> None:
    class Pool:
        def has_keys(self) -> bool:
            return True

        def chat(self, messages, compress=True):
            return {
                "reply": "Hi there.",
                "provider": "groq",
                "provider_name": "Groq",
                "model": "llama-3.1-8b-instant",
                "tokens_in": 10,
                "tokens_out": 3,
                "tokens": 13,
            }

    gateway = ModelGateway(
        base_url="",
        api_key="",
        model="",
        key_router=Pool(),
        system_prompt="Exact system voice.",
        compress=True,
    )
    reply = gateway.reply([{"role": "user", "content": "Hello"}])
    assert reply.compression is not None
    assert reply.compression["level"] == "none"
    assert reply.compression["applied"] is False
    assert reply.compression["saved_tokens"] == 0
