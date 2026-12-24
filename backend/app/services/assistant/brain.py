"""The Nexus assistant brain: answer now, or answer and start work.

It reuses the existing services for jobs, browser actions, email drafts, the
run log, lessons and the Money guard. Every tool call passes the same gates as
the rest of the app. The model call goes through the active ModelSlot only.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

from app.db import LOCAL_USER_ID
from app.services.assistant.slot import (
    LocalSlot,
    ModelSlot,
    NexusRouteSlot,
    SlotError,
    SlotReply,
    NO_LOCAL_MODEL,
)
from app.services.assistant.store import AssistantStore, title_for

logger = logging.getLogger("nexuscore.assistant")

# The fixed identity block. It is context only and is never written to a
# person's private memory rows.
NEXUS_IDENTITY = (
    "You are Nexus, the assistant inside NexusCore. "
    "You work for Hilal, owner of the web-design business TZHHMsites. "
    "Speak in short plain sentences. Say what you did in one line. "
    "Never claim work you did not do. No emoji."
)

TOOL_SCOPES: dict[str, str] = {
    "start_site_build": "sites",
    "check_job_status": "jobs",
    "run_browser_action": "jobs",
    "send_email": "email",
    "read_run_log": "read",
    "read_lessons": "read",
    "check_money_guard": "read",
}

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "start_site_build",
        "description": "Start a website build with a short brief. It runs as a saved long job with the guide check.",
        "parameters": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string", "description": "The brief for the site."},
                "name": {"type": "string", "description": "Short job name."},
                "preset": {"type": "string"},
                "vibe": {"type": "string"},
                "kind": {"type": "string", "enum": ["site", "app"]},
            },
            "required": ["prompt"],
        },
    },
    {
        "name": "check_job_status",
        "description": "Check one saved job by id, or list the latest jobs for this account.",
        "parameters": {
            "type": "object",
            "properties": {"job_id": {"type": "string"}},
        },
    },
    {
        "name": "run_browser_action",
        "description": "Start a hosted browser action job. It stops before final Submit, Send or Pay for the owner.",
        "parameters": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "url": {"type": "string"},
                "actions": {"type": "array", "items": {"type": "object"}},
            },
            "required": ["actions"],
        },
    },
    {
        "name": "send_email",
        "description": "Save an email draft through the existing email path. It waits for the owner's approval before sending.",
        "parameters": {
            "type": "object",
            "properties": {
                "to": {"type": "string"},
                "subject": {"type": "string"},
                "body": {"type": "string"},
                "instruction": {"type": "string"},
                "draft_id": {"type": "string"},
            },
            "required": ["to", "subject", "body"],
        },
    },
    {
        "name": "read_run_log",
        "description": "Read the latest run log entries. The owner sees every account; a member sees their own.",
        "parameters": {
            "type": "object",
            "properties": {"limit": {"type": "integer", "minimum": 1, "maximum": 20}},
        },
    },
    {
        "name": "read_lessons",
        "description": "Read saved run lessons for this account.",
        "parameters": {
            "type": "object",
            "properties": {"limit": {"type": "integer", "minimum": 1, "maximum": 20}},
        },
    },
    {
        "name": "check_money_guard",
        "description": "Check Money guard spend, limits and recent jobs.",
        "parameters": {"type": "object", "properties": {}},
    },
]


class AssistantError(RuntimeError):
    """A plain reason the assistant could not answer."""


@dataclass
class ToolOutcome:
    tool: str
    ok: bool
    status: str
    line: str
    scope: str = ""
    data: dict[str, Any] = field(default_factory=dict)

    def public(self) -> dict[str, Any]:
        return {
            "tool": self.tool,
            "ok": self.ok,
            "status": self.status,
            "line": self.line,
            "scope": self.scope,
        }


def _args(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, Mapping) else {}


def _text(value: Any, limit: int = 2000) -> str:
    return " ".join(str(value or "").split())[:limit]


def _join_lines(values: list[str]) -> str:
    return " ".join(value for value in values if value)


class AssistantService:
    """One assistant brain shared by the human page and the key endpoint."""

    def __init__(
        self,
        path: str | Path,
        *,
        slot: ModelSlot | None = None,
        slot_factory: Any = None,
        app: Any = None,
        approve_cost: bool = False,
    ) -> None:
        self.path = Path(path)
        self.slot = slot
        self.slot_factory = slot_factory
        self.app = app
        self.approve_cost = bool(approve_cost)
        self.store = AssistantStore(self.path)

    def _slot_for(
        self,
        user_id: str,
        account: Mapping[str, Any] | None,
    ) -> ModelSlot:
        if self.slot is not None:
            return self.slot
        if callable(self.slot_factory):
            return self.slot_factory(user_id, account)
        from app.services.assistant.slot import build_slot_for_user

        return build_slot_for_user(
            self.path,
            user_id,
            app=self.app,
            account=account,
        )

    def _memory_context(self, user_id: str, message: str) -> str:
        """Read this person's own memory rows and turn them into context."""
        try:
            from app.services.memory_store import MemoryStore

            memory = MemoryStore(self.path)
            if not memory.is_enabled(user_id):
                return ""
            rows = memory.all(limit=5, user_id=user_id)
        except Exception:  # noqa: BLE001 - memory must never block an answer
            rows = []
        if not rows:
            return ""
        facts = "\n".join(f"- {row['fact']}" for row in rows if row.get("fact"))
        if not facts:
            return ""
        return (
            "Private facts remembered from earlier talks with this person. "
            "Use them only when relevant. Do not invent facts.\n"
            f"{facts}"
        )

    def _remember_facts(self, user_id: str, reply: str) -> str:
        """Store facts the model marks, using the existing private memory."""
        try:
            from app.services.memory_store import (
                MemoryStore,
                SecretMemoryError,
                extract_facts,
            )

            cleaned, facts = extract_facts(reply)
            memory = MemoryStore(self.path)
            if memory.is_enabled(user_id):
                for fact in facts:
                    try:
                        memory.remember(fact, user_id=user_id)
                    except SecretMemoryError:
                        continue
            return cleaned or reply
        except Exception:  # noqa: BLE001 - never lose the answer over memory
            return reply

    def _on_tool(
        self,
        key: Mapping[str, Any] | None,
        key_store: Any,
        tool: str,
        scope: str,
        outcome: ToolOutcome,
    ) -> None:
        if not key or key_store is None:
            return
        try:
            key_store.record_usage(
                str(key["id"]),
                str(key["user_id"]),
                scope,
                outcome.status,
                detail=f"tool:{tool}: {outcome.line}",
                is_request=False,
            )
        except Exception:  # noqa: BLE001 - usage logging must not break a tool
            logger.warning("Assistant key tool usage could not be saved.")

    def handle(
        self,
        user_id: str,
        message: str,
        *,
        conversation_id: str | None = None,
        scopes: list[str] | tuple[str, ...] | set[str] | None = None,
        api_key: Mapping[str, Any] | None = None,
        api_key_store: Any = None,
        is_owner: bool = False,
        account: Mapping[str, Any] | None = None,
        source: str = "human",
        approve_cost: bool | None = None,
        start_browser: bool = True,
        start_site_runner: bool | None = None,
    ) -> dict[str, Any]:
        prompt = _text(message, 8000)
        if not prompt:
            raise AssistantError("Write a message for Nexus first.")
        account = dict(account or {})
        allowed_scopes = set(scopes) if scopes is not None else None

        if conversation_id:
            conversation = self.store.get_conversation(conversation_id, user_id)
            if conversation is None:
                raise LookupError("Conversation not found.")
        else:
            conversation = self.store.create_conversation(user_id)
            conversation_id = conversation["id"]

        self.store.add_message(conversation_id, user_id, "user", prompt)
        history = self.store.history(conversation_id, user_id)
        memory_context = self._memory_context(user_id, prompt)

        system_parts = [NEXUS_IDENTITY]
        if account.get("display_name"):
            system_parts.append(f"You are talking with {account['display_name']}.")
        if memory_context:
            system_parts.append(memory_context)
        system_parts.append(
            "If you answer only, use plain words. If you start work, say what you "
            "actually did in one short line. Do not say work started unless a tool "
            "call did it. If no tool can do the thing, say so plainly."
        )
        messages: list[dict[str, str]] = [
            {"role": "system", "content": "\n\n".join(system_parts)}
        ]
        for item in history:
            if item.get("role") in {"user", "assistant"} and item.get("content"):
                messages.append(
                    {"role": str(item["role"]), "content": str(item["content"])}
                )

        slot = self._slot_for(user_id, account)
        try:
            slot_reply = slot.chat(messages, TOOL_DEFINITIONS)
        except SlotError as exc:
            raise AssistantError(str(exc) or "The assistant could not answer.") from exc
        except Exception as exc:  # noqa: BLE001 - one plain error for the API
            raise AssistantError(str(exc) or "The assistant could not answer.") from exc
        if not isinstance(slot_reply, SlotReply):
            slot_reply = SlotReply(
                text=str(getattr(slot_reply, "text", slot_reply) or ""),
                tool_calls=list(getattr(slot_reply, "tool_calls", None) or []),
                source=str(getattr(slot_reply, "source", "model") or "model"),
            )

        raw_calls = list(slot_reply.tool_calls or [])[:4]
        ctx = {
            "user_id": user_id,
            "is_owner": bool(is_owner),
            "is_human": source == "human",
            "app": self.app,
            "gateway": getattr(slot, "gateway", None),
            "approve_cost": self.approve_cost if approve_cost is None else bool(approve_cost),
            "start_browser": bool(start_browser),
            "start_site_runner": (
                bool(start_site_runner)
                if start_site_runner is not None
                else bool(
                    self.app is not None and getattr(slot, "gateway", None) is not None
                )
            ),
            "slot": slot,
        }
        outcomes: list[ToolOutcome] = []
        for raw_call in raw_calls:
            call = dict(raw_call) if isinstance(raw_call, Mapping) else {}
            name = str(call.get("name") or "").strip()
            if name not in TOOL_SCOPES:
                line = f"I could not use that tool: {name or 'unknown tool'} is not available."
                outcome = ToolOutcome(name or "unknown", False, "denied", line)
                outcomes.append(outcome)
                continue
            required_scope = TOOL_SCOPES[name]
            if allowed_scopes is not None and required_scope not in allowed_scopes:
                line = (
                    f"I could not do that: this key does not have the {required_scope} scope."
                )
                outcome = ToolOutcome(
                    name, False, "denied", line, required_scope
                )
                outcomes.append(outcome)
                self._on_tool(api_key, api_key_store, name, required_scope, outcome)
                continue
            try:
                outcome = self._run_tool(
                    name, _args(call.get("arguments")), ctx, required_scope
                )
            except Exception as exc:  # noqa: BLE001 - keep a plain tool failure
                logger.warning("Assistant tool %s failed: %s", name, type(exc).__name__)
                outcome = ToolOutcome(
                    name,
                    False,
                    "failed",
                    f"I could not finish {name.replace('_', ' ')}: {_text(exc, 180)}",
                    required_scope,
                )
            outcomes.append(outcome)
            self._on_tool(api_key, api_key_store, name, required_scope, outcome)

        tool_lines = [outcome.public() for outcome in outcomes]
        failed = [outcome for outcome in outcomes if not outcome.ok]
        denied_or_blocked = [
            outcome for outcome in outcomes if outcome.status in {"denied", "blocked"}
        ]

        reply_text = _text(slot_reply.text, 4000)
        reply_text = self._remember_facts(user_id, reply_text)
        if not reply_text:
            if outcomes:
                reply_text = outcomes[0].line
            else:
                reply_text = "I answered without starting any work."
        elif failed:
            lower = reply_text.lower()
            honesty = ("could not", "failed", "not able", "did not", "stopped", "waiting")
            if not any(word in lower for word in honesty):
                reply_text = (
                    f"{reply_text} One step did not run: {failed[0].line}"
                )

        saved = self.store.add_message(
            conversation_id,
            user_id,
            "assistant",
            reply_text,
            source=slot_reply.source or "assistant",
            tool_lines=tool_lines,
        )

        if outcomes:
            outcome_name = (
                "failed"
                if any(item.status == "failed" for item in outcomes)
                else ("blocked" if denied_or_blocked else "succeeded")
            )
            error_line = _join_lines(
                [item.line for item in outcomes if not item.ok]
            )
            steps = [
                {
                    "index": index,
                    "key": item.tool,
                    "title": item.line,
                    "status": "done" if item.ok else "failed",
                    "summary": item.line,
                    "error": "" if item.ok else item.line,
                }
                for index, item in enumerate(outcomes)
            ]
            try:
                from app.services.run_log import RunLogStore

                tool_names = ", ".join(item.tool for item in outcomes)
                RunLogStore(self.path).record_run(
                    user_id,
                    "assistant",
                    outcome=outcome_name,
                    job_ref=conversation_id,
                    title=title_for(prompt),
                    steps=steps,
                    error=error_line,
                    summary=f"{reply_text} Tools: {tool_names}."[:220],
                    lesson_kind="assistant",
                )
            except Exception:  # noqa: BLE001 - the answer still stands if logging fails
                logger.warning("Assistant run log could not be saved.")

        return {
            "conversation_id": conversation_id,
            "reply": reply_text,
            "message": saved,
            "tool_lines": tool_lines,
            "tools_used": [item.tool for item in outcomes],
            "slot": getattr(slot, "key", "nexusroute"),
            "slot_label": slot.name,
            "source": slot_reply.source or "assistant",
            "created_at": saved["created_at"],
        }

    # ------------------------------------------------------------------ tools
    def _run_tool(
        self,
        name: str,
        args: dict[str, Any],
        ctx: dict[str, Any],
        scope: str,
    ) -> ToolOutcome:
        if name == "start_site_build":
            return self._start_site_build(args, ctx, scope)
        if name == "check_job_status":
            return self._check_job_status(args, ctx, scope)
        if name == "run_browser_action":
            return self._run_browser_action(args, ctx, scope)
        if name == "send_email":
            return self._send_email(args, ctx, scope)
        if name == "read_run_log":
            return self._read_run_log(args, ctx, scope)
        if name == "read_lessons":
            return self._read_lessons(args, ctx, scope)
        if name == "check_money_guard":
            return self._check_money_guard(args, ctx, scope)
        return ToolOutcome(
            name, False, "failed", f"I could not use the tool {name}.", scope
        )

    def _start_site_build(
        self, args: dict[str, Any], ctx: dict[str, Any], scope: str
    ) -> ToolOutcome:
        from app.db import connect
        from app.services.long_jobs import LongJobStore
        from app.services.money_guard import MoneyGuard, format_usd, public_cost

        prompt = _text(
            args.get("prompt") or args.get("brief") or args.get("description") or ""
        )
        if not prompt:
            return ToolOutcome(
                "start_site_build",
                False,
                "failed",
                "I could not start a site build: add a short brief first.",
                scope,
            )
        name = _text(args.get("name") or prompt, 80) or "Site build"
        preset = _text(args.get("preset"), 40)
        vibe = _text(args.get("vibe"), 40)
        kind = _text(args.get("kind") or "site", 12).lower()
        if kind not in {"site", "app"}:
            kind = "site"
        guard = MoneyGuard(self.path)
        estimate = max(1, 1)  # one cent planning estimate for a model-assisted build
        decision = guard.start(
            user_id=ctx["user_id"],
            kind="site_build",
            label=name,
            estimate_cents=estimate,
            service="Site build",
            approve=bool(ctx.get("approve_cost")),
        )
        if not decision.get("run"):
            reason = _text(decision.get("question") or decision.get("line"), 200)
            return ToolOutcome(
                "start_site_build",
                False,
                "blocked",
                f"I could not start the site build: {reason}",
                scope,
                {"decision": public_cost(decision)},
            )
        job_store = LongJobStore(self.path)
        try:
            with guard.tracking(decision) as box:
                box["actual_cents"] = estimate
                box["service"] = "Site build"
                job = job_store.create_job(
                    ctx["user_id"],
                    "site_build",
                    name,
                    prompt=prompt,
                    customer=_text(args.get("customer"), 140),
                    steps=[
                        {"key": "read", "title": "Read the brief"},
                        {"key": "draft", "title": "Draft the first page"},
                        {"key": "pages", "title": "Add contact and legal pages"},
                        {"key": "guide", "title": "Run the guide check"},
                        {"key": "save", "title": "Save the finished site"},
                    ],
                    meta={
                        "kind": kind,
                        "preset": preset,
                        "vibe": vibe,
                        "model": "",
                        "source": "assistant",
                    },
                )
        except Exception as exc:  # noqa: BLE001 - money row already marked failed
            return ToolOutcome(
                "start_site_build",
                False,
                "failed",
                f"I could not start the site build: {_text(exc, 180)}",
                scope,
            )
        if ctx.get("start_site_runner"):
            try:
                from app.services.long_job_runners import start_job_runner

                start_job_runner(
                    job["id"],
                    ctx["user_id"],
                    self.path,
                    app=ctx.get("app"),
                    gateway=ctx.get("gateway"),
                )
            except Exception:  # noqa: BLE001 - saved job can still be resumed later
                logger.warning("Assistant site build runner did not start.")
        return ToolOutcome(
            "start_site_build",
            True,
            "ok",
            f"Started a site build for {name}.",
            scope,
            {"job_id": job["id"], "status": job["status"], "name": name, "spent": format_usd(estimate)},
        )

    def _check_job_status(
        self, args: dict[str, Any], ctx: dict[str, Any], scope: str
    ) -> ToolOutcome:
        from app.services.long_jobs import LongJobStore

        jobs = LongJobStore(self.path)
        job_id = _text(args.get("job_id"), 80)
        if job_id:
            job = jobs.get_job(
                job_id, ctx["user_id"], include_all=bool(ctx.get("is_owner"))
            )
            if job is None:
                return ToolOutcome(
                    "check_job_status",
                    False,
                    "failed",
                    "I could not find that job in this account.",
                    scope,
                )
            line = (
                f"Job {job.get('name') or job.get('kind')} is {job.get('state_label')}: "
                f"{job.get('steps_done', 0)} of {job.get('total_steps', 0)} steps done."
            )
            return ToolOutcome(
                "check_job_status",
                True,
                "ok",
                line,
                scope,
                {
                    "job_id": job["id"],
                    "status": job["status"],
                    "state_label": job.get("state_label"),
                },
            )
        rows = jobs.list_jobs(
            ctx["user_id"], include_all=bool(ctx.get("is_owner"))
        )[:5]
        if not rows:
            return ToolOutcome(
                "check_job_status", True, "ok", "No jobs found for this account.", scope
            )
        names = "; ".join(
            f"{row.get('name') or row.get('kind')} ({row.get('state_label')})"
            for row in rows
        )
        return ToolOutcome(
            "check_job_status",
            True,
            "ok",
            f"Latest jobs: {names}.",
            scope,
            {"jobs": [{"id": row["id"], "status": row["status"]} for row in rows]},
        )

    def _run_browser_action(
        self, args: dict[str, Any], ctx: dict[str, Any], scope: str
    ) -> ToolOutcome:
        from app.services.browser_actions import (
            BrowserActionBlocked,
            BrowserActionError,
            BrowserActionStore,
        )

        actions = args.get("actions")
        if not isinstance(actions, list) or not actions:
            return ToolOutcome(
                "run_browser_action",
                False,
                "failed",
                "I could not start a browser action: list the steps first.",
                scope,
            )
        name = _text(args.get("name") or "Browser action", 100)
        url = _text(args.get("url"), 1000)
        try:
            job = BrowserActionStore(self.path).create_job(
                ctx["user_id"],
                name,
                actions,
                url=url,
                start=bool(ctx.get("start_browser", True)),
            )
        except BrowserActionBlocked as exc:
            return ToolOutcome(
                "run_browser_action",
                False,
                "blocked",
                f"I could not start the browser action: {_text(exc, 200)}",
                scope,
            )
        except (BrowserActionError, ValueError, PermissionError) as exc:
            return ToolOutcome(
                "run_browser_action",
                False,
                "failed",
                f"I could not start the browser action: {_text(exc, 200)}",
                scope,
            )
        line = f"Started a browser action for {name}."
        if job.get("status") == "awaiting_owner":
            line = f"Started a browser action for {name} and stopped for your OK."
        return ToolOutcome(
            "run_browser_action",
            True,
            "ok",
            line,
            scope,
            {"job_id": job["id"], "status": job["status"], "name": name},
        )

    def _send_email(
        self, args: dict[str, Any], ctx: dict[str, Any], scope: str
    ) -> ToolOutcome:
        from app.services.email_store import EmailStore
        from app.services.money_guard import MoneyGuard, estimate_job, public_cost

        store = EmailStore(self.path)
        draft_id = _text(args.get("draft_id"), 80)
        if draft_id:
            draft = store.get_email(draft_id, ctx["user_id"])
            if draft is None:
                return ToolOutcome(
                    "send_email",
                    False,
                    "failed",
                    "I could not find that email draft in this account.",
                    scope,
                )
            return ToolOutcome(
                "send_email",
                True,
                "waiting_owner",
                f"The email draft to {draft.get('to') or 'the recipient'} is saved. "
                "It waits for your approval before sending.",
                scope,
                {"draft_id": draft["id"], "needs_approval": True},
            )
        to = _text(args.get("to"), 320)
        subject = _text(args.get("subject"), 240)
        body = _text(args.get("body"), 20000)
        if not to or not subject or not body:
            return ToolOutcome(
                "send_email",
                False,
                "failed",
                "I could not save the email draft: add the recipient, subject and body.",
                scope,
            )
        guard = MoneyGuard(self.path)
        estimate = estimate_job("outbound_email", 1)
        decision = guard.start(
            user_id=ctx["user_id"],
            kind="outbound_email",
            label=f"Email draft to {to}",
            estimate_cents=estimate,
            service="Email",
            approve=bool(ctx.get("approve_cost")),
        )
        if not decision.get("run"):
            reason = _text(decision.get("question") or decision.get("line"), 200)
            return ToolOutcome(
                "send_email",
                False,
                "blocked",
                f"I could not save the email draft: {reason}",
                scope,
                {"decision": public_cost(decision)},
            )
        try:
            draft = store.create_draft(
                instruction=_text(args.get("instruction") or "Email from Nexus assistant", 2000),
                recipient=to,
                subject=subject,
                body=body,
                user_id=ctx["user_id"],
            )
        except Exception as exc:  # noqa: BLE001
            if decision.get("job_id") is not None:
                guard.finish(
                    int(decision["job_id"]), actual_cents=0, status="failed", error=str(exc)
                )
            return ToolOutcome(
                "send_email",
                False,
                "failed",
                f"I could not save the email draft: {_text(exc, 180)}",
                scope,
            )
        if decision.get("job_id") is not None:
            guard.finish(
                int(decision["job_id"]),
                actual_cents=0,
                status="succeeded",
                service="Email draft",
            )
        return ToolOutcome(
            "send_email",
            True,
            "waiting_owner",
            f"Saved an email draft to {to}. It waits for your approval before sending.",
            scope,
            {"draft_id": draft["id"], "needs_approval": True},
        )

    def _read_run_log(
        self, args: dict[str, Any], ctx: dict[str, Any], scope: str
    ) -> ToolOutcome:
        from app.services.run_log import RunLogStore

        try:
            limit = max(1, min(int(args.get("limit") or 5), 20))
        except (TypeError, ValueError):
            limit = 5
        listed = RunLogStore(self.path).list_runs(
            ctx["user_id"], include_all=bool(ctx.get("is_owner")), limit=limit
        )
        items = listed.get("items") or []
        if not items:
            return ToolOutcome(
                "read_run_log", True, "ok", "The run log is empty.", scope, {"items": []}
            )
        brief = "; ".join(
            f"{item.get('kind_label') or item.get('kind')} "
            f"{item.get('outcome')}: {item.get('title') or 'Untitled'}"
            for item in items[:3]
        )
        return ToolOutcome(
            "read_run_log",
            True,
            "ok",
            f"Read the last {len(items)} run right{'s' if len(items) != 1 else ''}. {brief}.",
            scope,
            {
                "items": [
                    {
                        "id": item.get("id"),
                        "kind": item.get("kind"),
                        "outcome": item.get("outcome"),
                        "title": item.get("title"),
                    }
                    for item in items
                ]
            },
        )

    def _read_lessons(
        self, args: dict[str, Any], ctx: dict[str, Any], scope: str
    ) -> ToolOutcome:
        from app.services.run_log import RunLessonStore

        try:
            limit = max(1, min(int(args.get("limit") or 5), 20))
        except (TypeError, ValueError):
            limit = 5
        rows = RunLessonStore(self.path).list_lessons(
            ctx["user_id"], include_all=bool(ctx.get("is_owner")), limit=limit
        )
        if not rows:
            return ToolOutcome(
                "read_lessons", True, "ok", "No lessons saved yet.", scope, {"items": []}
            )
        brief = "; ".join(str(row.get("lesson") or "") for row in rows[:3])
        return ToolOutcome(
            "read_lessons",
            True,
            "ok",
            f"Read {len(rows)} saved lesson{'s' if len(rows) != 1 else ''}. {brief}.",
            scope,
            {
                "items": [
                    {
                        "id": row.get("id"),
                        "lesson": row.get("lesson"),
                        "job_kind": row.get("job_kind"),
                    }
                    for row in rows
                ]
            },
        )

    def _check_money_guard(
        self, args: dict[str, Any], ctx: dict[str, Any], scope: str
    ) -> ToolOutcome:
        from app.services.money_guard import MoneyGuard, format_usd

        state = MoneyGuard(self.path).state()
        line = (
            f"Money guard: {format_usd(state['spent_cents'])} spent this month, "
            f"{format_usd(state['left_cents'])} left. "
            f"Job limit {format_usd(state['job_limit_cents'])}."
        )
        return ToolOutcome(
            "check_money_guard",
            True,
            "ok",
            line,
            scope,
            {
                "spent_cents": state["spent_cents"],
                "left_cents": state["left_cents"],
                "job_limit_cents": state["job_limit_cents"],
                "monthly_limit_cents": state["monthly_limit_cents"],
            },
        )


__all__ = [
    "AssistantError",
    "AssistantService",
    "NEXUS_IDENTITY",
    "TOOL_DEFINITIONS",
    "TOOL_SCOPES",
    "ToolOutcome",
]
