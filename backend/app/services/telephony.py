"""Telephony adapters for the AI voice receptionist.

Twilio Voice is the first provider. Telnyx is a second pluggable option.
The adapter turns provider webhooks into plain call data and turns receptionist
replies into provider XML (TwiML / TeXML) for answer, speech collection,
audio playback and hang up. No call is answered until the required provider
settings are present on the server.
"""

from __future__ import annotations

import html
import json
import os
from typing import Any

TWILIO_ENV = (
    "TWILIO_ACCOUNT_SID",
    "TWILIO_AUTH_TOKEN",
    "TWILIO_FROM_NUMBER",
    "NEXUS_PUBLIC_BACKEND_URL",
)
TELNYX_ENV = (
    "TELNYX_API_KEY",
    "TELNYX_CONNECTION_ID",
    "TELNYX_FROM_NUMBER",
    "NEXUS_PUBLIC_BACKEND_URL",
)
MISSED_STATUSES = {"no-answer", "busy", "canceled", "cancelled", "missed", "failed"}
PROVIDER_NAMES = ("twilio", "telnyx")


class TelephonyNotConnected(RuntimeError):
    """No telephony account is connected on this server."""


class TelephonyProviderError(RuntimeError):
    """The provider payload could not be read."""


class TelephonyWebhookError(RuntimeError):
    """A provider webhook failed its signature check."""

    def __init__(self, message: str, *, status_code: int = 403) -> None:
        super().__init__(message)
        self.status_code = status_code


def verify_webhook(request: Any, raw_body: bytes, adapter_name: str) -> None:
    """Reject an unsigned or wrongly signed Twilio/Telnyx call webhook. Fail closed."""
    import base64
    import time

    from app.core.security import (
        parse_form_body,
        verify_twilio_request,
    )

    if adapter_name == "twilio":
        token = (os.environ.get("TWILIO_AUTH_TOKEN") or "").strip()
        if not token:
            raise TelephonyWebhookError(
                "Twilio call webhooks are disabled until TWILIO_AUTH_TOKEN is set.", status_code=503
            )
        content_type = (request.headers.get("content-type") or "").lower()
        if "json" in content_type:
            raise TelephonyWebhookError("Twilio call webhooks must be form posts.")
        form = parse_form_body(raw_body)
        if not form or not verify_twilio_request(request, form, token):
            raise TelephonyWebhookError("Invalid Twilio signature.")
        return
    if adapter_name == "telnyx":
        public_key = (os.environ.get("TELNYX_PUBLIC_KEY") or "").strip()
        if not public_key:
            raise TelephonyWebhookError(
                "Telnyx call webhooks are disabled until TELNYX_PUBLIC_KEY is set.", status_code=503
            )
        signature = (request.headers.get("telnyx-signature-ed25519") or "").strip()
        timestamp = (request.headers.get("telnyx-timestamp") or "").strip()
        if not signature or not timestamp:
            raise TelephonyWebhookError("Missing Telnyx signature headers.")
        try:
            age = abs(int(time.time()) - int(timestamp))
        except ValueError as exc:
            raise TelephonyWebhookError("Invalid Telnyx timestamp.") from exc
        if age > 300:
            raise TelephonyWebhookError("Stale Telnyx webhook.")
        try:
            from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

            key = Ed25519PublicKey.from_public_bytes(base64.b64decode(public_key))
            key.verify(
                base64.b64decode(signature),
                f"{timestamp}|{raw_body.decode('utf-8', 'replace')}".encode("utf-8"),
            )
        except Exception as exc:  # noqa: BLE001 - any failure means reject
            raise TelephonyWebhookError("Invalid Telnyx signature.") from exc
        return
    raise TelephonyWebhookError("Unknown phone provider.")


def _clean(value: Any, limit: int = 120) -> str:
    return " ".join(str(value or "").split())[:limit]


def _env_state(names: tuple[str, ...]) -> dict[str, Any]:
    missing = [name for name in names if not os.environ.get(name, "").strip()]
    return {"connected": not missing, "missing": missing, "required_env": list(names)}


def _requested_provider() -> str:
    value = os.environ.get("NEXUS_VOICE_PROVIDER", "").strip().lower()
    return value if value in PROVIDER_NAMES else ""


def _active_provider() -> str:
    requested = _requested_provider()
    twilio = _env_state(TWILIO_ENV)
    telnyx = _env_state(TELNYX_ENV)
    if requested == "twilio":
        return "twilio" if twilio["connected"] else ""
    if requested == "telnyx":
        return "telnyx" if telnyx["connected"] else ""
    if twilio["connected"]:
        return "twilio"
    if telnyx["connected"]:
        return "telnyx"
    return ""


def provider_state() -> dict[str, Any]:
    """Plain state for the owner page. Never claims a provider is connected."""
    twilio = _env_state(TWILIO_ENV)
    telnyx = _env_state(TELNYX_ENV)
    active = _active_provider()
    requested = _requested_provider()
    providers = {"twilio": twilio, "telnyx": telnyx}
    if active:
        label = "Twilio Voice" if active == "twilio" else "Telnyx Voice"
        return {
            "connected": True,
            "provider": active,
            "label": label,
            "message": f"{label} is connected. Incoming calls to the business number can reach the receptionist webhook.",
            "required_env": list(providers[active]["required_env"]),
            "missing": [],
            "providers": providers,
        }
    if requested:
        missing = providers[requested]["missing"]
        prefix = f"{requested} voice is selected but not connected yet. Missing: {', '.join(missing)}."
        required = providers[requested]["required_env"]
    else:
        missing = twilio["missing"]
        prefix = (
            "Voice calls are not connected yet. Set "
            + ", ".join(TWILIO_ENV)
            + " on the server to connect Twilio Voice."
        )
        required = list(TWILIO_ENV)
    return {
        "connected": False,
        "provider": "",
        "label": "Not connected yet",
        "message": prefix,
        "required_env": required,
        "missing": missing,
        "alternate": {"provider": "telnyx", "required_env": list(TELNYX_ENV)},
        "providers": providers,
    }


class TelephonyAdapter:
    """Provider-neutral call control. Subclasses return provider XML."""

    name = ""

    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")

    def speech_url(self, key: str) -> str:
        return f"{self.base_url}/addons/voice/{key}/speech"

    def status_url(self, key: str) -> str:
        return f"{self.base_url}/addons/voice/{key}/status"

    def _say_tag(self, text: str) -> str:
        raise NotImplementedError

    def _gather_open(self, speech_url: str) -> str:
        return (
            f'<Gather input="speech" action="{html.escape(speech_url, quote=True)}" '
            'method="POST" speechTimeout="auto" timeout="6"'
        )

    def answer_call(self, greeting: str, key: str) -> str:
        """Answer the call, play the greeting and collect the caller's speech."""
        raise NotImplementedError

    def collect_speech(self, prompt: str, key: str) -> str:
        """Play a reply and keep collecting the caller's speech."""
        raise NotImplementedError

    def play_audio(self, text: str, key: str, audio_url: str = "") -> str:
        """Play audio back. Uses the provider voice unless an audio URL is set."""
        raise NotImplementedError

    def hang_up(self, text: str = "") -> str:
        """Say an optional closing line and hang up."""
        raise NotImplementedError

    def parse_inbound(self, payload: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError

    def parse_speech(self, payload: dict[str, Any]) -> str:
        raise NotImplementedError

    def parse_status(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self.parse_inbound(payload)


class TwilioVoiceAdapter(TelephonyAdapter):
    name = "twilio"

    def _say_tag(self, text: str) -> str:
        return f"<Say>{html.escape(text)}</Say>"

    def _media(self, text: str, audio_url: str) -> str:
        if audio_url:
            return f"<Play>{html.escape(audio_url)}</Play>{self._say_tag(text)}"
        return self._say_tag(text)

    def answer_call(self, greeting: str, key: str) -> str:
        url = html.escape(self.speech_url(key), quote=True)
        return (
            "<Response>"
            f'<Gather input="speech" action="{url}" method="POST" '
            f'speechTimeout="auto" timeout="6" actionOnEmptyResult="true">'
            f"{self._say_tag(greeting)}</Gather>"
            "</Response>"
        )

    def collect_speech(self, prompt: str, key: str) -> str:
        return self.answer_call(prompt, key)

    def play_audio(self, text: str, key: str, audio_url: str = "") -> str:
        return f"<Response>{self._media(text, audio_url)}</Response>"

    def hang_up(self, text: str = "") -> str:
        body = self._say_tag(text) if text else ""
        return f"<Response>{body}<Hangup/></Response>"

    def parse_inbound(self, payload: dict[str, Any]) -> dict[str, Any]:
        return {
            "call_id": _clean(payload.get("CallSid") or payload.get("call_sid")),
            "caller_number": _clean(payload.get("From") or payload.get("from"), 40),
            "to_number": _clean(payload.get("To") or payload.get("to"), 40),
            "call_status": _clean(
                payload.get("CallStatus") or payload.get("call_status") or "ringing", 40
            ).lower(),
        }

    def parse_speech(self, payload: dict[str, Any]) -> str:
        return _clean(
            payload.get("SpeechResult")
            or payload.get("speech")
            or payload.get("TranscriptionText")
            or "",
            1000,
        )


class TelnyxVoiceAdapter(TelephonyAdapter):
    name = "telnyx"

    def _say_tag(self, text: str) -> str:
        return f"<Speak>{html.escape(text)}</Speak>"

    def _media(self, text: str, audio_url: str) -> str:
        if audio_url:
            return f"<Play>{html.escape(audio_url)}</Play>{self._say_tag(text)}"
        return self._say_tag(text)

    def answer_call(self, greeting: str, key: str) -> str:
        url = html.escape(self.speech_url(key), quote=True)
        return (
            "<Response>"
            f'<Gather input="speech" action="{url}" method="POST" '
            f'speechTimeout="auto" timeout="6" actionOnEmptyResult="true">'
            f"{self._say_tag(greeting)}</Gather>"
            "</Response>"
        )

    def collect_speech(self, prompt: str, key: str) -> str:
        return self.answer_call(prompt, key)

    def play_audio(self, text: str, key: str, audio_url: str = "") -> str:
        return f"<Response>{self._media(text, audio_url)}</Response>"

    def hang_up(self, text: str = "") -> str:
        body = self._say_tag(text) if text else ""
        return f"<Response>{body}<Hangup/></Response>"

    def _payload(self, payload: dict[str, Any]) -> dict[str, Any]:
        data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
        inner = data.get("payload") if isinstance(data.get("payload"), dict) else {}
        event = str(data.get("event_type") or payload.get("event_type") or "")
        return {
            "event": event,
            "call_id": _clean(inner.get("call_control_id") or payload.get("call_control_id")),
            "caller_number": _clean(
                inner.get("from") or payload.get("from") or inner.get("from_number"),
                40,
            ),
            "to_number": _clean(inner.get("to") or payload.get("to"), 40),
            "status": _clean(
                inner.get("hangup_cause")
                or payload.get("call_status")
                or (event.split(".")[-1] if event else ""),
                40,
            ).lower(),
        }

    def parse_inbound(self, payload: dict[str, Any]) -> dict[str, Any]:
        item = self._payload(payload)
        status = item["status"]
        if status in {"initiated", "ringing", "answered", "in-progress", ""}:
            status = "ringing"
        return {
            "call_id": item["call_id"],
            "caller_number": item["caller_number"],
            "to_number": item["to_number"],
            "call_status": status,
        }

    def parse_speech(self, payload: dict[str, Any]) -> str:
        inner = self._payload(payload)
        raw = payload
        data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
        if isinstance(data.get("payload"), dict):
            raw = data["payload"]
        return _clean(
            raw.get("SpeechResult")
            or raw.get("speech")
            or raw.get("transcription")
            or raw.get("text")
            or "",
            1000,
        )


_ADAPTERS = {"twilio": TwilioVoiceAdapter, "telnyx": TelnyxVoiceAdapter}


def get_adapter(name: str | None = None) -> TelephonyAdapter:
    """Return the connected adapter or raise a plain not-connected error."""
    state = provider_state()
    active = (name or state["provider"] or "").strip().lower()
    if active and active != state["provider"]:
        # An explicit provider is only allowed when its own settings are complete.
        check = _env_state(TWILIO_ENV if active == "twilio" else TELNYX_ENV)
        if not check["connected"]:
            raise TelephonyNotConnected(
                f"{active} voice is not connected yet. Missing: {', '.join(check['missing'])}."
            )
    if not active or active not in _ADAPTERS:
        raise TelephonyNotConnected(state["message"])
    return _ADAPTERS[active](os.environ.get("NEXUS_PUBLIC_BACKEND_URL", ""))


def webhook_urls(base_url: str, key: str) -> dict[str, str]:
    base = (base_url or "").strip().rstrip("/")
    return {
        "incoming": f"{base}/addons/voice/{key}/incoming",
        "speech": f"{base}/addons/voice/{key}/speech",
        "status": f"{base}/addons/voice/{key}/status",
    }


def decode_payload(raw: bytes, content_type: str = "") -> dict[str, Any]:
    """Read a Twilio form body or a Telnyx JSON body into one plain dict."""
    text = raw.decode("utf-8", errors="replace").strip()
    if not text:
        return {}
    looks_json = "json" in (content_type or "").lower() or text.startswith("{")
    if looks_json:
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError as exc:
            raise TelephonyProviderError("The call webhook body is not valid JSON.") from exc
        return parsed if isinstance(parsed, dict) else {}
    from urllib.parse import parse_qs, unquote_plus

    # Twilio sends form data. Accept already-decoded bodies too.
    if "=" not in text:
        try:
            parsed = json.loads(unquote_plus(text))
        except json.JSONDecodeError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    values = parse_qs(text, keep_blank_values=True)
    return {key: items[0] for key, items in values.items() if items}
