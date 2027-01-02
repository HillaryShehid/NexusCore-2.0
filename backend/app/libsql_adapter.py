"""A small sqlite3-shaped adapter for a remote libSQL database.

The rest of the application was written against ``sqlite3``. The official
``libsql`` client is DB-API compatible, but it returns plain tuples instead of
``sqlite3.Row`` objects, and older versions lack ``executescript``. This module
fills those two gaps so the stores do not need a second query dialect.

The adapter deliberately does not fall back to a local file. A remote failure
raises ``DatabaseUnavailable`` and the caller reports it.

A short remote hiccup such as an idle Hrana stream, SQLITE_BUSY or a cold start
is retried a few times with a short backoff on a fresh connection before it is
reported. Every remote call also has a hard time limit: a stalled Hrana stream
can block a driver call forever, so the call runs on a short-lived daemon thread
and the caller stops waiting after ``DB_CALL_TIMEOUT_SECONDS``. Closing a dead
stream is also time-limited, so a failed connection can never hold a lock or a
worker thread forever.
"""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from typing import Any

TURSO_SCHEMES = ("libsql://", "https://", "http://")
RETRY_DELAYS_SECONDS = (0.25, 0.5, 1.0)
# A small reusable pool avoids a new TLS/HTTP handshake on every query.
POOL_MAX_CONNECTIONS = 8
POOL_WAIT_SECONDS = 10.0
# A single remote driver call must never wait forever. A stalled stream used to
# hold a request thread until the whole worker pool was exhausted.
DB_CALL_TIMEOUT_SECONDS = float(
    os.environ.get("NEXUS_DB_CALL_TIMEOUT_SECONDS", "10") or "10"
)
DB_CLOSE_TIMEOUT_SECONDS = 0.5
# Bound the number of stalled daemon calls so a broken stream cannot create
# unlimited threads while it is being replaced.
MAX_INFLIGHT_DB_CALLS = 64
_DB_INFLIGHT = threading.BoundedSemaphore(MAX_INFLIGHT_DB_CALLS)

# Errors that a fresh connection can recover from. The idle-stream rollback is
# the one that hit the 15-minute pass: Turso rolls back an interactive
# transaction when the stream sits idle, and a new stream works at once.
_TRANSIENT_PHRASES = (
    "stream was idle",
    "stream error",
    "stream closed",
    "stream disconnected",
    "interactive transaction was rolled back",
    "sqlite_busy",
    "database is locked",
    "retry the transaction",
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


class _CallTimeout(TimeoutError):
    """One bounded database call or close did not finish in time."""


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


def _is_remote_driver(connection: object) -> bool:
    """True for the real libsql driver connection, false for sqlite3/test fakes."""
    cls = type(connection)
    module = getattr(cls, "__module__", "")
    if module.startswith("libsql"):
        return True
    return cls.__name__ == "Connection" and module == "builtins"


def _call_with_timeout(
    function: Callable[[], Any], timeout: float, *, label: str = "database call"
) -> Any:
    """Run one blocking call and give up after ``timeout`` seconds.

    The worker is a daemon thread. If the remote stream never answers, the
    worker is abandoned instead of holding the caller (and a request thread)
    forever. A semaphore bounds how many abandoned workers can exist.
    """
    if timeout is None or timeout <= 0:
        return function()
    if not _DB_INFLIGHT.acquire(timeout=1.0):
        raise _CallTimeout(f"{label} timed out waiting for a worker slot")
    result: dict[str, Any] = {}
    done = threading.Event()

    def run() -> None:
        try:
            result["value"] = function()
        except BaseException as exc:  # noqa: BLE001 - re-raised in caller
            result["error"] = exc
        finally:
            done.set()
            _DB_INFLIGHT.release()

    threading.Thread(target=run, daemon=True, name="nexus-db-call").start()
    if not done.wait(timeout):
        raise _CallTimeout(f"{label} timed out after {timeout:g}s")
    if "error" in result:
        raise result["error"]
    return result.get("value")


def _close_with_timeout(connection: object, timeout: float) -> None:
    """Close a connection without letting a dead stream block the caller."""
    if timeout is None or timeout <= 0:
        try:
            connection.close()  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001 - already closed or dead
            pass
        return
    done = threading.Event()

    def close() -> None:
        try:
            connection.close()  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001 - already closed or dead
            pass
        finally:
            done.set()

    threading.Thread(target=close, daemon=True, name="nexus-db-close").start()
    done.wait(timeout)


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


def _statement_kind(sql: str) -> str:
    text = sql.lstrip()
    if not text:
        return "read"
    word = text.split(None, 1)[0].lower()
    if word in {"select", "pragma", "explain"}:
        return "read"
    if word in {"begin", "savepoint"}:
        return "begin"
    if word in {"commit", "end"}:
        return "commit"
    if word in {"rollback", "rollback_transaction"}:
        return "rollback"
    return "write"


def _is_read_statement(sql: str) -> bool:
    return _statement_kind(sql) == "read"


class RemoteCursor:
    def __init__(
        self,
        cursor: Any,
        token: str,
        *,
        connection: "RemoteConnection | None" = None,
        sql: str = "",
        parameters: Sequence[Any] = (),
        many: bool = False,
    ) -> None:
        self._cursor = cursor
        self._token = token
        self._connection = connection
        self._sql = sql
        self._parameters = tuple(parameters or ())
        self._many = many
        description = getattr(cursor, "description", None) or ()
        self._columns = tuple(item[0] for item in description)

    def _row(self, value: Sequence[Any] | None) -> Row | None:
        if value is None:
            return None
        return Row(self._columns, value)

    def _fetch_raw(self, method: Callable[[], Any]) -> Any:
        if self._connection is not None:
            return self._connection._raw_call(method)
        return method()

    def _recover(self, cause: BaseException) -> None:
        """Re-run this statement on a fresh connection after a transient error.

        A failure here is left for the next retry attempt: the old cursor stays
        in place and the retry loop runs again until its attempts run out.
        """
        if self._connection is None or not is_transient_error(cause):
            return
        try:
            if not self._connection._fresh_connection():
                return
            if self._connection._replay_needed:
                self._connection._replay_pending()
                self._connection._replay_needed = False
            if self._many:
                fresh = self._connection._raw_call(
                    lambda: self._connection._connection.executemany(
                        self._sql, self._parameters
                    )
                )
            else:
                fresh = self._connection._raw_call(
                    lambda: self._connection._connection.execute(
                        self._sql, self._parameters
                    )
                )
        except Exception:  # noqa: BLE001 - retry loop reports the failure
            self._connection._discard_connection()
            return
        self._cursor = fresh
        description = getattr(fresh, "description", None) or ()
        self._columns = tuple(item[0] for item in description)

    def _with_retry(self, call: Callable[[Any], Any]) -> Any:
        for attempt in range(len(RETRY_DELAYS_SECONDS) + 1):
            try:
                return self._fetch_raw(lambda: call(self._cursor))
            except Exception as exc:  # noqa: BLE001 - normalise every driver error
                if not is_transient_error(exc) or attempt >= len(RETRY_DELAYS_SECONDS):
                    raise _failure(exc, self._token) from exc
                self._recover(exc)
                time.sleep(RETRY_DELAYS_SECONDS[attempt])
        raise RuntimeError("unreachable")  # pragma: no cover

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
        return self._row(self._with_retry(lambda cursor: cursor.fetchone()))

    def fetchall(self) -> list[Row]:
        rows = self._with_retry(lambda cursor: cursor.fetchall())
        return [self._row(row) for row in rows if row is not None]

    def __iter__(self) -> Iterator[Row]:
        # The libsql cursor is not iterable, unlike sqlite3's cursor. Fetching
        # once through the retry loop keeps a stream reset from splitting rows.
        yield from self.fetchall()


class RemoteConnection:
    """Wrap a libSQL connection so the existing stores see sqlite3-like rows."""

    def __init__(
        self,
        connection: Any,
        token: str = "",
        *,
        reconnect: Callable[[], Any] | None = None,
        bounded: bool | None = None,
    ) -> None:
        self._connection = connection
        self._token = token
        self._reconnect = reconnect
        self._bounded = _is_remote_driver(connection) if bounded is None else bounded
        # Statements run since the last commit, so a confirmed idle rollback
        # can be replayed on a fresh stream instead of losing the write.
        # Each entry is (sql, parameters, many).
        self._pending: list[tuple[str, tuple[Any, ...], bool]] = []
        self._explicit_transaction = False
        self._replay_needed = False
        self._broken = False

    # -------------------------------------------------------------- raw calls
    def _raw_call(self, function: Callable[[], Any]) -> Any:
        timeout = DB_CALL_TIMEOUT_SECONDS if self._bounded else 0.0
        return _call_with_timeout(function, timeout)

    def _discard_connection(self) -> None:
        old = self._connection
        self._broken = True
        if self._bounded:
            _close_with_timeout(old, DB_CLOSE_TIMEOUT_SECONDS)
        else:
            try:
                old.close()
            except Exception:  # noqa: BLE001 - an already dead stream is fine
                pass

    def _fresh_connection(self) -> bool:
        if self._reconnect is None:
            return False
        self._discard_connection()
        try:
            fresh = self._reconnect()
        except Exception:  # noqa: BLE001 - the retry loop reports the failure
            return False
        self._connection = fresh
        self._bounded = _is_remote_driver(fresh)
        self._broken = False
        return True

    def _replay_pending(self) -> None:
        pending = list(self._pending)
        for sql, parameters, many in pending:
            if many:
                self._raw_call(
                    lambda sql=sql, parameters=parameters: self._connection.executemany(
                        sql, parameters
                    )
                )
            else:
                self._raw_call(
                    lambda sql=sql, parameters=parameters: self._connection.execute(
                        sql, parameters
                    )
                )

    def _note_transient_failure(self) -> None:
        """Drop the dead stream and remember writes to replay before a retry."""
        if not self._broken:
            self._discard_connection()
        if self._pending:
            self._replay_needed = True

    def _retry_loop(self, operation: Callable[[], Any]) -> Any:
        delays = RETRY_DELAYS_SECONDS
        last_exc: BaseException | None = None
        for attempt in range(len(delays) + 1):
            try:
                if self._broken:
                    if not self._fresh_connection():
                        raise _CallTimeout(
                            "database reconnect timed out"
                        )
                if self._replay_needed:
                    self._replay_pending()
                    self._replay_needed = False
                return operation()
            except Exception as exc:  # noqa: BLE001 - normalise every driver error
                last_exc = exc
                if not is_transient_error(exc) or attempt >= len(delays):
                    raise _failure(exc, self._token) from exc
                self._note_transient_failure()
                time.sleep(delays[attempt])
        raise _failure(last_exc or RuntimeError("database retry ended"), self._token)

    def _execute_on_fresh_connection(
        self, sql: str, parameters: Sequence[Any] = (), *, many: bool = False
    ) -> Any | None:
        if not self._fresh_connection():
            return None
        try:
            if self._replay_needed:
                self._replay_pending()
                self._replay_needed = False
            if many:
                return self._raw_call(
                    lambda: self._connection.executemany(sql, tuple(parameters or ()))
                )
            return self._raw_call(
                lambda: self._connection.execute(sql, tuple(parameters or ()))
            )
        except Exception:  # noqa: BLE001 - caller reports the failure
            self._discard_connection()
            return None

    # ---------------------------------------------------------------- execute
    def _run_statement(self, sql: str, params: tuple[Any, ...], many: bool) -> Any:
        if many:
            cursor = self._raw_call(
                lambda: self._connection.executemany(sql, params)
            )
        else:
            cursor = self._raw_call(lambda: self._connection.execute(sql, params))
        kind = _statement_kind(sql)
        if kind == "begin":
            self._pending = [(sql, params, many)]
            self._explicit_transaction = True
            self._replay_needed = False
        elif kind in ("commit", "rollback"):
            self._pending.clear()
            self._explicit_transaction = False
            self._replay_needed = False
        elif kind == "write":
            self._pending.append((sql, params, many))
        return cursor

    def execute(self, sql: str, parameters: Sequence[Any] = ()) -> RemoteCursor:
        params = tuple(parameters or ())
        cursor = self._retry_loop(lambda: self._run_statement(sql, params, False))
        wrapped = RemoteCursor(
            cursor,
            self._token,
            connection=self,
            sql=sql,
            parameters=params,
        )
        return wrapped

    def executemany(
        self, sql: str, parameters: Sequence[Sequence[Any]]
    ) -> RemoteCursor:
        rows = tuple(tuple(item or ()) for item in parameters)
        cursor = self._retry_loop(lambda: self._run_statement(sql, rows, True))
        wrapped = RemoteCursor(
            cursor,
            self._token,
            connection=self,
            sql=sql,
            parameters=rows,
            many=True,
        )
        return wrapped

    def executescript(self, script: str) -> None:
        for statement in _statements(script):
            self.execute(statement)

    # ------------------------------------------------------- commit / rollback
    def commit(self) -> None:
        delays = RETRY_DELAYS_SECONDS
        last_exc: BaseException | None = None
        for attempt in range(len(delays) + 1):
            try:
                if self._broken:
                    if not self._fresh_connection():
                        raise _CallTimeout("database reconnect timed out")
                if self._replay_needed:
                    self._replay_pending()
                    self._replay_needed = False
                self._raw_call(self._connection.commit)
                self._pending.clear()
                self._explicit_transaction = False
                return
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                # Only replay when the server confirmed the transaction was
                # rolled back; an unknown commit state must not double-apply.
                if (
                    attempt >= len(delays)
                    or not is_transient_error(exc)
                    or not _rollback_confirmed(exc)
                ):
                    raise _failure(exc, self._token) from exc
                if not self._broken:
                    self._discard_connection()
                if self._pending:
                    self._replay_needed = True
                time.sleep(delays[attempt])
        raise _failure(last_exc or RuntimeError("database commit ended"), self._token)

    def rollback(self) -> None:
        if self._broken:
            self._pending.clear()
            self._explicit_transaction = False
            self._replay_needed = False
            return
        try:
            self._raw_call(self._connection.rollback)
        except Exception as exc:  # noqa: BLE001
            if is_transient_error(exc):
                self._discard_connection()
                self._pending.clear()
                self._explicit_transaction = False
                self._replay_needed = False
                return
            self._pending.clear()
            self._explicit_transaction = False
            self._replay_needed = False
            raise _failure(exc, self._token) from exc
        self._pending.clear()
        self._explicit_transaction = False
        self._replay_needed = False

    def _reset_for_pool(self) -> None:
        """Return clean session state before another caller reuses this socket."""
        if self._pending or self._explicit_transaction:
            self.rollback()
        if self._broken:
            raise DatabaseUnavailable("Discarding a broken Turso connection.")

    def close(self) -> None:
        self._pending.clear()
        self._explicit_transaction = False
        self._replay_needed = False
        if self._bounded:
            _close_with_timeout(self._connection, DB_CLOSE_TIMEOUT_SECONDS)
        else:
            try:
                self._connection.close()
            except Exception:  # noqa: BLE001 - already closed
                pass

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
            timeout=min(10.0, max(1.0, DB_CALL_TIMEOUT_SECONDS)),
        )

    try:
        connection = _call_with_timeout(
            open_connection, DB_CALL_TIMEOUT_SECONDS, label="database connect"
        )
    except Exception as exc:  # noqa: BLE001
        raise _failure(exc, auth_token) from exc
    return RemoteConnection(
        connection, auth_token, reconnect=open_connection, bounded=True
    )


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
                    if connection._bounded:
                        _close_with_timeout(connection, DB_CLOSE_TIMEOUT_SECONDS)
                    else:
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
