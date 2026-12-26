"""FFmpeg and ffprobe helpers for the reel editor.

Every helper returns real measured facts or a plain error. Nothing returns
invented numbers when a tool is missing.
"""

from __future__ import annotations

import colorsys
import json
import math
import re
import subprocess
from pathlib import Path
from typing import Any

from app.services.reel_tools import _which


class MediaToolMissing(RuntimeError):
    pass


def _ffmpeg() -> str:
    path = _which("ffmpeg", "NEXUS_FFMPEG_PATH")
    if not path:
        raise MediaToolMissing("FFmpeg is not installed on this server.")
    return path


def _ffprobe() -> str:
    path = _which("ffprobe", "NEXUS_FFPROBE_PATH")
    if not path:
        raise MediaToolMissing("ffprobe is not installed on this server.")
    return path


def _rate(value: str) -> float:
    text = str(value or "0/1")
    if "/" in text:
        num, den = text.split("/", 1)
        try:
            numerator = float(num)
            denominator = float(den)
            return numerator / denominator if denominator else 0.0
        except ValueError:
            return 0.0
    try:
        return float(text)
    except ValueError:
        return 0.0


def probe_media(path: str | Path) -> dict[str, Any]:
    """Return duration, size, fps and audio presence for one media file."""
    file_path = Path(path)
    if not file_path.is_file():
        return {"ok": False, "error": "The media file was not found."}
    try:
        ffprobe = _ffprobe()
    except MediaToolMissing as exc:
        return {"ok": False, "error": str(exc)}
    done = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-show_entries",
            "format=duration,size:stream=codec_type,width,height,avg_frame_rate,r_frame_rate",
            "-of",
            "json",
            str(file_path),
        ],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    if done.returncode != 0:
        return {"ok": False, "error": "ffprobe could not read that file."}
    try:
        data = json.loads(done.stdout or "{}")
    except ValueError:
        return {"ok": False, "error": "ffprobe returned unreadable output."}
    streams = data.get("streams") or []
    video = next((item for item in streams if item.get("codec_type") == "video"), {})
    audio = next((item for item in streams if item.get("codec_type") == "audio"), None)
    fmt = data.get("format") or {}
    try:
        duration = float(fmt.get("duration") or 0.0)
    except (TypeError, ValueError):
        duration = 0.0
    fps = _rate(video.get("avg_frame_rate") or video.get("r_frame_rate") or "0")
    return {
        "ok": True,
        "duration": round(duration, 3),
        "size_bytes": file_path.stat().st_size,
        "width": int(video.get("width") or 0),
        "height": int(video.get("height") or 0),
        "fps": round(fps, 3),
        "has_video": bool(video),
        "has_audio": audio is not None,
    }


def measure_loudness(path: str | Path) -> dict[str, Any]:
    """Measure integrated loudness with FFmpeg loudnorm (real LUFS)."""
    try:
        ffmpeg = _ffmpeg()
    except MediaToolMissing as exc:
        return {"ok": False, "error": str(exc)}
    done = subprocess.run(
        [
            ffmpeg, "-hide_banner", "-nostats", "-i", str(path),
            "-af", "loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json",
            "-f", "null", "-",
        ],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    text = done.stderr or ""
    match = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", text, re.S)
    if not match:
        return {"ok": False, "error": "FFmpeg could not measure loudness for this file."}
    try:
        data = json.loads(match.group(0))
        return {
            "ok": True,
            "input_i": float(data.get("input_i", 0.0)),
            "input_tp": float(data.get("input_tp", 0.0)),
            "input_lra": float(data.get("input_lra", 0.0)),
            "input_thresh": float(data.get("input_thresh", 0.0)),
            "target_offset": float(data.get("target_offset", 0.0)),
        }
    except (TypeError, ValueError, json.JSONDecodeError):
        return {"ok": False, "error": "FFmpeg loudness output could not be read."}


def loudnorm_filter(measure: dict[str, Any] | None, *, target: float = -14.0) -> str:
    """Build a two-pass loudnorm filter when measurements exist."""
    if measure and measure.get("ok"):
        return (
            f"loudnorm=I={target}:TP=-1.5:LRA=11:"
            f"measured_I={measure['input_i']}:measured_TP={measure['input_tp']}:"
            f"measured_LRA={measure['input_lra']}:measured_thresh={measure['input_thresh']}:"
            f"offset={measure['target_offset']}:linear=true"
        )
    return f"loudnorm=I={target}:TP=-1.5:LRA=11"


def extract_audio(source: str | Path, dest: str | Path) -> None:
    """Decode any media file to 16 kHz mono WAV for Whisper."""
    ffmpeg = _ffmpeg()
    done = subprocess.run(
        [
            ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(source),
            "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(dest),
        ],
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    if done.returncode != 0 or not Path(dest).is_file():
        raise RuntimeError((done.stderr or "FFmpeg could not extract audio from that file.").strip()[:300])


def cut_clip_preview(
    source: str | Path,
    start: float,
    end: float,
    dest: str | Path,
    *,
    width: int = 360,
    height: int = 640,
) -> None:
    """Cut one candidate window into a small vertical preview MP4."""
    ffmpeg = _ffmpeg()
    duration = max(0.5, float(end) - float(start))
    done = subprocess.run(
        [
            ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
            "-ss", f"{max(0.0, float(start)):.3f}", "-t", f"{duration:.3f}",
            "-i", str(source),
            "-vf",
            f"scale={width}:{height}:force_original_aspect_ratio=increase,"
            f"crop={width}:{height},fps=24",
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "30",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k",
            "-movflags", "+faststart", str(dest),
        ],
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    if done.returncode != 0 or not Path(dest).is_file():
        raise RuntimeError((done.stderr or "FFmpeg could not cut that clip.").strip()[:300])


def audio_energy_windows(
    path: str | Path, duration: float, *, window: float = 4.0
) -> list[dict[str, Any]]:
    """Approximate loudness per window from decoded PCM (relative values)."""
    if duration <= 0:
        return []
    try:
        ffmpeg = _ffmpeg()
    except MediaToolMissing:
        return []
    rate = 8000
    done = subprocess.run(
        [
            ffmpeg, "-hide_banner", "-loglevel", "error", "-i", str(path),
            "-vn", "-ac", "1", "-ar", str(rate), "-f", "s16le", "-",
        ],
        capture_output=True,
        timeout=180,
        check=False,
    )
    raw = done.stdout or b""
    if not raw:
        return []
    import struct

    count = len(raw) // 2
    samples = struct.unpack("<" + "h" * count, raw[: count * 2])
    step = max(1, int(window * rate))
    result: list[dict[str, Any]] = []
    for index in range(0, len(samples), step):
        chunk = samples[index : index + step]
        if len(chunk) < rate:
            break
        rms = math.sqrt(sum(value * value for value in chunk) / len(chunk))
        level = 20 * math.log10(max(1.0, rms) / 32768.0) - 0.5
        result.append(
            {
                "start": round(index / rate, 2),
                "end": round(min(duration, (index + len(chunk)) / rate), 2),
                "lufs": round(level, 2),
                "approx": True,
            }
        )
    return result


def _frame_rgb(path: str | Path, at: float, width: int = 27, height: int = 48) -> bytes:
    ffmpeg = _ffmpeg()
    done = subprocess.run(
        [
            ffmpeg, "-hide_banner", "-loglevel", "error", "-ss", f"{max(0.0, at):.2f}",
            "-i", str(path), "-frames:v", "1",
            "-vf", f"scale={width}:{height}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
        ],
        capture_output=True,
        timeout=60,
        check=False,
    )
    return done.stdout if done.returncode == 0 else b""


def _frame_facts(raw: bytes, width: int = 27, height: int = 48) -> dict[str, Any]:
    if len(raw) < width * height * 3:
        return {}
    bands = {"top": 0.0, "center": 0.0, "bottom": 0.0}
    accent_counts: dict[tuple[int, int], int] = {}
    for y in range(height):
        band = "top" if y < height // 3 else ("center" if y < (height * 2) // 3 else "bottom")
        for x in range(width):
            offset = (y * width + x) * 3
            r, g, b = raw[offset] / 255.0, raw[offset + 1] / 255.0, raw[offset + 2] / 255.0
            lum = 0.2126 * r + 0.7152 * g + 0.0722 * b
            bands[band] += lum
            h, s, v = colorsys.rgb_to_hsv(r, g, b)
            if s > 0.45 and v > 0.55:
                bucket = (int(h * 24) % 24, int(s * 4))
                accent_counts[bucket] = accent_counts.get(bucket, 0) + 1
    pixels = width * height
    band_means = {
        "top": bands["top"] / pixels * 3,
        "center": bands["center"] / pixels * 3,
        "bottom": bands["bottom"] / pixels * 3,
    }
    caption_band = max(band_means.items(), key=lambda pair: pair[1])[0]
    accent = ""
    if accent_counts:
        bucket = max(accent_counts.items(), key=lambda pair: pair[1])[0]
        hue = (bucket[0] + 0.5) / 24.0
        r, g, b = colorsys.hsv_to_rgb(hue, 0.75, 0.95)
        accent = "#{:02x}{:02x}{:02x}".format(int(r * 255), int(g * 255), int(b * 255))
    return {"caption_band": caption_band, "accent_color": accent, "brightness": round(sum(band_means.values()) / 3, 3)}


def analyze_reference(path: str | Path) -> dict[str, Any]:
    """Measure one reference reel for style drafting: length, cuts, colours."""
    probe = probe_media(path)
    if not probe.get("ok"):
        return {"ok": False, "name": Path(path).name, "error": probe.get("error", "Could not probe the file.")}
    duration = float(probe.get("duration") or 0.0)
    result: dict[str, Any] = {
        "ok": True,
        "name": Path(path).name,
        "duration": duration,
        "width": probe.get("width", 0),
        "height": probe.get("height", 0),
        "fps": probe.get("fps", 0),
        "has_audio": bool(probe.get("has_audio")),
    }
    loud = measure_loudness(path)
    if loud.get("ok"):
        result["loudness_lufs"] = round(float(loud["input_i"]), 1)

    cuts = 0
    try:
        ffmpeg = _ffmpeg()
        done = subprocess.run(
            [
                ffmpeg, "-hide_banner", "-nostats", "-i", str(path),
                "-vf", "select='gt(scene,0.4)',showinfo", "-an", "-f", "null", "-",
            ],
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        cuts = len(re.findall(r"pts_time:", done.stderr or ""))
        if duration > 0:
            shots = max(1, cuts + 1)
            result["cuts_per_minute"] = round(60.0 / (duration / shots), 2)
            result["estimated_shots"] = shots
    except (MediaToolMissing, subprocess.SubprocessError):
        result["cuts_per_minute"] = None

    frames = []
    if duration > 0.5:
        for share in (0.2, 0.5, 0.8):
            raw = _frame_rgb(path, duration * share)
            facts = _frame_facts(raw)
            if facts:
                frames.append(facts)
    if frames:
        bands = [item["caption_band"] for item in frames]
        result["caption_band"] = max(set(bands), key=bands.count)
        accents = [item["accent_color"] for item in frames if item["accent_color"]]
        if accents:
            result["accent_color"] = max(set(accents), key=accents.count)
    return result


def extract_poster(source: str | Path, at: float, dest: str | Path, *, width: int = 540, height: int = 960) -> bool:
    """Save one still frame for the storyboard or a fallback cover."""
    try:
        ffmpeg = _ffmpeg()
    except MediaToolMissing:
        return False
    done = subprocess.run(
        [
            ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
            "-ss", f"{max(0.0, at):.2f}", "-i", str(source), "-frames:v", "1",
            "-vf", f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height}",
            "-q:v", "3", str(dest),
        ],
        capture_output=True,
        timeout=60,
        check=False,
    )
    return done.returncode == 0 and Path(dest).is_file()
