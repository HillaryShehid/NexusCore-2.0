"""Live discovery of free AI models and keyless endpoints.

Nexus keeps a small catalog next to the key pool:

* every OpenRouter model priced at $0 for prompt and completion, read from the
  public catalog endpoint (no key needed);
* the keyless Pollinations endpoints, which work before any key exists;
* the free model list of each keyed provider. When a provider key is in the
  pool the list is fetched live; without a key a curated list is stored and the
  catalog says so.

The catalog is data, never a secret: it holds model names and capabilities, no
keys. A failed fetch never deletes a good catalog; the error is recorded and
the previous lists stay.
"""

from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

OPENROUTER_MODELS_URL = "https://openrouter.ai/api/v1/models"
CATALOG_FILENAME = "free_catalog.json"

KEYLESS_ENDPOINTS: list[dict[str, str]] = [
    {
        "id": "pollinations-text",
        "provider": "pollinations",
        "name": "Pollinations text (keyless)",
        "base_url": "https://text.pollinations.ai/openai",
        "model": "openai",
        "kind": "chat",
        "note": "Free, no account. One reply every 45 seconds per IP.",
    },
    {
        "id": "pollinations-image",
        "provider": "pollinations",
        "name": "Pollinations image (keyless)",
        "base_url": "https://image.pollinations.ai",
        "model": "flux",
        "kind": "image",
        "note": "Free, no account. Image generation only.",
    },
]

KEYLESS_TEXT = KEYLESS_ENDPOINTS[0]

# Curated free-tier models. They are replaced by the live list as soon as a key
# for that provider is in the pool.
DEFAULT_FREE_MODELS: dict[str, list[str]] = {
    "gemini": [
        "gemini-4-hydrogen",
        "gemini-3.8-flash",
        "gemini-3.6-flash",
        "gemini-3.5-flash-lite",
        "gemini-3.1-flash-lite",
        "gemma-4",
    ],
    "groq": [
        "openai/gpt-oss-120b",
        "openai/gpt-oss-20b",
        "qwen/qwen3.8-27b",
        "llama-3.3-70b-versatile",
        "llama-3.1-8b-instant",
    ],
    "cerebras": ["gpt-oss-120b", "qwen-3.8-27b", "inkling-2-small"],
    "openrouter": [
        "z-ai/glm-5.3:free",
        "nvidia/nemotron-3-ultra-550b-a55b:free",
        "nvidia/nemotron-3.5-lightning:free",
        "nvidia/nemotron-3.5-super-vl:free",
        "recursive/flint-v1.1:free",
        "google/gemma-4-31b-it:free",
        "google/gemma-4-26b-a4b-it:free",
    ],
    "cohere": [
        "command-a-plus",
        "command-a-03-2025",
        "command-a-reasoning-08-2025",
        "command-a-vision-07-2025",
        "north-mini-code",
        "command-r7b-12-2024",
    ],
    "nvidia": [
        "moonshotai/kimi-k3.1-pro",
        "z-ai/glm-5.3-flash",
        "nvidia/nemotron-3-ultra-550b-a55b",
        "nvidia/nemotron-3.5-lightning-30b-a3b",
        "nvidia/nemotron-3.5-super-vl-120b-a12b",
        "minimaxai/minimax-m3.1-flash",
        "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning",
        "nvidia/nemotron-3.5-bolt-e4b",
        "poolside/laguna-xs-2.1",
        "stepfun-ai/step-5-preview",
        "qwen/qwen4-35b-a3b",
        "bigcode/starcoder2-15b",
    ],
    "sambanova": ["GLM-5.3", "MiniMax-M3.1-Flash", "gemma-4-31B-it", "gpt-oss-120b"],
    "siliconflow": [
        "THUDM/GLM-Z1-9B-0414",
        "Qwen/Qwen3-8B",
        "Qwen/Qwen3.5-4B",
        "deepseek-ai/DeepSeek-R1-0528-Qwen3-8B",
        "Qwen/Qwen3.5-397B-A17B",
        "deepseek-ai/DeepSeek-V3.2",
    ],
    "deepinfra": [
        "Qwen/Qwen3-Coder-480B-A35B-Instruct-Turbo",
        "deepseek-ai/DeepSeek-V4.1-Flash-1214",
        "zai-org/GLM-5.3",
        "moonshotai/Kimi-K3.1-Pro",
        "ByteDance/Seed-2.0-code",
        "Qwen/Qwen3.8-Max",
        "openai/gpt-oss-120b",
    ],
    "zai": ["glm-4.7-flash", "glm-4.5-flash", "glm-4.6v-flash"],
    "cloudflare": [
        "@cf/qwen/qwen3.8-27b",
        "@cf/openai/gpt-oss-120b",
        "@cf/zai-org/glm-4.7-flash",
        "@cf/deepseek-ai/deepseek-v4.1-flash-1017",
        "@cf/google/gemma-4-26b-a4b-it",
        "@cf/meta/llama-4-scout-17b-16e-instruct",
    ],
    "freellmapi": [
        "auto",
        "auto:coding",
        "gpt-6.2-astra",
        "glm-5.3:free",
        "qwen3-coder-free",
        "deepseek-v4.1-flash",
        "gemini-3.8-flash",
        "qwen/qwen3.8-max:free",
        "qwen3-coder-30-a3b-instruct",
        "qwen3-next-80b-a3b-instruct-free",
        "deepseek-v4-flash",
        "qwen/qwen3.8-27b",
    ],
    "mistral": ["mistral-small-latest", "mistral-large-latest", "pixtral-12b-2409"],
    "huggingface": [
        "Qwen/Qwen3-Coder-Next",
        "Qwen/Qwen3-Coder-480B-A35B-Instruct",
        "moonshotai/Kimi-K2.7-Code",
        "deepseek-ai/DeepSeek-V4.1-Flash-1214",
        "zai-org/GLM-5.3",
        "Qwen/Qwen3.8-27B",
    ],
    "deepseek": ["deepseek-v4-flash", "deepseek-v4-pro", "deepseek-flash"],
}

# Vision-capable free models per provider. OpenRouter's list is built from the
# catalog itself; the others are curated and trimmed to the live list when one
# is available.
DEFAULT_VISION_MODELS: dict[str, list[str]] = {
    "gemini": ["gemini-3.8-flash", "gemini-4-hydrogen", "gemma-4"],
    "groq": ["meta-llama/llama-4-scout-17b-16e-instruct"],
    "mistral": ["pixtral-12b-2409"],
    "cerebras": [],
    "openrouter": [],
    "cohere": ["command-a-vision-07-2025"],
    "nvidia": ["nvidia/nemotron-3.5-super-vl-120b-a12b"],
    "zai": ["glm-4.6v-flash"],
    "cloudflare": [
        "@cf/google/gemma-4-26b-a4b-it",
        "@cf/meta/llama-4-scout-17b-16e-instruct",
    ],
    "freellmapi": ["gemini-3.8-flash"],
}

PROVIDER_MODEL_URLS = {
    "groq": "https://api.groq.com/openai/v1/models",
    "cerebras": "https://api.cerebras.ai/v1/models",
    "mistral": "https://api.mistral.ai/v1/models",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/models",
    "cohere": "https://api.cohere.com/compatibility/v1/models",
    "nvidia": "https://integrate.api.nvidia.com/v1/models",
    "sambanova": "https://api.sambanova.ai/v1/models",
    "siliconflow": "https://api.siliconflow.com/v1/models",
    "deepinfra": "https://api.deepinfra.com/v1/openai/models",
    "huggingface": "https://router.huggingface.co/v1/models",
    "zai": "https://api.z.ai/api/paas/v4/models",
    "deepseek": "https://api.deepseek.com/models",
    "freellmapi": "https://freellmapi.co/v1/models",
}

_CATALOG_LOCK = threading.RLock()


def catalog_path_for(keys_file: str | Path) -> Path:
    return Path(keys_file).parent / CATALOG_FILENAME


def is_free_pricing(pricing: Any) -> bool:
    """OpenRouter prices are strings like "0" or "0.000001"."""
    if not isinstance(pricing, dict):
        return False
    try:
        prompt = float(pricing.get("prompt", "nan"))
        completion = float(pricing.get("completion", "nan"))
    except (TypeError, ValueError):
        return False
    return prompt == 0 and completion == 0


NON_CHAT_MARKERS = (
    "embed",
    "whisper",
    "tts",
    "moderation",
    "rerank",
    "guard",
    "dall-e",
    "stable-diffusion",
    "lyria",
    "imagen",
    "veo",
    "sora",
    "musicgen",
    "stable-audio",
    "gpt-image",
)


def is_chat_model(name: str) -> bool:
    """Audio, embedding and image-only models cannot answer a chat request."""
    lowered = name.lower()
    if lowered == "openrouter/free":
        # The auto-router alias: it can pick a non-vision model, so it is not a
        # reliable vision target.
        return False
    return not any(marker in lowered for marker in NON_CHAT_MARKERS)


VISION_HINTS = ("-vl", "vl-", "vision", "pixtral", "llava", "internvl")


def _vision_rank(name: str) -> tuple[int, str]:
    """Vision-tuned models first; everything else keeps a stable order."""
    lowered = name.lower()
    tuned = any(hint in lowered for hint in VISION_HINTS)
    return (0 if tuned else 1, lowered)


def _openrouter_entry(model: dict[str, Any]) -> dict[str, Any]:
    architecture = model.get("architecture") or {}
    inputs = architecture.get("input_modalities") or architecture.get("modality") or []
    joined = " ".join(inputs) if isinstance(inputs, list) else str(inputs)
    return {
        "id": model.get("id", ""),
        "name": model.get("name", model.get("id", "")),
        "context_length": model.get("context_length"),
        "vision": "image" in joined,
        "audio": "audio" in joined,
    }


def fetch_openrouter_free(timeout: float = 20.0) -> tuple[list[dict[str, Any]], str | None]:
    try:
        response = httpx.get(OPENROUTER_MODELS_URL, timeout=timeout)
    except httpx.HTTPError as exc:
        return [], f"OpenRouter catalog unreachable ({exc.__class__.__name__})."
    if response.status_code >= 400:
        return [], f"OpenRouter catalog returned {response.status_code}."

    try:
        data = response.json()
    except ValueError:
        return [], "OpenRouter catalog was not JSON."

    models = data.get("data") if isinstance(data, dict) else None
    if not isinstance(models, list):
        return [], "OpenRouter catalog had an unexpected shape."

    free = [
        _openrouter_entry(model)
        for model in models
        if isinstance(model, dict)
        and is_free_pricing(model.get("pricing"))
        and is_chat_model(str(model.get("id", "")))
    ]
    free.sort(key=lambda model: model["id"])
    return free, None


def _model_names(payload: Any, provider: str) -> list[str]:
    if not isinstance(payload, dict):
        return []
    rows = payload.get("data") or payload.get("models")
    if not isinstance(rows, list):
        return []

    names: list[str] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        name = row.get("id") or row.get("name")
        if not isinstance(name, str) or not name:
            continue
        if provider == "gemini":
            # The Gemini list returns "models/gemini-2.5-flash" and also
            # embedding models; only keep what can answer a prompt.
            name = name.removeprefix("models/")
            methods = row.get("supportedGenerationMethods")
            if isinstance(methods, list) and "generateContent" not in methods:
                continue
            if "embedding" in name or "aqa" in name:
                continue
        names.append(name)
    return sorted(set(names))


def fetch_openai_models(
    base_url: str, api_key: str, timeout: float = 20.0
) -> tuple[list[str], str | None]:
    """Fetch every model id from an OpenAI-compatible /models endpoint."""
    url = base_url.rstrip("/") + "/models"
    headers = {"Authorization": f"Bearer {api_key}"}
    try:
        response = httpx.get(url, headers=headers, timeout=timeout)
    except httpx.HTTPError as exc:
        return [], f"Model list unreachable ({exc.__class__.__name__})."
    if response.status_code in (401, 403):
        return [], "The endpoint rejected that key."
    if response.status_code >= 400:
        return [], f"Model list returned {response.status_code}."
    try:
        payload = response.json()
    except ValueError:
        return [], "Model list was not JSON."
    names = _model_names(payload, "openai")
    if not names:
        return [], "The endpoint returned an empty model list."
    return names, None


def fetch_provider_models(
    provider: str,
    api_key: str,
    timeout: float = 20.0,
    base_url: str | None = None,
) -> tuple[list[str], str | None]:
    url = PROVIDER_MODEL_URLS.get(provider)
    if provider == "freellmapi" and base_url:
        url = base_url.rstrip("/") + "/models"
    if not url:
        return [], "That provider has no live model list."
    headers = {"Authorization": f"Bearer {api_key}"}
    params = None
    if provider == "gemini":
        headers = {"x-goog-api-key": api_key}

    try:
        response = httpx.get(url, headers=headers, params=params, timeout=timeout)
    except httpx.HTTPError as exc:
        return [], f"{provider} model list unreachable ({exc.__class__.__name__})."
    if response.status_code in (401, 403):
        return [], f"{provider} rejected that key."
    if response.status_code >= 400:
        return [], f"{provider} model list returned {response.status_code}."

    try:
        payload = response.json()
    except ValueError:
        return [], f"{provider} model list was not JSON."

    names = _model_names(payload, provider)
    if not names:
        return [], f"{provider} returned an empty model list."
    return names, None


def _write_atomic(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_name(f".catalog-{os.getpid()}.tmp")
    try:
        temp_path.write_text(json.dumps(data, indent=2), "utf-8")
        os.chmod(temp_path, 0o600)
        os.replace(temp_path, path)
    except BaseException:
        temp_path.unlink(missing_ok=True)
        raise


def read_catalog(path: str | Path) -> dict[str, Any] | None:
    try:
        data = json.loads(Path(path).read_text("utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def save_live_models(
    path: str | Path,
    provider: str,
    models: list[str] | tuple[str, ...],
    *,
    openrouter_free: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Save one provider's live list without touching other providers or keys."""
    provider = (provider or "").strip().lower()
    cleaned: list[str] = []
    for name in models or []:
        value = str(name or "").strip()
        if value and value not in cleaned:
            cleaned.append(value)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with _CATALOG_LOCK:
        catalog = read_catalog(path) or {}
        providers = catalog.get("providers")
        if not isinstance(providers, dict):
            providers = {}
        if provider == "openrouter":
            previous_entries = catalog.get("openrouter_free")
            previous_by_id: dict[str, dict[str, Any]] = {}
            if isinstance(previous_entries, list):
                for item in previous_entries:
                    if isinstance(item, dict) and item.get("id"):
                        previous_by_id[str(item["id"])] = dict(item)
            entries: list[dict[str, Any]] = []
            if openrouter_free is not None:
                for item in openrouter_free:
                    if (
                        isinstance(item, dict)
                        and str(item.get("id") or "") in cleaned
                    ):
                        entries.append(dict(item))
            seen = {str(item.get("id") or "") for item in entries}
            for name in cleaned:
                if name not in seen:
                    entries.append(
                        previous_by_id.get(name)
                        or {
                            "id": name,
                            "name": name,
                            "context_length": None,
                            "vision": False,
                            "audio": False,
                        }
                    )
            order = {name: index for index, name in enumerate(cleaned)}
            entries = [
                item
                for item in entries
                if str(item.get("id") or "") in order
            ]
            entries.sort(key=lambda item: order[str(item.get("id") or "")])
            catalog["openrouter_free"] = entries
            catalog["openrouter_free_count"] = len(entries)
            catalog["synced_at"] = now
            vision = sorted(
                (str(item["id"]) for item in entries if item.get("vision")),
                key=_vision_rank,
            )
            providers["openrouter"] = {
                "models": cleaned,
                "vision_models": vision,
                "source": "live" if cleaned else "default",
                "error": None,
                "synced_at": now,
            }
        else:
            curated_vision = list(DEFAULT_VISION_MODELS.get(provider, []))
            providers[provider] = {
                "models": cleaned,
                "vision_models": [name for name in curated_vision if name in cleaned],
                "source": "live" if cleaned else "default",
                "error": None,
                "synced_at": now,
            }
        catalog["providers"] = providers
        catalog.setdefault("keyless", KEYLESS_ENDPOINTS)
        catalog.setdefault("errors", [])
        _write_atomic(Path(path), catalog)
        return catalog


def prune_free_model(path: str | Path, provider: str, model: str) -> bool:
    """Drop one unusable model from the saved list for that provider."""
    provider = (provider or "").strip().lower()
    target = str(model or "").strip()
    if not provider or not target:
        return False
    with _CATALOG_LOCK:
        catalog = read_catalog(path)
        if not isinstance(catalog, dict):
            return False
        providers = catalog.get("providers")
        if not isinstance(providers, dict):
            return False
        changed = False
        entry = providers.get(provider)
        if isinstance(entry, dict):
            raw_models = entry.get("models")
            if isinstance(raw_models, list):
                kept = [str(name) for name in raw_models if str(name) != target]
                if len(kept) != len(raw_models):
                    entry["models"] = kept
                    changed = True
            raw_vision = entry.get("vision_models")
            if isinstance(raw_vision, list) and any(
                str(name) == target for name in raw_vision
            ):
                entry["vision_models"] = [
                    str(name) for name in raw_vision if str(name) != target
                ]
                changed = True
        if provider == "openrouter":
            free = catalog.get("openrouter_free")
            if isinstance(free, list):
                kept_free = [
                    item
                    for item in free
                    if not (
                        isinstance(item, dict)
                        and str(item.get("id") or "") == target
                    )
                ]
                if len(kept_free) != len(free):
                    catalog["openrouter_free"] = kept_free
                    catalog["openrouter_free_count"] = len(kept_free)
                    changed = True
        if not changed:
            return False
        _write_atomic(Path(path), catalog)
        return True


def sync_catalog(
    path: str | Path,
    keys_by_provider: dict[str, str] | None = None,
    *,
    timeout: float = 20.0,
    base_urls: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Fetch every free source and save the catalog. Never raises for network."""
    keys = keys_by_provider or {}
    urls = base_urls or {}
    previous = read_catalog(path) or {}
    previous_providers = previous.get("providers") or {}
    errors: list[str] = []

    openrouter, error = fetch_openrouter_free(timeout=timeout)
    if error:
        errors.append(error)
        openrouter = list(previous.get("openrouter_free") or [])

    providers: dict[str, Any] = {}
    for provider, defaults in DEFAULT_FREE_MODELS.items():
        api_key = keys.get(provider)
        saved = previous_providers.get(provider) or {}
        # Curated lists are already in preference order; keep them that way.
        curated_vision = list(DEFAULT_VISION_MODELS.get(provider, []))
        provider_error: str | None = None
        vision_models = list(curated_vision)
        if api_key:
            models, provider_error = fetch_provider_models(
                provider,
                api_key,
                timeout=timeout,
                base_url=urls.get(provider),
            )
            if provider_error or not models:
                errors.append(provider_error or f"{provider} returned no models.")
                # Keep the last good live list, else the curated one.
                models = list(saved.get("models") or defaults)
                source = saved.get("source", "default")
                vision_models = list(saved.get("vision_models") or curated_vision)
            else:
                source = "live"
                # A live list is authoritative: a vision model the provider no
                # longer lists must not survive from an old catalog.
                vision_models = [name for name in curated_vision if name in models]
        else:
            models = list(saved.get("models") or defaults)
            source = saved.get("source", "default")

        providers[provider] = {
            "models": models,
            "vision_models": vision_models,
            "source": source,
            "error": provider_error if api_key else None,
        }

    # The OpenRouter free list is a provider list too, so one shape drives
    # routing. The dedicated list stays for the dashboard count.
    openrouter_models = [model["id"] for model in openrouter if model.get("id")]
    previous_openrouter = previous_providers.get("openrouter") or {}
    vision_models = sorted(
        (model["id"] for model in openrouter if model.get("vision")), key=_vision_rank
    )
    if error:
        # Keep the last good list only when the fetch itself failed.
        openrouter_models = list(previous_openrouter.get("models") or [])
        vision_models = list(previous_openrouter.get("vision_models") or [])
    providers["openrouter"] = {
        "models": openrouter_models,
        "vision_models": vision_models,
        "source": (
            "live"
            if openrouter and not error
            else previous_openrouter.get("source", "default")
        ),
        "error": error,
    }

    catalog = {
        "synced_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "openrouter_free": openrouter,
        "openrouter_free_count": len(openrouter),
        "keyless": KEYLESS_ENDPOINTS,
        "providers": providers,
        "errors": errors,
    }
    _write_atomic(Path(path), catalog)
    return catalog


def vision_models_by_provider(path: str | Path) -> dict[str, list[str]]:
    """Vision-capable model ids discovered per provider."""
    data = read_catalog(path) or {}
    providers = data.get("providers") or {}
    result: dict[str, list[str]] = {}
    for provider, entry in providers.items():
        models = entry.get("vision_models") if isinstance(entry, dict) else None
        if isinstance(models, list):
            result[provider] = [name for name in models if isinstance(name, str)]
    return result


def free_models_by_provider(path: str | Path) -> dict[str, list[str]]:
    """Model lists from the catalog, for routing extra attempts."""
    data = read_catalog(path) or {}
    providers = data.get("providers") or {}
    result: dict[str, list[str]] = {}
    for provider, entry in providers.items():
        models = entry.get("models") if isinstance(entry, dict) else None
        if isinstance(models, list):
            result[provider] = [name for name in models if isinstance(name, str)]
    return result



