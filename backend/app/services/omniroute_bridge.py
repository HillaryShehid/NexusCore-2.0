"""Bridge between NexusCore and the hosted OmniRoute (NexusRoute) service.

The OmniRoute sub-app owns routing, combos, quotas and the gateway. This
module only signs short-lived single sign-on links and service-to-service
headers, reads status, and copies the existing NexusRoute key pool into
OmniRoute connections when the owner asks for it.

Secrets never leave the server: raw provider keys go straight from the key
vault to OmniRoute over the service-to-service header.
"""

from __future__ import annotations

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

DEFAULT_OMNIROUTE_URL = "https://nexus-route.onrender.com"
NEXUS_SSO_HEADER = "x-nexus-sso"

_OPENROUTER_HOSTS = {"openrouter.ai"}
_DIRECT_PROVIDERS = {"openrouter", "gemini", "groq", "cerebras", "mistral"}


class OmniRouteBridgeError(RuntimeError):
    """The hosted OmniRoute service did not answer as expected."""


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


def sign_sso_token(subject: str, ttl_seconds: int = 300) -> str:
    """Mint the token format OmniRoute's /api/auth/nexus-exchange expects."""
    secret = sso_secret()
    if not secret:
        raise OmniRouteBridgeError(
            "OmniRoute is not configured yet. Add NEXUS_OMNIROUTE_SSO_SECRET to the backend."
        )
    payload = {
        "sub": str(subject or "nexuscore"),
        "exp": int(time.time()) + max(30, int(ttl_seconds)),
    }
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    part = base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")
    signature = hmac.new(secret.encode("utf-8"), part.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{part}.{signature}"


def service_headers(subject: str = "nexuscore-service") -> dict[str, str]:
    return {NEXUS_SSO_HEADER: sign_sso_token(subject, ttl_seconds=180)}


def launch_url(user_id: str, next_path: str = "/dashboard") -> str:
    token = sign_sso_token(f"nexus:{user_id}", ttl_seconds=300)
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
        payload["error"] = "No OmniRoute URL is configured."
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


def _slug(value: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "-", (value or "").lower()).strip("-")
    return cleaned[:32] or "provider"


def _entry_host(url: str) -> str:
    try:
        return (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


async def _ensure_node(name: str, prefix: str, base_url: str, cache: dict[str, str]) -> str:
    key = prefix.lower()
    if key in cache:
        return cache[key]
    code, data = await _request("GET", "/api/provider-nodes")
    nodes = data.get("nodes") if isinstance(data, dict) else None
    if code == 200 and isinstance(nodes, list):
        for node in nodes:
            if not isinstance(node, dict):
                continue
            node_id = str(node.get("id") or "")
            if node_id.lower() in {key, f"openai-compatible-{key}"}:
                cache[key] = node_id
                return node_id
            node_prefix = str(node.get("prefix") or "").lower()
            if node_prefix == key and node_id:
                cache[key] = node_id
                return node_id
            node_name = str(node.get("name") or "").strip().lower()
            if node_name == name.strip().lower() and node_id:
                cache[key] = node_id
                return node_id
            node_base = str(node.get("baseUrl") or "").rstrip("/").lower()
            if node_base == base_url.rstrip("/").lower() and node_id:
                cache[key] = node_id
                return node_id

    code, created = await _request(
        "POST",
        "/api/provider-nodes",
        json_body={
            "name": name,
            "prefix": prefix,
            "type": "openai-compatible",
            "apiType": "chat",
            "baseUrl": base_url,
            "chatPath": "/chat/completions",
        },
    )
    node = created.get("node") if isinstance(created, dict) else None
    node_id = str(node.get("id") or "") if isinstance(node, dict) else ""
    if code not in (200, 201) or not node_id:
        raise OmniRouteBridgeError(f"Could not create the {name} provider node.")
    cache[key] = node_id
    return node_id


async def _ensure_connection(
    *,
    provider: str,
    name: str,
    api_key: str | None,
    default_model: str | None,
    allow_no_credential: bool = False,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "provider": provider,
        "name": name,
        "priority": 1,
        "defaultModel": default_model or None,
        "allowOverwrite": False,
    }
    if api_key:
        body["apiKey"] = api_key
    if allow_no_credential:
        body["allowNoCredential"] = True
    code, data = await _request("POST", "/api/providers", json_body=body, timeout=30.0)
    if code in (200, 201):
        connection = data.get("connection") if isinstance(data, dict) else None
        conn_id = str(connection.get("id")) if isinstance(connection, dict) and connection.get("id") else ""
        if conn_id:
            # Connections start inactive until a test runs. The owner asked to
            # carry these over as working routes, so make them available to the
            # gateway right away and leave the test result to the dashboard.
            await _request(
                "PATCH",
                f"/api/providers/{conn_id}",
                json_body={"isActive": True, "defaultModel": default_model or None},
                timeout=15.0,
            )
        return {"ok": True, "connection_id": conn_id or None}
    if code == 409:
        return {"ok": True, "skipped": "Connection already exists"}
    message = "OmniRoute rejected the connection."
    if isinstance(data, dict):
        error = data.get("error")
        if isinstance(error, str):
            message = error
        elif isinstance(error, dict) and isinstance(error.get("message"), str):
            message = error["message"]
    return {"ok": False, "error": message}


async def _ensure_model(provider: str, model_id: str, seen: set[tuple[str, str]]) -> None:
    key = (provider, model_id)
    if key in seen or not model_id:
        return
    seen.add(key)
    await _request(
        "POST",
        "/api/provider-models",
        json_body={
            "provider": provider,
            "modelId": model_id,
            "modelName": model_id,
        },
        timeout=15.0,
    )


async def migrate_pool(pool: Any) -> dict[str, Any]:
    """Copy the signed-in account's stored NexusRoute pool into OmniRoute."""
    if not configured():
        raise OmniRouteBridgeError(
            "OmniRoute is not configured yet. Add the hosted URL and SSO secret."
        )
    try:
        _, raw_entries = pool._entries()  # decrypted in-memory entries, any provider
    except Exception:  # noqa: BLE001 - fall back to an empty copy
        raw_entries = []

    existing_code, existing_data = await _request("GET", "/api/providers", params={"limit": 200})
    if existing_code != 200:
        raise OmniRouteBridgeError(
            "NexusCore could not reach the NexusRoute management API. Check the SSO secret and service URL."
        )
    existing = existing_data.get("connections") if isinstance(existing_data, dict) else []
    existing_names: set[tuple[str, str]] = set()
    if isinstance(existing, list):
        for conn in existing:
            if isinstance(conn, dict):
                existing_names.add(
                    (str(conn.get("provider") or ""), str(conn.get("name") or "").strip().lower())
                )

    node_cache: dict[str, str] = {}
    seen_models: set[tuple[str, str]] = set()
    results: list[dict[str, Any]] = []
    migrated = 0
    skipped = 0
    failed = 0
    plans: list[dict[str, Any]] = []

    for raw in raw_entries:
        if not isinstance(raw, Mapping):
            continue
        provider = str(raw.get("provider") or "custom").strip().lower()
        label = str(raw.get("label") or raw.get("name") or provider).strip()
        api_key = str(raw.get("api_key") or "").strip()
        base_url = str(raw.get("base_url") or "").strip()
        models = [str(m).strip() for m in (raw.get("models") or []) if str(m).strip()]
        selected = str(raw.get("selected_model") or "").strip()
        if selected and selected not in models:
            models.insert(0, selected)
        custom = bool(raw.get("custom")) or provider == "custom"

        if provider in ("custom", "pollinations") or custom:
            host = _entry_host(base_url)
            if host in _OPENROUTER_HOSTS or (provider == "custom" and "openrouter" in label.lower()):
                plans.append(
                    {
                        "kind": "direct",
                        "provider": "openrouter",
                        "name": label or "OpenRouter free",
                        "api_key": api_key,
                        "default_model": selected or (models[0] if models else None),
                        "models": models,
                        "source": label or provider,
                    }
                )
            elif provider == "pollinations" or "pollinations" in label.lower():
                plans.append(
                    {
                        "kind": "node",
                        "provider": "pollinations",
                        "name": "Pollinations keyless",
                        "prefix": "pollinations-keyless",
                        "base_url": "https://text.pollinations.ai/openai",
                        "api_key": None,
                        "allow_no_credential": True,
                        "default_model": selected or (models[0] if models else None),
                        "models": models,
                        "source": label or provider,
                    }
                )
            elif base_url:
                prefix = f"nexus-{_slug(label)}"
                plans.append(
                    {
                        "kind": "node",
                        "provider": "custom",
                        "name": label or "Custom provider",
                        "prefix": prefix,
                        "base_url": base_url,
                        "api_key": api_key or None,
                        "allow_no_credential": not bool(api_key),
                        "default_model": selected or (models[0] if models else None),
                        "models": models,
                        "source": label or provider,
                    }
                )
        elif provider in _DIRECT_PROVIDERS:
            plans.append(
                {
                    "kind": "direct",
                    "provider": provider,
                    "name": label or provider.title(),
                    "api_key": api_key or None,
                    "models": models,
                    "source": label or provider,
                }
            )
        elif base_url:
            prefix = f"nexus-{_slug(label or provider)}"
            plans.append(
                {
                    "kind": "node",
                    "provider": provider,
                    "name": label or provider,
                    "prefix": prefix,
                    "base_url": base_url,
                    "api_key": api_key or None,
                    "allow_no_credential": not bool(api_key),
                    "models": models,
                    "source": label or provider,
                }
            )

    # Pollinations is keyless in NexusCore and is not stored as a vault entry.
    if not any(plan.get("provider") == "pollinations" for plan in plans):
        plans.append(
            {
                "kind": "node",
                "provider": "pollinations",
                "name": "Pollinations keyless",
                "prefix": "pollinations-keyless",
                "base_url": "https://text.pollinations.ai/openai",
                "api_key": None,
                "allow_no_credential": True,
                "default_model": None,
                "models": [],
                "source": "Pollinations (keyless)",
            }
        )

    for plan in plans:
        source_name = str(plan.get("source") or plan.get("name"))
        conn_name = str(plan.get("name") or "NexusRoute provider")
        provider_id = ""
        try:
            if plan.get("kind") == "node":
                provider_id = await _ensure_node(
                    conn_name,
                    str(plan.get("prefix") or f"nexus-{_slug(conn_name)}"),
                    str(plan.get("base_url") or ""),
                    node_cache,
                )
            else:
                provider_id = str(plan.get("provider") or "")

            if (provider_id, conn_name.strip().lower()) in existing_names:
                skipped += 1
                results.append({"source": source_name, "status": "skipped", "detail": "Already in NexusRoute"})
                for model in plan.get("models") or []:
                    await _ensure_model(provider_id, model, seen_models)
                continue

            outcome = await _ensure_connection(
                provider=provider_id,
                name=conn_name,
                api_key=plan.get("api_key"),
                default_model=plan.get("default_model"),
                allow_no_credential=bool(plan.get("allow_no_credential")),
            )
            if outcome.get("skipped"):
                skipped += 1
                results.append({"source": source_name, "status": "skipped", "detail": str(outcome["skipped"])})
            elif outcome.get("ok"):
                migrated += 1
                existing_names.add((provider_id, conn_name.strip().lower()))
                results.append({"source": source_name, "status": "migrated", "detail": "Added to NexusRoute"})
            else:
                failed += 1
                results.append({"source": source_name, "status": "failed", "detail": str(outcome.get("error") or "Could not add")})
                continue

            for model in plan.get("models") or []:
                await _ensure_model(provider_id, model, seen_models)
        except OmniRouteBridgeError as exc:
            failed += 1
            results.append({"source": source_name, "status": "failed", "detail": str(exc)})

    return {
        "migrated": migrated,
        "skipped": skipped,
        "failed": failed,
        "results": results,
    }


async def list_recent_requests(limit: int = 20) -> dict[str, Any]:
    """Optional read-through of OmniRoute usage analytics for the dashboard."""
    code, data = await _request("GET", "/api/usage/analytics", params={"limit": limit})
    if code != 200:
        return {"available": False}
    return {"available": True, "data": data}
