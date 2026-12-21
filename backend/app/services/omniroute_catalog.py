"""Curated hosted-provider catalog and NexusRoute update review.

This module is the single source of truth for the provider catalog shown on
NexusRoute. It is built on the server, not in the browser. Every keyed provider
has a real https key page; every keyless provider needs no account or key.

HOSTED-ONLY RULE
----------------
A provider is listed only when Nexus can reach it from a hosted server with a
plain API key or with no key at all. Excluded on purpose:

* web-cookie providers (browser session cookies cannot live on a server);
* OAuth subscription providers (need an interactive browser sign-in);
* local CLI bridges (spawn a program installed on the owner's computer);
* local installs (Ollama, LM Studio, localhost, loopback models);
* multi-field / enterprise consoles and non-OpenAI wire formats.

NexusRoute's provider metadata is used as a reference, not copied blindly. The
curated list below is reviewed by hand. Syncing reads NexusRoute's provider files
and latest release from GitHub, saves a diff for review, and applies chosen
changes to a small overlay file. The curated constants are never overwritten.
NexusRoute is MIT licensed; see the notice below.
"""

from __future__ import annotations

import copy
import json
import os
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit

import httpx

OMNIROUTE_REPO = "cheaper-inference/OmniRoute"
SYNC_STATE_CACHE_TTL_SECONDS = 5.0
_SYNC_STATE_CACHE: dict[str, tuple[float, tuple[int, int], dict[str, Any]]] = {}
_SYNC_STATE_LOCK = threading.Lock()
OMNIROUTE_REPO_URL = f"https://github.com/{OMNIROUTE_REPO}"
OMNIROUTE_BASELINE_COMMIT = "094a1aa1c0b2c54a4c4e3065948b3d4e9c1d0165"
OMNIROUTE_LICENSE = "MIT"
OMNIROUTE_COPYRIGHT = "Copyright (c) 2026 diegosouzapw"
OMNIROUTE_LICENSE_TEXT = """MIT License

Copyright (c) 2026 diegosouzapw

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE."""
MIT_NOTICE = (
    f"Provider metadata derived from OmniRoute ({OMNIROUTE_REPO_URL}), "
    f"{OMNIROUTE_COPYRIGHT}, used under the {OMNIROUTE_LICENSE} License."
)

HOSTED_ONLY_RULE = (
    "Only providers that work from a hosted server with an API key or with no "
    "key are listed. Web-cookie, OAuth-subscription, local CLI and local-install "
    "providers are excluded."
)

EXCLUDED_KINDS = (
    "web_cookie",
    "oauth_subscription",
    "cli",
    "local_install",
    "multi_field",
    "non_openai_format",
)

# Examples kept here so tests and reviewers can check the rule explicitly.
# None of these ids may appear in the catalog.
EXCLUDED_PROVIDER_IDS = {
    "ollama": "local_install",
    "lm-studio": "local_install",
    "vllm": "local_install",
    "duckduckgo-web": "web_cookie",
    "cloudflare-playground": "web_cookie",
    "web-cookie": "web_cookie",
    "devin-cli-agentic": "cli",
    "auggie": "cli",
    "xai-oauth": "oauth_subscription",
    "gemini-oauth": "oauth_subscription",
    "anthropic": "non_openai_format",
}

GROUP_TITLES = {
    "keyless": "Ready with one click (no key)",
    "free": "Free tier — add a key",
    "paid": "Paid — add a key",
}
GROUP_ORDER = ("keyless", "free", "paid")

SYNC_PROVIDER_FILES = (
    "src/shared/constants/providers/apikey/ainetcafe.ts",
    "src/shared/constants/providers/apikey/beatapi.ts",
    "src/shared/constants/providers/apikey/coverage-c1.ts",
    "src/shared/constants/providers/apikey/coverage-n1.ts",
    "src/shared/constants/providers/apikey/empiriolabs.ts",
    "src/shared/constants/providers/apikey/enterprise-cloud.ts",
    "src/shared/constants/providers/apikey/frontier-labs.ts",
    "src/shared/constants/providers/apikey/gateways.ts",
    "src/shared/constants/providers/apikey/inference-hosts.ts",
    "src/shared/constants/providers/apikey/onomeo.ts",
    "src/shared/constants/providers/apikey/regional.ts",
    "src/shared/constants/providers/apikey/specialty-media.ts",
    "src/shared/constants/providers/apikey/unifically.ts",
    "src/shared/constants/providers/noauth.ts",
)
SYNC_DOC_FILES = (
    "docs/reference/PROVIDER_REFERENCE.md",
    "docs/reference/FREE_TIERS.md",
)
GITHUB_HEADERS = {
    "Accept": "application/vnd.github+json",
    "User-Agent": "NexusCore-NexusRoute-Sync",
}

_STATE_LOCK = threading.RLock()


class CatalogSyncError(RuntimeError):
    """The GitHub sync could not complete; the saved state is left intact."""


def _entry(
    provider_id: str,
    name: str,
    tier: str,
    *,
    good_for: str,
    models: list[str],
    base_url: str,
    key_url: str | None = None,
    keyless: bool = False,
    free_note: str = "",
    fast_model: str | None = None,
    smart_model: str | None = None,
    omni_id: str | None = None,
    **extra: Any,
) -> dict[str, Any]:
    item: dict[str, Any] = {
        "id": provider_id,
        "omni_id": omni_id or provider_id,
        "name": name,
        "tier": tier,
        "keyless": bool(keyless),
        "key_url": None if keyless else key_url,
        "base_url": base_url,
        "models": list(models),
        "fast_model": fast_model or (models[0] if models else ""),
        "smart_model": smart_model or fast_model or (models[0] if models else ""),
        "good_for": good_for,
        "free_note": free_note,
        "source": "curated",
    }
    item.update(extra)
    return item


# Curated from NexusRoute's provider constants, registry files and documentation
# (pinned baseline commit recorded above). Every URL was checked live.
BASE_PROVIDERS: list[dict[str, Any]] = [
    # ------------------------------------------------------------ keyless
    _entry(
        "pollinations",
        "Pollinations",
        "keyless",
        keyless=True,
        good_for="Instant free chat and image generation with no account.",
        models=["openai"],
        base_url="https://text.pollinations.ai/openai",
        fast_model="openai",
        smart_model="openai",
        no_tools=True,
        free_note="Free, no key. One reply every 45 seconds per IP.",
    ),
    _entry(
        "aihorde",
        "AI Horde",
        "keyless",
        keyless=True,
        omni_id="aihorde",
        good_for="Crowdsourced open models on a shared volunteer queue. Good for casual chat; replies can be slow.",
        models=[
            "koboldcpp/Apertus-v1.5-8B",
            "Qwen/Qwen3.8-Flash-Next",
            "koboldcpp/Qwen3-1.7B",
        ],
        base_url="https://oai.aihorde.net/v1",
        fast_model="koboldcpp/Apertus-v1.5-8B",
        smart_model="Qwen/Qwen3.8-Flash-Next",
        free_note="Free, no key. Shared queue; use the documented anonymous key.",
        anonymous_key="0000000000",
        no_tools=True,
        timeout_seconds=120,
    ),
    _entry(
        "kilo",
        "Kilo Gateway",
        "keyless",
        keyless=True,
        good_for="Free keyless gateway with strong coding models and a free auto router.",
        models=[
            "kilo-auto/free",
            "nvidia/nemotron-3-ultra-550b-a55b:free",
            "nvidia/nemotron-3.5-lightning:free",
            "recursive/flint-v1.1:free",
            "nvidia/nemotron-3.5-super-vl:free",
        ],
        base_url="https://ai-gateway.kilo.ai/api/v1",
        fast_model="kilo-auto/free",
        smart_model="nvidia/nemotron-3-ultra-550b-a55b:free",
        free_note="Free, no key. About 200 requests per hour per IP; free model availability can change.",
        timeout_seconds=120,
    ),
    _entry(
        "ovh",
        "OVHcloud AI Endpoints",
        "keyless",
        keyless=True,
        good_for="EU-hosted open coding models with no account or key.",
        models=[
            "Qwen3.5-397B-A17B",
            "Qwen3.8-27B",
            "Qwen3.6-27B",
            "DeepSeek-V4.1-Flash-1017",
            "gpt-oss-120b",
            "gemma-4-26b-a4b",
            "laguna-xs-2.1",
        ],
        base_url="https://oai.endpoints.kepler.ai.cloud.ovh.net/v1",
        fast_model="Qwen3.8-27B",
        smart_model="Qwen3.5-397B-A17B",
        free_note="Free, no key. 2 requests per minute per IP and model.",
        no_tools=True,
        timeout_seconds=180,
    ),
    # ------------------------------------------------------- free tier
    _entry(
        "groq",
        "Groq",
        "free",
        good_for="Very fast open models and Whisper speech-to-text.",
        models=[
            "openai/gpt-oss-120b",
            "openai/gpt-oss-20b",
            "qwen/qwen3.8-27b",
            "llama-3.3-70b-versatile",
            "llama-3.1-8b-instant",
        ],
        base_url="https://api.groq.com/openai/v1",
        key_url="https://console.groq.com/keys",
        fast_model="llama-3.1-8b-instant",
        smart_model="openai/gpt-oss-120b",
        vision_model="meta-llama/llama-4-scout-17b-16e-instruct",
        free_note="Free plan with per-model daily token limits.",
    ),
    _entry(
        "cerebras",
        "Cerebras",
        "free",
        good_for="Ultra-fast inference for open models with a free starting credit.",
        models=["gpt-oss-120b", "qwen-3.8-27b", "inkling-2-small"],
        base_url="https://api.cerebras.ai/v1",
        key_url="https://cloud.cerebras.ai/",
        fast_model="gpt-oss-120b",
        smart_model="qwen-3.8-27b",
        free_note="One-time $5 starting credit; sign in and open API Keys in the console.",
    ),
    _entry(
        "gemini",
        "Google Gemini",
        "free",
        good_for="Large-context chat, vision and video with a Google AI Studio key.",
        models=[
            "gemini-4-hydrogen",
            "gemini-3.8-flash",
            "gemini-3.6-flash",
            "gemini-3.5-flash-lite",
            "gemini-3.1-flash-lite",
            "gemma-4",
        ],
        base_url="https://generativelanguage.googleapis.com/v1beta/openai",
        key_url="https://aistudio.google.com/apikey",
        fast_model="gemini-3.5-flash-lite",
        smart_model="gemini-3.8-flash",
        vision_model="gemini-3.8-flash",
        video_model="gemini-3.8-flash",
        free_note="Free tier through Google AI Studio; daily and regional limits apply.",
    ),
    _entry(
        "openrouter",
        "OpenRouter",
        "free",
        good_for="One key for many models, including a rotating set of $0 :free models.",
        models=[
            "z-ai/glm-5.3:free",
            "nvidia/nemotron-3-ultra-550b-a55b:free",
            "nvidia/nemotron-3.5-lightning:free",
            "nvidia/nemotron-3.5-super-vl:free",
            "recursive/flint-v1.1:free",
            "google/gemma-4-31b-it:free",
            "google/gemma-4-26b-a4b-it:free",
            "liquid/lfm-3-1.7b:free",
        ],
        base_url="https://openrouter.ai/api/v1",
        key_url="https://openrouter.ai/keys",
        fast_model="nvidia/nemotron-3.5-lightning:free",
        smart_model="z-ai/glm-5.3:free",
        vision_model="nvidia/nemotron-3.5-super-vl:free",
        free_note=(
            "Free models use the :free suffix. Standard free-model limits are "
            "20 requests per minute and 50 requests per day; accounts with "
            "credits can get a higher daily cap."
        ),
        free_limits={
            "requests_per_minute": 20,
            "requests_per_day": 50,
            "tokens_per_day": None,
        },
    ),
    _entry(
        "cohere",
        "Cohere",
        "free",
        good_for="Command models for chat, reasoning and retrieval-friendly answers.",
        models=[
            "command-a-plus",
            "command-a-03-2025",
            "command-a-reasoning-08-2025",
            "command-a-vision-07-2025",
            "north-mini-code",
            "command-r7b-12-2024",
        ],
        base_url="https://api.cohere.com/compatibility/v1",
        key_url="https://dashboard.cohere.com/api-keys",
        fast_model="command-r7b-12-2024",
        smart_model="command-a-03-2025",
        vision_model="command-a-vision-07-2025",
        free_note="Free trial key: 1,000 API calls per month for testing; 20 requests per minute on Chat.",
    ),
    _entry(
        "nvidia",
        "NVIDIA NIM",
        "free",
        good_for="Hosted open coding models on NVIDIA's developer API.",
        models=[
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
        base_url="https://integrate.api.nvidia.com/v1",
        key_url="https://build.nvidia.com/settings/api-keys",
        fast_model="nvidia/nemotron-3.5-lightning-30b-a3b",
        smart_model="moonshotai/kimi-k3.1-pro",
        vision_model="nvidia/nemotron-3.5-super-vl-120b-a12b",
        free_note="Free developer access with about 40 requests per minute.",
        free_limits={"requests_per_minute": 40},
    ),
    _entry(
        "sambanova",
        "SambaNova",
        "free",
        good_for="Fast GLM, MiniMax and other open models on SambaNova Cloud.",
        models=["GLM-5.3", "MiniMax-M3.1-Flash", "gemma-4-31B-it", "gpt-oss-120b"],
        base_url="https://api.sambanova.ai/v1",
        key_url="https://cloud.sambanova.ai/apis",
        fast_model="gpt-oss-120b",
        smart_model="GLM-5.3",
        free_note="$5 free credits on signup for 30 days; no card required.",
    ),
    _entry(
        "siliconflow",
        "SiliconFlow",
        "free",
        good_for="Qwen, GLM and DeepSeek open models through one OpenAI-compatible API.",
        models=[
            "THUDM/GLM-Z1-9B-0414",
            "Qwen/Qwen3-8B",
            "Qwen/Qwen3.5-4B",
            "deepseek-ai/DeepSeek-R1-0528-Qwen3-8B",
            "Qwen/Qwen3.5-397B-A17B",
            "deepseek-ai/DeepSeek-V3.2",
        ],
        base_url="https://api.siliconflow.com/v1",
        key_url="https://cloud.siliconflow.com/account/ak",
        fast_model="Qwen/Qwen3-8B",
        smart_model="Qwen/Qwen3.5-397B-A17B",
        free_note="$1 free credits plus some currently $0 models after verification; strong models use credits.",
    ),
    _entry(
        "deepinfra",
        "DeepInfra",
        "free",
        good_for="Hosted open coding models with OpenAI-compatible chat and reasoning.",
        models=[
            "Qwen/Qwen3-Coder-480B-A35B-Instruct-Turbo",
            "deepseek-ai/DeepSeek-V4.1-Flash-1214",
            "zai-org/GLM-5.3",
            "moonshotai/Kimi-K3.1-Pro",
            "ByteDance/Seed-2.0-code",
            "Qwen/Qwen3.8-Max",
            "openai/gpt-oss-120b",
        ],
        base_url="https://api.deepinfra.com/v1/openai",
        key_url="https://deepinfra.com/dash/keys",
        fast_model="openai/gpt-oss-120b",
        smart_model="Qwen/Qwen3-Coder-480B-A35B-Instruct-Turbo",
        free_note="Free signup credits for API testing and model exploration.",
    ),
    _entry(
        "zai",
        "Z.ai (GLM)",
        "free",
        good_for="Free GLM Flash coding models with a standard Z.ai API key.",
        models=["glm-4.7-flash", "glm-4.5-flash", "glm-4.6v-flash"],
        base_url="https://api.z.ai/api/paas/v4",
        key_url="https://z.ai/manage-apikey/apikey-list",
        fast_model="glm-4.5-flash",
        smart_model="glm-4.7-flash",
        vision_model="glm-4.6v-flash",
        free_note="GLM Flash models are free; no card required. Rate limits are not published.",
    ),
    _entry(
        "cloudflare",
        "Cloudflare Workers AI",
        "free",
        good_for="Free daily Workers AI allowance with Qwen, GLM, GPT-OSS and DeepSeek.",
        models=[
            "@cf/qwen/qwen3.8-27b",
            "@cf/openai/gpt-oss-120b",
            "@cf/zai-org/glm-4.7-flash",
            "@cf/deepseek-ai/deepseek-v4.1-flash-1017",
            "@cf/google/gemma-4-26b-a4b-it",
            "@cf/meta/llama-4-scout-17b-16e-instruct",
        ],
        base_url="https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/v1",
        key_url="https://dash.cloudflare.com/profile/api-tokens",
        fast_model="@cf/openai/gpt-oss-120b",
        smart_model="@cf/qwen/qwen3.8-27b",
        vision_model="@cf/google/gemma-4-26b-a4b-it",
        free_note="10,000 Neurons per day free. Replace {account_id} in the base URL with your Cloudflare account ID.",
        base_url_editable=True,
        base_url_note="Replace {account_id} with your Cloudflare account ID. Create a Workers AI API token.",
    ),
    _entry(
        "freellmapi",
        "FreeLLMAPI",
        "free",
        good_for="One self-hosted key for hundreds of free models, including GPT Astra 6.2 and coding routers.",
        models=[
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
        base_url="https://freellmapi.co/v1",
        key_url="https://freellmapi.co/",
        fast_model="auto",
        smart_model="auto:coding",
        free_note=(
            "Self-hosted router: one key exposes all models from your instance. "
            "freellmapi.co is the project site; edit the base URL to your instance "
            "(for example a public tunnel to the desktop app on port 31415)."
        ),
        base_url_editable=True,
        base_url_note=(
            "FreeLLMAPI is self-hosted. freellmapi.co has no hosted chat API; "
            "paste your instance URL, for example a public tunnel to your desktop app on port 31415."
        ),
        allow_custom_models=True,
    ),
    # ------------------------------------------------------------- paid
    _entry(
        "openai",
        "OpenAI",
        "paid",
        good_for="OpenAI's GPT models through the official API.",
        models=["gpt-5.4-mini", "gpt-5.4", "gpt-4.1-mini", "gpt-4.1"],
        base_url="https://api.openai.com/v1",
        key_url="https://platform.openai.com/api-keys",
        fast_model="gpt-5.4-mini",
        smart_model="gpt-5.4",
        free_note="Paid API usage; prepaid credits or billing required.",
    ),
    _entry(
        "xai",
        "xAI (Grok)",
        "paid",
        good_for="Grok models through xAI's OpenAI-compatible API.",
        models=["grok-4.3", "grok-4.6", "grok-build-0.1"],
        base_url="https://api.x.ai/v1",
        key_url="https://console.x.ai/team/default/api-keys",
        fast_model="grok-4.3",
        smart_model="grok-4.6",
        free_note="Paid API usage; add credits to the xAI console.",
    ),
    _entry(
        "perplexity",
        "Perplexity",
        "paid",
        good_for="Web-grounded search answers with the Sonar models.",
        models=["sonar", "sonar-pro", "sonar-reasoning-pro", "sonar-deep-research"],
        base_url="https://api.perplexity.ai",
        key_url="https://console.perplexity.ai/project/keys",
        fast_model="sonar",
        smart_model="sonar-pro",
        free_note="Paid API usage; buy API credits before calling.",
    ),
    _entry(
        "together",
        "Together AI",
        "paid",
        good_for="Serverless open models including Llama, DeepSeek and Qwen.",
        models=[
            "meta-llama/Llama-3.3-70B-Instruct-Turbo",
            "deepseek-ai/DeepSeek-R1",
            "Qwen/Qwen3-235B-A22B",
            "meta-llama/Llama-4-Maverick-17B-128E-Instruct-FP8",
        ],
        base_url="https://api.together.xyz/v1",
        key_url="https://api.together.ai/settings/api-keys",
        fast_model="meta-llama/Llama-3.3-70B-Instruct-Turbo",
        smart_model="deepseek-ai/DeepSeek-R1",
        free_note="Fully prepaid; a minimum credit purchase is required.",
    ),
    _entry(
        "mistral",
        "Mistral",
        "paid",
        good_for="General chat, coding and vision with the Mistral API.",
        models=[
            "mistral-small-latest",
            "mistral-large-latest",
            "devstral-2512",
            "labs-devstral-small-2512",
        ],
        base_url="https://api.mistral.ai/v1",
        key_url="https://console.mistral.ai/api-keys",
        fast_model="mistral-small-latest",
        smart_model="mistral-large-latest",
        vision_model="pixtral-12b-2409",
        free_note="Paid API; Mistral's free API ended in November 2026.",
    ),
    _entry(
        "huggingface",
        "Hugging Face",
        "paid",
        good_for="Open coding models through Hugging Face's OpenAI-compatible inference router.",
        models=[
            "Qwen/Qwen3-Coder-Next",
            "Qwen/Qwen3-Coder-480B-A35B-Instruct",
            "moonshotai/Kimi-K2.7-Code",
            "deepseek-ai/DeepSeek-V4.1-Flash-1214",
            "zai-org/GLM-5.3",
            "Qwen/Qwen3.8-27B",
        ],
        base_url="https://router.huggingface.co/v1",
        key_url="https://huggingface.co/settings/tokens",
        fast_model="Qwen/Qwen3.8-27B",
        smart_model="Qwen/Qwen3-Coder-Next",
        free_note="Paid inference credits or PRO; the free Inference API credit ended in November 2026.",
    ),
    _entry(
        "deepseek",
        "DeepSeek",
        "paid",
        good_for="DeepSeek reasoning and chat models from the official API.",
        models=["deepseek-v4-flash", "deepseek-v4-pro", "deepseek-flash"],
        base_url="https://api.deepseek.com",
        key_url="https://platform.deepseek.com/api_keys",
        fast_model="deepseek-v4-flash",
        smart_model="deepseek-v4-pro",
        free_note="Paid API; prepaid balance required. No published free tier.",
    ),
]

BASE_BY_ID = {provider["id"]: provider for provider in BASE_PROVIDERS}


def _now_iso(now: datetime | str | None = None) -> str:
    if isinstance(now, str) and now.strip():
        return now.strip()
    if isinstance(now, datetime):
        return now.astimezone(timezone.utc).isoformat(timespec="seconds")
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sync_state_path(catalog_file: str | Path) -> Path:
    """Sync metadata lives beside the free model catalog, never in git."""
    return Path(catalog_file).parent / "omniroute_sync.json"


def _empty_sync_state() -> dict[str, Any]:
    return {
        "last_checked_at": None,
        "source_commit": None,
        "source_tag": None,
        "source_release_name": None,
        "source_repo": OMNIROUTE_REPO,
        "pending": [],
        "applied": [],
        "overlay": {},
        "errors": [],
        "files": [],
        "docs": {},
    }


def _invalidate_sync_state_read(path: str | Path) -> None:
    with _SYNC_STATE_LOCK:
        _SYNC_STATE_CACHE.pop(str(Path(path)), None)


def read_sync_state(catalog_file: str | Path) -> dict[str, Any]:
    path = sync_state_path(catalog_file)
    key = str(path)
    try:
        stat = path.stat()
    except OSError:
        _invalidate_sync_state_read(path)
        return _empty_sync_state()
    signature = (stat.st_mtime_ns, stat.st_size)
    now = time.monotonic()
    with _SYNC_STATE_LOCK:
        cached = _SYNC_STATE_CACHE.get(key)
        if (
            cached is not None
            and cached[1] == signature
            and now - cached[0] < SYNC_STATE_CACHE_TTL_SECONDS
        ):
            return copy.deepcopy(cached[2])
    try:
        raw = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return _empty_sync_state()
    if not isinstance(raw, dict):
        return _empty_sync_state()
    state = _empty_sync_state()
    for item_key in state:
        if item_key in raw:
            state[item_key] = raw[item_key]
    if not isinstance(state["pending"], list):
        state["pending"] = []
    if not isinstance(state["applied"], list):
        state["applied"] = []
    if not isinstance(state["overlay"], dict):
        state["overlay"] = {}
    if not isinstance(state["errors"], list):
        state["errors"] = []
    if not isinstance(state["files"], list):
        state["files"] = []
    if not isinstance(state["docs"], dict):
        state["docs"] = {}
    with _SYNC_STATE_LOCK:
        _SYNC_STATE_CACHE[key] = (now, signature, copy.deepcopy(state))
    return state


def _write_sync_state(catalog_file: str | Path, state: dict[str, Any]) -> None:
    path = sync_state_path(catalog_file)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        temp.write_text(json.dumps(state, indent=2, sort_keys=True), "utf-8")
        os.chmod(temp, 0o600)
        os.replace(temp, path)
        _invalidate_sync_state_read(path)
    except BaseException:
        temp.unlink(missing_ok=True)
        raise


def is_hosted_chat_provider(provider: dict[str, Any]) -> bool:
    """True only for a real hosted chat provider with a key or no key.

    Imported and overlay-added entries must follow the same hosted-only rule as
    the curated catalog: an HTTPS API base URL, at least one model and no web,
    browser, translation, playground or local bridge type.
    """
    provider_id = str(provider.get("id") or "").strip().lower()
    if not provider_id or provider_id in EXCLUDED_PROVIDER_IDS:
        return False
    if not _valid_https_url(provider.get("base_url")):
        return False
    models = [str(model).strip() for model in provider.get("models") or [] if str(model).strip()]
    if not models:
        return False
    if provider.get("is_local_cli") or provider.get("browser_backed"):
        return False
    kinds = [str(kind).lower() for kind in provider.get("service_kinds") or []]
    if kinds and "llm" not in kinds:
        return False
    lowered = provider_id.replace("_", "-")
    if (
        lowered.endswith("-web")
        or lowered.startswith("web-")
        or "playground" in lowered
        or "translate" in lowered
    ):
        return False
    return True


def _merge_catalog_overlay(overlay: dict[str, Any]) -> list[dict[str, Any]]:
    """Merge one owner overlay on top of the immutable curated base."""
    providers = copy.deepcopy(BASE_PROVIDERS)
    seen: set[str] = set()
    for provider in providers:
        changes = overlay.get(provider["id"])
        if isinstance(changes, dict):
            for key, value in changes.items():
                if key in provider or key in {
                    "key_url",
                    "tier",
                    "name",
                    "free_note",
                    "models",
                    "base_url",
                    "fast_model",
                    "smart_model",
                    "free_limits",
                }:
                    provider[key] = copy.deepcopy(value)
        seen.add(provider["id"])
    for provider_id, changes in overlay.items():
        if provider_id in seen or not isinstance(changes, dict):
            continue
        entry = copy.deepcopy(changes)
        entry.setdefault("id", provider_id)
        entry.setdefault("source", "omniroute-sync")
        if not is_hosted_chat_provider(entry):
            continue
        providers.append(entry)
    return providers


def effective_catalog(catalog_file: str | Path | None = None) -> list[dict[str, Any]]:
    """Curated providers plus owner-applied overlay changes (deep copies)."""
    if catalog_file is None:
        return copy.deepcopy(BASE_PROVIDERS)
    state = read_sync_state(catalog_file)
    return _merge_catalog_overlay(dict(state.get("overlay") or {}))


def get_catalog_provider(
    provider_id: str, catalog_file: str | Path | None = None
) -> dict[str, Any] | None:
    wanted = (provider_id or "").strip().lower()
    for provider in effective_catalog(catalog_file):
        if provider.get("id") == wanted:
            return provider
    return None


def provider_config(provider: dict[str, Any]) -> dict[str, Any]:
    """Routing config derived from one catalog entry."""
    config: dict[str, Any] = {
        "name": str(provider.get("name") or provider.get("id") or "Provider"),
        "base_url": str(provider.get("base_url") or ""),
        "fast_model": str(provider.get("fast_model") or ""),
        "smart_model": str(provider.get("smart_model") or ""),
    }
    if provider.get("vision_model"):
        config["vision_model"] = str(provider["vision_model"])
    if provider.get("audio_model"):
        config["audio_model"] = str(provider["audio_model"])
    if provider.get("video_model"):
        config["video_model"] = str(provider["video_model"])
    if provider.get("anonymous_key"):
        config["anonymous_key"] = str(provider["anonymous_key"])
    if provider.get("no_tools"):
        config["no_tools"] = True
    if provider.get("timeout_seconds"):
        config["timeout_seconds"] = float(provider["timeout_seconds"])
    return config


def _valid_https_url(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    text = value.strip()
    if not text or any(character.isspace() for character in text):
        return False
    try:
        parsed = urlsplit(text)
        host = (parsed.hostname or "").lower()
    except ValueError:
        return False
    if parsed.scheme != "https" or not host:
        return False
    if parsed.username or parsed.password:
        return False
    if host in {"localhost", "127.0.0.1", "::1"} or host.endswith(".local"):
        return False
    if (text.rstrip("/") == f"https://{host}") and host in {
        "groq.com",
        "cerebras.com",
        "mistral.ai",
        "openrouter.ai",
        "cohere.com",
        "nvidia.com",
        "sambanova.ai",
        "siliconflow.com",
        "deepinfra.com",
        "huggingface.co",
        "deepseek.com",
        "openai.com",
        "x.ai",
        "perplexity.ai",
        "together.ai",
    }:
        return False
    return True


def validate_catalog(providers: list[dict[str, Any]]) -> list[str]:
    """Return integrity errors for a catalog list."""
    errors: list[str] = []
    seen: set[str] = set()
    for provider in providers:
        provider_id = provider.get("id")
        if not isinstance(provider_id, str) or not provider_id.strip():
            errors.append("A provider is missing its id.")
            continue
        if provider_id in seen:
            errors.append(f"Duplicate provider id: {provider_id}.")
        seen.add(provider_id)
        if provider_id in EXCLUDED_PROVIDER_IDS:
            errors.append(
                f"Excluded provider type {EXCLUDED_PROVIDER_IDS[provider_id]} is listed: {provider_id}."
            )
        if not str(provider.get("name") or "").strip():
            errors.append(f"{provider_id} is missing a name.")
        tier = provider.get("tier")
        if tier not in GROUP_ORDER:
            errors.append(f"{provider_id} has an unknown tier: {tier}.")
        keyless = bool(provider.get("keyless"))
        key_url = provider.get("key_url")
        if keyless:
            if tier != "keyless":
                errors.append(f"{provider_id} is keyless but not in the keyless group.")
            if key_url:
                errors.append(f"Keyless provider {provider_id} must not have a key URL.")
        else:
            if tier == "keyless":
                errors.append(f"{provider_id} is in the keyless group but needs a key.")
            if not _valid_https_url(key_url):
                errors.append(f"{provider_id} needs a valid https key URL.")
        if not _valid_https_url(provider.get("base_url")):
            errors.append(f"{provider_id} needs a valid https API base URL.")
        models = provider.get("models")
        if not isinstance(models, list) or not [
            str(model).strip() for model in models if str(model).strip()
        ]:
            errors.append(f"{provider_id} needs at least one model.")
        if "free_limits" in provider:
            limits = provider.get("free_limits")
            if not isinstance(limits, dict) or any(
                key not in FREE_LIMIT_KEYS for key in limits
            ) or any(
                value is not None
                and (
                    isinstance(value, bool)
                    or not isinstance(value, int)
                    or value <= 0
                )
                for value in limits.values()
            ):
                errors.append(f"{provider_id} has invalid free-tier limits.")
    return errors


def catalog_groups(
    providers: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    groups: list[dict[str, Any]] = []
    for tier in GROUP_ORDER:
        entries = [provider for provider in providers if provider.get("tier") == tier]
        groups.append(
            {
                "id": tier,
                "title": GROUP_TITLES[tier],
                "providers": entries,
            }
        )
    return groups


def public_sync_state(state: dict[str, Any]) -> dict[str, Any]:
    pending = [copy.deepcopy(item) for item in state.get("pending") or []]
    return {
        "last_checked_at": state.get("last_checked_at"),
        "source_commit": state.get("source_commit"),
        "source_tag": state.get("source_tag"),
        "source_release_name": state.get("source_release_name"),
        "source_repo": state.get("source_repo") or OMNIROUTE_REPO,
        "source_repo_url": OMNIROUTE_REPO_URL,
        "pending": pending,
        "pending_count": len(pending),
        "applyable_count": sum(1 for item in pending if item.get("applyable")),
        "applied": copy.deepcopy(state.get("applied") or []),
        "applied_count": len(state.get("overlay") or {}),
        "errors": list(state.get("errors") or []),
        "files": list(state.get("files") or []),
        "docs": copy.deepcopy(state.get("docs") or {}),
    }


# ----------------------------------------------------------------- parsing

_CHUNK_START = re.compile(r'\n  (?:"[^"]+"|[A-Za-z0-9_]+):\s*\{')


def _string_field(chunk: str, name: str) -> str | None:
    match = re.search(rf'\b{re.escape(name)}\s*:\s*(?:\n\s*)?"((?:[^"\\]|\\.)*)"', chunk)
    if not match:
        return None
    raw = match.group(1)
    try:
        return json.loads(f'"{raw}"')
    except ValueError:
        return raw.replace('\\"', '"')


def _bool_field(chunk: str, name: str) -> bool | None:
    match = re.search(rf"\b{re.escape(name)}\s*:\s*(true|false)", chunk)
    if not match:
        return None
    return match.group(1) == "true"


FREE_LIMIT_KEYS = ("requests_per_minute", "requests_per_day", "tokens_per_day")
_FREE_LIMIT_ALIASES = {
    "requests_per_minute": (
        "requestsPerMinute",
        "requests_per_min",
        "requestsPerMin",
        "rpm",
        "requests_minute",
    ),
    "requests_per_day": (
        "requestsPerDay",
        "requests_per_day",
        "rpd",
        "requests_day",
    ),
    "tokens_per_day": (
        "tokensPerDay",
        "tokens_per_day",
        "tpd",
        "tokens_day",
    ),
}


def _clean_free_limits(value: Any) -> dict[str, int]:
    """Keep only known positive integer free-tier limits."""
    if not isinstance(value, dict):
        return {}
    clean: dict[str, int] = {}
    for key in FREE_LIMIT_KEYS:
        raw = value.get(key)
        if raw is None or isinstance(raw, bool):
            continue
        try:
            number = int(raw)
        except (TypeError, ValueError):
            continue
        if number > 0:
            clean[key] = number
    return clean


def _free_limits_field(chunk: str) -> dict[str, int]:
    """Read a freeLimits / free_limits / limits object from one TS chunk."""
    match = re.search(r"\b(?:freeLimits|free_limits|limits)\s*:\s*\{", chunk)
    if not match:
        return {}
    start = chunk.find("{", match.start())
    if start < 0:
        return {}
    depth = 0
    end = -1
    for index in range(start, min(len(chunk), start + 4000)):
        char = chunk[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                end = index
                break
    if end < 0:
        return {}
    block = chunk[start : end + 1]
    limits: dict[str, int] = {}
    for key in FREE_LIMIT_KEYS:
        for alias in _FREE_LIMIT_ALIASES[key]:
            number_match = re.search(rf"\b{re.escape(alias)}\s*:\s*(\d+)", block)
            if number_match:
                number = int(number_match.group(1))
                if number > 0:
                    limits[key] = number
                break
    return limits


def _string_list_field(chunk: str, name: str) -> list[str]:
    match = re.search(rf"\b{re.escape(name)}\s*:\s*\[([^\]]*)\]", chunk)
    if not match:
        return []
    return re.findall(r'"([^"]+)"', match.group(1))


_URL_RE = re.compile(r"https://[^\s\"'<>]+")
_KEY_PATH_MARKERS = (
    "/api-key",
    "/apikey",
    "/api_key",
    "/keys",
    "/key",
    "/tokens",
    "/token",
    "/console",
    "/dashboard",
    "/account",
    "/credential",
    "/settings",
)


def _clean_url(url: str) -> str:
    return url.rstrip(".,;:)]}")


def _key_url_from_hint(text: str) -> str | None:
    """Find the key-page URL inside NexusRoute's plain text auth hint."""
    for raw in _URL_RE.findall(text or ""):
        url = _clean_url(raw)
        lower = url.lower()
        tail = lower.split("://", 1)[-1]
        path = tail[tail.find("/") :] if "/" in tail else "/"
        if any(marker in path for marker in _KEY_PATH_MARKERS):
            return url
    return None


def _base_url_from_hint(text: str) -> str | None:
    """Extract an explicitly stated OpenAI-compatible base URL from a hint."""
    labelled = re.search(
        r"(?:base\s*url|api\s*endpoint)\s*[:\-]?\s*(https://[^\s\"'<>]+)",
        text or "",
        re.IGNORECASE,
    )
    if labelled:
        return _clean_url(labelled.group(1))
    for raw in _URL_RE.findall(text or ""):
        url = _clean_url(raw)
        if "/v1" in url.lower():
            return url
    return None


def parse_provider_ts(text: str) -> list[dict[str, Any]]:
    """Parse NexusRoute's pure-data provider objects without executing TS."""
    parsed: list[dict[str, Any]] = []
    for chunk in _CHUNK_START.split(text or "")[1:]:
        provider_id = _string_field(chunk, "id")
        if not provider_id:
            continue
        name = _string_field(chunk, "name") or provider_id
        auth_hint = _string_field(chunk, "authHint") or ""
        api_hint = _string_field(chunk, "apiHint") or ""
        api_key_url = (
            _string_field(chunk, "apiKeyUrl")
            or _string_field(chunk, "keyUrl")
            or _key_url_from_hint(auth_hint)
        )
        models = _string_list_field(chunk, "models")
        default_model = _string_field(chunk, "defaultModel")
        if default_model and default_model not in models:
            models.insert(0, default_model)
        parsed.append(
            {
                "id": provider_id,
                "name": name,
                "free_limits": _free_limits_field(chunk),
                "has_free": _bool_field(chunk, "hasFree"),
                "free_note": _string_field(chunk, "freeNote") or "",
                "key_url": api_key_url,
                "base_url": _string_field(chunk, "baseUrl")
                or _base_url_from_hint(api_hint or auth_hint),
                "website": _string_field(chunk, "website"),
                "models": models,
                "service_kinds": _string_list_field(chunk, "serviceKinds"),
                "no_auth": bool(_bool_field(chunk, "noAuth")),
                "is_local_cli": bool(_bool_field(chunk, "isLocalCli")),
                "browser_backed": bool(_bool_field(chunk, "browserBacked")),
                "subscription_risk": bool(_bool_field(chunk, "subscriptionRisk")),
                "deprecated": bool(_bool_field(chunk, "deprecated")),
                "auth_hint": auth_hint,
                "api_hint": api_hint,
            }
        )
    return parsed


def _looks_unhosted(item: dict[str, Any]) -> bool:
    text = " ".join(
        str(item.get(key) or "")
        for key in ("auth_hint", "api_hint", "free_note")
    ).lower()
    markers = (
        "local cli",
        "cli binary",
        "subprocess",
        "local install",
        "runs locally",
        "on this machine",
        "browser extension",
        "browser session",
        "browser cookies",
        "cookies",
        "playwright",
        "chromium",
        "oauth",
        "subscription",
    )
    if any(marker in text for marker in markers):
        return True
    return bool(
        re.search(r"\blocal\b[^.]{0,40}\b(profile|install|machine|binary)\b", text)
    )


def _eligible_new_provider(item: dict[str, Any]) -> bool:
    """Apply the hosted-only rule to one NexusRoute provider record."""
    if item.get("is_local_cli") or item.get("browser_backed"):
        return False
    if item.get("deprecated") or item.get("subscription_risk"):
        return False
    kinds = [str(kind).lower() for kind in item.get("service_kinds") or []]
    if kinds and "llm" not in kinds:
        return False
    if item.get("no_auth"):
        # Keyless entries must explicitly declare chat/llm and cannot rely on
        # a browser, local profile, CLI or subscription to work on a server.
        return "llm" in kinds and not _looks_unhosted(item)
    if item.get("key_url") and _looks_unhosted(item):
        return False
    # API-key families without serviceKinds are text/chat providers.
    return not kinds or "llm" in kinds


def _candidate_problems(candidate: dict[str, Any]) -> list[str]:
    """A synced new provider is applyable only with complete routing config."""
    problems: list[str] = []
    if not _valid_https_url(candidate.get("base_url")):
        problems.append("no HTTPS API base URL")
    models = candidate.get("models")
    if not isinstance(models, list) or not [
        str(model).strip() for model in models if str(model).strip()
    ]:
        problems.append("no model list")
    if candidate.get("keyless"):
        if candidate.get("key_url"):
            problems.append("keyless provider has a key URL")
        if candidate.get("tier") != "keyless":
            problems.append("keyless provider is not in the keyless tier")
    else:
        if not _valid_https_url(candidate.get("key_url")):
            problems.append("no valid https key page")
        if candidate.get("tier") not in {"free", "paid"}:
            problems.append("invalid tier")
    return problems


def _doc_metadata(text: str) -> dict[str, Any]:
    meta: dict[str, Any] = {}
    front = re.match(r"^---\s*\n(.*?)\n---", text or "", re.DOTALL)
    if front:
        for line in front.group(1).splitlines():
            if ":" in line:
                key, _, value = line.partition(":")
                meta[key.strip()] = value.strip().strip('"')
    total = re.search(r"Total providers:\s*\*\*(\d+)\*\*", text or "")
    if total:
        meta["total_providers"] = int(total.group(1))
    return meta


def _json_response(response: Any) -> Any:
    try:
        return response.json()
    except (ValueError, AttributeError):
        return None


def _http_json(getter: Callable[..., Any], url: str, *, timeout: float) -> Any:
    response = getter(url, headers=GITHUB_HEADERS, timeout=timeout)
    if getattr(response, "status_code", 0) >= 400:
        raise CatalogSyncError(f"GitHub returned {response.status_code} for {url}.")
    data = _json_response(response)
    if data is None:
        raise CatalogSyncError(f"GitHub returned invalid JSON for {url}.")
    return data


def _http_text(getter: Callable[..., Any], url: str, *, timeout: float) -> tuple[int, str]:
    response = getter(url, headers={"User-Agent": "NexusCore-NexusRoute-Sync"}, timeout=timeout)
    status = int(getattr(response, "status_code", 0) or 0)
    text = getattr(response, "text", "") or ""
    return status, text


def sync_omniroute_catalog(
    catalog_file: str | Path,
    *,
    get: Callable[..., Any] | None = None,
    timeout: float = 15.0,
    now: datetime | str | None = None,
    repo: str = OMNIROUTE_REPO,
) -> dict[str, Any]:
    """Check NexusRoute on GitHub and save a review-only diff.

    The base curated catalog is never changed here. Applying is a separate
    explicit action that writes to the overlay in the sync state file.
    """
    getter = get or httpx.get
    checked_at = _now_iso(now)
    try:
        commit_data = _http_json(
            getter,
            f"https://api.github.com/repos/{repo}/commits/main",
            timeout=timeout,
        )
    except CatalogSyncError:
        raise
    except httpx.HTTPError as exc:
        raise CatalogSyncError(
            f"Could not reach GitHub to check NexusRoute ({exc.__class__.__name__})."
        ) from exc
    if not isinstance(commit_data, dict) or not commit_data.get("sha"):
        raise CatalogSyncError("GitHub did not return the NexusRoute main commit.")
    commit_sha = str(commit_data["sha"])

    errors: list[str] = []
    source_tag: str | None = None
    source_release_name: str | None = None
    try:
        release_data = _http_json(
            getter,
            f"https://api.github.com/repos/{repo}/releases/latest",
            timeout=timeout,
        )
        if isinstance(release_data, dict):
            source_tag = release_data.get("tag_name")
            source_release_name = release_data.get("name")
    except CatalogSyncError as exc:
        # A repository without a published release is normal.
        if "404" not in str(exc):
            errors.append(str(exc))
    except httpx.HTTPError as exc:
        errors.append(f"Release check failed ({exc.__class__.__name__}).")

    raw_base = f"https://raw.githubusercontent.com/{repo}/{commit_sha}/"
    parsed_by_id: dict[str, dict[str, Any]] = {}
    parsed_order: list[str] = []
    files_read: list[str] = []
    for path in SYNC_PROVIDER_FILES:
        try:
            status, text = _http_text(getter, raw_base + path, timeout=timeout)
        except httpx.HTTPError as exc:
            errors.append(f"Could not read {path} ({exc.__class__.__name__}).")
            continue
        if status >= 400 or not text.strip():
            errors.append(f"Could not read {path} (status {status}).")
            continue
        files_read.append(path)
        for item in parse_provider_ts(text):
            if item["id"] in parsed_by_id:
                continue
            parsed_by_id[item["id"]] = item
            parsed_order.append(item["id"])

    if not parsed_by_id:
        raise CatalogSyncError(
            "NexusRoute provider files could not be read. " + " ".join(errors[:3])
        ).with_traceback(None)

    docs: dict[str, Any] = {}
    for path in SYNC_DOC_FILES:
        try:
            status, text = _http_text(getter, raw_base + path, timeout=timeout)
        except httpx.HTTPError as exc:
            errors.append(f"Could not read {path} ({exc.__class__.__name__}).")
            continue
        if status >= 400 or not text.strip():
            errors.append(f"Could not read {path} (status {status}).")
            continue
        files_read.append(path)
        docs[Path(path).name] = _doc_metadata(text)

    with _STATE_LOCK:
        previous = read_sync_state(catalog_file)
        current_catalog = effective_catalog(catalog_file)
        current_by_omni = {
            str(provider.get("omni_id") or provider.get("id")): provider
            for provider in current_catalog
        }
        curated_ids = {provider.get("id") for provider in current_catalog}
        pending: list[dict[str, Any]] = []

        for omni_id in parsed_order:
            item = parsed_by_id[omni_id]
            current = current_by_omni.get(omni_id)
            if current is not None:
                provider_id = str(current.get("id"))
                tier = current.get("tier")
                if not current.get("keyless") and item.get("has_free") is not None:
                    candidate_tier = "free" if item["has_free"] else "paid"
                    if candidate_tier != tier:
                        pending.append(
                            {
                                "id": provider_id,
                                "name": current.get("name") or item.get("name"),
                                "kind": "free_tier_changed",
                                "summary": (
                                    f"{current.get('name') or provider_id} changed from "
                                    f"{tier} to {candidate_tier} in NexusRoute."
                                ),
                                "current": {"tier": tier},
                                "candidate": {
                                    "tier": candidate_tier,
                                    "free_note": item.get("free_note") or "",
                                },
                                "applyable": True,
                            }
                        )
                display_name = current.get("name") or item.get("name") or provider_id
                omni_base = str(item.get("base_url") or "").strip().rstrip("/")
                current_base = str(current.get("base_url") or "").strip().rstrip("/")
                if omni_base and _valid_https_url(omni_base) and omni_base != current_base:
                    pending.append(
                        {
                            "id": provider_id,
                            "name": display_name,
                            "kind": "base_url_changed",
                            "summary": (
                                f"{display_name} has a new API base URL in NexusRoute."
                            ),
                            "current": {"base_url": current.get("base_url")},
                            "candidate": {"base_url": omni_base},
                            "applyable": True,
                        }
                    )
                omni_models: list[str] = []
                seen_omni_models: set[str] = set()
                for raw_model in item.get("models") or []:
                    model_name = str(raw_model or "").strip()
                    if model_name and model_name not in seen_omni_models:
                        seen_omni_models.add(model_name)
                        omni_models.append(model_name)
                current_models = [
                    str(model).strip()
                    for model in current.get("models") or []
                    if str(model).strip()
                ]
                if omni_models and omni_models != current_models:
                    candidate_fast = str(current.get("fast_model") or "").strip()
                    candidate_smart = str(current.get("smart_model") or "").strip()
                    if candidate_fast not in omni_models:
                        candidate_fast = omni_models[0]
                    if candidate_smart not in omni_models:
                        candidate_smart = candidate_fast
                    added = [m for m in omni_models if m not in current_models]
                    removed = [m for m in current_models if m not in omni_models]
                    pending.append(
                        {
                            "id": provider_id,
                            "name": display_name,
                            "kind": "models_changed",
                            "summary": (
                                f"{display_name} has an updated model list in NexusRoute "
                                f"({len(current_models)} → {len(omni_models)} models)."
                            ),
                            "current": {
                                "models": current_models,
                                "fast_model": current.get("fast_model"),
                                "smart_model": current.get("smart_model"),
                            },
                            "candidate": {
                                "models": omni_models[:100],
                                "fast_model": candidate_fast,
                                "smart_model": candidate_smart,
                                "added": added[:20],
                                "removed": removed[:20],
                            },
                            "applyable": True,
                        }
                    )
                omni_limits = _clean_free_limits(item.get("free_limits"))
                current_limits = _clean_free_limits(current.get("free_limits"))
                if omni_limits and omni_limits != current_limits:
                    limit_bits = []
                    if omni_limits.get("requests_per_minute"):
                        limit_bits.append(f"{omni_limits['requests_per_minute']} requests/min")
                    if omni_limits.get("requests_per_day"):
                        limit_bits.append(f"{omni_limits['requests_per_day']} requests/day")
                    if omni_limits.get("tokens_per_day"):
                        limit_bits.append(f"{omni_limits['tokens_per_day']:,} tokens/day")
                    pending.append(
                        {
                            "id": provider_id,
                            "name": display_name,
                            "kind": "free_limits_changed",
                            "summary": (
                                f"{display_name} free-tier limits changed in NexusRoute: "
                                + ", ".join(limit_bits)
                                + "."
                            ),
                            "current": {"free_limits": current_limits},
                            "candidate": {"free_limits": omni_limits},
                            "applyable": True,
                        }
                    )
                omni_key_url = item.get("key_url")
                if _valid_https_url(omni_key_url) and omni_key_url != current.get("key_url"):
                    pending.append(
                        {
                            "id": provider_id,
                            "name": current.get("name") or item.get("name"),
                            "kind": "key_url_changed",
                            "summary": (
                                f"{current.get('name') or provider_id} has a new key page "
                                "in NexusRoute."
                            ),
                            "current": {"key_url": current.get("key_url")},
                            "candidate": {"key_url": omni_key_url},
                            "applyable": True,
                        }
                    )
                omni_name = str(item.get("name") or "").strip()
                if omni_name and omni_name != current.get("name"):
                    pending.append(
                        {
                            "id": provider_id,
                            "name": omni_name,
                            "kind": "name_changed",
                            "summary": (
                                f"{current.get('name') or provider_id} is named "
                                f"“{omni_name}” in NexusRoute."
                            ),
                            "current": {"name": current.get("name")},
                            "candidate": {"name": omni_name},
                            "applyable": True,
                        }
                    )
                continue

            if not _eligible_new_provider(item):
                continue
            if str(item.get("id")) in EXCLUDED_PROVIDER_IDS:
                continue
            keyless = bool(item.get("no_auth"))
            key_url = None if keyless else (item.get("key_url") if _valid_https_url(item.get("key_url")) else None)
            base_url = item.get("base_url") if _valid_https_url(item.get("base_url")) else ""
            tier = "keyless" if keyless else ("free" if item.get("has_free") else "paid")
            models = list(item.get("models") or [])
            candidate = {
                "id": item["id"],
                "omni_id": item["id"],
                "name": item.get("name") or item["id"],
                "tier": tier,
                "keyless": keyless,
                "key_url": key_url,
                "base_url": base_url,
                "models": models,
                "fast_model": models[0] if models else "",
                "smart_model": models[0] if models else "",
                "good_for": item.get("free_note")
                or "New provider listed by NexusRoute. Review the key page before applying.",
                "free_note": item.get("free_note") or "",
                "free_limits": _clean_free_limits(item.get("free_limits")),
                "source": "omniroute-sync",
            }
            problems = _candidate_problems(candidate)
            applyable = not problems
            summary = (
                f"New provider in NexusRoute: {item.get('name') or item['id']} "
                f"({'keyless' if keyless else tier})."
            )
            if problems:
                summary += f" Needs manual review: {', '.join(problems)}."
            pending.append(
                {
                    "id": item["id"],
                    "name": item.get("name") or item["id"],
                    "kind": "new_provider",
                    "summary": summary,
                    "current": None,
                    "candidate": candidate,
                    "applyable": applyable,
                }
            )

        state = {
            **previous,
            "last_checked_at": checked_at,
            "source_commit": commit_sha,
            "source_tag": source_tag,
            "source_release_name": source_release_name,
            "source_repo": repo,
            "pending": pending,
            "errors": errors,
            "files": files_read,
            "docs": docs,
        }
        _write_sync_state(catalog_file, state)
        return {**public_sync_state(state), "curated_ids": sorted(str(x) for x in curated_ids if x)}


def apply_omniroute_updates(
    catalog_file: str | Path,
    ids: list[str] | None = None,
    *,
    now: datetime | str | None = None,
) -> dict[str, Any]:
    """Apply chosen pending changes to the overlay; base constants stay intact."""
    applied_at = _now_iso(now)
    with _STATE_LOCK:
        state = read_sync_state(catalog_file)
        pending = list(state.get("pending") or [])
        overlay = copy.deepcopy(state.get("overlay") or {})
        applied_history = list(state.get("applied") or [])

        if ids is not None:
            wanted = {str(item) for item in ids}
            known = {str(item.get("id")) for item in pending}
            missing = sorted(wanted - known)
            if missing:
                raise ValueError(f"No pending NexusRoute update for: {', '.join(missing)}.")
            selected = [
                item
                for item in pending
                if str(item.get("id")) in wanted and item.get("applyable")
            ]
            not_ready = [
                item
                for item in pending
                if str(item.get("id")) in wanted and not item.get("applyable")
            ]
            if not_ready and not selected:
                raise ValueError(
                    "That NexusRoute update needs manual review before it can be applied."
                )
        else:
            selected = [item for item in pending if item.get("applyable")]
            not_ready = []

        applied_now: list[dict[str, Any]] = []
        applied_keys: set[tuple[str, Any]] = set()
        skipped_now: list[dict[str, Any]] = [
            {"id": item.get("id"), "kind": item.get("kind"), "summary": item.get("summary")}
            for item in not_ready
        ]
        for item in selected:
            provider_id = str(item.get("id"))
            kind = item.get("kind")
            candidate = copy.deepcopy(item.get("candidate") or {})

            def skip(reason: str) -> None:
                skipped_now.append(
                    {
                        "id": provider_id,
                        "kind": kind,
                        "summary": item.get("summary") or "",
                        "reason": reason,
                    }
                )

            if kind == "new_provider":
                problems = _candidate_problems(candidate)
                if problems:
                    skip(", ".join(problems))
                    continue
                keyless = bool(candidate.get("keyless"))
                key_url = None if keyless else candidate.get("key_url")
                models = [str(x).strip() for x in candidate.get("models") or [] if str(x).strip()]
                entry = {
                    "id": provider_id,
                    "omni_id": candidate.get("omni_id") or provider_id,
                    "name": str(candidate.get("name") or provider_id),
                    "tier": str(candidate.get("tier") or ("keyless" if keyless else "paid")),
                    "keyless": keyless,
                    "key_url": key_url,
                    "base_url": str(candidate.get("base_url") or ""),
                    "models": models,
                    "fast_model": str(candidate.get("fast_model") or models[0]),
                    "smart_model": str(candidate.get("smart_model") or models[0]),
                    "good_for": str(candidate.get("good_for") or ""),
                    "free_note": str(candidate.get("free_note") or ""),
                    "source": "omniroute-sync",
                }
                clean_limits = _clean_free_limits(candidate.get("free_limits"))
                if clean_limits:
                    entry["free_limits"] = clean_limits
                overlay[provider_id] = entry
            elif kind == "base_url_changed":
                base_url = str(candidate.get("base_url") or "").strip().rstrip("/")
                if not _valid_https_url(base_url):
                    skip("no valid https API base URL")
                    continue
                overlay.setdefault(provider_id, {})["base_url"] = base_url
            elif kind == "models_changed":
                models: list[str] = []
                for raw_model in candidate.get("models") or []:
                    model_name = str(raw_model or "").strip()
                    if model_name and model_name not in models:
                        models.append(model_name)
                if not models:
                    skip("empty model list")
                    continue
                fast = str(candidate.get("fast_model") or "").strip()
                smart = str(candidate.get("smart_model") or "").strip()
                if fast not in models:
                    fast = models[0]
                if smart not in models:
                    smart = fast
                changes = overlay.setdefault(provider_id, {})
                changes["models"] = models[:100]
                changes["fast_model"] = fast
                changes["smart_model"] = smart
            elif kind == "free_limits_changed":
                limits = _clean_free_limits(candidate.get("free_limits"))
                if not limits:
                    skip("no valid free-tier limits")
                    continue
                overlay.setdefault(provider_id, {})["free_limits"] = limits
            elif kind == "key_url_changed":
                key_url = candidate.get("key_url")
                if not _valid_https_url(key_url):
                    skip("no valid https key page")
                    continue
                overlay.setdefault(provider_id, {})["key_url"] = key_url
            elif kind == "free_tier_changed":
                tier = candidate.get("tier")
                if tier not in {"free", "paid"}:
                    skip("invalid free-tier change")
                    continue
                changes = overlay.setdefault(provider_id, {})
                changes["tier"] = tier
                if candidate.get("free_note"):
                    changes["free_note"] = candidate["free_note"]
            elif kind == "name_changed":
                name = str(candidate.get("name") or "").strip()
                if not name:
                    skip("empty provider name")
                    continue
                overlay.setdefault(provider_id, {})["name"] = name
            else:
                skip("unknown update kind")
                continue
            record = {
                "id": provider_id,
                "name": item.get("name") or provider_id,
                "kind": kind,
                "summary": item.get("summary") or "",
                "applied_at": applied_at,
            }
            applied_history.append(record)
            applied_now.append(record)
            applied_keys.add((provider_id, kind))

        if ids is not None and not applied_now:
            raise ValueError(
                "That NexusRoute update needs manual review before it can be applied."
            )

        catalog_problems = validate_catalog(_merge_catalog_overlay(overlay))
        if catalog_problems:
            raise ValueError(
                "That update would leave the catalog invalid: "
                + "; ".join(catalog_problems[:3])
            )

        remaining = [
            item
            for item in pending
            if (str(item.get("id")), item.get("kind")) not in applied_keys
        ]
        state["pending"] = remaining
        state["overlay"] = overlay
        state["applied"] = applied_history[-100:]
        _write_sync_state(catalog_file, state)
        return {
            **public_sync_state(state),
            "applied_now": applied_now,
            "skipped": skipped_now,
        }
