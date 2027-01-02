"""Bridge between NexusCore and the hosted NexusRoute service.

The NexusRoute sub-app owns routing, combos, quotas and the gateway. This
module signs short-lived single sign-on links and service-to-service headers,
reads status, and pulls NexusRoute providers and combos into the Nexus pool
(one-way only: Nexus keys are never pushed into NexusRoute).
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import os
import re
import time
from typing import Any, Mapping, Sequence
from urllib.parse import urlencode, urlsplit

import httpx

# TODO: replace this retired Render fallback with the Railway nexus-route origin
# once that domain is confirmed. Always set OMNIROUTE_PUBLIC_URL on Railway.
DEFAULT_OMNIROUTE_URL = "https://nexus-route.onrender.com"
NEXUS_SSO_HEADER = "x-nexus-sso"

class OmniRouteBridgeError(RuntimeError):
    """The hosted NexusRoute service did not answer as expected."""


def public_url() -> str:
    raw = (
        os.environ.get("OMNIROUTE_PUBLIC_URL")
        or os.environ.get("NEXUSCORE_OMNIROUTE_PUBLIC_URL")
        or DEFAULT_OMNIROUTE_URL
    ).strip()
    return raw.rstrip("/")


def configured() -> bool:
    return bool(public_url() and sso_secret())


def sso_secret() -> str:
    return (os.environ.get("NEXUS_OMNIROUTE_SSO_SECRET") or "").strip()


def sign_sso_token(subject: str, ttl_seconds: int = 300, audience: str = "browser") -> str:
    """Mint a token for either the browser handoff or a service-to-service call."""
    secret = sso_secret()
    if not secret:
        raise OmniRouteBridgeError(
            "NexusRoute is not configured yet. Add NEXUS_OMNIROUTE_SSO_SECRET to the backend."
        )
    payload = {
        "sub": str(subject or "nexuscore"),
        "exp": int(time.time()) + max(30, int(ttl_seconds)),
        "aud": "service" if audience == "service" else "browser",
    }
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    part = base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")
    signature = hmac.new(secret.encode("utf-8"), part.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{part}.{signature}"


def service_headers(subject: str = "nexuscore-service") -> dict[str, str]:
    return {
        NEXUS_SSO_HEADER: sign_sso_token(subject, ttl_seconds=180, audience="service")
    }


def launch_url(user_id: str, next_path: str = "/dashboard") -> str:
    token = sign_sso_token(f"nexus:{user_id}", ttl_seconds=300, audience="browser")
    safe_next = _safe_next_path(next_path)
    query = urlencode({"token": token, "next": safe_next})
    return f"{public_url()}/api/auth/nexus-exchange?{query}"


def gateway_url() -> str:
    return f"{public_url()}/v1"


def _safe_next_path(raw: str | None) -> str:
    value = (raw or "").strip()
    if not value.startswith("/") or value.startswith("//"):
        return "/dashboard"
    if value == "/" or value.startswith("/dashboard"):
        return value
    return "/dashboard"


async def _request(
    method: str,
    path: str,
    *,
    json_body: Mapping[str, Any] | None = None,
    params: Mapping[str, Any] | None = None,
    auth: bool = True,
    timeout: float = 25.0,
) -> tuple[int, Any]:
    url = f"{public_url()}{path}"
    headers: dict[str, str] = {"accept": "application/json"}
    if auth:
        try:
            headers.update(service_headers())
        except OmniRouteBridgeError:
            return 0, {"error": "not_configured"}
    try:
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
            response = await client.request(
                method,
                url,
                json=dict(json_body) if json_body is not None else None,
                params=dict(params or {}) or None,
                headers=headers,
            )
    except httpx.HTTPError:
        return 0, {"error": "unreachable"}
    try:
        data: Any = response.json()
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        data = {"data": data}
    return response.status_code, data


async def status() -> dict[str, Any]:
    base = public_url()
    enabled = configured()
    payload: dict[str, Any] = {
        "configured": enabled,
        "url": base,
        "gateway_url": gateway_url(),
        "connected": False,
        "auth_ok": False,
        "providers": 0,
        "combos": 0,
        "api_keys": 0,
        "version": None,
        "error": None,
    }
    if not base:
        payload["error"] = "No NexusRoute URL is configured."
        return payload

    code, health = await _request("GET", "/api/health", auth=False, timeout=10.0)
    if code == 200 and health.get("status") == "ok":
        payload["connected"] = True
    else:
        payload["error"] = "The NexusRoute service is waking up or offline."
        return payload

    if not sso_secret():
        payload["error"] = "SSO secret is missing on the NexusCore backend."
        return payload

    code, details = await _request("GET", "/api/monitoring/health", auth=False, timeout=12.0)
    if code == 200:
        version = details.get("version") or details.get("appVersion")
        if isinstance(version, str):
            payload["version"] = version

    # /api/monitoring/health is public, so check a protected management route
    # to prove the signed service-to-service header is actually accepted.
    providers_code, providers = await _request("GET", "/api/providers", params={"limit": 1}, timeout=12.0)
    if providers_code == 200:
        payload["auth_ok"] = True
        payload["providers"] = int(providers.get("total") or 0)
    else:
        payload["error"] = "NexusCore could not sign in to the NexusRoute management API."
        return payload
    keys_code, keys = await _request("GET", "/api/keys")
    if keys_code == 200:
        items = keys.get("keys")
        if isinstance(items, list):
            payload["api_keys"] = len(items)
    combos_code, combos = await _request("GET", "/api/combos")
    if combos_code == 200:
        items = combos.get("combos")
        if isinstance(items, list):
            payload["combos"] = len(items)
    return payload


async def pull_into_pool(pool: Any) -> dict[str, Any]:
    """Pull the owner's NexusRoute providers, keys and combos into Nexus (one-way)."""
    if not configured():
        raise OmniRouteBridgeError(
            "NexusRoute is not configured yet. Add the hosted URL and SSO secret."
        )
    code, data = await _request("GET", "/api/nexus/export", timeout=30.0)
    if code != 200:
        raise OmniRouteBridgeError(
            "NexusCore could not read your NexusRoute providers. Check the SSO secret and service URL."
        )
    # The pool import writes to the database; keep it off the event loop.
    return await asyncio.to_thread(pool.import_nexusroute, data)
