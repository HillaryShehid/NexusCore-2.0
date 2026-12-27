"""Background render jobs for the reel editor.

A job row is created as queued and returns at once. A worker thread moves it
through rendering, candidates_ready or preview_ready, then done or failed.
Long jobs never run inside the HTTP request. If the server restarts while a
job is rendering, the job is marked failed with a plain reason. There is no
auto-post and nothing here touches a social network.
"""

from __future__ import annotations

import logging
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.services import reel_clips, reel_media, reel_render, reel_style
from app.services.reel_store import ReelStore
from app.services.reel_tools import outputs_dir, reel_root, uploads_dir

logger = logging.getLogger("nexuscore.reels")

ACTIVE: set[str] = set()
_LOCK = threading.Lock()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _raw_requested() -> bool:
    return os.environ.get("NEXUS_REELS_SYNC", "").strip().lower() in ("1", "true", "yes", "on")


def upload_path(upload: dict[str, Any] | None) -> Path | None:
    if not upload:
        return None
    stored = str(upload.get("stored_name") or "")
    if not stored or "/" in stored or "\\" in stored or stored.startswith("."):
        return None
    path = uploads_dir() / stored
    return path if path.is_file() else None


def start_job(job_id: str, store: ReelStore) -> None:
    """Run now for tests when NEXUS_REELS_SYNC is set, else in a thread."""
    with _LOCK:
        if job_id in ACTIVE:
            return
        ACTIVE.add(job_id)
    if os.environ.get("NEXUS_REELS_SYNC", "").strip().lower() in ("1", "true", "yes", "on"):
        try:
            run_job(job_id, store)
        finally:
            with _LOCK:
                ACTIVE.discard(job_id)
        return
    thread = threading.Thread(
        target=_thread_entry,
        args=(job_id, str(store.path)),
        name=f"reel-{job_id[:8]}",
        daemon=True,
    )
    thread.start()


def _thread_entry(job_id: str, database_path: str) -> None:
    try:
        run_job(job_id, ReelStore(database_path))
    except Exception:  # pragma: no cover - run_job records its own failure
        logger.exception("Reel job %s crashed", job_id)
    finally:
        with _LOCK:
            ACTIVE.discard(job_id)


def _style_for(job: dict[str, Any], store: ReelStore) -> tuple[str, dict[str, Any]]:
    md = str(job.get("style_md") or "").strip()
    if not md and job.get("style_id"):
        saved = store.get_style(str(job["style_id"]), str(job["user_id"]))
        if saved:
            md = str(saved.get("content") or "")
    brand = str(job.get("brand") or "hilal")
    if not md:
        md = reel_style.default_style_md(brand)
    spec = reel_style.parse_style_md(md, brand)
    return md, spec


def _existing_result(store: ReelStore, job_id: str) -> dict[str, Any]:
    job = store.get_job(job_id) or {}
    return dict(job.get("result") or {})


def run_job(job_id: str, store: ReelStore) -> None:
    """Execute one queued job and save honest state and real outputs."""
    job = store.get_job(job_id)
    if job is None:
        return
    user_id = str(job["user_id"])
    job_dir = outputs_dir() / job_id
    job_dir.mkdir(parents=True, exist_ok=True)
    kind = str(job.get("kind") or "reel")
    phase = str(job.get("phase") or "preview")

    def progress(stage: str, percent: int, note: str = "") -> None:
        store.update_job(
            job_id,
            status="rendering",
            stage=stage,
            progress=max(0, min(99, int(percent))),
            error="",
        )

    store.update_job(job_id, status="rendering", stage="queued", progress=2, error="")

    try:
        _style_md, style_spec = _style_for(job, store)
        if kind == "clips":
            progress("candidates", 6, "Reading the recording")
            upload = upload_path(store.get_upload(str(job.get("upload_id") or ""), user_id))
            if upload is None:
                raise RuntimeError("The uploaded recording was not found. Upload it again.")
            probe = reel_media.probe_media(upload)
            if not probe.get("ok"):
                raise RuntimeError(probe.get("error") or "The recording could not be read.")
            duration = float(probe.get("duration") or 0.0)
            if duration < 20.0:
                raise ValueError(
                    f"The recording is {duration:.1f} seconds. It needs at least 20 seconds so one 20 to 40 second clip can be cut."
                )
            if not probe.get("has_audio"):
                raise ValueError("The recording has no audio track, so there is no speech to find.")
            progress("captions", 15, "Transcribing the recording with Whisper")
            audio = job_dir / "source_audio.wav"
            reel_media.extract_audio(upload, audio)
            try:
                model = os.environ.get("NEXUS_WHISPER_MODEL", "tiny.en").strip() or "tiny.en"
                words = reel_render.transcribe_whisper(audio, model)
                windows = reel_media.audio_energy_windows(upload, duration, window=4.0)
            finally:
                audio.unlink(missing_ok=True)
            progress("candidates", 70, "Scoring 20 to 40 second moments")
            candidates = reel_clips.pick_clip_candidates(
                words, duration, min_len=20.0, max_len=40.0, max_clips=5, loudness_windows=windows
            )
            if not candidates:
                raise RuntimeError(
                    "No clear 20 to 40 second moment was found in the speech. Check that the recording has steady speech."
                )
            for index, candidate in enumerate(candidates):
                progress("candidates", 75 + int(20 * index / max(1, len(candidates))), f"Cutting preview for {candidate['title']}")
                filename = f"candidate_{candidate['id']}.mp4"
                reel_media.cut_clip_preview(
                    upload, float(candidate["start"]), float(candidate["end"]), job_dir / filename,
                    width=360, height=640,
                )
                candidate["preview_file"] = filename
            result = {
                "source_duration": round(duration, 2),
                "candidate_count": len(candidates),
                "captions_source": f"Whisper ({os.environ.get('NEXUS_WHISPER_MODEL', 'tiny.en') or 'tiny.en'})",
                "candidates": candidates,
                "renderer": "builtin",
            }
            store.update_job(
                job_id,
                status="candidates_ready",
                stage="done",
                progress=100,
                candidates=candidates,
                result=result,
                error="",
            )
            return

        # A clip job renders one chosen candidate from a recording; a reel job
        # renders from a topic, script or uploaded voice.
        source_video = ""
        voice_path = ""
        clip_start = job.get("clip_start")
        clip_end = job.get("clip_end")
        if kind == "clip":
            upload = upload_path(store.get_upload(str(job.get("upload_id") or ""), user_id))
            if upload is None:
                raise RuntimeError("The source recording was not found. Upload it again.")
            source_video = str(upload)
        elif str(job.get("source_type")) == "voice":
            upload = upload_path(store.get_upload(str(job.get("voice_upload_id") or ""), user_id))
            if upload is None:
                raise RuntimeError("The uploaded voice recording was not found. Upload it again.")
            voice_path = str(upload)

        spec = {
            "script": job.get("script") or "",
            "topic": job.get("topic") or "",
            "brand": job.get("brand") or "hilal",
            "template": job.get("template") or "clipper",
            "voice_name": job.get("voice_name") or "en-US-GuyNeural",
            "voice_provider": job.get("voice_provider") or "auto",
            "user_id": str(user_id or ""),
            "database_path": str(store.path),
            "style_spec": style_spec,
            "title": job.get("title") or "",
            "chip_label": job.get("clip_label") or "",
            "client_name": job.get("clip_label") or "",
            "source_video": source_video,
            "voice_path": voice_path,
            "clip_start": float(clip_start or 0.0),
            "clip_end": float(clip_end) if clip_end is not None else None,
        }
        is_preview = phase != "final"
        rendered = reel_render.render_reel(spec, job_dir, preview=is_preview, progress=progress)
        previous = _existing_result(store, job_id) if not is_preview else {}
        merged = dict(previous)
        merged.update(rendered)
        if is_preview:
            merged.update(
                {
                    "preview_video": rendered.get("preview_file", "preview.mp4"),
                    "preview_cover": rendered.get("cover_file", "preview.jpg"),
                    "preview_srt": rendered.get("srt_file", "preview.srt"),
                }
            )
        else:
            merged.update(
                {
                    "video": rendered.get("preview_file", "reel.mp4"),
                    "cover": rendered.get("cover_file", "cover.jpg"),
                    "srt": rendered.get("srt_file", "captions.srt"),
                    "phase": "final",
                }
            )
        store.update_job(
            job_id,
            status="preview_ready" if is_preview else "done",
            stage="done",
            progress=100,
            result=merged,
            error="",
        )
    except Exception as exc:  # noqa: BLE001 - keep the real reason for the owner
        logger.warning("Reel job %s failed: %s", job_id, str(exc)[:200])
        message = str(exc).strip() or type(exc).__name__
        store.update_job(
            job_id,
            status="failed",
            stage="failed",
            progress=0,
            error=message[:500],
        )


def recover_orphans(store: ReelStore, user_id: str) -> None:
    """Mark jobs left in a running state by a server restart as failed."""
    now = datetime.now(timezone.utc)
    with _LOCK:
        active = set(ACTIVE)
    for job in store.list_jobs(user_id, limit=100):
        status = str(job.get("status") or "")
        if status not in ("queued", "rendering", "approved"):
            continue
        if job["id"] in active:
            continue
        try:
            updated = datetime.fromisoformat(str(job.get("updated_at") or "").replace("Z", "+00:00"))
            if updated.tzinfo is None:
                updated = updated.replace(tzinfo=timezone.utc)
        except ValueError:
            updated = now
        if (now - updated).total_seconds() < 12:
            continue
        store.update_job(
            job["id"],
            status="failed",
            stage="failed",
            progress=0,
            error="The server restarted before this render finished. Start it again.",
        )
