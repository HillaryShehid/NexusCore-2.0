"""Provider-agnostic model access.

Any OpenAI-compatible chat-completions endpoint works: only a base URL, an API
key and a model name are needed. Until a key is configured, Nexus answers in a
clearly labelled mock mode instead of pretending a model replied.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

import httpx

from app.personality import CORE_RULES, DEFAULT_PERSONALITY, few_shot_messages
from app.services import routing_brain

if TYPE_CHECKING:
    from app.services.nexus_router import NexusRouter
    from app.services.web_tools import WebToolbox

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
    routing: dict[str, Any] | None = None

    @property
    def is_mock(self) -> bool:
        return self.source == MOCK_SOURCE


def is_placeholder_key(api_key: str | None) -> bool:
    return (api_key or "").strip().lower() in PLACEHOLDER_KEYS


def _with_tool_failure_notice(text: str, toolbox: Any) -> str:
    """Guarantee a plain failure sentence even if the model ignores guidance."""
    events = list(getattr(toolbox, "events", []) or [])
    failed_tools = {
        getattr(event, "tool", "")
        for event in events
        if not getattr(event, "ok", True)
        and getattr(event, "status", "") in {"error", "blocked"}
    }
    lower = text.lower()
    notices: list[str] = []
    if "web_search" in failed_tools and not any(
        phrase in lower
        for phrase in (
            "unavailable",
            "could not search",
            "couldn't search",
            "cannot search",
            "can't search",
            "search failed",
        )
    ):
        notices.append("Web search was unavailable for this reply.")
    if "read_url" in failed_tools and not any(
        phrase in lower
        for phrase in (
            "could not fetch",
            "couldn't fetch",
            "could not read",
            "couldn't read",
            "could not open",
            "couldn't open",
            "unable to fetch",
            "unable to read",
            "not be fetched",
        )
    ):
        notices.append("I could not fetch the page.")
    if not notices:
        return text
    return f"{text.rstrip()} {' '.join(notices)}".strip()


def _normalize_tool_calls(raw: Any) -> list[dict[str, Any]]:
    """Normalize OpenAI-style tool calls from any provider shape."""
    if not isinstance(raw, list):
        return []
    normalized: list[dict[str, Any]] = []
    for index, item in enumerate(raw[:16]):
        if not isinstance(item, dict):
            continue
        function = item.get("function") if isinstance(item.get("function"), dict) else {}
        name = str(function.get("name") or item.get("name") or "").strip()
        if not name:
            continue
        arguments = function.get("arguments", item.get("arguments", "{}"))
        if isinstance(arguments, dict):
            arguments_text = json.dumps(arguments)
        elif isinstance(arguments, str):
            arguments_text = arguments or "{}"
        else:
            arguments_text = "{}"
        normalized.append(
            {
                "id": str(item.get("id") or f"call_{index}"),
                "type": "function",
                "function": {"name": name, "arguments": arguments_text},
            }
        )
    return normalized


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
        clock_context: str | None = None,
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
        # Authoritative real clock note set by the chat/agent request.
        self.clock_context = clock_context

    def set_clock_context(self, clock_context: str | None) -> None:
        """Give every following model turn the real date, time and timezone."""
        self.clock_context = clock_context

    @property
    def configured(self) -> bool:
        return bool(self.base_url and self.model) and not is_placeholder_key(self.api_key)

    @staticmethod
    def _routing_for_local(
        decision: Mapping[str, Any],
        *,
        strategy: str,
        provider: str,
        provider_name: str,
        model: str | None,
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
            "strategy": strategy,
            "strategy_label": routing_brain.strategy_label(strategy),
            "provider": provider,
            "provider_name": provider_name,
            "model": model,
            "capability": "vision" if task == "vision" else "chat",
            "attempts": 1,
            "fallback_used": False,
        }

    def _routing_from_result(
        self,
        decision: Mapping[str, Any],
        result: Mapping[str, Any],
        *,
        provider: str = "router",
        provider_name: str = "Key pool",
        model: str | None = None,
    ) -> dict[str, Any]:
        raw = result.get("routing") if isinstance(result, Mapping) else None
        if isinstance(raw, Mapping) and raw.get("task"):
            return dict(raw)
        return self._routing_for_local(
            decision,
            strategy=str(result.get("mode") or "task"),
            provider=str(result.get("provider") or provider),
            provider_name=str(result.get("provider_name") or provider_name),
            model=str(result.get("model") or model or "") or None,
        )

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
        decision = routing_brain.classify_task(conversation, has_image=bool(image))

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
                return ModelReply(
                    text=text,
                    source=MODEL_SOURCE,
                    routing=self._routing_from_result(decision, result, model=self.model or None),
                )

        if not self.configured:
            return ModelReply(
                text=self._mock_text(conversation, image=image),
                source=MOCK_SOURCE,
                routing=self._routing_for_local(
                    decision,
                    strategy="mock",
                    provider="mock",
                    provider_name="Mock mode",
                    model=None,
                ),
            )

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

        return ModelReply(
            text=text.strip(),
            source=MODEL_SOURCE,
            routing=self._routing_for_local(
                decision,
                strategy="gateway",
                provider="gateway",
                provider_name="Model gateway",
                model=self.model,
            ),
        )

    def reply_with_tools(
        self,
        history: Sequence[Mapping[str, Any]],
        *,
        toolbox: "WebToolbox | None" = None,
        context: str | None = None,
        image: str | None = None,
        skip_examples: bool = False,
    ) -> "ModelReply":
        """Let the model call read-only web tools, then return a cited answer.

        Falls back to a plain reply when tools are unsupported, when a provider
        rejects a tool turn, or when no provider is configured at all.
        """
        from app.services.web_tools import ensure_citations, tool_policy

        conversation = [
            {"role": item["role"], "content": item["content"]}
            for item in history
            if item.get("role") in {"user", "assistant"} and item.get("content")
        ]
        if not conversation:
            raise ProviderError("There is nothing to send to the model yet.")
        if image is not None or toolbox is None:
            return self.reply(
                history, context=context, image=image, skip_examples=skip_examples
            )
        has_pool = self.key_router is not None and self.key_router.has_keys()
        if not has_pool and not self.configured:
            return self.reply(
                history, context=context, image=image, skip_examples=skip_examples
            )

        initial_conversation: list[dict[str, Any]] = list(conversation)
        if has_pool and self.compress:
            from app.services.nexus_router import compress_messages

            compressed, _ = compress_messages(conversation)
            initial_conversation = compressed
        messages = self._compose(
            initial_conversation,
            context=context,
            skip_examples=skip_examples,
            tool_policy=tool_policy(toolbox.max_calls, toolbox.max_context_chars),
        )
        max_turns = toolbox.max_calls + 2
        final_text = ""
        final_pool_error: str | None = None

        def plain_fallback() -> "ModelReply":
            plain = self.reply(
                history, context=context, image=image, skip_examples=skip_examples
            )
            if plain.source != MODEL_SOURCE:
                return plain
            text = _with_tool_failure_notice(plain.text, toolbox)
            text = ensure_citations(text, toolbox.sources)
            return ModelReply(text=text, source=plain.source, routing=plain.routing)

        decision = routing_brain.classify_task(conversation, tools=True)
        last_routing: dict[str, Any] | None = None
        for turn in range(max_turns):
            remaining = toolbox.remaining_calls()
            tools = toolbox.schemas() if remaining > 0 else None
            try:
                text, tool_calls, pool_error, turn_routing = self._tool_turn(
                    messages, tools=tools, decision=decision
                )
            except ProviderBusyError:
                raise
            except ProviderError as exc:
                # A provider may reject the tools field, or fail after tool
                # results. Retry once as a plain completion and fail open.
                try:
                    return plain_fallback()
                except ProviderBusyError:
                    raise
                except ProviderError:
                    raise exc from None
            if turn_routing:
                last_routing = turn_routing
            if not tool_calls:
                final_text = text
                final_pool_error = pool_error
                break

            messages.append(
                {
                    "role": "assistant",
                    "content": text or "",
                    "tool_calls": [dict(call) for call in tool_calls],
                }
            )
            for index, call in enumerate(tool_calls):
                function = call.get("function") or {}
                name = str(function.get("name") or "")
                arguments = function.get("arguments", "{}")
                result = toolbox.execute(name, arguments)
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.get("id") or f"call_{turn}_{index}",
                        "content": result.content,
                    }
                )
            if toolbox.remaining_calls() <= 0 and turn + 1 < max_turns:
                # One more pass without tools so the model summarizes what it
                # gathered. If it still calls tools, the executor refuses them.
                continue

        if not final_text:
            # The model kept requesting tools or returned no final text.
            try:
                return plain_fallback()
            except ProviderBusyError:
                raise
            except ProviderError as exc:
                raise ProviderError(
                    self._pool_hint(
                        "The model did not return a final answer after using tools.",
                        final_pool_error,
                    )
                ) from exc

        text = _with_tool_failure_notice(final_text, toolbox)
        text = ensure_citations(text, toolbox.sources)
        if last_routing is None:
            last_routing = self._routing_for_local(
                decision,
                strategy="task",
                provider="router",
                provider_name="Key pool",
                model=None,
            )
        return ModelReply(text=text, source=MODEL_SOURCE, routing=last_routing)

    def _tool_turn(
        self,
        messages: Sequence[Mapping[str, Any]],
        *,
        tools: Sequence[Mapping[str, Any]] | None,
        decision: Mapping[str, Any] | None = None,
    ) -> tuple[str, list[dict[str, Any]], str | None, dict[str, Any] | None]:
        """Run one model turn that may return text, tool calls, or both."""
        if decision is None:
            decision = routing_brain.classify_task(messages, tools=bool(tools))
        pool_error: str | None = None
        if self.key_router is not None and self.key_router.has_keys():
            from app.services.nexus_router import RouterCooldownError, RouterError

            try:
                if tools:
                    try:
                        result = self.key_router.chat(
                            messages, compress=False, tools=tools
                        )
                    except TypeError:
                        # Test doubles and older routers may not accept tools.
                        result = self.key_router.chat(messages, compress=False)
                else:
                    result = self.key_router.chat(messages, compress=False)
            except RouterCooldownError as exc:
                raise ProviderBusyError(str(exc), exc.retry_after) from exc
            except RouterError as exc:
                if not self.configured:
                    raise ProviderError(str(exc)) from exc
                pool_error = str(exc)
            else:
                text = str(result.get("reply") or "").strip()
                calls = _normalize_tool_calls(result.get("tool_calls"))
                if text or calls:
                    routing = self._routing_from_result(
                        decision, result, model=self.model or None
                    )
                    return text, calls, None, routing
                raise ProviderError(
                    "The model provider returned an empty reply."
                )

        if not self.configured:
            raise ProviderError(pool_error or "No model provider is configured.")

        payload: dict[str, Any] = {
            "model": self.model,
            "messages": list(messages),
            "temperature": 0.4,
        }
        if tools:
            payload["tools"] = list(tools)
            payload["tool_choice"] = "auto"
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
            message = data["choices"][0]["message"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise ProviderError(
                self._pool_hint(
                    "The model provider returned an unexpected response shape.",
                    pool_error,
                )
            ) from exc
        if not isinstance(message, dict):
            raise ProviderError(
                self._pool_hint(
                    "The model provider returned an unexpected response shape.",
                    pool_error,
                )
            )
        raw_content = message.get("content")
        if isinstance(raw_content, str):
            text = raw_content.strip()
        elif isinstance(raw_content, list):
            text = "".join(
                str(part.get("text", ""))
                for part in raw_content
                if isinstance(part, dict) and isinstance(part.get("text"), str)
            ).strip()
        else:
            text = ""
        calls = _normalize_tool_calls(message.get("tool_calls"))
        if not text and not calls:
            raise ProviderError(
                self._pool_hint("The model provider returned an empty reply.", pool_error)
            )
        routing = self._routing_for_local(
            decision,
            strategy="gateway",
            provider="gateway",
            provider_name="Model gateway",
            model=self.model,
        )
        return text, calls, pool_error, routing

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
        tool_policy: str | None = None,
    ) -> list[dict[str, Any]]:
        """Build one request: voice, rules, clock, context, examples, tools, history."""
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": self.system_prompt},
            {"role": "system", "content": CORE_RULES},
        ]
        if self.clock_context:
            messages.append({"role": "system", "content": self.clock_context})
        if context:
            messages.append({"role": "system", "content": context})
        # A custom voice replaces the default persona and its examples. The
        # core rules stay so honesty, privacy and memory markers still apply.
        # A task such as email drafting may skip chat examples so its own rules
        # stay the final instruction before the request.
        if not skip_examples and self.system_prompt.strip() == DEFAULT_PERSONALITY:
            messages.extend(few_shot_messages())
        if tool_policy:
            messages.append({"role": "system", "content": tool_policy})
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
