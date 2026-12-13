"""Per-person Web Push subscriptions.

A subscription belongs to one account. The browser endpoint is the primary key,
so signing in again on the same browser updates the owner instead of creating a
duplicate. Expired endpoints are removed when the push service reports 404/410.
"""

from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.db import connect, initialize


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class PushStore:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        initialize(self.path)

    def save(
        self,
        *,
        user_id: str,
        endpoint: str,
        p256dh: str,
        auth: str,
    ) -> None:
        timestamp = _now()
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO push_subscriptions"
                " (endpoint, user_id, p256dh, auth, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?)"
                " ON CONFLICT(endpoint) DO UPDATE SET"
                " user_id = excluded.user_id,"
                " p256dh = excluded.p256dh,"
                " auth = excluded.auth,"
                " updated_at = excluded.updated_at",
                (endpoint, user_id, p256dh, auth, timestamp, timestamp),
            )
            connection.commit()

    def delete(self, endpoint: str, user_id: str) -> bool:
        with closing(connect(self.path)) as connection:
            cursor = connection.execute(
                "DELETE FROM push_subscriptions"
                " WHERE endpoint = ? AND user_id = ?",
                (endpoint, user_id),
            )
            connection.commit()
        return cursor.rowcount > 0

    def delete_expired(self, endpoint: str, user_id: str | None = None) -> None:
        """Remove an endpoint the push service says is gone.

        Delivery passes its user id so a late 410 from one account cannot delete
        the same browser endpoint after another account has claimed it.
        """
        with closing(connect(self.path)) as connection:
            if user_id is None:
                connection.execute(
                    "DELETE FROM push_subscriptions WHERE endpoint = ?", (endpoint,)
                )
            else:
                connection.execute(
                    "DELETE FROM push_subscriptions"
                    " WHERE endpoint = ? AND user_id = ?",
                    (endpoint, user_id),
                )
            connection.commit()

    def list_for_user(self, user_id: str) -> list[dict[str, Any]]:
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT endpoint, p256dh, auth FROM push_subscriptions"
                " WHERE user_id = ? ORDER BY updated_at, endpoint",
                (user_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def count(self, user_id: str) -> int:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT COUNT(*) AS total FROM push_subscriptions WHERE user_id = ?",
                (user_id,),
            ).fetchone()
        return int(row["total"])
