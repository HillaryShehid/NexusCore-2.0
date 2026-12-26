"""A small sqlite3-shaped adapter for a remote libSQL database.

The rest of the application was written against ``sqlite3``. The official
``libsql`` client is DB-API compatible, but it returns plain tuples instead of
``sqlite3.Row`` objects, and older versions lack ``executescript``. This module
fills those two gaps so the stores do not need a second query dialect.

The adapter deliberately does not fall back to a local file. A remote failure
raises ``DatabaseUnavailable`` and the caller reports it.

A short remote hiccup such as an idle Hrana stream or a cold start is retried a
few times with a short backoff on a fresh connection before it is reported.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from typing import Any

TURSO_SCHEMES = ("libsql://", "https://", "http://")
RETRY_DELAYS_SECONDS = (0.4, 1.0)
# A small reusable pool avoids a new TLS/HTTP handshake on every query.
POOL_MAX_CONNECTIONS = 8
POOL_WAIT_SECONDS = 10.0

# Errors that a fresh connection can recover from. The idle-stream rollback is
# the one that hit the 15-minute pass: Turso rolls back an interactive
# transaction when the stream sits idle, and a new stream works at once.
_TRANSIENT_PHRASES = (
    "stream was idle",
    "stream error",
    "stream closed",
    "stream disconnected",
    "interactive transaction was rolled back",
    "connection reset",
    "connection refused",
    "connection closed",
    "broken pipe",
    "timed out",
    "timeout",
    "temporarily unavailable",
    "fetch failed",
    "econnreset",
)


class DatabaseUnavailable(RuntimeError):
    """The configured remote database could not be used."""

    transient: bool = False


def is_transient_error(value: object) -> bool:
    """True when a remote error looks like a short stream or cold-start hiccup."""
    text = str(value).lower()
    return any(phrase in text for phrase in _TRANSIENT_PHRASES)


def _rollback_confirmed(value: object) -> bool:
    """True when the server said the open transaction was rolled back."""
    text = str(value).lower()
    return "rolled back" in text or "stream was idle" in text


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
    error = DatabaseUnavailable(
        "Turso database is not reachable. " + _redact(cause, token)
    )
    error.transient = is_transient_error(cause)
    return error


def _statements(script: str) -> Iterator[str]:
    """Split a schema script on real semicolons only.

    A semicolon inside a string value or inside a ``--`` comment must not end
    the statement. Splitting comments breaks the schema (near "never": syntax
    error), so the splitter skips comment text and quoted values.
    """
    current: list[str] = []
    quote = ""
    index = 0
    length = len(script)
    while index < length:
        char = script[index]
        if quote:
            current.append(char)
            if char == quote:
                if index + 1 < length and script[index + 1] == quote:
                    current.append(script[index + 1])
                    index += 2
                    continue
                quote = ""
            index += 1
            continue
        if char in ("'", '"', "`"):
            quote = char
            current.append(char)
            index += 1
            continue
        if char == "-" and index + 1 < length and script[index + 1] == "-":
            end = script.find("\n", index)
            if end == -1:
                break
            index = end
            continue
        if char == ";":
            statement = "".join(current).strip()
            if statement:
                yield statement
            current = []
            index += 1
            continue
        current.append(char)
        index += 1
    tail = "".join(current).strip()
    if tail:
        yield tail


def _is_read_statement(sql: str) -> bool:
    word = sql.lstrip().split(None, 1)[0].lower() if sql.strip() else ""
    return word in {"select", "pragma", "explain"}


class RemoteCursor:
    def __init__(
        self,
        cursor: Any,
        token: str,
        *,
        connection: "RemoteConnection | None" = None,
        sql: str = "",
        parameters: Sequence[Any] = (),
    ) -> None:
        self._cursor = cursor
        self._token = token
        self._connection = connection
        self._sql = sql
        self._parameters = tuple(parameters or ())
        description = getattr(cursor, "description", None) or ()
        self._columns = tuple(item[0] for item in description)

    def _row(self, value: Sequence[Any] | None) -> Row | None:
        if value is None:
            return None
        return Row(self._columns, value)

    def _recover(self, cause: BaseException) -> bool:
        """Re-run this statement on a fresh connection after a transient error."""
        if self._connection is None or not is_transient_error(cause):
            return False
        fresh = self._connection._execute_on_fresh_connection(
            self._sql, self._parameters
        )
        if fresh is None:
            return False
        self._cursor = fresh
        description = getattr(fresh, "description", None) or ()
        self._columns = tuple(item[0] for item in description)
        return True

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
        for attempt in range(len(RETRY_DELAYS_SECONDS) + 1):
            try:
                return self._row(self._cursor.fetchone())
            except Exception as exc:  # noqa: BLE001 - normalise every driver error
                if (
                    attempt >= len(RETRY_DELAYS_SECONDS)
                    or not self._recover(exc)
                ):
                    raise _failure(exc, self._token) from exc
                time.sleep(RETRY_DELAYS_SECONDS[attempt])
        raise RuntimeError("unreachable")  # pragma: no cover

    def fetchall(self) -> list[Row]:
        for attempt in range(len(RETRY_DELAYS_SECONDS) + 1):
            try:
                return [
                    self._row(row)
                    for row in self._cursor.fetchall()
                    if row is not None  # type: ignore[misc]
                ]
            except Exception as exc:  # noqa: BLE001
                if (
                    attempt >= len(RETRY_DELAYS_SECONDS)
                    or not self._recover(exc)
                ):
                    raise _failure(exc, self._token) from exc
                time.sleep(RETRY_DELAYS_SECONDS[attempt])
        raise RuntimeError("unreachable")  # pragma: no cover

    def __iter__(self) -> Iterator[Row]:
        for attempt in range(len(RETRY_DELAYS_SECONDS) + 1):
            try:
                # The libsql cursor is not iterable, unlike sqlite3's cursor.
                values = self._cursor.fetchall()
                for value in values:
                    row = self._row(value)
                    if row is not None:
                        yield row
                return
            except Exception as exc:  # noqa: BLE001
                if (
                    attempt >= len(RETRY_DELAYS_SECONDS)
                    or not self._recover(exc)
                ):
                    raise _failure(exc, self._token) from exc
                time.sleep(RETRY_DELAYS_SECONDS[attempt])


class RemoteConnection:
    """Wrap a libSQL connection so the existing stores see sqlite3-like rows."""

    def __init__(
        self,
        connection: Any,
        token: str = "",
        *,
        reconnect: Callable[[], Any] | None = None,
    ) -> None:
        self._connection = connection
        self._token = token
        self._reconnect = reconnect
        # Statements run since the last commit, so a confirmed idle rollback
        # can be replayed on a fresh stream instead of losing the write.
        self._pending: list[tuple[str, tuple[Any, ...]]] = []

    def _fresh_connection(self) -> bool:
        if self._reconnect is None:
            return False
        try:
            self._connection.close()
        except Exception:  # noqa: BLE001 - an already dead stream is fine
            pass
        try:
            self._connection = self._reconnect()
            return True
        except Exception:  # noqa: BLE001 - the retry will report the failure
            return False

    def _execute_on_fresh_connection(
        self, sql: str, parameters: Sequence[Any] = ()
    ) -> Any | None:
        if not self._fresh_connection():
            return None
        try:
            return self._connection.execute(sql, tuple(parameters or ()))
        except Exception:  # noqa: BLE001 - caller reports the failure
            return None

    def _replay_pending(self) -> None:
        pending = list(self._pending)
        for sql, parameters in pending:
            self._connection.execute(sql, parameters)

    def execute(self, sql: str, parameters: Sequence[Any] = ()) -> RemoteCursor:
        params = tuple(parameters or ())
        for attempt in range(len(RETRY_DELAYS_SECONDS) + 1):
            try:
                cursor = self._connection.execute(sql, params)
                wrapped = RemoteCursor(
                    cursor,
                    self._token,
                    connection=self,
                    sql=sql,
                    parameters=params,
                )
                if not _is_read_statement(sql):
                    self._pending.append((sql, params))
                return wrapped
            except Exception as exc:  # noqa: BLE001
                if (
                    attempt >= len(RETRY_DELAYS_SECONDS)
                    or not is_transient_error(exc)
                    or not self._fresh_connection()
                ):
                    raise _failure(exc, self._token) from exc
                if _rollback_confirmed(exc) and self._pending:
                    try:
                        self._replay_pending()
                    except Exception as replay_exc:  # noqa: BLE001
                        raise _failure(replay_exc, self._token) from replay_exc
                time.sleep(RETRY_DELAYS_SECONDS[attempt])
        raise RuntimeError("unreachable")  # pragma: no cover

    def executemany(
        self, sql: str, parameters: Sequence[Sequence[Any]]
    ) -> RemoteCursor:
        rows = tuple(tuple(item or ()) for item in parameters)
        for attempt in range(len(RETRY_DELAYS_SECONDS) + 1):
            try:
                cursor = self._connection.executemany(sql, rows)
                wrapped = RemoteCursor(
                    cursor,
                    self._token,
                    connection=self,
                    sql=sql,
                    parameters=rows[0] if rows else (),
                )
                if not _is_read_statement(sql):
                    self._pending.extend((sql, row) for row in rows)
                return wrapped
            except Exception as exc:  # noqa: BLE001
                if (
                    attempt >= len(RETRY_DELAYS_SECONDS)
                    or not is_transient_error(exc)
                    or not self._fresh_connection()
                ):
                    raise _failure(exc, self._token) from exc
                if _rollback_confirmed(exc) and self._pending:
                    try:
                        self._replay_pending()
                    except Exception as replay_exc:  # noqa: BLE001
                        raise _failure(replay_exc, self._token) from replay_exc
                time.sleep(RETRY_DELAYS_SECONDS[attempt])
        raise RuntimeError("unreachable")  # pragma: no cover

    def executescript(self, script: str) -> None:
        for statement in _statements(script):
            self.execute(statement)

    def commit(self) -> None:
        for attempt in range(len(RETRY_DELAYS_SECONDS) + 1):
            try:
                self._connection.commit()
                self._pending.clear()
                return
            except Exception as exc:  # noqa: BLE001
                # Only replay when the server confirmed the transaction was
                # rolled back; an unknown commit state must not double-apply.
                if (
                    attempt >= len(RETRY_DELAYS_SECONDS)
                    or not is_transient_error(exc)
                    or not _rollback_confirmed(exc)
                    or not self._fresh_connection()
                ):
                    raise _failure(exc, self._token) from exc
                if self._pending:
                    try:
                        self._replay_pending()
                    except Exception as replay_exc:  # noqa: BLE001
                        raise _failure(replay_exc, self._token) from replay_exc
                time.sleep(RETRY_DELAYS_SECONDS[attempt])

    def rollback(self) -> None:
        try:
            self._connection.rollback()
        except Exception as exc:  # noqa: BLE001
            if is_transient_error(exc) and self._fresh_connection():
                self._pending.clear()
                return
            raise _failure(exc, self._token) from exc
        self._pending.clear()

    def _reset_for_pool(self) -> None:
        """Return clean session state before another caller reuses this socket."""
        if self._pending:
            self.rollback()

    def close(self) -> None:
        self._pending.clear()
        self._connection.close()

    def __enter__(self) -> "RemoteConnection":
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        if exc_type is None:
            self.commit()
        else:
            self.rollback()


def _open_remote_connection(url: str, auth_token: str) -> RemoteConnection:
    """Open one raw Turso connection and wrap it for the existing stores."""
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

    def open_connection() -> Any:
        return libsql.connect(
            database=url,
            auth_token=auth_token,
            timeout=10.0,
        )

    try:
        connection = open_connection()
    except Exception as exc:  # noqa: BLE001
        raise _failure(exc, auth_token) from exc
    return RemoteConnection(connection, auth_token, reconnect=open_connection)


class _RemotePool:
    """A small bounded pool of reusable Turso connections."""

    def __init__(self, url: str, auth_token: str) -> None:
        self._url = url
        self._token = auth_token
        self._idle: list[RemoteConnection] = []
        self._total = 0
        self._closed = False
        self._condition = threading.Condition()

    def acquire(self) -> "PooledRemoteConnection":
        deadline = time.monotonic() + POOL_WAIT_SECONDS
        pooled = True
        with self._condition:
            while True:
                if self._closed:
                    pooled = False
                    break
                if self._idle:
                    return PooledRemoteConnection(self, self._idle.pop())
                if self._total < POOL_MAX_CONNECTIONS:
                    self._total += 1
                    break
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    # Never fail a request because every pooled socket is busy.
                    pooled = False
                    break
                self._condition.wait(remaining)
        try:
            connection = _open_remote_connection(self._url, self._token)
        except BaseException:
            if pooled:
                with self._condition:
                    self._total = max(0, self._total - 1)
                    self._condition.notify()
            raise
        return PooledRemoteConnection(self, connection, pooled=pooled)

    def release(self, connection: RemoteConnection) -> None:
        healthy = True
        try:
            connection._reset_for_pool()
        except Exception:  # noqa: BLE001 - a damaged socket is replaced
            healthy = False
        with self._condition:
            if healthy and not self._closed:
                self._idle.append(connection)
            else:
                self._total = max(0, self._total - 1)
                try:
                    connection.close()
                except Exception:  # noqa: BLE001
                    pass
            self._condition.notify()

    def close(self) -> None:
        with self._condition:
            self._closed = True
            idle = list(self._idle)
            self._idle.clear()
            self._total = max(0, self._total - len(idle))
            self._condition.notify_all()
        for connection in idle:
            try:
                connection.close()
            except Exception:  # noqa: BLE001
                pass


class PooledRemoteConnection:
    """A checkout from the pool that returns its socket on close/exit."""

    def __init__(
        self,
        pool: _RemotePool,
        connection: RemoteConnection,
        *,
        pooled: bool = True,
    ) -> None:
        self._pool = pool if pooled else None
        self._connection = connection
        self._released = False

    def __getattr__(self, name: str) -> Any:
        return getattr(self._connection, name)

    def execute(self, sql: str, parameters: Sequence[Any] = ()) -> RemoteCursor:
        return self._connection.execute(sql, parameters)

    def executemany(
        self, sql: str, parameters: Sequence[Sequence[Any]]
    ) -> RemoteCursor:
        return self._connection.executemany(sql, parameters)

    def executescript(self, script: str) -> None:
        self._connection.executescript(script)

    def commit(self) -> None:
        self._connection.commit()

    def rollback(self) -> None:
        self._connection.rollback()

    def close(self) -> None:
        if self._released:
            return
        self._released = True
        if self._pool is None:
            try:
                self._connection.close()
            except Exception:  # noqa: BLE001
                pass
        else:
            self._pool.release(self._connection)

    def __enter__(self) -> "PooledRemoteConnection":
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        try:
            if exc_type is None:
                self._connection.commit()
            else:
                self._connection.rollback()
        finally:
            self.close()


_POOLS: dict[tuple[str, str], _RemotePool] = {}
_POOLS_LOCK = threading.Lock()


def reset_connection_pools() -> None:
    """Close idle pooled sockets. Used by tests between database paths."""
    with _POOLS_LOCK:
        pools = list(_POOLS.values())
        _POOLS.clear()
    for pool in pools:
        pool.close()


def connect_remote(url: str, auth_token: str) -> PooledRemoteConnection:
    """Check out a reusable Turso connection. Never opens a local file."""
    if not url.startswith(TURSO_SCHEMES):
        raise DatabaseUnavailable(
            "TURSO_DATABASE_URL must be a libSQL URL such as "
            "libsql://name-org.turso.io."
        )
    key = (url, auth_token)
    with _POOLS_LOCK:
        pool = _POOLS.get(key)
        if pool is None:
            pool = _RemotePool(url, auth_token)
            _POOLS[key] = pool
    return pool.acquire()
