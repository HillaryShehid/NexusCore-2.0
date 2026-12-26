"""SMS adapter for monthly client add-ons.

Twilio is the only provider wired for now. When its three settings are absent
the adapter reports a clear "not connected yet" state and refuses to send, so
callers can queue the text honestly instead of pretending it went out.
"""

from __future__ import annotations

import os

import httpx

TWILIO_ENV = (
    "TWILIO_ACCOUNT_SID",
    "TWILIO_AUTH_TOKEN",
    "TWILIO_FROM_NUMBER",
)
TWILIO_SEND_URL = "https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json"
SEND_TIMEOUT_SECONDS = 20.0


class SmsNotConnected(RuntimeError):
    """No SMS account is connected. The message is safe to show."""


class SmsSendError(RuntimeError):
    """The connected provider refused or failed the send."""


def _value(name: str) -> str:
    return (os.environ.get(name) or "").strip()


def provider_state() -> dict:
    """Describe the live SMS connection without exposing any credential."""
    values = {name: _value(name) for name in TWILIO_ENV}
    missing = [name for name, value in values.items() if not value]
    if not missing:
        return {
            "connected": True,
            "provider": "twilio",
            "message": "Twilio SMS is connected. Texts are sent for real.",
            "missing": [],
        }
    return {
        "connected": False,
        "provider": "none",
        "message": (
            "SMS is not connected yet. Add TWILIO_ACCOUNT_SID, "
            "TWILIO_AUTH_TOKEN and TWILIO_FROM_NUMBER on the server. Until then, "
            "text-backs and review requests are queued, not sent."
        ),
        "missing": missing,
    }


def send_sms(to: str, body: str) -> dict:
    """Send one real SMS through Twilio. Raises a plain error on failure."""
    state = provider_state()
    if not state["connected"]:
        raise SmsNotConnected(state["message"])
    to_number = " ".join((to or "").split())
    text = (body or "").strip()
    if not to_number:
        raise SmsSendError("No phone number was given for this text.")
    if not text:
        raise SmsSendError("There is no text message to send.")
    sid = _value("TWILIO_ACCOUNT_SID")
    token = _value("TWILIO_AUTH_TOKEN")
    from_number = _value("TWILIO_FROM_NUMBER")
    try:
        response = httpx.post(
            TWILIO_SEND_URL.format(sid=sid),
            data={"To": to_number, "From": from_number, "Body": text},
            auth=(sid, token),
            timeout=SEND_TIMEOUT_SECONDS,
        )
    except httpx.TimeoutException as exc:
        raise SmsSendError("The SMS provider did not answer in time.") from exc
    except httpx.HTTPError as exc:
        raise SmsSendError(
            f"Could not reach the SMS provider: {exc.__class__.__name__}."
        ) from exc
    if response.status_code >= 400:
        detail = ""
        try:
            detail = str((response.json() or {}).get("message") or "").strip()
        except ValueError:
            detail = ""
        suffix = f": {detail[:160]}" if detail else ""
        raise SmsSendError(
            f"The SMS provider returned status {response.status_code}{suffix}"
        )
    try:
        payload = response.json() or {}
    except ValueError:
        payload = {}
    return {
        "id": str(payload.get("sid") or "").strip(),
        "provider": "twilio",
        "status": str(payload.get("status") or "queued"),
    }
