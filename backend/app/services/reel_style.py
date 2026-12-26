"""style.md per brand: defaults, parser, writer and draft from references."""

from __future__ import annotations

import copy
from typing import Any

DEFAULT_SPEC: dict[str, Any] = {
    "brand": "Hilal",
    "fonts": {"caption": "Anton", "ui": "Inter", "mono": "JetBrains Mono"},
    "colors": {
        "primary": "#5ff0d3",
        "accent": "#ffe14d",
        "background": "#04080a",
        "panel": "#10191c",
        "caption": "#ffffff",
    },
    "caption": {
        "size": 96,
        "position": "center",
        "words_per_caption": 3,
        "uppercase": True,
    },
    "pacing": {"cut_every": 2.4, "zoom": 1.04},
    "hook": {
        "max_seconds": 3,
        "label_style": "TOOL #3",
        "rules": [
            "Open with the sharpest claim in the first two seconds.",
            "Keep one idea per sentence and cut every 2 to 3 seconds.",
            "Use a question or a bold number to hold attention.",
            "End with one clear next step.",
        ],
    },
}

BRANDS = {
    "hilal": "Hilal",
    "tzhhm": "TZHHM clients",
}


def _hex_color(value: str, fallback: str) -> str:
    text = str(value or "").strip().strip('"').strip("'")
    if len(text) in (4, 7) and text.startswith("#"):
        try:
            int(text[1:], 16)
        except ValueError:
            return fallback
        return text.lower()
    return fallback


def default_spec(brand: str, client_name: str = "") -> dict[str, Any]:
    spec = copy.deepcopy(DEFAULT_SPEC)
    key = (brand or "hilal").strip().lower()
    if key == "tzhhm":
        spec["brand"] = f"TZHHM clients{(' · ' + client_name) if client_name else ''}"
        spec["colors"]["accent"] = "#5ff0d3"
        spec["colors"]["primary"] = "#ffffff"
        spec["hook"]["label_style"] = "TIP #1"
        spec["hook"]["rules"] = [
            "Open with the local result or the customer problem in one line.",
            "Name the business naturally; never sound like an advert read.",
            "Show one proof point on screen with the dashboard card.",
            "Close with the town or service area and one clear next step.",
        ]
    else:
        spec["brand"] = "Hilal"
    return spec


def render_style_md(spec: dict[str, Any], notes: list[str] | None = None) -> str:
    lines = [
        f"# style.md — {spec.get('brand') or 'Hilal'} reels",
        "",
        "brand: " + str(spec.get("brand") or "Hilal"),
        "",
        "fonts:",
    ]
    for key in ("caption", "ui", "mono"):
        lines.append(f"  {key}: {spec['fonts'].get(key, '')}")
    lines.append("")
    lines.append("colors:")
    for key in ("primary", "accent", "background", "panel", "caption"):
        lines.append(f"  {key}: {spec['colors'].get(key, '')}")
    lines.append("")
    lines.append("caption:")
    lines.append(f"  size: {int(spec['caption'].get('size', 96))}")
    lines.append(f"  position: {spec['caption'].get('position', 'center')}")
    lines.append(f"  words_per_caption: {int(spec['caption'].get('words_per_caption', 3))}")
    lines.append(f"  uppercase: {'true' if spec['caption'].get('uppercase', True) else 'false'}")
    lines.append("")
    lines.append("pacing:")
    lines.append(f"  cut_every: {float(spec['pacing'].get('cut_every', 2.4)):.2f}")
    lines.append(f"  zoom: {float(spec['pacing'].get('zoom', 1.04)):.2f}")
    lines.append("")
    lines.append("hook:")
    lines.append(f"  max_seconds: {int(spec['hook'].get('max_seconds', 3))}")
    lines.append(f"  label_style: {spec['hook'].get('label_style', 'TOOL #3')}")
    lines.append("  rules:")
    for rule in spec["hook"].get("rules", []):
        lines.append(f"    - {rule}")
    if notes:
        lines.append("")
        lines.append("# Notes from measured reference reels")
        for note in notes:
            lines.append(f"# {note}")
    return "\n".join(lines).strip() + "\n"


def default_style_md(brand: str, client_name: str = "") -> str:
    return render_style_md(default_spec(brand, client_name))


def parse_style_md(text: str, brand: str = "hilal") -> dict[str, Any]:
    """Read the simple style.md format back into a spec, with safe defaults."""
    spec = default_spec(brand)
    section = ""
    in_rules = False
    rules: list[str] = []
    for raw in (text or "").splitlines():
        line = raw.rstrip()
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if not line.startswith(" ") and stripped.endswith(":"):
            section = stripped[:-1].strip().lower()
            in_rules = False
            continue
        if section == "hook" and stripped == "rules:":
            in_rules = True
            continue
        if in_rules and stripped.startswith("- "):
            rules.append(stripped[2:].strip()[:240])
            continue
        if in_rules:
            in_rules = False
        if ":" not in stripped:
            continue
        key, value = stripped.split(":", 1)
        key = key.strip().lower()
        value = value.strip().strip('"').strip("'")
        if not section:
            if key == "brand" and value:
                spec["brand"] = value[:120]
            continue
        if section == "fonts" and key in spec["fonts"]:
            spec["fonts"][key] = value[:80] or spec["fonts"][key]
        elif section == "colors" and key in spec["colors"]:
            spec["colors"][key] = _hex_color(value, spec["colors"][key])
        elif section == "caption" and key in spec["caption"]:
            if key in ("size", "words_per_caption"):
                try:
                    number = int(float(value))
                except ValueError:
                    continue
                if key == "size":
                    spec["caption"][key] = max(40, min(180, number))
                else:
                    spec["caption"][key] = max(1, min(6, number))
            elif key == "position":
                spec["caption"][key] = value if value in ("top", "center", "bottom") else "center"
            elif key == "uppercase":
                spec["caption"][key] = value.lower() in ("true", "yes", "1", "on")
        elif section == "pacing" and key in spec["pacing"]:
            try:
                number = float(value)
            except ValueError:
                continue
            if key == "cut_every":
                spec["pacing"][key] = max(0.8, min(8.0, number))
            else:
                spec["pacing"][key] = max(1.0, min(1.3, number))
        elif section == "hook":
            if key == "max_seconds":
                try:
                    spec["hook"][key] = max(1, min(8, int(float(value))))
                except ValueError:
                    pass
            elif key == "label_style" and value:
                spec["hook"][key] = value[:40]
    if rules:
        spec["hook"]["rules"] = rules[:8]
    return spec


def draft_style_from_analyses(
    brand: str,
    analyses: list[dict[str, Any]],
    *,
    client_name: str = "",
    name: str = "",
) -> tuple[str, list[str]]:
    """Build a first style.md draft from 2 or 3 measured reference reels."""
    spec = default_spec(brand, client_name)
    notes: list[str] = []
    ok = [item for item in analyses if item.get("ok")]
    if not ok:
        notes.append("No reference reel could be measured, so this draft keeps the default style.")
        return render_style_md(spec, notes), notes

    durations = [float(item["duration"]) for item in ok if item.get("duration")]
    cut_rates = [float(item["cuts_per_minute"]) for item in ok if item.get("cuts_per_minute")]
    if durations:
        spec["pacing"]["cut_every"] = round(
            max(0.8, min(8.0, sum(cut_rates) / len(cut_rates))) if cut_rates else 2.4, 2
        )
        notes.append(
            f"Measured {len(ok)} reference reel(s); lengths {min(durations):.0f} to {max(durations):.0f} seconds."
        )
    if cut_rates:
        notes.append(
            f"Average shot length from scene cuts: {sum(cut_rates) / len(cut_rates):.2f} seconds per cut."
        )
    else:
        notes.append("Scene cuts were not measured; pacing keeps the default.")

    # Pick the most common bright accent colour found in the top third of frames.
    accent_votes: dict[str, int] = {}
    for item in ok:
        accent = str(item.get("accent_color") or "").lower()
        if accent:
            accent_votes[accent] = accent_votes.get(accent, 0) + 1
    if accent_votes:
        accent = max(accent_votes.items(), key=lambda pair: pair[1])[0]
        spec["colors"]["accent"] = accent
        notes.append(f"Top accent colour measured on reference frames: {accent}.")

    caption_boxes = [item.get("caption_band") for item in ok if item.get("caption_band")]
    if caption_boxes:
        bands = [str(value) for value in caption_boxes]
        position = max(set(bands), key=bands.count)
        if position in ("top", "center", "bottom"):
            spec["caption"]["position"] = position
        notes.append(f"Brightest text band on reference frames is in the {spec['caption']['position']} third.")

    fps_values = [float(item["fps"]) for item in ok if item.get("fps")]
    if fps_values:
        notes.append(f"Reference frame rate: {max(fps_values):.0f} fps.")

    notes.append("Caption size, fonts and hook rules keep safe defaults until you edit style.md.")
    md = render_style_md(spec, notes)
    if name:
        md = md.replace(f"# style.md — {spec['brand']} reels", f"# style.md — {name}", 1)
    return md, notes
