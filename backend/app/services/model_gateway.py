"""Provider-agnostic model access.

Any OpenAI-compatible chat-completions endpoint works: only a base URL, an API
key and a model name are needed. Until a key is configured, Nexus answers in a
clearly labelled mock mode instead of pretending a model replied.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

import httpx

SYSTEM_PROMPT = (
    "You are Nexus, the coordinating intelligence of NexusCore. "
    "Be concise, direct and useful. Separate what you know from what you assume, "
    "and never claim an action was taken unless the system reports it. "
    "If you do not know something, say so plainly.\n\n"
    "When the user states a durable fact about themselves, their business or their "
    "preferences that will still matter later, append a memory marker at the very "
    "end of your reply in exactly this form: [[remember: short factual statement]]. "
    "Use at most two markers, never store a guess, and never mention the marker itself."
)

ChatSource = Literal["mock", "model"]
MOCK_SOURCE: ChatSource = "mock"
MODEL_SOURCE: ChatSource = "model"

# Values that mean "no real key has been supplied yet".
PLACEHOLDER_KEYS = {
    "",
    "replace-me",
    "placeholder",
    "your-api-key",
    "your-api-key-here",
    "sk-placeholder",
    "changeme",
}


class ProviderError(RuntimeError):
    """Raised when a configured model provider cannot produce a reply."""


@dataclass(frozen=True)
class ModelReply:
    text: str
    source: ChatSource

    @property
    def is_mock(self) -> bool:
        return self.source == MOCK_SOURCE


def is_placeholder_key(api_key: str | None) -> bool:
    return (api_key or "").strip().lower() in PLACEHOLDER_KEYS


class ModelGateway:
    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        timeout_seconds: float = 30.0,
        system_prompt: str = SYSTEM_PROMPT,
    ) -> None:
        self.base_url = (base_url or "").rstrip("/")
        self.api_key = api_key or ""
        self.model = model or ""
        self.timeout_seconds = max(1.0, min(float(timeout_seconds), 120.0))
        self.system_prompt = system_prompt

    @property
    def configured(self) -> bool:
        return bool(self.base_url and self.model) and not is_placeholder_key(self.api_key)

    def reply(
        self,
        history: Sequence[Mapping[str, str]],
        *,
        context: str | None = None,
    ) -> ModelReply:
        conversation = [
            {"role": item["role"], "content": item["content"]}
            for item in history
            if item.get("role") in {"user", "assistant"} and item.get("content")
        ]
        if not conversation:
            raise ProviderError("There is nothing to send to the model yet.")

        if not self.configured:
            return ModelReply(text=self._mock_text(conversation), source=MOCK_SOURCE)

        messages = [{"role": "system", "content": self.system_prompt}]
        if context:
            messages.append({"role": "system", "content": context})
        messages.extend(conversation)

        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": 0.4,
        }
        try:
            response = httpx.post(
                f"{self.base_url}/chat/completions",
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                },
                json=payload,
                timeout=self.timeout_seconds,
            )
        except httpx.TimeoutException as exc:
            raise ProviderError(
                "The model provider did not respond in time. Check the configured "
                "endpoint and try again."
            ) from exc
        except httpx.HTTPError as exc:
            raise ProviderError(
                f"Could not reach the model gateway at {self.base_url}. "
                "If you are using OmniRoute, check that it is running and that "
                "NEXUSCORE_LLM_BASE_URL matches its address."
            ) from exc

        if response.status_code >= 400:
            raise ProviderError(
                f"The model provider rejected the request ({response.status_code}). "
                f"{self._error_detail(response)}".strip()
            )

        try:
            data = response.json()
            text = data["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise ProviderError(
                "The model provider returned an unexpected response shape."
            ) from exc

        if not isinstance(text, str) or not text.strip():
            raise ProviderError("The model provider returned an empty reply.")

        return ModelReply(text=text.strip(), source=MODEL_SOURCE)

    def _mock_text(self, conversation: Sequence[Mapping[str, str]]) -> str:
        latest = conversation[-1]["content"].strip()
        if len(latest) > 240:
            latest = latest[:239].rstrip() + "…"
        return (
            "Nexus is running, but no model provider is connected yet — this is a "
            "placeholder reply, not model output. Your message reached the backend and "
            f"was saved: “{latest}”. Set NEXUSCORE_LLM_API_KEY to switch to a real model."
        )

    @staticmethod
    def _error_detail(response: httpx.Response) -> str:
        try:
            body = response.json()
        except ValueError:
            return ""
        detail = body.get("error") if isinstance(body, dict) else None
        if isinstance(detail, dict):
            return str(detail.get("message", ""))
        if isinstance(detail, str):
            return detail
        return ""
