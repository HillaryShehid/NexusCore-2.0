#!/usr/bin/env python3
"""Run uvicorn under a small self-healing supervisor.

The laptop never needs a manual ``docker restart``. This process is PID 1 in
the container. It starts the app command (uvicorn by default), checks
``/api/health`` from inside the container, and restarts the child if it exits
or stops answering health checks. It also handles SIGTERM so ``docker compose
down`` and container stops still shut uvicorn down cleanly.

``python /app/entrypoint.py --check`` is the container health probe. It exits 0
only when ``/api/health`` answers HTTP 200 within the timeout.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
import urllib.request

PORT = os.environ.get("PORT", "8000") or "8000"
HEALTH_URL = os.environ.get(
    "NEXUS_HEALTH_URL", f"http://127.0.0.1:{PORT}/api/health"
)
HEALTH_TIMEOUT = float(os.environ.get("NEXUS_HEALTH_TIMEOUT_SECONDS", "4") or "4")
HEALTH_INTERVAL = float(os.environ.get("NEXUS_HEALTH_INTERVAL_SECONDS", "10") or "10")
HEALTH_FAILURES = int(os.environ.get("NEXUS_HEALTH_FAILURES", "3") or "3")
START_GRACE = float(os.environ.get("NEXUS_HEALTH_START_GRACE_SECONDS", "20") or "20")
RESTART_DELAY = float(os.environ.get("NEXUS_RESTART_DELAY_SECONDS", "2") or "2")

_stopping = False


def healthy() -> bool:
    try:
        request = urllib.request.Request(HEALTH_URL, method="GET")
        with urllib.request.urlopen(request, timeout=HEALTH_TIMEOUT) as response:
            return 200 <= int(response.status) < 300
    except Exception:  # noqa: BLE001 - any failure means unhealthy
        return False


def _on_signal(signum, _frame) -> None:
    global _stopping
    _stopping = True
    print(f"[entrypoint] received signal {signum}; stopping", flush=True)


def _stop_child(process: subprocess.Popen | None) -> None:
    if process is None or process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass


def main(argv: list[str]) -> int:
    if argv[1:2] == ["--check"]:
        return 0 if healthy() else 1

    command = argv[1:] or [
        "uvicorn",
        "app.main:app",
        "--host",
        "0.0.0.0",
        "--port",
        PORT,
    ]
    signal.signal(signal.SIGTERM, _on_signal)
    signal.signal(signal.SIGINT, _on_signal)
    print(f"[entrypoint] supervising: {' '.join(command)}", flush=True)

    while not _stopping:
        process = subprocess.Popen(command)
        started = time.monotonic()
        failures = 0
        next_check = started + START_GRACE
        reason = "child exited"
        while not _stopping:
            time.sleep(0.5)
            code = process.poll()
            if code is not None:
                reason = f"child exited with code {code}"
                break
            now = time.monotonic()
            if now < next_check:
                continue
            if healthy():
                if failures:
                    print("[entrypoint] health check recovered", flush=True)
                failures = 0
            else:
                failures += 1
                print(
                    f"[entrypoint] health check failed ({failures}/{HEALTH_FAILURES})",
                    flush=True,
                )
                if failures >= HEALTH_FAILURES and now - started >= START_GRACE:
                    reason = "health check failed"
                    break
            next_check = time.monotonic() + HEALTH_INTERVAL

        if _stopping:
            _stop_child(process)
            break
        print(f"[entrypoint] restarting app: {reason}", flush=True)
        _stop_child(process)
        deadline = time.monotonic() + RESTART_DELAY
        while not _stopping and time.monotonic() < deadline:
            time.sleep(0.2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
