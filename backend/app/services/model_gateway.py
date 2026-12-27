"""Provider-agnostic model access.

Any OpenAI-compatible chat-completions endpoint works: only a base URL, an API
key and a model name are needed. Until a key is configured, Nexus answers in a
clearly labelled mock mode instead of pretending a model replied.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal

import httpx

from app.personality import (
    CORE_RULES,
    DEFAULT_PERSONALITY,
    IDENTITY_PURPOSE,
    few_shot_messages,
)
from app.services import gemini_native, routing_brain, token_compressor

if TYPE_CHECKING:
    from app.services.nexus_router import NexusRouter
    from app.services.web_tools import WebToolbox

logger = logging.getLogger(__name__)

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


def _gateway_provider(base_url: str) -> str:
    host = (base_url or "").lower()
    if "groq.com" in host:
        return "groq"
    if "openai.com" in host:
        return "openai"
    if "generativelanguage.googleapis.com" in host:
        return "gemini"
    return ""


def _gateway_token_limit_field(model: str, base_url: str = "") -> str:
    """Use the same reply-token field mapping as NexusRoute."""
    from app.services.nexus_router import token_limit_field

    return token_limit_field(_gateway_provider(base_url), model)


@dataclass(frozen=True)
class ModelReply:
    text: str
    source: ChatSource
    routing: dict[str, Any] | None = None
    usage: list[dict[str, Any]] = field(default_factory=list)
    compression: dict[str, Any] | None = None
    finish_reason: str | None = None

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
        entry = {
            "id": str(item.get("id") or f"call_{index}"),
            "type": "function",
            "function": {"name": name, "arguments": arguments_text},
        }
        signature = item.get("thoughtSignature") or item.get("thought_signature")
        if isinstance(signature, str) and signature:
            entry["thoughtSignature"] = signature
        normalized.append(entry)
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

    @staticmethod
    def _usage_counts(
        raw_usage: Any,
        *,
        total_hint: Any = None,
        messages: Sequence[Mapping[str, Any]] | None = None,
        reply_text: str = "",
    ) -> dict[str, int]:
        usage = raw_usage if isinstance(raw_usage, Mapping) else {}

        def number(value: Any) -> int | None:
            try:
                result = int(value)
            except (TypeError, ValueError):
                return None
            return result if result >= 0 else None

        prompt = number(usage.get("prompt_tokens"))
        if prompt is None:
            prompt = number(usage.get("input_tokens"))
        completion = number(usage.get("completion_tokens"))
        if completion is None:
            completion = number(usage.get("output_tokens"))
        total = number(usage.get("total_tokens"))
        if total is None:
            total = number(total_hint)
        prompt_est = token_compressor.estimate_messages_tokens(messages or [])
        completion_est = token_compressor.estimate_text_tokens(reply_text)
        if prompt is None and completion is None:
            if total is not None and total > 0:
                prompt = min(prompt_est, total)
                completion = max(0, total - prompt)
            else:
                prompt, completion = prompt_est, completion_est
                total = prompt + completion
        else:
            prompt = prompt_est if prompt is None else prompt
            completion = completion_est if completion is None else completion
            if not total:
                total = prompt + completion
        return {
            "tokens_in": int(prompt or 0),
            "tokens_out": int(completion or 0),
            "total_tokens": int(total or 0),
        }

    @classmethod
    def _usage_event_from_result(
        cls,
        result: Mapping[str, Any],
        *,
        messages: Sequence[Mapping[str, Any]] | None,
        reply_text: str,
        fallback_model: str | None = None,
    ) -> dict[str, Any]:
        counts = cls._usage_counts(
            result.get("usage") if isinstance(result, Mapping) else None,
            total_hint=result.get("tokens") if isinstance(result, Mapping) else None,
            messages=messages,
            reply_text=reply_text,
        )
        tokens_in = result.get("tokens_in") if isinstance(result, Mapping) else None
        tokens_out = result.get("tokens_out") if isinstance(result, Mapping) else None
        try:
            if tokens_in is not None:
                counts["tokens_in"] = max(0, int(tokens_in))
            if tokens_out is not None:
                counts["tokens_out"] = max(0, int(tokens_out))
        except (TypeError, ValueError):
            pass
        provider = str(result.get("provider") or "router")
        return {
            "provider": provider,
            "provider_name": str(result.get("provider_name") or provider),
            "model": str(result.get("model") or fallback_model or "") or None,
            "requests": 1,
            "tokens_in": counts["tokens_in"],
            "tokens_out": counts["tokens_out"],
        }

    @staticmethod
    def _fallback_compression(stats: Mapping[str, Any] | None) -> dict[str, Any] | None:
        return token_compressor.fallback_stats(stats)

    def _pool_reply(
        self,
        messages: Sequence[Mapping[str, Any]],
        *,
        image: str | None,
        max_tokens: int | None,
        requested_model: str | None = None,
        work_level: str | None = None,
    ) -> dict[str, Any]:
        """Call the pool with an optional reply budget, tolerating old fakes."""
        router = self.key_router
        if router is None:
            raise ProviderError("No model provider is configured.")
        extra: dict[str, Any] = {}
        if max_tokens:
            extra["max_tokens"] = int(max_tokens)
        if requested_model:
            extra["requested_model"] = requested_model
        if work_level:
            extra["work_level"] = str(work_level)
        variants: list[dict[str, Any]] = [dict(extra)]
        if "requested_model" in extra:
            variants.append({k: v for k, v in extra.items() if k != "requested_model"})
        if extra:
            variants.append({})
        last_error: TypeError | None = None
        for kwargs in variants:
            try:
                if image:
                    return router.vision_chat(messages, **kwargs)
                return router.chat(messages, compress=False, **kwargs)
            except TypeError as exc:
                message = str(exc)
                if "unexpected keyword" not in message:
                    raise
                last_error = exc
                continue
        if last_error is not None:
            raise last_error
        raise ProviderError("No model provider is configured.")

    def reply(
        self,
        history: Sequence[Mapping[str, str]],
        *,
        context: str | None = None,
        image: str | None = None,
        skip_examples: bool = False,
        compress_enabled: bool = True,
        max_tokens: int | None = None,
        requested_model: str | None = None,
        work_level: str | None = None,
    ) -> ModelReply:
        conversation = [
            {"role": item["role"], "content": item["content"]}
            for item in history
            if item.get("role") in {"user", "assistant"} and item.get("content")
        ]
        if not conversation:
            raise ProviderError("There is nothing to send to the model yet.")

        decision = routing_brain.classify_task(conversation, has_image=bool(image))
        has_pool = self.key_router is not None and self.key_router.has_keys()
        compression: dict[str, Any] | None = None
        working = conversation
        # A mock reply never calls a provider, so it must not report or store
        # token savings that no model request produced.
        if self.compress and compress_enabled and (has_pool or self.configured):
            level = token_compressor.pick_compression_level(
                conversation, task=str(decision.get("task") or "")
            )
            working, compression = token_compressor.compress_conversation(
                conversation,
                task=str(decision.get("task") or ""),
                level=level,
            )
        changed = working != conversation
        messages = self._compose(
            working, context=context, image=image, skip_examples=skip_examples
        )

        pool_error: str | None = None
        if has_pool:
            from app.services.nexus_router import RouterCooldownError, RouterError

            try:
                try:
                    result = self._pool_reply(
                        messages,
                        image=image,
                        max_tokens=max_tokens,
                        requested_model=requested_model,
                        work_level=work_level,
                    )
                except RouterError as exc:
                    if isinstance(exc, RouterCooldownError) or not changed:
                        raise
                    # Fail open: if the shortened request fails, send the
                    # original conversation (with the image) once.
                    original_messages = self._compose(
                        conversation,
                        context=context,
                        image=image,
                        skip_examples=skip_examples,
                    )
                    messages = original_messages
                    compression = self._fallback_compression(compression)
                    result = self._pool_reply(
                        original_messages,
                        image=image,
                        max_tokens=max_tokens,
                        requested_model=requested_model,
                        work_level=work_level,
                    )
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
                finish_reason = result.get("finish_reason")
                if not isinstance(finish_reason, str) or not finish_reason:
                    finish_reason = None
                if not text:
                    if finish_reason == "length":
                        raise ProviderError(
                            "The model provider stopped at its output limit before returning a reply."
                        )
                    raise ProviderError("The model provider returned an empty reply.")
                event = self._usage_event_from_result(
                    result,
                    messages=messages,
                    reply_text=text,
                    fallback_model=self.model or None,
                )
                return ModelReply(
                    text=text,
                    source=MODEL_SOURCE,
                    routing=self._routing_from_result(decision, result, model=self.model or None),
                    usage=[event],
                    compression=compression,
                    finish_reason=finish_reason,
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

        from app.services.nexus_router import clamp_reply_budget, lowered_reply_budget

        provider = _gateway_provider(self.base_url)
        model = (requested_model or "").strip() or self.model
        budget = clamp_reply_budget(provider, model, max_tokens)
        token_field = _gateway_token_limit_field(model, self.base_url)
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": 0.4,
        }
        if budget:
            payload[token_field] = int(budget)
        original_payload: dict[str, Any] | None = None
        if changed:
            original_payload = {
                **payload,
                "messages": self._compose(
                    conversation,
                    context=context,
                    image=image,
                    skip_examples=skip_examples,
                ),
            }
        retried_original = False

        def post_gateway(body: dict[str, Any]) -> Any:
            return self._post_chat(body)

        try:
            try:
                response = post_gateway(payload)
            except (httpx.TimeoutException, httpx.HTTPError):
                if original_payload is None:
                    raise
                # Fail open: a failed shortened request is retried with the
                # original conversation instead of failing the chat.
                response = post_gateway(original_payload)
                messages = original_payload["messages"]
                compression = self._fallback_compression(compression)
                retried_original = True
            if (
                response.status_code >= 400
                and original_payload is not None
                and not retried_original
            ):
                retry_response = post_gateway(original_payload)
                if retry_response.status_code < 400:
                    response = retry_response
                    messages = original_payload["messages"]
                    compression = self._fallback_compression(compression)
                else:
                    response = retry_response
            if response.status_code in (400, 413, 422) and budget:
                lowered = lowered_reply_budget(
                    response.status_code,
                    self._error_detail(response),
                    budget,
                    messages,
                )
                if lowered is not None:
                    logger.warning(
                        "Model provider rejected reply token budget %s (status=%s); "
                        "retrying with %s.",
                        budget,
                        response.status_code,
                        lowered,
                    )
                    payload["messages"] = messages
                    payload[token_field] = lowered
                    response = post_gateway(payload)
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
                    "If you are using NexusRoute, check that it is running and that "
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

        finish_reason: str | None = None
        try:
            data = response.json()
            choice = data["choices"][0]
            raw_finish = choice.get("finish_reason")
            finish_reason = (
                raw_finish.strip()
                if isinstance(raw_finish, str) and raw_finish.strip()
                else None
            )
            text = choice["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise ProviderError(
                self._pool_hint(
                    "The model provider returned an unexpected response shape.",
                    pool_error,
                )
            ) from exc

        if not isinstance(text, str) or not text.strip():
            if finish_reason == "length":
                logger.warning(
                    "Model gateway reply was empty at the output limit "
                    "(finish_reason=length, reply_len=0, max_tokens=%s).",
                    budget,
                )
                raise ProviderError(
                    self._pool_hint(
                        "The model provider stopped at its output limit before returning a reply.",
                        pool_error,
                    )
                )
            raise ProviderError(
                self._pool_hint("The model provider returned an empty reply.", pool_error)
            )

        stripped = text.strip()
        counts = self._usage_counts(
            data.get("usage") if isinstance(data, dict) else None,
            messages=messages,
            reply_text=stripped,
        )
        return ModelReply(
            text=stripped,
            source=MODEL_SOURCE,
            routing=self._routing_for_local(
                decision,
                strategy="gateway",
                provider="gateway",
                provider_name="Model gateway",
                model=model,
            ),
            usage=[
                {
                    "provider": "gateway",
                    "provider_name": "Model gateway",
                    "model": model,
                    "requests": 1,
                    "tokens_in": counts["tokens_in"],
                    "tokens_out": counts["tokens_out"],
                }
            ],
            compression=compression,
            finish_reason=finish_reason,
        )

    def reply_with_tools(
        self,
        history: Sequence[Mapping[str, Any]],
        *,
        toolbox: "WebToolbox | None" = None,
        context: str | None = None,
        image: str | None = None,
        skip_examples: bool = False,
        work_level: str | None = None,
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
                history,
                context=context,
                image=image,
                skip_examples=skip_examples,
                work_level=work_level,
            )
        has_pool = self.key_router is not None and self.key_router.has_keys()
        if not has_pool and not self.configured:
            return self.reply(
                history,
                context=context,
                image=image,
                skip_examples=skip_examples,
                work_level=work_level,
            )

        decision = routing_brain.classify_task(conversation, tools=True)
        initial_conversation: list[dict[str, Any]] = list(conversation)
        compression: dict[str, Any] | None = None
        if self.compress:
            level = token_compressor.pick_compression_level(
                conversation,
                task=str(decision.get("task") or ""),
                has_tools=True,
            )
            initial_conversation, compression = token_compressor.compress_conversation(
                conversation,
                task=str(decision.get("task") or ""),
                level=level,
            )
        messages = self._compose(
            initial_conversation,
            context=context,
            skip_examples=skip_examples,
            tool_policy=tool_policy(
                toolbox.max_calls,
                toolbox.max_context_chars,
                getattr(toolbox, "knowledge_context_chars", 10000),
                (
                    getattr(toolbox, "owner_context_chars", 0)
                    if getattr(toolbox, "owner_tools", None) is not None
                    else 0
                ),
            ),
        )
        max_turns = toolbox.max_calls + 2
        final_text = ""
        final_pool_error: str | None = None
        usage_events: list[dict[str, Any]] = []

        def plain_fallback() -> "ModelReply":
            # Fail open to the original history: the shortened prompt may be
            # what the provider refused, so the plain retry does not compress.
            plain = self.reply(
                history,
                context=context,
                image=image,
                skip_examples=skip_examples,
                compress_enabled=False,
                work_level=work_level,
            )
            if plain.source != MODEL_SOURCE:
                return plain
            text = _with_tool_failure_notice(plain.text, toolbox)
            text = ensure_citations(text, toolbox.sources)
            fallback_stats = (
                self._fallback_compression(compression)
                if compression is not None
                else plain.compression
            )
            return ModelReply(
                text=text,
                source=plain.source,
                routing=plain.routing,
                usage=[*usage_events, *plain.usage],
                compression=fallback_stats,
            )

        last_routing: dict[str, Any] | None = None
        for turn in range(max_turns):
            if self.compress and turn > 0:
                # Shorten tool turns as well: repeated tool output is replaced
                # by one short placeholder, with system and last user text
                # untouched.
                level = token_compressor.pick_compression_level(
                    messages,
                    task=str(decision.get("task") or ""),
                    has_tools=True,
                )
                messages, _ = token_compressor.compress_conversation(
                    messages,
                    task=str(decision.get("task") or ""),
                    level=level,
                )
            remaining = toolbox.remaining_calls()
            tools = toolbox.schemas() if remaining > 0 else None
            try:
                text, tool_calls, pool_error, turn_routing, turn_usage = self._tool_turn(
                    messages, tools=tools, decision=decision, work_level=work_level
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
            if turn_usage:
                usage_events.append(turn_usage)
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
        return ModelReply(
            text=text,
            source=MODEL_SOURCE,
            routing=last_routing,
            usage=usage_events,
            compression=compression,
        )

    def _tool_turn(
        self,
        messages: Sequence[Mapping[str, Any]],
        *,
        tools: Sequence[Mapping[str, Any]] | None,
        decision: Mapping[str, Any] | None = None,
        work_level: str | None = None,
    ) -> tuple[
        str,
        list[dict[str, Any]],
        str | None,
        dict[str, Any] | None,
        dict[str, Any] | None,
    ]:
        """Run one model turn that may return text, tool calls, or both."""
        if decision is None:
            decision = routing_brain.classify_task(messages, tools=bool(tools))
        pool_error: str | None = None
        if self.key_router is not None and self.key_router.has_keys():
            from app.services.nexus_router import RouterCooldownError, RouterError

            try:
                router_kwargs: dict[str, Any] = {"compress": False}
                if work_level:
                    router_kwargs["work_level"] = work_level
                if tools:
                    try:
                        result = self.key_router.chat(
                            messages, tools=tools, **router_kwargs
                        )
                    except TypeError:
                        router_kwargs.pop("work_level", None)
                        try:
                            result = self.key_router.chat(
                                messages, tools=tools, **router_kwargs
                            )
                        except TypeError:
                            # Test doubles and older routers may not accept tools.
                            result = self.key_router.chat(
                                messages, compress=False, work_level=work_level
                            ) if work_level else self.key_router.chat(
                                messages, compress=False
                            )
                else:
                    try:
                        result = self.key_router.chat(messages, **router_kwargs)
                    except TypeError:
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
                    usage_event = self._usage_event_from_result(
                        result,
                        messages=messages,
                        reply_text=text,
                        fallback_model=self.model or None,
                    )
                    return text, calls, None, routing, usage_event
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
            response = self._post_chat(payload)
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
                    "If you are using NexusRoute, check that it is running and that "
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
        counts = self._usage_counts(
            data.get("usage") if isinstance(data, dict) else None,
            messages=messages,
            reply_text=text,
        )
        usage_event = {
            "provider": "gateway",
            "provider_name": "Model gateway",
            "model": self.model,
            "requests": 1,
            "tokens_in": counts["tokens_in"],
            "tokens_out": counts["tokens_out"],
        }
        return text, calls, pool_error, routing, usage_event

    def _post_chat(self, body: Mapping[str, Any]) -> Any:
        """Post one chat completion, using native Gemini for AQ. keys."""
        model = str(body.get("model") or self.model or "")
        tools = body.get("tools") if isinstance(body.get("tools"), list) else None
        if gemini_native.should_use_native_gemini("", self.base_url, self.api_key):
            messages = body.get("messages")
            raw_temperature = body.get("temperature")
            temperature = (
                float(raw_temperature)
                if isinstance(raw_temperature, (int, float))
                else 0.4
            )
            raw_limit = body.get("max_completion_tokens", body.get("max_tokens"))
            try:
                limit = int(raw_limit) if raw_limit is not None else None
            except (TypeError, ValueError):
                limit = None
            return gemini_native.post_chat(
                self.base_url,
                self.api_key,
                model,
                messages if isinstance(messages, Sequence) else [],
                tools=tools,
                temperature=temperature,
                tool_choice=body.get("tool_choice") or "auto",
                max_tokens=limit,
                timeout=self.timeout_seconds,
            )
        return httpx.post(
            f"{self.base_url}/chat/completions",
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            json=dict(body),
            timeout=self.timeout_seconds,
        )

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
        # A custom personality replaces the voice and examples, never the
        # shared identity or honest built/not-built list.
        if IDENTITY_PURPOSE not in self.system_prompt:
            messages.append({"role": "system", "content": IDENTITY_PURPOSE})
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
