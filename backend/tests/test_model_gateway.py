import pytest

from app.services.model_gateway import (
    ModelGateway,
    ProviderBusyError,
    ProviderError,
    is_placeholder_key,
)


class FakeResponse:
    def __init__(self, status_code: int = 200, body: dict | None = None) -> None:
        self.status_code = status_code
        self._body = body or {}

    def json(self):
        return self._body


def test_pool_reply_carries_builder_max_tokens_and_finish_reason() -> None:
    class RecordingPool:
        def __init__(self) -> None:
            self.kwargs = {}

        def has_keys(self):
            return True

        def chat(self, messages, compress=True, **kwargs):
            self.kwargs = {"compress": compress, **kwargs}
            return {
                "reply": "<html>partial",
                "provider": "groq",
                "provider_name": "Groq",
                "model": "openai/gpt-oss-120b",
                "finish_reason": "length",
            }

    pool = RecordingPool()
    gateway = ModelGateway(
        base_url="",
        api_key="",
        model="",
        key_router=pool,  # type: ignore[arg-type]
    )
    reply = gateway.reply(
        [{"role": "user", "content": "Build a site"}], max_tokens=32768
    )

    assert pool.kwargs["max_tokens"] == 32768
    assert pool.kwargs["compress"] is False
    assert reply.finish_reason == "length"


def test_pool_reply_passes_the_requested_model() -> None:
    class RecordingPool:
        def __init__(self) -> None:
            self.kwargs = {}

        def has_keys(self):
            return True

        def chat(self, messages, compress=True, **kwargs):
            self.kwargs = {"compress": compress, **kwargs}
            return {
                "reply": "<html>ok</html>",
                "provider": "freellmapi",
                "provider_name": "FreeLLMAPI",
                "model": "gpt-6.2-astra",
            }

    pool = RecordingPool()
    gateway = ModelGateway(
        base_url="",
        api_key="",
        model="",
        key_router=pool,  # type: ignore[arg-type]
    )
    reply = gateway.reply(
        [{"role": "user", "content": "Build a site"}],
        requested_model="gpt-6.2-astra",
    )

    assert pool.kwargs["requested_model"] == "gpt-6.2-astra"
    assert reply.routing is not None
    assert reply.routing["model"] == "gpt-6.2-astra"


def test_gateway_sends_gpt_oss_token_budget_as_max_completion_tokens(monkeypatch) -> None:
    captured: dict = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        captured.update(json=json)
        return FakeResponse(
            body={
                "choices": [
                    {"message": {"content": "<html>partial"}, "finish_reason": "length"}
                ]
            }
        )

    monkeypatch.setattr("app.services.model_gateway.httpx.post", fake_post)
    gateway = ModelGateway(
        base_url="https://api.example.test/v1",
        api_key="real-key",
        model="openai/gpt-oss-120b",
    )
    reply = gateway.reply(
        [{"role": "user", "content": "Build a site"}], max_tokens=32768
    )

    assert captured["json"]["max_completion_tokens"] == 32768
    assert "max_tokens" not in captured["json"]
    assert reply.finish_reason == "length"


def test_placeholder_keys_are_detected() -> None:
    assert is_placeholder_key("")
    assert is_placeholder_key("  ")
    assert is_placeholder_key("replace-me")
    assert is_placeholder_key("SK-PLACEHOLDER")
    assert not is_placeholder_key("gsk_live_example_key")


def test_gateway_sends_an_openai_compatible_request(monkeypatch) -> None:
    captured: dict = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        captured.update(url=url, headers=headers, json=json, timeout=timeout)
        return FakeResponse(body={"choices": [{"message": {"content": "  Hello there.  "}}]})

    monkeypatch.setattr("app.services.model_gateway.httpx.post", fake_post)

    gateway = ModelGateway(
        base_url="https://api.example.test/v1/",
        api_key="real-key",
        model="test-model",
        timeout_seconds=12,
    )
    reply = gateway.reply([{"role": "user", "content": "Hi"}])

    assert reply.source == "model"
    assert reply.text == "Hello there."
    assert captured["url"] == "https://api.example.test/v1/chat/completions"
    assert captured["headers"]["Authorization"] == "Bearer real-key"
    assert captured["json"]["model"] == "test-model"
    assert captured["json"]["messages"][0]["role"] == "system"
    assert captured["json"]["messages"][-1] == {"role": "user", "content": "Hi"}
    assert captured["timeout"] == 12


def test_gateway_sends_an_image_as_a_content_block(monkeypatch) -> None:
    captured: dict = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        captured["json"] = json
        return FakeResponse(body={"choices": [{"message": {"content": "A screenshot."}}]})

    monkeypatch.setattr("app.services.model_gateway.httpx.post", fake_post)

    gateway = ModelGateway(
        base_url="https://api.example.test/v1",
        api_key="real-key",
        model="vision-model",
    )
    reply = gateway.reply(
        [{"role": "user", "content": "What is this?"}],
        image="data:image/png;base64,abc123",
    )

    assert reply.text == "A screenshot."
    last = captured["json"]["messages"][-1]
    assert last["content"][0] == {"type": "text", "text": "What is this?"}
    assert last["content"][1]["type"] == "image_url"
    assert last["content"][1]["image_url"]["url"].startswith("data:image/png")


def test_gateway_raises_a_clear_error_on_auth_failure(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.services.model_gateway.httpx.post",
        lambda *args, **kwargs: FakeResponse(
            status_code=401, body={"error": {"message": "Invalid API key"}}
        ),
    )

    gateway = ModelGateway(
        base_url="https://api.example.test/v1",
        api_key="real-key",
        model="test-model",
    )

    with pytest.raises(ProviderError) as excinfo:
        gateway.reply([{"role": "user", "content": "Hi"}])

    assert "401" in str(excinfo.value)
    assert "Invalid API key" in str(excinfo.value)


def test_omniroute_configuration_counts_as_configured(monkeypatch) -> None:
    called: dict = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        called["url"] = url
        return FakeResponse(body={"choices": [{"message": {"content": "Routed via OmniRoute."}}]})

    monkeypatch.setattr("app.services.model_gateway.httpx.post", fake_post)

    gateway = ModelGateway(
        base_url="http://127.0.0.1:20128/v1",
        api_key="sk_omniroute",
        model="auto",
    )
    reply = gateway.reply([{"role": "user", "content": "Hi"}])

    assert gateway.configured
    assert reply.source == "model"
    assert called["url"] == "http://127.0.0.1:20128/v1/chat/completions"


def test_gateway_answers_when_every_pool_key_is_cooling(monkeypatch) -> None:
    from app.services.nexus_router import RouterError

    class CoolingPool:
        def has_keys(self):
            return True

        def chat(self, messages, compress=True):
            raise RouterError("Every key is cooling down after a rate limit.")

    called: dict = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        called["url"] = url
        return FakeResponse(body={"choices": [{"message": {"content": "Gateway reply."}}]})

    monkeypatch.setattr("app.services.model_gateway.httpx.post", fake_post)

    gateway = ModelGateway(
        base_url="https://api.example.test/v1",
        api_key="real-key",
        model="test-model",
        key_router=CoolingPool(),  # type: ignore[arg-type]
    )
    reply = gateway.reply([{"role": "user", "content": "Hi"}])

    assert reply.source == "model"
    assert reply.text == "Gateway reply."
    assert called["url"] == "https://api.example.test/v1/chat/completions"


def test_gateway_does_not_hide_a_keyless_cooldown(monkeypatch) -> None:
    from app.services.nexus_router import RouterCooldownError

    class BusyPool:
        def has_keys(self):
            return True

        def chat(self, messages, compress=True):
            raise RouterCooldownError("Keyless limit reached.", 31)

    def explode(*args, **kwargs):
        raise AssertionError("a cooling keyless tier must not call the gateway")

    monkeypatch.setattr("app.services.model_gateway.httpx.post", explode)

    gateway = ModelGateway(
        base_url="https://api.example.test/v1",
        api_key="real-key",
        model="test-model",
        key_router=BusyPool(),  # type: ignore[arg-type]
    )

    with pytest.raises(ProviderBusyError) as excinfo:
        gateway.reply([{"role": "user", "content": "Hi"}])

    assert str(excinfo.value) == "Keyless limit reached."
    assert excinfo.value.retry_after == 31


def test_gateway_reports_the_pool_when_both_paths_fail(monkeypatch) -> None:
    from app.services.nexus_router import RouterError

    class VisionlessPool:
        def has_keys(self):
            return True

        def vision_chat(self, messages):
            raise RouterError("No key in the pool can handle vision requests.")

    monkeypatch.setattr(
        "app.services.model_gateway.httpx.post",
        lambda *args, **kwargs: FakeResponse(status_code=401, body={"error": {"message": "bad key"}}),
    )

    gateway = ModelGateway(
        base_url="https://api.example.test/v1",
        api_key="real-key",
        model="test-model",
        key_router=VisionlessPool(),  # type: ignore[arg-type]
    )

    with pytest.raises(ProviderError) as excinfo:
        gateway.reply(
            [{"role": "user", "content": "What is this?"}],
            image="data:image/png;base64,abc",
        )

    message = str(excinfo.value)
    assert "401" in message
    assert "key pool could not answer" in message
    assert "vision" in message


def test_gateway_without_a_key_stays_in_mock_mode(monkeypatch) -> None:
    def explode(*args, **kwargs):
        raise AssertionError("mock mode must not call the network")

    monkeypatch.setattr("app.services.model_gateway.httpx.post", explode)

    gateway = ModelGateway(
        base_url="https://api.example.test/v1",
        api_key="replace-me",
        model="test-model",
    )
    reply = gateway.reply([{"role": "user", "content": "Hello"}])

    assert reply.source == "mock"
    assert "placeholder reply" in reply.text.lower()
