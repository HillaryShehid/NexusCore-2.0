"""The provider-key encryption secret, with a safe generated fallback.

NEXUS_SECRET_KEY stays optional so a bare deploy can start. When it is unset,
one strong random value is created on the first start and persisted:

- in the database when Turso is configured, because a host without a disk
  would lose a file on every restart;
- otherwise in a file under the app data folder.

The environment variable always wins over the stored value. The value itself is
never logged, only the fact that a key was generated and where it lives.
"""

from __future__ import annotations

import logging
import os
import secrets
import threading
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from app import db
from app.core.config import DEFAULT_SECRET_KEY_PATH, settings

logger = logging.getLogger("nexuscore.secret")

SETTING_NAME = "nexus_secret_key"
MIN_SECRET_LENGTH = 16
SOURCE_ENVIRONMENT = "environment"
SOURCE_DATABASE = "database"
SOURCE_FILE = "file"

_lock = threading.RLock()
_resolved: tuple[str, str] | None = None


class SecretKeyError(RuntimeError):
    """The stored or configured secret cannot be used safely."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _file_path() -> Path:
    return Path((settings.secret_key_path or "").strip() or DEFAULT_SECRET_KEY_PATH)


def _clean(value: str | None, origin: str) -> str:
    cleaned = (value or "").strip()
    if cleaned and len(cleaned) < MIN_SECRET_LENGTH:
        raise SecretKeyError(
            f"The encryption secret from {origin} is too short. Use at least "
            f"{MIN_SECRET_LENGTH} characters, or remove it to let Nexus generate one."
        )
    return cleaned


def _read_file(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""
    except OSError as exc:
        raise SecretKeyError(
            f"The stored encryption key file {path} could not be read. Fix its "
            "permissions or restore the file before starting."
        ) from exc


def _write_file(path: Path, value: str) -> None:
    """Create the key file once, with owner-only permissions and no clobbering.

    An empty leftover file holds no key, so replacing it loses nothing and
    keeps a bare host booting after a truncated write.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        blank = path.is_file() and not path.read_text(encoding="utf-8").strip()
        if blank:
            temp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
            temp.write_text(value, encoding="utf-8")
            os.chmod(temp, 0o600)
            os.replace(temp, path)
            return
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return
    except OSError as exc:
        raise SecretKeyError(
            f"The generated encryption key could not be saved to {path}. Set "
            "NEXUSCORE_SECRET_KEY_PATH to a writable folder, or set NEXUS_SECRET_KEY."
        ) from exc
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(value)
    except BaseException:
        path.unlink(missing_ok=True)
        raise


def _turso_configured() -> bool:
    return db.database_backend() == "turso"


def _read_database() -> str:
    with closing(db.connect(settings.database_path)) as connection:
        row = connection.execute(
            "SELECT value FROM app_settings WHERE name = ?", (SETTING_NAME,)
        ).fetchone()
    return "" if row is None else str(row["value"])


def _save_database(value: str) -> str:
    """Store a new value once, then return the value the database holds.

    An INSERT ... DO NOTHING keeps two racing workers from overwriting each
    other with different keys. The loser reads the winner's value. A blank
    stored row holds no key, so it is replaced instead of cached.
    """
    now = _now()
    with closing(db.connect(settings.database_path)) as connection:
        connection.execute(
            "INSERT INTO app_settings (name, value, updated_at) VALUES (?, ?, ?)"
            " ON CONFLICT(name) DO NOTHING",
            (SETTING_NAME, value, now),
        )
        connection.execute(
            "UPDATE app_settings SET value = ?, updated_at = ?"
            " WHERE name = ? AND TRIM(value) = ''",
            (value, now, SETTING_NAME),
        )
        connection.commit()
        row = connection.execute(
            "SELECT value FROM app_settings WHERE name = ?", (SETTING_NAME,)
        ).fetchone()
    return "" if row is None else str(row["value"])


def _store_database(value: str) -> str:
    saved = _clean(_save_database(value), "the database")
    if not saved:
        # A database that accepts a write but returns no key is a real fault.
        # The caller falls back to the key file so the host still boots.
        raise RuntimeError("The database did not keep the encryption key.")
    return saved


def _from_database(file_value: str) -> str:
    db.initialize(settings.database_path)
    stored = _clean(_read_database(), "the database")
    if stored:
        return stored
    # An older install may already have a key file. Adopt it instead of
    # generating a new key, so moving to Turso keeps saved provider keys.
    if file_value:
        return _store_database(file_value)
    generated = secrets.token_urlsafe(48)
    saved = _store_database(generated)
    if saved == generated:
        logger.warning(
            "NEXUS_SECRET_KEY is not set. Generated one and saved it in the "
            "database (app_settings row %s). Set NEXUS_SECRET_KEY to keep it stable.",
            SETTING_NAME,
        )
    return saved


def _from_file(path: Path, file_value: str) -> str:
    if file_value:
        return file_value
    generated = secrets.token_urlsafe(48)
    _write_file(path, generated)
    saved = _clean(_read_file(path), str(path))
    if not saved:
        raise SecretKeyError(
            f"The generated encryption key was not saved to {path}. Set "
            "NEXUSCORE_SECRET_KEY_PATH to a writable folder, or set NEXUS_SECRET_KEY."
        )
    logger.warning(
        "NEXUS_SECRET_KEY is not set. Generated one and saved it to %s. "
        "Set NEXUS_SECRET_KEY to keep it stable across hosts.",
        path,
    )
    return saved


def resolve_secret_key() -> tuple[str, str]:
    """Return the encryption secret and where it came from.

    The environment wins. A stored value is reused so provider keys stay
    readable across restarts. Only a genuine storage failure raises.
    """
    global _resolved
    with _lock:
        if _resolved is not None:
            return _resolved

        configured = _clean(settings.secret_key, "NEXUS_SECRET_KEY")
        if configured:
            _resolved = (configured, SOURCE_ENVIRONMENT)
            return _resolved

        path = _file_path()
        file_value = _clean(_read_file(path), str(path))

        if _turso_configured():
            try:
                value = _from_database(file_value)
            except SecretKeyError:
                raise
            except Exception as exc:  # noqa: BLE001 - a broken host must still boot
                logger.warning(
                    "The database is not available for the app secret (%s). "
                    "Using the key file at %s instead.",
                    exc,
                    path,
                )
            else:
                _resolved = (value, SOURCE_DATABASE)
                return _resolved

        # Local installs, or a remote database that cannot be reached yet.
        _resolved = (_from_file(path, file_value), SOURCE_FILE)
        return _resolved


def reset_cache() -> None:
    """Forget the resolved value. Used by tests that change the environment."""
    global _resolved
    with _lock:
        _resolved = None
