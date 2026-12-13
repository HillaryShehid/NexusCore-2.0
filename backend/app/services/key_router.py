"""A pool of free provider keys with rotation, cooldown and usage tracking.

Each key entry records how many requests it served and how many tokens it used,
so the dashboard can show real numbers. A key that hits a rate limit sleeps for
a cooldown period; a key that is rejected as unauthorised is marked invalid and
skipped until it is removed.

Keys live in a local JSON file that is gitignored and readable only by the
current user. The API never returns a full key, only a masked form.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
import time
from functools import lru_cache
from pathlib import Path
from typing import Any, Sequence

import httpx

DEFAULT_COOLDOWN_SECONDS = 60
DEFAULT_TIMEOUT_SECONDS = 60
MODES = ("fast", "smart")

# These are API base URLs, not the providers' websites. The request path
# "/chat/completions" is appended to each one. Groq's marketing site
# (groq.com) answers with HTML, so a key pointed there can never work.
PROVIDER_CONFIGS: dict[str, dict[str, str]] = {
    "groq": {
        "name": "Groq",
        "base_url": "https://api.groq.com/openai/v1",
        "fast_model": "llama-3.3-70b-versatile",
        "smart_model": "llama-3.3-70b-versatile",
    },
    "cerebras": {
        "name": "Cerebras",
        "base_url": "https://api.cerebras.ai/v1",
        "fast_model": "llama-3.3-70b",
        "smart_model": "qwen-3-32b",
    },
    "gemini": {
        "name": "Google Gemini",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "fast_model": "gemini-2.5-flash",
        "smart_model": "gemini-2.5-pro",
    },
    "mistral": {
        "name": "Mistral",
        "base_url": "https://api.mistral.ai/v1",
        "fast_model": "mistral-small-latest",
        "smart_model": "mistral-large-latest",
    },
    "openrouter": {
        "name": "OpenRouter",
        "base_url": "https://openrouter.ai/api/v1",
        "fast_model": "meta-llama/llama-3.3-70b-instruct:free",
        "smart_model": "qwen/qwen3-coder:free",
    },
}

FAST_ORDER = ["groq", "cerebras", "gemini", "mistral", "openrouter"]
SMART_ORDER = ["gemini", "mistral", "openrouter", "cerebras", "groq"]


class RouterError(RuntimeError):
    """Raised when the pool cannot produce a reply."""


class NexusRouter:
    def __init__(
        self,
        keys_file: str | Path,
        *,
        cooldown_seconds: float = DEFAULT_COOLDOWN_SECONDS,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    ) -> None:
        self.keys_file = Path(keys_file)
        self.cooldown_seconds = max(1.0, float(cooldown_seconds))
        self.timeout_seconds = max(5.0, min(float(timeout_seconds), 120.0))
        self._lock = threading.RLock()
        self._round_robin = 0

    # ------------------------------------------------------------------ state

    def _read(self) -> dict[str, Any]:
        try:
            raw = json.loads(self.keys_file.read_text("utf-8"))
        except FileNotFoundError:
            return {"mode": "fast", "last_provider": None, "keys": []}
        except (ValueError, OSError) as exc:
            raise RouterError(
                f"The key pool file {self.keys_file.name} could not be read. "
                "Fix its JSON or delete it to start an empty pool."
            ) from exc

        # Older layout: a plain list of keys.
        if isinstance(raw, list):
            return {"mode": "fast", "last_provider": None, "keys": raw}
        if not isinstance(raw, dict) or not isinstance(raw.get("keys", []), list):
            raise RouterError(
                f"The key pool file {self.keys_file.name} has an unexpected shape."
            )
        mode = raw.get("mode")
        return {
            "mode": mode if mode in MODES else "fast",
            "last_provider": raw.get("last_provider"),
            "keys": raw["keys"],
        }

    def _write(self, state: dict[str, Any]) -> None:
        self.keys_file.parent.mkdir(parents=True, exist_ok=True)
        handle, temp_path = tempfile.mkstemp(
            dir=str(self.keys_file.parent), prefix=".keys-", suffix=".tmp"
        )
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                json.dump(state, stream, indent=2)
            os.chmod(temp_path, 0o600)
            os.replace(temp_path, self.keys_file)
        except BaseException:
            Path(temp_path).unlink(missing_ok=True)
            raise

    def _update(self, key_id: str, **changes: Any) -> None:
        with self._lock:
            state = self._read()
            for entry in state["keys"]:
                if entry.get("id") == key_id:
                    entry.update(changes)
            self._write(state)

    # -------------------------------------------------------------- pool edits

    def add_key(self, label: str, provider: str, api_key: str) -> dict[str, Any]:
        provider = (provider or "").strip().lower()
        if provider not in PROVIDER_CONFIGS:
            raise ValueError(
                f"Unsupported provider “{provider}”. Choose one of: "
                f"{', '.join(PROVIDER_CONFIGS)}."
            )
        cleaned = (api_key or "").strip()
        if len(cleaned) < 8 or any(character.isspace() for character in cleaned):
            raise ValueError("That API key is too short or contains spaces.")
        name = (label or "").strip()[:60] or f"{provider}-key"

        with self._lock:
            state = self._read()
            for entry in state["keys"]:
                if entry.get("api_key") == cleaned:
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
            state["keys"].append(entry)
            self._write(state)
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

    def set_mode(self, mode: str) -> str:
        mode = (mode or "").strip().lower()
        if mode not in MODES:
            raise ValueError(f"Unknown routing mode “{mode}”. Use fast or smart.")
        with self._lock:
            state = self._read()
            state["mode"] = mode
            self._write(state)
        return mode

    def has_keys(self) -> bool:
        with self._lock:
            return any(
                entry.get("status") != "invalid" for entry in self._read()["keys"]
            )

    # ------------------------------------------------------------- reporting

    @staticmethod
    def _sanitize(entry: dict[str, Any]) -> dict[str, Any]:
        now = time.time()
        raw = str(entry.get("api_key", ""))
        cooldown_until = float(entry.get("cooldown_until", 0) or 0)
        status = entry.get("status", "active")
        if cooldown_until > now and status != "invalid":
            status = "cooldown"
        return {
            "id": entry.get("id", ""),
            "label": entry.get("label", ""),
            "provider": entry.get("provider", ""),
            "provider_name": PROVIDER_CONFIGS.get(entry.get("provider", ""), {}).get(
                "name", entry.get("provider", "")
            ),
            "masked_key": f"{raw[:4]}…{raw[-4:]}" if len(raw) >= 12 else "••••••••",
            "status": status,
            "cooldown_remaining": max(0, int(round(cooldown_until - now))),
            "requests": int(entry.get("requests", 0) or 0),
            "tokens": int(entry.get("tokens", 0) or 0),
            "last_latency_ms": int(entry.get("last_latency_ms", 0) or 0),
            "last_error": entry.get("last_error"),
        }

    def get_dashboard_stats(self) -> dict[str, Any]:
        with self._lock:
            state = self._read()
            keys = [self._sanitize(entry) for entry in state["keys"]]
            return {
                "mode": state["mode"],
                "last_provider": state.get("last_provider"),
                "total_keys": len(keys),
                "active_keys": sum(1 for key in keys if key["status"] == "active"),
                "total_requests": sum(key["requests"] for key in keys),
                "total_tokens": sum(key["tokens"] for key in keys),
                "keys": keys,
                "providers": [
                    {"id": provider, "name": config["name"]}
                    for provider, config in PROVIDER_CONFIGS.items()
                ],
            }

    # ------------------------------------------------------------- completion

    def chat(
        self,
        messages: Sequence[dict[str, str]],
        mode: str | None = None,
    ) -> dict[str, Any]:
        if not messages:
            raise RouterError("There is nothing to send to the model.")

        with self._lock:
            state = self._read()
        keys = state["keys"]
        chosen_mode = (mode or state["mode"] or "fast").strip().lower()
        if chosen_mode not in MODES:
            raise RouterError(f"Unknown routing mode “{chosen_mode}”.")

        if not keys:
            raise RouterError(
                "The key pool is empty. Add a provider key on the Router page."
            )

        now = time.time()
        available = [
            entry
            for entry in keys
            if entry.get("status") != "invalid"
            and float(entry.get("cooldown_until", 0) or 0) <= now
        ]
        if not available:
            if all(entry.get("status") == "invalid" for entry in keys):
                raise RouterError(
                    "Every key in the pool was rejected as unauthorised. "
                    "Remove the invalid keys and add a new one."
                )
            waiting = min(
                float(entry.get("cooldown_until", 0) or 0) - now for entry in keys
                if entry.get("status") != "invalid"
            )
            raise RouterError(
                "Every key is cooling down after a rate limit. "
                f"Try again in about {max(1, int(round(waiting)))} seconds."
            )

        order = SMART_ORDER if chosen_mode == "smart" else FAST_ORDER
        start = self._round_robin % len(available)
        self._round_robin += 1
        rotated = available[start:] + available[:start]
        rotated.sort(key=lambda entry: order.index(entry["provider"])
                     if entry.get("provider") in order else 99)

        last_error: str | None = None
        for entry in rotated:
            provider = entry.get("provider", "")
            config = PROVIDER_CONFIGS.get(provider)
            if config is None:
                last_error = f"Unknown provider “{provider}” in the pool."
                continue

            model = config["smart_model"] if chosen_mode == "smart" else config["fast_model"]
            started = time.time()
            status_code, data, detail = self._send(
                provider, config["base_url"], entry["api_key"], model, messages
            )

            if status_code == 429:
                self._update(
                    entry["id"],
                    cooldown_until=time.time() + self.cooldown_seconds,
                    last_error=detail or "Rate limited (429).",
                )
                last_error = detail or f"{config['name']} rate limit reached (429)."
                continue

            if status_code in (401, 403):
                self._update(
                    entry["id"],
                    status="invalid",
                    last_error=detail or "The provider rejected this key.",
                )
                last_error = detail or f"{config['name']} rejected this key ({status_code})."
                continue

            if status_code == 0 or status_code >= 400 or not data:
                last_error = detail or f"{config['name']} returned {status_code}."
                self._update(entry["id"], last_error=last_error)
                continue

            text = _extract_text(data)
            if not text:
                last_error = f"{config['name']} returned an empty reply."
                self._update(entry["id"], last_error=last_error)
                continue

            latency_ms = int((time.time() - started) * 1000)
            used_tokens = _extract_tokens(data)

            with self._lock:
                fresh = self._read()
                for item in fresh["keys"]:
                    if item.get("id") == entry["id"]:
                        item["requests"] = int(item.get("requests", 0) or 0) + 1
                        item["tokens"] = int(item.get("tokens", 0) or 0) + used_tokens
                        item["last_latency_ms"] = latency_ms
                        item["status"] = "active"
                        item["cooldown_until"] = 0.0
                        item["last_error"] = None
                fresh["last_provider"] = provider
                self._write(fresh)

            return {
                "reply": text,
                "provider": provider,
                "provider_name": config["name"],
                "key_label": entry.get("label", ""),
                "model": model,
                "mode": chosen_mode,
                "latency_ms": latency_ms,
                "tokens": used_tokens,
            }

        raise RouterError(
            "Every available key failed. "
            f"Last error: {last_error or 'unknown provider error.'}"
        )

    # ---------------------------------------------------------------- network

    def _send(
        self,
        provider: str,
        base_url: str,
        api_key: str,
        model: str,
        messages: Sequence[dict[str, str]],
    ) -> tuple[int, dict[str, Any] | None, str | None]:
        """Return (status, body, error detail). Status 0 means unreachable."""
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        if provider == "openrouter":
            headers["X-Title"] = "NexusCore"
        payload = {"model": model, "messages": list(messages), "temperature": 0.4}
        try:
            response = httpx.post(
                f"{base_url.rstrip('/')}/chat/completions",
                headers=headers,
                json=payload,
                timeout=self.timeout_seconds,
            )
        except httpx.TimeoutException:
            return 0, None, "The provider did not answer in time."
        except httpx.HTTPError as exc:
            return 0, None, f"Could not reach the provider: {exc.__class__.__name__}."

        try:
            data = response.json()
        except ValueError:
            data = None

        if response.status_code >= 400:
            return response.status_code, None, _error_detail(data, response.status_code)
        return response.status_code, data if isinstance(data, dict) else None, None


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


def _extract_tokens(data: dict[str, Any]) -> int:
    usage = data.get("usage")
    if not isinstance(usage, dict):
        return 0
    try:
        return int(usage.get("total_tokens", 0) or 0)
    except (TypeError, ValueError):
        return 0


@lru_cache(maxsize=8)
def _pool_for(path: str) -> NexusRouter:
    return NexusRouter(path)


def get_key_pool() -> NexusRouter:
    from app.core.config import settings

    return _pool_for(settings.keys_path)
