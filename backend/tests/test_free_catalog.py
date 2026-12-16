"""Tests for live free-model discovery and the keyless fallback tier."""

from __future__ import annotations

import json

import pytest

from app.services import free_catalog
from app.services.free_catalog import is_free_pricing, sync_catalog
from app.services.nexus_router import NexusRouter, RouterError


class FakeResponse:
    def __init__(self, body: dict, status_code: int = 200) -> None:
        self._body = body
        self.status_code = status_code

    def json(self):
        return self._body


def test_free_pricing_requires_both_sides_to_be_zero() -> None:
    assert is_free_pricing({"prompt": "0", "completion": "0"})
    assert is_free_pricing({"prompt": "0.0", "completion": "0"})
    assert not is_free_pricing({"prompt": "0", "completion": "0.000001"})
    assert not is_free_pricing({"prompt": "1", "completion": "1"})
    assert not is_free_pricing(None)


def test_openrouter_free_models_are_filtered_and_saved(tmp_path, monkeypatch) -> None:
    def fake_get(url, headers=None, params=None, timeout=None):
        assert url == free_catalog.OPENROUTER_MODELS_URL
        return FakeResponse(
            {
                "data": [
                    {
                        "id": "free/vision",
                        "name": "Free Vision",
                        "context_length": 128000,
                        "pricing": {"prompt": "0", "completion": "0"},
                        "architecture": {"input_modalities": ["text", "image"]},
                    },
                    {
                        "id": "paid/model",
                        "name": "Paid",
                        "pricing": {"prompt": "0.000001", "completion": "0.000001"},
                        "architecture": {"input_modalities": ["text"]},
                    },
                ]
            }
        )

    monkeypatch.setattr(free_catalog.httpx, "get", fake_get)

    path = tmp_path / "free_catalog.json"
    catalog = sync_catalog(path, {})

    saved = json.loads(path.read_text())
    assert [model["id"] for model in saved["openrouter_free"]] == ["free/vision"]
    assert saved["openrouter_free"][0]["vision"] is True
    assert catalog["openrouter_free_count"] == 1
    assert {entry["id"] for entry in saved["keyless"]} >= {"pollinations-text"}
    assert saved["providers"]["groq"]["source"] == "default"
    assert saved["providers"]["groq"]["models"]
    # The OpenRouter free list is also a provider list, so routing can use it.
    assert saved["providers"]["openrouter"]["models"] == ["free/vision"]
    assert saved["providers"]["openrouter"]["source"] == "live"
    assert saved["providers"]["openrouter"]["vision_models"] == ["free/vision"]
    assert saved["providers"]["groq"]["vision_models"]


def test_vision_models_prefer_vision_tuned_ids_and_drop_the_router_alias(
    tmp_path, monkeypatch
) -> None:
    def fake_get(url, headers=None, params=None, timeout=None):
        def entry(model_id, image=True):
            return {
                "id": model_id,
                "pricing": {"prompt": "0", "completion": "0"},
                "architecture": {
                    "input_modalities": ["text", "image" if image else "text"]
                },
            }

        return FakeResponse(
            {
                "data": [
                    entry("zeta/general-ultra"),
                    entry("openrouter/free"),
                    entry("alpha/nemotron-vl"),
                ]
            }
        )

    monkeypatch.setattr(free_catalog.httpx, "get", fake_get)

    catalog = sync_catalog(tmp_path / "free_catalog.json", {})

    assert "openrouter/free" not in catalog["providers"]["openrouter"]["models"]
    vision = catalog["providers"]["openrouter"]["vision_models"]
    assert vision[0] == "alpha/nemotron-vl"
    assert "zeta/general-ultra" in vision


def test_live_sync_replaces_stale_vision_models(tmp_path, monkeypatch) -> None:
    path = tmp_path / "free_catalog.json"
    path.write_text(
        json.dumps(
            {
                "providers": {
                    "gemini": {
                        "models": ["gemini-2.5-flash"],
                        "vision_models": ["gemini-old-vision"],
                        "source": "live",
                    }
                }
            }
        )
    )

    def fake_get(url, headers=None, params=None, timeout=None):
        if url == free_catalog.OPENROUTER_MODELS_URL:
            return FakeResponse({"data": []})
        return FakeResponse(
            {
                "models": [
                    {
                        "name": "models/gemini-2.5-flash",
                        "supportedGenerationMethods": ["generateContent"],
                    }
                ]
            }
        )

    monkeypatch.setattr(free_catalog.httpx, "get", fake_get)

    catalog = sync_catalog(path, {"gemini": "AIzaReplacementKey1234567890123456"})

    vision = catalog["providers"]["gemini"]["vision_models"]
    assert "gemini-old-vision" not in vision
    assert vision == ["gemini-2.5-flash"]


def test_a_keyed_provider_gets_its_live_free_list(tmp_path, monkeypatch) -> None:
    def fake_get(url, headers=None, params=None, timeout=None):
        if url == free_catalog.OPENROUTER_MODELS_URL:
            return FakeResponse({"data": []})
        if "generativelanguage" in url:
            assert params is None
            assert headers["x-goog-api-key"] == "AIzaLiveKey1234567890123456789012345"
            assert "Authorization" not in headers
            return FakeResponse(
                {
                    "models": [
                        {
                            "name": "models/gemini-2.5-flash",
                            "supportedGenerationMethods": ["generateContent"],
                        },
                        {
                            "name": "models/text-embedding-004",
                            "supportedGenerationMethods": ["embedContent"],
                        },
                    ]
                }
            )
        return FakeResponse({"data": [{"id": "llama-3.3-70b-versatile"}]})

    monkeypatch.setattr(free_catalog.httpx, "get", fake_get)

    catalog = sync_catalog(
        tmp_path / "free_catalog.json",
        {"gemini": "AIzaLiveKey1234567890123456789012345", "groq": "gsk_live_key_123456789"},
    )

    assert catalog["providers"]["gemini"]["source"] == "live"
    assert catalog["providers"]["gemini"]["models"] == ["gemini-2.5-flash"]
    assert catalog["providers"]["groq"]["models"] == ["llama-3.3-70b-versatile"]


def test_a_network_error_is_recorded_and_keeps_the_last_catalog(
    tmp_path, monkeypatch
) -> None:
    path = tmp_path / "free_catalog.json"
    path.write_text(
        json.dumps(
            {
                "openrouter_free": [{"id": "kept/model"}],
                "openrouter_free_count": 1,
                "providers": {"groq": {"models": ["kept"], "source": "live"}},
            }
        )
    )

    def offline(url, headers=None, params=None, timeout=None):
        raise free_catalog.httpx.ConnectError("offline")

    monkeypatch.setattr(free_catalog.httpx, "get", offline)

    catalog = sync_catalog(path, {})

    assert catalog["errors"]
    assert catalog["openrouter_free"][0]["id"] == "kept/model"
    assert catalog["providers"]["groq"]["models"] == ["kept"]


def test_keyless_tier_answers_before_any_key_exists(tmp_path) -> None:
    class FakeRouter(NexusRouter):
        def __init__(self, path):
            super().__init__(path, env={}, keyless=True)
            self.calls = []

        def _send(self, provider, base_url, api_key, model, messages):
            self.calls.append({"provider": provider, "key": api_key})
            return 200, {"choices": [{"message": {"content": "Keyless reply."}}]}, None

    pool = FakeRouter(tmp_path / "keys.json")

    assert pool.has_keys() is True
    result = pool.chat([{"role": "user", "content": "Hello"}])

    assert result["provider"] == "pollinations"
    assert result["reply"] == "Keyless reply."
    assert pool.calls[0]["key"] == ""
    stats = pool.get_dashboard_stats()
    assert stats["keyless"][0]["provider"] == "pollinations"


def test_openrouter_free_models_drive_routing(tmp_path) -> None:
    catalog_path = tmp_path / "free_catalog.json"
    catalog_path.write_text(
        json.dumps(
            {
                "providers": {
                    "openrouter": {
                        "models": [
                            "meta-llama/llama-3.3-70b-instruct:free",
                            "google/gemma-4-31b-it:free",
                        ],
                        "source": "live",
                    }
                }
            }
        )
    )

    class FakeRouter(NexusRouter):
        def __init__(self, path):
            super().__init__(path, env={})
            self.calls = []

        def _send(self, provider, base_url, api_key, model, messages):
            self.calls.append(model)
            if model == "meta-llama/llama-3.3-70b-instruct:free":
                return 400, None, "not available"
            return 200, {"choices": [{"message": {"content": "Free model."}}]}, None

    pool = FakeRouter(tmp_path / "keys.json")
    pool.add_key("OpenRouter", "openrouter", "sk-or-v1-" + "a" * 40)

    result = pool.chat([{"role": "user", "content": "Hello"}], mode="fast")

    assert result["model"] == "google/gemma-4-31b-it:free"
    assert pool.calls == [
        "meta-llama/llama-3.3-70b-instruct:free",
        "google/gemma-4-31b-it:free",
    ]


def test_one_openrouter_key_unlocks_catalog_vision_models(tmp_path) -> None:
    catalog_path = tmp_path / "free_catalog.json"
    catalog_path.write_text(
        json.dumps(
            {
                "providers": {
                    "openrouter": {
                        "models": ["free/vision-a", "free/vision-b"],
                        "vision_models": ["free/vision-a", "free/vision-b"],
                        "source": "live",
                    }
                }
            }
        )
    )

    class FakeRouter(NexusRouter):
        def __init__(self, path):
            super().__init__(path, env={})
            self.calls = []

        def _send(self, provider, base_url, api_key, model, messages):
            self.calls.append(model)
            if model == "free/vision-a":
                return 400, None, "model unavailable"
            return 200, {"choices": [{"message": {"content": "I see a shop."}}]}, None

    pool = FakeRouter(tmp_path / "keys.json")
    pool.add_key("OpenRouter", "openrouter", "sk-or-v1-" + "b" * 40)

    result = pool.vision("What is this?", ["https://example.test/shop.png"])

    assert result["reply"] == "I see a shop."
    assert result["model"] == "free/vision-b"
    assert pool.calls[:2] == ["free/vision-a", "free/vision-b"]


def test_a_provider_without_a_hard_coded_vision_model_uses_the_catalog(
    tmp_path,
) -> None:
    catalog_path = tmp_path / "free_catalog.json"
    catalog_path.write_text(
        json.dumps(
            {
                "providers": {
                    "cerebras": {
                        "models": ["llava-free"],
                        "vision_models": ["llava-free"],
                        "source": "live",
                    }
                }
            }
        )
    )

    class FakeRouter(NexusRouter):
        def __init__(self, path):
            super().__init__(path, env={})
            self.calls = []

        def _send(self, provider, base_url, api_key, model, messages):
            self.calls.append(model)
            return 200, {"choices": [{"message": {"content": "Seen."}}]}, None

    pool = FakeRouter(tmp_path / "keys.json")
    pool.add_key("Cerebras", "cerebras", "csk_catalog_vision_key_123")

    result = pool.vision("Look", ["https://example.test/a.png"])

    assert result["model"] == "llava-free"
    assert result["reply"] == "Seen."


def test_an_unreachable_provider_falls_back_to_the_keyless_tier(tmp_path) -> None:
    class FakeRouter(NexusRouter):
        def __init__(self, path):
            super().__init__(path, env={}, keyless=True)
            self.calls = []

        def _send(self, provider, base_url, api_key, model, messages):
            self.calls.append(provider)
            if provider == "custom":
                return 0, None, "Could not reach the provider: ConnectError."
            return 200, {"choices": [{"message": {"content": "Still here."}}]}, None

    pool = FakeRouter(tmp_path / "keys.json")
    pool.add_key(
        "Unreachable",
        "custom",
        "self-test-unreachable-key-123",
        base_url="http://127.0.0.1:9/v1",
        model="ghost-model",
    )

    result = pool.chat([{"role": "user", "content": "Hello"}], compress=False)

    assert result["provider"] == "pollinations"
    assert result["reply"] == "Still here."
    assert pool.calls == ["custom", "pollinations"]
    key = pool.list_keys()[0]
    assert key["status"] == "cooldown"
    assert "ConnectError" in (key["last_error"] or "")


def test_catalog_models_are_tried_when_the_primary_fails(tmp_path) -> None:
    catalog_path = tmp_path / "free_catalog.json"
    catalog_path.write_text(
        json.dumps(
            {
                "providers": {
                    "groq": {
                        "models": ["llama-3.3-70b-versatile", "llama-3.1-8b-instant"],
                        "source": "live",
                    }
                }
            }
        )
    )

    class FakeRouter(NexusRouter):
        def __init__(self, path):
            super().__init__(path, env={})
            self.calls = []

        def _send(self, provider, base_url, api_key, model, messages):
            self.calls.append(model)
            if model == "llama-3.3-70b-versatile":
                return 400, None, "model unavailable"
            return 200, {"choices": [{"message": {"content": "Fallback model."}}]}, None

    pool = FakeRouter(tmp_path / "keys.json")
    pool.add_key("Groq", "groq", "gsk_catalog_key_123456789")

    result = pool.chat([{"role": "user", "content": "Hello"}], compress=False, mode="fast")

    assert result["model"] == "llama-3.1-8b-instant"
    assert pool.calls[:2] == ["llama-3.3-70b-versatile", "llama-3.1-8b-instant"]


def test_live_free_list_replaces_the_curated_list(tmp_path) -> None:
    catalog_path = tmp_path / "free_catalog.json"
    catalog_path.write_text(
        json.dumps(
            {
                "providers": {
                    "openrouter": {
                        "models": ["fresh/one:free", "fresh/two:free"],
                        "source": "live",
                    }
                }
            }
        )
    )

    class FakeRouter(NexusRouter):
        def __init__(self, path):
            super().__init__(path, env={})
            self.calls = []

        def _send(self, provider, base_url, api_key, model, messages):
            self.calls.append(model)
            return 200, {"choices": [{"message": {"content": "Fresh."}}]}, None

    pool = FakeRouter(tmp_path / "keys.json")
    pool.add_key("OpenRouter", "openrouter", "sk-or-v1-" + "l" * 40)

    for mode in (None, "fast", "smart"):
        result = pool.chat([{"role": "user", "content": "Hello"}], compress=False, mode=mode)
        assert result["model"] == "fresh/one:free"

    assert pool.calls == ["fresh/one:free"] * 3
    assert "meta-llama/llama-3.3-70b-instruct:free" not in pool.calls
    assert "qwen/qwen3-coder:free" not in pool.calls


def test_stale_saved_live_list_is_refreshed_on_demand(tmp_path, monkeypatch) -> None:
    catalog_path = tmp_path / "free_catalog.json"
    catalog_path.write_text(
        json.dumps(
            {
                "synced_at": "2020-01-01T00:00:00+00:00",
                "providers": {
                    "openrouter": {
                        "models": ["stale/old:free"],
                        "source": "live",
                    }
                },
            }
        )
    )
    fetch_calls: list[float] = []

    def fake_fetch(timeout=20.0):
        fetch_calls.append(timeout)
        return (
            [
                {
                    "id": "fresh/new:free",
                    "name": "Fresh New",
                    "context_length": 1000,
                    "vision": False,
                    "audio": False,
                }
            ],
            None,
        )

    monkeypatch.setattr(free_catalog, "fetch_openrouter_free", fake_fetch)

    class FakeRouter(NexusRouter):
        def __init__(self, path):
            super().__init__(path, env={})
            self.calls = []

        def _send(self, provider, base_url, api_key, model, messages):
            self.calls.append(model)
            return 200, {"choices": [{"message": {"content": "Fresh."}}]}, None

    pool = FakeRouter(tmp_path / "keys.json")
    pool.add_key("OpenRouter", "openrouter", "sk-or-v1-" + "s" * 40)

    result = pool.chat([{"role": "user", "content": "Hello"}], compress=False)

    assert result["model"] == "fresh/new:free"
    assert pool.calls == ["fresh/new:free"]
    assert fetch_calls
    saved = json.loads(catalog_path.read_text())
    assert saved["providers"]["openrouter"]["models"] == ["fresh/new:free"]


def test_model_error_refreshes_live_list_in_the_same_request(
    tmp_path, monkeypatch
) -> None:
    catalog_path = tmp_path / "free_catalog.json"
    catalog_path.write_text(
        json.dumps(
            {
                "providers": {
                    "openrouter": {
                        "models": ["stale/old:free"],
                        "source": "live",
                    }
                }
            }
        )
    )

    def fake_fetch(timeout=20.0):
        return (
            [
                {
                    "id": "fresh/new:free",
                    "name": "Fresh New",
                    "context_length": 1000,
                    "vision": False,
                    "audio": False,
                }
            ],
            None,
        )

    monkeypatch.setattr(free_catalog, "fetch_openrouter_free", fake_fetch)

    class FakeRouter(NexusRouter):
        def __init__(self, path):
            super().__init__(path, env={})
            self.calls = []

        def _send(self, provider, base_url, api_key, model, messages):
            self.calls.append(model)
            if model == "stale/old:free":
                return (
                    404,
                    None,
                    "This model is unavailable for free. The paid version is "
                    "available now - use this slug instead: fresh/new:free",
                )
            return 200, {"choices": [{"message": {"content": "Refreshed."}}]}, None

    pool = FakeRouter(tmp_path / "keys.json")
    pool.add_key("OpenRouter", "openrouter", "sk-or-v1-" + "f" * 40)

    result = pool.chat([{"role": "user", "content": "Hello"}], compress=False)

    assert result["reply"] == "Refreshed."
    assert result["model"] == "fresh/new:free"
    assert pool.calls == ["stale/old:free", "fresh/new:free"]
    saved = json.loads(catalog_path.read_text())
    assert saved["providers"]["openrouter"]["models"] == ["fresh/new:free"]


def test_missing_catalog_file_fetches_live_list_on_demand(tmp_path, monkeypatch) -> None:
    catalog_path = tmp_path / "free_catalog.json"
    assert not catalog_path.exists()
    monkeypatch.setattr(
        free_catalog,
        "fetch_openrouter_free",
        lambda timeout=20.0: (
            [
                {
                    "id": "fresh/new:free",
                    "name": "Fresh New",
                    "context_length": 1000,
                    "vision": False,
                    "audio": False,
                }
            ],
            None,
        ),
    )

    class FakeRouter(NexusRouter):
        def __init__(self, path):
            super().__init__(path, env={})
            self.calls = []

        def _send(self, provider, base_url, api_key, model, messages):
            self.calls.append(model)
            return 200, {"choices": [{"message": {"content": "Fetched."}}]}, None

    pool = FakeRouter(tmp_path / "keys.json")
    pool.add_key("OpenRouter", "openrouter", "sk-or-v1-" + "m" * 40)

    result = pool.chat([{"role": "user", "content": "Hello"}], compress=False)

    assert result["model"] == "fresh/new:free"
    assert pool.calls == ["fresh/new:free"]
    saved = json.loads(catalog_path.read_text())
    assert saved["providers"]["openrouter"]["source"] == "live"
    assert saved["providers"]["openrouter"]["models"] == ["fresh/new:free"]


def test_missing_live_list_is_fetched_on_demand(tmp_path, monkeypatch) -> None:
    catalog_path = tmp_path / "free_catalog.json"
    catalog_path.write_text(
        json.dumps(
            {
                "providers": {
                    "openrouter": {"models": [], "source": "default"}
                }
            }
        )
    )

    def fake_fetch(timeout=20.0):
        return (
            [
                {
                    "id": "fresh/ondemand:free",
                    "name": "On Demand",
                    "context_length": 1000,
                    "vision": False,
                    "audio": False,
                }
            ],
            None,
        )

    monkeypatch.setattr(free_catalog, "fetch_openrouter_free", fake_fetch)

    class FakeRouter(NexusRouter):
        def __init__(self, path):
            super().__init__(path, env={})
            self.calls = []

        def _send(self, provider, base_url, api_key, model, messages):
            self.calls.append(model)
            return 200, {"choices": [{"message": {"content": "Fetched."}}]}, None

    pool = FakeRouter(tmp_path / "keys.json")
    pool.add_key("OpenRouter", "openrouter", "sk-or-v1-" + "r" * 40)

    result = pool.chat([{"role": "user", "content": "Hello"}], compress=False)

    assert result["model"] == "fresh/ondemand:free"
    saved = json.loads(catalog_path.read_text())
    assert saved["providers"]["openrouter"]["source"] == "live"
    assert saved["providers"]["openrouter"]["models"] == ["fresh/ondemand:free"]


def test_curated_list_is_used_when_live_fetch_fails(tmp_path, monkeypatch) -> None:
    catalog_path = tmp_path / "free_catalog.json"
    catalog_path.write_text(
        json.dumps(
            {"providers": {"openrouter": {"models": [], "source": "default"}}}
        )
    )
    monkeypatch.setattr(
        free_catalog, "fetch_openrouter_free", lambda timeout=20.0: ([], "offline")
    )

    class FakeRouter(NexusRouter):
        def __init__(self, path):
            super().__init__(path, env={})
            self.calls = []

        def _send(self, provider, base_url, api_key, model, messages):
            self.calls.append(model)
            return 200, {"choices": [{"message": {"content": "Curated."}}]}, None

    pool = FakeRouter(tmp_path / "keys.json")
    pool.add_key("OpenRouter", "openrouter", "sk-or-v1-" + "c" * 40)

    result = pool.chat([{"role": "user", "content": "Hello"}], compress=False)

    assert result["model"] in {
        "meta-llama/llama-3.3-70b-instruct:free",
        "qwen/qwen3-coder:free",
        "qwen/qwen2.5-vl-72b-instruct:free",
    }
    assert result["reply"] == "Curated."


@pytest.mark.parametrize(
    "status, detail",
    [
        (
            404,
            "This model is unavailable for free. The paid version is available now - use this slug instead: fresh/next:free",
        ),
        (
            400,
            'Invalid model or alias: "openai/gpt-6-luna:classic". Must be a valid model name or alias.',
        ),
    ],
)
def test_unavailable_model_moves_to_the_next_model_and_prunes_it(
    tmp_path, status, detail
) -> None:
    catalog_path = tmp_path / "free_catalog.json"
    catalog_path.write_text(
        json.dumps(
            {
                "providers": {
                    "openrouter": {
                        "models": ["stale/model:free", "good/model:free"],
                        "source": "live",
                    }
                },
                "openrouter_free": [
                    {"id": "stale/model:free", "vision": False},
                    {"id": "good/model:free", "vision": False},
                ],
                "openrouter_free_count": 2,
            }
        )
    )

    class FakeRouter(NexusRouter):
        def __init__(self, path):
            super().__init__(path, env={})
            self.calls = []

        def _send(self, provider, base_url, api_key, model, messages):
            self.calls.append(model)
            if model == "stale/model:free":
                return status, None, detail
            return 200, {"choices": [{"message": {"content": "Recovered."}}]}, None

    pool = FakeRouter(tmp_path / "keys.json")
    pool.add_key("OpenRouter", "openrouter", "sk-or-v1-" + "u" * 40)

    result = pool.chat([{"role": "user", "content": "Hello"}], compress=False)

    assert result["reply"] == "Recovered."
    assert result["model"] == "good/model:free"
    assert pool.calls == ["stale/model:free", "good/model:free"]
    saved = json.loads(catalog_path.read_text())
    assert saved["providers"]["openrouter"]["models"] == ["good/model:free"]
    assert [item["id"] for item in saved["openrouter_free"]] == ["good/model:free"]


def test_provider_test_uses_the_live_model(tmp_path) -> None:
    catalog_path = tmp_path / "free_catalog.json"
    catalog_path.write_text(
        json.dumps(
            {
                "providers": {
                    "openrouter": {
                        "models": ["fresh/live:free"],
                        "source": "live",
                    }
                }
            }
        )
    )

    class FakeRouter(NexusRouter):
        def __init__(self, path):
            super().__init__(path, env={})
            self.calls = []

        def _send(self, provider, base_url, api_key, model, messages):
            self.calls.append(model)
            return 200, {"choices": [{"message": {"content": "OK"}}]}, None

    pool = FakeRouter(tmp_path / "keys.json")
    pool.add_key(
        "OpenRouter",
        "openrouter",
        "sk-or-v1-" + "t" * 40,
        model="meta-llama/llama-3.3-70b-instruct:free",
    )

    result = pool.test_catalog_provider("openrouter")

    assert result["worked"] is True
    assert result["model"] == "fresh/live:free"
    assert pool.calls == ["fresh/live:free"]
    assert result["provider"]["state"] == "connected"


def test_provider_test_model_error_does_not_invalidate_the_key(tmp_path) -> None:
    catalog_path = tmp_path / "free_catalog.json"
    catalog_path.write_text(
        json.dumps(
            {
                "providers": {
                    "openrouter": {
                        "models": ["gone/model:free"],
                        "source": "live",
                    }
                }
            }
        )
    )
    detail = (
        "This model is unavailable for free. The paid version is available now "
        "- use this slug instead: paid/model"
    )

    class FakeRouter(NexusRouter):
        def __init__(self, path):
            super().__init__(path, env={})
            self.calls = []

        def _send(self, provider, base_url, api_key, model, messages):
            self.calls.append(model)
            return 404, None, detail

    pool = FakeRouter(tmp_path / "keys.json")
    pool.add_key("OpenRouter", "openrouter", "sk-or-v1-" + "n" * 40)

    result = pool.test_catalog_provider("openrouter")

    assert result["worked"] is False
    assert detail in (result["error"] or "")
    assert pool.calls == ["gone/model:free"]
    saved = pool.get_dashboard_stats()["keys"][0]
    assert saved["status"] == "active"


def test_all_fail_is_one_human_line_with_technical_detail(tmp_path) -> None:
    catalog_path = tmp_path / "free_catalog.json"
    catalog_path.write_text(
        json.dumps(
            {
                "providers": {
                    "openrouter": {
                        "models": ["gone/one:free", "gone/two:free"],
                        "source": "live",
                    }
                }
            }
        )
    )
    detail = (
        "This model is unavailable for free. The paid version is available now "
        "- use this slug instead: paid/model"
    )

    class FakeRouter(NexusRouter):
        def __init__(self, path):
            super().__init__(path, env={})
            self.calls = []

        def _send(self, provider, base_url, api_key, model, messages):
            self.calls.append(model)
            return 404, None, detail

    pool = FakeRouter(tmp_path / "keys.json")
    pool.add_key("OpenRouter", "openrouter", "sk-or-v1-" + "a" * 40)

    with pytest.raises(RouterError) as caught:
        pool.chat([{"role": "user", "content": "Hello"}], compress=False)

    message = str(caught.value)
    assert message.startswith("Every available key failed the chat request. Last error: ")
    assert detail in message
    assert "\n" not in message
    assert pool.calls == ["gone/one:free", "gone/two:free"]
