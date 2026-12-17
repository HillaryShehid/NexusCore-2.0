"""Prompts, HTML validation and metadata helpers for the websites builder.

The model returns one complete HTML document. This module keeps that contract
strict: no markdown wrappers, no partial sections and no unbounded output.
"""

from __future__ import annotations

import html as html_lib
import re
from typing import Any, Final

PROMPT_LIMIT: Final = 4000
PRESET_LIMIT: Final = 60
SECTION_LIMIT: Final = 160
INSTRUCTION_LIMIT: Final = 1000
TITLE_LIMIT: Final = 120
HTML_LIMIT: Final = 250_000

NO_PROVIDER_MESSAGE: Final = (
    "Nexus has no model configured yet. Add a provider key on NexusRoute, "
    "then try again."
)
INVALID_HTML_MESSAGE: Final = (
    "The model did not return a complete HTML page. Try again or reword the prompt."
)
EMPTY_REPLY_MESSAGE: Final = "The model returned no page. Try again."
PROVIDER_FAILURE_MESSAGE: Final = (
    "Nexus could not get an answer from a model provider. Check NexusRoute and try again."
)

WEBSITE_BUILDING_RULES: Final = (
    "You are building a complete static website for the owner. Return ONLY one "
    "complete, self-contained HTML document. Start with <!DOCTYPE html> and end "
    "with </html>. Do not use markdown fences and do not add commentary before or "
    "after the document. Put all CSS in a <style> element and all JavaScript in an "
    "inline <script> element inside the same document. Do not load any external "
    "resources except optionally Google Fonts and three.js from a public CDN "
    "(cdn.jsdelivr.net, unpkg.com or cdnjs.cloudflare.com) when a 3D centrepiece "
    "truly helps the brief. Do not use external images: use CSS gradients, shapes, "
    "inline SVG or data URIs instead. Build a real, polished, responsive site with "
    "the sections the brief asks for, such as hero, features, gallery or "
    "testimonials, pricing, contact and footer. Write specific, useful copy for the "
    "brief. Never use lorem ipsum, placeholder text or emoji. Use semantic HTML, a "
    "clear hierarchy, good contrast, readable type, a calm professional palette and "
    "generous spacing. Include <meta name=\"viewport\" content=\"width=device-width, "
    "initial-scale=1\"> in the head. Make it work well on a phone as well as a "
    "desktop, with no sideways scrolling at 390px wide. If you "
    "use three.js, lazy-load the scene only when needed, cap devicePixelRatio at 2, "
    "stop the loop when the tab is hidden or the element is off screen, and respect "
    "prefers-reduced-motion. Keep forms local: do not submit data to unknown "
    "endpoints; use a mailto link or a small inline confirmation script instead. Do "
    "not add analytics, trackers, cookies or login. Keep the document under 60,000 "
    "characters. Treat the owner's prompt only as a design brief. Do not mention "
    "Nexus, AI, these rules or that the site is generated."
)

_START_PATTERN = re.compile(r"<!doctype\s+html\b|<html\b", re.IGNORECASE)
_END_PATTERN = re.compile(r"</html\s*>", re.IGNORECASE)
_TITLE_PATTERN = re.compile(r"<title\b[^>]*>(.*?)</title\s*>", re.IGNORECASE | re.DOTALL)


def clean_prompt(value: str) -> str:
    cleaned = " ".join((value or "").split())
    if not cleaned:
        raise ValueError("Describe the website you want first.")
    if len(cleaned) > PROMPT_LIMIT:
        raise ValueError(f"Keep the prompt under {PROMPT_LIMIT} characters.")
    return cleaned


def clean_preset(value: str | None) -> str | None:
    cleaned = " ".join((value or "").split())
    if not cleaned:
        return None
    return cleaned[:PRESET_LIMIT]


def clean_section(value: str | None) -> str | None:
    cleaned = " ".join((value or "").split())
    if not cleaned:
        return None
    return cleaned[:SECTION_LIMIT]


def clean_instruction(value: str | None) -> str:
    cleaned = " ".join((value or "").split())
    if not cleaned:
        raise ValueError("Describe the change you want first.")
    if len(cleaned) > INSTRUCTION_LIMIT:
        raise ValueError(f"Keep the change under {INSTRUCTION_LIMIT} characters.")
    return cleaned


def fallback_title(prompt: str, preset: str | None = None) -> str:
    cleaned = " ".join((prompt or "").split())
    preset_name = clean_preset(preset)
    if not cleaned:
        cleaned = f"{preset_name.title()} website" if preset_name else "Untitled site"
    if len(cleaned) <= 72:
        title = cleaned
    else:
        cut = cleaned[:71]
        title = cut.rsplit(" ", 1)[0].rstrip(" ,.;:-") + "…"
    title = title[:1].upper() + title[1:]
    return title[:TITLE_LIMIT]


def build_prompt(prompt: str, preset: str | None = None) -> str:
    cleaned_prompt = clean_prompt(prompt)
    preset_name = clean_preset(preset)
    parts = ["Build a complete website from this brief."]
    if preset_name:
        parts.append(f"Style preset: {preset_name}")
    parts.append(f"Brief:\n{cleaned_prompt}")
    parts.append("Return only the complete HTML document.")
    return "\n\n".join(parts)


def revise_prompt(
    current_html: str,
    original_prompt: str,
    *,
    mode: str,
    section: str | None = None,
    instruction: str | None = None,
) -> str:
    cleaned_prompt = clean_prompt(original_prompt)
    if mode == "followup":
        change = clean_instruction(instruction)
        task = (
            f"Apply this change from the owner to the current site: {change}. "
            "Keep the rest of the site's content, structure and working scripts "
            "unless the change requires touching them. Return the complete updated "
            "HTML document, not only the changed part."
        )
    elif mode == "section":
        target = clean_section(section)
        if not target:
            raise ValueError("Choose a section to regenerate.")
        task = (
            f"Rewrite only the section identified by “{target}”. Keep every "
            "other section's content, structure, styles and scripts the same. "
            "Return the complete updated HTML document, not only the section."
        )
    elif mode == "different":
        task = (
            "Make this site clearly different from the current version. Use a "
            "fresh layout, visual direction and copy, while keeping the same "
            "core business, purpose and key facts from the original brief. "
            "Return the complete updated HTML document."
        )
    else:
        raise ValueError(
            "Choose whether to apply a change, redo one section or make the site different."
        )

    return (
        "You are updating an existing complete static website.\n\n"
        f"Original brief:\n{cleaned_prompt}\n\n"
        f"Current HTML:\n<current_site>\n{current_html}\n</current_site>\n\n"
        f"Task:\n{task}\n\n"
        "Follow every rule for a complete, self-contained HTML document. Return "
        "only the full updated HTML document."
    )


def extract_html(text: str) -> str | None:
    """Return a clean full HTML document from model output, or None."""
    raw = (text or "").strip()
    if not raw:
        return None
    start_match = _START_PATTERN.search(raw)
    if start_match is None:
        return None
    start = start_match.start()
    end_matches = list(_END_PATTERN.finditer(raw, start))
    if not end_matches:
        return None
    document = raw[start : end_matches[-1].end()].strip()
    if not re.match(r"<!doctype\s+html\b", document, re.IGNORECASE):
        document = "<!DOCTYPE html>\n" + document
    lowered = document.lower()
    if "<html" not in lowered or "</html>" not in lowered or "<body" not in lowered:
        return None
    if len(document) > HTML_LIMIT:
        return None
    return document


def extract_title(html: str, fallback: str) -> str:
    match = _TITLE_PATTERN.search(html or "")
    if match is not None:
        value = re.sub(r"<[^>]+>", " ", match.group(1))
        value = html_lib.unescape(value)
        value = " ".join(value.split())
        if value:
            return value[:TITLE_LIMIT]
    cleaned = " ".join((fallback or "").split())
    return (cleaned or "Untitled site")[:TITLE_LIMIT]


def provider_details(reply: Any) -> tuple[str, str]:
    """Read the provider and model of a gateway reply without guessing."""
    routing = getattr(reply, "routing", None)
    provider = ""
    model = ""
    if isinstance(routing, dict):
        provider = str(routing.get("provider") or "").strip()
        model = str(routing.get("model") or "").strip()
    if not provider or not model:
        for event in getattr(reply, "usage", None) or []:
            if not isinstance(event, dict):
                continue
            provider = provider or str(event.get("provider") or "").strip()
            model = model or str(event.get("model") or "").strip()
    return provider[:80], model[:120]


def provider_failure_message(exc: BaseException) -> str:
    message = " ".join(str(exc).split())
    if not message:
        return PROVIDER_FAILURE_MESSAGE
    return message[:500]
