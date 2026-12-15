"""Provider-agnostic model access.

Any OpenAI-compatible chat-completions endpoint works: only a base URL, an API
key and a model name are needed. Until a key is configured, Nexus answers in a
clearly labelled mock mode instead of pretending a model replied.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

import httpx

from app.personality import CORE_RULES, DEFAULT_PERSONALITY, few_shot_messages

if TYPE_CHECKING:
    from app.services.nexus_router import NexusRouter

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


class ProviderBusyError(ProviderError):
    """The free tier needs a short wait before it can answer again."""

    def __init__(self, message: str, retry_after: int) -> None:
        super().__init__(message)
        self.retry_after = max(1, int(retry_after))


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
        system_prompt: str = DEFAULT_PERSONALITY,
        key_router: "NexusRouter | None" = None,
        compress: bool = True,
    ) -> None:
        self.base_url = (base_url or "").rstrip("/")
        self.api_key = api_key or ""
        self.model = model or ""
        self.timeout_seconds = max(1.0, min(float(timeout_seconds), 120.0))
        self.system_prompt = system_prompt
        # When the pool has keys, it answers before the single .env gateway.
        self.key_router = key_router
        # NexusRoute slims prompts before they spend free-tier tokens.
        self.compress = compress

    @property
    def configured(self) -> bool:
        return bool(self.base_url and self.model) and not is_placeholder_key(self.api_key)

    def reply(
        self,
        history: Sequence[Mapping[str, str]],
        *,
        context: str | None = None,
        image: str | None = None,
        skip_examples: bool = False,
    ) -> ModelReply:
        conversation = [
            {"role": item["role"], "content": item["content"]}
            for item in history
            if item.get("role") in {"user", "assistant"} and item.get("content")
        ]
        if not conversation:
            raise ProviderError("There is nothing to send to the model yet.")

        messages = self._compose(
            conversation, context=context, image=image, skip_examples=skip_examples
        )

        pool_error: str | None = None
        if self.key_router is not None and self.key_router.has_keys():
            from app.services.nexus_router import (
                RouterCooldownError,
                RouterError,
                compress_messages,
            )

            try:
                if image:
                    result = self.key_router.vision_chat(messages)
                else:
                    # The router may slim a conversation, but never the
                    # personality or its examples. Compress only the live
                    # history, then ask the router not to touch the rest.
                    pool_messages = messages
                    if self.compress:
                        compressed, _ = compress_messages(conversation)
                        pool_messages = self._compose(
                            compressed,
                            context=context,
                            skip_examples=skip_examples,
                        )
                    result = self.key_router.chat(pool_messages, compress=False)
            except RouterCooldownError as exc:
                # The keyless free tier sets its own retry time. Do not fall
                # through to the gateway and show a raw provider error.
                raise ProviderBusyError(str(exc), exc.retry_after) from exc
            except RouterError as exc:
                # A cooling pool must not black out chat while a configured
                # gateway can still answer. Without one, the error is honest.
                if not self.configured:
                    raise ProviderError(str(exc)) from exc
                pool_error = str(exc)
            else:
                text = result["reply"].strip()
                if not text:
                    raise ProviderError("The model provider returned an empty reply.")
                return ModelReply(text=text, source=MODEL_SOURCE)

        if not self.configured:
            return ModelReply(text=self._mock_text(conversation, image=image), source=MOCK_SOURCE)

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
                self._pool_hint(
                    "The model provider did not respond in time. Check the configured "
                    "endpoint and try again.",
                    pool_error,
                )
            ) from exc
        except httpx.HTTPError as exc:
            raise ProviderError(
                self._pool_hint(
                    f"Could not reach the model gateway at {self.base_url}. "
                    "If you are using OmniRoute, check that it is running and that "
                    "NEXUSCORE_LLM_BASE_URL matches its address.",
                    pool_error,
                )
            ) from exc

        if response.status_code >= 400:
            raise ProviderError(
                self._pool_hint(
                    f"The model provider rejected the request ({response.status_code}). "
                    f"{self._error_detail(response)}".strip(),
                    pool_error,
                )
            )

        try:
            data = response.json()
            text = data["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise ProviderError(
                self._pool_hint(
                    "The model provider returned an unexpected response shape.",
                    pool_error,
                )
            ) from exc

        if not isinstance(text, str) or not text.strip():
            raise ProviderError(
                self._pool_hint("The model provider returned an empty reply.", pool_error)
            )

        return ModelReply(text=text.strip(), source=MODEL_SOURCE)

    @staticmethod
    def _pool_hint(message: str, pool_error: str | None) -> str:
        if not pool_error:
            return message
        return f"{message} The key pool could not answer: {pool_error}"

    def _compose(
        self,
        conversation: Sequence[Mapping[str, Any]],
        *,
        context: str | None = None,
        image: str | None = None,
        skip_examples: bool = False,
    ) -> list[dict[str, Any]]:
        """Build one request: voice, core rules, context, examples, history."""
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": self.system_prompt},
            {"role": "system", "content": CORE_RULES},
        ]
        if context:
            messages.append({"role": "system", "content": context})
        # A custom voice replaces the default persona and its examples. The
        # core rules stay so honesty, privacy and memory markers still apply.
        # A task such as email drafting may skip chat examples so its own rules
        # stay the final instruction before the request.
        if not skip_examples and self.system_prompt.strip() == DEFAULT_PERSONALITY:
            messages.extend(few_shot_messages())
        messages.extend(dict(message) for message in conversation)
        if image:
            messages = self._with_image(messages, image)
        return messages

    @staticmethod
    def _with_image(
        messages: Sequence[Mapping[str, Any]], image: str
    ) -> list[dict[str, Any]]:
        """Turn the last user message into text plus an image block."""
        prepared = [dict(message) for message in messages]
        for message in reversed(prepared):
            if message.get("role") != "user":
                continue
            text = message.get("content", "")
            message["content"] = [
                {"type": "text", "text": text if isinstance(text, str) else ""},
                {"type": "image_url", "image_url": {"url": image}},
            ]
            break
        return prepared

    def _mock_text(
        self, conversation: Sequence[Mapping[str, str]], *, image: str | None = None
    ) -> str:
        latest = conversation[-1]["content"].strip()
        if len(latest) > 240:
            latest = latest[:239].rstrip() + "…"
        note = (
            " An image came with this message, but no vision model is connected, so "
            "the image was not read."
            if image
            else ""
        )
        return (
            "Nexus is running, but no model provider is connected yet — this is a "
            "placeholder reply, not model output. Your message reached the backend and "
            f"was saved: “{latest}”. Set NEXUSCORE_LLM_API_KEY to switch to a real model."
            f"{note}"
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
