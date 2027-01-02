"""OpenAI-compatible /v1 endpoint for NexusRoute.

External apps point at ``<base>/v1`` with a NexusRoute key as a Bearer token.
Requests go through the account's normal router pool: task routing, custom
chains, fallback, key rotation, compression, provider quotas and request logs.
This module uses its own Bearer auth; the browser session cookie is ignored.
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from typing import Any, Iterator, Mapping

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.concurrency import run_in_threadpool

from app.core.config import settings
from app.services.api_key_store import KeyRateLimiter, RouterApiKeyStore
from app.services.nexus_router import (
    ModelNotFoundError,
    ModelUnavailableError,
    NexusRouter,
    RouterCooldownError,
    RouterError,
    pool_for_user_id,
)

logger = logging.getLogger("nexuscore.openai_compat")

router = APIRouter(prefix="/v1", tags=["openai-compatible"])

MAX_MESSAGES = 200
MAX_TOOL_COUNT = 64
ALLOWED_ROLES = {"system", "developer", "user", "assistant", "tool", "function"}


def openai_error_content(
    message: str,
    *,
    error_type: str,
    code: str | None = None,
    param: str | None = None,
) -> dict[str, Any]:
    return {
        "error": {
            "message": message,
            "type": error_type,
            "param": param,
            "code": code,
        }
    }


def openai_error_response(
    message: str,
    *,
    status_code: int,
    error_type: str,
    code: str | None = None,
    param: str | None = None,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content=openai_error_content(
            message, error_type=error_type, code=code, param=param
        ),
        headers=dict(headers or {}),
    )


def _key_store(request: Request) -> RouterApiKeyStore:
    store = getattr(request.app.state, "router_api_keys", None)
    if store is None:
        database_path = str(
            getattr(request.app.state, "database_path", settings.database_path)
        )
        store = RouterApiKeyStore(database_path)
        request.app.state.router_api_keys = store
    return store


def _rate_limiter(request: Request) -> KeyRateLimiter:
    limiter = getattr(request.app.state, "v1_rate_limiter", None)
    if limiter is None:
        limiter = KeyRateLimiter()
        request.app.state.v1_rate_limiter = limiter
    return limiter


def _extract_bearer(request: Request) -> str | None:
    header = (request.headers.get("authorization") or "").strip()
    if header.lower().startswith("bearer "):
        value = header[7:].strip()
        return value or None
    return None


def _authenticate(
    request: Request,
) -> tuple[dict[str, Any] | None, JSONResponse | None]:
    raw_key = _extract_bearer(request)
    if not raw_key:
        return None, openai_error_response(
            "Missing NexusRoute API key. Send an Authorization header with 'Bearer <key>'.",
            status_code=401,
            error_type="authentication_error",
            code="invalid_api_key",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        key = _key_store(request).authenticate(raw_key)
    except Exception as exc:  # noqa: BLE001 - database failure must not leak
        logger.error("NexusRoute key lookup failed: %s", exc)
        return None, openai_error_response(
            "The NexusRoute key store is not reachable right now.",
            status_code=500,
            error_type="server_error",
            code="api_error",
        )
    if key is None:
        return None, openai_error_response(
            "Incorrect or revoked NexusRoute API key.",
            status_code=401,
            error_type="authentication_error",
            code="invalid_api_key",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return key, None


def _check_rate_limit(
    request: Request, key: dict[str, Any]
) -> tuple[dict[str, str], JSONResponse | None]:
    limit = max(1, int(key.get("rate_limit_per_minute") or 60))
    try:
        allowed, remaining, reset = _rate_limiter(request).check(str(key["id"]), limit)
    except Exception as exc:  # noqa: BLE001 - limiter must not break the request
        logger.warning("NexusRoute rate limiter failed: %s", exc)
        allowed, remaining, reset = True, limit, 60
    headers = {
        "X-RateLimit-Limit": str(limit),
        "X-RateLimit-Remaining": str(max(0, remaining)),
        "X-RateLimit-Reset": str(max(1, reset)),
    }
    if allowed:
        return headers, None
    retry_after = max(1, reset)
    error_headers = {
        **headers,
        "Retry-After": str(retry_after),
    }
    return headers, openai_error_response(
        f"This NexusRoute key is over its limit of {limit} requests per minute. Retry in {retry_after} seconds.",
        status_code=429,
        error_type="rate_limit_error",
        code="rate_limit_exceeded",
        headers=error_headers,
    )


def _pool(request: Request, user_id: str) -> NexusRouter:
    return pool_for_user_id(request.app, user_id)


def _router_error_response(
    exc: Exception, *, headers: Mapping[str, str] | None = None
) -> JSONResponse:
    base_headers = dict(headers or {})
    if isinstance(exc, ModelNotFoundError):
        return openai_error_response(
            f"The model '{exc}' does not exist." if not str(exc) else str(exc),
            status_code=404,
            error_type="invalid_request_error",
            code="model_not_found",
            param="model",
            headers=base_headers,
        )
    if isinstance(exc, ModelUnavailableError):
        return openai_error_response(
            str(exc) or "No connected provider can serve that model.",
            status_code=503,
            error_type="server_error",
            code="model_not_available",
            param="model",
            headers=base_headers,
        )
    if isinstance(exc, RouterCooldownError):
        error_headers = {**base_headers, "Retry-After": str(max(1, int(exc.retry_after)))}
        return openai_error_response(
            str(exc) or "The keyless free tier is resting. Retry soon.",
            status_code=429,
            error_type="rate_limit_error",
            code="rate_limit_exceeded",
            headers=error_headers,
        )
    if isinstance(exc, RouterError):
        return openai_error_response(
            str(exc) or "No provider could complete the request.",
            status_code=502,
            error_type="server_error",
            code="upstream_error",
            headers=base_headers,
        )
    logger.exception("Unexpected /v1 error: %s", exc)
    return openai_error_response(
        "The router could not complete the request.",
        status_code=500,
        error_type="server_error",
        code="api_error",
        headers=base_headers,
    )


def _validate_body(
    raw: Any,
) -> tuple[dict[str, Any] | None, JSONResponse | None]:
    if not isinstance(raw, dict):
        return None, openai_error_response(
            "The request body must be a JSON object.",
            status_code=400,
            error_type="invalid_request_error",
            code="invalid_request",
        )
    model = raw.get("model")
    if not isinstance(model, str) or not model.strip():
        return None, openai_error_response(
            "You must provide a model. Use 'auto' or a model id from GET /v1/models.",
            status_code=400,
            error_type="invalid_request_error",
            code="invalid_request",
            param="model",
        )
    if len(model.strip()) > 200:
        return None, openai_error_response(
            "The model id is too long.",
            status_code=400,
            error_type="invalid_request_error",
            code="invalid_request",
            param="model",
        )
    messages = raw.get("messages")
    if not isinstance(messages, list) or not messages:
        return None, openai_error_response(
            "You must provide at least one message in 'messages'.",
            status_code=400,
            error_type="invalid_request_error",
            code="invalid_request",
            param="messages",
        )
    if len(messages) > MAX_MESSAGES:
        return None, openai_error_response(
            f"Please send {MAX_MESSAGES} messages or fewer.",
            status_code=400,
            error_type="invalid_request_error",
            code="invalid_request",
            param="messages",
        )
    cleaned_messages: list[dict[str, Any]] = []
    for index, message in enumerate(messages):
        if not isinstance(message, dict):
            return None, openai_error_response(
                f"Message {index} must be an object.",
                status_code=400,
                error_type="invalid_request_error",
                code="invalid_request",
                param="messages",
            )
        role = message.get("role")
        if not isinstance(role, str) or role not in ALLOWED_ROLES:
            return None, openai_error_response(
                f"Message {index} has an invalid role. Use system, user, assistant, tool, or developer.",
                status_code=400,
                error_type="invalid_request_error",
                code="invalid_request",
                param="messages",
            )
        content = message.get("content")
        if content is not None and not isinstance(content, (str, list)):
            return None, openai_error_response(
                f"Message {index} content must be a string or a list of content parts.",
                status_code=400,
                error_type="invalid_request_error",
                code="invalid_request",
                param="messages",
            )
        if isinstance(content, list):
            for part_index, part in enumerate(content):
                if not isinstance(part, dict):
                    return None, openai_error_response(
                        f"Message {index} content part {part_index} must be an object.",
                        status_code=400,
                        error_type="invalid_request_error",
                        code="invalid_request",
                        param="messages",
                    )
        cleaned_messages.append(dict(message))
    stream = raw.get("stream", False)
    if not isinstance(stream, bool):
        return None, openai_error_response(
            "'stream' must be true or false.",
            status_code=400,
            error_type="invalid_request_error",
            code="invalid_request",
            param="stream",
        )
    n = raw.get("n", 1)
    if n is not None and n != 1:
        return None, openai_error_response(
            "Only n=1 is supported by this endpoint.",
            status_code=400,
            error_type="invalid_request_error",
            code="invalid_request",
            param="n",
        )
    tools_raw = raw.get("tools")
    tools: list[dict[str, Any]] | None = None
    if tools_raw is not None:
        if not isinstance(tools_raw, list):
            return None, openai_error_response(
                "'tools' must be a list.",
                status_code=400,
                error_type="invalid_request_error",
                code="invalid_request",
                param="tools",
            )
        if len(tools_raw) > MAX_TOOL_COUNT:
            return None, openai_error_response(
                f"Please send {MAX_TOOL_COUNT} tools or fewer.",
                status_code=400,
                error_type="invalid_request_error",
                code="invalid_request",
                param="tools",
            )
        tools = []
        for index, tool in enumerate(tools_raw):
            if not isinstance(tool, dict) or not isinstance(tool.get("function"), dict):
                return None, openai_error_response(
                    f"Tool {index} must be an object with a 'function' object.",
                    status_code=400,
                    error_type="invalid_request_error",
                    code="invalid_request",
                    param="tools",
                )
            tools.append(dict(tool))
        if not tools:
            tools = None
    stream_options = raw.get("stream_options")
    include_usage = bool(
        isinstance(stream_options, dict) and stream_options.get("include_usage")
    )
    return {
        "messages": cleaned_messages,
        "model": model.strip(),
        "stream": stream,
        "tools": tools,
        "include_usage": include_usage,
    }, None


def _usage_payload(result: Mapping[str, Any] | None, meta: Mapping[str, Any]) -> dict[str, int]:
    result = result or {}
    usage = result.get("usage") if isinstance(result.get("usage"), dict) else {}
    prompt = int(
        usage.get("prompt_tokens")
        or result.get("tokens_in")
        or meta.get("tokens_in")
        or 0
    )
    completion = int(
        usage.get("completion_tokens")
        or result.get("tokens_out")
        or meta.get("tokens_out")
        or 0
    )
    total = int(usage.get("total_tokens") or result.get("tokens") or (prompt + completion))
    return {
        "prompt_tokens": max(0, prompt),
        "completion_tokens": max(0, completion),
        "total_tokens": max(0, total),
    }


def _normalize_tool_calls(raw: Any) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        return []
    calls: list[dict[str, Any]] = []
    for index, item in enumerate(raw[:16]):
        if not isinstance(item, dict):
            continue
        function = item.get("function") if isinstance(item.get("function"), dict) else {}
        name = str(function.get("name") or item.get("name") or "").strip()
        if not name:
            continue
        arguments = function.get("arguments", item.get("arguments", "{}"))
        if not isinstance(arguments, str):
            try:
                arguments = json.dumps(arguments, ensure_ascii=False)
            except (TypeError, ValueError):
                arguments = "{}"
        entry = {
            "id": str(item.get("id") or f"call_{index}"),
            "type": "function",
            "function": {"name": name, "arguments": arguments},
        }
        signature = item.get("thoughtSignature") or item.get("thought_signature")
        if isinstance(signature, str) and signature:
            entry["thoughtSignature"] = signature
        calls.append(entry)
    return calls


def _nexus_headers(
    meta: Mapping[str, Any],
    *,
    base_headers: Mapping[str, str],
    compression_percent: float = 0.0,
) -> dict[str, str]:
    headers = dict(base_headers)
    request_id = str(meta.get("request_id") or "")
    if request_id:
        headers["X-NexusRoute-Request-Id"] = request_id
    provider = str(meta.get("provider") or "")
    if provider:
        headers["X-NexusRoute-Provider"] = provider
    model = str(meta.get("model") or "")
    if model:
        headers["X-NexusRoute-Model"] = model
    attempts = int(meta.get("attempts") or 1)
    headers["X-NexusRoute-Fallback"] = str(max(1, attempts))
    if compression_percent > 0:
        headers["X-NexusRoute-Compression"] = f"{compression_percent:.1f}%"
    else:
        headers["X-NexusRoute-Compression"] = "0%"
    return headers


def _sse_event(payload: Any) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _chunk(
    completion_id: str,
    created: int,
    model: str,
    *,
    delta: Mapping[str, Any] | None = None,
    finish_reason: str | None = None,
    usage: Mapping[str, Any] | None = None,
    choices_override: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "id": completion_id,
        "object": "chat.completion.chunk",
        "created": created,
        "model": model,
        "choices": choices_override
        if choices_override is not None
        else [
            {
                "index": 0,
                "delta": dict(delta or {}),
                "finish_reason": finish_reason,
            }
        ],
    }
    if usage is not None:
        payload["usage"] = dict(usage)
    return payload


def _openai_error_type(exc: Exception) -> str:
    return "invalid_request_error"


def _next_or_none(iterator: Iterator[str]) -> str | None:
    try:
        return next(iterator)
    except StopIteration:
        return None


@router.get("/models")
def list_models(request: Request) -> JSONResponse:
    """List the models this NexusRoute key can ask for, starting with 'auto'."""
    key, error = _authenticate(request)
    if error is not None:
        return error
    assert key is not None
    rate_headers, limited = _check_rate_limit(request, key)
    if limited is not None:
        return limited
    try:
        pool = _pool(request, str(key["user_id"]))
        rows = pool.openai_models()
    except RouterError as exc:
        return _router_error_response(exc, headers=rate_headers)
    except Exception as exc:  # noqa: BLE001
        return _router_error_response(exc, headers=rate_headers)
    return JSONResponse(
        content={"object": "list", "data": rows},
        headers=_nexus_headers(
            {
                "request_id": f"models_{uuid.uuid4().hex[:16]}",
                "attempts": 1,
            },
            base_headers=rate_headers,
        ),
    )


@router.post("/chat/completions", response_model=None)
async def chat_completions(request: Request) -> JSONResponse | StreamingResponse:
    """OpenAI-compatible chat completions through the account's NexusRoute pool."""
    key, error = await run_in_threadpool(_authenticate, request)
    if error is not None:
        return error
    assert key is not None
    rate_headers, limited = await run_in_threadpool(_check_rate_limit, request, key)
    if limited is not None:
        return limited

    try:
        raw_body = await request.json()
    except Exception:  # noqa: BLE001 - invalid JSON is a client error
        return openai_error_response(
            "The request body must be valid JSON.",
            status_code=400,
            error_type="invalid_request_error",
            code="invalid_request",
            headers=rate_headers,
        )
    body, body_error = _validate_body(raw_body)
    if body_error is not None:
        body_error.headers.update(
            {
                k: v
                for k, v in rate_headers.items()
                if k.lower().startswith("x-ratelimit-")
            }
        )
        return body_error
    assert body is not None

    messages = body["messages"]
    requested_raw = body["model"]
    requested_model = None if requested_raw.lower() == "auto" else requested_raw
    stream = bool(body["stream"])
    tools = body["tools"]
    include_usage = bool(body["include_usage"])

    completion_id = f"chatcmpl-{uuid.uuid4().hex[:24]}"
    created = int(time.time())
    meta: dict[str, Any] = {
        "request_id": completion_id,
        "source": "api",
        "api_key_id": str(key["id"]),
    }
    account_id = str(key["user_id"])

    try:
        pool = await run_in_threadpool(_pool, request, account_id)
    except RouterError as exc:
        return _router_error_response(
            exc, headers={**rate_headers, "X-NexusRoute-Request-Id": completion_id}
        )
    except Exception as exc:  # noqa: BLE001
        return _router_error_response(
            exc, headers={**rate_headers, "X-NexusRoute-Request-Id": completion_id}
        )

    call_kwargs = {
        "compress": True,
        "tools": tools,
        "requested_model": requested_model,
        "meta": meta,
        "source": "api",
        "api_key_id": str(key["id"]),
    }

    # Tools with stream=true: some providers only return tool calls cleanly in
    # a plain reply, so finish the call once and emit it as SSE chunks.
    if stream and tools:
        try:
            result = await run_in_threadpool(
                pool.chat, messages, None, stream=False, **call_kwargs
            )
        except Exception as exc:  # noqa: BLE001 - mapped to OpenAI errors
            headers = {**rate_headers, "X-NexusRoute-Request-Id": completion_id}
            response = _router_error_response(exc, headers=headers)
            return response
        assert isinstance(result, dict)
        tool_calls = _normalize_tool_calls(result.get("tool_calls"))
        reply = str(result.get("reply") or "")
        model_name = str(result.get("model") or requested_model or "auto")
        compression = pool._compressed_percent(result.get("compression"))
        headers = _nexus_headers(
            {
                **meta,
                "provider": result.get("provider") or meta.get("provider"),
                "model": model_name,
                "attempts": result.get("routing", {}).get("attempts") or meta.get("attempts") or 1,
            },
            base_headers=rate_headers,
            compression_percent=compression,
        )
        headers.update(
            {
                "Content-Type": "text/event-stream; charset=utf-8",
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            }
        )
        usage = _usage_payload(result, meta)

        def synthetic_events() -> Iterator[str]:
            if reply or not tool_calls:
                yield _sse_event(
                    _chunk(
                        completion_id,
                        created,
                        model_name,
                        delta={"role": "assistant", "content": reply},
                    )
                )
            else:
                yield _sse_event(
                    _chunk(
                        completion_id,
                        created,
                        model_name,
                        delta={"role": "assistant"},
                    )
                )
            if tool_calls:
                yield _sse_event(
                    _chunk(
                        completion_id,
                        created,
                        model_name,
                        delta={
                            "tool_calls": [
                                {
                                    "index": index,
                                    "id": call["id"],
                                    "type": call["type"],
                                    "function": call["function"],
                                }
                                for index, call in enumerate(tool_calls)
                            ]
                        },
                    )
                )
            yield _sse_event(
                _chunk(
                    completion_id,
                    created,
                    model_name,
                    delta={},
                    finish_reason="tool_calls" if tool_calls else "stop",
                )
            )
            if include_usage:
                yield _sse_event(
                    _chunk(
                        completion_id,
                        created,
                        model_name,
                        choices_override=[],
                        usage=usage,
                    )
                )
            yield "data: [DONE]\n\n"

        return StreamingResponse(synthetic_events(), headers=headers)

    if not stream:
        try:
            result = await run_in_threadpool(
                pool.chat, messages, None, stream=False, **call_kwargs
            )
        except Exception as exc:  # noqa: BLE001 - mapped to OpenAI errors
            headers = {**rate_headers, "X-NexusRoute-Request-Id": completion_id}
            return _router_error_response(exc, headers=headers)
        assert isinstance(result, dict)
        tool_calls = _normalize_tool_calls(result.get("tool_calls"))
        reply = str(result.get("reply") or "")
        model_name = str(result.get("model") or requested_model or "auto")
        compression = pool._compressed_percent(result.get("compression"))
        headers = _nexus_headers(
            {
                **meta,
                "provider": result.get("provider") or meta.get("provider"),
                "model": model_name,
                "attempts": result.get("routing", {}).get("attempts")
                or meta.get("attempts")
                or 1,
            },
            base_headers=rate_headers,
            compression_percent=compression,
        )
        message: dict[str, Any] = {
            "role": "assistant",
            "content": reply if reply or not tool_calls else None,
        }
        if tool_calls:
            message["tool_calls"] = tool_calls
        payload = {
            "id": completion_id,
            "object": "chat.completion",
            "created": created,
            "model": model_name,
            "choices": [
                {
                    "index": 0,
                    "message": message,
                    "finish_reason": "tool_calls" if tool_calls else "stop",
                }
            ],
            "usage": _usage_payload(result, meta),
        }
        return JSONResponse(content=payload, headers=headers)

    # True streaming: prime the generator before sending 200 headers so auth,
    # model, quota and pre-first-token failures still return proper JSON codes.
    try:
        iterator = pool.chat(messages, None, stream=True, **call_kwargs)
    except Exception as exc:  # noqa: BLE001 - mapped to OpenAI errors
        headers = {**rate_headers, "X-NexusRoute-Request-Id": completion_id}
        return _router_error_response(exc, headers=headers)
    if not hasattr(iterator, "__next__"):
        return openai_error_response(
            "The router did not return a stream.",
            status_code=500,
            error_type="server_error",
            code="api_error",
            headers=rate_headers,
        )
    try:
        first_chunk = await run_in_threadpool(_next_or_none, iterator)
    except Exception as exc:  # noqa: BLE001 - mapped to OpenAI errors
        headers = {**rate_headers, "X-NexusRoute-Request-Id": completion_id}
        if getattr(exc, "partial", False):
            hdrs = _nexus_headers(meta, base_headers=rate_headers)
            hdrs.update(
                {
                    "Content-Type": "text/event-stream; charset=utf-8",
                    "Cache-Control": "no-cache",
                    "Connection": "keep-alive",
                    "X-Accel-Buffering": "no",
                }
            )

            def partial_error_events() -> Iterator[str]:
                yield _sse_event(
                    openai_error_content(
                        str(exc),
                        error_type="server_error",
                        code="upstream_error",
                    )
                )
                yield "data: [DONE]\n\n"

            return StreamingResponse(partial_error_events(), headers=hdrs)
        return _router_error_response(exc, headers=headers)

    model_name = str(meta.get("model") or requested_model or "auto")
    headers = _nexus_headers(
        meta,
        base_headers=rate_headers,
        compression_percent=pool._compressed_percent(meta.get("compression")),
    )
    headers.update(
        {
            "Content-Type": "text/event-stream; charset=utf-8",
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        }
    )

    def stream_events() -> Iterator[str]:
        emitted = 0
        try:
            if first_chunk is not None:
                emitted += 1
                yield _sse_event(
                    _chunk(
                        completion_id,
                        created,
                        model_name,
                        delta={"role": "assistant", "content": first_chunk},
                    )
                )
            for chunk_text in iterator:
                emitted += 1
                yield _sse_event(
                    _chunk(
                        completion_id,
                        created,
                        model_name,
                        delta={"content": chunk_text},
                    )
                )
            yield _sse_event(
                _chunk(
                    completion_id,
                    created,
                    str(meta.get("model") or model_name),
                    delta={},
                    finish_reason="stop",
                )
            )
            if include_usage:
                usage = _usage_payload(None, meta)
                yield _sse_event(
                    _chunk(
                        completion_id,
                        created,
                        str(meta.get("model") or model_name),
                        choices_override=[],
                        usage=usage,
                    )
                )
            yield "data: [DONE]\n\n"
        except RouterError as exc:
            yield _sse_event(
                openai_error_content(
                    str(exc) or "The stream stopped early.",
                    error_type="server_error",
                    code="upstream_error",
                )
            )
            yield "data: [DONE]\n\n"
        except Exception as exc:  # noqa: BLE001 - never crash the SSE stream
            logger.exception("Unexpected /v1 stream error after %s chunks: %s", emitted, exc)
            yield _sse_event(
                openai_error_content(
                    "The stream stopped early. Try again.",
                    error_type="server_error",
                    code="upstream_error",
                )
            )
            yield "data: [DONE]\n\n"
        finally:
            close = getattr(iterator, "close", None)
            if callable(close):
                try:
                    close()
                except Exception:  # noqa: BLE001 - closing is best effort
                    pass

    return StreamingResponse(stream_events(), headers=headers)
