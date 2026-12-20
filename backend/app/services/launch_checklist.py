"""Legal launch checklist: data, checks, safe auto-fixes and Builder rules.

The 20 points live in ``launch_checklist.json``. Each build is checked against
the rules below and the result is saved with the build. Checks are plain static
checks on the HTML; they do not pretend to be legal advice.
"""

from __future__ import annotations

import hashlib
import html as html_lib
import json
import re
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Final

CHECKLIST_PATH: Final = Path(__file__).with_name("launch_checklist.json")
BUSINESS_NAME: Final = "TZHHMsites"
OWNER_NAME: Final = "Hilal Shahid"
CONTACT_EMAIL: Final = "tzhhmsites@agentmail.to"
CONTACT_URL: Final = "https://tzhhmsites.hilalinventions.workers.dev/"
OMNIROUTE_CREDIT: Final = (
    "NexusRoute includes OmniRoute code, Copyright (c) 2026 diegosouzapw "
    f"({CONTACT_URL}), used under the MIT License."
)

_STYLE_PATTERN = re.compile(r"<style\b[^>]*>(.*?)</style\s*>", re.IGNORECASE | re.DOTALL)
_SCRIPT_PATTERN = re.compile(r"<script\b[^>]*>(.*?)</script\s*>", re.IGNORECASE | re.DOTALL)
_TAG_PATTERN = re.compile(r"<[^>]+>")
_BAD_OWNER_PATTERN = re.compile(r"\b(?:hillaryshehid|hillary\s+shehid)\b", re.IGNORECASE)
_TEST_EMAIL_PATTERN = re.compile(
    r"\b[A-Za-z0-9._%+-]+@(?:[A-Za-z0-9-]+\.)*test\b", re.IGNORECASE
)
# Match the business name in prose, but keep email addresses and URLs intact.
_BUSINESS_MENTION = re.compile(
    r"(?<![A-Za-z0-9@._/-])tzhhmsites(?![@A-Za-z0-9]|\.[A-Za-z0-9])",
    re.IGNORECASE,
)
_TRACKER_PATTERN = re.compile(
    r"googletagmanager|google-analytics|analytics\.|connect\.facebook|facebook\.net"
    r"|hotjar|clarity\.ms|tiktok|doubleclick|segment\.(?:io|com)|mixpanel|plausible"
    r"|matomo|posthog|fbq\s*\(|gtag\s*\(",
    re.IGNORECASE,
)
_EXTERNAL_TAG_PATTERN = re.compile(
    r"<(?:script|iframe|link)\b[^>]*(?:src|href)\s*=\s*[\"'](https?://[^\"']+)[\"']",
    re.IGNORECASE,
)
_ALLOWED_FONT_HOSTS = ("fonts.googleapis.com", "fonts.gstatic.com")
_EXTRA_FIELDS_PATTERN = re.compile(
    r"date\s*of\s*birth|birth\s*date|\bdob\b|social\s*insurance|\bssn\b|passport"
    r"|driver\s*licen[cs]e|medical|health\s*record|salary|religion|ethnic",
    re.IGNORECASE,
)
_MARKETING_PATTERN = re.compile(
    r"newsletter|marketing|subscribe|updates|offers|promotions|email me", re.IGNORECASE
)
_PRECHECKED_MARKETING_PATTERN = re.compile(
    r"<input\b[^>]*type\s*=\s*[\"']checkbox[\"'][^>]*\bchecked\b[^>]*>",
    re.IGNORECASE,
)
_PRICE_PATTERN = re.compile(
    r"(?:[$€£]|\b(?:CAD|USD|EUR|GBP)\s?)\s?\d"
    r"|\b(?:checkout|add to cart|buy now|subscribe now|subscription|per month|/month"
    r"|booking fee|price\s*:)\b",
    re.IGNORECASE,
)
_HIDDEN_FEE_PATTERN = re.compile(
    r"(?:service|booking|processing|convenience|admin|platform)\s+fee"
    r"|fees?\s+(?:added|calculated|shown|charged)\s+at\s+checkout"
    r"|added\s+at\s+checkout|plus\s+(?:fees|taxes|charges)|extra\s+fee",
    re.IGNORECASE,
)
_FULL_PRICE_PATTERN = re.compile(
    r"\b(?:total|all\s+fees\s+included|including\s+all\s+fees|fees\s+included"
    r"|full\s+price|price\s+includes)\b",
    re.IGNORECASE,
)
_DARK_PATTERN = re.compile(
    r"\bonly\s+\d+\s+left\b|\bhurry\b|\bact\s+now\b|\blimited\s+time\b"
    r"|\blast\s+chance\b|\boffer\s+ends\b|\bends\s+in\s+\d|\bselling\s+fast\b"
    r"|\bexpires\s+in\s+\d|\breset\s+in\s+\d|\bno\s+thanks,\s*i\s+don'?t\b"
    r"|\bbefore\s+it'?s\s+gone\b",
    re.IGNORECASE,
)
_PAID_EXTRA_PATTERN = re.compile(
    r"add[- ]?on|upgrade|insurance|premium|priority|extra protection", re.IGNORECASE
)
_FAKE_REVIEW_PATTERN = re.compile(
    r"\bjohn\s+doe\b|\bjane\s+doe\b|\bsample\s+(?:customer|review|testimonial)\b"
    r"|\bplaceholder\s+(?:review|testimonial|customer)\b|\bfake\s+review\b"
    r"|\blorem\s+ipsum\b|\bai[- ]generated\s+(?:review|testimonial)\b"
    r"|\bcustomer\s+name\b|\btestimonial\s+name\b|\breviewer\s+name\b"
    r"|★★★★★|5\s*out\s*of\s*5\s*stars",
    re.IGNORECASE,
)
_CLAIM_PATTERN = re.compile(
    r"\b(?:best|greatest|number\s+one|#1|top[- ]rated|leading|ultimate|unbeatable"
    r"|guaranteed|perfect|risk[- ]free|carbon\s+neutral|award[- ]winning"
    r"|100%\s+(?:secure|safe|accurate|effective|refund)|world'?s\s+(?:best|leading))\b"
    r"|\b\d[\d,\.]*\s*(?:\+|k|m)?\s*(?:happy|satisfied|trusted|paying)?\s*"
    r"(?:customers|clients|users|downloads|reviews|businesses|companies)\b"
    r"|\btrusted\s+by\s+\d",
    re.IGNORECASE,
)
_AI_PATTERN = re.compile(
    r"\b(?:ai|artificial\s+intelligence|chatbot|machine\s+learning|ai[- ]powered"
    r"|ai\s+assistant|generated\s+by\s+ai)\b",
    re.IGNORECASE,
)
_AI_DISCLAIMER_PATTERN = re.compile(
    r"ai\s+can\s+be\s+wrong|(?:can|may|might)\s+be\s+wrong", re.IGNORECASE
)
_AI_CHECK_PATTERN = re.compile(
    r"\b(?:person|human|someone|reviewer)\b[^.]{0,60}\b(?:check|review|verify|double[- ]check)"
    r"|\b(?:check|review|verify|double[- ]check)\b[^.]{0,60}\b(?:person|human|someone)\b",
    re.IGNORECASE,
)
_HEADING_PATTERN = re.compile(r"<h([1-6])\b[^>]*>(.*?)</h\1\s*>", re.IGNORECASE | re.DOTALL)
_IMG_PATTERN = re.compile(r"<img\b[^>]*>", re.IGNORECASE | re.DOTALL)
_INPUT_PATTERN = re.compile(
    r"<(input|select|textarea)\b([^>]*)>", re.IGNORECASE | re.DOTALL
)
_FORM_PATTERN = re.compile(r"<form\b[^>]*>.*?</form\s*>", re.IGNORECASE | re.DOTALL)
_ALT_GENERIC_PATTERN = re.compile(r"^(?:image|photo|picture|img|graphic|logo)$", re.IGNORECASE)
_FOCUS_PATTERN = re.compile(r":focus-visible|:focus\b", re.IGNORECASE)
_FOCUS_STYLE_PATTERN = re.compile(
    r":focus(?:-visible)?[^{]*\{[^}]*(?:outline|box-shadow|border-color)", re.IGNORECASE
)
_COLOR_DECL_PATTERN = re.compile(r"(?<![-\w])(color|background(?:-color)?)\s*:\s*([^;}{]+)", re.IGNORECASE)
_FONT_SIZE_PATTERN = re.compile(r"font-size\s*:\s*([^;}{]+)", re.IGNORECASE)
_FONT_WEIGHT_PATTERN = re.compile(r"font-weight\s*:\s*([^;}{]+)", re.IGNORECASE)
_VAR_REF_PATTERN = re.compile(r"var\(\s*(--[\w-]+)\s*(?:,\s*([^)]+))?\)")
_RULE_PATTERN = re.compile(r"([^{}]+)\{([^{}]*)\}", re.DOTALL)
_NAMED_COLORS = {
    "black": "#000000",
    "white": "#ffffff",
    "red": "#ff0000",
    "green": "#008000",
    "blue": "#0000ff",
    "gray": "#808080",
    "grey": "#808080",
    "yellow": "#ffff00",
    "orange": "#ffa500",
    "navy": "#000080",
    "teal": "#008080",
    "maroon": "#800000",
    "purple": "#800080",
    "silver": "#c0c0c0",
}

SAFE_FIX_IDS: Final = frozenset({1, 5, 6, 7, 9, 14, 15, 19, 20})


def _load_items() -> list[dict[str, Any]]:
    data = json.loads(CHECKLIST_PATH.read_text(encoding="utf-8"))
    if not isinstance(data, list) or len(data) != 20:
        raise RuntimeError("launch_checklist.json must contain 20 points.")
    for index, item in enumerate(data, start=1):
        if int(item.get("id", 0)) != index:
            raise RuntimeError("Checklist ids must run from 1 to 20 in order.")
        for field in ("title", "why", "must_contain"):
            if not str(item.get(field, "")).strip():
                raise RuntimeError(f"Checklist point {index} is missing {field}.")
        if item.get("severity") not in ("required", "recommended"):
            raise RuntimeError(f"Checklist point {index} has a bad severity.")
    return data


CHECKLIST_ITEMS: Final = _load_items()
CHECKLIST_BY_ID: Final = {int(item["id"]): item for item in CHECKLIST_ITEMS}

BUILDER_LEGAL_RULES: Final = (
    "LEGAL LAUNCH CHECKLIST (MANDATORY ON EVERY SITE AND APP)\n"
    "- Include three complete plain-English legal pages as full sections in the HTML, linked from the footer: "
    "a Privacy page (id=\"privacy\", heading Privacy Policy), a Terms page (id=\"terms\", heading Terms of Service) "
    "and an Acceptable Use page (id=\"acceptable-use\", heading Acceptable Use).\n"
    "- Privacy must say what data is collected and why, how it is stored and kept, which third parties receive it, "
    "how to ask for deletion and who to contact. Include a plain children's data line: not directed to children under 13. "
    "Include a cookie note listing any cookies, local storage or trackers actually used, or saying none are used.\n"
    "- Terms must cover user rules, accounts, payments and cancellation, content ownership, liability and disputes. "
    "Acceptable Use must list prohibited conduct. If money is taken, show the full price including mandatory fees before "
    "checkout and include clear refund and cancellation wording before payment.\n"
    "- Show the operator identity exactly: business name TZHHMsites, contact email tzhhmsites@agentmail.to, and sign as "
    "Hilal Shahid where a person is named. Never write HillaryShehid, never use a .test email, and never write lowercase "
    "tzhhmsites in body copy (emails and URLs keep their normal lowercase).\n"
    "- Never make claims you cannot prove: no fake customer counts, no 'best in the world', no invented awards, reviews "
    "or testimonials, no 'guaranteed', '100% secure' or '100% accurate'. No fake urgency, countdowns, 'only 2 left', "
    "pre-selected paid extras or guilt-trip wording. No placeholder or invented reviews.\n"
    "- Where AI output is shown or an AI feature is described, add a plain notice: 'AI can be wrong. A person should check it.'\n"
    "- Keep licence credits in a Credits or Licences section: name copied third-party work and its licence, including the "
    "OmniRoute MIT credit (Copyright (c) 2026 diegosouzapw) wherever NexusRoute or OmniRoute code is used, and font or asset licences.\n"
    "- Accessibility: every image needs useful alt text (decorative images alt=\"\"), every field needs a label, focus must be "
    "clearly visible, heading order must be real (one h1, no skipped levels), and text contrast must be at least 4.5:1.\n"
)


class _TextParser(HTMLParser):
    """Collect visible text and some accessible labels from an HTML page."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("script", "style", "template", "noscript"):
            self._skip += 1
        if tag in ("img", "input", "area"):
            for name, value in attrs:
                if name in ("alt", "aria-label", "placeholder", "title", "value") and value:
                    self.parts.append(value)

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style", "template", "noscript") and self._skip:
            self._skip -= 1

    def handle_data(self, data: str) -> None:
        if not self._skip and data.strip():
            self.parts.append(data)


def visible_text(html: str) -> str:
    parser = _TextParser()
    try:
        parser.feed(html or "")
        parser.close()
    except Exception:  # noqa: BLE001 - malformed HTML still gets a rough text pass
        pass
    lines = " ".join(parser.parts)
    return " ".join(html_lib.unescape(lines).split())


def _has_privacy(html: str) -> bool:
    return bool(
        re.search(r"\bid\s*=\s*[\"']privacy[\"']", html, re.IGNORECASE)
        or re.search(r"data-legal-page\s*=\s*[\"']privacy[\"']", html, re.IGNORECASE)
        or re.search(r"<h[1-3][^>]*>[^<]*privacy\s+policy[^<]*</h[1-3]>", html, re.IGNORECASE)
    )


def _has_terms(html: str) -> bool:
    return bool(
        re.search(r"\bid\s*=\s*[\"']terms[\"']", html, re.IGNORECASE)
        or re.search(r"data-legal-page\s*=\s*[\"']terms[\"']", html, re.IGNORECASE)
        or re.search(r"<h[1-3][^>]*>[^<]*terms(?:\s+of\s+(?:service|use))?[^<]*</h[1-3]>", html, re.IGNORECASE)
    )


def _has_acceptable(html: str) -> bool:
    return bool(
        re.search(r"\bid\s*=\s*[\"']acceptable[-_ ]?use[\"']", html, re.IGNORECASE)
        or re.search(r"data-legal-page\s*=\s*[\"']acceptable[-_ ]?use[\"']", html, re.IGNORECASE)
        or re.search(r"<h[1-3][^>]*>[^<]*acceptable\s+use[^<]*</h[1-3]>", html, re.IGNORECASE)
    )


def _tracking_present(html: str) -> bool:
    return bool(_TRACKER_PATTERN.search(html))


def _direct_tracker_script(html: str) -> bool:
    for match in re.finditer(r"<script\b[^>]*>", html, re.IGNORECASE):
        tag = match.group(0)
        if _TRACKER_PATTERN.search(tag) and not re.search(r"type\s*=\s*[\"']text/plain[\"']", tag, re.IGNORECASE):
            return True
    return bool(re.search(r"gtag\s*\(|fbq\s*\(", html))


def _forms(html: str) -> list[str]:
    return _FORM_PATTERN.findall(html or "")


def _form_collects_data(form: str) -> bool:
    for kind, attrs in _INPUT_PATTERN.findall(form):
        if kind.lower() == "input":
            type_match = re.search(r"type\s*=\s*[\"']([^\"']+)[\"']", attrs, re.IGNORECASE)
            input_type = (type_match.group(1).lower() if type_match else "text")
            if input_type in ("hidden", "submit", "button", "reset", "image"):
                continue
        return True
    return False


def _marketing_inputs(html: str) -> bool:
    for form in _forms(html):
        if _MARKETING_PATTERN.search(form):
            if re.search(r"<input\b|<textarea\b|<select\b", form, re.IGNORECASE):
                return True
    return bool(re.search(r"<input\b[^>]*(?:newsletter|marketing|subscribe)", html, re.IGNORECASE))


def _external_hosts(html: str) -> list[str]:
    hosts: list[str] = []
    for url in _EXTERNAL_TAG_PATTERN.findall(html or ""):
        host_match = re.match(r"https?://([^/:\"'?#]+)", url, re.IGNORECASE)
        if not host_match:
            continue
        host = host_match.group(1).lower()
        if any(host == allowed or host.endswith("." + allowed) for allowed in _ALLOWED_FONT_HOSTS):
            continue
        if host not in hosts:
            hosts.append(host)
    return hosts


def _parse_color(value: str, variables: dict[str, str]) -> str | None:
    raw = (value or "").strip().lower()
    raw = _VAR_REF_PATTERN.sub(lambda m: variables.get(m.group(1), m.group(2) or ""), raw).strip()
    if not raw or "inherit" in raw:
        return None
    if "gradient" in raw or "url(" in raw:
        depth = 0
        cut = -1
        for index, char in enumerate(raw):
            if char == "(":
                depth += 1
            elif char == ")":
                depth = max(0, depth - 1)
            elif char == "," and depth == 0:
                cut = index
        if cut != -1:
            return _parse_color(raw[cut + 1 :], variables)
        return None
    if "transparent" in raw:
        return None
    if raw.startswith("#"):
        hex_value = raw[1:].split()[0]
        if len(hex_value) == 3:
            hex_value = "".join(ch * 2 for ch in hex_value)
        if len(hex_value) in (6, 8):
            return "#" + hex_value[:6]
        return None
    rgb = re.match(r"rgba?\(\s*([0-9.]+)\s*,\s*([0-9.]+)\s*,\s*([0-9.]+)(?:\s*,\s*([0-9.]+))?\s*\)", raw)
    if rgb:
        if rgb.group(4) is not None and float(rgb.group(4)) < 1:
            return None
        try:
            return "#%02x%02x%02x" % tuple(min(255, max(0, int(float(rgb.group(i))))) for i in (1, 2, 3))
        except ValueError:
            return None
    return _NAMED_COLORS.get(raw.split()[0])


def _luminance(hex_color: str) -> float:
    values = []
    for index in (1, 3, 5):
        channel = int(hex_color[index : index + 2], 16) / 255.0
        values.append(channel / 12.92 if channel <= 0.03928 else ((channel + 0.055) / 1.055) ** 2.4)
    return 0.2126 * values[0] + 0.7152 * values[1] + 0.0722 * values[2]


def _contrast(first: str, second: str) -> float:
    light, dark = sorted((_luminance(first), _luminance(second)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


def _font_is_large(declarations: str) -> bool:
    size_match = _FONT_SIZE_PATTERN.search(declarations)
    weight_match = _FONT_WEIGHT_PATTERN.search(declarations)
    size_px = 0.0
    if size_match:
        value = size_match.group(1).strip().lower()
        number = re.match(r"([0-9.]+)\s*(px|rem|em|pt)?", value)
        if number:
            size_px = float(number.group(1))
            unit = number.group(2) or "px"
            if unit in ("rem", "em"):
                size_px *= 16.0
            elif unit == "pt":
                size_px *= 1.333
    bold = bool(weight_match and re.search(r"bold|[6-9]00", weight_match.group(1), re.IGNORECASE))
    return size_px >= 24.0 or (bold and size_px >= 18.66)


def _contrast_failures(html: str) -> list[str]:
    styles = " ".join(_STYLE_PATTERN.findall(html or ""))
    if not styles:
        return []
    styles = re.sub(r"/\*.*?\*/", "", styles, flags=re.DOTALL)
    variables = {
        match.group(1): match.group(2).strip()
        for match in re.finditer(r"(--[\w-]+)\s*:\s*([^;}{]+)", styles)
    }
    failures: list[str] = []
    body_color: str | None = None
    body_bg: str | None = None
    for selector, declarations in _RULE_PATTERN.findall(styles):
        selector_text = " ".join(selector.split())
        if selector_text.startswith("@"):
            continue
        fg: str | None = None
        bg: str | None = None
        for name, value in _COLOR_DECL_PATTERN.findall(declarations):
            parsed = _parse_color(value, variables)
            if parsed is None:
                continue
            if name.lower() == "color":
                fg = parsed
            elif bg is None:
                bg = parsed
        if "body" in selector_text.split(",") or selector_text.strip() == "html":
            if fg and not body_color:
                body_color = fg
            if bg and not body_bg:
                body_bg = bg
        if fg and bg:
            ratio = _contrast(fg, bg)
            threshold = 3.0 if _font_is_large(declarations) else 4.5
            if ratio + 0.005 < threshold:
                failures.append(
                    f"{selector_text} has {ratio:.2f}:1 contrast; needs {threshold:g}:1."
                )
    if body_color or body_bg:
        fg = body_color or "#000000"
        bg = body_bg or "#ffffff"
        ratio = _contrast(fg, bg)
        if ratio + 0.005 < 4.5:
            failures.append(f"Body text has {ratio:.2f}:1 contrast; needs 4.5:1.")
    return failures


def _label_problems(html: str) -> list[str]:
    problems: list[str] = []
    for_targets = set(re.findall(r"<label\b[^>]*\bfor\s*=\s*[\"']([^\"']+)[\"']", html, re.IGNORECASE))
    wrapped = re.findall(r"<label\b[^>]*>.*?</label\s*>", html, re.IGNORECASE | re.DOTALL)
    wrapped_ids: set[str] = set()
    for block in wrapped:
        wrapped_ids.update(re.findall(r"\bid\s*=\s*[\"']([^\"']+)[\"']", block, re.IGNORECASE))
        # An input without an id that sits inside a label is still labelled.
        if re.search(r"<(?:input|select|textarea)\b", block, re.IGNORECASE):
            wrapped_ids.add("__wrapped__")
    missing = 0
    for kind, attrs in _INPUT_PATTERN.findall(html or ""):
        if kind.lower() == "input":
            type_match = re.search(r"type\s*=\s*[\"']([^\"']+)[\"']", attrs, re.IGNORECASE)
            input_type = (type_match.group(1).lower() if type_match else "text")
            if input_type in ("hidden", "submit", "button", "reset", "image"):
                continue
        if re.search(r"\baria-label(?:ledby)?\s*=\s*[\"'][^\"']+[\"']|\btitle\s*=\s*[\"'][^\"']+[\"']", attrs, re.IGNORECASE):
            continue
        id_match = re.search(r"\bid\s*=\s*[\"']([^\"']+)[\"']", attrs, re.IGNORECASE)
        if id_match and id_match.group(1) in for_targets:
            continue
        if "__wrapped__" in wrapped_ids:
            continue
        missing += 1
    if missing:
        problems.append(f"{missing} form field(s) have no label.")
    return problems


def _heading_problems(html: str) -> list[str]:
    levels = [int(level) for level, _text in _HEADING_PATTERN.findall(html or "")]
    if not levels:
        return ["No headings were found."]
    problems: list[str] = []
    if levels.count(1) != 1:
        problems.append(f"Expected one h1 heading, found {levels.count(1)}.")
    elif levels[0] != 1:
        problems.append("The first heading should be the h1.")
    for previous, current in zip(levels, levels[1:]):
        if current > previous + 1:
            problems.append(f"Heading order skips from h{previous} to h{current}.")
            break
    return problems


def _keyboard_problems(html: str) -> list[str]:
    styles = " ".join(_STYLE_PATTERN.findall(html or ""))
    problems: list[str] = []
    if not _FOCUS_STYLE_PATTERN.search(styles):
        problems.append("No visible keyboard focus style.")
    problems.extend(_label_problems(html))
    problems.extend(_heading_problems(html))
    clickable = re.findall(r"<(?:div|span)\b[^>]*\bonclick\s*=", html or "", re.IGNORECASE)
    if clickable:
        problems.append(f"{len(clickable)} clickable div/span control(s) should be real buttons or links.")
    return problems


def _identity_problems(html: str) -> list[str]:
    problems: list[str] = []
    text = visible_text(html)
    if BUSINESS_NAME not in html:
        problems.append(f"Business name {BUSINESS_NAME} is missing.")
    if CONTACT_EMAIL not in html and f"mailto:{CONTACT_EMAIL}" not in html.lower():
        problems.append(f"Real contact email {CONTACT_EMAIL} is missing.")
    if OWNER_NAME not in html:
        problems.append(f"Owner name {OWNER_NAME} is missing.")
    if _BAD_OWNER_PATTERN.search(html):
        problems.append("Found HillaryShehid; use Hilal Shahid.")
    if _TEST_EMAIL_PATTERN.search(html):
        problems.append("Found a .test email address.")
    for match in _BUSINESS_MENTION.finditer(html):
        if match.group(0) != BUSINESS_NAME:
            problems.append("Business name must be TZHHMsites, not lowercase tzhhmsites, in body copy.")
            break
    return problems


def _has_contact_block(html: str, text: str) -> bool:
    return bool(
        CONTACT_EMAIL in html
        and (re.search(r"\bcontact\b", text, re.IGNORECASE) or f"mailto:{CONTACT_EMAIL}" in html.lower())
    )


def _point(
    item: dict[str, Any],
    passed: bool,
    reason: str,
    *,
    auto_fixable: bool | None = None,
) -> dict[str, Any]:
    point_id = int(item["id"])
    if auto_fixable is None:
        auto_fixable = point_id in SAFE_FIX_IDS and not passed
    return {
        "id": point_id,
        "title": item["title"],
        "why": item["why"],
        "must_contain": item["must_contain"],
        "severity": item["severity"],
        "passed": passed,
        "reason": reason,
        "auto_fixable": bool(auto_fixable),
    }


def evaluate_build(html: str, *, kind: str = "site") -> dict[str, Any]:
    """Run all 20 checklist points against one built HTML document."""
    document = html or ""
    text = visible_text(document)
    lower = f"{text}\n{document}".lower()
    styles = " ".join(_STYLE_PATTERN.findall(document))
    privacy = _has_privacy(document)
    terms = _has_terms(document)
    acceptable = _has_acceptable(document)
    trackers = _tracking_present(document)
    direct_tracker = _direct_tracker_script(document)
    forms = _forms(document)
    collecting_forms = [form for form in forms if _form_collects_data(form)]
    prices = bool(_PRICE_PATTERN.search(text))
    ai_shown = bool(_AI_PATTERN.search(text)) or kind == "app"
    points: list[dict[str, Any]] = []

    # 1 Privacy policy
    privacy_keys = {
        "what is collected": r"\bcollect|\bdata\b",
        "why": r"\bwhy\b|\buse[ds]?\b|\bhow we use\b",
        "storage": r"\bstore|\bstored|\bkeep|\bretain|\bprotect\b",
        "third parties": r"\bthird[- ]part|\bshare|\bservice provider",
        "contact": re.escape(CONTACT_EMAIL),
        "deletion": r"\bdelete|\berase\b",
    }
    if not privacy:
        points.append(_point(CHECKLIST_BY_ID[1], False, "No Privacy page or section was found."))
    else:
        missing = [label for label, pattern in privacy_keys.items() if not re.search(pattern, lower, re.IGNORECASE)]
        if missing:
            points.append(_point(CHECKLIST_BY_ID[1], False, "Privacy page is missing: " + ", ".join(missing) + "."))
        else:
            points.append(_point(CHECKLIST_BY_ID[1], True, "Privacy page covers what is collected, why, storage, sharing, deletion and contact."))

    # 2 Data minimisation
    extra = _EXTRA_FIELDS_PATTERN.search(document)
    if extra:
        points.append(_point(CHECKLIST_BY_ID[2], False, f"A form asks for unnecessary sensitive data ({extra.group(0)})."))
    else:
        points.append(_point(CHECKLIST_BY_ID[2], True, "No form or script asks for extra sensitive personal details."))

    # 3 Form consent
    if not collecting_forms:
        points.append(_point(CHECKLIST_BY_ID[3], True, "No forms collect personal data."))
    else:
        consent_problems: list[str] = []
        has_privacy_link = bool(re.search(r"href\s*=\s*[\"']#privacy[\"']", document, re.IGNORECASE)) or privacy
        if not has_privacy_link:
            consent_problems.append("No link to the Privacy page.")
        if re.search(r"<input\b[^>]*type\s*=\s*[\"']checkbox[\"'][^>]*\bchecked\b[^>]*>", document, re.IGNORECASE) and _MARKETING_PATTERN.search(document):
            consent_problems.append("A marketing checkbox is pre-ticked.")
        if _MARKETING_PATTERN.search(document) and not re.search(r"<input\b[^>]*type\s*=\s*[\"']checkbox[\"']", document, re.IGNORECASE):
            consent_problems.append("Marketing consent is not a separate checkbox.")
        if consent_problems:
            points.append(_point(CHECKLIST_BY_ID[3], False, " ".join(consent_problems)))
        else:
            points.append(_point(CHECKLIST_BY_ID[3], True, "Forms link to the Privacy page and marketing consent is a separate unticked choice."))

    # 4 Third-party SDKs and APIs
    external_hosts = _external_hosts(document)
    if not external_hosts and not trackers:
        points.append(_point(CHECKLIST_BY_ID[4], True, "No third-party scripts, frames or trackers were found."))
    else:
        disclosed = privacy and bool(re.search(r"third[- ]part|analytics|payment|email provider|service provider|share", lower, re.IGNORECASE))
        if disclosed:
            points.append(_point(CHECKLIST_BY_ID[4], True, "Third-party tools are disclosed in the Privacy page."))
        else:
            names = ", ".join(external_hosts[:3]) or "tracking scripts"
            points.append(_point(CHECKLIST_BY_ID[4], False, f"Third-party tools are used ({names}) but not disclosed in the Privacy page."))

    # 5 Data deletion process
    deletion = bool(
        privacy
        and re.search(r"\b(?:delete|erase|remove)\b", lower, re.IGNORECASE)
        and re.search(r"\b(?:account|data)\b", lower, re.IGNORECASE)
        and re.search(r"\b(?:confirm|reply|within)\b", lower, re.IGNORECASE)
        and CONTACT_EMAIL in document
    )
    if deletion:
        points.append(_point(CHECKLIST_BY_ID[5], True, "The Privacy page says how to ask for data deletion and how the request is confirmed."))
    else:
        points.append(_point(CHECKLIST_BY_ID[5], False, "No clear data deletion request and confirmation process was found."))

    # 6 Children's data
    children = bool(
        re.search(r"not\s+(?:intended|directed|meant)\s+for\s+children|children\s+under\s+13|under\s+13|minors?", lower, re.IGNORECASE)
    )
    if children:
        points.append(_point(CHECKLIST_BY_ID[6], True, "There is a plain statement about children's data."))
    else:
        points.append(_point(CHECKLIST_BY_ID[6], False, "No statement about children's data was found."))

    # 7 Cookie policy
    if not trackers and "document.cookie" not in lower and "localstorage" not in lower:
        points.append(_point(CHECKLIST_BY_ID[7], True, "No cookies or trackers were found, so no cookie policy is needed."))
    else:
        cookie_section = bool(
            re.search(r"id\s*=\s*[\"']cookie", document, re.IGNORECASE)
            or re.search(r"<h[1-3][^>]*>[^<]*cookie[^<]*</h[1-3]>", document, re.IGNORECASE)
            or re.search(r"cookie\s+policy", lower, re.IGNORECASE)
        )
        if cookie_section and re.search(r"cookie|local storage|tracker", lower, re.IGNORECASE):
            points.append(_point(CHECKLIST_BY_ID[7], True, "The Cookie page lists the cookies, local storage or trackers used."))
        else:
            points.append(_point(CHECKLIST_BY_ID[7], False, "Cookies or trackers are used but no Cookie policy lists them."))

    # 8 Cookie consent
    if not trackers and "document.cookie" not in lower and "localstorage" not in lower:
        points.append(_point(CHECKLIST_BY_ID[8], True, "No non-essential cookies or trackers load, so no consent banner is needed."))
    elif direct_tracker:
        points.append(_point(CHECKLIST_BY_ID[8], False, "A tracking script loads before the person gives consent."))
    else:
        banner = bool(
            re.search(r"accept", lower, re.IGNORECASE)
            and re.search(r"reject|decline", lower, re.IGNORECASE)
            and re.search(r"cookie", lower, re.IGNORECASE)
            and re.search(r"localstorage|document\.cookie|consent", lower, re.IGNORECASE)
        )
        if banner:
            points.append(_point(CHECKLIST_BY_ID[8], True, "A consent banner offers Accept and Reject and saves the choice."))
        else:
            points.append(_point(CHECKLIST_BY_ID[8], False, "Tracking is present but there is no working Accept/Reject consent banner."))

    # 9 Terms of service + Acceptable Use
    terms_coverage = {
        "user rules": r"\b(?:responsib|rules|prohibit|acceptable use|not allowed|must not)\b",
        "accounts": r"\b(?:account|suspend|terminat)\b",
        "payments": r"\b(?:payment|subscription|cancel|refund|pay)\b",
        "content ownership": r"\b(?:content|own|upload)\b",
        "liability": r"\b(?:liability|dispute|govern|law)\b",
    }
    acceptable_coverage = r"\b(?:prohibit|not allowed|must not|do not use|illegal|abuse|spam|malware|harass)\b"
    if not terms or not acceptable:
        missing = []
        if not terms:
            missing.append("Terms page or section")
        if not acceptable:
            missing.append("Acceptable Use page or section")
        points.append(_point(CHECKLIST_BY_ID[9], False, "Missing " + " and ".join(missing) + "."))
    else:
        missing = [label for label, pattern in terms_coverage.items() if not re.search(pattern, lower, re.IGNORECASE)]
        if not re.search(acceptable_coverage, lower, re.IGNORECASE):
            missing.append("acceptable use rules")
        if missing:
            points.append(_point(CHECKLIST_BY_ID[9], False, "Terms are missing: " + ", ".join(missing) + "."))
        else:
            points.append(_point(CHECKLIST_BY_ID[9], True, "Terms and Acceptable Use pages cover user rules, accounts, payments, content, liability and prohibited conduct."))

    # 10 Refund and cancellation
    if not prices:
        points.append(_point(CHECKLIST_BY_ID[10], True, "No payments are taken, so no refund policy is needed."))
    elif (
        re.search(r"\brefund", lower, re.IGNORECASE)
        and re.search(r"\bcancel", lower, re.IGNORECASE)
        and re.search(r"\b(?:day|days|before|after|within|full refund)\b", lower, re.IGNORECASE)
    ):
        points.append(_point(CHECKLIST_BY_ID[10], True, "Refund and cancellation terms state the deadline and conditions before payment."))
    else:
        points.append(_point(CHECKLIST_BY_ID[10], False, "Money is taken but there is no clear refund and cancellation wording."))

    # 11 Hidden fees
    if not prices:
        points.append(_point(CHECKLIST_BY_ID[11], True, "No prices or checkout were found."))
    elif re.search(r"added\s+at\s+checkout|calculated\s+at\s+checkout|shown\s+at\s+checkout|plus\s+fees|fees?\s+at\s+checkout|extra\s+fee", lower, re.IGNORECASE):
        points.append(_point(CHECKLIST_BY_ID[11], False, "A mandatory fee is added only at checkout instead of in the price shown."))
    elif _HIDDEN_FEE_PATTERN.search(text) and not _FULL_PRICE_PATTERN.search(text):
        points.append(_point(CHECKLIST_BY_ID[11], False, "A fee is mentioned but the full total price is not shown up front."))
    else:
        points.append(_point(CHECKLIST_BY_ID[11], True, "Prices show the full amount with mandatory fees included."))

    # 12 Dark patterns
    dark_match = _DARK_PATTERN.search(text)
    preselected_extra = bool(_PRECHECKED_MARKETING_PATTERN.search(document)) and bool(_PAID_EXTRA_PATTERN.search(text))
    if dark_match:
        points.append(_point(CHECKLIST_BY_ID[12], False, f"Dark pattern wording found: “{dark_match.group(0)}”."))
    elif preselected_extra:
        points.append(_point(CHECKLIST_BY_ID[12], False, "A paid extra is pre-selected."))
    else:
        points.append(_point(CHECKLIST_BY_ID[12], True, "No fake urgency, pre-selected paid extras or guilt-trip wording were found."))

    # 13 Fake reviews
    fake_review = _FAKE_REVIEW_PATTERN.search(text)
    if fake_review:
        points.append(_point(CHECKLIST_BY_ID[13], False, f"Fake or placeholder review wording found: “{fake_review.group(0)}”."))
    else:
        points.append(_point(CHECKLIST_BY_ID[13], True, "No placeholder or invented reviews, ratings or testimonials were found."))

    # 14 Honest claims + AI disclaimer
    unproven = _CLAIM_PATTERN.search(text)
    ai_problem = False
    if ai_shown:
        ai_problem = not (_AI_DISCLAIMER_PATTERN.search(text) and _AI_CHECK_PATTERN.search(text))
    if unproven and ai_problem:
        points.append(_point(CHECKLIST_BY_ID[14], False, f"Unprovable claim “{unproven.group(0)}” and the AI disclaimer is missing."))
    elif unproven:
        points.append(_point(CHECKLIST_BY_ID[14], False, f"Unprovable claim found: “{unproven.group(0)}”."))
    elif ai_problem:
        points.append(_point(CHECKLIST_BY_ID[14], False, "AI output is shown but there is no plain notice that AI can be wrong and a person should check it."))
    else:
        points.append(_point(CHECKLIST_BY_ID[14], True, "No unprovable claims or invented awards were found; AI output, if shown, has a plain check-it notice."))

    # 15 Who runs the business
    identity_problems = _identity_problems(document)
    if identity_problems:
        points.append(_point(CHECKLIST_BY_ID[15], False, " ".join(identity_problems[:2])))
    elif not _has_contact_block(document, text):
        points.append(_point(CHECKLIST_BY_ID[15], False, "Real contact details for TZHHMsites are missing."))
    else:
        points.append(_point(CHECKLIST_BY_ID[15], True, "Shows TZHHMsites, real contact details and Hilal Shahid where a person is named."))

    # 16 Unsubscribe link
    if not _marketing_inputs(document):
        points.append(_point(CHECKLIST_BY_ID[16], True, "No marketing email signup was found."))
    elif re.search(r"unsubscribe", lower, re.IGNORECASE):
        points.append(_point(CHECKLIST_BY_ID[16], True, "The page explains how to unsubscribe from marketing emails."))
    else:
        points.append(_point(CHECKLIST_BY_ID[16], False, "A marketing signup exists but there is no unsubscribe wording."))

    # 17 Alt text
    missing_alt = 0
    generic_alt = 0
    for tag in _IMG_PATTERN.findall(document):
        alt_match = re.search(r"\balt\s*=\s*(?:\"([^\"]*)\"|'([^']*)')", tag, re.IGNORECASE)
        if alt_match is None:
            missing_alt += 1
            continue
        alt_value = (alt_match.group(1) if alt_match.group(1) is not None else alt_match.group(2) or "").strip()
        if alt_value and _ALT_GENERIC_PATTERN.match(alt_value):
            generic_alt += 1
    if missing_alt:
        points.append(_point(CHECKLIST_BY_ID[17], False, f"{missing_alt} image(s) are missing alt text."))
    elif generic_alt:
        points.append(_point(CHECKLIST_BY_ID[17], False, f"{generic_alt} image(s) have unhelpful alt text like 'image' or 'photo'."))
    else:
        points.append(_point(CHECKLIST_BY_ID[17], True, "Every image has useful alt text or empty alt text when decorative."))

    # 18 Colour contrast
    contrast = _contrast_failures(document)
    if contrast:
        points.append(_point(CHECKLIST_BY_ID[18], False, contrast[0]))
    else:
        points.append(_point(CHECKLIST_BY_ID[18], True, "Text colours meet 4.5:1 for normal text and 3:1 for large text."))

    # 19 Keyboard and form access
    keyboard = _keyboard_problems(document)
    if keyboard:
        points.append(_point(CHECKLIST_BY_ID[19], False, " ".join(keyboard[:2])))
    else:
        points.append(_point(CHECKLIST_BY_ID[19], True, "Focus styles, field labels, real controls and heading order are correct."))

    # 20 Licence credits
    credits_ok = bool(
        re.search(r"\b(?:licen[cs]e|licen[cs]ed|credits?)\b", lower, re.IGNORECASE)
        and re.search(r"\bMIT\b|open[- ]source|font licen[cs]e|OFL", text, re.IGNORECASE)
    )
    uses_omniroute = bool(re.search(r"omniroute|nexusroutes?|react|tailwind|gsap|jquery|bootstrap|lucide", document, re.IGNORECASE))
    credited_omniroute = bool(
        re.search(r"omniroute", lower, re.IGNORECASE)
        and re.search(r"\bMIT\b", text, re.IGNORECASE)
        and (re.search(r"omniroute", lower, re.IGNORECASE) and re.search(r"copyright|diegosouzapw|cheaper inference", lower, re.IGNORECASE))
    )
    if not credits_ok:
        points.append(_point(CHECKLIST_BY_ID[20], False, "No credits or licence section was found."))
    elif uses_omniroute and not credited_omniroute:
        points.append(_point(CHECKLIST_BY_ID[20], False, "Copied or NexusRoute/OmniRoute work is used without the OmniRoute MIT credit."))
    else:
        points.append(_point(CHECKLIST_BY_ID[20], True, "Credits and licence section keeps the MIT and font or asset credits."))

    # A point is auto-fixable only when the safe fixer can clear its actual gap.
    keyboard_focus_only = keyboard == ["No visible keyboard focus style."]
    for point in points:
        point_id = int(point["id"])
        can_fix = point_id in SAFE_FIX_IDS and not point["passed"]
        if point_id == 14:
            can_fix = ai_problem and not unproven
        elif point_id == 5:
            can_fix = not privacy
        elif point_id == 8:
            can_fix = False
        elif point_id == 19:
            can_fix = keyboard_focus_only
        point["auto_fixable"] = bool(can_fix and not point["passed"])
    required_failed = [int(p["id"]) for p in points if p["severity"] == "required" and not p["passed"]]
    recommended_failed = [int(p["id"]) for p in points if p["severity"] == "recommended" and not p["passed"]]
    return {
        "points": points,
        "total": len(points),
        "passed": all(p["passed"] for p in points),
        "launch_ready": not required_failed,
        "required_failed": required_failed,
        "recommended_failed": recommended_failed,
        "required_total": sum(1 for p in points if p["severity"] == "required"),
        "recommended_total": sum(1 for p in points if p["severity"] == "recommended"),
        "auto_fixable_ids": [int(p["id"]) for p in points if p["auto_fixable"]],
    }


def html_hash(html: str) -> str:
    return hashlib.sha256((html or "").encode("utf-8")).hexdigest()


def normalize_identity(html: str) -> str:
    """Fix the owner name, business casing and .test emails in generated HTML."""
    cleaned = html or ""
    cleaned = _BAD_OWNER_PATTERN.sub(OWNER_NAME, cleaned)
    cleaned = _TEST_EMAIL_PATTERN.sub(CONTACT_EMAIL, cleaned)
    cleaned = _BUSINESS_MENTION.sub(BUSINESS_NAME, cleaned)
    # The email address and URL keep lowercase; restore them after casing fixes.
    cleaned = cleaned.replace(f"{BUSINESS_NAME}@{BUSINESS_NAME}", CONTACT_EMAIL)
    cleaned = cleaned.replace("TZHHMsites@agentmail.to", CONTACT_EMAIL)
    cleaned = cleaned.replace(f"https://{BUSINESS_NAME}.hilalinventions.workers.dev", CONTACT_URL.rstrip("/"))
    return cleaned


def _privacy_section() -> str:
    return f"""
  <section id="privacy" data-legal-page="privacy" class="legal-section" aria-labelledby="privacy-title">
    <h2 id="privacy-title">Privacy Policy</h2>
    <p>This site and app are run by {BUSINESS_NAME}, operated by {OWNER_NAME}. Contact us at <a href="mailto:{CONTACT_EMAIL}">{CONTACT_EMAIL}</a>.</p>
    <h3>What we collect and why</h3>
    <p>We collect only the details you choose to send us, such as your name, email address and message, so we can reply and provide the service you asked for. Basic technical data may be kept to keep the service safe and working.</p>
    <h3>How we store and protect it</h3>
    <p>We store data only as long as needed for that purpose, protect it with reasonable access controls, and keep it in secure service providers.</p>
    <h3>Who we share it with</h3>
    <p>We do not sell personal data. We share it only with service providers that host the site, send email or process payments when needed for the service. A list of third-party tools used by this site is kept with this policy.</p>
    <h3>Cookies and tracking</h3>
    <p>This site uses only cookies or local storage needed to work. If any analytics or tracking tool is added later, this policy will list it and ask for your consent first.</p>
    <h3>Delete or correct your data</h3>
    <p>Email <a href="mailto:{CONTACT_EMAIL}">{CONTACT_EMAIL}</a> to ask for your account or personal data to be deleted or corrected. We reply within 30 days and confirm when the request is complete.</p>
    <h3>Children's data</h3>
    <p>This site and app are not directed to children under 13. Contact us if you believe a child sent us personal data and we will delete it.</p>
  </section>"""


def _terms_section() -> str:
    return f"""
  <section id="terms" data-legal-page="terms" class="legal-section" aria-labelledby="terms-title">
    <h2 id="terms-title">Terms of Service</h2>
    <p>These terms are between you and {BUSINESS_NAME}, operated by {OWNER_NAME} ({CONTACT_EMAIL}). By using this site or app you agree to these terms and the Acceptable Use policy.</p>
    <h3>User responsibilities and accounts</h3>
    <p>You are responsible for the information you send and for keeping any account details safe. Do not use this service in a way that breaks the law or harms others. We may suspend or close accounts that break these rules.</p>
    <h3>Payments, cancellation and refunds</h3>
    <p>Where we take payment, the full price including any mandatory fees is shown before you pay. If you pay for something, ask for a refund or cancellation within 14 days of payment by emailing {CONTACT_EMAIL}. We reply with the decision and, when a refund is due, pay it back within 14 days. Nothing here limits rights you have under consumer law.</p>
    <h3>Content ownership</h3>
    <p>You keep ownership of content you upload or send. You give us permission to use it only to provide the service. All site code, design and text remain the property of their owners.</p>
    <h3>Liability and disputes</h3>
    <p>The service is provided as it is. To the extent the law allows, we are not liable for indirect losses. These terms are governed by the laws that apply where the business operates. Talk to us first at {CONTACT_EMAIL} so we can try to resolve any dispute.</p>
    <h3>Changes</h3>
    <p>We may update these terms and will post the new version on this page.</p>
  </section>"""


def _acceptable_use_section() -> str:
    return f"""
  <section id="acceptable-use" data-legal-page="acceptable-use" class="legal-section" aria-labelledby="acceptable-title">
    <h2 id="acceptable-title">Acceptable Use</h2>
    <p>You must not use this site or app for anything that is illegal or harmful. In particular, you must not:</p>
    <ul>
      <li>break any law, harass or threaten anyone, or send spam;</li>
      <li>upload malware, viruses or code meant to damage or spy on others;</li>
      <li>collect other people's personal data without their permission;</li>
      <li>impersonate another person or business, or misrepresent who you are;</li>
      <li>scrape, overload or interfere with the site, its security or other people's use.</li>
    </ul>
    <p>We may suspend or remove access for conduct that breaks these rules and report serious abuse to the proper authorities. Questions: <a href="mailto:{CONTACT_EMAIL}">{CONTACT_EMAIL}</a>.</p>
  </section>"""


def _ai_section() -> str:
    return f"""
  <section id="ai-disclaimer" class="legal-section" aria-labelledby="ai-title">
    <h2 id="ai-title">AI disclaimer</h2>
    <p>Some content or answers on this site or app may be created with AI. AI can be wrong. A person should check it before relying on it. Contact {OWNER_NAME} at <a href="mailto:{CONTACT_EMAIL}">{CONTACT_EMAIL}</a> if something looks wrong.</p>
  </section>"""


def _credits_section() -> str:
    return f"""
  <section id="credits" class="legal-section" aria-labelledby="credits-title">
    <h2 id="credits-title">Credits and licences</h2>
    <p>Built with NexusRoute. {OMNIROUTE_CREDIT} Fonts are used under their open font licences (SIL Open Font License). Other code, text and images are original unless listed here.</p>
  </section>"""


def _children_section() -> str:
    return f"""
  <section id="children" class="legal-section" aria-labelledby="children-title">
    <h2 id="children-title">Children's data</h2>
    <p>This site and app are not directed to children under 13. Contact {OWNER_NAME} at <a href="mailto:{CONTACT_EMAIL}">{CONTACT_EMAIL}</a> if you believe a child sent personal data and we will delete it.</p>
  </section>"""


def _cookie_section() -> str:
    return f"""
  <section id="cookies" class="legal-section" aria-labelledby="cookies-title">
    <h2 id="cookies-title">Cookie Policy</h2>
    <p>This site may use cookies and local storage for basic function and analytics. Non-essential cookies load only after you accept them. You can reject non-essential cookies in the consent banner and change your choice at any time. Questions: <a href="mailto:{CONTACT_EMAIL}">{CONTACT_EMAIL}</a>.</p>
  </section>"""


def _identity_section() -> str:
    return f"""
  <section id="contact" class="legal-section" aria-labelledby="contact-title">
    <h2 id="contact-title">Who runs this business</h2>
    <p>This site and app are operated by {BUSINESS_NAME}, run by {OWNER_NAME}. Contact us at <a href="mailto:{CONTACT_EMAIL}">{CONTACT_EMAIL}</a> or visit <a href="{CONTACT_URL}">{CONTACT_URL}</a>.</p>
  </section>"""


def _legal_links() -> str:
    return (
        '<p class="legal-links">'
        '<a href="#privacy">Privacy</a> · '
        '<a href="#terms">Terms</a> · '
        '<a href="#acceptable-use">Acceptable Use</a> · '
        '<a href="#credits">Credits</a></p>'
    )


def _insert_before(html: str, block: str) -> str:
    for marker in ("</main>", "<footer", "</footer>", "</body>"):
        index = html.lower().find(marker)
        if index != -1:
            return html[:index] + block + "\n" + html[index:]
    return html + block


def fix_safe_gaps(html: str, *, kind: str = "site") -> tuple[str, list[int]]:
    """Apply only safe automatic fixes. Risky content changes stay for the owner."""
    original = html or ""
    before = evaluate_build(original, kind=kind)
    before_failed = {int(p["id"]) for p in before["points"] if not p["passed"]}
    cleaned = normalize_identity(original)
    credits_missing = not bool(
        re.search(r"id\s*=\s*[\"']credits[\"']", cleaned, re.IGNORECASE)
        or (re.search(r"credits?\s+and\s+licen[cs]es", cleaned, re.IGNORECASE))
    )
    missing_sections: list[str] = []
    privacy_missing = not _has_privacy(cleaned)
    if privacy_missing:
        missing_sections.append(_privacy_section())
    if not _has_terms(cleaned):
        missing_sections.append(_terms_section())
    if not _has_acceptable(cleaned):
        missing_sections.append(_acceptable_use_section())
    has_children = bool(
        re.search(r"not\s+(?:intended|directed|meant)\s+for\s+children|children\s+under\s+13|under\s+13|minors?", cleaned, re.IGNORECASE)
    )
    if not has_children and not privacy_missing:
        missing_sections.append(_children_section())
    trackers = _tracking_present(cleaned)
    cookie_present = bool(
        re.search(r"id\s*=\s*[\"']cookie", cleaned, re.IGNORECASE)
        or re.search(r"<h[1-3][^>]*>[^<]*cookie[^<]*</h[1-3]>", cleaned, re.IGNORECASE)
        or re.search(r"cookie\s+policy", cleaned, re.IGNORECASE)
    )
    if trackers and not cookie_present and not privacy_missing:
        missing_sections.append(_cookie_section())
    if not re.search(r"id\s*=\s*[\"']ai-disclaimer[\"']|ai\s+can\s+be\s+wrong", cleaned, re.IGNORECASE):
        missing_sections.append(_ai_section())
    if credits_missing:
        missing_sections.append(_credits_section())
    if not missing_sections and _identity_problems(cleaned):
        missing_sections.append(_identity_section())
    if missing_sections:
        block = (
            '\n  <div class="legal-pages" aria-label="Legal information">'
            + "".join(missing_sections)
            + "\n  "
            + _legal_links()
            + "\n  </div>\n"
        )
        cleaned = _insert_before(cleaned, block)
    # Add footer legal links if the page has no links to the three legal pages.
    if not re.search(r"href\s*=\s*[\"']#privacy[\"']", cleaned, re.IGNORECASE):
        cleaned = _insert_before(cleaned, _legal_links() + "\n")
    styles = " ".join(_STYLE_PATTERN.findall(cleaned))
    if not _FOCUS_STYLE_PATTERN.search(styles):
        focus = "<style>:focus-visible{outline:3px solid #1f5f8b;outline-offset:2px;}</style>"
        if "</head>" in cleaned.lower():
            index = cleaned.lower().find("</head>")
            cleaned = cleaned[:index] + focus + "\n" + cleaned[index:]
        else:
            cleaned = focus + cleaned
    after = evaluate_build(cleaned, kind=kind)
    after_passed = {int(p["id"]) for p in after["points"] if p["passed"]}
    fixed_ids = sorted(before_failed & after_passed)
    return cleaned, fixed_ids


def enforce_launch_checklist(html: str, *, kind: str = "site") -> str:
    """Builder default: apply the safe legal baseline to generated HTML."""
    fixed, _ids = fix_safe_gaps(html, kind=kind)
    return fixed


__all__ = [
    "BUILDER_LEGAL_RULES",
    "BUSINESS_NAME",
    "CHECKLIST_BY_ID",
    "CHECKLIST_ITEMS",
    "CONTACT_EMAIL",
    "CONTACT_URL",
    "OMNIROUTE_CREDIT",
    "OWNER_NAME",
    "evaluate_build",
    "enforce_launch_checklist",
    "fix_safe_gaps",
    "html_hash",
    "normalize_identity",
    "visible_text",
]
