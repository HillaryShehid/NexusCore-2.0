"""Email drafts, send history and the encrypted legacy sending account.

Drafts, sent mail and failed attempts live in the ``emails`` table, one row per
owner account. Shared AgentMail threads live in ``email_threads`` and
``email_messages`` (see ``email_inbox_store.py``).

The old per-user sending account (a Resend API key or SMTP sign-in details)
stays in ``email_accounts`` as an encrypted payload, readable for migration.
New installs send through the one shared AgentMail identity without needing a
row in ``email_accounts``. A plaintext secret is never stored and a stored
secret is never returned to the browser.
"""

from __future__ import annotations

import re
import time
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Final
from uuid import uuid4

from app.db import LOCAL_USER_ID, connect, initialize
from app.services.key_vault import EncryptedKeyCodec, KeyVaultError

EMAIL_STATUSES: Final = ("draft", "sent", "failed")
INSTRUCTION_LIMIT: Final = 2000
RECIPIENT_LIMIT: Final = 500
SUBJECT_LIMIT: Final = 300
BODY_LIMIT: Final = 20000
CHANGE_LIMIT: Final = 1000
FROM_NAME_LIMIT: Final = 80
SEND_CLAIM_TTL_SECONDS: Final = 120.0
SEND_IN_PROGRESS_MESSAGE: Final = (
    "This draft is being sent. Wait for the send to finish, then try again."
)
MASKED_SECRET: Final = "••••••••"
EMAIL_PATTERN = re.compile(r"^[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+$")
_COLUMNS = (
    "id, instruction, recipient, subject, body, status, revision, error,"
    " provider_message_id, thread_id, provider, auto_sent, in_reply_to,"
    " company_id, company_name, created_at, updated_at, sent_at"
)
_RAW_COLUMNS = f"{_COLUMNS}, send_token, send_started_at"


class EmailConflictError(Exception):
    """The email is not in a state that allows the requested action."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _clean_instruction(value: str) -> str:
    cleaned = " ".join((value or "").split())
    if not cleaned:
        raise ValueError("Write a short instruction for the email first.")
    if len(cleaned) > INSTRUCTION_LIMIT:
        raise ValueError(f"Keep the instruction under {INSTRUCTION_LIMIT} characters.")
    return cleaned


def _clean_recipient(value: str) -> str:
    raw = (value or "").replace(";", ",")
    cleaned = ", ".join(part.strip() for part in raw.split(",") if part.strip())
    if len(cleaned) > RECIPIENT_LIMIT:
        raise ValueError(f"Keep the To field under {RECIPIENT_LIMIT} characters.")
    return cleaned


def recipient_list(value: str) -> list[str]:
    """Split the To field and check every address before a real send."""
    parts = [part.strip() for part in (value or "").replace(";", ",").split(",") if part.strip()]
    if not parts:
        raise ValueError("Add a recipient in the To field before sending.")
    if len(parts) > 20:
        raise ValueError("Send to no more than 20 recipients at once.")
    for part in parts:
        if len(part) > 254 or not EMAIL_PATTERN.match(part):
            shown = part[:60]
            raise ValueError(f"“{shown}” is not a valid email address.")
    return parts


def _clean_subject(value: str) -> str:
    cleaned = " ".join((value or "").split())
    if len(cleaned) > SUBJECT_LIMIT:
        raise ValueError(f"Keep the subject under {SUBJECT_LIMIT} characters.")
    return cleaned


def _clean_body(value: str) -> str:
    cleaned = (value or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if len(cleaned) > BODY_LIMIT:
        raise ValueError(f"Keep the email body under {BODY_LIMIT} characters.")
    return cleaned


def _clean_from_name(value: str) -> str:
    cleaned = " ".join((value or "").split())
    if len(cleaned) > FROM_NAME_LIMIT:
        raise ValueError(f"Keep the From name under {FROM_NAME_LIMIT} characters.")
    return cleaned


def _clean_from_email(value: str) -> str:
    cleaned = (value or "").strip()
    if len(cleaned) > 254 or not EMAIL_PATTERN.match(cleaned):
        raise ValueError("Enter a valid From email address, for example you@yourdomain.com.")
    return cleaned


def clean_smtp_target(
    *, host: str, port: int | None, username: str
) -> dict[str, Any]:
    """Check the SMTP address and login name (no secret) before connecting."""
    cleaned_host = (host or "").strip().lower()
    if not cleaned_host:
        raise ValueError("Enter the SMTP server host, for example smtp.example.com.")
    if (
        len(cleaned_host) > 255
        or any(character.isspace() for character in cleaned_host)
        or any(character in cleaned_host for character in "/:\\")
    ):
        raise ValueError("Enter the SMTP host name only, for example smtp.gmail.com.")
    try:
        port_number = 465 if port is None else int(port)
    except (TypeError, ValueError) as exc:
        raise ValueError("Enter the SMTP port as a number between 1 and 65535.") from exc
    if not 1 <= port_number <= 65535:
        raise ValueError("Enter the SMTP port as a number between 1 and 65535.")
    cleaned_username = (username or "").strip()
    if not cleaned_username:
        raise ValueError(
            "Enter the SMTP username. For Gmail, use your full Gmail address."
        )
    if (
        len(cleaned_username) > 320
        or "\n" in cleaned_username
        or "\r" in cleaned_username
    ):
        raise ValueError("Keep the SMTP username under 320 characters and on one line.")
    return {
        "host": cleaned_host,
        "port": port_number,
        "username": cleaned_username,
    }


def clean_smtp_config(
    *,
    host: str,
    port: int | None,
    username: str,
    password: str,
    tls: bool = True,
) -> dict[str, Any]:
    """Validate every SMTP field and return the secret-bearing config."""
    target = clean_smtp_target(host=host, port=port, username=username)
    cleaned_password = (password or "").strip()
    if not cleaned_password:
        raise ValueError("Paste the SMTP password or app password to set up SMTP.")
    if (
        len(cleaned_password) > 4096
        or "\n" in cleaned_password
        or "\r" in cleaned_password
    ):
        raise ValueError("Keep the SMTP password under 4096 characters and on one line.")
    return {**target, "password": cleaned_password, "tls": bool(tls)}


def _send_claim_active(row: Any, now: float | None = None) -> bool:
    token = row["send_token"]
    if not token:
        return False
    started = row["send_started_at"]
    if started is None:
        return True
    current = time.time() if now is None else now
    return float(started) >= current - SEND_CLAIM_TTL_SECONDS


def _row(row: Any) -> dict[str, Any]:
    return {
        "id": row["id"],
        "instruction": row["instruction"],
        "to": row["recipient"],
        "subject": row["subject"],
        "body": row["body"],
        "status": row["status"],
        "revision": int(row["revision"]),
        "error": row["error"],
        "provider_message_id": row["provider_message_id"],
        "thread_id": row["thread_id"],
        "provider": row["provider"] or "",
        "auto_sent": bool(row["auto_sent"]),
        "in_reply_to": row["in_reply_to"],
        "company_id": row["company_id"],
        "company_name": row["company_name"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "sent_at": row["sent_at"],
    }


class EmailStore:
    """Drafts and send history for one account at a time."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        initialize(self.path)

    def create_draft(
        self,
        *,
        instruction: str,
        recipient: str,
        subject: str,
        body: str,
        user_id: str = LOCAL_USER_ID,
        thread_id: str | None = None,
        in_reply_to: str | None = None,
        provider: str = "",
        company_id: str | None = None,
        company_name: str | None = None,
    ) -> dict[str, Any]:
        timestamp = _now()
        email_id = uuid4().hex
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO emails"
                " (id, user_id, instruction, recipient, subject, body, status,"
                "  revision, thread_id, in_reply_to, provider, company_id,"
                "  company_name, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, 'draft', 1, ?, ?, ?, ?, ?, ?, ?)",
                (
                    email_id,
                    user_id,
                    _clean_instruction(instruction),
                    _clean_recipient(recipient),
                    _clean_subject(subject),
                    _clean_body(body),
                    (thread_id or "").strip() or None,
                    (in_reply_to or "").strip() or None,
                    (provider or "").strip()[:40],
                    company_id,
                    company_name,
                    timestamp,
                    timestamp,
                ),
            )
            connection.commit()
        saved = self.get_email(email_id, user_id)
        if saved is None:  # pragma: no cover - the insert just succeeded
            raise RuntimeError("The draft could not be read after saving.")
        return saved

    def record_sent(
        self,
        *,
        instruction: str,
        recipient: str,
        subject: str,
        body: str,
        provider_message_id: str = "",
        thread_id: str | None = None,
        provider: str = "",
        auto_sent: bool = False,
        in_reply_to: str | None = None,
        company_id: str | None = None,
        company_name: str | None = None,
        user_id: str = LOCAL_USER_ID,
    ) -> dict[str, Any]:
        """Insert an already-sent email row, used by Nexus automatic replies."""
        timestamp = _now()
        email_id = uuid4().hex
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO emails"
                " (id, user_id, instruction, recipient, subject, body, status,"
                "  revision, error, provider_message_id, thread_id, provider,"
                "  auto_sent, in_reply_to, company_id, company_name, created_at,"
                "  updated_at, sent_at)"
                " VALUES (?, ?, ?, ?, ?, ?, 'sent', 1, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    email_id,
                    user_id,
                    _clean_instruction(instruction),
                    _clean_recipient(recipient),
                    _clean_subject(subject),
                    _clean_body(body),
                    provider_message_id or None,
                    (thread_id or "").strip() or None,
                    (provider or "").strip()[:40],
                    1 if auto_sent else 0,
                    (in_reply_to or "").strip() or None,
                    company_id,
                    company_name,
                    timestamp,
                    timestamp,
                    timestamp,
                ),
            )
            connection.commit()
        saved = self.get_email(email_id, user_id)
        if saved is None:  # pragma: no cover
            raise RuntimeError("The sent email could not be read after saving.")
        return saved

    def record_failed(
        self,
        *,
        instruction: str,
        recipient: str,
        subject: str,
        body: str,
        error: str,
        thread_id: str | None = None,
        provider: str = "",
        auto_sent: bool = False,
        in_reply_to: str | None = None,
        company_id: str | None = None,
        company_name: str | None = None,
        user_id: str = LOCAL_USER_ID,
    ) -> dict[str, Any]:
        """Insert a failed automatic attempt so the Email page shows its error."""
        timestamp = _now()
        email_id = uuid4().hex
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO emails"
                " (id, user_id, instruction, recipient, subject, body, status,"
                "  revision, error, thread_id, provider, auto_sent, in_reply_to,"
                "  company_id, company_name, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, 'failed', 1, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    email_id,
                    user_id,
                    _clean_instruction(instruction),
                    _clean_recipient(recipient),
                    _clean_subject(subject),
                    _clean_body(body),
                    (error or "The email could not be sent.")[:1000],
                    (thread_id or "").strip() or None,
                    (provider or "").strip()[:40],
                    1 if auto_sent else 0,
                    (in_reply_to or "").strip() or None,
                    company_id,
                    company_name,
                    timestamp,
                    timestamp,
                ),
            )
            connection.commit()
        saved = self.get_email(email_id, user_id)
        if saved is None:  # pragma: no cover
            raise RuntimeError("The failed email could not be read after saving.")
        return saved

    def _get_raw(self, email_id: str, user_id: str) -> Any:
        with closing(connect(self.path)) as connection:
            return connection.execute(
                f"SELECT {_RAW_COLUMNS} FROM emails WHERE id = ? AND user_id = ?",
                (email_id, user_id),
            ).fetchone()

    def get_email(
        self, email_id: str, user_id: str = LOCAL_USER_ID
    ) -> dict[str, Any] | None:
        raw = self._get_raw(email_id, user_id)
        return _row(raw) if raw is not None else None

    def list_emails(
        self, user_id: str = LOCAL_USER_ID, limit: int = 100
    ) -> list[dict[str, Any]]:
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                f"SELECT {_COLUMNS} FROM emails WHERE user_id = ?"
                " ORDER BY updated_at DESC, rowid DESC LIMIT ?",
                (user_id, max(1, min(limit, 200))),
            ).fetchall()
        return [_row(row) for row in rows]

    def update_draft(
        self,
        email_id: str,
        user_id: str = LOCAL_USER_ID,
        *,
        to: str | None = None,
        subject: str | None = None,
        body: str | None = None,
        expected_revision: int | None = None,
    ) -> dict[str, Any]:
        raw = self._get_raw(email_id, user_id)
        if raw is None:
            raise LookupError("That email is not in this account.")
        current = _row(raw)
        if current["status"] == "sent":
            raise EmailConflictError("This email was already sent and cannot be changed.")
        if _send_claim_active(raw):
            raise EmailConflictError(SEND_IN_PROGRESS_MESSAGE)
        if expected_revision is not None and int(expected_revision) != current["revision"]:
            raise EmailConflictError(
                "This draft changed. Review the latest version and try again."
            )

        values: dict[str, Any] = {}
        if to is not None:
            values["recipient"] = _clean_recipient(to)
        if subject is not None:
            values["subject"] = _clean_subject(subject)
        if body is not None:
            values["body"] = _clean_body(body)
        if not values:
            raise ValueError("Send at least one field to change.")
        if current["status"] == "failed":
            # Editing a failed attempt turns it back into an editable draft.
            values["status"] = "draft"
            values["error"] = None
        values["revision"] = current["revision"] + 1
        values["updated_at"] = _now()

        assignments = ", ".join(f"{column} = ?" for column in values)
        stale_before = time.time() - SEND_CLAIM_TTL_SECONDS
        with closing(connect(self.path)) as connection:
            cursor = connection.execute(
                f"UPDATE emails SET {assignments}"
                " WHERE id = ? AND user_id = ? AND revision = ?"
                " AND status IN ('draft', 'failed')"
                " AND (send_token IS NULL OR send_started_at IS NULL"
                "      OR send_started_at < ?)",
                (*values.values(), email_id, user_id, current["revision"], stale_before),
            )
            connection.commit()
        if not cursor.rowcount:
            latest = self._get_raw(email_id, user_id)
            if latest is not None and _send_claim_active(latest):
                raise EmailConflictError(SEND_IN_PROGRESS_MESSAGE)
            if latest is not None and latest["status"] == "sent":
                raise EmailConflictError(
                    "This email was already sent and cannot be changed."
                )
            raise EmailConflictError(
                "This draft changed. Review the latest version and try again."
            )
        updated = self.get_email(email_id, user_id)
        if updated is None:  # pragma: no cover - the row was checked above
            raise LookupError("That email is not in this account.")
        return updated

    def claim_for_send(self, email_id: str, user_id: str, revision: int) -> str:
        """Win the right to call the provider for one exact draft revision.

        The conditional UPDATE is the single gate: only one request can hold an
        active token, and a claim cannot move to a newer revision. Edits and
        other sends fail while the token is held. A stale token from a crashed
        worker expires after SEND_CLAIM_TTL_SECONDS.
        """
        token = uuid4().hex
        now = time.time()
        with closing(connect(self.path)) as connection:
            cursor = connection.execute(
                "UPDATE emails SET send_token = ?, send_started_at = ?"
                " WHERE id = ? AND user_id = ? AND revision = ?"
                " AND status IN ('draft', 'failed')"
                " AND (send_token IS NULL OR send_started_at IS NULL"
                "      OR send_started_at < ?)",
                (
                    token,
                    now,
                    email_id,
                    user_id,
                    int(revision),
                    now - SEND_CLAIM_TTL_SECONDS,
                ),
            )
            connection.commit()
        if cursor.rowcount:
            return token
        raw = self._get_raw(email_id, user_id)
        if raw is None:
            raise LookupError("That email is not in this account.")
        if raw["status"] == "sent":
            raise EmailConflictError("This email was already sent.")
        if int(raw["revision"]) != int(revision):
            raise EmailConflictError(
                "The draft changed. Review the latest version before sending."
            )
        if _send_claim_active(raw):
            raise EmailConflictError(
                "This draft is already being sent. Wait for that send to finish."
            )
        raise EmailConflictError("This email cannot be sent right now.")

    def mark_sent(
        self,
        email_id: str,
        user_id: str,
        claim_token: str,
        provider_message_id: str = "",
        *,
        thread_id: str | None = None,
        provider: str | None = None,
        auto_sent: bool | None = None,
        in_reply_to: str | None = None,
        company_id: str | None = None,
        company_name: str | None = None,
    ) -> dict[str, Any]:
        timestamp = _now()
        values: dict[str, Any] = {
            "status": "sent",
            "error": None,
            "provider_message_id": provider_message_id or None,
            "sent_at": timestamp,
            "updated_at": timestamp,
            "send_token": None,
            "send_started_at": None,
        }
        if thread_id is not None:
            values["thread_id"] = (thread_id or "").strip() or None
        if provider is not None:
            values["provider"] = (provider or "").strip()[:40]
        if auto_sent is not None:
            values["auto_sent"] = 1 if auto_sent else 0
        if in_reply_to is not None:
            values["in_reply_to"] = (in_reply_to or "").strip() or None
        if company_id is not None:
            values["company_id"] = company_id or None
        if company_name is not None:
            values["company_name"] = company_name or None
        assignments = ", ".join(f"{column} = ?" for column in values)
        with closing(connect(self.path)) as connection:
            cursor = connection.execute(
                f"UPDATE emails SET {assignments}"
                " WHERE id = ? AND user_id = ? AND send_token = ?"
                " AND status IN ('draft', 'failed')",
                (
                    *values.values(),
                    email_id,
                    user_id,
                    claim_token,
                ),
            )
            connection.commit()
        if not cursor.rowcount:
            raw = self._get_raw(email_id, user_id)
            if raw is None:
                raise LookupError("That email is not in this account.")
            if raw["status"] == "sent":
                raise EmailConflictError("This email was already sent.")
            raise EmailConflictError("The send claim expired before it could finish.")
        saved = self.get_email(email_id, user_id)
        if saved is None:  # pragma: no cover
            raise LookupError("That email is not in this account.")
        return saved

    def mark_failed(
        self,
        email_id: str,
        user_id: str,
        claim_token: str,
        error: str = "",
        *,
        provider: str | None = None,
    ) -> dict[str, Any]:
        with closing(connect(self.path)) as connection:
            if provider is not None:
                cursor = connection.execute(
                    "UPDATE emails SET status = 'failed', error = ?, provider = ?,"
                    " updated_at = ?, send_token = NULL, send_started_at = NULL"
                    " WHERE id = ? AND user_id = ? AND send_token = ?"
                    " AND status IN ('draft', 'failed')",
                    (
                        (error or "The email could not be sent.")[:1000],
                        (provider or "").strip()[:40],
                        _now(),
                        email_id,
                        user_id,
                        claim_token,
                    ),
                )
            else:
                cursor = connection.execute(
                    "UPDATE emails SET status = 'failed', error = ?, updated_at = ?,"
                    " send_token = NULL, send_started_at = NULL"
                    " WHERE id = ? AND user_id = ? AND send_token = ?"
                    " AND status IN ('draft', 'failed')",
                    (
                        (error or "The email could not be sent.")[:1000],
                        _now(),
                        email_id,
                        user_id,
                        claim_token,
                    ),
                )
            connection.commit()
        if not cursor.rowcount:
            raw = self._get_raw(email_id, user_id)
            if raw is None:
                raise LookupError("That email is not in this account.")
            if raw["status"] == "sent":
                raise EmailConflictError("This email was already sent.")
            raise EmailConflictError("The send claim expired before it could finish.")
        saved = self.get_email(email_id, user_id)
        if saved is None:  # pragma: no cover
            raise LookupError("That email is not in this account.")
        return saved


def _mask_key(raw: str) -> str:
    return f"{raw[:4]}…{raw[-4:]}" if len(raw) >= 12 else "••••••••"


class EmailAccountStore:
    """The owner's sending account (Resend or SMTP), encrypted with the server secret."""

    def __init__(self, path: str | Path, secret: str) -> None:
        self.path = Path(path)
        initialize(self.path)
        self.codec = EncryptedKeyCodec(secret)
        if not getattr(self.codec, "encrypted", False):
            raise KeyVaultError("The sending account must be encrypted.")

    def read(self, user_id: str = LOCAL_USER_ID) -> dict[str, Any] | None:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT payload, updated_at FROM email_accounts WHERE user_id = ?",
                (user_id,),
            ).fetchone()
        if row is None:
            return None
        payload = row["payload"]
        if not isinstance(payload, (bytes, bytearray, memoryview)):
            raise KeyVaultError(
                "The stored sending account is not encrypted. It was left untouched."
            )
        try:
            data = self.codec.decode(bytes(payload))
        except KeyVaultError as exc:
            raise KeyVaultError(
                "The sending account could not be decrypted. NEXUS_SECRET_KEY may "
                "have changed. Restore the original secret before starting."
            ) from exc
        if not isinstance(data, dict):
            raise KeyVaultError("The stored sending account is damaged.")
        provider = data.get("provider")
        if provider == "resend":
            if not isinstance(data.get("api_key"), str) or not data["api_key"].strip():
                raise KeyVaultError("The stored sending account is damaged.")
            return {
                "provider": "resend",
                "api_key": data["api_key"].strip(),
                "from_email": str(data.get("from_email") or ""),
                "from_name": str(data.get("from_name") or ""),
                "updated_at": row["updated_at"],
            }
        if provider == "smtp":
            try:
                target = clean_smtp_target(
                    host=data.get("host") if isinstance(data.get("host"), str) else "",
                    port=data.get("port") if isinstance(data.get("port"), int) else None,
                    username=(
                        data.get("username")
                        if isinstance(data.get("username"), str)
                        else ""
                    ),
                )
            except ValueError as exc:
                raise KeyVaultError("The stored sending account is damaged.") from exc
            password = data.get("password")
            tls = data.get("tls")
            if (
                not isinstance(password, str)
                or not password.strip()
                or not isinstance(tls, bool)
            ):
                raise KeyVaultError("The stored sending account is damaged.")
            return {
                "provider": "smtp",
                **target,
                "password": password.strip(),
                "tls": tls,
                "from_email": str(data.get("from_email") or ""),
                "from_name": str(data.get("from_name") or ""),
                "updated_at": row["updated_at"],
            }
        raise KeyVaultError("The stored sending account is damaged.")

    def public(self, user_id: str = LOCAL_USER_ID) -> dict[str, Any]:
        account = self.read(user_id)
        if account is None:
            return {
                "configured": False,
                "provider": "resend",
                "from_email": "",
                "from_name": "",
                "masked_key": "",
                "updated_at": None,
                "host": "",
                "port": 465,
                "username": "",
                "tls": True,
                "password_set": False,
                "masked_password": "",
            }
        if account["provider"] == "smtp":
            return {
                "configured": True,
                "provider": "smtp",
                "from_email": account["from_email"],
                "from_name": account["from_name"],
                "masked_key": "",
                "updated_at": account["updated_at"],
                "host": account["host"],
                "port": account["port"],
                "username": account["username"],
                "tls": account["tls"],
                "password_set": True,
                "masked_password": MASKED_SECRET,
            }
        return {
            "configured": True,
            "provider": "resend",
            "from_email": account["from_email"],
            "from_name": account["from_name"],
            "masked_key": _mask_key(account["api_key"]),
            "updated_at": account["updated_at"],
            "host": "",
            "port": 465,
            "username": "",
            "tls": True,
            "password_set": False,
            "masked_password": "",
        }

    def save(
        self,
        user_id: str = LOCAL_USER_ID,
        *,
        provider: str = "resend",
        api_key: str | None = None,
        from_email: str,
        from_name: str = "",
        host: str | None = None,
        port: int | None = None,
        username: str | None = None,
        password: str | None = None,
        tls: bool = True,
    ) -> dict[str, Any]:
        email = _clean_from_email(from_email)
        name = _clean_from_name(from_name)
        existing = self.read(user_id)
        if provider == "resend":
            raw_key = (api_key or "").strip()
            if raw_key:
                if len(raw_key) < 8 or any(character.isspace() for character in raw_key):
                    raise ValueError("That Resend API key is too short or contains spaces.")
                if not raw_key.startswith("re_"):
                    raise ValueError(
                        "Resend API keys start with re_. Copy the key from Resend → API Keys."
                    )
                key = raw_key
            elif existing is not None and existing["provider"] == "resend":
                key = existing["api_key"]
            else:
                raise ValueError("Paste your Resend API key to set up sending.")
            data: dict[str, Any] = {
                "provider": "resend",
                "api_key": key,
                "from_email": email,
                "from_name": name,
            }
        elif provider == "smtp":
            target = clean_smtp_target(
                host=host or "", port=port, username=username or ""
            )
            raw_password = (password or "").strip()
            # Keep the saved SMTP password only for the same server and login
            # name, so a changed host or username never receives the old secret.
            if (
                not raw_password
                and existing is not None
                and existing["provider"] == "smtp"
                and existing["host"] == target["host"]
                and existing["username"] == target["username"]
            ):
                raw_password = existing["password"]
            config = clean_smtp_config(
                host=target["host"],
                port=target["port"],
                username=target["username"],
                password=raw_password,
                tls=tls,
            )
            data = {
                "provider": "smtp",
                **config,
                "from_email": email,
                "from_name": name,
            }
        else:
            raise ValueError("Choose Resend or SMTP as the sending method.")

        payload = self.codec.encode(data)
        now = _now()
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO email_accounts (user_id, payload, created_at, updated_at)"
                " VALUES (?, ?, ?, ?)"
                " ON CONFLICT(user_id) DO UPDATE SET"
                " payload = excluded.payload, updated_at = excluded.updated_at",
                (user_id, payload, now, now),
            )
            connection.commit()
        return self.public(user_id)

    def remove(self, user_id: str = LOCAL_USER_ID) -> None:
        with closing(connect(self.path)) as connection:
            connection.execute(
                "DELETE FROM email_accounts WHERE user_id = ?", (user_id,)
            )
            connection.commit()
