"""Native Gemini API transport for Gemini keys that require ``x-goog-api-key``.

Google AI Studio keys that start with ``AQ.`` work on the native
``generateContent`` / ``streamGenerateContent`` endpoints but not on the
OpenAI-compatible ``/v1beta/openai`` endpoint or with a Bearer header. This
module translates OpenAI-shaped requests and responses to the native Gemini
shape. Older ``AIza...`` keys keep their existing OpenAI-compatible path.
"""

from __future__ import annotations

import json
import mimetypes
import re
import time
import uuid
from collections.abc import Mapping, Sequence
from typing import Any
from urllib.parse import urlsplit

import httpx

GEMINI_NATIVE_BASE = "https://generativelanguage.googleapis.com/v1beta"
GEMINI_HOST = "generativelanguage.googleapis.com"

_FINISH_REASONS = {
    "STOP": "stop",
    "MAX_TOKENS": "length",
    "SAFETY": "content_filter",
    "RECITATION": "content_filter",
    "BLOCKLIST": "content_filter",
    "PROHIBITED_CONTENT": "content_filter",
    "SPII": "content_filter",
    "IMAGE_SAFETY": "content_filter",
}

_UNSUPPORTED_SCHEMA_KEYS = {
    "$schema",
    "$id",
    "$defs",
    "definitions",
    "additionalProperties",
    "strict",
    "title",
    "examples",
    "exclusiveMinimum",
    "exclusiveMaximum",
    "const",
}


def is_aq_key(api_key: str | None) -> bool:
    return str(api_key or "").strip().startswith("AQ.")


def should_use_native_gemini(
    provider: str | None, base_url: str | None, api_key: str | None
) -> bool:
    """Return True when an AQ. Gemini key must use the native Gemini API."""
    if not is_aq_key(api_key):
        return False
    provider_id = str(provider or "").strip().lower()
    if provider_id == "gemini":
        return True
    return GEMINI_HOST in str(base_url or "").lower()


def native_base_url(base_url: str | None) -> str:
    """Turn an OpenAI-compatible or native Gemini base URL into ``.../v1beta``."""
    raw = str(base_url or "").strip().rstrip("/")
    if not raw:
        return GEMINI_NATIVE_BASE
    # Handle both .../v1beta/models and .../v1beta/openai (in either order).
    raw = re.sub(r"/models$", "", raw, flags=re.IGNORECASE)
    raw = re.sub(r"/openai$", "", raw, flags=re.IGNORECASE)
    raw = re.sub(r"/models$", "", raw, flags=re.IGNORECASE)
    if not raw:
        return GEMINI_NATIVE_BASE
    try:
        parsed = urlsplit(raw)
    except ValueError:
        parsed = None
    host = (parsed.hostname or "").lower() if parsed else ""
    if GEMINI_HOST in host:
        path = (parsed.path if parsed else "").rstrip("/")
        if not re.search(r"/v1(?:beta)?$", path, flags=re.IGNORECASE):
            raw = raw.rstrip("/") + "/v1beta"
    return raw.rstrip("/")


def build_url(base_url: str | None, model: str, stream: bool = False) -> str:
    model_id = str(model or "").strip().strip("/")
    action = "streamGenerateContent?alt=sse" if stream else "generateContent"
    return f"{native_base_url(base_url)}/models/{model_id}:{action}"


def build_headers(api_key: str) -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    if str(api_key or "").strip():
        headers["x-goog-api-key"] = str(api_key).strip()
    return headers


def _text_from_content(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                if item:
                    parts.append(item)
            elif isinstance(item, Mapping) and isinstance(item.get("text"), str):
                if item["text"]:
                    parts.append(item["text"])
        return "\n".join(parts)
    return ""


def _image_part(url: str) -> dict[str, Any] | None:
    value = str(url or "").strip()
    if not value:
        return None
    if value.startswith("data:"):
        header, _, data = value.partition(",")
        if not data:
            return None
        mime = header[5:].split(";")[0].strip() or "image/png"
        return {"inlineData": {"mimeType": mime, "data": data}}
    if value.startswith(("http://", "https://")):
        try:
            path = urlsplit(value).path
        except ValueError:
            path = ""
        mime = mimetypes.guess_type(path)[0] or "image/jpeg"
        return {"fileData": {"mimeType": mime, "fileUri": value}}
    return None


def _content_parts(content: Any) -> list[dict[str, Any]]:
    if isinstance(content, str):
        return [{"text": content}] if content else []
    if not isinstance(content, list):
        return []
    parts: list[dict[str, Any]] = []
    for item in content:
        if isinstance(item, str):
            if item:
                parts.append({"text": item})
            continue
        if not isinstance(item, Mapping):
            continue
        kind = str(item.get("type") or "").strip().lower()
        if kind in {"text", "input_text", "output_text"}:
            text = item.get("text")
            if isinstance(text, str) and text:
                parts.append({"text": text})
        elif kind in {"image_url", "input_image", "image"}:
            image = item.get("image_url") or item.get("url") or item.get("image")
            url = image.get("url") if isinstance(image, Mapping) else image
            part = _image_part(str(url or ""))
            if part:
                parts.append(part)
        else:
            text = item.get("text")
            if isinstance(text, str) and text:
                parts.append({"text": text})
    return parts


def _clean_schema(value: Any) -> Any:
    if isinstance(value, Mapping):
        result: dict[str, Any] = {}
        for key, item in value.items():
            if key in _UNSUPPORTED_SCHEMA_KEYS:
                continue
            if key == "type" and isinstance(item, list):
                types = [entry for entry in item if entry != "null"]
                if "null" in item:
                    result["nullable"] = True
                if types:
                    result["type"] = types[0]
                continue
            result[key] = _clean_schema(item)
        return result
    if isinstance(value, list):
        return [_clean_schema(item) for item in value]
    return value


def _gemini_tools(tools: Sequence[Mapping[str, Any]] | None) -> list[dict[str, Any]]:
    declarations: list[dict[str, Any]] = []
    for tool in tools or []:
        if not isinstance(tool, Mapping):
            continue
        function = tool.get("function") if isinstance(tool.get("function"), Mapping) else tool
        name = str(function.get("name") or "").strip()
        if not name:
            continue
        declaration: dict[str, Any] = {"name": name}
        description = function.get("description")
        if isinstance(description, str) and description.strip():
            declaration["description"] = description.strip()
        parameters = function.get("parameters")
        if isinstance(parameters, Mapping):
            cleaned = _clean_schema(dict(parameters))
            if cleaned:
                declaration["parameters"] = cleaned
        declarations.append(declaration)
    if not declarations:
        return []
    return [{"functionDeclarations": declarations}]


def _tool_config(tool_choice: Any) -> dict[str, Any]:
    if isinstance(tool_choice, Mapping):
        function = (
            tool_choice.get("function")
            if isinstance(tool_choice.get("function"), Mapping)
            else tool_choice
        )
        name = str(function.get("name") or "").strip()
        if name:
            return {"functionCallingConfig": {"mode": "ANY", "allowedFunctionNames": [name]}}
    if isinstance(tool_choice, str):
        mode = {"auto": "AUTO", "none": "NONE", "required": "ANY"}.get(
            tool_choice.strip().lower()
        )
        if mode:
            return {"functionCallingConfig": {"mode": mode}}
    return {"functionCallingConfig": {"mode": "AUTO"}}


def _tool_response(content: Any) -> dict[str, Any]:
    if isinstance(content, Mapping):
        return dict(content)
    if content is None:
        return {"result": ""}
    if isinstance(content, str):
        text = content.strip()
        if not text:
            return {"result": ""}
        try:
            parsed = json.loads(text)
        except ValueError:
            return {"result": text}
        if isinstance(parsed, Mapping):
            return dict(parsed)
        return {"result": parsed}
    return {"result": content}


def _tool_arguments(raw: Any) -> dict[str, Any]:
    if isinstance(raw, Mapping):
        return dict(raw)
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return {}
        try:
            parsed = json.loads(text)
        except ValueError:
            return {"input": text}
        if isinstance(parsed, Mapping):
            return dict(parsed)
        return {"value": parsed}
    return {}


def _assistant_tool_part(
    call: Mapping[str, Any], *, require_signature: bool = False
) -> dict[str, Any] | None:
    function = call.get("function") if isinstance(call.get("function"), Mapping) else {}
    name = str(function.get("name") or call.get("name") or "").strip()
    if not name:
        return None
    raw_args = function.get("arguments", call.get("arguments", {}))
    part: dict[str, Any] = {
        "functionCall": {"name": name, "args": _tool_arguments(raw_args)}
    }
    signature = (
        call.get("thoughtSignature")
        or call.get("thought_signature")
        or function.get("thoughtSignature")
        or function.get("thought_signature")
    )
    if isinstance(signature, str) and signature:
        part["thoughtSignature"] = signature
    elif require_signature:
        # Gemini 3+ rejects historical functionCall parts without a signature.
        part["thoughtSignature"] = "skip_thought_signature_validator"
    return part


def openai_to_gemini_request(
    model: str,
    messages: Sequence[Mapping[str, Any]],
    *,
    tools: Sequence[Mapping[str, Any]] | None = None,
    temperature: float = 0.4,
    tool_choice: Any = "auto",
    max_tokens: int | None = None,
) -> dict[str, Any]:
    """Translate OpenAI chat messages and tools to a Gemini request body."""
    model_id = str(model or "").lower()
    require_signature = bool(re.search(r"gemini-(?:3|4)(?:[.\-]|$)", model_id))
    contents: list[dict[str, Any]] = []
    system_texts: list[str] = []
    call_names: dict[str, str] = {}
    last_was_tool = False

    for raw_message in messages or []:
        if not isinstance(raw_message, Mapping):
            continue
        message = dict(raw_message)
        role = str(message.get("role") or "user").strip().lower()
        content = message.get("content")

        if role in {"system", "developer"}:
            text = _text_from_content(content)
            if text.strip():
                system_texts.append(text)
            last_was_tool = False
            continue

        if role == "tool":
            call_id = str(message.get("tool_call_id") or "")
            name = str(message.get("name") or call_names.get(call_id) or "").strip() or "tool"
            part = {
                "functionResponse": {
                    "name": name,
                    "response": _tool_response(content),
                }
            }
            if last_was_tool and contents and contents[-1].get("role") == "user":
                contents[-1]["parts"].append(part)
            else:
                contents.append({"role": "user", "parts": [part]})
            last_was_tool = True
            continue

        last_was_tool = False

        if role == "assistant":
            parts = _content_parts(content)
            tool_calls = message.get("tool_calls")
            if isinstance(tool_calls, list):
                for call in tool_calls:
                    if not isinstance(call, Mapping):
                        continue
                    part = _assistant_tool_part(
                        call, require_signature=require_signature
                    )
                    if part is None:
                        continue
                    parts.append(part)
                    call_id = str(call.get("id") or "")
                    function = call.get("function") if isinstance(call.get("function"), Mapping) else {}
                    name = str(function.get("name") or call.get("name") or "").strip()
                    if call_id and name:
                        call_names[call_id] = name
            legacy = message.get("function_call")
            if isinstance(legacy, Mapping):
                part = _assistant_tool_part(
                    legacy, require_signature=require_signature
                )
                if part is not None:
                    parts.append(part)
            if parts:
                contents.append({"role": "model", "parts": parts})
            continue

        parts = _content_parts(content)
        if parts:
            contents.append({"role": "user", "parts": parts})

    payload: dict[str, Any] = {}
    if contents:
        payload["contents"] = contents
    if system_texts:
        payload["systemInstruction"] = {"parts": [{"text": "\n\n".join(system_texts)}]}

    generation: dict[str, Any] = {}
    if isinstance(temperature, (int, float)):
        generation["temperature"] = temperature
    if isinstance(max_tokens, int) and max_tokens > 0:
        generation["maxOutputTokens"] = max_tokens
    if generation:
        payload["generationConfig"] = generation

    gemini_tools = _gemini_tools(tools)
    if gemini_tools:
        payload["tools"] = gemini_tools
        payload["toolConfig"] = _tool_config(tool_choice)
    return payload


def gemini_to_openai_response(data: Any, model: str) -> dict[str, Any]:
    """Translate a native Gemini response to an OpenAI chat completion."""
    if not isinstance(data, Mapping):
        return {}
    candidates = data.get("candidates")
    candidate = (
        candidates[0]
        if isinstance(candidates, list) and candidates and isinstance(candidates[0], Mapping)
        else {}
    )
    content = candidate.get("content") if isinstance(candidate.get("content"), Mapping) else {}
    parts = content.get("parts") if isinstance(content.get("parts"), list) else []

    text_parts: list[str] = []
    tool_calls: list[dict[str, Any]] = []
    for index, part in enumerate(parts):
        if not isinstance(part, Mapping):
            continue
        function_call = part.get("functionCall")
        if isinstance(function_call, Mapping) and function_call.get("name"):
            args = function_call.get("args")
            try:
                arguments = json.dumps(dict(args) if isinstance(args, Mapping) else {}, ensure_ascii=False)
            except (TypeError, ValueError):
                arguments = "{}"
            call: dict[str, Any] = {
                "id": str(part.get("id") or f"call_{index}"),
                "type": "function",
                "function": {
                    "name": str(function_call.get("name") or ""),
                    "arguments": arguments,
                },
            }
            signature = (
                part.get("thoughtSignature")
                or part.get("thought_signature")
                or function_call.get("thoughtSignature")
                or function_call.get("thought_signature")
            )
            if isinstance(signature, str) and signature:
                call["thoughtSignature"] = signature
            tool_calls.append(call)
        text = part.get("text")
        if isinstance(text, str) and text and not part.get("thought"):
            text_parts.append(text)

    text = "".join(text_parts).strip()
    message: dict[str, Any] = {"role": "assistant"}
    if text:
        message["content"] = text
    elif tool_calls:
        message["content"] = None
    else:
        message["content"] = ""
    if tool_calls:
        message["tool_calls"] = tool_calls

    finish_raw = str(candidate.get("finishReason") or "").upper()
    if tool_calls:
        finish_reason = "tool_calls"
    elif finish_raw:
        finish_reason = _FINISH_REASONS.get(finish_raw, "stop")
    elif data.get("promptFeedback"):
        finish_reason = "content_filter"
    else:
        finish_reason = "stop"

    usage_meta = data.get("usageMetadata") if isinstance(data.get("usageMetadata"), Mapping) else {}
    usage: dict[str, int] = {}
    prompt = _safe_int(usage_meta.get("promptTokenCount"))
    completion = _safe_int(usage_meta.get("candidatesTokenCount"))
    total = _safe_int(usage_meta.get("totalTokenCount"))
    if prompt is not None or completion is not None or total is not None:
        prompt_value = prompt or 0
        completion_value = completion or 0
        usage = {
            "prompt_tokens": prompt_value,
            "completion_tokens": completion_value,
            "total_tokens": total if total is not None else prompt_value + completion_value,
        }

    response: dict[str, Any] = {
        "id": f"chatcmpl-{uuid.uuid4().hex[:24]}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": model,
        "choices": [
            {
                "index": 0,
                "message": message,
                "finish_reason": finish_reason,
            }
        ],
    }
    if usage:
        response["usage"] = usage
    return response


def gemini_stream_text(data: Any) -> str:
    """Return the incremental answer text from one Gemini SSE chunk."""
    if not isinstance(data, Mapping):
        return ""
    candidates = data.get("candidates")
    if not isinstance(candidates, list) or not candidates:
        return ""
    candidate = candidates[0]
    if not isinstance(candidate, Mapping):
        return ""
    content = candidate.get("content")
    if not isinstance(content, Mapping):
        return ""
    parts = content.get("parts")
    if not isinstance(parts, list):
        return ""
    chunks: list[str] = []
    for part in parts:
        if not isinstance(part, Mapping):
            continue
        text = part.get("text")
        if isinstance(text, str) and text and not part.get("thought"):
            chunks.append(text)
    return "".join(chunks)


def _safe_int(value: Any) -> int | None:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number >= 0 else None


class GatewayResponse:
    """Small response adapter so callers can parse translated Gemini replies."""

    def __init__(self, status_code: int, data: Any = None, error_text: str = "") -> None:
        self.status_code = status_code
        self._data = data
        self._error_text = error_text

    def json(self) -> Any:
        if self._data is None:
            raise ValueError("The response has no JSON body.")
        return self._data

    @property
    def text(self) -> str:
        if self._error_text:
            return self._error_text
        try:
            return json.dumps(self._data)
        except (TypeError, ValueError):
            return ""


def post_chat(
    base_url: str | None,
    api_key: str,
    model: str,
    messages: Sequence[Mapping[str, Any]],
    *,
    tools: Sequence[Mapping[str, Any]] | None = None,
    temperature: float = 0.4,
    tool_choice: Any = "auto",
    max_tokens: int | None = None,
    timeout: float = 30.0,
) -> GatewayResponse:
    """Send one native Gemini chat request and return an OpenAI-shaped response."""
    url = build_url(base_url, model, stream=False)
    headers = build_headers(api_key)
    payload = openai_to_gemini_request(
        model,
        messages,
        tools=tools,
        temperature=temperature,
        tool_choice=tool_choice,
        max_tokens=max_tokens,
    )
    response = httpx.post(url, headers=headers, json=payload, timeout=timeout)
    try:
        raw: Any = response.json()
    except ValueError:
        raw = None
    if response.status_code >= 400:
        error_data = raw
        if not isinstance(error_data, Mapping):
            error_data = {
                "error": {"message": f"The provider returned {response.status_code}."}
            }
        return GatewayResponse(response.status_code, error_data)
    if not isinstance(raw, Mapping):
        return GatewayResponse(response.status_code, None)
    return GatewayResponse(response.status_code, gemini_to_openai_response(raw, model))
