"""A small sqlite3-shaped adapter for a remote libSQL database.

The rest of the application was written against ``sqlite3``. The official
``libsql`` client is DB-API compatible, but it returns plain tuples instead of
``sqlite3.Row`` objects, and older versions lack ``executescript``. This module
fills those two gaps so the stores do not need a second query dialect.

The adapter deliberately does not fall back to a local file. A remote failure
raises ``DatabaseUnavailable`` and the caller reports it.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from typing import Any

TURSO_SCHEMES = ("libsql://", "https://", "http://")


class DatabaseUnavailable(RuntimeError):
    """The configured remote database could not be used."""


class Row(Mapping[str, Any]):
    """A row that supports both ``row["name"]`` and ``row[0]``."""

    __slots__ = ("_columns", "_values", "_index")

    def __init__(self, columns: Sequence[str], values: Sequence[Any]) -> None:
        self._columns = tuple(columns)
        self._values = tuple(values)
        self._index = {name: position for position, name in enumerate(self._columns)}

    def __getitem__(self, key: str | int) -> Any:
        if isinstance(key, int):
            return self._values[key]
        return self._values[self._index[key]]

    def __iter__(self) -> Iterator[str]:
        return iter(self._columns)

    def __len__(self) -> int:
        return len(self._columns)

    def __repr__(self) -> str:
        pairs = ", ".join(
            f"{name}={value!r}" for name, value in zip(self._columns, self._values)
        )
        return f"Row({pairs})"


def _redact(value: object, token: str) -> str:
    message = str(value).strip() or "No detail was returned."
    if token:
        message = message.replace(token, "[redacted]")
    return message


def _failure(cause: BaseException, token: str) -> DatabaseUnavailable:
    return DatabaseUnavailable(
        "Turso database is not reachable. " + _redact(cause, token)
    )


def _statements(script: str) -> Iterator[str]:
    """Split a schema script. The project's schema contains no semicolons in values."""
    for statement in script.split(";"):
        if statement.strip():
            yield statement


class RemoteCursor:
    def __init__(self, cursor: Any, token: str) -> None:
        self._cursor = cursor
        self._token = token
        description = getattr(cursor, "description", None) or ()
        self._columns = tuple(item[0] for item in description)

    def _row(self, value: Sequence[Any] | None) -> Row | None:
        if value is None:
            return None
        return Row(self._columns, value)

    @property
    def lastrowid(self) -> int | None:
        return getattr(self._cursor, "lastrowid", None)

    @property
    def rowcount(self) -> int:
        return int(getattr(self._cursor, "rowcount", -1))

    @property
    def description(self) -> Any:
        return getattr(self._cursor, "description", None)

    def fetchone(self) -> Row | None:
        try:
            return self._row(self._cursor.fetchone())
        except Exception as exc:  # noqa: BLE001 - normalise every driver error
            raise _failure(exc, self._token) from exc

    def fetchall(self) -> list[Row]:
        try:
            return [self._row(row) for row in self._cursor.fetchall() if row is not None]  # type: ignore[misc]
        except Exception as exc:  # noqa: BLE001
            raise _failure(exc, self._token) from exc

    def __iter__(self) -> Iterator[Row]:
        try:
            # The libsql cursor is not iterable, unlike sqlite3's cursor.
            values = self._cursor.fetchall()
            for value in values:
                row = self._row(value)
                if row is not None:
                    yield row
        except Exception as exc:  # noqa: BLE001
            raise _failure(exc, self._token) from exc


class RemoteConnection:
    """Wrap a libSQL connection so the existing stores see sqlite3-like rows."""

    def __init__(self, connection: Any, token: str = "") -> None:
        self._connection = connection
        self._token = token

    def execute(self, sql: str, parameters: Sequence[Any] = ()) -> RemoteCursor:
        try:
            cursor = self._connection.execute(sql, tuple(parameters or ()))
            return RemoteCursor(cursor, self._token)
        except Exception as exc:  # noqa: BLE001
            raise _failure(exc, self._token) from exc

    def executemany(
        self, sql: str, parameters: Sequence[Sequence[Any]]
    ) -> RemoteCursor:
        try:
            cursor = self._connection.executemany(sql, parameters)
            return RemoteCursor(cursor, self._token)
        except Exception as exc:  # noqa: BLE001
            raise _failure(exc, self._token) from exc

    def executescript(self, script: str) -> None:
        for statement in _statements(script):
            self.execute(statement)

    def commit(self) -> None:
        try:
            self._connection.commit()
        except Exception as exc:  # noqa: BLE001
            raise _failure(exc, self._token) from exc

    def rollback(self) -> None:
        try:
            self._connection.rollback()
        except Exception as exc:  # noqa: BLE001
            raise _failure(exc, self._token) from exc

    def close(self) -> None:
        self._connection.close()

    def __enter__(self) -> "RemoteConnection":
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        if exc_type is None:
            self.commit()
        else:
            self.rollback()


def connect_remote(url: str, auth_token: str) -> RemoteConnection:
    """Open a Turso libSQL connection. Never opens a local file."""
    if not url.startswith(TURSO_SCHEMES):
        raise DatabaseUnavailable(
            "TURSO_DATABASE_URL must be a libSQL URL such as "
            "libsql://name-org.turso.io."
        )
    try:
        import libsql
    except ImportError as exc:  # pragma: no cover - dependency is in pyproject
        raise DatabaseUnavailable(
            "The libsql package is not installed. Install the backend dependencies."
        ) from exc

    try:
        connection = libsql.connect(
            database=url,
            auth_token=auth_token,
            timeout=10.0,
        )
    except Exception as exc:  # noqa: BLE001
        raise _failure(exc, auth_token) from exc
    return RemoteConnection(connection, auth_token)
