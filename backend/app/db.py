"""SQLite storage foundation.

Conversation, memory, reminder and account state must survive a restart, so
everything is written to a real database file rather than kept in memory.

Older single-person databases are upgraded in place. Their rows belong to the
local owner, and the first account claims that owner.
"""

from __future__ import annotations

import sqlite3
import threading
from contextlib import closing
from pathlib import Path

LOCAL_USER_ID = "local-owner"
_INIT_LOCK = threading.RLock()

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
"""


def connect(path: str | Path) -> sqlite3.Connection:
    connection = sqlite3.connect(Path(path), timeout=10.0)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def _columns(connection: sqlite3.Connection, table: str) -> set[str]:
    return {row["name"] for row in connection.execute(f"PRAGMA table_info({table})")}


def _rebuild_memories(connection: sqlite3.Connection) -> None:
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
    """Create or upgrade the database once, even if stores start together."""
    with _INIT_LOCK:
        _initialize(path)


def _initialize(path: str | Path) -> None:
    database = Path(path)
    database.parent.mkdir(parents=True, exist_ok=True)
    with closing(connect(database)) as connection:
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
