"""Design taste rules and the pre-publish unslop check for the Builder.

The rule pack comes from the three design-taste accounts (charles.unemployed,
nuhushaik and arshan.adili). It is kept as data in one place and attached to
every site and app build prompt. Before a build is shown to the owner or
published, ``check_design_taste`` reads the HTML and CSS and returns a plain
list of violations with the rule name and the line or selector.

The check is static: it never claims a screenshot check ran. When Playwright
is not installed the result says so and still runs the HTML/CSS rules.

The rule file is docs/DESIGN_TASTE.md. That file is the single source for the
rules; the constants below are the prompt form of it and point back to it.
The build image copies backend/app only, so the rules stay in Python at runtime.
"""

from __future__ import annotations

import re
from typing import Any, Final
from urllib.parse import unquote

from app.services.design_skill import browser_status

# Path from the repo root to the single source for these rules.
DESIGN_TASTE_DOC: Final[str] = "docs/DESIGN_TASTE.md"

# Fonts that read as AI-made. Never put one of these into a built site.
SKIP_FONTS: Final[tuple[str, ...]] = (
    "Inter",
    "Roboto",
    "Arial",
    "Instrument Serif",
    "Fraunces",
    "Playfair Display",
    "Geist",
    "Space Grotesk",
    "Bricolage Grotesque",
    "Instrument Sans",
    "JetBrains Mono",
    "Space Mono",
)
SKIP_FONT_KEYS: Final[frozenset[str]] = frozenset(
    name.casefold() for name in SKIP_FONTS
)

LAYOUT_CSS_RULES: Final[tuple[str, ...]] = (
    "Nested rounded corners: inner radius = outer radius minus padding.",
    "Borders: alpha colour like rgb(0 0 0 / 0.12) instead of solid hex, so they blend on any background.",
    "Palettes in OKLCH, so equal lightness actually looks equal; gradients with `in oklch` so they don't go grey in the middle.",
    "Icon stroke width matches the weight of the text next to it.",
    "Carousels: fade the edges with mask: linear-gradient(90deg, transparent, black 15% 85%, transparent).",
    "Icon swaps: blur the outgoing icon as it fades (filter: blur(4px)).",
    "Dark mode: show depth with lighter surfaces, shadows barely show.",
    "Full-height sections: 100dvh, not 100vh (Safari).",
    "Product shots on white: mix-blend-mode: multiply so the white disappears.",
)

TYPOGRAPHY_RULES: Final[tuple[str, ...]] = (
    "Tabs: reserve the bold width (hidden bold copy in the same grid cell) so selecting doesn't shift the layout.",
    "Labels and buttons: text-box-trim: trim-both; text-box-edge: cap alphabetic, so text sits truly centred.",
    "Links: text-underline-offset: 0.2em, so underlines clear g and y.",
    "Headlines: clamp(2rem, 1rem + 5vw, 4rem) instead of jumping sizes at breakpoints.",
    "Acronyms: all-small-caps instead of all caps. Curly quotes always (use “ ” and ’).",
    "File names truncate in the middle so the extension stays visible; card titles clamp to two lines.",
    "Orphan words: on slides move a word down by hand; on a site let text-wrap: balance do it.",
)

MOTION_RULES: Final[tuple[str, ...]] = (
    "Buttons: scale to 0.97 on :active, 150ms ease-out.",
    "Entrances: from scale 0.97 with opacity 0, never scale 0.",
    "Errors: shake the field (0, -10, 10, -6, 6, -3, 0px over 360ms) as well as turning it red.",
    "Steppers: slide the next step in from the direction you're going.",
    "Accordions: :root { interpolate-size: allow-keywords } so height: auto animates.",
    "Animate transform, never top or left. Turn off transitions while the theme swaps so there's no flash.",
    "Tooltips: delay only the first one. Flicks and drags hand off to a spring with the release velocity; carousels add resistance past either end.",
    "Keep UI animations under 300ms; ease-out for things entering, ease-in-out for things moving; ease only with custom curves; stagger groups; skip hover animation on things used all day; put hover styles in @media (hover: hover).",
)

UI_RULES: Final[tuple[str, ...]] = (
    "Disable a submit button while the request runs and change its label so a double click can't send twice.",
    "Small icon buttons get a 44px hit area with a pseudo-element.",
    "Set the theme in a blocking script in the head so the page never flashes the wrong theme.",
    "Every image gets aspect-ratio so the page doesn't jump.",
    "Wrap inputs in a form with onSubmit so Enter submits.",
    "Anchor links: scroll-margin-top = header height.",
    "Validate on blur or submit, not every keystroke.",
    "Errors show what happened plus a retry button, never an endless spinner.",
    "Toasts pause their timer on hover and while the tab is hidden.",
    "Open Graph image 1200×630 on every shareable page.",
)

ACCENT_RULES: Final[tuple[str, ...]] = (
    "The accent goes on whatever you're selling.",
    "60/30/10 works on landing pages too.",
    "Warm page, cool accent; cool page, warm accent.",
    "The accent is already in the product, find it. Less is more with it.",
)

SLOP_TELLS: Final[tuple[str, ...]] = (
    "glow",
    "gradient text",
    "sparkle pill",
    "emoji icons",
    "slogan headline",
)

SLOP_NOTE: Final[str] = (
    "One of these on its own is fine. It's when a bunch are stacked together "
    "that it reads as slop: glow, gradient text, sparkle pill, emoji icons, "
    "slogan headline. Avoid three or more on one page."
)

UNSLOP_METHOD: Final[tuple[str, ...]] = (
    "Show the AI a reference: screenshot a site or two you like and get it to match or combine the styling.",
    "Share the teardown video with the AI and ask it to turn it into an unslop skill.",
    "Choose fonts and colours yourself: have the AI make variants, then mix and match into a design system.",
)

PAID_FONT_MOODS: Final[dict[str, tuple[str, ...]]] = {
    "Swiss": (
        "ABC Diatype",
        "TWK Lausanne",
        "Switzer",
        "Saans",
        "Areal",
        "Strichpunkt Sans",
    ),
    "Vintage": (
        "Editorial New",
        "ABC Arizona",
        "ABC Marist",
        "Concrette",
        "GT Super",
        "Blazeface",
    ),
    "Modern serif": (
        "Tiempos Fine",
        "Reckless",
        "Signifier",
        "Canela",
        "Luperca",
        "Domaine Display",
    ),
    "Friendly": (
        "Studio Feixen Sans",
        "PP Mori",
        "Aeonik",
        "Degular",
        "GT Walsheim",
        "Circular",
    ),
    "Techy": (
        "Söhne Mono",
        "GT America Mono",
        "IBM Plex Mono",
        "Commit Mono",
        "Departure Mono",
    ),
}

# Free fonts for free builds: 2-3 per mood, none on the skip list.
FREE_FONT_PICKS: Final[dict[str, tuple[dict[str, str], ...]]] = {
    "Swiss": (
        {
            "name": "Schibsted Grotesk",
            "why": "A clean grotesk with warm, slightly quirky details; close to the Diatype and Switzer mood without being Inter.",
        },
        {
            "name": "Hanken Grotesk",
            "why": "A neutral grotesk with open apertures and even colour; a calm Swiss body and heading face.",
        },
        {
            "name": "Onest",
            "why": "A modern neutral sans with tight headings and quiet body text; good for a precise Swiss layout.",
        },
    ),
    "Vintage": (
        {
            "name": "Newsreader",
            "why": "An old-style editorial serif with warm curves; gives the printed-page feel of Editorial New.",
        },
        {
            "name": "Young Serif",
            "why": "A soft display serif with retro weight; works for vintage headlines and labels.",
        },
        {
            "name": "DM Serif Display",
            "why": "A high-contrast display serif that looks like a vintage poster face at large sizes.",
        },
    ),
    "Modern serif": (
        {
            "name": "Bodoni Moda",
            "why": "A sharp high-contrast fashion serif in the Canela and Domaine Display mood.",
        },
        {
            "name": "Cormorant Garamond",
            "why": "An elegant light serif with fine details for large display headlines.",
        },
        {
            "name": "Source Serif 4",
            "why": "A calm text serif for long copy under a modern display headline.",
        },
    ),
    "Friendly": (
        {
            "name": "Plus Jakarta Sans",
            "why": "A rounded geometric sans with friendly curves and clear forms.",
        },
        {
            "name": "DM Sans",
            "why": "A low-contrast geometric sans that feels approachable and stays readable at small sizes.",
        },
        {
            "name": "Outfit",
            "why": "A soft geometric face that works for both friendly headlines and body text.",
        },
    ),
    "Techy": (
        {
            "name": "IBM Plex Mono",
            "why": "An engineered mono with humanist details; free and honest for a techy mood.",
        },
        {
            "name": "Commit Mono",
            "why": "A neutral coding mono with tight spacing that suits labels, code and small headings.",
        },
        {
            "name": "Departure Mono",
            "why": "A pixel-flavoured display mono for small techy accents, never for long body copy.",
        },
    ),
}

CHECKLIST: Final[tuple[str, ...]] = (
    "Nested radius = outer radius minus padding.",
    "Borders use alpha colour (for example rgb(0 0 0 / 0.12)), not solid hex.",
    "Palettes in oklch and gradients with `in oklch`.",
    "No font from the skip list. Use the free picks for the mood.",
    "Animations are under 300ms and transform-only. Never animate top or left.",
    ":active scale 0.97 with 150ms ease-out.",
    "Entrance motion starts at scale 0.97 with opacity 0, never scale 0.",
    "44px hit area for small icon buttons.",
    "Every image has aspect-ratio (or width and height).",
    "Inputs sit in a form with onSubmit so Enter submits.",
    "Submit button is disabled and relabelled while the request runs.",
    "Headlines use clamp() and text-wrap: balance.",
    "Use curly quotes always.",
    "Full-height sections use 100dvh, not 100vh.",
    "Open Graph image 1200×630 (og:image) on every shareable page.",
    "Accent colour goes on whatever the site sells, with a 60/30/10 balance.",
    "Avoid slop tells together: glow + gradient text + sparkle pill + emoji icons + slogan headline stacked.",
)

DESIGN_TASTE: Final[dict[str, Any]] = {
    "name": "Nexus Design Taste Rule Pack",
    "source": DESIGN_TASTE_DOC,
    "layout_css": list(LAYOUT_CSS_RULES),
    "typography": list(TYPOGRAPHY_RULES),
    "motion": list(MOTION_RULES),
    "ui_rules": list(UI_RULES),
    "accent_colour": list(ACCENT_RULES),
    "slop_tells": list(SLOP_TELLS),
    "slop_note": SLOP_NOTE,
    "unslop_method": list(UNSLOP_METHOD),
    "fonts": {
        "paid_note": (
            "The paid font names are a mood guide only. They are not required "
            "and must not be loaded as webfonts in a free build."
        ),
        "paid_mood_guide": {
            mood: list(names) for mood, names in PAID_FONT_MOODS.items()
        },
        "free_picks": {
            mood: [dict(pick) for pick in picks]
            for mood, picks in FREE_FONT_PICKS.items()
        },
        "skip_list": list(SKIP_FONTS),
        "never_use": "Never put a font from the skip list into a built site.",
    },
    "checklist": list(CHECKLIST),
}


def design_taste_prompt() -> str:
    """Rule pack and checklist attached to every site and app build prompt."""
    lines: list[str] = [
        "DESIGN TASTE RULE PACK (apply to every site and app you build)",
        f"Rule file: {DESIGN_TASTE_DOC}. It is the single source for these rules; "
        "the pack below is its prompt form.",
    ]
    lines.append(
        "Layout and CSS:\n" + "\n".join(f"- {item}" for item in LAYOUT_CSS_RULES)
    )
    lines.append("Typography:\n" + "\n".join(f"- {item}" for item in TYPOGRAPHY_RULES))
    lines.append("Motion:\n" + "\n".join(f"- {item}" for item in MOTION_RULES))
    lines.append(
        "Design rules for every UI:\n" + "\n".join(f"- {item}" for item in UI_RULES)
    )
    lines.append(
        "Accent colour:\n" + "\n".join(f"- {item}" for item in ACCENT_RULES)
    )
    lines.append(
        "Slop tells:\n- " + SLOP_NOTE + "\nTells: " + ", ".join(SLOP_TELLS)
    )
    lines.append(
        "Unslop method:\n"
        + "\n".join(f"{i}. {item}" for i, item in enumerate(UNSLOP_METHOD, 1))
    )
    font_lines = [
        "Fonts: the paid names below are a mood guide only, never load them. "
        "For free builds choose 2-3 free fonts per mood that are not on the skip list."
    ]
    for mood, names in PAID_FONT_MOODS.items():
        font_lines.append(f"- {mood} mood guide (paid): {', '.join(names)}")
    for mood, picks in FREE_FONT_PICKS.items():
        picks_text = "; ".join(f"{pick['name']} ({pick['why']})" for pick in picks)
        font_lines.append(f"- {mood} free picks: {picks_text}")
    font_lines.append(
        "Skip list - NEVER use any of these fonts: " + ", ".join(SKIP_FONTS) + ". "
        "Never put a font from the skip list into a built site."
    )
    lines.append("\n".join(font_lines))
    lines.append(
        "Checklist you must satisfy before returning the page:\n"
        + "\n".join(f"- [ ] {item}" for item in CHECKLIST)
    )
    return "\n\n".join(lines)


def taste_fix_prompt(
    current_html: str,
    brief: str,
    violations: list[dict[str, Any]],
    *,
    kind: str = "site",
    vibe: str | None = None,
) -> str:
    """One fix round for the Builder with the plain violation list."""
    lines = "\n".join(
        f"- {item.get('rule')} at {item.get('location')}: {item.get('message')}"
        for item in (violations or [])
    )
    if not lines:
        lines = "- No design taste violations were listed."
    return (
        "Fix the design taste violations in this generated "
        + ("web app" if kind == "app" else "website")
        + " before the owner sees it.\n\n"
        f"Original brief:\n{brief}\n\n"
        + (f"Design vibe: {vibe}\n\n" if vibe else "")
        + f"Design taste violations to fix:\n{lines}\n\n"
        f"{design_taste_prompt()}\n\n"
        f"Current HTML:\n<current_page>\n{current_html}\n</current_page>\n\n"
        "Fix every listed violation and keep every existing feature, working control, "
        "layout and the legal safety rules. Return only the complete updated HTML document."
    )


# --- Unslop check ---------------------------------------------------------

_EMOJI = re.compile(
    "[\U0001f000-\U0001faff\u2600-\u27bf\u2b50\u2b06\u2b07]"
)
_STYLE_BLOCK = re.compile(r"<style\b[^>]*>(.*?)</style\s*>", re.IGNORECASE | re.DOTALL)
_SCRIPT_BLOCK = re.compile(
    r"<script\b[^>]*>(.*?)</script\s*>", re.IGNORECASE | re.DOTALL
)
_CSS_RULE = re.compile(r"([^{}]+)\{([^{}]*)\}")
_CSS_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
_HEX = re.compile(r"#[0-9a-fA-F]{3,8}\b")
_DURATION = re.compile(r"(?<![\w-])(\d*\.?\d+)(ms|s)\b", re.IGNORECASE)
_FORM_TAG = re.compile(r"<form\b[^>]*>", re.IGNORECASE)
_IMG_TAG = re.compile(r"<img\b[^>]*>", re.IGNORECASE)
_HEADING_SELECTOR = re.compile(r"(^|[\s,>+~])h[1-6](?![\w-])", re.IGNORECASE)
_HEADING_TAG = re.compile(
    r"<h([1-6])\b[^>]*>(.*?)</h\1\s*>", re.IGNORECASE | re.DOTALL
)
_SLOGAN_HEADLINE = re.compile(
    r"\b(?:the future of|built for|where .{1,30} meets|unlock|elevate|supercharge"
    r"|reimagine|empower|everything you need|one .{1,20} for all|your .{1,20} journey"
    r"|level up|game[- ]changer|think different|designed for the modern)\b",
    re.IGNORECASE,
)
_GENERIC_FAMILIES = frozenset(
    {
        "serif",
        "sans-serif",
        "monospace",
        "cursive",
        "fantasy",
        "system-ui",
        "ui-sans-serif",
        "ui-serif",
        "ui-monospace",
        "inherit",
        "initial",
        "unset",
    }
)
_CONTAINER_PADDING_KEYS = ("padding",)
_MAX_VIOLATIONS = 60


def _line_at(text: str, position: int) -> int:
    return text.count("\n", 0, max(0, position)) + 1


def _violation(rule: str, message: str, location: str) -> dict[str, str]:
    return {"rule": rule, "message": message, "location": location}


def _style_css(html: str) -> str:
    return "\n".join(match.group(1) for match in _STYLE_BLOCK.finditer(html or ""))


def _css_rules(html: str) -> list[dict[str, Any]]:
    rules: list[dict[str, Any]] = []
    for block in _STYLE_BLOCK.finditer(html or ""):
        base = block.start(1)
        raw = block.group(1)
        cleaned = _CSS_COMMENT.sub(lambda m: " " * len(m.group(0)), raw)
        for match in _CSS_RULE.finditer(cleaned):
            selector = " ".join(match.group(1).split())
            body = match.group(2)
            if not selector or selector.startswith("@"):
                continue
            rules.append(
                {
                    "selector": selector,
                    "body": body,
                    "line": _line_at(html, base + match.start(1)),
                }
            )
    return rules


def _declarations(body: str) -> list[tuple[str, str]]:
    items: list[tuple[str, str]] = []
    for part in body.split(";"):
        if ":" not in part:
            continue
        prop, value = part.split(":", 1)
        prop = prop.strip().lower()
        value = " ".join(value.split())
        if prop:
            items.append((prop, value))
    return items


def _first_font(value: str) -> str | None:
    for part in value.split(","):
        name = part.strip().strip("\"'").strip()
        if not name or name.startswith("var("):
            continue
        if name.casefold() in _GENERIC_FAMILIES:
            continue
        return name
    return None


def _durations_ms(value: str, *, shorthand: bool) -> list[float]:
    segments = value.split(",") if shorthand else [value]
    out: list[float] = []
    for segment in segments:
        times = _DURATION.findall(segment)
        chosen = times[:1] if shorthand else times
        for number, unit in chosen:
            try:
                amount = float(number)
            except ValueError:
                continue
            out.append(amount if unit.lower() == "ms" else amount * 1000.0)
    return out


def _px_value(value: str) -> float | None:
    match = re.search(r"(-?\d*\.?\d+)\s*(px|rem|em)\b", value or "", re.IGNORECASE)
    if not match:
        return None
    size = float(match.group(1))
    unit = match.group(2).lower()
    return size * 16.0 if unit in {"rem", "em"} else size


def _padding_px(value: str) -> float | None:
    if "clamp(" in value or "calc(" in value or "var(" in value:
        return None
    sizes: list[float] = []
    for token in value.split():
        if "%" in token or "auto" in token:
            continue
        size = _px_value(token)
        if size is not None:
            sizes.append(size)
    return min(sizes) if sizes else None


def _radius_px(value: str) -> float | None:
    if "clamp(" in value or "calc(" in value or "var(" in value:
        return None
    sizes: list[float] = []
    for token in value.split():
        if "%" in token:
            continue
        size = _px_value(token)
        if size is not None:
            sizes.append(size)
    return min(sizes) if sizes else None


def _selector_parts(selector: str) -> list[str]:
    return [part.strip() for part in selector.split(",") if part.strip()]


def _is_child_selector(parent: str, child: str) -> bool:
    if parent == child:
        return False
    pattern = r"^\s*" + re.escape(parent) + r"(?:\s*>\s*|\s+)[^\s>].*$"
    return bool(re.match(pattern, child))


def _collect_violations(html: str, *, kind: str) -> list[dict[str, str]]:
    document = html or ""
    css = _style_css(document)
    rules = _css_rules(document)
    scripts = "\n".join(match.group(1) for match in _SCRIPT_BLOCK.finditer(document))
    visible = _SCRIPT_BLOCK.sub(lambda m: " " * len(m.group(0)), document)
    visible = _STYLE_BLOCK.sub(lambda m: " " * len(m.group(0)), visible)
    visible_text = re.sub(r"<[^>]+>", " ", visible)
    violations: list[dict[str, str]] = []
    is_site = kind != "app"

    def add(rule: str, message: str, location: str) -> None:
        if len(violations) < _MAX_VIOLATIONS:
            violations.append(_violation(rule, message, location))

    # 1. Fonts from the skip list (primary/loaded font, not a generic fallback).
    skip_loaded: set[str] = set()
    for match in re.finditer(
        r"<link\b[^>]*href\s*=\s*[\"']([^\"']*fonts\.googleapis\.com[^\"']*)[\"'][^>]*>",
        document,
        re.IGNORECASE,
    ):
        for family in re.findall(r"family=([^&\"']+)", match.group(1)):
            name = unquote(family).split(":")[0].replace("+", " ").strip()
            if name.casefold() in SKIP_FONT_KEYS:
                skip_loaded.add(name.casefold())
                add(
                    "skip_font",
                    f"Font '{name}' is on the skip list and is loaded from Google Fonts.",
                    f"line {_line_at(document, match.start())}",
                )
    for match in re.finditer(r"@font-face\s*\{([^}]*)\}", css, re.IGNORECASE):
        family_match = re.search(r"font-family\s*:\s*([^;]+)", match.group(1), re.IGNORECASE)
        if family_match:
            name = _first_font(family_match.group(1))
            if name and name.casefold() in SKIP_FONT_KEYS:
                add(
                    "skip_font",
                    f"Font '{name}' is on the skip list and is declared in @font-face.",
                    "@font-face",
                )
    for rule in rules:
        for prop, value in _declarations(rule["body"]):
            if prop != "font-family":
                continue
            name = _first_font(value)
            if name and name.casefold() in SKIP_FONT_KEYS:
                add(
                    "skip_font",
                    f"Font '{name}' is on the skip list. Use a free pick for the mood instead.",
                    f"{rule['selector']} (line {rule['line']})",
                )
    for match in re.finditer(
        r"<[a-zA-Z][^>]*style\s*=\s*[\"'][^\"']*font-family\s*:\s*([^;\"']+)[^\"']*[\"']",
        document,
        re.IGNORECASE,
    ):
        name = _first_font(match.group(1))
        if name and name.casefold() in SKIP_FONT_KEYS:
            add(
                "skip_font",
                f"Font '{name}' is on the skip list (inline style).",
                f"line {_line_at(document, match.start())}",
            )

    # 2. Motion: over 300ms, or animating top/left.
    for rule in rules:
        for prop, value in _declarations(rule["body"]):
            if prop in {"transition", "animation"}:
                slow = [ms for ms in _durations_ms(value, shorthand=True) if ms > 300.5]
            elif prop in {"transition-duration", "animation-duration"}:
                slow = [ms for ms in _durations_ms(value, shorthand=False) if ms > 300.5]
            else:
                slow = []
            if slow:
                add(
                    "slow_motion",
                    f"{prop} runs for {slow[0]:.0f}ms; keep UI animations under 300ms.",
                    f"{rule['selector']} (line {rule['line']})",
                )
            if prop in {"transition", "transition-property"} and re.search(
                r"(?:^|[\s,])(?:top|left)(?:[\s,]|$)", value, re.IGNORECASE
            ):
                add(
                    "layout_animation",
                    f"{prop} animates top/left; animate transform only.",
                    f"{rule['selector']} (line {rule['line']})",
                )
    for match in re.finditer(
        r"@keyframes\s+[\w-]+\s*\{((?:[^{}]*\{[^{}]*\})*)\s*\}", css, re.IGNORECASE
    ):
        keyframe_body = match.group(1)
        if re.search(r"(?:^|[;{\s])(?:top|left)\s*:", keyframe_body, re.IGNORECASE):
            name_match = re.match(r"@keyframes\s+([\w-]+)", match.group(0), re.IGNORECASE)
            name = name_match.group(1) if name_match else "keyframes"
            add(
                "layout_animation",
                f"@keyframes {name} animates top/left; animate transform only.",
                f"@keyframes {name}",
            )

    # 3. Hard-coded hex borders (should be alpha colours).
    for rule in rules:
        for prop, value in _declarations(rule["body"]):
            if not prop.startswith("border"):
                continue
            if _HEX.search(value):
                add(
                    "hex_border",
                    f"{prop}: {value} uses a hard-coded hex colour; use an alpha colour such as rgb(0 0 0 / 0.12).",
                    f"{rule['selector']} (line {rule['line']})",
                )
    for match in re.finditer(
        r"<[a-zA-Z][^>]*style\s*=\s*[\"'][^\"']*border[^:;\"']*:\s*([^;\"']*#[0-9a-fA-F]{3,8}[^;\"']*)[\"']",
        document,
        re.IGNORECASE,
    ):
        add(
            "hex_border",
            f"border uses a hard-coded hex colour ({match.group(1).strip()}); use an alpha colour.",
            f"line {_line_at(document, match.start())}",
        )

    # 4. Nested corners: inner radius must be outer radius minus padding.
    radius_rules: list[dict[str, Any]] = []
    for rule in rules:
        radius: float | None = None
        padding: float | None = None
        for prop, value in _declarations(rule["body"]):
            if prop == "border-radius":
                radius = _radius_px(value)
            elif prop in _CONTAINER_PADDING_KEYS:
                padding = _padding_px(value)
        if radius is not None and padding is not None:
            radius_rules.append(
                {
                    "selector": rule["selector"],
                    "parts": _selector_parts(rule["selector"]),
                    "radius": radius,
                    "padding": padding,
                    "line": rule["line"],
                }
            )
    for outer in radius_rules:
        limit = outer["radius"] - outer["padding"]
        for inner in radius_rules:
            if inner is outer:
                continue
            for child_part in inner["parts"]:
                for parent_part in outer["parts"]:
                    if not _is_child_selector(parent_part, child_part):
                        continue
                    if inner["radius"] > limit + 0.5:
                        add(
                            "nested_radius",
                            (
                                f"Inner radius {inner['radius']:.0f}px is larger than outer radius "
                                f"{outer['radius']:.0f}px minus padding {outer['padding']:.0f}px "
                                f"= {max(limit, 0):.0f}px."
                            ),
                            f"{child_part} inside {parent_part} (line {inner['line']})",
                        )
                    break

    # 5. Images need aspect-ratio (or width and height).
    aspect_selectors: list[str] = []
    for rule in rules:
        if any(prop == "aspect-ratio" for prop, _ in _declarations(rule["body"])):
            aspect_selectors.extend(_selector_parts(rule["selector"]))
    global_img_aspect = any(
        re.search(r"(^|[\s,>])img($|[\s,:.>])", selector, re.IGNORECASE)
        for selector in aspect_selectors
    )
    for match in _IMG_TAG.finditer(document):
        if global_img_aspect:
            break
        tag = match.group(0)
        lower_tag = tag.lower()
        has_aspect = "aspect-ratio" in lower_tag
        has_size = bool(re.search(r"\bwidth\s*=\s*[\"']?\d", tag, re.IGNORECASE)) and bool(
            re.search(r"\bheight\s*=\s*[\"']?\d", tag, re.IGNORECASE)
        )
        class_match = re.search(r"\bclass\s*=\s*[\"']([^\"']+)[\"']", tag, re.IGNORECASE)
        classes = class_match.group(1).split() if class_match else []
        class_aspect = any(
            any(f".{cls.casefold()}" in selector.casefold() for cls in classes)
            for selector in aspect_selectors
        ) if classes else False
        if not (has_aspect or has_size or class_aspect):
            add(
                "image_aspect_ratio",
                "Image has no aspect-ratio (and no width/height); the page will jump while it loads.",
                f"line {_line_at(document, match.start())}",
            )

    # 6. Forms need onSubmit (attribute or a JS submit handler).
    has_submit_handler = bool(
        re.search(
            r"(?:addEventListener\s*\(\s*[\"']submit[\"']|\.onsubmit\s*=|onsubmit\s*=)",
            document,
            re.IGNORECASE,
        )
    )
    for match in _FORM_TAG.finditer(document):
        tag = match.group(0)
        if re.search(r"\bonsubmit\s*=", tag, re.IGNORECASE):
            continue
        if has_submit_handler:
            continue
        add(
            "form_no_onsubmit",
            "Form has no onSubmit handler, so Enter will not submit it and the page may reload.",
            f"line {_line_at(document, match.start())}",
        )

    # 7. Headings on landing pages need clamp().
    if is_site:
        for rule in rules:
            if not _HEADING_SELECTOR.search(rule["selector"]):
                continue
            for prop, value in _declarations(rule["body"]):
                if prop == "font-size" and "clamp(" not in value:
                    add(
                        "heading_no_clamp",
                        f"Heading font-size '{value}' should use clamp() so it scales smoothly.",
                        f"{rule['selector']} (line {rule['line']})",
                    )
        for match in re.finditer(
            r"<h[1-6]\b[^>]*style\s*=\s*[\"'][^\"']*font-size\s*:\s*([^;\"']+)[^\"']*[\"']",
            document,
            re.IGNORECASE,
        ):
            if "clamp(" not in match.group(1):
                add(
                    "heading_no_clamp",
                    f"Inline heading font-size '{match.group(1).strip()}' should use clamp().",
                    f"line {_line_at(document, match.start())}",
                )

    # 8. Uppercase long headings.
    for rule in rules:
        if not _HEADING_SELECTOR.search(rule["selector"]):
            continue
        for prop, value in _declarations(rule["body"]):
            if prop == "text-transform" and value.casefold() == "uppercase":
                add(
                    "uppercase_heading",
                    "Heading is forced to uppercase; use sentence case or all-small-caps for acronyms.",
                    f"{rule['selector']} (line {rule['line']})",
                )
    for match in re.finditer(
        r"<h[1-6]\b[^>]*style\s*=\s*[\"'][^\"']*text-transform\s*:\s*uppercase",
        document,
        re.IGNORECASE,
    ):
        add(
            "uppercase_heading",
            "Heading uses inline text-transform: uppercase.",
            f"line {_line_at(document, match.start())}",
        )
    for match in _HEADING_TAG.finditer(document):
        text = " ".join(
            re.sub(r"<[^>]+>", " ", match.group(2)).replace("&amp;", "&").split()
        )
        letters = [char for char in text if char.isalpha()]
        if (
            len(letters) >= 4
            and text == text.upper()
            and text.lower() != text
            and (len(text) >= 12 or len(text.split()) >= 3)
        ):
            add(
                "uppercase_heading",
                f"Long heading '{text[:60]}' is all caps; use sentence case.",
                f"line {_line_at(document, match.start())}",
            )

    # 9. Emoji used as icons.
    emoji_matches = list(_EMOJI.finditer(visible))
    if emoji_matches:
        sample = " ".join(match.group(0) for match in emoji_matches[:3])
        position = document.find(emoji_matches[0].group(0))
        add(
            "emoji_icon",
            f"Emoji used as an icon ({sample}); replace with an inline SVG icon.",
            f"line {_line_at(document, position if position >= 0 else 0)}",
        )

    # 10. 100vh instead of 100dvh.
    for rule in rules:
        if re.search(r"(?<![\d.])100vh\b", rule["body"], re.IGNORECASE):
            add(
                "vh_100",
                "100vh is used; use 100dvh so full-height sections fit mobile Safari.",
                f"{rule['selector']} (line {rule['line']})",
            )
    for match in re.finditer(
        r"<[a-zA-Z][^>]*style\s*=\s*[\"'][^\"']*100vh\b", document, re.IGNORECASE
    ):
        add(
            "vh_100",
            "100vh is used inline; use 100dvh instead.",
            f"line {_line_at(document, match.start())}",
        )

    # 11. Open Graph image.
    has_og_image = False
    for tag in re.findall(r"<meta\b[^>]*>", document, re.IGNORECASE):
        if re.search(
            r"(?:property|name)\s*=\s*[\"']og:image[\"']", tag, re.IGNORECASE
        ) and re.search(r"content\s*=\s*[\"'][^\"']+[\"']", tag, re.IGNORECASE):
            has_og_image = True
            break
    if not has_og_image:
        add(
            "missing_og_image",
            "Missing an Open Graph image (og:image, 1200×630) for share links.",
            "head",
        )

    # 12. Three or more slop tells on one page.
    tells: list[str] = []
    glow = False
    for rule in rules:
        for prop, value in _declarations(rule["body"]):
            if prop == "box-shadow":
                blur_values = [
                    float(number)
                    for number, unit in re.findall(
                        r"(\d*\.?\d+)\s*(px|rem|em)\b", value, re.IGNORECASE
                    )
                    if float(number) * (16.0 if unit.lower() in {"rem", "em"} else 1.0)
                    >= 24
                ]
                if blur_values:
                    glow = True
    if glow:
        tells.append("glow")
    gradient_text = any(
        ("background-clip" in rule["body"].lower())
        and ("text" in rule["body"].lower())
        and ("gradient(" in rule["body"].lower())
        for rule in rules
    )
    if gradient_text:
        tells.append("gradient text")
    sparkle_pill = bool(
        re.search(
            r"<[^>]*class\s*=\s*[\"'][^\"']*\bpill\b[^\"']*[\"'][^>]*>[^<]*(?:✦|✨|⭐)",
            document,
            re.IGNORECASE,
        )
    )
    if sparkle_pill:
        tells.append("sparkle pill")
    if emoji_matches:
        tells.append("emoji icons")
    slogan = False
    for match in _HEADING_TAG.finditer(document):
        text = " ".join(re.sub(r"<[^>]+>", " ", match.group(2)).split())
        if text and _SLOGAN_HEADLINE.search(text):
            slogan = True
            break
    if slogan:
        tells.append("slogan headline")
    if len(tells) >= 3:
        add(
            "slop_stack",
            "Slop tells stacked on one page (" + ", ".join(tells) + "); avoid three or more together.",
            "page",
        )

    return violations


def check_design_taste(html: str, *, kind: str = "site") -> dict[str, Any]:
    """Read HTML and CSS and return the plain violation list plus honest browser status."""
    violations = _collect_violations(html or "", kind=kind)
    browser = browser_status()
    if browser.get("available"):
        browser_reason = (
            "The design taste check reads HTML and CSS only; it does not take screenshots."
        )
    else:
        browser_reason = str(
            browser.get("reason") or "The hosted browser (Playwright) is not installed."
        )
    return {
        "checked": True,
        "static_checked": True,
        "screenshot_checked": False,
        "browser_available": bool(browser.get("available")),
        "browser_reason": browser_reason,
        "passed": not violations,
        "needs_work": bool(violations),
        "status": "passed" if not violations else "needs_work",
        "violation_count": len(violations),
        "violations": violations,
    }


def public_design_taste() -> dict[str, Any]:
    return dict(DESIGN_TASTE)


__all__ = [
    "ACCENT_RULES",
    "CHECKLIST",
    "DESIGN_TASTE",
    "DESIGN_TASTE_DOC",
    "FREE_FONT_PICKS",
    "LAYOUT_CSS_RULES",
    "MOTION_RULES",
    "PAID_FONT_MOODS",
    "SKIP_FONTS",
    "SLOP_TELLS",
    "TYPOGRAPHY_RULES",
    "UI_RULES",
    "UNSLOP_METHOD",
    "check_design_taste",
    "design_taste_prompt",
    "public_design_taste",
    "taste_fix_prompt",
]
