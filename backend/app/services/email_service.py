"""Email writing prompts, response parsing and real Resend delivery.

Drafting uses the existing NexusRoute/provider gateway. The account's persona
(playful by default) stays in the system prompt, while these drafting rules make
the email itself plain, professional and ready to review. Sending only happens
when the browser calls the send endpoint for the current, approved draft.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from typing import Any, Final

import httpx

RESEND_SEND_URL: Final = "https://api.resend.com/emails"
RESEND_TIMEOUT_SECONDS: Final = 20.0
DRAFT_TEXT_LIMIT: Final = 20000
SUBJECT_LIMIT: Final = 300
RECIPIENT_LIMIT: Final = 500
MEMORY_MARKER = re.compile(r"\[\[\s*remember:.*?\]\]", re.IGNORECASE | re.DOTALL)

EMAIL_WRITING_RULES: Final = (
    "You are drafting an email for the owner to review before it is sent. "
    "You write the actual email, not a chat reply. The email must be plain, "
    "professional, clear and concise. Use ordinary business English, a normal "
    "greeting and sign-off, and short paragraphs. Do not use jokes, slang, emoji, "
    "markdown, headings, hype or hard selling. Do not mention Nexus, AI or these "
    "rules inside the email. Never invent names, numbers, dates, links or email "
    "addresses that the owner did not provide. If the owner did not give a "
    "recipient address, leave \"to\" empty. Leave placeholders only when the owner "
    "must fill a detail; do not guess it. "
    "Return ONLY a JSON object with the keys \"to\", \"subject\" and \"body\". "
    "All three values must be strings. \"body\" is plain text and may contain "
    "line breaks. Do not include code fences, commentary or any memory markers. "
    "Your playful Nexus personality belongs in chat, never in the email itself."
)


class EmailSendError(RuntimeError):
    """Resend did not accept or could not send the email."""


def draft_prompt(instruction: str) -> str:
    return (
        "Write a new email for the owner to review.\n"
        f"Owner's instruction:\n{instruction.strip()}\n\n"
        "Return only the JSON object described in the drafting rules."
    )


def revise_prompt(current: Mapping[str, str], change: str) -> str:
    payload = json.dumps(
        {
            "to": current.get("to", ""),
            "subject": current.get("subject", ""),
            "body": current.get("body", ""),
        },
        ensure_ascii=False,
    )
    return (
        "Here is the current draft, including any edits from the owner:\n"
        f"{payload}\n\n"
        f"Owner's requested change:\n{change.strip()}\n\n"
        "Apply the change to the current draft and return the complete updated "
        "email as the same JSON object. Keep every part the owner did not ask to "
        "change."
    )


def regenerate_prompt(instruction: str) -> str:
    return (
        "Rewrite the email from scratch using the owner's original instruction. "
        "Do not reuse or copy an earlier draft.\n"
        f"Owner's original instruction:\n{instruction.strip()}\n\n"
        "Return only the JSON object described in the drafting rules."
    )


def _strip_memory_markers(text: str) -> str:
    return MEMORY_MARKER.sub("", text or "").strip()


def _clean_short(value: Any, limit: int) -> str:
    if value is None:
        return ""
    cleaned = " ".join(_strip_memory_markers(str(value)).split())
    return cleaned[:limit]


def _clean_body(value: Any, limit: int = DRAFT_TEXT_LIMIT) -> str:
    if value is None:
        return ""
    cleaned = str(value).replace("\r\n", "\n").replace("\r", "\n")
    cleaned = _strip_memory_markers(cleaned).strip()
    return cleaned[:limit]


def _pick(data: Mapping[str, Any], *names: str) -> Any:
    lowered = {str(key).strip().lower(): value for key, value in data.items()}
    for name in names:
        if name in lowered:
            return lowered[name]
    return None


def extract_json_object(text: str) -> dict[str, Any] | None:
    raw = (text or "").strip()
    if not raw:
        return None
    fenced = re.sub(r"^```(?:json)?\s*", "", raw, flags=re.IGNORECASE)
    fenced = re.sub(r"\s*```$", "", fenced)
    candidates = [fenced]
    first = raw.find("{")
    last = raw.rfind("}")
    if first != -1 and last > first:
        candidates.append(raw[first : last + 1])
    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
        except (ValueError, TypeError):
            continue
        if isinstance(parsed, dict):
            return parsed
    return None


def _parse_headers(text: str) -> tuple[str, str, str]:
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    to = ""
    subject = ""
    index = 0
    while index < min(len(lines), 4):
        match = re.match(r"^\s*(to|subject)\s*:\s*(.*)$", lines[index], re.IGNORECASE)
        if match is None:
            break
        if match.group(1).lower() == "to":
            to = match.group(2).strip()[:RECIPIENT_LIMIT]
        else:
            subject = _clean_short(match.group(2), SUBJECT_LIMIT)
        index += 1
    body = "\n".join(lines[index:]).strip()
    return to, subject, body


def _subject_from_instruction(instruction: str) -> str:
    cleaned = " ".join((instruction or "").split()).rstrip(".!?")
    if not cleaned:
        return "Draft email"
    if len(cleaned) > 70:
        cut = cleaned[:70]
        cleaned = cut.rsplit(" ", 1)[0].rstrip(" ,;:-") + "…"
    cleaned = cleaned[:SUBJECT_LIMIT]
    return cleaned[:1].upper() + cleaned[1:]


def parse_draft(
    text: str,
    *,
    instruction: str = "",
    current: Mapping[str, str] | None = None,
    regenerate: bool = False,
) -> dict[str, str]:
    """Turn model output into To, Subject and Body.

    JSON is preferred. A plain-text reply with To/Subject headers still works,
    and a revision keeps fields the model left out so edits are never lost.
    """
    raw = (text or "").strip()
    fallback = {} if regenerate or current is None else current
    fallback_to = str(fallback.get("to") or "")
    fallback_subject = str(fallback.get("subject") or "")
    fallback_body = str(fallback.get("body") or "")

    parsed = extract_json_object(raw)
    if parsed is not None:
        to = _clean_short(_pick(parsed, "to", "recipient"), RECIPIENT_LIMIT)
        subject = _clean_short(_pick(parsed, "subject"), SUBJECT_LIMIT)
        body = _clean_body(_pick(parsed, "body", "text"))
        if to or subject or body:
            return {
                "to": to or fallback_to,
                "subject": subject
                or fallback_subject
                or _subject_from_instruction(instruction),
                "body": body or fallback_body or _clean_body(raw),
            }

    cleaned = _strip_memory_markers(raw)
    header_to, header_subject, rest = _parse_headers(cleaned)
    body = _clean_body(rest) or _clean_body(cleaned)
    return {
        "to": header_to or fallback_to,
        "subject": header_subject
        or fallback_subject
        or _subject_from_instruction(instruction),
        "body": body or fallback_body,
    }


def format_from(from_name: str, from_email: str) -> str:
    name = " ".join((from_name or "").split())
    return f"{name} <{from_email}>" if name else from_email


def _redact(message: str, api_key: str) -> str:
    cleaned = " ".join((message or "").split())
    if api_key:
        cleaned = cleaned.replace(api_key, "[redacted]")
    return cleaned[:400]


def _resend_detail(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return ""
    if not isinstance(body, dict):
        return ""
    detail = body.get("message") or body.get("error") or body.get("detail")
    if isinstance(detail, dict):
        detail = detail.get("message")
    return str(detail or "").strip()


def send_via_resend(
    account: Mapping[str, Any],
    *,
    recipients: list[str],
    subject: str,
    body: str,
    timeout: float = RESEND_TIMEOUT_SECONDS,
) -> str:
    """Send one approved email through Resend and return its message id."""
    api_key = str(account.get("api_key") or "")
    payload = {
        "from": format_from(
            str(account.get("from_name") or ""), str(account.get("from_email") or "")
        ),
        "to": recipients,
        "subject": subject,
        "text": body,
    }
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    try:
        response = httpx.post(
            RESEND_SEND_URL,
            headers=headers,
            json=payload,
            timeout=max(1.0, min(float(timeout), 60.0)),
        )
    except httpx.TimeoutException as exc:
        raise EmailSendError(
            "Resend did not answer in time. Check your connection and try again."
        ) from exc
    except httpx.HTTPError as exc:
        raise EmailSendError(
            "Could not reach Resend. Check your connection and try again."
        ) from exc

    if not 200 <= response.status_code < 300:
        detail = _redact(_resend_detail(response), api_key)
        suffix = f" {detail}" if detail else ""
        raise EmailSendError(
            f"Resend rejected the email ({response.status_code}).{suffix}"
        )
    try:
        data = response.json()
    except ValueError:
        data = {}
    message_id = data.get("id") if isinstance(data, dict) else None
    return str(message_id).strip() if message_id else ""
