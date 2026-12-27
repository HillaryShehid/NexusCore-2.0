#!/usr/bin/env python3
"""Render the NexusCore 2.0 launch/tour video from real app screenshots.

Inputs: real screenshots captured from the live app in
apps/web/public/reels/nexus-tour/01-home.png ... 04-websites.png.
Outputs: 1080x1920 MP4 (kinetic type, Haven palette, real screens) plus a
cover image. Uses Pillow for frames and FFmpeg for the H.264 encode.
"""

from __future__ import annotations

import math
import shutil
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[1]
SHOTS = ROOT / "apps/web/public/reels/nexus-tour"
OUT_DIR = SHOTS
FRAMES = ROOT / "out/tour-frames"
W, H, FPS = 1080, 1920, 30
DURATION = 21.0
FONT_DISPLAY = ROOT / "backend/app/resources/fonts/Anton-Regular.ttf"
FONT_HEAD = ROOT / "apps/web/public/fonts/space-grotesk-latin-var.woff2"
FONT_BODY = ROOT / "apps/web/public/fonts/inter-latin-var.woff2"

# Haven palette (apps/web/src/styles/50-haven.css)
BASE = (27, 26, 20)
BASE_2 = (27, 29, 25)
DEEP = (29, 58, 53)
TEAL = (42, 167, 151)
GLASS_TEAL = (60, 196, 180)
MINT = (126, 232, 208)
TEXT = (236, 231, 219)
TEXT_2 = (216, 210, 198)
TEXT_3 = (168, 162, 147)
LIME = (217, 249, 157)
ORANGE = (255, 178, 122)
LINE = (255, 255, 255, 32)


def font(path: Path, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(path), size)


def clamp(v: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, v))


def ease_out(p: float) -> float:
    p = clamp(p)
    return 1 - (1 - p) ** 3


def mix(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))  # type: ignore[return-value]


def glow_sprite(color: tuple[int, int, int], radius: int, strength: int = 110) -> Image.Image:
    size = radius * 2
    grad = Image.radial_gradient("L").resize((size, size))
    alpha = grad.point(lambda v: int(strength * ((255 - v) / 255) ** 2.2))
    img = Image.new("RGBA", (size, size), color + (0,))
    img.putalpha(alpha)
    return img


GLOW_TEAL = glow_sprite(GLASS_TEAL, 620, 120)
GLOW_ORANGE = glow_sprite(ORANGE, 460, 62)
GLOW_MINT = glow_sprite(MINT, 540, 70)


def rounded_card(path: Path, width: int = 760) -> Image.Image:
    shot = Image.open(path).convert("RGB")
    h = int(shot.height * width / shot.width)
    shot = shot.resize((width, h), Image.LANCZOS)
    card = Image.new("RGBA", (width, h), (0, 0, 0, 0))
    mask = Image.new("L", (width, h), 0)
    radius = 54
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, width - 1, h - 1), radius, fill=255)
    card.paste(shot, (0, 0), mask)
    d = ImageDraw.Draw(card)
    d.rounded_rectangle((0, 0, width - 1, h - 1), radius, outline=(255, 255, 255, 52), width=3)
    d.rounded_rectangle((14, 14, width - 15, h - 15), radius - 10, outline=(60, 196, 180, 46), width=2)
    # Soft drop glow behind the card.
    shadow = Image.new("RGBA", (width + 120, h + 120), (0, 0, 0, 0))
    smask = Image.new("L", (width + 120, h + 120), 0)
    ImageDraw.Draw(smask).rounded_rectangle((60, 60, width + 59, h + 59), radius + 10, fill=150)
    smask = smask.filter(ImageFilter.GaussianBlur(34))
    shadow.putalpha(smask.point(lambda v: int(v * 0.55)))
    shadow.alpha_composite(card, (60, 60))
    return shadow


def wrap(draw: ImageDraw.ImageDraw, text: str, fnt: ImageFont.FreeTypeFont, max_w: int) -> list[str]:
    words = text.split()
    lines: list[str] = []
    current = ""
    for word in words:
        trial = f"{current} {word}".strip()
        if draw.textlength(trial, font=fnt) <= max_w or not current:
            current = trial
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def draw_kinetic_words(
    draw: ImageDraw.ImageDraw,
    words: str,
    x: int,
    y: int,
    fnt: ImageFont.FreeTypeFont,
    color: tuple[int, int, int],
    p: float,
    *,
    stagger: float = 0.08,
    slide: int = 70,
    tracking: int = 0,
) -> None:
    parts = words.split(" ")
    cursor = x
    for i, word in enumerate(parts):
        local = clamp((p - i * stagger) / max(0.001, 1 - i * stagger))
        e = ease_out(local)
        fill = mix(BASE, color, e)
        draw.text((cursor, y + int((1 - e) * slide)), word, font=fnt, fill=fill)
        cursor += int(draw.textlength(word + " ", font=fnt)) + tracking


def draw_pill(
    draw: ImageDraw.ImageDraw,
    text: str,
    x: int,
    y: int,
    fnt: ImageFont.FreeTypeFont,
    *,
    fg: tuple[int, int, int] = MINT,
    p: float = 1.0,
) -> int:
    e = ease_out(p)
    w = int(draw.textlength(text, font=fnt)) + 56
    h = 58
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    od.rounded_rectangle((0, 0, w - 1, h - 1), 29, fill=(27, 29, 25, int(226 * e)), outline=fg + (int(150 * e),), width=2)
    base = draw._image  # type: ignore[attr-defined]
    base.alpha_composite(overlay, (x, y + int((1 - e) * 24)))
    draw.text((x + 28, y + 13), text, font=fnt, fill=mix(BASE, fg, e))
    return w


def draw_scene_header(draw: ImageDraw.ImageDraw, kicker: str, idx: str, p: float) -> None:
    pill_font = font(FONT_BODY, 24)
    # Brand mark top left
    draw.rounded_rectangle((76, 84, 122, 130), 16, fill=DEEP, outline=GLASS_TEAL, width=2)
    draw.ellipse((88, 96, 110, 118), fill=MINT)
    draw.text((140, 91), "NEXUSCORE 2.0", font=font(FONT_HEAD, 27), fill=TEXT_2)
    draw.text((W - 170, 91), f"{idx} / 06", font=font(FONT_BODY, 24), fill=TEXT_3)
    draw_pill(draw, kicker, 76, 172, pill_font, fg=GLASS_TEAL, p=p)


def scene_intro(draw: ImageDraw.ImageDraw, t: float) -> None:
    p = clamp(t / 2.0)
    draw_scene_header(draw, "HAVEN  ·  ONE COMMAND CENTER", "01", clamp(t / 0.8))
    # Giant wordmark, word-by-word kinetic reveal.
    draw_kinetic_words(draw, "NEXUSCORE", 76, 640, font(FONT_DISPLAY, 196), TEXT, clamp((t - 0.25) / 1.1), stagger=0.07, slide=120)
    draw_kinetic_words(draw, "2.0", 76, 836, font(FONT_DISPLAY, 196), MINT, clamp((t - 0.7) / 1.0), slide=110)
    body = font(FONT_HEAD, 46)
    draw_kinetic_words(draw, "Ask once.", 82, 1100, body, TEXT_2, clamp((t - 1.05) / 0.9), stagger=0.1)
    draw_kinetic_words(draw, "It handles the rest.", 82, 1162, body, GLASS_TEAL, clamp((t - 1.25) / 0.9), stagger=0.08)
    # Kinetic chips row.
    chips = ["CHAT", "BUILD", "RESEARCH", "POST", "FIX"]
    cx = 82
    chip_font = font(FONT_BODY, 27)
    for i, chip in enumerate(chips):
        e = ease_out(clamp((t - 1.5 - i * 0.09) / 0.55))
        if e <= 0:
            continue
        cw = int(draw.textlength(chip, font=chip_font)) + 44
        cy = 1290 + int((1 - e) * 30)
        draw.rounded_rectangle((cx, cy, cx + cw, cy + 60), 30, fill=mix(BASE, DEEP, e), outline=mix(BASE, GLASS_TEAL, e), width=2)
        draw.text((cx + 22, cy + 14), chip, font=chip_font, fill=mix(BASE, TEXT, e))
        cx += cw + 14
        if cx > W - 180:
            cx = 82
            # second row would overlap; chips fit at 1080? Evaluate below.

    f_note = font(FONT_BODY, 30)
    note_color = mix(BASE, TEXT_3, ease_out(clamp((t - 1.7) / 0.8)))
    for i, line in enumerate(wrap(draw, "A calm business OS for calls, messages, websites and the work between.", f_note, W - 160)):
        draw.text((82, 1510 + i * 42), line, font=f_note, fill=note_color)


def scene_shot(
    base: Image.Image,
    draw: ImageDraw.ImageDraw,
    t: float,
    *,
    kicker: str,
    idx: str,
    line1: str,
    line2: str,
    support: str,
    line3: str = "",
    card: Image.Image,
    card_y: int,
    support_y: int = 585,
    accent: tuple[int, int, int] = MINT,
    chips: list[str] | None = None,
) -> None:
    draw_scene_header(draw, kicker, idx, clamp(t / 0.7))
    p_in = ease_out(clamp(t / 0.85))
    # Headline kinetic type.
    head = font(FONT_DISPLAY, 138)
    draw_kinetic_words(draw, line1, 76, 270, head, TEXT, clamp((t - 0.1) / 0.85), stagger=0.06, slide=90)
    draw_kinetic_words(draw, line2, 76, 412, head, accent, clamp((t - 0.32) / 0.9), stagger=0.06, slide=90)
    if line3:
        draw_kinetic_words(draw, line3, 76, 560, font(FONT_DISPLAY, 118), TEXT, clamp((t - 0.54) / 0.9), stagger=0.06, slide=80)
    # Support line.
    f_support = font(FONT_BODY, 31)
    for i, line in enumerate(wrap(draw, support, f_support, W - 160)):
        a = ease_out(clamp((t - 0.55 - i * 0.08) / 0.7))
        draw.text((80, support_y + i * 42 + int((1 - a) * 18)), line, font=f_support, fill=mix(BASE, TEXT_2, a))
    # Real screenshot card slides in with slight perspective-ish drift.
    drift = (1 - p_in) * 240
    y = card_y + int((1 - p_in) * 180)
    x = W - card.width - 60 + int(drift * 0.45)
    base.alpha_composite(card, (x, y))
    # Chips on the lower left over the card edge.
    if chips:
        cf = font(FONT_BODY, 26)
        cx, cy = 76, H - 150
        for i, chip in enumerate(chips):
            e = ease_out(clamp((t - 0.9 - i * 0.1) / 0.55))
            if e <= 0:
                continue
            cw = int(draw.textlength(chip, font=cf)) + 46
            yy = cy + int((1 - e) * 24)
            draw.rounded_rectangle((cx, yy, cx + cw, yy + 58), 29, fill=DEEP, outline=GLASS_TEAL, width=2)
            draw.text((cx + 23, yy + 13), chip, font=cf, fill=mix(BASE, TEXT, e))
            cx += cw + 12
    # Thin caption bottom right: honest label of what the screen is.
    label = "REAL APP SCREEN  ·  DEMO DATA"
    lf = font(FONT_BODY, 22)
    draw.text((W - int(draw.textlength(label, font=lf)) - 76, H - 74), label, font=lf, fill=TEXT_3)


def scene_outro(base: Image.Image, draw: ImageDraw.ImageDraw, t: float, cards: list[Image.Image]) -> None:
    draw_scene_header(draw, "NEXUSCORE 2.0  ·  OPEN NOW", "06", clamp(t / 0.7))
    # Fanned real screens behind the final title.
    positions = [(-10, 540, -8), (520, 610, 7), (240, 500, -3), (640, 520, 10)]
    for i, card in enumerate(cards):
        e = ease_out(clamp((t - 0.15 - i * 0.12) / 0.9))
        if e <= 0:
            continue
        x, y, _ = positions[i]
        small = card.resize((card.width // 2, card.height // 2), Image.LANCZOS)
        base.alpha_composite(small, (x + int((1 - e) * (160 if i % 2 else -160)), y + int((1 - e) * 180)))
    # Dim veil for type contrast.
    veil = Image.new("RGBA", (W, H), (27, 26, 20, 120))
    base.alpha_composite(veil)
    draw_kinetic_words(draw, "NEXUSCORE", 76, 760, font(FONT_DISPLAY, 186), TEXT, clamp((t - 0.45) / 1.0), stagger=0.07, slide=110)
    draw_kinetic_words(draw, "2.0", 76, 946, font(FONT_DISPLAY, 186), MINT, clamp((t - 0.75) / 0.9), slide=100)
    body = font(FONT_HEAD, 48)
    draw_kinetic_words(draw, "Open Nexus.", 82, 1210, body, TEXT, clamp((t - 1.0) / 0.85), stagger=0.1)
    f_url = font(FONT_BODY, 30)
    draw.text((82, 1310), "nexuscore-2-0.hilalinventions.workers.dev", font=f_url, fill=mix(BASE, GLASS_TEAL, ease_out(clamp((t - 1.3) / 0.8))))
    draw.text((82, 1372), "Built with the Haven palette  ·  real screens  ·  no invented numbers.", font=font(FONT_BODY, 26), fill=TEXT_3)


def render_frames() -> None:
    if FRAMES.exists():
        shutil.rmtree(FRAMES)
    FRAMES.mkdir(parents=True, exist_ok=True)
    cards = {
        "home": rounded_card(SHOTS / "01-home.png", 760),
        "overview": rounded_card(SHOTS / "02-overview.png", 760),
        "tools": rounded_card(SHOTS / "03-tools.png", 760),
        "websites": rounded_card(SHOTS / "04-websites.png", 760),
    }
    # Pre-render the static Haven base: warm dark fill, faint grid, top glow.
    static_base = Image.new("RGBA", (W, H), BASE + (255,))
    sd = ImageDraw.Draw(static_base)
    for gx in range(0, W, 108):
        sd.line((gx, 0, gx, H), fill=(255, 255, 255, 8), width=1)
    for gy in range(0, H, 108):
        sd.line((0, gy, W, gy), fill=(255, 255, 255, 8), width=1)
    static_base.alpha_composite(glow_sprite(GLASS_TEAL, 760, 46), (W - 560, -260))
    static_base.alpha_composite(glow_sprite(ORANGE, 620, 28), (-260, H - 620))

    total = int(DURATION * FPS)
    segments = [
        (0.0, 3.6, "intro"),
        (3.6, 7.5, "home"),
        (7.5, 11.5, "overview"),
        (11.5, 15.5, "tools"),
        (15.5, 18.6, "websites"),
        (18.6, DURATION, "outro"),
    ]
    for n in range(total):
        t = n / FPS
        seg_start, seg_end, name = next((s for s in segments if s[0] <= t < s[1]), segments[-1])
        local = t - seg_start
        span = seg_end - seg_start
        base = static_base.copy()
        # Drifting soft glow orbs.
        ax = 100 + int(80 * math.sin(t * 0.6))
        ay = 300 + int(120 * math.cos(t * 0.45))
        base.alpha_composite(GLOW_TEAL, (ax - 620, ay - 620))
        bx = W - 160 + int(90 * math.cos(t * 0.5))
        by = 1320 + int(110 * math.sin(t * 0.42))
        base.alpha_composite(GLOW_ORANGE, (bx - 460, by - 460))
        base.alpha_composite(GLOW_MINT, (W // 2 - 540, H - 700 + int(60 * math.sin(t * 0.55))))

        draw = ImageDraw.Draw(base)
        # Global progress bar.
        draw.rectangle((0, H - 10, W, H), fill=(20, 22, 18))
        bar = int(W * clamp(t / DURATION))
        draw.rectangle((0, H - 10, bar, H), fill=GLASS_TEAL)
        draw.rectangle((max(0, bar - 60), H - 10, bar, H), fill=MINT)
        # Scene fade/slide-out at its end.
        out = clamp((local - (span - 0.32)) / 0.32)
        if name == "intro":
            scene_intro(draw, local)
        elif name == "home":
            scene_shot(base, draw, local, kicker="ONE COMMAND CENTER", idx="02", line1="ASK ONCE.", line2="IT HANDLES", line3="THE REST.", support="Chat, calls, messages, research, posting and fixes from one calm place.", card=cards["home"], card_y=850, support_y=760, accent=GLASS_TEAL, chips=["CHAT", "BUILD", "RESEARCH"])
        elif name == "overview":
            scene_shot(base, draw, local, kicker="REAL RECORDS, NEVER INVENTED", idx="03", line1="YOUR BUSINESS,", line2="ONE CALM VIEW.", support="Every number on the overview is counted from saved records. A failed read shows a dash, never a made-up figure.", card=cards["overview"], card_y=720, accent=GLASS_TEAL, chips=["OVERVIEW", "DASHBOARDS"])
        elif name == "tools":
            scene_shot(base, draw, local, kicker="SELF-HOSTED TOOLS", idx="04", line1="TOOLS ON", line2="YOUR MACHINE.", support="OmniVoice voice cloning and ComfyUI image generation connect to your own server, with honest connection checks and clean fallbacks.", card=cards["tools"], card_y=760, accent=GLASS_TEAL, chips=["OMNIVOICE", "COMFYUI", "3D"])
        elif name == "websites":
            scene_shot(base, draw, local, kicker="WEBSITES & APPS", idx="05", line1="BUILD IT.", line2="PUBLISH IT.", support="Describe a site or app in plain words. Nexus writes the page, previews it, edits the text, and publishes when you say so.", card=cards["websites"], card_y=760, accent=MINT, chips=["BUILD", "PREVIEW", "PUBLISH"])
        else:
            scene_outro(base, draw, local, [cards["home"], cards["overview"], cards["tools"], cards["websites"]])

        # Soft scene-out lift: overlay dark veil in the last 0.3s.
        if out > 0 and name != "outro":
            veil = Image.new("RGBA", (W, H), BASE + (int(210 * out),))
            base.alpha_composite(veil)
        base.convert("RGB").save(FRAMES / f"frame-{n:05d}.jpg", quality=92)

    cover_frame = int(2.2 * FPS)
    cover = Image.open(FRAMES / f"frame-{cover_frame:05d}.jpg")
    cover.save(OUT_DIR / "nexus-launch-tour-cover.jpg", quality=92)


def encode() -> None:
    ffmpeg = shutil.which("ffmpeg") or "/opt/freebuff/ffmpeg/bin/ffmpeg"
    out = OUT_DIR / "nexus-launch-tour.mp4"
    subprocess.run(
        [
            ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
            "-framerate", str(FPS), "-i", str(FRAMES / "frame-%05d.jpg"),
            "-c:v", "libx264", "-preset", "medium", "-crf", "20",
            "-pix_fmt", "yuv420p", "-r", str(FPS), "-movflags", "+faststart", str(out),
        ],
        check=True,
    )
    print(f"Wrote {out.relative_to(ROOT)} ({out.stat().st_size / 1024 / 1024:.2f} MB)")


if __name__ == "__main__":
    render_frames()
    encode()
