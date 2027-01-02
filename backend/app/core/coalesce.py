"""Small request coalescing for read-heavy status endpoints.

Several browser tabs or a rapid refresh can ask for the same status at the same
moment. Coalescing runs the expensive database read once, lets identical
callers wait for that one result, and keeps the result for a very short window
so a burst of polls shares one read. The response shape is unchanged.
"""

from __future__ import annotations

import copy
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

# A burst within this window shares one database read. Kept short so the UI
# still feels live.
DEFAULT_TTL_SECONDS = 1.0
WAIT_TIMEOUT_SECONDS = 15.0
MAX_ENTRIES = 256


@dataclass
class _Entry:
    event: threading.Event = field(default_factory=threading.Event)
    result: Any = None
    error: BaseException | None = None
    has_result: bool = False
    expires_at: float = 0.0
    done: bool = False


_LOCK = threading.Lock()
_ENTRIES: dict[Any, _Entry] = {}


def _prune(now: float) -> None:
    if len(_ENTRIES) <= MAX_ENTRIES:
        stale = [key for key, entry in _ENTRIES.items() if entry.done and entry.expires_at <= now]
        for key in stale:
            _ENTRIES.pop(key, None)
        return
    stale = [key for key, entry in _ENTRIES.items() if entry.done and entry.expires_at <= now]
    for key in stale:
        _ENTRIES.pop(key, None)
    if len(_ENTRIES) > MAX_ENTRIES:
        for key in list(_ENTRIES)[: len(_ENTRIES) - MAX_ENTRIES]:
            entry = _ENTRIES.get(key)
            if entry is None or entry.done:
                _ENTRIES.pop(key, None)


def coalesce(
    key: Any,
    compute: Callable[[], Any],
    *,
    ttl_seconds: float = DEFAULT_TTL_SECONDS,
    wait_timeout_seconds: float = WAIT_TIMEOUT_SECONDS,
) -> Any:
    """Return ``compute()``'s result, sharing recent identical reads.

    - A fresh cached result inside the TTL window is returned without running
      the database read again.
    - Identical calls that arrive while the first is still running wait for
      that same result instead of starting a second read.
    - Errors are not cached. Waiters see the error; the next caller retries.
    """
    now = time.monotonic()
    waiter: _Entry | None = None
    entry: _Entry | None = None
    leader = False
    with _LOCK:
        _prune(now)
        existing = _ENTRIES.get(key)
        if existing is not None:
            if existing.done:
                if existing.has_result and existing.expires_at > now:
                    return copy.deepcopy(existing.result)
            elif not existing.done:
                waiter = existing
            else:
                _ENTRIES.pop(key, None)
        if waiter is None:
            entry = _Entry()
            _ENTRIES[key] = entry
            leader = True

    if not leader:
        assert waiter is not None
        if not waiter.event.wait(wait_timeout_seconds):
            raise TimeoutError("Timed out waiting for a shared status read.")
        if waiter.error is not None:
            raise waiter.error
        if waiter.has_result:
            return copy.deepcopy(waiter.result)
        raise RuntimeError("The shared status read returned no result.")

    assert entry is not None
    try:
        result = compute()
    except BaseException as exc:
        with _LOCK:
            entry.error = exc
            entry.done = True
            entry.event.set()
            if _ENTRIES.get(key) is entry:
                _ENTRIES.pop(key, None)
        raise
    with _LOCK:
        entry.result = result
        entry.has_result = True
        entry.done = True
        entry.expires_at = time.monotonic() + max(0.0, ttl_seconds)
        entry.event.set()
    return copy.deepcopy(result)


def invalidate_coalesced(*prefix: Any) -> None:
    """Drop cached reads whose key starts with ``prefix``.

    Called after writes so a status change is visible at once even inside the
    short coalescing TTL window.
    """
    with _LOCK:
        for key in list(_ENTRIES):
            if isinstance(key, tuple) and key[: len(prefix)] == prefix:
                _ENTRIES.pop(key, None)


def clear_coalesced() -> None:
    """Drop cached reads. Used by tests between cases."""
    with _LOCK:
        _ENTRIES.clear()
