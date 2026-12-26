"""Swappable voice slot for the AI receptionist.

Default: edge (free, edge-tts style). Also supports OmniVoice (free, self-hosted),
ElevenLabs (optional) and the phone provider's built-in voice as a no-setup
fallback for speaking on a call. No voice cloning happens here.
"""

from __future__ import annotations

import asyncio
import importlib.util
import os

import httpx

VOICE_PROVIDERS = ("edge", "omnivoice", "elevenlabs", "provider")
FREE_PROVIDERS = ("edge", "omnivoice")
DEFAULT_VOICE = "edge"


class VoiceNotAvailable(RuntimeError):
    """The selected voice provider cannot make audio on this server."""


def _env(name: str) -> str:
    return os.environ.get(name, "").strip()


def _edge_ready() -> bool:
    return importlib.util.find_spec("edge_tts") is not None


def selected_provider() -> str:
    value = _env("NEXUS_VOICE_TTS").lower() or DEFAULT_VOICE
    return value if value in VOICE_PROVIDERS else DEFAULT_VOICE


def voice_state() -> dict:
    """Plain state for the owner page. Never claims audio is ready when it is not."""
    provider = selected_provider()
    if provider == "edge":
        ready = _edge_ready()
        return {
            "provider": "edge",
            "label": "edge-tts (free)",
            "available": ready,
            "env": [],
            "message": (
                "The free edge-tts voice is ready on this server."
                if ready
                else "The free edge-tts voice is the default, but the edge-tts package is not installed on this server yet. Calls use the phone provider's built-in voice until it is installed."
            ),
            "fallback": "The phone provider's built-in voice speaks replies on a call.",
        }
    if provider == "omnivoice":
        url = _env("OMNIVOICE_URL")
        ready = bool(url)
        return {
            "provider": "omnivoice",
            "label": "OmniVoice (free, self-hosted)",
            "available": ready,
            "env": ["OMNIVOICE_URL"],
            "message": (
                "OmniVoice is configured for this server."
                if ready
                else "OmniVoice is selected but OMNIVOICE_URL is not set. Calls use the phone provider's built-in voice until it is reachable."
            ),
            "fallback": "The phone provider's built-in voice speaks replies on a call.",
        }
    if provider == "elevenlabs":
        ready = bool(_env("ELEVENLABS_API_KEY"))
        voice_id = _env("ELEVENLABS_VOICE_ID")
        return {
            "provider": "elevenlabs",
            "label": "ElevenLabs (optional)",
            "available": ready and bool(voice_id),
            "env": ["ELEVENLABS_API_KEY", "ELEVENLABS_VOICE_ID"],
            "message": (
                "ElevenLabs is configured for this server."
                if ready and voice_id
                else "ElevenLabs is selected but not connected yet. Set ELEVENLABS_API_KEY and ELEVENLABS_VOICE_ID. Calls use the phone provider's built-in voice until then."
            ),
            "fallback": "The phone provider's built-in voice speaks replies on a call.",
        }
    return {
        "provider": "provider",
        "label": "Phone provider built-in voice",
        "available": True,
        "env": [],
        "message": "Replies use the phone provider's built-in voice. No extra voice account is needed.",
        "fallback": "The phone provider's built-in voice speaks replies on a call.",
    }


async def _edge_bytes(text: str, voice: str) -> bytes:
    import edge_tts  # type: ignore[import-not-found]

    communicate = edge_tts.Communicate(text, voice)
    chunks: list[bytes] = []
    async for chunk in communicate.stream():
        if chunk.get("type") == "audio":
            data = chunk.get("data")
            if data:
                chunks.append(data)
    return b"".join(chunks)


def synthesize_speech(text: str, provider: str | None = None) -> tuple[bytes, str]:
    """Make audio bytes for the text with the selected provider."""
    clean = " ".join((text or "").split())[:1200]
    if not clean:
        raise VoiceNotAvailable("There is no text to speak.")
    name = (provider or selected_provider()).lower()
    if name == "edge":
        if not _edge_ready():
            raise VoiceNotAvailable(
                "edge-tts is not installed on this server. Calls use the phone provider's built-in voice."
            )
        voice = _env("NEXUS_EDGE_TTS_VOICE") or "en-US-AriaNeural"
        try:
            audio = asyncio.run(_edge_bytes(clean, voice))
        except Exception as exc:  # noqa: BLE001 - report the plain reason
            raise VoiceNotAvailable(
                f"edge-tts could not make audio: {str(exc)[:160]}. Calls use the phone provider's built-in voice."
            ) from exc
        if not audio:
            raise VoiceNotAvailable(
                "edge-tts returned no audio. Calls use the phone provider's built-in voice."
            )
        return audio, "audio/mpeg"
    if name == "omnivoice":
        url = _env("OMNIVOICE_URL")
        if not url:
            raise VoiceNotAvailable(
                "OmniVoice is not configured yet. Set OMNIVOICE_URL on the server."
            )
        headers = {"Content-Type": "application/json"}
        key = _env("OMNIVOICE_API_KEY")
        if key:
            headers["Authorization"] = f"Bearer {key}"
        try:
            response = httpx.post(url, json={"text": clean}, headers=headers, timeout=30)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise VoiceNotAvailable(
                f"OmniVoice could not be reached: {str(exc)[:160]}."
            ) from exc
        if not response.content:
            raise VoiceNotAvailable("OmniVoice returned no audio.")
        return response.content, response.headers.get("content-type", "audio/mpeg")
    if name == "elevenlabs":
        key = _env("ELEVENLABS_API_KEY")
        voice_id = _env("ELEVENLABS_VOICE_ID")
        if not key or not voice_id:
            raise VoiceNotAvailable(
                "ElevenLabs is not connected yet. Set ELEVENLABS_API_KEY and ELEVENLABS_VOICE_ID."
            )
        try:
            response = httpx.post(
                f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}",
                json={"text": clean},
                headers={"xi-api-key": key, "Content-Type": "application/json"},
                timeout=30,
            )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise VoiceNotAvailable(
                f"ElevenLabs could not make audio: {str(exc)[:160]}."
            ) from exc
        return response.content, "audio/mpeg"
    if name == "provider":
        raise VoiceNotAvailable(
            "The phone provider's built-in voice is used inside the call response. It has no separate audio file."
        )
    raise VoiceNotAvailable("That voice provider is not known.")
