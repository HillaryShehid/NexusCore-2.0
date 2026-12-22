"""Owner's live 3D guide: built-in site spec and real build gate.

The readable rules live in ``live_3d_guide.json`` next to ``site_design.py``.
Every site build, revision, review, pipeline build and publish runs
``evaluate_guide``. A failed check returns plain missing-item lines and the
build must fix and retry instead of shipping.
"""

from __future__ import annotations

import html as html_lib
import json
import re
from pathlib import Path
from typing import Any, Final

GUIDE_CONFIG_PATH: Final = Path(__file__).with_name("live_3d_guide.json")


def _load_guide() -> dict[str, Any]:
    data = json.loads(GUIDE_CONFIG_PATH.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not str(data.get("prompt", "")).strip():
        raise RuntimeError("live_3d_guide.json must contain the guide prompt.")
    if not isinstance(data.get("required_sections"), list) or not data["required_sections"]:
        raise RuntimeError("live_3d_guide.json must list the required sections.")
    return data


GUIDE_SPEC: Final = _load_guide()
LIVE_3D_GUIDE_PROMPT: Final = str(GUIDE_SPEC["prompt"]).strip()
LIVE_3D_GUIDE_REVIEW_PROMPT: Final = str(GUIDE_SPEC["review_prompt"]).strip()
GUIDE_REQUIRED_SECTIONS: Final = tuple(str(item) for item in GUIDE_SPEC["required_sections"])

_STYLE_PATTERN = re.compile(r"<style\b[^>]*>(.*?)</style\s*>", re.IGNORECASE | re.DOTALL)
_SCRIPT_PATTERN = re.compile(r"<script\b[^>]*>(.*?)</script\s*>", re.IGNORECASE | re.DOTALL)
_RADIUS_DECL_PATTERN = re.compile(r"border(?:-[a-z]+)?-radius\s*:\s*([^;}{]+)", re.IGNORECASE)
_CSS_VAR_PATTERN = re.compile(r"var\(\s*(--[\w-]+)\s*(?:,\s*([^)]+))?\)")
_CSS_VAR_DEF_PATTERN = re.compile(r"(--[\w-]+)\s*:\s*([^;}{]+)")
_RADIUS_NUMBER_PATTERN = re.compile(r"(-?\d*\.?\d+)\s*(px|rem|em|vw|vh|%|pt)?", re.IGNORECASE)
_TEST_EMAIL_PATTERN = re.compile(
    r"\b[A-Za-z0-9._%+-]+@(?:[A-Za-z0-9-]+\.)*test\b", re.IGNORECASE
)
_FILLER_PATTERN = re.compile(
    r"\blorem\s+ipsum\b|\bdolor\s+sit\s+amet\b|\byour\s+company\b"
    r"|\bplaceholder\s+text\b|\binsert\s+(?:your|a|the)\b|\bart\s+panel\s*:"
    r"|\bimage\s+placeholder\b|\bplaceholder\s+image\b|\bphoto\s+placeholder\b",
    re.IGNORECASE,
)
_EMOJI_PATTERN = re.compile(
    "[\U0001f000-\U0001faff\u2600-\u27bf\u2b50\u2b06\u2b07\u2194\u2195\u21a9\u21aa]"
)
_MODEL_OR_VIDEO_PATTERN = re.compile(
    r"<video\b|model-viewer|\.(?:glb|gltf|fbx|obj|usdz|hdr|exr)\b(?=[\"')\s?])",
    re.IGNORECASE,
)
_GLITCH_PATTERN = re.compile(
    r"\bdata-reveal\b|\bdata-count(?:er|up)?\b|\bcount-?up\b|\bmarquee\b"
    r"|\bparallax\b|\bglitch\b|\bscanline\b",
    re.IGNORECASE,
)
_BUILT_IN_CITY_PATTERN = re.compile(r"\bbuilt\s+in\s+[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?\b")

_SECTION_MARKERS: dict[str, str] = {
    "hero": r"(?:id|class|data-section)\s*=\s*[\"'][^\"']*\bhero\b",
    "close-up": r"(?:id|class|data-section)\s*=\s*[\"'][^\"']*\bclose(?:-?up|_up)?\b",
    "apart": r"(?:id|class|data-section)\s*=\s*[\"'][^\"']*\b(?:apart|exploded?)\b",
    "around": r"(?:id|class|data-section)\s*=\s*[\"'][^\"']*\b(?:around|orbit)\b",
    "rebuild": r"(?:id|class|data-section)\s*=\s*[\"'][^\"']*\b(?:rebuild|back[-_]?together)\b",
    "outro": r"(?:id|class|data-section)\s*=\s*[\"'][^\"']*\boutro\b",
}


def _visible_text(html: str) -> str:
    stripped = _SCRIPT_PATTERN.sub(" ", html or "")
    stripped = _STYLE_PATTERN.sub(" ", stripped)
    stripped = re.sub(r"<[^>]+>", " ", stripped)
    return " ".join(html_lib.unescape(stripped).split())


def _resolve_css_vars(css: str) -> str:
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
            replacement = values.get(match.group(1), match.group(2) or match.group(0))
            if replacement != match.group(0):
                changed = True
            return replacement

        resolved = _CSS_VAR_PATTERN.sub(replace, resolved)
        if not changed:
            break
    return resolved


def _radius_check(styles: str) -> tuple[int, int, list[str]]:
    declarations = _RADIUS_DECL_PATTERN.findall(_resolve_css_vars(styles))
    rounded = 0
    large = 0
    sharp: list[str] = []
    for value in declarations:
        max_px = 0.0
        is_rounded = False
        has_zero = False
        for number, unit in _RADIUS_NUMBER_PATTERN.findall(value):
            try:
                size = float(number)
            except ValueError:
                continue
            suffix = (unit or "").lower()
            if suffix == "%":
                if size <= 0:
                    has_zero = True
                if size >= 20:
                    is_rounded = True
                    max_px = max(max_px, 999.0)
                continue
            if size <= 0:
                has_zero = True
                continue
            if suffix in ("rem", "em"):
                px = size * 16.0
            elif suffix == "vw":
                px = size * 14.4
            elif suffix == "vh":
                px = size * 9.0
            elif suffix == "pt":
                px = size * 1.333
            else:
                px = size
            px = min(px, 999.0)
            max_px = max(max_px, px)
            if px >= 8:
                is_rounded = True
            if px >= 16:
                large += 1
        if is_rounded:
            rounded += 1
        if has_zero or (max_px > 0 and max_px <= 4.0):
            cleaned = " ".join(value.split())[:40]
            if cleaned and cleaned not in sharp:
                sharp.append(cleaned)
    return rounded, large, sharp


def _section_present(document: str, name: str) -> bool:
    marker = _SECTION_MARKERS.get(name, "")
    if marker and re.search(marker, document, re.IGNORECASE):
        return True
    readable = name.replace("-", r"[- ]?")
    return bool(
        re.search(
            rf"<h[1-3]\b[^>]*>[^<]*\b{readable}\b[^<]*</h[1-3]>",
            document,
            re.IGNORECASE,
        )
    )


def _font_family_count(document: str) -> int:
    count = 0
    for url in re.findall(r"fonts\.googleapis\.com[^\"'\s<>]+", document, re.IGNORECASE):
        count += len(re.findall(r"(?:^|[?&])family=", url))
    return count


def evaluate_guide(html: str) -> dict[str, Any]:
    """Run the live 3D guide checks against built HTML.

    Returns ``{"passed": bool, "missing": [plain lines], "checks": [...]}``.
    The missing list is written for a person, not as regex jargon.
    """
    document = html or ""
    styles = " ".join(_STYLE_PATTERN.findall(document))
    scripts = " ".join(_SCRIPT_PATTERN.findall(document))
    code = f"{document}\n{scripts}"
    visible = _visible_text(document)
    lower_styles = styles.lower()

    missing: list[str] = []
    checks: list[dict[str, Any]] = []

    def check(check_id: str, label: str, reason: str, passed: bool) -> None:
        checks.append(
            {"id": check_id, "label": label, "passed": bool(passed), "reason": "" if passed else reason}
        )
        if not passed and reason:
            missing.append(reason)

    # 1. Real 3D scene in code.
    has_three = bool(
        re.search(
            r"\bTHREE\.|three(?:\.min)?\.js|three\.module|from\s+[\"']three[\"']"
            r"|WebGLRenderer|getContext\(\s*[\"']webgl",
            code,
            re.IGNORECASE,
        )
    )
    has_canvas = bool(re.search(r"<canvas\b", document, re.IGNORECASE))
    check(
        "3d_scene",
        "Real 3D scene in code",
        "Add a real 3D scene built in code with three.js or WebGL on a <canvas>.",
        has_three and has_canvas,
    )

    # 2. No downloaded model or video.
    model_or_video = _MODEL_OR_VIDEO_PATTERN.search(document)
    check(
        "no_downloaded_assets",
        "No video or downloaded model",
        "Remove video files and downloaded models; build the object from code only.",
        model_or_video is None,
    )

    # 3. Fixed canvas behind content, overflow-x clip.
    fixed_canvas = bool(
        re.search(r"position\s*:\s*fixed", lower_styles)
        and re.search(r"z-index\s*:\s*0", lower_styles)
        and has_canvas
    )
    check(
        "fixed_canvas",
        "Fixed canvas behind the story",
        "Put one full-screen canvas at position: fixed and z-index: 0 behind the page content.",
        fixed_canvas,
    )
    check(
        "overflow_clip",
        "overflow-x clip",
        "Use overflow-x: clip on the page wrapper so sticky sections keep sticking.",
        bool(re.search(r"overflow-x\s*:\s*clip", lower_styles)),
    )

    # 4. Procedural geometry with bevels.
    procedural = bool(
        re.search(
            r"ExtrudeGeometry|LatheGeometry|ShapeGeometry|BufferGeometry",
            code,
        )
        and re.search(r"bevelEnabled|bevelSize|bevel", code, re.IGNORECASE)
    )
    check(
        "procedural_geometry",
        "Procedural beveled geometry",
        "Build the parts from code with beveled edges (ExtrudeGeometry or LatheGeometry with a bevel).",
        procedural,
    )

    # 5. Physical materials, two looks per part.
    physical_count = len(re.findall(r"MeshPhysicalMaterial", code))
    has_physical_props = bool(
        re.search(r"\bmetalness\b", code)
        and re.search(r"\broughness\b", code)
        and re.search(r"anisotropy|clearcoat|transmission|\bior\b|iridescence", code, re.IGNORECASE)
    )
    check(
        "physical_materials",
        "Physical materials",
        "Use MeshPhysicalMaterial with metalness, roughness and a physical finish (anisotropy, clearcoat, transmission or ior).",
        physical_count >= 1 and has_physical_props,
    )
    two_materials = physical_count >= 2 or bool(re.search(r"\.material\s*=\s*\[", code))
    check(
        "two_materials",
        "Satin face and polished edge",
        "Give each part two materials: a satin face and a polished edge.",
        two_materials,
    )

    # 6. Studio lighting and cursor rotation.
    studio = bool(
        re.search(r"PMREM|PMREMGenerator", code)
        and re.search(r"environment", code)
        and re.search(r"RectAreaLight|softbox|strip|panel\s*\(|studio", code, re.IGNORECASE)
    )
    check(
        "studio_lighting",
        "Studio lighting",
        "Build a PMREM studio environment with a softbox and strip lights inside the scene.",
        studio,
    )
    cursor_light = bool(
        re.search(r"environmentRotation", code)
        and re.search(r"pointermove|mousemove|pointermove|touchmove|pointer", code, re.IGNORECASE)
    )
    check(
        "cursor_studio",
        "Cursor rotates the studio",
        "Rotate the studio environment with the cursor using environmentRotation.",
        cursor_light,
    )

    # 7. Scroll drives the camera through cues.
    has_scroll = bool(
        re.search(
            r"addEventListener\(\s*[\"']scroll|onscroll\s*=|scrollY|scrollProgress"
            r"|getBoundingClientRect\(\)\.top",
            code,
            re.IGNORECASE,
        )
    )
    has_camera_move = bool(
        re.search(r"camera\.(?:position|rotation|quaternion|lookAt)", code)
    )
    cue_count = len(
        re.findall(
            r"\bat\s*:\s*(?:0(?:\.\d+)?|\.\d+)|data-cue\b",
            code,
            re.IGNORECASE,
        )
    )
    check(
        "scroll_camera",
        "Scroll moves the camera",
        "Drive the camera from scroll position with a cue list of at least three story cues.",
        has_scroll and has_camera_move and cue_count >= 3,
    )

    # 8. Required page sections.
    missing_sections = [
        name for name in GUIDE_REQUIRED_SECTIONS if not _section_present(document, name)
    ]
    section_count = len(re.findall(r"<section\b", document, re.IGNORECASE))
    sections_ok = not missing_sections and section_count >= len(GUIDE_REQUIRED_SECTIONS)
    section_reason = (
        "Add the required page sections: " + ", ".join(missing_sections) + "."
        if missing_sections
        else "Add all six story sections: hero, close-up, apart, around, rebuild and outro."
    )
    check("required_sections", "Required page sections", section_reason, sections_ok)

    # 9. Exploded view, callouts, blueprint, hold/Web Audio.
    exploded = bool(
        re.search(r"explode|exploded", code, re.IGNORECASE)
        and re.search(r"\blift\b|\border\b", code, re.IGNORECASE)
    )
    check(
        "exploded_view",
        "Staggered exploded view",
        "Add a staggered exploded view where parts lift in order and come back together.",
        exploded,
    )
    callouts = bool(
        re.search(r"leader", code, re.IGNORECASE)
        and re.search(r"callout|data-callout|label", code, re.IGNORECASE)
        and re.search(r"\.project\s*\(|project\s*\(", code, re.IGNORECASE)
    )
    check(
        "callouts",
        "Two-column callouts with leader lines",
        "Add two-column callout labels with leader lines, projected from 3D points to the screen.",
        callouts,
    )
    check(
        "blueprint_toggle",
        "Blueprint toggle",
        "Add a blueprint toggle button that swaps every surface for its edges.",
        bool(re.search(r"blueprint", code, re.IGNORECASE)),
    )
    hold = bool(
        re.search(r"pointerdown|mousedown|touchstart", code, re.IGNORECASE)
        and re.search(r"pointerup|mouseup|touchend", code, re.IGNORECASE)
        and re.search(r"progress|stroke-dashoffset|conic-gradient", code, re.IGNORECASE)
    )
    check(
        "hold_interaction",
        "Hold interaction with progress ring",
        "Add a hold-to-use interaction button with a progress ring.",
        hold,
    )
    audio_ok = bool(re.search(r"AudioContext|webkitAudioContext", code))
    check(
        "web_audio",
        "Web Audio sound",
        "Add Web Audio sound made in code (no audio files).",
        audio_ok,
    )

    # 10. Post chain and adaptive quality.
    post = bool(
        re.search(r"EffectComposer|UnrealBloomPass|bloom", code, re.IGNORECASE)
        and re.search(r"ACESFilmicToneMapping|\bACES\b|toneMapping", code, re.IGNORECASE)
        and re.search(r"grain|FilmPass|noise", code, re.IGNORECASE)
    )
    check(
        "post_chain",
        "Bloom, ACES and grain",
        "Add post-processing with bloom, ACES tone mapping and film grain.",
        post,
    )
    adaptive = bool(
        re.search(r"devicePixelRatio", code)
        and re.search(r"1\.75", code)
        and re.search(r"fps|frameTime|frame_time", code, re.IGNORECASE)
    )
    check(
        "adaptive_quality",
        "Adaptive quality",
        "Cap pixel ratio at 1.75 and step quality down when fps drops below 40.",
        adaptive,
    )
    check(
        "shader_compile",
        "Compile shaders behind the loader",
        "Compile shaders behind the loader (compileAsync or renderer.compile) to avoid hitching.",
        bool(re.search(r"compileAsync|renderer\.compile|\.compile\s*\(", code)),
    )
    check(
        "reduced_motion",
        "Reduced motion fallback",
        "Add a prefers-reduced-motion fallback with a still frame.",
        bool(re.search(r"prefers-reduced-motion", document, re.IGNORECASE)),
    )

    # 11. Type, spacing, fonts.
    fluid_type = len(re.findall(r"font-size\s*:\s*clamp\(", styles, re.IGNORECASE))
    readable_line = bool(
        re.search(
            r"line-height\s*:\s*(?:1\.[4-8]|1[4-8]\d%)\b", styles, re.IGNORECASE
        )
    )
    check(
        "type_rules",
        "Fluid type and line-height",
        "Use a fluid clamp() display type scale and readable body line-height.",
        fluid_type >= 2 and readable_line,
    )
    spacing_count = len(
        re.findall(
            r"padding(?:-[a-z]+)?\s*:\s*[^;}]*(?:clamp\(|[2-9]\d(?:px|rem|em|vw|vh))",
            styles,
            re.IGNORECASE,
        )
    )
    check(
        "spacing_rules",
        "Generous spacing",
        "Use generous section spacing (padding or gaps of 24px or more).",
        spacing_count >= 2,
    )
    has_web_font = bool(
        re.search(r"fonts\.googleapis\.com|@font-face\b", document, re.IGNORECASE)
    )
    families = _font_family_count(document)
    check(
        "font_rule",
        "At most two web fonts",
        "Load a display and body web font, with at most two font families.",
        has_web_font and families <= 2,
    )

    # 12. Rounded shapes and no sharp corners.
    rounded, large, sharp = _radius_check(styles)
    check(
        "rounded_shapes",
        "Rounded shapes",
        "Use rounded cards, controls and pill buttons throughout the page.",
        rounded >= 4 and large >= 1,
    )
    check(
        "no_sharp_corners",
        "No sharp corners",
        "Remove sharp corners: no border-radius of 0-4px on surfaces"
        + (f" (found: {', '.join(sharp[:3])})." if sharp else "."),
        not sharp,
    )

    # 13. Keep existing rules.
    glitch = _GLITCH_PATTERN.search(document)
    check(
        "no_glitch_motion",
        "No glitch or count-up motion",
        "Remove glitchy, count-up, marquee or parallax motion; use only the guide's camera and interaction motion.",
        glitch is None,
    )
    city_copy = _BUILT_IN_CITY_PATTERN.search(visible)
    check(
        "no_built_in_copy",
        "No 'built in city' copy",
        "Remove 'built in <city>' style copy; use only real facts from the brief.",
        city_copy is None,
    )
    placeholder = bool(_FILLER_PATTERN.search(visible) or _FILLER_PATTERN.search(document))
    test_email = bool(_TEST_EMAIL_PATTERN.search(document))
    check(
        "no_placeholder_or_test",
        "No placeholder copy or .test email",
        "Remove placeholder copy and .test email addresses.",
        not placeholder and not test_email,
    )
    emoji = bool(_EMOJI_PATTERN.search(visible))
    check(
        "no_emoji",
        "No emoji",
        "Remove emoji and use real inline SVG icons or none.",
        not emoji,
    )
    img_tags = re.findall(r"<img\b[^>]*>", document, re.IGNORECASE | re.DOTALL)
    missing_alt = sum(
        1
        for tag in img_tags
        if not re.search(r"\balt\s*=", tag, re.IGNORECASE)
    )
    check(
        "image_alt",
        "Real alt text",
        "Give every image useful alt text.",
        missing_alt == 0,
    )

    return {
        "passed": not missing,
        "missing": missing,
        "checks": checks,
        "total": len(checks),
        "failed": len(missing),
    }


def guide_missing_reasons(html: str) -> list[str]:
    """Plain list of the live 3D guide items a built page is missing."""
    return list(evaluate_guide(html)["missing"])


def guide_failure_message(missing: list[str]) -> str:
    """One plain error message with every missing guide item."""
    lines = [f"- {line}" for line in missing if line]
    if not lines:
        return "The site did not pass the live 3D guide check."
    return "The site did not pass the live 3D guide check:\n" + "\n".join(lines)


def guide_repair_prompt(
    current_html: str,
    original_prompt: str,
    missing: list[str],
    *,
    mode: str = "build",
    instruction: str | None = None,
    section: str | None = None,
    vibe: str | None = None,
) -> str:
    """Ask the model to fix every missing guide item and return full HTML."""
    gaps = "\n".join(f"- {line}" for line in missing if line) or "- Review the guide rules."
    if mode == "build":
        task = (
            "The site you just returned failed the live 3D guide check. Fix every gap below "
            "and return the complete corrected HTML document. Do not remove the 3D scene, "
            "scroll camera, studio lighting, physical materials, callouts, blueprint toggle, "
            "hold interaction, Web Audio or post chain."
        )
    elif mode == "followup":
        change = " ".join((instruction or "").split())
        task = (
            f"Apply this owner change: {change}. The updated site failed the live 3D guide "
            "check. Fix every gap below as well and return the complete corrected HTML document."
        )
    elif mode == "section":
        target = " ".join((section or "").split()) or "the section"
        task = (
            f"Rewrite the section “{target}”. The result failed the live 3D guide check. "
            "Fix every gap below as well and return the complete corrected HTML document."
        )
    else:
        task = (
            "Make the site clearly different and original. The result failed the live 3D "
            "guide check. Replace any template or preset copy with original code and fix "
            "every gap below. Return the complete corrected HTML document."
        )
    vibe_note = f"Mood note (secondary to the guide): {vibe}\n\n" if vibe else ""
    return (
        "You are fixing a live 3D website so it passes the owner's live 3D guide check.\n\n"
        f"Original brief:\n{original_prompt}\n\n"
        f"{vibe_note}"
        f"Task:\n{task}\n\n"
        f"Missing guide items to fix:\n{gaps}\n\n"
        "Use the live 3D guide rules in the system context exactly. Keep the real business "
        "facts, legal pages and contact details. Return only the complete HTML document.\n\n"
        f"Current HTML:\n<current_site>\n{current_html}\n</current_site>"
    )


__all__ = [
    "GUIDE_CONFIG_PATH",
    "GUIDE_REQUIRED_SECTIONS",
    "GUIDE_SPEC",
    "LIVE_3D_GUIDE_PROMPT",
    "LIVE_3D_GUIDE_REVIEW_PROMPT",
    "evaluate_guide",
    "guide_failure_message",
    "guide_missing_reasons",
    "guide_repair_prompt",
]
