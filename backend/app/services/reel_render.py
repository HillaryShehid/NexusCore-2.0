"""Reel render pipeline: script, voice, captions, template, encode.

One real path only: each step either produces a real file from a real tool
or raises a plain error. HyperFrames is used when its CLI and a browser are
ready; otherwise the built-in frame painter draws the same clipper template
and FFmpeg encodes the MP4 with two-pass loudness near -14 LUFS.
"""

from __future__ import annotations

import asyncio
import math
import os
import re
import shutil
import subprocess
import wave
from importlib.util import find_spec
from pathlib import Path
from typing import Any, Callable

from app.services import reel_clips, reel_frames, reel_media, reel_style
from app.services.reel_tools import FONT_DIR, ReelToolMissing, _which, tool_state

ProgressFn = Callable[[str, int, str], None]

WHISPER_CACHE: dict[str, Any] = {}


def script_from_topic(topic: str, brand: str = "hilal") -> str:
    """Build a short 20 to 30 second spoken script when only a topic is given."""
    subject = " ".join(str(topic or "").split()).strip(" .")
    if not subject:
        raise ValueError("Give a topic or a script first.")
    subject = " ".join(subject.split()[:12])
    if (brand or "").lower() == "tzhhm":
        return (
            f"Here is one simple thing local customers notice about {subject}. "
            f"Most people never see it at first. "
            f"First, answer the question they are already asking. "
            f"Second, make the next step easy to find. "
            f"Third, show real proof that it works. "
            f"That is how {subject} wins trust in a small town. "
            f"Save this and check your own page today."
        )
    return (
        f"Here is the simple truth about {subject}. "
        f"Most people make it harder than it needs to be. "
        f"First, start with one clear outcome. "
        f"Second, remove the one step that slows you down. "
        f"Third, check the result and repeat what works. "
        f"That is how {subject} becomes easy. "
        f"Save this and try it today."
    )


def _report(progress: ProgressFn | None, stage: str, percent: int, note: str = "") -> None:
    if progress is not None:
        progress(stage, max(0, min(100, int(percent))), note)


# ------------------------------------------------------------------ edge-tts
def synth_edge_tts(text: str, voice_name: str, dest: Path) -> dict[str, Any]:
    """Make a free voice track and return real word boundary timings."""
    if find_spec("edge_tts") is None:
        raise ReelToolMissing(
            "edge-tts is not installed on this server. Use your own voice recording or the local runner."
        )
    import edge_tts  # type: ignore

    voice = (voice_name or "en-US-GuyNeural").strip()
    text = " ".join(str(text or "").split())
    if not text:
        raise ValueError("Write a script or a topic first.")

    async def run() -> tuple[bytes, list[dict[str, Any]]]:
        communicate = edge_tts.Communicate(text, voice, boundary="WordBoundary")
        audio = bytearray()
        words: list[dict[str, Any]] = []
        async for chunk in communicate.stream():
            kind = chunk.get("type")
            if kind == "audio":
                audio.extend(chunk.get("data") or b"")
            elif kind == "WordBoundary":
                start = float(chunk.get("offset", 0)) / 10_000_000.0
                length = float(chunk.get("duration", 0)) / 10_000_000.0
                word = str(chunk.get("text") or "").strip()
                if word:
                    words.append(
                        {
                            "start": round(max(0.0, start), 3),
                            "end": round(max(0.05, start + length), 3),
                            "text": word,
                        }
                    )
        return bytes(audio), words

    try:
        audio_bytes, words = asyncio.run(run())
    except Exception as exc:  # noqa: BLE001 - network or voice service failure
        raise RuntimeError(
            f"edge-tts could not make the voice: {str(exc)[:160] or type(exc).__name__}"
        ) from exc
    if not audio_bytes:
        raise RuntimeError("edge-tts returned no audio. Try again or upload your own voice.")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(audio_bytes)
    return {"path": dest, "words": words}


# ------------------------------------------------------------------ whisper
def _whisper_available() -> str:
    if find_spec("faster_whisper") is not None:
        return "faster-whisper"
    if find_spec("whisper") is not None:
        return "openai-whisper"
    return ""


def _wav_samples(path: Path) -> Any:
    """Read a 16 kHz mono PCM WAV into a float32 numpy array for Whisper."""
    if path.suffix.lower() != ".wav" or not path.is_file():
        return None
    try:
        import numpy as np  # type: ignore

        with wave.open(str(path), "rb") as handle:
            if handle.getnchannels() != 1 or handle.getsampwidth() != 2:
                return None
            frames = handle.readframes(handle.getnframes())
        if not frames:
            return None
        samples = np.frombuffer(frames, dtype="<i2").astype("float32") / 32768.0
        return samples
    except (OSError, ValueError, ImportError, wave.Error):
        return None


def transcribe_whisper(audio_path: str | Path, model_name: str = "") -> list[dict[str, Any]]:
    """Return word timings from Whisper. Raises ReelToolMissing when absent."""
    backend = _whisper_available()
    if not backend:
        raise ReelToolMissing(
            "Whisper is not installed on this server. Uploaded voices and long recordings cannot be captioned here; use the local runner or an edge-tts voice."
        )
    model = (model_name or os.environ.get("NEXUS_WHISPER_MODEL", "tiny.en") or "tiny.en").strip()
    if backend == "faster-whisper":
        from faster_whisper import WhisperModel  # type: ignore

        key = f"faster:{model}"
        if key not in WHISPER_CACHE:
            WHISPER_CACHE[key] = WhisperModel(model, device="cpu", compute_type="int8")
        engine = WHISPER_CACHE[key]
        try:
            # Pass decoded samples directly. This avoids a PyAV API mismatch in
            # some faster-whisper builds and keeps timing identical.
            audio_input: Any = _wav_samples(Path(audio_path))
            if audio_input is None:
                audio_input = str(audio_path)
            segments, _info = engine.transcribe(
                audio_input, beam_size=1, word_timestamps=True, vad_filter=False
            )
            words: list[dict[str, Any]] = []
            for segment in segments:
                for word in segment.words or []:
                    text = str(word.word or "").strip()
                    if text:
                        words.append(
                            {
                                "start": round(max(0.0, float(word.start)), 3),
                                "end": round(max(float(word.start) + 0.05, float(word.end)), 3),
                                "text": text,
                            }
                        )
            return reel_clips.normalise_words(words)
        except Exception as exc:  # noqa: BLE001 - model download or decode failure
            raise RuntimeError(f"Whisper could not transcribe the speech: {str(exc)[:180]}") from exc

    import whisper  # type: ignore

    key = f"openai:{model}"
    if key not in WHISPER_CACHE:
        WHISPER_CACHE[key] = whisper.load_model(model)
    try:
        result = WHISPER_CACHE[key].transcribe(str(audio_path), word_timestamps=True)
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"Whisper could not transcribe the speech: {str(exc)[:180]}") from exc
    words = []
    for segment in result.get("segments") or []:
        for word in segment.get("words") or []:
            text = str(word.get("word") or "").strip()
            if text:
                words.append(
                    {
                        "start": round(float(word.get("start", 0.0)), 3),
                        "end": round(float(word.get("end", 0.0)), 3),
                        "text": text,
                    }
                )
    return reel_clips.normalise_words(words)


# ----------------------------------------------------------------- ffmpeg io
def _run_ffmpeg(args: list[str], *, timeout: float = 900.0, label: str = "FFmpeg") -> None:
    ffmpeg = _which("ffmpeg", "NEXUS_FFMPEG_PATH")
    if not ffmpeg:
        raise ReelToolMissing("FFmpeg is not installed on this server.")
    done = subprocess.run(
        [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", *args],
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    if done.returncode != 0:
        message = (done.stderr or "").strip().splitlines()[-1] if (done.stderr or "").strip() else ""
        raise RuntimeError(f"{label} failed: {message[:220] or 'unknown error'}")


def _cut_audio(source: str | Path, start: float, end: float, dest: Path) -> None:
    _run_ffmpeg(
        [
            "-ss", f"{max(0.0, start):.3f}", "-t", f"{max(0.5, end - start):.3f}",
            "-i", str(source), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(dest),
        ],
        timeout=300,
        label="Audio extract",
    )


def _encode_frames(
    frames_dir: Path,
    *,
    pattern: str,
    fps: int,
    audio: Path,
    audio_filter: str,
    duration: float,
    dest: Path,
    crf: int,
    preset: str,
    source_video: str | Path | None = None,
    clip_start: float = 0.0,
    width: int = 1080,
    height: int = 1920,
) -> None:
    if source_video:
        _run_ffmpeg(
            [
                "-ss", f"{max(0.0, clip_start):.3f}", "-t", f"{duration:.3f}",
                "-i", str(source_video),
                "-framerate", str(fps), "-start_number", "0", "-i", str(frames_dir / pattern),
                "-filter_complex",
                f"[0:v]scale={width}:{height}:force_original_aspect_ratio=increase,"
                f"crop={width}:{height},fps={fps}[bg];"
                f"[bg][1:v]overlay=0:0:shortest=1,format=yuv420p[v]",
                "-map", "[v]", "-an",
                "-c:v", "libx264", "-preset", preset, "-crf", str(crf),
                "-pix_fmt", "yuv420p", "-r", str(fps),
                "-t", f"{duration:.3f}", "-movflags", "+faststart", str(dest),
            ],
            label="Video encode",
        )
        return
    _run_ffmpeg(
        [
            "-framerate", str(fps), "-start_number", "0", "-i", str(frames_dir / pattern),
            "-i", str(audio),
            "-filter_complex", f"[1:a]{audio_filter}[a]",
            "-map", "0:v", "-map", "[a]",
            "-c:v", "libx264", "-preset", preset, "-crf", str(crf),
            "-pix_fmt", "yuv420p", "-r", str(fps),
            "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2",
            "-t", f"{duration:.3f}", "-movflags", "+faststart", str(dest),
        ],
        label="Video encode",
    )


def _extract_cover(video: Path, at: float, dest: Path, width: int, height: int) -> None:
    _run_ffmpeg(
        [
            "-ss", f"{max(0.0, at):.2f}", "-i", str(video), "-frames:v", "1",
            "-vf", f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height}",
            "-q:v", "2", str(dest),
        ],
        timeout=120,
        label="Cover frame",
    )


def _try_hyperframes(composition: Path, output: Path, timeout: float = 900.0) -> tuple[bool, str]:
    """Try the real HyperFrames CLI. Returns (ok, note)."""
    state = tool_state()
    if not state["tools"]["hyperframes"]["ok"]:
        return False, state["tools"]["hyperframes"].get("reason") or "HyperFrames is not available."
    binary = state["tools"]["hyperframes"].get("path") or ""
    if not binary:
        return False, "HyperFrames CLI was not found."
    try:
        done = subprocess.run(
            [binary, "render", "-c", str(composition), "-o", str(output)],
            cwd=str(composition.parent),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return False, f"HyperFrames could not start: {type(exc).__name__}."
    if done.returncode != 0 or not output.is_file() or output.stat().st_size == 0:
        tail = ((done.stderr or done.stdout or "").strip().splitlines() or [""])[-1]
        return False, f"HyperFrames render failed: {tail[:200] or 'no output file'}."
    return True, "Rendered with HyperFrames, then FFmpeg added the voice and loudness."


def _mux_audio(video: Path, audio: Path, audio_filter: str, duration: float, dest: Path) -> None:
    _run_ffmpeg(
        [
            "-i", str(video), "-i", str(audio),
            "-filter_complex", f"[1:a]{audio_filter}[a]",
            "-map", "0:v", "-map", "[a]",
            "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
            "-t", f"{duration:.2f}", "-movflags", "+faststart", str(dest),
        ],
        label="Audio mix",
    )


# ---------------------------------------------------------------- main render
def render_reel(
    spec: dict[str, Any],
    out_dir: str | Path,
    *,
    preview: bool = False,
    progress: ProgressFn | None = None,
) -> dict[str, Any]:
    """Run one full render. Returns real output facts, never a mock result."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    work = out / ("work_preview" if preview else "work_final")
    if work.exists():
        shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True, exist_ok=True)

    style = spec.get("style_spec") or reel_style.default_spec(str(spec.get("brand") or "hilal"))
    template = str(spec.get("template") or "clipper")
    brand = str(spec.get("brand") or "hilal").lower()
    script = str(spec.get("script") or "").strip()
    topic = str(spec.get("topic") or "").strip()
    source_video = str(spec.get("source_video") or "").strip()
    clip_start = float(spec.get("clip_start") or 0.0)
    clip_end = spec.get("clip_end")
    voice_path = str(spec.get("voice_path") or "").strip()
    voice_name = str(spec.get("voice_name") or "en-US-GuyNeural")
    model_name = str(spec.get("whisper_model") or os.environ.get("NEXUS_WHISPER_MODEL", "tiny.en") or "tiny.en")

    fps = 15 if preview else 30
    width, height = (540, 960) if preview else (1080, 1920)
    rendered: dict[str, Any] = {
        "preview": preview,
        "renderer": "builtin",
        "renderer_note": "",
        "captions_source": "",
        "warnings": [],
    }
    audio_for_render: Path | None = None
    words: list[dict[str, Any]] = []

    try:
        _report(progress, "voice", 5, "Preparing the script and voice")
        if source_video:
            probe = reel_media.probe_media(source_video)
            if not probe.get("ok"):
                raise RuntimeError(probe.get("error") or "The recording could not be read.")
            if not probe.get("has_audio"):
                raise ValueError("The selected recording has no audio track, so there is no speech to caption.")
            if clip_end is None:
                clip_start = 0.0
                clip_end = probe["duration"]
            clip_start = max(0.0, float(clip_start))
            clip_end = min(float(probe["duration"]), float(clip_end))
            duration = clip_end - clip_start
            if duration < 19.5 or duration > 40.5:
                raise ValueError(
                    f"The selected clip is {duration:.1f} seconds. Reels must be 20 to 40 seconds."
                )
            wav = work / "clip.wav"
            _cut_audio(source_video, clip_start, clip_end, wav)
            audio_for_render = wav
            _report(progress, "captions", 15, "Transcribing the clip with Whisper")
            words = transcribe_whisper(wav, model_name)
            rendered["captions_source"] = f"Whisper ({model_name})"
            if not script:
                script = " ".join(word["text"] for word in words).strip()
        elif voice_path:
            if not _whisper_available():
                raise ReelToolMissing(
                    "Whisper is not installed on this server, so captions cannot be timed for an uploaded voice. Use an edge-tts voice or the local runner."
                )
            wav = work / "voice.wav"
            reel_media.extract_audio(voice_path, wav)
            audio_for_render = Path(voice_path)
            _report(progress, "captions", 18, "Transcribing your voice with Whisper")
            words = transcribe_whisper(wav, model_name)
            rendered["captions_source"] = f"Whisper ({model_name})"
            if not script:
                script = " ".join(word["text"] for word in words).strip()
            probe = reel_media.probe_media(audio_for_render)
            if not probe.get("ok"):
                raise RuntimeError(probe.get("error") or "The voice recording could not be read.")
            audio_duration = float(probe["duration"])
            if audio_duration > 40.5:
                raise ValueError(
                    f"The voice track is {audio_duration:.1f} seconds. Reels must be 20 to 40 seconds. Shorten it."
                )
            duration = max(20.0, audio_duration + 0.25)
            if audio_duration < 20.0:
                rendered["warnings"].append("The voice is shorter than 20 seconds; the end frame holds to reach 20 seconds.")
        else:
            if not script:
                script = script_from_topic(topic, brand)
            voice_provider = str(spec.get("voice_provider") or "auto").lower()
            omni_audio: bytes | None = None
            omni_mime = "audio/mpeg"
            omni_note = ""
            if voice_provider != "edge":
                from app.services import omnivoice

                omni_path = spec.get("database_path")
                omni_user = str(spec.get("user_id") or "")
                try:
                    _report(progress, "voice", 8, "Asking OmniVoice on the GPU host for the voice")
                    outcome = omnivoice.synthesize(
                        omni_path,
                        omni_user,
                        script,
                        voice=str(spec.get("omni_voice") or ""),
                        allow_fallback=False,
                    )
                    omni_audio = outcome["audio"]
                    omni_mime = str(outcome.get("mime_type") or "audio/mpeg")
                    rendered["voice_source"] = "OmniVoice"
                except Exception as exc:  # noqa: BLE001 - honest fallback to edge-tts
                    omni_note = str(exc)[:200] or exc.__class__.__name__
            edge = None
            edge_words: list[dict[str, Any]] = []
            if omni_audio is not None:
                suffix = ".wav" if "wav" in omni_mime.lower() else (".ogg" if "ogg" in omni_mime.lower() else ".mp3")
                audio_for_render = work / f"voice{suffix}"
                audio_for_render.write_bytes(omni_audio)
            else:
                if voice_provider != "edge" and omni_note:
                    rendered["voice_fallback_reason"] = omni_note
                _report(progress, "voice", 8, "Making the free voice with edge-tts")
                edge = synth_edge_tts(script, voice_name, work / "voice.mp3")
                audio_for_render = Path(edge["path"])
                edge_words = reel_clips.normalise_words(edge.get("words") or [])
                rendered["voice_source"] = (
                    f"free edge-tts fallback ({omni_note})" if omni_note else "free edge-tts"
                )
            probe = reel_media.probe_media(audio_for_render)
            if not probe.get("ok"):
                raise RuntimeError(probe.get("error") or "The voice track could not be read.")
            audio_duration = float(probe["duration"])
            if audio_duration > 40.5:
                raise ValueError(
                    f"The voice track is {audio_duration:.1f} seconds. Reels must be 20 to 40 seconds. Shorten the script."
                )
            if _whisper_available():
                try:
                    _report(progress, "captions", 22, "Timing words with Whisper")
                    wav = work / "voice.wav"
                    reel_media.extract_audio(audio_for_render, wav)
                    words = transcribe_whisper(wav, model_name)
                    rendered["captions_source"] = f"Whisper ({model_name})"
                except Exception as exc:  # noqa: BLE001 - fall back to real edge timings
                    rendered["warnings"].append(str(exc)[:200])
            if not words:
                if edge_words:
                    words = edge_words
                    rendered["captions_source"] = (
                        "edge-tts word boundaries (Whisper is not installed on this server)"
                        if not _whisper_available()
                        else "edge-tts word boundaries (Whisper returned no words)"
                    )
                elif omni_audio is not None:
                    tokens = script.split()
                    total_chars = max(1, sum(len(token) for token in tokens))
                    cursor = 0.0
                    for token in tokens:
                        span = max(0.18, audio_duration * len(token) / total_chars)
                        words.append({"start": round(cursor, 3), "end": round(cursor + span, 3), "text": token})
                        cursor += span
                    rendered["captions_source"] = (
                        "OmniVoice audio with estimated word timings (Whisper is not installed on this server)"
                    )
                    rendered["warnings"].append(
                        "Whisper is not installed, so caption word timings are estimated from the OmniVoice audio length."
                    )
                else:
                    raise RuntimeError(
                        "No word timings were found. Install Whisper for captions or use another script."
                    )
            duration = max(20.0, min(40.0, audio_duration + 0.35))
            if audio_duration < 20.0:
                rendered["warnings"].append("The voice is shorter than 20 seconds; the end frame holds to reach 20 seconds.")

        if not words:
            raise RuntimeError("No word timings were found in the speech.")
        words = reel_clips.normalise_words(words)
        words = [word for word in words if word["start"] < duration]
        if not words:
            raise RuntimeError("No speech was detected in the first 40 seconds.")
        for word in words:
            word["end"] = min(word["end"], duration)
        max_words = int(style.get("caption", {}).get("words_per_caption", 3))
        captions = reel_clips.group_captions(words, max_words=max(3, max_words))
        if not captions:
            raise RuntimeError("Captions could not be built from the word timings.")
        srt_text = reel_clips.build_srt(captions)

        title = str(spec.get("title") or "").strip() or _title_from_script(script, topic)
        chip = str(spec.get("chip_label") or "").strip()
        if not chip:
            chip = str(style.get("hook", {}).get("label_style") or "TOOL #3")
        initials = _initials(spec.get("client_name") or ("TZ" if brand == "tzhhm" else "H"))
        meta = {
            "chip": chip,
            "initials": initials,
            "speaker_label": "SPEAKER" if source_video else "NEXUS VOICE",
            "template": template,
            "title": title,
            "brand": brand,
        }
        rendered["script"] = script
        rendered["title"] = title
        rendered["caption_count"] = len(captions)
        rendered["word_count"] = len(words)

        _report(progress, "animation", 32, "Writing the HTML animation")
        reel_frames.write_composition_html(
            out / "composition.html",
            style=style,
            meta=meta,
            captions=captions,
            duration=duration,
            width=width,
            height=height,
            fps=fps,
        )

        stem = "preview" if preview else "reel"
        video_path = out / f"{stem}.mp4"
        renderer_ok = False
        # HyperFrames is tried for the final render when its CLI and browser are ready.
        if not preview and not source_video:
            _report(progress, "animation", 40, "Rendering the HTML animation")
            ok, note = _try_hyperframes(out / "composition.html", work / "hf.mp4")
            if ok:
                _report(progress, "mux", 70, "Mixing the voice and loudness")
                measure = reel_media.measure_loudness(audio_for_render)
                _mux_audio(work / "hf.mp4", audio_for_render, reel_media.loudnorm_filter(measure), duration, video_path)
                renderer_ok = True
                rendered["renderer"] = "hyperframes"
                rendered["renderer_note"] = note
            else:
                rendered["renderer_note"] = note + " Used the built-in frame renderer instead."

        if not renderer_ok:
            _report(progress, "animation", 40, "Drawing the clipper template")
            frames_dir = work / "frames"
            frames_dir.mkdir(parents=True, exist_ok=True)
            painter = reel_frames.FramePainter(
                width, height, style=style, meta=meta, captions=captions, duration=duration, overlay=bool(source_video)
            )
            total_frames = max(1, int(math.ceil(duration * fps)))
            pattern = "o_%05d.png" if source_video else "f_%05d.jpg"
            for index in range(total_frames):
                t = index / fps
                image = painter.paint(t)
                if source_video:
                    image.save(frames_dir / (pattern % index), format="PNG", optimize=False)
                else:
                    image.save(frames_dir / (pattern % index), format="JPEG", quality=86)
                if index % max(1, total_frames // 12) == 0:
                    _report(progress, "animation", 40 + int(40 * index / total_frames), f"Drawing frame {index + 1} of {total_frames}")
            _report(progress, "mux", 82, "Encoding the MP4 and setting loudness near -14 LUFS")
            measure = reel_media.measure_loudness(audio_for_render)
            audio_filter = reel_media.loudnorm_filter(measure)
            silent_video = work / "video_only.mp4" if source_video else video_path
            _encode_frames(
                frames_dir,
                pattern=pattern,
                fps=fps,
                audio=audio_for_render,
                audio_filter=audio_filter,
                duration=duration,
                dest=silent_video,
                crf=30 if preview else 20,
                preset="ultrafast" if preview else "veryfast",
                source_video=source_video or None,
                clip_start=clip_start,
                width=width,
                height=height,
            )
            if source_video:
                _mux_audio(silent_video, audio_for_render, audio_filter, duration, video_path)
            if not rendered["renderer_note"]:
                state = tool_state()
                rendered["renderer_note"] = state.get("render_note") or ""
            rendered["renderer"] = "builtin"

        if not video_path.is_file() or video_path.stat().st_size == 0:
            raise RuntimeError("The encoder finished without a video file.")

        cover_path = out / (f"{stem}.jpg")
        _extract_cover(video_path, min(1.2, max(0.1, duration / 2)), cover_path, width, height)
        if preview:
            (out / "preview.srt").write_text(srt_text, encoding="utf-8")
        else:
            (out / "captions.srt").write_text(srt_text, encoding="utf-8")
            if (out / "preview.mp4").is_file():
                (out / "preview.jpg").unlink(missing_ok=True)
                (out / "preview.srt").unlink(missing_ok=True)

        facts = reel_media.probe_media(video_path)
        loud = reel_media.measure_loudness(video_path)
        rendered.update(
            {
                "duration": round(float(facts.get("duration") or duration), 3),
                "width": facts.get("width") or width,
                "height": facts.get("height") or height,
                "fps": facts.get("fps") or fps,
                "size_bytes": video_path.stat().st_size,
                "loudness_lufs": round(float(loud["input_i"]), 2) if loud.get("ok") else None,
                "preview_file": f"{stem}.mp4",
                "cover_file": f"{stem}.jpg",
                "srt_file": "preview.srt" if preview else "captions.srt",
                "html_file": "composition.html",
            }
        )
        _report(progress, "done", 100, "Render finished")
        return rendered
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _title_from_script(script: str, topic: str) -> str:
    source = topic.strip() or script.strip()
    words = re.findall(r"[A-Za-z0-9'#]+", source)
    title = " ".join(words[:8])
    return title[:70] or "Nexus reel"


def _initials(name: str) -> str:
    parts = re.findall(r"[A-Za-z0-9]+", str(name or ""))
    if not parts:
        return "N"
    if len(parts) == 1:
        return parts[0][:2].upper()
    return (parts[0][0] + parts[1][0]).upper()
