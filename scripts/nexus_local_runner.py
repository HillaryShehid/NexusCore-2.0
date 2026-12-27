#!/usr/bin/env python3
"""Nexus local agent runner: runs real workflows on your own machine.

Pair once in Nexus > Local runner to get a runner token, then run:

    python scripts/nexus_local_runner.py --token nxr_... --watch

What it runs on this machine:
- organize: the auto-organizer reads your source folder and moves new files
  into the destination folders you saved in Nexus. It never deletes a file.
- reel: calls the existing scripts/reel_runner.py with the spec and output
  folder from the queued workflow. That needs FFmpeg, ffprobe, Node 22+,
  edge-tts and faster-whisper on this machine.
- --organize-once runs only the organizer now and reports the run to Nexus.

The server is cloud only and cannot reach your disk. This script is the bridge.
"""

from __future__ import annotations

import argparse
import json
import os
import stat
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.services.local_runner import apply_organizer_rules  # noqa: E402

DEFAULT_API = "https://nexus-backend-production-893e2b23.up.railway.app"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _request(
    api: str, path: str, token: str, *, method: str = "GET", body: dict | None = None
) -> dict:
    url = api.rstrip("/") + path
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = urllib.request.Request(url, data=data, method=method)
    request.add_header("X-Runner-Token", token)
    request.add_header("X-Runner-Id", f"{os.uname().nodename if hasattr(os, 'uname') else 'local'}-{os.getpid()}")
    if data is not None:
        request.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            raw = response.read().decode("utf-8")
        return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:400]
        raise RuntimeError(f"Nexus returned HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Cannot reach Nexus at {api}: {exc.reason}") from exc


def _run_organizer(api: str, token: str, config: dict, *, dry_run: bool) -> dict:
    result = apply_organizer_rules(config, dry_run=dry_run)
    try:
        _request(
            api,
            "/api/local-runner/runner/organizer/report",
            token,
            method="POST",
            body={"source_folder": result.get("source_folder") or "", "result": result},
        )
    except RuntimeError as exc:
        print(f"  Could not report the organizer run to Nexus: {exc}")
    return result


def _run_reel(payload: dict, *, reel_script: Path) -> dict:
    spec = str(payload.get("spec_path") or "").strip()
    out = str(payload.get("out_folder") or "").strip()
    if not spec or not out:
        raise RuntimeError("Reel workflow needs spec_path and out_folder.")
    command = [sys.executable, str(reel_script), "--spec", spec, "--out", out]
    if payload.get("source"):
        command += ["--source", str(payload["source"])]
    if payload.get("clip_index"):
        command += ["--clip-index", str(payload["clip_index"])]
    if payload.get("preview"):
        command.append("--preview")
    completed = subprocess.run(command, capture_output=True, text=True)
    return {
        "command": command,
        "returncode": completed.returncode,
        "stdout": (completed.stdout or "")[-6000:],
        "stderr": (completed.stderr or "")[-3000:],
    }


def _handle_job(api: str, token: str, job: dict, organizer: dict, *, dry_run: bool, reel_script: Path) -> None:
    kind = str(job.get("kind") or "organize")
    print(f"[{_now()}] Running workflow: {job.get('title')} ({kind})")
    result: dict = {"kind": kind, "ran_at": _now()}
    try:
        if kind == "organize":
            organizer_result = apply_organizer_rules(
                organizer, dry_run=dry_run or bool((job.get("payload") or {}).get("dry_run"))
            )
            result["organizer"] = organizer_result
            failed = bool(organizer_result.get("errors")) and not organizer_result.get("moved")
            _request(
                api,
                f"/api/local-runner/runner/jobs/{job['id']}/complete",
                token,
                method="POST",
                body={
                    "status": "failed" if failed else "done",
                    "result": result,
                    "error": "; ".join(organizer_result.get("errors") or [])[:1000],
                },
            )
            print(f"  Organizer moved {organizer_result.get('moved_count', 0)} file(s).")
        elif kind == "reel":
            reel_result = _run_reel(job.get("payload") or {}, reel_script=reel_script)
            result["reel"] = reel_result
            ok = reel_result.get("returncode") == 0
            _request(
                api,
                f"/api/local-runner/runner/jobs/{job['id']}/complete",
                token,
                method="POST",
                body={
                    "status": "done" if ok else "failed",
                    "result": result,
                    "error": "" if ok else f"reel_runner.py exited {reel_result.get('returncode')}",
                },
            )
            print(f"  Reel runner finished with code {reel_result.get('returncode')}.")
        else:
            raise RuntimeError(f"Unknown workflow kind: {kind}")
    except Exception as exc:  # noqa: BLE001 - report the failure, keep watching
        try:
            _request(
                api,
                f"/api/local-runner/runner/jobs/{job['id']}/complete",
                token,
                method="POST",
                body={"status": "failed", "result": result, "error": str(exc)[:1000]},
            )
        except RuntimeError as report_error:
            print(f"  Could not report failure: {report_error}")
        print(f"  Workflow failed: {exc}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Nexus local agent workflows on this machine.")
    parser.add_argument("--api", default=os.environ.get("NEXUS_API_URL") or DEFAULT_API)
    parser.add_argument("--token", default=os.environ.get("NEXUS_RUNNER_TOKEN") or "")
    parser.add_argument("--once", action="store_true", help="Claim and run one workflow, then exit.")
    parser.add_argument("--watch", action="store_true", help="Keep polling for workflows.")
    parser.add_argument("--poll", type=float, default=5.0, help="Seconds between polls in watch mode.")
    parser.add_argument("--organize", action="store_true", help="Run the organizer before each claim.")
    parser.add_argument("--organize-once", action="store_true", help="Run the organizer now and exit.")
    parser.add_argument("--dry-run", action="store_true", help="Show what the organizer would move; do not move files.")
    parser.add_argument("--reel-script", default=str(ROOT / "scripts" / "reel_runner.py"))
    args = parser.parse_args()
    if not args.token:
        print("Missing runner token. Open Nexus > Local runner, create a token, then pass --token or set NEXUS_RUNNER_TOKEN.")
        return 2
    api = args.api.rstrip("/")
    reel_script = Path(args.reel_script)
    try:
        if args.organize_once:
            config = _request(api, "/api/local-runner/runner/claim", args.token, method="POST").get("organizer") or {}
            result = _run_organizer(api, args.token, config, dry_run=args.dry_run)
            print(json.dumps(result, indent=2))
            return 0
        watch = args.watch or not args.once
        while True:
            claimed = _request(api, "/api/local-runner/runner/claim", args.token, method="POST")
            organizer = claimed.get("organizer") or {}
            job = claimed.get("job")
            if args.organize and job is None:
                result = _run_organizer(api, args.token, organizer, dry_run=args.dry_run)
                if result.get("moved_count") or result.get("errors"):
                    print(f"[{_now()}] Organizer: {result.get('moved_count', 0)} moved, {len(result.get('errors') or [])} error(s).")
            if job:
                _handle_job(api, args.token, job, organizer, dry_run=args.dry_run, reel_script=reel_script)
                if not watch:
                    break
                continue
            if not watch:
                print("No queued Nexus workflows.")
                break
            time.sleep(max(1.0, args.poll))
    except RuntimeError as exc:
        print(str(exc))
        return 1
    except KeyboardInterrupt:
        print("Stopped.")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
