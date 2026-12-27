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
import queue
import stat
import subprocess
import sys
import threading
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



def _run_local_agent(payload: dict) -> dict:
    """Run one prompt on this machine with a real local GGUF model only."""
    model_path = str(payload.get("model_path") or os.environ.get("NEXUS_LOCAL_MODEL") or "").strip()
    prompt = " ".join(str(payload.get("prompt") or "").split())[:1200]
    if not prompt:
        raise RuntimeError("An agent workflow needs a prompt.")
    if not model_path:
        raise RuntimeError(
            "No local model path is set. Put a GGUF file on this machine and set model_path; "
            "this runner does not pretend a local model exists."
        )
    if not Path(model_path).is_file():
        raise RuntimeError(f"No local model file was found at {model_path}. Nothing ran.")
    try:
        from llama_cpp import Llama  # type: ignore
    except ImportError as exc:
        raise RuntimeError(
            "llama-cpp-python is not installed on this machine. Install it to run local agent workflows; nothing ran."
        ) from exc
    llm = Llama(model_path=model_path, n_ctx=min(4096, int(payload.get("n_ctx") or 2048)), verbose=False)
    answer = llm(prompt, max_tokens=min(512, int(payload.get("max_tokens") or 256)), temperature=0.2)
    text = ""
    try:
        text = str(answer["choices"][0]["text"]).strip()
    except (KeyError, IndexError, TypeError):
        text = str(answer).strip()
    return {"model_path": model_path, "prompt": prompt, "answer": text}


def _mcp_stdio(payload: dict, *, mode: str) -> dict:
    """Talk MCP over stdio to a local server with a clean env and a hard timeout."""
    command = str(payload.get("command") or "").strip()
    if not command:
        raise RuntimeError("MCP job needs a command.")
    args = [str(item) for item in (payload.get("args") or [])][:30]
    timeout = max(1, min(120, int(payload.get("timeout_seconds") or 15)))
    keys = ("PATH", "HOME", "SystemRoot", "TEMP", "TMP", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "PATHEXT", "COMSPEC")
    env = {key: os.environ[key] for key in keys if os.environ.get(key)}
    proc = subprocess.Popen(
        [command, *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        text=True, encoding="utf-8", errors="replace", env=env,
    )
    lines: "queue.Queue[str | None]" = queue.Queue()

    def reader() -> None:
        try:
            for line in proc.stdout:  # type: ignore[union-attr]
                lines.put(line)
        finally:
            lines.put(None)

    threading.Thread(target=reader, daemon=True).start()

    def send(message: dict, expect_id: int | None = None) -> dict:
        assert proc.stdin is not None
        proc.stdin.write(json.dumps(message) + "\n")
        proc.stdin.flush()
        if expect_id is None:
            return {}
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise RuntimeError(f"MCP server timed out after {timeout}s.")
            try:
                line = lines.get(timeout=remaining)
            except queue.Empty as exc:
                raise RuntimeError(f"MCP server timed out after {timeout}s.") from exc
            if line is None:
                raise RuntimeError("MCP server closed its output before answering.")
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                message_in = json.loads(line)
            except ValueError:
                continue
            if message_in.get("id") != expect_id:
                continue
            if message_in.get("error"):
                error = message_in["error"]
                text = error.get("message") if isinstance(error, dict) else str(error)
                raise RuntimeError(str(text or "MCP error")[:400])
            result = message_in.get("result")
            return result if isinstance(result, dict) else {}

    try:
        send({
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "NexusLocalRunner", "version": "1.0"}},
        }, 1)
        send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        if mode == "test":
            listed = send({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}, 2)
            return {"tools": listed.get("tools") or []}
        called = send({
            "jsonrpc": "2.0", "id": 2, "method": "tools/call",
            "params": {"name": payload.get("tool_name"), "arguments": payload.get("arguments") or {}},
        }, 2)
        return called
    finally:
        try:
            proc.terminate()
            proc.wait(timeout=2)
        except Exception:  # noqa: BLE001
            try:
                proc.kill()
            except Exception:  # noqa: BLE001
                pass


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
        elif kind == "agent":
            agent_result = _run_local_agent(job.get("payload") or {})
            result["agent"] = agent_result
            _request(
                api,
                f"/api/local-runner/runner/jobs/{job['id']}/complete",
                token,
                method="POST",
                body={"status": "done", "result": result, "error": ""},
            )
            print("  Local agent workflow finished on this machine.")
        elif kind in {"mcp_test", "mcp_call"}:
            payload = job.get("payload") or {}
            mcp_result = _mcp_stdio(payload, mode="test" if kind == "mcp_test" else "call")
            result.update(mcp_result)
            if kind == "mcp_call" and mcp_result.get("isError"):
                raise RuntimeError("The MCP tool returned an error.")
            _request(
                api,
                f"/api/local-runner/runner/jobs/{job['id']}/complete",
                token,
                method="POST",
                body={"status": "done", "result": result, "error": ""},
            )
            if kind == "mcp_test":
                print(f"  MCP server reported {len(mcp_result.get('tools') or [])} tool(s).")
            else:
                print("  MCP tool call finished.")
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
