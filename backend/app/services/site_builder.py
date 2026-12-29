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
from collections import Counter
from html.parser import HTMLParser
from typing import Any, Final

from app.services.design_skill import design_skill_prompt
from app.services.design_taste import design_taste_prompt
from app.services.site_guide import guide_missing_reasons
from app.services.site_design import (
    APP_BUILDING_RULES,
    APP_REVIEW_RULES,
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
_RADIUS_DECL_PATTERN = re.compile(r"border(?:-[a-z]+)?-radius\s*:\s*([^;}{]+)", re.IGNORECASE)
_CSS_VAR_PATTERN = re.compile(r"var\(\s*(--[\w-]+)\s*(?:,\s*([^)]+))?\)")
_CSS_VAR_DEF_PATTERN = re.compile(r"(--[\w-]+)\s*:\s*([^;}{]+)")
_RADIUS_NUMBER_PATTERN = re.compile(r"(-?\d*\.?\d+)\s*(px|rem|em|vw|vh|%|pt)?", re.IGNORECASE)
_SVG_BLOCK_PATTERN = re.compile(r"<svg\b[^>]*>.*?</svg\s*>", re.IGNORECASE | re.DOTALL)
_NEXUS_TEAL_PATTERN = re.compile(
    r"#(?:5ff0d3|77f7dd|3ec8a5)\b"
    r"|rgba?\(\s*95\s*,\s*240\s*,\s*211\b"
    r"|\b95\s*,\s*240\s*,\s*211\b",
    re.IGNORECASE,
)
_TEST_EMAIL_PATTERN = re.compile(
    r"\b[A-Za-z0-9._%+-]+@(?:[A-Za-z0-9-]+\.)*test\b", re.IGNORECASE
)
_PLACEHOLDER_ART_PATTERN = re.compile(
    r"\bart\s+panel\s*:|\bimage\s+placeholder\b|\bplaceholder\s+image\b"
    r"|\bphoto\s+placeholder\b|\bartwork\s+placeholder\b",
    re.IGNORECASE,
)
_GLITCH_PATTERN = re.compile(
    r"\bdata-reveal\b|\bdata-count(?:er|up)?\b|\bdata-target\b|\bparallax\b",
    re.IGNORECASE,
)
_TEST_EMAIL_ANCHOR_PATTERN = re.compile(
    r"<a\b[^>]*href\s*=\s*[\"']mailto:[^\"']*@[^\"']*\.test[^\"']*[\"'][^>]*>.*?</a\s*>",
    re.IGNORECASE | re.DOTALL,
)
_VOID_TAGS: Final = frozenset(
    {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    }
)


class _SectionSkeletonParser(HTMLParser):
    """Collect a shallow structural signature for each top-level section."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.sections: list[tuple[str, ...]] = []
        self._stack: list[str] = []
        self._current: list[str] | None = None
        self._base_depth = 0

    def _record(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self._current is None or tag == "section":
            return
        level = len(self._stack) - self._base_depth + 1
        if level > 2 or len(self._current) >= 10:
            return
        classes = sorted(
            {
                token
                for key, value in attrs
                if key.lower() == "class" and value
                for token in value.split()
            }
        )[:3]
        suffix = "." + ".".join(classes) if classes else ""
        self._current.append(f"{level}:{tag}{suffix}")

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag == "section" and self._current is None:
            self._current = []
            self._stack.append(tag)
            self._base_depth = len(self._stack)
            return
        self._record(tag, attrs)
        if tag not in _VOID_TAGS:
            self._stack.append(tag)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in _VOID_TAGS:
            return
        if tag in self._stack:
            while self._stack:
                if self._stack.pop() == tag:
                    break
        if (
            tag == "section"
            and self._current is not None
            and len(self._stack) < self._base_depth
        ):
            self.sections.append(tuple(self._current[:10]))
            self._current = None
            self._base_depth = 0


APP_KIND_WORDS = re.compile(
    r"\b(?:apps?|web\s*apps?|applications?|tools?|dashboards?|portals?|calculators?"
    r"|trackers?|planners?|inventory|kanban|task\s+boards?|booking\s+systems?"
    r"|schedulers?|crm)\b",
    re.IGNORECASE,
)
_FORM_WORD = re.compile(r"\bforms?\b", re.IGNORECASE)
_SITE_WORDS = re.compile(
    r"\b(?:websites?|web\s+sites?|landing\s+pages?|web\s+pages?|homepages?"
    r"|portfolios?|brochures?)\b",
    re.IGNORECASE,
)


def clean_kind(value: str | None) -> str:
    """Return 'app' or 'site'; unknown or empty values default to 'site'."""
    cleaned = " ".join((value or "").split()).lower()[:20]
    return "app" if cleaned in {"app", "apps", "application", "web app"} else "site"


def detect_kind(prompt: str | None) -> str:
    """Detect an app request from plain words in the prompt."""
    text = " ".join((prompt or "").split())
    if not text:
        return "site"
    if APP_KIND_WORDS.search(text):
        return "app"
    if _FORM_WORD.search(text) and not _SITE_WORDS.search(text):
        return "app"
    return "site"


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


def fallback_title(
    prompt: str, preset: str | None = None, kind: str | None = "site"
) -> str:
    cleaned = " ".join((prompt or "").split())
    preset_name = clean_preset(preset)
    is_app = clean_kind(kind) == "app"
    if not cleaned:
        if preset_name:
            cleaned = f"{preset_name.title()} {'app' if is_app else 'website'}"
        else:
            cleaned = "Untitled app" if is_app else "Untitled site"
    if len(cleaned) <= 72:
        title = cleaned
    else:
        cut = cleaned[:71]
        title = cut.rsplit(" ", 1)[0].rstrip(" ,.;:-") + "…"
    title = title[:1].upper() + title[1:]
    return title[:TITLE_LIMIT]


def _lesson_block(lessons: list[dict[str, Any]] | None) -> str:
    lines: list[str] = []
    for row in (lessons or [])[:8]:
        text = " ".join(str(row.get("lesson") or "").split())
        if text:
            lines.append(f"- {text[:240]}")
    if not lines:
        return ""
    return "Lessons from rejected sites and past runs (do not repeat these mistakes):\n" + "\n".join(
        lines
    )


def _build_app_prompt(
    prompt: str,
    preset: str | None,
    vibe: str | None,
    lessons: list[dict[str, Any]] | None = None,
) -> str:
    cleaned_prompt = clean_prompt(prompt)
    preset_name = clean_preset(preset)
    vibe_name = clean_vibe(vibe)
    parts = [
        "Build a complete working single-page web app from this brief. This is an app, not a marketing landing page.",
        f"Design vibe: {vibe_label(vibe_name)}\n{vibe_directive(vibe_name)}",
    ]
    if preset_name:
        parts.append(f"App preset: {preset_name}")
    parts.append(f"Brief:\n{cleaned_prompt}")
    lesson_text = _lesson_block(lessons)
    if lesson_text:
        parts.append(lesson_text)
    parts.append(
        "Plan quietly before writing code:\n"
        "- App type, brand name, audience and the one job the app does. Open directly into the working tool, not a sales hero.\n"
        "- Clean app shell: compact sidebar or topbar with real SVG icon nav, status/account chip, and a main workspace of rounded cards, tables, boards or panels.\n"
        "- Phone layout: hide the sidebar by default at 390px with a media query placed after the base sidebar rule, use a sticky top bar with an icon-only menu button (aria-label + aria-expanded), open the sidebar as an off-canvas overlay with a Close button and backdrop, and close it on nav clicks. Never stack a full-height sidebar above the app on a phone.\n"
        "- Palette: teal primary #5ff0d3 with small violet accents (#a78bfa or #8b5cf6), deep ink or warm off-white neutrals, tinted surfaces. Never a purple wash.\n"
        "- Rounded scale: 20-28px cards, 12-16px controls, pill buttons and labels; no sharp 0-4px main surfaces.\n"
        "- One distinctive display Google Font + one clean body Google Font.\n"
        "- Realistic sample data and useful defaults so the app looks alive on first load.\n"
        "- Working state in JS: every button, tab, filter, toggle, calculator input and form submit changes state or content. No dead buttons or dead links.\n"
        "- Forms call preventDefault, validate fields and show inline confirmation or errors. localStorage is wrapped in try/catch with an in-memory fallback.\n"
        "- Motion where it helps (entrance fades, hover lifts, count-ups, toasts, progress bars) plus prefers-reduced-motion.\n"
        "- Accessible labels, aria states, visible :focus-visible styles, responsive 1440px and 390px with no sideways scroll.\n"
        "- Full finish: 12,000-28,000 characters of HTML/CSS/JS under 60,000 characters. Do not stop at a thin sketch."
    )
    parts.append(
        "App bar: polished product UI with rounded shapes, teal primary #5ff0d3 and small violet accents, "
        "real inline SVG icons, no emoji, no filler, no external images or network calls, and zero console errors. "
        "Every control must actually work. Return only the complete HTML document."
    )
    parts.append(design_skill_prompt())
    parts.append(design_taste_prompt())
    return "\n\n".join(parts)


def build_prompt(
    prompt: str,
    preset: str | None = None,
    vibe: str | None = None,
    kind: str | None = "site",
    lessons: list[dict[str, Any]] | None = None,
) -> str:
    if clean_kind(kind) == "app":
        return _build_app_prompt(prompt, preset, vibe, lessons)
    cleaned_prompt = clean_prompt(prompt)
    preset_name = clean_preset(preset)
    vibe_name = clean_vibe(vibe)
    parts = [
        "Build a live 3D website from this brief. Follow the owner's live 3D guide in the system rules exactly.",
        f"Design vibe: {vibe_label(vibe_name)}",
        "Use the vibe only as a loose mood note. It must never override the live 3D guide, the 3D scene, the scroll camera or the guide check.",
    ]
    if preset_name:
        parts.append(
            f"Optional starting point: {preset_name}. Use it only as a loose idea and never copy a template. "
            "Replace it completely with original code, geometry, copy and layout. The live 3D guide check still applies."
        )
    parts.append(f"Brief:\n{cleaned_prompt}")
    lesson_text = _lesson_block(lessons)
    if lesson_text:
        parts.append(lesson_text)
    parts.append(
        "Plan quietly before writing code:\n"
        "- One object and one visitor verb, with real millimetre parts.\n"
        "- One fixed full-screen three.js canvas behind the story and six sticky beats in order: id=\"hero\", id=\"close-up\", id=\"apart\", id=\"around\", id=\"rebuild\", id=\"outro\".\n"
        "- Procedural beveled geometry, two MeshPhysicalMaterial looks per part (satin face, polished edge), PMREM studio with softbox and strip lights, environment rotated by the cursor.\n"
        "- Scroll cue camera, staggered exploded view, two-column callouts with leader lines, blueprint toggle, hold interaction with progress ring and Web Audio sound.\n"
        "- Post chain with bloom, ACES and grain; pixel ratio cap 1.75 with adaptive quality and shader compile behind the loader.\n"
        "- Fluid clamp() type, readable line-height, generous spacing, rounded shapes everywhere, overflow-x: clip, at most two web fonts.\n"
        "- No video or downloaded models, no loud sci-fi, no glitch/count-up/parallax motion, no 'built in Toronto' style copy, no placeholder copy, no .test emails, no fake forms, no emoji.\n"
        "- Real contact details from the brief, legal pages from the launch rules, and readable content when JavaScript is disabled.\n"
        "- Full finish: a complete live 3D site under 60,000 characters, not a thin sketch."
    )
    parts.append(
        "Quality bar: a live 3D object built from code, lit like a photo studio and directed by the scroll. "
        "Every part of the live 3D guide must be present. No template copy, no baked static page, no stock starter. "
        "Return only the complete HTML document."
    )
    parts.append(design_skill_prompt())
    parts.append(design_taste_prompt())
    return "\n\n".join(parts)


def _revise_app_prompt(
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
            f"Apply this change from the owner to the current app: {change}. "
            "Keep the rest of the app's features, working controls, state, sample data, "
            "rounded visual language and scripts unless the change requires touching them. "
            "Return the complete updated HTML document, not only the changed part."
        )
    elif mode == "section":
        target = clean_section(section)
        if not target:
            raise ValueError("Choose a section to regenerate.")
        task = (
            f"Rewrite only the app view or panel identified by “{target}”. Keep every "
            "other view, working control, state handler and script the same. Make the "
            "view polished and useful, never a plain block stack. Return the complete "
            "updated HTML document, not only the panel."
        )
    elif mode == "different":
        task = (
            "Make this app clearly different and more polished than the current version. "
            "Use a fresh visual concept, app shell, layout and sample data presentation, "
            "while keeping the same core purpose, features, working controls and design "
            "vibe from the original brief. Every button, tab, form and calculator must "
            "still work. Return the complete updated HTML document."
        )
    else:
        raise ValueError(
            "Choose whether to apply a change, redo one section or make the app different."
        )
    return (
        "You are updating an existing complete single-page web app.\n\n"
        f"Original brief:\n{cleaned_prompt}\n\n"
        f"Design vibe: {vibe_label(vibe_name)}\n{vibe_directive(vibe_name)}\n\n"
        f"Current HTML:\n<current_app>\n{current_html}\n</current_app>\n\n"
        f"Task:\n{task}\n\n"
        "Follow every rule for a complete, self-contained HTML app document. Return "
        "only the full updated HTML document.\n\n"
        f"{design_taste_prompt()}"
    )


def revise_prompt(
    current_html: str,
    original_prompt: str,
    *,
    mode: str,
    section: str | None = None,
    instruction: str | None = None,
    vibe: str | None = None,
    kind: str | None = "site",
) -> str:
    if clean_kind(kind) == "app":
        return _revise_app_prompt(
            current_html,
            original_prompt,
            mode=mode,
            section=section,
            instruction=instruction,
            vibe=vibe,
        )
    cleaned_prompt = clean_prompt(original_prompt)
    vibe_name = clean_vibe(vibe)
    if mode == "followup":
        change = clean_instruction(instruction)
        task = (
            f"Apply this change from the owner to the current site: {change}. "
            "Keep the rest of the site's content, live 3D scene, fixed canvas, scroll camera, "
            "exploded view, studio lighting, physical materials, callouts, blueprint toggle, "
            "hold interaction, Web Audio, post chain, rounded visual language and working scripts "
            "unless the change requires touching them. Never add Nexus teal, loud sci-fi, "
            "[data-reveal], count-ups, parallax, placeholder labels, `.test` emails, fake forms "
            "or template copy. Return the complete updated HTML document, not only the changed part."
        )
    elif mode == "section":
        target = clean_section(section)
        if not target:
            raise ValueError("Choose a section to regenerate.")
        task = (
            f"Rewrite only the section identified by “{target}”. Keep every "
            "other section's content, live 3D scene, scroll camera, studio lighting, physical "
            "materials, rounded shape language and working scripts the same. Make the section "
            "art-directed, distinct and on the live 3D guide, never a plain block stack. Never "
            "add Nexus teal, loud sci-fi, reveal/count-up/parallax motion, placeholder labels, "
            "`.test` emails, fake forms or template copy. "
            "Return the complete updated HTML document, not only the section."
        )
    elif mode == "different":
        task = (
            "Make this site clearly different, original and more polished than the current "
            "version. Replace any template or preset copy completely. Build a fresh live 3D "
            "object from code, studio lighting, physical materials, scroll cue camera and story "
            "sections that follow the live 3D guide, while keeping the same core business, "
            "purpose, key facts, real contact details and legal pages from the original brief. "
            "Do not reuse the same section skeletons, object or card grid. Never add Nexus teal, "
            "loud sci-fi, reveal/count-up/parallax motion, placeholder labels, `.test` emails "
            "or fake forms. Return the complete updated HTML document."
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
        "Follow every rule in the live 3D guide for a complete, self-contained HTML document. "
        "Return only the full updated HTML document.\n\n"
        f"{design_taste_prompt()}"
    )


def _review_app_prompt(
    current_html: str,
    original_prompt: str,
    audit_text: str,
    *,
    vibe: str | None = None,
    static_issues: list[str] | None = None,
    has_image: bool = False,
    second_pass: bool = False,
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
        "Review this generated single-page app as a product designer and QA engineer before "
        "the owner sees it. Fix real weaknesses and return the complete polished HTML "
        "document.\n\n"
        f"{design_skill_prompt()}\n\n"
        f"{design_taste_prompt()}\n\n"
        f"Original brief:\n{cleaned_prompt}\n\n"
        f"Design vibe: {vibe_label(vibe_name)}\n{vibe_directive(vibe_name)}\n\n"
        f"{image_note}\n\n"
        f"Browser audit (1440px and 390px, including control tests):\n<audit>\n{audit_text}\n</audit>\n\n"
        f"Static checks:\n{issues}\n\n"
        + (
            "SECOND PASS - THE FIRST REVIEW LEFT APP-BAR GAPS:\n"
            "The previous review pass did not clear the static checks listed above. "
            "Fix every one of them in this pass instead of only tweaking colours or copy: "
            "if the app is thin, rebuild it at 12,000-28,000 characters with a clean app "
            "shell, working controls, sample data, rounded surfaces, teal primary #5ff0d3 "
            "with small violet accents, real SVG icons, motion and focus styles; keep all "
            "real features and return the complete polished HTML under 60,000 characters.\n\n"
            if second_pass
            else ""
        )
        + "Current HTML:\n<current_app>\n"
        f"{current_html}\n</current_app>\n\n"
        "App bar: this must feel like a polished product, not a marketing page or a plain "
        "wireframe. Clean app layout (sidebar/topbar plus card grid), rounded shapes, teal "
        "primary #5ff0d3 with small violet accents, real inline SVG icons, no emoji, no "
        "filler, and every control actually working. Judge the screenshots harshly. If the "
        "app looks bland, cramped, empty or broken, rework it substantially before returning "
        "it. Never return the current HTML unchanged when the static checks report a thin "
        "draft, missing interactive controls, no working JavaScript, almost no rounded "
        "corners, no motion, missing teal accent or missing SVG icons.\n\n"
        "Before returning, verify the new HTML meets the full delivery bar: 12,000-28,000 "
        "characters, a clean app shell, working buttons/tabs/forms/calculators, state that "
        "changes visibly, localStorage wrapped in try/catch with an in-memory fallback, "
        "rounded surfaces, teal primary #5ff0d3 with small violet accents, real SVG icons, "
        "motion with prefers-reduced-motion, visible :focus-visible styles and accessible "
        "labels.\n\n"
        "Look for and fix: dead buttons or dead forms that did not change state, dead links, "
        "console errors, sideways scroll or overflowing elements, a phone layout where the "
        "sidebar stacks above the app or the menu will not open/close, missing aria-label on "
        "icon-only buttons, missing labels, low contrast, missing focus styles, missing "
        "reduced-motion fallback, emoji, filler copy, "
        "missing teal accent, missing SVG icons, external images or network calls, and "
        "anything in the screenshots that looks broken, cramped, empty, bland or template-made. "
        "Keep real features, sample data and working code. Do not shorten the app to hide "
        "problems. Return ONLY the complete corrected HTML document."
    )


def review_prompt(
    current_html: str,
    original_prompt: str,
    audit_text: str,
    *,
    vibe: str | None = None,
    static_issues: list[str] | None = None,
    has_image: bool = False,
    second_pass: bool = False,
    kind: str | None = "site",
) -> str:
    if clean_kind(kind) == "app":
        return _review_app_prompt(
            current_html,
            original_prompt,
            audit_text,
            vibe=vibe,
            static_issues=static_issues,
            has_image=has_image,
            second_pass=second_pass,
        )
    cleaned_prompt = clean_prompt(original_prompt)
    vibe_name = clean_vibe(vibe)
    issues = "\n".join(f"- {item}" for item in (static_issues or []) if item)
    if not issues:
        issues = "- No extra static issues were found; judge the guide and the screenshots for craft."
    image_note = (
        "Attached is ONE contact sheet made from real browser screenshots: desktop 1440px "
        "top and mid-page, and phone 390px top and mid-page. Look at it directly before "
        "deciding what to fix."
        if has_image
        else "Screenshots are not attached in this run. Use the browser audit and the HTML; "
        "be careful not to remove anything that already works."
    )
    return (
        "Review this live 3D website against the owner's live 3D guide before the owner sees it. "
        "Fix real weaknesses and every missing guide item, then return the complete polished HTML "
        "document.\n\n"
        f"{design_skill_prompt()}\n\n"
        f"{design_taste_prompt()}\n\n"
        f"Original brief:\n{cleaned_prompt}\n\n"
        f"Design vibe: {vibe_label(vibe_name)}\n\n"
        f"{image_note}\n\n"
        f"Browser audit (1440px and 390px):\n<audit>\n{audit_text}\n</audit>\n\n"
        f"Static checks and live 3D guide gaps:\n{issues}\n\n"
        + (
            "SECOND PASS - THE PREVIOUS REVIEW LEFT GUIDE OR QUALITY GAPS:\n"
            "Fix every gap listed above instead of only tweaking colour or copy: keep the real "
            "three.js or WebGL scene, fixed canvas, procedural beveled geometry, physical "
            "materials, PMREM studio lighting, scroll-driven camera, exploded view, callouts, "
            "blueprint toggle, hold interaction with Web Audio, post chain, adaptive quality, "
            "fluid clamp() type, generous spacing, rounded shapes and legal pages. Never remove "
            "the 3D scene or guide features to simplify the page. Return the complete HTML under "
            "60,000 characters.\n\n"
            if second_pass
            else ""
        )
        + "Current HTML:\n<current_site>\n"
        f"{current_html}\n</current_site>\n\n"
        "Judge the page against every step of the live 3D guide: one object with one verb; "
        "fixed full-screen canvas behind the story with overflow-x: clip; procedural beveled "
        "geometry in real millimetres; MeshPhysicalMaterial with satin face and polished edge; "
        "PMREM studio with softbox and strip lights; environment rotated by cursor; scroll cues "
        "moving the camera through hero, close-up, apart, around, rebuild and outro; staggered "
        "exploded view; two-column callouts with leader lines; blueprint toggle; hold interaction "
        "with progress ring and Web Audio; bloom, ACES and grain; pixel ratio cap 1.75 with "
        "adaptive quality and shader compile behind the loader.\n\n"
        "Look for and fix: missing or fake 3D scene; video or downloaded models; missing story "
        "sections; missing studio lighting or physical finishes; missing scroll cue camera; "
        "missing exploded view, callouts, blueprint toggle, hold interaction or audio; missing "
        "post chain or adaptive quality; sharp corners; broken type or spacing; Nexus brand teal; "
        "loud sci-fi look; glitch motion, [data-reveal] fades, count-ups, parallax or marquees; "
        "'built in Toronto' style copy; .test emails, placeholder copy, fake forms, emoji, missing "
        "alt text, dead anchors, sideways scroll, clipped controls, low contrast, console errors; "
        "and anything in the screenshots that looks broken, cramped, empty or template-made.\n\n"
        "Every image needs useful alt text. Content must read with JavaScript disabled. Keep the "
        "real business facts, legal pages and contact details. Do not shorten the site to hide "
        "problems. Return ONLY the complete corrected HTML document."
    )

    # The old static/photo-led site review prompt is kept below as dead reference.
    cleaned_prompt = clean_prompt(original_prompt)
    vibe_name = clean_vibe(vibe)
    issues = "\n".join(f"- {item}" for item in (static_issues or []) if item)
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
        "Review this generated website as an award-winning design director before the "
        "owner sees it. Fix real weaknesses and return the complete polished HTML "
        "document.\n\n"
        f"Original brief:\n{cleaned_prompt}\n\n"
        f"Design vibe: {vibe_label(vibe_name)}\n{vibe_directive(vibe_name)}\n\n"
        f"{image_note}\n\n"
        f"Browser audit (1440px and 390px):\n<audit>\n{audit_text}\n</audit>\n\n"
        f"Static checks:\n{issues}\n\n"
        + (
            "SECOND PASS - THE FIRST REVIEW LEFT QUALITY BAR GAPS:\n"
            "The previous review pass did not clear the static checks listed above. "
            "Fix every one of them in this pass instead of only tweaking colours or copy: "
            "if the page is thin, rebuild it at 14,000-30,000 characters with 5+ varied "
            "sections, real generated photo slots, gradients, rounded surfaces, calm hover "
            "states, focus styles and reduced-motion support; keep all real business content "
            "and return the complete polished HTML under 60,000 characters.\n\n"
            if second_pass
            else ""
        )
        + "Current HTML:\n<current_site>\n"
        f"{current_html}\n</current_site>\n\n"
        "Quality bar: this must feel like a calm, photo-led local-business website with "
        "rounded shapes, a business-specific palette, a real hero photo or confident "
        "typographic composition, and varied layouts, not a clean starter. Judge the "
        "screenshots harshly. If the page looks bland, template-like, like flat stacked "
        "text blocks, mostly sharp corners, or lacks a real photo or confident visual, "
        "rework the design substantially before returning it; do not just tweak copy or "
        "colours. Never return the current HTML unchanged when the static checks report "
        "almost no rounded corners, no real visual artwork, a thin draft, repeated section "
        "layouts, Nexus teal, glitch motion, placeholder labels, test emails, a local-only "
        "form, or no real photos.\n\n"
        "Before returning, verify the new HTML meets the full delivery bar: 14,000-30,000 "
        "characters, 5+ sections with distinct layouts, real generated photos or a confident "
        "typographic/colour hero composition, 3+ CSS gradients, 3+ rounded surfaces, final "
        "numbers shown plainly, visible :focus-visible styles and a prefers-reduced-motion "
        "fallback. If the current HTML is a thin 7,000-11,000 character draft, rebuild it "
        "around a stronger concept and hero composition while preserving every real business "
        "fact and service.\n\n"
        "Look for and fix: Nexus brand teal (#5ff0d3, #77f7dd, #3ec8a5, rgba(95,240,211,...)) "
        "anywhere in CSS, gradients or SVG; [data-reveal] fades, IntersectionObserver "
        "reveals, count-ups, scroll parallax or marquees; 'Art panel:' or other placeholder "
        "labels; crude hand-drawn SVG scenes of food, loaves, rooms, people or maps; any "
        ".test email, mailto to a test address, test person name or fake contact; any "
        "<form> or fake submit; sideways scroll or overflowing elements; console errors; "
        "empty or invisible sections; missing sections from the brief; a weak text-only "
        "hero; tiny or default-looking display type; low contrast; repeated icon-card grids; "
        "repeated plain section skeletons; lorem or filler copy; purple wash; emoji; missing "
        "alt text or focus styles; dead anchors; missing reduced-motion fallback; an "
        "empty-looking or clipped header CTA (check button text colour and CSS specificity); "
        "clipped controls at 390px; and anything in the screenshots that looks broken, "
        "cramped, empty, bland or template-made. "
        "Phone overflow and low-contrast text are release blockers: if the audit reports "
        "sideways scroll, find the exact wide element (flex/grid min-content, fixed widths, "
        "absolute floating cards, SVG width) and fix it with min-width: 0, max-width: 100%, "
        "wrapping and a mobile media query. If low contrast is reported, set explicit light "
        "text colours on dark sections and dark text on light sections. "
        "Keep real business details and working code. Do not shorten the site to hide "
        "problems. Return ONLY the complete corrected HTML document."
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


def nexus_teal_in_html(html: str) -> bool:
    """True when HTML contains Nexus brand teal colours."""
    return bool(_NEXUS_TEAL_PATTERN.search(html or ""))


def business_accent_for(prompt: str | None) -> tuple[str, str, str]:
    """Pick a safe fallback accent from the business words in the brief."""
    text = " ".join((prompt or "").lower().split())
    if re.search(
        r"\b(?:bakery|bake|bread|sourdough|pastr|patisserie|cafe|coffee|restaurant"
        r"|catering|food|caterer|bistro|kitchen|chocolate|pizza|deli|brunch)\b",
        text,
    ):
        return "#b5653d", "#9a5231", "#8c4a2a"
    if re.search(
        r"\b(?:law|legal|account|finance|bookkeep|insurance|consult|architect)\b", text
    ):
        return "#1f3a5f", "#162c49", "#2a4a73"
    if re.search(
        r"\b(?:garden|florist|flower|plant|landscap|farm|nursery|organic|wellness)\b",
        text,
    ):
        return "#5b6f3a", "#47592c", "#6f844a"
    if re.search(r"\b(?:salon|barber|beauty|spa|nail|hair|studio|boutique)\b", text):
        return "#9c4f5f", "#7f3e4d", "#b05f70"
    return "#b5653d", "#9a5231", "#8c4a2a"


def remove_nexus_teal(html: str, prompt: str | None = "") -> str:
    """Replace Nexus brand teal with a business-world accent from the brief."""
    document = html or ""
    if not _NEXUS_TEAL_PATTERN.search(document):
        return document
    accent, hover, deep = business_accent_for(prompt)
    red, green, blue = (int(accent[i : i + 2], 16) for i in (1, 3, 5))
    document = re.sub(r"#5ff0d3\b", accent, document, flags=re.IGNORECASE)
    document = re.sub(r"#77f7dd\b", hover, document, flags=re.IGNORECASE)
    document = re.sub(r"#3ec8a5\b", deep, document, flags=re.IGNORECASE)
    document = re.sub(
        r"rgba?\(\s*95\s*,\s*240\s*,\s*211\s*,\s*([0-9.]+)\s*\)",
        lambda match: f"rgba({red}, {green}, {blue}, {match.group(1)})",
        document,
        flags=re.IGNORECASE,
    )
    document = re.sub(
        r"rgba?\(\s*95\s*,\s*240\s*,\s*211\s*\)",
        f"rgb({red}, {green}, {blue})",
        document,
        flags=re.IGNORECASE,
    )
    return document


def strip_test_emails_from_text(text: str) -> str:
    """Remove `.test` email addresses from a prompt before it reaches a model."""
    value = _TEST_EMAIL_PATTERN.sub("", text or "")
    value = re.sub(r"\s*,\s*,+", ", ", value)
    value = re.sub(r"\(\s*,\s*", "(", value)
    value = re.sub(r"\(\s*\)", "", value)
    return " ".join(value.split())


def remove_test_emails(html: str) -> str:
    """Strip `.test` emails and mailto links from generated site HTML."""
    document = _TEST_EMAIL_ANCHOR_PATTERN.sub("", html or "")
    document = _TEST_EMAIL_PATTERN.sub("", document)
    document = re.sub(
        r"<p\b[^>]*>\s*(?:<strong>)?\s*Email\s*:?\s*(?:</strong>)?\s*</p\s*>",
        "",
        document,
        flags=re.IGNORECASE,
    )
    return document


def sanitize_site_html(html: str, prompt: str | None = "") -> str:
    """Guarantee client sites never carry Nexus teal or `.test` emails."""
    return remove_test_emails(remove_nexus_teal(html, prompt))


def _resolve_css_vars(css: str) -> str:
    """Resolve simple custom properties so radius checks see their real size."""
    values: dict[str, str] = {}
    for match in _CSS_VAR_DEF_PATTERN.finditer(css):
        values.setdefault(match.group(1), match.group(2).strip())
    if not values:
        return css
    resolved = css
    for _ in range(3):
        changed = False

        def replace(match: re.Match[str]) -> str:
            nonlocal changed
            name = match.group(1)
            fallback = match.group(2) or match.group(0)
            replacement = values.get(name, fallback)
            if replacement != match.group(0):
                changed = True
            return replacement

        resolved = _CSS_VAR_PATTERN.sub(replace, resolved)
        if not changed:
            break
    return resolved


def _radius_audit(styles: str) -> tuple[int, int, float]:
    """Count meaningful rounded surfaces and the largest corner radius."""
    declarations = _RADIUS_DECL_PATTERN.findall(_resolve_css_vars(styles))
    rounded_uses = 0
    large_uses = 0
    max_px = 0.0
    for value in declarations:
        is_rounded = False
        is_large = False
        for number, unit in _RADIUS_NUMBER_PATTERN.findall(value):
            try:
                size = float(number)
            except ValueError:
                continue
            if size <= 0:
                continue
            suffix = (unit or "").lower()
            if suffix == "%":
                # Percent radii are usually circles/pills; count them as rounded
                # but require a real large surface radius somewhere on the page.
                is_rounded = is_rounded or size >= 20
                continue
            if suffix in ("rem", "em"):
                px_value = size * 16.0
            elif suffix == "vw":
                px_value = size * 14.4
            elif suffix == "vh":
                px_value = size * 9.0
            elif suffix == "pt":
                px_value = size * 1.333
            else:
                px_value = size
            px_value = min(px_value, 999.0)
            if px_value > max_px:
                max_px = px_value
            if px_value >= 8:
                is_rounded = True
            if px_value >= 16:
                is_large = True
        if is_rounded:
            rounded_uses += 1
        if is_large:
            large_uses += 1
    return rounded_uses, large_uses, round(max_px, 1)


def _has_real_visual_art(document: str, styles: str) -> bool:
    """True when the page contains substantive code-made artwork."""
    if re.search(r"<canvas\b|WebGLRenderer|new\s+THREE\.", document, re.IGNORECASE):
        return True
    if any(
        re.search(r"\bsrc\s*=", tag, re.IGNORECASE)
        for tag in _IMG_TAG_PATTERN.findall(document)
    ):
        return True
    for svg in _SVG_BLOCK_PATTERN.findall(document):
        shapes = len(
            re.findall(
                r"<(?:path|circle|ellipse|polygon|polyline|rect|line)\b",
                svg,
                re.IGNORECASE,
            )
        )
        if shapes >= 4:
            return True
    if re.search(
        r"data:image/(?:svg\+xml|png|jpe?g|webp)", document, re.IGNORECASE
    ):
        return True
    css_art = re.findall(
        r"(?:linear|radial|conic)-gradient\s*\(|clip-path\s*:|mask-image\s*:"
        r"|mix-blend-mode\s*:|background-blend-mode\s*:"
        r"|filter\s*:\s*(?:blur|drop-shadow)\(",
        styles,
        re.IGNORECASE,
    )
    return len(css_art) >= 3


def _has_motion(document: str, styles: str, scripts: str) -> bool:
    """True when CSS or JS provides real animation or scroll interaction."""
    if re.search(r"@keyframes\b|\banimation(?:-name)?\s*:", styles, re.IGNORECASE):
        return True
    return bool(
        re.search(
            r"IntersectionObserver|requestAnimationFrame|ScrollTrigger|gsap\."
            r"|scroll-timeline|animation-timeline",
            scripts + "\n" + document,
            re.IGNORECASE,
        )
    )


def _external_image_hotlinks(document: str) -> list[str]:
    """Return external image URLs except the Builder's own stored assets."""
    found: list[str] = []
    for tag in _IMG_TAG_PATTERN.findall(document or ""):
        match = re.search(r"\bsrc\s*=\s*[\"']([^\"']+)[\"']", tag, re.IGNORECASE)
        if not match:
            continue
        src = match.group(1).strip()
        if re.match(r"https?://", src, re.IGNORECASE) and "/s/assets/" not in src:
            found.append(src)
    for match in re.finditer(
        r"url\(\s*[\"']?(https?://[^)]*\.(?:png|jpe?g|webp|gif|avif)[^)]*)[\"']?\s*\)",
        document or "",
        re.IGNORECASE,
    ):
        if "/s/assets/" not in match.group(1):
            found.append(match.group(1))
    return found


def _repeated_section_layouts(document: str) -> tuple[int, int]:
    """Return (sections sharing a repeated skeleton, total sections)."""
    parser = _SectionSkeletonParser()
    try:
        parser.feed(document)
        parser.close()
    except Exception:  # noqa: BLE001 - malformed HTML should not crash the audit
        return 0, 0
    signatures = [signature for signature in parser.sections if signature]
    counts = Counter(signatures)
    repeated = sum(count for count in counts.values() if count >= 3)
    return repeated, len(signatures)


def _app_quick_audit(html: str) -> list[str]:
    """Static checks for a generated single-page app."""
    issues: list[str] = []
    document = html or ""
    if len(document) > 60_000:
        issues.append(
            f"Document is {len(document):,} characters; keep it under 60,000."
        )
    if not re.search(r'<meta[^>]+name=["\']viewport["\']', document, re.IGNORECASE):
        issues.append('Missing <meta name="viewport" content="width=device-width, initial-scale=1">.')
    if not _TITLE_PATTERN.search(document):
        issues.append("Missing a descriptive <title> for the app.")
    if len(document) < 9_000:
        issues.append(
            f"App is only {len(document):,} characters; this is a thin draft, not a "
            "finished app. Expand the app shell, working views, sample data and styles "
            "(target 12,000-28,000 characters)."
        )

    styles = " ".join(_STYLE_PATTERN.findall(document))
    scripts = " ".join(_SCRIPT_PATTERN.findall(document))
    visible = _visible_text(document)

    controls = len(
        re.findall(
            r"<button\b|<input\b|<select\b|<textarea\b|role=[\"'](?:tab|switch|slider)[\"']",
            document,
            re.IGNORECASE,
        )
    )
    if controls < 4:
        issues.append(
            f"Only {controls} interactive control(s) found; a working app needs real "
            "buttons, inputs, tabs or forms that change state."
        )
    if not re.search(r"<script\b", document, re.IGNORECASE):
        issues.append("No working JavaScript found; the app needs inline JS for its controls.")
    elif not re.search(
        r"addEventListener|onclick|onchange|onsubmit|oninput|onkeydown|onkeyup|\bon[a-z]+\s*=",
        scripts,
        re.IGNORECASE,
    ):
        issues.append("No event handlers found in the app script; buttons and forms will not work.")

    rounded_uses, large_uses, max_radius = _radius_audit(styles)
    if rounded_uses < 3 or large_uses < 1:
        issues.append(
            f"Almost no rounded corners ({rounded_uses} rounded surface(s), "
            f"{large_uses} large radius(es), max {max_radius:g}px). Use a rounded "
            "scale: 20-28px cards, 12-16px controls, pill labels and buttons."
        )
    if not _has_motion(document, styles, scripts):
        issues.append(
            "No motion or interaction found. Add entrance fades, hover lifts, count-ups "
            "or toasts with a prefers-reduced-motion fallback."
        )
    if not re.search(
        r"#5ff0d3|rgb\(\s*95\s*,\s*240\s*,\s*211\s*\)|95\s*,\s*240\s*,\s*211",
        document,
        re.IGNORECASE,
    ):
        issues.append(
            "Teal primary accent (#5ff0d3) not found; use teal as the main accent with "
            "small violet accents."
        )
    if len(re.findall(r"<svg\b", document, re.IGNORECASE)) < 2:
        issues.append(
            "No real SVG icons found; use inline SVG icons for navigation and actions, not emoji."
        )

    if _FILLER_PATTERN.search(visible):
        issues.append("Placeholder or generic filler copy found; replace it with real app copy and sample data.")
    emoji = sorted(set(_EMOJI_PATTERN.findall(visible)))
    if emoji:
        issues.append(
            "Emoji found in the app: " + " ".join(emoji[:5]) + ". Use inline SVG icons or none."
        )

    uses_google_fonts = bool(re.search(r"fonts\.googleapis\.com|fonts\.googleusercontent", document, re.IGNORECASE))
    uses_font_face = bool(re.search(r"@font-face\b", styles, re.IGNORECASE))
    if not uses_google_fonts and not uses_font_face:
        issues.append("No display or body web font is loaded; the app falls back to system fonts.")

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
    if re.search(r"\bfetch\s*\(|XMLHttpRequest|new\s+WebSocket", scripts, re.IGNORECASE):
        issues.append("Network calls found in the app script; apps must work fully offline with local state.")
    if re.search(r"<form\b[^>]*\baction\s*=\s*[\"']https?://", document, re.IGNORECASE):
        issues.append("Form posts to an external URL; forms must stay local and show inline confirmation.")

    ids = set(_ID_ATTR_PATTERN.findall(document))
    dead_anchors: list[str] = []
    for target in _HREF_ANCHOR_PATTERN.findall(document):
        if not target:
            dead_anchors.append("#")
        elif target not in ids:
            dead_anchors.append("#" + target)
    if re.search(r"href\s*=\s*[\"']\s*[\"']|href\s*=\s*[\"']javascript:", document, re.IGNORECASE):
        dead_anchors.append("empty or javascript link")
    if dead_anchors:
        unique = sorted(set(dead_anchors))
        issues.append(
            "Dead links found: " + ", ".join(unique[:5]) + ". Use real buttons or real destinations."
        )
    return issues


def html_quick_audit(html: str, kind: str | None = "site") -> list[str]:
    """Static checks that work without a browser."""
    if clean_kind(kind) == "app":
        return _app_quick_audit(html)
    return _site_quick_audit(html)


def _site_quick_audit(html: str) -> list[str]:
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
    if len(document) < 12_000:
        issues.append(
            f"Page is only {len(document):,} characters; this is a thin draft, not a "
            "full showcase. Expand the CSS, hero art, sections and motion "
            "(target 14,000-30,000 characters with 5+ varied sections)."
        )
    section_count = len(re.findall(r"<section\b", document, re.IGNORECASE))
    if section_count < 3:
        issues.append(
            f"Only {section_count} <section> element(s); the brief needs a fuller page with distinct sections."
        )

    styles = " ".join(_STYLE_PATTERN.findall(document))
    scripts = " ".join(_SCRIPT_PATTERN.findall(document))
    visible = _visible_text(document)

    rounded_uses, large_uses, max_radius = _radius_audit(styles)
    if rounded_uses < 3 or large_uses < 1:
        issues.append(
            f"Almost no rounded corners ({rounded_uses} rounded surface(s), "
            f"{large_uses} large radius(es), max {max_radius:g}px). Use a rounded "
            "scale: 20-32px cards and art frames, 14-16px controls, pill labels "
            "and rounded buttons; no sharp 0-4px main surfaces."
        )
    if not _has_real_visual_art(document, styles):
        issues.append(
            "No real visual artwork found. Add a substantial hero illustration, "
            "inline-SVG/CSS art, canvas/WebGL scene or layered graphic; do not ship "
            "a text-only flat page."
        )
    if _GLITCH_PATTERN.search(document) or re.search(
        r"IntersectionObserver|\bmarquee\b|\bcount-?up\b",
        scripts + "\n" + document,
        re.IGNORECASE,
    ):
        issues.append(
            "Glitch motion found: remove [data-reveal] fades, count-ups, scroll parallax, "
            "marquees and observer-driven reveals. Keep the guide's scroll camera, exploded "
            "view and hold interaction instead."
        )
    repeated_sections, total_sections = _repeated_section_layouts(document)
    if repeated_sections >= 3 and total_sections >= 4:
        issues.append(
            f"{repeated_sections} of {total_sections} sections repeat the same layout "
            "skeleton; vary section shapes (offset grids, overlapping cards, marquee, "
            "stat bands, image-led spreads)."
        )

    if _FILLER_PATTERN.search(visible):
        issues.append("Placeholder or generic filler copy found; replace it with real business copy.")
    if _PLACEHOLDER_ART_PATTERN.search(visible) or re.search(
        r"art\s+panel\s*:", document, re.IGNORECASE
    ):
        issues.append(
            "Placeholder art label found (for example 'Art panel: ...'); use a real generated "
            "photo or remove the box. Never show placeholder labels."
        )
    if nexus_teal_in_html(document):
        issues.append(
            "Nexus brand teal found (#5ff0d3 / #77f7dd / #3ec8a5 / rgba(95,240,211,...)); "
            "client sites must use an accent from the business palette, never Nexus teal."
        )
    if _TEST_EMAIL_PATTERN.search(document):
        issues.append(
            "Test email address found in the page; use the business's real contact details "
            "and never put a .test address on a client site."
        )
    if re.search(r"<form\b", document, re.IGNORECASE):
        issues.append(
            "Local-only form found; built sites cannot send forms. Remove the fake submit "
            "and show real contact details with tel:/mailto: links instead."
        )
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
    hotlinks = _external_image_hotlinks(document)
    if hotlinks:
        issues.append(
            "External image hotlink found (" + hotlinks[0][:80] + "); use stored generated "
            "site assets under /s/assets/ or no external images."
        )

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


def award_bar_issues(html: str, kind: str | None = "site") -> list[str]:
    """Return only the static gaps that fail the award-bar design checks."""
    if clean_kind(kind) == "app":
        prefixes = (
            "Almost no rounded corners",
            "No motion or interaction found",
            "App is only ",
            "Document is ",
            "Only ",
            "No working JavaScript",
            "No event handlers",
            "No interactive controls",
            "Teal primary accent",
            "No real SVG icons",
        )
        return [
            issue for issue in html_quick_audit(html, kind="app") if issue.startswith(prefixes)
        ]
    prefixes = (
        "Almost no rounded corners",
        "No real visual artwork found",
        "Glitch motion found",
        "Placeholder art label found",
        "Nexus brand teal found",
        "Test email address found",
        "Local-only form found",
        "sections repeat the same layout skeleton",
        "Page is only ",
        "Document is ",
        "Only ",
    )
    issues = [
        issue for issue in html_quick_audit(html) if issue.startswith(prefixes)
    ]
    for item in guide_missing_reasons(html):
        if item not in issues:
            issues.append(item)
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
    "APP_BUILDING_RULES",
    "APP_REVIEW_RULES",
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
    "business_accent_for",
    "clean_instruction",
    "clean_kind",
    "detect_kind",
    "clean_preset",
    "clean_prompt",
    "clean_section",
    "clean_vibe",
    "extract_html",
    "extract_title",
    "fallback_title",
    "format_audit",
    "html_quick_audit",
    "nexus_teal_in_html",
    "provider_details",
    "provider_failure_message",
    "remove_nexus_teal",
    "remove_test_emails",
    "review_prompt",
    "revise_prompt",
    "sanitize_site_html",
    "strip_test_emails_from_text",
    "vibe_directive",
    "vibe_label",
]
