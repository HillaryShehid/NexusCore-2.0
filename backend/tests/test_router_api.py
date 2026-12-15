import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.services.nexus_router import NexusRouter, get_key_pool


def make_client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


@pytest.fixture(autouse=True)
def clear_overrides():
    yield
    app.dependency_overrides.clear()


@pytest.fixture
def pool(tmp_path):
    instance = NexusRouter(tmp_path / "keys.json", env={})
    app.dependency_overrides[get_key_pool] = lambda: instance
    return instance


@pytest.mark.anyio
async def test_stats_start_empty_and_never_expose_a_key(pool) -> None:
    pool.add_key("Hilal Groq", "groq", "gsk_secret_value_123456")

    async with make_client() as client:
        response = await client.get("/api/router/stats")

    assert response.status_code == 200
    body = response.json()
    assert body["total_keys"] == 1
    assert body["active_keys"] == 1
    assert body["keys"][0]["masked_key"] == "gsk_…3456"
    assert "gsk_secret_value_123456" not in response.text
    assert {provider["id"] for provider in body["providers"]} >= {"groq", "gemini"}


@pytest.mark.anyio
async def test_add_list_delete_and_reject_a_duplicate(pool) -> None:
    async with make_client() as client:
        created = await client.post(
            "/api/router/keys",
            json={"label": "Shahid - Groq 1", "provider": "groq", "api_key": "gsk_key_1234567890"},
        )
        duplicate = await client.post(
            "/api/router/keys",
            json={"label": "Copy", "provider": "groq", "api_key": "gsk_key_1234567890"},
        )
        unknown = await client.post(
            "/api/router/keys",
            json={"label": "Odd", "provider": "nope", "api_key": "some_key_1234567890"},
        )
        short = await client.post(
            "/api/router/keys",
            json={"label": "Short", "provider": "groq", "api_key": "abc"},
        )

    assert created.status_code == 201
    assert created.json()["masked_key"] == "gsk_…7890"
    assert duplicate.status_code == 409
    assert unknown.status_code == 409
    assert short.status_code == 422

    key_id = created.json()["id"]
    async with make_client() as client:
        removed = await client.delete(f"/api/router/keys/{key_id}")
        missing = await client.delete(f"/api/router/keys/{key_id}")
        stats = await client.get("/api/router/stats")

    assert removed.status_code == 204
    assert missing.status_code == 404
    assert stats.json()["total_keys"] == 0


@pytest.mark.anyio
async def test_mode_is_saved_and_validated(pool) -> None:
    async with make_client() as client:
        saved = await client.post("/api/router/mode", json={"mode": "smart"})
        rejected = await client.post("/api/router/mode", json={"mode": "turbo"})
        stats = await client.get("/api/router/stats")

    assert saved.status_code == 200
    assert saved.json()["mode"] == "smart"
    assert rejected.status_code == 422
    assert stats.json()["mode"] == "smart"


@pytest.mark.anyio
async def test_test_endpoint_reports_an_empty_pool_as_502(pool) -> None:
    async with make_client() as client:
        response = await client.post("/api/router/test", json={})

    assert response.status_code == 502
    assert "empty" in response.json()["detail"].lower()


@pytest.mark.anyio
async def test_grabber_and_catalog_sync_are_available(pool, monkeypatch) -> None:
    monkeypatch.setattr(
        pool,
        "grab_free_keys",
        lambda **kwargs: {
            "started": True,
            "seconds": int(kwargs.get("duration_seconds", 300)),
            "message": "Key grabber started.",
        },
    )
    monkeypatch.setattr(
        pool,
        "sync_free_catalog",
        lambda: {
            "synced_at": "2026-12-13T00:00:00+00:00",
            "openrouter_free_count": 42,
            "keyless": [{"id": "pollinations-text"}],
            "providers": {"groq": {"models": []}},
            "errors": [],
        },
    )

    async with make_client() as client:
        grab = await client.post("/api/router/grab", json={"seconds": 120})
        sync = await client.post("/api/router/catalog/sync")

    assert grab.status_code == 200
    assert grab.json() == {
        "started": True,
        "seconds": 120,
        "message": "Key grabber started.",
    }
    assert sync.status_code == 200
    assert sync.json()["openrouter_free"] == 42
    assert sync.json()["keyless"] == 1


@pytest.mark.anyio
async def test_model_lists_return_the_saved_catalog_and_grab_state(pool) -> None:
    import json

    pool.keyless = True
    catalog = {
        "synced_at": "2026-12-13T10:00:00+00:00",
        "openrouter_free": [
            {
                "id": "meta-llama/llama-3.3-70b-instruct:free",
                "name": "Llama 3.3 70B",
                "context_length": 131072,
                "vision": False,
            },
            {
                "id": "qwen/qwen3-coder:free",
                "name": "Qwen3 Coder",
                "context_length": 262144,
                "vision": False,
            },
        ],
        "openrouter_free_count": 2,
        "providers": {"openrouter": {"source": "live"}},
        "keyless": [],
    }
    pool.catalog_file.write_text(json.dumps(catalog), encoding="utf-8")
    pool._grab_status = {
        "started": True,
        "finished": True,
        "seconds": 300,
        "captured": 1,
        "captured_keys": [
            {"provider": "groq", "name": "Groq", "masked_key": "gsk_…3456"}
        ],
        "portals_opened": False,
        "errors": ["No browser opened on this machine."],
    }

    async with make_client() as client:
        response = await client.get("/api/router/models")

    assert response.status_code == 200
    body = response.json()
    assert body["keyless"]["provider"] == "pollinations"
    assert body["keyless"]["state"] == "ready"
    assert [model["id"] for model in body["keyless"]["models"]] == ["openai"]
    assert body["keyless"]["models"][0]["free"] is True
    assert body["openrouter"]["count"] == 2
    assert body["openrouter"]["source"] == "live"
    assert [model["id"] for model in body["openrouter"]["models"]] == [
        "meta-llama/llama-3.3-70b-instruct:free",
        "qwen/qwen3-coder:free",
    ]
    assert body["openrouter"]["models"][0]["provider_name"] == "OpenRouter"
    assert all(model["free"] for model in body["openrouter"]["models"])
    assert body["grab"]["state"] == "finished"
    assert {portal["provider"] for portal in body["grab"]["watching_for"]} >= {
        "gemini",
        "groq",
        "mistral",
    }
    mistral = next(
        portal for portal in body["grab"]["watching_for"] if portal["provider"] == "mistral"
    )
    assert mistral["automatic"] is False
    assert body["grab"]["last_result"]["captured"] == 1
    assert body["grab"]["last_result"]["captured_keys"] == [
        {"provider": "groq", "name": "Groq", "masked_key": "gsk_…3456"}
    ]
    assert body["grab"]["last_result"]["portals_opened"] is False
    assert body["grab"]["last_result"]["errors"] == [
        "No browser opened on this machine."
    ]


@pytest.mark.anyio
async def test_model_lists_stay_empty_without_a_catalog_or_a_grab(pool) -> None:
    async with make_client() as client:
        response = await client.get("/api/router/models")

    assert response.status_code == 200
    body = response.json()
    assert body["keyless"]["state"] == "off"
    assert body["keyless"]["models"] == []
    assert body["openrouter"] is None
    assert body["grab"]["state"] == "idle"
    assert body["grab"]["last_result"] is None
    assert len(body["grab"]["watching_for"]) == 5


@pytest.mark.anyio
async def test_vision_endpoint_returns_the_reply(pool, monkeypatch) -> None:
    def fake_vision(prompt, images, mode=None, compress=True):
        assert prompt == "What is this?"
        assert images == ["https://example.test/a.png"]
        assert mode is None
        return {
            "reply": "A blue orb.",
            "provider": "gemini",
            "provider_name": "Google Gemini",
            "model": "gemini-2.5-flash",
            "latency_ms": 300,
            "tokens": 20,
        }

    monkeypatch.setattr(pool, "vision", fake_vision)

    async with make_client() as client:
        response = await client.post(
            "/api/router/vision",
            json={"prompt": "What is this?", "images": ["https://example.test/a.png"]},
        )

    assert response.status_code == 200
    assert response.json()["reply"] == "A blue orb."
    assert response.json()["provider"] == "gemini"


@pytest.mark.anyio
async def test_image_endpoint_streams_image_bytes(pool, monkeypatch) -> None:
    def fake_image(prompt, width=1024, height=1024, model="flux"):
        assert prompt == "a blue orb"
        return {
            "image_bytes": b"\x89PNG\r\n\x1a\nfake",
            "mime_type": "image/png",
            "provider": "pollinations",
        }

    monkeypatch.setattr(pool, "generate_image", fake_image)

    async with make_client() as client:
        response = await client.post(
            "/api/router/image", json={"prompt": "a blue orb", "width": 512, "height": 512}
        )

    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert response.content.startswith(b"\x89PNG")


@pytest.mark.anyio
async def test_custom_provider_endpoints_save_mask_test_primary_and_delete(
    pool, monkeypatch
) -> None:
    key = "sk-custom-private-key-123456789"
    monkeypatch.setattr(
        pool,
        "test_custom_provider",
        lambda provider_id, model=None: {
            "reply": "OK",
            "provider": provider_id,
            "provider_name": "My gateway",
            "key_label": "My gateway",
            "model": model or "model-a",
            "mode": "fast",
            "latency_ms": 12,
            "tokens": 3,
        },
    )

    async with make_client() as client:
        created = await client.post(
            "/api/router/custom-providers",
            json={
                "name": "My gateway",
                "base_url": "http://localhost:3001/v1",
                "api_key": key,
                "models": ["model-a", "model-b"],
                "primary": True,
            },
        )
        invalid_url = await client.post(
            "/api/router/custom-providers",
            json={
                "name": "Bad gateway",
                "base_url": "ftp://example.test/v1",
                "api_key": key,
                "models": ["model-a"],
            },
        )
        tested = await client.post(
            f"/api/router/custom-providers/{created.json()['id']}/test",
            json={"model": "model-b"},
        )
        model = await client.post(
            f"/api/router/custom-providers/{created.json()['id']}/model",
            json={"model": "model-b"},
        )
        primary = await client.post(
            f"/api/router/custom-providers/{created.json()['id']}/primary",
            json={"primary": False},
        )
        stats = await client.get("/api/router/stats")
        removed = await client.delete(
            f"/api/router/custom-providers/{created.json()['id']}"
        )

    assert created.status_code == 201
    body = created.json()
    assert body["label"] == "My gateway"
    assert body["status"] == "untested"
    assert body["masked_key"] == "sk-c…6789"
    assert body["primary"] is True
    assert key not in created.text
    assert invalid_url.status_code == 409
    assert tested.status_code == 200
    assert tested.json()["model"] == "model-b"
    assert model.status_code == 200
    assert model.json()["selected_model"] == "model-b"
    assert primary.status_code == 200
    assert primary.json()["primary"] is False
    assert stats.json()["custom_providers"][0]["label"] == "My gateway"
    assert key not in stats.text
    assert removed.status_code == 204


@pytest.mark.anyio
async def test_custom_key_accepts_a_base_url_and_model(pool) -> None:
    async with make_client() as client:
        created = await client.post(
            "/api/router/keys",
            json={
                "label": "Local Ollama",
                "provider": "custom",
                "api_key": "ollama-key-123456",
                "base_url": "http://127.0.0.1:11434/v1",
                "model": "llama3.1",
            },
        )

    assert created.status_code == 201
    body = created.json()
    assert body["provider"] == "custom"
    assert body["custom"] is True
    assert body["base_url"] == "http://127.0.0.1:11434/v1"
    assert body["models"] == ["llama3.1"]
    stats = pool.get_dashboard_stats()
    assert {item["id"] for item in stats["providers"]} >= {"custom"}
    saved = [item for item in stats["custom_providers"] if item["label"] == "Local Ollama"]
    assert len(saved) == 1
    assert saved[0]["base_url"] == "http://127.0.0.1:11434/v1"
    assert saved[0]["models"] == ["llama3.1"]


@pytest.mark.anyio
async def test_test_endpoint_returns_provider_and_latency(pool, monkeypatch) -> None:
    pool.add_key("Hilal Groq", "groq", "gsk_pool_key_1234567890")

    def fake_chat(messages, mode=None):
        assert messages[0]["content"].startswith("Reply with exactly one word")
        return {
            "reply": "OK",
            "provider": "groq",
            "provider_name": "Groq",
            "key_label": "Hilal Groq",
            "model": "llama-3.3-70b-versatile",
            "mode": "fast",
            "latency_ms": 240,
            "tokens": 9,
        }

    monkeypatch.setattr(pool, "chat", fake_chat)

    async with make_client() as client:
        response = await client.post("/api/router/test", json={"mode": "fast"})

    assert response.status_code == 200
    body = response.json()
    assert body["reply"] == "OK"
    assert body["latency_ms"] == 240
    assert body["provider"] == "groq"


@pytest.mark.anyio
async def test_routing_strategy_mode_stats_and_catalog_show_task_picks_and_health(pool) -> None:
    pool.add_key("Groq", "groq", "gsk_strategy_key_123456")
    async with make_client() as client:
        saved = await client.post("/api/router/mode", json={"mode": "cheapest"})
        task_saved = await client.post("/api/router/mode", json={"mode": "task"})
        stats = await client.get("/api/router/stats")
        catalog = await client.get("/api/router/catalog")

    assert saved.status_code == 200
    assert saved.json()["mode"] == "cheapest"
    assert task_saved.status_code == 200
    assert task_saved.json()["mode"] == "task"
    body = stats.json()
    assert body["mode"] == "task"
    assert body["routing"]["strategy"] == "task"
    tasks = {item["id"]: item for item in body["routing"]["tasks"]}
    assert set(tasks) == {"coding", "website", "writing", "quick_chat", "research", "reasoning", "vision"}
    assert tasks["coding"]["model"]
    assert tasks["vision"]["model"] == "meta-llama/llama-4-scout-17b-16e-instruct"
    catalog_body = catalog.json()
    assert catalog_body["routing"]["strategy"] == "task"
    assert len(catalog_body["routing"]["tasks"]) == 7
    groq = next(row for row in catalog_body["providers"] if row["id"] == "groq")
    assert groq["health"]["label"] == "Healthy"
    assert groq["health"]["state"] == "healthy"
