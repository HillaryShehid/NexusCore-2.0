"""Prompts, HTML validation and metadata helpers for the websites builder.

The model returns one complete HTML document. This module keeps that contract
strict: no markdown wrappers, no partial sections and no unbounded output.
Design system rules live in ``site_design.py`` and are always attached as the
model context, so quality does not depend on the owner remembering to ask.
"""

from __future__ import annotations

import colorsys
import html as html_lib
import json
import re
from typing import Any, Final

from app.services.site_design import (
    DEFAULT_VIBE,
    SITE_REVIEW_RULES,
    VIBES,
    VIBE_LIMIT,
    WEBSITE_BUILDING_RULES,
    clean_vibe,
    vibe_directive,
    vibe_label,
)

PROMPT_LIMIT: Final = 4000
PRESET_LIMIT: Final = 60
SECTION_LIMIT: Final = 160
INSTRUCTION_LIMIT: Final = 1000
TITLE_LIMIT: Final = 120
HTML_LIMIT: Final = 250_000
AUDIT_TEXT_LIMIT: Final = 7000
SCREENSHOT_LIMIT: Final = 1_600_000
# A complete site HTML document can be several thousand tokens. Groq's
# gpt-oss models default to 1024 completion tokens when no limit is sent, so
# the builder asks for a full reply budget explicitly.
BUILD_MAX_TOKENS: Final = 32768

NO_PROVIDER_MESSAGE: Final = (
    "Nexus has no model configured yet. Add a provider key on NexusRoute, "
    "then try again."
)
INVALID_HTML_MESSAGE: Final = (
    "The model did not return a complete HTML page. Try again or reword the prompt."
)
EMPTY_REPLY_MESSAGE: Final = "The model returned no page. Try again."
TRUNCATED_REPLY_MESSAGE: Final = (
    "The model stopped at its output limit before finishing the page. Try again."
)
PROVIDER_FAILURE_MESSAGE: Final = (
    "Nexus could not get an answer from a model provider. Check NexusRoute and try again."
)

_START_PATTERN = re.compile(r"<!doctype\s+html\b|<html\b", re.IGNORECASE)
_END_PATTERN = re.compile(r"</html\s*>", re.IGNORECASE)
_TITLE_PATTERN = re.compile(r"<title\b[^>]*>(.*?)</title\s*>", re.IGNORECASE | re.DOTALL)
_STYLE_PATTERN = re.compile(r"<style\b[^>]*>(.*?)</style\s*>", re.IGNORECASE | re.DOTALL)
_SCRIPT_PATTERN = re.compile(r"<script\b[^>]*>(.*?)</script\s*>", re.IGNORECASE | re.DOTALL)
_HEX_COLOR_PATTERN = re.compile(r"#([0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b")
_EMOJI_PATTERN = re.compile(
    "[\U0001f000-\U0001faff\u2600-\u27bf\u2b50\u2b06\u2b07\u2194\u2195\u21a9\u21aa]"
)
_FILLER_PATTERN = re.compile(
    r"\blorem\s+ipsum\b|\bdolor\s+sit\s+amet\b|\byour\s+company\b"
    r"|\bplaceholder\s+text\b|\binsert\s+(?:your|a|the)\b",
    re.IGNORECASE,
)
_IMG_TAG_PATTERN = re.compile(r"<img\b[^>]*>", re.IGNORECASE | re.DOTALL)
_ALT_ATTR_PATTERN = re.compile(r"\balt\s*=", re.IGNORECASE)
_HREF_ANCHOR_PATTERN = re.compile(r'href\s*=\s*["\']#([^"\']*)["\']', re.IGNORECASE)
_ID_ATTR_PATTERN = re.compile(r'\bid\s*=\s*["\']([^"\']+)["\']', re.IGNORECASE)
_EXTERNAL_IMG_PATTERN = re.compile(
    r"<img\b[^>]*\bsrc\s*=\s*[\"']https?://|url\(\s*[\"']?https?://[^)]*\.(?:png|jpe?g|webp|gif|avif)",
    re.IGNORECASE,
)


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


def build_prompt(prompt: str, preset: str | None = None, vibe: str | None = None) -> str:
    cleaned_prompt = clean_prompt(prompt)
    preset_name = clean_preset(preset)
    vibe_name = clean_vibe(vibe)
    parts = [
        "Build a complete website from this brief.",
        f"Design vibe: {vibe_label(vibe_name)}\n{vibe_directive(vibe_name)}",
    ]
    if preset_name:
        parts.append(f"Style preset: {preset_name}")
    parts.append(f"Brief:\n{cleaned_prompt}")
    parts.append(
        "Plan quietly before writing code:\n"
        "- Brand name, audience and one-line promise.\n"
        "- Neutral base + one accent hex taken from the business (never purple or indigo).\n"
        "- One distinctive display Google Font + one body Google Font.\n"
        "- 5-8 sections, each with a different named layout from the section library.\n"
        "- Hero art approach: inline SVG, CSS art, typographic composition, or one procedural Three.js object.\n"
        "- 2-3 motion moments and the prefers-reduced-motion fallback."
    )
    parts.append(
        "Quality bar: real copy written for this business, a distinctive hero, asymmetric "
        "custom sections, one accent, crafted code-made art, hand-tuned motion and a clean "
        "phone layout at 390px. No repeated icon cards, no purple wash, no emoji, no filler. "
        "The page must still read with JavaScript disabled."
    )
    parts.append("Return only the complete HTML document.")
    return "\n\n".join(parts)


def revise_prompt(
    current_html: str,
    original_prompt: str,
    *,
    mode: str,
    section: str | None = None,
    instruction: str | None = None,
    vibe: str | None = None,
) -> str:
    cleaned_prompt = clean_prompt(original_prompt)
    vibe_name = clean_vibe(vibe)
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
            "Keep the site's design vibe and visual language. "
            "Return the complete updated HTML document, not only the section."
        )
    elif mode == "different":
        task = (
            "Make this site clearly different from the current version. Use a "
            "fresh layout, hero composition, art direction and copy, while keeping the "
            "same core business, purpose, key facts and design vibe from the original "
            "brief. Do not reuse the same section arrangements or card grid. "
            "Return the complete updated HTML document."
        )
    else:
        raise ValueError(
            "Choose whether to apply a change, redo one section or make the site different."
        )

    return (
        "You are updating an existing complete static website.\n\n"
        f"Original brief:\n{cleaned_prompt}\n\n"
        f"Design vibe: {vibe_label(vibe_name)}\n{vibe_directive(vibe_name)}\n\n"
        f"Current HTML:\n<current_site>\n{current_html}\n</current_site>\n\n"
        f"Task:\n{task}\n\n"
        "Follow every rule for a complete, self-contained HTML document. Return "
        "only the full updated HTML document."
    )


def review_prompt(
    current_html: str,
    original_prompt: str,
    audit_text: str,
    *,
    vibe: str | None = None,
    static_issues: list[str] | None = None,
    has_image: bool = False,
) -> str:
    cleaned_prompt = clean_prompt(original_prompt)
    vibe_name = clean_vibe(vibe)
    issues = "\n".join(f"- {item}" for item in (static_issues or []) if item)
    if not issues:
        issues = "- No extra static issues were found; judge the screenshots and audit for craft."
    image_note = (
        "Attached is ONE contact sheet made from real browser screenshots: desktop 1440px "
        "top and mid-page, and phone 390px top and mid-page. Look at it directly before "
        "deciding what to fix."
        if has_image
        else "Screenshots are not attached in this run. Use the browser audit and the HTML; "
        "be careful not to remove anything that already works."
    )
    return (
        "Review this generated website as a demanding design director before the owner "
        "sees it. Fix real weaknesses and return the complete polished HTML document.\n\n"
        f"Original brief:\n{cleaned_prompt}\n\n"
        f"Design vibe: {vibe_label(vibe_name)}\n{vibe_directive(vibe_name)}\n\n"
        f"{image_note}\n\n"
        f"Browser audit (1440px and 390px):\n<audit>\n{audit_text}\n</audit>\n\n"
        f"Static checks:\n{issues}\n\n"
        "Current HTML:\n<current_site>\n"
        f"{current_html}\n</current_site>\n\n"
        "Look for and fix: sideways scroll or overflowing elements, console errors, empty or "
        "invisible sections, missing sections from the brief, a weak or generic hero, tiny "
        "or default-looking display type, low contrast, repeated icon-card grids, lorem or "
        "filler copy, purple wash, emoji, missing alt text or focus styles, dead anchors, "
        "missing reduced-motion fallback, and anything in the screenshots that looks broken, "
        "cramped, empty or template-made. Keep real business details and working code. "
        "Do not shorten the site to hide problems. Make targeted improvements and return "
        "ONLY the complete corrected HTML document."
    )


def format_audit(audit: Any) -> str:
    """Turn a browser audit object into compact text for the review model."""
    if audit is None:
        return "No browser audit was provided."
    if isinstance(audit, str):
        text = audit
    else:
        try:
            text = json.dumps(audit, ensure_ascii=False, indent=1)
        except (TypeError, ValueError):
            text = str(audit)
    text = text.strip()
    if not text:
        return "No browser audit was provided."
    if len(text) > AUDIT_TEXT_LIMIT:
        return text[: AUDIT_TEXT_LIMIT - 20].rstrip() + "\n… (truncated)"
    return text


def _hex_hue_saturation(hex_value: str) -> tuple[float, float, float]:
    value = hex_value[1:]
    if len(value) == 3:
        value = "".join(char * 2 for char in value)
    red = int(value[0:2], 16) / 255.0
    green = int(value[2:4], 16) / 255.0
    blue = int(value[4:6], 16) / 255.0
    hue, lightness, saturation = colorsys.rgb_to_hls(red, green, blue)
    return hue * 360.0, saturation, lightness


def _visible_text(html: str) -> str:
    stripped = _SCRIPT_PATTERN.sub(" ", html)
    stripped = _STYLE_PATTERN.sub(" ", stripped)
    stripped = re.sub(r"<[^>]+>", " ", stripped)
    return " ".join(html_lib.unescape(stripped).split())


def html_quick_audit(html: str) -> list[str]:
    """Static checks that work without a browser.

    The frontend sends a real browser audit; these checks keep the backend
    review useful when no browser data arrives and feed the review model
    concrete, specific defects.
    """
    issues: list[str] = []
    document = html or ""
    if len(document) > 60_000:
        issues.append(
            f"Document is {len(document):,} characters; keep it under 60,000."
        )
    if not re.search(r'<meta[^>]+name=["\']viewport["\']', document, re.IGNORECASE):
        issues.append('Missing <meta name="viewport" content="width=device-width, initial-scale=1">.')
    if not _TITLE_PATTERN.search(document):
        issues.append("Missing a descriptive <title> for the business.")
    section_count = len(re.findall(r"<section\b", document, re.IGNORECASE))
    if section_count < 3:
        issues.append(
            f"Only {section_count} <section> element(s); the brief needs a fuller page with distinct sections."
        )

    styles = " ".join(_STYLE_PATTERN.findall(document))
    scripts = " ".join(_SCRIPT_PATTERN.findall(document))
    visible = _visible_text(document)

    if _FILLER_PATTERN.search(visible):
        issues.append("Placeholder or generic filler copy found; replace it with real business copy.")
    emoji = sorted(set(_EMOJI_PATTERN.findall(visible)))
    if emoji:
        issues.append(
            "Emoji found in the page: " + " ".join(emoji[:5]) + ". Use inline SVG icons or none."
        )

    purple: set[str] = set()
    for match in _HEX_COLOR_PATTERN.findall(styles + " " + document):
        hex_value = "#" + match.lower()
        hue, saturation, lightness = _hex_hue_saturation(hex_value)
        if 245 <= hue <= 305 and saturation >= 0.38 and 0.18 <= lightness <= 0.82:
            purple.add(hex_value)
    if len(purple) >= 2:
        issues.append(
            "Purple/indigo palette detected (" + ", ".join(sorted(purple)[:4]) + "); choose one accent from the brief instead."
        )

    uses_google_fonts = bool(re.search(r"fonts\.googleapis\.com|fonts\.googleusercontent", document, re.IGNORECASE))
    uses_font_face = bool(re.search(r"@font-face\b", styles, re.IGNORECASE))
    if not uses_google_fonts and not uses_font_face:
        issues.append("No display or body web font is loaded; the page falls back to system fonts.")

    if not re.search(r"prefers-reduced-motion", document, re.IGNORECASE):
        issues.append("No prefers-reduced-motion fallback found for animations.")
    if not re.search(r":focus-visible|:focus\b", styles, re.IGNORECASE):
        issues.append("No visible focus styles found for keyboard users.")

    images = _IMG_TAG_PATTERN.findall(document)
    missing_alt = sum(1 for tag in images if not _ALT_ATTR_PATTERN.search(tag))
    if missing_alt:
        issues.append(f"{missing_alt} <img> element(s) are missing an alt attribute.")
    if _EXTERNAL_IMG_PATTERN.search(document):
        issues.append("External image requests found; make the artwork inline or procedural.")

    ids = set(_ID_ATTR_PATTERN.findall(document))
    dead_anchors: list[str] = []
    for target in _HREF_ANCHOR_PATTERN.findall(document):
        if not target:
            dead_anchors.append("#")
        elif target not in ids:
            dead_anchors.append("#" + target)
    if dead_anchors:
        unique = sorted(set(dead_anchors))
        issues.append(
            "Anchor links point to missing ids: " + ", ".join(unique[:5]) + "."
        )

    if re.search(r"<canvas\b|three(?:\.min)?\.js|THREE\.", document, re.IGNORECASE):
        if not re.search(r"prefers-reduced-motion", document, re.IGNORECASE):
            issues.append("Canvas/3D exists without a reduced-motion still frame.")

    return issues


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


__all__ = [
    "AUDIT_TEXT_LIMIT",
    "BUILD_MAX_TOKENS",
    "DEFAULT_VIBE",
    "EMPTY_REPLY_MESSAGE",
    "HTML_LIMIT",
    "INSTRUCTION_LIMIT",
    "INVALID_HTML_MESSAGE",
    "NO_PROVIDER_MESSAGE",
    "PRESET_LIMIT",
    "PROMPT_LIMIT",
    "PROVIDER_FAILURE_MESSAGE",
    "SCREENSHOT_LIMIT",
    "SECTION_LIMIT",
    "SITE_REVIEW_RULES",
    "TITLE_LIMIT",
    "TRUNCATED_REPLY_MESSAGE",
    "VIBES",
    "VIBE_LIMIT",
    "WEBSITE_BUILDING_RULES",
    "build_prompt",
    "clean_instruction",
    "clean_preset",
    "clean_prompt",
    "clean_section",
    "clean_vibe",
    "extract_html",
    "extract_title",
    "fallback_title",
    "format_audit",
    "html_quick_audit",
    "provider_details",
    "provider_failure_message",
    "review_prompt",
    "revise_prompt",
    "vibe_directive",
    "vibe_label",
]
