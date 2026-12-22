"""Owner-triggered backend redeploy hook stored in the existing app settings.

The hook URL is a secret. It is encrypted with the server secret before it is
written to ``app_settings`` and is never returned to a browser or logged. Only
the last four characters are exposed as a masked hint.
"""

from __future__ import annotations

import base64
import math
import socket
import threading
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from app.db import connect, initialize
from app.services.key_vault import EncryptedKeyCodec

HOOK_SETTING_NAME = "backend_deploy_hook"
LAST_ASKED_SETTING_NAME = "backend_deploy_last_asked"
COOLDOWN_SECONDS = 120
HOOK_TIMEOUT_SECONDS = 8.0
MAX_HOOK_LENGTH = 2048

SUCCESS_MESSAGE = (
    "Asked the backend to redeploy. Give it a few minutes, then Check again."
)
COOLDOWN_MESSAGE = (
    "A redeploy was asked for less than 2 minutes ago. Wait a moment, then try again."
)
NO_HOOK_MESSAGE = "No deploy hook is saved yet. Paste the hook and save it first."
FAILED_MESSAGE = (
    "The deploy hook could not be reached. Check the hook URL and try again."
)

_TRIGGER_LOCK = threading.Lock()


class DeployHookError(ValueError):
    """A plain reason the deploy hook cannot be used or was not accepted."""


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _stamp(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="seconds")


def _parse_stamp(raw: Any) -> datetime | None:
    text = str(raw or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def clean_hook_url(raw: str) -> str:
    """Validate a hook URL without ever echoing it in an error message."""
    value = (raw or "").strip()
    if not value:
        raise DeployHookError("Paste the deploy hook URL from the backend host.")
    if len(value) > MAX_HOOK_LENGTH:
        raise DeployHookError(
            "The deploy hook URL is too long. Copy it from the backend host again."
        )
    if any(character.isspace() for character in value):
        raise DeployHookError(
            "The deploy hook URL must not contain spaces. Copy the full URL again."
        )
    try:
        parsed = urlparse(value)
    except ValueError as exc:
        raise DeployHookError(
            "The deploy hook must be a full https:// URL from the backend host."
        ) from exc
    if (
        parsed.scheme != "https"
        or not parsed.netloc
        or parsed.username is not None
        or parsed.password is not None
    ):
        raise DeployHookError(
            "The deploy hook must be a full https:// URL from the backend host."
        )
    return value


def hook_hint(url: str) -> str:
    """The masked hint shown to the owner: only the final four characters."""
    tail = url[-4:] if len(url) >= 4 else ""
    return f"…{tail}" if tail else "••••"


def _codec(secret: str) -> EncryptedKeyCodec:
    return EncryptedKeyCodec(secret)


def _seal(secret: str, hook_url: str) -> str:
    encoded = _codec(secret).encode({"hook": hook_url})
    return base64.b64encode(encoded).decode("ascii")


def _unseal(secret: str, stored: Any) -> str:
    raw = str(stored or "").strip()
    if not raw:
        raise DeployHookError("The saved deploy hook is empty.")
    try:
        payload = base64.b64decode(raw.encode("ascii"), validate=True)
        data = _codec(secret).decode(payload)
    except Exception as exc:  # noqa: BLE001 - never leak the stored secret
        raise DeployHookError(
            "The saved deploy hook could not be read. Paste it again and save it."
        ) from exc
    if not isinstance(data, dict) or not isinstance(data.get("hook"), str):
        raise DeployHookError(
            "The saved deploy hook could not be read. Paste it again and save it."
        )
    value = str(data["hook"]).strip()
    if not value:
        raise DeployHookError(
            "The saved deploy hook could not be read. Paste it again and save it."
        )
    return value


def _read_setting(path: str | Path, name: str) -> Any:
    initialize(path)
    with closing(connect(path)) as connection:
        return connection.execute(
            "SELECT value, updated_at FROM app_settings WHERE name = ?", (name,)
        ).fetchone()


def _write_setting(path: str | Path, name: str, value: str) -> None:
    initialize(path)
    with closing(connect(path)) as connection:
        connection.execute(
            "INSERT INTO app_settings (name, value, updated_at) VALUES (?, ?, ?)"
            " ON CONFLICT(name) DO UPDATE SET value = excluded.value,"
            " updated_at = excluded.updated_at",
            (name, value, _stamp(_utcnow())),
        )
        connection.commit()


def _delete_setting(path: str | Path, name: str) -> None:
    initialize(path)
    with closing(connect(path)) as connection:
        connection.execute("DELETE FROM app_settings WHERE name = ?", (name,))
        connection.commit()


def _read_hook(path: str | Path, secret: str) -> str | None:
    row = _read_setting(path, HOOK_SETTING_NAME)
    if row is None:
        return None
    try:
        return _unseal(secret, row["value"])
    except DeployHookError:
        return None


def get_deploy_state(
    path: str | Path,
    secret: str,
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Return saved state and masked hint. The hook itself never leaves here."""
    hook_url = _read_hook(path, secret)
    hook_row = _read_setting(path, HOOK_SETTING_NAME)
    last_row = _read_setting(path, LAST_ASKED_SETTING_NAME)
    last_asked = _parse_stamp(last_row["value"]) if last_row is not None else None
    current = now or _utcnow()
    remaining = 0
    if last_asked is not None:
        elapsed = (current.astimezone(timezone.utc) - last_asked).total_seconds()
        if elapsed < COOLDOWN_SECONDS:
            remaining = max(1, math.ceil(COOLDOWN_SECONDS - elapsed))
    return {
        "saved": bool(hook_url),
        "hint": hook_hint(hook_url) if hook_url else None,
        "saved_at": str(hook_row["updated_at"]) if hook_url and hook_row else None,
        "last_asked_at": _stamp(last_asked) if last_asked else None,
        "cooldown_remaining_seconds": remaining,
    }


def save_deploy_hook(
    path: str | Path,
    raw_url: str,
    secret: str,
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    hook_url = clean_hook_url(raw_url)
    sealed = _seal(secret, hook_url)
    _write_setting(path, HOOK_SETTING_NAME, sealed)
    return get_deploy_state(path, secret, now=now)


def clear_deploy_hook(
    path: str | Path,
    secret: str,
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    _delete_setting(path, HOOK_SETTING_NAME)
    return get_deploy_state(path, secret, now=now)


def _status_message(status_code: int) -> str:
    if status_code in (401, 403):
        return (
            "The deploy hook refused the request. Check the hook URL in the "
            "backend host settings."
        )
    if status_code == 404:
        return (
            "The deploy hook was not found. Check the hook URL in the backend "
            "host settings."
        )
    return (
        f"The deploy hook answered with status {status_code}. Check the hook URL "
        "and try again."
    )


def _post_deploy_hook(url: str, timeout: float = HOOK_TIMEOUT_SECONDS) -> None:
    """Call the hook with a short timeout and turn every failure into plain text."""
    request = Request(
        url,
        data=b"",
        headers={
            "Accept": "application/json",
            "User-Agent": "NexusCore-Backend/0.1.0",
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=timeout) as response:  # noqa: S310 - owner-supplied https URL
            status_code = int(getattr(response, "status", 0) or 0)
            if 200 <= status_code < 300:
                return
            raise DeployHookError(_status_message(status_code))
    except HTTPError as exc:
        raise DeployHookError(_status_message(int(exc.code or 0))) from None
    except (TimeoutError, socket.timeout):
        raise DeployHookError(
            "The deploy hook did not answer in time. Try again in a moment."
        ) from None
    except URLError as exc:
        if isinstance(getattr(exc, "reason", None), (TimeoutError, socket.timeout)):
            raise DeployHookError(
                "The deploy hook did not answer in time. Try again in a moment."
            ) from None
        raise DeployHookError(FAILED_MESSAGE) from None
    except OSError:
        raise DeployHookError(FAILED_MESSAGE) from None


def trigger_redeploy(
    path: str | Path,
    secret: str,
    *,
    now: datetime | None = None,
    send_hook: Callable[..., None] | None = None,
) -> dict[str, Any]:
    """Ask the hook to redeploy, at most once every two minutes."""
    current = (now or _utcnow()).astimezone(timezone.utc)
    with _TRIGGER_LOCK:
        hook_url = _read_hook(path, secret)
        if not hook_url:
            return {"status": "no_hook", "message": NO_HOOK_MESSAGE}
        last_row = _read_setting(path, LAST_ASKED_SETTING_NAME)
        last_asked = _parse_stamp(last_row["value"]) if last_row is not None else None
        if last_asked is not None:
            elapsed = (current - last_asked).total_seconds()
            if elapsed < COOLDOWN_SECONDS:
                wait = max(1, math.ceil(COOLDOWN_SECONDS - elapsed))
                return {
                    "status": "cooldown",
                    "message": COOLDOWN_MESSAGE,
                    "retry_after_seconds": wait,
                }
        # Claim the attempt before the network call so repeat taps cannot spam
        # the hook while this request is still in flight or after it fails.
        _write_setting(path, LAST_ASKED_SETTING_NAME, _stamp(current))

    sender = send_hook or _post_deploy_hook
    try:
        sender(hook_url, timeout=HOOK_TIMEOUT_SECONDS)
    except DeployHookError as exc:
        message = str(exc).strip() or FAILED_MESSAGE
        return {"status": "failed", "message": message}
    except Exception:  # noqa: BLE001 - a hook failure must never crash the route
        return {"status": "failed", "message": FAILED_MESSAGE}
    return {"status": "sent", "message": SUCCESS_MESSAGE}
