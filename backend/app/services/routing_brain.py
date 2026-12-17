"""Local, instant task detection and per-task model preferences.

The classifier is a pure heuristic. It never calls a model or the network and
never raises. When no signal is strong enough it returns ``quick_chat``.
"""

from __future__ import annotations

import re
import time
from collections import defaultdict
from typing import Any, Iterable, Mapping

TASKS = (
    "coding",
    "website",
    "writing",
    "quick_chat",
    "research",
    "reasoning",
    "vision",
)

# The tasks each signup role starts with. Builder gets the coding and website
# chain, Caller gets fast chat plus research and writing, Both gets all five.
ROLE_TASKS: dict[str, tuple[str, ...]] = {
    "builder": ("coding", "website"),
    "caller": ("quick_chat", "research", "writing"),
    "both": ("coding", "website", "quick_chat", "research", "writing"),
}
ROLE_LABELS: dict[str, str] = {
    "builder": "Builder",
    "caller": "Caller",
    "both": "Both",
}

TASK_INFO: dict[str, dict[str, str]] = {
    "coding": {
        "label": "Coding",
        "detail": "Writing, fixing or explaining code, scripts and APIs.",
    },
    "website": {
        "label": "Website building",
        "detail": "Pages, layouts, HTML, CSS and web app interfaces.",
    },
    "writing": {
        "label": "Writing",
        "detail": "Emails, posts, edits and other prose.",
    },
    "quick_chat": {
        "label": "Quick chat",
        "detail": "Short everyday messages that need a fast reply.",
    },
    "research": {
        "label": "Research and long context",
        "detail": "Searching, comparing, citing or reading long material.",
    },
    "reasoning": {
        "label": "Reasoning and math",
        "detail": "Maths, logic, proofs and step-by-step analysis.",
    },
    "vision": {
        "label": "Vision",
        "detail": "Any request that includes an image.",
    },
}

STRATEGIES: tuple[dict[str, str], ...] = (
    {
        "id": "task",
        "label": "Task-aware",
        "detail": "Picks the best connected model for the task, then falls back automatically.",
    },
    {
        "id": "priority",
        "label": "Priority",
        "detail": "Uses the provider priority order first.",
    },
    {
        "id": "cheapest",
        "label": "Cheapest first",
        "detail": "Tries free and keyless providers before paid ones.",
    },
    {
        "id": "round_robin",
        "label": "Round robin",
        "detail": "Spreads requests across connected providers in turn.",
    },
)

STRATEGY_LABELS: dict[str, str] = {
    **{item["id"]: item["label"] for item in STRATEGIES},
    "fast": "Fastest (legacy)",
    "smart": "Smartest (legacy)",
}

# Ordered (provider, model) preferences per task. Only models that the account
# actually has connected are used; the order is the fallback order.
TASK_PREFERENCES: dict[str, list[tuple[str, str]]] = {
    "coding": [
        ("freellmapi", "auto:coding"),
        ("freellmapi", "gpt-6.2-astra"),
        ("freellmapi", "glm-5.3:free"),
        ("openrouter", "z-ai/glm-5.3:free"),
        ("nvidia", "moonshotai/kimi-k3.1-pro"),
        ("deepinfra", "Qwen/Qwen3-Coder-480B-A35B-Instruct-Turbo"),
        ("cloudflare", "@cf/qwen/qwen3.8-27b"),
        ("zai", "glm-4.7-flash"),
        ("cerebras", "qwen-3.8-27b"),
        ("groq", "openai/gpt-oss-120b"),
        ("gemini", "gemini-3.5-flash-lite"),
        ("gemini", "gemini-3.8-flash"),
        ("sambanova", "GLM-5.3"),
        ("openrouter", "nvidia/nemotron-3-ultra-550b-a55b:free"),
        ("huggingface", "Qwen/Qwen3-Coder-Next"),
        ("kilo", "nvidia/nemotron-3-ultra-550b-a55b:free"),
        ("ovh", "gemma-4-26b-a4b"),
        ("mistral", "devstral-2512"),
        ("openai", "gpt-5.4"),
    ],
    "website": [
        ("freellmapi", "auto:coding"),
        ("freellmapi", "gpt-6.2-astra"),
        ("openrouter", "z-ai/glm-5.3:free"),
        ("nvidia", "moonshotai/kimi-k3.1-pro"),
        ("deepinfra", "Qwen/Qwen3-Coder-480B-A35B-Instruct-Turbo"),
        ("cloudflare", "@cf/qwen/qwen3.8-27b"),
        ("gemini", "gemini-3.5-flash-lite"),
        ("gemini", "gemini-3.8-flash"),
        ("zai", "glm-4.7-flash"),
        ("cerebras", "qwen-3.8-27b"),
        ("groq", "openai/gpt-oss-120b"),
        ("openrouter", "nvidia/nemotron-3-ultra-550b-a55b:free"),
        ("kilo", "nvidia/nemotron-3-ultra-550b-a55b:free"),
        ("ovh", "gemma-4-26b-a4b"),
        ("mistral", "devstral-2512"),
        ("openai", "gpt-5.4"),
    ],
    "writing": [
        ("gemini", "gemini-3.5-flash-lite"),
        ("gemini", "gemini-3.8-flash"),
        ("freellmapi", "auto"),
        ("openrouter", "z-ai/glm-5.3:free"),
        ("nvidia", "moonshotai/kimi-k3.1-pro"),
        ("sambanova", "GLM-5.3"),
        ("groq", "llama-3.3-70b-versatile"),
        ("mistral", "mistral-large-latest"),
        ("openai", "gpt-5.4"),
    ],
    "quick_chat": [
        ("groq", "llama-3.1-8b-instant"),
        ("gemini", "gemini-3.5-flash-lite"),
        ("cerebras", "gpt-oss-120b"),
        ("freellmapi", "auto"),
        ("openrouter", "nvidia/nemotron-3.5-lightning:free"),
        ("zai", "glm-4.5-flash"),
        ("groq", "llama-3.3-70b-versatile"),
        ("mistral", "mistral-small-latest"),
    ],
    "research": [
        ("gemini", "gemini-3.5-flash-lite"),
        ("gemini", "gemini-3.8-flash"),
        ("freellmapi", "auto"),
        ("nvidia", "moonshotai/kimi-k3.1-pro"),
        ("openrouter", "z-ai/glm-5.3:free"),
        ("groq", "llama-3.3-70b-versatile"),
        ("sambanova", "GLM-5.3"),
        ("mistral", "mistral-large-latest"),
        ("openrouter", "nvidia/nemotron-3-ultra-550b-a55b:free"),
    ],
    "reasoning": [
        ("gemini", "gemini-3.5-flash-lite"),
        ("gemini", "gemini-3.8-flash"),
        ("freellmapi", "auto"),
        ("nvidia", "moonshotai/kimi-k3.1-pro"),
        ("openrouter", "z-ai/glm-5.3:free"),
        ("cerebras", "qwen-3.8-27b"),
        ("groq", "openai/gpt-oss-120b"),
        ("sambanova", "GLM-5.3"),
        ("mistral", "mistral-large-latest"),
    ],
    "vision": [
        ("gemini", "gemini-3.8-flash"),
        ("openrouter", "nvidia/nemotron-3.5-super-vl:free"),
        ("nvidia", "nvidia/nemotron-3.5-super-vl-120b-a12b"),
        ("zai", "glm-4.6v-flash"),
        ("cohere", "command-a-vision-07-2025"),
        ("groq", "meta-llama/llama-4-scout-17b-16e-instruct"),
        ("cloudflare", "@cf/google/gemma-4-26b-a4b-it"),
        ("freellmapi", "gemini-3.8-flash"),
        ("mistral", "pixtral-12b-2409"),
    ],
}

# Fallback order for providers not ranked by the task.
DEFAULT_PROVIDER_ORDER = (
    "freellmapi",
    "openrouter",
    "nvidia",
    "deepinfra",
    "cloudflare",
    "zai",
    "cerebras",
    "groq",
    "gemini",
    "sambanova",
    "cohere",
    "siliconflow",
    "mistral",
    "huggingface",
    "deepseek",
    "openai",
    "xai",
    "perplexity",
    "together",
    "anthropic",
    "kilo",
    "ovh",
    "pollinations",
    "aihorde",
)

_CODE_FENCE = re.compile(r"```|~~~")
_WEBSITE = re.compile(
    r"\b(website|web site|webpage|web page|landing page|homepage|home page|"
    r"web app|webapp|frontend|front-end|dashboard|portfolio site|shopify|"
    r"wordpress|html|css|tailwind|navbar|navigation bar|hero section|"
    r"responsive layout|ui design|storefront)\b",
    re.IGNORECASE,
)
_WEBSITE_BUILD = re.compile(
    r"\b(build|create|make|design|develop)\b.{0,40}\b(site|website|page|"
    r"app|landing|storefront|portfolio|homepage)\b",
    re.IGNORECASE,
)
_CODING = re.compile(
    r"\b(python|javascript|typescript|java|kotlin|swift|rust|golang|go lang|"
    r"c\+\+|c#|php|ruby|bash|shell script|sql|regex|code|coding|program|"
    r"function|method|class|module|script|algorithm|api|endpoint|database|"
    r"bug|debug|stack trace|error message|exception|compile|refactor|unit test|"
    r"react|vue|angular|node\.?js|django|flask|fastapi|express|pandas|numpy)\b",
    re.IGNORECASE,
)
_CODING_ACTION = re.compile(
    r"\b(write|fix|debug|refactor|review|explain|optimise|optimize|implement)\b"
    r".{0,40}\b(code|function|script|method|class|program|sql|query|regex|api)\b",
    re.IGNORECASE,
)
_WRITING = re.compile(
    r"\b(write|draft|compose|proofread|rewrite|rephrase|edit|translate|"
    r"email|letter|blog post|article|essay|story|poem|caption|headline|"
    r"newsletter|press release|cover letter|resume|speech|copy|paragraph|"
    r"tone|wording|summary|summarize|summarise|outline|announcement|post)\b",
    re.IGNORECASE,
)
_WRITING_ACTION = re.compile(
    r"\b(write|draft|compose|proofread|rewrite|rephrase|translate|polish|"
    r"tighten|improve)\b",
    re.IGNORECASE,
)
_RESEARCH = re.compile(
    r"\b(research|sources?|citations?|cite|references?|compare|comparison|"
    r"analy[sz]e|analysis|investigate|literature|survey|study|report on|"
    r"find information|look up|search|browse|latest|news|current|recent|"
    r"today|this week|this year|weather|pros and cons|market|competitor|"
    r"document|documents|pdf|transcript|deep dive|in depth|trends?|"
    r"statistics|data on|score|scores|won|winner|super bowl|stock price|"
    r"share price|price of|exchange rate|right now|last night|last year|"
    r"yesterday)\b",
    re.IGNORECASE,
)
_RESEARCH_ACTION = re.compile(
    r"\b(research|find|look up|search|browse|investigate|cite|citations?)\b",
    re.IGNORECASE,
)
_REASONING = re.compile(
    r"\b(math|maths|mathematics|calculate|solve|equation|algebra|calculus|"
    r"geometry|integral|derivative|probability|statistics|prove|proof|theorem|"
    r"logic|logical|puzzle|riddle|step by step|reasoning|reason through|"
    r"derive|root cause|trade-?off|optimise|optimize|why does|how many|"
    r"how much|percentage|percent|fraction|if all|if every|if some|"
    r"therefore|must be true|cannot be true|deduce|deduction|syllogism|"
    r"logic puzzle|odd one out|next number|which is (?:larger|bigger))\b|"
    r"\bare all\b",
    re.IGNORECASE,
)
_MATH_EXPRESSION = re.compile(
    r"(?:\d+(?:\.\d+)?\s*[+\-*/=^%]\s*\d+(?:\.\d+)?)|(?:\b\d+\s*%\s*of\s*\d+)"
)
_LONG_CONTEXT_WORDS = re.compile(r"\b(compare|summari[sz]e|analy[sz]e|review)\b", re.IGNORECASE)

_TIE_ORDER = (
    "website",
    "coding",
    "reasoning",
    "research",
    "writing",
    "quick_chat",
)


def _text_from_content(content: Any) -> str:
    try:
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            parts: list[str] = []
            for item in content:
                if isinstance(item, str):
                    parts.append(item)
                elif isinstance(item, Mapping):
                    if item.get("type") in {"text", "input_text"} and isinstance(item.get("text"), str):
                        parts.append(item["text"])
                    elif isinstance(item.get("content"), str):
                        parts.append(item["content"])
            return "\n".join(parts)
        if isinstance(content, Mapping):
            if isinstance(content.get("text"), str):
                return content["text"]
            if isinstance(content.get("content"), str):
                return content["content"]
    except Exception:
        return ""
    return ""


def _extract_text(messages: Any) -> tuple[str, str, bool]:
    """Return (last user text, all text, image seen) without raising."""
    try:
        if not isinstance(messages, Iterable) or isinstance(messages, (str, bytes, Mapping)):
            return "", "", False
        items = list(messages)
    except Exception:
        return "", "", False

    last_user = ""
    chunks: list[str] = []
    has_image = False
    for message in items:
        try:
            if not isinstance(message, Mapping):
                continue
            content = message.get("content")
            if isinstance(content, list):
                for block in content:
                    if isinstance(block, Mapping):
                        kind = str(block.get("type") or "")
                        if kind in {"image_url", "input_image", "image"}:
                            has_image = True
                        if kind == "image_url" and block.get("image_url"):
                            has_image = True
            text = _text_from_content(content)
            if text:
                chunks.append(text)
            if message.get("role") == "user" and text:
                last_user = text
            if message.get("image"):
                has_image = True
        except Exception:
            continue
    return last_user, "\n".join(chunks), has_image


def _decision(task: str, reason: str, scores: Mapping[str, int], started: float) -> dict[str, Any]:
    info = TASK_INFO.get(task) or TASK_INFO["quick_chat"]
    return {
        "task": task if task in TASKS else "quick_chat",
        "label": info["label"],
        "reason": reason,
        "scores": {key: int(value) for key, value in scores.items() if value > 0},
        "duration_ms": round(max(0.0, (time.perf_counter() - started) * 1000.0), 3),
    }


def _match_terms(pattern: re.Pattern[str], text: str) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    for match in pattern.finditer(text):
        value = match.group(0).lower()
        if value not in seen:
            seen.add(value)
            found.append(value)
    return found


def classify_task(
    messages: Any,
    *,
    has_image: bool = False,
    tools: bool = False,
    needs_tools: bool = False,
) -> dict[str, Any]:
    """Classify a request locally in a few milliseconds.

    Returns ``task``, ``label``, ``reason``, ``scores`` and ``duration_ms``.
    Never raises; any failure falls back to ``quick_chat``.
    """
    started = time.perf_counter()
    try:
        last_user, all_text, found_image = _extract_text(messages)
        if has_image or found_image:
            return _decision("vision", "image in the request", {"vision": 10}, started)

        text = (last_user or all_text or "").strip()
        lower = text.lower()
        if not text:
            return _decision("quick_chat", "no task signal; quick chat", {}, started)

        scores: dict[str, int] = defaultdict(int)
        reasons: dict[str, list[str]] = defaultdict(list)

        def add(task: str, points: int, reason: str) -> None:
            if points <= 0:
                return
            scores[task] += points
            if reason not in reasons[task]:
                reasons[task].append(reason)

        # Website building signals.
        if _WEBSITE_BUILD.search(lower):
            add("website", 7, "asked to build a site or page")
        site_terms = _match_terms(_WEBSITE, lower)
        if site_terms:
            add("website", min(len(site_terms) * 3, 9), f"web words: {', '.join(site_terms[:4])}")
        if _WEBSITE.search(lower) and ("html" in site_terms or "css" in site_terms or "tailwind" in site_terms):
            add("website", 2, "HTML or CSS")

        # Coding signals.
        if _CODE_FENCE.search(text):
            add("coding", 7, "code block")
        code_terms = _match_terms(_CODING, lower)
        if code_terms:
            add("coding", min(len(code_terms) * 2, 8), f"code words: {', '.join(code_terms[:4])}")
        if _CODING_ACTION.search(lower):
            add("coding", 4, "asked to work on code")

        # Writing signals.
        writing_terms = _match_terms(_WRITING, lower)
        if writing_terms:
            add("writing", min(len(writing_terms) * 2, 8), f"writing words: {', '.join(writing_terms[:4])}")
        if _WRITING_ACTION.search(lower):
            add("writing", 2, "asked to write or edit text")

        # Research and long context signals.
        research_terms = _match_terms(_RESEARCH, lower)
        if research_terms:
            add("research", min(len(research_terms) * 2, 8), f"research words: {', '.join(research_terms[:4])}")
        if _RESEARCH_ACTION.search(lower):
            add("research", 2, "asked to search or find information")
        if len(text) >= 1500:
            add("research", 4, "long message")
        if len(all_text) >= 6000:
            add("research", 3, "long conversation")
        if len(text) >= 500 and _LONG_CONTEXT_WORDS.search(lower):
            add("research", 2, "long text to work through")
        if needs_tools:
            add("research", 4, "tool use requested")
        elif tools and research_terms:
            add("research", 2, "tools available for current information")

        # Reasoning and math signals.
        reasoning_terms = _match_terms(_REASONING, lower)
        if reasoning_terms:
            add("reasoning", min(len(reasoning_terms) * 2, 8), f"reasoning words: {', '.join(reasoning_terms[:4])}")
        if _MATH_EXPRESSION.search(text):
            add("reasoning", 4, "math expression")

        best_task = "quick_chat"
        best_score = 0
        if scores:
            top = max(scores.values())
            if top >= 2:
                tied = [task for task, value in scores.items() if value == top]
                for candidate in _TIE_ORDER:
                    if candidate in tied:
                        best_task = candidate
                        break
                best_score = top
        if best_task == "quick_chat" or best_score < 2:
            return _decision("quick_chat", "no strong task signal; quick chat", scores, started)
        reason = reasons[best_task][0] if reasons[best_task] else TASK_INFO[best_task]["detail"]
        return _decision(best_task, reason, scores, started)
    except Exception:
        try:
            return _decision("quick_chat", "classifier fallback; quick chat", {}, started)
        except Exception:
            return {
                "task": "quick_chat",
                "label": "Quick chat",
                "reason": "classifier fallback; quick chat",
                "scores": {},
                "duration_ms": 0.0,
            }


def provider_task_order(task: str) -> list[str]:
    order: list[str] = []
    for provider, _model in TASK_PREFERENCES.get(task, []):
        if provider not in order:
            order.append(provider)
    for provider in DEFAULT_PROVIDER_ORDER:
        if provider not in order:
            order.append(provider)
    return order


def strategy_label(strategy: str) -> str:
    return STRATEGY_LABELS.get(strategy, strategy)

