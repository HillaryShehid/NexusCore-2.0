"""AgentMail transport for the one shared Nexus mailbox.

The mailbox identity is fixed: ``Hilal Shahid <tzhhmsites@agentmail.to>``. The API key
comes from ``AGENTMAIL_API_KEY``. For local development only, the key may also
be read from line 1 of ``secrets/agentmail-nexus.txt`` (line 2 is ignored).
The key is never logged, stored in the database, or returned to the browser.

AgentMail rate limits are handled once, with a plain message. This module never
retries a 429 in a loop; callers record the failure and wait for the next poll
or a person to try again.
"""

from __future__ import annotations

import html
import logging
import os
import re
from email.utils import parseaddr
from pathlib import Path
from typing import Any, Final
from urllib.parse import quote

import httpx

from app.services.email_service import EmailSendError, normalize_email_identity

logger = logging.getLogger(__name__)

AGENTMAIL_API_BASE: Final = "https://api.agentmail.to/v0"
AGENTMAIL_INBOX_ID: Final = "tzhhmsites@agentmail.to"
AGENTMAIL_FROM_NAME: Final = "Hilal Shahid"
AGENTMAIL_FROM_EMAIL: Final = AGENTMAIL_INBOX_ID
AGENTMAIL_TIMEOUT_SECONDS: Final = 20.0
AGENTMAIL_KEY_FILE_ENV: Final = "NEXUS_AGENTMAIL_KEY_FILE"
AGENTMAIL_KEY_FILE_NAME: Final = "secrets/agentmail-nexus.txt"
AGENTMAIL_RAMP_LIMITS: Final = {
    "first_hour": 3,
    "first_day": 5,
    "first_week": 10,
    "per_day": 100,
}
AGENTMAIL_RAMP_NOTE: Final = (
    "A new AgentMail mailbox can email 3 different recipients in the first hour, "
    "5 in the first day, and 10 in the first week. After that it can send up to "
    "100 emails a day."
)
MASKED_SECRET: Final = "••••••••"
_EMAIL_PATTERN = re.compile(r"^[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+$")
_TAG_PATTERN = re.compile(r"<[^>]+>")
_SCRIPT_PATTERN = re.compile(r"<(script|style)\b[^>]*>.*?</\1>", re.IGNORECASE | re.DOTALL)


class AgentMailError(EmailSendError):
    """AgentMail rejected a request or could not be reached."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        code: str | None = None,
        retry_after: int | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.retry_after = retry_after


class AgentMailRateLimitError(AgentMailError):
    """AgentMail returned 429 or a send limit error. Never retry in a loop."""


def _default_key_paths() -> list[Path]:
    service_dir = Path(__file__).resolve().parent
    backend_root = service_dir.parents[1]
    repo_root = backend_root.parent
    return [
        Path.cwd() / AGENTMAIL_KEY_FILE_NAME,
        repo_root / AGENTMAIL_KEY_FILE_NAME,
        backend_root / AGENTMAIL_KEY_FILE_NAME,
    ]


def agentmail_api_key() -> str:
    """Return the shared AgentMail key from the env or the local fallback file."""
    env_key = (os.environ.get("AGENTMAIL_API_KEY") or "").strip()
    if env_key:
        return env_key
    override = os.environ.get(AGENTMAIL_KEY_FILE_ENV)
    if override is not None:
        paths = [Path(override)] if override.strip() else []
    else:
        paths = _default_key_paths()
    for path in paths:
        try:
            raw = path.read_text(encoding="utf-8")
        except OSError:
            continue
        for line in raw.splitlines():
            candidate = line.strip()
            if candidate and not candidate.startswith("#"):
                return candidate
    return ""


def agentmail_configured() -> bool:
    return bool(agentmail_api_key())


def mask_secret(raw: str) -> str:
    cleaned = (raw or "").strip()
    if len(cleaned) < 12:
        return MASKED_SECRET
    return f"{cleaned[:4]}…{cleaned[-4:]}"


def ramp_limits() -> dict[str, int]:
    return dict(AGENTMAIL_RAMP_LIMITS)


def _inbox_path(suffix: str = "") -> str:
    inbox = quote(AGENTMAIL_INBOX_ID, safe="@")
    return f"/inboxes/{inbox}{suffix}"


def _message_path(message_id: str, suffix: str = "") -> str:
    return _inbox_path(f"/messages/{quote(str(message_id), safe='')}{suffix}")


def _thread_path(thread_id: str) -> str:
    return _inbox_path(f"/threads/{quote(str(thread_id), safe='')}")


def parse_address(value: Any) -> tuple[str, str]:
    """Return (display name, lower-case address) from one address string."""
    raw = str(value or "").strip()
    if not raw:
        return "", ""
    name, address = parseaddr(raw)
    cleaned_address = (address or raw).strip().lower()
    if not _EMAIL_PATTERN.match(cleaned_address):
        # Some providers return a bare address with odd punctuation.
        match = re.search(r"[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+", raw)
        cleaned_address = match.group(0).lower() if match else ""
    cleaned_name = " ".join((name or "").split())
    if cleaned_name == cleaned_address:
        cleaned_name = ""
    return cleaned_name, cleaned_address


def parse_address_list(value: Any) -> list[tuple[str, str]]:
    if value is None:
        return []
    if isinstance(value, str):
        parts = [part.strip() for part in value.split(",") if part.strip()]
    elif isinstance(value, (list, tuple)):
        parts = [str(part).strip() for part in value if str(part).strip()]
    else:
        parts = [str(value).strip()]
    parsed: list[tuple[str, str]] = []
    for part in parts:
        name, address = parse_address(part)
        if address:
            parsed.append((name, address))
    return parsed


def html_to_text(raw: str, limit: int = 20000) -> str:
    text = _SCRIPT_PATTERN.sub(" ", raw or "")
    text = re.sub(r"<br\s*/?>|</p>|</div>|</li>|</tr>", "\n", text, flags=re.IGNORECASE)
    text = _TAG_PATTERN.sub(" ", text)
    text = html.unescape(text).replace("\x00", "")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n\s*\n+", "\n\n", text)
    return text.strip()[:limit]


def message_body(message: dict[str, Any], *, limit: int = 20000) -> str:
    """Return plain text for a message, preferring the new reply content."""
    for key in ("extracted_text", "text"):
        value = message.get(key)
        if isinstance(value, str) and value.strip():
            return value.replace("\x00", "").strip()[:limit]
    for key in ("extracted_html", "html"):
        value = message.get(key)
        if isinstance(value, str) and value.strip():
            converted = html_to_text(value, limit=limit)
            if converted:
                return converted
    preview = message.get("preview")
    if isinstance(preview, str):
        return preview.replace("\x00", "").strip()[:limit]
    return ""


def _redact(value: str, api_key: str) -> str:
    cleaned = " ".join((value or "").split())
    if api_key:
        cleaned = cleaned.replace(api_key, "[redacted]")
    return cleaned[:600]


def _error_detail(response: httpx.Response, api_key: str) -> tuple[str, str]:
    """Return (plain detail, stable error code) from an AgentMail error body."""
    try:
        body = response.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        return _redact(response.text or "", api_key), ""
    code = str(body.get("code") or "").strip()
    message = body.get("message") or body.get("detail") or body.get("name") or ""
    fix = body.get("fix") or ""
    errors = body.get("errors")
    if not message and errors:
        message = str(errors)
    detail = str(message or "").strip()
    if fix and str(fix).strip():
        detail = f"{detail} {str(fix).strip()}".strip()
    return _redact(detail, api_key), code


def _retry_after(response: httpx.Response) -> int | None:
    raw = response.headers.get("Retry-After") or response.headers.get("retry-after")
    if not raw:
        return None
    try:
        return max(0, int(float(str(raw).strip())))
    except (TypeError, ValueError):
        return None


def _rate_limit_message(detail: str, retry_after: int | None) -> str:
    message = f"AgentMail's send limit is reached. {AGENTMAIL_RAMP_NOTE}"
    if detail:
        message = f"{message} AgentMail said: {detail}"
    if retry_after is not None:
        message = f"{message} Try again after {retry_after} seconds."
    return message


def _request(
    method: str,
    path: str,
    *,
    api_key: str,
    json: dict[str, Any] | None = None,
    params: dict[str, Any] | None = None,
    timeout: float = AGENTMAIL_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    url = f"{AGENTMAIL_API_BASE}{path}"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Accept": "application/json",
    }
    if json is not None:
        headers["Content-Type"] = "application/json"
    wait = max(1.0, min(float(timeout), 60.0))
    try:
        response = httpx.request(
            method,
            url,
            headers=headers,
            json=json,
            params=params,
            timeout=wait,
        )
    except httpx.TimeoutException as exc:
        raise AgentMailError(
            "AgentMail did not answer in time. Check the connection and try again."
        ) from exc
    except httpx.HTTPError as exc:
        raise AgentMailError(
            "Could not reach AgentMail. Check the connection and try again."
        ) from exc

    if 200 <= response.status_code < 300:
        try:
            data = response.json()
        except ValueError:
            data = {}
        return data if isinstance(data, dict) else {}

    detail, code = _error_detail(response, api_key)
    retry_after = _retry_after(response)
    if response.status_code == 429 or code in {
        "rate_limit_exceeded",
        "too_many_requests",
        "recipient_limit_exceeded",
    }:
        message = _rate_limit_message(detail, retry_after)
        logger.warning(
            "AgentMail rate limit reached (status=%s, code=%s, retry_after=%s): %s",
            response.status_code,
            code or "rate_limit",
            retry_after,
            detail or "no detail",
        )
        raise AgentMailRateLimitError(
            message,
            status_code=response.status_code,
            code=code or "rate_limit_exceeded",
            retry_after=retry_after,
        )
    if response.status_code in (401, 403):
        suffix = f" {detail}" if detail else ""
        raise AgentMailError(
            f"AgentMail rejected the request ({response.status_code}).{suffix} "
            "Check AGENTMAIL_API_KEY and the mailbox permissions.",
            status_code=response.status_code,
            code=code,
        )
    suffix = f" {detail}" if detail else ""
    logger.warning(
        "AgentMail request failed (status=%s, code=%s): %s",
        response.status_code,
        code or "error",
        detail or "no detail",
    )
    raise AgentMailError(
        f"AgentMail rejected the request ({response.status_code}).{suffix}",
        status_code=response.status_code,
        code=code,
    )


def _require_key(api_key: str | None = None) -> str:
    key = (api_key if api_key is not None else agentmail_api_key()).strip()
    if not key:
        raise AgentMailError(
            "AgentMail is not configured. Set AGENTMAIL_API_KEY on the server."
        )
    return key


def send_message(
    *,
    recipients: list[str],
    subject: str,
    body: str,
    api_key: str | None = None,
    timeout: float = AGENTMAIL_TIMEOUT_SECONDS,
) -> dict[str, str]:
    """Send a new email from the shared TZHHMsites mailbox."""
    key = _require_key(api_key)
    if not recipients:
        raise AgentMailError("Add a recipient before sending.")
    payload = {
        "to": recipients,
        "subject": normalize_email_identity(subject),
        "text": normalize_email_identity(body),
    }
    data = _request(
        "POST",
        _inbox_path("/messages/send"),
        api_key=key,
        json=payload,
        timeout=timeout,
    )
    message_id = str(data.get("message_id") or "").strip()
    thread_id = str(data.get("thread_id") or "").strip()
    if not message_id:
        raise AgentMailError(
            "AgentMail accepted the email but did not return a message id."
        )
    return {"message_id": message_id, "thread_id": thread_id}


def reply_to_message(
    *,
    message_id: str,
    body: str,
    api_key: str | None = None,
    timeout: float = AGENTMAIL_TIMEOUT_SECONDS,
) -> dict[str, str]:
    """Reply in the same AgentMail thread as an inbound message."""
    key = _require_key(api_key)
    if not str(message_id or "").strip():
        raise AgentMailError("The inbound message id is missing.")
    data = _request(
        "POST",
        _message_path(message_id, "/reply"),
        api_key=key,
        json={"text": normalize_email_identity(body)},
        timeout=timeout,
    )
    reply_id = str(data.get("message_id") or "").strip()
    thread_id = str(data.get("thread_id") or "").strip()
    if not reply_id:
        raise AgentMailError(
            "AgentMail accepted the reply but did not return a message id."
        )
    return {"message_id": reply_id, "thread_id": thread_id}


def update_inbox_display_name(
    display_name: str = AGENTMAIL_FROM_NAME,
    *,
    api_key: str | None = None,
    timeout: float = AGENTMAIL_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Set the From display name on the shared inbox. The address stays the same."""
    key = _require_key(api_key)
    return _request(
        "PATCH",
        _inbox_path(),
        api_key=key,
        json={"display_name": display_name},
        timeout=timeout,
    )


def list_messages(
    *,
    limit: int = 50,
    page_token: str | None = None,
    api_key: str | None = None,
    timeout: float = AGENTMAIL_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    key = _require_key(api_key)
    params: dict[str, Any] = {"limit": max(1, min(int(limit), 100))}
    if page_token:
        params["page_token"] = page_token
    data = _request(
        "GET",
        _inbox_path("/messages"),
        api_key=key,
        params=params,
        timeout=timeout,
    )
    messages = data.get("messages")
    return {
        "messages": messages if isinstance(messages, list) else [],
        "next_page_token": data.get("next_page_token"),
        "count": data.get("count"),
    }


def get_message(
    message_id: str,
    *,
    api_key: str | None = None,
    timeout: float = AGENTMAIL_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    key = _require_key(api_key)
    return _request(
        "GET",
        _message_path(message_id),
        api_key=key,
        timeout=timeout,
    )


def list_threads(
    *,
    limit: int = 50,
    page_token: str | None = None,
    api_key: str | None = None,
    timeout: float = AGENTMAIL_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    key = _require_key(api_key)
    params: dict[str, Any] = {"limit": max(1, min(int(limit), 100))}
    if page_token:
        params["page_token"] = page_token
    data = _request(
        "GET",
        _inbox_path("/threads"),
        api_key=key,
        params=params,
        timeout=timeout,
    )
    threads = data.get("threads")
    return {
        "threads": threads if isinstance(threads, list) else [],
        "next_page_token": data.get("next_page_token"),
        "count": data.get("count"),
    }


def get_thread(
    thread_id: str,
    *,
    api_key: str | None = None,
    timeout: float = AGENTMAIL_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    key = _require_key(api_key)
    return _request(
        "GET",
        _thread_path(thread_id),
        api_key=key,
        timeout=timeout,
    )
