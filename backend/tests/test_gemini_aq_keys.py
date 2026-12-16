"""Native Gemini routing for AQ. API keys."""

from __future__ import annotations

import json

from app.services import free_catalog, gemini_native, key_grabber, model_gateway, nexus_router
from app.services.model_gateway import ModelGateway
from app.services.nexus_router import NexusRouter

AQ_KEY = "AQ.Ab8Rtestkey0123456789abcdef"
MESSAGES = [
    {"role": "system", "content": "Be brief."},
    {"role": "user", "content": "Hello"},
]


class FakeResponse:
    def __init__(self, status_code: int = 200, body: dict | None = None) -> None:
        self.status_code = status_code
        self._body = body or {}

    def json(self):
        return self._body


def gemini_reply(text: str = "Hello from Gemini") -> dict:
    return {
        "candidates": [
            {
                "content": {"role": "model", "parts": [{"text": text}]},
                "finishReason": "STOP",
            }
        ],
        "usageMetadata": {
            "promptTokenCount": 5,
            "candidatesTokenCount": 7,
            "totalTokenCount": 12,
        },
    }


def make_pool(tmp_path) -> NexusRouter:
    return NexusRouter(tmp_path / "keys.json", env={}, keyless=False)


def test_gemini_aq_key_chat_uses_native_generate_content(tmp_path, monkeypatch) -> None:
    captured: dict = {}

    def fake_post(url, headers=None, json=None, timeout=None, params=None):
        captured.update(url=url, headers=headers, body=json, params=params)
        return FakeResponse(body=gemini_reply())

    monkeypatch.setattr(nexus_router.httpx, "post", fake_post)
    pool = make_pool(tmp_path)
    pool.add_key("Gemini AQ", "gemini", AQ_KEY)

    result = pool.chat(MESSAGES, mode="fast")

    assert result["reply"] == "Hello from Gemini"
    assert result["tokens"] == 12
    assert captured["url"].endswith(":generateContent")
    assert captured["url"].startswith(
        "https://generativelanguage.googleapis.com/v1beta/models/"
    )
    assert "/openai/" not in captured["url"]
    assert captured["headers"]["x-goog-api-key"] == AQ_KEY
    assert "Authorization" not in captured["headers"]
    assert captured["params"] is None
    assert captured["body"]["systemInstruction"]["parts"][0]["text"] == "Be brief."
    assert captured["body"]["contents"][0] == {
        "role": "user",
        "parts": [{"text": "Hello"}],
    }
    assert "messages" not in captured["body"]


def test_gemini_aq_key_send_translates_tools_and_tool_results(tmp_path, monkeypatch) -> None:
    captured: dict = {}

    def fake_post(url, headers=None, json=None, timeout=None, params=None):
        captured.update(url=url, headers=headers, body=json, params=params)
        return FakeResponse(
            body={
                "candidates": [
                    {
                        "content": {
                            "role": "model",
                            "parts": [
                                {"text": "Checking. "},
                                {
                                    "thoughtSignature": "sig-abc",
                                    "functionCall": {
                                        "name": "get_weather",
                                        "args": {"city": "Paris"},
                                    },
                                },
                            ],
                        },
                        "finishReason": "STOP",
                    }
                ],
                "usageMetadata": {
                    "promptTokenCount": 11,
                    "candidatesTokenCount": 4,
                    "totalTokenCount": 15,
                },
            }
        )

    monkeypatch.setattr(nexus_router.httpx, "post", fake_post)
    pool = make_pool(tmp_path)
    messages = [
        {"role": "system", "content": "Be brief."},
        {"role": "user", "content": "Weather in Paris?"},
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {
                        "name": "get_weather",
                        "arguments": json.dumps({"city": "Paris"}),
                    },
                }
            ],
        },
        {
            "role": "tool",
            "tool_call_id": "call_1",
            "content": json.dumps({"temp": 20}),
        },
        {"role": "user", "content": "Say it in one word."},
    ]
    tools = [
        {
            "type": "function",
            "function": {
                "name": "get_weather",
                "description": "Read the weather.",
                "parameters": {
                    "type": "object",
                    "properties": {"city": {"type": "string"}},
                    "required": ["city"],
                    "additionalProperties": False,
                },
            },
        }
    ]

    status, data, detail = pool._send(
        "gemini",
        "https://generativelanguage.googleapis.com/v1beta/openai",
        AQ_KEY,
        "gemini-2.5-flash",
        messages,
        tools=tools,
    )

    assert status == 200 and detail is None
    body = captured["body"]
    assert body["systemInstruction"]["parts"][0]["text"] == "Be brief."
    contents = body["contents"]
    assert [item["role"] for item in contents] == ["user", "model", "user", "user"]
    assert contents[1]["parts"][0]["functionCall"] == {
        "name": "get_weather",
        "args": {"city": "Paris"},
    }
    assert contents[2]["parts"][0]["functionResponse"] == {
        "name": "get_weather",
        "response": {"temp": 20},
    }
    assert contents[3]["parts"][0]["text"] == "Say it in one word."
    declaration = body["tools"][0]["functionDeclarations"][0]
    assert declaration["name"] == "get_weather"
    assert declaration["parameters"]["properties"]["city"]["type"] == "string"
    assert "additionalProperties" not in declaration["parameters"]
    assert body["toolConfig"]["functionCallingConfig"]["mode"] == "AUTO"

    assert data is not None
    message = data["choices"][0]["message"]
    assert message["content"] == "Checking."
    assert message["tool_calls"][0]["type"] == "function"
    assert message["tool_calls"][0]["function"]["name"] == "get_weather"
    assert json.loads(message["tool_calls"][0]["function"]["arguments"]) == {"city": "Paris"}
    assert data["choices"][0]["finish_reason"] == "tool_calls"
    assert data["usage"] == {
        "prompt_tokens": 11,
        "completion_tokens": 4,
        "total_tokens": 15,
    }


def test_gemini_aq_custom_openai_url_is_routed_natively(tmp_path, monkeypatch) -> None:
    captured: dict = {}

    def fake_post(url, headers=None, json=None, timeout=None, params=None):
        captured.update(url=url, headers=headers, body=json, params=params)
        return FakeResponse(body=gemini_reply("Custom native"))

    monkeypatch.setattr(nexus_router.httpx, "post", fake_post)
    pool = make_pool(tmp_path)
    created = pool.add_custom_provider(
        "Gemini custom",
        "https://generativelanguage.googleapis.com/v1beta/openai",
        AQ_KEY,
        ["gemini-2.5-flash"],
    )

    result = pool.test_custom_provider(created["id"])

    assert result["reply"] == "Custom native"
    assert captured["url"] == (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        "gemini-2.5-flash:generateContent"
    )
    assert captured["headers"]["x-goog-api-key"] == AQ_KEY
    assert "Authorization" not in captured["headers"]
    assert "messages" not in captured["body"]


def test_gemini_aq_stream_uses_native_stream_generate_content(tmp_path, monkeypatch) -> None:
    captured: dict = {}

    class FakeStream:
        status_code = 200

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def iter_lines(self):
            yield "data: " + json.dumps(
                {
                    "candidates": [
                        {"content": {"role": "model", "parts": [{"text": "Hel"}]}}
                    ]
                }
            )
            yield ""
            yield "data: " + json.dumps(
                {
                    "candidates": [
                        {"content": {"role": "model", "parts": [{"text": "lo"}]}}
                    ]
                }
            )

    def fake_stream(method, url, headers=None, json=None, timeout=None, params=None):
        captured.update(
            method=method, url=url, headers=headers, body=json, timeout=timeout
        )
        return FakeStream()

    monkeypatch.setattr(nexus_router.httpx, "stream", fake_stream)
    pool = make_pool(tmp_path)
    pool.add_key("Gemini AQ", "gemini", AQ_KEY)

    chunks = list(pool.chat(MESSAGES, mode="fast", stream=True))

    assert chunks == ["Hel", "lo"]
    assert ":streamGenerateContent?alt=sse" in captured["url"]
    assert "/openai/" not in captured["url"]
    assert captured["headers"]["x-goog-api-key"] == AQ_KEY
    assert "Authorization" not in captured["headers"]
    assert "messages" not in captured["body"]
    assert "stream" not in captured["body"]


def test_gemini_aiza_key_keeps_openai_compatible_path(tmp_path, monkeypatch) -> None:
    captured: dict = {}

    def fake_post(url, headers=None, json=None, timeout=None, params=None):
        captured.update(url=url, headers=headers, body=json, params=params)
        return FakeResponse(
            body={"choices": [{"message": {"content": "Old key works"}}]}
        )

    monkeypatch.setattr(nexus_router.httpx, "post", fake_post)
    pool = make_pool(tmp_path)

    status, data, detail = pool._send(
        "gemini",
        "https://generativelanguage.googleapis.com/v1beta/openai",
        "AIzaOldGeminiKey1234567890",
        "gemini-2.5-flash",
        MESSAGES,
    )

    assert status == 200 and detail is None
    assert data and data["choices"][0]["message"]["content"] == "Old key works"
    assert captured["url"].endswith("/v1beta/openai/chat/completions")
    assert captured["headers"]["Authorization"] == "Bearer AIzaOldGeminiKey1234567890"
    assert "x-goog-api-key" not in captured["headers"]


def test_gemini_model_discovery_uses_x_goog_api_key(monkeypatch) -> None:
    captured: dict = {}

    class DiscoveryResponse:
        status_code = 200

        def json(self):
            return {
                "models": [
                    {
                        "name": "models/gemini-2.5-flash",
                        "supportedGenerationMethods": ["generateContent"],
                    }
                ]
            }

    def fake_get(url, headers=None, params=None, timeout=None):
        captured.update(url=url, headers=headers, params=params)
        return DiscoveryResponse()

    monkeypatch.setattr(free_catalog.httpx, "get", fake_get)

    models, error = free_catalog.fetch_provider_models("gemini", AQ_KEY)

    assert error is None
    assert models == ["gemini-2.5-flash"]
    assert captured["headers"] == {"x-goog-api-key": AQ_KEY}
    assert captured["params"] is None


def test_key_grabber_accepts_and_probes_aq_gemini_keys(monkeypatch) -> None:
    captured: dict = {}

    def fake_get(url, headers=None, params=None, timeout=None):
        captured.update(url=url, headers=headers, params=params)
        return FakeResponse(status_code=200)

    monkeypatch.setattr(key_grabber.httpx, "get", fake_get)

    assert key_grabber.detect_provider(AQ_KEY) == "gemini"
    ok, reason = key_grabber.probe_key("gemini", AQ_KEY)

    assert ok is True and reason is None
    assert captured["headers"] == {"x-goog-api-key": AQ_KEY}
    assert captured["params"] is None


def test_model_gateway_aq_gemini_uses_native_endpoint(monkeypatch) -> None:
    captured: dict = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        captured.update(url=url, headers=headers, body=json, timeout=timeout)
        return FakeResponse(body=gemini_reply("Gateway Gemini"))

    monkeypatch.setattr(model_gateway.httpx, "post", fake_post)
    gateway = ModelGateway(
        base_url="https://generativelanguage.googleapis.com/v1beta/openai",
        api_key=AQ_KEY,
        model="gemini-2.5-flash",
    )

    reply = gateway.reply([{"role": "user", "content": "Hi"}])

    assert reply.source == "model"
    assert reply.text == "Gateway Gemini"
    assert captured["url"] == (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        "gemini-2.5-flash:generateContent"
    )
    assert captured["headers"]["x-goog-api-key"] == AQ_KEY
    assert "Authorization" not in captured["headers"]
    assert captured["body"]["contents"][-1] == {
        "role": "user",
        "parts": [{"text": "Hi"}],
    }
    assert "messages" not in captured["body"]


def test_model_gateway_aq_gemini_translates_tool_turns(monkeypatch) -> None:
    captured: dict = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        captured.update(url=url, headers=headers, body=json)
        return FakeResponse(
            body={
                "candidates": [
                    {
                        "content": {
                            "role": "model",
                            "parts": [
                                {
                                    "thoughtSignature": "sig-abc",
                                    "functionCall": {
                                        "name": "get_weather",
                                        "args": {"city": "Paris"},
                                    },
                                }
                            ],
                        },
                        "finishReason": "STOP",
                    }
                ]
            }
        )

    monkeypatch.setattr(model_gateway.httpx, "post", fake_post)
    gateway = ModelGateway(
        base_url="https://generativelanguage.googleapis.com/v1beta/openai",
        api_key=AQ_KEY,
        model="gemini-2.5-flash",
    )
    tools = [
        {
            "type": "function",
            "function": {
                "name": "get_weather",
                "parameters": {"type": "object", "properties": {}},
            },
        }
    ]

    text, calls, pool_error, routing, usage = gateway._tool_turn(
        [{"role": "user", "content": "Weather?"}],
        tools=tools,
    )

    assert text == ""
    assert pool_error is None
    assert calls and calls[0]["function"]["name"] == "get_weather"
    assert calls[0]["thoughtSignature"] == "sig-abc"
    assert captured["body"]["tools"][0]["functionDeclarations"][0]["name"] == "get_weather"
    assert routing and routing["provider"] == "gateway"
    assert usage and usage["provider"] == "gateway"


def test_gemini_tool_history_preserves_and_backfills_thought_signatures() -> None:
    call = {
        "id": "call_1",
        "type": "function",
        "function": {"name": "get_weather", "arguments": "{}"},
    }
    signed_call = dict(call, thoughtSignature="sig-abc")

    signed = gemini_native.openai_to_gemini_request(
        "gemini-2.5-flash",
        [{"role": "assistant", "content": None, "tool_calls": [signed_call]}],
    )
    assert signed["contents"][0]["parts"][0]["thoughtSignature"] == "sig-abc"

    unsigned_25 = gemini_native.openai_to_gemini_request(
        "gemini-2.5-flash",
        [{"role": "assistant", "content": None, "tool_calls": [call]}],
    )
    assert "thoughtSignature" not in unsigned_25["contents"][0]["parts"][0]

    unsigned_3 = gemini_native.openai_to_gemini_request(
        "gemini-3-flash-preview",
        [{"role": "assistant", "content": None, "tool_calls": [call]}],
    )
    assert (
        unsigned_3["contents"][0]["parts"][0]["thoughtSignature"]
        == "skip_thought_signature_validator"
    )


def test_native_gemini_helper_detects_supported_cases() -> None:
    assert gemini_native.should_use_native_gemini("gemini", "", AQ_KEY) is True
    assert (
        gemini_native.should_use_native_gemini(
            "custom_x", "https://generativelanguage.googleapis.com/v1beta/openai", AQ_KEY
        )
        is True
    )
    assert (
        gemini_native.should_use_native_gemini(
            "gemini", "https://example.test/v1", "AIzaOldKey1234567890"
        )
        is False
    )
    assert (
        gemini_native.build_url(
            "https://generativelanguage.googleapis.com/v1beta/openai",
            "gemini-2.5-flash",
            stream=True,
        )
        == "https://generativelanguage.googleapis.com/v1beta/models/"
        "gemini-2.5-flash:streamGenerateContent?alt=sse"
    )
