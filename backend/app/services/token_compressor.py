"""Local conversation compressor for NexusRoute.

This module shortens older conversation turns before a model call. It never
calls a model or the network. It keeps system messages and the newest user
message exactly as written, protects code, numbers, URLs and file paths, and
falls back to the original messages whenever anything looks unsafe.

The design is our own. It borrows only the general idea of removing repeated
boilerplate and verbose prose from token-saving routers; it does not use
another project's code or rule files.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from typing import Any

MODE_NONE = "none"
MODE_LIGHT = "light"
MODE_STRONG = "strong"
MODES = (MODE_LIGHT, MODE_STRONG)

# Plain names for how hard compression should work on one request. Each level
# maps to the settings the router already uses: no compression, light mode or
# strong mode. No new compressor is added.
LEVEL_NONE = "none"
LEVEL_LIGHT = "light"
LEVEL_NORMAL = "normal"
LEVEL_HIGH = "high"
LEVEL_VERY_HIGH = "very_high"
COMPRESSION_LEVELS = (
    LEVEL_NONE,
    LEVEL_LIGHT,
    LEVEL_NORMAL,
    LEVEL_HIGH,
    LEVEL_VERY_HIGH,
)
LEVEL_TO_MODE: dict[str, str | None] = {
    LEVEL_NONE: None,
    LEVEL_LIGHT: MODE_LIGHT,
    LEVEL_NORMAL: MODE_STRONG,
    LEVEL_HIGH: MODE_STRONG,
    LEVEL_VERY_HIGH: MODE_STRONG,
}

# The most text each mode may remove, as a share of the input token estimate.
MAX_REMOVAL = {MODE_LIGHT: 0.25, MODE_STRONG: 0.60}
LONG_CONTEXT_TOKENS = 1200
LONG_RUN_MESSAGES = 8
NORMAL_MESSAGE_TOKENS = 28
MIN_COMPRESS_TOKENS = 24

STRONG_TASKS = {"coding", "website", "research", "reasoning"}
LIGHT_TASKS = {"quick_chat", "writing", "vision"}

TOKEN_ESTIMATOR_NOTE = "Estimated tokens: about 4 characters per token, plus 4 tokens per message."

TOOL_PLACEHOLDER = "[duplicate tool output omitted]"

_FENCE_RE = re.compile(r"```.*?```|~~~.*?~~~", re.DOTALL)
_INLINE_CODE_RE = re.compile(r"`[^`\n]+`")
_URL_RE = re.compile(r"https?://[^\s<>()\[\]{}\"']+")
_PATH_RE = re.compile(
    r"(?<![\w/])(?:[A-Za-z]:\\|~?/|\.{1,2}/)?(?:[\w.-]+[\\/])+[\w.-]+(?:\.[A-Za-z0-9]+)?"
)
_NUMBER_RE = re.compile(
    r"(?<![\w.])\d+(?:[.,:/-]\d+)*(?:%|ms|s|kb|mb|gb)?(?![\w])", re.IGNORECASE
)
_MULTI_NAME_RE = re.compile(r"\b[A-Z][a-z]+(?:\s+[A-Z][a-z]+)+\b")
_SINGLE_NAME_RE = re.compile(r"(?<=[a-z,;:]\s)[A-Z][a-z]{2,}\b")

_ACK_ONLY_RE = re.compile(
    r"^\s*(?:(?:sure|okay|ok|got it|understood|certainly|of course|"
    r"happy to help|no problem|sounds good|great|thanks|thank you|"
    r"you're welcome|absolutely|will do|noted)(?:[!.,;:\s]+|$))+$",
    re.IGNORECASE,
)
_ACK_PREFIX_RE = re.compile(
    r"^\s*(?:sure|okay|ok|certainly|of course|got it|understood|no problem|"
    r"happy to help|sounds good|absolutely|great)\b[!,.:;\s]+",
    re.IGNORECASE,
)
_BOILERPLATE_PATTERNS = (
    re.compile(r"\b(?:please note that|it is important to note that)\b[ ,]*", re.IGNORECASE),
    re.compile(r"\b(?:i would like you to|i'd like you to)\b[ ,]*", re.IGNORECASE),
    re.compile(
        r"\b(?:let me know if you (?:have|need) (?:any )?(?:other )?(?:questions|anything else)"
        r"|i hope (?:this|that) helps?|feel free to ask[^.!?\n]*"
        r"|let me know if you need anything else)[.!]?\s*",
        re.IGNORECASE,
    ),
    re.compile(r"\b(?:as an ai(?: language model)?)[, ]*", re.IGNORECASE),
)
_PHRASES = (
    (re.compile(r"\bdue to the fact that\b", re.IGNORECASE), "because"),
    (re.compile(r"\bin order to\b", re.IGNORECASE), "to"),
    (re.compile(r"\bat this point in time\b", re.IGNORECASE), "now"),
    (re.compile(r"\bfor the purpose of\b", re.IGNORECASE), "to"),
)
_FILLER_RE = re.compile(
    r"\b(?:just|really|very|actually|basically|literally|essentially|simply|honestly)\b[ \t]*",
    re.IGNORECASE,
)


def _content_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, dict) and isinstance(block.get("text"), str):
                parts.append(block["text"])
        return "\n".join(parts)
    return ""


def estimate_text_tokens(text: Any) -> int:
    """Estimate tokens for one text value (about 4 characters per token)."""
    value = _content_text(text)
    if not value:
        return 0
    return max(1, (len(value) + 3) // 4)


def estimate_message_tokens(message: Any) -> int:
    if not isinstance(message, Mapping):
        return 0
    tokens = 4 + estimate_text_tokens(message.get("content"))
    if isinstance(message.get("content"), list):
        for block in message["content"]:
            if isinstance(block, dict) and str(block.get("type") or "") in {
                "image_url",
                "input_image",
                "image",
            }:
                tokens += 64
    tool_calls = message.get("tool_calls")
    if tool_calls:
        try:
            tokens += estimate_text_tokens(
                json.dumps(tool_calls, sort_keys=True, ensure_ascii=False, default=str)
            )
        except (TypeError, ValueError):
            tokens += estimate_text_tokens(str(tool_calls))
    return tokens


def estimate_messages_tokens(messages: Any) -> int:
    if isinstance(messages, str):
        return estimate_text_tokens(messages)
    if not isinstance(messages, Sequence):
        return 0
    return sum(estimate_message_tokens(message) for message in messages)


def estimate_tokens(value: Any) -> int:
    """Estimate tokens for either a text string or a list of messages."""
    if isinstance(value, str):
        return estimate_text_tokens(value)
    return estimate_messages_tokens(value)


def choose_mode(task: str | None, messages: Any) -> str:
    """Pick the strong mode for coding and long chats, light for quick chat."""
    key = (task or "").strip().lower()
    if key in STRONG_TASKS:
        return MODE_STRONG
    if estimate_messages_tokens(messages) >= LONG_CONTEXT_TOKENS:
        return MODE_STRONG
    if key in LIGHT_TASKS:
        return MODE_LIGHT
    return MODE_LIGHT


_GREETING_RE = re.compile(
    r"^\s*(?:(?:hi|hello|hey|yo|sup|hiya|thanks|thank you|thx|ok|okay|yes|no|"
    r"good morning|good afternoon|good evening|how are you|how's it going|"
    r"what's up|whats up)(?:\s+there)?)[\s!,.?]*$",
    re.IGNORECASE,
)
_BUILD_RE = re.compile(
    r"\b(?:build|building|rebuild|generate|create|make|design|deploy)\b[^.!?\n]{0,80}"
    r"\b(?:site|website|web page|web app|app|page|dashboard|interface|landing page|3d)\b"
    r"|\b(?:pipeline|batch|workflow|orchestrat\w*|multi[- ]?step|long run)\b",
    re.IGNORECASE,
)
_WORKER_RE = re.compile(
    r"\b(?:workers?|agents?|subagents?|clones?|cloned|cloning|parallel|swarm|"
    r"multiple models|several models|team of)\b",
    re.IGNORECASE,
)
_RUN_RE = re.compile(
    r"\b(?:pipeline|batch|workflow|job|run|queue|orchestrat\w*|long run|step \d+|part \d+)\b",
    re.IGNORECASE,
)
_CODE_RE = re.compile(
    r"```|`[^`\n]+`|\b(?:code|function|class|script|refactor|debug|api|sql|regex|"
    r"typescript|javascript|python|html|css|react|component|bug|compile|syntax)\b",
    re.IGNORECASE,
)
_QUOTE_RE = re.compile(
    r"[\"“”]|(?<!\w)'[^'\n]{3,}'(?!\w)|"
    r"\b(?:word for word|verbatim|exactly|exact total|exact value|quote|quoted)\b",
    re.IGNORECASE,
)
_EXACT_NUMBER_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:\d{2,}(?:[.,:/-]\d+)*|\d+[.,:/-]\d+|"
    r"\d+(?=%|ms|s|kb|mb|gb)\b)|[$£€]\d+(?:[.,]\d+)?",
    re.IGNORECASE,
)
_EXACT_WORD_RE = re.compile(
    r"\b(?:total|amount|price|invoice|balance|phone|zip|postal|account|number|address)"
    r"\b[^.!?\n]{0,20}\d+",
    re.IGNORECASE,
)
_ADDRESS_RE = re.compile(
    r"\b(?:address|street|st\.|road|rd\.|avenue|ave\.|boulevard|blvd\.|lane|"
    r"drive|zip code|postal code|email|phone number)\b|https?://|\S+@\S+\.\S+",
    re.IGNORECASE,
)


def normalize_compression_level(value: Any) -> str | None:
    """Return a plain level name, or None when the value is unknown."""
    key = re.sub(r"[\s-]+", "_", str(value or "").strip().lower())
    if key in LEVEL_TO_MODE:
        return key
    if key in {"veryhigh", "max", "maximum"}:
        return LEVEL_VERY_HIGH
    return None


def level_to_mode(level: str | None) -> str | None:
    """Map a plain level name to the compressor setting the router uses."""
    normalized = normalize_compression_level(level)
    if normalized is None:
        return None
    return LEVEL_TO_MODE[normalized]


def _last_user_text(messages: Any) -> str:
    if isinstance(messages, str):
        return messages.strip()
    if not isinstance(messages, Sequence) or isinstance(messages, (bytes, bytearray)):
        return ""
    for message in reversed(messages):
        if isinstance(message, Mapping) and message.get("role") == "user":
            text = _content_text(message.get("content")).strip()
            if text:
                return text
    for message in reversed(messages):
        if isinstance(message, Mapping):
            text = _content_text(message.get("content")).strip()
            if text:
                return text
    return ""


def pick_compression_level(
    messages: Any,
    *,
    task: str | None = None,
    has_tools: bool = False,
    workers: int | None = None,
) -> str:
    """Pick a compression level from cheap text and size signals only.

    Greetings and tiny messages get none. Normal chat gets light or normal.
    Heavy build, pipeline and multi-worker jobs with a large context get high
    or very high. Code, exact numbers, quotes and addresses cap at normal so
    details the owner needs to see stay whole.
    """
    text = _last_user_text(messages).strip()
    if not text:
        return LEVEL_NONE
    if _GREETING_RE.match(text):
        return LEVEL_NONE
    words = re.findall(r"[A-Za-z0-9']+", text)
    if (
        len(words) <= 2
        and len(text) <= 24
        and not _CODE_RE.search(text)
        and not _BUILD_RE.search(text)
    ):
        return LEVEL_NONE

    context_tokens = estimate_messages_tokens(messages)
    last_tokens = estimate_text_tokens(text)
    task_key = (task or "").strip().lower()
    build_job = bool(_BUILD_RE.search(text)) or (
        task_key == "website"
        and bool(re.search(r"\b(?:page|site|website|app|dashboard)\b", text, re.I))
    )
    multi_worker = (isinstance(workers, int) and workers >= 2) or bool(
        _WORKER_RE.search(text)
    )
    message_count = (
        len(messages)
        if isinstance(messages, Sequence) and not isinstance(messages, (str, bytes, bytearray))
        else 0
    )
    long_run = (
        bool(has_tools)
        or bool(_RUN_RE.search(text))
        or (message_count >= LONG_RUN_MESSAGES and context_tokens >= LONG_CONTEXT_TOKENS)
    )

    if build_job or multi_worker or long_run:
        level = LEVEL_VERY_HIGH if context_tokens >= LONG_CONTEXT_TOKENS else LEVEL_HIGH
    elif context_tokens >= LONG_CONTEXT_TOKENS:
        level = LEVEL_HIGH
    elif task_key in {"coding", "website", "research", "reasoning"}:
        level = LEVEL_NORMAL
    elif last_tokens >= NORMAL_MESSAGE_TOKENS:
        level = LEVEL_NORMAL
    else:
        level = LEVEL_LIGHT

    sensitive = (
        (task_key == "coding" and not build_job and not multi_worker)
        or bool(_CODE_RE.search(text))
        or bool(_QUOTE_RE.search(text))
        or bool(_EXACT_NUMBER_RE.search(text))
        or bool(_EXACT_WORD_RE.search(text))
        or bool(_ADDRESS_RE.search(text))
    )
    if sensitive and level in {LEVEL_HIGH, LEVEL_VERY_HIGH}:
        level = LEVEL_NORMAL
    return level


def _stash(text: str) -> tuple[str, list[str]]:
    blocks: list[str] = []

    def replace(pattern: re.Pattern[str], value: str) -> str:
        def stash_match(match: re.Match[str]) -> str:
            blocks.append(match.group(0))
            return f"\x00P{len(blocks) - 1}\x00"

        return pattern.sub(stash_match, value)

    protected = replace(_FENCE_RE, text)
    protected = replace(_INLINE_CODE_RE, protected)
    protected = replace(_URL_RE, protected)
    protected = replace(_PATH_RE, protected)
    protected = replace(_NUMBER_RE, protected)
    return protected, blocks


def _restore(text: str, blocks: Sequence[str]) -> str:
    restored = text
    for index, block in enumerate(blocks):
        restored = restored.replace(f"\x00P{index}\x00", block)
    return restored


def _collapse_whitespace(text: str) -> str:
    protected, blocks = _stash(text)
    protected = re.sub(r"[ \t]+", " ", protected)
    protected = re.sub(r" *\n *", "\n", protected)
    protected = re.sub(r"\n{3,}", "\n\n", protected)
    protected = protected.strip()
    return _restore(protected, blocks)


def _protected_strings(text: str) -> set[str]:
    found: set[str] = set()
    for pattern in (
        _FENCE_RE,
        _INLINE_CODE_RE,
        _URL_RE,
        _PATH_RE,
        _NUMBER_RE,
        _MULTI_NAME_RE,
        _SINGLE_NAME_RE,
    ):
        for match in pattern.finditer(text):
            found.add(match.group(0))
    return found


def _all_protected(messages: Sequence[Mapping[str, Any]]) -> set[str]:
    found: set[str] = set()
    for message in messages:
        found.update(_protected_strings(_content_text(message.get("content"))))
    return found


def _strip_ack_prefix(text: str, role: str) -> str:
    if role != "assistant":
        return text
    stripped = _ACK_PREFIX_RE.sub("", text, count=1)
    return stripped if stripped.strip() else text


_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")


def _dedupe_text(
    text: str,
    seen_lines: set[str],
    seen_sentences: set[str],
    *,
    sentence_dedupe: bool,
) -> str:
    """Drop exact duplicate prose lines and sentences, never inside code fences."""
    fences: list[str] = []

    def stash_fence(match: re.Match[str]) -> str:
        fences.append(match.group(0))
        return f"\x00F{len(fences) - 1}\x00"

    protected = _FENCE_RE.sub(stash_fence, text)
    kept_lines: list[str] = []
    for line in protected.split("\n"):
        stripped = line.strip()
        if not stripped:
            kept_lines.append(line)
            continue
        key = re.sub(r"\s+", " ", stripped).lower()
        if len(stripped) >= 24:
            if key in seen_lines:
                continue
            seen_lines.add(key)
        if sentence_dedupe and len(stripped) >= 32 and not stripped.startswith("\x00F"):
            sentences = _SENTENCE_SPLIT_RE.split(stripped)
            kept_sentences: list[str] = []
            for sentence in sentences:
                cleaned = sentence.strip()
                if not cleaned:
                    continue
                sentence_key = re.sub(r"\s+", " ", cleaned).lower()
                if len(cleaned) >= 30:
                    if sentence_key in seen_sentences:
                        continue
                    seen_sentences.add(sentence_key)
                kept_sentences.append(cleaned)
            line = " ".join(kept_sentences)
            if not line.strip():
                continue
        kept_lines.append(line)
    result = "\n".join(kept_lines)
    for index, fence in enumerate(fences):
        result = result.replace(f"\x00F{index}\x00", fence)
    return result


def _compress_text(
    text: str,
    *,
    role: str,
    mode: str,
    seen_lines: set[str],
    seen_sentences: set[str],
) -> str:
    if not text.strip():
        return text
    if _ACK_ONLY_RE.match(text):
        return ""

    working = text.strip() if mode == MODE_STRONG else text
    working = _strip_ack_prefix(working, role)

    protected, blocks = _stash(working)
    for pattern in _BOILERPLATE_PATTERNS:
        protected = pattern.sub("", protected)
    if mode == MODE_STRONG:
        for pattern, replacement in _PHRASES:
            protected = pattern.sub(replacement, protected)
        protected = _FILLER_RE.sub("", protected)
    protected = re.sub(r"[ \t]+", " ", protected)
    protected = re.sub(r" *\n *", "\n", protected)
    protected = re.sub(r"\n{3,}", "\n\n", protected)
    working = _restore(protected, blocks).strip()

    if mode == MODE_STRONG:
        lines = [line for line in working.split("\n") if line.strip() != "---"]
        working = "\n".join(lines)
    working = _dedupe_text(
        working,
        seen_lines,
        seen_sentences,
        sentence_dedupe=mode == MODE_STRONG,
    ).strip()

    if not working or not re.search(r"[A-Za-z0-9]", working):
        return ""
    return working


def _empty_stats(
    mode: str, before_tokens: int = 0, level: str | None = None
) -> dict[str, Any]:
    before_chars = 0
    default_level = (
        LEVEL_LIGHT
        if mode == MODE_LIGHT
        else LEVEL_HIGH
        if mode == MODE_STRONG
        else LEVEL_NONE
    )
    return {
        "mode": mode,
        "level": normalize_compression_level(level) or default_level,
        "before_tokens": before_tokens,
        "after_tokens": before_tokens,
        "saved_tokens": 0,
        "saved_percent": 0,
        "before_chars": before_chars,
        "after_chars": before_chars,
        "removed_messages": 0,
        "cap_percent": round(MAX_REMOVAL.get(mode, 0) * 100),
        "cap_hit": False,
        "fallback": False,
        "fallback_reason": None,
        "applied": False,
        "token_estimator": TOKEN_ESTIMATOR_NOTE,
    }


def fallback_stats(stats: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """Mark compression as unused because the original request was sent."""
    if not isinstance(stats, Mapping):
        return None
    before = max(0, int(stats.get("before_tokens", 0) or 0))
    return {
        **dict(stats),
        "after_tokens": before,
        "saved_tokens": 0,
        "saved_percent": 0,
        "removed_messages": 0,
        "fallback": True,
        "fallback_reason": "request retried with the original text",
        "applied": False,
    }


def _chars(messages: Sequence[Any]) -> int:
    return sum(
        len(_content_text(message.get("content")))
        for message in messages
        if isinstance(message, Mapping)
    )


def _build_stats(
    original: Sequence[Mapping[str, Any]],
    output: Sequence[Mapping[str, Any]],
    *,
    mode: str,
    cap_hit: bool,
    fallback: bool = False,
    reason: str | None = None,
    level: str | None = None,
) -> dict[str, Any]:
    before_tokens = estimate_messages_tokens(original)
    after_tokens = estimate_messages_tokens(output)
    saved_tokens = max(0, before_tokens - after_tokens)
    before_chars = _chars(original)
    after_chars = _chars(output)
    stats = _empty_stats(mode, before_tokens, level=level)
    stats.update(
        {
            "after_tokens": after_tokens,
            "saved_tokens": saved_tokens,
            "saved_percent": 0
            if before_tokens <= 0
            else max(0, round((saved_tokens / before_tokens) * 100)),
            "before_chars": before_chars,
            "after_chars": after_chars,
            "removed_messages": max(0, len(original) - len(output)),
            "cap_hit": cap_hit,
            "fallback": fallback,
            "fallback_reason": reason,
            "applied": saved_tokens > 0 or len(output) != len(original),
        }
    )
    return stats


def _valid_compression(
    original: Sequence[Mapping[str, Any]],
    output: Sequence[Mapping[str, Any]],
    last_user_index: int | None,
) -> tuple[bool, str | None]:
    if len(output) > len(original):
        return False, "output grew"
    original_system = [dict(m) for m in original if m.get("role") == "system"]
    output_system = [dict(m) for m in output if m.get("role") == "system"]
    if original_system != output_system:
        return False, "system message changed"
    if last_user_index is not None:
        original_last = dict(original[last_user_index])
        output_users = [m for m in output if m.get("role") == "user"]
        if not output_users or dict(output_users[-1]) != original_last:
            return False, "last user message changed"
    original_calls = [
        message.get("tool_calls")
        for message in original
        if message.get("role") == "assistant" and message.get("tool_calls")
    ]
    output_calls = [
        message.get("tool_calls")
        for message in output
        if message.get("role") == "assistant" and message.get("tool_calls")
    ]
    if original_calls != output_calls:
        return False, "assistant tool call message changed"
    original_tools = [
        message.get("tool_call_id") for message in original if message.get("role") == "tool"
    ]
    output_tools = [
        message.get("tool_call_id") for message in output if message.get("role") == "tool"
    ]
    if original_tools != output_tools:
        return False, "tool result sequence changed"
    missing = _all_protected(original) - _all_protected(output)
    if missing:
        return False, "protected content was removed"
    return True, None


def _restore_units(content: str) -> list[str]:
    """Split restored prose into small units; fences stay whole."""
    fences: list[str] = []

    def stash_fence(match: re.Match[str]) -> str:
        fences.append(match.group(0))
        return f"\x00F{len(fences) - 1}\x00"

    protected = _FENCE_RE.sub(stash_fence, content)
    parts = re.split(r"(?<=[.!?])\s+|\n+", protected)
    units: list[str] = []
    for part in parts:
        if not part.strip():
            continue
        for index, fence in enumerate(fences):
            part = part.replace(f"\x00F{index}\x00", fence)
        units.append(part)
    # Restore any fence placeholder that survived a split.
    if not units and content.strip():
        return [content]
    return units


def _partial_restore(
    original: Mapping[str, Any],
    current: Mapping[str, Any] | None,
    needed: int,
) -> dict[str, Any] | None:
    """Add back just enough of a message to respect the removal cap."""
    original_content = original.get("content")
    if not isinstance(original_content, str):
        return dict(original)
    if current is None:
        base: dict[str, Any] = {**dict(original), "content": ""}
        current_tokens = 0
    else:
        if not isinstance(current.get("content"), str):
            return dict(original)
        base = dict(current)
        current_tokens = estimate_message_tokens(current)
    existing = base.get("content", "")
    original_tokens = estimate_message_tokens(original)
    for unit in _restore_units(original_content):
        separator = "" if not existing.strip() else " "
        candidate_content = f"{existing.rstrip()}{separator}{unit.lstrip()}"
        candidate = {**base, "content": candidate_content}
        candidate_tokens = estimate_message_tokens(candidate)
        if candidate_tokens <= current_tokens:
            continue
        existing = candidate_content
        if candidate_tokens - current_tokens >= needed or candidate_tokens >= original_tokens:
            if candidate_tokens > original_tokens:
                return dict(original)
            base = candidate
            break
        base = candidate
    if base is None or estimate_message_tokens(base) <= current_tokens:
        return dict(original)
    return base


def compress_conversation(
    messages: Any,
    *,
    task: str | None = None,
    mode: str | None = None,
    level: str | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Shorten a conversation and return stats. Never throws; fails open."""
    picked_level = normalize_compression_level(level) if level is not None else None
    stats_level = picked_level
    if picked_level is not None:
        mapped = LEVEL_TO_MODE[picked_level]
        chosen = mapped if mapped is not None else MODE_NONE
    else:
        chosen = mode if mode in MODES else choose_mode(task, messages)
    try:
        if not isinstance(messages, Sequence) or isinstance(messages, (str, bytes)):
            original: list[dict[str, Any]] = []
            return [], _empty_stats(chosen, level=stats_level)
        original = [
            dict(message) if isinstance(message, Mapping) else message
            for message in messages
        ]
        safe_original = [m for m in original if isinstance(m, Mapping)]
        if len(safe_original) != len(original):
            return safe_original, _build_stats(
                safe_original,
                safe_original,
                mode=chosen,
                cap_hit=False,
                fallback=True,
                reason="invalid message shape",
                level=stats_level,
            )
        before_tokens = estimate_messages_tokens(safe_original)
        if chosen == MODE_NONE:
            return safe_original, _build_stats(
                safe_original,
                safe_original,
                mode=MODE_NONE,
                cap_hit=False,
                level=stats_level,
            )
        if before_tokens < MIN_COMPRESS_TOKENS:
            stats = _build_stats(
                safe_original,
                safe_original,
                mode=chosen,
                cap_hit=False,
                level=stats_level,
            )
            return safe_original, stats

        last_user_index: int | None = None
        for index, message in enumerate(original):
            if (
                isinstance(message, Mapping)
                and message.get("role") == "user"
                and isinstance(message.get("content"), str)
            ):
                last_user_index = index

        seen_lines: set[str] = set()
        seen_sentences: set[str] = set()
        seen_tools: set[str] = set()
        decisions: list[dict[str, Any]] = []
        for index, message in enumerate(original):
            if not isinstance(message, Mapping):
                # Keep unexpected entries untouched and fail open if they are
                # not valid chat message dictionaries.
                return safe_original, _build_stats(
                    safe_original,
                    safe_original,
                    mode=chosen,
                    cap_hit=False,
                    fallback=True,
                    reason="invalid message shape",
                    level=stats_level,
                )
            role = str(message.get("role") or "")
            content = message.get("content")
            if (
                role == "system"
                or index == last_user_index
                or not isinstance(content, str)
            ):
                decisions.append({"orig": dict(message), "comp": dict(message)})
                continue

            if role == "tool":
                normalized = re.sub(r"\s+", " ", content).strip().lower()
                if normalized and normalized in seen_tools:
                    compressed_message = {**dict(message), "content": TOOL_PLACEHOLDER}
                    decisions.append({"orig": dict(message), "comp": compressed_message})
                    continue
                if normalized:
                    seen_tools.add(normalized)
                # A tool result is part of the call/result pair. Never drop it,
                # even when its text looks like a short acknowledgement.
                shortened = _compress_text(
                    content,
                    role=role,
                    mode=chosen,
                    seen_lines=seen_lines,
                    seen_sentences=seen_sentences,
                )
                if not shortened.strip() and content.strip():
                    shortened = content
                decisions.append(
                    {
                        "orig": dict(message),
                        "comp": {**dict(message), "content": shortened},
                    }
                )
                continue

            if role == "assistant" and message.get("tool_calls"):
                # Keep the tool_calls metadata and the message itself so the
                # following tool results never become an orphaned sequence.
                shortened = (
                    _compress_text(
                        content,
                        role=role,
                        mode=chosen,
                        seen_lines=seen_lines,
                        seen_sentences=seen_sentences,
                    )
                    if content.strip()
                    else content
                )
                decisions.append(
                    {
                        "orig": dict(message),
                        "comp": {**dict(message), "content": shortened},
                    }
                )
                continue

            if _ACK_ONLY_RE.match(content):
                decisions.append({"orig": dict(message), "comp": None})
                continue

            shortened = _compress_text(
                content,
                role=role,
                mode=chosen,
                seen_lines=seen_lines,
                seen_sentences=seen_sentences,
            )
            if not shortened and content.strip():
                decisions.append({"orig": dict(message), "comp": None})
            else:
                decisions.append(
                    {
                        "orig": dict(message),
                        "comp": {**dict(message), "content": shortened},
                    }
                )

        def current_output() -> list[dict[str, Any]]:
            return [
                item["comp"]
                for item in decisions
                if item["comp"] is not None
            ]

        output = current_output()
        max_removable = int(before_tokens * MAX_REMOVAL[chosen])
        min_after = before_tokens - max_removable
        cap_hit = estimate_messages_tokens(output) < min_after

        if cap_hit:
            # Restore the smallest removed pieces first until the removal cap
            # is respected. Large messages are restored only in part, so the
            # cap does not wipe out the savings from an earlier turn.
            while estimate_messages_tokens(current_output()) < min_after:
                current_total = estimate_messages_tokens(current_output())
                candidates: list[tuple[int, int]] = []
                for index, item in enumerate(decisions):
                    comp = item["comp"]
                    comp_tokens = 0 if comp is None else estimate_message_tokens(comp)
                    delta = estimate_message_tokens(item["orig"]) - comp_tokens
                    if delta > 0:
                        candidates.append((delta, index))
                if not candidates:
                    break
                delta, chosen_index = min(candidates)
                item = decisions[chosen_index]
                deficit = min_after - current_total
                if delta <= deficit:
                    item["comp"] = item["orig"]
                else:
                    item["comp"] = _partial_restore(item["orig"], item["comp"], deficit)
            output = current_output()

        valid, reason = _valid_compression(
            [dict(m) for m in original if isinstance(m, Mapping)],
            output,
            last_user_index,
        )
        if not valid:
            stats = _build_stats(
                safe_original,
                safe_original,
                mode=chosen,
                cap_hit=False,
                fallback=True,
                reason=reason,
                level=stats_level,
            )
            return safe_original, stats
        stats = _build_stats(
            safe_original,
            output,
            mode=chosen,
            cap_hit=cap_hit,
            level=stats_level,
        )
        return output, stats
    except Exception as exc:  # noqa: BLE001 - compression must never break chat
        fallback_messages = [
            dict(message) if isinstance(message, Mapping) else message
            for message in messages
        ] if isinstance(messages, Sequence) and not isinstance(messages, (str, bytes)) else []
        safe_fallback = [m for m in fallback_messages if isinstance(m, Mapping)]
        stats = _build_stats(
            safe_fallback,
            safe_fallback,
            mode=chosen,
            cap_hit=False,
            fallback=True,
            reason=exc.__class__.__name__,
            level=stats_level,
        )
        return safe_fallback, stats


def compress_messages(
    messages: Sequence[Mapping[str, Any]],
    *,
    task: str | None = None,
    mode: str | None = None,
    level: str | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Backward-compatible wrapper around compress_conversation."""
    return compress_conversation(messages, task=task, mode=mode, level=level)
