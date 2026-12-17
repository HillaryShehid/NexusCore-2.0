"""Link all: one walk through free provider accounts and keys.

OpenRouter supports OAuth PKCE and returns a user-controlled API key from the
consent flow, so Nexus can create and test that key without a password. Every
other provider here does not offer API-key creation through OAuth consent, so
its step opens the provider's own key page and waits for a pasted key.

No provider email or password is ever requested or stored. OAuth state is
short-lived and stored only as a hash in the database.
"""

from __future__ import annotations

import base64
import hashlib
import secrets
import time
from contextlib import closing
from typing import Any
from urllib.parse import urlencode

import httpx

from app.db import connect, initialize

OAUTH_STATE_TTL_SECONDS = 15 * 60
OPENROUTER_AUTH_URL = "https://openrouter.ai/auth"
OPENROUTER_EXCHANGE_URL = "https://openrouter.ai/api/v1/auth/keys"

# The order is the walk order: OAuth first, then the free-tier key pages.
LINK_PROVIDERS: tuple[dict[str, Any], ...] = (
    {
        "id": "openrouter",
        "name": "OpenRouter",
        "method": "oauth",
        "key_url": "https://openrouter.ai/keys",
        "description": "Sign in with OpenRouter consent. Nexus creates a free API key and tests it.",
    },
    {
        "id": "gemini",
        "name": "Google Gemini",
        "method": "key_page",
        "key_url": "https://aistudio.google.com/apikey",
        "description": "Open Google AI Studio, create a free key, then paste it here.",
    },
    {
        "id": "groq",
        "name": "Groq",
        "method": "key_page",
        "key_url": "https://console.groq.com/keys",
        "description": "Open Groq Console, create a free key, then paste it here.",
    },
    {
        "id": "cerebras",
        "name": "Cerebras",
        "method": "key_page",
        "key_url": "https://cloud.cerebras.ai/",
        "description": "Open the Cerebras console, create a key, then paste it here.",
    },
    {
        "id": "mistral",
        "name": "Mistral",
        "method": "key_page",
        "key_url": "https://console.mistral.ai/api-keys",
        "description": "Open Mistral API keys, create a free key, then paste it here.",
    },
    {
        "id": "nvidia",
        "name": "NVIDIA NIM",
        "method": "key_page",
        "key_url": "https://build.nvidia.com/settings/api-keys",
        "description": "Open NVIDIA API keys, create a free developer key, then paste it here.",
    },
    {
        "id": "cohere",
        "name": "Cohere",
        "method": "key_page",
        "key_url": "https://dashboard.cohere.com/api-keys",
        "description": "Open Cohere API keys, create a trial key, then paste it here.",
    },
    {
        "id": "sambanova",
        "name": "SambaNova",
        "method": "key_page",
        "key_url": "https://cloud.sambanova.ai/apis",
        "description": "Open SambaNova API keys, create a key, then paste it here.",
    },
    {
        "id": "siliconflow",
        "name": "SiliconFlow",
        "method": "key_page",
        "key_url": "https://cloud.siliconflow.com/account/ak",
        "description": "Open SiliconFlow API keys, create a key, then paste it here.",
    },
    {
        "id": "deepinfra",
        "name": "DeepInfra",
        "method": "key_page",
        "key_url": "https://deepinfra.com/dash/keys",
        "description": "Open DeepInfra keys, create a key, then paste it here.",
    },
    {
        "id": "zai",
        "name": "Z.ai (GLM)",
        "method": "key_page",
        "key_url": "https://z.ai/manage-apikey/apikey-list",
        "description": "Open Z.ai API keys, create a key, then paste it here.",
    },
)

LINK_PROVIDER_MAP: dict[str, dict[str, Any]] = {
    str(item["id"]): item for item in LINK_PROVIDERS
}


def _state_hash(state: str) -> str:
    return hashlib.sha256(state.encode("utf-8")).hexdigest()


def generate_code_verifier() -> str:
    """A high-entropy PKCE verifier (43 to 128 unreserved characters)."""
    return secrets.token_urlsafe(64)


def code_challenge_for(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def openrouter_authorize_url(
    *,
    callback_url: str,
    state: str,
    code_challenge: str,
    key_label: str = "NexusCore",
) -> str:
    query = urlencode(
        {
            "callback_url": callback_url,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
            "state": state,
            "key_label": key_label,
        }
    )
    return f"{OPENROUTER_AUTH_URL}?{query}"


def create_oauth_state(
    database_path: str,
    *,
    user_id: str,
    provider: str,
    code_verifier: str,
    return_url: str,
) -> str:
    """Store a hashed OAuth state row and return the raw state token."""
    initialize(database_path)
    state = secrets.token_urlsafe(32)
    now = time.time()
    with closing(connect(database_path)) as connection:
        connection.execute(
            "DELETE FROM oauth_states WHERE created_at < ?",
            (now - OAUTH_STATE_TTL_SECONDS,),
        )
        connection.execute(
            "INSERT INTO oauth_states"
            " (state_hash, user_id, provider, code_verifier, return_url, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (
                _state_hash(state),
                user_id,
                provider,
                code_verifier,
                return_url[:500],
                now,
            ),
        )
        connection.commit()
    return state


def get_oauth_state(database_path: str, state: str) -> dict[str, Any] | None:
    """Return one unexpired OAuth state row without consuming it."""
    if not state:
        return None
    initialize(database_path)
    now = time.time()
    key = _state_hash(state)
    with closing(connect(database_path)) as connection:
        row = connection.execute(
            "SELECT user_id, provider, code_verifier, return_url, created_at"
            " FROM oauth_states WHERE state_hash = ?",
            (key,),
        ).fetchone()
        if row is not None and float(row["created_at"] or 0) < now - OAUTH_STATE_TTL_SECONDS:
            connection.execute("DELETE FROM oauth_states WHERE state_hash = ?", (key,))
            connection.commit()
            row = None
    if row is None:
        return None
    return {
        "user_id": str(row["user_id"]),
        "provider": str(row["provider"]),
        "code_verifier": str(row["code_verifier"]),
        "return_url": str(row["return_url"] or ""),
    }


def consume_oauth_state(database_path: str, state: str) -> dict[str, Any] | None:
    """Return and delete one unexpired OAuth state row. A state works once."""
    saved = get_oauth_state(database_path, state)
    if saved is None:
        return None
    key = _state_hash(state)
    with closing(connect(database_path)) as connection:
        cursor = connection.execute(
            "DELETE FROM oauth_states WHERE state_hash = ?", (key,)
        )
        connection.commit()
        if cursor.rowcount == 0:
            return None
    return saved


def exchange_openrouter_code(
    code: str, code_verifier: str, *, timeout: float = 20.0
) -> str:
    """Exchange an OpenRouter OAuth code for a real API key."""
    cleaned_code = (code or "").strip()
    if not cleaned_code:
        raise ValueError("OpenRouter did not return an authorization code.")
    try:
        response = httpx.post(
            OPENROUTER_EXCHANGE_URL,
            json={
                "code": cleaned_code,
                "code_verifier": code_verifier,
                "code_challenge_method": "S256",
            },
            headers={"Content-Type": "application/json"},
            timeout=timeout,
        )
    except httpx.HTTPError as exc:
        raise ValueError(f"Could not reach OpenRouter: {exc}") from exc
    try:
        payload = response.json()
    except ValueError:
        payload = {}
    if response.status_code >= 400:
        detail = ""
        if isinstance(payload, dict):
            error = payload.get("error")
            if isinstance(error, dict):
                detail = str(error.get("message") or "")
            elif isinstance(error, str):
                detail = error
        detail = detail or f"OpenRouter returned {response.status_code}."
        raise ValueError(detail)
    key = str(payload.get("key") or "").strip() if isinstance(payload, dict) else ""
    if len(key) < 8:
        raise ValueError("OpenRouter did not return an API key.")
    return key
