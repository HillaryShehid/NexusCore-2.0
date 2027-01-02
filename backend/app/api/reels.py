"""Owner API for the reel editor (sixth client add-on).

Uploads, style.md files, background render jobs and honest tool checks.
Nothing posts to Instagram or any other network. A finished render is shown
only when its real file exists under the job folder or the local-runner
library folder.
"""

from __future__ import annotations

import json
import logging
import mimetypes
import os
import re
import shutil
from functools import lru_cache
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app.api.auth import AuthUser, get_current_user
from app.api.client_addons import _require_owner
from app.core.config import settings
from app.services import reel_jobs, reel_media, reel_style, reel_tools
from app.services.client_addons_store import ClientAddonsStore
from app.services.reel_store import JOB_STATUSES, SERIES, SOURCE_TYPES, TEMPLATES, ReelStore

logger = logging.getLogger("nexuscore.reels")

router = APIRouter(prefix="/client-addons/reels", tags=["client-addons-reels"])

VOICES = [
    {"id": "en-US-GuyNeural", "name": "Guy (US, male)"},
    {"id": "en-US-AriaNeural", "name": "Aria (US, female)"},
    {"id": "en-US-JennyNeural", "name": "Jenny (US, female)"},
    {"id": "en-GB-RyanNeural", "name": "Ryan (UK, male)"},
    {"id": "en-AU-NatashaNeural", "name": "Natasha (AU, female)"},
]
UPLOAD_KINDS = ("recording", "voice", "reference")
MAX_UPLOAD_BYTES = 500 * 1024 * 1024
SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,120}$")
ALLOWED_UPLOAD_EXT = {
    ".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi",
    ".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac",
}


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


router.dependencies.append(Depends(_no_store))


@lru_cache(maxsize=4)
def _store_for(path: str) -> ReelStore:
    return ReelStore(path)


def get_reel_store() -> ReelStore:
    return _store_for(settings.database_path)


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _raw_request() -> bool:
    return os.environ.get("NEXUS_REELS_SYNC", "").strip().lower() in ("1", "true", "yes", "on")


# ------------------------------------------------------------------- views
def _file_url(job_id: str, name: str) -> str:
    return f"/api/client-addons/reels/jobs/{job_id}/files/{name}"


def _job_view(job: dict[str, Any]) -> dict[str, Any]:
    data = dict(job)
    job_id = str(data.get("id") or "")
    result = dict(data.get("result") or {})
    urls: dict[str, str] = {}
    for key in ("preview_video", "preview_cover", "preview_srt", "video", "cover", "srt", "html_file"):
        name = str(result.get(key) or "")
        if name and Path(name).name == name:
            urls[key] = _file_url(job_id, name)
    result["urls"] = urls
    data["result"] = result
    candidates = []
    for item in data.get("candidates") or []:
        candidate = dict(item)
        preview_file = str(candidate.pop("preview_file", "") or "")
        if preview_file and Path(preview_file).name == preview_file:
            candidate["preview_url"] = _file_url(job_id, preview_file)
        candidates.append(candidate)
    data["candidates"] = candidates
    data.pop("style_md", None)
    data.pop("user_id", None)
    return data


def _library_entries() -> list[dict[str, Any]]:
    folder = reel_tools.library_dir()
    if not folder.is_dir():
        return []
    entries: list[dict[str, Any]] = []
    for manifest in sorted(folder.glob("*.result.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:60]:
        try:
            data = json.loads(manifest.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        video = str(data.get("video") or "")
        if not video or Path(video).name != video or not (folder / video).is_file():
            continue
        result = dict(data)
        result["urls"] = {
            "video": f"/api/client-addons/reels/library/files/{video}",
            **(
                {"srt": f"/api/client-addons/reels/library/files/{data['srt']}"}
                if data.get("srt") and (folder / str(data["srt"])).is_file()
                else {}
            ),
            **(
                {"cover": f"/api/client-addons/reels/library/files/{data['cover']}"}
                if data.get("cover") and (folder / str(data["cover"])).is_file()
                else {}
            ),
        }
        entry_id = str(data.get("id") or manifest.name.replace(".result.json", ""))
        entries.append(
            {
                "id": f"library-{entry_id}",
                "kind": "reel",
                "title": str(data.get("title") or entry_id),
                "source_type": "local",
                "source": "local_runner",
                "brand": str(data.get("brand") or "hilal"),
                "series": str(data.get("series") or "client_reel"),
                "template": str(data.get("template") or "clipper"),
                "status": "done",
                "status_label": "Done (local runner)",
                "stage": "done",
                "stage_label": "Finished on local runner",
                "progress": 100,
                "error": "",
                "phase": "final",
                "result": result,
                "candidates": [],
                "created_at": str(data.get("created_at") or manifest.stat().st_mtime_ns),
                "updated_at": str(data.get("created_at") or ""),
                "local": True,
            }
        )
    return entries


def _overview(store: ReelStore, user: AuthUser) -> dict[str, Any]:
    store.ensure_default_styles(user.id)
    reel_jobs.recover_orphans(store, user.id)
    state = reel_tools.tool_state()
    folder = reel_tools.library_dir()
    all_jobs = [_job_view(job) for job in store.list_jobs(user.id, limit=60)]
    styles = [
        {
            "id": item["id"],
            "brand": item["brand"],
            "brand_label": reel_style.BRANDS.get(item["brand"], item["brand"]),
            "name": item["name"],
            "content": item["content"],
            "is_default": bool(item.get("is_default")),
            "source": item.get("source", "manual"),
            "updated_at": item["updated_at"],
        }
        for item in store.list_styles(user.id)
    ]
    return {
        "tools": state,
        "templates": TEMPLATES,
        "styles": styles,
        "voices": VOICES,
        "jobs": all_jobs,
        "library": {
            "dir": str(folder),
            "exists": folder.is_dir(),
            "entries": _library_entries(),
            "runner": "scripts/reel_runner.py",
            "instructions": (
                "On a machine with FFmpeg, Node 22+, edge-tts and faster-whisper, run: "
                "python scripts/reel_runner.py --spec runner-spec.json --out <library folder>. "
                "Finished files and a .result.json manifest land in the folder Nexus reads."
            ),
        },
        "notes": [
            "Nothing is posted to Instagram or any social network from this page.",
            "A preview is rendered first. Only an approved preview starts the final 1080x1920 render.",
        ],
        "job_count": len(all_jobs) + len(_library_entries()),
    }


# ------------------------------------------------------------------ models
class StyleIn(BaseModel):
    brand: str = Field(default="hilal", max_length=40)
    name: str = Field(default="", max_length=120)
    content: str = Field(min_length=1, max_length=20000)
    style_id: str = Field(default="", max_length=80)


class StyleDraftIn(BaseModel):
    brand: str = Field(default="hilal", max_length=40)
    name: str = Field(default="", max_length=120)
    client_name: str = Field(default="", max_length=120)
    reference_ids: list[str] = Field(default_factory=list)


class JobIn(BaseModel):
    client_id: str | None = Field(default=None, max_length=80)
    brand: str = Field(default="", max_length=40)
    series: str = Field(default="client_reel", max_length=40)
    mode: str = Field(default="reel", max_length=20)
    source_type: str = Field(default="topic", max_length=20)
    topic: str = Field(default="", max_length=4000)
    script: str = Field(default="", max_length=12000)
    title: str = Field(default="", max_length=160)
    style_id: str = Field(default="", max_length=80)
    template: str = Field(default="clipper", max_length=40)
    voice_name: str = Field(default="en-US-GuyNeural", max_length=80)
    upload_id: str = Field(default="", max_length=80)
    voice_upload_id: str = Field(default="", max_length=80)
    reference_ids: list[str] = Field(default_factory=list)


# ------------------------------------------------------------------ styles
@router.post("/styles")
def save_style(
    payload: StyleIn,
    user: AuthUser = Depends(get_current_user),
    store: ReelStore = Depends(get_reel_store),
) -> dict[str, Any]:
    _require_owner(user)
    try:
        saved = store.save_style(
            user.id,
            brand=payload.brand,
            name=payload.name,
            content=payload.content,
            style_id=payload.style_id,
        )
    except (ValueError, LookupError) as exc:
        raise HTTPException(status_code=422 if isinstance(exc, ValueError) else 404, detail=str(exc)) from exc
    return {
        "id": saved["id"],
        "brand": saved["brand"],
        "brand_label": reel_style.BRANDS.get(saved["brand"], saved["brand"]),
        "name": saved["name"],
        "content": saved["content"],
        "is_default": bool(saved.get("is_default")),
        "source": saved.get("source", "manual"),
        "updated_at": saved["updated_at"],
    }


@router.post("/styles/draft")
def draft_style(
    payload: StyleDraftIn,
    user: AuthUser = Depends(get_current_user),
    store: ReelStore = Depends(get_reel_store),
) -> dict[str, Any]:
    _require_owner(user)
    brand = payload.brand.strip().lower()
    if brand not in reel_style.BRANDS:
        raise HTTPException(status_code=422, detail="Choose Hilal or TZHHM clients as the brand.")
    refs = [item for item in payload.reference_ids if str(item).strip()]
    if len(refs) < 2:
        raise HTTPException(status_code=422, detail="Add at least two reference reels to draft a style.")
    if len(refs) > 3:
        raise HTTPException(status_code=422, detail="Use two or three reference reels for a style draft.")
    state = reel_tools.tool_state()
    if not state["tools"]["ffprobe"]["ok"]:
        raise HTTPException(
            status_code=503,
            detail="ffprobe is not installed on this server, so reference reels cannot be measured here. Use the local runner.",
        )
    analyses: list[dict[str, Any]] = []
    for ref_id in refs:
        upload = store.get_upload(ref_id, user.id)
        if upload is None or upload.get("kind") != "reference":
            raise HTTPException(status_code=404, detail="One of the reference reels was not found. Upload it again.")
        path = _upload_file(upload)
        if path is None:
            raise HTTPException(status_code=404, detail="A reference file is missing from the server. Upload it again.")
        analysis = reel_media.analyze_reference(path)
        analysis["upload_id"] = upload["id"]
        analyses.append(analysis)
    measured = [item for item in analyses if item.get("ok")]
    if not measured:
        raise HTTPException(status_code=422, detail="None of the reference reels could be read as video. Check the files and try again.")
    content, notes = reel_style.draft_style_from_analyses(
        brand, analyses, client_name=payload.client_name, name=payload.name
    )
    name = payload.name.strip() or (f"{reel_style.BRANDS[brand]} draft")
    saved = store.save_style(user.id, brand=brand, name=name, content=content, source="draft")
    return {
        "style": {
            "id": saved["id"],
            "brand": saved["brand"],
            "brand_label": reel_style.BRANDS.get(saved["brand"], saved["brand"]),
            "name": saved["name"],
            "content": saved["content"],
            "is_default": bool(saved.get("is_default")),
            "source": saved.get("source", "draft"),
            "updated_at": saved["updated_at"],
        },
        "analyses": analyses,
        "notes": notes,
    }


# ----------------------------------------------------------------- uploads
def _upload_file(upload: dict[str, Any] | None) -> Path | None:
    if not upload:
        return None
    stored = str(upload.get("stored_name") or "")
    if not stored or Path(stored).name != stored:
        return None
    path = reel_tools.uploads_dir() / stored
    return path if path.is_file() else None


@router.post("/uploads", status_code=201)
async def upload_media(
    file: UploadFile = File(...),
    kind: str = Form("recording"),
    user: AuthUser = Depends(get_current_user),
    store: ReelStore = Depends(get_reel_store),
) -> dict[str, Any]:
    _require_owner(user)
    kind = (kind or "").strip().lower()
    if kind not in UPLOAD_KINDS:
        raise HTTPException(status_code=422, detail="Upload kind must be recording, voice or reference.")
    original = Path((file.filename or "upload").replace("\\", "/")).name[:200] or "upload"
    suffix = Path(original).suffix.lower()
    if suffix not in ALLOWED_UPLOAD_EXT:
        raise HTTPException(
            status_code=422,
            detail="Use a video or audio file (mp4, mov, webm, mp3, wav, m4a).",
        )
    reel_tools.ensure_dirs()
    stored_name = f"{uuid4().hex}{suffix}"
    dest = reel_tools.uploads_dir() / stored_name
    size = 0
    try:
        with dest.open("wb") as handle:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    raise HTTPException(status_code=413, detail="That file is larger than 500 MB. Trim it first.")
                handle.write(chunk)
    except HTTPException:
        dest.unlink(missing_ok=True)
        raise
    except OSError as exc:
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=500, detail="The upload could not be saved on this server.") from exc
    finally:
        await file.close()
    if size == 0:
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=422, detail="The uploaded file is empty.")
    duration: float | None = None
    note = ""
    if kind != "reference":
        probe = await run_in_threadpool(reel_media.probe_media, dest)
        if probe.get("ok"):
            duration = round(float(probe.get("duration") or 0.0), 2)
        else:
            note = probe.get("error") or "Duration could not be measured."
    saved = await run_in_threadpool(
        store.create_upload,
        user.id,
        kind=kind,
        filename=original,
        stored_name=stored_name,
        content_type=file.content_type or "",
        size_bytes=size,
        duration=duration,
    )
    return {
        "id": saved["id"],
        "kind": kind,
        "filename": original,
        "size_bytes": size,
        "duration": duration,
        "note": note,
    }


# -------------------------------------------------------------------- jobs
def _require_ready(state: dict[str, Any], *, mode: str, source_type: str) -> None:
    tools = state["tools"]
    if not (tools["ffmpeg"]["ok"] and tools["ffprobe"]["ok"]):
        reason = tools["ffmpeg"].get("reason") or tools["ffprobe"].get("reason") or "FFmpeg is not available."
        raise HTTPException(status_code=503, detail=f"{reason} This render cannot run on this server. Use the local runner.")
    if mode == "clips":
        if not tools["whisper"]["ok"]:
            raise HTTPException(
                status_code=503,
                detail=f"{tools['whisper'].get('reason')} Long recordings need Whisper to find and caption moments. Use the local runner.",
            )
        return
    if source_type == "voice":
        if not tools["whisper"]["ok"]:
            raise HTTPException(
                status_code=503,
                detail=f"{tools['whisper'].get('reason')} An uploaded voice needs Whisper for captions. Use an edge-tts voice or the local runner.",
            )
    else:
        if not tools["edge_tts"]["ok"]:
            raise HTTPException(
                status_code=503,
                detail=f"{tools['edge_tts'].get('reason')} Add your own voice instead or use the local runner.",
            )


@router.post("/jobs", status_code=201)
def create_job(
    payload: JobIn,
    user: AuthUser = Depends(get_current_user),
    store: ReelStore = Depends(get_reel_store),
) -> dict[str, Any]:
    _require_owner(user)
    state = reel_tools.tool_state()
    mode = (payload.mode or "reel").strip().lower()
    if mode not in ("reel", "clips"):
        raise HTTPException(status_code=422, detail="Mode must be a reel or a long recording.")
    if payload.series not in SERIES:
        raise HTTPException(status_code=422, detail="Series must be a client reel or a stream clip.")
    template_ids = {item["id"] for item in TEMPLATES}
    if payload.template not in template_ids:
        raise HTTPException(status_code=422, detail="Choose a template.")
    brand = payload.brand.strip().lower()
    client_id: str | None = payload.client_id
    if client_id:
        client = ClientAddonsStore(store.path).get_client(client_id, user.id)
        if client is None:
            raise HTTPException(status_code=404, detail="That client is not in your account.")
        if not brand:
            brand = "tzhhm"
    if not brand:
        brand = "hilal" if not client_id else "tzhhm"
    if brand not in reel_style.BRANDS:
        raise HTTPException(status_code=422, detail="Choose Hilal or TZHHM clients as the brand.")

    source_type = (payload.source_type or "topic").strip().lower()
    if source_type not in SOURCE_TYPES:
        raise HTTPException(status_code=422, detail="Source type must be topic, script, recording or voice.")
    if mode == "clips":
        source_type = "recording"
        if not payload.upload_id:
            raise HTTPException(status_code=422, detail="Upload a long recording first.")
        upload = store.get_upload(payload.upload_id, user.id)
        if upload is None or upload.get("kind") != "recording":
            raise HTTPException(status_code=404, detail="That recording was not found. Upload it again.")
        _require_ready(state, mode="clips", source_type=source_type)
        title = payload.title.strip() or Path(str(upload.get("filename") or "Recording")).stem[:140]
        kind = "clips"
    else:
        kind = "reel"
        if source_type == "voice":
            if not payload.voice_upload_id:
                raise HTTPException(status_code=422, detail="Upload your voice recording, or pick an edge-tts voice.")
            voice_upload = store.get_upload(payload.voice_upload_id, user.id)
            if voice_upload is None or voice_upload.get("kind") != "voice":
                raise HTTPException(status_code=404, detail="That voice recording was not found. Upload it again.")
            title = payload.title.strip() or Path(str(voice_upload.get("filename") or "Voice reel")).stem[:140]
        else:
            if source_type == "topic" and not payload.topic.strip():
                raise HTTPException(status_code=422, detail="Give a topic first.")
            if source_type == "script" and not payload.script.strip():
                raise HTTPException(status_code=422, detail="Write a script first.")
            title = payload.title.strip() or " ".join((payload.topic or payload.script).split())[:70]
        if source_type != "voice" and not payload.topic.strip() and not payload.script.strip():
            raise HTTPException(status_code=422, detail="Give a topic or a script first.")
        _require_ready(state, mode="reel", source_type=source_type)

    style_md = ""
    style_id = payload.style_id.strip()
    if style_id:
        saved_style = store.get_style(style_id, user.id)
        if saved_style is None:
            raise HTTPException(status_code=404, detail="That style.md was not found.")
        style_md = str(saved_style.get("content") or "")
    if not style_md:
        style_md = reel_style.default_style_md(brand)

    job = store.create_job(
        user.id,
        {
            "client_id": client_id,
            "brand": brand,
            "series": payload.series,
            "kind": kind,
            "title": title,
            "source_type": source_type,
            "topic": payload.topic.strip(),
            "script": payload.script.strip(),
            "upload_id": payload.upload_id.strip(),
            "voice_upload_id": payload.voice_upload_id.strip(),
            "voice_name": payload.voice_name,
            "style_id": style_id,
            "style_md": style_md,
            "template": payload.template,
            "reference_ids": payload.reference_ids,
            "phase": "candidates" if mode == "clips" else "preview",
        },
    )
    reel_jobs.start_job(job["id"], store)
    fresh = store.get_job(job["id"], user.id) or job
    return _job_view(fresh)


@router.get("/jobs/{job_id}")
def get_job(
    job_id: str,
    user: AuthUser = Depends(get_current_user),
    store: ReelStore = Depends(get_reel_store),
) -> dict[str, Any]:
    _require_owner(user)
    job = store.get_job(job_id, user.id)
    if job is None:
        raise HTTPException(status_code=404, detail="That reel job was not found.")
    return _job_view(job)


@router.post("/jobs/{job_id}/approve")
def approve_preview(
    job_id: str,
    user: AuthUser = Depends(get_current_user),
    store: ReelStore = Depends(get_reel_store),
) -> dict[str, Any]:
    _require_owner(user)
    job = store.get_job(job_id, user.id)
    if job is None:
        raise HTTPException(status_code=404, detail="That reel job was not found.")
    if job.get("status") != "preview_ready":
        raise HTTPException(
            status_code=409,
            detail="Only a preview that is ready can be approved. Wait for the preview to finish.",
        )
    state = reel_tools.tool_state()
    if job.get("kind") == "clip":
        _require_ready(state, mode="clips", source_type="recording")
    else:
        _require_ready(
            state,
            mode="reel",
            source_type="voice" if job.get("source_type") == "voice" else "script",
        )
    store.update_job(
        job_id,
        phase="final",
        status="queued",
        stage="queued",
        progress=0,
        error="",
    )
    reel_jobs.start_job(job_id, store)
    fresh = store.get_job(job_id, user.id) or job
    return _job_view(fresh)


@router.post("/jobs/{job_id}/clips/{clip_id}/preview", status_code=201)
def preview_clip(
    job_id: str,
    clip_id: str,
    user: AuthUser = Depends(get_current_user),
    store: ReelStore = Depends(get_reel_store),
) -> dict[str, Any]:
    _require_owner(user)
    parent = store.get_job(job_id, user.id)
    if parent is None:
        raise HTTPException(status_code=404, detail="That recording job was not found.")
    if parent.get("kind") != "clips":
        raise HTTPException(status_code=422, detail="This job is not a long-recording job.")
    if parent.get("status") != "candidates_ready":
        raise HTTPException(status_code=409, detail="Clip candidates are not ready yet.")
    candidate = next((item for item in parent.get("candidates") or [] if item.get("id") == clip_id), None)
    if candidate is None:
        raise HTTPException(status_code=404, detail="That clip candidate was not found.")
    state = reel_tools.tool_state()
    _require_ready(state, mode="clips", source_type="recording")
    script = str(candidate.get("text") or parent.get("script") or "").strip()
    child = store.create_job(
        user.id,
        {
            "client_id": parent.get("client_id"),
            "brand": parent.get("brand"),
            "series": parent.get("series"),
            "kind": "clip",
            "title": f"{parent.get('title') or 'Recording'} · {candidate.get('title') or clip_id}",
            "source_type": "recording",
            "script": script,
            "upload_id": parent.get("upload_id") or "",
            "voice_name": parent.get("voice_name"),
            "style_id": parent.get("style_id") or "",
            "style_md": _style_md_for(store, parent, user.id),
            "template": parent.get("template"),
            "parent_id": job_id,
            "clip_id": clip_id,
            "clip_start": candidate.get("start"),
            "clip_end": candidate.get("end"),
            "clip_label": candidate.get("title") or "",
            "phase": "preview",
        },
    )
    reel_jobs.start_job(child["id"], store)
    fresh = store.get_job(child["id"], user.id) or child
    return _job_view(fresh)


def _style_md_for(store: ReelStore, job: dict[str, Any], user_id: str) -> str:
    if job.get("style_id"):
        saved = store.get_style(str(job["style_id"]), user_id)
        if saved:
            return str(saved.get("content") or "")
    saved_md = str(job.get("style_md") or "").strip()
    return saved_md or reel_style.default_style_md(str(job.get("brand") or "hilal"))


@router.delete("/jobs/{job_id}")
def delete_job(
    job_id: str,
    user: AuthUser = Depends(get_current_user),
    store: ReelStore = Depends(get_reel_store),
) -> dict[str, Any]:
    _require_owner(user)
    job = store.get_job(job_id, user.id)
    if job is None:
        raise HTTPException(status_code=404, detail="That reel job was not found.")
    if job_id in reel_jobs.ACTIVE:
        raise HTTPException(status_code=409, detail="This render is still running. Wait for it to finish before deleting.")
    store.delete_job(job_id, user.id)
    folder = (reel_tools.outputs_dir() / job_id).resolve()
    if folder.parent == reel_tools.outputs_dir().resolve() and folder.is_dir():
        shutil.rmtree(folder, ignore_errors=True)
    return {"ok": True}


# ------------------------------------------------------------------- files
def _safe_file(base: Path, filename: str) -> Path:
    if not SAFE_NAME.match(filename or ""):
        raise HTTPException(status_code=404, detail="File not found.")
    path = (base / filename).resolve()
    if path.parent != base.resolve() or not path.is_file():
        raise HTTPException(status_code=404, detail="File not found.")
    return path


def _media_type(filename: str) -> str:
    suffix = Path(filename).suffix.lower()
    if suffix == ".srt":
        return "text/plain; charset=utf-8"
    if suffix == ".html":
        return "text/html; charset=utf-8"
    if suffix == ".json":
        return "application/json"
    if suffix == ".mp4":
        return "video/mp4"
    if suffix in (".jpg", ".jpeg"):
        return "image/jpeg"
    if suffix == ".png":
        return "image/png"
    return mimetypes.guess_type(filename)[0] or "application/octet-stream"


@router.get("/jobs/{job_id}/files/{filename}")
def job_file(
    job_id: str,
    filename: str,
    user: AuthUser = Depends(get_current_user),
    store: ReelStore = Depends(get_reel_store),
) -> FileResponse:
    _require_owner(user)
    if store.get_job(job_id, user.id) is None:
        raise HTTPException(status_code=404, detail="That reel job was not found.")
    path = _safe_file(reel_tools.outputs_dir() / job_id, filename)
    return FileResponse(path, media_type=_media_type(filename), headers={"Cache-Control": "no-store"})


@router.get("/library/files/{filename}")
def library_file(
    filename: str,
    user: AuthUser = Depends(get_current_user),
) -> FileResponse:
    _require_owner(user)
    reel_tools.ensure_dirs()
    path = _safe_file(reel_tools.library_dir(), filename)
    if path.suffix.lower() not in (".mp4", ".srt", ".jpg", ".jpeg", ".png", ".json"):
        raise HTTPException(status_code=404, detail="File not found.")
    return FileResponse(path, media_type=_media_type(filename), headers={"Cache-Control": "no-store"})


@router.get("/jobs/{job_id}/runner-spec")
def runner_spec(
    job_id: str,
    user: AuthUser = Depends(get_current_user),
    store: ReelStore = Depends(get_reel_store),
) -> dict[str, Any]:
    """Return a plain JSON spec for the local runner script."""
    _require_owner(user)
    job = store.get_job(job_id, user.id)
    if job is None:
        raise HTTPException(status_code=404, detail="That reel job was not found.")
    style_md = _style_md_for(store, job, user.id)
    upload = store.get_upload(str(job.get("upload_id") or job.get("voice_upload_id") or ""), user.id)
    return {
        "spec_version": 1,
        "job_id": job["id"],
        "title": job.get("title") or "",
        "kind": job.get("kind") or "reel",
        "source_type": job.get("source_type") or "topic",
        "series": job.get("series") or "client_reel",
        "brand": job.get("brand") or "hilal",
        "topic": job.get("topic") or "",
        "script": job.get("script") or "",
        "style_md": style_md,
        "template": job.get("template") or "clipper",
        "voice_name": job.get("voice_name") or "en-US-GuyNeural",
        "clip_start": job.get("clip_start"),
        "clip_end": job.get("clip_end"),
        "source_filename": upload.get("filename") if upload else "",
        "source_note": "For recording or uploaded voice jobs, pass --source /path/to/file when you run the local runner.",
        "created_at": job.get("created_at"),
    }


# --------------------------------------------------------------- overview
@router.get("")
def reels_overview(
    user: AuthUser = Depends(get_current_user),
    store: ReelStore = Depends(get_reel_store),
) -> dict[str, Any]:
    _require_owner(user)
    return _overview(store, user)
