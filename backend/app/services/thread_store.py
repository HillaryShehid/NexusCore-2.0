"""App-wide threads: direct messages and shared team chat.

A thread has a name, a kind, members and messages. The same tables feed the
Messages page and the Team Chat page; the kind decides which page lists it.

A shared thread is readable by every signed-in account. Only its members can
post. A direct thread is visible only to its two members.
"""

from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence
from uuid import uuid4

from app.db import LOCAL_OWNER_NAME, connect, initialize, name_from_email

KINDS = ("direct", "shared")
NAME_LIMIT = 80
BODY_LIMIT = 4000
MEMBER_LIMIT = 50
MESSAGE_LIMIT = 200

SCHEMA = """
CREATE TABLE IF NOT EXISTS team_threads (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('direct', 'shared')),
    created_by TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS team_thread_members (
    thread_id TEXT NOT NULL REFERENCES team_threads(id) ON DELETE CASCADE,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    last_read_message_id INTEGER NOT NULL DEFAULT 0,
    joined_at TEXT NOT NULL,
    PRIMARY KEY (thread_id, user_id)
);

CREATE TABLE IF NOT EXISTS team_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    thread_id TEXT NOT NULL REFERENCES team_threads(id) ON DELETE CASCADE,
    author_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    body TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_team_messages_thread
    ON team_messages (thread_id, id);

CREATE INDEX IF NOT EXISTS idx_team_thread_members_user
    ON team_thread_members (user_id);

CREATE INDEX IF NOT EXISTS idx_team_threads_updated
    ON team_threads (updated_at);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _clean_name(value: str) -> str:
    cleaned = " ".join((value or "").split())
    if not cleaned:
        raise ValueError("Give the thread a name.")
    if len(cleaned) > NAME_LIMIT:
        raise ValueError(f"Keep the thread name under {NAME_LIMIT} characters.")
    return cleaned


def _clean_body(value: str) -> str:
    cleaned = (value or "").strip()
    if not cleaned:
        raise ValueError("Write a message first.")
    if len(cleaned) > BODY_LIMIT:
        raise ValueError(f"Keep a message under {BODY_LIMIT} characters.")
    return cleaned


def _display_name(name: str | None, email: str | None) -> str:
    stored = (name or "").strip()
    return stored or name_from_email(email) or LOCAL_OWNER_NAME


def _member(row: Any, creator_id: str) -> dict[str, Any]:
    return {
        "id": row["id"],
        "display_name": _display_name(row["name"], row["email"]),
        "email": row["email"],
        "role": "owner" if row["id"] == creator_id else "member",
        "joined_at": row["joined_at"],
    }


class ThreadStore:
    """SQLite or Turso storage for threads, members and messages."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        initialize(self.path)
        with closing(connect(self.path)) as connection:
            connection.executescript(SCHEMA)
            connection.commit()

    # ---------------------------------------------------------------- threads

    def create_thread(
        self,
        *,
        name: str,
        kind: str,
        creator_id: str,
        member_emails: Sequence[str] = (),
    ) -> dict[str, Any]:
        cleaned_name = _clean_name(name)
        if kind not in KINDS:
            raise ValueError("Choose direct or shared for the thread kind.")

        emails: list[str] = []
        for raw in member_emails:
            email = (raw or "").strip().casefold()
            if email and email not in emails:
                emails.append(email)
        if len(emails) > MEMBER_LIMIT:
            raise ValueError(f"Invite no more than {MEMBER_LIMIT} accounts.")
        if kind == "direct" and len(emails) != 1:
            raise ValueError("A direct message needs exactly one invited account.")

        timestamp = _now()
        thread_id = uuid4().hex
        with closing(connect(self.path)) as connection:
            invited: list[tuple[str, str | None, str]] = []
            for email in emails:
                row = connection.execute(
                    "SELECT id, name, email FROM users WHERE email = ?", (email,)
                ).fetchone()
                if row is None:
                    raise ValueError(f"No account uses {email}.")
                if row["id"] == creator_id:
                    raise ValueError("You are already in this thread.")
                if any(item[0] == row["id"] for item in invited):
                    raise ValueError("That account is invited twice.")
                invited.append((row["id"], row["name"], row["email"]))

            connection.execute(
                "INSERT INTO team_threads"
                " (id, name, kind, created_by, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (thread_id, cleaned_name, kind, creator_id, timestamp, timestamp),
            )
            connection.execute(
                "INSERT INTO team_thread_members"
                " (thread_id, user_id, last_read_message_id, joined_at)"
                " VALUES (?, ?, 0, ?)",
                (thread_id, creator_id, timestamp),
            )
            for user_id, _, _ in invited:
                connection.execute(
                    "INSERT INTO team_thread_members"
                    " (thread_id, user_id, last_read_message_id, joined_at)"
                    " VALUES (?, ?, 0, ?)",
                    (thread_id, user_id, timestamp),
                )
            connection.commit()

        return self.get_thread(thread_id, creator_id)

    def list_threads(
        self, viewer_id: str, kind: str | None = None
    ) -> list[dict[str, Any]]:
        if kind is not None and kind not in KINDS:
            raise ValueError("Choose direct or shared for the thread kind.")

        clauses = ["(tm.user_id IS NOT NULL OR t.kind = 'shared')"]
        parameters: list[Any] = [viewer_id]
        if kind is not None:
            clauses.append("t.kind = ?")
            parameters.append(kind)

        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT t.*, tm.user_id AS viewer_membership"
                " FROM team_threads t"
                " LEFT JOIN team_thread_members tm"
                "  ON tm.thread_id = t.id AND tm.user_id = ?"
                f" WHERE {' AND '.join(clauses)}"
                " ORDER BY t.updated_at DESC, t.rowid DESC LIMIT 100",
                tuple(parameters),
            ).fetchall()
            return [self._summary(connection, row, viewer_id) for row in rows]

    def get_thread(self, thread_id: str, viewer_id: str) -> dict[str, Any]:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT t.*, tm.user_id AS viewer_membership"
                " FROM team_threads t"
                " LEFT JOIN team_thread_members tm"
                "  ON tm.thread_id = t.id AND tm.user_id = ?"
                " WHERE t.id = ?",
                (viewer_id, thread_id),
            ).fetchone()
            if row is None:
                raise LookupError("Thread not found.")
            if row["kind"] == "direct" and row["viewer_membership"] is None:
                raise PermissionError("You are not a member of this thread.")

            summary = self._summary(connection, row, viewer_id)
            messages = connection.execute(
                "SELECT m.id, m.author_id, m.body, m.created_at, u.name, u.email"
                " FROM team_messages m JOIN users u ON u.id = m.author_id"
                " WHERE m.thread_id = ? ORDER BY m.id DESC LIMIT ?",
                (thread_id, MESSAGE_LIMIT),
            ).fetchall()

        summary["messages"] = [
            {
                "id": message["id"],
                "author_id": message["author_id"],
                "author_name": _display_name(message["name"], message["email"]),
                "body": message["body"],
                "created_at": message["created_at"],
            }
            for message in reversed(messages)
        ]
        return summary

    def _summary(
        self, connection: Any, row: Any, viewer_id: str
    ) -> dict[str, Any]:
        members_rows = connection.execute(
            "SELECT u.id, u.name, u.email, tm.joined_at FROM team_thread_members tm"
            " JOIN users u ON u.id = tm.user_id"
            " WHERE tm.thread_id = ? ORDER BY tm.joined_at, u.id",
            (row["id"],),
        ).fetchall()
        members = [_member(member, row["created_by"]) for member in members_rows]
        members.sort(
            key=lambda member: (
                member["id"] != row["created_by"],
                member["display_name"].casefold(),
            )
        )

        last = connection.execute(
            "SELECT m.id, m.author_id, m.body, m.created_at, u.name, u.email"
            " FROM team_messages m JOIN users u ON u.id = m.author_id"
            " WHERE m.thread_id = ? ORDER BY m.id DESC LIMIT 1",
            (row["id"],),
        ).fetchone()

        is_member = row["viewer_membership"] is not None
        unread = 0
        if is_member:
            unread = connection.execute(
                "SELECT COUNT(*) FROM team_messages"
                " WHERE thread_id = ? AND id > ("
                "  SELECT last_read_message_id FROM team_thread_members"
                "  WHERE thread_id = ? AND user_id = ?"
                " ) AND author_id != ?",
                (row["id"], row["id"], viewer_id, viewer_id),
            ).fetchone()[0]

        return {
            "id": row["id"],
            "name": row["name"],
            "kind": row["kind"],
            "created_by": row["created_by"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "members": members,
            "message_count": connection.execute(
                "SELECT COUNT(*) FROM team_messages WHERE thread_id = ?",
                (row["id"],),
            ).fetchone()[0],
            "unread_count": int(unread or 0),
            "is_member": is_member,
            "last_message": (
                {
                    "id": last["id"],
                    "author_id": last["author_id"],
                    "author_name": _display_name(last["name"], last["email"]),
                    "body": last["body"],
                    "created_at": last["created_at"],
                }
                if last is not None
                else None
            ),
        }

    # --------------------------------------------------------------- messages

    def send_message(
        self, thread_id: str, author_id: str, body: str
    ) -> dict[str, Any]:
        cleaned = _clean_body(body)
        timestamp = _now()
        with closing(connect(self.path)) as connection:
            thread = connection.execute(
                "SELECT id FROM team_threads WHERE id = ?", (thread_id,)
            ).fetchone()
            if thread is None:
                raise LookupError("Thread not found.")
            membership = connection.execute(
                "SELECT 1 FROM team_thread_members"
                " WHERE thread_id = ? AND user_id = ?",
                (thread_id, author_id),
            ).fetchone()
            if membership is None:
                raise PermissionError("You are not a member of this thread.")

            cursor = connection.execute(
                "INSERT INTO team_messages (thread_id, author_id, body, created_at)"
                " VALUES (?, ?, ?, ?)",
                (thread_id, author_id, cleaned, timestamp),
            )
            message_id = int(cursor.lastrowid or 0)
            connection.execute(
                "UPDATE team_threads SET updated_at = ? WHERE id = ?",
                (timestamp, thread_id),
            )
            # A person never has an unread copy of what they just wrote.
            connection.execute(
                "UPDATE team_thread_members SET last_read_message_id = ?"
                " WHERE thread_id = ? AND user_id = ?",
                (message_id, thread_id, author_id),
            )
            connection.commit()
            author = connection.execute(
                "SELECT name, email FROM users WHERE id = ?", (author_id,)
            ).fetchone()

        return {
            "id": message_id,
            "author_id": author_id,
            "author_name": _display_name(
                author["name"] if author else None,
                author["email"] if author else None,
            ),
            "body": cleaned,
            "created_at": timestamp,
        }

    def add_member(
        self, thread_id: str, actor_id: str, email: str
    ) -> dict[str, str]:
        normalized = (email or "").strip().casefold()
        if not normalized:
            raise ValueError("Write the email of the account to invite.")

        with closing(connect(self.path)) as connection:
            thread = connection.execute(
                "SELECT id, kind, created_by FROM team_threads WHERE id = ?",
                (thread_id,),
            ).fetchone()
            if thread is None:
                raise LookupError("Thread not found.")
            membership = connection.execute(
                "SELECT 1 FROM team_thread_members"
                " WHERE thread_id = ? AND user_id = ?",
                (thread_id, actor_id),
            ).fetchone()
            if membership is None:
                raise PermissionError("You are not a member of this thread.")

            account = connection.execute(
                "SELECT id, name, email FROM users WHERE email = ?", (normalized,)
            ).fetchone()
            if account is None:
                raise ValueError(f"No account uses {normalized}.")
            if connection.execute(
                "SELECT 1 FROM team_thread_members"
                " WHERE thread_id = ? AND user_id = ?",
                (thread_id, account["id"]),
            ).fetchone():
                raise ValueError("That account is already in this thread.")
            if thread["kind"] == "direct" and connection.execute(
                "SELECT COUNT(*) FROM team_thread_members WHERE thread_id = ?",
                (thread_id,),
            ).fetchone()[0] >= 2:
                raise ValueError("A direct message can have only two members.")

            joined_at = _now()
            connection.execute(
                "INSERT INTO team_thread_members"
                " (thread_id, user_id, last_read_message_id, joined_at)"
                " VALUES (?, ?, 0, ?)",
                (thread_id, account["id"], joined_at),
            )
            connection.commit()
        return {
            "id": account["id"],
            "display_name": _display_name(account["name"], account["email"]),
            "email": account["email"],
            "role": "owner" if account["id"] == thread["created_by"] else "member",
            "joined_at": joined_at,
        }

    def mark_read(self, thread_id: str, viewer_id: str) -> int:
        with closing(connect(self.path)) as connection:
            membership = connection.execute(
                "SELECT 1 FROM team_thread_members"
                " WHERE thread_id = ? AND user_id = ?",
                (thread_id, viewer_id),
            ).fetchone()
            if membership is None:
                raise PermissionError("You are not a member of this thread.")
            latest = connection.execute(
                "SELECT COALESCE(MAX(id), 0) FROM team_messages WHERE thread_id = ?",
                (thread_id,),
            ).fetchone()[0]
            connection.execute(
                "UPDATE team_thread_members SET last_read_message_id = ?"
                " WHERE thread_id = ? AND user_id = ?",
                (latest, thread_id, viewer_id),
            )
            connection.commit()
        return int(latest or 0)

    def members(self, thread_id: str) -> list[dict[str, str]]:
        with closing(connect(self.path)) as connection:
            thread = connection.execute(
                "SELECT created_by FROM team_threads WHERE id = ?", (thread_id,)
            ).fetchone()
            if thread is None:
                raise LookupError("Thread not found.")
            rows = connection.execute(
                "SELECT u.id, u.name, u.email, tm.joined_at FROM team_thread_members tm"
                " JOIN users u ON u.id = tm.user_id"
                " WHERE tm.thread_id = ? ORDER BY tm.joined_at, u.id",
                (thread_id,),
            ).fetchall()
        return [_member(row, thread["created_by"]) for row in rows]

    def remove_member(
        self, thread_id: str, actor_id: str, member_id: str
    ) -> None:
        """Remove a member. The creator stays; anyone else may leave."""
        with closing(connect(self.path)) as connection:
            thread = connection.execute(
                "SELECT created_by FROM team_threads WHERE id = ?", (thread_id,)
            ).fetchone()
            if thread is None:
                raise LookupError("Thread not found.")
            membership = connection.execute(
                "SELECT 1 FROM team_thread_members"
                " WHERE thread_id = ? AND user_id = ?",
                (thread_id, actor_id),
            ).fetchone()
            if membership is None:
                raise PermissionError("You are not a member of this thread.")
            target = connection.execute(
                "SELECT 1 FROM team_thread_members"
                " WHERE thread_id = ? AND user_id = ?",
                (thread_id, member_id),
            ).fetchone()
            if target is None:
                raise LookupError("That account is not a member of this thread.")
            if member_id == thread["created_by"]:
                raise ValueError("The thread creator cannot be removed.")

            connection.execute(
                "DELETE FROM team_thread_members"
                " WHERE thread_id = ? AND user_id = ?",
                (thread_id, member_id),
            )
            connection.commit()
