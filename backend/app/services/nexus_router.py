"""NexusRoute — headless AI routing engine for Nexus.

One Python module does the work of a routing service:

* a pool of free keys across Groq, Cerebras, Gemini, Mistral, OpenRouter and
  any custom OpenAI-compatible endpoint (FreeLLMAPI, Ollama, LM Studio);
* round-robin rotation, instant failover, 60 second cooldowns on rate limits,
  server errors and timeouts, and permanent invalidation on rejected keys;
* a prompt slimmer that removes filler and repeated boilerplate;
* one interface for text, streaming text, images, audio, video and image
  generation.

No dashboard and no extra server. A file-backed pool is the default for tests
and explicit use; signed-in accounts use an encrypted row in the shared
database, so keys survive a restart. Keys from ``.env`` are read only and never
written back.

The public methods are ``chat``, ``vision``, ``video_or_audio``,
``transcribe_audio`` and ``generate_image``. Management methods are
``add_key``, ``remove_key``, ``list_keys`` and ``set_mode``.
"""

from __future__ import annotations

import base64
import copy
import ipaddress
import json
import logging
import math
import mimetypes
import os
import re
import threading
import time
import uuid
from collections.abc import Iterator, Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit

import httpx
from fastapi import Depends, Request

from app.api.auth import AuthUser, get_current_user
from app.core.config import settings
from app.db import LOCAL_USER_ID
from app.services import (
    free_catalog,
    gemini_native,
    omniroute_catalog,
    routing_brain,
    token_compressor,
)
from app.services.request_log_store import RequestLogStore
from app.services.usage_store import UsageStore, day_key, minute_key
from app.services.key_store import (
    DatabaseKeyStore,
    FileKeyStore,
    KeyStore,
    migrate_user_key_files,
)
from app.services.key_vault import (
    EncryptedKeyCodec,
    KeyCodec,
    KeyVaultError,
    PlainKeyCodec,
)

logger = logging.getLogger(__name__)

DEFAULT_COOLDOWN_SECONDS = 60
DEFAULT_TIMEOUT_SECONDS = 60
CUSTOM_TEST_PROMPT = "Reply with exactly one word: OK"
CUSTOM_MAX_MODELS = 2000
ROUTING_STRATEGIES = ("task", "priority", "cheapest", "round_robin")
LEGACY_MODES = ("fast", "smart")
MODES = ROUTING_STRATEGIES + LEGACY_MODES
MAX_INLINE_MEDIA_BYTES = 14 * 1024 * 1024  # ~18.6 MB after base64
BREAKER_FAILURE_THRESHOLD = 3
# Provider pool state and weekly token savings change slowly; a short TTL
# avoids repeating the same database reads on every status refresh. Writes
# invalidate the cache at once.
POOL_STATE_CACHE_TTL_SECONDS = 5.0
COMPRESSION_CACHE_TTL_SECONDS = 10.0
BREAKER_COOLDOWN_SECONDS = 30.0
MAX_BREAKER_COOLDOWN_SECONDS = 300.0
LIVE_MODEL_REFRESH_SECONDS = 900.0
LIVE_MODEL_REFRESH_BACKOFF_SECONDS = 60.0

# These are API base URLs, not the providers' websites. The request path
# "/chat/completions" is appended to each one. Groq's marketing site
# (groq.com) answers with HTML, so a key pointed there can never work.
PROVIDER_CONFIGS: dict[str, dict[str, Any]] = {
    "groq": {
        "name": "Groq",
        "base_url": "https://api.groq.com/openai/v1",
        "fast_model": "llama-3.1-8b-instant",
        "smart_model": "openai/gpt-oss-120b",
        "vision_model": free_catalog.DEFAULT_VISION_MODELS["groq"][0],
        "audio_model": "whisper-large-v3-turbo",
    },
    "cerebras": {
        "name": "Cerebras",
        "base_url": "https://api.cerebras.ai/v1",
        "fast_model": "gpt-oss-120b",
        "smart_model": "qwen-3.8-27b",
    },
    "gemini": {
        "name": "Google Gemini",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "fast_model": "gemini-3.5-flash-lite",
        "smart_model": "gemini-3.8-flash",
        "vision_model": free_catalog.DEFAULT_VISION_MODELS["gemini"][0],
        "video_model": "gemini-3.8-flash",
    },
    "mistral": {
        "name": "Mistral",
        "base_url": "https://api.mistral.ai/v1",
        "fast_model": "mistral-small-latest",
        "smart_model": "mistral-large-latest",
        "vision_model": free_catalog.DEFAULT_VISION_MODELS["mistral"][0],
    },
    "openrouter": {
        "name": "OpenRouter",
        "base_url": "https://openrouter.ai/api/v1",
        "fast_model": "nvidia/nemotron-3.5-lightning:free",
        "smart_model": "z-ai/glm-5.3:free",
        "vision_model": "nvidia/nemotron-3.5-super-vl:free",
    },
    "custom": {
        "name": "Custom endpoint",
        "base_url": "",
        "fast_model": "",
        "smart_model": "",
    },
    # No account and no key: the zero-setup fallback tier. The values come
    # from the catalog module so there is one owner for that endpoint.
    "pollinations": {
        "name": "Pollinations (keyless)",
        "base_url": free_catalog.KEYLESS_TEXT["base_url"],
        "fast_model": free_catalog.KEYLESS_TEXT["model"],
        "smart_model": free_catalog.KEYLESS_TEXT["model"],
        "no_tools": True,
    },
}

# Add every other curated keyed provider to the routing table. Hugging Face's
# router URL has no "api" substring, so it is served from the catalog directly
# instead of this legacy dictionary.
for _catalog_provider in omniroute_catalog.BASE_PROVIDERS:
    if _catalog_provider["keyless"]:
        continue
    _catalog_id = _catalog_provider["id"]
    if _catalog_id in PROVIDER_CONFIGS:
        continue
    if "api" not in _catalog_provider["base_url"]:
        continue
    PROVIDER_CONFIGS[_catalog_id] = {
        "name": _catalog_provider["name"],
        "base_url": _catalog_provider["base_url"],
        "fast_model": _catalog_provider["fast_model"],
        "smart_model": _catalog_provider["smart_model"],
    }
    if _catalog_provider.get("vision_model"):
        PROVIDER_CONFIGS[_catalog_id]["vision_model"] = _catalog_provider["vision_model"]
    if _catalog_provider.get("audio_model"):
        PROVIDER_CONFIGS[_catalog_id]["audio_model"] = _catalog_provider["audio_model"]
    if _catalog_provider.get("video_model"):
        PROVIDER_CONFIGS[_catalog_id]["video_model"] = _catalog_provider["video_model"]

FAST_ORDER = [
    "groq",
    "cerebras",
    "gemini",
    "openrouter",
    "zai",
    "cloudflare",
    "nvidia",
    "deepinfra",
    "sambanova",
    "freellmapi",
    "mistral",
    "custom",
]
SMART_ORDER = [
    "freellmapi",
    "openrouter",
    "nvidia",
    "deepinfra",
    "cloudflare",
    "zai",
    "gemini",
    "cerebras",
    "groq",
    "sambanova",
    "mistral",
    "custom",
]

# Weighted round robin: the mode's strongest providers get more turns, but no
# provider with a healthy key is ever left out. A weight of 1 is the default.
PROVIDER_WEIGHTS: dict[str, dict[str, int]] = {
    "fast": {"groq": 3, "cerebras": 2},
    "smart": {"gemini": 3, "mistral": 2, "openrouter": 2},
}

# Where each provider keeps its key when the key comes from .env instead of
# the stored pool. These names are standard, so a key pasted for another tool works.
ENV_KEY_NAMES = {
    "groq": "GROQ_API_KEY",
    "cerebras": "CEREBRAS_API_KEY",
    "gemini": "GEMINI_API_KEY",
    "mistral": "MISTRAL_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
    "nvidia": "NVIDIA_API_KEY",
    "deepinfra": "DEEPINFRA_API_KEY",
    "cloudflare": "CLOUDFLARE_API_KEY",
    "zai": "ZAI_API_KEY",
    "sambanova": "SAMBANOVA_API_KEY",
    "cohere": "COHERE_API_KEY",
    "siliconflow": "SILICONFLOW_API_KEY",
    "huggingface": "HF_TOKEN",
    "deepseek": "DEEPSEEK_API_KEY",
    "freellmapi": "FREELLMAPI_API_KEY",
    "openai": "OPENAI_API_KEY",
    "xai": "XAI_API_KEY",
    "perplexity": "PERPLEXITY_API_KEY",
    "together": "TOGETHER_API_KEY",
    "custom": "NEXUS_CUSTOM_API_KEY",
}

# .webm counts as audio: browser recorders produce it, and Whisper accepts it.
AUDIO_SUFFIXES = {".mp3", ".wav", ".m4a", ".ogg", ".flac", ".aac", ".opus", ".webm"}
VIDEO_SUFFIXES = {".mp4", ".mov", ".m4v", ".avi", ".mkv"}

_BACKEND_ROOT = Path(__file__).resolve().parents[2]
_DEFAULT_ENV_FILE = _BACKEND_ROOT / ".env"


# --------------------------------------------------------------------------
# Prompt slimming
# --------------------------------------------------------------------------

CODE_FENCE = re.compile(r"```.*?```", re.DOTALL)
INLINE_CODE = re.compile(r"`[^`\n]+`")

# Whole phrases first: these keep the meaning while cutting words.
PHRASES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bdue to the fact that\b", re.IGNORECASE), "because"),
    (re.compile(r"\bin order to\b", re.IGNORECASE), "to"),
    (re.compile(r"\bat this point in time\b", re.IGNORECASE), "now"),
    (re.compile(r"\bfor the purpose of\b", re.IGNORECASE), "to"),
    (re.compile(r"\bit is important to note that\b", re.IGNORECASE), ""),
    (re.compile(r"\bplease note that\b", re.IGNORECASE), ""),
    (re.compile(r"\bi would like you to\b", re.IGNORECASE), ""),
)

# Filler words that add nothing to an instruction.
FILLERS = tuple(
    re.compile(rf"\b{word}\b[ \t]*", re.IGNORECASE)
    for word in (
        "just",
        "really",
        "very",
        "actually",
        "basically",
        "literally",
        "essentially",
        "simply",
        "honestly",
    )
)


def slim_text(text: str) -> str:
    """Shorten one message without touching code or its meaning."""
    if not text or len(text.strip()) < 24:
        return text

    blocks: list[str] = []

    def stash(match: re.Match[str]) -> str:
        blocks.append(match.group(0))
        return f"\u0000{len(blocks) - 1}\u0000"

    protected = CODE_FENCE.sub(stash, text)
    protected = INLINE_CODE.sub(stash, protected)

    for pattern, replacement in PHRASES:
        protected = pattern.sub(replacement, protected)
    for pattern in FILLERS:
        protected = pattern.sub("", protected)

    protected = re.sub(r"[ \t]{2,}", " ", protected)
    protected = re.sub(r" +(\n|$)", r"\1", protected)
    protected = re.sub(r"\n{3,}", "\n\n", protected)

    # Same line twice in one message adds no information.
    seen_lines: set[str] = set()
    kept: list[str] = []
    for line in protected.split("\n"):
        key = line.strip().lower()
        if key and len(key) > 24:
            if key in seen_lines:
                continue
            seen_lines.add(key)
        kept.append(line)
    protected = "\n".join(kept).strip()

    for index, block in enumerate(blocks):
        protected = protected.replace(f"\u0000{index}\u0000", block)

    # Filler removal must not eat a prompt. Keep the original if almost
    # nothing survives, or if the result has no letters at all.
    if not protected.strip() or not re.search(r"[A-Za-z]", protected):
        return text
    if len(protected) < len(text) * 0.15:
        return text
    return protected


def compress_messages(
    messages: Sequence[Mapping[str, Any]],
    *,
    task: str | None = None,
    mode: str | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Shorten a conversation with the local task-aware compressor."""
    return token_compressor.compress_conversation(messages, task=task, mode=mode)


# --------------------------------------------------------------------------
# NexusRoute
# --------------------------------------------------------------------------


class RouterError(RuntimeError):
    """Raised when the pool cannot produce a reply."""


class RouterCooldownError(RouterError):
    """The keyless free tier is resting; retry after the given seconds."""

    def __init__(self, message: str, retry_after: int) -> None:
        super().__init__(message)
        self.retry_after = max(1, int(retry_after))


class ModelNotFoundError(RouterError):
    """The requested model id is not in the catalog."""


class ModelUnavailableError(RouterError):
    """The requested model exists, but no connected provider can serve it."""


RETRY_AFTER_PATTERN = re.compile(r"retry after\s+(\d+)\s*s", re.IGNORECASE)


def _normalise_custom_url(value: str) -> str:
    """Accept only an HTTP(S) base URL for an OpenAI-compatible provider."""
    cleaned = (value or "").strip().rstrip("/")
    if not cleaned:
        raise ValueError(
            "A custom provider needs a base URL, for example "
            "http://localhost:3001/v1."
        )
    try:
        parsed = urlsplit(cleaned)
        port = parsed.port
    except ValueError as exc:
        raise ValueError("That custom provider base URL is not valid.") from exc
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError(
            "A custom provider base URL must start with http:// or https://."
        )
    if parsed.username or parsed.password:
        raise ValueError("Do not put a username or password in the base URL.")
    if parsed.query or parsed.fragment:
        raise ValueError("A custom provider base URL cannot have a query or fragment.")
    if port is not None and not 1 <= port <= 65535:
        raise ValueError("That custom provider port is not valid.")
    if parsed.path in ("", "/"):
        cleaned = f"{cleaned}/v1"
    return cleaned


def _is_local_url(value: str) -> bool:
    """True for loopback, private, link-local and common local host names."""
    try:
        host = (urlsplit(value).hostname or "").strip("[]").lower()
    except ValueError:
        return False
    if host in {"localhost", "localhost.localdomain", "host.docker.internal"}:
        return True
    if host.endswith(".local"):
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return bool(
        address.is_loopback
        or address.is_private
        or address.is_link_local
        or address.is_unspecified
    )


def _normalise_models(
    values: Sequence[str], *, allow_empty: bool = False
) -> list[str]:
    models: list[str] = []
    for value in values:
        cleaned = str(value).strip()
        if not cleaned:
            continue
        if len(cleaned) > 120:
            raise ValueError("A custom model name must be 120 characters or fewer.")
        if cleaned not in models:
            models.append(cleaned)
    if not models and not allow_empty:
        raise ValueError("Add at least one model for the custom provider.")
    if len(models) > CUSTOM_MAX_MODELS:
        raise ValueError(f"Use no more than {CUSTOM_MAX_MODELS} custom models.")
    return models


def _models_from_entry(entry: Mapping[str, Any]) -> list[str]:
    return [
        str(value).strip()
        for value in (entry.get("models") or [])
        if str(value).strip()
    ]


def _read_env_file(path: Path) -> dict[str, str]:
    """Read simple KEY=VALUE lines without adding a dotenv dependency."""
    values: dict[str, str] = {}
    try:
        lines = path.read_text("utf-8").splitlines()
    except OSError:
        return values
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, _, raw = stripped.partition("=")
        key = key.strip()
        value = raw.strip().strip('"').strip("'")
        if key:
            values[key] = value
    return values


class NexusRouter:
    def __init__(
        self,
        keys_file: str | Path | None,
        *,
        cooldown_seconds: float = DEFAULT_COOLDOWN_SECONDS,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
        env: Mapping[str, str] | None = None,
        env_file: str | Path | None = None,
        keyless: bool = False,
        catalog_file: str | Path | None = None,
        codec: KeyCodec | None = None,
        store: KeyStore | None = None,
        hosted: bool = False,
        database_path: str | Path | None = None,
        user_id: str | None = None,
        timezone_name: str | None = None,
        usage_store: UsageStore | None = None,
        request_log_store: RequestLogStore | None = None,
    ) -> None:
        if keys_file is None and store is None:
            raise ValueError("A key pool needs a keys_file or a store.")
        self.keys_file = (
            Path(keys_file)
            if keys_file is not None
            else Path(settings.catalog_path).parent / "keys.json"
        )
        self._store: KeyStore = store or FileKeyStore(
            self.keys_file, codec or PlainKeyCodec()
        )
        self.catalog_file = (
            Path(catalog_file)
            if catalog_file is not None
            else self.keys_file.parent / "free_catalog.json"
        )
        self.keyless = keyless
        self.hosted = bool(hosted)
        self.cooldown_seconds = max(1.0, float(cooldown_seconds))
        self.timeout_seconds = max(5.0, min(float(timeout_seconds), 120.0))
        self._lock = threading.RLock()
        self._round_robin = 0
        # Runtime state for .env keys, which are never written to the file.
        self._runtime: dict[str, dict[str, Any]] = {}
        self._last_provider: str | None = None
        # Per-provider breaker and response history. This lives in memory on
        # this router instance only, so accounts never share breakers.
        self._health: dict[str, dict[str, Any]] = {}
        self._live_refresh_attempts: dict[str, float] = {}
        self._breaker_failure_threshold = BREAKER_FAILURE_THRESHOLD
        self._breaker_cooldown_seconds = BREAKER_COOLDOWN_SECONDS
        self._catalog_cache: tuple[dict[str, list[str]], float | None] = ({}, None)
        self._catalog_vision_cache: tuple[dict[str, list[str]], float | None] = ({}, None)
        self._grab_status: dict[str, Any] | None = None

        # Quota and compression totals live in the account database. A
        # file-backed test pool may omit them; every helper still fails open.
        stored_db = getattr(self._store, "database_path", None)
        stored_user = getattr(self._store, "user_id", None)
        resolved_db = database_path if database_path is not None else stored_db
        resolved_user = user_id if user_id is not None else stored_user
        self.database_path = str(resolved_db) if resolved_db else None
        self.user_id = str(resolved_user or LOCAL_USER_ID)
        self.timezone_name = (timezone_name or "UTC").strip() or "UTC"
        self._usage_store = usage_store or (
            UsageStore(self.database_path) if self.database_path else None
        )
        self._request_log_store = request_log_store or (
            RequestLogStore(self.database_path) if self.database_path else None
        )
        self._quota_usage: dict[str, dict[str, int]] = {}
        self._quota_day: str | None = None
        self._quota_minute: str | None = None
        self._state_cache: tuple[dict[str, Any], float] | None = None
        self._compression_cache: tuple[dict[str, Any], float] | None = None
        if self._usage_store is not None:
            self.refresh_quota_cache()

        if env is not None:
            self._env = {str(key): str(value) for key, value in env.items()}
        else:
            file_path = Path(env_file) if env_file is not None else _DEFAULT_ENV_FILE
            self._env = {**_read_env_file(file_path), **os.environ}

    # ----------------------------------------------------------- quota cache

    def refresh_quota_cache(self) -> None:
        """Load today's usage for this account, off the chat request path."""
        if self._usage_store is None:
            return
        now = datetime.now(timezone.utc)
        day = day_key(self.timezone_name, now)
        minute = minute_key(now)
        try:
            usage = self._usage_store.provider_usage(
                self.user_id, day=day, minute=minute
            )
        except Exception as exc:  # noqa: BLE001 - quota must never break routing
            logger.warning("Could not read provider usage: %s", exc)
            usage = {}
        self._quota_day = day
        self._quota_minute = minute
        self._quota_usage = usage

    def _ensure_quota_cache(self) -> None:
        now = datetime.now(timezone.utc)
        day = day_key(self.timezone_name, now)
        minute = minute_key(now)
        if self._quota_day != day:
            if self._usage_store is not None:
                self.refresh_quota_cache()
            else:
                self._quota_day = day
                self._quota_minute = minute
                self._quota_usage = {}
            return
        if self._quota_minute != minute:
            self._quota_minute = minute
            for row in self._quota_usage.values():
                row["requests_last_minute"] = 0

    @staticmethod
    def _positive_limit(value: Any) -> int | None:
        try:
            number = int(value)
        except (TypeError, ValueError):
            return None
        return number if number > 0 else None

    def _quota_limits(
        self,
        provider: str,
        provider_def: Mapping[str, Any] | None = None,
    ) -> dict[str, int | None]:
        definition = provider_def or self._catalog_provider(provider) or {}
        raw = definition.get("free_limits") if isinstance(definition, Mapping) else None
        if not isinstance(raw, Mapping):
            raw = {}
        return {
            "requests_per_minute": self._positive_limit(raw.get("requests_per_minute")),
            "requests_per_day": self._positive_limit(raw.get("requests_per_day")),
            "tokens_per_day": self._positive_limit(raw.get("tokens_per_day")),
        }

    def provider_usage_payload(
        self,
        provider: str,
        provider_def: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        provider = (provider or "").strip().lower()
        self._ensure_quota_cache()
        row = self._quota_usage.get(provider) or {}
        requests = int(row.get("requests", 0) or 0)
        tokens_in = int(row.get("tokens_in", 0) or 0)
        tokens_out = int(row.get("tokens_out", 0) or 0)
        tokens_total = tokens_in + tokens_out
        minute_requests = int(row.get("requests_last_minute", 0) or 0)
        limits = self._quota_limits(provider, provider_def)

        def percent(used: int, limit: int | None) -> float | None:
            if not limit or limit <= 0:
                return None
            return round(min(max(used, 0) / limit * 100.0, 999.0), 1)

        lines: list[dict[str, Any]] = []
        if limits["requests_per_minute"] is not None:
            lines.append(
                {
                    "kind": "requests_per_minute",
                    "label": "Requests per minute",
                    "used": minute_requests,
                    "limit": limits["requests_per_minute"],
                    "percent": percent(minute_requests, limits["requests_per_minute"]),
                }
            )
        if limits["requests_per_day"] is not None:
            lines.append(
                {
                    "kind": "requests_per_day",
                    "label": "Requests per day",
                    "used": requests,
                    "limit": limits["requests_per_day"],
                    "percent": percent(requests, limits["requests_per_day"]),
                }
            )
        if limits["tokens_per_day"] is not None:
            lines.append(
                {
                    "kind": "tokens_per_day",
                    "label": "Tokens per day",
                    "used": tokens_total,
                    "limit": limits["tokens_per_day"],
                    "percent": percent(tokens_total, limits["tokens_per_day"]),
                }
            )
        published = bool(lines)
        highest = max(
            (float(line["percent"] or 0.0) for line in lines), default=0.0
        )
        near_limit = any(float(line["percent"] or 0.0) >= 95.0 for line in lines)
        if limits["requests_per_day"] is not None:
            headline = f"{requests} / {limits['requests_per_day']} today"
        elif limits["tokens_per_day"] is not None:
            headline = f"{tokens_total} / {limits['tokens_per_day']} tokens today"
        elif limits["requests_per_minute"] is not None:
            headline = (
                f"{minute_requests} / {limits['requests_per_minute']} requests per minute"
            )
        else:
            headline = "No published limit"
        return {
            "day": self._quota_day,
            "requests": requests,
            "requests_last_minute": minute_requests,
            "tokens_in": tokens_in,
            "tokens_out": tokens_out,
            "tokens_total": tokens_total,
            "limits": limits,
            "published": published,
            "limit_lines": lines,
            "limit_percent": round(highest, 1),
            "near_limit": near_limit,
            "headline": headline,
        }

    def _quota_near_limit(self, provider: str) -> bool:
        return bool(self.provider_usage_payload(provider)["near_limit"])

    def _compression_summary(self) -> dict[str, Any]:
        now = time.monotonic()
        cached = self._compression_cache
        if cached is not None and now - cached[1] < COMPRESSION_CACHE_TTL_SECONDS:
            return copy.deepcopy(cached[0])
        summary: dict[str, Any] | None = None
        if self._usage_store is not None:
            try:
                summary = self._usage_store.compression_week(
                    self.user_id, today=self._quota_day
                )
            except Exception as exc:  # noqa: BLE001 - status must still render
                logger.warning("Could not read token savings: %s", exc)
        if summary is None:
            today = self._quota_day or day_key(self.timezone_name)
            summary = {
                "week_start": today,
                "week_end": today,
                "requests": 0,
                "tokens_before": 0,
                "tokens_after": 0,
                "saved_tokens": 0,
                "saved_percent": 0,
                "sentence": "No token savings recorded yet",
                "modes": {},
            }
        self._compression_cache = (copy.deepcopy(summary), now)
        return summary

    def reset_provider_usage(self, provider_id: str) -> dict[str, Any]:
        provider = (provider_id or "").strip().lower()
        provider_def = self._catalog_provider(provider)
        known_custom = provider in {"custom"} or any(
            str(entry.get("provider") or "") == provider
            for entry in self._entries()[1]
            if entry.get("custom")
        )
        if provider_def is None and not known_custom and provider != "pollinations":
            raise ValueError("That provider is not in the catalog.")
        if self._usage_store is not None:
            self._ensure_quota_cache()
            self._usage_store.reset_provider(
                self.user_id, provider, day=self._quota_day or day_key(self.timezone_name)
            )
            self.refresh_quota_cache()
        else:
            self._quota_usage.pop(provider, None)
        return self.provider_usage_payload(provider, provider_def)

    def record_usage_after_response(
        self,
        events: Sequence[Mapping[str, Any]],
        compression: Mapping[str, Any] | None = None,
        *,
        day: str | None = None,
        minute: str | None = None,
    ) -> None:
        """Best-effort write called after the chat response is sent."""
        if self._usage_store is None:
            return
        now = datetime.now(timezone.utc)
        usage_day = day or day_key(self.timezone_name, now)
        usage_minute = minute or minute_key(now)
        grouped: dict[str, list[int]] = {}
        try:
            for event in events:
                provider = str(event.get("provider") or "").strip().lower()
                if not provider:
                    continue
                bucket = grouped.setdefault(provider, [0, 0, 0])
                bucket[0] += max(0, int(event.get("requests", 1) or 0))
                bucket[1] += max(0, int(event.get("tokens_in", 0) or 0))
                bucket[2] += max(0, int(event.get("tokens_out", 0) or 0))
            for provider, (requests, tokens_in, tokens_out) in grouped.items():
                self._usage_store.record_provider(
                    self.user_id,
                    provider,
                    day=usage_day,
                    minute=usage_minute,
                    requests=requests,
                    tokens_in=tokens_in,
                    tokens_out=tokens_out,
                )
            if compression is not None and (
                int(compression.get("before_tokens", 0) or 0) > 0
            ):
                self._usage_store.record_compression(
                    self.user_id,
                    day=usage_day,
                    mode=str(compression.get("mode") or "light"),
                    before_tokens=int(compression.get("before_tokens", 0) or 0),
                    after_tokens=int(compression.get("after_tokens", 0) or 0),
                )
            if compression is not None and (
                int(compression.get("before_tokens", 0) or 0) > 0
            ):
                self._compression_cache = None
            self.refresh_quota_cache()
        except Exception as exc:  # noqa: BLE001 - never fail the chat response
            logger.warning("Could not save usage totals: %s", exc)

    # ------------------------------------------------------------------ state

    def _read(self) -> dict[str, Any]:
        now = time.monotonic()
        with self._lock:
            cached = self._state_cache
            if cached is not None and now - cached[1] < POOL_STATE_CACHE_TTL_SECONDS:
                return copy.deepcopy(cached[0])
        try:
            state = self._store.read()
        except KeyVaultError as exc:
            raise RouterError(str(exc)) from exc
        except (ValueError, OSError) as exc:
            raise RouterError(f"The key pool could not be read. {exc}") from exc
        snapshot = copy.deepcopy(state)
        with self._lock:
            self._state_cache = (snapshot, time.monotonic())
        return copy.deepcopy(snapshot)

    def _write(self, state: dict[str, Any]) -> None:
        with self._lock:
            self._store.write(state)
            self._state_cache = None

    def _update(self, key_id: str, **changes: Any) -> None:
        with self._lock:
            state = self._read()
            stored = False
            for entry in state["keys"]:
                if entry.get("id") == key_id:
                    entry.update(changes)
                    stored = True
            if stored:
                self._write(state)
        if not stored:
            runtime = self._runtime.setdefault(key_id, {})
            runtime.update(changes)

    def _env_entries(self) -> list[dict[str, Any]]:
        entries: list[dict[str, Any]] = []
        for provider, variable in ENV_KEY_NAMES.items():
            value = (self._env.get(variable) or "").strip()
            if not value:
                continue
            key_id = f"env_{provider}"
            runtime = self._runtime.get(key_id, {})
            entries.append(
                {
                    "id": key_id,
                    "label": f"{(self._provider_config(provider) or {}).get('name') or provider} (.env)",
                    "provider": provider,
                    "api_key": value,
                    "requests": 0,
                    "tokens": 0,
                    "cooldown_until": float(runtime.get("cooldown_until", 0) or 0),
                    "status": runtime.get("status", "active"),
                    "last_latency_ms": 0,
                    "last_error": runtime.get("last_error"),
                    "read_only": True,
                }
            )
        return entries

    def _entries(self) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        with self._lock:
            state = self._read()
        entries = list(state["keys"])
        known = {entry.get("api_key") for entry in entries}
        for entry in self._env_entries():
            if entry["api_key"] not in known:
                entries.append(entry)
        return state, entries

    # ------------------------------------------------------------ catalog glue

    def _catalog_provider(self, provider: str) -> dict[str, Any] | None:
        return omniroute_catalog.get_catalog_provider(provider, self.catalog_file)

    def _nexusroute_imports(self, state: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
        if state is None:
            try:
                state = self._read()
            except RouterError:
                return []
        raw = state.get("nexusroute_imports") if isinstance(state, Mapping) else None
        if not isinstance(raw, list):
            return []
        return [
            dict(item)
            for item in raw
            if isinstance(item, Mapping)
            and item.get("id")
            and omniroute_catalog.is_hosted_chat_provider(dict(item))
        ]

    def _provider_config(self, provider: str) -> dict[str, Any] | None:
        entry = self._catalog_provider(provider)
        if entry is None:
            for item in self._nexusroute_imports():
                if str(item.get("id") or "") == provider:
                    entry = item
                    break
        base = PROVIDER_CONFIGS.get(provider)
        if base is not None:
            merged: dict[str, Any] = dict(base)
            if entry:
                if entry.get("name"):
                    merged["name"] = str(entry["name"])
                if entry.get("base_url"):
                    merged["base_url"] = str(entry["base_url"])
                if isinstance(entry.get("models"), list) and entry.get("models"):
                    merged["models"] = [str(name) for name in entry["models"]]
                if "no_tools" in entry:
                    merged["no_tools"] = bool(entry.get("no_tools"))
                if entry.get("timeout_seconds") not in (None, ""):
                    try:
                        merged["timeout_seconds"] = float(entry["timeout_seconds"])
                    except (TypeError, ValueError):
                        pass
                if entry.get("anonymous_key"):
                    merged["anonymous_key"] = str(entry["anonymous_key"])
            return merged
        if entry:
            return omniroute_catalog.provider_config(entry)
        return None

    def _keyless_providers(self, state: Mapping[str, Any] | None = None) -> list[str]:
        raw = state.get("keyless_providers") if state is not None else None
        if raw is None:
            raw = self._read().get("keyless_providers") or []
        if not isinstance(raw, list):
            return []
        result: list[str] = []
        for item in raw:
            value = str(item).strip().lower()
            if value and value not in result:
                result.append(value)
        return result

    def _disabled_keyless_providers(
        self, state: Mapping[str, Any] | None = None
    ) -> list[str]:
        if state is None:
            state = self._read()
        raw = state.get("keyless_disabled") or []
        if not isinstance(raw, list):
            return []
        result: list[str] = []
        for item in raw:
            value = str(item).strip().lower()
            if value and value not in result:
                result.append(value)
        return result

    def _pollinations_fallback(self, state: Mapping[str, Any] | None = None) -> bool:
        if not self.keyless:
            return False
        return "pollinations" not in self._disabled_keyless_providers(state)

    def _keyless_enabled(
        self, provider: str, state: Mapping[str, Any] | None = None
    ) -> bool:
        if state is None:
            state = self._read()
        provider = provider.strip().lower()
        if provider in self._disabled_keyless_providers(state):
            return False
        if provider in self._keyless_providers(state):
            return True
        # Pollinations starts as the zero-config fallback until the account
        # explicitly removes it. Enable turns it back on.
        return provider == "pollinations" and self._pollinations_fallback(state)

    def _set_keyless_provider(self, provider: str, enabled: bool) -> list[str]:
        provider = provider.strip().lower()
        with self._lock:
            state = self._read()
            current = self._keyless_providers(state)
            disabled = self._disabled_keyless_providers(state)
            if enabled:
                if provider not in current:
                    current.append(provider)
                disabled = [item for item in disabled if item != provider]
            else:
                current = [item for item in current if item != provider]
                if provider not in disabled:
                    disabled.append(provider)
            state["keyless_providers"] = current
            state["keyless_disabled"] = disabled
            self._write(state)
        return current

    # -------------------------------------------------------------- pool edits

    def add_key(
        self,
        label: str,
        provider: str,
        api_key: str,
        *,
        base_url: str | None = None,
        model: str | None = None,
        record_undo: bool = False,
    ) -> dict[str, Any]:
        provider = (provider or "").strip().lower()
        catalog_entry = omniroute_catalog.get_catalog_provider(
            provider, self.catalog_file
        )
        if provider == "pollinations" or (
            catalog_entry is not None and catalog_entry.get("keyless")
        ):
            name = (
                catalog_entry.get("name")
                if catalog_entry is not None
                else "Pollinations"
            )
            raise ValueError(
                f"{name} is keyless. No key is needed, and one cannot be added."
            )
        if provider not in PROVIDER_CONFIGS and not (
            catalog_entry is not None
            and not catalog_entry.get("keyless")
            and catalog_entry.get("base_url")
        ):
            raise ValueError(
                f"Unsupported provider “{provider}”. Choose one of: "
                f"{', '.join(name for name in PROVIDER_CONFIGS if name != 'pollinations')}."
            )
        cleaned = (api_key or "").strip()
        if len(cleaned) < 8 or any(character.isspace() for character in cleaned):
            raise ValueError("That API key is too short or contains spaces.")
        name = (label or "").strip()[:60] or f"{provider}-key"

        base = (base_url or "").strip().rstrip("/")
        chosen_model = (model or "").strip()
        if provider == "custom":
            base = base or (self._env.get("NEXUS_CUSTOM_BASE_URL") or "").strip().rstrip("/")
            chosen_model = chosen_model or (self._env.get("NEXUS_CUSTOM_MODEL") or "").strip()
            if not base.startswith(("http://", "https://")):
                raise ValueError(
                    "A custom endpoint needs a base URL, for example "
                    "http://127.0.0.1:11434/v1."
                )
            if not chosen_model:
                raise ValueError("A custom endpoint needs a model name.")

        editable_base = provider == "freellmapi" or bool(
            (catalog_entry or {}).get("base_url_editable")
        )
        with self._lock:
            state = self._read()
            for entry in state["keys"]:
                if entry.get("api_key") == cleaned:
                    if entry.get("provider") == provider and editable_base:
                        # Re-entering the same key with a new base URL updates
                        # the saved connection instead of failing as a duplicate.
                        if base:
                            entry["base_url"] = base
                        if chosen_model:
                            entry["model"] = chosen_model
                        if (label or "").strip():
                            entry["label"] = name
                        entry["status"] = "active"
                        entry["cooldown_until"] = 0.0
                        entry["last_error"] = None
                        self._write(state)
                        return self._sanitize(entry)
                    raise ValueError("That key is already in the pool.")
            entry = {
                "id": f"key_{int(time.time() * 1000)}_{len(state['keys'])}",
                "label": name,
                "provider": provider,
                "api_key": cleaned,
                "requests": 0,
                "tokens": 0,
                "cooldown_until": 0.0,
                "status": "active",
                "last_latency_ms": 0,
                "last_error": None,
            }
            if base:
                entry["base_url"] = base
            if chosen_model:
                entry["model"] = chosen_model
            if provider == "custom":
                # A custom endpoint added through the simple key form still needs
                # the custom provider fields so stats, masking and the Custom
                # providers list show its base URL, model and Test action.
                entry.update(
                    {
                        "provider_name": name if (label or "").strip() else "Custom endpoint",
                        "custom": True,
                        "models": [chosen_model],
                        "selected_model": chosen_model,
                        "verified": True,
                    }
                )
            state["keys"].append(entry)
            self._write(state)
        if record_undo and self.database_path:
            from app.services.undo_store import (
                key_pool_state,
                record_undo as write_undo,
            )

            write_undo(
                self.user_id,
                self.database_path,
                entity_type="key_pool",
                entity_id=str(entry.get("id") or ""),
                action="Added a key pool entry",
                old_state=None,
                new_state=key_pool_state(self, entry),
                where="NexusRoute key pool",
            )
        return self._sanitize(entry)

    def delete_key(self, key_id: str) -> bool:
        with self._lock:
            state = self._read()
            remaining = [entry for entry in state["keys"] if entry.get("id") != key_id]
            if len(remaining) == len(state["keys"]):
                return False
            state["keys"] = remaining
            self._write(state)
            return True

    def remove_key(self, identifier: str) -> bool:
        """Remove a key by id or label. Keys that come from .env stay."""
        wanted = (identifier or "").strip().lower()
        if not wanted:
            return False
        for entry in self._entries()[1]:
            if entry.get("read_only"):
                continue
            if entry.get("id", "").lower() == wanted or entry.get("label", "").lower() == wanted:
                return self.delete_key(entry["id"])
        return False

    def list_keys(self) -> list[dict[str, Any]]:
        return [self._sanitize(entry) for entry in self._entries()[1]]

    def add_custom_provider(
        self,
        name: str,
        base_url: str,
        api_key: str,
        models: Sequence[str],
        *,
        primary: bool = False,
    ) -> dict[str, Any]:
        """Save one OpenAI-compatible provider for this account.

        The provider starts as untested. Nexus will not route to it until the
        Test action succeeds, so a broken endpoint is never saved as working.
        """
        cleaned_name = (name or "").strip()[:60]
        if not cleaned_name:
            raise ValueError("Give the custom provider a name.")
        base = _normalise_custom_url(base_url)
        cleaned_key = (api_key or "").strip()
        if not cleaned_key or any(character.isspace() for character in cleaned_key):
            raise ValueError("The custom provider key is empty or contains spaces.")
        manual_models = _normalise_models(models, allow_empty=True)
        fetched: list[str] = []
        models_error: str | None = None
        if not manual_models:
            fetched, error = free_catalog.fetch_openai_models(
                base, cleaned_key, timeout=min(self.timeout_seconds, 10.0)
            )
            if error:
                models_error = f"Could not fetch models: {error}"
        chosen_models = _normalise_models([*manual_models, *fetched], allow_empty=True)
        models_source = "live" if fetched else ("manual" if manual_models else "none")

        with self._lock:
            state = self._read()
            if primary:
                for existing in state["keys"]:
                    if existing.get("custom"):
                        existing["primary"] = False
            provider_id = f"custom_{uuid.uuid4().hex[:12]}"
            entry = {
                "id": provider_id,
                "label": cleaned_name,
                "provider": provider_id,
                "provider_name": cleaned_name,
                "api_key": cleaned_key,
                "base_url": base,
                "models": chosen_models,
                "selected_model": chosen_models[0] if chosen_models else "",
                "models_source": models_source,
                "models_error": models_error,
                "custom": True,
                "primary": bool(primary),
                "verified": False,
                "status": "untested",
                "requests": 0,
                "tokens": 0,
                "cooldown_until": 0.0,
                "last_latency_ms": 0,
                "last_error": None,
            }
            state["keys"].append(entry)
            self._write(state)
        return self._sanitize(entry)

    def refresh_custom_models(self, provider_id: str) -> dict[str, Any]:
        """Fetch /models for a saved custom provider and merge the ids."""
        state, _ = self._entries()
        entry = next(
            (
                item
                for item in state["keys"]
                if item.get("id") == provider_id and item.get("custom")
            ),
            None,
        )
        if entry is None:
            raise ValueError("That custom provider is not in this account.")
        base = str(entry.get("base_url") or "")
        key = str(entry.get("api_key") or "")
        fetched, error = free_catalog.fetch_openai_models(
            base, key, timeout=min(self.timeout_seconds, 10.0)
        )
        if error or not fetched:
            message = error or "The endpoint returned an empty model list."
            with self._lock:
                fresh = self._read()
                for item in fresh["keys"]:
                    if item.get("id") == provider_id:
                        item["models_error"] = message
                self._write(fresh)
            raise RouterError(message)
        with self._lock:
            fresh = self._read()
            target = next(
                (
                    item
                    for item in fresh["keys"]
                    if item.get("id") == provider_id and item.get("custom")
                ),
                None,
            )
            if target is None:
                raise ValueError("That custom provider is not in this account.")
            existing = _models_from_entry(target)
            merged = _normalise_models([*existing, *fetched], allow_empty=True)
            target["models"] = merged
            target["models_source"] = "live"
            target["models_error"] = None
            if str(target.get("selected_model") or "") not in merged:
                target["selected_model"] = merged[0] if merged else ""
            self._write(fresh)
        return self._sanitize(target)

    def add_custom_model(self, provider_id: str, model: str) -> dict[str, Any]:
        """Add one custom model id to a saved custom provider."""
        chosen = _normalise_models([model])[0]
        with self._lock:
            fresh = self._read()
            target = next(
                (
                    item
                    for item in fresh["keys"]
                    if item.get("id") == provider_id and item.get("custom")
                ),
                None,
            )
            if target is None:
                raise ValueError("That custom provider is not in this account.")
            existing = _models_from_entry(target)
            if chosen not in existing:
                existing.append(chosen)
            target["models"] = _normalise_models(existing, allow_empty=True)
            if not str(target.get("selected_model") or ""):
                target["selected_model"] = chosen
            self._write(fresh)
        return self._sanitize(target)

    def test_custom_provider(
        self, provider_id: str, model: str | None = None
    ) -> dict[str, Any]:
        """Send one short message to a saved custom provider.

        A failed test marks the provider invalid. It never becomes active by
        failing. A successful test makes it available to normal routing.
        """
        state, _ = self._entries()
        entry = next(
            (
                item
                for item in state["keys"]
                if item.get("id") == provider_id and item.get("custom")
            ),
            None,
        )
        if entry is None:
            raise ValueError("That custom provider is not in this account.")
        models = _models_from_entry(entry)
        if not models:
            message = "This custom provider has no models."
            self._mark_custom_test_failure(provider_id, message)
            raise RouterError(message)
        selected = str(entry.get("selected_model") or "").strip()
        chosen_model = (model or "").strip() or (
            selected if selected in models else models[0]
        )
        if chosen_model not in models:
            raise ValueError("That model is not in this custom provider.")

        blocked = self._custom_unreachable_reason(entry)
        if blocked:
            self._mark_custom_test_failure(provider_id, blocked)
            raise RouterError(blocked)

        provider = str(entry.get("provider") or provider_id)
        name = str(entry.get("provider_name") or entry.get("label") or "Custom provider")
        started = time.time()
        status, data, detail = self._send(
            provider,
            self._base_url(entry, self._config_for(entry) or {}),
            str(entry.get("api_key") or ""),
            chosen_model,
            [{"role": "user", "content": CUSTOM_TEST_PROMPT}],
        )
        if status == 0 or status >= 400:
            message = detail or f"{name} returned {status}."
            self._mark_custom_test_failure(provider_id, message)
            raise RouterError(message)
        text = _extract_text(data or {})
        if not text:
            message = f"{name} returned an empty reply."
            self._mark_custom_test_failure(provider_id, message)
            raise RouterError(message)

        latency_ms = int((time.time() - started) * 1000)
        tokens = _extract_tokens(data or {})
        self._record_success(entry, latency_ms, tokens, provider)
        self._update(provider_id, verified=True)
        return {
            "reply": text,
            "provider": provider,
            "provider_name": name,
            "key_label": str(entry.get("label") or name),
            "model": chosen_model,
            "mode": state["mode"],
            "latency_ms": latency_ms,
            "tokens": tokens,
            "model_count": len(models),
        }

    def set_custom_model(self, provider_id: str, model: str) -> dict[str, Any]:
        """Choose the model normal Nexus chat should try first."""
        with self._lock:
            state = self._read()
            target = next(
                (
                    item
                    for item in state["keys"]
                    if item.get("id") == provider_id and item.get("custom")
                ),
                None,
            )
            if target is None:
                raise ValueError("That custom provider is not in this account.")
            chosen = (model or "").strip()
            if chosen not in _models_from_entry(target):
                raise ValueError("That model is not in this custom provider.")
            target["selected_model"] = chosen
            self._write(state)
        return self._sanitize(target)

    def set_custom_primary(self, provider_id: str, primary: bool) -> dict[str, Any]:
        with self._lock:
            state = self._read()
            target = next(
                (
                    item
                    for item in state["keys"]
                    if item.get("id") == provider_id and item.get("custom")
                ),
                None,
            )
            if target is None:
                raise ValueError("That custom provider is not in this account.")
            if primary:
                for item in state["keys"]:
                    if item.get("custom"):
                        item["primary"] = item.get("id") == provider_id
            else:
                target["primary"] = False
            self._write(state)
        return self._sanitize(target)

    def delete_custom_provider(self, provider_id: str) -> bool:
        with self._lock:
            state = self._read()
            remaining = [
                item
                for item in state["keys"]
                if not (item.get("id") == provider_id and item.get("custom"))
            ]
            if len(remaining) == len(state["keys"]):
                return False
            state["keys"] = remaining
            self._write(state)
            return True

    def _mark_custom_test_failure(self, provider_id: str, detail: str) -> None:
        self._update(
            provider_id,
            status="invalid",
            verified=False,
            last_error=detail,
            cooldown_until=0.0,
        )

    def set_mode(self, mode: str) -> str:
        mode = (mode or "").strip().lower()
        if mode not in MODES:
            raise ValueError(
                f"Unknown routing mode “{mode}”. Use task, priority, cheapest, round_robin, fast or smart."
            )
        with self._lock:
            state = self._read()
            state["mode"] = mode
            self._write(state)
        return mode

    def has_keys(self) -> bool:
        state, entries = self._entries()
        if self._pollinations_fallback(state):
            return True
        if any(
            self._keyless_enabled(provider_id, state)
            for provider_id in self._keyless_providers(state)
        ):
            return True
        return any(
            entry.get("status") not in {"invalid", "untested"}
            and not self._custom_unreachable_reason(entry)
            for entry in entries
        )

    def has_usable_keys(self) -> bool:
        """True when a key exists that is not rejected forever (cooling counts)."""
        return self.has_keys()

    def has_free_route(self) -> bool:
        """True when a keyless or free-tier route can answer without a paid call."""
        try:
            state, entries = self._entries()
        except Exception:  # noqa: BLE001 - a broken pool is not a free route
            return False
        if self._pollinations_fallback(state):
            return True
        for provider_id in self._keyless_providers(state):
            if self._keyless_enabled(provider_id, state):
                return True
        for entry in entries:
            if str(entry.get("tier") or "").strip().lower() in {"free", "keyless"}:
                return True
        return False

    # ------------------------------------------------------------- reporting

    def _custom_unreachable_reason(self, entry: Mapping[str, Any]) -> str | None:
        if not entry.get("custom") or not self.hosted:
            return None
        base = str(entry.get("base_url") or "")
        if base and _is_local_url(base):
            return (
                "This local URL is not reachable from a hosted Nexus server. "
                "Run Nexus on the same machine or use a public URL."
            )
        return None

    def _sanitize(self, entry: dict[str, Any]) -> dict[str, Any]:
        now = time.time()
        raw = str(entry.get("api_key", ""))
        cooldown_until = float(entry.get("cooldown_until", 0) or 0)
        status = entry.get("status", "active")
        if cooldown_until > now and status not in {"invalid", "untested"}:
            status = "cooldown"
        custom = bool(entry.get("custom"))
        provider = str(entry.get("provider", ""))
        config = self._provider_config(provider) or {}
        provider_name = (
            str(entry.get("provider_name") or entry.get("label") or provider)
            if custom
            else config.get("name", provider)
        )
        unreachable_reason = self._custom_unreachable_reason(entry)
        if unreachable_reason:
            status = "invalid"
        custom_models = _models_from_entry(entry) if custom else []
        selected_model = str(entry.get("selected_model") or "").strip()
        if selected_model not in custom_models:
            selected_model = custom_models[0] if custom_models else ""
        available_models = self._entry_models(entry) if not custom else custom_models
        model_count = len(available_models)
        models_known = model_count > 0
        return {
            "id": entry.get("id", ""),
            "label": entry.get("label", ""),
            "provider": provider,
            "provider_name": provider_name,
            "masked_key": f"{raw[:4]}…{raw[-4:]}" if len(raw) >= 12 else "••••••••",
            "status": status,
            "cooldown_remaining": max(0, int(round(cooldown_until - now))),
            "requests": int(entry.get("requests", 0) or 0),
            "tokens": int(entry.get("tokens", 0) or 0),
            "last_latency_ms": int(entry.get("last_latency_ms", 0) or 0),
            "last_error": unreachable_reason or entry.get("last_error"),
            "read_only": bool(entry.get("read_only")),
            "custom": custom,
            "base_url": str(entry.get("base_url") or "") if custom else None,
            "models": custom_models,
            "model_count": model_count,
            "models_known": models_known,
            "models_source": str(entry.get("models_source") or "") if custom else None,
            "models_error": entry.get("models_error") if custom else None,
            "selected_model": selected_model,
            "primary": bool(entry.get("primary")) if custom else False,
            "verified": bool(entry.get("verified", not custom)),
            "unreachable_reason": unreachable_reason,
        }

    def _provider_models(self, provider: str) -> list[str]:
        provider = (provider or "").strip().lower()
        config = self._provider_config(provider) or {}
        models: list[str] = []
        for name in config.get("models") or []:
            value = str(name or "").strip()
            if value and value not in models:
                models.append(value)
        for name in self._saved_live_models(provider):
            if name not in models:
                models.append(name)
        return models

    def _entry_models(self, entry: Mapping[str, Any]) -> list[str]:
        """Model ids this pool entry can use, from saved lists, not a guess."""
        if entry.get("custom"):
            return _models_from_entry(entry)
        provider = str(entry.get("provider") or "").strip().lower()
        config = self._provider_config(provider)
        return self._available_chat_models(provider, entry, config)

    def _keyless_models(self, provider_id: str) -> list[str]:
        """Model ids an enabled keyless tier can use."""
        provider = (provider_id or "").strip().lower()
        config = self._provider_config(provider)
        models = self._available_chat_models(provider, None, config)
        if models:
            return models
        if provider == "pollinations":
            return [str((config or {}).get("fast_model") or "openai")]
        return []

    def free_models(self) -> dict[str, list[str]]:
        """Free model lists from the synced catalog, cached by file time."""
        try:
            stamp = self.catalog_file.stat().st_mtime
        except OSError:
            self._catalog_cache = ({}, None)
            return {}
        models, cached_stamp = self._catalog_cache
        if cached_stamp != stamp:
            models = free_catalog.free_models_by_provider(self.catalog_file)
            self._catalog_cache = (models, stamp)
        return models

    def vision_models(self) -> dict[str, list[str]]:
        """Vision-capable models from the synced catalog, cached by file time."""
        try:
            stamp = self.catalog_file.stat().st_mtime
        except OSError:
            self._catalog_vision_cache = ({}, None)
            return {}
        models, cached_stamp = self._catalog_vision_cache
        if cached_stamp != stamp:
            models = free_catalog.vision_models_by_provider(self.catalog_file)
            self._catalog_vision_cache = (models, stamp)
        return models

    def _catalog_provider_record(self, provider: str) -> dict[str, Any]:
        data = free_catalog.read_catalog(self.catalog_file) or {}
        providers = data.get("providers")
        if not isinstance(providers, dict):
            return {}
        entry = providers.get((provider or "").strip().lower())
        return entry if isinstance(entry, dict) else {}

    def _saved_live_models(self, provider: str) -> list[str]:
        """The saved live list for one provider, or [] when only curated data exists."""
        entry = self._catalog_provider_record(provider)
        if not entry:
            return []
        if str(entry.get("source") or "live").strip().lower() == "default":
            return []
        raw = entry.get("models")
        if not isinstance(raw, list):
            return []
        models: list[str] = []
        for name in raw:
            value = str(name or "").strip()
            if value and value not in models:
                models.append(value)
        return models

    def _saved_live_vision_models(self, provider: str) -> list[str]:
        entry = self._catalog_provider_record(provider)
        if not entry:
            return []
        if str(entry.get("source") or "live").strip().lower() == "default":
            return []
        raw = entry.get("vision_models")
        if not isinstance(raw, list):
            return []
        models: list[str] = []
        for name in raw:
            value = str(name or "").strip()
            if value and value not in models:
                models.append(value)
        return models

    def _saved_live_stamp(self, provider: str) -> float | None:
        data = free_catalog.read_catalog(self.catalog_file) or {}
        providers = data.get("providers")
        entry = providers.get(provider) if isinstance(providers, dict) else None
        raw = entry.get("synced_at") if isinstance(entry, dict) else None
        if not raw:
            raw = data.get("synced_at")
        if not isinstance(raw, str) or not raw.strip():
            return None
        try:
            return datetime.fromisoformat(raw.strip().replace("Z", "+00:00")).timestamp()
        except ValueError:
            return None

    def _live_models_stale(self, provider: str) -> bool:
        stamp = self._saved_live_stamp(provider)
        if stamp is None:
            # Older fixtures without a timestamp are treated as current.
            # A model error still triggers a forced refresh.
            return False
        return time.time() - stamp > LIVE_MODEL_REFRESH_SECONDS

    def _refresh_provider_live_models(
        self, provider: str, api_key: str = "", base_url: str | None = None
    ) -> list[str] | None:
        """Fetch and save one provider's live list; return None on failure."""
        provider = (provider or "").strip().lower()
        if not provider:
            return None
        timeout = min(self.timeout_seconds, 10.0)
        models: list[str] = []
        try:
            if provider == "openrouter":
                free, error = free_catalog.fetch_openrouter_free(timeout=timeout)
                models = [
                    str(item.get("id") or "").strip()
                    for item in free
                    if isinstance(item, dict) and item.get("id")
                ]
                if error or not models:
                    logger.warning(
                        "Could not refresh free models for openrouter: %s",
                        error or "empty list",
                    )
                    return None
                free_catalog.save_live_models(
                    self.catalog_file,
                    "openrouter",
                    models,
                    openrouter_free=free,
                )
            else:
                if not api_key:
                    return None
                chosen_base = (base_url or "").strip()
                if not chosen_base and provider == "freellmapi":
                    chosen_base = str(
                        (self._catalog_provider("freellmapi") or {}).get("base_url") or ""
                    )
                models, error = free_catalog.fetch_provider_models(
                    provider, api_key, timeout=timeout, base_url=chosen_base or None
                )
                if error or not models:
                    logger.warning(
                        "Could not refresh free models for %s: %s",
                        provider,
                        error or "empty list",
                    )
                    return None
                free_catalog.save_live_models(self.catalog_file, provider, models)
        except Exception as exc:  # noqa: BLE001 - catalog refresh must not break chat
            logger.warning("Could not save live models for %s: %s", provider, exc)
            return None
        self._catalog_cache = ({}, None)
        self._catalog_vision_cache = ({}, None)
        return self._saved_live_models(provider) or models

    def _ensure_live_models(
        self,
        provider: str,
        api_key: str = "",
        *,
        force: bool = False,
        base_url: str | None = None,
    ) -> list[str]:
        """Return the live model list, refreshing it on demand when needed."""
        provider = (provider or "").strip().lower()
        if not provider or provider in {"custom", "pollinations"}:
            return []
        live_supported = provider == "openrouter" or provider in free_catalog.PROVIDER_MODEL_URLS
        if not live_supported:
            return []
        saved = self._saved_live_models(provider)
        if saved and self._catalog_provider_record(provider).get("source") == "verified":
            # A test-verified list is authoritative; a live fetch would bring
            # back untested or retired ids. A model error still prunes one.
            return saved
        now = time.time()
        if saved and not force and not self._live_models_stale(provider):
            return saved
        if not force:
            last = self._live_refresh_attempts.get(provider)
            if last is not None and now - last < LIVE_MODEL_REFRESH_BACKOFF_SECONDS:
                return saved
        self._live_refresh_attempts[provider] = now
        fetched = self._refresh_provider_live_models(provider, api_key, base_url)
        return fetched if fetched else saved

    def _refresh_live_models_from_entries(
        self, entries: Sequence[Mapping[str, Any]]
    ) -> None:
        seen: dict[str, list[str]] = {}
        for entry in entries:
            if entry.get("custom"):
                continue
            provider = str(entry.get("provider") or "").strip().lower()
            if not provider or provider in {"custom", "pollinations"}:
                continue
            if provider != "openrouter" and provider not in free_catalog.PROVIDER_MODEL_URLS:
                continue
            keys = seen.setdefault(provider, [])
            api_key = str(entry.get("api_key") or "").strip()
            if api_key and api_key not in keys:
                keys.append(api_key)
        now = time.time()
        for provider, keys in seen.items():
            if provider != "openrouter" and not keys:
                continue
            saved = self._saved_live_models(provider)
            if saved and not self._live_models_stale(provider):
                continue
            last = self._live_refresh_attempts.get(provider)
            if last is not None and now - last < LIVE_MODEL_REFRESH_BACKOFF_SECONDS:
                continue
            self._live_refresh_attempts[provider] = now
            if provider == "openrouter":
                self._refresh_provider_live_models(provider)
                continue
            base_url = next(
                (
                    str(entry.get("base_url") or "").strip()
                    for entry in entries
                    if str(entry.get("provider") or "").strip().lower() == provider
                    and str(entry.get("base_url") or "").strip()
                ),
                None,
            )
            for api_key in keys:
                if self._refresh_provider_live_models(provider, api_key, base_url):
                    break

    def _append_live_candidates(
        self,
        provider: str,
        entry: Mapping[str, Any],
        config: Mapping[str, Any],
        allow_open: bool,
        candidates: list[tuple[dict[str, Any], dict[str, Any], str, bool]],
        unusable_models: set[tuple[str, str]],
        *,
        insert_at: int | None = None,
    ) -> None:
        """Fetch a fresh live list after a model error and queue new models."""
        provider = (provider or "").strip().lower()
        if (
            not provider
            or provider in {"custom", "pollinations"}
            or entry.get("custom")
            or provider.startswith("custom_")
        ):
            return
        if provider != "openrouter" and provider not in free_catalog.PROVIDER_MODEL_URLS:
            return
        fetched = self._refresh_provider_live_models(
            provider,
            str(entry.get("api_key") or ""),
            str(entry.get("base_url") or "").strip() or None,
        )
        if not fetched:
            return
        known = {
            (str(item.get("provider") or "").strip().lower(), str(name))
            for item, _config, name, _allow_open in candidates
        }
        new_candidates: list[tuple[dict[str, Any], dict[str, Any], str, bool]] = []
        for name in fetched:
            pair = (provider, str(name))
            if pair in known or pair in unusable_models:
                continue
            known.add(pair)
            new_candidates.append((dict(entry), dict(config), str(name), allow_open))
        if not new_candidates:
            return
        if insert_at is None:
            candidates.extend(new_candidates)
        else:
            position = max(0, min(insert_at, len(candidates)))
            candidates[position:position] = new_candidates
    def _prune_unavailable_model(self, provider: str, model: str) -> None:
        provider = (provider or "").strip().lower()
        if (
            not provider
            or not model
            or provider in {"custom", "pollinations"}
            or provider.startswith("custom_")
        ):
            return
        try:
            changed = free_catalog.prune_free_model(self.catalog_file, provider, model)
        except Exception as exc:  # noqa: BLE001 - prune is best effort
            logger.warning("Could not prune unavailable model %s/%s: %s", provider, model, exc)
            changed = False
        if changed:
            self._catalog_cache = ({}, None)
            self._catalog_vision_cache = ({}, None)
        try:
            removed_entries: list[tuple[dict[str, Any], list[str]]] = []
            with self._lock:
                state = self._read()
                removed = False
                for entry in state["keys"]:
                    if str(entry.get("provider") or "").strip().lower() != provider:
                        continue
                    custom_models = entry.get("custom_models")
                    if isinstance(custom_models, list) and model in custom_models:
                        old_models = [str(name) for name in custom_models]
                        entry["custom_models"] = [
                            name for name in old_models if name != model
                        ]
                        removed = True
                        removed_entries.append((entry, old_models))
                if removed:
                    self._write(state)
                    if self.database_path:
                        from app.services.undo_store import (
                            key_pool_state,
                            record_undo as write_undo,
                        )

                        for entry, old_models in removed_entries:
                            new_state = key_pool_state(self, entry)
                            write_undo(
                                self.user_id,
                                self.database_path,
                                entity_type="key_pool",
                                entity_id=str(entry.get("id") or ""),
                                action="Removed an unavailable model from a pool entry",
                                old_state={**new_state, "models": old_models},
                                new_state=new_state,
                                where="NexusRoute key pool",
                            )
        except Exception as exc:  # noqa: BLE001 - prune is best effort
            logger.warning("Could not prune custom model %s/%s: %s", provider, model, exc)

    @staticmethod
    def _is_model_unavailable(status: int, detail: str | None) -> bool:
        text = (detail or "").lower()
        if status == 404:
            return (
                "model is unavailable" in text
                or "use this slug instead" in text
                or "model not found" in text
                or "no such model" in text
                or "model_not_found" in text
                or "does not exist" in text
            )
        if status == 400:
            return (
                "invalid model or alias" in text
                or "unknown model" in text
                or "invalid model" in text
                or "not a valid model" in text
                or "model_not_found" in text
            )
        return False

    def sync_free_catalog(self) -> dict[str, Any]:
        """Fetch OpenRouter $0 models, keyless endpoints and provider lists."""
        keys: dict[str, str] = {}
        base_urls: dict[str, str] = {}
        for entry in self._entries()[1]:
            provider = str(entry.get("provider") or "")
            api_key = str(entry.get("api_key") or "")
            # .env keys are real keys: include them so their live model lists
            # are fetched too.
            if provider and api_key:
                keys.setdefault(provider, api_key)
            if provider and entry.get("base_url"):
                base_urls.setdefault(provider, str(entry["base_url"]))
        result = free_catalog.sync_catalog(
            self.catalog_file,
            keys,
            timeout=self.timeout_seconds,
            base_urls=base_urls,
        )
        self._catalog_cache = ({}, None)
        self._catalog_vision_cache = ({}, None)
        return result

    def grab_free_keys(
        self,
        *,
        duration_seconds: float = 300,
        open_portals: bool = True,
        background: bool = False,
        notify: Any = None,
    ) -> dict[str, Any]:
        """Open the free key pages and save every verified key copied."""
        from app.services import key_grabber

        notifier = notify or print
        options = {
            "duration_seconds": duration_seconds,
            "open_portals": open_portals,
            "notify": notifier,
        }
        if background:
            self._grab_status = {
                "started": True,
                "finished": False,
                "seconds": int(duration_seconds),
                "captured": 0,
                "captured_keys": [],
                "errors": [],
            }

            def run() -> None:
                outcome = key_grabber.watch_and_capture(router=self, **options)
                self._grab_status = {
                    "started": True,
                    "finished": True,
                    "seconds": int(duration_seconds),
                    "captured": len(outcome["captured"]),
                    "captured_keys": [
                        {
                            "provider": str(item.get("provider", "")),
                            "name": str(item.get("name", "")),
                            "masked_key": str(item.get("masked_key", "")),
                        }
                        for item in outcome.get("captured") or []
                        if isinstance(item, dict)
                    ],
                    "portals_opened": any(
                        portal.get("opened") for portal in outcome["portals"]
                    ),
                    "errors": outcome["errors"],
                }

            threading.Thread(target=run, daemon=True).start()
            return {
                "started": True,
                "seconds": int(duration_seconds),
                "message": (
                    "Key grabber started. Copy a key from any opened page; Nexus "
                    "checks it live and adds it to the pool."
                ),
            }
        return key_grabber.watch_and_capture(router=self, **options)

    def get_dashboard_stats(self) -> dict[str, Any]:
        state, entries = self._entries()
        self._ensure_quota_cache()
        keys = [self._sanitize(entry) for entry in entries]
        catalog = free_catalog.read_catalog(self.catalog_file)
        keyless_rows: list[dict[str, Any]] = []
        seen_keyless: set[str] = set()

        def add_keyless_row(provider_id: str, name: str, model: str) -> None:
            models = self._keyless_models(provider_id)
            keyless_rows.append(
                {
                    "provider": provider_id,
                    "name": name,
                    "model": model,
                    "model_count": len(models),
                    "models_known": bool(models),
                }
            )

        if self._keyless_enabled("pollinations", state):
            add_keyless_row(
                "pollinations",
                PROVIDER_CONFIGS["pollinations"]["name"],
                "openai",
            )
            seen_keyless.add("pollinations")
        for provider_id in self._keyless_providers(state):
            if provider_id in seen_keyless or not self._keyless_enabled(provider_id, state):
                continue
            provider_entry = self._catalog_provider(provider_id)
            if not provider_entry or not provider_entry.get("keyless"):
                continue
            add_keyless_row(
                provider_id,
                str(provider_entry.get("name") or provider_id),
                str(provider_entry.get("fast_model") or ""),
            )
            seen_keyless.add(provider_id)

        model_union: set[tuple[str, str]] = set()
        unknown_model_keys = 0
        for entry, key in zip(entries, keys):
            models = self._entry_models(entry)
            if models:
                model_union.update((str(key["provider"]), model) for model in models)
            else:
                unknown_model_keys += 1
        for row in keyless_rows:
            provider_id = str(row["provider"])
            models = self._keyless_models(provider_id)
            if models:
                model_union.update((provider_id, model) for model in models)
            else:
                unknown_model_keys += 1
        total_models = len(model_union)
        return {
            "mode": state["mode"],
            "routing": self.get_routing_overview(),
            "usage_day": self._quota_day,
            "compression": self._compression_summary(),
            "last_provider": state.get("last_provider") or self._last_provider,
            "total_keys": len(keys),
            "active_keys": sum(1 for key in keys if key["status"] == "active"),
            "total_models": total_models,
            "unknown_model_keys": unknown_model_keys,
            "total_requests": sum(key["requests"] for key in keys),
            "total_tokens": sum(key["tokens"] for key in keys),
            "keys": keys,
            "providers": self._provider_choices(keys),
            "custom_providers": [
                {**key, "usage": self.provider_usage_payload(key["provider"])}
                for key in keys
                if key["custom"]
            ],
            "keyless": keyless_rows,
            "catalog": (
                {
                    "synced_at": catalog.get("synced_at"),
                    "openrouter_free": int(catalog.get("openrouter_free_count", 0) or 0),
                    "providers": len(catalog.get("providers") or {}),
                }
                if catalog
                else None
            ),
            "grab": self._grab_status,
        }

    def get_model_lists(self) -> dict[str, Any]:
        """Read-only model lists behind the key-pool dashboard pills.

        The dashboard count and this list come from the same saved catalog,
        so a count can never open into an invented list. A missing catalog or
        a missing grab run is reported as empty, not filled with examples.
        """
        from app.services import key_grabber

        catalog = free_catalog.read_catalog(self.catalog_file) or {}
        openrouter_models: list[dict[str, Any]] = []
        for model in catalog.get("openrouter_free") or []:
            if not isinstance(model, dict) or not model.get("id"):
                continue
            context = model.get("context_length")
            openrouter_models.append(
                {
                    "id": str(model["id"]),
                    "name": str(model.get("name") or model["id"]),
                    "provider": "openrouter",
                    "provider_name": PROVIDER_CONFIGS["openrouter"]["name"],
                    "free": True,
                    "context_length": context if isinstance(context, int) else None,
                    "vision": bool(model.get("vision")),
                    "note": None,
                }
            )

        providers = catalog.get("providers") or {}
        openrouter_state = providers.get("openrouter") or {}
        keyless_config = PROVIDER_CONFIGS["pollinations"]
        pollinations_ready = self._keyless_enabled("pollinations")
        keyless_models = (
            [
                {
                    "id": keyless_config["fast_model"],
                    "name": free_catalog.KEYLESS_TEXT["name"],
                    "provider": "pollinations",
                    "provider_name": keyless_config["name"],
                    "free": True,
                    "context_length": None,
                    "vision": False,
                    "note": free_catalog.KEYLESS_TEXT["note"],
                }
            ]
            if pollinations_ready
            else []
        )

        grab = self._grab_status
        automatic = {provider for provider, _ in key_grabber.KEY_PATTERNS}
        return {
            "keyless": {
                "provider": "pollinations",
                "provider_name": keyless_config["name"],
                "state": "ready" if pollinations_ready else "off",
                "models": keyless_models,
            },
            "openrouter": (
                {
                    "count": len(openrouter_models),
                    "synced_at": catalog.get("synced_at"),
                    "source": (
                        openrouter_state.get("source")
                        if isinstance(openrouter_state, dict)
                        else None
                    ),
                    "models": openrouter_models,
                }
                if catalog
                else None
            ),
            "grab": {
                "state": (
                    "idle"
                    if not grab
                    else "finished"
                    if grab.get("finished")
                    else "watching"
                ),
                "watching_for": [
                    {
                        "provider": provider,
                        "name": name,
                        "url": url,
                        "automatic": provider in automatic,
                    }
                    for provider, name, url in key_grabber.KEY_PORTALS
                ],
                "last_result": (
                    {
                        "finished": bool(grab.get("finished")),
                        "seconds": int(grab.get("seconds", 0) or 0),
                        "captured": int(grab.get("captured", 0) or 0),
                        "captured_keys": [
                            {
                                "provider": str(item.get("provider", "")),
                                "name": str(item.get("name", "")),
                                "masked_key": str(item.get("masked_key", "")),
                            }
                            for item in grab.get("captured_keys") or []
                            if isinstance(item, dict)
                        ],
                        "portals_opened": grab.get("portals_opened"),
                        "errors": [str(error) for error in grab.get("errors") or []],
                    }
                    if grab
                    else None
                ),
            },
        }

    # -------------------------------------------------------- provider catalog

    def _provider_state(
        self,
        provider: Mapping[str, Any],
        state: Mapping[str, Any],
        entries: Sequence[dict[str, Any]],
    ) -> tuple[str, dict[str, Any] | None, str | None]:
        provider_id = str(provider.get("id") or "")
        if provider.get("keyless"):
            enabled = self._keyless_enabled(provider_id, state)
            return ("connected" if enabled else "not_connected", None, None)
        matches = [
            entry
            for entry in entries
            if not entry.get("custom") and entry.get("provider") == provider_id
        ]
        if not matches:
            return "not_connected", None, None
        working = [
            entry
            for entry in matches
            if entry.get("status") not in {"invalid", "untested"}
            and not self._custom_unreachable_reason(entry)
        ]
        if working:
            chosen = next(
                (entry for entry in working if entry.get("status") == "active"),
                working[0],
            )
            return "connected", chosen, None
        chosen = matches[0]
        reason = (
            chosen.get("last_error")
            or self._custom_unreachable_reason(chosen)
            or "The provider key did not work."
        )
        return "error", chosen, str(reason)

    def _catalog_provider_payload(
        self,
        provider: Mapping[str, Any],
        state: Mapping[str, Any],
        entries: Sequence[dict[str, Any]],
    ) -> dict[str, Any]:
        provider_id = str(provider.get("id") or "")
        status, entry, last_error = self._provider_state(provider, state, entries)
        matches = [
            item
            for item in entries
            if not item.get("custom") and item.get("provider") == provider_id
        ]
        keyless = bool(provider.get("keyless"))
        masked_key = None
        if entry is not None and not keyless:
            masked_key = self._sanitize(dict(entry))["masked_key"]
        tier = str(provider.get("tier") or "paid")
        curated_models = [
            str(model) for model in provider.get("models") or [] if str(model).strip()
        ]
        live_models = self._saved_live_models(provider_id)
        custom_models: list[str] = []
        for item in matches:
            raw_custom = item.get("custom_models")
            if isinstance(raw_custom, list):
                for name in raw_custom:
                    value = str(name or "").strip()
                    if value and value not in custom_models:
                        custom_models.append(value)
        allow_custom = bool(provider.get("allow_custom_models")) or provider_id == "freellmapi"
        catalog_record = self._catalog_provider_record(provider_id)
        verified_entry = str(catalog_record.get("source") or "") == "verified"
        if provider_id == "freellmapi":
            models = list(custom_models)
            for name in (live_models or curated_models):
                if name not in models:
                    models.append(name)
        elif verified_entry:
            # A verified provider shows exactly the tested models, even when
            # the tested list is empty (a broken provider stays visibly empty).
            models = list(live_models)
            for name in custom_models:
                if name not in models:
                    models.append(name)
        else:
            models = list(live_models) if live_models else list(curated_models)
            for name in custom_models:
                if name not in models:
                    models.append(name)
        base_url = str(
            (entry or {}).get("base_url")
            or provider.get("base_url")
            or ""
        )
        return {
            "id": provider_id,
            "name": str(provider.get("name") or provider_id),
            "tier": tier,
            "tier_label": {
                "keyless": "Keyless",
                "free": "Free tier",
                "paid": "Paid",
            }.get(tier, "Paid"),
            "keyless": keyless,
            "key_url": None if keyless else provider.get("key_url"),
            "good_for": str(provider.get("good_for") or ""),
            "models": models,
            "model_count": len(models),
            "live_model_count": len(live_models),
            "custom_models": custom_models,
            "base_url": base_url,
            "base_url_editable": bool(provider.get("base_url_editable")) or provider_id == "freellmapi",
            "base_url_note": str(provider.get("base_url_note") or ""),
            "allow_custom_models": allow_custom,
            "task_tags": (
                dict(catalog_record.get("task_tags") or {})
                if verified_entry
                else {}
            ),
            "free_note": str(provider.get("free_note") or ""),
            "state": status,
            "working": status == "connected",
            "masked_key": masked_key,
            "connected_keys": len(matches),
            "keys": [self._sanitize(dict(item)) for item in matches],
            "last_error": last_error if status == "error" else None,
            "source": str(provider.get("source") or "curated"),
            "limits": self._quota_limits(provider_id, provider),
            "usage": self.provider_usage_payload(provider_id, provider),
            "health": self._catalog_health(
                provider_id, status, state, entries, provider_def=provider
            ),
        }

    def import_nexusroute(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        """One-way import of NexusRoute providers, keys and combos into this pool."""
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        connections = [item for item in payload.get("connections") or [] if isinstance(item, Mapping)]
        nodes = [item for item in payload.get("nodes") or [] if isinstance(item, Mapping)]
        noauth = [item for item in payload.get("noauth") or [] if isinstance(item, Mapping)]
        combos = [item for item in payload.get("combos") or [] if isinstance(item, Mapping)]
        keyless_defaults: dict[str, dict[str, Any]] = {
            "cloudflare-playground": {
                "base_url": "https://playground.ai.cloudflare.com",
                "models": ["cfp/glm-5.2", "cfp/kimi-k2.7-code", "cfp/deepseek-v4-pro", "cfp/gpt-oss-120b"],
            },
            "veoaifree-web": {
                "base_url": "https://veoaifree.com",
                "models": ["veo-3.1", "seedance"],
            },
            "bilibili-index-translate": {
                "base_url": "https://index-translate.bilibili.com",
                "models": ["bilibili-index-translate"],
            },
            "aihorde": {
                "base_url": "https://oai.aihorde.net/v1",
                "models": ["koboldcpp/Apertus-v1.5-8B", "Qwen/Qwen3.8-Flash-Next"],
            },
        }

        records: dict[str, dict[str, Any]] = {}
        keys_added = 0
        skipped = 0
        results: list[dict[str, Any]] = []

        def add_record(provider_id: str, **fields: Any) -> dict[str, Any]:
            existing = records.get(provider_id)
            if existing is not None:
                for key, value in fields.items():
                    if value not in (None, "", []) and not existing.get(key):
                        existing[key] = value
                return existing
            record = {
                "id": provider_id,
                "name": provider_id,
                "tier": "keyless",
                "keyless": True,
                "key_url": None,
                "base_url": "",
                "models": [],
                "fast_model": "",
                "smart_model": "",
                "good_for": "",
                "free_note": "",
                "source": "nexusroute",
            }
            record.update({key: value for key, value in fields.items() if value is not None})
            records[provider_id] = record
            return record

        for item in noauth:
            provider_id = str(item.get("id") or "").strip().lower()
            if not provider_id:
                continue
            kinds = [str(kind) for kind in item.get("serviceKinds") or []]
            defaults = keyless_defaults.get(provider_id, {})
            add_record(
                provider_id,
                name=str(item.get("name") or provider_id),
                tier="keyless",
                keyless=True,
                base_url=str(item.get("baseUrl") or defaults.get("base_url") or ""),
                models=list(defaults.get("models") or []),
                fast_model=(defaults.get("models") or [""])[0],
                smart_model=(defaults.get("models") or [""])[0],
                good_for=str(item.get("freeNote") or item.get("authHint") or ""),
                free_note=str(item.get("freeNote") or ""),
                service_kinds=kinds,
                website=str(item.get("website") or ""),
                alias=str(item.get("alias") or ""),
            )

        for conn in connections:
            provider_id = str(conn.get("provider") or "").strip().lower()
            if not provider_id:
                continue
            api_key = str(conn.get("apiKey") or "").strip()
            base_url = str(conn.get("baseUrl") or "").strip()
            if not base_url:
                for node in nodes:
                    if str(node.get("id") or "") == provider_id or str(node.get("prefix") or "") == provider_id:
                        base_url = str(node.get("baseUrl") or "")
                        break
            models = [str(model).strip() for model in conn.get("models") or [] if str(model).strip()]
            record = add_record(
                provider_id,
                name=str(conn.get("name") or provider_id),
                tier="free" if api_key else "keyless",
                keyless=not bool(api_key),
                base_url=base_url,
                models=models,
                fast_model=models[0] if models else "",
                smart_model=models[0] if models else "",
                good_for="Pulled from NexusRoute.",
                free_note="Pulled from NexusRoute.",
            )
            if api_key:
                record["keyless"] = False
                record["tier"] = "free"
            results.append(
                {
                    "source": str(conn.get("name") or provider_id),
                    "status": "migrated",
                    "detail": "Pulled into Nexus",
                }
            )

        with self._lock:
            state = self._read()
            existing_keys = {
                (str(entry.get("provider") or ""), str(entry.get("api_key") or ""))
                for entry in state["keys"]
            }
            keyless = list(state.get("keyless_providers") or [])
            disabled = list(state.get("keyless_disabled") or [])
            for conn in connections:
                provider_id = str(conn.get("provider") or "").strip().lower()
                api_key = str(conn.get("apiKey") or "").strip()
                if not provider_id or not api_key:
                    continue
                if (provider_id, api_key) in existing_keys:
                    skipped += 1
                    continue
                base_url = str(conn.get("baseUrl") or "").strip()
                models = [str(model).strip() for model in conn.get("models") or [] if str(model).strip()]
                entry: dict[str, Any] = {
                    "id": f"key_nr_{int(time.time() * 1000)}_{len(state['keys'])}",
                    "label": str(conn.get("name") or provider_id)[:60],
                    "provider": provider_id,
                    "api_key": api_key,
                    "requests": 0,
                    "tokens": 0,
                    "cooldown_until": 0.0,
                    "status": "active",
                    "last_latency_ms": 0,
                    "last_error": None,
                    "source": "nexusroute",
                }
                if base_url:
                    entry["base_url"] = base_url
                if models:
                    entry["models"] = models
                    entry["selected_model"] = models[0]
                state["keys"].append(entry)
                existing_keys.add((provider_id, api_key))
                keys_added += 1

            for provider_id, record in records.items():
                if record.get("keyless"):
                    if provider_id not in keyless:
                        keyless.append(provider_id)
                    disabled = [item for item in disabled if item != provider_id]
            state["keyless_providers"] = keyless
            state["keyless_disabled"] = disabled
            merged_imports = {
                str(item.get("id")): dict(item)
                for item in state.get("nexusroute_imports") or []
                if isinstance(item, Mapping) and item.get("id")
            }
            for provider_id, record in records.items():
                merged_imports[provider_id] = record
            state["nexusroute_imports"] = list(merged_imports.values())
            pulled_ids = set(state.get("nexusroute_provider_ids") or [])
            pulled_ids.update(records.keys())
            state["nexusroute_provider_ids"] = sorted(pulled_ids)

            normalized_combos: list[dict[str, Any]] = []
            task_combos = dict(state.get("combos") or {})
            for index, combo in enumerate(combos):
                name = str(combo.get("name") or f"Combo {index + 1}")
                display_models: list[str] = []
                chain: list[dict[str, str]] = []
                for raw_model in combo.get("models") or []:
                    if isinstance(raw_model, Mapping):
                        provider_id = str(raw_model.get("provider") or "").strip().lower()
                        model_id = str(
                            raw_model.get("model") or raw_model.get("modelId") or ""
                        ).strip()
                    else:
                        value = str(raw_model or "").strip()
                        if "/" in value:
                            provider_id, model_id = value.split("/", 1)
                            provider_id = provider_id.strip().lower()
                            model_id = model_id.strip()
                        else:
                            provider_id, model_id = "", value
                    if not model_id:
                        continue
                    display_models.append(
                        f"{provider_id}/{model_id}" if provider_id else model_id
                    )
                    if provider_id and len(chain) < 20:
                        chain.append({"provider": provider_id, "model": model_id})
                normalized_combos.append(
                    {
                        "id": str(combo.get("id") or ""),
                        "name": name,
                        "models": display_models,
                        "strategy": str(combo.get("strategy") or ""),
                    }
                )
                task_id = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or f"combo_{index + 1}"
                if chain and task_id not in task_combos:
                    task_combos[task_id] = chain
            state["nexusroute_combos"] = normalized_combos
            state["combos"] = task_combos
            state["nexusroute_pulled_at"] = now
            self._write(state)

        return {
            "pulled": len(records),
            "keys_added": keys_added,
            "combos": len(combos),
            "skipped": skipped,
            "failed": 0,
            "results": results,
            "pulled_at": now,
        }

    def get_provider_catalog(self) -> dict[str, Any]:
        state, entries = self._entries()
        self._ensure_quota_cache()
        providers = omniroute_catalog.effective_catalog(self.catalog_file)
        known_ids = {str(item.get("id") or "") for item in providers}
        pulled_ids = {str(item) for item in state.get("nexusroute_provider_ids") or []}
        for index, item in enumerate(providers):
            if str(item.get("id") or "") in pulled_ids:
                providers[index] = {**item, "source": "nexusroute"}
        for item in self._nexusroute_imports(state):
            if str(item.get("id") or "") not in known_ids:
                providers.append(item)
                known_ids.add(str(item.get("id") or ""))
        groups: list[dict[str, Any]] = []
        counts: dict[str, int] = {}
        flat: list[dict[str, Any]] = []
        for tier in omniroute_catalog.GROUP_ORDER:
            rows = [
                self._catalog_provider_payload(provider, state, entries)
                for provider in providers
                if provider.get("tier") == tier
            ]
            groups.append(
                {
                    "id": tier,
                    "title": omniroute_catalog.GROUP_TITLES[tier],
                    "providers": rows,
                }
            )
            counts[tier] = len(rows)
            flat.extend(rows)
        counts["total"] = len(flat)
        nexusroute_meta = {
            "pulled_at": state.get("nexusroute_pulled_at"),
            "combos": state.get("nexusroute_combos") or [],
            "imported": len(self._nexusroute_imports(state)),
        }
        sync_state = omniroute_catalog.read_sync_state(self.catalog_file)
        return {
            "groups": groups,
            "providers": flat,
            "counts": counts,
            "routing": self.get_routing_overview(),
            "usage_day": self._quota_day,
            "compression": self._compression_summary(),
            "sync": omniroute_catalog.public_sync_state(sync_state),
            "nexusroute": nexusroute_meta,
            "notice": omniroute_catalog.MIT_NOTICE,
            "rule": omniroute_catalog.HOSTED_ONLY_RULE,
            "source": {
                "repo": omniroute_catalog.OMNIROUTE_REPO,
                "repo_url": omniroute_catalog.OMNIROUTE_REPO_URL,
                "baseline_commit": omniroute_catalog.OMNIROUTE_BASELINE_COMMIT,
                "license": omniroute_catalog.OMNIROUTE_LICENSE,
                "copyright": omniroute_catalog.OMNIROUTE_COPYRIGHT,
                "license_url": f"{omniroute_catalog.OMNIROUTE_REPO_URL}/blob/main/LICENSE",
            },
        }

    def _resolve_provider_model(
        self,
        provider: Mapping[str, Any],
        model: str | None = None,
        *,
        entry: Mapping[str, Any] | None = None,
    ) -> str:
        provider_id = str(provider.get("id") or "")
        models = [str(item) for item in provider.get("models") or [] if str(item).strip()]
        config = self._provider_config(provider_id) or omniroute_catalog.provider_config(
            dict(provider)
        )
        available = self._available_chat_models(provider_id, entry, config)
        live = self._saved_live_models(provider_id)
        known: list[str] = []
        for source in (
            available,
            models,
            [config.get("fast_model"), config.get("smart_model")],
        ):
            for name in source:
                value = str(name or "").strip()
                if value and value not in known:
                    known.append(value)
        allow_custom = bool(provider.get("allow_custom_models")) or provider_id == "freellmapi"
        chosen = (model or "").strip()
        if chosen:
            if known and chosen not in known and not allow_custom:
                raise ValueError(f"That model is not listed for {provider.get('name') or provider_id}.")
            return chosen
        preferred = [
            str(config.get("fast_model") or "").strip(),
            str(config.get("smart_model") or "").strip(),
            str(provider.get("fast_model") or "").strip(),
            str(provider.get("smart_model") or "").strip(),
        ]
        if live and available:
            for candidate in preferred:
                if candidate and candidate in available:
                    return candidate
            return available[0]
        for candidate in preferred:
            if candidate and (not known or candidate in known):
                return candidate
        if available:
            return available[0]
        return models[0] if models else ""

    def _mark_provider_test_failure(self, entry: dict[str, Any], detail: str) -> None:
        if entry.get("read_only"):
            runtime = self._runtime.setdefault(entry["id"], {})
            runtime.update(status="invalid", last_error=detail, cooldown_until=0.0)
            return
        self._update(
            entry["id"],
            status="invalid",
            verified=False,
            last_error=detail,
            cooldown_until=0.0,
        )

    def _run_provider_test(
        self,
        entry: dict[str, Any],
        provider: Mapping[str, Any],
        model: str,
    ) -> dict[str, Any]:
        provider_id = str(provider.get("id") or entry.get("provider") or "")
        name = str(provider.get("name") or provider_id)
        config = self._provider_config(provider_id) or omniroute_catalog.provider_config(
            dict(provider)
        )
        base_url = self._base_url(entry, config)
        api_key = str(entry.get("api_key") or config.get("anonymous_key") or "")
        if not base_url:
            detail = f"{name} has no API base URL in the catalog yet."
            self._mark_provider_test_failure(entry, detail)
            return {
                "worked": False,
                "error": detail,
                "reply": None,
                "model": model,
                "latency_ms": 0,
                "tokens": 0,
            }
        candidates: list[str] = []
        for candidate in [model, *self._available_chat_models(provider_id, entry, config)]:
            cleaned = str(candidate or "").strip()
            if cleaned and cleaned not in candidates:
                candidates.append(cleaned)
        if not candidates:
            candidates = [model]
        last_error: str | None = None
        last_latency_ms = 0
        for candidate in candidates:
            started = time.time()
            status, data, detail = self._send(
                provider_id,
                base_url,
                api_key,
                candidate,
                [{"role": "user", "content": CUSTOM_TEST_PROMPT}],
            )
            latency_ms = int((time.time() - started) * 1000)
            last_latency_ms = latency_ms
            if status == 0 or status >= 400:
                if self._is_model_unavailable(status, detail):
                    self._prune_unavailable_model(provider_id, candidate)
                    last_error = detail or f"{name} returned {status}."
                    continue
                message = detail or f"{name} returned {status}."
                self._mark_provider_test_failure(entry, message)
                return {
                    "worked": False,
                    "error": message,
                    "reply": None,
                    "model": candidate,
                    "latency_ms": latency_ms,
                    "tokens": 0,
                }
            text = _extract_text(data or {})
            if not text:
                message = f"{name} returned an empty reply."
                self._mark_provider_test_failure(entry, message)
                return {
                    "worked": False,
                    "error": message,
                    "reply": None,
                    "model": candidate,
                    "latency_ms": latency_ms,
                    "tokens": 0,
                }
            tokens = _extract_tokens(data or {})
            self._record_success(entry, latency_ms, tokens, provider_id)
            if not entry.get("read_only"):
                self._update(
                    entry["id"],
                    verified=True,
                    status="active",
                    last_error=None,
                )
            return {
                "worked": True,
                "error": None,
                "reply": text,
                "model": candidate,
                "latency_ms": latency_ms,
                "tokens": tokens,
            }
        message = last_error or f"{name} returned no usable model."
        if last_error:
            # Every model failed, not the key. Keep the key usable and report
            # the model error instead of marking it invalid.
            if entry.get("read_only"):
                runtime = self._runtime.setdefault(entry["id"], {})
                runtime.update(last_error=message)
            else:
                self._update(entry["id"], last_error=message)
        else:
            self._mark_provider_test_failure(entry, message)
        return {
            "worked": False,
            "error": message,
            "reply": None,
            "model": candidates[-1] if candidates else model,
            "latency_ms": last_latency_ms,
            "tokens": 0,
        }

    def _catalog_action_result(
        self,
        provider: Mapping[str, Any],
        outcome: Mapping[str, Any],
        *,
        message: str,
    ) -> dict[str, Any]:
        state, entries = self._entries()
        payload = self._catalog_provider_payload(provider, state, entries)
        return {
            "provider_id": str(provider.get("id") or ""),
            "provider": payload,
            "worked": bool(outcome.get("worked")),
            "error": outcome.get("error"),
            "reply": outcome.get("reply"),
            "model": outcome.get("model"),
            "model_count": int(payload.get("model_count") or 0),
            "live_model_count": int(payload.get("live_model_count") or 0),
            "latency_ms": int(outcome.get("latency_ms") or 0),
            "tokens": int(outcome.get("tokens") or 0),
            "message": message,
        }

    def connect_catalog_provider(
        self,
        provider_id: str,
        api_key: str,
        *,
        label: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
    ) -> dict[str, Any]:
        provider = self._catalog_provider(provider_id)
        if provider is None:
            raise ValueError("That provider is not in the catalog.")
        name = str(provider.get("name") or provider_id)
        if provider.get("keyless"):
            raise ValueError(f"{name} is keyless. Enable it without a key.")
        cleaned = (api_key or "").strip()
        if len(cleaned) < 8 or any(character.isspace() for character in cleaned):
            raise ValueError("That API key is too short or contains spaces.")
        chosen_base = (base_url or "").strip()
        editable = bool(provider.get("base_url_editable")) or str(provider.get("id")) == "freellmapi"
        if chosen_base:
            if not editable:
                raise ValueError(f"{name} uses a fixed base URL.")
            chosen_base = _normalise_custom_url(chosen_base)
            if self.hosted and _is_local_url(chosen_base):
                raise ValueError(
                    "A local URL is not reachable from a hosted Nexus server. "
                    "Use a public URL or tunnel for your FreeLLMAPI instance."
                )
        else:
            chosen_base = str(provider.get("base_url") or "").strip()
        chosen_model = self._resolve_provider_model(provider, model)
        if not chosen_model:
            raise ValueError(f"{name} has no model configured in the catalog yet.")
        # Keep existing keys for this provider. A new key is added beside
        # them, so a 429 or failure can rotate to the next key.
        existing_count = sum(
            1
            for item in self._entries()[1]
            if not item.get("custom") and item.get("provider") == str(provider.get("id"))
        )
        default_label = f"{name} key" if existing_count == 0 else f"{name} key {existing_count + 1}"
        display_name = (label or "").strip()[:60] or default_label
        created = self.add_key(
            display_name,
            str(provider.get("id")),
            cleaned,
            base_url=chosen_base or None,
            model=(model or "").strip() or None,
        )
        with self._lock:
            stored_state = self._read()
            raw_entry = next(
                (
                    entry
                    for entry in stored_state["keys"]
                    if entry.get("id") == created.get("id")
                ),
                None,
            )
            if raw_entry is not None and editable:
                custom_models = list(raw_entry.get("custom_models") or [])
                requested = (model or "").strip()
                if requested and requested not in custom_models:
                    custom_models.append(requested)
                raw_entry["custom_models"] = custom_models
                if chosen_base:
                    raw_entry["base_url"] = chosen_base
                self._write(stored_state)
        if raw_entry is None:
            raise RouterError("The provider key could not be saved.")
        try:
            self._ensure_live_models(
                str(provider.get("id") or ""),
                cleaned,
                force=True,
                base_url=chosen_base or None,
            )
        except Exception as exc:  # noqa: BLE001 - catalog refresh must not block connect
            logger.warning("Could not refresh live models on connect: %s", exc)
        if not (model or "").strip():
            refreshed = self._resolve_provider_model(provider, None, entry=raw_entry)
            if refreshed:
                chosen_model = refreshed
        outcome = self._run_provider_test(raw_entry, provider, chosen_model)
        if outcome["worked"]:
            message = f"Connected {name}. Test worked."
        else:
            message = f"{name} failed the test: {outcome['error']}"
        return self._catalog_action_result(provider, outcome, message=message)

    def add_catalog_model(self, provider_id: str, model: str) -> dict[str, Any]:
        """Add one custom model id to a connected catalog provider key."""
        provider = self._catalog_provider(provider_id)
        if provider is None:
            raise ValueError("That provider is not in the catalog.")
        allow_custom = bool(provider.get("allow_custom_models")) or str(provider.get("id")) == "freellmapi"
        if not allow_custom:
            raise ValueError(
                f"{provider.get('name') or provider_id} does not accept custom model ids."
            )
        chosen = _normalise_models([model])[0]
        with self._lock:
            state = self._read()
            targets = [
                entry
                for entry in state["keys"]
                if not entry.get("custom")
                and entry.get("provider") == str(provider.get("id"))
            ]
            if not targets:
                raise ValueError(f"Connect {provider.get('name') or provider_id} first.")
            for entry in targets:
                custom_models = list(entry.get("custom_models") or [])
                if chosen not in custom_models:
                    custom_models.append(chosen)
                entry["custom_models"] = custom_models
            self._write(state)
        state, entries = self._entries()
        payload = self._catalog_provider_payload(provider, state, entries)
        return {
            "provider_id": str(provider.get("id") or ""),
            "provider": payload,
            "model": chosen,
            "model_count": int(payload.get("model_count") or 0),
            "message": f"Added {chosen} to {provider.get('name') or provider_id}.",
        }

    def test_catalog_provider(
        self, provider_id: str, *, model: str | None = None
    ) -> dict[str, Any]:
        provider = self._catalog_provider(provider_id)
        if provider is None:
            raise ValueError("That provider is not in the catalog.")
        name = str(provider.get("name") or provider_id)
        if provider.get("keyless"):
            if not self._keyless_enabled(str(provider.get("id"))):
                raise ValueError(f"Enable {name} first. It needs no key.")
            entry = self._keyless_entry(str(provider.get("id")))
            chosen_model = self._resolve_provider_model(provider, model)
            if not chosen_model:
                raise ValueError(f"{name} has no model configured yet.")
            outcome = self._run_provider_test(entry, provider, chosen_model)
        else:
            _, entries = self._entries()
            matches = [
                entry
                for entry in entries
                if not entry.get("custom")
                and entry.get("provider") == str(provider.get("id"))
            ]
            if not matches:
                raise ValueError(f"No key is saved for {name}.")
            entry = next(
                (
                    item
                    for item in matches
                    if item.get("status") not in {"invalid", "untested"}
                ),
                matches[0],
            )
            provider_key = str(provider.get("id") or "")
            try:
                self._ensure_live_models(
                    provider_key,
                    str(entry.get("api_key") or ""),
                    force=True,
                    base_url=str(entry.get("base_url") or "").strip() or None,
                )
            except Exception as exc:  # noqa: BLE001 - catalog refresh must not block test
                logger.warning("Could not refresh live models on test: %s", exc)
            override = str(entry.get("model") or "").strip() or None
            if not (model or "").strip() and override and self._saved_live_models(provider_key):
                override = None
            chosen_model = self._resolve_provider_model(
                provider, model or override, entry=entry
            )
            if not chosen_model:
                raise ValueError(f"{name} has no model configured yet.")
            outcome = self._run_provider_test(entry, provider, chosen_model)
        message = (
            f"{name} works. The key is in your pool."
            if outcome["worked"]
            else f"{name} failed the test: {outcome['error']}"
        )
        return self._catalog_action_result(provider, outcome, message=message)

    def enable_keyless_provider(self, provider_id: str) -> dict[str, Any]:
        provider = self._catalog_provider(provider_id)
        if provider is None:
            raise ValueError("That provider is not in the catalog.")
        name = str(provider.get("name") or provider_id)
        if not provider.get("keyless"):
            raise ValueError(f"{name} needs an API key. Paste one to connect it.")
        self._set_keyless_provider(str(provider.get("id")), True)
        outcome = {
            "worked": True,
            "error": None,
            "reply": None,
            "model": None,
            "latency_ms": 0,
            "tokens": 0,
        }
        return self._catalog_action_result(
            provider,
            outcome,
            message=f"{name} is enabled. It needs no key and is ready for auto-routing.",
        )

    # ------------------------------------------------------- role starting setup

    def _role_chain(
        self,
        task: str,
        state: Mapping[str, Any],
        entries: Sequence[Mapping[str, Any]],
        catalog: Sequence[Mapping[str, Any]],
    ) -> list[tuple[str, str]]:
        """Pick the best free models for one task from what this account has."""
        by_id = {
            str(item.get("id") or ""): item
            for item in catalog
            if str(item.get("id") or "")
        }

        def models_for(provider: str) -> list[str]:
            item = by_id.get(provider) or {}
            config = self._provider_config(provider) or {}
            models: list[str] = []
            sources: list[Sequence[Any]] = [
                item.get("models") or [],
                [
                    config.get("fast_model"),
                    config.get("smart_model"),
                    config.get("vision_model"),
                ],
                self._saved_live_models(provider),
            ]
            for source in sources:
                for name in source:
                    value = str(name or "").strip()
                    if value and value not in models:
                        models.append(value)
            for entry in entries:
                if str(entry.get("provider") or "") != provider or entry.get("custom"):
                    continue
                for name in entry.get("custom_models") or []:
                    value = str(name or "").strip()
                    if value and value not in models:
                        models.append(value)
            return models

        chain: list[tuple[str, str]] = []
        seen: set[tuple[str, str]] = set()

        def add(provider: str, model: str) -> None:
            provider_id = str(provider or "").strip().lower()
            model_id = str(model or "").strip()
            if not provider_id or not model_id or (provider_id, model_id) in seen:
                return
            if not self._provider_usable(provider_id, state, entries):
                return
            if model_id not in models_for(provider_id):
                return
            seen.add((provider_id, model_id))
            chain.append((provider_id, model_id))

        # The built-in task preferences first, limited to connected keys and
        # enabled keyless providers. Paid providers without a key never pass.
        for provider, model in routing_brain.TASK_PREFERENCES.get(task, []):
            add(provider, model)
            if len(chain) >= 8:
                break

        # Keyless fallbacks cover a brand-new account with no keys yet.
        for item in catalog:
            if len(chain) >= 8:
                break
            if not item.get("keyless"):
                continue
            provider_id = str(item.get("id") or "")
            if not provider_id or not self._keyless_enabled(provider_id, state):
                continue
            config = self._provider_config(provider_id) or {}
            if task in {"coding", "website", "research", "reasoning"}:
                preferred = [config.get("smart_model"), config.get("fast_model")]
            else:
                preferred = [config.get("fast_model"), config.get("smart_model")]
            for model in preferred:
                add(provider_id, str(model or ""))
                if len(chain) >= 8:
                    break
        return chain[:8]

    def apply_role_setup(self, role: str) -> dict[str, Any]:
        """Turn on keyless providers and set free task chains for one role.

        Only keyless providers are enabled. Keyed providers are used only when
        the account already has a working key. No paid provider is enabled and
        no signup is started here.
        """
        role_id = (role or "").strip().lower()
        if role_id not in routing_brain.ROLE_TASKS:
            raise ValueError("Choose Builder, Caller, or Both.")
        catalog = omniroute_catalog.effective_catalog(self.catalog_file)
        keyless_ids = [
            str(item.get("id") or "")
            for item in catalog
            if item.get("keyless") and str(item.get("id") or "")
        ]
        with self._lock:
            state = self._read()
            current = self._keyless_providers(state)
            disabled = self._disabled_keyless_providers(state)
            for provider_id in keyless_ids:
                if provider_id not in current:
                    current.append(provider_id)
                disabled = [item for item in disabled if item != provider_id]
            state["keyless_providers"] = current
            state["keyless_disabled"] = disabled
            state["mode"] = "task"
            self._write(state)
        state, entries = self._entries()
        combos = dict(state.get("combos") or {})
        role_tasks = routing_brain.ROLE_TASKS[role_id]
        # A role change replaces the starting chains for the other roles, so a
        # Caller does not keep the Builder chains from an earlier choice.
        other_role_tasks = {
            task
            for tasks_for_role in routing_brain.ROLE_TASKS.values()
            for task in tasks_for_role
            if task not in role_tasks
        }
        for task in other_role_tasks:
            combos.pop(task, None)
        tasks: dict[str, list[dict[str, str]]] = {}
        for task in role_tasks:
            chain = self._role_chain(task, state, entries, catalog)
            if not chain:
                continue
            rows = [{"provider": provider, "model": model} for provider, model in chain]
            combos[task] = rows
            tasks[task] = rows
        with self._lock:
            fresh = self._read()
            fresh["combos"] = combos
            fresh["mode"] = "task"
            fresh["role_setup"] = role_id
            self._write(fresh)
        return {
            "role": role_id,
            "label": routing_brain.ROLE_LABELS.get(role_id, role_id),
            "keyless_enabled": keyless_ids,
            "tasks": tasks,
        }

    # ------------------------------------------------------------- Link all

    @staticmethod
    def _link_all_state(state: Mapping[str, Any]) -> dict[str, Any]:
        raw = state.get("link_all") if isinstance(state, Mapping) else None
        skipped: list[str] = []
        errors: dict[str, str] = {}
        if isinstance(raw, Mapping):
            raw_skipped = raw.get("skipped")
            if isinstance(raw_skipped, list):
                for item in raw_skipped:
                    value = str(item or "").strip().lower()
                    if value and value not in skipped:
                        skipped.append(value)
            raw_errors = raw.get("errors")
            if isinstance(raw_errors, Mapping):
                for key, value in raw_errors.items():
                    provider = str(key or "").strip().lower()
                    message = str(value or "").strip()
                    if provider and message:
                        errors[provider] = message[:500]
        return {"skipped": skipped, "errors": errors}

    def _write_link_all(self, link_all: Mapping[str, Any]) -> None:
        with self._lock:
            state = self._read()
            state["link_all"] = {
                "skipped": list(link_all.get("skipped") or []),
                "errors": dict(link_all.get("errors") or {}),
            }
            self._write(state)

    def get_link_all_status(self) -> dict[str, Any]:
        """Per-provider Link all progress from the real pool state."""
        from app.services import link_all

        state, entries = self._entries()
        link_state = self._link_all_state(state)
        skipped = set(link_state["skipped"])
        errors = dict(link_state["errors"])
        catalog = omniroute_catalog.effective_catalog(self.catalog_file)
        by_id = {
            str(item.get("id") or ""): item
            for item in catalog
            if str(item.get("id") or "")
        }
        steps: list[dict[str, Any]] = []
        counts = {"linked": 0, "needs_key": 0, "skipped": 0, "error": 0}
        for spec in link_all.LINK_PROVIDERS:
            provider_id = str(spec["id"])
            provider = by_id.get(provider_id) or {
                "id": provider_id,
                "name": spec["name"],
                "tier": "free",
                "keyless": False,
            }
            state_name, entry, last_error = self._provider_state(provider, state, entries)
            if state_name == "connected":
                step_status = "linked"
                message = "Linked and tested." if entry is not None else "Connected."
            elif provider_id in errors:
                step_status = "error"
                message = errors[provider_id]
            elif state_name == "error":
                step_status = "error"
                message = last_error or "The last test failed."
            elif provider_id in skipped:
                step_status = "skipped"
                message = "Skipped. You can retry this step any time."
            else:
                step_status = "needs_key"
                message = str(spec.get("description") or "")
            counts[step_status] += 1
            masked_key = None
            if entry is not None and not provider.get("keyless"):
                masked_key = self._sanitize(dict(entry)).get("masked_key")
            steps.append(
                {
                    "id": provider_id,
                    "name": str(spec.get("name") or provider.get("name") or provider_id),
                    "method": str(spec.get("method") or "key_page"),
                    "status": step_status,
                    "key_url": str(spec.get("key_url") or provider.get("key_url") or ""),
                    "description": str(spec.get("description") or ""),
                    "message": message,
                    "masked_key": masked_key,
                    "connected_keys": int(len([
                        item
                        for item in entries
                        if not item.get("custom")
                        and item.get("provider") == provider_id
                    ])),
                    "last_error": message if step_status == "error" else None,
                }
            )
        return {
            "steps": steps,
            "counts": counts,
            "total": len(steps),
            "oauth": {
                "openrouter": {
                    "ready": True,
                    "callback_path": "/api/router/link-all/oauth/openrouter/callback",
                    "note": "OpenRouter OAuth PKCE needs no client id or secret.",
                }
            },
        }

    def skip_link_provider(self, provider_id: str) -> dict[str, Any]:
        from app.services import link_all

        provider = (provider_id or "").strip().lower()
        if provider not in link_all.LINK_PROVIDER_MAP:
            raise ValueError("That provider is not in Link all.")
        state, _ = self._entries()
        link_state = self._link_all_state(state)
        if provider not in link_state["skipped"]:
            link_state["skipped"].append(provider)
        link_state["errors"].pop(provider, None)
        self._write_link_all(link_state)
        return self.get_link_all_status()

    def mark_link_error(self, provider_id: str, message: str) -> None:
        from app.services import link_all

        provider = (provider_id or "").strip().lower()
        if provider not in link_all.LINK_PROVIDER_MAP:
            return
        state, _ = self._entries()
        link_state = self._link_all_state(state)
        link_state["skipped"] = [item for item in link_state["skipped"] if item != provider]
        link_state["errors"][provider] = (message or "The last attempt failed.")[:500]
        self._write_link_all(link_state)

    def clear_link_error(self, provider_id: str) -> None:
        from app.services import link_all

        provider = (provider_id or "").strip().lower()
        if provider not in link_all.LINK_PROVIDER_MAP:
            return
        state, _ = self._entries()
        link_state = self._link_all_state(state)
        link_state["skipped"] = [item for item in link_state["skipped"] if item != provider]
        link_state["errors"].pop(provider, None)
        self._write_link_all(link_state)

    def complete_link_key(
        self, provider_id: str, api_key: str, *, label: str | None = None
    ) -> dict[str, Any]:
        """Add a key from a Link all step, test it, and update its progress."""
        from app.services import link_all

        provider = (provider_id or "").strip().lower()
        spec = link_all.LINK_PROVIDER_MAP.get(provider)
        if spec is None:
            raise ValueError("That provider is not in Link all.")
        result = self.connect_catalog_provider(
            provider,
            api_key,
            label=label or f"{spec['name']} (Link all)",
        )
        if result.get("worked"):
            self.clear_link_error(provider)
        else:
            self.mark_link_error(
                provider,
                str(result.get("error") or result.get("message") or "The key failed the test."),
            )
        return {"action": result, "link_all": self.get_link_all_status()}

    def retry_link_provider(self, provider_id: str) -> dict[str, Any]:
        """Clear skip/error and re-test a saved key when one exists."""
        from app.services import link_all

        provider = (provider_id or "").strip().lower()
        if provider not in link_all.LINK_PROVIDER_MAP:
            raise ValueError("That provider is not in Link all.")
        self.clear_link_error(provider)
        status = self.get_link_all_status()
        step = next((item for item in status["steps"] if item["id"] == provider), None)
        if step and step["connected_keys"] > 0:
            try:
                result = self.test_catalog_provider(provider)
            except (ValueError, RouterError) as exc:
                self.mark_link_error(provider, str(exc))
            else:
                if result.get("worked"):
                    self.clear_link_error(provider)
                else:
                    self.mark_link_error(
                        provider,
                        str(result.get("error") or result.get("message") or "The key failed the test."),
                    )
            status = self.get_link_all_status()
        return status

    def remove_catalog_provider(self, provider_id: str) -> dict[str, Any]:
        provider = self._catalog_provider(provider_id)
        if provider is None:
            raise ValueError("That provider is not in the catalog.")
        provider_key = str(provider.get("id"))
        is_keyless = bool(provider.get("keyless"))
        with self._lock:
            state = self._read()
            before = len(state["keys"])
            state["keys"] = [
                entry
                for entry in state["keys"]
                if entry.get("custom") or entry.get("provider") != provider_key
            ]
            removed_keys = before - len(state["keys"])
            keyless = self._keyless_providers(state)
            disabled = self._disabled_keyless_providers(state)
            was_explicit = provider_key in keyless
            was_fallback = (
                provider_key == "pollinations"
                and self.keyless
                and provider_key not in disabled
            )
            disabled_keyless = False
            changed_keyless = False
            if is_keyless:
                if was_explicit:
                    keyless = [item for item in keyless if item != provider_key]
                    changed_keyless = True
                if provider_key not in disabled:
                    disabled.append(provider_key)
                    changed_keyless = True
                disabled_keyless = was_explicit or was_fallback
            state["keyless_providers"] = keyless
            state["keyless_disabled"] = disabled
            if removed_keys or changed_keyless:
                self._write(state)
        state, entries = self._entries()
        payload = self._catalog_provider_payload(provider, state, entries)
        name = str(provider.get("name") or provider_id)
        message = f"Removed {name} from this account."
        if payload["state"] == "connected":
            message = f"Removed saved keys for {name}. A read-only .env key is still active."
        return {
            "provider_id": provider_key,
            "provider": payload,
            "removed_keys": removed_keys,
            "disabled_keyless": disabled_keyless,
            "message": message,
        }

    def delete_catalog_provider_key(
        self, provider_id: str, key_id: str
    ) -> dict[str, Any]:
        """Remove one key for a provider and leave its other keys untouched."""
        provider = self._catalog_provider(provider_id)
        if provider is None:
            raise ValueError("That provider is not in the catalog.")
        provider_key = str(provider.get("id") or provider_id)
        with self._lock:
            state = self._read()
            target = next(
                (
                    entry
                    for entry in state["keys"]
                    if entry.get("id") == key_id
                    and not entry.get("custom")
                    and entry.get("provider") == provider_key
                ),
                None,
            )
            if target is None:
                raise ValueError("That key is not saved for this provider.")
            state["keys"] = [
                entry for entry in state["keys"] if entry.get("id") != key_id
            ]
            self._write(state)
        state, entries = self._entries()
        payload = self._catalog_provider_payload(provider, state, entries)
        left = int(payload.get("connected_keys") or 0)
        message = (
            f"Removed one saved key for {provider.get('name') or provider_key}. "
            f"{left} key(s) left."
        )
        return {
            "provider_id": provider_key,
            "provider": payload,
            "removed_keys": 1,
            "message": message,
        }

    def sync_omniroute_provider_catalog(self) -> dict[str, Any]:
        return omniroute_catalog.sync_omniroute_catalog(self.catalog_file)

    def apply_omniroute_provider_updates(
        self, ids: list[str] | None = None
    ) -> dict[str, Any]:
        return omniroute_catalog.apply_omniroute_updates(self.catalog_file, ids)

    # ------------------------------------------------------ task model chains

    def _saved_combos(self, state: Mapping[str, Any]) -> dict[str, list[tuple[str, str]]]:
        raw = state.get("combos") if isinstance(state, Mapping) else None
        combos: dict[str, list[tuple[str, str]]] = {}
        if not isinstance(raw, Mapping):
            return combos
        for task, entries in raw.items():
            task_id = str(task or "").strip().lower()
            if task_id not in routing_brain.TASKS or not isinstance(entries, list):
                continue
            chain: list[tuple[str, str]] = []
            seen: set[tuple[str, str]] = set()
            for entry in entries:
                if not isinstance(entry, Mapping):
                    continue
                provider = str(entry.get("provider") or "").strip().lower()
                model = str(entry.get("model") or "").strip()
                if not provider or not model or (provider, model) in seen:
                    continue
                seen.add((provider, model))
                chain.append((provider, model))
            if chain:
                combos[task_id] = chain[:20]
        return combos

    def _provider_usable(
        self,
        provider: str,
        state: Mapping[str, Any],
        entries: Sequence[Mapping[str, Any]],
    ) -> bool:
        provider = (provider or "").strip().lower()
        catalog_entry = self._catalog_provider(provider)
        if provider == "pollinations" or (catalog_entry and catalog_entry.get("keyless")):
            return self._keyless_enabled(provider, state)
        return any(
            str(entry.get("provider") or "") == provider
            and entry.get("status") not in {"invalid", "untested"}
            and not self._custom_unreachable_reason(entry)
            and bool(entry.get("verified", True))
            for entry in entries
        )

    def _combo_options(
        self,
        state: Mapping[str, Any] | None = None,
        entries: Sequence[Mapping[str, Any]] | None = None,
    ) -> list[dict[str, Any]]:
        """Every keyed model a person can place in a task chain."""
        if state is None or entries is None:
            state, entries = self._entries()
        options: dict[tuple[str, str], dict[str, Any]] = {}

        def add(provider: str, model: str, name: str | None = None) -> None:
            provider_id = str(provider or "").strip().lower()
            model_id = str(model or "").strip()
            if not provider_id or not model_id or provider_id in {"custom", "pollinations"}:
                return
            catalog_entry = self._catalog_provider(provider_id)
            if catalog_entry is not None and catalog_entry.get("keyless"):
                return
            config = self._provider_config(provider_id) or {}
            provider_name = str(
                name
                or config.get("name")
                or (catalog_entry or {}).get("name")
                or provider_id
            )
            key = (provider_id, model_id)
            if key not in options:
                options[key] = {
                    "provider": provider_id,
                    "provider_name": provider_name,
                    "model": model_id,
                    "connected": self._provider_usable(provider_id, state, entries),
                }

        for catalog_entry in omniroute_catalog.effective_catalog(self.catalog_file):
            if catalog_entry.get("keyless"):
                continue
            provider_id = str(catalog_entry.get("id") or "")
            for model in catalog_entry.get("models") or []:
                add(provider_id, str(model))
            for field in ("fast_model", "smart_model", "vision_model"):
                add(provider_id, str(catalog_entry.get(field) or ""))
            for model in self._saved_live_models(provider_id):
                add(provider_id, model)
        for provider_id, config in PROVIDER_CONFIGS.items():
            if provider_id in {"custom", "pollinations"}:
                continue
            entry = self._catalog_provider(provider_id)
            if entry is not None and entry.get("keyless"):
                continue
            for field in ("fast_model", "smart_model", "vision_model", "audio_model", "video_model"):
                add(provider_id, str(config.get(field) or ""))
            for model in self._saved_live_models(provider_id):
                add(provider_id, model)
        for entry in entries:
            if not entry.get("custom"):
                provider_id = str(entry.get("provider") or "").strip().lower()
                for model in entry.get("custom_models") or []:
                    add(provider_id, str(model))
                continue
            provider_id = str(entry.get("provider") or "")
            provider_name = str(entry.get("provider_name") or entry.get("label") or provider_id)
            for model in _models_from_entry(dict(entry)):
                add(provider_id, model, provider_name)
            add(provider_id, str(entry.get("selected_model") or ""), provider_name)
            add(provider_id, str(entry.get("model") or ""), provider_name)
        return list(options.values())

    def _combo_chain_payload(
        self,
        chain: Sequence[tuple[str, str]],
        state: Mapping[str, Any],
        entries: Sequence[Mapping[str, Any]],
    ) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for provider, model in chain:
            catalog_entry = self._catalog_provider(provider)
            config = self._provider_config(provider) or {}
            custom = next(
                (
                    entry
                    for entry in entries
                    if entry.get("custom") and str(entry.get("provider") or "") == provider
                ),
                None,
            )
            provider_name = str(
                (custom or {}).get("provider_name")
                or (custom or {}).get("label")
                or config.get("name")
                or (catalog_entry or {}).get("name")
                or provider
            )
            connected = self._provider_usable(provider, state, entries)
            available = False
            if connected:
                if custom is not None:
                    available = model in _models_from_entry(dict(custom)) or model == str(
                        custom.get("selected_model") or ""
                    )
                else:
                    sample = next(
                        (
                            entry
                            for entry in entries
                            if str(entry.get("provider") or "") == provider
                            and entry.get("status") not in {"invalid", "untested"}
                        ),
                        None,
                    )
                    config_for_provider = self._provider_config(provider)
                    if config_for_provider is not None:
                        available = model in self._available_chat_models(
                            provider, sample, config_for_provider
                        )
            rows.append(
                {
                    "provider": provider,
                    "provider_name": provider_name,
                    "model": model,
                    "connected": connected,
                    "available": available,
                }
            )
        return rows

    def get_task_combos(self) -> dict[str, Any]:
        """Per-task custom model chains plus the models a person can add."""
        state, entries = self._entries()
        saved = self._saved_combos(state)
        options = self._combo_options(state, entries)
        tasks: list[dict[str, Any]] = []
        for task_id in routing_brain.TASKS:
            defaults = list(routing_brain.TASK_PREFERENCES.get(task_id, []))
            custom_chain = saved.get(task_id, [])
            effective = custom_chain if custom_chain else defaults
            info = routing_brain.TASK_INFO.get(task_id, {})
            tasks.append(
                {
                    "id": task_id,
                    "label": str(info.get("label") or task_id),
                    "detail": str(info.get("detail") or ""),
                    "customized": bool(custom_chain),
                    "chain": self._combo_chain_payload(effective, state, entries),
                    "default_chain": self._combo_chain_payload(defaults, state, entries),
                }
            )
        return {"tasks": tasks, "options": options}

    def set_task_combo(self, task: str, chain: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
        """Save an ordered list of models to try first for one task."""
        task_id = (task or "").strip().lower()
        if task_id not in routing_brain.TASKS:
            raise ValueError(f"Unknown task “{task}”. Use one of: {', '.join(routing_brain.TASKS)}.")
        if not isinstance(chain, list) or len(chain) > 20:
            raise ValueError("A task chain must be a list with 20 models or fewer.")
        state, entries = self._entries()
        allowed = {
            (str(item["provider"]), str(item["model"]))
            for item in self._combo_options(state, entries)
        }
        for provider, model in routing_brain.TASK_PREFERENCES.get(task_id, []):
            allowed.add((provider, model))
        # Enabled keyless providers can be part of a saved chain too, so a
        # role's starting setup stays editable in the task model list.
        for provider_id in self._keyless_providers(state):
            if not self._keyless_enabled(provider_id, state):
                continue
            provider_def = self._catalog_provider(provider_id)
            if not provider_def or not provider_def.get("keyless"):
                continue
            for model in provider_def.get("models") or []:
                allowed.add((provider_id, str(model)))
            for field in ("fast_model", "smart_model"):
                value = str(provider_def.get(field) or "").strip()
                if value:
                    allowed.add((provider_id, value))
        clean: list[dict[str, str]] = []
        seen: set[tuple[str, str]] = set()
        for item in chain:
            if not isinstance(item, Mapping):
                raise ValueError("Each chain step needs a provider and a model.")
            provider = str(item.get("provider") or "").strip().lower()
            model = str(item.get("model") or "").strip()
            if not provider or not model or (provider, model) not in allowed:
                raise ValueError(f"Unknown model “{model}” for provider “{provider}”.")
            if (provider, model) in seen:
                continue
            seen.add((provider, model))
            clean.append({"provider": provider, "model": model})
        with self._lock:
            fresh = self._read()
            combos = dict(fresh.get("combos") or {})
            if clean:
                combos[task_id] = clean
            else:
                combos.pop(task_id, None)
            fresh["combos"] = combos
            self._write(fresh)
        return self.get_task_combos()

    def reset_task_combo(self, task: str) -> dict[str, Any]:
        return self.set_task_combo(task, [])

    # ------------------------------------------------- OpenAI model catalog

    def known_model_providers(self) -> dict[str, list[str]]:
        """Map every known model id to the providers that can serve it."""
        mapping: dict[str, list[str]] = {}

        def add(provider: str, model: Any) -> None:
            provider_id = str(provider or "").strip().lower()
            model_id = str(model or "").strip()
            if not provider_id or not model_id:
                return
            bucket = mapping.setdefault(model_id, [])
            if provider_id not in bucket:
                bucket.append(provider_id)

        catalog = omniroute_catalog.effective_catalog(self.catalog_file)
        for entry in catalog:
            provider_id = str(entry.get("id") or "")
            for model in entry.get("models") or []:
                add(provider_id, model)
            for field in ("fast_model", "smart_model", "vision_model"):
                add(provider_id, entry.get(field))
            for model in self._saved_live_models(provider_id):
                add(provider_id, model)
        for provider_id, config in PROVIDER_CONFIGS.items():
            if provider_id == "custom":
                continue
            for field in (
                "fast_model",
                "smart_model",
                "vision_model",
                "audio_model",
                "video_model",
            ):
                add(provider_id, config.get(field))
        for provider_id, models in free_catalog.DEFAULT_FREE_MODELS.items():
            for model in models:
                add(provider_id, model)
        for provider_id, models in free_catalog.DEFAULT_VISION_MODELS.items():
            for model in models:
                add(provider_id, model)
        _state, entries = self._entries()
        for entry in entries:
            provider_id = str(entry.get("provider") or "")
            for model in _models_from_entry(entry):
                add(provider_id, model)
            for model in entry.get("custom_models") or []:
                add(provider_id, model)
            add(provider_id, entry.get("model"))
            add(provider_id, entry.get("selected_model"))
        return mapping

    def model_known(self, model_id: str) -> bool:
        wanted = (model_id or "").strip()
        if not wanted:
            return False
        return wanted in self.known_model_providers()

    def openai_models(self) -> list[dict[str, Any]]:
        """Rows for GET /v1/models: auto first, then every known model id."""
        created = int(time.time())
        rows: list[dict[str, Any]] = [
            {
                "id": "auto",
                "object": "model",
                "created": created,
                "owned_by": "nexusroute",
            }
        ]
        for model_id, providers in self.known_model_providers().items():
            rows.append(
                {
                    "id": model_id,
                    "object": "model",
                    "created": created,
                    "owned_by": providers[0] if providers else "nexusroute",
                }
            )
        return rows

    # ------------------------------------------------------------- completion

    def chat(
        self,
        messages: Sequence[Mapping[str, Any]],
        mode: str | None = None,
        *,
        compress: bool = True,
        stream: bool = False,
        tools: Sequence[Mapping[str, Any]] | None = None,
        requested_model: str | None = None,
        meta: dict[str, Any] | None = None,
        source: str = "router",
        api_key_id: str | None = None,
        compression_hint: Mapping[str, Any] | None = None,
        max_tokens: int | None = None,
        work_level: str | None = None,
    ) -> dict[str, Any] | Iterator[str]:
        """Answer a conversation. Set ``stream=True`` to get text chunks."""
        if not messages:
            raise RouterError("There is nothing to send to the model.")

        log_meta = meta if meta is not None else {}
        log_meta.update(
            {
                "source": source or "router",
                "api_key_id": api_key_id,
                "stream": bool(stream),
                "started": time.time(),
                "attempts": 0,
                "provider": "",
                "provider_name": "",
                "model": "",
                "tokens_in": 0,
                "tokens_out": 0,
            }
        )
        from app.services.account_dials import route_preferences

        work_prefs = route_preferences(work_level)
        log_meta["work_level"] = work_prefs["work_level"]
        log_meta["model_tier"] = work_prefs["model_tier"]
        log_meta["reasoning_effort"] = work_prefs["reasoning_effort"]
        log_meta["work_reason"] = work_prefs["reason"]
        original_messages: list[dict[str, Any]] = [dict(message) for message in messages]
        prepared = original_messages
        decision = routing_brain.classify_task(messages, tools=bool(tools))
        log_meta["task"] = str(decision.get("task") or "quick_chat")
        log_meta["task_label"] = str(decision.get("label") or "")
        compression: dict[str, Any] | None = None
        if compress:
            level = token_compressor.pick_compression_level(
                prepared,
                task=str(decision.get("task") or ""),
                has_tools=bool(tools),
            )
            prepared, compression = token_compressor.compress_conversation(
                prepared,
                task=str(decision.get("task") or ""),
                level=level,
            )
        elif compression_hint is not None:
            compression = dict(compression_hint)
        log_meta["compression"] = compression or {}

        if stream:
            stream_started = float(log_meta["started"])

            def run_stream() -> Iterator[str]:
                chunks_text: list[str] = []
                try:
                    if compression is None or prepared == original_messages:
                        for chunk in self._stream_chat(
                            prepared,
                            mode,
                            decision,
                            requested_model=requested_model,
                            meta=log_meta,
                            max_tokens=max_tokens,
                            work_level=work_prefs["work_level"],
                        ):
                            chunks_text.append(chunk)
                            yield chunk
                    else:
                        yielded = False
                        try:
                            for chunk in self._stream_chat(
                                prepared,
                                mode,
                                decision,
                                requested_model=requested_model,
                                meta=log_meta,
                                max_tokens=max_tokens,
                                work_level=work_prefs["work_level"],
                            ):
                                yielded = True
                                chunks_text.append(chunk)
                                yield chunk
                        except RouterError:
                            if yielded:
                                raise
                            fallback_compression = token_compressor.fallback_stats(compression)
                            log_meta["compression"] = fallback_compression or {}
                            log_meta["attempts"] = 0
                            for chunk in self._stream_chat(
                                original_messages,
                                mode,
                                decision,
                                requested_model=requested_model,
                                meta=log_meta,
                                max_tokens=max_tokens,
                                work_level=work_prefs["work_level"],
                            ):
                                yielded = True
                                chunks_text.append(chunk)
                                yield chunk
                except RouterError as exc:
                    log_meta["latency_ms"] = int((time.time() - stream_started) * 1000)
                    self._log_request_result(log_meta, status="error", error=str(exc))
                    raise
                except GeneratorExit:
                    log_meta["latency_ms"] = int((time.time() - stream_started) * 1000)
                    self._log_request_result(
                        log_meta, status="error", error="The client closed the stream."
                    )
                    raise
                else:
                    text = "".join(chunks_text)
                    usage = _extract_usage({}, messages=original_messages, reply_text=text)
                    log_meta["tokens_in"] = int(usage["prompt_tokens"])
                    log_meta["tokens_out"] = int(usage["completion_tokens"])
                    log_meta["latency_ms"] = int((time.time() - stream_started) * 1000)
                    self._log_request_result(log_meta, status="success")

            return run_stream()

        try:
            result = self._chat_attempts(
                prepared,
                mode,
                "chat",
                tools=tools,
                decision=decision,
                requested_model=requested_model,
                meta=log_meta,
                max_tokens=max_tokens,
                work_level=work_prefs["work_level"],
            )
        except RouterError as exc:
            if compression is None or prepared == original_messages:
                log_meta["latency_ms"] = int((time.time() - float(log_meta["started"])) * 1000)
                self._log_request_result(log_meta, status="error", error=str(exc))
                raise
            # Fail open: retry the original conversation once when compression
            # is what made the request fail.
            compression = token_compressor.fallback_stats(compression)
            log_meta["compression"] = compression or {}
            log_meta["attempts"] = 0
            try:
                result = self._chat_attempts(
                    original_messages,
                    mode,
                    "chat",
                    tools=tools,
                    decision=decision,
                    requested_model=requested_model,
                    meta=log_meta,
                    max_tokens=max_tokens,
                    work_level=work_prefs["work_level"],
                )
            except RouterError as final_exc:
                log_meta["latency_ms"] = int((time.time() - float(log_meta["started"])) * 1000)
                self._log_request_result(log_meta, status="error", error=str(final_exc))
                raise
        if compression is not None:
            result["compression"] = compression
        routing = result.get("routing")
        if isinstance(routing, dict):
            routing.update(
                {
                    "work_level": work_prefs["work_level"],
                    "model_tier": work_prefs["model_tier"],
                    "reasoning_effort": work_prefs["reasoning_effort"],
                    "work_reason": work_prefs["reason"],
                }
            )
        result["work_level"] = work_prefs["work_level"]
        result["model_tier"] = work_prefs["model_tier"]
        result["reasoning_effort"] = work_prefs["reasoning_effort"]
        result["work_reason"] = work_prefs["reason"]
        log_meta["compression"] = compression or {}
        log_meta.update(
            {
                "provider": result.get("provider") or "",
                "provider_name": result.get("provider_name") or "",
                "model": result.get("model") or "",
                "tokens_in": int(result.get("tokens_in") or 0),
                "tokens_out": int(result.get("tokens_out") or 0),
                "latency_ms": int(result.get("latency_ms") or 0),
            }
        )
        self._log_request_result(log_meta, status="success")
        return result

    def vision(
        self,
        prompt: str,
        image_paths_or_urls: Sequence[str],
        mode: str | None = None,
        *,
        compress: bool = True,
    ) -> dict[str, Any]:
        """Ask a vision model about images, screenshots or photo URLs."""
        images = [str(item).strip() for item in image_paths_or_urls if str(item).strip()]
        if not images:
            raise RouterError("Add at least one image for the vision model.")
        if not (prompt or "").strip():
            raise RouterError("Add a question about the image.")

        # The vision prompt is the newest user text, so compression leaves it
        # exactly as written.
        content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
        for image in images:
            content.append({"type": "image_url", "image_url": {"url": self._image_source(image)}})

        # The newest user text is never shortened, so there is no separate
        # compression pass for a one-shot vision prompt.
        _ = compress
        return self.vision_chat([{"role": "user", "content": content}], mode)

    def vision_chat(
        self,
        messages: Sequence[Mapping[str, Any]],
        mode: str | None = None,
        *,
        max_tokens: int | None = None,
        requested_model: str | None = None,
    ) -> dict[str, Any]:
        """Route a conversation that already carries image blocks.

        `vision()` is the one-shot helper; this keeps the chat history and the
        system prompt while still selecting a vision-capable model.
        """
        if not messages:
            raise RouterError("There is nothing to send to the model.")
        decision = {
            "task": "vision",
            "label": routing_brain.TASK_INFO["vision"]["label"],
            "reason": "image in the request",
            "scores": {"vision": 10},
            "duration_ms": 0.0,
        }
        started = time.time()
        log_meta: dict[str, Any] = {
            "source": "router",
            "task": "vision",
            "task_label": str(decision["label"]),
            "started": started,
            "attempts": 0,
            "provider": "",
            "provider_name": "",
            "model": "",
            "tokens_in": 0,
            "tokens_out": 0,
        }
        try:
            result = self._chat_attempts(
                [dict(message) for message in messages],
                mode,
                "vision",
                decision=decision,
                meta=log_meta,
                requested_model=requested_model,
                max_tokens=max_tokens,
            )
        except RouterError as exc:
            log_meta["latency_ms"] = int((time.time() - started) * 1000)
            self._log_request_result(log_meta, status="error", error=str(exc))
            raise
        log_meta.update(
            {
                "provider": result.get("provider") or "",
                "provider_name": result.get("provider_name") or "",
                "model": result.get("model") or "",
                "tokens_in": int(result.get("tokens_in") or 0),
                "tokens_out": int(result.get("tokens_out") or 0),
                "latency_ms": int(result.get("latency_ms") or 0),
            }
        )
        self._log_request_result(log_meta, status="success")
        return result

    def video_or_audio(
        self, prompt: str, media_path: str | Path, mode: str = "smart"
    ) -> dict[str, Any]:
        """Describe or answer questions about a video or an audio recording."""
        path = Path(media_path)
        if not path.is_file():
            raise RouterError(f"The media file {path.name} was not found.")
        suffix = path.suffix.lower()

        if suffix in AUDIO_SUFFIXES:
            transcript = self.transcribe_audio(path)
            if not transcript["text"].strip():
                raise RouterError("The audio file produced no speech to read.")
            question = (prompt or "").strip() or "Summarise what is said."
            message = (
                f"{question}\n\nTranscript of the audio recording:\n"
                f"{transcript['text']}"
            )
            result = self._chat_attempts(
                [{"role": "user", "content": message}], mode, "chat"
            )
            result["media"] = "audio"
            result["transcript"] = transcript["text"]
            result["transcription_model"] = transcript["model"]
            return result

        if suffix in VIDEO_SUFFIXES:
            return self._describe_video(prompt, path, mode)

        raise RouterError(
            f"Unsupported media type “{suffix or 'unknown'}”. "
            "Use mp4, mov, mp3, wav, m4a or a similar format."
        )

    def transcribe_audio(self, media_path: str | Path) -> dict[str, Any]:
        """Speech to text through Groq Whisper (or another audio key)."""
        path = Path(media_path)
        if not path.is_file():
            raise RouterError(f"The audio file {path.name} was not found.")

        mime = mimetypes.guess_type(path.name)[0] or "audio/mpeg"
        last_error: str | None = None
        for entry, config, model, _allow_open in self._candidates(None, "audio")[1]:
            status, data, detail = self._post_audio(
                entry["provider"], self._base_url(entry, config), entry["api_key"], model, path, mime
            )
            if self._handle_failure(entry, status, detail):
                last_error = detail
                continue
            text = ""
            if isinstance(data, dict) and isinstance(data.get("text"), str):
                text = data["text"].strip()
            if not text:
                last_error = f"{config['name']} returned no transcript."
                continue
            self._record_success(entry, 0, 0, entry["provider"])
            return {
                "text": text,
                "provider": entry["provider"],
                "provider_name": config["name"],
                "model": model,
            }

        raise RouterError(
            "No key could transcribe that audio. "
            f"Last error: {last_error or 'unknown error.'}"
        )

    def generate_image(
        self,
        prompt: str,
        width: int = 1024,
        height: int = 1024,
        model: str = "flux",
    ) -> dict[str, Any]:
        """Create an image with Pollinations, which needs no key and costs nothing."""
        text = (prompt or "").strip()
        if not text:
            raise RouterError("Describe the image you want.")
        width = max(256, min(int(width), 1536))
        height = max(256, min(int(height), 1536))

        # safe="" keeps slashes inside the prompt instead of creating new path
        # segments, which the service treats as a different image.
        url = f"https://image.pollinations.ai/prompt/{quote(text, safe='')}"
        try:
            response = httpx.get(
                url,
                params={
                    "width": width,
                    "height": height,
                    "model": model,
                    "nologo": "true",
                },
                timeout=max(self.timeout_seconds, 60.0),
            )
        except httpx.TimeoutException as exc:
            raise RouterError("The image service did not answer in time.") from exc
        except httpx.HTTPError as exc:
            raise RouterError(
                f"Could not reach the image service: {exc.__class__.__name__}."
            ) from exc

        content_type = response.headers.get("content-type", "").split(";")[0].strip()
        if response.status_code >= 400 or not response.content:
            raise RouterError(f"The image service returned {response.status_code}.")
        if not content_type.startswith("image/"):
            raise RouterError("The image service did not return an image.")

        return {
            "image_bytes": response.content,
            "mime_type": content_type,
            "provider": "pollinations",
            "provider_name": "Pollinations",
            "model": model,
            "prompt": text,
        }

    # ------------------------------------------------------------------ routing

    def _provider_choices(self, keys: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
        choices: list[dict[str, Any]] = []
        for provider, config in PROVIDER_CONFIGS.items():
            if provider == "pollinations" or provider == "custom":
                continue
            catalog_entry = self._catalog_provider(provider)
            if catalog_entry and catalog_entry.get("keyless"):
                continue
            item = {"id": provider, "name": config["name"], "custom": False, "models": []}
            if catalog_entry and catalog_entry.get("name"):
                item["name"] = str(catalog_entry["name"])
            choices.append(item)
        known = {choice["id"] for choice in choices}
        for catalog_entry in omniroute_catalog.effective_catalog(self.catalog_file):
            provider = str(catalog_entry.get("id") or "")
            if not provider or provider in known or catalog_entry.get("keyless"):
                continue
            choices.append(
                {
                    "id": provider,
                    "name": str(catalog_entry.get("name") or provider),
                    "custom": False,
                    "models": list(catalog_entry.get("models") or []),
                }
            )
            known.add(provider)
        if "custom" not in known:
            choices.append(
                {
                    "id": "custom",
                    "name": PROVIDER_CONFIGS["custom"]["name"],
                    "custom": True,
                    "models": [],
                }
            )
            known.add("custom")
        for key in keys:
            provider = str(key.get("provider") or "")
            if not key.get("custom") or provider in known:
                continue
            choices.append(
                {
                    "id": provider,
                    "name": key["provider_name"],
                    "custom": True,
                    "models": list(key.get("models") or []),
                }
            )
            known.add(provider)
        return choices

    def _config_for(
        self, entry: Mapping[str, Any]
    ) -> dict[str, Any] | None:
        if entry.get("custom"):
            models = _models_from_entry(entry)
            selected = str(entry.get("selected_model") or "").strip()
            first = selected if selected in models else (models[0] if models else "")
            return {
                "name": str(
                    entry.get("provider_name")
                    or entry.get("label")
                    or "Custom provider"
                ),
                "base_url": str(entry.get("base_url") or ""),
                "fast_model": first,
                "smart_model": first,
            }
        return self._provider_config(str(entry.get("provider") or ""))

    def _base_url(self, entry: Mapping[str, Any], config: Mapping[str, str]) -> str:
        return str(entry.get("base_url") or config.get("base_url") or "").rstrip("/")

    def _model_for(
        self, entry: Mapping[str, Any], config: Mapping[str, str], mode: str, capability: str
    ) -> str | None:
        override = str(entry.get("model") or "").strip()
        if capability == "chat":
            if override:
                return override
            key = "smart_model" if mode == "smart" else "fast_model"
            return config.get(key) or None
        key = {
            "vision": "vision_model",
            "audio": "audio_model",
            "video": "video_model",
        }.get(capability, "")
        if not key:
            return None
        # A custom endpoint states one model, so it can serve every capability
        # that speaks the OpenAI shape (chat, vision, audio).
        return config.get(key) or (override if capability in {"vision", "audio"} else None) or None

    # ------------------------------------------------------ health / breaker

    @staticmethod
    def _iso_at(ts: float | None = None) -> str:
        return datetime.fromtimestamp(
            time.time() if ts is None else ts, timezone.utc
        ).isoformat(timespec="seconds")

    @staticmethod
    def _new_health_record() -> dict[str, Any]:
        return {
            "successes": 0,
            "failures": 0,
            "timeouts": 0,
            "rate_limits": 0,
            "consecutive_failures": 0,
            "last_success_at": None,
            "last_failure_at": None,
            "last_timeout_at": None,
            "last_rate_limit_at": None,
            "last_error": None,
            "breaker_until": 0.0,
            "rate_limited_until": 0.0,
            "trial_in_flight": False,
            "last_latency_ms": 0,
        }

    def _health_record_locked(self, provider: str) -> dict[str, Any]:
        record = self._health.get(provider)
        if record is None:
            record = self._new_health_record()
            self._health[provider] = record
        return record

    def _breaker_state_locked(self, record: Mapping[str, Any], now: float) -> str:
        if float(record.get("rate_limited_until", 0) or 0) > now:
            return "rate_limited"
        if float(record.get("breaker_until", 0) or 0) > now:
            return "open"
        if (
            int(record.get("consecutive_failures", 0) or 0)
            >= self._breaker_failure_threshold
            and float(record.get("breaker_until", 0) or 0) > 0
        ):
            return "half_open"
        return "closed"

    def _breaker_state(self, provider: str) -> str:
        with self._lock:
            record = self._health.get(provider)
            if record is None:
                return "closed"
            return self._breaker_state_locked(record, time.time())

    def _breaker_allows(self, provider: str, now: float | None = None) -> bool:
        now = time.time() if now is None else now
        with self._lock:
            record = self._health.get(provider)
            if record is None:
                return True
            state = self._breaker_state_locked(record, now)
            if state == "closed":
                return True
            if state == "half_open":
                return not bool(record.get("trial_in_flight"))
            return False

    def _claim_provider_attempt(
        self, provider: str, *, allow_open: bool = False
    ) -> bool:
        """Reserve a provider attempt. Open breakers allow at most one trial."""
        now = time.time()
        with self._lock:
            record = self._health.get(provider)
            if record is None:
                if allow_open:
                    record = self._health_record_locked(provider)
                    record["trial_in_flight"] = True
                return True
            if float(record.get("rate_limited_until", 0) or 0) > now:
                return False
            state = self._breaker_state_locked(record, now)
            if state == "closed":
                return True
            if state == "half_open":
                if record.get("trial_in_flight"):
                    return False
                record["trial_in_flight"] = True
                return True
            # Breaker is open. Only a fail-open request may try one request.
            if allow_open and not record.get("trial_in_flight"):
                record["trial_in_flight"] = True
                return True
            return False

    def _release_provider_trial(self, provider: str) -> None:
        """Clear a half-open trial after a model error that is not a provider failure."""
        with self._lock:
            record = self._health.get(provider)
            if record is not None:
                record["trial_in_flight"] = False

    def _record_provider_success(self, provider: str, latency_ms: int = 0) -> None:
        now = time.time()
        with self._lock:
            record = self._health_record_locked(provider)
            record["successes"] = int(record.get("successes", 0) or 0) + 1
            record["consecutive_failures"] = 0
            record["breaker_until"] = 0.0
            record["rate_limited_until"] = 0.0
            record["trial_in_flight"] = False
            record["last_success_at"] = self._iso_at(now)
            record["last_error"] = None
            record["last_latency_ms"] = max(0, int(latency_ms))

    @staticmethod
    def _failure_blocks_entry(status: int) -> bool:
        # Model-specific 4xx replies (400/404/422) leave the key usable for
        # another model. Auth failures, rate limits, network errors and 5xx
        # cool or invalidate the key for the rest of this request.
        return status in (0, 401, 402, 403, 429) or status >= 500

    def _retry_seconds(self, status: int, detail: str | None) -> float:
        seconds = float(self.cooldown_seconds)
        if status in (402, 429):
            match = RETRY_AFTER_PATTERN.search(detail or "")
            if match:
                seconds = max(1.0, min(float(match.group(1)), MAX_BREAKER_COOLDOWN_SECONDS))
        return seconds

    def _record_provider_failure(
        self, provider: str, status: int, detail: str | None = None
    ) -> None:
        now = time.time()
        stamp = self._iso_at(now)
        if status == 0:
            kind = "timeout"
        elif status in (402, 429):
            kind = "rate_limit"
        else:
            kind = "failure"
        with self._lock:
            record = self._health_record_locked(provider)
            record["last_failure_at"] = stamp
            record["last_error"] = detail or f"provider returned {status}"
            record["trial_in_flight"] = False
            if kind == "timeout":
                record["timeouts"] = int(record.get("timeouts", 0) or 0) + 1
                record["last_timeout_at"] = stamp
            elif kind == "rate_limit":
                record["rate_limits"] = int(record.get("rate_limits", 0) or 0) + 1
                record["last_rate_limit_at"] = stamp
                record["rate_limited_until"] = now + self._retry_seconds(status, detail)
            else:
                record["failures"] = int(record.get("failures", 0) or 0) + 1
            if kind != "rate_limit":
                count = int(record.get("consecutive_failures", 0) or 0) + 1
                record["consecutive_failures"] = count
                if count >= self._breaker_failure_threshold:
                    record["breaker_until"] = now + float(self._breaker_cooldown_seconds)

    def _provider_health_metrics(self, provider: str, now: float | None = None) -> dict[str, Any]:
        now = time.time() if now is None else now
        with self._lock:
            record = self._health.get(provider)
            if record is None:
                metrics = self._new_health_record()
                state = "closed"
            else:
                metrics = dict(record)
                state = self._breaker_state_locked(record, now)
        cooldown_remaining = 0
        if state == "open":
            cooldown_remaining = max(
                1, int(math.ceil(float(metrics.get("breaker_until", 0) or 0) - now))
            )
        elif state == "rate_limited":
            cooldown_remaining = max(
                1, int(math.ceil(float(metrics.get("rate_limited_until", 0) or 0) - now))
            )
        return {
            "state": state,
            "successes": int(metrics.get("successes", 0) or 0),
            "failures": int(metrics.get("failures", 0) or 0),
            "timeouts": int(metrics.get("timeouts", 0) or 0),
            "rate_limits": int(metrics.get("rate_limits", 0) or 0),
            "consecutive_failures": int(metrics.get("consecutive_failures", 0) or 0),
            "last_success_at": metrics.get("last_success_at"),
            "last_failure_at": metrics.get("last_failure_at"),
            "last_timeout_at": metrics.get("last_timeout_at"),
            "last_rate_limit_at": metrics.get("last_rate_limit_at"),
            "last_error": metrics.get("last_error"),
            "last_latency_ms": int(metrics.get("last_latency_ms", 0) or 0),
            "cooldown_remaining": cooldown_remaining,
        }

    def get_provider_health(self, provider: str) -> dict[str, Any]:
        """Public snapshot of one provider's breaker and response history."""
        return self._provider_health_metrics(provider)

    # ----------------------------------------------------- model availability

    def _available_chat_models(
        self,
        provider: str,
        entry: Mapping[str, Any] | None,
        config: Mapping[str, Any] | None,
    ) -> list[str]:
        if config is None:
            return []
        if entry is not None and entry.get("custom") or provider == "custom":
            models = _models_from_entry(entry or {})
            selected = str(
                (entry or {}).get("selected_model") or (entry or {}).get("model") or ""
            ).strip()
            if not models:
                base = str(config.get("fast_model") or config.get("smart_model") or "").strip()
                if base:
                    models = [base]
            if selected and selected in models:
                models = [selected, *[name for name in models if name != selected]]
            return list(dict.fromkeys(name for name in models if name))
        if provider == "pollinations":
            model = str(config.get("fast_model") or config.get("smart_model") or "").strip()
            return [model] if model else []
        provider_def = self._catalog_provider(provider) or {}
        live = self._saved_live_models(provider)
        verified = (
            str(self._catalog_provider_record(provider).get("source") or "")
            == "verified"
        )
        defaults = free_catalog.DEFAULT_FREE_MODELS.get(provider, [])
        catalog_models = [
            str(name) for name in provider_def.get("models") or [] if str(name).strip()
        ]
        custom_models = [
            str(name).strip()
            for name in (entry or {}).get("custom_models") or []
            if str(name).strip()
        ]
        override = str((entry or {}).get("model") or "").strip()
        if live or verified:
            # A discovered live list is authoritative, but keep the curated
            # preference order and any custom ids the person added.
            ordered = list(dict.fromkeys(custom_models))
            for source in (
                catalog_models,
                defaults,
                [config.get("fast_model"), config.get("smart_model"), override],
            ):
                for name in source:
                    value = str(name or "").strip()
                    if value and value in live and value not in ordered:
                        ordered.append(value)
            for name in live:
                if name not in ordered:
                    ordered.append(name)
            return ordered
        ordered = []
        for source in (
            custom_models,
            catalog_models,
            defaults,
            [config.get("fast_model"), config.get("smart_model"), override],
        ):
            for name in source:
                value = str(name or "").strip()
                if value and value not in ordered:
                    ordered.append(value)
        return ordered

    def _available_vision_models(
        self,
        provider: str,
        entry: Mapping[str, Any] | None,
        config: Mapping[str, Any] | None,
    ) -> list[str]:
        # A custom endpoint states one model, not its input capabilities. Never
        # send an image to an unknown model; only verified vision models pass.
        if entry is not None and entry.get("custom") or provider == "custom":
            return []
        if provider == "pollinations" or config is None:
            return []
        provider_def = self._catalog_provider(provider) or {}
        verified = (
            str(self._catalog_provider_record(provider).get("source") or "")
            == "verified"
        )
        if self._saved_live_models(provider) or verified:
            return self._saved_live_vision_models(provider)
        live = self.vision_models().get(provider) or []
        defaults = free_catalog.DEFAULT_VISION_MODELS.get(provider, [])
        ordered: list[str] = []
        for source in (
            live,
            defaults,
            [config.get("vision_model"), provider_def.get("vision_model")],
        ):
            for name in source:
                value = str(name or "").strip()
                if value and value not in ordered:
                    ordered.append(value)
        return ordered

    def _task_model_order(
        self,
        task: str,
        provider: str,
        entry: Mapping[str, Any] | None,
        config: Mapping[str, Any] | None,
        capability: str,
    ) -> list[str]:
        if capability == "vision":
            available = self._available_vision_models(provider, entry, config)
        else:
            available = self._available_chat_models(provider, entry, config)
        if not available:
            return []
        live_vision = self.vision_models().get(provider) or [] if capability == "vision" else []
        preference_pool = set(live_vision) if live_vision else set(available)
        preferred = [
            model
            for preferred_provider, model in routing_brain.TASK_PREFERENCES.get(
                task, routing_brain.TASK_PREFERENCES["quick_chat"]
            )
            if preferred_provider == provider and model in preference_pool
        ]
        ordered: list[str] = list(dict.fromkeys(preferred))
        keys = (
            ("fast_model", "smart_model")
            if task == "quick_chat"
            else ("smart_model", "fast_model")
        )
        if config is not None:
            for key in keys:
                model = str(config.get(key) or "").strip()
                if model in available and model not in ordered:
                    ordered.append(model)
        for model in available:
            if model not in ordered:
                ordered.append(model)
        return ordered

    def _provider_cost_rank(self, provider: str) -> int:
        if provider in {"custom"}:
            return 1
        provider_def = self._catalog_provider(provider) or {}
        tier = str(provider_def.get("tier") or "").lower()
        if tier in {"free", "keyless"}:
            return 1
        if tier == "paid":
            return 2
        if provider in PROVIDER_CONFIGS:
            return 2
        return 2

    def _task_provider_rank(self, task: str, provider: str) -> int:
        order = routing_brain.provider_task_order(task)
        try:
            return order.index(provider)
        except ValueError:
            return len(order) + 10

    def _catalog_status(
        self,
        provider_id: str,
        state: Mapping[str, Any],
        entries: Sequence[Mapping[str, Any]],
    ) -> str:
        provider = self._catalog_provider(provider_id) or {"id": provider_id}
        return self._provider_state(provider, state, entries)[0]

    def _catalog_health(
        self,
        provider: str,
        status: str,
        state: Mapping[str, Any],
        entries: Sequence[Mapping[str, Any]],
        *,
        provider_def: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        now = time.time()
        metrics = self._provider_health_metrics(provider, now)
        provider_def = provider_def or self._catalog_provider(provider) or {}
        keyless = bool(provider_def.get("keyless")) or provider == "pollinations"
        if status != "connected":
            return {
                **metrics,
                "state": "not_connected",
                "label": "Not connected",
                "detail": None,
                "cooldown_remaining": 0,
            }

        config = self._provider_config(provider)
        has_models = False
        if config is not None:
            if keyless:
                has_models = bool(
                    str(config.get("fast_model") or config.get("smart_model") or "").strip()
                )
            else:
                has_models = bool(
                    self._available_chat_models(provider, None, config)
                )
        if not has_models:
            return {
                **metrics,
                "state": "no_models",
                "label": "No models",
                "detail": "No chat model is configured for this provider.",
                "cooldown_remaining": 0,
            }

        breaker_state = metrics["state"]
        if breaker_state == "open":
            return {
                **metrics,
                "state": "cooling_down",
                "label": "Cooling down",
                "detail": (
                    "Repeated failures paused this provider. "
                    f"Tries again in about {metrics['cooldown_remaining']}s."
                ),
            }
        if breaker_state == "rate_limited":
            return {
                **metrics,
                "state": "cooling_down",
                "label": "Cooling down",
                "detail": (
                    "Rate limited. "
                    f"Tries again in about {metrics['cooldown_remaining']}s."
                ),
            }
        if breaker_state == "half_open":
            return {
                **metrics,
                "state": "trial",
                "label": "Trial request",
                "detail": "The cooldown ended. The next request is one trial.",
                "cooldown_remaining": 0,
            }

        if keyless:
            keyless_cooldown = float(
                self._keyless_entry(provider).get("cooldown_until", 0) or 0
            )
            remaining = max(0, int(math.ceil(keyless_cooldown - now)))
            if remaining > 0:
                return {
                    **metrics,
                    "state": "cooling_down",
                    "label": "Cooling down",
                    "detail": f"Rate limited. Tries again in about {remaining}s.",
                    "cooldown_remaining": remaining,
                }
            return {
                **metrics,
                "state": "healthy",
                "label": "Healthy",
                "detail": "Ready for requests.",
            }

        matching = [
            entry for entry in entries if str(entry.get("provider") or "") == provider
        ]
        usable = [
            entry
            for entry in matching
            if entry.get("status") not in {"invalid", "untested"}
            and not self._custom_unreachable_reason(entry)
        ]
        if usable:
            waiting = [
                float(entry.get("cooldown_until", 0) or 0) - now
                for entry in usable
                if float(entry.get("cooldown_until", 0) or 0) > now
            ]
            if len(waiting) == len(usable) and waiting:
                remaining = max(1, int(math.ceil(min(waiting))))
                return {
                    **metrics,
                    "state": "cooling_down",
                    "label": "Cooling down",
                    "detail": f"Rate limited. Tries again in about {remaining}s.",
                    "cooldown_remaining": remaining,
                }
        return {
            **metrics,
            "state": "healthy",
            "label": "Healthy",
            "detail": "Ready for requests.",
        }

    # ------------------------------------------------------- candidate routes

    def _legacy_candidates(
        self, chosen_mode: str, capability: str
    ) -> list[tuple[dict[str, Any], dict[str, Any], str, bool]]:
        state, entries = self._entries()
        enabled_keyless = [
            provider
            for provider in self._keyless_providers(state)
            if self._keyless_enabled(provider, state)
            and (self._catalog_provider(provider) or {}).get("keyless")
        ]
        has_keyless = bool(enabled_keyless) or self._pollinations_fallback(state)

        if not entries and not has_keyless:
            raise RouterError(
                "The key pool is empty. Add a provider key on the NexusRoute page "
                "or set GROQ_API_KEY (or another provider key) in .env."
            )

        now = time.time()
        blocked = [
            entry for entry in entries if self._custom_unreachable_reason(entry)
        ]
        available = [
            entry
            for entry in entries
            if entry.get("status") not in {"invalid", "untested"}
            and float(entry.get("cooldown_until", 0) or 0) <= now
            and not self._custom_unreachable_reason(entry)
        ]
        if not available:
            if not has_keyless:
                if blocked and len(blocked) == len(entries):
                    raise RouterError(
                        str(self._custom_unreachable_reason(blocked[0]))
                    )
                if all(
                    entry.get("status") in {"invalid", "untested"}
                    for entry in entries
                ):
                    raise RouterError(
                        "Every key in the pool was rejected or is not tested. "
                        "Test the custom provider or add a new key."
                    )
                waiting = [
                    float(entry.get("cooldown_until", 0) or 0) - now
                    for entry in entries
                    if entry.get("status") not in {"invalid", "untested"}
                    and not self._custom_unreachable_reason(entry)
                ]
                if not waiting:
                    if blocked:
                        raise RouterError(
                            str(self._custom_unreachable_reason(blocked[0]))
                        )
                    raise RouterError(
                        "No tested key is available. Test the custom provider "
                        "or add a new key."
                    )
                raise RouterError(
                    "Every key is cooling down after a rate limit. "
                    f"Try again in about {max(1, int(round(min(waiting))))} seconds."
                )
            entries = []

        order = list(SMART_ORDER if chosen_mode == "smart" else FAST_ORDER)
        for catalog_entry in omniroute_catalog.effective_catalog(self.catalog_file):
            catalog_id = str(catalog_entry.get("id") or "")
            if catalog_id and not catalog_entry.get("keyless") and catalog_id not in order:
                order.append(catalog_id)
        custom_ids: list[str] = []
        primary_ids: list[str] = []
        for entry in available:
            if not entry.get("custom"):
                continue
            provider = str(entry.get("provider") or "")
            if provider and provider not in order and provider not in custom_ids:
                custom_ids.append(provider)
            if entry.get("primary") and provider and provider not in primary_ids:
                primary_ids.append(provider)
        order = list(dict.fromkeys([*primary_ids, *order, *custom_ids]))
        tick = self._round_robin
        self._round_robin += 1

        schedule: list[str] = []
        for provider in order:
            schedule.extend([provider] * PROVIDER_WEIGHTS[chosen_mode].get(provider, 1))
        start_provider = schedule[tick % len(schedule)]
        begin = order.index(start_provider)
        priority = order[begin:] + order[:begin]

        if available:
            start = tick % len(available)
            rotated = available[start:] + available[:start]
            rotated.sort(
                key=lambda entry: (
                    0 if entry.get("primary") else 1,
                    priority.index(entry["provider"])
                    if entry.get("provider") in priority
                    else 99,
                )
            )
        else:
            rotated = []

        chosen: list[tuple[dict[str, Any], dict[str, Any], str, bool]] = []
        catalog_vision = self.vision_models()
        for entry in rotated:
            provider = entry.get("provider", "")
            config = self._config_for(entry)
            if config is None:
                continue
            base = self._base_url(entry, config)
            if (entry.get("custom") or provider == "custom") and not base:
                continue

            if capability == "vision":
                if entry.get("custom") or provider == "custom":
                    continue
                known = catalog_vision.get(provider, [])
                configured = self._model_for(entry, config, chosen_mode, capability)
                models = list(known)
                if configured and configured not in models:
                    models.append(configured)
                if not models:
                    continue
                chosen.append((entry, config, models[0], False))
                chosen.extend((entry, config, name, False) for name in models[1:])
                continue

            if capability == "chat":
                available = self._available_chat_models(provider, entry, config)
                if not available:
                    continue
                preferred = self._model_for(entry, config, chosen_mode, capability)
                ordered = list(
                    dict.fromkeys(
                        ([preferred] if preferred in available else []) + available
                    )
                )
                chosen.extend((entry, config, name, False) for name in ordered)
                continue

            model = self._model_for(entry, config, chosen_mode, capability)
            if not model:
                continue
            chosen.append((entry, config, model, False))

        if capability == "chat":
            added_keyless: set[str] = set()

            def append_keyless(provider_id: str) -> None:
                if provider_id in added_keyless:
                    return
                keyless_entry = self._keyless_entry(provider_id)
                if float(keyless_entry.get("cooldown_until", 0) or 0) > time.time():
                    return
                keyless_config = self._provider_config(provider_id)
                if keyless_config is None:
                    return
                keyless_model = (
                    keyless_config.get("smart_model")
                    if chosen_mode == "smart"
                    else keyless_config.get("fast_model")
                ) or keyless_config.get("fast_model") or keyless_config.get("smart_model")
                models = self._available_chat_models(
                    provider_id, keyless_entry, keyless_config
                )
                ordered = list(
                    dict.fromkeys(
                        ([str(keyless_model)] if keyless_model else [])
                        + [str(name) for name in models]
                    )
                )
                if not ordered:
                    return
                for name in ordered:
                    chosen.append((keyless_entry, keyless_config, name, False))
                added_keyless.add(provider_id)

            for provider_id in enabled_keyless:
                append_keyless(provider_id)
            if self._keyless_enabled("pollinations", state):
                append_keyless("pollinations")

        if not chosen:
            wait = self._keyless_wait_seconds()
            if has_keyless and wait > 0:
                raise RouterCooldownError("Keyless limit reached.", wait)
            raise RouterError(
                f"No key in the pool can handle {capability} requests. "
                "Add a Gemini, Mistral, OpenRouter or custom key."
            )
        return chosen

    def _strategy_candidates(
        self,
        state: Mapping[str, Any],
        entries: Sequence[Mapping[str, Any]],
        strategy: str,
        capability: str,
        task: str,
        tick: int,
        now: float,
    ) -> list[tuple[dict[str, Any], dict[str, Any], str, bool]]:
        enabled_keyless = sorted(
            [
                provider
                for provider in self._keyless_providers(state)
                if self._keyless_enabled(provider, state)
                and (self._catalog_provider(provider) or {}).get("keyless")
            ],
            key=lambda provider: self._task_provider_rank(task, provider),
        )
        has_keyless = bool(enabled_keyless) or self._pollinations_fallback(state)

        if not entries and not has_keyless:
            raise RouterError(
                "The key pool is empty. Add a provider key on the NexusRoute page "
                "or set GROQ_API_KEY (or another provider key) in .env."
            )

        blocked = [entry for entry in entries if self._custom_unreachable_reason(entry)]
        available = [
            entry
            for entry in entries
            if entry.get("status") not in {"invalid", "untested"}
            and float(entry.get("cooldown_until", 0) or 0) <= now
            and not self._custom_unreachable_reason(entry)
        ]
        if not available:
            if not has_keyless:
                if blocked and len(blocked) == len(entries):
                    raise RouterError(str(self._custom_unreachable_reason(blocked[0])))
                if all(
                    entry.get("status") in {"invalid", "untested"}
                    for entry in entries
                ):
                    raise RouterError(
                        "Every key in the pool was rejected or is not tested. "
                        "Test the custom provider or add a new key."
                    )
                waiting = [
                    float(entry.get("cooldown_until", 0) or 0) - now
                    for entry in entries
                    if entry.get("status") not in {"invalid", "untested"}
                    and not self._custom_unreachable_reason(entry)
                ]
                if not waiting:
                    if blocked:
                        raise RouterError(str(self._custom_unreachable_reason(blocked[0])))
                    raise RouterError(
                        "No tested key is available. Test the custom provider "
                        "or add a new key."
                    )
                raise RouterError(
                    "Every key is cooling down after a rate limit. "
                    f"Try again in about {max(1, int(round(min(waiting))))} seconds."
                )
            available = []

        groups: dict[str, list[dict[str, Any]]] = {}
        for entry in available:
            provider = str(entry.get("provider") or "")
            if provider:
                groups.setdefault(provider, []).append(entry)
        for provider, provider_entries in groups.items():
            start = tick % len(provider_entries)
            groups[provider] = (
                provider_entries[start:] + provider_entries[:start]
            )

        primary_ids = [
            provider
            for provider, provider_entries in groups.items()
            if any(entry.get("primary") for entry in provider_entries)
        ]

        eligible: dict[str, list[dict[str, Any]]] = {}
        open_but_healthy: dict[str, list[dict[str, Any]]] = {}
        for provider, provider_entries in groups.items():
            config = self._config_for(provider_entries[0])
            if config is None:
                continue
            if self._breaker_allows(provider, now):
                eligible[provider] = provider_entries
            else:
                breaker_state = self._breaker_state(provider)
                # A rate-limited provider is skipped, never hammered. A
                # breaker-open provider can be a last-resort fail-open try.
                if breaker_state == "open":
                    open_but_healthy[provider] = provider_entries

        # Drop providers that cannot serve this capability at all.
        def provider_models(provider: str) -> list[str]:
            sample = (eligible.get(provider) or open_but_healthy.get(provider) or [None])[0]
            config = (
                self._config_for(sample)
                if sample is not None
                else self._provider_config(provider)
            )
            return self._task_model_order(task, provider, sample, config, capability)

        usable_providers = [provider for provider in eligible if provider_models(provider)]
        fail_open_providers = [
            provider for provider in open_but_healthy if provider_models(provider)
        ]

        base_order = list(FAST_ORDER)
        for catalog_entry in omniroute_catalog.effective_catalog(self.catalog_file):
            catalog_id = str(catalog_entry.get("id") or "")
            if catalog_id and not catalog_entry.get("keyless") and catalog_id not in base_order:
                base_order.append(catalog_id)
        custom_ids: list[str] = []
        for provider in groups:
            if provider not in base_order and provider not in custom_ids:
                custom_ids.append(provider)
        fallback_order = list(
            dict.fromkeys([*primary_ids, *base_order, *custom_ids])
        )
        near_memo: dict[str, bool] = {}

        def is_near_limit(provider: str) -> bool:
            if provider not in near_memo:
                near_memo[provider] = self._quota_near_limit(provider)
            return near_memo[provider]

        def ordered_providers_for(providers: list[str]) -> list[str]:
            if strategy == "cheapest":
                return sorted(
                    providers,
                    key=lambda provider: (
                        1 if is_near_limit(provider) else 0,
                        0 if provider in primary_ids else 1,
                        self._provider_cost_rank(provider),
                        self._task_provider_rank(task, provider),
                        fallback_order.index(provider)
                        if provider in fallback_order
                        else 99,
                    ),
                )
            if strategy == "round_robin":
                if not providers:
                    return []
                # Keep the stable task/priority order, then rotate by one
                # provider per request.
                stable = [
                    provider
                    for provider in routing_brain.provider_task_order(task)
                    if provider in providers
                ]
                for provider in fallback_order:
                    if provider in providers and provider not in stable:
                        stable.append(provider)
                for provider in providers:
                    if provider not in stable:
                        stable.append(provider)
                for provider in primary_ids:
                    if provider in stable:
                        stable.remove(provider)
                        stable.insert(0, provider)
                begin = tick % len(stable)
                rotated = stable[begin:] + stable[:begin]
                return sorted(rotated, key=lambda provider: 1 if is_near_limit(provider) else 0)
            if strategy == "priority":
                return sorted(
                    providers,
                    key=lambda provider: (
                        1 if is_near_limit(provider) else 0,
                        0 if provider in primary_ids else 1,
                        fallback_order.index(provider)
                        if provider in fallback_order
                        else 99,
                    ),
                )
            # task-aware: providers ordered by the task preference list first.
            return sorted(
                providers,
                key=lambda provider: (
                    1 if is_near_limit(provider) else 0,
                    0 if provider in primary_ids else 1,
                    self._task_provider_rank(task, provider),
                    fallback_order.index(provider)
                    if provider in fallback_order
                    else 99,
                ),
            )

        chosen: list[tuple[dict[str, Any], dict[str, Any], str, bool]] = []
        used_pairs: set[tuple[str, str]] = set()

        def append_pair(
            provider: str,
            model: str,
            *,
            allow_open: bool = False,
            candidate_groups: Mapping[str, list[dict[str, Any]]] | None = None,
        ) -> None:
            source_groups = candidate_groups if candidate_groups is not None else eligible
            provider_entries = source_groups.get(provider) or []
            config = (
                self._config_for(provider_entries[0])
                if provider_entries
                else self._provider_config(provider)
            )
            if config is None:
                return
            for entry in provider_entries:
                if self._base_url(entry, config) or not (
                    entry.get("custom") or provider == "custom"
                ):
                    chosen.append((entry, config, model, allow_open))
            used_pairs.add((provider, model))

        if strategy == "task":
            # 1) The person's saved chain for this task comes first, in the
            # exact order they chose. Then the built-in task preferences fill
            # in; providers near a published limit go after healthy ones.
            preferences = routing_brain.TASK_PREFERENCES.get(
                task, routing_brain.TASK_PREFERENCES["quick_chat"]
            )
            custom_chain = self._saved_combos(state).get(task, [])
            for preferred_provider, preferred_model in custom_chain:
                if (preferred_provider, preferred_model) in used_pairs:
                    continue
                if preferred_provider not in eligible:
                    continue
                models = provider_models(preferred_provider)
                if capability == "vision":
                    live_models = self.vision_models().get(preferred_provider) or []
                    if live_models and preferred_model not in live_models:
                        continue
                if preferred_model in models:
                    append_pair(preferred_provider, preferred_model)
            for want_near in (False, True):
                for preferred_provider, preferred_model in preferences:
                    if is_near_limit(preferred_provider) != want_near:
                        continue
                    if preferred_provider in eligible and (preferred_provider, preferred_model) not in used_pairs:
                        models = provider_models(preferred_provider)
                        if capability == "vision":
                            live_models = self.vision_models().get(preferred_provider) or []
                            if live_models and preferred_model not in live_models:
                                continue
                        if preferred_model in models:
                            append_pair(preferred_provider, preferred_model)
            # 2) Any other connected model that can take the request.
            for provider in ordered_providers_for(usable_providers):
                for model in provider_models(provider):
                    if (provider, model) not in used_pairs:
                        append_pair(provider, model)
        else:
            for provider in ordered_providers_for(usable_providers):
                for model in provider_models(provider):
                    if (provider, model) not in used_pairs:
                        append_pair(provider, model)

        added_keyless: set[str] = set()
        keyless_candidates: list[tuple[dict[str, Any], dict[str, Any], str, bool]] = []

        def append_keyless(provider_id: str, *, allow_open: bool = False) -> None:
            if provider_id in added_keyless:
                return
            keyless_entry = self._keyless_entry(provider_id)
            if float(keyless_entry.get("cooldown_until", 0) or 0) > now:
                return
            if not allow_open and not self._breaker_allows(provider_id, now):
                return
            keyless_config = self._provider_config(provider_id)
            if keyless_config is None:
                return
            keyless_model = (
                keyless_config.get("fast_model")
                if task == "quick_chat"
                else keyless_config.get("smart_model")
            ) or keyless_config.get("fast_model") or keyless_config.get("smart_model")
            models = self._task_model_order(
                task, provider_id, keyless_entry, keyless_config, capability
            )
            ordered = list(
                dict.fromkeys(
                    [str(name) for name in models]
                    + ([str(keyless_model)] if keyless_model else [])
                )
            )
            if not ordered:
                return
            for name in ordered:
                keyless_candidates.append(
                    (keyless_entry, keyless_config, name, allow_open)
                )
            added_keyless.add(provider_id)

        if capability == "chat":
            for provider_id in enabled_keyless:
                append_keyless(provider_id)
            if self._keyless_enabled("pollinations", state):
                append_keyless("pollinations")

        if keyless_candidates:
            if strategy == "cheapest":
                # Cheapest puts free keyless routes before the first paid
                # provider, while connected free providers still come first.
                insert_at = len(chosen)
                for index, (entry, _config, _model, _allow_open) in enumerate(chosen):
                    if self._provider_cost_rank(str(entry.get("provider") or "")) >= 2:
                        insert_at = index
                        break
                chosen[insert_at:insert_at] = keyless_candidates
            else:
                chosen.extend(keyless_candidates)

        # Fail open: if every connected keyed provider is breaker-open and no
        # keyless route was available, try one request on the open providers.
        if not chosen and fail_open_providers:
            if strategy == "cheapest":
                fail_open_order = sorted(
                    fail_open_providers,
                    key=lambda provider: (
                        self._provider_cost_rank(provider),
                        self._task_provider_rank(task, provider),
                    ),
                )
            else:
                fail_open_order = ordered_providers_for(fail_open_providers)
            for provider in fail_open_order:
                models = provider_models(provider)
                source = {provider: open_but_healthy[provider]}
                for model in models:
                    if (provider, model) not in used_pairs:
                        append_pair(
                            provider,
                            model,
                            allow_open=True,
                            candidate_groups=source,
                        )
                if chosen:
                    break

        if not chosen:
            wait = self._keyless_wait_seconds()
            if has_keyless and wait > 0:
                raise RouterCooldownError("Keyless limit reached.", wait)
            if not available:
                raise RouterError(
                    "Every key is cooling down after a rate limit. "
                    "Try again in a moment."
                )
            raise RouterError(
                f"No key in the pool can handle {capability} requests. "
                "Add a Gemini, Mistral, OpenRouter or custom key."
            )
        return chosen

    def _candidates(
        self,
        mode: str | None,
        capability: str,
        *,
        task: str | None = None,
        advance: bool = True,
        requested_model: str | None = None,
    ) -> tuple[str, list[tuple[dict[str, Any], dict[str, Any], str, bool]]]:
        state, _entries = self._entries()
        chosen_mode = (mode or state["mode"] or "task").strip().lower()
        if chosen_mode not in MODES:
            raise RouterError(f"Unknown routing mode “{chosen_mode}”.")
        requested = (requested_model or "").strip()
        if requested.lower() == "auto":
            requested = ""
        if requested and capability in {"chat", "vision"} and not self.model_known(requested):
            raise ModelNotFoundError(f"The model “{requested}” does not exist.")
        if capability in {"audio", "video"}:
            legacy_mode = "smart" if chosen_mode in {"smart", "task"} else "fast"
            return chosen_mode, self._legacy_candidates(legacy_mode, capability)
        if chosen_mode in LEGACY_MODES:
            candidates = self._legacy_candidates(chosen_mode, capability)
            if requested:
                matched = [item for item in candidates if item[2] == requested]
                if not matched:
                    raise ModelUnavailableError(
                        f"No connected provider can serve the model “{requested}”."
                    )
                matched_ids = {id(item) for item in matched}
                candidates = matched + [item for item in candidates if id(item) not in matched_ids]
            return chosen_mode, candidates
        if capability == "vision":
            task = "vision"
        elif not task:
            task = "quick_chat"
        tick = self._round_robin
        if advance:
            self._round_robin += 1
        candidates = self._strategy_candidates(
            state,
            _entries,
            chosen_mode,
            capability,
            task,
            tick,
            time.time(),
        )
        if requested:
            matched = [item for item in candidates if item[2] == requested]
            if not matched:
                raise ModelUnavailableError(
                    f"No connected provider can serve the model “{requested}”."
                )
            # The requested model is tried first; other routes stay available
            # as fallback when it fails.
            matched_ids = {id(item) for item in matched}
            candidates = matched + [item for item in candidates if id(item) not in matched_ids]
        return chosen_mode, candidates

    def get_routing_overview(self) -> dict[str, Any]:
        """Current strategy, top model per task and provider health for the UI."""
        state, entries = self._entries()
        strategy = str(state.get("mode") or "task")
        preview_strategy = strategy if strategy in ROUTING_STRATEGIES else "task"
        now = time.time()
        tasks: list[dict[str, Any]] = []
        for task_id in routing_brain.TASKS:
            capability = "vision" if task_id == "vision" else "chat"
            provider = None
            provider_name = None
            model = None
            try:
                candidates = self._strategy_candidates(
                    state,
                    entries,
                    preview_strategy,
                    capability,
                    task_id,
                    0,
                    now,
                )
            except RouterError:
                candidates = []
            for entry, config, candidate_model, _allow_open in candidates:
                provider = str(entry.get("provider") or "")
                provider_name = str(config.get("name") or provider)
                model = candidate_model
                break
            tasks.append(
                {
                    "id": task_id,
                    "label": routing_brain.TASK_INFO[task_id]["label"],
                    "detail": routing_brain.TASK_INFO[task_id]["detail"],
                    "provider": provider,
                    "provider_name": provider_name,
                    "model": model,
                    "summary": (
                        f"{provider_name} · {model}"
                        if provider_name and model
                        else "No connected model"
                    ),
                }
            )
        health = {
            str(provider.get("id") or ""): self._catalog_health(
                str(provider.get("id") or ""),
                self._catalog_status(str(provider.get("id") or ""), state, entries),
                state,
                entries,
                provider_def=provider,
            )
            for provider in omniroute_catalog.effective_catalog(self.catalog_file)
            if provider.get("id")
        }
        return {
            "strategy": strategy,
            "strategy_label": routing_brain.strategy_label(strategy),
            "strategies": [dict(item) for item in routing_brain.STRATEGIES],
            "tasks": tasks,
            "provider_health": health,
        }

    def get_model_picker(self) -> dict[str, Any]:
        """Connected providers and every model the Builder picker can request."""
        state, entries = self._entries()
        providers: list[dict[str, Any]] = []
        flat: list[dict[str, Any]] = []
        seen: set[tuple[str, str]] = set()

        def add_provider(
            provider_id: str,
            name: str,
            *,
            keyless: bool,
            connected: bool,
            models: Sequence[str],
        ) -> None:
            rows: list[dict[str, Any]] = []
            for raw in models:
                model = str(raw or "").strip()
                if not model or (provider_id, model) in seen:
                    continue
                seen.add((provider_id, model))
                row = {
                    "id": model,
                    "provider": provider_id,
                    "provider_name": name,
                    "label": f"{name} · {model}",
                    "free": True,
                    "keyless": keyless,
                }
                rows.append(row)
                flat.append(row)
            if rows or connected:
                providers.append(
                    {
                        "id": provider_id,
                        "name": name,
                        "keyless": keyless,
                        "connected": connected,
                        "model_count": len(rows),
                        "models": rows,
                    }
                )

        for provider in omniroute_catalog.effective_catalog(self.catalog_file):
            provider_id = str(provider.get("id") or "").strip().lower()
            if not provider_id:
                continue
            name = str(provider.get("name") or provider_id)
            if provider.get("keyless"):
                if not self._keyless_enabled(provider_id, state):
                    continue
                config = self._provider_config(provider_id) or {}
                models = self._available_chat_models(provider_id, None, config)
                add_provider(provider_id, name, keyless=True, connected=True, models=models)
                continue
            matches = [
                entry
                for entry in entries
                if not entry.get("custom")
                and entry.get("provider") == provider_id
                and entry.get("status") not in {"invalid", "untested"}
                and not self._custom_unreachable_reason(entry)
            ]
            if not matches:
                continue
            config = self._provider_config(provider_id) or {}
            models = self._available_chat_models(provider_id, matches[0], config)
            add_provider(provider_id, name, keyless=False, connected=True, models=models)

        for entry in entries:
            if not entry.get("custom"):
                continue
            if entry.get("status") in {"invalid", "untested"}:
                continue
            if self._custom_unreachable_reason(entry):
                continue
            provider_id = str(entry.get("provider") or entry.get("id") or "")
            name = str(entry.get("provider_name") or entry.get("label") or provider_id)
            add_provider(
                provider_id,
                name,
                keyless=False,
                connected=True,
                models=_models_from_entry(entry),
            )
        return {"providers": providers, "models": flat, "total_models": len(flat)}

    def _keyless_wait_seconds(self) -> int:
        remaining = float(self._keyless_entry().get("cooldown_until", 0) or 0) - time.time()
        return max(0, int(math.ceil(remaining)))

    def _keyless_entry(self, provider: str = "pollinations") -> dict[str, Any]:
        provider = (provider or "pollinations").strip().lower()
        runtime = self._runtime.get(f"keyless_{provider}", {})
        config = self._provider_config(provider) or {}
        name = str(config.get("name") or provider)
        return {
            "id": f"keyless_{provider}",
            "label": f"{name} (keyless)",
            "provider": provider,
            "api_key": str(config.get("anonymous_key") or ""),
            "requests": 0,
            "tokens": 0,
            "cooldown_until": float(runtime.get("cooldown_until", 0) or 0),
            "status": runtime.get("status", "active"),
            "last_latency_ms": 0,
            "last_error": runtime.get("last_error"),
            "read_only": True,
            "keyless": True,
        }

    def _handle_failure(self, entry: dict[str, Any], status: int, detail: str | None) -> bool:
        """Apply the pool rule for one failure. True means try the next key."""
        if status in (401, 403):
            self._update(
                entry["id"],
                status="invalid",
                last_error=detail or "The provider rejected this key.",
            )
            return True
        if status == 402 or status == 429 or status == 0 or status >= 500:
            # Pollinations reports its free-tier limit as 402 with a retry hint.
            seconds = self.cooldown_seconds
            if status in (402, 429):
                match = RETRY_AFTER_PATTERN.search(detail or "")
                if match:
                    seconds = max(1.0, min(float(match.group(1)), 300.0))
            self._update(
                entry["id"],
                cooldown_until=time.time() + seconds,
                last_error=detail or f"The provider returned {status}.",
            )
            return True
        return status >= 400

    def _record_success(
        self, entry: dict[str, Any], latency_ms: int, tokens: int, provider: str
    ) -> None:
        if not entry.get("read_only"):
            with self._lock:
                fresh = self._read()
                for item in fresh["keys"]:
                    if item.get("id") == entry["id"]:
                        item["requests"] = int(item.get("requests", 0) or 0) + 1
                        item["tokens"] = int(item.get("tokens", 0) or 0) + tokens
                        item["last_latency_ms"] = latency_ms
                        item["status"] = "active"
                        item["cooldown_until"] = 0.0
                        item["last_error"] = None
                        if item.get("custom"):
                            item["verified"] = True
                fresh["last_provider"] = provider
                self._write(fresh)
        else:
            runtime = self._runtime.setdefault(entry["id"], {})
            runtime.update(status="active", cooldown_until=0.0, last_error=None)
            # An .env key has no stored counters, so the last provider stays in
            # memory instead of writing to the stored pool.
            self._last_provider = provider

    def _routing_metadata(
        self,
        decision: Mapping[str, Any],
        chosen_mode: str,
        provider: str,
        provider_name: str,
        model: str,
        capability: str,
        attempts: int,
    ) -> dict[str, Any]:
        task = str(decision.get("task") or "quick_chat")
        return {
            "task": task,
            "task_label": str(
                decision.get("label")
                or routing_brain.TASK_INFO.get(task, routing_brain.TASK_INFO["quick_chat"])["label"]
            ),
            "task_reason": str(decision.get("reason") or "local task classifier"),
            "task_scores": dict(decision.get("scores") or {}),
            "task_duration_ms": float(decision.get("duration_ms") or 0.0),
            "strategy": chosen_mode,
            "strategy_label": routing_brain.strategy_label(chosen_mode),
            "provider": provider,
            "provider_name": provider_name,
            "model": model,
            "capability": capability,
            "attempts": max(1, attempts),
            "fallback_used": attempts > 1,
        }

    @staticmethod
    def _compressed_percent(compression: Mapping[str, Any] | None) -> float:
        if not isinstance(compression, Mapping):
            return 0.0
        try:
            if compression.get("saved_percent") is not None:
                return round(max(0.0, min(100.0, float(compression["saved_percent"]))), 1)
            before = float(compression.get("before_tokens") or 0)
            after = float(compression.get("after_tokens") or before)
            if before > 0:
                return round(max(0.0, min(100.0, (before - after) / before * 100.0)), 1)
        except (TypeError, ValueError):
            return 0.0
        return 0.0

    def _log_request_result(
        self,
        meta: Mapping[str, Any] | None,
        *,
        status: str,
        error: str | None = None,
    ) -> None:
        """Write one compact request log row when a database is available."""
        store = getattr(self, "_request_log_store", None)
        if store is None or not meta:
            return
        try:
            started = float(meta.get("started") or time.time())
            latency_ms = int(meta.get("latency_ms") or max(0, (time.time() - started) * 1000))
            store.record(
                self.user_id,
                request_id=str(meta.get("request_id") or "") or None,
                source=str(meta.get("source") or "router"),
                task=str(meta.get("task") or ""),
                provider=str(meta.get("provider") or ""),
                provider_name=str(meta.get("provider_name") or ""),
                model=str(meta.get("model") or ""),
                tokens_in=int(meta.get("tokens_in") or 0),
                tokens_out=int(meta.get("tokens_out") or 0),
                latency_ms=latency_ms,
                compressed_percent=self._compressed_percent(meta.get("compression")),
                status=status,
                fallback_step=int(meta.get("attempts") or 0),
                error=error,
                api_key_id=str(meta.get("api_key_id") or "") or None,
                stream=bool(meta.get("stream")),
            )
        except Exception as exc:  # Logging must not break chat.
            logger.warning("Could not write NexusRoute request log: %s", exc)

    def _apply_send_failure(
        self,
        entry: dict[str, Any],
        status: int,
        detail: str,
        provider: str,
        entry_id: str,
        blocked_entries: set[str],
        blocked_providers: set[str],
        provider_entry_ids: Mapping[str, set[str]],
    ) -> bool:
        """Record a key failure, rotate keys, and block a provider only when dry."""
        if not self._handle_failure(entry, status, detail):
            return False
        if self._failure_blocks_entry(status):
            blocked_entries.add(entry_id)
            remaining_keys = provider_entry_ids.get(provider, set()) - blocked_entries
            if remaining_keys:
                # Another saved key for this provider can still answer.
                self._release_provider_trial(provider)
            else:
                self._record_provider_failure(provider, status, detail)
                blocked_providers.add(provider)
        else:
            self._record_provider_failure(provider, status, detail)
        return True

    @staticmethod
    def _order_candidates_for_work_level(
        candidates: list[tuple[dict[str, Any], dict[str, Any], str, bool]],
        work_prefs: Mapping[str, Any],
    ) -> list[tuple[dict[str, Any], dict[str, Any], str, bool]]:
        """Put the dial's model tier first while keeping every fallback in line."""
        tier = str(work_prefs.get("model_tier") or "balanced")
        if tier not in {"fast", "strong"} or len(candidates) < 2:
            return candidates
        fast_hints = (
            "8b", "7b", "3b", "1b", "mini", "nano", "flash", "haiku",
            "instant", "lite", "small", "fast", "turbo",
        )
        strong_hints = (
            "gpt-5", "gpt-4.1", "gpt-4o", "o1", "o3", "o4", "sonnet", "opus",
            "70b", "72b", "405b", "deepseek-r1", "reasoner", "large", "pro", "max",
        )

        def score(item: tuple[dict[str, Any], dict[str, Any], str, bool]) -> int:
            entry, _config, model, _allow_open = item
            name = str(model or "").lower()
            provider = str(entry.get("provider") or "").lower()
            if tier == "fast":
                if any(hint in name for hint in fast_hints):
                    return 0
                if provider in {"groq", "cerebras", "pollinations", "custom"}:
                    return 1
                return 2
            if any(hint in name for hint in strong_hints):
                return 0
            if provider in {"groq", "cerebras"}:
                return 2
            return 1

        indexed = list(enumerate(candidates))
        indexed.sort(key=lambda pair: (score(pair[1]), pair[0]))
        return [item for _index, item in indexed]

    @staticmethod
    def _reasoning_fields(provider: str, model: str, effort: str) -> dict[str, Any]:
        """Add reasoning effort only where the provider/model shape supports it."""
        clean = str(effort or "").strip().lower()
        if not clean:
            return {}
        name = str(model or "").lower()
        provider_id = str(provider or "").lower()
        if provider_id == "openrouter":
            return {"reasoning": {"effort": clean}}
        if any(
            hint in name
            for hint in ("gpt-5", "o1", "o3", "o4", "deepseek-r1", "reasoner")
        ):
            return {"reasoning_effort": clean}
        if provider_id in {"google", "gemini"} and "2.5" in name:
            return {"reasoning_effort": clean}
        return {}

    def _call_send(
        self,
        provider: str,
        base_url: str,
        api_key: str,
        model: str,
        messages: Sequence[Mapping[str, Any]],
        *,
        tools: Sequence[Mapping[str, Any]] | None = None,
        max_tokens: int | None = None,
        reasoning_effort: str = "",
    ) -> tuple[int, dict[str, Any] | None, str | None]:
        """Call _send with optional limits, tolerating older test doubles."""
        kwargs: dict[str, Any] = {}
        if tools:
            kwargs["tools"] = tools
        if max_tokens:
            kwargs["max_tokens"] = int(max_tokens)
        if reasoning_effort and self._reasoning_fields(provider, model, reasoning_effort):
            kwargs["reasoning_effort"] = reasoning_effort
        if not kwargs:
            return self._send(provider, base_url, api_key, model, messages)
        try:
            return self._send(provider, base_url, api_key, model, messages, **kwargs)
        except TypeError as exc:
            message = str(exc)
            if "unexpected keyword" not in message:
                raise
            kwargs.pop("max_tokens", None)
            if "tools" in message:
                kwargs.pop("tools", None)
            if "reasoning_effort" in message:
                kwargs.pop("reasoning_effort", None)
            if not kwargs:
                return self._send(provider, base_url, api_key, model, messages)
            return self._send(provider, base_url, api_key, model, messages, **kwargs)

    def _chat_attempts(
        self,
        messages: Sequence[Mapping[str, Any]],
        mode: str | None,
        capability: str,
        *,
        tools: Sequence[Mapping[str, Any]] | None = None,
        decision: Mapping[str, Any] | None = None,
        task: str | None = None,
        meta: dict[str, Any] | None = None,
        requested_model: str | None = None,
        max_tokens: int | None = None,
        work_level: str | None = None,
    ) -> dict[str, Any]:
        from app.services.account_dials import route_preferences

        work_prefs = route_preferences(work_level)
        if capability == "vision":
            decision = {
                "task": "vision",
                "label": routing_brain.TASK_INFO["vision"]["label"],
                "reason": "image in the request",
                "scores": {"vision": 10},
                "duration_ms": 0.0,
            }
        elif decision is None:
            decision = routing_brain.classify_task(messages, tools=bool(tools))
        decision = dict(decision)
        if capability == "chat" and decision.get("task") == "vision":
            capability = "vision"
        try:
            _, live_entries = self._entries()
            self._refresh_live_models_from_entries(live_entries)
        except Exception as exc:  # noqa: BLE001 - catalog refresh must not break chat
            logger.warning("Could not refresh live models: %s", exc)
        chosen_mode, candidates = self._candidates(
            mode,
            capability,
            task=str(decision.get("task") or task or ("vision" if capability == "vision" else "quick_chat")),
            requested_model=requested_model,
        )
        candidates = self._order_candidates_for_work_level(candidates, work_prefs)
        provider_entry_ids: dict[str, set[str]] = {}
        for candidate_entry, _candidate_config, _candidate_model, _candidate_open in candidates:
            provider_entry_ids.setdefault(
                str(candidate_entry.get("provider") or ""), set()
            ).add(str(candidate_entry.get("id") or ""))
        last_error: str | None = None
        blocked_entries: set[str] = set()
        blocked_providers: set[str] = set()
        unusable_models: set[tuple[str, str]] = set()
        refreshed_providers: set[str] = set()
        attempts = 0

        for index, (entry, config, model, allow_open) in enumerate(candidates):
            provider = entry.get("provider", "")
            entry_id = str(entry.get("id") or "")
            if provider in blocked_providers or entry_id in blocked_entries:
                continue
            if (str(provider), str(model)) in unusable_models:
                continue
            if not self._claim_provider_attempt(provider, allow_open=allow_open):
                continue
            started = time.time()
            attempts += 1
            if meta is not None:
                meta["attempts"] = attempts
                meta["provider"] = str(provider or "")
                meta["provider_name"] = str(config.get("name") or provider or "")
                meta["model"] = str(model or "")
            status, data, detail = self._call_send(
                provider,
                self._base_url(entry, config),
                entry["api_key"],
                model,
                messages,
                tools=tools,
                max_tokens=max_tokens,
                reasoning_effort=work_prefs["reasoning_effort"],
            )

            if self._is_model_unavailable(status, detail):
                provider_key = str(provider)
                self._release_provider_trial(provider_key)
                unusable_models.add((provider_key, str(model)))
                self._prune_unavailable_model(provider_key, str(model))
                last_error = detail or f"{config['name']} returned {status}."
                if provider_key not in refreshed_providers:
                    refreshed_providers.add(provider_key)
                    self._append_live_candidates(
                        provider_key,
                        entry,
                        config,
                        allow_open,
                        candidates,
                        unusable_models,
                        insert_at=index + 1,
                    )
                continue

            if self._apply_send_failure(
                entry,
                status,
                detail,
                str(provider),
                entry_id,
                blocked_entries,
                blocked_providers,
                provider_entry_ids,
            ):
                if status == 402 and entry.get("keyless"):
                    raise RouterCooldownError(
                        "Keyless limit reached.", self._keyless_wait_seconds()
                    )
                last_error = detail or f"{config['name']} returned {status}."
                continue
            if not data:
                self._record_provider_failure(
                    provider, 502, f"{config['name']} returned an empty reply."
                )
                last_error = f"{config['name']} returned an empty reply."
                continue

            text = _extract_text(data)
            tool_calls = _extract_tool_calls(data)
            finish_reason = _extract_finish_reason(data)
            if not text and not tool_calls:
                if finish_reason == "length":
                    logger.warning(
                        "Provider %s model %s stopped at the output token limit with an "
                        "empty reply (finish_reason=length, reply_len=0, max_tokens=%s, status=%s).",
                        provider,
                        model,
                        max_tokens,
                        status,
                    )
                empty_detail = (
                    f"{config['name']} hit its output token limit before returning a reply."
                    if finish_reason == "length"
                    else f"{config['name']} returned an empty reply."
                )
                self._record_provider_failure(provider, 502, empty_detail)
                last_error = empty_detail
                continue
            if finish_reason == "length":
                logger.warning(
                    "Provider %s model %s stopped at the output token limit "
                    "(finish_reason=length, reply_chars=%d, max_tokens=%s).",
                    provider,
                    model,
                    len(text),
                    max_tokens,
                )
            if meta is not None:
                meta["finish_reason"] = finish_reason
                meta["reply_length"] = len(text)

            latency_ms = int((time.time() - started) * 1000)
            usage_info = _extract_usage(data, messages=messages, reply_text=text)
            used_tokens = int(usage_info["total_tokens"])
            self._record_success(entry, latency_ms, used_tokens, provider)
            self._record_provider_success(provider, latency_ms)
            routing = self._routing_metadata(
                decision,
                chosen_mode,
                provider,
                str(config["name"]),
                model,
                capability,
                attempts,
            )

            return {
                "reply": text,
                "tool_calls": tool_calls,
                "provider": provider,
                "provider_name": config["name"],
                "key_label": entry.get("label", ""),
                "model": model,
                "mode": chosen_mode,
                "strategy": chosen_mode,
                "task": routing["task"],
                "task_label": routing["task_label"],
                "task_reason": routing["task_reason"],
                "task_scores": routing["task_scores"],
                "task_duration_ms": routing["task_duration_ms"],
                "routing": routing,
                "latency_ms": latency_ms,
                "tokens": used_tokens,
                "tokens_in": int(usage_info["prompt_tokens"]),
                "tokens_out": int(usage_info["completion_tokens"]),
                "usage": usage_info,
                "capability": capability,
                "finish_reason": finish_reason,
                "reply_length": len(text),
            }

        error = RouterError(
            f"Every available key failed the {capability} request. "
            f"Last error: {last_error or 'unknown provider error.'}"
        )
        error.attempts = attempts
        raise error

    def _stream_chat(
        self,
        messages: Sequence[Mapping[str, Any]],
        mode: str | None,
        decision: Mapping[str, Any] | None = None,
        *,
        requested_model: str | None = None,
        meta: dict[str, Any] | None = None,
        max_tokens: int | None = None,
        work_level: str | None = None,
    ) -> Iterator[str]:
        from app.services.account_dials import route_preferences

        work_prefs = route_preferences(work_level)
        if decision is None:
            decision = routing_brain.classify_task(messages)
        decision = dict(decision)
        stream_capability = "vision" if decision.get("task") == "vision" else "chat"
        try:
            _, live_entries = self._entries()
            self._refresh_live_models_from_entries(live_entries)
        except Exception as exc:  # noqa: BLE001 - catalog refresh must not break chat
            logger.warning("Could not refresh live models: %s", exc)
        chosen_mode, candidates = self._candidates(
            mode,
            stream_capability,
            task=str(decision.get("task") or "quick_chat"),
            requested_model=requested_model,
        )
        candidates = self._order_candidates_for_work_level(candidates, work_prefs)
        if meta is not None:
            meta["work_level"] = work_prefs["work_level"]
            meta["model_tier"] = work_prefs["model_tier"]
            meta["reasoning_effort"] = work_prefs["reasoning_effort"]
        provider_entry_ids: dict[str, set[str]] = {}
        for candidate_entry, _candidate_config, _candidate_model, _candidate_open in candidates:
            provider_entry_ids.setdefault(
                str(candidate_entry.get("provider") or ""), set()
            ).add(str(candidate_entry.get("id") or ""))
        last_error: str | None = None
        blocked_entries: set[str] = set()
        blocked_providers: set[str] = set()
        unusable_models: set[tuple[str, str]] = set()
        refreshed_providers: set[str] = set()
        attempts = 0

        for index, (entry, config, model, allow_open) in enumerate(candidates):
            provider = str(entry.get("provider") or "")
            entry_id = str(entry.get("id") or "")
            if provider in blocked_providers or entry_id in blocked_entries:
                continue
            if (provider, str(model)) in unusable_models:
                continue
            if not self._claim_provider_attempt(provider, allow_open=allow_open):
                continue
            started = time.time()
            attempts += 1
            if meta is not None:
                meta["attempts"] = attempts
                meta["provider"] = provider
                meta["provider_name"] = str(config.get("name") or provider)
                meta["model"] = str(model or "")
            base_url = self._base_url(entry, config)
            api_key = str(entry.get("api_key") or "")
            native_gemini = gemini_native.should_use_native_gemini(
                provider, base_url, api_key
            )
            if native_gemini:
                url = gemini_native.build_url(base_url, model, stream=True)
                headers = gemini_native.build_headers(api_key)
                body = gemini_native.openai_to_gemini_request(
                    model, messages, temperature=0.4, max_tokens=max_tokens
                )
            else:
                url = f"{base_url}/chat/completions"
                headers = {
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                }
                if provider == "openrouter":
                    headers["X-Title"] = "NexusCore"
                body = {
                    "model": model,
                    "messages": list(messages),
                    "temperature": 0.4,
                    "stream": True,
                }
                body.update(
                    self._reasoning_fields(
                        provider, model, work_prefs["reasoning_effort"]
                    )
                )
                if isinstance(max_tokens, int) and max_tokens > 0:
                    body[_token_limit_field(provider, model)] = int(max_tokens)
            produced = False
            stream_status = 200
            try:
                with httpx.stream(
                    "POST", url, headers=headers, json=body, timeout=self.timeout_seconds
                ) as response:
                    stream_status = response.status_code
                    if response.status_code != 200:
                        detail = _response_error(response)
                        if self._is_model_unavailable(response.status_code, detail):
                            self._release_provider_trial(provider)
                            unusable_models.add((provider, str(model)))
                            self._prune_unavailable_model(provider, str(model))
                            last_error = (
                                detail
                                or f"{config['name']} returned {response.status_code}."
                            )
                            if provider not in refreshed_providers:
                                refreshed_providers.add(provider)
                                self._append_live_candidates(
                                    provider,
                                    entry,
                                    config,
                                    allow_open,
                                    candidates,
                                    unusable_models,
                                    insert_at=index + 1,
                                )
                            continue
                        # Some OpenAI-compatible servers reject stream=true.
                        # Retry those as one plain request instead of failing.
                        if not (
                            entry.get("custom")
                            and response.status_code in {400, 405, 415, 422, 501}
                        ):
                            if self._apply_send_failure(
                                entry,
                                response.status_code,
                                detail,
                                provider,
                                entry_id,
                                blocked_entries,
                                blocked_providers,
                                provider_entry_ids,
                            ):
                                if response.status_code == 402 and entry.get("keyless"):
                                    raise RouterCooldownError(
                                        "Keyless limit reached.",
                                        self._keyless_wait_seconds(),
                                    )
                                last_error = (
                                    detail
                                    or f"{config['name']} returned {response.status_code}."
                                )
                                continue
                    if stream_status == 200:
                        for line in response.iter_lines():
                            if not line.startswith("data:"):
                                continue
                            payload = line[5:].strip()
                            if payload == "[DONE]":
                                break
                            try:
                                chunk = json.loads(payload)
                            except ValueError:
                                continue
                            if native_gemini:
                                text_chunk = gemini_native.gemini_stream_text(chunk)
                                if text_chunk:
                                    produced = True
                                    yield text_chunk
                                continue
                            try:
                                delta = chunk["choices"][0]["delta"].get("content")
                            except (KeyError, IndexError, TypeError):
                                continue
                            if isinstance(delta, str) and delta:
                                produced = True
                                yield delta
            except httpx.HTTPError as exc:
                self._record_provider_failure(provider, 0, exc.__class__.__name__)
                if produced:
                    error = RouterError("The stream stopped early. Try again.")
                    error.partial = True
                    error.attempts = attempts
                    error.provider = provider
                    error.provider_name = str(config.get("name") or provider)
                    error.model = str(model or "")
                    error.last_error = exc.__class__.__name__
                    raise error from exc
                self._handle_failure(entry, 0, exc.__class__.__name__)
                blocked_entries.add(entry_id)
                remaining_keys = provider_entry_ids.get(provider, set()) - blocked_entries
                if remaining_keys:
                    self._release_provider_trial(provider)
                else:
                    self._record_provider_failure(provider, 0, exc.__class__.__name__)
                    blocked_providers.add(provider)
                last_error = f"Could not reach {config['name']}."
                continue

            if produced:
                latency_ms = int((time.time() - started) * 1000)
                self._record_success(entry, latency_ms, 0, entry["provider"])
                self._record_provider_success(provider, latency_ms)
                if meta is not None:
                    meta["latency_ms"] = latency_ms
                return

            # A custom endpoint may implement chat-completions without SSE, or
            # reject stream=true. In both cases send one plain request.
            if entry.get("custom"):
                status, data, detail = self._call_send(
                    entry["provider"],
                    self._base_url(entry, config),
                    entry["api_key"],
                    model,
                    messages,
                    max_tokens=max_tokens,
                )
                if self._is_model_unavailable(status, detail):
                    self._release_provider_trial(provider)
                    unusable_models.add((provider, str(model)))
                    self._prune_unavailable_model(provider, str(model))
                    last_error = detail or f"{config['name']} returned {status}."
                    continue
                if not self._apply_send_failure(
                    entry,
                    status,
                    detail,
                    provider,
                    entry_id,
                    blocked_entries,
                    blocked_providers,
                    provider_entry_ids,
                ):
                    text = _extract_text(data or {})
                    if text:
                        latency_ms = int((time.time() - started) * 1000)
                        self._record_success(entry, latency_ms, 0, entry["provider"])
                        self._record_provider_success(provider, latency_ms)
                        if meta is not None:
                            meta["latency_ms"] = latency_ms
                        yield text
                        return
                    self._record_provider_failure(
                        provider, 502, f"{config['name']} returned an empty reply."
                    )
                    last_error = f"{config['name']} returned an empty reply."
                else:
                    if status == 402 and entry.get("keyless"):
                        raise RouterCooldownError(
                            "Keyless limit reached.", self._keyless_wait_seconds()
                        )
                    last_error = detail or f"{config['name']} returned {status}."
                continue
            self._record_provider_failure(
                provider, 502, f"{config['name']} returned an empty stream."
            )
            last_error = f"{config['name']} returned an empty reply."

        error = RouterError(
            f"Every available key failed the streaming request. "
            f"Last error: {last_error or 'unknown provider error.'}"
        )
        error.partial = False
        error.attempts = attempts
        raise error

    # ---------------------------------------------------------------- media

    @staticmethod
    def _image_source(image: str) -> str:
        if image.startswith(("http://", "https://", "data:")):
            return image
        path = Path(image).expanduser()
        if not path.is_file():
            raise RouterError(f"The image file {path.name} was not found.")
        mime = mimetypes.guess_type(path.name)[0] or "image/png"
        encoded = base64.b64encode(path.read_bytes()).decode("ascii")
        return f"data:{mime};base64,{encoded}"

    def _describe_video(
        self, prompt: str, path: Path, mode: str
    ) -> dict[str, Any]:
        payload_bytes = path.read_bytes()
        if len(payload_bytes) > MAX_INLINE_MEDIA_BYTES:
            raise RouterError(
                "That video is larger than 14 MB. Trim it or send a shorter clip."
            )
        mime = mimetypes.guess_type(path.name)[0] or "video/mp4"
        encoded = base64.b64encode(payload_bytes).decode("ascii")

        candidates: list[tuple[dict[str, Any], dict[str, Any], str, bool]] = []
        try:
            _, candidates = self._candidates(mode, "video")
        except RouterError:
            candidates = []

        last_error: str | None = None
        for entry, config, model, _allow_open in candidates:
            api_key = entry["api_key"]
            url = (
                "https://generativelanguage.googleapis.com/v1beta/"
                f"models/{model}:generateContent"
            )
            body = {
                "contents": [
                    {
                        "role": "user",
                        "parts": [
                            {"text": prompt or "Describe this video."},
                            {
                                "inline_data": {
                                    "mime_type": mime,
                                    "data": encoded,
                                }
                            },
                        ],
                    }
                ]
            }
            try:
                response = httpx.post(
                    url,
                    headers={
                        "Content-Type": "application/json",
                        "x-goog-api-key": api_key,
                    },
                    json=body,
                    timeout=self.timeout_seconds,
                )
            except httpx.TimeoutException:
                self._handle_failure(entry, 0, "The provider did not answer in time.")
                last_error = "The provider did not answer in time."
                continue
            except httpx.HTTPError as exc:
                self._handle_failure(entry, 0, exc.__class__.__name__)
                last_error = f"Could not reach {config['name']}."
                continue

            if response.status_code >= 400:
                detail = _response_error(response)
                self._handle_failure(entry, response.status_code, detail)
                last_error = detail or f"{config['name']} returned {response.status_code}."
                continue

            data = _safe_json(response)
            text = _extract_gemini_text(data)
            if not text:
                last_error = f"{config['name']} returned no description."
                continue

            self._record_success(entry, 0, 0, entry["provider"])
            return {
                "reply": text,
                "provider": entry["provider"],
                "provider_name": config["name"],
                "key_label": entry.get("label", ""),
                "model": model,
                "mode": mode,
                "latency_ms": 0,
                "tokens": 0,
                "media": "video",
                "capability": "video",
            }

        raise RouterError(
            "No key could read that video. A Gemini key is needed for video. "
            f"Last error: {last_error or 'no video-capable key.'}"
        )

    # ---------------------------------------------------------------- network

    def _send(
        self,
        provider: str,
        base_url: str,
        api_key: str,
        model: str,
        messages: Sequence[Mapping[str, Any]],
        *,
        tools: Sequence[Mapping[str, Any]] | None = None,
        max_tokens: int | None = None,
        reasoning_effort: str = "",
    ) -> tuple[int, dict[str, Any] | None, str | None]:
        """Return (status, body, error detail). Status 0 means unreachable."""
        provider_config = self._provider_config(provider) or {}
        use_tools = bool(tools and not provider_config.get("no_tools"))
        timeout = self.timeout_seconds
        configured_timeout = provider_config.get("timeout_seconds")
        if configured_timeout:
            try:
                timeout = max(timeout, float(configured_timeout))
            except (TypeError, ValueError):
                pass
        budget = clamp_reply_budget(provider, model, max_tokens)
        if gemini_native.should_use_native_gemini(provider, base_url, api_key):
            def post_native(limit: int | None) -> httpx.Response:
                native_payload = gemini_native.openai_to_gemini_request(
                    model,
                    messages,
                    tools=list(tools) if use_tools and tools else None,
                    temperature=0.4,
                    max_tokens=limit,
                )
                return httpx.post(
                    gemini_native.build_url(base_url, model, stream=False),
                    headers=gemini_native.build_headers(api_key),
                    json=native_payload,
                    timeout=timeout,
                )

            try:
                response = post_native(budget)
            except httpx.TimeoutException:
                return 0, None, "The provider did not answer in time."
            except httpx.HTTPError as exc:
                return 0, None, f"Could not reach the provider: {exc.__class__.__name__}."
            if response.status_code in _BUDGET_RETRY_STATUSES:
                detail = _error_detail(_safe_json(response), response.status_code)
                lowered = lowered_reply_budget(
                    response.status_code, detail, budget, messages
                )
                if lowered is not None:
                    logger.warning(
                        "Gemini model %s rejected reply token budget %s (status=%s); "
                        "retrying with %s.",
                        model,
                        budget,
                        response.status_code,
                        lowered,
                    )
                    try:
                        response = post_native(lowered)
                    except httpx.TimeoutException:
                        return 0, None, "The provider did not answer in time."
                    except httpx.HTTPError as exc:
                        return 0, None, f"Could not reach the provider: {exc.__class__.__name__}."
            data = _safe_json(response)
            if response.status_code >= 400:
                return response.status_code, None, _error_detail(data, response.status_code)
            if not isinstance(data, dict):
                return response.status_code, None, None
            return (
                response.status_code,
                gemini_native.gemini_to_openai_response(data, model),
                None,
            )
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        if provider == "openrouter":
            headers["X-Title"] = "NexusCore"
        payload: dict[str, Any] = {
            "model": model,
            "messages": list(messages),
            "temperature": 0.4,
        }
        payload.update(self._reasoning_fields(provider, model, reasoning_effort))
        if isinstance(budget, int) and budget > 0:
            payload[_token_limit_field(provider, model)] = int(budget)
        if use_tools and tools:
            payload["tools"] = list(tools)
            payload["tool_choice"] = "auto"
        try:
            response = httpx.post(
                f"{base_url.rstrip('/')}/chat/completions",
                headers=headers,
                json=payload,
                timeout=timeout,
            )
        except httpx.TimeoutException:
            return 0, None, "The provider did not answer in time."
        except httpx.HTTPError as exc:
            return 0, None, f"Could not reach the provider: {exc.__class__.__name__}."
        if response.status_code in _BUDGET_RETRY_STATUSES:
            detail = _error_detail(_safe_json(response), response.status_code)
            lowered = lowered_reply_budget(
                response.status_code, detail, budget, messages
            )
            if lowered is not None:
                logger.warning(
                    "Provider %s model %s rejected reply token budget %s (status=%s); "
                    "retrying with %s.",
                    provider,
                    model,
                    budget,
                    response.status_code,
                    lowered,
                )
                payload[_token_limit_field(provider, model)] = lowered
                try:
                    response = httpx.post(
                        f"{base_url.rstrip('/')}/chat/completions",
                        headers=headers,
                        json=payload,
                        timeout=timeout,
                    )
                except httpx.TimeoutException:
                    return 0, None, "The provider did not answer in time."
                except httpx.HTTPError as exc:
                    return 0, None, f"Could not reach the provider: {exc.__class__.__name__}."

        data = _safe_json(response)
        if response.status_code >= 400:
            return response.status_code, None, _error_detail(data, response.status_code)
        return response.status_code, data if isinstance(data, dict) else None, None

    def _post_audio(
        self,
        provider: str,
        base_url: str,
        api_key: str,
        model: str,
        path: Path,
        mime: str,
    ) -> tuple[int, dict[str, Any] | None, str | None]:
        headers = {"Authorization": f"Bearer {api_key}"}
        try:
            response = httpx.post(
                f"{base_url.rstrip('/')}/audio/transcriptions",
                headers=headers,
                data={"model": model, "response_format": "json"},
                files={"file": (path.name, path.read_bytes(), mime)},
                timeout=max(self.timeout_seconds, 90.0),
            )
        except httpx.TimeoutException:
            return 0, None, "The provider did not answer in time."
        except httpx.HTTPError as exc:
            return 0, None, f"Could not reach the provider: {exc.__class__.__name__}."

        data = _safe_json(response)
        if response.status_code >= 400:
            return response.status_code, None, _error_detail(data, response.status_code)
        return response.status_code, data if isinstance(data, dict) else None, None


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def _safe_json(response: httpx.Response) -> Any:
    try:
        return response.json()
    except ValueError:
        return None


def _response_error(response: httpx.Response) -> str:
    return _error_detail(_safe_json(response), response.status_code)


def _error_detail(data: Any, status_code: int) -> str:
    if isinstance(data, dict):
        error = data.get("error")
        if isinstance(error, dict):
            message = error.get("message")
            if isinstance(message, str) and message.strip():
                return message.strip()
        if isinstance(error, str) and error.strip():
            return error.strip()
        detail = data.get("detail")
        if isinstance(detail, str) and detail.strip():
            return detail.strip()
    return f"The provider returned {status_code}."


def _extract_tool_calls(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Read OpenAI-style tool calls from a response, if any are present."""
    try:
        message = data["choices"][0]["message"]
    except (KeyError, IndexError, TypeError):
        return []
    if not isinstance(message, dict):
        return []
    raw = message.get("tool_calls")
    if isinstance(raw, list):
        return [dict(item) for item in raw if isinstance(item, dict)]
    legacy = message.get("function_call")
    if isinstance(legacy, dict) and legacy.get("name"):
        return [{"id": "call_0", "type": "function", "function": dict(legacy)}]
    return []


def _extract_finish_reason(data: dict[str, Any]) -> str | None:
    try:
        choice = data["choices"][0]
    except (KeyError, IndexError, TypeError):
        return None
    if not isinstance(choice, dict):
        return None
    value = choice.get("finish_reason")
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _token_limit_field(provider: str, model: str) -> str:
    """Use the reply-token field the provider expects."""
    provider_id = (provider or "").strip().lower()
    model_id = (model or "").strip().lower()
    if provider_id in {"groq", "openai"} or model_id.startswith(
        ("openai/gpt-oss", "gpt-oss", "gpt-5", "o1", "o3", "o4")
    ):
        return "max_completion_tokens"
    return "max_tokens"


token_limit_field = _token_limit_field
_BUDGET_RETRY_STATUSES = frozenset({400, 413, 422})
_MODEL_REPLY_CAPS: tuple[tuple[str, int], ...] = (
    ("llama-4-scout", 8192),
    ("llama-4-maverick", 8192),
    ("gemini-1.5", 8192),
    ("gemini-2.0", 8192),
    ("lfm-3-1.7b", 8192),
)
_TOKEN_ERROR_HINTS: tuple[str, ...] = (
    "token",
    "max_tokens",
    "max_completion_tokens",
    "max_output_tokens",
    "output limit",
    "context length",
)


def clamp_reply_budget(
    provider: str, model: str, max_tokens: int | None
) -> int | None:
    """Keep an explicit reply budget inside known model output limits."""
    if not isinstance(max_tokens, int) or max_tokens <= 0:
        return None
    model_id = (model or "").strip().lower()
    budget = int(max_tokens)
    for marker, cap in _MODEL_REPLY_CAPS:
        if marker in model_id:
            budget = min(budget, cap)
            break
    return budget


def lowered_reply_budget(
    status: int,
    detail: str | None,
    max_tokens: int | None,
    messages: Sequence[Mapping[str, Any]],
) -> int | None:
    """Return one smaller reply budget after a token-limit rejection."""
    if status not in _BUDGET_RETRY_STATUSES:
        return None
    if not isinstance(max_tokens, int) or max_tokens <= 1024:
        return None
    detail_text = str(detail or "")
    lowered = detail_text.lower()
    if not any(hint in lowered for hint in _TOKEN_ERROR_HINTS):
        return None
    cap = min(max_tokens - 1024, 8192)
    match = re.search(r"limit\s+(\d[\d,]*)", detail_text, re.IGNORECASE)
    if match:
        try:
            limit = int(match.group(1).replace(",", ""))
        except ValueError:
            limit = 0
        if limit > 0:
            try:
                prompt_chars = len(json.dumps(list(messages), ensure_ascii=False))
            except TypeError:
                prompt_chars = 0
            estimated_prompt = max(64, prompt_chars // 4)
            cap = min(cap, limit - estimated_prompt - 128)
    cap = int(cap)
    if cap < 1024 or cap >= max_tokens:
        return None
    return cap


def _extract_text(data: dict[str, Any]) -> str:
    try:
        message = data["choices"][0]["message"]
    except (KeyError, IndexError, TypeError):
        return ""
    content = message.get("content") if isinstance(message, dict) else None
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts = [
            part.get("text", "")
            for part in content
            if isinstance(part, dict) and isinstance(part.get("text"), str)
        ]
        return "".join(parts).strip()
    return ""


def _extract_gemini_text(data: Any) -> str:
    if not isinstance(data, dict):
        return ""
    try:
        parts = data["candidates"][0]["content"]["parts"]
    except (KeyError, IndexError, TypeError):
        return ""
    if not isinstance(parts, list):
        return ""
    return "".join(
        part.get("text", "")
        for part in parts
        if isinstance(part, dict) and isinstance(part.get("text"), str)
    ).strip()


def _safe_int(value: Any) -> int | None:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number >= 0 else None


def _extract_usage(
    data: dict[str, Any],
    *,
    messages: Sequence[Mapping[str, Any]] | None = None,
    reply_text: str = "",
) -> dict[str, Any]:
    """Read provider token counts, estimating only when the provider omits them."""
    usage = data.get("usage") if isinstance(data, dict) else None
    raw = usage if isinstance(usage, dict) else {}
    prompt = _safe_int(raw.get("prompt_tokens"))
    if prompt is None:
        prompt = _safe_int(raw.get("input_tokens"))
    completion = _safe_int(raw.get("completion_tokens"))
    if completion is None:
        completion = _safe_int(raw.get("output_tokens"))
    total = _safe_int(raw.get("total_tokens"))
    prompt_est = token_compressor.estimate_messages_tokens(messages or [])
    completion_est = token_compressor.estimate_text_tokens(reply_text)
    estimated = False
    if prompt is None and completion is None:
        if total is not None and total > 0:
            prompt = min(prompt_est, total)
            completion = max(0, total - prompt)
            estimated = True
        else:
            prompt = prompt_est
            completion = completion_est
            total = prompt + completion
            estimated = True
    else:
        if prompt is None:
            prompt = prompt_est
            estimated = True
        if completion is None:
            completion = completion_est
            estimated = True
        if total is None or total <= 0:
            total = prompt + completion
    return {
        "prompt_tokens": int(prompt or 0),
        "completion_tokens": int(completion or 0),
        "total_tokens": int(total or 0),
        "estimated": estimated,
    }


def _extract_tokens(data: dict[str, Any]) -> int:
    usage = data.get("usage")
    if not isinstance(usage, dict):
        return 0
    try:
        return int(usage.get("total_tokens", 0) or 0)
    except (TypeError, ValueError):
        return 0


_user_pools: dict[str, NexusRouter] = {}
_user_pools_lock = threading.Lock()


def _pool_path(app, user_id: str) -> Path:
    root = Path(getattr(app.state, "keys_dir", settings.keys_dir))
    return root / f"{user_id}.json"


def _database_path(app) -> str:
    return str(getattr(app.state, "database_path", settings.database_path))


def _build_pool(app, user: AuthUser) -> NexusRouter:
    secret = getattr(app.state, "secret_key", "")
    codec = EncryptedKeyCodec(secret)
    database_path = _database_path(app)

    # Import an old per-person file and the old single-person keys.json once.
    # A damaged old file is logged and left in place; the database pool can
    # still be used. A valid file is deleted only after its row is committed.
    try:
        migrate_user_key_files(
            database_path,
            user.id,
            Path(getattr(app.state, "keys_dir", settings.keys_dir)),
            settings.keys_path,
            codec,
        )
    except (KeyVaultError, OSError) as exc:
        logger.error("Legacy provider key import failed: %s", exc)

    # Environment provider keys belong only to the unsigned local owner. A
    # hosted person starts empty and can only use keys they add themselves.
    hosted = bool(app.state.auth_required)
    pool = NexusRouter(
        None,
        store=DatabaseKeyStore(database_path, user.id, codec),
        keyless=True,
        env={} if hosted else None,
        catalog_file=settings.catalog_path,
        hosted=hosted,
        database_path=database_path,
        user_id=user.id,
        timezone_name=user.timezone,
    )
    # The local owner starts with the Both role from the database migration.
    # Apply its free starting setup once; later pool builds keep the person's
    # own edits because role_setup is already recorded in the pool state.
    # Hosted accounts apply role setup at signup and role change only, so an
    # existing hosted chain is never overwritten on a later pool build.
    role = str(getattr(user, "role", "") or "").strip().lower()
    if (
        not hosted
        and role
        and str(pool._read().get("role_setup") or "") != role
    ):
        try:
            pool.apply_role_setup(role)
        except Exception as exc:  # noqa: BLE001 - pool build must still work
            logger.warning("Role starting setup failed: %s", exc)
    return pool


def get_key_pool(
    request: Request, user: AuthUser = Depends(get_current_user)
) -> NexusRouter:
    """The signed-in person's pool. Failover, cooldown and keyless are unchanged."""
    target = _pool_path(request.app, user.id)
    cache_key = (
        f"db:{_database_path(request.app)}|{target}|"
        f"hosted={bool(request.app.state.auth_required)}"
    )
    with _user_pools_lock:
        pool = _user_pools.get(cache_key)
        if pool is None:
            pool = _build_pool(request.app, user)
            _user_pools[cache_key] = pool
        return pool


def pool_for_user_id(app, user_id: str) -> NexusRouter:
    """Return the cached router pool for an account without a request object.

    Used by the OpenAI-compatible endpoint, where the caller authenticates with
    a NexusRoute key instead of a browser session.
    """
    from app.services.auth_store import UserStore

    target = _pool_path(app, user_id)
    cache_key = (
        f"db:{_database_path(app)}|{target}|"
        f"hosted={bool(app.state.auth_required)}"
    )
    with _user_pools_lock:
        pool = _user_pools.get(cache_key)
        if pool is None:
            user = UserStore(_database_path(app)).get_user(user_id)
            if user is None:
                raise RouterError("The account for this NexusRoute key no longer exists.")
            pool = _build_pool(app, user)
            _user_pools[cache_key] = pool
        return pool


def local_pool_for_cli() -> NexusRouter:
    """CLI access to the local owner's encrypted pool, outside a request."""
    from app.services.auth_store import UserStore

    from app.core.secret_key import resolve_secret_key

    codec = EncryptedKeyCodec(resolve_secret_key()[0])
    database_path = settings.database_path
    UserStore(database_path)
    migrate_user_key_files(
        database_path,
        LOCAL_USER_ID,
        settings.keys_dir,
        settings.keys_path,
        codec,
    )
    return NexusRouter(
        None,
        store=DatabaseKeyStore(database_path, LOCAL_USER_ID, codec),
        keyless=True,
        catalog_file=settings.catalog_path,
        database_path=database_path,
        user_id=LOCAL_USER_ID,
    )


def _cli(argv: Sequence[str] | None = None) -> int:
    """Manage the pool from a terminal: list, add, remove, mode."""
    import argparse
    import getpass
    import sys

    from app.core.config import settings

    parser = argparse.ArgumentParser(prog="nexus_router", description="Nexus key pool")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="show every key, masked")

    add = commands.add_parser("add", help="add a provider key")
    add.add_argument("provider", choices=sorted(PROVIDER_CONFIGS))
    add.add_argument("--label", default="")
    add.add_argument("--key", help="omit to type it without echoing")
    add.add_argument("--base-url", dest="base_url")
    add.add_argument("--model")

    remove = commands.add_parser("remove", help="remove a key by id or label")
    remove.add_argument("identifier")

    mode = commands.add_parser("mode", help="show or set fast/smart")
    mode.add_argument("value", nargs="?", choices=MODES)

    commands.add_parser("sync", help="refresh the free model catalog")

    grab = commands.add_parser("grab", help="open key pages and watch the clipboard")
    grab.add_argument("--seconds", type=int, default=300)

    args = parser.parse_args(list(argv) if argv is not None else sys.argv[1:])
    try:
        pool = local_pool_for_cli()
    except KeyVaultError as exc:
        print(f"Cannot open the key pool: {exc}")
        return 1

    if args.command == "list":
        keys = pool.list_keys()
        if not keys:
            print("The pool is empty.")
            return 0
        print(f"{len(keys)} key(s), mode {pool.get_dashboard_stats()['mode']}")
        for key in keys:
            source = " (.env)" if key["read_only"] else ""
            print(
                f"  {key['id']:<28} {key['provider']:<11} {key['label']:<24}"
                f" {key['masked_key']:<16} {key['status']:<9}{source}"
            )
        return 0

    if args.command == "add":
        secret = args.key or getpass.getpass("Paste the API key (hidden): ").strip()
        try:
            entry = pool.add_key(
                args.label,
                args.provider,
                secret,
                base_url=args.base_url,
                model=args.model,
            )
        except ValueError as exc:
            print(f"Could not add the key: {exc}")
            return 1
        print(f"Added {entry['label']} as {entry['masked_key']} ({entry['provider_name']}).")
        return 0

    if args.command == "remove":
        if pool.remove_key(args.identifier):
            print("Removed.")
            return 0
        print("No key matched that id or label (keys from .env cannot be removed).")
        return 1

    if args.command == "sync":
        catalog = pool.sync_free_catalog()
        print(
            f"Catalog saved: {catalog['openrouter_free_count']} free OpenRouter "
            f"models, {len(catalog['keyless'])} keyless endpoints."
        )
        for provider, entry in catalog["providers"].items():
            print(f"  {provider:<10} {entry['source']:<8} {len(entry['models'])} models")
        for error in catalog["errors"]:
            print(f"  note: {error}")
        return 0

    if args.command == "grab":
        result = pool.grab_free_keys(duration_seconds=args.seconds)
        print(f"Captured {len(result['captured'])} key(s).")
        for error in result["errors"]:
            print(f"  note: {error}")
        return 0

    if not args.value:
        print(pool.get_dashboard_stats()["mode"])
        return 0
    print(pool.set_mode(args.value))
    return 0


if __name__ == "__main__":
    raise SystemExit(_cli())
