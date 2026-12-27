"""OmniVoice: free self-hosted voice cloning and speech tool.

OmniVoice needs a GPU, so Nexus cannot host it. This module talks to the
owner's OmniVoice server when it is connected, and falls back to the existing
free edge-tts voice when it is not. It always says which one spoke.
"""

from __future__ import annotations

import base64
import uuid
from contextlib import closing
from datetime import datetime, timezone
from typing import Any

import httpx

from app.db import connect, initialize
from app.services import selfhosted

TOOL = "omnivoice"
ENV_URL = "OMNIVOICE_URL"
ENV_KEY = "OMNIVOICE_API_KEY"
GPU_NOTE = "OmniVoice needs your machine or a GPU host. Nexus cannot host it."
MAX_TEXT = 2500


class VoiceToolError(RuntimeError):
    """No voice could be made. The message is safe to show."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _schema() -> str:
    return """
    CREATE TABLE IF NOT EXISTS voice_clips (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL,
        mime_type TEXT NOT NULL DEFAULT 'audio/mpeg',
        provider TEXT NOT NULL DEFAULT '',
        used TEXT NOT NULL DEFAULT '',
        text TEXT NOT NULL DEFAULT '',
        content BLOB NOT NULL,
        created_at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_voice_clips_user ON voice_clips (user_id, created_at DESC);
    """


def ensure_tables(path: Any) -> None:
    initialize(path)
    with closing(connect(path)) as connection:
        connection.executescript(_schema())
        connection.commit()


def config(path: Any, user_id: str) -> dict[str, Any]:
    return selfhosted.load_config(
        path, user_id, TOOL, env_url=ENV_URL, env_key=ENV_KEY
    )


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
            "message": "No OmniVoice URL is set. It needs your machine or a GPU host. Voice uses the free edge-tts fallback until then.",
        }
    elif check:
        health = selfhosted.health_check(url, cfg["api_key"])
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
        "label": "OmniVoice",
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
        "fallback": "free edge-tts",
        "languages": "600+ languages through the OmniVoice server",
    }


def _synthesize_url(base: str) -> str:
    cleaned = base.rstrip("/")
    if cleaned.endswith(("/synthesize", "/synthesize/")):
        return cleaned.rstrip("/")
    return f"{cleaned}/synthesize"


def _edge_fallback(text: str) -> tuple[bytes, str]:
    from app.services import voice_tts

    return voice_tts.synthesize_speech(text, "edge")


def synthesize(
    path: Any | None,
    user_id: str,
    text: str,
    *,
    voice: str = "",
    language: str = "",
    reference_audio: str = "",
    allow_fallback: bool = True,
) -> dict[str, Any]:
    """Speak text. Use OmniVoice when it answers, else the free edge-tts voice."""
    clean = " ".join(str(text or "").split())[:MAX_TEXT]
    if not clean:
        raise VoiceToolError("There is no text to speak.")
    cfg = config(path, user_id) if path is not None else {
        "url": selfhosted.clean_url(__import__("os").getenv(ENV_URL, "")),
        "api_key": __import__("os").getenv(ENV_KEY, "").strip(),
    }
    url = cfg.get("url") or ""
    reason = "OmniVoice URL is not set."
    if url:
        endpoint = _synthesize_url(url)
        payload: dict[str, Any] = {"text": clean}
        if voice:
            payload["voice"] = voice[:120]
        if language:
            payload["language"] = language[:40]
        if reference_audio:
            payload["reference_audio"] = reference_audio[:1_500_000]
        headers = selfhosted.auth_headers(cfg.get("api_key") or "")
        headers["Content-Type"] = "application/json"
        try:
            response = httpx.post(endpoint, json=payload, headers=headers, timeout=90.0)
        except httpx.TimeoutException:
            reason = f"OmniVoice at {url} did not answer in time."
        except httpx.HTTPError as exc:
            reason = f"Could not reach OmniVoice at {url}: {exc.__class__.__name__}."
        else:
            if response.status_code < 400 and response.content:
                mime = (response.headers.get("content-type") or "audio/mpeg").split(";")[0].strip()
                return {
                    "ok": True,
                    "audio": response.content,
                    "mime_type": mime,
                    "provider": "omnivoice",
                    "used": "OmniVoice",
                    "fallback": False,
                    "message": "Spoke with OmniVoice.",
                }
            reason = (
                f"OmniVoice answered with status {response.status_code}."
                if response.status_code >= 400
                else "OmniVoice returned no audio."
            )
    if not allow_fallback:
        raise VoiceToolError(reason)
    try:
        audio, mime = _edge_fallback(clean)
    except Exception as exc:  # noqa: BLE001 - keep the real reason for the owner
        edge_reason = str(exc)[:200] or exc.__class__.__name__
        raise VoiceToolError(
            f"{reason} The free edge-tts fallback also failed: {edge_reason}"
        ) from exc
    if not audio:
        raise VoiceToolError(
            f"{reason} The free edge-tts fallback returned no audio."
        )
    return {
        "ok": True,
        "audio": audio,
        "mime_type": mime or "audio/mpeg",
        "provider": "edge",
        "used": "free edge-tts fallback",
        "fallback": True,
        "fallback_reason": reason,
        "message": (
            f"{reason} Used the free edge-tts fallback instead. "
            + ("Voice cloning is not available in the fallback." if reference_audio else "")
        ).strip(),
    }


def store_clip(
    path: Any,
    user_id: str,
    *,
    audio: bytes,
    mime_type: str,
    provider: str,
    used: str,
    text: str,
) -> str:
    ensure_tables(path)
    clip_id = uuid.uuid4().hex
    with closing(connect(path)) as connection:
        connection.execute(
            "INSERT INTO voice_clips (id, user_id, mime_type, provider, used, text, content, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (clip_id, user_id, mime_type or "audio/mpeg", provider, used, text[:300], audio, _now()),
        )
        connection.commit()
    return clip_id


def get_clip(path: Any, user_id: str, clip_id: str) -> dict[str, Any] | None:
    ensure_tables(path)
    with closing(connect(path)) as connection:
        row = connection.execute(
            "SELECT * FROM voice_clips WHERE id = ? AND user_id = ?",
            (clip_id, user_id),
        ).fetchone()
    return dict(row) if row is not None else None


OMNI_TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "voice_speak",
            "description": (
                "Speak text aloud. Uses OmniVoice on the owner's GPU host when it is "
                "connected, otherwise the free edge-tts fallback. Always says which voice was used."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {"type": "string", "description": "Words to speak."},
                    "voice": {"type": "string", "description": "Optional OmniVoice voice name."},
                    "language": {"type": "string", "description": "Optional language code or name."},
                },
                "required": ["text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "voice_clone",
            "description": (
                "Clone a voice from a few seconds of audio with OmniVoice, then speak the text. "
                "OmniVoice needs the owner's machine or a GPU host. If it is not connected, "
                "falls back to free edge-tts and says cloning was not available."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {"type": "string", "description": "Words to speak in the cloned voice."},
                    "reference_audio": {
                        "type": "string",
                        "description": "A few seconds of sample audio as a public URL or data URL.",
                    },
                    "voice": {"type": "string", "description": "Optional saved voice name on the OmniVoice server."},
                    "language": {"type": "string", "description": "Optional language code or name."},
                },
                "required": ["text"],
            },
        },
    },
]


class OmniVoiceToolbox:
    """Chat tools for OmniVoice speech and voice cloning with honest fallback."""

    def __init__(self, path: Any, user_id: str, *, money_guard: Any | None = None, cost_approved: bool = False) -> None:
        self.path = str(path)
        self.user_id = user_id
        self.money_guard = money_guard
        self.cost_approved = cost_approved
        self.events: list[Any] = []

    def has_tool(self, name: str) -> bool:
        return name in {"voice_speak", "voice_clone"}

    def schemas(self) -> list[dict[str, Any]]:
        return list(OMNI_TOOL_SCHEMAS)

    def execute(self, name: str, arguments: dict[str, Any]):
        from app.services.web_tools import ToolResult

        if not self.has_tool(name):
            return ToolResult(content="Unknown voice tool.", ok=False, detail="unknown voice tool", status="error")
        text = str(arguments.get("text") or "").strip()
        if not text:
            return ToolResult(content=f"{name} needs text to speak.", ok=False, detail="missing text", status="error")
        if self.money_guard is not None and hasattr(self.money_guard, "start"):
            decision = self.money_guard.start(
                user_id=self.user_id,
                kind="gpu_voice",
                label="OmniVoice speech",
                estimate_cents=0,
                service="OmniVoice (self-hosted)",
                approve=self.cost_approved,
            )
            if not decision.get("run"):
                question = str(decision.get("question") or decision.get("line") or "Money guard stopped this tool.")
                return ToolResult(content=question, ok=False, detail="money guard: " + question[:120], status="blocked")
        reference = str(
            arguments.get("reference_audio") or arguments.get("voice") or ""
        ).strip() if name == "voice_clone" else ""
        try:
            outcome = synthesize(
                self.path,
                self.user_id,
                text,
                voice=str(arguments.get("voice") or "").strip(),
                language=str(arguments.get("language") or "").strip(),
                reference_audio=reference,
            )
        except VoiceToolError as exc:
            return ToolResult(
                content=f"Could not make speech: {exc}",
                ok=False,
                detail=str(exc)[:240],
                status="error",
            )
        clip_id = store_clip(
            self.path,
            self.user_id,
            audio=outcome["audio"],
            mime_type=outcome["mime_type"],
            provider=outcome["provider"],
            used=outcome["used"],
            text=text,
        )
        url = f"/api/tools/omni/voice/audio/{clip_id}"
        used = outcome["used"]
        content_lines = [
            f"Voice: {used}.",
            f"Audio URL: {url}",
            f"Audio type: {outcome['mime_type']}, {len(outcome['audio'])} bytes.",
        ]
        if outcome.get("fallback"):
            content_lines.append(
                f"OmniVoice was not used: {outcome.get('fallback_reason', 'it did not answer')}. "
                "Tell the user plainly that the free edge-tts fallback spoke the text"
                + (" and that voice cloning was not available." if name == "voice_clone" else ".")
            )
        else:
            content_lines.append("OmniVoice made this audio on the connected GPU server.")
        return ToolResult(
            content="\n".join(content_lines),
            ok=True,
            detail=f"{used}; {outcome['provider']}; {len(outcome['audio'])} bytes",
            result_count=1,
            status="ok",
        )
