"""Account backup export and restore.

This backs up one person's private workspace: conversations and messages,
memories, reminders, pastes, personal notes and goals. It never includes
passwords, sessions, API keys, provider keys or other accounts. A restore
replaces only the signed-in account's rows in those tables, inside one
transaction, and refuses a file that belongs to another account.

Only local SQLite queries are used, so the same code works with Turso.
"""

from __future__ import annotations

from collections.abc import Mapping
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.db import connect, initialize

BACKUP_FORMAT = "nexuscore-account-backup"
BACKUP_VERSION = 1

TABLES = (
    "conversations",
    "messages",
    "memories",
    "reminders",
    "pastes",
    "personal_notes",
    "goals",
)


class BackupError(ValueError):
    """The backup file is damaged or does not belong to this account."""


def _stamp(now: datetime | None = None) -> str:
    value = now or datetime.now(timezone.utc)
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat(timespec="seconds")


def _rows(connection: Any, sql: str, params: tuple[Any, ...]) -> list[dict[str, Any]]:
    return [dict(row) for row in connection.execute(sql, params).fetchall()]


def _section(data: Mapping[str, Any], name: str) -> list[Mapping[str, Any]]:
    value = data.get(name)
    if not isinstance(value, list) or any(not isinstance(item, Mapping) for item in value):
        raise BackupError(
            f"This backup file is damaged: the {name.replace('_', ' ')} section is missing or not a list."
        )
    return value


_MISSING = object()


def _text(
    row: Mapping[str, Any],
    key: str,
    section: str,
    *,
    nullable: bool = False,
    non_empty: bool = False,
) -> str | None:
    value = row.get(key, _MISSING)
    if value is _MISSING:
        raise BackupError(
            f"This backup file is damaged: one {section} row is missing {key}."
        )
    if value is None:
        if nullable:
            return None
        raise BackupError(
            f"This backup file is damaged: one {section} row has no {key}."
        )
    if not isinstance(value, str):
        raise BackupError(
            f"This backup file is damaged: one {section} row has an invalid {key}."
        )
    if non_empty and not value.strip():
        raise BackupError(
            f"This backup file is damaged: one {section} row has an empty {key}."
        )
    return value


def _int(
    row: Mapping[str, Any],
    key: str,
    section: str,
    *,
    nullable: bool = False,
    default: int | None = None,
) -> int | None:
    value = row.get(key, _MISSING)
    if value is _MISSING:
        if default is not None:
            return default
        if nullable:
            return None
        raise BackupError(
            f"This backup file is damaged: one {section} row is missing {key}."
        )
    if value is None:
        if nullable:
            return None
        raise BackupError(
            f"This backup file is damaged: one {section} row has no {key}."
        )
    if isinstance(value, bool) or not isinstance(value, int):
        raise BackupError(
            f"This backup file is damaged: one {section} row has an invalid {key}."
        )
    return value


class BackupStore:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        initialize(self.path)

    def export_account(
        self, user_id: str, *, now: datetime | None = None
    ) -> dict[str, Any]:
        with closing(connect(self.path)) as connection:
            conversations = _rows(
                connection,
                "SELECT id, title, created_at, updated_at"
                " FROM conversations WHERE user_id = ?"
                " ORDER BY created_at ASC, id ASC",
                (user_id,),
            )
            messages = _rows(
                connection,
                "SELECT m.id, m.conversation_id, m.role, m.content, m.source,"
                " m.unread, m.paste_id, m.created_at"
                " FROM messages m JOIN conversations c ON c.id = m.conversation_id"
                " WHERE c.user_id = ? ORDER BY m.id ASC",
                (user_id,),
            )
            memories = _rows(
                connection,
                "SELECT fact, normalized, created_at, updated_at"
                " FROM memories WHERE user_id = ? ORDER BY id ASC",
                (user_id,),
            )
            reminders = _rows(
                connection,
                "SELECT conversation_id, text, timezone, due_at, created_at,"
                " fired_at, message_id, cancelled_at"
                " FROM reminders WHERE user_id = ? ORDER BY id ASC",
                (user_id,),
            )
            pastes = _rows(
                connection,
                "SELECT id, title, note, body, source, created_at, updated_at"
                " FROM pastes WHERE user_id = ? ORDER BY id ASC",
                (user_id,),
            )
            personal_notes = _rows(
                connection,
                "SELECT id, title, body, created_at, updated_at"
                " FROM personal_notes WHERE user_id = ? ORDER BY id ASC",
                (user_id,),
            )
            goals = _rows(
                connection,
                "SELECT id, title, target_date, done, created_at, updated_at"
                " FROM goals WHERE user_id = ? ORDER BY id ASC",
                (user_id,),
            )
        return {
            "format": BACKUP_FORMAT,
            "version": BACKUP_VERSION,
            "account_id": user_id,
            "exported_at": _stamp(now),
            "data": {
                "conversations": conversations,
                "messages": messages,
                "memories": memories,
                "reminders": reminders,
                "pastes": pastes,
                "personal_notes": personal_notes,
                "goals": goals,
            },
        }

    def restore_account(
        self, user_id: str, backup: Mapping[str, Any]
    ) -> dict[str, Any]:
        if not isinstance(backup, Mapping):
            raise BackupError("This file is not a NexusCore account backup.")
        if backup.get("format") != BACKUP_FORMAT:
            raise BackupError("This file is not a NexusCore account backup.")
        if backup.get("version") != BACKUP_VERSION:
            raise BackupError("This backup was made by a different version of NexusCore.")
        if str(backup.get("account_id") or "") != user_id:
            raise BackupError(
                "This backup belongs to a different account. Sign in to that account to restore it."
            )
        data = backup.get("data")
        if not isinstance(data, Mapping):
            raise BackupError("This backup file is missing its data.")

        # Validate everything before touching the database, so a damaged file
        # never leaves a half-restored account behind.
        conversations: list[dict[str, Any]] = []
        conversation_ids: set[str] = set()
        for row in _section(data, "conversations"):
            cid = _text(row, "id", "conversation", non_empty=True)
            assert cid is not None
            if cid in conversation_ids:
                raise BackupError(
                    "This backup file is damaged: it lists the same conversation twice."
                )
            conversation_ids.add(cid)
            conversations.append(
                {
                    "id": cid,
                    "title": _text(row, "title", "conversation") or "",
                    "created_at": _text(row, "created_at", "conversation", non_empty=True),
                    "updated_at": _text(row, "updated_at", "conversation", non_empty=True),
                }
            )

        messages: list[dict[str, Any]] = []
        for row in _section(data, "messages"):
            conversation_id = _text(
                row, "conversation_id", "message", non_empty=True
            )
            if conversation_id not in conversation_ids:
                raise BackupError(
                    "This backup file is damaged: a message points to a conversation that is not in the file."
                )
            role = _text(row, "role", "message", non_empty=True)
            if role not in ("user", "assistant"):
                raise BackupError(
                    "This backup file is damaged: a message has an unknown role."
                )
            old_id = _int(row, "id", "message", nullable=True)
            messages.append(
                {
                    "old_id": old_id,
                    "conversation_id": conversation_id,
                    "role": role,
                    "content": _text(row, "content", "message") or "",
                    "source": _text(row, "source", "message", nullable=True),
                    "unread": _int(row, "unread", "message", default=0) or 0,
                    "paste_id": _text(row, "paste_id", "message", nullable=True),
                    "created_at": _text(row, "created_at", "message", non_empty=True),
                }
            )

        memories: list[dict[str, Any]] = []
        for row in _section(data, "memories"):
            memories.append(
                {
                    "fact": _text(row, "fact", "memory") or "",
                    "normalized": _text(row, "normalized", "memory") or "",
                    "created_at": _text(row, "created_at", "memory", non_empty=True),
                    "updated_at": _text(row, "updated_at", "memory", non_empty=True),
                }
            )

        reminders: list[dict[str, Any]] = []
        for row in _section(data, "reminders"):
            conversation_id = _text(
                row, "conversation_id", "reminder", non_empty=True
            )
            if conversation_id not in conversation_ids:
                raise BackupError(
                    "This backup file is damaged: a reminder points to a conversation that is not in the file."
                )
            reminders.append(
                {
                    "conversation_id": conversation_id,
                    "text": _text(row, "text", "reminder") or "",
                    "timezone": _text(row, "timezone", "reminder") or "UTC",
                    "due_at": _text(row, "due_at", "reminder", non_empty=True),
                    "created_at": _text(row, "created_at", "reminder", non_empty=True),
                    "fired_at": _text(row, "fired_at", "reminder", nullable=True),
                    "message_id": _int(row, "message_id", "reminder", nullable=True),
                    "cancelled_at": _text(
                        row, "cancelled_at", "reminder", nullable=True
                    ),
                }
            )

        pastes: list[dict[str, Any]] = []
        for row in _section(data, "pastes"):
            pastes.append(
                {
                    "id": _text(row, "id", "paste", non_empty=True),
                    "title": _text(row, "title", "paste") or "",
                    "note": _text(row, "note", "paste", nullable=True) or "",
                    "body": _text(row, "body", "paste") or "",
                    "source": _text(row, "source", "paste", nullable=True) or "manual",
                    "created_at": _text(row, "created_at", "paste", non_empty=True),
                    "updated_at": _text(row, "updated_at", "paste", non_empty=True),
                }
            )

        notes: list[dict[str, Any]] = []
        for row in _section(data, "personal_notes"):
            notes.append(
                {
                    "id": _text(row, "id", "note", non_empty=True),
                    "title": _text(row, "title", "note") or "",
                    "body": _text(row, "body", "note", nullable=True) or "",
                    "created_at": _text(row, "created_at", "note", non_empty=True),
                    "updated_at": _text(row, "updated_at", "note", non_empty=True),
                }
            )

        goals: list[dict[str, Any]] = []
        for row in _section(data, "goals"):
            done = _int(row, "done", "goal", default=0) or 0
            goals.append(
                {
                    "id": _text(row, "id", "goal", non_empty=True),
                    "title": _text(row, "title", "goal") or "",
                    "target_date": _text(row, "target_date", "goal", nullable=True),
                    "done": 1 if done else 0,
                    "created_at": _text(row, "created_at", "goal", non_empty=True),
                    "updated_at": _text(row, "updated_at", "goal", non_empty=True),
                }
            )

        counts = {
            "conversations": len(conversations),
            "messages": len(messages),
            "memories": len(memories),
            "reminders": len(reminders),
            "pastes": len(pastes),
            "personal_notes": len(notes),
            "goals": len(goals),
        }

        with closing(connect(self.path)) as connection:
            try:
                # Replace only this account's rows in the backed-up tables.
                connection.execute(
                    "DELETE FROM messages WHERE conversation_id IN"
                    " (SELECT id FROM conversations WHERE user_id = ?)",
                    (user_id,),
                )
                for table in (
                    "reminders",
                    "memories",
                    "pastes",
                    "personal_notes",
                    "goals",
                    "conversations",
                ):
                    connection.execute(
                        f"DELETE FROM {table} WHERE user_id = ?", (user_id,)
                    )

                for item in conversations:
                    connection.execute(
                        "INSERT INTO conversations"
                        " (id, user_id, title, created_at, updated_at)"
                        " VALUES (?, ?, ?, ?, ?)",
                        (
                            item["id"],
                            user_id,
                            item["title"],
                            item["created_at"],
                            item["updated_at"],
                        ),
                    )

                message_ids: dict[int, int] = {}
                for item in messages:
                    cursor = connection.execute(
                        "INSERT INTO messages"
                        " (conversation_id, role, content, source, unread,"
                        "  paste_id, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (
                            item["conversation_id"],
                            item["role"],
                            item["content"],
                            item["source"],
                            item["unread"],
                            item["paste_id"],
                            item["created_at"],
                        ),
                    )
                    if item["old_id"] is not None and cursor.lastrowid is not None:
                        message_ids[int(item["old_id"])] = int(cursor.lastrowid)

                for item in memories:
                    connection.execute(
                        "INSERT INTO memories"
                        " (user_id, fact, normalized, created_at, updated_at)"
                        " VALUES (?, ?, ?, ?, ?)",
                        (
                            user_id,
                            item["fact"],
                            item["normalized"],
                            item["created_at"],
                            item["updated_at"],
                        ),
                    )

                for item in reminders:
                    old_message = item["message_id"]
                    new_message = (
                        message_ids.get(int(old_message))
                        if old_message is not None
                        else None
                    )
                    connection.execute(
                        "INSERT INTO reminders"
                        " (user_id, conversation_id, text, timezone, due_at,"
                        "  created_at, fired_at, message_id, cancelled_at)"
                        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            user_id,
                            item["conversation_id"],
                            item["text"],
                            item["timezone"],
                            item["due_at"],
                            item["created_at"],
                            item["fired_at"],
                            new_message,
                            item["cancelled_at"],
                        ),
                    )

                for item in pastes:
                    connection.execute(
                        "INSERT INTO pastes"
                        " (id, user_id, title, note, body, source, created_at, updated_at)"
                        " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            item["id"],
                            user_id,
                            item["title"],
                            item["note"],
                            item["body"],
                            item["source"],
                            item["created_at"],
                            item["updated_at"],
                        ),
                    )

                for item in notes:
                    connection.execute(
                        "INSERT INTO personal_notes"
                        " (id, user_id, title, body, created_at, updated_at)"
                        " VALUES (?, ?, ?, ?, ?, ?)",
                        (
                            item["id"],
                            user_id,
                            item["title"],
                            item["body"],
                            item["created_at"],
                            item["updated_at"],
                        ),
                    )

                for item in goals:
                    connection.execute(
                        "INSERT INTO goals"
                        " (id, user_id, title, target_date, done, created_at, updated_at)"
                        " VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (
                            item["id"],
                            user_id,
                            item["title"],
                            item["target_date"],
                            item["done"],
                            item["created_at"],
                            item["updated_at"],
                        ),
                    )

                connection.commit()
            except BaseException as exc:
                connection.rollback()
                if isinstance(exc, (BackupError, KeyboardInterrupt, SystemExit)):
                    raise
                raise BackupError(
                    "This backup could not be restored. Nothing was changed."
                ) from exc

        return {
            "account_id": user_id,
            "restored_at": _stamp(),
            "replaced_existing": True,
            "counts": counts,
        }
