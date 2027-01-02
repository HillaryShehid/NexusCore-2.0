"""Accounts, password hashes and signed-in sessions.

Passwords use scrypt with a random salt. Session tokens are random, returned in
the response body and in an HttpOnly cookie, and stored only as SHA-256 hashes
in SQLite. Signing in again with the same valid token reuses that session row.

On a hosted install, the first account claims the existing local-owner data. The
operator's NEXUS_SETUP_TOKEN is checked only when one is configured; with no code
set the first account is created directly, so a bare deploy works.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.services.clock import DEFAULT_TIMEZONE, valid_timezone
from app.db import (
    LOCAL_OWNER_NAME,
    LOCAL_USER_ID,
    USER_NAME_MAX,
    assign_first_admin,
    connect,
    initialize,
    name_from_email,
)
from app.personality import PERSONALITY_MAX

SESSION_COOKIE = "nexus_session"
# 400 days is the longest lifetime Chrome allows for a cookie.
SESSION_DAYS = 400
SESSION_COOKIE_MAX_AGE = SESSION_DAYS * 24 * 60 * 60
# Extend the stored session only when it is near the end, so a busy account
# does not write on every request. This also upgrades an older 30-day row.
SESSION_RENEW_WHEN_DAYS_LEFT = 7
PASSWORD_MIN = 8
PASSWORD_MAX = 200

# The guided tour lives on the account. Zero means the first step has not run.
TOUR_STATUSES = ("not_started", "in_progress", "done")
TOUR_MAX_STEP = 100
ROLE_VALUES = ("builder", "caller", "both")
EMAIL_MAX = 254
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

# scrypt parameters. N=2**14 is the common interactive-login cost.
SCRYPT_N = 2**14
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_DKLEN = 32


class EmailTakenError(ValueError):
    """That email already belongs to an account."""


class InvalidCredentialsError(ValueError):
    """The email or password did not match."""


class WeakPasswordError(ValueError):
    """The password does not meet the minimum rule."""


@dataclass(frozen=True)
class User:
    id: str
    email: str | None
    name: str | None
    created_at: str
    picture: str = ""
    is_admin: int = 0
    personality: str = ""
    tour_status: str = "not_started"
    tour_step: int = 0
    timezone: str = DEFAULT_TIMEZONE
    role: str = ""
    role_prompted: bool = False

    @property
    def display_name(self) -> str:
        stored = (self.name or "").strip()
        return stored or name_from_email(self.email) or LOCAL_OWNER_NAME


def normalize_email(email: str) -> str:
    return email.strip().casefold()


def validate_email(email: str) -> str:
    cleaned = normalize_email(email)
    if not cleaned or len(cleaned) > EMAIL_MAX or not EMAIL_PATTERN.match(cleaned):
        raise ValueError("Enter a valid email address.")
    return cleaned


def validate_name(name: str) -> str:
    """Trim and check a displayed name. Internal spaces are collapsed."""
    cleaned = " ".join(name.split())
    if not cleaned:
        raise ValueError(f"Enter a name between 1 and {USER_NAME_MAX} characters.")
    if len(cleaned) > USER_NAME_MAX:
        raise ValueError(f"Keep the name under {USER_NAME_MAX} characters.")
    return cleaned


def validate_role(role: str) -> str:
    """Accept the three signup roles, case-insensitively."""
    cleaned = (role or "").strip().lower()
    if cleaned not in ROLE_VALUES:
        raise ValueError("Choose Builder, Caller, or Both.")
    return cleaned


def validate_timezone(timezone_name: str) -> str:
    """Store a real IANA timezone name for clock and reminder resolution."""
    cleaned = valid_timezone(timezone_name)
    if not cleaned:
        raise ValueError("Choose a valid timezone name like America/Toronto.")
    return cleaned


def validate_personality(personality: str) -> str:
    """Trim a custom prompt. Empty is valid and means the default."""
    cleaned = personality.strip()
    if len(cleaned) > PERSONALITY_MAX:
        raise ValueError(
            f"Keep the personality under {PERSONALITY_MAX} characters."
        )
    return cleaned


def validate_password(password: str) -> str:
    if len(password) < PASSWORD_MIN:
        raise WeakPasswordError(
            f"Use at least {PASSWORD_MIN} characters for the password."
        )
    if len(password) > PASSWORD_MAX:
        raise WeakPasswordError(f"Keep the password under {PASSWORD_MAX} characters.")
    return password


def _b64(value: bytes) -> str:
    import base64

    return base64.urlsafe_b64encode(value).decode("ascii")


def _unb64(value: str) -> bytes:
    import base64

    return base64.urlsafe_b64decode(value.encode("ascii"))


def hash_password(password: str) -> str:
    validate_password(password)
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=SCRYPT_N,
        r=SCRYPT_R,
        p=SCRYPT_P,
        dklen=SCRYPT_DKLEN,
    )
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${_b64(salt)}${_b64(digest)}"


def verify_password(password: str, encoded: str | None) -> bool:
    if not encoded:
        return False
    try:
        scheme, n, r, p, salt, digest = encoded.split("$", 5)
        if scheme != "scrypt":
            return False
        expected = _unb64(digest)
        actual = hashlib.scrypt(
            password.encode("utf-8"),
            salt=_unb64(salt),
            n=int(n),
            r=int(r),
            p=int(p),
            dklen=len(expected),
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(actual, expected)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()

RECOVERY_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
RECOVERY_GROUPS = 3
RECOVERY_GROUP_SIZE = 4


def normalize_recovery_code(value: str) -> str:
    """Ignore spaces, dashes and case when checking a recovery code."""
    return "".join(ch for ch in (value or "").upper() if ch.isalnum())


def new_recovery_code() -> str:
    groups = [
        "".join(secrets.choice(RECOVERY_ALPHABET) for _ in range(RECOVERY_GROUP_SIZE))
        for _ in range(RECOVERY_GROUPS)
    ]
    return "NEXUS-" + "-".join(groups)


def _recovery_hash(code: str) -> str:
    normalized = normalize_recovery_code(code)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


class UserStore:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        initialize(self.path)
        self.ensure_local_user()

    def _user(self, row) -> User:
        """Map a users row to one account. Callers check for a missing row."""
        return User(
            id=row["id"],
            email=row["email"],
            name=row["name"],
            created_at=row["created_at"],
            picture=str(row["picture"] or ""),
            is_admin=int(row["is_admin"]),
            personality=str(row["personality"] or ""),
            tour_status=str(row["tour_status"] or "not_started"),
            tour_step=int(row["tour_step"] or 0),
            timezone=str(row["timezone"] or DEFAULT_TIMEZONE),
            role=str(row["role"] or ""),
            role_prompted=bool(row["role_prompted"]),
        )

    def ensure_local_user(self) -> None:
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT OR IGNORE INTO users (id, email, password_hash, name, created_at,"
                " role, role_prompted) VALUES (?, NULL, NULL, ?, ?, 'both', 1)",
                (LOCAL_USER_ID, LOCAL_OWNER_NAME, _now()),
            )
            # A brand-new database has no account at schema time. The earliest
            # row (this one) takes the owner flag, and later starts keep it.
            assign_first_admin(connection)
            connection.commit()

    def get_user(self, user_id: str) -> User | None:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT id, email, name, picture, personality, created_at, is_admin,"
                " tour_status, tour_step, timezone, role, role_prompted"
                " FROM users WHERE id = ?",
                (user_id,),
            ).fetchone()
        return self._user(row) if row is not None else None

    def set_name(self, user_id: str, name: str) -> User:
        """Store a new display name and return the updated account."""
        cleaned = validate_name(name)
        with closing(connect(self.path)) as connection:
            connection.execute(
                "UPDATE users SET name = ? WHERE id = ?", (cleaned, user_id)
            )
            connection.commit()
        user = self.get_user(user_id)
        if user is None:
            raise LookupError("The account could not be found.")
        return user

    def set_personality(self, user_id: str, personality: str) -> User:
        """Store a custom prompt. An empty value means the default."""
        cleaned = validate_personality(personality)
        with closing(connect(self.path)) as connection:
            connection.execute(
                "UPDATE users SET personality = ? WHERE id = ?",
                (cleaned, user_id),
            )
            connection.commit()
        user = self.get_user(user_id)
        if user is None:
            raise LookupError("The account could not be found.")
        return user

    def set_role(self, user_id: str, role: str) -> User:
        """Store the signup role and mark the one-time prompt as answered."""
        cleaned = validate_role(role)
        with closing(connect(self.path)) as connection:
            connection.execute(
                "UPDATE users SET role = ?, role_prompted = 1 WHERE id = ?",
                (cleaned, user_id),
            )
            connection.commit()
        user = self.get_user(user_id)
        if user is None:
            raise LookupError("The account could not be found.")
        return user

    def dismiss_role_prompt(self, user_id: str) -> User:
        """Skip the one-time role question without choosing a role."""
        with closing(connect(self.path)) as connection:
            connection.execute(
                "UPDATE users SET role_prompted = 1 WHERE id = ?", (user_id,)
            )
            connection.commit()
        user = self.get_user(user_id)
        if user is None:
            raise LookupError("The account could not be found.")
        return user

    def set_timezone(self, user_id: str, timezone_name: str) -> User:
        """Store the account timezone used for the clock and reminders."""
        cleaned = validate_timezone(timezone_name)
        with closing(connect(self.path)) as connection:
            connection.execute(
                "UPDATE users SET timezone = ? WHERE id = ?",
                (cleaned, user_id),
            )
            connection.commit()
        user = self.get_user(user_id)
        if user is None:
            raise LookupError("The account could not be found.")
        return user

    def set_tour(self, user_id: str, status: str, step: int) -> User:
        """Save the guided-tour place for one account. The step is 1-based."""
        if status not in TOUR_STATUSES:
            raise ValueError("The tour status is not valid.")
        cleaned = int(step)
        if cleaned < 0 or cleaned > TOUR_MAX_STEP:
            raise ValueError(f"Keep the tour step between 0 and {TOUR_MAX_STEP}.")
        with closing(connect(self.path)) as connection:
            connection.execute(
                "UPDATE users SET tour_status = ?, tour_step = ? WHERE id = ?",
                (status, cleaned, user_id),
            )
            connection.commit()
        user = self.get_user(user_id)
        if user is None:
            raise LookupError("The account could not be found.")
        return user

    def count_registered(self) -> int:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT COUNT(*) AS total FROM users WHERE email IS NOT NULL"
            ).fetchone()
        return int(row["total"])

    def sign_up(
        self,
        email: str,
        password: str,
        *,
        claim_local: bool = False,
        role: str | None = None,
    ) -> User:
        normalized = validate_email(email)
        hashed = hash_password(password)
        timestamp = _now()
        chosen_role = validate_role(role) if role else ""
        prompted = 1 if chosen_role else 0

        with closing(connect(self.path)) as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                if connection.execute(
                    "SELECT 1 FROM users WHERE email = ?", (normalized,)
                ).fetchone():
                    raise EmailTakenError("That email already has an account.")

                registered = connection.execute(
                    "SELECT COUNT(*) AS total FROM users WHERE email IS NOT NULL"
                ).fetchone()["total"]
                local = connection.execute(
                    "SELECT id, email FROM users WHERE id = ?", (LOCAL_USER_ID,)
                ).fetchone()

                if (
                    claim_local
                    and int(registered) == 0
                    and local is not None
                    and local["email"] is None
                ):
                    connection.execute(
                        "UPDATE users SET email = ?, password_hash = ?, role = ?,"
                        " role_prompted = ? WHERE id = ?",
                        (normalized, hashed, chosen_role, prompted, LOCAL_USER_ID),
                    )
                    user_id = LOCAL_USER_ID
                else:
                    user_id = uuid4().hex
                    connection.execute(
                        "INSERT INTO users (id, email, password_hash, name, created_at,"
                        " role, role_prompted) VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (
                            user_id,
                            normalized,
                            hashed,
                            name_from_email(normalized),
                            timestamp,
                            chosen_role,
                            prompted,
                        ),
                    )
                connection.commit()
            except BaseException:
                connection.rollback()
                raise

        user = self.get_user(user_id)
        if user is None:  # pragma: no cover - the insert just succeeded
            raise RuntimeError("The account could not be read after saving.")
        return user

    def google_user(
        self,
        email: str,
        name: str = "",
        picture: str = "",
        *,
        claim_local: bool = False,
    ) -> User:
        """Find the account for a Google email, or create it.

        A new account takes its name and picture from Google. The first hosted
        Google sign-in claims the existing local-owner data the same way the
        first email sign-up does. An existing account keeps its own name.
        """
        normalized = validate_email(email)
        cleaned_name = " ".join((name or "").split())[:USER_NAME_MAX]
        cleaned_picture = (picture or "").strip()[:2048]
        timestamp = _now()
        with closing(connect(self.path)) as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                row = connection.execute(
                    "SELECT id, name, picture FROM users WHERE email = ?",
                    (normalized,),
                ).fetchone()
                if row is not None:
                    updates: list[str] = []
                    params: list[Any] = []
                    if cleaned_name and not (row["name"] or "").strip():
                        updates.append("name = ?")
                        params.append(cleaned_name)
                    if cleaned_picture and not (row["picture"] or "").strip():
                        updates.append("picture = ?")
                        params.append(cleaned_picture)
                    if updates:
                        params.append(row["id"])
                        connection.execute(
                            f"UPDATE users SET {', '.join(updates)} WHERE id = ?",
                            tuple(params),
                        )
                    connection.commit()
                    user_id = row["id"]
                else:
                    registered = connection.execute(
                        "SELECT COUNT(*) AS total FROM users WHERE email IS NOT NULL"
                    ).fetchone()["total"]
                    local = connection.execute(
                        "SELECT id, email, name FROM users WHERE id = ?",
                        (LOCAL_USER_ID,),
                    ).fetchone()
                    fallback_name = (
                        cleaned_name
                        or name_from_email(normalized)
                        or LOCAL_OWNER_NAME
                    )
                    if (
                        claim_local
                        and int(registered) == 0
                        and local is not None
                        and local["email"] is None
                    ):
                        connection.execute(
                            "UPDATE users SET email = ?, name = ?, picture = ?,"
                            " role = 'both', role_prompted = 1 WHERE id = ?",
                            (
                                normalized,
                                cleaned_name
                                or (local["name"] or "").strip()
                                or fallback_name,
                                cleaned_picture,
                                LOCAL_USER_ID,
                            ),
                        )
                        user_id = LOCAL_USER_ID
                    else:
                        user_id = uuid4().hex
                        connection.execute(
                            "INSERT INTO users (id, email, password_hash, name,"
                            " picture, created_at, role, role_prompted)"
                            " VALUES (?, ?, NULL, ?, ?, ?, '', 0)",
                            (
                                user_id,
                                normalized,
                                fallback_name,
                                cleaned_picture,
                                timestamp,
                            ),
                        )
                    connection.commit()
            except BaseException:
                connection.rollback()
                raise

        user = self.get_user(user_id)
        if user is None:  # pragma: no cover - the insert just succeeded
            raise RuntimeError("The account could not be read after saving.")
        return user

    def sign_in(self, email: str, password: str) -> User:
        normalized = normalize_email(email)
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT id, email, password_hash, name, picture, personality, created_at,"
                " is_admin, tour_status, tour_step, timezone, role, role_prompted"
                " FROM users WHERE email = ?",
                (normalized,),
            ).fetchone()
        if row is None or not verify_password(password, row["password_hash"]):
            raise InvalidCredentialsError("The email or password is incorrect.")
        return self._user(row)

    def create_session(
        self,
        user_id: str,
        days: int = SESSION_DAYS,
        *,
        existing_token: str | None = None,
    ) -> str:
        """Return a session token, reusing one this device already holds.

        A repeated sign-in from the same browser sends its token. Reusing that
        row keeps one session per device instead of one row per tap. The expiry
        is renewed to the same long window a new cookie would get.
        """
        now = datetime.now(timezone.utc)
        now_text = now.isoformat(timespec="seconds")
        expires = (now + timedelta(days=max(1, days))).isoformat(timespec="seconds")
        with closing(connect(self.path)) as connection:
            try:
                # One short transaction. If Turso rolls it back as an idle
                # stream, the adapter replays it on a fresh stream, and the
                # failure always leaves no open transaction behind.
                connection.execute("BEGIN IMMEDIATE")
                connection.execute(
                    "DELETE FROM sessions WHERE expires_at <= ?",
                    (now_text,),
                )
                if existing_token:
                    existing = connection.execute(
                        "SELECT user_id FROM sessions WHERE token_hash = ?",
                        (_token_hash(existing_token),),
                    ).fetchone()
                    if existing is not None and existing["user_id"] == user_id:
                        connection.execute(
                            "UPDATE sessions SET expires_at = ? WHERE token_hash = ?",
                            (expires, _token_hash(existing_token)),
                        )
                        connection.commit()
                        return existing_token

                token = secrets.token_urlsafe(32)
                connection.execute(
                    "INSERT INTO sessions (token_hash, user_id, created_at, expires_at)"
                    " VALUES (?, ?, ?, ?)",
                    (
                        _token_hash(token),
                        user_id,
                        now_text,
                        expires,
                    ),
                )
                connection.commit()
            except BaseException:
                connection.rollback()
                raise
        return token

    def user_for_token_with_renewal(self, token: str) -> tuple[User | None, bool]:
        """Return the user and whether the stored expiry is due to slide.

        The expiry is already in the lookup row, so a normal request does not
        need a second UPDATE round trip just to discover nothing changed.
        """
        if not token:
            return None, False
        now_dt = datetime.now(timezone.utc)
        now = now_dt.isoformat(timespec="seconds")
        threshold = (
            now_dt + timedelta(days=max(0, SESSION_DAYS - SESSION_RENEW_WHEN_DAYS_LEFT))
        ).isoformat(timespec="seconds")
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT u.id, u.email, u.name, u.picture, u.personality, u.is_admin,"
                " u.created_at, u.tour_status, u.tour_step, u.timezone, u.role,"
                " u.role_prompted, s.expires_at"
                " FROM sessions s JOIN users u ON u.id = s.user_id"
                " WHERE s.token_hash = ?",
                (_token_hash(token),),
            ).fetchone()
            if row is None:
                return None, False
            if row["expires_at"] <= now:
                connection.execute(
                    "DELETE FROM sessions WHERE token_hash = ?", (_token_hash(token),)
                )
                connection.commit()
                return None, False
        return self._user(row), row["expires_at"] <= threshold

    def user_for_token(self, token: str) -> User | None:
        user, _ = self.user_for_token_with_renewal(token)
        return user

    def renew_session(self, token: str, days: int = SESSION_DAYS) -> bool:
        """Slide a valid session expiry forward without changing its token."""
        if not token:
            return False
        now = datetime.now(timezone.utc)
        now_text = now.isoformat(timespec="seconds")
        window = max(1, days)
        expires = (now + timedelta(days=window)).isoformat(timespec="seconds")
        threshold = (
            now + timedelta(days=max(0, window - SESSION_RENEW_WHEN_DAYS_LEFT))
        ).isoformat(timespec="seconds")
        with closing(connect(self.path)) as connection:
            cursor = connection.execute(
                "UPDATE sessions SET expires_at = ?"
                " WHERE token_hash = ? AND expires_at > ? AND expires_at <= ?",
                (expires, _token_hash(token), now_text, threshold),
            )
            connection.commit()
        return int(cursor.rowcount or 0) > 0

    def delete_session(self, token: str) -> None:
        if not token:
            return
        with closing(connect(self.path)) as connection:
            connection.execute(
                "DELETE FROM sessions WHERE token_hash = ?", (_token_hash(token),)
            )
            connection.commit()

    # ------------------------------------------------------- account recovery
    def recovery_status(self, user_id: str) -> bool:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT 1 AS found FROM account_recovery WHERE user_id = ?",
                (user_id,),
            ).fetchone()
        return row is not None

    def create_recovery_code(self, user_id: str) -> str:
        """Create or replace the one recovery code for this account."""
        code = new_recovery_code()
        stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT id FROM users WHERE id = ?", (user_id,)
            ).fetchone()
            if row is None:
                raise LookupError("That account does not exist.")
            connection.execute(
                "INSERT INTO account_recovery (user_id, code_hash, created_at,"
                " updated_at) VALUES (?, ?, ?, ?)"
                " ON CONFLICT(user_id) DO UPDATE SET"
                " code_hash = excluded.code_hash, updated_at = excluded.updated_at",
                (user_id, _recovery_hash(code), stamp, stamp),
            )
            connection.commit()
        return code

    def recover_account(self, email: str, code: str, new_password: str) -> None:
        """Set a new password with the saved recovery code. The code works once."""
        validate_password(new_password)
        normalized_email = normalize_email(email)
        candidate = normalize_recovery_code(code)
        if not normalized_email or not candidate:
            raise InvalidCredentialsError(
                "The email or recovery code is incorrect."
            )
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT r.user_id, r.code_hash FROM account_recovery r"
                " JOIN users u ON u.id = r.user_id WHERE u.email = ?",
                (normalized_email,),
            ).fetchone()
            if row is None or not hmac.compare_digest(
                _recovery_hash(code), str(row["code_hash"] or "")
            ):
                raise InvalidCredentialsError(
                    "The email or recovery code is incorrect."
                )
            hashed = hash_password(new_password)
            stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
            try:
                connection.execute(
                    "UPDATE users SET password_hash = ? WHERE id = ?",
                    (hashed, row["user_id"]),
                )
                connection.execute(
                    "DELETE FROM account_recovery WHERE user_id = ?",
                    (row["user_id"],),
                )
                connection.execute(
                    "DELETE FROM sessions WHERE user_id = ?", (row["user_id"],)
                )
                connection.commit()
            except BaseException:
                connection.rollback()
                raise
