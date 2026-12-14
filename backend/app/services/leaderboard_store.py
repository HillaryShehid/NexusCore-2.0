"""Real per-account activity counts for the Leaderboard page.

Every number is a count of stored rows. There is no weighted score and no
sample data. The total is the sum of the four visible columns.
"""

from __future__ import annotations

from contextlib import closing
from pathlib import Path
from typing import Any

from app.db import LOCAL_OWNER_NAME, connect, name_from_email
from app.services.thread_store import ThreadStore

PERIODS = ("daily", "weekly", "monthly", "all")
WINDOW_LABELS = {
    "daily": "Today",
    "weekly": "Last 7 days",
    "monthly": "Last 30 days",
    "all": "All time",
}


def _display_name(name: str | None, email: str | None) -> str:
    stored = (name or "").strip()
    return stored or name_from_email(email) or LOCAL_OWNER_NAME


class LeaderboardStore:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        # The leaderboard counts team messages, so make sure those tables exist.
        ThreadStore(self.path)

    def rows(
        self, period: str = "all", offset_minutes: int = 0
    ) -> dict[str, Any]:
        period = (period or "all").strip().lower()
        if period not in PERIODS:
            raise ValueError("Choose daily, weekly, monthly or all.")
        offset = max(-840, min(840, int(offset_minutes)))
        modifier = f"{-offset} minutes"

        with closing(connect(self.path)) as connection:
            dates = connection.execute(
                "SELECT date('now', ?) AS today,"
                " date('now', ?, '-6 days') AS week_start,"
                " date('now', ?, '-29 days') AS month_start",
                (modifier, modifier, modifier),
            ).fetchone()
            today = dates["today"]
            since = {
                "daily": today,
                "weekly": dates["week_start"],
                "monthly": dates["month_start"],
                "all": None,
            }[period]

            chat = self._counts(
                connection,
                "SELECT c.user_id AS user_id, COUNT(*) AS total"
                " FROM messages m JOIN conversations c ON c.id = m.conversation_id"
                " WHERE m.role = 'user'",
                since,
                modifier,
                "m.created_at",
            )
            team = self._counts(
                connection,
                "SELECT author_id AS user_id, COUNT(*) AS total"
                " FROM team_messages WHERE 1 = 1",
                since,
                modifier,
                "created_at",
            )
            chats = self._counts(
                connection,
                "SELECT user_id, COUNT(*) AS total FROM conversations"
                " WHERE 1 = 1",
                since,
                modifier,
                "created_at",
            )
            reminders = self._counts(
                connection,
                "SELECT user_id, COUNT(*) AS total FROM reminders"
                " WHERE 1 = 1",
                since,
                modifier,
                "created_at",
            )
            accounts = connection.execute(
                "SELECT id, name, email FROM users ORDER BY created_at ASC, id ASC"
            ).fetchall()

        rows = []
        for account in accounts:
            user_id = account["id"]
            chat_count = int(chat.get(user_id, 0))
            team_count = int(team.get(user_id, 0))
            chat_rooms = int(chats.get(user_id, 0))
            reminder_count = int(reminders.get(user_id, 0))
            rows.append(
                {
                    "user_id": user_id,
                    "display_name": _display_name(
                        account["name"], account["email"]
                    ),
                    "chat_messages": chat_count,
                    "team_messages": team_count,
                    "chats": chat_rooms,
                    "reminders": reminder_count,
                    "total": chat_count
                    + team_count
                    + chat_rooms
                    + reminder_count,
                }
            )

        rows.sort(key=lambda row: (-row["total"], row["display_name"].casefold()))
        totals = {
            "chat_messages": sum(row["chat_messages"] for row in rows),
            "team_messages": sum(row["team_messages"] for row in rows),
            "chats": sum(row["chats"] for row in rows),
            "reminders": sum(row["reminders"] for row in rows),
            "total": sum(row["total"] for row in rows),
            "accounts": len(rows),
        }
        return {
            "period": period,
            "window_label": WINDOW_LABELS[period],
            "window_start": since,
            "window_end": today,
            "rows": rows,
            "totals": totals,
        }

    @staticmethod
    def _counts(
        connection: Any,
        sql: str,
        since: str | None,
        modifier: str,
        column: str,
    ) -> dict[str, int]:
        parameters: list[Any] = []
        query = sql
        if since is not None:
            query += f" AND date(datetime({column}, ?)) >= ?"
            parameters.extend([modifier, since])
        query += " GROUP BY user_id"
        return {
            row["user_id"]: int(row["total"])
            for row in connection.execute(query, tuple(parameters)).fetchall()
        }
