import time

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.status import get_status_gateway
from app.main import app
from app.services.nexus_router import NexusRouter, get_key_pool
from app.services.model_gateway import ModelGateway


@pytest.fixture(autouse=True)
def clear_overrides():
    yield
    app.dependency_overrides.clear()


@pytest.fixture
def pool(tmp_path):
    instance = NexusRouter(tmp_path / "keys.json", env={})
    app.dependency_overrides[get_key_pool] = lambda: instance
    return instance


def use_gateway(configured: bool) -> None:
    app.dependency_overrides[get_status_gateway] = lambda: ModelGateway(
        base_url="https://api.example.test/v1",
        api_key="real-key-123456" if configured else "",
        model="test-model",
    )


def make_client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


@pytest.mark.anyio
async def test_no_keys_and_no_gateway_reports_none(pool) -> None:
    use_gateway(configured=False)

    async with make_client() as client:
        body = (await client.get("/api/status")).json()

    assert body["source"] == "none"
    assert body["model_connected"] is False
    assert body["gateway_configured"] is False


@pytest.mark.anyio
async def test_configured_gateway_is_reported_as_gateway(pool) -> None:
    use_gateway(configured=True)

    async with make_client() as client:
        body = (await client.get("/api/status")).json()

    assert body["source"] == "gateway"
    assert body["model_connected"] is True


@pytest.mark.anyio
async def test_a_cooling_key_still_counts_as_a_model(pool) -> None:
    use_gateway(configured=False)
    entry = pool.add_key("Groq", "groq", "gsk_cooling_key_123456")
    pool._update(entry["id"], cooldown_until=time.time() + 60)

    async with make_client() as client:
        body = (await client.get("/api/status")).json()

    assert body["active_keys"] == 0
    assert body["source"] == "key_pool"
    assert body["model_connected"] is True


@pytest.mark.anyio
async def test_pool_wins_over_the_gateway_and_counts_keys(pool) -> None:
    use_gateway(configured=True)
    pool.add_key("Groq", "groq", "gsk_status_key_123456")

    async with make_client() as client:
        body = (await client.get("/api/status")).json()

    assert body["source"] == "key_pool"
    assert body["active_keys"] == 1
    assert body["total_keys"] == 1
    assert body["model_connected"] is True
