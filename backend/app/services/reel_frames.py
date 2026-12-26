"""Clipper template frames: PIL drawing, HTML composition and SRT helpers.

The built-in frame painter draws the same template that the HTML composition
describes: chip label, timer, mock dashboard proof card, big word-by-word
captions with the active word in yellow, and an avatar/speaker frame.
"""

from __future__ import annotations

import html
import json
import math
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from app.services.reel_tools import FONT_DIR, FONT_FILES


def _hex(value: str, fallback: str) -> tuple[int, int, int]:
    text = str(value or "").strip().lstrip("#")
    if len(text) == 3:
        text = "".join(char * 2 for char in text)
    try:
        if len(text) == 6:
            return int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16)
    except ValueError:
        pass
    return _hex(fallback, "#ffffff")


def _rgba(color: tuple[int, int, int], alpha: int = 255) -> tuple[int, int, int, int]:
    return color[0], color[1], color[2], max(0, min(255, int(alpha)))


def _load_font(kind: str, size: int, weight: int | None = None) -> ImageFont.FreeTypeFont:
    path = FONT_DIR / FONT_FILES.get(kind, FONT_FILES["ui"])
    font = ImageFont.truetype(str(path), max(8, int(size)))
    if weight is not None:
        try:
            axes = font.get_variation_axes()
            values = []
            for axis in axes:
                name = str(axis.get("name", "")).lower()
                if "weight" in name:
                    values.append(weight)
                elif "optical" in name:
                    values.append(32)
                else:
                    values.append(axis.get("default", 400))
            if values:
                font.set_variation_by_axes(values)
        except Exception:  # noqa: BLE001 - static fonts have no variation axes
            pass
    return font


def _fit_font(
    draw: ImageDraw.ImageDraw, text: str, kind: str, start: int, max_width: int, weight: int | None, stroke: int = 0
) -> ImageFont.FreeTypeFont:
    size = max(10, int(start))
    for _ in range(24):
        font = _load_font(kind, size, weight)
        width = draw.textbbox((0, 0), text, font=font, stroke_width=stroke)[2]
        if width <= max_width or size <= 12:
            return font
        size = int(size * 0.9)
    return _load_font(kind, 12, weight)


def _rounded(draw: ImageDraw.ImageDraw, box: tuple[float, float, float, float], radius: float, **kwargs: Any) -> None:
    draw.rounded_rectangle(tuple(int(round(value)) for value in box), radius=max(1, int(round(radius))), **kwargs)


def _fmt_time(seconds: float) -> str:
    total = max(0, int(seconds))
    return f"{total // 60}:{total % 60:02d}"


class FramePainter:
    """Paints one 9:16 frame of the clipper template at any time t."""

    def __init__(
        self,
        width: int,
        height: int,
        *,
        style: dict[str, Any],
        meta: dict[str, Any],
        captions: list[dict[str, Any]],
        duration: float,
        overlay: bool = False,
    ) -> None:
        self.W = int(width)
        self.H = int(height)
        self.k = self.W / 1080.0
        self.style = style
        self.meta = meta
        self.captions = captions
        self.duration = max(0.5, float(duration))
        self.overlay = overlay
        colors = style.get("colors", {})
        self.primary = _hex(colors.get("primary", "#5ff0d3"), "#5ff0d3")
        self.accent = _hex(colors.get("accent", "#ffe14d"), "#ffe14d")
        self.bg = _hex(colors.get("background", "#04080a"), "#04080a")
        self.panel = _hex(colors.get("panel", "#10191c"), "#10191c")
        self.caption_color = _hex(colors.get("caption", "#ffffff"), "#ffffff")
        self.caption_size = int(style.get("caption", {}).get("size", 96))
        self.uppercase = bool(style.get("caption", {}).get("uppercase", True))
        self.position = str(style.get("caption", {}).get("position", "center"))
        self.pacing = style.get("pacing", {})
        self.cut_every = max(0.8, float(self.pacing.get("cut_every", 2.4)))
        self.zoom = max(1.0, min(1.3, float(self.pacing.get("zoom", 1.04))))
        if str(meta.get("template", "clipper")) == "clean":
            self.zoom = 1.0 + (self.zoom - 1.0) * 0.4
        self.template = str(meta.get("template", "clipper"))
        self.bg_big: Image.Image | None = None
        if not overlay:
            self.bg_big = self._make_background()

    # ------------------------------------------------------------ background
    def _make_background(self) -> Image.Image:
        big_w = int(self.W * 1.22)
        big_h = int(self.H * 1.22)
        base = Image.new("RGB", (big_w, big_h), self.bg)
        # Vertical lift toward a deep teal at the bottom.
        top = self.bg
        bottom = tuple(min(255, int(channel + 14)) for channel in self.bg)
        gradient = Image.new("RGB", (1, big_h))
        for y in range(big_h):
            share = y / max(1, big_h - 1)
            gradient.putpixel(
                (0, y),
                tuple(int(top[i] + (bottom[i] - top[i]) * share) for i in range(3)),
            )
        base = gradient.resize((big_w, big_h))
        glow = Image.new("RGBA", (big_w, big_h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(glow)
        radius = int(big_w * 0.52)
        draw.ellipse(
            (int(big_w * 0.05), int(big_h * 0.12), int(big_w * 0.05) + radius * 2, int(big_h * 0.12) + radius * 2),
            fill=_rgba(self.primary, 46),
        )
        radius2 = int(big_w * 0.42)
        draw.ellipse(
            (big_w - radius2 - int(big_w * 0.12), int(big_h * 0.68), big_w - int(big_w * 0.12), int(big_h * 0.68) + radius2 * 2),
            fill=(139, 124, 246, 34),
        )
        glow = glow.filter(ImageFilter.GaussianBlur(radius=int(big_w * 0.11)))
        base_rgba = base.convert("RGBA")
        base_rgba = Image.alpha_composite(base_rgba, glow)
        # Faint dotted grid for depth.
        dots = ImageDraw.Draw(base_rgba)
        step = max(18, int(64 * self.k))
        for x in range(0, big_w, step):
            for y in range(0, big_h, step):
                dots.ellipse((x, y, x + max(1, int(2 * self.k)), y + max(1, int(2 * self.k))), fill=(238, 244, 242, 16))
        return base_rgba

    def _background_at(self, t: float) -> Image.Image:
        assert self.bg_big is not None
        big_w, big_h = self.bg_big.size
        phase = (t % self.cut_every) / self.cut_every
        scene = int(t // self.cut_every)
        # Quick zoom in, then a soft step back on the next cut.
        bounce = 1.0 - (1.0 - phase) ** 2
        factor = 1.0 + (self.zoom - 1.0) * (0.35 + 0.65 * bounce)
        crop_w = big_w / factor
        crop_h = big_h / factor
        drift_x = math.sin(scene * 1.7) * (big_w - crop_w) * (0.35 if scene % 2 else 0.25)
        drift_y = math.cos(scene * 1.3) * (big_h - crop_h) * 0.3
        left = max(0.0, min(big_w - crop_w, (big_w - crop_w) / 2 + drift_x))
        top = max(0.0, min(big_h - crop_h, (big_h - crop_h) / 2 + drift_y))
        crop = self.bg_big.crop((int(left), int(top), int(left + crop_w), int(top + crop_h)))
        return crop.resize((self.W, self.H), Image.Resampling.BILINEAR).convert("RGBA")

    # ------------------------------------------------------------------ frame
    def paint(self, t: float) -> Image.Image:
        k = self.k
        W, H = self.W, self.H
        if self.overlay:
            image = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            # Dim the video a little so white captions stay readable.
            shade = Image.new("RGBA", (W, H), (4, 8, 10, 96))
            image = Image.alpha_composite(image, shade)
        else:
            image = self._background_at(t)

        layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        draw = ImageDraw.Draw(layer)
        self._draw_chip(draw, k)
        self._draw_timer(draw, t, k)
        self._draw_dashboard(draw, t, k)
        self._draw_captions(draw, t, k)
        self._draw_speaker(draw, t, k)
        self._draw_progress(draw, t, k)
        image = Image.alpha_composite(image, layer)
        return image if self.overlay else image.convert("RGB")

    # -------------------------------------------------------------- top chrome
    def _draw_chip(self, draw: ImageDraw.ImageDraw, k: float) -> None:
        text = str(self.meta.get("chip") or self.style.get("hook", {}).get("label_style") or "TOOL #3").upper()[:22]
        font = _load_font("mono", int(30 * k), 700)
        bbox = draw.textbbox((0, 0), text, font=font)
        text_w = (bbox[2] - bbox[0]) / max(1e-6, 1)
        pad = int(26 * k)
        dot = int(9 * k)
        left = int(72 * k)
        top = int(96 * k)
        height = int(64 * k)
        width = int(pad * 2 + dot * 2 + 14 * k + text_w)
        _rounded(draw, (left, top, left + width, top + height), height / 2, fill=_rgba(self.panel, 228), outline=_rgba(self.primary, 110), width=max(1, int(2 * k)))
        cx = left + pad + dot
        cy = top + height / 2
        draw.ellipse((cx - dot, cy - dot, cx + dot, cy + dot), fill=_rgba(self.primary, 255))
        draw.text((left + pad + dot * 2 + int(14 * k), cy), text, font=font, fill=(238, 244, 242, 255), anchor="lm")

    def _draw_timer(self, draw: ImageDraw.ImageDraw, t: float, k: float) -> None:
        text = _fmt_time(t)
        font = _load_font("mono", int(30 * k), 600)
        bbox = draw.textbbox((0, 0), text, font=font)
        text_w = bbox[2] - bbox[0]
        pad = int(22 * k)
        icon = int(15 * k)
        height = int(64 * k)
        right = int(1008 * k)
        top = int(96 * k)
        width = int(pad * 2 + icon * 2 + 12 * k + text_w)
        left = right - width
        _rounded(draw, (left, top, right, top + height), height / 2, fill=_rgba(self.panel, 228), outline=(255, 255, 255, 34), width=max(1, int(2 * k)))
        cx = left + pad + icon
        cy = top + height / 2
        draw.ellipse((cx - icon, cy - icon, cx + icon, cy + icon), outline=_rgba(self.primary, 240), width=max(2, int(3 * k)))
        draw.line((cx, cy, cx, cy - icon * 0.55), fill=_rgba(self.primary, 240), width=max(2, int(3 * k)))
        draw.line((cx, cy, cx + icon * 0.45, cy + icon * 0.2), fill=_rgba(self.primary, 240), width=max(2, int(3 * k)))
        draw.text((left + pad + icon * 2 + int(12 * k), cy), text, font=font, fill=(238, 244, 242, 255), anchor="lm")

    # ------------------------------------------------------- mock proof card
    def _draw_dashboard(self, draw: ImageDraw.ImageDraw, t: float, k: float) -> None:
        left, top, right, bottom = int(84 * k), int(214 * k), int(996 * k), int(700 * k)
        radius = int(40 * k)
        # Gentle float and zoom pulse on the proof card.
        phase = (t % self.cut_every) / self.cut_every
        pulse = 1.0 + 0.012 * math.sin(phase * math.pi)
        cx, cy = (left + right) / 2, (top + bottom) / 2
        half_w = (right - left) / 2 * pulse
        half_h = (bottom - top) / 2 * pulse
        box = (cx - half_w, cy - half_h, cx + half_w, cy + half_h)
        _rounded(draw, box, radius, fill=_rgba(self.panel, 236), outline=_rgba(self.primary, 72), width=max(1, int(2 * k)))
        # Header dots and title.
        dot_r = int(8 * k)
        for index in range(3):
            x = left + int((34 + index * 24) * k)
            y = top + int(36 * k)
            color = _rgba(self.primary, 220) if index == 0 else (255, 255, 255, 46)
            draw.ellipse((x - dot_r, y - dot_r, x + dot_r, y + dot_r), fill=color)
        title_font = _load_font("ui", int(24 * k), 700)
        draw.text((left + int(112 * k), top + int(36 * k)), "Nexus dashboard", font=title_font, fill=(238, 244, 242, 255), anchor="lm")
        # Live pill.
        live_font = _load_font("mono", int(17 * k), 600)
        live_box = (right - int(206 * k), top + int(18 * k), right - int(24 * k), top + int(56 * k))
        _rounded(draw, live_box, (live_box[3] - live_box[1]) / 2, fill=_rgba(self.primary, 34), outline=_rgba(self.primary, 90), width=max(1, int(1 * k)))
        draw.ellipse((live_box[0] + int(16 * k), top + int(32 * k), live_box[0] + int(26 * k), top + int(42 * k)), fill=_rgba(self.primary, 255))
        draw.text((live_box[0] + int(36 * k), top + int(37 * k)), "LIVE", font=live_font, fill=_rgba(self.primary, 255), anchor="lm")
        # Three metric tiles with honest labels and moving bars (no fake numbers).
        tiles = [("Automations", 0.72), ("Leads", 0.58), ("Follow-ups", 0.84)]
        gap = int(18 * k)
        inset = int(30 * k)
        inner_left = left + inset
        inner_right = right - inset
        tile_top = top + int(82 * k)
        tile_bottom = top + int(236 * k)
        tile_w = (inner_right - inner_left - gap * 2) / 3
        label_font = _load_font("ui", int(21 * k), 600)
        tiny_font = _load_font("mono", int(15 * k), 500)
        for index, (label, base) in enumerate(tiles):
            x0 = inner_left + index * (tile_w + gap)
            x1 = x0 + tile_w
            _rounded(draw, (x0, tile_top, x1, tile_bottom), 22 * k, fill=(255, 255, 255, 12), outline=(255, 255, 255, 22), width=1)
            draw.text((x0 + int(20 * k), tile_top + int(32 * k)), label, font=label_font, fill=(238, 244, 242, 238), anchor="lm")
            # Five rising bars, animated with time.
            bar_w = int(16 * k)
            bar_gap = int(10 * k)
            wave = 0.5 + 0.5 * math.sin(t * 1.4 + index * 1.1)
            for bar in range(5):
                share = min(1.0, max(0.12, base * (0.55 + bar * 0.12) + (0.08 * wave if bar == 4 else 0)))
                bar_h = int(share * 54 * k)
                bx = x0 + int(20 * k) + bar * (bar_w + bar_gap)
                by = tile_bottom - int(22 * k)
                _rounded(draw, (bx, by - bar_h, bx + bar_w, by), 5 * k, fill=_rgba(self.primary, 220 if bar == 4 else 120 + bar * 18))
            draw.text((x1 - int(16 * k), tile_top + int(32 * k)), "mock UI", font=tiny_font, fill=(238, 244, 242, 110), anchor="ra")
        # Chart area with sparkline.
        chart_left, chart_right = inner_left, inner_right
        chart_top, chart_bottom = top + int(260 * k), bottom - int(28 * k)
        _rounded(draw, (chart_left, chart_top, chart_right, chart_bottom), 22 * k, fill=(255, 255, 255, 10), outline=(255, 255, 255, 20), width=1)
        points: list[tuple[float, float]] = []
        span = chart_right - chart_left - int(64 * k)
        for index in range(22):
            share = index / 21.0
            height = 0.35 + 0.4 * share + 0.12 * math.sin(share * 7 + t * 0.9)
            height = max(0.08, min(0.92, height))
            px = chart_left + int(32 * k) + share * span
            py = chart_bottom - int(20 * k) - height * (chart_bottom - chart_top - int(48 * k))
            points.append((px, py))
        draw.line(points, fill=_rgba(self.primary, 235), width=max(3, int(5 * k)), joint="curve")
        fill_points = points + [(points[-1][0], chart_bottom - int(20 * k)), (points[0][0], chart_bottom - int(20 * k))]
        draw.polygon(fill_points, fill=_rgba(self.primary, 34))
        head_x, head_y = points[-1]
        r = int(8 * k)
        draw.ellipse((head_x - r, head_y - r, head_x + r, head_y + r), fill=(238, 244, 242, 255), outline=_rgba(self.primary, 255), width=max(2, int(3 * k)))

    # ---------------------------------------------------------------- captions
    def _active_cue(self, t: float) -> tuple[dict[str, Any] | None, int]:
        for cue in self.captions:
            if cue["start"] - 0.02 <= t <= cue["end"] + 0.08:
                active = len(cue["words"]) - 1
                for index, word in enumerate(cue["words"]):
                    if word["start"] <= t < word["end"]:
                        active = index
                        break
                return cue, active
        return None, -1

    def _draw_captions(self, draw: ImageDraw.ImageDraw, t: float, k: float) -> None:
        cue, active = self._active_cue(t)
        if not cue:
            return
        tokens = [str(word["text"]).upper() if self.uppercase else str(word["text"]) for word in cue["words"]]
        if not tokens:
            return
        max_width = int(948 * k)
        base_size = int(self.caption_size * k)
        stroke = max(3, int(11 * k))
        # Try one line, then two balanced lines, then shrink the font.
        layout: list[list[tuple[int, str]]] = [[(index, text) for index, text in enumerate(tokens)]]
        font = _load_font("caption", base_size)
        total = draw.textlength(" ".join(tokens), font=font)
        if total > max_width:
            mid = max(1, len(tokens) // 2) if len(tokens) > 1 else 1
            layout = [
                [(index, text) for index, text in enumerate(tokens[:mid])],
                [(index, text) for index, text in enumerate(tokens[mid:], start=mid)],
            ]
            for size in range(base_size, max(18, int(base_size * 0.5)), -4):
                font = _load_font("caption", size)
                widest = max(draw.textlength(" ".join(text for _, text in line), font=font) for line in layout)
                if widest <= max_width:
                    base_size = size
                    break
        else:
            font = _fit_font(draw, " ".join(tokens), "caption", base_size, max_width, None, stroke)
        line_height = int(font.size * 1.04)
        if self.position == "top":
            center_y = int(860 * k)
        elif self.position == "bottom":
            center_y = int(1240 * k)
        else:
            center_y = int(1040 * k)
        top_y = center_y - (len(layout) * line_height) // 2
        space = draw.textlength(" ", font=font)
        for line_index, line in enumerate(layout):
            words = [text for _, text in line]
            line_width = sum(draw.textlength(text, font=font) for text in words) + space * max(0, len(words) - 1)
            x = (self.W - line_width) / 2
            y = top_y + line_index * line_height
            baseline_y = y + line_height * 0.5
            for word_index, text in line:
                width = draw.textlength(text, font=font)
                is_active = word_index == active
                fill = self.accent if is_active else self.caption_color
                # Soft shadow then outlined heavy text.
                draw.text((x + max(1, int(4 * k)), baseline_y + max(1, int(5 * k))), text, font=font, fill=(0, 0, 0, 160), anchor="lm")
                draw.text(
                    (x, baseline_y),
                    text,
                    font=font,
                    fill=_rgba(fill, 255),
                    anchor="lm",
                    stroke_width=stroke,
                    stroke_fill=(4, 8, 10, 255),
                )
                x += width + space

    # ----------------------------------------------------------- speaker frame
    def _draw_speaker(self, draw: ImageDraw.ImageDraw, t: float, k: float) -> None:
        left, top, right, bottom = int(330 * k), int(1338 * k), int(750 * k), int(1764 * k)
        _rounded(draw, (left, top, right, bottom), 46 * k, fill=_rgba(self.panel, 224), outline=_rgba(self.primary, 84), width=max(1, int(2 * k)))
        cx = self.W / 2
        cy = top + int(138 * k)
        radius = int(88 * k)
        # Soft rings behind the avatar.
        for ring in range(3):
            spread = int((radius + 14 * k + ring * 18 * k))
            alpha = int(54 - ring * 14 + 10 * math.sin(t * 2.2 + ring))
            draw.ellipse((cx - spread, cy - spread, cx + spread, cy + spread), outline=_rgba(self.primary, max(10, alpha)), width=max(1, int(2 * k)))
        # Radial-ish avatar orb: concentric ellipses from teal to dark.
        for step in range(radius, 0, -4):
            share = step / radius
            r = int(self.primary[0] * (1 - share) + 12 * share)
            g = int(self.primary[1] * (1 - share) + 30 * share)
            b = int(self.primary[2] * (1 - share) + 34 * share)
            draw.ellipse((cx - step, cy - step, cx + step, cy + step), fill=_rgba((r, g, b), 255))
        initials = str(self.meta.get("initials") or "N")[:2].upper()
        initial_font = _load_font("caption", int(78 * k))
        draw.text((cx, cy), initials, font=initial_font, fill=(4, 8, 10, 255), anchor="mm")
        # Waveform bars under the orb.
        bars = 17
        bar_w = int(9 * k)
        bar_gap = int(7 * k)
        total_w = bars * bar_w + (bars - 1) * bar_gap
        start_x = cx - total_w / 2
        base_y = top + int(286 * k)
        for index in range(bars):
            share = 0.25 + 0.75 * abs(math.sin(t * 4.2 + index * 0.55) * math.cos(t * 1.3 + index * 0.2))
            bar_h = int((16 + share * 46) * k)
            x = start_x + index * (bar_w + bar_gap)
            _rounded(draw, (x, base_y - bar_h, x + bar_w, base_y), bar_w / 2, fill=_rgba(self.primary, 200 if index % 3 else 150))
        label_font = _load_font("mono", int(19 * k), 600)
        label = str(self.meta.get("speaker_label") or "SPEAKER").upper()[:24]
        draw.text((cx, top + int(340 * k)), label, font=label_font, fill=(238, 244, 242, 190), anchor="mm")

    def _draw_progress(self, draw: ImageDraw.ImageDraw, t: float, k: float) -> None:
        left, right, y = int(90 * k), int(990 * k), int(1838 * k)
        height = max(4, int(8 * k))
        _rounded(draw, (left, y, right, y + height), height / 2, fill=(255, 255, 255, 26))
        share = max(0.0, min(1.0, t / self.duration))
        if share > 0:
            _rounded(draw, (left, y, left + (right - left) * share, y + height), height / 2, fill=_rgba(self.primary, 235))


def paint_storyboard(
    width: int,
    height: int,
    style: dict[str, Any],
    meta: dict[str, Any],
    captions: list[dict[str, Any]],
    duration: float,
) -> FramePainter:
    return FramePainter(width, height, style=style, meta=meta, captions=captions, duration=duration)


def build_composition_html(
    *,
    style: dict[str, Any],
    meta: dict[str, Any],
    captions: list[dict[str, Any]],
    duration: float,
    width: int = 1080,
    height: int = 1920,
    fps: int = 30,
) -> str:
    """Return a standalone HTML animation for the HyperFrames step."""
    colors = style.get("colors", {})
    payload = {
        "duration": duration,
        "fps": fps,
        "width": width,
        "height": height,
        "meta": meta,
        "style": style,
        "captions": captions,
    }
    data = html.escape(json.dumps(payload, ensure_ascii=False), quote=False)
    chip = html.escape(str(meta.get("chip") or style.get("hook", {}).get("label_style") or "TOOL #3").upper())
    speaker = html.escape(str(meta.get("speaker_label") or "SPEAKER").upper())
    initials = html.escape(str(meta.get("initials") or "N")[:2].upper())
    caption_size = int(style.get("caption", {}).get("size", 96))
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>Nexus reel composition</title>
<meta name="viewport" content="width={width}, initial-scale=1" />
<style>
  :root {{
    --primary: {colors.get('primary', '#5ff0d3')};
    --accent: {colors.get('accent', '#ffe14d')};
    --bg: {colors.get('background', '#04080a')};
    --panel: {colors.get('panel', '#10191c')};
    --caption: {colors.get('caption', '#ffffff')};
  }}
  * {{ box-sizing: border-box; }}
  html, body {{ margin: 0; padding: 0; width: {width}px; height: {height}px; overflow: hidden; background: var(--bg); }}
  #stage {{
    position: relative; width: {width}px; height: {height}px; overflow: hidden; color: #eef4f2;
    font-family: Inter, 'Helvetica Neue', Arial, sans-serif;
    background:
      radial-gradient(58% 46% at 26% 28%, color-mix(in srgb, var(--primary) 22%, transparent), transparent 72%),
      radial-gradient(46% 40% at 82% 74%, rgba(139, 124, 246, 0.18), transparent 74%),
      var(--bg);
  }}
  .grid {{ position: absolute; inset: 0; background-image: radial-gradient(rgba(238,244,242,.08) 1.5px, transparent 1.5px); background-size: 64px 64px; }}
  .chip {{ position: absolute; left: 72px; top: 96px; height: 64px; padding: 0 26px; display: flex; align-items: center; gap: 14px;
    border-radius: 999px; background: color-mix(in srgb, var(--panel) 88%, transparent); border: 2px solid color-mix(in srgb, var(--primary) 46%, transparent);
    font: 700 30px 'JetBrains Mono', ui-monospace, monospace; letter-spacing: .03em; }}
  .chip i {{ width: 18px; height: 18px; border-radius: 50%; background: var(--primary); display: block; }}
  .timer {{ position: absolute; right: 72px; top: 96px; height: 64px; padding: 0 24px; display: flex; align-items: center; gap: 12px;
    border-radius: 999px; background: color-mix(in srgb, var(--panel) 88%, transparent); border: 2px solid rgba(255,255,255,.12);
    font: 600 30px 'JetBrains Mono', ui-monospace, monospace; }}
  .timer b {{ width: 26px; height: 26px; border-radius: 50%; border: 3px solid var(--primary); display: block; position: relative; }}
  .timer b::after {{ content: ''; position: absolute; left: 48%; top: 22%; width: 3px; height: 38%; background: var(--primary); transform-origin: bottom center; transform: rotate(38deg); }}
  .dash {{ position: absolute; left: 84px; top: 214px; width: 912px; height: 486px; border-radius: 40px; padding: 26px 30px;
    background: color-mix(in srgb, var(--panel) 92%, transparent); border: 2px solid color-mix(in srgb, var(--primary) 30%, transparent);
    box-shadow: 0 34px 90px rgba(0,0,0,.42); }}
  .dash-head {{ display: flex; align-items: center; gap: 12px; font-weight: 700; font-size: 24px; margin-bottom: 18px; }}
  .dash-head .dots {{ display: flex; gap: 8px; margin-right: 6px; }}
  .dash-head .dots i {{ width: 16px; height: 16px; border-radius: 50%; background: rgba(255,255,255,.18); }}
  .dash-head .dots i:first-child {{ background: var(--primary); }}
  .live {{ margin-left: auto; font: 600 17px 'JetBrains Mono', ui-monospace, monospace; color: var(--primary); border: 1px solid color-mix(in srgb, var(--primary) 42%, transparent); border-radius: 999px; padding: 8px 18px; background: color-mix(in srgb, var(--primary) 14%, transparent); }}
  .tiles {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 18px; }}
  .tile {{ position: relative; height: 150px; border-radius: 22px; padding: 18px 20px; background: rgba(255,255,255,.05); border: 1px solid rgba(255,255,255,.09); }}
  .tile span {{ font-size: 21px; font-weight: 600; color: rgba(238,244,242,.94); }}
  .tile .bars {{ display: flex; align-items: flex-end; gap: 10px; height: 58px; margin-top: 18px; }}
  .tile .bars b {{ width: 16px; border-radius: 5px 5px 2px 2px; background: color-mix(in srgb, var(--primary) 60%, transparent); }}
  .tile .bars b:last-child {{ background: var(--primary); }}
  .tile small {{ position: absolute; top: 24px; right: 18px; display: block; font: 500 15px 'JetBrains Mono', ui-monospace, monospace; color: rgba(238,244,242,.45); margin: 0; }}
  .chart {{ position: relative; height: 158px; margin-top: 18px; border-radius: 22px; background: rgba(255,255,255,.045); border: 1px solid rgba(255,255,255,.08); overflow: hidden; }}
  .chart svg {{ position: absolute; inset: 0; width: 100%; height: 100%; }}
  .captions {{ position: absolute; left: 66px; right: 66px; top: 862px; height: 340px; display: flex; flex-wrap: wrap; align-content: center; justify-content: center; gap: 0 22px;
    font-family: Anton, Impact, 'Arial Narrow', sans-serif; font-size: {caption_size}px; line-height: 1.04; text-align: center; text-transform: uppercase; }}
  .captions w {{ display: inline-block; color: var(--caption); -webkit-text-stroke: 10px #04080a; paint-order: stroke fill; text-shadow: 5px 6px 0 rgba(0,0,0,.55); }}
  .captions w.on {{ color: var(--accent); }}
  .speaker {{ position: absolute; left: 330px; top: 1338px; width: 420px; height: 426px; border-radius: 46px; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 18px;
    background: color-mix(in srgb, var(--panel) 88%, transparent); border: 2px solid color-mix(in srgb, var(--primary) 34%, transparent); }}
  .orb {{ width: 176px; height: 176px; border-radius: 50%; display: grid; place-items: center; color: #04080a; font: 78px Anton, Impact, sans-serif;
    background: radial-gradient(circle at 36% 30%, #eafffa, var(--primary) 48%, #0b2226 100%); box-shadow: 0 0 0 14px color-mix(in srgb, var(--primary) 12%, transparent), 0 0 70px color-mix(in srgb, var(--primary) 32%, transparent); }}
  .wave {{ display: flex; align-items: center; gap: 8px; height: 64px; }}
  .wave b {{ width: 10px; border-radius: 6px; background: var(--primary); animation: wave 1.1s ease-in-out infinite alternate; }}
  @keyframes wave {{ from {{ height: 16px; }} to {{ height: 56px; }} }}
  .speaker small {{ font: 600 19px 'JetBrains Mono', ui-monospace, monospace; color: rgba(238,244,242,.72); letter-spacing: .06em; }}
  .bar {{ position: absolute; left: 90px; right: 90px; bottom: 74px; height: 8px; border-radius: 999px; background: rgba(255,255,255,.1); overflow: hidden; }}
  .bar i {{ display: block; height: 100%; width: 0; background: var(--primary); border-radius: 999px; }}
  .overlay {{ position: absolute; inset: 0; background: rgba(4,8,10,.22); }}
</style>
</head>
<body>
<div id="stage" data-composition-id="nexus-reel" data-duration="{duration:.3f}" data-fps="{fps}" data-width="{width}" data-height="{height}">
  <div id="grid" class="grid"></div>
  <div class="chip"><i></i>{chip}</div>
  <div class="timer"><b></b><span id="clock">0:00</span></div>
  <div class="dash" id="dash">
    <div class="dash-head"><span class="dots"><i></i><i></i><i></i></span>Nexus dashboard<span class="live">● LIVE</span></div>
    <div class="tiles">
      <div class="tile"><span>Automations</span><div class="bars"><b style="height:38%"></b><b style="height:52%"></b><b style="height:46%"></b><b style="height:68%"></b><b style="height:84%"></b></div><small>mock UI</small></div>
      <div class="tile"><span>Leads</span><div class="bars"><b style="height:30%"></b><b style="height:48%"></b><b style="height:42%"></b><b style="height:60%"></b><b style="height:72%"></b></div><small>mock UI</small></div>
      <div class="tile"><span>Follow-ups</span><div class="bars"><b style="height:44%"></b><b style="height:58%"></b><b style="height:70%"></b><b style="height:78%"></b><b style="height:92%"></b></div><small>mock UI</small></div>
    </div>
    <div class="chart"><svg viewBox="0 0 820 158" preserveAspectRatio="none"><polyline fill="none" stroke="var(--primary)" stroke-width="5" points="30,126 92,118 154,96 216,108 278,82 340,90 402,64 464,72 526,48 588,58 650,36 712,46 790,22"/></svg></div>
  </div>
  <div class="captions" id="captions"></div>
  <div class="speaker"><div class="orb">{initials}</div><div class="wave" id="wave"></div><small>{speaker}</small></div>
  <div class="bar"><i id="fill"></i></div>
  <script id="reel-data" type="application/json">{data}</script>
  <script>
    const DATA = JSON.parse(document.getElementById('reel-data').textContent);
    const params = new URLSearchParams(location.search);
    const fixed = params.has('t') ? Number(params.get('t')) : null;
    const captionsEl = document.getElementById('captions');
    const wave = document.getElementById('wave');
    for (let i = 0; i < 17; i += 1) {{
      const b = document.createElement('b');
      b.style.animationDelay = (-i * 0.08) + 's';
      wave.appendChild(b);
    }}
    const cueAt = (t) => DATA.captions.find((cue) => t >= cue.start - 0.02 && t <= cue.end + 0.08);
    function render(t) {{
      document.getElementById('clock').textContent = Math.floor(t / 60) + ':' + String(Math.floor(t) % 60).padStart(2, '0');
      document.getElementById('fill').style.width = Math.max(0, Math.min(100, t / DATA.duration * 100)) + '%';
      const cue = cueAt(t);
      let active = -1;
      if (cue) cue.words.forEach((word, index) => {{ if (t >= word.start && t < word.end) active = index; }});
      captionsEl.innerHTML = cue ? cue.words.map((word, index) =>
        '<w class="' + (index === active ? 'on' : '') + '">' + word.text.replace(/[<>&]/g, '') + '</w>'
      ).join(' ') : '';
      const phase = (t % DATA.style.pacing.cut_every) / DATA.style.pacing.cut_every;
      const zoom = 1 + (DATA.style.pacing.zoom - 1) * (0.35 + 0.65 * (1 - Math.pow(1 - phase, 2)));
      document.getElementById('dash').style.transform = 'scale(' + zoom.toFixed(4) + ')';
    }}
    if (fixed !== null) {{
      render(fixed);
    }} else if (window.HYPERFRAMES && typeof window.HYPERFRAMES.onReady === 'function') {{
      window.HYPERFRAMES.onReady({{ duration: DATA.duration, fps: DATA.fps, render }});
    }} else {{
      const started = performance.now();
      function loop(now) {{
        const t = ((now - started) / 1000) % DATA.duration;
        render(t);
        requestAnimationFrame(loop);
      }}
      requestAnimationFrame(loop);
    }}
  </script>
</div>
</body>
</html>
"""


def write_composition_html(path: Path, **kwargs: Any) -> None:
    path.write_text(build_composition_html(**kwargs), encoding="utf-8")
