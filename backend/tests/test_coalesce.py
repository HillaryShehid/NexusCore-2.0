import threading
import time

import pytest

from app.core import coalesce as coalesce_mod


@pytest.fixture(autouse=True)
def clear_cache():
    coalesce_mod.clear_coalesced()
    yield
    coalesce_mod.clear_coalesced()


def test_recent_identical_status_reads_share_one_database_read() -> None:
    calls = {"n": 0}

    def read() -> dict:
        calls["n"] += 1
        return {"status": "on", "at": calls["n"]}

    first = coalesce_mod.coalesce(("status", "u1"), read, ttl_seconds=5.0)
    second = coalesce_mod.coalesce(("status", "u1"), read, ttl_seconds=5.0)
    other = coalesce_mod.coalesce(("status", "u2"), read, ttl_seconds=5.0)

    assert first == {"status": "on", "at": 1}
    assert second == {"status": "on", "at": 1}
    assert other == {"status": "on", "at": 2}
    assert calls["n"] == 2


def test_concurrent_identical_calls_wait_for_the_same_read() -> None:
    calls = {"n": 0}
    started = threading.Event()
    release = threading.Event()

    def slow_read() -> dict:
        calls["n"] += 1
        started.set()
        release.wait(2.0)
        return {"status": "ok", "n": calls["n"]}

    results: list[dict] = []

    def caller() -> None:
        results.append(coalesce_mod.coalesce(("same",), slow_read, ttl_seconds=0.0))

    threads = [threading.Thread(target=caller) for _ in range(6)]
    for thread in threads:
        thread.start()
    assert started.wait(2.0)
    time.sleep(0.1)
    release.set()
    for thread in threads:
        thread.join(2.0)

    assert len(results) == 6
    assert calls["n"] == 1
    assert all(item == {"status": "ok", "n": 1} for item in results)


def test_errors_are_not_cached() -> None:
    calls = {"n": 0}

    def flaky() -> str:
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("database busy")
        return "recovered"

    with pytest.raises(RuntimeError, match="database busy"):
        coalesce_mod.coalesce(("flaky",), flaky, ttl_seconds=5.0)
    assert coalesce_mod.coalesce(("flaky",), flaky, ttl_seconds=5.0) == "recovered"
    assert calls["n"] == 2
