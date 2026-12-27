"""Agent swarm: reviewer, fixer and learner for finished Nexus jobs.

The swarm runs deterministic checks on real records (no model calls and no
made-up runs). It reviews recent failed or weak jobs, applies only safe local
fixes, gates external actions (email, publish/deploy, spending, browser
actions) behind the owner's approval, saves a lesson to the Turso-backed
``run_lessons`` store and leaves one short morning report.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
import time
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4
from zoneinfo import ZoneInfo

from app.db import connect, initialize
from app.services.run_log import (
    RunLessonStore,
    RunLogStore,
    kind_for_job,
    kind_label,
    sanitize,
)

logger = logging.getLogger("nexuscore.swarm")

TORONTO = ZoneInfo("America/Toronto")
DEFAULT_WINDOW_HOURS = 36
MAX_SITES = 20
MAX_REELS = 20
MAX_LEADS = 30
MAX_RUNS = 30
LOCK_TTL_SECONDS = 600
AUTO_MIN_INTERVAL_HOURS = 3
QUIET_START_HOUR = 22
QUIET_END_HOUR = 7

SAFE_LONG_JOB_KINDS = {"research_sweep", "contact_sweep", "clone_3d"}
RISKY_LONG_JOB_KINDS = {
    "site_build": ("resume_build_job", "medium"),
    "outreach_batch": ("resume_outreach_job", "medium"),
    "hosted_action": ("resume_browser_job", "high"),
}
_TRANSIENT_HINTS = (
    "timed out",
    "timeout",
    "temporar",
    "try again",
    "connection",
    "network",
    "rate limit",
    "overloaded",
    "server restarted",
    "ffmpeg exited",
    "busy",
    "unavailable",
    "econn",
    " 503",
    " 502",
    " 429",
)
_INPUT_HINTS = (
    "not found",
    "upload",
    "no audio",
    "too short",
    "not configured",
    "missing",
    "needs at least",
    "no clear",
    "invalid",
)


def _now_iso(now: datetime | None = None) -> str:
    value = now or datetime.now(timezone.utc)
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat(timespec="seconds")


def _local_time(now: datetime) -> datetime:
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return now.astimezone(TORONTO)


def is_quiet_hours(now: datetime) -> bool:
    hour = _local_time(now).hour
    return hour >= QUIET_START_HOUR or hour < QUIET_END_HOUR


def report_date_for(now: datetime) -> str:
    """Overnight hours before 22:00 belong to today; late night belongs to tomorrow."""
    local = _local_time(now)
    if local.hour >= QUIET_START_HOUR:
        return (local.date() + timedelta(days=1)).isoformat()
    return local.date().isoformat()


def _parse_iso(value: Any) -> datetime | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _recent(value: Any, cutoff: datetime) -> bool:
    parsed = _parse_iso(value)
    return parsed is not None and parsed >= cutoff


def _one_line(value: Any, limit: int) -> str:
    return sanitize(value, limit)


def _fingerprint(payload: dict[str, Any]) -> str:
    encoded = json.dumps(payload, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()[:32]


def _read_setting(path: Path, name: str) -> str:
    with closing(connect(path)) as connection:
        row = connection.execute(
            "SELECT value FROM app_settings WHERE name = ?", (name,)
        ).fetchone()
    return str(row["value"] or "") if row is not None else ""


def _write_setting(path: Path, name: str, value: str) -> None:
    stamp = _now_iso()
    with closing(connect(path)) as connection:
        connection.execute(
            "INSERT INTO app_settings (name, value, updated_at) VALUES (?, ?, ?)"
            " ON CONFLICT(name) DO UPDATE SET value = excluded.value,"
            " updated_at = excluded.updated_at",
            (name, value, stamp),
        )
        connection.commit()


class AgentSwarmStore:
    """Reviews, fixer actions and morning reports for the agent swarm."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        initialize(self.path)

    # --------------------------------------------------------------- lock
    def claim_lock(self, user_id: str, *, ttl_seconds: int = LOCK_TTL_SECONDS) -> str | None:
        name = f"swarm_sweep_lock:{user_id}"
        token = uuid4().hex
        now_ts = time.time()
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT value FROM app_settings WHERE name = ?", (name,)
            ).fetchone()
            if row is not None:
                try:
                    current = json.loads(str(row["value"] or "{}"))
                except (TypeError, ValueError):
                    current = {}
                if isinstance(current, dict) and float(current.get("expires_at") or 0) > now_ts:
                    return None
            connection.execute(
                "INSERT INTO app_settings (name, value, updated_at) VALUES (?, ?, ?)"
                " ON CONFLICT(name) DO UPDATE SET value = excluded.value,"
                " updated_at = excluded.updated_at",
                (name, json.dumps({"token": token, "expires_at": now_ts + ttl_seconds}), _now_iso()),
            )
            connection.commit()
        return token

    def release_lock(self, user_id: str, token: str) -> None:
        name = f"swarm_sweep_lock:{user_id}"
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT value FROM app_settings WHERE name = ?", (name,)
            ).fetchone()
            if row is None:
                return
            try:
                current = json.loads(str(row["value"] or "{}"))
            except (TypeError, ValueError):
                current = {}
            if isinstance(current, dict) and current.get("token") == token:
                connection.execute("DELETE FROM app_settings WHERE name = ?", (name,))
                connection.commit()

    # ------------------------------------------------------------ reviews
    def has_review(
        self, user_id: str, source: str, source_id: str, fingerprint: str
    ) -> bool:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT 1 FROM swarm_reviews WHERE user_id = ? AND source = ?"
                " AND source_id = ? AND fingerprint = ?",
                (user_id, source, source_id, fingerprint),
            ).fetchone()
        return row is not None

    @staticmethod
    def _review(row: Any) -> dict[str, Any]:
        data = dict(row)
        try:
            data["problems"] = json.loads(str(data.pop("problems_json", "[]") or "[]"))
        except ValueError:
            data["problems"] = []
        data["lesson_id"] = data.get("lesson_id")
        return data

    def record_review(
        self,
        user_id: str,
        *,
        source: str,
        source_id: str,
        job_kind: str,
        title: str,
        verdict: str,
        summary: str,
        problems: list[str],
        status: str,
        fingerprint: str,
        fix_id: str = "",
        lesson_id: int | None = None,
        proposal_id: str = "",
        reviewed_at: str,
    ) -> dict[str, Any]:
        review_id = f"rev_{uuid4().hex[:12]}"
        stamp = _now_iso()
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT OR IGNORE INTO swarm_reviews"
                " (id, user_id, source, source_id, job_kind, title, verdict, summary,"
                "  problems_json, status, fingerprint, fix_id, lesson_id, proposal_id,"
                "  reviewed_at, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    review_id,
                    user_id,
                    source,
                    source_id,
                    job_kind,
                    _one_line(title, 160),
                    verdict,
                    _one_line(summary, 400),
                    json.dumps(problems, ensure_ascii=True),
                    status,
                    fingerprint,
                    fix_id,
                    lesson_id,
                    proposal_id,
                    reviewed_at,
                    stamp,
                ),
            )
            connection.commit()
            row = connection.execute(
                "SELECT * FROM swarm_reviews WHERE user_id = ? AND source = ?"
                " AND source_id = ? AND fingerprint = ?",
                (user_id, source, source_id, fingerprint),
            ).fetchone()
        if row is None:  # pragma: no cover - the insert just succeeded
            raise RuntimeError("The swarm review could not be read after saving.")
        return self._review(row)

    def list_reviews(
        self,
        user_id: str,
        *,
        include_all: bool = False,
        limit: int = 100,
        source: str | None = None,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if not include_all:
            clauses.append("user_id = ?")
            params.append(user_id)
        if source and str(source).strip():
            clauses.append("source = ?")
            params.append(str(source).strip())
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(max(1, min(int(limit), 200)))
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT * FROM swarm_reviews " + where
                + " ORDER BY reviewed_at DESC, id DESC LIMIT ?",
                tuple(params),
            ).fetchall()
        return [self._review(row) for row in rows]

    # -------------------------------------------------------------- fixes
    def has_fix(
        self, user_id: str, source: str, source_id: str, action: str
    ) -> bool:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT 1 FROM swarm_fixes WHERE user_id = ? AND source = ?"
                " AND source_id = ? AND action = ? AND status = 'applied'",
                (user_id, source, source_id, action),
            ).fetchone()
        return row is not None

    @staticmethod
    def _fix(row: Any) -> dict[str, Any]:
        data = dict(row)
        for key in ("before_json", "after_json"):
            try:
                data[key.removesuffix("_json")] = json.loads(str(data.pop(key, "{}") or "{}"))
            except ValueError:
                data[key.removesuffix("_json")] = {}
        return data

    def record_fix(
        self,
        user_id: str,
        *,
        review_id: str,
        source: str,
        source_id: str,
        action: str,
        status: str,
        detail: str,
        before: dict[str, Any] | None = None,
        after: dict[str, Any] | None = None,
        proposal_id: str = "",
        created_at: str | None = None,
    ) -> dict[str, Any]:
        fix_id = f"fix_{uuid4().hex[:12]}"
        stamp = created_at or _now_iso()
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO swarm_fixes"
                " (id, user_id, review_id, source, source_id, action, status, detail,"
                "  before_json, after_json, proposal_id, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    fix_id,
                    user_id,
                    review_id,
                    source,
                    source_id,
                    action,
                    status,
                    _one_line(detail, 600),
                    json.dumps(before or {}, ensure_ascii=True),
                    json.dumps(after or {}, ensure_ascii=True),
                    proposal_id,
                    stamp,
                ),
            )
            connection.commit()
            row = connection.execute(
                "SELECT * FROM swarm_fixes WHERE id = ?", (fix_id,)
            ).fetchone()
        if row is None:  # pragma: no cover - the insert just succeeded
            raise RuntimeError("The swarm fix could not be read after saving.")
        return self._fix(row)

    # ------------------------------------------------------------ reports
    @staticmethod
    def _report(row: Any) -> dict[str, Any]:
        data = dict(row)
        try:
            payload = json.loads(str(data.pop("report_json", "{}") or "{}"))
        except ValueError:
            payload = {}
        if not isinstance(payload, dict):
            payload = {}
        payload.update(
            {
                "id": int(data.get("id") or 0),
                "report_date": data.get("report_date") or "",
                "summary": data.get("summary") or "",
                "reviewed": int(data.get("reviewed") or 0),
                "fixed_count": int(data.get("fixed") or 0),
                "needs_owner_count": int(data.get("needs_owner") or 0),
                "started_at": data.get("started_at") or "",
                "finished_at": data.get("finished_at") or "",
                "created_at": data.get("created_at") or "",
                "updated_at": data.get("updated_at") or "",
            }
        )
        payload.setdefault("broke", [])
        payload.setdefault("fixed", [])
        payload.setdefault("needs_owner", [])
        return payload

    def list_reports(self, user_id: str, *, limit: int = 7) -> list[dict[str, Any]]:
        capped = max(1, min(int(limit), 60))
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT * FROM swarm_reports WHERE user_id = ?"
                " ORDER BY report_date DESC, id DESC LIMIT ?",
                (user_id, capped),
            ).fetchall()
        return [self._report(row) for row in rows]

    def set_last_auto_sweep(self, user_id: str, now: datetime) -> None:
        _write_setting(self.path, f"swarm_last_auto_sweep:{user_id}", _now_iso(now))

    def last_auto_sweep(self, user_id: str) -> str:
        return _read_setting(self.path, f"swarm_last_auto_sweep:{user_id}")

    def get_report(self, user_id: str, report_date: str | None = None) -> dict[str, Any] | None:
        with closing(connect(self.path)) as connection:
            if report_date:
                row = connection.execute(
                    "SELECT * FROM swarm_reports WHERE user_id = ? AND report_date = ?",
                    (user_id, report_date),
                ).fetchone()
            else:
                row = connection.execute(
                    "SELECT * FROM swarm_reports WHERE user_id = ?"
                    " ORDER BY report_date DESC, id DESC LIMIT 1",
                    (user_id,),
                ).fetchone()
        return self._report(row) if row is not None else None

    def save_report(
        self,
        user_id: str,
        *,
        report_date: str,
        started_at: str,
        finished_at: str,
        findings: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Merge one sweep into the morning report for ``report_date``."""
        existing = self.get_report(user_id, report_date)
        if existing:
            payload = {
                "report_date": report_date,
                "sweeps": int(existing.get("sweeps") or 0),
                "broke": list(existing.get("broke") or []),
                "fixed": list(existing.get("fixed") or []),
                "needs_owner": list(existing.get("needs_owner") or []),
                "reviewed": int(existing.get("reviewed") or 0),
                "first_started_at": existing.get("first_started_at") or started_at,
            }
        else:
            payload = {
                "report_date": report_date,
                "sweeps": 0,
                "broke": [],
                "fixed": [],
                "needs_owner": [],
                "reviewed": 0,
                "first_started_at": started_at,
            }
        payload["sweeps"] += 1

        def add_unique(key: str, item: dict[str, Any]) -> None:
            review_id = item.get("review_id")
            if review_id and any(row.get("review_id") == review_id for row in payload[key]):
                return
            payload[key].append(item)

        for finding in findings:
            review = finding["review"]
            fix = finding.get("fix")
            payload["reviewed"] += 1
            review_id = review["id"]
            if review["verdict"] != "pass":
                add_unique(
                    "broke",
                    {
                        "review_id": review_id,
                        "source": review["source"],
                        "source_id": review["source_id"],
                        "title": review["title"],
                        "verdict": review["verdict"],
                        "problems": review.get("problems") or [],
                        "summary": review.get("summary") or "",
                    },
                )
            if fix is None:
                continue
            base = {
                "review_id": review_id,
                "source": review["source"],
                "source_id": review["source_id"],
                "title": review["title"],
                "action": fix["action"],
                "detail": fix["detail"],
                "proposal_id": fix.get("proposal_id") or "",
                "fix_id": fix["id"],
            }
            if fix["status"] == "applied":
                add_unique("fixed", base)
            elif fix["status"] in {"needs_owner", "failed"}:
                add_unique("needs_owner", base)

        broke = len(payload["broke"])
        fixed = len(payload["fixed"])
        needs = len(payload["needs_owner"])
        if broke == 0 and fixed == 0 and needs == 0:
            summary = "No failed or weak jobs found."
        else:
            summary = (
                f"{broke} job(s) had problems, {fixed} fixed safely,"
                f" {needs} need your OK."
            )
        payload["summary"] = summary
        payload["started_at"] = payload.get("first_started_at") or started_at
        payload["finished_at"] = finished_at
        stamp = _now_iso()
        encoded = json.dumps(payload, ensure_ascii=True)
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO swarm_reports"
                " (user_id, report_date, started_at, finished_at, reviewed, fixed,"
                "  needs_owner, summary, report_json, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT(user_id, report_date) DO UPDATE SET"
                "  started_at = excluded.started_at, finished_at = excluded.finished_at,"
                "  reviewed = excluded.reviewed, fixed = excluded.fixed,"
                "  needs_owner = excluded.needs_owner, summary = excluded.summary,"
                "  report_json = excluded.report_json, updated_at = excluded.updated_at",
                (
                    user_id,
                    report_date,
                    payload["started_at"],
                    finished_at,
                    int(payload["reviewed"]),
                    fixed,
                    needs,
                    summary,
                    encoded,
                    existing["created_at"] if existing else stamp,
                    stamp,
                ),
            )
            connection.commit()
        saved = self.get_report(user_id, report_date)
        if saved is None:  # pragma: no cover - the upsert just succeeded
            raise RuntimeError("The swarm report could not be read after saving.")
        return saved


# ---------------------------------------------------------------------------
# Reviewer
# ---------------------------------------------------------------------------


def _site_problems(site: dict[str, Any], html: str | None = None) -> list[str]:
    """Specific problems for one built site: launch checklist, guide, publish."""
    from app.services.launch_checklist import evaluate_build
    from app.services.site_guide import evaluate_guide

    kind = str(site.get("kind") or "site")
    document = site.get("html") or "" if html is None else html
    problems: list[str] = []
    if not document.strip():
        problems.append("The saved page is empty.")
    else:
        checklist = evaluate_build(document, kind=kind)
        for point in checklist.get("points") or []:
            if point.get("severity") == "required" and not point.get("passed"):
                problems.append(
                    f"Checklist: {point.get('title') or point.get('id')}: "
                    f"{point.get('reason') or 'required point failed'}"
                )
        if kind == "site":
            guide = evaluate_guide(document)
            for item in (guide.get("missing") or [])[:4]:
                problems.append(f"Guide check: {item}")
    if site.get("publish_error"):
        problems.append(f"Publish failed: {site.get('publish_error')}")
    elif str(site.get("publish_status") or "").lower() == "failed":
        problems.append("Publish failed without a saved error.")
    return problems


def _review_sites(
    path: Path, user_id: str, cutoff: datetime, *, stamp: str
) -> list[dict[str, Any]]:
    from app.services.built_site_store import BuiltSiteStore
    from app.services.launch_checklist import html_hash

    store = BuiltSiteStore(path)
    findings: list[dict[str, Any]] = []
    for summary in store.list(user_id)[:200]:
        if len(findings) >= MAX_SITES:
            break
        if not _recent(summary.get("updated_at") or summary.get("created_at"), cutoff):
            continue
        site = store.get(str(summary["id"]), user_id)
        if site is None:
            continue
        site_id = str(site["id"])
        title = str(site.get("title") or "Untitled site")
        status = str(site.get("status") or "")
        published = bool(site.get("published"))
        approved = bool(site.get("owner_approved"))
        action_url = "/websites"
        extra: dict[str, Any] = {"html_hash": html_hash(site.get("html") or "")}
        if status == "failed":
            error = str(site.get("error") or "the build stopped without a saved error")
            problems = [f"Build failed: {error}"]
            verdict = "fail"
            finding = {
                "source": "built_site",
                "source_id": site_id,
                "job_kind": "site_build",
                "title": title,
                "verdict": verdict,
                "summary": f"Site build failed: {error}",
                "problems": problems,
                "fingerprint_payload": {"verdict": verdict, "problems": problems},
                "action_url": action_url,
                "fix_spec": {
                    "action": "rebuild_site",
                    "mode": "gate",
                    "detail": (
                        "A rebuild uses model credit, so it needs your OK."
                        " The swarm did not rebuild the site."
                    ),
                    "proposal": {
                        "title": f"Rebuild failed site: {title}",
                        "reason": "; ".join(problems),
                        "exact_change": (
                            "Open Websites, check the brief, then rebuild this site."
                        ),
                        "risk": "medium",
                    },
                },
            }
            findings.append(finding)
            continue
        if status != "ready":
            continue
        problems = _site_problems(site)
        verdict = "weak" if problems else "pass"
        extra["published"] = published
        extra["owner_approved"] = approved
        if not problems:
            findings.append(
                {
                    "source": "built_site",
                    "source_id": site_id,
                    "job_kind": "site_build",
                    "title": title,
                    "verdict": "pass",
                    "summary": "Site passed the launch checklist and guide check.",
                    "problems": [],
                    "fingerprint_payload": {"verdict": "pass", **extra},
                    "action_url": action_url,
                    "fix_spec": None,
                }
            )
            continue
        publish_problem = any(item.startswith("Publish failed") for item in problems)
        gate: dict[str, Any] | None = None
        if publish_problem or published:
            gate = {
                "action": "publish_site",
                "mode": "gate",
                "detail": (
                    "This site is live. Publishing and edits to a live site need your OK."
                    " The swarm did not change or publish it."
                ),
                "proposal": {
                    "title": f"Fix published site: {title}",
                    "reason": "; ".join(problems),
                    "exact_change": (
                        "Open Websites, fix the checklist problems, then publish"
                        " the site yourself."
                    ),
                    "risk": "high",
                },
            }
        elif approved:
            gate = {
                "action": "edit_approved_site",
                "mode": "gate",
                "detail": (
                    "This site was approved by you. A content change needs your OK."
                    " The swarm did not change it."
                ),
                "proposal": {
                    "title": f"Fix approved site: {title}",
                    "reason": "; ".join(problems),
                    "exact_change": (
                        "Open Websites, fix the checklist problems, then approve"
                        " the site again."
                    ),
                    "risk": "medium",
                },
            }
        findings.append(
            {
                "source": "built_site",
                "source_id": site_id,
                "job_kind": "site_build",
                "title": title,
                "verdict": verdict,
                "summary": f"Site has {len(problems)} problem(s).",
                "problems": problems,
                "fingerprint_payload": {
                    "verdict": verdict,
                    "problems": problems,
                    **extra,
                },
                "action_url": action_url,
                "fix_spec": gate
                or {
                    "action": "site_adjust",
                    "mode": "safe",
                    "site_id": site_id,
                },
            }
        )
    return findings


def _reel_retryable(error: str) -> bool:
    lower = error.lower()
    if any(hint in lower for hint in _INPUT_HINTS):
        return False
    return any(hint in lower for hint in _TRANSIENT_HINTS)


def _review_reels(
    path: Path, user_id: str, cutoff: datetime, *, stamp: str
) -> list[dict[str, Any]]:
    from app.services.reel_store import ReelStore

    store = ReelStore(path)
    findings: list[dict[str, Any]] = []
    for job in store.list_jobs(user_id, limit=80):
        if len(findings) >= MAX_REELS:
            break
        if not _recent(job.get("updated_at") or job.get("created_at"), cutoff):
            continue
        job_id = str(job["id"])
        title = str(job.get("title") or job.get("topic") or "Untitled reel")[:160]
        status = str(job.get("status") or "")
        result = job.get("result") if isinstance(job.get("result"), dict) else {}
        action_url = "/pipeline"
        problems: list[str] = []
        verdict = "pass"
        if status == "failed":
            error = str(job.get("error") or "the render stopped without a saved error")
            problems = [f"Render failed: {error}"]
            verdict = "fail"
        elif status in {"preview_ready", "done"}:
            if job.get("kind") == "clip" or str(job.get("source_type")) == "recording":
                candidates = job.get("candidates") or result.get("candidates") or []
                if not candidates:
                    problems = ["No clip candidates were found in the recording."]
                result = {}
                if status == "preview_ready" and not result.get("preview_video"):
                    problems = ["Preview finished without a preview video file."]
                elif status == "done" and not result.get("video"):
                    problems = ["Final render finished without a video file."]
                if not problems and not str(job.get("topic") or "").strip() and not str(
                    job.get("script") or ""
                ).strip():
                    problems = ["The reel has no topic or script."]
                    result = {}
            if problems:
                verdict = "weak"
        elif status == "candidates_ready":
            candidates = job.get("candidates") or result.get("candidates") or []
            if not candidates:
                problems = ["No clip candidates were found in the recording."]
                verdict = "weak"
            else:
                result = {}
        else:
            continue
        if verdict == "pass":
            findings.append(
                {
                    "source": "reel_job",
                    "source_id": job_id,
                    "job_kind": "reel",
                    "title": title,
                    "verdict": "pass",
                    "summary": "Reel finished with its expected output.",
                    "problems": [],
                    "fingerprint_payload": {
                        "verdict": "pass",
                        "status": status,
                        "output": sorted(str(key) for key in result.keys()),
                    },
                    "action_url": action_url,
                    "fix_spec": None,
                }
            )
            continue
        error_text = " ".join(problems)
        input_problem = any(
            hint in error_text.lower()
            for hint in ("not found", "upload", "no audio", "too short", "no clear", "no clip")
        ) or "no topic or script" in error_text.lower()
        safe_retry = not input_problem and _reel_retryable(error_text)
        find_fix: dict[str, Any]
        if safe_retry:
            find_fix = {
                "action": "retry_reel",
                "mode": "safe",
                "target_source": "reel_job",
                "target_id": job_id,
            }
        else:
            find_fix = {
                "action": "check_reel_render",
                "mode": "gate",
                "detail": (
                    "The render needs your input before a new try."
                    " The swarm did not start a new render."
                ),
                "proposal": {
                    "title": f"Check reel render: {title}",
                    "reason": "; ".join(problems),
                    "exact_change": (
                        "Open Pipeline, check the reel inputs, then start the render again."
                    ),
                    "risk": "medium",
                },
            }
        findings.append(
            {
                "source": "reel_job",
                "source_id": job_id,
                "job_kind": "reel",
                "title": title,
                "verdict": verdict,
                "summary": problems[0],
                "problems": problems,
                "fingerprint_payload": {
                    "verdict": verdict,
                    "problems": problems,
                    "status": status,
                    "result_keys": sorted(str(key) for key in result.keys()),
                },
                "action_url": action_url,
                "fix_spec": find_fix,
            }
        )
    return findings


def _review_outreach(
    path: Path, user_id: str, cutoff: datetime, *, stamp: str
) -> list[dict[str, Any]]:
    from app.services.researcher_store import ResearcherStore

    leads = ResearcherStore(path).list_leads(user_id, limit=200)
    findings: list[dict[str, Any]] = []
    for lead in leads:
        if len(findings) >= MAX_LEADS:
            break
        if not _recent(lead.get("updated_at") or lead.get("created_at"), cutoff):
            continue
        status = str(lead.get("status") or "")
        error = str(lead.get("outreach_error") or "").strip()
        if status not in {"failed", "paused"} and not error:
            continue
        if not error:
            error = "the outreach send failed without a saved error"
        lead_id = str(lead["id"])
        label = str(
            lead.get("name") or lead.get("email") or lead.get("company") or lead_id
        )[:160]
        recipient = str(lead.get("email") or label)
        problems = [f"Outreach to {recipient} failed: {error}"]
        failures = int(lead.get("send_failure_count") or 0)
        if failures > 1:
            problems.append(f"Failed send attempts so far: {failures}.")
        verdict = "fail" if status in {"failed", "paused"} else "weak"
        findings.append(
            {
                "source": "outreach",
                "source_id": lead_id,
                "job_kind": "email",
                "title": f"Outreach: {label}",
                "verdict": verdict,
                "summary": problems[0],
                "problems": problems,
                "fingerprint_payload": {
                    "verdict": verdict,
                    "problems": problems,
                    "status": status,
                    "failures": failures,
                },
                "action_url": "/pipeline",
                "fix_spec": {
                    "action": "retry_outreach",
                    "mode": "gate",
                    "detail": (
                        "External messages always need your OK."
                        " The swarm did not send an email."
                    ),
                    "proposal": {
                        "title": f"Retry outreach email: {label}",
                        "reason": "; ".join(problems),
                        "exact_change": (
                            f"Open Pipeline, check lead {label}, fix the cause,"
                            " then approve the lead and send it yourself."
                        ),
                        "risk": "medium",
                    },
                },
            }
        )
    return findings


def _long_job_failure_problems(job: dict[str, Any]) -> list[str]:
    problems: list[str] = []
    for step in job.get("steps") or []:
        if step.get("status") == "failed":
            err = str(step.get("error") or "").strip()
            label = str(step.get("title") or step.get("key") or "step")
            if err:
                problems.append(f"Step '{label}' failed: {err}")
    if not problems:
        err = str(job.get("error") or "").strip()
        if err:
            problems.append(f"Job paused: {err}")
    if not problems:
        problems.append("The job did not finish its saved steps.")
    return problems[:4]


def _review_runs(
    path: Path, user_id: str, cutoff: datetime, *, stamp: str
) -> list[dict[str, Any]]:
    from app.services.long_jobs import LongJobStore

    runs_store = RunLogStore(path)
    runs = runs_store.list_runs(user_id, limit=120).get("items") or []
    long_store = LongJobStore(path)
    findings: list[dict[str, Any]] = []
    for run in runs:
        if len(findings) >= MAX_RUNS:
            break
        if not _recent(run.get("updated_at") or run.get("started_at"), cutoff):
            continue
        outcome = str(run.get("outcome") or "")
        error = str(run.get("error") or "").strip()
        if outcome == "stopped":
            if "budget" not in error.lower():
                continue
            outcome = "blocked"
        if outcome not in {"failed", "blocked"}:
            continue
        run_id = str(run["id"])
        full_run = runs_store.get_run(run_id, include_all=True, include_steps=True)
        if full_run is not None:
            run = full_run
        kind = str(run.get("kind") or "job")
        title = str(run.get("title") or kind_label(kind))[:160]
        job_ref = str(run.get("job_ref") or "")
        job = long_store.get_job(job_ref, user_id) if job_ref else None
        job_kind = kind_for_job(job.get("kind")) if job else kind
        action_url = "/pipeline"
        problems: list[str] = []
        if outcome == "blocked":
            problems = [
                f"Blocked by the money guard: {error or 'spend limit reached'}"
            ]
            verdict = "blocked"
            fix_spec = {
                "action": "approve_spend",
                "mode": "gate",
                "detail": (
                    "The money guard blocked this run. The swarm cannot spend money"
                    " or raise limits."
                ),
                "proposal": {
                    "title": f"Review blocked run: {title}",
                    "reason": "; ".join(problems),
                    "exact_change": (
                        "Open Pipeline, check the budget limit, then raise it or"
                        " retry the run yourself."
                    ),
                    "risk": "high",
                },
            }
        else:
            failed_steps = [
                f"Step '{step.get('title') or step.get('key') or 'step'}' failed: {step.get('error')}"
                for step in run.get("steps") or []
                if step.get("status") == "failed" and step.get("error")
            ]
            problems = failed_steps[:4] or [f"The run failed: {error or 'no saved error'}"]
            if error and not any(error in item for item in problems):
                problems.append(f"Run error: {error}")
            verdict = "fail"
            job_kind_raw = str(job.get("kind") or "") if job else ""
            job_status = str(job.get("status") or "") if job else ""
            retryable_job = (
                job is not None
                and job_kind_raw in SAFE_LONG_JOB_KINDS
                and job_status in {"paused", "failed"}
                and not job.get("stop_requested")
                and not job.get("awaiting_owner")
            )
            from app.services.long_jobs import is_temporary_error

            temporary = False
            if retryable_job:
                try:
                    temporary = bool(is_temporary_error(ValueError(error or " ".join(problems))))
                except Exception:  # noqa: BLE001 - keep the failure visible
                    temporary = False
                if not temporary:
                    temporary = any(hint in " ".join(problems).lower() for hint in _TRANSIENT_HINTS)
            if retryable_job and temporary:
                fix_spec = {
                    "action": "retry_long_job",
                    "mode": "safe",
                    "job_id": job_ref,
                    "target_source": "long_job",
                    "target_id": job_ref,
                }
            elif job is not None and job_kind_raw in RISKY_LONG_JOB_KINDS:
                gate_action, gate_risk = RISKY_LONG_JOB_KINDS[job_kind_raw]
                if job_kind_raw == "outreach_batch":
                    detail = (
                        "This job sends external email. It needs your OK to continue."
                        " The swarm did not resume it."
                    )
                    exact = (
                        "Open Pipeline, check the failed step, then resume this"
                        " outreach job yourself."
                    )
                    proposal_title = f"Resume outreach job: {title}"
                elif job_kind_raw == "site_build":
                    detail = (
                        "A build retry can use model credit. It needs your OK."
                        " The swarm did not resume it."
                    )
                    exact = (
                        "Open Pipeline, check the failed step, then resume this"
                        " build job yourself."
                    )
                    proposal_title = f"Resume build job: {title}"
                else:
                    detail = (
                        "Hosted browser actions can change outside accounts."
                        " They need your OK. The swarm did not resume it."
                    )
                    exact = (
                        "Open Pipeline, check the failed step, then resume this"
                        " job yourself."
                    )
                    proposal_title = f"Resume browser job: {title}"
                fix_spec = {
                    "action": gate_action,
                    "mode": "gate",
                    "detail": detail,
                    "proposal": {
                        "title": proposal_title,
                        "reason": "; ".join(problems),
                        "exact_change": exact,
                        "risk": gate_risk,
                    },
                }
            elif job is not None and job_kind_raw in SAFE_LONG_JOB_KINDS:
                fix_spec = {
                    "action": "review_run",
                    "mode": "none",
                    "detail": (
                        "The error is not temporary, so the swarm did not retry the job."
                        " Check it in Pipeline."
                    ),
                }
            elif kind in {"email", "outreach"}:
                fix_spec = {
                    "action": "retry_failed_outreach",
                    "mode": "gate",
                    "detail": (
                        "External messages always need your OK."
                        " The swarm did not send or retry any email."
                    ),
                    "proposal": {
                        "title": f"Retry failed outreach: {title}",
                        "reason": "; ".join(problems),
                        "exact_change": (
                            "Open Pipeline, check the lead and sender, then send"
                            " or retry it yourself."
                        ),
                        "risk": "medium",
                    },
                }
            elif kind == "site_build":
                fix_spec = {
                    "action": "retry_failed_build",
                    "mode": "gate",
                    "detail": (
                        "A build retry uses model credit, so it needs your OK."
                        " The swarm did not retry it."
                    ),
                    "proposal": {
                        "title": f"Retry failed build: {title}",
                        "reason": "; ".join(problems),
                        "exact_change": (
                            "Open Pipeline or Builder, check the cause, then start"
                            " the build again."
                        ),
                        "risk": "medium",
                    },
                }
            else:
                fix_spec = {
                    "action": "review_run",
                    "mode": "none",
                    "detail": (
                        "No safe automatic retry is available. Check the run in Pipeline."
                    ),
                }
        findings.append(
            {
                "source": "run",
                "source_id": run_id,
                "job_kind": job_kind,
                "title": title,
                "verdict": verdict,
                "summary": problems[0],
                "problems": problems,
                "fingerprint_payload": {
                    "verdict": verdict,
                    "problems": problems,
                    "outcome": outcome,
                },
                "action_url": action_url,
                "fix_spec": fix_spec,
            }
        )
    return findings


def _lesson_for(finding: dict[str, Any]) -> str:
    source = finding["source"]
    problems = finding.get("problems") or []
    first = str(problems[0] if problems else finding.get("summary") or "the job failed")
    if source == "built_site":
        base = f"Site check: {first}. Clear this before the next build."
    elif source == "reel_job":
        base = f"Reel check: {first}. Check the inputs before the next render."
    elif source == "outreach":
        base = f"Outreach check: {first}. Fix the lead or sender before the next send."
    else:
        label = kind_label(finding.get("job_kind") or "job")
        base = f"{label} check: {first}. Read the failed step before the next run."
    return _one_line(base, 200)


# ---------------------------------------------------------------------------
# Fixer helpers
# ---------------------------------------------------------------------------


def _proposal_id(
    owner_store: Any,
    user_id: str,
    proposal: dict[str, Any] | None,
    *,
    pending_cache: dict[str, str],
) -> str:
    """Create one pending owner proposal, reusing a pending one with the same title."""
    if not proposal:
        return ""
    title = _one_line(proposal.get("title") or "Swarm fix", 200)
    if not title:
        return ""
    key = title.lower()
    if key in pending_cache:
        return pending_cache[key]
    existing = owner_store.list_proposals(user_id, status="pending", limit=200)
    for row in existing:
        if str(row.get("title") or "").strip().lower() == key:
            pending_cache[key] = str(row["id"])
            return pending_cache[key]
    try:
        created = owner_store.create_proposal(
            user_id,
            title=title,
            reason=str(proposal.get("reason") or "A job needs the owner's OK."),
            exact_change=str(proposal.get("exact_change") or ""),
            risk=str(proposal.get("risk") or "medium"),
        )
    except Exception:  # noqa: BLE001 - a proposal failure must not hide the review
        logger.exception("Could not save a fix proposal for %s", title)
        return ""
    pending_cache[key] = str(created["id"])
    return pending_cache[key]


def _apply_site_adjust(
    path: Path, user_id: str, finding: dict[str, Any]
) -> dict[str, Any]:
    from app.services.built_site_store import BuiltSiteStore
    from app.services.launch_checklist import fix_safe_gaps

    site_id = str(finding["source_id"])
    store = BuiltSiteStore(path)
    site = store.get(site_id, user_id)
    if site is None:
        return {"action": "site_adjust", "status": "failed", "detail": "The site is gone."}
    if site.get("status") != "ready":
        return {
            "action": "site_adjust",
            "status": "needs_owner",
            "detail": "The site is not ready, so no safe edit was made.",
        }
    if site.get("published") or site.get("owner_approved"):
        return {
            "action": "site_adjust",
            "status": "needs_owner",
            "detail": (
                "This site is live or approved. The swarm did not change it;"
                " it needs your OK."
            ),
        }
    html = str(site.get("html") or "")
    kind = str(site.get("kind") or "site")
    before_problems = _site_problems(site, html)
    fixed_html, fixed_ids = fix_safe_gaps(html, kind=kind)
    if not fixed_ids or fixed_html == html:
        return {
            "action": "site_adjust",
            "status": "needs_owner",
            "detail": (
                "No safe automatic checklist fix exists for this site."
                " Edit it in Builder."
            ),
            "before": {"problems": before_problems},
        }
    updated = store.save_html(site_id, user_id, fixed_html)
    remaining = _site_problems(updated)
    detail = (
        f"Applied safe checklist fix(es) {fixed_ids} to the site."
        if not remaining
        else (
            f"Applied safe checklist fix(es) {fixed_ids}, but"
            f" {len(remaining)} problem(s) still need your OK."
        )
    )
    return {
        "action": "site_adjust",
        "status": "applied" if not remaining else "needs_owner",
        "detail": detail,
        "before": {"problems": before_problems, "launch_ready": bool(site.get("launch_ready"))},
        "after": {
            "fixed_ids": fixed_ids,
            "remaining_problems": remaining,
            "launch_ready": bool(updated.get("launch_ready")),
        },
    }


def _apply_reel_retry(
    path: Path,
    user_id: str,
    finding: dict[str, Any],
    *,
    reel_runner: Callable[[str, Any], None] | None,
) -> dict[str, Any]:
    from app.services.reel_jobs import start_job
    from app.services.reel_store import ReelStore

    source_id = str(finding["source_id"])
    store = ReelStore(path)
    source = store.get_job(source_id, user_id)
    if source is None:
        return {"action": "retry_reel", "status": "failed", "detail": "The reel job is gone."}
    fields = {
        key: source.get(key)
        for key in (
            "client_id",
            "brand",
            "series",
            "kind",
            "title",
            "source_type",
            "topic",
            "script",
            "upload_id",
            "voice_upload_id",
            "voice_name",
            "style_id",
            "style_md",
            "template",
            "reference_ids",
            "parent_id",
            "clip_id",
            "clip_start",
            "clip_end",
            "clip_label",
            "phase",
        )
    }
    retry = store.create_job(user_id, fields)
    retry_id = str(retry.get("id") or "")
    runner = reel_runner or (lambda job_id, reel_store: start_job(job_id, reel_store))
    try:
        runner(retry_id, store)
    except Exception as exc:  # noqa: BLE001 - keep the failure visible
        store.update_job(
            retry_id,
            status="failed",
            stage="failed",
            error=f"The retry could not start: {exc}"[:500],
        )
        return {
            "action": "retry_reel",
            "status": "failed",
            "detail": f"A new render could not start: {exc}",
            "before": {"job_id": source_id},
            "after": {"new_job_id": retry_id},
        }
    return {
        "action": "retry_reel",
        "status": "applied",
        "detail": f"Started a new render job {retry_id} from the same inputs.",
        "before": {"job_id": source_id, "status": source.get("status")},
        "after": {"new_job_id": retry_id},
    }


def run_swarm_sweep(
    database_path: str | Path,
    *,
    user_id: str | None = None,
    now: datetime | None = None,
    window_hours: int = DEFAULT_WINDOW_HOURS,
    app: Any = None,
    reel_runner: Callable[[str, Any], None] | None = None,
    job_runner: Callable[[str, str, Path], None] | None = None,
) -> dict[str, Any]:
    """Review recent jobs, fix safely, teach lessons and write the morning report."""
    from app.services.autonomy_store import AutonomyStore
    from app.services.long_job_runners import start_job_runner
    from app.services.long_jobs import LongJobStore
    from app.services.owner_store import OwnerStore
    from app.services.quote_intake import resolve_owner_user_id

    path = Path(database_path)
    initialize(path)
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    moment = moment.astimezone(timezone.utc)
    stamp = _now_iso(moment)
    owner = user_id or resolve_owner_user_id(path)
    cutoff = moment - timedelta(hours=max(1, int(window_hours)))

    store = AgentSwarmStore(path)
    token = store.claim_lock(owner)
    if token is None:
        return {"status": "skipped", "reason": "A swarm sweep is already running.", "user_id": owner}

    findings: list[dict[str, Any]] = []
    started_at = stamp
    try:
        findings.extend(_review_sites(path, owner, cutoff, stamp=stamp))
        findings.extend(_review_reels(path, owner, cutoff, stamp=stamp))
        findings.extend(_review_outreach(path, owner, cutoff, stamp=stamp))
        findings.extend(_review_runs(path, owner, cutoff, stamp=stamp))

        lessons = RunLessonStore(path)
        notices = AutonomyStore(path)
        owner_store = OwnerStore(path)
        pending_cache: dict[str, str] = {}
        night = is_quiet_hours(moment)
        recorded: list[dict[str, Any]] = []
        review_count = 0
        fixed_count = 0
        needs_count = 0
        for finding in findings:
            try:
                fingerprint = _fingerprint(
                    {
                        "source": finding["source"],
                        "source_id": finding["source_id"],
                        **finding["fingerprint_payload"],
                    }
                )
                if store.has_review(
                    owner, finding["source"], finding["source_id"], fingerprint
                ):
                    continue
                spec = finding.get("fix_spec")
                fix: dict[str, Any] | None = None
                proposal_id = ""
                if finding["verdict"] != "pass" and spec:
                    mode = spec.get("mode")
                    if mode == "safe":
                        action = str(spec.get("action") or "")
                        if action == "site_adjust":
                            try:
                                result = _apply_site_adjust(path, owner, finding)
                            except Exception as exc:  # noqa: BLE001
                                logger.exception("Site adjust failed for %s", finding["source_id"])
                                result = {
                                    "action": action,
                                    "status": "failed",
                                    "detail": f"The safe site fix failed: {exc}",
                                }
                        elif action == "retry_reel":
                            target_source = str(spec.get("target_source") or "reel_job")
                            target_id = str(spec.get("target_id") or finding["source_id"])
                            if store.has_fix(owner, target_source, target_id, "retry_reel"):
                                result = {
                                    "action": "check_reel_render",
                                    "status": "needs_owner",
                                    "detail": (
                                        "The swarm already retried this render once."
                                        " Check the reel inputs."
                                    ),
                                }
                            else:
                                try:
                                    result = _apply_reel_retry(
                                        path, owner, finding, reel_runner=reel_runner
                                    )
                                except Exception as exc:  # noqa: BLE001
                                    logger.exception("Reel retry failed for %s", finding["source_id"])
                                    result = {
                                        "action": "retry_reel",
                                        "status": "failed",
                                        "detail": f"The new render could not be created: {exc}",
                                    }
                        elif action == "retry_long_job":
                            job_id = str(spec.get("job_id") or "")
                            target_source = str(spec.get("target_source") or "long_job")
                            target_id = str(spec.get("target_id") or job_id)
                            if store.has_fix(owner, target_source, target_id, "retry_long_job"):
                                result = {
                                    "action": "review_run",
                                    "status": "needs_owner",
                                    "detail": (
                                        "The swarm already retried this job once."
                                        " Check it in Pipeline."
                                    ),
                                }
                            else:
                                long_store = LongJobStore(path)
                                job = long_store.get_job(job_id, owner)
                                if (
                                    job is None
                                    or job.get("status") not in {"paused", "failed"}
                                    or job.get("stop_requested")
                                    or job.get("awaiting_owner")
                                    or job.get("kind") not in SAFE_LONG_JOB_KINDS
                                ):
                                    result = {
                                        "action": "review_run",
                                        "status": "needs_owner",
                                        "detail": (
                                            "The job is not in a safe state to retry."
                                            " Check it in Pipeline."
                                        ),
                                    }
                                else:
                                    try:
                                        long_store.resume_job(job_id, owner)
                                        runner = job_runner or (
                                            lambda jid, uid, db_path: start_job_runner(
                                                jid, uid, db_path, app=app
                                            )
                                        )
                                        runner(job_id, owner, path)
                                        result = {
                                            "action": "retry_long_job",
                                            "status": "applied",
                                            "detail": (
                                                f"Resumed the long job from its saved step"
                                                f" after a temporary error."
                                            ),
                                            "before": {"job_id": job_id, "status": job.get("status")},
                                            "after": {"job_id": job_id, "status": "running"},
                                        }
                                    except Exception as exc:  # noqa: BLE001
                                        logger.exception("Long job retry failed for %s", job_id)
                                        try:
                                            long_store.pause_job(
                                                job_id, owner, error=f"Swarm retry failed: {exc}"
                                            )
                                        except Exception:  # noqa: BLE001
                                            pass
                                        result = {
                                            "action": "retry_long_job",
                                            "status": "failed",
                                            "detail": f"The job retry could not start: {exc}",
                                        }
                        else:
                            result = {
                                "action": action or "safe_fix",
                                "status": "needs_owner",
                                "detail": "No safe fixer is registered for this action.",
                            }
                    else:
                        action = str(spec.get("action") or "needs_owner")
                        proposal_id = _proposal_id(
                            owner_store,
                            owner,
                            spec.get("proposal"),
                            pending_cache=pending_cache,
                        )
                        result = {
                            "action": action,
                            "status": "needs_owner",
                            "detail": str(
                                spec.get("detail")
                                or "This change needs your OK. The swarm did not do it."
                            ),
                            "proposal_id": proposal_id,
                        }
                    if result.get("proposal_id"):
                        proposal_id = str(result["proposal_id"])
                    fix = store.record_fix(
                        owner,
                        review_id="",
                        source=str(spec.get("target_source") or finding["source"]),
                        source_id=str(spec.get("target_id") or finding["source_id"]),
                        action=str(result.get("action") or spec.get("action") or "fix"),
                        status=str(result.get("status") or "needs_owner"),
                        detail=str(result.get("detail") or ""),
                        before=result.get("before"),
                        after=result.get("after"),
                        proposal_id=proposal_id,
                        created_at=stamp,
                    )
                lesson_row = None
                if finding["verdict"] != "pass":
                    try:
                        lesson_row = lessons.remember(
                            owner,
                            finding["job_kind"],
                            _lesson_for(finding),
                            source_run_id=f"swarm:{finding['source']}:{finding['source_id']}:{fingerprint[:12]}",
                            now=stamp,
                        )
                    except Exception:  # noqa: BLE001 - learning must not stop review
                        logger.exception("Could not save a swarm lesson for %s", finding["source_id"])
                status = "pass"
                if fix is not None:
                    status = {
                        "applied": "fixed",
                        "needs_owner": "needs_owner",
                        "failed": "failed",
                    }.get(str(fix.get("status")), "needs_owner")
                review = store.record_review(
                    owner,
                    source=finding["source"],
                    source_id=finding["source_id"],
                    job_kind=finding["job_kind"],
                    title=finding["title"],
                    verdict=finding["verdict"],
                    summary=finding["summary"],
                    problems=list(finding.get("problems") or []),
                    status=status,
                    fingerprint=fingerprint,
                    fix_id=str(fix["id"]) if fix else "",
                    lesson_id=int(lesson_row["id"]) if lesson_row else None,
                    proposal_id=proposal_id,
                    reviewed_at=stamp,
                )
                if fix is not None and not fix.get("review_id"):
                    with closing(connect(path)) as connection:
                        connection.execute(
                            "UPDATE swarm_fixes SET review_id = ? WHERE id = ?",
                            (review["id"], fix["id"]),
                        )
                        connection.commit()
                    fix["review_id"] = review["id"]
                if finding["verdict"] != "pass":
                    body_parts = list(finding.get("problems") or [])[:3]
                    if fix is not None:
                        body_parts.append(str(fix.get("detail") or ""))
                    notices.add_notice(
                        owner,
                        f"swarm:{finding['source']}:{finding['source_id']}:{fingerprint[:16]}",
                        kind="swarm",
                        priority="urgent" if finding["verdict"] in {"fail", "blocked"} else "normal",
                        title=(
                            ("Fixed: " if status == "fixed" else "Needs you: ")
                            + f"Swarm reviewed {finding['title']}"
                        ),
                        body=" ".join(part for part in body_parts if part),
                        action_url=finding.get("action_url") or "/",
                        action_label="Open Nexus",
                        push_status="skipped",
                        created_at=stamp,
                    )
                recorded.append({"review": review, "fix": fix})
                review_count += 1
                if fix is not None and fix.get("status") == "applied":
                    fixed_count += 1
                if fix is not None and fix.get("status") in {"needs_owner", "failed"}:
                    needs_count += 1
            except Exception:  # noqa: BLE001 - one bad record must not stop the sweep
                logger.exception(
                    "Swarm could not finish review for %s %s",
                    finding.get("source"),
                    finding.get("source_id"),
                )
        finished_at = _now_iso()
        report_date = report_date_for(moment)
        report = store.save_report(
            owner,
            report_date=report_date,
            started_at=started_at,
            finished_at=finished_at,
            findings=recorded,
        )
        notices.add_notice(
            owner,
            f"swarm:report:{report_date}",
            kind="swarm_report",
            priority="normal",
            title=f"Morning report ready for {report_date}",
            body=report.get("summary") or "",
            action_url="/",
            action_label="Open Nexus",
            push_status="quiet" if night else "pending",
            created_at=finished_at,
        )
        return {
            "status": "ran",
            "user_id": owner,
            "report_date": report_date,
            "reviewed": review_count,
            "fixed": fixed_count,
            "needs_owner": needs_count,
            "report": report,
        }
    finally:
        store.release_lock(owner, token)


# ---------------------------------------------------------------------------
# Scheduler
# ---------------------------------------------------------------------------


def should_auto_sweep(path: Path, user_id: str, now: datetime) -> bool:
    """True only during overnight quiet hours, at most once per few hours."""
    if not is_quiet_hours(now):
        return False
    last = _parse_iso(_read_setting(path, f"swarm_last_auto_sweep:{user_id}"))
    if last is not None and now - last < timedelta(hours=AUTO_MIN_INTERVAL_HOURS):
        return False
    return True


def run_swarm_scheduler(
    stop: threading.Event,
    database_path: str | Path,
    *,
    app: Any = None,
    initial_delay: float = 45.0,
    interval: float = 900.0,
) -> None:
    """Overnight loop. The existing cron wake keeps the backend alive to run it."""
    if stop.wait(max(0.0, initial_delay)):
        return
    path = Path(database_path)
    while not stop.is_set():
        try:
            from app.services.quote_intake import resolve_owner_user_id

            owner = resolve_owner_user_id(path)
            now = datetime.now(timezone.utc)
            if should_auto_sweep(path, owner, now):
                result = run_swarm_sweep(path, user_id=owner, now=now, app=app)
                if result.get("status") == "ran":
                    _write_setting(path, f"swarm_last_auto_sweep:{owner}", _now_iso(now))
        except Exception:  # noqa: BLE001 - a scheduler fault must not stop the server
            logger.exception("Agent swarm scheduler pass failed.")
        if stop.wait(max(1.0, interval)):
            break


__all__ = [
    "AgentSwarmStore",
    "DEFAULT_WINDOW_HOURS",
    "is_quiet_hours",
    "report_date_for",
    "run_swarm_scheduler",
    "run_swarm_sweep",
    "should_auto_sweep",
]
