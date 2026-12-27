"""Spotify connection and playback for the Now Playing card and chat tool."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
import urllib.parse
from contextlib import closing
from datetime import datetime, timezone
from typing import Any

import httpx
from cryptography.fernet import Fernet, InvalidToken

from app.core.config import settings
from app.db import connect
from app.services.account_dials import ensure_tables

SPOTIFY_AUTH = "https://accounts.spotify.com"
SPOTIFY_API = "https://api.spotify.com/v1"
SCOPES = "user-read-playback-state user-modify-playback-state user-read-currently-playing"
DEFAULT_BACKEND = "https://nexus-backend-production-893e2b23.up.railway.app"
DEFAULT_WEB = "https://nexuscore-2-0.hilalinventions.workers.dev"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _raw(value: Any, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def _secret() -> str:
    return str(getattr(settings, "secret_key", "") or os.getenv("NEXUS_SECRET_KEY", "") or "nexus-local-music")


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


def client_credentials() -> tuple[str, str]:
    return os.getenv("SPOTIFY_CLIENT_ID", "").strip(), os.getenv("SPOTIFY_CLIENT_SECRET", "").strip()


def redirect_uri() -> str:
    return os.getenv("SPOTIFY_REDIRECT_URI", "").strip() or f"{DEFAULT_BACKEND}/api/music/callback"


def web_url() -> str:
    return (os.getenv("NEXUS_WEB_URL", "").strip() or DEFAULT_WEB).rstrip("/")


def configured() -> bool:
    cid, secret = client_credentials()
    return bool(cid and secret)


def sign_state(user_id: str) -> str:
    nonce = base64.urlsafe_b64encode(os.urandom(9)).decode("ascii").rstrip("=")
    exp = int(time.time()) + 900
    payload = f"{user_id}|{exp}|{nonce}"
    sig = hmac.new(_secret().encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()[:32]
    return base64.urlsafe_b64encode(f"{payload}|{sig}".encode("utf-8")).decode("ascii").rstrip("=")


def verify_state(state: str) -> str | None:
    try:
        padded = state + "=" * (-len(state) % 4)
        raw = base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8")
        user_id, exp, nonce, sig = raw.rsplit("|", 3)
        payload = f"{user_id}|{exp}|{nonce}"
        expected = hmac.new(_secret().encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()[:32]
        if not hmac.compare_digest(sig, expected) or int(exp) < int(time.time()):
            return None
        return user_id
    except Exception:  # noqa: BLE001 - bad state is simply rejected
        return None


def login_url(user_id: str) -> str:
    cid, _ = client_credentials()
    params = {
        "client_id": cid,
        "response_type": "code",
        "redirect_uri": redirect_uri(),
        "scope": SCOPES,
        "state": sign_state(user_id),
        "show_dialog": "true",
    }
    return f"{SPOTIFY_AUTH}/authorize?{urllib.parse.urlencode(params)}"


def _store_tokens(path: Any, user_id: str, access: str, refresh: str, expires_at: int, scope: str, name: str) -> None:
    ensure_tables(path)
    with closing(connect(path)) as connection:
        connection.execute(
            "INSERT INTO music_connections (user_id, provider, access_token, refresh_token, expires_at, scope, display_name, updated_at)"
            " VALUES (?, 'spotify', ?, ?, ?, ?, ?, ?)"
            " ON CONFLICT(user_id) DO UPDATE SET access_token = excluded.access_token,"
            " refresh_token = excluded.refresh_token, expires_at = excluded.expires_at,"
            " scope = excluded.scope, display_name = excluded.display_name, updated_at = excluded.updated_at",
            (user_id, _enc(access), _enc(refresh), int(expires_at), scope[:500], name[:120], _now()),
        )
        connection.commit()


def complete_login(path: Any, code: str, state: str) -> tuple[bool, str]:
    user_id = verify_state(state)
    if not user_id:
        return False, "Spotify login link expired or was not signed by Nexus."
    cid, secret = client_credentials()
    if not cid or not secret:
        return False, "Spotify is not configured on this server."
    try:
        with httpx.Client(timeout=15) as client:
            token = client.post(
                f"{SPOTIFY_AUTH}/api/token",
                data={"grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri()},
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                auth=(cid, secret),
            )
            if token.status_code >= 400:
                return False, f"Spotify refused the login: HTTP {token.status_code}."
            data = token.json()
            profile = client.get(f"{SPOTIFY_API}/me", headers={"Authorization": f"Bearer {data.get('access_token')}"})
            name = _raw(profile.json().get("display_name") or "Spotify account", 120) if profile.status_code < 400 else "Spotify account"
    except Exception as exc:  # noqa: BLE001
        return False, f"Could not reach Spotify: {_raw(exc, 160)}"
    existing = token_row(path, user_id) or {}
    refresh = str(data.get("refresh_token") or _dec(str(existing.get("refresh_token") or "")))
    _store_tokens(
        path, user_id, str(data.get("access_token") or ""), refresh,
        int(time.time()) + int(data.get("expires_in") or 3600), str(data.get("scope") or SCOPES), name,
    )
    return True, user_id


def token_row(path: Any, user_id: str) -> dict[str, Any] | None:
    ensure_tables(path)
    with closing(connect(path)) as connection:
        row = connection.execute("SELECT * FROM music_connections WHERE user_id = ?", (user_id,)).fetchone()
    return dict(row) if row is not None else None


def disconnect(path: Any, user_id: str) -> None:
    ensure_tables(path)
    with closing(connect(path)) as connection:
        connection.execute("DELETE FROM music_connections WHERE user_id = ?", (user_id,))
        connection.commit()


def access_token(path: Any, user_id: str) -> tuple[str | None, str]:
    row = token_row(path, user_id)
    if row is None:
        return None, "Spotify is not connected yet."
    token = _dec(str(row.get("access_token") or ""))
    expires = int(row.get("expires_at") or 0)
    if token and expires > int(time.time()) + 60:
        return token, ""
    refresh = _dec(str(row.get("refresh_token") or ""))
    cid, secret = client_credentials()
    if not refresh or not cid or not secret:
        return None, "Spotify login expired. Connect Spotify again."
    try:
        with httpx.Client(timeout=15) as client:
            response = client.post(
                f"{SPOTIFY_AUTH}/api/token",
                data={"grant_type": "refresh_token", "refresh_token": refresh},
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                auth=(cid, secret),
            )
            if response.status_code >= 400:
                return None, f"Spotify login expired: HTTP {response.status_code}. Connect Spotify again."
            data = response.json()
    except Exception as exc:  # noqa: BLE001
        return None, f"Could not reach Spotify: {_raw(exc, 160)}"
    new_refresh = str(data.get("refresh_token") or refresh)
    _store_tokens(
        path, user_id, str(data.get("access_token") or ""), new_refresh,
        int(time.time()) + int(data.get("expires_in") or 3600),
        str(row.get("scope") or SCOPES), str(row.get("display_name") or "Spotify account"),
    )
    return str(data.get("access_token") or ""), ""


def _track_view(item: dict[str, Any] | None, progress_ms: int = 0, is_playing: bool = False) -> dict[str, Any] | None:
    if not isinstance(item, dict):
        return None
    album = item.get("album") if isinstance(item.get("album"), dict) else {}
    images = album.get("images") if isinstance(album.get("images"), list) else []
    art = str(images[0].get("url") or "") if images and isinstance(images[0], dict) else ""
    artists = ", ".join(str(a.get("name") or "") for a in (item.get("artists") or []) if isinstance(a, dict))
    return {
        "title": _raw(item.get("name"), 160),
        "artist": _raw(artists, 160),
        "album_art": art,
        "progress_ms": int(progress_ms or 0),
        "duration_ms": int(item.get("duration_ms") or 0),
        "is_playing": bool(is_playing),
        "uri": str(item.get("uri") or ""),
    }


def _playback_from(data: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(data, dict) or not data.get("item"):
        return None
    view = _track_view(data.get("item"), int(data.get("progress_ms") or 0), bool(data.get("is_playing")))
    device = data.get("device") if isinstance(data.get("device"), dict) else {}
    if view is not None:
        view["device"] = _raw(device.get("name"), 80)
        view["volume_percent"] = device.get("volume_percent")
    return view


def playback(path: Any, user_id: str) -> dict[str, Any]:
    row = token_row(path, user_id)
    view: dict[str, Any] | None = None
    error = ""
    if row is not None:
        token, token_error = access_token(path, user_id)
        if token:
            try:
                with httpx.Client(timeout=10) as client:
                    response = client.get(
                        f"{SPOTIFY_API}/me/player/currently-playing",
                        headers={"Authorization": f"Bearer {token}"},
                    )
                    if response.status_code == 200 and response.text.strip():
                        view = _playback_from(response.json())
                    elif response.status_code == 401:
                        error = "Spotify login expired. Connect Spotify again."
                    elif response.status_code >= 500:
                        error = f"Spotify is not answering right now (HTTP {response.status_code})."
            except Exception as exc:  # noqa: BLE001
                error = f"Could not reach Spotify: {_raw(exc, 160)}"
        else:
            error = token_error
    return {
        "configured": configured(),
        "connected": row is not None,
        "display_name": str((row or {}).get("display_name") or ""),
        "redirect_uri": redirect_uri(),
        "track": view,
        "error": error,
    }


def control(path: Any, user_id: str, action: str, *, query: str = "", volume: int | None = None, uri: str = "") -> dict[str, Any]:
    token, error = access_token(path, user_id)
    if not token:
        return {"ok": False, "status": "not_connected", "error": error}
    act = str(action or "").strip().lower()
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    describe = f"Spotify '{act}'"
    try:
        with httpx.Client(timeout=15) as client:
            if act in {"play_track", "play_playlist", "start"}:
                target_uri = uri.strip()
                if not target_uri:
                    text = query.strip()
                    if not text:
                        return {"ok": False, "status": "error", "error": "Give me a song or playlist name."}
                    kind = "playlist" if act == "play_playlist" or "playlist" in text.lower() else "track"
                    search_q = text.lower().replace("playlist", "").strip() or text
                    found = client.get(
                        f"{SPOTIFY_API}/search",
                        params={"q": search_q, "type": kind, "limit": 1},
                        headers={"Authorization": f"Bearer {token}"},
                    )
                    if found.status_code >= 400:
                        return {"ok": False, "status": "error", "error": _spotify_error(found)}
                    results = found.json().get(f"{kind}s", {}).get("items") or []
                    if not results:
                        return {"ok": False, "status": "not_found", "error": f"No Spotify {kind} found for '{query}'."}
                    target_uri = str(results[0].get("uri") or "")
                    describe = f"Play {kind} '{_raw(results[0].get('name'), 80)}'"
                body = {"context_uri": target_uri} if target_uri.startswith("spotify:playlist") or target_uri.startswith("spotify:album") else {"uris": [target_uri]}
                response = client.put(f"{SPOTIFY_API}/me/player/play", headers=headers, json=body)
            elif act in {"play", "resume"}:
                response = client.put(f"{SPOTIFY_API}/me/player/play", headers=headers)
            elif act == "pause":
                response = client.put(f"{SPOTIFY_API}/me/player/pause", headers=headers)
            elif act == "next":
                response = client.post(f"{SPOTIFY_API}/me/player/next", headers=headers)
            elif act in {"previous", "prev"}:
                response = client.post(f"{SPOTIFY_API}/me/player/previous", headers=headers)
            elif act == "volume":
                if volume is None:
                    return {"ok": False, "status": "error", "error": "Volume must be 0 to 100."}
                level = max(0, min(100, int(volume)))
                response = client.put(f"{SPOTIFY_API}/me/player/volume", params={"volume_percent": level}, headers=headers)
                describe = f"Spotify volume {level}%"
            else:
                return {"ok": False, "status": "error", "error": f"Unknown music action '{action}'."}
            if response.status_code >= 400:
                return {"ok": False, "status": "error", "error": _spotify_error(response)}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "status": "error", "error": f"Could not reach Spotify: {_raw(exc, 160)}"}
    return {"ok": True, "status": "done", "message": f"{describe} done.", "playback": playback(path, user_id)}


def _spotify_error(response: httpx.Response) -> str:
    message = ""
    try:
        data = response.json()
        if isinstance(data, dict):
            err = data.get("error")
            if isinstance(err, dict):
                message = str(err.get("message") or "")
            elif err:
                message = str(err)
    except ValueError:
        pass
    if response.status_code == 403:
        return "Spotify refused: this needs Spotify Premium and an active device."
    if response.status_code == 404:
        return "Spotify found no active device. Open Spotify on a phone or computer first."
    if response.status_code == 429:
        return "Spotify rate limit reached. Wait a little and try again."
    return f"Spotify error HTTP {response.status_code}: {_raw(message, 160)}"


MUSIC_TOOL_SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": "music_control",
            "description": "Control Hilal's Spotify: play, pause, next, previous, volume, play_track or play_playlist. Needs his Spotify connection.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["play", "pause", "next", "previous", "volume", "play_track", "play_playlist"]},
                    "query": {"type": "string", "description": "Song or playlist name for play_track or play_playlist."},
                    "volume": {"type": "integer", "minimum": 0, "maximum": 100},
                },
                "required": ["action"],
            },
        },
    }
]


class MusicToolbox:
    """One owner-only chat tool that controls the connected Spotify account."""

    def __init__(self, path: Any, user_id: str) -> None:
        self.path = str(path)
        self.user_id = user_id

    def has_tool(self, name: str) -> bool:
        return name == "music_control"

    def schemas(self) -> list[dict[str, Any]]:
        return list(MUSIC_TOOL_SCHEMAS)

    def execute(self, name: str, arguments: dict[str, Any]):
        from app.services.web_tools import ToolResult

        if name != "music_control":
            return ToolResult(content="Unknown music tool.", ok=False, detail="unknown music tool", status="error")
        outcome = control(
            self.path, self.user_id, str(arguments.get("action") or ""),
            query=str(arguments.get("query") or ""),
            volume=arguments.get("volume") if isinstance(arguments.get("volume"), int) else None,
        )
        if outcome.get("ok"):
            return ToolResult(content=str(outcome.get("message") or "Done."), ok=True, detail="music ok", status="ok")
        return ToolResult(content=f"Music control failed: {outcome.get('error')}", ok=False, detail=_raw(outcome.get("error"), 160), status="error")


class MergedChatTools:
    """Combine connector tools and the music tool under one WebToolbox slot."""

    def __init__(self, *boxes: Any) -> None:
        self.boxes = [box for box in boxes if box is not None]
        self.cap_wrapper = None

    def has_tool(self, name: str) -> bool:
        return any(box.has_tool(name) for box in self.boxes)

    def schemas(self) -> list[dict[str, Any]]:
        offered: list[dict[str, Any]] = []
        for box in self.boxes:
            offered.extend(box.schemas())
        return offered

    def execute(self, name: str, arguments: dict[str, Any]):
        for box in self.boxes:
            if box.has_tool(name):
                return box.execute(name, arguments)
        from app.services.web_tools import ToolResult

        return ToolResult(content="That tool is not available.", ok=False, detail="unknown tool", status="error")
