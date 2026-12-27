"""Shared settings and health checks for self-hosted GPU tools.

OmniVoice, ComfyUI and the 3D asset page run on the owner's machine or a GPU
host. Nexus stores only the URL and an encrypted optional key, then checks the
URL for real. A saved URL is never treated as connected until it answers.
"""

from __future__ import annotations

import base64
import hashlib
import os
from contextlib import closing
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit

import httpx
from cryptography.fernet import Fernet, InvalidToken

from app.core.config import settings
from app.db import connect, initialize


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _raw(value: Any, limit: int = 400) -> str:
    return " ".join(str(value or "").split())[:limit]


def _secret() -> str:
    return str(
        getattr(settings, "secret_key", "")
        or os.getenv("NEXUS_SECRET_KEY", "")
        or "nexus-local-gpu-tools"
    )


def _fernet() -> Fernet:
    digest = hashlib.sha256(_secret().encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def _enc(value: str) -> str:
    return _fernet().encrypt((value or "").encode("utf-8")).decode("ascii") if value else ""


def _dec(value: str) -> str:
    if not value:
        return ""
    try:
        return _fernet().decrypt(value.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError):
        return ""


def _key(tool: str, user_id: str, field: str) -> str:
    return f"gpu_tool:{tool}:{field}:{user_id}"


def _read(path: Any, name: str) -> str:
    initialize(path)
    with closing(connect(path)) as connection:
        row = connection.execute(
            "SELECT value FROM app_settings WHERE name = ?", (name,)
        ).fetchone()
    return str(row["value"] or "") if row is not None else ""


def _write(path: Any, name: str, value: str) -> None:
    initialize(path)
    with closing(connect(path)) as connection:
        connection.execute(
            "INSERT INTO app_settings (name, value, updated_at)"
            " VALUES (?, ?, ?)"
            " ON CONFLICT(name) DO UPDATE SET value = excluded.value,"
            " updated_at = excluded.updated_at",
            (name, value, _now()),
        )
        connection.commit()


def clean_url(value: Any) -> str:
    """Accept only an http or https server URL."""
    url = _raw(value, 500).rstrip("/")
    if not url:
        return ""
    try:
        parsed = urlsplit(url)
    except ValueError as exc:
        raise ValueError("Enter a full http:// or https:// server URL.") from exc
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("Enter a full http:// or https:// server URL.")
    return url


def save_config(
    path: Any,
    user_id: str,
    tool: str,
    *,
    url: Any = "",
    api_key: Any = None,
) -> dict[str, Any]:
    """Save one tool's URL and optional key for this account."""
    cleaned = clean_url(url)
    _write(path, _key(tool, user_id, "url"), cleaned)
    if api_key is not None:
        key = str(api_key or "").strip()
        _write(path, _key(tool, user_id, "key"), _enc(key) if key else "")
    return load_config(path, user_id, tool)


def load_config(
    path: Any | None,
    user_id: str,
    tool: str,
    *,
    env_url: str = "",
    env_key: str = "",
) -> dict[str, Any]:
    """Read the saved URL/key for this account, or the server env fallback."""
    saved_url = ""
    saved_key = ""
    if path is not None and user_id:
        saved_url = clean_url(_read(path, _key(tool, user_id, "url"))) if _read(path, _key(tool, user_id, "url")) else ""
        saved_key = _dec(_read(path, _key(tool, user_id, "key")))
    url = saved_url or clean_url(os.getenv(env_url, "") if env_url else "")
    key = saved_key or (os.getenv(env_key, "").strip() if env_key else "")
    source = "saved" if saved_url else ("env" if url else "none")
    return {
        "url": url,
        "api_key": key,
        "key_set": bool(key),
        "source": source,
    }


def auth_headers(api_key: str) -> dict[str, str]:
    headers = {"Accept": "application/json, audio/*, image/*"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    return headers


def health_check(
    url: str,
    api_key: str = "",
    *,
    health_path: str = "/health",
    timeout: float = 3.0,
) -> dict[str, Any]:
    """Ask the server URL for a real answer. Never assumes it is connected."""
    cleaned = clean_url(url) if url else ""
    if not cleaned:
        return {
            "state": "not_set",
            "reachable": False,
            "http_status": None,
            "checked_url": "",
            "message": "No server URL is set. It needs your machine or a GPU host.",
        }
    target = cleaned + (health_path if health_path.startswith("/") else f"/{health_path}")
    try:
        response = httpx.get(
            target,
            headers=auth_headers(api_key),
            timeout=timeout,
            follow_redirects=True,
        )
    except httpx.TimeoutException:
        return {
            "state": "unreachable",
            "reachable": False,
            "http_status": None,
            "checked_url": target,
            "message": f"No answer from {cleaned} in {timeout:.0f} seconds. It needs your machine or a GPU host to be on and reachable.",
        }
    except httpx.HTTPError as exc:
        return {
            "state": "unreachable",
            "reachable": False,
            "http_status": None,
            "checked_url": target,
            "message": f"Could not reach {cleaned}: {exc.__class__.__name__}. It needs your machine or a GPU host to be on and reachable.",
        }
    if response.status_code < 400:
        return {
            "state": "connected",
            "reachable": True,
            "http_status": response.status_code,
            "checked_url": target,
            "message": f"Connected. {cleaned} answered the health check.",
        }
    reason = "rejected the key" if response.status_code in (401, 403) else f"answered with status {response.status_code}"
    return {
        "state": "unreachable",
        "reachable": False,
        "http_status": response.status_code,
        "checked_url": target,
        "message": f"{cleaned} {reason}. It needs your machine or a GPU host to be on and reachable.",
    }
