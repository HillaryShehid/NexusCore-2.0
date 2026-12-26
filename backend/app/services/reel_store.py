"""Storage for reel styles, uploads and background render jobs.

Follows the add-on store pattern: every row is scoped to one owner account,
and every write goes through the shared database connection helper. The API
never returns a finished render unless a real file exists on disk or in the
local-runner library folder.
"""

from __future__ import annotations

import json
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.db import LOCAL_USER_ID, connect, initialize
from app.services import reel_style

SERIES = ("client_reel", "stream_clip")
KINDS = ("reel", "clips", "clip")
SOURCE_TYPES = ("topic", "script", "recording", "voice")
TEMPLATES = (
    {"id": "clipper", "name": "Clipper", "detail": "Default. Avatar at the bottom, big word-by-word captions, yellow active word, top chip label, mock dashboard proof card and timer."},
    {"id": "clean", "name": "Clean", "detail": "Same layout with a calmer zoom and a smaller chip."},
)
JOB_STATUSES = (
    "queued",
    "rendering",
    "candidates_ready",
    "preview_ready",
    "approved",
    "done",
    "failed",
)
STAGE_LABELS = {
    "queued": "Queued",
    "voice": "Making voice",
    "captions": "Writing captions",
    "animation": "Drawing the film",
    "mux": "Encoding and loudness",
    "preview": "Rendering preview",
    "candidates": "Finding moments",
    "done": "Finished",
    "failed": "Failed",
}
STATUS_LABELS = {
    "queued": "Queued",
    "rendering": "Rendering",
    "candidates_ready": "Clip candidates ready",
    "preview_ready": "Preview ready for approval",
    "approved": "Approved, starting final render",
    "done": "Done",
    "failed": "Failed",
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _json_load(value: Any, fallback: Any) -> Any:
    try:
        parsed = json.loads(str(value or ""))
    except (TypeError, ValueError):
        return fallback
    return parsed if isinstance(parsed, type(fallback)) else fallback


def _job(row: Any) -> dict[str, Any]:
    data = dict(row)
    data["reference_ids"] = _json_load(data.pop("reference_ids_json", "[]"), [])
    data["result"] = _json_load(data.pop("result_json", "{}"), {})
    data["candidates"] = _json_load(data.pop("candidates_json", "[]"), [])
    data["status_label"] = STATUS_LABELS.get(data.get("status", ""), data.get("status", ""))
    data["stage_label"] = STAGE_LABELS.get(data.get("stage", ""), data.get("stage", ""))
    return data


def _style(row: Any) -> dict[str, Any]:
    return dict(row)


class ReelStore:
    """SQLite or Turso storage for the reel editor."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        initialize(self.path)

    # --------------------------------------------------------------- styles
    def ensure_default_styles(self, user_id: str = LOCAL_USER_ID) -> None:
        existing = {
            item["brand"] for item in self.list_styles(user_id) if item.get("is_default")
        }
        for brand in ("hilal", "tzhhm"):
            if brand in existing:
                continue
            timestamp = _now()
            with closing(connect(self.path)) as connection:
                connection.execute(
                    "INSERT INTO reel_styles (id, user_id, brand, name, content, source,"
                    " created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        f"default-{brand}",
                        user_id,
                        brand,
                        "Hilal reels" if brand == "hilal" else "TZHHM clients",
                        reel_style.default_style_md(brand),
                        "default",
                        timestamp,
                        timestamp,
                    ),
                )
                connection.commit()

    def list_styles(self, user_id: str = LOCAL_USER_ID) -> list[dict[str, Any]]:
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT * FROM reel_styles WHERE user_id = ?"
                " ORDER BY CASE WHEN source = 'default' THEN 0 ELSE 1 END, updated_at DESC",
                (user_id,),
            ).fetchall()
        styles = []
        for row in rows:
            data = _style(row)
            data["is_default"] = data.get("source") == "default"
            styles.append(data)
        return styles

    def get_style(self, style_id: str, user_id: str = LOCAL_USER_ID) -> dict[str, Any] | None:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT * FROM reel_styles WHERE id = ? AND user_id = ?",
                (style_id, user_id),
            ).fetchone()
        if row is None:
            return None
        data = _style(row)
        data["is_default"] = data.get("source") == "default"
        return data

    def save_style(
        self,
        user_id: str,
        *,
        brand: str,
        name: str,
        content: str,
        source: str = "manual",
        style_id: str = "",
    ) -> dict[str, Any]:
        brand_key = brand.strip().lower()
        if brand_key not in reel_style.BRANDS:
            raise ValueError("Choose Hilal or TZHHM clients as the brand.")
        content = (content or "").strip()
        if not content:
            raise ValueError("Write the style.md content first.")
        if len(content) > 20000:
            raise ValueError("style.md is too long (20,000 characters max).")
        timestamp = _now()
        with closing(connect(self.path)) as connection:
            if style_id:
                current = connection.execute(
                    "SELECT * FROM reel_styles WHERE id = ? AND user_id = ?",
                    (style_id, user_id),
                ).fetchone()
                if current is None:
                    raise LookupError("That style was not found.")
                if current["source"] == "default":
                    new_id = uuid4().hex
                    connection.execute(
                        "INSERT INTO reel_styles (id, user_id, brand, name, content,"
                        " source, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        (new_id, user_id, brand_key, name.strip()[:120] or str(current["name"]), content, "edited", timestamp, timestamp),
                    )
                    style_id = new_id
                else:
                    connection.execute(
                        "UPDATE reel_styles SET brand = ?, name = ?, content = ?,"
                        " source = ?, updated_at = ? WHERE id = ? AND user_id = ?",
                        (brand_key, name.strip()[:120] or str(current["name"]), content, "edited", timestamp, style_id, user_id),
                    )
            else:
                style_id = uuid4().hex
                connection.execute(
                    "INSERT INTO reel_styles (id, user_id, brand, name, content, source,"
                    " created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (style_id, user_id, brand_key, name.strip()[:120] or reel_style.BRANDS[brand_key], content, source if source in ("manual", "draft", "edited") else "manual", timestamp, timestamp),
                )
            connection.commit()
        saved = self.get_style(style_id, user_id)
        if saved is None:
            raise LookupError("That style was not found.")
        return saved

    # -------------------------------------------------------------- uploads
    def create_upload(
        self,
        user_id: str,
        *,
        kind: str,
        filename: str,
        stored_name: str,
        content_type: str,
        size_bytes: int,
        duration: float | None = None,
    ) -> dict[str, Any]:
        upload_id = uuid4().hex
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO reel_uploads (id, user_id, kind, filename, stored_name,"
                " content_type, size_bytes, duration, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    upload_id,
                    user_id,
                    kind,
                    filename[:200],
                    stored_name,
                    content_type[:80],
                    int(size_bytes),
                    duration,
                    _now(),
                ),
            )
            connection.commit()
            row = connection.execute("SELECT * FROM reel_uploads WHERE id = ?", (upload_id,)).fetchone()
        return dict(row) if row is not None else {}

    def get_upload(self, upload_id: str, user_id: str = LOCAL_USER_ID) -> dict[str, Any] | None:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT * FROM reel_uploads WHERE id = ? AND user_id = ?",
                (upload_id, user_id),
            ).fetchone()
        return dict(row) if row is not None else None

    # ----------------------------------------------------------------- jobs
    def create_job(self, user_id: str, fields: dict[str, Any]) -> dict[str, Any]:
        job_id = uuid4().hex
        timestamp = _now()
        references = fields.get("reference_ids") or []
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO reel_jobs (id, user_id, client_id, brand, series, kind,"
                " title, source_type, topic, script, upload_id, voice_upload_id,"
                " voice_name, style_id, style_md, template, reference_ids_json,"
                " parent_id, clip_id, clip_start, clip_end, clip_label, phase,"
                " status, stage, progress, error, result_json, candidates_json,"
                " created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,"
                " ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    job_id,
                    user_id,
                    str(fields.get("client_id") or "") or None,
                    str(fields.get("brand") or "hilal"),
                    str(fields.get("series") or "client_reel"),
                    str(fields.get("kind") or "reel"),
                    str(fields.get("title") or "")[:160],
                    str(fields.get("source_type") or "topic"),
                    str(fields.get("topic") or "")[:4000],
                    str(fields.get("script") or "")[:12000],
                    str(fields.get("upload_id") or ""),
                    str(fields.get("voice_upload_id") or ""),
                    str(fields.get("voice_name") or "en-US-GuyNeural")[:80],
                    str(fields.get("style_id") or ""),
                    str(fields.get("style_md") or "")[:20000],
                    str(fields.get("template") or "clipper"),
                    json.dumps([str(item) for item in references][:8]),
                    str(fields.get("parent_id") or ""),
                    str(fields.get("clip_id") or ""),
                    fields.get("clip_start"),
                    fields.get("clip_end"),
                    str(fields.get("clip_label") or "")[:160],
                    str(fields.get("phase") or "preview"),
                    "queued",
                    "queued",
                    0,
                    "",
                    "{}",
                    "[]",
                    timestamp,
                    timestamp,
                ),
            )
            connection.commit()
            row = connection.execute("SELECT * FROM reel_jobs WHERE id = ?", (job_id,)).fetchone()
        return _job(row) if row is not None else {}

    def get_job(self, job_id: str, user_id: str = LOCAL_USER_ID) -> dict[str, Any] | None:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT * FROM reel_jobs WHERE id = ? AND user_id = ?",
                (job_id, user_id),
            ).fetchone()
        return _job(row) if row is not None else None

    def list_jobs(
        self,
        user_id: str = LOCAL_USER_ID,
        *,
        limit: int = 60,
        client_id: str | None = None,
    ) -> list[dict[str, Any]]:
        query = "SELECT * FROM reel_jobs WHERE user_id = ?"
        params: list[Any] = [user_id]
        if client_id:
            query += " AND client_id = ?"
            params.append(client_id)
        query += " ORDER BY created_at DESC, rowid DESC LIMIT ?"
        params.append(max(1, min(200, int(limit))))
        with closing(connect(self.path)) as connection:
            rows = connection.execute(query, tuple(params)).fetchall()
        return [_job(row) for row in rows]

    def update_job(self, job_id: str, **fields: Any) -> dict[str, Any] | None:
        allowed = {
            "status", "stage", "progress", "error", "result", "candidates",
            "title", "phase", "clip_label", "script", "style_md", "voice_name",
            "template", "updated_at",
        }
        assignments: list[str] = []
        params: list[Any] = []
        for key, value in fields.items():
            if key not in allowed:
                continue
            if key in ("result", "candidates"):
                assignments.append(f"{key}_json = ?")
                params.append(json.dumps(value))
            else:
                assignments.append(f"{key} = ?")
                params.append(value)
        if not assignments:
            return self.get_job(job_id)
        assignments.append("updated_at = ?")
        params.append(fields.get("updated_at") or _now())
        params.append(job_id)
        with closing(connect(self.path)) as connection:
            connection.execute(
                f"UPDATE reel_jobs SET {', '.join(assignments)} WHERE id = ?",
                tuple(params),
            )
            connection.commit()
            row = connection.execute("SELECT * FROM reel_jobs WHERE id = ?", (job_id,)).fetchone()
        return _job(row) if row is not None else None

    def delete_job(self, job_id: str, user_id: str = LOCAL_USER_ID) -> bool:
        with closing(connect(self.path)) as connection:
            cursor = connection.execute(
                "DELETE FROM reel_jobs WHERE id = ? AND user_id = ?", (job_id, user_id)
            )
            connection.commit()
        return cursor.rowcount > 0
