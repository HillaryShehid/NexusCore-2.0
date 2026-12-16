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
        self.imported = None

    def _entries(self):
        return {"keys": self._raw}, list(self._raw)

    def import_nexusroute(self, payload):
        self.imported = payload
        return {
            "pulled": len(payload.get("noauth") or []) + len(payload.get("connections") or []),
            "keys_added": len(payload.get("connections") or []),
            "combos": len(payload.get("combos") or []),
            "skipped": 0,
            "failed": 0,
            "results": [],
            "pulled_at": "2026-12-16T12:00:00+00:00",
        }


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
async def test_pull_endpoint_imports_nexusroute_export(monkeypatch):
    monkeypatch.setenv("OMNIROUTE_PUBLIC_URL", "https://nexus-route.onrender.com")
    monkeypatch.setenv("NEXUS_OMNIROUTE_SSO_SECRET", "unit-secret")
    pool = FakePool([])
    calls = []

    async def fake_request(method, path, *, json_body=None, params=None, auth=True, timeout=25.0):
        calls.append((method, path))
        if method == "GET" and path == "/api/nexus/export":
            return 200, {
                "connections": [
                    {"provider": "gemini", "name": "Gemini", "apiKey": "gm-secret-value", "baseUrl": "", "models": []}
                ],
                "nodes": [],
                "combos": [{"id": "c1", "name": "Free stack", "models": ["cfp/glm-5.2"], "strategy": "fallback"}],
                "noauth": [
                    {"id": "cloudflare-playground", "name": "Cloudflare AI Playground", "serviceKinds": ["llm"]}
                ],
            }
        return 404, {"error": "unexpected"}

    monkeypatch.setattr(bridge, "_request", fake_request)
    app.dependency_overrides[get_current_user] = owner
    app.dependency_overrides[get_key_pool] = lambda: pool
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/api/router/nexusroute/pull")

    assert response.status_code == 200
    body = response.json()
    assert body["pulled"] == 2
    assert body["keys_added"] == 1
    assert body["combos"] == 1
    assert calls == [("GET", "/api/nexus/export")]
    assert pool.imported is not None
    assert pool.imported["noauth"][0]["id"] == "cloudflare-playground"
    assert "gm-secret-value" not in response.text


@pytest.mark.anyio
async def test_migrate_push_endpoint_is_retired(monkeypatch):
    app.dependency_overrides[get_current_user] = owner
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/api/router/omniroute/migrate")
    assert response.status_code == 410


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
