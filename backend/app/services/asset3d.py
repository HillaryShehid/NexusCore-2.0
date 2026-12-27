"""3D asset generation: text prompt to a real GLB or GLTF file.

Free text-to-3D models (Hunyuan3D, TRELLIS and similar) need a GPU, so Nexus
cannot host them. This module reuses the self-hosted server-URL pattern from
ComfyUI: it saves the owner's server URL, checks it for real and sends the
prompt to ``/generate``. When no server is set or it is unreachable, the page
says plainly that it needs the owner's GPU host and does not fake an asset.
"""

from __future__ import annotations

import base64
import binascii
import json
import uuid
from contextlib import closing
from datetime import datetime, timezone
from typing import Any

import httpx

from app.db import connect, initialize
from app.services import selfhosted

TOOL = "asset3d"
ENV_URL = "ASSET3D_URL"
ENV_KEY = "ASSET3D_API_KEY"
GPU_NOTE = "3D asset generation needs your machine or a GPU host. Nexus cannot host the 3D model."
MAX_PROMPT = 1200


class Asset3DError(RuntimeError):
    """No 3D asset could be made. The message is safe to show."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _raw(value: Any, limit: int = 400) -> str:
    return " ".join(str(value or "").split())[:limit]


def ensure_tables(path: Any) -> None:
    initialize(path)
    with closing(connect(path)) as connection:
        connection.execute(
            "CREATE TABLE IF NOT EXISTS generated_assets ("
            " id TEXT PRIMARY KEY, user_id TEXT NOT NULL, title TEXT NOT NULL,"
            " prompt TEXT NOT NULL, format TEXT NOT NULL, provider TEXT NOT NULL,"
            " mime_type TEXT NOT NULL, bytes INTEGER NOT NULL, content BLOB NOT NULL,"
            " created_at TEXT NOT NULL)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_generated_assets_user"
            " ON generated_assets (user_id, created_at DESC)"
        )
        connection.commit()


def config(path: Any, user_id: str) -> dict[str, Any]:
    return selfhosted.load_config(path, user_id, TOOL, env_url=ENV_URL, env_key=ENV_KEY)


def save(path: Any, user_id: str, *, url: Any = "", api_key: Any = None) -> dict[str, Any]:
    selfhosted.save_config(path, user_id, TOOL, url=url, api_key=api_key)
    return status(path, user_id)


def status(path: Any, user_id: str, *, check: bool = True) -> dict[str, Any]:
    cfg = config(path, user_id)
    url = cfg["url"]
    if not url:
        health = {
            "state": "not_set",
            "reachable": False,
            "http_status": None,
            "checked_url": "",
            "message": (
                "No 3D server URL is set. It needs your machine or a GPU host. "
                "Nexus will not pretend a model exists."
            ),
        }
    elif check:
        health = selfhosted.health_check(url, cfg["api_key"], health_path="/health")
    else:
        health = {
            "state": "unchecked",
            "reachable": False,
            "http_status": None,
            "checked_url": "",
            "message": "Not checked yet. Press Check connection.",
        }
    return {
        "tool": TOOL,
        "label": "3D asset generator",
        "url": url,
        "key_set": cfg["key_set"],
        "source": cfg["source"],
        "state": health["state"],
        "connected": health["state"] == "connected",
        "reachable": bool(health["reachable"]),
        "http_status": health["http_status"],
        "checked_url": health.get("checked_url") or "",
        "message": health["message"],
        "gpu_note": GPU_NOTE,
        "formats": ["glb", "gltf"],
        "pipeline": (
            "Free open-source text-to-3D server on your GPU host (for example Hunyuan3D or "
            "TRELLIS wrapped behind /generate). No free cloud text-to-3D pipeline can run on Nexus."
        ),
    }


def _generate_url(base: str) -> str:
    cleaned = base.rstrip("/")
    if cleaned.endswith("/generate"):
        return cleaned
    return f"{cleaned}/generate"


def _decode_asset(response: httpx.Response, fmt: str) -> tuple[bytes, str]:
    """Read a GLB/GLTF from raw bytes or a small JSON envelope."""
    content_type = (response.headers.get("content-type") or "").split(";")[0].strip().lower()
    raw = response.content or b""
    if fmt == "glb" and raw[:4] == b"glTF":
        return raw, "model/gltf-binary"
    if fmt == "gltf" and raw.lstrip().startswith(b"{"):
        try:
            json.loads(raw.decode("utf-8"))
            return raw, "model/gltf+json"
        except (UnicodeDecodeError, ValueError):
            pass
    try:
        data = response.json()
    except ValueError:
        data = None
    if isinstance(data, dict):
        for key in ("glb_base64", "gltf_base64", "asset_base64", "content_base64", "base64"):
            encoded = data.get(key)
            if isinstance(encoded, str) and encoded.strip():
                try:
                    decoded = base64.b64decode(encoded.split(",", 1)[-1], validate=True)
                except (binascii.Error, ValueError) as exc:
                    raise Asset3DError("The 3D server returned unreadable base64 data.") from exc
                if fmt == "glb" and decoded[:4] != b"glTF":
                    raise Asset3DError("The 3D server did not return a valid GLB file.")
                if fmt == "gltf":
                    try:
                        json.loads(decoded.decode("utf-8"))
                    except (UnicodeDecodeError, ValueError) as exc:
                        raise Asset3DError("The 3D server did not return valid GLTF JSON.") from exc
                return decoded, ("model/gltf-binary" if fmt == "glb" else "model/gltf+json")
    if content_type in {"model/gltf-binary", "application/octet-stream"} and raw:
        if fmt == "glb" and raw[:4] != b"glTF":
            raise Asset3DError("The 3D server did not return a valid GLB file.")
        return raw, "model/gltf-binary"
    raise Asset3DError(
        "The 3D server answered, but it did not return a GLB or GLTF file. "
        "Use a server whose /generate returns glb_base64, gltf_base64 or the file itself."
    )


def generate_asset(
    path: Any | None,
    user_id: str,
    prompt: str,
    *,
    fmt: str = "glb",
) -> dict[str, Any]:
    """Ask the owner's 3D server for one GLB/GLTF asset, or say it needs a GPU host."""
    clean = _raw(prompt, MAX_PROMPT)
    if not clean:
        raise Asset3DError("Describe the 3D asset first.")
    wanted = "gltf" if str(fmt or "").strip().lower() == "gltf" else "glb"
    cfg = (
        config(path, user_id)
        if path is not None
        else {"url": selfhosted.clean_url(__import__("os").getenv(ENV_URL, "")), "api_key": ""}
    )
    url = cfg.get("url") or ""
    if not url:
        return {
            "ok": False,
            "state": "needs_gpu_host",
            "message": (
                "3D asset generation needs your machine or a GPU host. No 3D server URL is set, "
                "so nothing was generated. Add your free text-to-3D server URL on this page."
            ),
            "asset": None,
        }
    headers = selfhosted.auth_headers(cfg.get("api_key") or "")
    headers["Content-Type"] = "application/json"
    try:
        response = httpx.post(
            _generate_url(url),
            json={"prompt": clean, "format": wanted},
            headers=headers,
            timeout=180.0,
        )
    except httpx.TimeoutException:
        return {
            "ok": False,
            "state": "needs_gpu_host",
            "message": (
                f"The 3D server at {url} did not answer in time. It needs your machine or a GPU "
                "host to be on and reachable, so nothing was generated."
            ),
            "asset": None,
        }
    except httpx.HTTPError as exc:
        return {
            "ok": False,
            "state": "needs_gpu_host",
            "message": (
                f"Could not reach the 3D server at {url} ({exc.__class__.__name__}). It needs your "
                "machine or a GPU host to be on and reachable, so nothing was generated."
            ),
            "asset": None,
        }
    if response.status_code >= 400:
        return {
            "ok": False,
            "state": "unreachable",
            "message": (
                f"The 3D server answered with status {response.status_code}, so nothing was "
                "generated. Check the server log on your GPU host."
            ),
            "asset": None,
        }
    content, mime = _decode_asset(response, wanted)
    if not content:
        raise Asset3DError("The 3D server returned an empty file.")
    ensure_tables(path)
    asset_id = "asset_" + uuid.uuid4().hex[:12]
    title = _raw(clean, 80)
    now = _now()
    with closing(connect(path)) as connection:
        connection.execute(
            "INSERT INTO generated_assets"
            " (id, user_id, title, prompt, format, provider, mime_type, bytes, content, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (asset_id, user_id, title, clean, wanted, "asset3d_server", mime, len(content), content, now),
        )
        connection.commit()
    return {
        "ok": True,
        "state": "generated",
        "producer": "asset3d",
        "message": f"Generated a real {wanted.upper()} file with your 3D server.",
        "asset": {
            "id": asset_id,
            "title": title,
            "prompt": clean,
            "format": wanted,
            "mime_type": mime,
            "bytes": len(content),
            "producer": "asset3d_server",
            "created_at": now,
            "download_url": f"/api/tools/asset3d/assets/{asset_id}",
        },
    }


def _asset_row(row: Any, *, include_content: bool = False) -> dict[str, Any]:
    data = {
        "id": str(row["id"]),
        "title": str(row["title"]),
        "prompt": str(row["prompt"]),
        "format": str(row["format"]),
        "mime_type": str(row["mime_type"]),
        "bytes": int(row["bytes"] or 0),
        "producer": str(row["provider"]),
        "created_at": str(row["created_at"]),
        "download_url": f"/api/tools/asset3d/assets/{row['id']}",
    }
    if include_content:
        data["content"] = bytes(row["content"] or b"")
    return data


def list_assets(path: Any, user_id: str, limit: int = 30) -> list[dict[str, Any]]:
    ensure_tables(path)
    capped = max(1, min(int(limit), 100))
    with closing(connect(path)) as connection:
        rows = connection.execute(
            "SELECT * FROM generated_assets WHERE user_id = ?"
            " ORDER BY created_at DESC LIMIT ?",
            (user_id, capped),
        ).fetchall()
    return [_asset_row(row) for row in rows]


def get_asset(path: Any, user_id: str, asset_id: str) -> dict[str, Any] | None:
    ensure_tables(path)
    with closing(connect(path)) as connection:
        row = connection.execute(
            "SELECT * FROM generated_assets WHERE id = ? AND user_id = ?",
            (asset_id, user_id),
        ).fetchone()
    return _asset_row(row, include_content=True) if row is not None else None
