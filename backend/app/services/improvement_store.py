"""Self-improvement loop: proposals, trials, keep/revert and the core gate.

Nexus watches the run log for repeated failures per account and job kind and
proposes one small change with a measurable target and a minimum sample. A
safe change starts a trial on the next matching runs; it is kept only when real
recorded results prove the target and beat the baseline. Otherwise it reverts
automatically and writes a lesson. Anything that changes core settings, keys,
security, spending limits, published live sites or the core prompt/identity
waits for the owner's explicit OK and is never auto-applied.
"""

from __future__ import annotations

import hashlib
import json
import re
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.db import connect, initialize
from app.services.run_log import (
    RunLessonStore,
    RunLogStore,
    kind_label,
    normalize_kind,
    sanitize,
)

LOOP_SETTING = "self_improvement_enabled"
MAX_OPEN_PROPOSALS = 5
REPEAT_THRESHOLD = 2
DEFAULT_MIN_SAMPLE = 3
DEFAULT_TARGET_VALUE = 2 / 3
OPEN_STATUSES = ("proposed", "trialling", "awaiting_owner")
STATUSES = (
    "proposed",
    "trialling",
    "kept",
    "reverted",
    "awaiting_owner",
    "rejected",
)
STATUS_LABELS = {
    "proposed": "Proposed",
    "trialling": "Trial running",
    "kept": "Kept",
    "reverted": "Reverted",
    "awaiting_owner": "Waiting for your OK",
    "rejected": "Rejected",
}
CORE_CHANGE_TYPES = {
    "core_setting",
    "core_settings",
    "setting",
    "settings",
    "core_key",
    "key",
    "keys",
    "provider_key",
    "security",
    "spending_limit",
    "money_limit",
    "published_site",
    "publish_site",
    "core_prompt",
    "prompt_identity",
    "identity",
}
CORE_KEY_PREFIXES = (
    "core_",
    "app_settings:",
    "setting:",
    "settings:",
    "money_guard",
    "provider_key",
    "key:",
    "keys:",
    "secret:",
    "security:",
    "publish:",
    "site_publish:",
    "identity:",
    "core_prompt",
)
SECRET_PATTERNS = (
    re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]{6,}"),
    re.compile(r"(?i)((?:api[_-]?key|access[_-]?token|token|secret|password)\s*[:=]\s*)[^\s,;]+"),
    re.compile(r"\b(?:sk|gsk|pk|rk|xoxb|xoxp|ghp|glpat|re)[_-][A-Za-z0-9._-]{6,}\b"),
)


def _stamp(now: datetime | str | None = None) -> str:
    if isinstance(now, str) and now.strip():
        return now.strip()
    value = now if isinstance(now, datetime) else datetime.now(timezone.utc)
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat(timespec="seconds")


def _raw(value: Any, limit: int) -> str:
    raw = "" if value is None else str(value)
    return raw.replace("\x00", "").strip()[:limit]


def _one_line(value: Any, limit: int) -> str:
    return " ".join(_raw(value, max(limit * 3, limit)).split())[:limit]


def _load_json(raw: Any, fallback: Any) -> Any:
    if raw is None or raw == "":
        return fallback
    try:
        value = json.loads(str(raw))
    except (TypeError, ValueError):
        return fallback
    return value if isinstance(value, type(fallback)) else fallback


def _json_safe(value: Any, depth: int = 0) -> Any:
    if depth > 4:
        return ""
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        text = sanitize(value, 500)
        for pattern in SECRET_PATTERNS:
            text = pattern.sub(
                lambda match: (match.group(1) if match.lastindex else "") + "[redacted]",
                text,
            )
        return text
    if isinstance(value, dict):
        return {
            _raw(key, 80): _json_safe(item, depth + 1)
            for key, item in list(value.items())[:40]
        }
    if isinstance(value, (list, tuple)):
        return [_json_safe(item, depth + 1) for item in list(value)[:40]]
    return sanitize(value, 500)


def _norm_error(value: Any) -> str:
    low = " ".join(str(value or "").lower().split())
    low = re.sub(r"\b[0-9a-f]{8,}\b", "#", low)
    low = re.sub(r"\b\d+\b", "#", low)
    return low[:120]


def _signature(row: dict[str, Any]) -> dict[str, Any] | None:
    """Turn a failed or stopped run into one repeatable failure pattern."""
    outcome = str(row.get("outcome") or "").lower()
    error = str(row.get("error") or "")
    review = str(row.get("review") or "")
    try:
        steps = json.loads(str(row.get("steps_json") or "[]"))
    except (TypeError, ValueError):
        steps = []
    if not isinstance(steps, list):
        steps = []
    failed = next(
        (
            step
            for step in steps
            if isinstance(step, dict) and step.get("status") == "failed"
        ),
        None,
    )
    step_key = str((failed or {}).get("key") or "").lower()
    step_title = _one_line((failed or {}).get("title") or step_key or "step", 80)
    step_error = str((failed or {}).get("error") or (failed or {}).get("summary") or "")
    detail = error or step_error
    combined = f"{error} {review} {step_error}".lower()
    if outcome == "stopped" and "budget" in combined:
        return {
            "key": "budget_stop",
            "pattern": "budget_stop",
            "step_key": step_key or "budget",
            "step_title": step_title,
            "sample_error": _one_line(detail or "The budget ran out.", 160),
            "hint": "Keep each job inside its budget. Split the work into smaller steps before starting.",
            "change_key": "hint:budget",
        }
    if failed is not None:
        norm = _norm_error(detail or step_error)
        if "guide" in step_key or "guide" in norm or "checklist" in norm:
            return {
                "key": f"guide:{norm}",
                "pattern": "guide_missing",
                "step_key": step_key or "guide",
                "step_title": step_title or "Guide check",
                "sample_error": _one_line(detail or step_error or "The guide check failed.", 160),
                "hint": "Run the guide check before saving and fix every missing point first.",
                "change_key": "hint:guide",
            }
        label = step_title or step_key or "this step"
        return {
            "key": f"step:{step_key}:{norm}",
            "pattern": "step_failure",
            "step_key": step_key or "step",
            "step_title": label,
            "sample_error": _one_line(detail or step_error or "The step failed.", 160),
            "hint": (
                f"Before the {label.lower()} step, check the saved state and fix the cause: "
                f"{_one_line(detail or step_error, 110)}"
            ),
            "change_key": f"hint:step:{step_key or 'step'}:{hashlib.sha256(norm.encode()).hexdigest()[:10]}",
        }
    if detail:
        norm = _norm_error(detail)
        return {
            "key": f"error:{norm}",
            "pattern": "failure",
            "step_key": "run",
            "step_title": "run",
            "sample_error": _one_line(detail, 160),
            "hint": f"Check this failure before retrying: {_one_line(detail, 110)}",
            "change_key": f"hint:error:{hashlib.sha256(norm.encode()).hexdigest()[:10]}",
        }
    return None


def is_core_change(
    change_type: str,
    change_key: str = "",
    risk_level: str = "low",
    *,
    core: bool | None = None,
) -> bool:
    """Any core setting/key/security/money/publish/prompt change needs the owner."""
    if core:
        return True
    kind = _one_line(change_type, 60).lower().replace("-", "_").replace(" ", "_")
    key = _one_line(change_key, 180).lower()
    if kind in CORE_CHANGE_TYPES or kind.startswith("core_"):
        return True
    if key.startswith(CORE_KEY_PREFIXES):
        return True
    if _one_line(risk_level, 20).lower() == "high":
        return True
    return False


class ImprovementStore:
    """Storage and loop logic for proposals, trials and exact before/after."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        initialize(self.path)

    # ------------------------------------------------------------- settings
    def loop_enabled(self) -> bool:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT value FROM app_settings WHERE name = ?", (LOOP_SETTING,)
            ).fetchone()
        if row is None:
            return True
        return str(row["value"] or "").strip().lower() not in {
            "0",
            "false",
            "off",
            "no",
        }

    def set_loop_enabled(self, enabled: bool) -> bool:
        value = "1" if enabled else "0"
        stamp = _stamp()
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO app_settings (name, value, updated_at) VALUES (?, ?, ?)"
                " ON CONFLICT(name) DO UPDATE SET value = excluded.value,"
                " updated_at = excluded.updated_at",
                (LOOP_SETTING, value, stamp),
            )
            connection.commit()
        return bool(enabled)

    def _read_app_setting(self, name: str) -> str | None:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT value FROM app_settings WHERE name = ?", (str(name),)
            ).fetchone()
        return str(row["value"]) if row is not None else None

    def _write_app_setting(self, name: str, value: str, stamp: str) -> None:
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO app_settings (name, value, updated_at) VALUES (?, ?, ?)"
                " ON CONFLICT(name) DO UPDATE SET value = excluded.value,"
                " updated_at = excluded.updated_at",
                (str(name), str(value), stamp),
            )
            connection.commit()

    def _delete_app_setting(self, name: str) -> None:
        with closing(connect(self.path)) as connection:
            connection.execute(
                "DELETE FROM app_settings WHERE name = ?", (str(name),)
            )
            connection.commit()

    def _account_label(self, user_id: str) -> str:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT name, email FROM users WHERE id = ?", (str(user_id),)
            ).fetchone()
        if row is None:
            return user_id
        return str(row["name"] or row["email"] or user_id)

    # ------------------------------------------------------------- creation
    def create_proposal(
        self,
        user_id: str,
        *,
        job_kind: str,
        title: str,
        what_changes: str,
        why: str = "",
        evidence: dict[str, Any] | None = None,
        change_type: str = "prompt_hint",
        change_key: str = "",
        before: dict[str, Any] | None = None,
        after: dict[str, Any] | None = None,
        target_metric: str = "success_rate",
        target_value: float = DEFAULT_TARGET_VALUE,
        target_description: str = "",
        minimum_sample: int = DEFAULT_MIN_SAMPLE,
        risk_level: str = "low",
        core: bool | None = None,
        auto_start: bool = True,
        dedupe_key: str = "",
        now: datetime | str | None = None,
    ) -> dict[str, Any]:
        kind = normalize_kind(job_kind)
        kind_text = normalize_kind(change_type)
        risk = _one_line(risk_level, 20).lower()
        if risk not in {"low", "medium", "high"}:
            risk = "low"
        core_flag = is_core_change(kind_text, change_key, risk, core=core)
        if core_flag:
            risk = "high"
        minimum = max(2, int(minimum_sample or DEFAULT_MIN_SAMPLE))
        target = float(target_value)
        try:
            target = max(0.0, min(1.0, target))
        except (TypeError, ValueError):
            target = DEFAULT_TARGET_VALUE
        clean_title = sanitize(title, 160) or "Self-improvement proposal"
        clean_what = sanitize(what_changes, 400)
        clean_why = sanitize(why, 600)
        clean_desc = sanitize(
            target_description
            or f"At least {max(1, round(target * minimum))} of the next {minimum} "
            f"{kind_label(kind).lower()} runs must succeed.",
            240,
        )
        key = sanitize(change_key, 180)
        clean_evidence = _json_safe(evidence or {})
        before_json = _json_safe(before or {})
        after_json = _json_safe(after or {})
        if not dedupe_key:
            basis = f"{kind_text}|{key}|{kind}|{clean_title}"
            dedupe_key = hashlib.sha256(basis.encode("utf-8")).hexdigest()[:28]
        existing = self._proposal_by_dedupe(user_id, dedupe_key)
        if existing is not None:
            return existing
        stamp = _stamp(now)
        proposal_id = f"imp-{uuid4().hex[:12]}"
        initial_status = "awaiting_owner" if core_flag else "proposed"
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO improvements"
                " (id, user_id, job_kind, title, what_changes, why,"
                "  evidence_json, change_type, change_key, before_json,"
                "  after_json, target_metric, target_value, target_description,"
                "  minimum_sample, baseline_json, risk_level, core_change,"
                "  status, dedupe_key, active_trial_id, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '{}',"
                "  ?, ?, ?, ?, '', ?, ?)",
                (
                    proposal_id,
                    str(user_id),
                    kind,
                    clean_title,
                    clean_what,
                    clean_why,
                    json.dumps(clean_evidence, ensure_ascii=False),
                    kind_text,
                    key,
                    json.dumps(before_json, ensure_ascii=False),
                    json.dumps(after_json, ensure_ascii=False),
                    _one_line(target_metric, 40) or "success_rate",
                    target,
                    clean_desc,
                    minimum,
                    risk,
                    1 if core_flag else 0,
                    initial_status,
                    _one_line(dedupe_key, 120),
                    stamp,
                    stamp,
                ),
            )
            connection.commit()
        if not core_flag and auto_start:
            self.start_trial(proposal_id, approved=False, now=stamp)
        return self.get_proposal(proposal_id, include_all=True) or {}

    def _proposal_by_dedupe(
        self, user_id: str, dedupe_key: str
    ) -> dict[str, Any] | None:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT id FROM improvements WHERE user_id = ? AND dedupe_key = ?",
                (str(user_id), _one_line(dedupe_key, 120)),
            ).fetchone()
        if row is None:
            return None
        return self.get_proposal(str(row["id"]), include_all=True)

    # -------------------------------------------------------------- baseline
    def _matching_runs(self, user_id: str, job_kind: str) -> list[dict[str, Any]]:
        kind = normalize_kind(job_kind)
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT id, user_id, kind, lesson_kind, outcome, error, review,"
                " steps_json, started_at, ended_at FROM run_log"
                " WHERE user_id = ? AND (kind = ? OR lesson_kind = ?)"
                " AND outcome IN ('succeeded', 'failed', 'stopped')"
                " AND kind != 'improvement'"
                " ORDER BY started_at ASC, id ASC",
                (str(user_id), kind, kind),
            ).fetchall()
        return [dict(row) for row in rows]

    def _baseline(self, user_id: str, job_kind: str, now: str) -> dict[str, Any]:
        rows = self._matching_runs(user_id, job_kind)
        successes = sum(1 for row in rows if row["outcome"] == "succeeded")
        sample = len(rows)
        return {
            "sample": sample,
            "successes": successes,
            "failures": sample - successes,
            "success_rate": round(successes / sample, 4) if sample else 0.0,
            "run_ids": [str(row["id"]) for row in rows],
            "captured_at": now,
        }

    def _metric_value(self, metric: str, rows: list[dict[str, Any]]) -> float:
        if not rows:
            return 0.0
        key = _one_line(metric, 40).lower() or "success_rate"
        if key == "guide_pass_rate":
            passed = 0
            for row in rows:
                try:
                    steps = json.loads(str(row.get("steps_json") or "[]"))
                except (TypeError, ValueError):
                    steps = []
                failed_guide = any(
                    isinstance(step, dict)
                    and step.get("status") == "failed"
                    and "guide" in f"{step.get('key', '')} {step.get('title', '')}".lower()
                    for step in (steps if isinstance(steps, list) else [])
                )
                text = f"{row.get('error') or ''} {row.get('review') or ''}".lower()
                if not failed_guide and "guide" not in text:
                    passed += 1
            return passed / len(rows)
        if key == "no_budget_stop_rate":
            clean = 0
            for row in rows:
                text = f"{row.get('error') or ''} {row.get('review') or ''}".lower()
                if not (row.get("outcome") == "stopped" and "budget" in text):
                    clean += 1
            return clean / len(rows)
        successes = sum(1 for row in rows if row["outcome"] == "succeeded")
        return successes / len(rows)

    # ---------------------------------------------------------------- trials
    def start_trial(
        self,
        proposal_id: str,
        *,
        approved: bool = False,
        now: datetime | str | None = None,
    ) -> dict[str, Any]:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT * FROM improvements WHERE id = ?", (str(proposal_id),)
            ).fetchone()
        if row is None:
            raise LookupError("That proposal was not found.")
        proposal = dict(row)
        if bool(proposal.get("core_change")) and not approved:
            # Core and risky changes never start without the owner's OK.
            raise PermissionError("This change needs the owner's OK before a trial can start.")
        if proposal["status"] == "trialling":
            return self.get_proposal(proposal_id, include_all=True) or {}
        if proposal["status"] not in {"proposed", "awaiting_owner"}:
            raise ValueError("This proposal cannot start a trial now.")
        stamp = _stamp(now)
        baseline = self._baseline(str(proposal["user_id"]), str(proposal["job_kind"]), stamp)
        trial_id = f"trial-{uuid4().hex[:12]}"
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO improvement_trials"
                " (id, proposal_id, user_id, job_kind, status, minimum_sample,"
                "  target_metric, target_value, target_description,"
                "  baseline_json, before_json, after_json, started_at, ended_at,"
                "  observed_sample, observed_successes, observed_failures,"
                "  observed_metric, outcome, result_json, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, 'running', ?, ?, ?, ?, ?, ?, ?, ?, NULL,"
                "  0, 0, 0, NULL, '', '{}', ?, ?)",
                (
                    trial_id,
                    proposal_id,
                    proposal["user_id"],
                    proposal["job_kind"],
                    int(proposal["minimum_sample"] or DEFAULT_MIN_SAMPLE),
                    proposal["target_metric"],
                    float(proposal["target_value"]),
                    proposal["target_description"],
                    json.dumps(baseline, ensure_ascii=False),
                    proposal["before_json"],
                    proposal["after_json"],
                    stamp,
                    stamp,
                    stamp,
                ),
            )
            connection.execute(
                "UPDATE improvements SET status = 'trialling',"
                " active_trial_id = ?, baseline_json = ?, updated_at = ?"
                " WHERE id = ?",
                (
                    trial_id,
                    json.dumps(baseline, ensure_ascii=False),
                    stamp,
                    proposal_id,
                ),
            )
            connection.commit()
        return self.get_proposal(proposal_id, include_all=True) or {}

    def evaluate_trials(
        self,
        *,
        now: datetime | str | None = None,
        user_id: str | None = None,
    ) -> list[dict[str, Any]]:
        if not self.loop_enabled():
            return []
        stamp = _stamp(now)
        clauses = ["t.status = 'running'"]
        params: list[Any] = []
        if user_id:
            clauses.append("t.user_id = ?")
            params.append(str(user_id))
        with closing(connect(self.path)) as connection:
            trials = [
                dict(row)
                for row in connection.execute(
                    "SELECT t.* FROM improvement_trials t WHERE "
                    + " AND ".join(clauses)
                    + " ORDER BY t.created_at ASC",
                    tuple(params),
                ).fetchall()
            ]
        results: list[dict[str, Any]] = []
        for trial in trials:
            with closing(connect(self.path)) as connection:
                row = connection.execute(
                    "SELECT * FROM improvements WHERE id = ?",
                    (trial["proposal_id"],),
                ).fetchone()
            if row is None:
                continue
            proposal = dict(row)
            if proposal["status"] != "trialling":
                continue
            baseline = _load_json(trial.get("baseline_json"), {})
            baseline_ids = {
                str(item) for item in (baseline.get("run_ids") or []) if item
            }
            rows = [
                item
                for item in self._matching_runs(
                    str(trial["user_id"]), str(trial["job_kind"])
                )
                if str(item["id"]) not in baseline_ids
            ]
            sample = len(rows)
            successes = sum(1 for item in rows if item.get("outcome") == "succeeded")
            failures = sample - successes
            metric_name = str(trial.get("target_metric") or "success_rate")
            metric = self._metric_value(metric_name, rows)
            minimum = max(2, int(trial.get("minimum_sample") or DEFAULT_MIN_SAMPLE))
            if sample < minimum:
                with closing(connect(self.path)) as connection:
                    connection.execute(
                        "UPDATE improvement_trials SET observed_sample = ?,"
                        " observed_successes = ?, observed_failures = ?,"
                        " observed_metric = ?, updated_at = ? WHERE id = ?",
                        (sample, successes, failures, round(metric, 4), stamp, trial["id"]),
                    )
                    connection.commit()
                continue
            target_value = float(trial.get("target_value") or 0)
            baseline_rate = float(baseline.get("success_rate") or 0)
            baseline_sample = int(baseline.get("sample") or 0)
            target_met = metric + 1e-9 >= target_value
            improved = baseline_sample == 0 or metric > baseline_rate + 1e-9
            passed = target_met and improved
            result = {
                "sample": sample,
                "successes": successes,
                "failures": failures,
                "metric": round(metric, 4),
                "metric_name": metric_name,
                "target_value": target_value,
                "target_met": target_met,
                "baseline_sample": baseline_sample,
                "baseline_rate": baseline_rate,
                "improved": improved,
                "minimum_sample": minimum,
                "verdict": "kept" if passed else "reverted",
                "checked_at": stamp,
            }
            if passed:
                with closing(connect(self.path)) as connection:
                    connection.execute(
                        "UPDATE improvement_trials SET status = 'kept',"
                        " ended_at = ?, observed_sample = ?, observed_successes = ?,"
                        " observed_failures = ?, observed_metric = ?, outcome = 'kept',"
                        " result_json = ?, updated_at = ? WHERE id = ?",
                        (
                            stamp,
                            sample,
                            successes,
                            failures,
                            round(metric, 4),
                            json.dumps(result, ensure_ascii=False),
                            stamp,
                            trial["id"],
                        ),
                    )
                    connection.execute(
                        "UPDATE improvements SET status = 'kept', kept_at = ?,"
                        " baseline_json = ?, updated_at = ? WHERE id = ?",
                        (
                            stamp,
                            trial.get("baseline_json") or "{}",
                            stamp,
                            proposal["id"],
                        ),
                    )
                    connection.commit()
                self._log_verdict(proposal, passed=True, result=result, now=stamp)
                results.append(
                    {
                        "proposal_id": proposal["id"],
                        "trial_id": trial["id"],
                        "verdict": "kept",
                        **result,
                    }
                )
            else:
                self._restore_before(proposal, stamp)
                with closing(connect(self.path)) as connection:
                    connection.execute(
                        "UPDATE improvement_trials SET status = 'reverted',"
                        " ended_at = ?, observed_sample = ?, observed_successes = ?,"
                        " observed_failures = ?, observed_metric = ?,"
                        " outcome = 'reverted', result_json = ?, updated_at = ?"
                        " WHERE id = ?",
                        (
                            stamp,
                            sample,
                            successes,
                            failures,
                            round(metric, 4),
                            json.dumps(result, ensure_ascii=False),
                            stamp,
                            trial["id"],
                        ),
                    )
                    connection.execute(
                        "UPDATE improvements SET status = 'reverted',"
                        " reverted_at = ?, baseline_json = ?, updated_at = ?"
                        " WHERE id = ?",
                        (
                            stamp,
                            trial.get("baseline_json") or "{}",
                            stamp,
                            proposal["id"],
                        ),
                    )
                    connection.commit()
                self._log_verdict(proposal, passed=False, result=result, now=stamp)
                results.append(
                    {
                        "proposal_id": proposal["id"],
                        "trial_id": trial["id"],
                        "verdict": "reverted",
                        **result,
                    }
                )
        return results

    def _log_verdict(
        self,
        proposal: dict[str, Any],
        *,
        passed: bool,
        result: dict[str, Any],
        now: str,
    ) -> None:
        title = str(proposal.get("title") or "Self-improvement proposal")
        sample = int(result.get("sample") or 0)
        successes = int(result.get("successes") or 0)
        baseline_rate = float(result.get("baseline_rate") or 0)
        baseline_pct = round(baseline_rate * 100)
        desc = str(proposal.get("target_description") or "")
        kind = str(proposal.get("job_kind") or "")
        if passed:
            summary = (
                f"Trial passed: {successes} of {sample} runs succeeded and beat "
                f"the {baseline_pct}% baseline. Target: {desc}"
            )
            lesson = "Keep a change only when real runs prove its target."
            review = (
                f"Kept self-improvement \"{title}\": {successes} of {sample} runs "
                f"succeeded (baseline {baseline_pct}%). Lesson: {lesson}"
            )
            record_title = f"Kept self-improvement: {title}"
            outcome = "succeeded"
            step_status = "done"
        else:
            lesson = (
                f"The trial for \"{title}\" did not meet its target "
                f"({successes} of {sample} runs succeeded; baseline {baseline_pct}%). "
                "It was reverted to the before state."
            )
            summary = (
                f"Trial failed: {successes} of {sample} runs succeeded. "
                "Reverted to the exact before state."
            )
            review = (
                f"Trial failed for \"{title}\": {successes} of {sample} runs "
                f"succeeded (baseline {baseline_pct}%). Reverted. Lesson: {lesson}"
            )
            record_title = f"Reverted self-improvement: {title}"
            outcome = "failed"
            step_status = "failed"
        RunLogStore(self.path).record_run(
            str(proposal.get("user_id") or ""),
            "improvement",
            outcome=outcome,
            job_ref=str(proposal.get("id") or ""),
            title=record_title,
            steps=[
                {
                    "index": 0,
                    "key": "trial",
                    "title": "Check the trial target on recorded runs",
                    "status": step_status,
                    "summary": summary,
                    "error": "" if passed else summary,
                }
            ],
            error="" if passed else summary,
            summary=summary,
            cost_estimate_cents=0,
            review=review,
            lesson=lesson,
            lesson_kind=kind,
            now=now,
        )

    # --------------------------------------------------------------- actions
    def _setting_name(self, proposal: dict[str, Any]) -> str:
        after = _load_json(proposal.get("after_json"), {})
        before = _load_json(proposal.get("before_json"), {})
        for source in (after, before):
            if isinstance(source, dict):
                name = source.get("setting") or source.get("name")
                if name:
                    return _one_line(name, 120)
        key = str(proposal.get("change_key") or "").strip()
        for prefix in ("app_settings:", "setting:", "settings:", "core_setting:"):
            if key.lower().startswith(prefix):
                return key[len(prefix):]
        if key and ":" not in key:
            return key
        return ""

    def _restore_before(self, proposal: dict[str, Any], stamp: str) -> None:
        before = _load_json(proposal.get("before_json"), {})
        after = _load_json(proposal.get("after_json"), {})
        name = self._setting_name(proposal)
        has_setting_shape = isinstance(before, dict) and (
            "setting" in before or "name" in before or "exists" in before
        ) or isinstance(after, dict) and (
            "setting" in after or "name" in after
        )
        if not name or not has_setting_shape:
            return
        if "exists" in before:
            existed = bool(before.get("exists"))
            value = before.get("value")
        else:
            value = before.get("value")
            existed = value is not None
        if existed:
            self._write_app_setting(name, "" if value is None else str(value), stamp)
        else:
            self._delete_app_setting(name)

    def approve_proposal(
        self,
        proposal_id: str,
        owner_id: str,
        *,
        now: datetime | str | None = None,
    ) -> dict[str, Any]:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT * FROM improvements WHERE id = ?", (str(proposal_id),)
            ).fetchone()
        if row is None:
            raise LookupError("That proposal was not found.")
        proposal = dict(row)
        if proposal["status"] != "awaiting_owner":
            raise ValueError("Only a proposal waiting for the owner can be approved.")
        stamp = _stamp(now)
        after = _load_json(proposal.get("after_json"), {})
        change_type = str(proposal.get("change_type") or "").lower()
        name = self._setting_name(proposal)
        if name and (
            "setting" in change_type
            or isinstance(after, dict)
            and ("setting" in after or "name" in after)
        ):
            old_value = self._read_app_setting(name)
            new_value = after.get("value") if isinstance(after, dict) else ""
            before_snapshot = {
                "setting": name,
                "exists": old_value is not None,
                "value": old_value,
            }
            after_snapshot = {
                "setting": name,
                "value": "" if new_value is None else str(new_value),
            }
            self._write_app_setting(name, after_snapshot["value"], stamp)
            with closing(connect(self.path)) as connection:
                connection.execute(
                    "UPDATE improvements SET before_json = ?, after_json = ?,"
                    " decided_at = ?, decided_by = ?, updated_at = ? WHERE id = ?",
                    (
                        json.dumps(before_snapshot, ensure_ascii=False),
                        json.dumps(after_snapshot, ensure_ascii=False),
                        stamp,
                        str(owner_id),
                        stamp,
                        proposal_id,
                    ),
                )
                connection.commit()
        else:
            with closing(connect(self.path)) as connection:
                connection.execute(
                    "UPDATE improvements SET decided_at = ?, decided_by = ?,"
                    " updated_at = ? WHERE id = ?",
                    (stamp, str(owner_id), stamp, proposal_id),
                )
                connection.commit()
        self.start_trial(proposal_id, approved=True, now=stamp)
        return self.get_proposal(proposal_id, include_all=True) or {}

    def reject_proposal(
        self,
        proposal_id: str,
        owner_id: str,
        *,
        note: str = "",
        now: datetime | str | None = None,
    ) -> dict[str, Any]:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT * FROM improvements WHERE id = ?", (str(proposal_id),)
            ).fetchone()
        if row is None:
            raise LookupError("That proposal was not found.")
        if row["status"] not in {"awaiting_owner", "proposed"}:
            raise ValueError("This proposal is not waiting for a decision.")
        stamp = _stamp(now)
        with closing(connect(self.path)) as connection:
            connection.execute(
                "UPDATE improvements SET status = 'rejected', decided_at = ?,"
                " decided_by = ?, updated_at = ? WHERE id = ?",
                (stamp, str(owner_id), stamp, proposal_id),
            )
            connection.commit()
        proposal = self.get_proposal(proposal_id, include_all=True) or {}
        if note:
            proposal["decision_note"] = sanitize(note, 240)
        return proposal

    def revert_proposal(
        self,
        proposal_id: str,
        owner_id: str,
        *,
        now: datetime | str | None = None,
    ) -> dict[str, Any]:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT * FROM improvements WHERE id = ?", (str(proposal_id),)
            ).fetchone()
        if row is None:
            raise LookupError("That proposal was not found.")
        proposal = dict(row)
        if proposal["status"] not in {"kept", "trialling"}:
            raise ValueError("Only a kept or trialling change can be reverted.")
        stamp = _stamp(now)
        self._restore_before(proposal, stamp)
        with closing(connect(self.path)) as connection:
            connection.execute(
                "UPDATE improvement_trials SET status = 'reverted', ended_at = ?,"
                " outcome = 'owner_reverted', updated_at = ?"
                " WHERE proposal_id = ? AND status = 'running'",
                (stamp, stamp, proposal_id),
            )
            connection.execute(
                "UPDATE improvements SET status = 'reverted', reverted_at = ?,"
                " updated_at = ? WHERE id = ?",
                (stamp, stamp, proposal_id),
            )
            connection.commit()
        self._log_owner_revert(proposal, owner_id, stamp)
        return self.get_proposal(proposal_id, include_all=True) or {}

    def _log_owner_revert(
        self, proposal: dict[str, Any], owner_id: str, stamp: str
    ) -> None:
        title = str(proposal.get("title") or "Self-improvement proposal")
        kind = str(proposal.get("job_kind") or "")
        summary = (
            f"Reverted \"{title}\" to the exact before state by {self._account_label(owner_id)}."
        )
        lesson = "A change that stops helping is reverted exactly to its before state."
        review = (
            f"Reverted self-improvement \"{title}\" to the exact before state. "
            f"Lesson: {lesson}"
        )
        RunLogStore(self.path).record_run(
            str(proposal.get("user_id") or ""),
            "improvement",
            outcome="stopped",
            job_ref=str(proposal.get("id") or ""),
            title=f"Reverted self-improvement: {title}",
            steps=[
                {
                    "index": 0,
                    "key": "revert",
                    "title": "Restore the exact before values",
                    "status": "done",
                    "summary": summary,
                    "error": "",
                }
            ],
            summary=summary,
            cost_estimate_cents=0,
            review=review,
            lesson=lesson,
            lesson_kind=kind,
            now=stamp,
        )

    # ---------------------------------------------------------------- reads
    def _serialize_trial(self, row: Any) -> dict[str, Any]:
        data = dict(row)
        baseline = _load_json(data.pop("baseline_json", "{}"), {})
        before = _load_json(data.pop("before_json", "{}"), {})
        after = _load_json(data.pop("after_json", "{}"), {})
        result = _load_json(data.pop("result_json", "{}"), {})
        sample = int(data.get("observed_sample") or 0)
        minimum = max(2, int(data.get("minimum_sample") or DEFAULT_MIN_SAMPLE))
        successes = int(data.get("observed_successes") or 0)
        failures = int(data.get("observed_failures") or 0)
        metric = data.get("observed_metric")
        target_value = float(data.get("target_value") or 0)
        target_met = (
            bool(result.get("target_met"))
            if result
            else bool(metric is not None and float(metric) + 1e-9 >= target_value)
        )
        return {
            **data,
            "minimum_sample": minimum,
            "target_value": target_value,
            "observed_sample": sample,
            "observed_successes": successes,
            "observed_failures": failures,
            "observed_metric": float(metric) if metric is not None else None,
            "baseline": baseline,
            "before": before,
            "after": after,
            "result": result,
            "progress": f"{min(sample, minimum)} of {minimum} runs checked",
            "proven": sample >= minimum and target_met and data.get("status") == "kept",
            "complete": sample >= minimum,
        }

    def _trials_for(self, proposal_id: str) -> list[dict[str, Any]]:
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT * FROM improvement_trials WHERE proposal_id = ?"
                " ORDER BY created_at DESC, id DESC",
                (str(proposal_id),),
            ).fetchall()
        return [self._serialize_trial(row) for row in rows]

    def _serialize_proposal(self, row: Any) -> dict[str, Any]:
        data = dict(row)
        evidence = _load_json(data.pop("evidence_json", "{}"), {})
        before = _load_json(data.pop("before_json", "{}"), {})
        after = _load_json(data.pop("after_json", "{}"), {})
        baseline = _load_json(data.pop("baseline_json", "{}"), {})
        trials = self._trials_for(str(data.get("id") or ""))
        active_id = str(data.pop("active_trial_id", "") or "")
        trial = next(
            (item for item in trials if str(item.get("id")) == active_id),
            trials[0] if trials else None,
        )
        status = str(data.get("status") or "proposed")
        data["job_kind"] = normalize_kind(data.get("job_kind"))
        data["kind_label"] = kind_label(data["job_kind"])
        data["account_label"] = str(
            data.pop("account_label", "") or data.get("account") or data.get("user_id") or ""
        )
        data["account"] = data["account_label"]
        data["status_label"] = STATUS_LABELS.get(status, status.title())
        data["core_change"] = bool(data.get("core_change"))
        data["risk_level"] = str(data.get("risk_level") or "low")
        data["evidence"] = evidence
        data["before"] = before
        data["after"] = after
        data["baseline"] = baseline
        data["target"] = {
            "metric": str(data.get("target_metric") or "success_rate"),
            "value": float(data.get("target_value") or 0),
            "description": str(data.get("target_description") or ""),
            "minimum_sample": max(2, int(data.get("minimum_sample") or DEFAULT_MIN_SAMPLE)),
        }
        data["trials"] = trials
        data["trial"] = trial
        data["open"] = status in OPEN_STATUSES
        data["waiting_for_owner"] = status == "awaiting_owner"
        data["can_approve"] = status == "awaiting_owner"
        data["can_reject"] = status == "awaiting_owner"
        data["can_revert"] = status in {"kept", "trialling"}
        return data

    def get_proposal(
        self,
        proposal_id: str,
        *,
        user_id: str | None = None,
        include_all: bool = False,
    ) -> dict[str, Any] | None:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT i.*, COALESCE(u.name, u.email, i.user_id) AS account_label"
                " FROM improvements i LEFT JOIN users u ON u.id = i.user_id"
                " WHERE i.id = ?",
                (str(proposal_id),),
            ).fetchone()
        if row is None:
            return None
        if not include_all and user_id is not None:
            if str(row["user_id"]) != str(user_id):
                return None
        return self._serialize_proposal(row)

    def list_proposals(
        self,
        user_id: str,
        *,
        include_all: bool = False,
        status: str | None = None,
        limit: int = 100,
    ) -> dict[str, Any]:
        clauses: list[str] = []
        params: list[Any] = []
        if not include_all:
            clauses.append("i.user_id = ?")
            params.append(str(user_id))
        if status and str(status).strip().lower() != "all":
            clean = str(status).strip().lower()
            if clean in STATUSES:
                clauses.append("i.status = ?")
                params.append(clean)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        capped = max(1, min(int(limit), 200))
        params.append(capped)
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT i.*, COALESCE(u.name, u.email, i.user_id) AS account_label"
                " FROM improvements i LEFT JOIN users u ON u.id = i.user_id "
                + where
                + " ORDER BY CASE i.status WHEN 'awaiting_owner' THEN 0"
                " WHEN 'trialling' THEN 1 WHEN 'proposed' THEN 2 ELSE 3 END,"
                " i.updated_at DESC, i.id DESC LIMIT ?",
                tuple(params),
            ).fetchall()
        items = [self._serialize_proposal(row) for row in rows]
        return {
            "items": items,
            "count": len(items),
            "total": len(items),
            "all": bool(include_all),
            "waiting_for_owner": sum(
                1 for item in items if item["status"] == "awaiting_owner"
            ),
            "settings": {"enabled": self.loop_enabled()},
        }

    def prompt_hints(self, user_id: str, job_kind: str) -> list[dict[str, Any]]:
        """Active prompt hints from trialling and kept proposals for this account."""
        kind = normalize_kind(job_kind)
        allowed = ["kept"]
        if self.loop_enabled():
            allowed.insert(0, "trialling")
        placeholders = ", ".join("?" for _ in allowed)
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT id, status, after_json FROM improvements"
                " WHERE user_id = ? AND job_kind = ? AND change_type = 'prompt_hint'"
                f" AND status IN ({placeholders})"
                " ORDER BY created_at ASC, id ASC",
                (str(user_id), kind, *allowed),
            ).fetchall()
        hints: list[dict[str, Any]] = []
        for row in rows:
            after = _load_json(row["after_json"], {})
            text = _one_line(after.get("hint") if isinstance(after, dict) else "", 240)
            if not text:
                continue
            hints.append(
                {
                    "id": str(row["id"]),
                    "proposal_id": str(row["id"]),
                    "status": str(row["status"]),
                    "lesson": text,
                    "source": "improvement",
                }
            )
        return hints[:3]

    # ------------------------------------------------------------- generator
    def _open_count(self, user_id: str) -> int:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT COUNT(*) AS total FROM improvements WHERE user_id = ?"
                " AND status IN ('proposed', 'trialling', 'awaiting_owner')",
                (str(user_id),),
            ).fetchone()
        return int(row["total"] or 0)

    def _dedupe_exists(self, user_id: str, dedupe_key: str) -> bool:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT id FROM improvements WHERE user_id = ? AND dedupe_key = ?",
                (str(user_id), _one_line(dedupe_key, 120)),
            ).fetchone()
        return row is not None

    def generate_proposals(
        self,
        *,
        now: datetime | str | None = None,
        user_id: str | None = None,
    ) -> list[dict[str, Any]]:
        if not self.loop_enabled():
            return []
        stamp = _stamp(now)
        clauses = [
            "r.outcome IN ('failed', 'stopped')",
            "r.kind != 'improvement'",
        ]
        params: list[Any] = []
        if user_id:
            clauses.append("r.user_id = ?")
            params.append(str(user_id))
        with closing(connect(self.path)) as connection:
            rows = [
                dict(row)
                for row in connection.execute(
                    "SELECT r.*, COALESCE(u.name, u.email, r.user_id) AS account_label"
                    " FROM run_log r LEFT JOIN users u ON u.id = r.user_id WHERE "
                    + " AND ".join(clauses)
                    + " ORDER BY r.started_at DESC, r.id DESC LIMIT 500",
                    tuple(params),
                ).fetchall()
            ]
        groups: dict[tuple[str, str, str], dict[str, Any]] = {}
        for row in rows:
            signature = _signature(row)
            if signature is None:
                continue
            account = str(row["user_id"])
            kind = normalize_kind(row.get("kind"))
            group_key = (account, kind, str(signature["key"]))
            group = groups.setdefault(
                group_key,
                {
                    "user_id": account,
                    "account": str(row.get("account_label") or account),
                    "kind": kind,
                    "signature": signature,
                    "rows": [],
                },
            )
            group["rows"].append(row)
        ordered = sorted(
            groups.values(),
            key=lambda group: (-len(group["rows"]), str(group["rows"][0].get("started_at") or "")),
        )
        generated: list[dict[str, Any]] = []
        lesson_store = RunLessonStore(self.path)
        for group in ordered:
            count = len(group["rows"])
            if count < REPEAT_THRESHOLD:
                continue
            account_id = group["user_id"]
            if self._open_count(account_id) >= MAX_OPEN_PROPOSALS:
                continue
            signature = group["signature"]
            kind = group["kind"]
            label = kind_label(kind)
            account = group["account"]
            run_ids = [
                str(row["id"]) for row in group["rows"][:5] if row.get("id")
            ]
            dedupe_input = f"gen|{account_id}|{kind}|{signature['key']}"
            dedupe_key = hashlib.sha256(dedupe_input.encode("utf-8")).hexdigest()[:28]
            if self._dedupe_exists(account_id, dedupe_key):
                continue
            hint = _one_line(signature.get("hint"), 240)
            linked_lessons = [
                row
                for row in lesson_store.list_lessons(
                    account_id, include_all=False, limit=100
                )
                if row.get("job_kind") == kind and not row.get("muted")
            ][:2]
            lesson_evidence = [
                {"id": row.get("id"), "lesson": row.get("lesson")}
                for row in linked_lessons
            ]
            if not lesson_evidence:
                lesson_evidence = [{"id": "", "lesson": hint}]
            pattern = str(signature.get("pattern") or "failure")
            sample_error = str(signature.get("sample_error") or "")
            if pattern == "guide_missing":
                title = f"Add a guide-check reminder to the next {label} runs"
                what_changes = (
                    f"Adds one short reminder to the {label.lower()} prompt/context "
                    f"for {account}: run the guide check and fix every missing point "
                    "before saving."
                )
                why = (
                    f"{count} recent {label.lower()} runs for {account} failed the "
                    f"guide check with: {sample_error} Runs: {', '.join(run_ids)}."
                )
            elif pattern == "budget_stop":
                title = f"Add a budget reminder to the next {label} runs"
                what_changes = (
                    f"Adds one short reminder to the {label.lower()} prompt/context "
                    f"for {account}: stay inside the job budget and split work into "
                    "smaller steps before starting."
                )
                why = (
                    f"{count} recent {label.lower()} runs for {account} stopped when "
                    f"the budget ran out. Runs: {', '.join(run_ids)}."
                )
            elif pattern == "step_failure":
                step_title = str(signature.get("step_title") or "step")
                title = f"Add a {step_title} reminder to the next {label} runs"
                what_changes = (
                    f"Adds one short reminder to the {label.lower()} prompt/context "
                    f"for {account} before the {step_title.lower()} step: {hint}"
                )
                why = (
                    f"{count} recent {label.lower()} runs for {account} failed at "
                    f"{step_title}: {sample_error} Runs: {', '.join(run_ids)}."
                )
            else:
                title = f"Add a failure reminder to the next {label} runs"
                what_changes = (
                    f"Adds one short reminder to the {label.lower()} prompt/context "
                    f"for {account}: {hint}"
                )
                why = (
                    f"{count} recent {label.lower()} runs for {account} failed with: "
                    f"{sample_error} Runs: {', '.join(run_ids)}."
                )
            evidence = {
                "pattern": pattern,
                "count": count,
                "run_ids": run_ids,
                "lesson_ids": [row.get("id") for row in lesson_evidence if row.get("id")],
                "lessons": lesson_evidence,
                "sample_error": sample_error,
                "step_key": signature.get("step_key") or "",
                "step_title": signature.get("step_title") or "",
            }
            proposal = self.create_proposal(
                account_id,
                job_kind=kind,
                title=title,
                what_changes=what_changes,
                why=why,
                evidence=evidence,
                change_type="prompt_hint",
                change_key=signature.get("change_key") or "hint:failure",
                before={"hint": "", "active": False},
                after={
                    "hint": hint,
                    "applies_to": kind,
                    "scope": "account",
                    "mode": "next_runs",
                },
                target_metric="success_rate",
                target_value=DEFAULT_TARGET_VALUE,
                target_description=(
                    f"At least 2 of the next 3 {label.lower()} runs must succeed."
                ),
                minimum_sample=DEFAULT_MIN_SAMPLE,
                risk_level="low",
                auto_start=True,
                dedupe_key=dedupe_key,
                now=stamp,
            )
            if proposal:
                generated.append(proposal)
        return generated


def run_improvement_pass(
    database_path: str | Path,
    *,
    now: datetime | str | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    """Evaluate active trials, generate safe proposals and return a short summary."""
    store = ImprovementStore(database_path)
    if not store.loop_enabled():
        return {
            "enabled": False,
            "generated": [],
            "evaluated": [],
            "kept": 0,
            "reverted": 0,
            "skipped": "The self-improvement loop is off.",
        }
    evaluated = store.evaluate_trials(now=now, user_id=user_id)
    generated = store.generate_proposals(now=now, user_id=user_id)
    return {
        "enabled": True,
        "generated": generated,
        "evaluated": evaluated,
        "kept": sum(1 for item in evaluated if item.get("verdict") == "kept"),
        "reverted": sum(1 for item in evaluated if item.get("verdict") == "reverted"),
        "skipped": "",
    }


__all__ = [
    "DEFAULT_MIN_SAMPLE",
    "LOOP_SETTING",
    "MAX_OPEN_PROPOSALS",
    "OPEN_STATUSES",
    "REPEAT_THRESHOLD",
    "STATUSES",
    "ImprovementStore",
    "is_core_change",
    "run_improvement_pass",
]
