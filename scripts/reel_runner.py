#!/usr/bin/env python3
"""Local runner for the Nexus reel editor.

Use this on a machine that has FFmpeg, Node 22+ (optional, for HyperFrames),
edge-tts and faster-whisper installed. Download a runner spec from the Reels
panel in Nexus, then run:

    python scripts/reel_runner.py --spec runner-spec.json --out /path/to/library

Finished files (MP4, SRT, cover, HTML animation) and a .result.json manifest
are written to --out. Point NEXUS_REEL_LIBRARY_DIR on the backend at the same
folder (or copy the files there) and Nexus lists them as local-runner renders.
For a recording or uploaded voice, pass --source /path/to/local/file.
For a long recording, the runner lists clip candidates; add --clip-index N to
render one of them.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.services import reel_clips, reel_media, reel_render, reel_style  # noqa: E402
from app.services.reel_tools import tool_state  # noqa: E402


def _slug(text: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9]+", "-", text or "reel").strip("-").lower()
    return cleaned[:40] or "reel"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _print_tools() -> dict:
    state = tool_state()
    print("Tool check on this machine:")
    for key, tool in state["tools"].items():
        mark = "OK  " if tool["ok"] else "MISS"
        version = tool.get("version") or tool.get("path") or ""
        print(f"  [{mark}] {tool['label']:<12} {version}")
        if not tool["ok"]:
            print(f"         {tool['reason']}")
            if tool.get("install_hint"):
                print(f"         Install: {tool['install_hint']}")
    print(f"Renderer: {state['renderer']} — {state['render_note']}")
    return state


def main() -> int:
    parser = argparse.ArgumentParser(description="Render a Nexus reel locally.")
    parser.add_argument("--spec", required=True, help="Path to a runner-spec.json downloaded from Nexus.")
    parser.add_argument("--out", required=True, help="Output library folder that Nexus reads.")
    parser.add_argument("--source", default="", help="Local recording or voice file for recording/voice jobs.")
    parser.add_argument("--clip-index", type=int, default=0, help="Candidate number for a long-recording spec (1-based).")
    parser.add_argument("--preview", action="store_true", help="Make a fast 540x960 preview instead of the final.")
    args = parser.parse_args()

    spec_path = Path(args.spec).expanduser()
    if not spec_path.is_file():
        print(f"Spec file not found: {spec_path}")
        return 2
    try:
        spec = json.loads(spec_path.read_text(encoding="utf-8"))
    except ValueError as exc:
        print(f"Spec file is not valid JSON: {exc}")
        return 2

    state = _print_tools()
    if not state["ready"]["render"]:
        print("FFmpeg and ffprobe are required. Install them and run again.")
        return 3
    out_dir = Path(args.out).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    style_md = str(spec.get("style_md") or "").strip()
    style_spec = reel_style.parse_style_md(style_md, str(spec.get("brand") or "hilal")) if style_md else reel_style.default_spec(str(spec.get("brand") or "hilal"))
    job_id = str(spec.get("job_id") or f"local-{int(datetime.now().timestamp())}")
    work = out_dir / f".work-{job_id}"
    work.mkdir(parents=True, exist_ok=True)
    preview = bool(args.preview or spec.get("phase") == "preview")
    source = Path(args.source).expanduser() if args.source else None
    source_type = str(spec.get("source_type") or "topic")
    kind = str(spec.get("kind") or "reel")

    try:
        render_spec = {
            "script": spec.get("script") or "",
            "topic": spec.get("topic") or "",
            "brand": spec.get("brand") or "hilal",
            "template": spec.get("template") or "clipper",
            "voice_name": spec.get("voice_name") or "en-US-GuyNeural",
            "style_spec": style_spec,
            "title": spec.get("title") or "",
            "chip_label": spec.get("clip_label") or "",
            "client_name": spec.get("clip_label") or "",
        }
        if kind in ("clips", "clip") or source_type == "recording":
            if source is None:
                print("This spec needs a local recording. Pass --source /path/to/recording.mp4")
                return 2
            probe = reel_media.probe_media(source)
            if not probe.get("ok"):
                print(f"Could not read the source file: {probe.get('error')}")
                return 3
            if kind == "clips" and not spec.get("clip_start"):
                if not state["tools"]["whisper"]["ok"]:
                    print("Whisper is not installed. Install it with: pip install faster-whisper")
                    return 3
                audio = work / "source.wav"
                print("Transcribing the recording with Whisper...")
                reel_media.extract_audio(source, audio)
                words = reel_render.transcribe_whisper(audio, state.get("whisper_model") or "tiny.en")
                windows = reel_media.audio_energy_windows(source, float(probe["duration"]), window=4.0)
                candidates = reel_clips.pick_clip_candidates(words, float(probe["duration"]), loudness_windows=windows)
                if not candidates:
                    print("No clear 20 to 40 second moment was found in the recording.")
                    return 4
                print("Clip candidates:")
                for index, item in enumerate(candidates, start=1):
                    print(f"  {index}. {item['start']:.1f}s to {item['end']:.1f}s  score {item['score']}  {item['title']}")
                    print(f"     {'; '.join(item['reasons'])}")
                chosen = candidates[max(0, min(len(candidates), args.clip_index) - 1)]
                (work / "candidates.json").write_text(json.dumps(candidates, indent=2), encoding="utf-8")
                shutil.copy2(work / "candidates.json", out_dir / f"{job_id}-candidates.json")
                render_spec.update(
                    {
                        "source_video": str(source),
                        "clip_start": float(chosen["start"]),
                        "clip_end": float(chosen["end"]),
                        "script": chosen["text"],
                        "title": f"{spec.get('title') or 'Recording'} · {chosen['title']}",
                    }
                )
            else:
                start = spec.get("clip_start")
                end = spec.get("clip_end")
                if start is None or end is None:
                    print("This recording spec has no clip start and end. Pass a clips spec or edit the JSON.")
                    return 2
                render_spec.update(
                    {
                        "source_video": str(source),
                        "clip_start": float(start),
                        "clip_end": float(end),
                    }
                )
        elif source_type == "voice":
            if source is None:
                print("This spec uses an uploaded voice. Pass --source /path/to/voice.mp3")
                return 2
            render_spec["voice_path"] = str(source)
        elif spec.get("source_filename"):
            print(f"Note: the source file '{spec.get('source_filename')}' is not in the spec. The script or topic is used.")

        print("Rendering...")
        result = reel_render.render_reel(render_spec, work, preview=preview)
        title = str(result.get("title") or render_spec.get("title") or "Nexus reel")
        stem = f"{_slug(title)}-{job_id[:6]}"
        video_name = f"{stem}.mp4"
        srt_name = f"{stem}.srt"
        cover_name = f"{stem}-cover.jpg"
        html_name = f"{stem}-composition.html"
        shutil.copy2(work / result["preview_file"], out_dir / video_name)
        shutil.copy2(work / result["srt_file"], out_dir / srt_name)
        shutil.copy2(work / result["cover_file"], out_dir / cover_name)
        if (work / "composition.html").is_file():
            shutil.copy2(work / "composition.html", out_dir / html_name)
        manifest = {
            "id": job_id,
            "title": title,
            "brand": render_spec["brand"],
            "series": spec.get("series") or "client_reel",
            "template": render_spec["template"],
            "created_at": _now(),
            "duration": result.get("duration"),
            "width": result.get("width"),
            "height": result.get("height"),
            "fps": result.get("fps"),
            "size_bytes": (out_dir / video_name).stat().st_size,
            "loudness_lufs": result.get("loudness_lufs"),
            "renderer": result.get("renderer"),
            "renderer_note": result.get("renderer_note"),
            "captions_source": result.get("captions_source"),
            "video": video_name,
            "srt": srt_name,
            "cover": cover_name,
            "html": html_name,
            "source": "local_runner",
            "spec_title": spec.get("title") or "",
        }
        manifest_path = out_dir / f"{stem}.result.json"
        manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        print("Finished.")
        print(f"  MP4:    {out_dir / video_name}")
        print(f"  SRT:    {out_dir / srt_name}")
        print(f"  Cover:  {out_dir / cover_name}")
        print(f"  Facts:  {result.get('duration')}s, {result.get('width')}x{result.get('height')} @ {result.get('fps')}fps, {result.get('loudness_lufs')} LUFS, renderer={result.get('renderer')}")
        print(f"  Manifest: {manifest_path}")
        print("Nexus lists this file when its library folder points at --out.")
        return 0
    except Exception as exc:  # noqa: BLE001 - show the real reason and exit non-zero
        print(f"Render failed: {exc}")
        return 5
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
