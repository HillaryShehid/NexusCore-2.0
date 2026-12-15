"""Tests for the hosted OmniRoute bridge (SSO signing, status, migration)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.auth import AuthUser, get_current_user
from app.main import app
from app.services import omniroute_bridge as bridge
from app.services.nexus_router import get_key_pool


class FakePool:
    def __init__(self, entries):
        self._raw = entries

    def _entries(self):
        return {"keys": self._raw}, list(self._raw)


def owner():
    return AuthUser(
        id="owner",
        email="owner@example.com",
        display_name="Owner",
        is_admin=True,
        local=True,
    )


@pytest.fixture(autouse=True)
def clear_overrides():
    yield
    app.dependency_overrides.clear()


def test_sign_sso_token_is_verifiable(monkeypatch):
    monkeypatch.setenv("NEXUS_OMNIROUTE_SSO_SECRET", "unit-secret")
    token = bridge.sign_sso_token("nexus:owner", ttl_seconds=60)
    part, sig = token.split(".")
    expected = hmac.new(b"unit-secret", part.encode(), hashlib.sha256).hexdigest()
    assert sig == expected
    padded = part + "=" * (-len(part) % 4)
    payload = json.loads(base64.urlsafe_b64decode(padded))
    assert payload["sub"] == "nexus:owner"
    assert payload["exp"] > int(time.time())
    assert payload["aud"] == "browser"

    service = bridge.sign_sso_token("nexuscore-service", ttl_seconds=60, audience="service")
    part, _ = service.split(".")
    padded = part + "=" * (-len(part) % 4)
    assert json.loads(base64.urlsafe_b64decode(padded))["aud"] == "service"


def test_launch_url_requires_secret(monkeypatch):
    monkeypatch.setenv("OMNIROUTE_PUBLIC_URL", "https://nexus-route.onrender.com")
    monkeypatch.delenv("NEXUS_OMNIROUTE_SSO_SECRET", raising=False)
    with pytest.raises(bridge.OmniRouteBridgeError):
        bridge.launch_url("owner")


def test_launch_url_keeps_only_dashboard_paths(monkeypatch):
    monkeypatch.setenv("OMNIROUTE_PUBLIC_URL", "https://nexus-route.onrender.com/")
    monkeypatch.setenv("NEXUS_OMNIROUTE_SSO_SECRET", "unit-secret")
    url = bridge.launch_url("owner", "https://evil.example/steal")
    assert url.startswith(
        "https://nexus-route.onrender.com/api/auth/nexus-exchange?token="
    )
    assert "next=%2Fdashboard" in url
    safe = bridge.launch_url("owner", "/dashboard/combos")
    assert "next=%2Fdashboard%2Fcombos" in safe


@pytest.mark.anyio
async def test_launch_endpoint_returns_signed_link(monkeypatch):
    monkeypatch.setenv("OMNIROUTE_PUBLIC_URL", "https://nexus-route.onrender.com")
    monkeypatch.setenv("NEXUS_OMNIROUTE_SSO_SECRET", "unit-secret")
    app.dependency_overrides[get_current_user] = owner
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/api/router/omniroute/launch", json={"next": "/dashboard"})
    assert response.status_code == 200
    body = response.json()
    assert body["url"].startswith(
        "https://nexus-route.onrender.com/api/auth/nexus-exchange?token="
    )
    assert body["expires_in"] == 300


@pytest.mark.anyio
async def test_migrate_endpoint_creates_connections_and_models(monkeypatch):
    monkeypatch.setenv("OMNIROUTE_PUBLIC_URL", "https://nexus-route.onrender.com")
    monkeypatch.setenv("NEXUS_OMNIROUTE_SSO_SECRET", "unit-secret")
    pool = FakePool(
        [
            {
                "provider": "custom",
                "label": "OpenRouter free",
                "api_key": "sk-or-secret-value",
                "custom": True,
                "base_url": "https://openrouter.ai/api/v1",
                "models": [
                    "nvidia/nemotron-3.5-super-vl:free",
                    "meta/muse-ember-1.1:free",
                ],
                "selected_model": "nvidia/nemotron-3.5-super-vl:free",
            },
            {
                "provider": "gemini",
                "label": "Gemini",
                "api_key": "gm-secret-value",
                "custom": False,
            },
        ]
    )
    calls = []
    connection_ids = []

    async def fake_request(method, path, *, json_body=None, params=None, auth=True, timeout=25.0):
        calls.append((method, path, json_body))
        if method == "GET" and path == "/api/providers":
            return 200, {"connections": [], "total": 0}
        if method == "GET" and path == "/api/provider-nodes":
            return 200, {"nodes": []}
        if method == "POST" and path == "/api/provider-nodes":
            return 201, {"node": {"id": "openai-compatible-pollinations-keyless"}}
        if method == "POST" and path == "/api/providers":
            conn_id = f"conn-{len(connection_ids) + 1}"
            connection_ids.append(conn_id)
            return 201, {"connection": {"id": conn_id}}
        if method == "PATCH" and path.startswith("/api/providers/"):
            return 200, {"connection": {"id": path.rsplit("/", 1)[-1]}}
        if method == "POST" and path == "/api/provider-models":
            return 200, {"model": json_body}
        return 404, {"error": "unexpected"}

    monkeypatch.setattr(bridge, "_request", fake_request)
    app.dependency_overrides[get_current_user] = owner
    app.dependency_overrides[get_key_pool] = lambda: pool
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/api/router/omniroute/migrate")

    assert response.status_code == 200
    body = response.json()
    assert body["migrated"] == 3
    assert body["failed"] == 0
    assert "sk-or-secret-value" not in response.text
    assert "gm-secret-value" not in response.text

    creates = [body for method, path, body in calls if method == "POST" and path == "/api/providers"]
    providers = [item["provider"] for item in creates]
    assert providers == ["openrouter", "gemini", "openai-compatible-pollinations-keyless"]
    openrouter = creates[0]
    assert openrouter["apiKey"] == "sk-or-secret-value"
    assert openrouter["defaultModel"] == "nvidia/nemotron-3.5-super-vl:free"
    assert creates[1]["apiKey"] == "gm-secret-value"
    assert creates[2]["allowNoCredential"] is True
    assert "apiKey" not in creates[2]

    models = [
        (body["provider"], body["modelId"])
        for method, path, body in calls
        if method == "POST" and path == "/api/provider-models"
    ]
    assert ("openrouter", "nvidia/nemotron-3.5-super-vl:free") in models
    assert ("openrouter", "meta/muse-ember-1.1:free") in models
    assert ("openai-compatible-pollinations-keyless", "openai") in models


@pytest.mark.anyio
async def test_status_reports_unreachable_service(monkeypatch):
    monkeypatch.setenv("OMNIROUTE_PUBLIC_URL", "https://nexus-route.onrender.com")
    monkeypatch.setenv("NEXUS_OMNIROUTE_SSO_SECRET", "unit-secret")

    async def fake_request(*args, **kwargs):
        return 0, {"error": "unreachable"}

    monkeypatch.setattr(bridge, "_request", fake_request)
    result = await bridge.status()
    assert result["configured"] is True
    assert result["connected"] is False
    assert result["error"]


@pytest.mark.anyio
async def test_status_requires_authenticated_management_access(monkeypatch):
    monkeypatch.setenv("OMNIROUTE_PUBLIC_URL", "https://nexus-route.onrender.com")
    monkeypatch.setenv("NEXUS_OMNIROUTE_SSO_SECRET", "unit-secret")

    async def fake_request(method, path, **kwargs):
        if path == "/api/health":
            return 200, {"status": "ok"}
        if path == "/api/monitoring/health":
            return 200, {"status": "healthy"}
        if path == "/api/providers":
            assert kwargs.get("auth", True) is True
            return 401, {"error": "Authentication required"}
        raise AssertionError(f"unexpected request {method} {path}")

    monkeypatch.setattr(bridge, "_request", fake_request)
    result = await bridge.status()
    assert result["connected"] is True
    assert result["auth_ok"] is False
    assert result["error"] == "NexusCore could not sign in to the NexusRoute management API."


@pytest.mark.anyio
async def test_status_reports_authenticated_counts(monkeypatch):
    monkeypatch.setenv("OMNIROUTE_PUBLIC_URL", "https://nexus-route.onrender.com")
    monkeypatch.setenv("NEXUS_OMNIROUTE_SSO_SECRET", "unit-secret")

    async def fake_request(method, path, **kwargs):
        if path == "/api/health":
            return 200, {"status": "ok"}
        if path == "/api/monitoring/health":
            return 200, {"status": "healthy", "version": "3.8.56"}
        if path == "/api/providers":
            return 200, {"total": 3, "connections": []}
        if path == "/api/keys":
            return 200, {"keys": [{"id": "k1"}]}
        if path == "/api/combos":
            return 200, {"combos": [{"id": "c1"}, {"id": "c2"}]}
        raise AssertionError(f"unexpected request {method} {path}")

    monkeypatch.setattr(bridge, "_request", fake_request)
    result = await bridge.status()
    assert result["auth_ok"] is True
    assert result["providers"] == 3
    assert result["api_keys"] == 1
    assert result["combos"] == 2
    assert result["version"] == "3.8.56"
    assert result["error"] is None
