#!/usr/bin/env python3
"""
Nexus tutorial video generator.

Builds docs/tutorial/nexus-tutorial.mp4 plus one MP3 per clip
(docs/tutorial/clip01.mp3 ... clip13.mp3), each clip rendered as its own segment
under docs/tutorial/build/, so a single clip can be rebuilt or re-timed alone.

Narration: edge-tts (free Microsoft Edge TTS). Voice: en-US-AndrewNeural,
slightly faster than normal so the read stays relaxed but not sluggish.

Everything is data driven: edit the CLIPS table below and re-run. The narration
lines are the approved script, verbatim. "(beat)" is a 0.5 s pause.

Setup (once):
    python3 -m venv .venv-tutorial
    .venv-tutorial/bin/pip install edge-tts imageio-ffmpeg pillow numpy

Build everything:
    .venv-tutorial/bin/python docs/tutorial/build_tutorial.py

Rebuild only the pictures of one clip, keep its audio:
    .venv-tutorial/bin/python docs/tutorial/build_tutorial.py --clip 3 --reuse-audio

Options:
    --clip N        build only these clips (repeatable / comma separated)
    --reuse-audio   keep an existing clip NN mp3 and just re-render the video
    --no-video      build the audio only
    --voice NAME    edge-tts voice (default en-US-AndrewNeural)
    --rate PERCENT  speaking rate offset, e.g. +6% (default)
"""

from __future__ import annotations

import argparse
import asyncio
import io
import math
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

# --------------------------------------------------------------------------- #
# Timing / look
# --------------------------------------------------------------------------- #

W, H = 1920, 1080
FPS = 30

BEAT = 0.50          # pause where the script says (beat)
SENTENCE_GAP = 0.20  # gentle gap between sentences of one line
LINE_GAP = 0.30      # gap between script lines
LEAD = 0.35          # quiet time before the first word of a clip
TAIL = 0.70          # quiet time after the last word (fade out happens here)
FADE_IN = 0.55
FADE_OUT = 0.60

VOICE = "en-US-AndrewNeural"    # warm, casual male voice
RATE = "+16%"                   # slightly brisk, still relaxed
WORKERS = min(2, os.cpu_count() or 1)   # clips rendered in parallel

SR = 24000           # edge-tts output sample rate
VIDEO_CRF = 21
AUDIO_KBPS = 128

ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = Path(__file__).resolve().parent
BUILD = OUT_DIR / "build"
ASSETS = ROOT / ".tutorial-assets"
FONT_DIR = ASSETS / "fonts"

INK = (5, 6, 11)              # near black background
INK_TOP = (8, 10, 18)
CYAN = (34, 211, 238)
VIOLET = (139, 92, 246)
TEXT_WHITE = (247, 250, 253)
TEXT_MUTED = (150, 168, 196)
SUB_TINT = (238, 244, 252)

# --------------------------------------------------------------------------- #
# The script (approved, verbatim). title + key words are the motion card only.
# --------------------------------------------------------------------------- #

CLIPS = [
    dict(
        num=1,
        title="Nexus",
        kicker="01 / 13  ·  The cold open",
        words=["A command center", "It listens", "It remembers"],
        lines=[
            "(beat) This is Nexus.",
            "Not another chat box. It is a command center. It listens, it remembers, and it does the small jobs you keep forgetting.",
            "Let me show you everything. (beat) All of it.",
        ],
    ),
    dict(
        num=2,
        title="Sign in",
        kicker="02 / 13  ·  The door",
        words=["Email or Google", "Ten seconds", "Your name"],
        lines=[
            "First thing you see: the door.",
            "Make an account. Email and password, or Google. Takes ten seconds, no email puzzles.",
            'Then it asks your name. (beat) Use your real one. Nexus will say it back to you later, and it sounds a lot better than "user".',
        ],
    ),
    dict(
        num=3,
        title="The orb",
        kicker="03 / 13  ·  Speech in, speech out",
        words=["Drag it, poke it", "Answers out loud", "Hands off the keyboard"],
        lines=[
            "This is the part people stare at.",
            "The orb is not decoration. Drag it, poke it, it reacts. Say something out loud and it answers out loud. Speech in, speech out. Hands off the keyboard. (beat)",
            "It is the closest thing to talking to a machine that talks back like it means it.",
        ],
    ),
    dict(
        num=4,
        title="Chat that remembers",
        kicker="04 / 13  ·  A real database",
        words=["Ask today, ask next week", "All saved", "Survives a restart"],
        lines=[
            "Type, or just talk. Same thing.",
            "Here is the difference. Ask it a thing today, close the tab, come back next week, ask something related. (beat) It knows you. Your chats, your reminders, your notes — all saved, all still there.",
            "Not in a temp file. In a real database. It survives a restart. It survives my laptop, and that is saying something.",
        ],
    ),
    dict(
        num=5,
        title="Reminders",
        kicker="05 / 13  ·  At six, your phone rings",
        words=["Remind me at six", "A ring, not a ping", "Wild concept"],
        lines=[
            "Say: remind me at six to call mom.",
            "Done. And when six comes, your phone rings. Not a soft ping. A ring. Like a phone call you have to answer.",
            "So you actually answer it. (beat) Wild concept.",
        ],
    ),
    dict(
        num=6,
        title="Keys and models",
        kicker="06 / 13  ·  Bring your own brain",
        words=["Any OpenAI-style key", "Add several", "FreeLLMAPI"],
        lines=[
            "Bring your own brain. That is the whole idea.",
            "Drop in a key from any provider that speaks OpenAI, and Nexus uses it. Add several. When one runs out of quota, it moves to the next one and keeps going.",
            "And for the free route: FreeLLMAPI. Pick it from the list, paste one key, and you have a small army of free models behind a single address. (beat) You do not have to build anything.",
        ],
    ),
    dict(
        num=7,
        title="NexusRoute",
        kicker="07 / 13  ·  The right model, chosen for you",
        words=["Quick question, quick model", "Heavy lifting, heavy model", "No dial to touch"],
        lines=[
            "Every request goes through this. NexusRoute.",
            "It looks at what you asked and picks the model that fits. Quick question, quick model. Heavy lifting, heavy model. You never touch the dial unless you want to.",
            "(beat) It is the part that makes cheap keys feel expensive.",
        ],
    ),
    dict(
        num=8,
        title="Calls",
        kicker="08 / 13  ·  Thinking out loud, saved",
        words=["Who said it", "When", "What was decided"],
        lines=[
            "Anything you say out loud can be saved as a call. Who said it, when, what was decided.",
            "I use it when I am thinking out loud and forget the good line. (beat) Every good line. Which is most of them.",
        ],
    ),
    dict(
        num=9,
        title="Messages and team chat",
        kicker="09 / 13  ·  Two kinds of talking",
        words=["Messages: private", "Team chat: shared", "Unread counts"],
        lines=[
            "Two kinds of talking.",
            "Messages is private. One person, one thread, nobody else.",
            'Team chat is the shared room. Invite people by email, everyone posts, everyone sees. Unread counts, so nobody gets to say "oh, I did not see it".',
            "(beat) And if you are not in the thread, you get nothing. Not even a hint it exists.",
        ],
    ),
    dict(
        num=10,
        title="Leaderboard",
        kicker="10 / 13  ·  Real numbers",
        words=["Messages, chats, reminders", "Straight from the database", "You can lose to your friends"],
        lines=[
            "This one keeps everyone honest.",
            "Messages sent, chats started, reminders made. Real numbers, straight from the database. Today, this week, this month, or all of it.",
            "(beat) Yes, it counts you. Yes, you can lose to your friends.",
        ],
    ),
    dict(
        num=11,
        title="Settings and owner view",
        kicker="11 / 13  ·  The boring-but-important",
        words=["Your name, your keys", "Your notifications", "Owner view: read only"],
        lines=[
            "Settings is where the boring-but-important lives. Your name, your keys, your notifications.",
            "And if you own this Nexus, you get one extra room. Owner view. Every account, every chat, everything they made. (beat) Read only. I am nosy, not a monster.",
        ],
    ),
    dict(
        num=12,
        title="Help, and the honest part",
        kicker="12 / 13  ·  No fake features",
        words=['No "coming soon"', "Not ready, not on the screen", "That is the rule"],
        lines=[
            'Help shows what Nexus really does and what it really cannot do yet. No fake features, no "coming soon".',
            "If it is not ready, it is not on the screen. (beat) That is the rule.",
        ],
    ),
    dict(
        num=13,
        title="That is Nexus",
        kicker="13 / 13  ·  Go break it",
        words=["It talks", "It remembers", "It does not pretend"],
        lines=[
            "That is Nexus. It talks, it remembers, it rings your phone, and it does not pretend.",
            "Go break it. (beat) Then tell me what broke.",
        ],
    ),
]

# --------------------------------------------------------------------------- #
# Small helpers
# --------------------------------------------------------------------------- #

FFMPEG = None


def ffmpeg() -> str:
    global FFMPEG
    if FFMPEG is None:
        try:
            import imageio_ffmpeg

            FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
        except Exception:
            FFMPEG = shutil.which("ffmpeg") or "ffmpeg"
    return FFMPEG


def run(args: list[str], **kw) -> subprocess.CompletedProcess:
    proc = subprocess.run(args, capture_output=True, **kw)
    if proc.returncode != 0:
        raise RuntimeError(
            f"command failed ({proc.returncode}): {' '.join(args[:6])}...\n{proc.stderr.decode()[-1500:]}"
        )
    return proc


def ensure_fonts() -> dict[str, Path]:
    """Inter (OFL). Downloaded once into .tutorial-assets, never committed."""
    need = {
        "regular": FONT_DIR / "extras/ttf/Inter-Regular.ttf",
        "medium": FONT_DIR / "extras/ttf/Inter-Medium.ttf",
        "semibold": FONT_DIR / "extras/ttf/Inter-SemiBold.ttf",
        "bold": FONT_DIR / "extras/ttf/Inter-Bold.ttf",
    }
    if not all(p.exists() for p in need.values()):
        url = "https://github.com/rsms/inter/releases/download/v4.1/Inter-4.1.zip"
        print(f"  fetching Inter font from {url}")
        FONT_DIR.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(url, timeout=120) as r:
            data = r.read()
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            z.extractall(FONT_DIR)
    return need


def font(path: Path, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(path), size)


def ease_out(x: float) -> float:
    x = min(max(x, 0.0), 1.0)
    return 1 - (1 - x) ** 3


def alpha_lut(factor: float) -> tuple:
    factor = min(max(factor, 0.0), 1.0)
    return tuple(int(v * factor) for v in range(256))


# --------------------------------------------------------------------------- #
# Narration
# --------------------------------------------------------------------------- #

SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")


def spoken_segments(lines: list[str]) -> list[dict]:
    """Turn script lines into an ordered list of speech chunks and pauses."""
    out: list[dict] = []
    for li, line in enumerate(lines):
        if li:
            out.append(dict(kind="pause", sec=LINE_GAP))
        parts = re.split(r"\(\s*beat\s*\)", line, flags=re.I)
        for pi, part in enumerate(parts):
            if pi:
                out.append(dict(kind="pause", sec=BEAT))
            part = part.strip()
            if not part:
                continue
            sentences = [s.strip() for s in SENTENCE_SPLIT.split(part) if s.strip()]
            for si, sent in enumerate(sentences):
                if si:
                    out.append(dict(kind="pause", sec=SENTENCE_GAP))
                out.append(dict(kind="speech", text=sent))
    # no trailing pause
    while out and out[-1]["kind"] == "pause":
        out.pop()
    return out


async def synth(text: str, voice: str, rate: str, tries: int = 8) -> bytes:
    """One edge-tts request. The service sometimes drops a connection; retry."""
    import edge_tts

    last = None
    for attempt in range(tries):
        try:
            audio = bytearray()
            comm = edge_tts.Communicate(text, voice=voice, rate=rate)
            async for chunk in comm.stream():
                if chunk["type"] == "audio":
                    audio += chunk["data"]
            if len(audio) > 2000:
                return bytes(audio)
            last = RuntimeError("empty audio from edge-tts")
        except Exception as exc:  # noqa: BLE001 - the service is flaky, retry
            last = exc
        await asyncio.sleep(0.8 + 0.6 * attempt)
    raise RuntimeError(f"edge-tts failed for {text!r}: {last}")


def word_times(text: str, start: float, duration: float) -> list[dict]:
    """Spread the sentence's words across its audio, weighted by length.

    edge-tts only returns sentence boundaries for this voice, so word timing is
    estimated. It stays inside the sentence, which keeps captions in sync.
    """
    tokens = text.split()
    if not tokens:
        return []
    lead, tail = 0.04, min(0.10, duration * 0.04)
    span = max(duration - lead - tail, 0.1)
    weights = [max(1.0, len(t) + 1.2) for t in tokens]
    total_w = sum(weights)
    out, cursor = [], start + lead
    for tok, w in zip(tokens, weights):
        d = span * w / total_w
        out.append(dict(text=tok, start=cursor, end=cursor + d * 0.92))
        cursor += d
    return out


def decode(mp3: bytes) -> np.ndarray:
    """MP3 bytes -> mono float32 PCM at SR."""
    proc = subprocess.run(
        [ffmpeg(), "-hide_banner", "-loglevel", "error", "-i", "pipe:0",
         "-f", "f32le", "-ac", "1", "-ar", str(SR), "pipe:1"],
        input=mp3, capture_output=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.decode()[-800:])
    return np.frombuffer(proc.stdout, dtype=np.float32).copy()


def trim_silence(pcm: np.ndarray, thresh: float = 0.004, pad: float = 0.03) -> np.ndarray:
    """Cut the dead air edge-tts leaves around each sentence (0.2-1.2 s).

    Without this the film runs a full minute longer than it should.
    """
    loud = np.flatnonzero(np.abs(pcm) > thresh)
    if not len(loud):
        return pcm
    a = max(0, loud[0] - int(pad * SR))
    b = min(len(pcm), loud[-1] + int(pad * SR))
    return pcm[a:b]


async def build_audio(clip: dict, voice: str, rate: str) -> dict:
    segments = spoken_segments(clip["lines"])
    total_speech = sum(1 for s in segments if s["kind"] == "speech")
    print(f"  clip {clip['num']:02d}: {total_speech} sentences", end="", flush=True)

    timeline: list[np.ndarray] = [np.zeros(int(SR * LEAD), dtype=np.float32)]
    words: list[dict] = []
    cursor = LEAD
    for seg in segments:
        if seg["kind"] == "pause":
            timeline.append(np.zeros(int(SR * seg["sec"]), dtype=np.float32))
            cursor += seg["sec"]
            continue
        mp3 = await synth(seg["text"], voice, rate)
        pcm = trim_silence(decode(mp3))
        seg_dur = len(pcm) / SR
        for w in word_times(seg["text"], 0.0, seg_dur):
            words.append(dict(text=w["text"], start=w["start"] + cursor, end=w["end"] + cursor))
        timeline.append(pcm)
        cursor += seg_dur
        print(".", end="", flush=True)
    timeline.append(np.zeros(int(SR * TAIL), dtype=np.float32))
    pcm = np.concatenate(timeline)
    print(f" {len(pcm) / SR:.1f}s")
    return dict(pcm=pcm, words=words, duration=len(pcm) / SR)


def write_mp3(pcm: np.ndarray, path: Path) -> None:
    raw = np.clip(pcm, -1.0, 1.0).astype(np.float32).tobytes()
    run([ffmpeg(), "-hide_banner", "-loglevel", "error", "-y",
         "-f", "f32le", "-ac", "1", "-ar", str(SR), "-i", "pipe:0",
         "-c:a", "libmp3lame", "-b:a", f"{AUDIO_KBPS}k", str(path)], input=raw)


def build_cues(words: list[dict], audio_end: float, max_chars: int = 62) -> list[dict]:
    cues: list[dict] = []
    cur: list[dict] = []
    for w in words:
        cur.append(w)
        text = " ".join(x["text"] for x in cur)
        ends = w["text"].rstrip('"').endswith((".", "!", "?"))
        if ends or len(text) >= max_chars:
            cues.append(dict(text=text, start=cur[0]["start"], end=cur[-1]["end"]))
            cur = []
    if cur:
        cues.append(dict(text=" ".join(x["text"] for x in cur),
                         start=cur[0]["start"], end=cur[-1]["end"]))
    for i, cue in enumerate(cues):
        cue["start"] = max(0.0, cue["start"] - 0.08)
        cue["end"] = min(audio_end, cue["end"] + 0.42)
        if i + 1 < len(cues):
            cue["end"] = max(cue["end"], cues[i + 1]["start"])
        if i:
            cue["start"] = max(cue["start"], cues[i - 1]["end"])
        if cue["end"] <= cue["start"]:
            cue["end"] = cue["start"] + 0.6
    return cues


# --------------------------------------------------------------------------- #
# Picture
# --------------------------------------------------------------------------- #

def make_base() -> np.ndarray:
    """Near-black background with a soft cyan-to-violet wash baked in."""
    y = np.linspace(0, 1, H, dtype=np.float32)[:, None]
    x = np.linspace(0, 1, W, dtype=np.float32)[None, :]
    top = np.array(INK_TOP, dtype=np.float32)
    bot = np.array(INK, dtype=np.float32)
    base = top * (1 - y[..., None]) + bot * y[..., None]
    base = np.broadcast_to(base, (H, W, 3)).copy()
    # very soft vertical falloff so the frame does not look flat
    base *= (0.92 + 0.08 * (1 - y[..., None]))
    return base


def radial_glow(cx: float, cy: float, radius: float, color: tuple, strength: float) -> np.ndarray:
    yy = np.arange(H, dtype=np.float32)[:, None]
    xx = np.arange(W, dtype=np.float32)[None, :]
    d = np.sqrt(((xx - cx) / radius) ** 2 + ((yy - cy) / radius) ** 2)
    g = np.exp(-(d ** 2) * 2.4).astype(np.float32) * strength
    return g[..., None] * np.array(color, dtype=np.float32)


def make_ring(size: int = 460, radius: float = 150.0) -> Image.Image:
    """Thin orb ring with an angular colour sweep and a bright travelling dot.

    Rendered at final pixel size so the per-frame cost is only a rotate.
    """
    n = size
    yy, xx = np.mgrid[0:n, 0:n].astype(np.float32)
    cx = cy = n / 2
    dx, dy = xx - cx, yy - cy
    r = np.sqrt(dx ** 2 + dy ** 2)
    theta = np.arctan2(dy, dx)

    sigma = 1.8
    ring = np.exp(-((r - radius) ** 2) / (2 * sigma ** 2))

    # colour sweep cyan -> violet around the ring
    mixx = (np.sin(theta) + 1) / 2
    c0 = np.array(CYAN, dtype=np.float32)
    c1 = np.array(VIOLET, dtype=np.float32)
    rgb = c0[None, None, :] * (1 - mixx[..., None]) + c1[None, None, :] * mixx[..., None]

    # brightness: soft beam that rotates with the image, plus faint inner light
    beam = 0.32 + 0.68 * np.exp(-((np.abs(((theta + 0.6) + np.pi) % (2 * np.pi) - np.pi)) ** 2) / (2 * 0.9 ** 2))
    inner = np.exp(-((r - radius * 0.42) ** 2) / (2 * (radius * 0.55) ** 2)) * 0.16
    a = np.clip(ring * beam + inner * 0.5, 0, 1)

    # travelling dot
    dot_r = 3.8
    dot = np.exp(-((r - radius) ** 2) / (2 * dot_r ** 2))
    dot *= np.exp(-(((theta + 0.6) + np.pi) % (2 * np.pi) - np.pi) ** 2 / (2 * 0.075 ** 2))
    a = np.clip(a + dot * 1.6, 0, 1)
    rgb = rgb + dot[..., None] * (np.array([235, 250, 255], dtype=np.float32) - rgb)

    rgba = np.dstack([np.clip(rgb, 0, 255), a * 255]).astype(np.uint8)
    return Image.fromarray(rgba, "RGBA")


def fit_title(draw, text: str, fonts: dict, max_w: int, size: int) -> ImageFont.FreeTypeFont:
    while size > 40:
        f = font(fonts["bold"], size)
        if draw.textlength(text, font=f) <= max_w:
            return f
        size -= 3
    return font(fonts["bold"], 40)


def wrap(draw, text: str, f, max_w: int) -> list[str]:
    words = text.split()
    lines, cur = [], ""
    for w in words:
        trial = (cur + " " + w).strip()
        if draw.textlength(trial, font=f) <= max_w or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def draw_tracking(draw, xy, text, f, fill, tracking=0.0, anchor_right=False):
    x, y = xy
    if anchor_right:
        total = sum(draw.textlength(c, font=f) + tracking for c in text) - tracking
        x -= total
    for c in text:
        draw.text((x, y), c, font=f, fill=fill)
        x += draw.textlength(c, font=f) + tracking


CARD_TOP = 250
CARD_H = 620
ORB_Y = 236
ORB_R = 140


def make_card_overlay(clip: dict, fonts: dict) -> Image.Image:
    """The static text block of a card, drawn once per clip."""
    layer = Image.new("RGBA", (W, CARD_H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)

    # kicker, centred, tracked out
    kicker_f = font(fonts["medium"], 26)
    kw = sum(d.textlength(c, font=kicker_f) + 3.4 for c in clip["kicker"].upper()) - 3.4
    draw_tracking(d, (W / 2 - kw / 2, 458 - CARD_TOP), clip["kicker"].upper(), kicker_f,
                  CYAN + (200,), tracking=3.4)

    # title, centred, auto shrink
    title_f = fit_title(d, clip["title"], fonts, int(W * 0.78), 104)
    tw = d.textlength(clip["title"], font=title_f)
    d.text((W / 2 - tw / 2, 500 - CARD_TOP), clip["title"], font=title_f, fill=TEXT_WHITE + (255,))

    # key words, centred, dot separators
    word_f = font(fonts["regular"], 35)
    sep = "   ·   "
    pieces = []
    for i, w in enumerate(clip["words"]):
        pieces.append((w, TEXT_MUTED + (235,)))
        if i < len(clip["words"]) - 1:
            pieces.append((sep, (110, 160, 190, 150)))
    total = sum(d.textlength(p, font=word_f) for p, _ in pieces)
    if total > W * 0.9:
        word_f = font(fonts["regular"], 30)
        total = sum(d.textlength(p, font=word_f) for p, _ in pieces)
    x = W / 2 - total / 2
    y = 636 - CARD_TOP
    for p, col in pieces:
        d.text((x, y), p, font=word_f, fill=col)
        x += d.textlength(p, font=word_f)
    return layer


def make_sub_overlay(text: str, fonts: dict) -> Image.Image:
    """Dark strip + one or two lines of subtitles."""
    strip_h = 196
    layer = Image.new("RGBA", (W, strip_h), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    d.rectangle([0, 0, W, strip_h], fill=(4, 5, 10, 222))
    d.line([(0, 0), (W, 0)], fill=(120, 215, 240, 26), width=2)

    f = font(fonts["medium"], 46)
    lines = wrap(d, text, f, int(W * 0.84))
    if len(lines) > 2:
        f = font(fonts["medium"], 40)
        lines = wrap(d, text, f, int(W * 0.86))
    lh = int(f.size * 1.26)
    total = lh * len(lines)
    y = (strip_h - total) / 2 + 2
    for line in lines:
        lw = d.textlength(line, font=f)
        x = W / 2 - lw / 2
        d.text((x + 1, y + 2), line, font=f, fill=(0, 0, 0, 150))
        d.text((x, y), line, font=f, fill=SUB_TINT + (255,))
        y += lh
    img = layer.filter(ImageFilter.GaussianBlur(0.2))
    return img


# --------------------------------------------------------------------------- #
# Render one clip
# --------------------------------------------------------------------------- #

def render_clip(clip: dict, audio: dict, cues: list[dict], fonts: dict,
                global_offset: float, global_total: float) -> Path:
    BUILD.mkdir(parents=True, exist_ok=True)
    seg = BUILD / f"clip{clip['num']:02d}.mp4"
    dur = audio["duration"]
    nframes = int(round(dur * FPS))
    print(f"  clip {clip['num']:02d}: {nframes} frames ({dur:.1f}s)", flush=True)

    base = make_base()
    glow_a = radial_glow(W * 0.30, H * 0.18, W * 0.46, (18, 120, 150), 0.40)
    glow_b = radial_glow(W * 0.76, H * 0.62, W * 0.44, (86, 48, 150), 0.44)
    glow_c = radial_glow(W * 0.50, H * 0.94, W * 0.55, (10, 60, 92), 0.22)
    # one fixed grain layer, baked into the base once: it hides banding in the
    # dark gradients and costs nothing per frame
    base += np.random.default_rng(7).normal(0.0, 0.9, (H, W, 1)).astype(np.float32)

    ring = make_ring()
    halo = ring.filter(ImageFilter.GaussianBlur(22))
    card = make_card_overlay(clip, fonts)
    sub_layers = [make_sub_overlay(c["text"], fonts) for c in cues]
    cur_cue = None

    # picture first, then the narration is muxed in, so a re-recorded clip01.mp3
    # can be dropped back in without touching the render.
    video_only = BUILD / f"clip{clip['num']:02d}.video.mp4"
    enc = subprocess.Popen(
        [ffmpeg(), "-hide_banner", "-loglevel", "error", "-y",
         "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "pipe:0",
         "-c:v", "libx264", "-preset", "fast", "-crf", str(VIDEO_CRF),
         "-pix_fmt", "yuv420p", "-profile:v", "high", "-g", "60",
         "-movflags", "+faststart", str(video_only)],
        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
    )

    t0 = time.time()
    for i in range(nframes):
        t = i / FPS
        s1 = 0.62 + 0.30 * math.sin(2 * math.pi * t / 7.6)
        s2 = 0.55 + 0.28 * math.sin(2 * math.pi * t / 10.9 + 1.7)
        s3 = 0.45 + 0.20 * math.sin(2 * math.pi * t / 13.4 + 3.1)
        arr = base + glow_a * s1 + glow_b * s2 + glow_c * s3
        np.clip(arr, 0, 255, out=arr)
        frame = Image.fromarray(arr.astype(np.uint8), "RGB")

        # ring + soft halo: turns slowly and breathes in brightness
        ring_alpha = 0.78 + 0.22 * math.sin(2 * math.pi * t / 5.3)
        rimg = ring.rotate(-(t * 7.0) % 360, resample=Image.BICUBIC, fillcolor=(0, 0, 0, 0))
        rimg.putalpha(rimg.getchannel("A").point(alpha_lut(ring_alpha)))
        rsize = ring.width
        rx = int(W / 2 - rsize / 2)
        ry = int(ORB_Y - rsize / 2)
        halo_a = halo.copy()
        halo_a.putalpha(halo.getchannel("A").point(alpha_lut(0.55 + 0.35 * ring_alpha)))
        frame.paste(halo_a, (rx - 20, ry - 20), halo_a)
        frame.paste(rimg, (rx, ry), rimg)

        # card text: fade + small rise
        fin = ease_out((t - 0.12) / 0.85)
        rise = int(round((1 - fin) * 20))
        if fin < 1.0:
            card_a = card.copy()
            card_a.putalpha(card.getchannel("A").point(alpha_lut(fin)))
        else:
            card_a = card
        frame.paste(card_a, (0, CARD_TOP + rise), card_a)

        # subtitles, soft fade in at the start of each cue
        cue_idx = None
        for k, c in enumerate(cues):
            if c["start"] <= t <= c["end"]:
                cue_idx = k
                break
        if cue_idx is not None:
            fade = min(1.0, (t - cues[cue_idx]["start"]) / 0.10)
            if cur_cue != cue_idx or fade < 1.0:
                layer = sub_layers[cue_idx].copy()
                layer.putalpha(sub_layers[cue_idx].getchannel("A").point(alpha_lut(fade)))
            else:
                layer = sub_layers[cue_idx]
            frame.paste(layer, (0, H - layer.height), layer)
            cur_cue = cue_idx
        else:
            cur_cue = None

        # whole-video progress hairline
        prog = min(1.0, (global_offset + t) / max(global_total, 0.001))
        d = ImageDraw.Draw(frame)
        d.rectangle([0, H - 3, W, H - 1], fill=(14, 20, 30))
        d.rectangle([0, H - 3, int(W * prog), H - 1], fill=(38, 130, 150))

        # fades to and from black
        fade = 1.0
        if t < FADE_IN:
            fade = t / FADE_IN
        if dur - t < FADE_OUT:
            fade = min(fade, max(0.0, (dur - t) / FADE_OUT))
        out = np.asarray(frame, dtype=np.uint8)
        if fade < 1.0:
            out = (out.astype(np.float32) * fade).astype(np.uint8)
        enc.stdin.write(out.tobytes())

        if i % 90 == 0:
            pct = 100 * i / nframes
            print(f"    {pct:5.1f}%  {time.time() - t0:5.1f}s", flush=True)

    enc.stdin.close()
    err = enc.stderr.read()
    if enc.wait() != 0:
        raise RuntimeError(err.decode()[-1200:])

    # mux the narration into the segment, sample-accurate length
    pcm_path = BUILD / f"clip{clip['num']:02d}.f32"
    pcm = np.zeros_like(audio["pcm"])
    pcm[: min(len(pcm), len(audio["pcm"]))] = audio["pcm"][: len(pcm)]
    pcm_path.write_bytes(np.clip(pcm, -1, 1).astype(np.float32).tobytes())
    run([ffmpeg(), "-hide_banner", "-loglevel", "error", "-y",
         "-i", str(video_only), "-f", "f32le", "-ac", "1", "-ar", str(SR), "-i", str(pcm_path),
         "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy",
         "-c:a", "aac", "-b:a", f"{AUDIO_KBPS}k", "-ar", "48000",
         "-shortest", "-movflags", "+faststart", str(seg)])
    video_only.unlink(missing_ok=True)
    pcm_path.unlink(missing_ok=True)
    print(f"    done in {time.time() - t0:.1f}s -> {seg.name}", flush=True)
    return seg


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #


def _render_job(job):
    return render_clip(*job)

def concat(segments: list[Path], out: Path) -> None:
    lst = BUILD / "segments.txt"
    lst.write_text("".join(f"file '{p.name}'\n" for p in segments))
    work = BUILD / "joined.mp4"
    run([ffmpeg(), "-hide_banner", "-loglevel", "error", "-y", "-f", "concat",
         "-safe", "0", "-i", str(lst), "-c", "copy", "-movflags", "+faststart", str(work)],
        cwd=str(BUILD))
    shutil.move(str(work), str(out))


def main() -> int:
    ap = argparse.ArgumentParser(description="Build the Nexus tutorial video.")
    ap.add_argument("--clip", default="", help="build only these clips, e.g. 3 or 1,2,13")
    ap.add_argument("--reuse-audio", action="store_true")
    ap.add_argument("--no-video", action="store_true")
    ap.add_argument("--voice", default=VOICE)
    ap.add_argument("--rate", default=RATE)
    args = ap.parse_args()

    only = {int(x) for x in args.clip.replace(" ", "").split(",") if x}
    clips = [c for c in CLIPS if not only or c["num"] in only]
    if not clips:
        print("no clip matched")
        return 1

    OUTPUT = OUT_DIR
    BUILD.mkdir(parents=True, exist_ok=True)
    fonts = ensure_fonts()
    ffmpeg()

    # 1. narration for every clip we need (audio for all clips when cutting the full film)
    audios: dict[int, dict] = {}
    for clip in clips:
        mp3_path = OUTPUT / f"clip{clip['num']:02d}.mp3"
        meta = BUILD / f"clip{clip['num']:02d}.json"
        if args.reuse_audio and mp3_path.exists() and meta.exists():
            import json

            data = json.loads(meta.read_text())
            pcm = decode(mp3_path.read_bytes())
            audios[clip["num"]] = dict(pcm=pcm, words=data["words"], duration=len(pcm) / SR)
            print(f"  clip {clip['num']:02d}: reused {mp3_path.name} ({len(pcm) / SR:.1f}s)")
            continue
        a = asyncio.run(build_audio(clip, args.voice, args.rate))
        write_mp3(a["pcm"], mp3_path)
        import json

        meta.write_text(json.dumps(dict(words=a["words"], duration=a["duration"]), indent=0))
        audios[clip["num"]] = a

    if args.no_video:
        return 0

    # 2. global timing, so the progress line is honest and segments stay separate
    order = [c for c in CLIPS if not only or c["num"] in only]
    if only and len(only) < len(CLIPS):
        # single-clip rebuild: keep the real global offset so the hairline matches
        offsets, acc = {}, 0.0
        for c in CLIPS:
            offsets[c["num"]] = acc
            p = BUILD / f"clip{c['num']:02d}.json"
            d = audios.get(c["num"], {}).get("duration")
            if d is None and p.exists():
                import json

                d = json.loads(p.read_text())["duration"]
            acc += d or 0.0
        total = acc
    else:
        offsets, acc = {}, 0.0
        for c in order:
            offsets[c["num"]] = acc
            acc += audios[c["num"]]["duration"]
        total = acc

    # 3. pictures (clips are independent, so they render side by side)
    jobs = []
    for clip in order:
        a = audios[clip["num"]]
        cues = build_cues(a["words"], a["duration"])
        jobs.append((clip, a, cues, fonts, offsets[clip["num"]], total))
    if WORKERS > 1 and len(jobs) > 1:
        from concurrent.futures import ProcessPoolExecutor

        with ProcessPoolExecutor(max_workers=WORKERS) as pool:
            segments = list(pool.map(_render_job, jobs))
    else:
        segments = [_render_job(j) for j in jobs]

    # 4. join (full film only)
    all_present = all((BUILD / f"clip{c['num']:02d}.mp4").exists() for c in CLIPS)
    if all_present:
        segs = [BUILD / f"clip{c['num']:02d}.mp4" for c in CLIPS]
        out = OUTPUT / "nexus-tutorial.mp4"
        concat(segs, out)
        size = out.stat().st_size
        print(f"\nnexus-tutorial.mp4  {total / 60:.2f} min  {size / 1e6:.1f} MB")
        if size > 40e6:
            print("WARNING: over 40 MB — raise VIDEO_CRF and rebuild")
    else:
        print("\npartial build: full film not joined (not every clip segment exists)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
