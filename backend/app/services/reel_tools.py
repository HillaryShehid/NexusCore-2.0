"""Tool checks, paths and honest availability for the reel editor.

Nothing here pretends a tool exists. Each step reports the real binary or
Python package found on this machine, and a plain reason when it is missing.
The renderer chooses HyperFrames when its CLI and a browser are present, and
falls back to the built-in FFmpeg frame renderer when FFmpeg exists.
"""

from __future__ import annotations

import importlib.util
import os
import re
import shutil
import subprocess
from importlib import metadata
from pathlib import Path
from typing import Any

from app.core.config import settings

MIN_HYPERFRAMES_NODE = 22
FONT_DIR = Path(__file__).resolve().parents[1] / "resources" / "fonts"
FONT_FILES = {
    "caption": "Anton-Regular.ttf",
    "ui": "Inter-Variable.ttf",
    "mono": "JetBrainsMono-Variable.ttf",
}


def reel_root() -> Path:
    """Folder for uploads, rendered files and local-runner library."""
    raw = os.environ.get("NEXUS_REEL_DIR", "").strip()
    if raw:
        return Path(raw).expanduser().resolve()
    database = settings.database_path
    base = Path(database).expanduser().resolve().parent
    return base / "reels"


def library_dir() -> Path:
    """Folder the Nexus backend can read finished local-runner files from."""
    raw = os.environ.get("NEXUS_REEL_LIBRARY_DIR", "").strip()
    if raw:
        return Path(raw).expanduser().resolve()
    return reel_root() / "library"


def uploads_dir() -> Path:
    return reel_root() / "uploads"


def outputs_dir() -> Path:
    return reel_root() / "outputs"


def ensure_dirs() -> None:
    for folder in (reel_root(), uploads_dir(), outputs_dir(), library_dir()):
        folder.mkdir(parents=True, exist_ok=True)


def _which(name: str, env: str = "") -> str:
    if env:
        raw = os.environ.get(env, "").strip()
        if raw:
            path = Path(raw).expanduser()
            if path.is_file() and os.access(path, os.X_OK):
                return str(path)
    return shutil.which(name) or ""


def _run(cmd: list[str], timeout: float = 8.0) -> str:
    try:
        done = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    text = (done.stdout or done.stderr or "").strip()
    return text.splitlines()[0] if text else ""


def _package_version(module: str, dist: str) -> str:
    try:
        if importlib.util.find_spec(module) is None:
            return ""
    except (ImportError, ValueError):
        return ""
    try:
        return metadata.version(dist)
    except metadata.PackageNotFoundError:
        return "installed"


def _node_major(version_text: str) -> int:
    match = re.search(r"v?(\d+)\.", version_text or "")
    return int(match.group(1)) if match else 0


def _chrome_path() -> str:
    for name in ("CHROME_PATH", "CHROME_BIN", "PUPPETEER_EXECUTABLE_PATH"):
        raw = os.environ.get(name, "").strip()
        if raw and Path(raw).expanduser().is_file():
            return str(Path(raw).expanduser())
    for binary in ("chromium", "chromium-browser", "google-chrome", "google-chrome-stable"):
        found = shutil.which(binary)
        if found:
            return found
    home = Path.home()
    patterns = (
        home / ".cache" / "puppeteer" / "chrome" / "*" / "chrome-linux64" / "chrome",
        home / ".cache" / "puppeteer" / "chrome" / "*" / "chrome-linux*" / "chrome",
        home / ".cache" / "ms-playwright" / "chromium-*" / "chrome-linux*" / "chrome",
        home / ".cache" / "ms-playwright" / "chromium-*" / "chrome-linux*" / "headless_shell",
    )
    for pattern in patterns:
        for candidate in home.glob(str(pattern.relative_to(home))):
            if candidate.is_file():
                return str(candidate)
    return ""


def _item(
    *,
    ok: bool,
    label: str,
    step: str,
    version: str = "",
    path: str = "",
    reason: str = "",
    install_hint: str = "",
) -> dict[str, Any]:
    return {
        "ok": ok,
        "label": label,
        "step": step,
        "version": version,
        "path": path,
        "reason": reason,
        "install_hint": install_hint,
    }


def tool_state() -> dict[str, Any]:
    """Return real availability of every tool the reel pipeline can use."""
    ffmpeg = _which("ffmpeg", "NEXUS_FFMPEG_PATH")
    ffprobe = _which("ffprobe", "NEXUS_FFPROBE_PATH")
    ffmpeg_version = _run([ffmpeg, "-version"]) if ffmpeg else ""
    ffprobe_version = _run([ffprobe, "-version"]) if ffprobe else ""
    node = _which("node", "NEXUS_NODE_PATH")
    node_version = _run([node, "--version"]) if node else ""
    node_major = _node_major(node_version)

    edge_version = _package_version("edge_tts", "edge-tts")
    whisper_version = _package_version("faster_whisper", "faster-whisper")
    if not whisper_version:
        whisper_version = _package_version("whisper", "openai-whisper")
    whisper_model = os.environ.get("NEXUS_WHISPER_MODEL", "tiny.en").strip() or "tiny.en"

    hyperframes = _which("hyperframes", "NEXUS_HYPERFRAMES_BIN")
    chrome = _chrome_path()
    hyperframes_reason = ""
    if not hyperframes:
        hyperframes_reason = (
            "HyperFrames CLI is not installed on this server. Node 22+ and "
            "`npm install -g hyperframes` are needed for HTML video renders."
        )
    elif node_major and node_major < MIN_HYPERFRAMES_NODE:
        hyperframes_reason = (
            f"HyperFrames needs Node {MIN_HYPERFRAMES_NODE}+; this server has "
            f"Node {node_version or 'unknown'}."
        )
    elif not chrome:
        hyperframes_reason = (
            "HyperFrames is installed but no Chrome or Chromium browser was found "
            "for it to capture frames with."
        )

    tools = {
        "ffmpeg": _item(
            ok=bool(ffmpeg),
            label="FFmpeg",
            step="Cut, join, mix and loudness",
            version=ffmpeg_version,
            path=ffmpeg,
            reason="" if ffmpeg else "FFmpeg is not installed on this server. Video cannot be cut or encoded here.",
            install_hint="apt-get install ffmpeg (or use the local runner).",
        ),
        "ffprobe": _item(
            ok=bool(ffprobe),
            label="ffprobe",
            step="Measure video and audio",
            version=ffprobe_version,
            path=ffprobe,
            reason="" if ffprobe else "ffprobe is not installed on this server. Media facts cannot be measured here.",
            install_hint="Install it with FFmpeg (or use the local runner).",
        ),
        "node": _item(
            ok=bool(node),
            label="Node.js",
            step="HyperFrames runtime (Node 22+)",
            version=node_version,
            path=node,
            reason="" if node else "Node.js is not installed on this server. HyperFrames cannot run here.",
            install_hint="Install Node.js 22 or newer (or use the local runner).",
        ),
        "edge_tts": _item(
            ok=bool(edge_version),
            label="edge-tts",
            step="Free voice from the script",
            version=edge_version,
            reason=""
            if edge_version
            else "edge-tts is not installed on this server. Add your own voice recording or use the local runner.",
            install_hint="pip install edge-tts",
        ),
        "whisper": _item(
            ok=bool(whisper_version),
            label="Whisper",
            step="Word-by-word captions from speech",
            version=whisper_version,
            path=f"model: {whisper_model}" if whisper_version else "",
            reason=""
            if whisper_version
            else "Whisper is not installed on this server. Uploaded voices and long recordings cannot be captioned here.",
            install_hint="pip install faster-whisper",
        ),
        "hyperframes": _item(
            ok=bool(hyperframes) and bool(chrome) and (not node_major or node_major >= MIN_HYPERFRAMES_NODE),
            label="HyperFrames",
            step="HTML animation render",
            version=_package_version("hyperframes", "hyperframes") if hyperframes else "",
            path=hyperframes,
            reason=hyperframes_reason,
            install_hint="Install Node 22+, run `npm install -g hyperframes`, and install Chrome or Chromium.",
        ),
    }

    ffmpeg_ok = bool(ffmpeg and ffprobe)
    if tools["hyperframes"]["ok"]:
        renderer = "hyperframes"
        note = "HyperFrames renders the HTML template, then FFmpeg adds the voice and loudness."
    elif ffmpeg_ok:
        renderer = "builtin"
        note = (
            "HyperFrames is not ready here. The built-in frame renderer draws the "
            "same clipper template and FFmpeg encodes the MP4. Install HyperFrames "
            "or use the local runner for HTML animation renders."
        )
    else:
        renderer = "none"
        note = "FFmpeg is missing on this server, so no video can be rendered here. Use the local runner."

    ready = {
        "reel_from_text": bool(ffmpeg_ok and (edge_version or whisper_version)),
        "reel_from_voice": bool(ffmpeg_ok and edge_version and whisper_version),
        "long_recording": bool(ffmpeg_ok and whisper_version),
        "style_from_references": bool(ffprobe),
        "render": bool(ffmpeg_ok),
    }
    return {
        "tools": tools,
        "renderer": renderer,
        "render_note": note,
        "ready": ready,
        "whisper_model": whisper_model,
        "library_dir": str(library_dir()),
        "python": os.environ.get("NEXUS_PYTHON", "python3"),
    }


def require_tool(state: dict[str, Any], name: str, purpose: str) -> None:
    tool = state["tools"].get(name) or {}
    if tool.get("ok"):
        return
    reason = tool.get("reason") or f"{name} is not available on this server."
    raise ReelToolMissing(f"{reason} ({purpose})")


class ReelToolMissing(RuntimeError):
    """A required tool is missing or not usable on this machine."""
