"""Database storage foundation.

A local SQLite file is the default. When both TURSO_DATABASE_URL and
TURSO_AUTH_TOKEN are set, the same schema and queries run against Turso's remote
libSQL database instead. There is no silent fallback: a broken Turso setting
raises a clear error.

Older single-person databases are upgraded in place. Their rows belong to the
local owner, and the first account claims that owner.
"""

from __future__ import annotations

import sqlite3
import threading
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.core.config import settings
from app.libsql_adapter import DatabaseUnavailable, connect_remote

LOCAL_USER_ID = "local-owner"
_INIT_LOCK = threading.RLock()
_INITIALIZED: set[str] = set()

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    email TEXT UNIQUE,
    password_hash TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_sessions_user
    ON sessions (user_id);

CREATE TABLE IF NOT EXISTS conversations (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL DEFAULT 'local-owner',
    title TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content TEXT NOT NULL,
    source TEXT,
    unread INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_messages_conversation
    ON messages (conversation_id, id);

CREATE TABLE IF NOT EXISTS memories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL DEFAULT 'local-owner',
    fact TEXT NOT NULL,
    normalized TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (user_id, normalized)
);

CREATE TABLE IF NOT EXISTS reminders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL DEFAULT 'local-owner',
    conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    text TEXT NOT NULL,
    timezone TEXT NOT NULL,
    due_at TEXT NOT NULL,
    created_at TEXT NOT NULL,
    fired_at TEXT,
    message_id INTEGER,
    cancelled_at TEXT
);

CREATE TABLE IF NOT EXISTS push_subscriptions (
    endpoint TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    p256dh TEXT NOT NULL,
    auth TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_push_subscriptions_user
    ON push_subscriptions (user_id);

CREATE TABLE IF NOT EXISTS provider_key_pools (
    user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    payload BLOB NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS app_settings (
    name TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""


@dataclass(frozen=True)
class DatabaseStatus:
    backend: str
    connected: bool
    detail: str | None = None


def _turso_settings() -> tuple[str, str]:
    return (
        (settings.turso_database_url or "").strip(),
        (settings.turso_auth_token or "").strip(),
    )


def _remote_configured() -> bool:
    url, token = _turso_settings()
    return bool(url or token)


def _safe_detail(exc: BaseException, token: str) -> str:
    message = str(exc).strip() or "No detail was returned."
    if token:
        message = message.replace(token, "[redacted]")
    return message


def database_backend() -> str:
    return "turso" if _remote_configured() else "local"


def registered_account_count() -> int:
    """How many people have created an account. The local-owner row is not one."""
    with closing(connect(settings.database_path)) as connection:
        row = connection.execute(
            "SELECT COUNT(*) AS total FROM users WHERE email IS NOT NULL"
        ).fetchone()
    return int(row["total"])


def _remote_connection() -> Any:
    url, token = _turso_settings()
    if not url or not token:
        raise DatabaseUnavailable(
            "Turso is only partly configured. Set both TURSO_DATABASE_URL and "
            "TURSO_AUTH_TOKEN, or set neither to use the local database."
        )
    if url.startswith("turso://"):
        raise DatabaseUnavailable(
            "This build uses a libSQL database. Create the Turso database without "
            "--tursodb and use its libsql:// URL."
        )
    return connect_remote(url, token)


def connect(path: str | Path) -> Any:
    """Open the configured database. A Turso setting never falls back to disk."""
    if _remote_configured():
        return _remote_connection()

    connection = sqlite3.connect(Path(path), timeout=10.0)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def _columns(connection: Any, table: str) -> set[str]:
    return {row["name"] for row in connection.execute(f"PRAGMA table_info({table})")}


def _rebuild_memories(connection: Any) -> None:
    """Give every older memory a user and a per-user uniqueness rule.

    The old table had UNIQUE(normalized), so two people could not remember the
    same sentence. Rebuilding is the only way SQLite can remove a table-level
    constraint. Existing rows go to the local owner.
    """
    connection.execute("ALTER TABLE memories RENAME TO memories_legacy")
    connection.execute(
        """
        CREATE TABLE memories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL DEFAULT 'local-owner',
            fact TEXT NOT NULL,
            normalized TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE (user_id, normalized)
        )
        """
    )
    connection.execute(
        "INSERT INTO memories (user_id, fact, normalized, created_at, updated_at)"
        " SELECT ?, fact, normalized, created_at, updated_at FROM memories_legacy",
        (LOCAL_USER_ID,),
    )
    connection.execute("DROP TABLE memories_legacy")


def initialize(path: str | Path) -> None:
    """Create or upgrade the configured database.

    Local SQLite keeps its previous behaviour and checks on every store start.
    A remote schema is created once per process to avoid repeated round trips.
    """
    if not _remote_configured():
        with _INIT_LOCK:
            _initialize(path)
        return

    url, _ = _turso_settings()
    key = f"turso:{url}"
    with _INIT_LOCK:
        if key in _INITIALIZED:
            return
        _initialize(path)
        _INITIALIZED.add(key)


def _initialize(path: str | Path) -> None:
    if not _remote_configured():
        database = Path(path)
        database.parent.mkdir(parents=True, exist_ok=True)

    with closing(connect(path)) as connection:
        connection.executescript(SCHEMA)

        # Older databases were created before unread messages existed. Adding
        # the column here keeps their conversations and messages intact.
        if "unread" not in _columns(connection, "messages"):
            connection.execute(
                "ALTER TABLE messages ADD COLUMN unread INTEGER NOT NULL DEFAULT 0"
            )

        if "user_id" not in _columns(connection, "conversations"):
            connection.execute(
                "ALTER TABLE conversations ADD COLUMN user_id TEXT NOT NULL"
                f" DEFAULT '{LOCAL_USER_ID}'"
            )
        if "user_id" not in _columns(connection, "reminders"):
            connection.execute(
                "ALTER TABLE reminders ADD COLUMN user_id TEXT NOT NULL"
                f" DEFAULT '{LOCAL_USER_ID}'"
            )

        # The CREATE TABLE above leaves an older memories table untouched, and
        # its UNIQUE(normalized) would be cross-user. Rebuild only that case.
        if "user_id" not in _columns(connection, "memories"):
            _rebuild_memories(connection)

        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_conversations_user"
            " ON conversations (user_id, updated_at)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_memories_user"
            " ON memories (user_id, updated_at)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_reminders_user_due"
            " ON reminders (user_id, fired_at, due_at)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_reminders_due"
            " ON reminders (fired_at, due_at)"
        )
        connection.commit()


def database_health() -> DatabaseStatus:
    """Report the selected backend without ever using the local file as a fallback."""
    url, token = _turso_settings()
    if not url and not token:
        return DatabaseStatus(backend="local", connected=True)

    if not url or not token:
        return DatabaseStatus(
            backend="turso",
            connected=False,
            detail=(
                "Turso is only partly configured. Set both TURSO_DATABASE_URL and "
                "TURSO_AUTH_TOKEN."
            ),
        )

    try:
        with closing(connect(settings.database_path)) as connection:
            connection.execute("SELECT 1").fetchone()
    except DatabaseUnavailable as exc:
        return DatabaseStatus(backend="turso", connected=False, detail=str(exc))
    except Exception as exc:  # noqa: BLE001 - health must return a useful answer
        return DatabaseStatus(
            backend="turso",
            connected=False,
            detail="Turso database is not reachable. " + _safe_detail(exc, token),
        )
    return DatabaseStatus(backend="turso", connected=True)
