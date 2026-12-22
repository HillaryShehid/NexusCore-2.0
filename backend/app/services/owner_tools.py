"""Owner-only site inspection and safe self-fixes for Nexus.

The chat route builds this executor only when the signed-in account is the
owner (admin). Read tools inspect backend routes, the live database schema,
masked settings, logs/errors, service health and the owner's saved knowledge.
Low-risk action tools write an audit row with who, what, when and before/after.
Risky changes can only become a pending fix proposal for owner approval; they
never execute from chat.
"""

from __future__ import annotations

import json
import logging
import os
import re
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Mapping

import httpx

from app import db
from app.core.config import (
    load_allowed_origins,
    load_gateway_settings,
    load_web_tools_settings,
    settings,
)
from app.db import connect
from app.services.auth_store import UserStore
from app.services.clock import now_utc
from app.services.undo_store import record_undo as write_undo
from app.services.agentmail_service import (
    AGENTMAIL_FROM_EMAIL,
    AGENTMAIL_FROM_NAME,
    AGENTMAIL_INBOX_ID,
    agentmail_api_key,
)
from app.services.email_store import EmailAccountStore
from app.services.knowledge_store import knowledge_store_for
from app.services.memory_store import MemoryStore, tokens as memory_tokens
from app.services.omniroute_bridge import (
    public_url as omni_public_url,
    sso_secret as omni_sso_secret,
)
from app.services.owner_store import (
    JOB_KINDS,
    OwnerStore,
    PROPOSAL_RISKS,
    PROPOSAL_STATUSES,
)
from app.services.personal_store import PersonalStore
from app.services.reminders import ReminderStore
from app.services.request_log_store import RequestLogStore
from app.services.tool_run_store import ToolRunStore

logger = logging.getLogger(__name__)

MASK = "••••••••"
MAX_OUTPUT_CHARS = 8000
DEFAULT_LOG_LIMIT = 15
MAX_REMINDER_MINUTES = 525_600  # one year
ALLOWED_CONFIG_KEYS = ("display_name", "timezone", "personality")
_READ_TOOLS = (
    "inspect_api_routes",
    "inspect_database_schema",
    "inspect_settings",
    "inspect_logs",
    "inspect_health",
    "search_my_knowledge",
    "list_fix_proposals",
)
_ACTION_TOOLS = (
    "write_internal_note",
    "schedule_reminder",
    "update_account_config",
    "queue_job",
    "retry_failed_job",
    "record_fix_suggestion",
    "propose_fix",
)
OWNER_READ_TOOL_NAMES = frozenset(_READ_TOOLS)
OWNER_ACTION_TOOL_NAMES = frozenset(_ACTION_TOOLS)
OWNER_TOOL_NAMES = OWNER_READ_TOOL_NAMES | OWNER_ACTION_TOOL_NAMES

_STOPWORDS = frozenset(
    {
        "about", "after", "all", "and", "any", "anything", "are", "can", "did",
        "does", "for", "from", "have", "how", "info", "information", "into",
        "know", "mine", "my", "something", "tell", "that", "the", "this",
        "was", "what", "when", "where", "which", "who", "why", "with", "you",
        "your",
    }
)

_CREDENTIAL_PATTERN = re.compile(
    r"(?i)(\b(?:api[\s_-]?key|secret(?:[\s_-]?key)?|private[\s_-]?key|"
    r"access[\s_-]?key|key|token|secret|password|passwd|authorization)\b"
    r"[\"']?\s*[:=]\s*[\"']?)([^\s\"',;}{]+)"
)
_CREDENTIAL_SAFE_VALUES = frozenset(
    {"not", "set", "none", "unset", "null", "masked", "••••••••"}
)


def _mask_credential_match(match: re.Match[str]) -> str:
    value = match.group(2)
    if value.startswith("•") or value.lower() in _CREDENTIAL_SAFE_VALUES:
        return match.group(0)
    return match.group(1) + MASK


OWNER_TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "inspect_api_routes",
            "description": (
                "List this backend's API routes and what each route does. Use when "
                "asked to look around the site, find an endpoint, or explain how a "
                "feature works. Options: search text and HTTP method."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "search": {
                        "type": "string",
                        "description": "Optional words to match in the path or description.",
                    },
                    "method": {
                        "type": "string",
                        "description": "Optional HTTP method filter, for example GET or POST.",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "inspect_database_schema",
            "description": (
                "Show table names and column schemas from the live database. This is "
                "schema-only and read-only: it cannot run SQL, read rows or write."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "table": {
                        "type": "string",
                        "description": "Optional table name (or part of it) to inspect.",
                    }
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "inspect_settings",
            "description": (
                "Show this account's settings and the site's configuration with every "
                "secret masked. Never returns key values, tokens or passwords."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "inspect_logs",
            "description": (
                "Show recent job and turn logs, recent errors, owner jobs and audit "
                "actions for this account only. Use for 'why did that break'."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "kind": {
                        "type": "string",
                        "enum": ["all", "turns", "errors", "jobs", "audit"],
                        "description": "Which records to show. Default is all.",
                    },
                    "limit": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 50,
                        "description": "How many rows to show (default 15).",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "inspect_health",
            "description": (
                "Check the health of nexus-backend, its database, the model gateway "
                "and nexus-route by calling the health endpoints now."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_my_knowledge",
            "description": (
                "Search this account's saved memories, notes, research notes and "
                "master documents for a topic. Use when asked 'what do I know about X'."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Topic or keywords to search for.",
                    }
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_fix_proposals",
            "description": (
                "List risky-change proposals for this owner, with status and risk."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "status": {
                        "type": "string",
                        "enum": ["all", "pending", "approved", "rejected"],
                        "description": "Filter by status. Default is all.",
                    }
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_internal_note",
            "description": (
                "Low-risk self-fix: write an internal note visible in the owner's "
                "Personal notes. Audited automatically."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "Note title."},
                    "body": {"type": "string", "description": "Note text."},
                },
                "required": ["title"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "schedule_reminder",
            "description": (
                "Low-risk self-fix: add a one-time reminder delivered to this chat. "
                "Audited automatically."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {"type": "string", "description": "Reminder text."},
                    "due_in_minutes": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": MAX_REMINDER_MINUTES,
                        "description": "Minutes from now when the reminder is due.",
                    },
                },
                "required": ["text", "due_in_minutes"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "update_account_config",
            "description": (
                "Low-risk self-fix: change one allowed per-account setting: "
                "display_name, timezone or personality. Audited with before/after. "
                "Other settings, keys and provider combos are not allowed here."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "key": {
                        "type": "string",
                        "enum": list(ALLOWED_CONFIG_KEYS),
                        "description": "The allowed setting to change.",
                    },
                    "value": {
                        "type": "string",
                        "description": "The new value. Empty personality resets to default.",
                    },
                },
                "required": ["key", "value"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "queue_job",
            "description": (
                "Low-risk self-fix: add a queued safe job for this account. Allowed "
                "kinds: health_check or refresh_knowledge. Audited automatically."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "kind": {
                        "type": "string",
                        "enum": list(JOB_KINDS),
                        "description": "Safe job kind to queue.",
                    },
                    "title": {
                        "type": "string",
                        "description": "Optional short job title.",
                    },
                },
                "required": ["kind"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "retry_failed_job",
            "description": (
                "Low-risk self-fix: re-queue one failed owner job from this account "
                "so the safe worker runs it again. Audited with before/after."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "job_id": {
                        "type": "string",
                        "description": "Id of the failed job to retry.",
                    }
                },
                "required": ["job_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "record_fix_suggestion",
            "description": (
                "Low-risk self-fix: record a fix suggestion as an internal note and "
                "an audit row. Does not change code or settings."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "Short suggestion title."},
                    "suggestion": {"type": "string", "description": "What to fix and how."},
                    "reason": {"type": "string", "description": "Optional why."},
                },
                "required": ["title", "suggestion"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "propose_fix",
            "description": (
                "Record a risky-change proposal that needs owner approval. NEVER "
                "executes the change. Use for code changes or deploys, schema "
                "changes, key changes, deleting data, or changing provider keys or "
                "combos in NexusRoute. The owner approves or rejects it in the app."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "Short proposal title."},
                    "reason": {"type": "string", "description": "Why the change is needed."},
                    "exact_change": {
                        "type": "string",
                        "description": "Exact change to apply, step by step.",
                    },
                    "risk": {
                        "type": "string",
                        "enum": list(PROPOSAL_RISKS),
                        "description": "Risk level: low, medium or high.",
                    },
                },
                "required": ["title", "reason", "exact_change", "risk"],
            },
        },
    },
]

OWNER_TOOL_POLICY = (
    "Owner site tools are available for this reply (owner account only).\n"
    "Use inspect_api_routes, inspect_database_schema, inspect_settings, inspect_logs, "
    "inspect_health and search_my_knowledge to look around this site, explain why "
    "something broke, or say what the owner knows about a topic. Answer in plain words "
    "and say plainly when a service could not be reached. Settings and logs are masked; "
    "never reveal secrets.\n"
    "Low-risk self-fixes you may do directly, each audited: write_internal_note, "
    "schedule_reminder, update_account_config (only display_name, timezone, personality), "
    "queue_job (health_check or refresh_knowledge), retry_failed_job, record_fix_suggestion.\n"
    "Risky changes (code changes or deploys, schema changes, key changes, deleting data, "
    "or changing provider keys or combos in NexusRoute) must NEVER run directly. Use "
    "propose_fix with title, reason, exact change and risk; the owner approves or rejects "
    "it in the app. Approval only marks the proposal approved. If approved, tell the owner "
    "it is now an instruction for a developer or Code chat to carry out.\n"
    "Act only on this owner's account. If a tool fails, report the plain reason and do "
    "not claim the change happened."
)


@dataclass
class OwnerToolOutcome:
    content: str
    ok: bool = True
    detail: str = ""
    status: str = "ok"
    result_count: int = 0
    query: str = ""


def _text(args: Mapping[str, Any], key: str) -> str:
    value = args.get(key)
    if value is None or isinstance(value, (dict, list, bool)):
        return ""
    return str(value).strip()


def _int_arg(args: Mapping[str, Any], key: str) -> int:
    value = args.get(key)
    if isinstance(value, bool) or value is None:
        raise ValueError(f"{key} must be a whole number.")
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{key} must be a whole number.") from exc


def _one_line(value: Any, limit: int) -> str:
    cleaned = " ".join(str(value or "").split())
    if len(cleaned) > limit:
        return cleaned[: max(0, limit - 1)].rstrip() + "…"
    return cleaned


def _first_line(value: Any) -> str:
    if not value:
        return ""
    for line in str(value).splitlines():
        cleaned = " ".join(line.split()).strip("#*- ")
        if cleaned:
            return cleaned
    return ""


class OwnerToolExecutor:
    """Execute one owner tool call for the signed-in owner account."""

    def __init__(
        self,
        *,
        database_path: str,
        user_id: str,
        conversation_id: str | None = None,
        app: Any = None,
        key_pool: Any = None,
        auth_required: bool = True,
        secret_key: str = "",
        timezone_name: str = "UTC",
        clock: Callable[[], datetime] | None = None,
        http_get: Callable[..., Any] | None = None,
    ) -> None:
        self.database_path = str(database_path)
        self.user_id = user_id
        self.conversation_id = conversation_id
        self.app = app
        self.key_pool = key_pool
        self.auth_required = bool(auth_required)
        self.secret_key = secret_key or ""
        self.timezone_name = timezone_name or "UTC"
        self._now = clock or now_utc
        self._http_get = http_get or httpx.get
        self.store = OwnerStore(self.database_path)
        self._secret_cache: list[str] | None = None

    # -------------------------------------------------------------- security

    def _add_secret(self, values: list[str], value: Any) -> None:
        if isinstance(value, str):
            cleaned = value.strip()
            if len(cleaned) >= 6 and cleaned not in values:
                values.append(cleaned)

    def _collect_mapping_secrets(self, values: list[str], data: Any) -> None:
        """Collect values under credential-like field names from stored data."""
        if isinstance(data, Mapping):
            for key, value in data.items():
                name = str(key).lower().replace("-", "_")
                if isinstance(value, str) and any(
                    token in name
                    for token in (
                        "api_key",
                        "secret",
                        "token",
                        "password",
                        "passwd",
                        "credential",
                        "authorization",
                        "private_key",
                    )
                ):
                    self._add_secret(values, value)
                elif isinstance(value, (Mapping, list, tuple)):
                    self._collect_mapping_secrets(values, value)
        elif isinstance(data, (list, tuple)):
            for item in data:
                self._collect_mapping_secrets(values, item)

    def _collect_stored_secrets(self, values: list[str]) -> None:
        """Include this owner's stored provider and sending-account secrets."""
        pool_found = False
        pool = self.key_pool
        if pool is not None:
            entries_getter = getattr(pool, "_entries", None)
            if callable(entries_getter):
                try:
                    raw = entries_getter()
                    entries = (
                        raw[1]
                        if isinstance(raw, tuple) and len(raw) == 2
                        else raw
                    )
                    self._collect_mapping_secrets(values, entries)
                    pool_found = True
                except Exception:  # noqa: BLE001 - masking is best effort
                    logger.debug("Stored key entries could not be read for redaction.")
        server_secret = self.secret_key or str(
            getattr(getattr(self.app, "state", None), "secret_key", "") or ""
        )
        if not server_secret:
            return
        try:
            email_account = EmailAccountStore(
                self.database_path, server_secret
            ).read(self.user_id)
            self._collect_mapping_secrets(values, email_account)
        except Exception:  # noqa: BLE001 - no stored account or cannot decrypt
            pass
        if not pool_found:
            try:
                from app.services.key_store import DatabaseKeyStore
                from app.services.key_vault import EncryptedKeyCodec

                state = DatabaseKeyStore(
                    self.database_path,
                    self.user_id,
                    EncryptedKeyCodec(server_secret),
                ).read_optional()
                self._collect_mapping_secrets(values, state)
            except Exception:  # noqa: BLE001 - no stored pool or cannot decrypt
                pass

    def _known_secret_values(self) -> list[str]:
        if self._secret_cache is not None:
            return self._secret_cache
        values: list[str] = []
        self._add_secret(values, self.secret_key)
        self._add_secret(values, settings.secret_key)
        self._add_secret(values, settings.turso_auth_token)
        self._add_secret(values, settings.setup_token)
        self._add_secret(values, settings.vapid_private_key)
        for loader in (
            lambda: load_gateway_settings().api_key,
            lambda: load_web_tools_settings().tavily_api_key,
            lambda: load_web_tools_settings().jina_api_key,
            lambda: omni_sso_secret(),
            lambda: agentmail_api_key(),
        ):
            try:
                self._add_secret(values, loader())
            except Exception:  # noqa: BLE001 - masking is best effort
                continue
        for name, raw in os.environ.items():
            upper = name.upper()
            if any(
                word in upper
                for word in (
                    "SECRET",
                    "TOKEN",
                    "PASSWORD",
                    "PASSWD",
                    "API_KEY",
                    "PRIVATE_KEY",
                )
            ):
                self._add_secret(values, raw)
        self._collect_stored_secrets(values)
        values.sort(key=len, reverse=True)
        self._secret_cache = values
        return values

    def scrub_secrets(self, text: str) -> str:
        """Remove known secret values and common token shapes from output."""
        if not text:
            return ""
        cleaned = str(text)
        for value in self._known_secret_values():
            if value and value in cleaned:
                cleaned = cleaned.replace(value, MASK)
        cleaned = re.sub(
            r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]{8,}", r"\1" + MASK, cleaned
        )
        cleaned = re.sub(r"\bAQ\.[A-Za-z0-9_-]{12,}\b", MASK, cleaned)
        cleaned = re.sub(
            r"\b(?:sk|gsk|pk|rk|xoxb|xoxp|ghp|gho|glpat|re)[_-][A-Za-z0-9][A-Za-z0-9._-]{11,}\b",
            MASK,
            cleaned,
        )
        cleaned = re.sub(r"\bscrypt\$[^\s\"']+", MASK, cleaned)
        cleaned = _CREDENTIAL_PATTERN.sub(_mask_credential_match, cleaned)
        return cleaned

    def _sanitize(self, value: Any, key: str = "") -> Any:
        sensitive_names = {
            "api_key",
            "password",
            "token",
            "secret",
            "private_key",
            "auth_token",
            "setup_token",
            "tavily_api_key",
            "jina_api_key",
            "vapid_private_key",
        }
        if isinstance(value, dict):
            return {
                str(k): self._sanitize(v, str(k)) for k, v in value.items()
            }
        if isinstance(value, list):
            return [self._sanitize(item) for item in value]
        normalized = key.lower()
        looks_sensitive = (
            normalized in sensitive_names
            or normalized.endswith("_api_key")
            or normalized.endswith("_secret")
            or normalized.endswith("_private_key")
            or normalized.endswith("_auth_token")
        ) and not normalized.endswith(("_configured", "_set", "_enabled"))
        if looks_sensitive and not isinstance(value, (bool, int, float, type(None))):
            text = str(value).strip()
            if text in {MASK, "not set"}:
                return text
            return MASK if text else "not set"
        if isinstance(value, str):
            return self.scrub_secrets(value)
        return value

    def _outcome(
        self,
        content: str,
        *,
        ok: bool = True,
        detail: str = "",
        status: str = "ok",
        result_count: int = 0,
        query: str = "",
    ) -> OwnerToolOutcome:
        safe = self.scrub_secrets(content).strip()
        if len(safe) > MAX_OUTPUT_CHARS:
            safe = safe[: MAX_OUTPUT_CHARS - 60].rstrip() + "\n… (shortened; ask for a narrower view)"
        return OwnerToolOutcome(
            content=safe,
            ok=ok,
            detail=_one_line(self.scrub_secrets(detail), 120),
            status=status,
            result_count=max(0, int(result_count)),
            query=_one_line(query, 300),
        )

    # --------------------------------------------------------------- dispatch

    def _target_for(self, tool: str, args: Mapping[str, Any]) -> str:
        if tool == "retry_failed_job":
            return _one_line(_text(args, "job_id"), 200)
        if tool == "update_account_config":
            return _one_line(_text(args, "key").lower(), 80)
        if tool == "queue_job":
            return _one_line(_text(args, "kind").lower(), 80)
        if tool in {"write_internal_note", "record_fix_suggestion", "propose_fix"}:
            return _one_line(_text(args, "title"), 200)
        return ""

    def _query_for(self, tool: str, args: Mapping[str, Any]) -> str:
        if tool == "update_account_config":
            return _text(args, "key")
        if tool == "retry_failed_job":
            return _text(args, "job_id")
        if tool == "queue_job":
            return _text(args, "kind")
        if tool == "inspect_api_routes":
            return " ".join(
                part for part in (_text(args, "method"), _text(args, "search")) if part
            )
        if tool == "inspect_database_schema":
            return _text(args, "table")
        if tool == "inspect_logs":
            return _text(args, "kind")
        if tool == "search_my_knowledge":
            return _text(args, "query")
        if tool == "list_fix_proposals":
            return _text(args, "status")
        if tool == "schedule_reminder":
            return _text(args, "text")
        if tool == "write_internal_note":
            return _text(args, "title")
        if tool == "record_fix_suggestion":
            return _text(args, "title")
        if tool == "propose_fix":
            return _text(args, "title")
        return tool

    def execute(self, name: str, raw_arguments: Any) -> OwnerToolOutcome:
        tool = str(name or "").strip()
        arguments = raw_arguments
        if isinstance(arguments, str):
            try:
                arguments = json.loads(arguments) if arguments.strip() else {}
            except ValueError:
                arguments = {}
        if not isinstance(arguments, Mapping):
            arguments = {}
        args = dict(arguments)
        if tool not in OWNER_TOOL_NAMES:
            return self._outcome(
                f"Unknown owner tool {tool or '(none)'}. Available owner tools: "
                + ", ".join(sorted(OWNER_TOOL_NAMES))
                + ".",
                ok=False,
                detail="unknown owner tool",
                status="error",
                query=tool,
            )
        handler = getattr(self, f"_tool_{tool}")
        try:
            outcome = handler(args)
        except Exception as exc:  # noqa: BLE001 - safe error back to the model
            logger.warning("Owner tool %s failed: %s", tool, type(exc).__name__)
            message = self.scrub_secrets(str(exc)) or "The tool could not complete."
            if tool in OWNER_ACTION_TOOL_NAMES:
                error_after = {"error": message}
                before = (
                    self._account_snapshot().get(_text(args, "key").lower())
                    if tool == "update_account_config"
                    else None
                )
                self._write_audit(
                    tool,
                    target=self._target_for(tool, args),
                    summary=f"Action failed: {message}",
                    before=(
                        {_text(args, "key"): before}
                        if tool == "update_account_config" and before is not None
                        else None
                    ),
                    after=error_after,
                    status="error",
                )
            return self._outcome(
                f"{tool} failed: {message}",
                ok=False,
                detail="action failed" if tool in OWNER_ACTION_TOOL_NAMES else "read failed",
                status="error",
                query=self._query_for(tool, args),
            )
        return outcome

    def _write_audit(
        self,
        action: str,
        *,
        target: str = "",
        summary: str = "",
        before: Any = None,
        after: Any = None,
        status: str = "ok",
    ) -> int:
        return self.store.audit(
            self.user_id,
            action,
            target=target,
            summary=_one_line(self.scrub_secrets(summary), 1000),
            before=before,
            after=after,
            status=status,
        )

    # ----------------------------------------------------------- read: routes

    def _route_rows(self) -> list[tuple[str, str, str]]:
        """Read method, path and a short description from the live app."""
        if self.app is None:
            return []
        openapi_fn = getattr(self.app, "openapi", None)
        if callable(openapi_fn):
            try:
                spec = openapi_fn()
                paths = spec.get("paths") if isinstance(spec, Mapping) else None
                if isinstance(paths, Mapping):
                    rows: list[tuple[str, str, str]] = []
                    for raw_path, operations in paths.items():
                        if not isinstance(operations, Mapping):
                            continue
                        path = str(raw_path)
                        if not path.startswith(("/api", "/v1", "/sites", "/s/")):
                            continue
                        for raw_method, operation in operations.items():
                            method = str(raw_method).upper()
                            if method not in {"GET", "POST", "PUT", "PATCH", "DELETE"}:
                                continue
                            op = operation if isinstance(operation, Mapping) else {}
                            description = (
                                _first_line(op.get("description"))
                                or _one_line(op.get("summary"), 220)
                                or _one_line(op.get("operationId"), 220)
                                or "API endpoint"
                            )
                            rows.append((path, method, _one_line(description, 220)))
                    return rows
            except Exception:  # noqa: BLE001 - fall back to raw route objects
                logger.warning("OpenAPI route listing was unavailable.")
        raw_routes = getattr(self.app, "routes", None) or []
        rows = []
        excluded = {"/openapi.json", "/docs", "/redoc", "/docs/oauth2-redirect"}
        for route in raw_routes:
            path = str(getattr(route, "path", "") or "")
            if not path or path in excluded:
                continue
            methods = sorted(
                str(item).upper()
                for item in (getattr(route, "methods", None) or set())
                if str(item).upper() in {"GET", "POST", "PUT", "PATCH", "DELETE"}
            )
            if not methods:
                continue
            description = (
                _first_line(getattr(route, "summary", None))
                or _first_line(getattr(route, "description", None))
                or _first_line(getattr(getattr(route, "endpoint", None), "__doc__", None))
                or str(getattr(route, "name", "") or "API endpoint")
            )
            description = _one_line(description, 220)
            for verb in methods:
                rows.append((path, verb, description))
        return rows

    def _tool_inspect_api_routes(self, args: dict[str, Any]) -> OwnerToolOutcome:
        all_rows = self._route_rows()
        if not all_rows:
            return self._outcome(
                "The API route table is not available in this context.",
                ok=False,
                detail="route table unavailable",
                status="error",
                query="routes",
            )
        search = _one_line(_text(args, "search"), 200).casefold()
        method_filter = _one_line(_text(args, "method"), 10).upper()
        rows: list[tuple[str, str, str]] = []
        for path, method, description in all_rows:
            if method_filter and method_filter != method:
                continue
            haystack = f"{path} {method} {description}".casefold()
            if search and search not in haystack:
                continue
            rows.append((path, method, description))
        rows.sort(key=lambda item: (item[0], item[1]))
        if not rows:
            qualifier = f" for “{_text(args, 'search') or method_filter}”" if (search or method_filter) else ""
            return self._outcome(
                f"No backend API routes matched{qualifier}.",
                detail="no matching routes",
                result_count=0,
                query=self._query_for("inspect_api_routes", args),
            )
        lines = [
            f"Backend API routes ({len(rows)} shown; method path — what it does):"
        ]
        for path, verb, description in rows:
            lines.append(f"{verb} {path} — {description}")
        return self._outcome(
            "\n".join(lines),
            detail=f"{len(rows)} routes listed",
            result_count=len(rows),
            query=self._query_for("inspect_api_routes", args),
        )

    # ----------------------------------------------------------- read: schema

    def _tool_inspect_database_schema(self, args: dict[str, Any]) -> OwnerToolOutcome:
        requested = _one_line(_text(args, "table"), 100)
        backend = db.database_backend()
        try:
            with closing(connect(self.database_path)) as connection:
                rows = connection.execute(
                    "SELECT name FROM sqlite_master"
                    " WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
                    " ORDER BY name"
                ).fetchall()
                all_tables = [
                    str(row["name"])
                    for row in rows
                    if str(row["name"]).strip()
                ]
                matches = all_tables
                if requested:
                    needle = requested.casefold()
                    exact = [name for name in all_tables if name.casefold() == needle]
                    matches = exact or [
                        name for name in all_tables if needle in name.casefold()
                    ]
                    if not matches:
                        return self._outcome(
                            f"No table matched “{requested}”. Available tables: "
                            + ", ".join(all_tables)
                            + ".",
                            ok=False,
                            detail="table not found",
                            status="error",
                            result_count=0,
                            query=self._query_for("inspect_database_schema", args),
                        )
                lines = [
                    f"Live database schema — backend {backend}; {len(all_tables)} tables; "
                    f"showing {len(matches)}. Read-only schema view, no row data."
                    + (
                        ""
                        if requested
                        else " Ask with a table name for full column flags."
                    )
                ]
                if not requested:
                    # Keep the overview compact so every table name fits in the
                    # tool output budget; full columns are one table-name ask away.
                    summary: list[str] = []
                    for table in matches[:60]:
                        quoted = '"' + table.replace('"', '""') + '"'
                        columns = connection.execute(
                            f"PRAGMA table_info({quoted})"
                        ).fetchall()
                        summary.append(f"{table} ({len(columns)})")
                    lines.append("Tables: " + ", ".join(summary))
                else:
                    for table in matches[:40]:
                        quoted = '"' + table.replace('"', '""') + '"'
                        columns = connection.execute(
                            f"PRAGMA table_info({quoted})"
                        ).fetchall()
                        parts: list[str] = []
                        for column in columns:
                            name = str(column["name"])
                            ctype = str(column["type"] or "TEXT")
                            tags: list[str] = []
                            if int(column["pk"] or 0):
                                tags.append("PK")
                            if int(column["notnull"] or 0) and not int(column["pk"] or 0):
                                tags.append("NOT NULL")
                            suffix = f" ({', '.join(tags)})" if tags else ""
                            parts.append(f"{name} {ctype}{suffix}")
                        lines.append(
                            f"{table} ({len(columns)} columns): "
                            + (", ".join(parts) if parts else "(no columns)")
                        )
                if len(matches) > 60:
                    lines.append(
                        "… more tables not shown; ask for a specific table name."
                    )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Database schema inspection failed: %s", type(exc).__name__)
            return self._outcome(
                f"The database schema could not be read: {self.scrub_secrets(str(exc)) or 'database error'}",
                ok=False,
                detail="schema read failed",
                status="error",
                query=self._query_for("inspect_database_schema", args),
            )
        return self._outcome(
            "\n".join(lines),
            detail=f"{len(matches)} table schema(s)",
            result_count=len(matches),
            query=self._query_for("inspect_database_schema", args),
        )

    # --------------------------------------------------------- read: settings

    def _account_snapshot(self) -> dict[str, str]:
        user = UserStore(self.database_path).get_user(self.user_id)
        if user is None:
            return {key: "" for key in ALLOWED_CONFIG_KEYS}
        return {
            "display_name": user.name or "",
            "timezone": user.timezone,
            "personality": user.personality,
        }

    def _email_settings_summary(self) -> dict[str, Any]:
        if agentmail_api_key():
            return {
                "configured": True,
                "provider": "agentmail",
                "shared": True,
                "inbox_id": AGENTMAIL_INBOX_ID,
                "from_email": AGENTMAIL_FROM_EMAIL,
                "from_name": AGENTMAIL_FROM_NAME,
                "host": "",
                "port": 0,
                "username": "",
                "tls": True,
                "api_key": MASK,
                "password": "not set",
            }
        secret = self.secret_key or str(
            getattr(getattr(self.app, "state", None), "secret_key", "") or ""
        )
        if not secret:
            return {"status": "unavailable (no server secret in this context)"}
        try:
            store = EmailAccountStore(self.database_path, secret)
            public = store.public(self.user_id)
            key_set = bool(str(public.get("masked_key") or "").strip())
            password_set = bool(public.get("password_set"))
            return {
                "configured": bool(public.get("configured")),
                "provider": str(public.get("provider") or ""),
                "from_email": str(public.get("from_email") or ""),
                "from_name": str(public.get("from_name") or ""),
                "host": str(public.get("host") or ""),
                "port": int(public.get("port") or 465),
                "username": str(public.get("username") or ""),
                "tls": bool(public.get("tls", True)),
                "api_key": MASK if key_set else "not set",
                "password": MASK if password_set else "not set",
            }
        except Exception:  # noqa: BLE001 - never leak a key error detail
            return {"status": "could not read the sending account safely"}

    def _key_pool_summary(self) -> dict[str, Any]:
        pool = self.key_pool
        if pool is not None:
            getter = getattr(pool, "get_dashboard_stats", None)
            if callable(getter):
                try:
                    stats = getter()
                    if isinstance(stats, Mapping):
                        providers: list[str] = []
                        for entry in stats.get("providers") or []:
                            if isinstance(entry, Mapping):
                                ident = entry.get("provider") or entry.get("id")
                            else:
                                ident = entry
                            if ident and str(ident) not in providers:
                                providers.append(str(ident))
                        return {
                            "mode": str(stats.get("mode") or "unknown"),
                            "active_keys": int(stats.get("active_keys") or 0),
                            "total_keys": int(stats.get("total_keys") or 0),
                            "total_requests": int(stats.get("total_requests") or 0),
                            "last_provider": (
                                str(stats.get("last_provider"))
                                if stats.get("last_provider")
                                else None
                            ),
                            "providers": sorted(providers)[:20],
                        }
                except Exception:  # noqa: BLE001
                    logger.warning("Key pool summary was unavailable.")
        try:
            with closing(connect(self.database_path)) as connection:
                row = connection.execute(
                    "SELECT COUNT(*) AS count FROM provider_key_pools WHERE user_id = ?",
                    (self.user_id,),
                ).fetchone()
            saved = bool(row and int(row["count"] or 0) > 0)
        except Exception:  # noqa: BLE001
            saved = False
        return {
            "saved_pool": saved,
            "note": "Key details are not read in this context; counts unavailable.",
        }

    def _tool_inspect_settings(self, args: dict[str, Any]) -> OwnerToolOutcome:
        del args
        user_store = UserStore(self.database_path)
        user = user_store.get_user(self.user_id)
        if user is None:
            return self._outcome(
                "The owner account could not be found.",
                ok=False,
                detail="account not found",
                status="error",
                query="settings",
            )
        gateway = load_gateway_settings()
        web = load_web_tools_settings()
        try:
            origins = load_allowed_origins()
        except Exception:  # noqa: BLE001
            origins = []
        state = getattr(self.app, "state", None) if self.app is not None else None
        auth_required = bool(getattr(state, "auth_required", self.auth_required))
        secure_cookie = bool(
            getattr(state, "force_secure_cookie", settings.auth_cookie_secure)
        )
        database_backend = db.database_backend()
        payload: dict[str, Any] = {
            "account": {
                "display_name": user.name or "",
                "email": user.email or "local owner (no email)",
                "timezone": user.timezone,
                "custom_personality_set": bool(user.personality.strip()),
                "personality": (
                    _one_line(user.personality, 1200)
                    if user.personality.strip()
                    else "(default)"
                ),
                "is_admin": bool(user.is_admin),
            },
            "runtime": {
                "api_title": settings.api_title,
                "auth_required": auth_required,
                "secure_cookie": secure_cookie,
                "allowed_origins": origins,
                "database_backend": database_backend,
                "setup_code": MASK if settings.setup_token.strip() else "not set",
                "phone_push_configured": bool(
                    settings.vapid_public_key.strip()
                    and settings.vapid_private_key.strip()
                    and settings.vapid_subject.strip()
                ),
                "omni_route_url": omni_public_url(),
                "omni_route_sso_secret": (
                    MASK if omni_sso_secret().strip() else "not set"
                ),
            },
            "model_gateway": {
                "base_url": gateway.base_url,
                "model": gateway.model,
                "timeout_seconds": float(gateway.timeout_seconds),
                "api_key": MASK if gateway.api_key.strip() else "not set",
            },
            "web_tools": {
                "tavily_api_key": MASK if web.tavily_api_key.strip() else "not set",
                "jina_api_key": MASK if web.jina_api_key.strip() else "not set",
                "search_fallback": "DuckDuckGo HTML",
            },
            "key_pool": self._key_pool_summary(),
            "sending_account": self._email_settings_summary(),
        }
        safe = self._sanitize(payload)
        lines = ["Site settings for this owner account — every secret is masked."]
        for section, values in safe.items():
            lines.append(f"\n{section.replace('_', ' ').title()}")
            if isinstance(values, Mapping):
                for key, value in values.items():
                    if isinstance(value, list):
                        shown = ", ".join(str(item) for item in value) or "none"
                    elif isinstance(value, bool):
                        shown = "yes" if value else "no"
                    elif value is None:
                        shown = "none"
                    else:
                        shown = str(value)
                    lines.append(f"- {key.replace('_', ' ')}: {shown}")
            else:
                lines.append(str(values))
        content = self.scrub_secrets("\n".join(lines))
        return self._outcome(
            content,
            detail="masked settings shown",
            result_count=len(safe),
            query="settings",
        )

    # ------------------------------------------------------------- read: logs

    def _format_error_rows(self, limit: int) -> list[str]:
        rows: list[dict[str, Any]] = []
        with closing(connect(self.database_path)) as connection:
            for row in connection.execute(
                "SELECT id, created_at, tool, status, detail, query FROM tool_runs"
                " WHERE user_id = ? AND status IN ('error', 'blocked', 'limit')"
                " ORDER BY id DESC LIMIT ?",
                (self.user_id, limit),
            ).fetchall():
                detail = row["detail"] or "Tool call did not complete."
                rows.append(
                    {
                        "when": str(row["created_at"] or ""),
                        "source": f"tool {row['tool']} ({row['status']})",
                        "title": _one_line(row["query"], 100) or "tool call",
                        "detail": _one_line(detail, 240),
                    }
                )
            for row in connection.execute(
                "SELECT id, title, error, updated_at FROM built_sites"
                " WHERE user_id = ? AND status = 'failed'"
                " ORDER BY updated_at DESC LIMIT ?",
                (self.user_id, limit),
            ).fetchall():
                rows.append(
                    {
                        "when": str(row["updated_at"] or ""),
                        "source": "built site",
                        "title": _one_line(row["title"], 100) or "site build",
                        "detail": _one_line(row["error"], 240) or "Build failed.",
                    }
                )
            for row in connection.execute(
                "SELECT id, subject, error, updated_at FROM emails"
                " WHERE user_id = ? AND status = 'failed'"
                " ORDER BY updated_at DESC LIMIT ?",
                (self.user_id, limit),
            ).fetchall():
                rows.append(
                    {
                        "when": str(row["updated_at"] or ""),
                        "source": "email send",
                        "title": _one_line(row["subject"], 100) or "email draft",
                        "detail": _one_line(row["error"], 240) or "Send failed.",
                    }
                )
        try:
            request_logs = RequestLogStore(self.database_path).list(
                self.user_id, status="error", limit=limit
            )
            for item in request_logs.get("items", []):
                provider = item.get("provider_name") or item.get("provider") or "gateway"
                title = " ".join(
                    part
                    for part in (
                        str(provider),
                        str(item.get("model") or ""),
                    )
                    if part
                )
                rows.append(
                    {
                        "when": str(item.get("created_at") or ""),
                        "source": "router request",
                        "title": _one_line(title, 100) or "model request",
                        "detail": _one_line(item.get("error"), 240) or "Request failed.",
                    }
                )
        except Exception:  # noqa: BLE001 - a missing log table is not fatal
            logger.warning("Router error logs were unavailable.")
        for job in self.store.list_jobs(self.user_id, limit=limit, failed_only=True):
            rows.append(
                {
                    "when": str(job.get("updated_at") or job.get("created_at") or ""),
                    "source": "owner job",
                    "title": _one_line(
                        f"{job.get('kind')} {job.get('id')} — {job.get('title')}", 120
                    ),
                    "detail": _one_line(
                        job.get("last_error"), 240
                    ) or "Job failed.",
                }
            )
        rows.sort(key=lambda item: item["when"], reverse=True)
        return [
            f"[{row['when'] or 'time unknown'}] {row['source']} — {row['title']}: {row['detail']}"
            for row in rows[:limit]
        ]

    def _tool_inspect_logs(self, args: dict[str, Any]) -> OwnerToolOutcome:
        kind = (_text(args, "kind") or "all").lower()
        if kind not in {"all", "turns", "errors", "jobs", "audit"}:
            raise ValueError("Choose a log kind: all, turns, errors, jobs or audit.")
        raw_limit = args.get("limit", DEFAULT_LOG_LIMIT)
        try:
            limit = int(raw_limit)
        except (TypeError, ValueError) as exc:
            raise ValueError("limit must be a whole number between 1 and 50.") from exc
        limit = max(1, min(limit, 50))
        sections: list[str] = []
        total = 0
        if kind in {"all", "turns"}:
            runs = ToolRunStore(self.database_path).recent(self.user_id, limit=limit)
            with closing(connect(self.database_path)) as connection:
                chat_turns = connection.execute(
                    "SELECT m.role, m.content, m.source, m.created_at, c.title"
                    " FROM messages m JOIN conversations c"
                    " ON c.id = m.conversation_id"
                    " WHERE c.user_id = ? ORDER BY m.id DESC LIMIT ?",
                    (self.user_id, limit),
                ).fetchall()
            total += len(runs) + len(chat_turns)
            lines = [
                f"Recent tool and turn logs ({len(runs)} tool calls, "
                f"{len(chat_turns)} chat turns; this account only):"
            ]
            if not runs and not chat_turns:
                lines.append("- No tool or turn logs yet.")
            for run in runs:
                lines.append(
                    f"- [{run['created_at']}] {run['tool']} ({run['status']}, "
                    f"{run['duration_ms']} ms, {run['result_count']} results) "
                    f"query “{_one_line(run['query'], 100)}” — "
                    f"{_one_line(run['detail'] or 'ok', 180)}"
                )
            for turn in chat_turns:
                lines.append(
                    f"- [{turn['created_at']}] chat {turn['role']} "
                    f"({turn['source'] or 'chat'}) in “{_one_line(turn['title'], 80)}”: "
                    f"{_one_line(turn['content'], 180)}"
                )
            sections.append("\n".join(lines))
        if kind in {"all", "errors"}:
            lines = self._format_error_rows(limit)
            total += len(lines)
            sections.append(
                "Recent errors for this account:\n"
                + ("\n".join(f"- {line}" for line in lines) if lines else "- No recent errors.")
            )
        if kind in {"all", "jobs"}:
            jobs = self.store.list_jobs(self.user_id, limit=limit)
            total += len(jobs)
            lines = [f"Owner jobs ({len(jobs)}; this account only):"]
            if not jobs:
                lines.append("- No owner jobs yet.")
            for job in jobs:
                result_text = (
                    _one_line(json.dumps(job.get("result"), ensure_ascii=False), 200)
                    if job.get("result") is not None
                    else "none"
                )
                error_text = _one_line(job.get("last_error"), 200) or "none"
                lines.append(
                    f"- {job['id']} [{job['status']}] {job['kind']} “{job['title']}” "
                    f"(attempts {job['attempts']}); last error: {error_text}; "
                    f"result: {result_text}; created {job['created_at']}"
                )
            sections.append("\n".join(lines))
        if kind in {"all", "audit"}:
            audit_rows = self.store.list_audit(self.user_id, limit=limit)
            total += len(audit_rows)
            lines = [f"Owner audit log ({len(audit_rows)}; who, what, when, before/after):"]
            if not audit_rows:
                lines.append("- No owner actions recorded yet.")
            for row in audit_rows:
                before = _one_line(json.dumps(row.get("before"), ensure_ascii=False), 180)
                after = _one_line(json.dumps(row.get("after"), ensure_ascii=False), 180)
                lines.append(
                    f"- [{row['created_at']}] {row['action']} ({row['status']}) "
                    f"who={self.user_id} target=“{_one_line(row['target'], 80)}” "
                    f"— {_one_line(row['summary'], 180)}; before={before}; after={after}"
                )
            sections.append("\n".join(lines))
        return self._outcome(
            "\n\n".join(sections),
            detail=f"{total} log row(s) shown",
            result_count=total,
            query=f"{kind} logs",
        )

    # ----------------------------------------------------------- read: health

    def _tool_inspect_health(self, args: dict[str, Any]) -> OwnerToolOutcome:
        del args
        lines: list[str] = []
        backend = db.database_backend()
        backend_ok = False
        detail = ""
        try:
            status = db.database_health()
            backend = status.backend
            backend_ok = bool(status.connected)
            detail = status.detail or ""
            if backend_ok:
                with closing(connect(self.database_path)) as connection:
                    connection.execute("SELECT 1").fetchone()
        except Exception:  # noqa: BLE001
            backend_ok = False
            detail = "The database health check failed."
        lines.append(
            "nexus-backend: "
            + ("ok" if backend_ok else "degraded")
            + f" — database backend {backend} is "
            + ("connected" if backend_ok else "not connected")
            + (f" ({_one_line(self.scrub_secrets(detail), 180)})" if detail and not backend_ok else "")
        )
        pool = self._key_pool_summary()
        if "total_keys" in pool:
            last_provider = pool.get("last_provider") or "none"
            lines.append(
                "model keys: "
                f"{pool.get('active_keys', 0)} active of {pool.get('total_keys', 0)}; "
                f"mode {pool.get('mode', 'unknown')}; last provider {last_provider}"
            )
        else:
            lines.append(
                "model keys: saved pool "
                + ("present" if pool.get("saved_pool") else "not found")
            )
        try:
            gateway = load_gateway_settings()
            gateway_ready = bool(gateway.base_url.strip() and gateway.model.strip())
            lines.append(
                "model gateway: "
                + ("configured" if gateway_ready else "not configured")
                + f" at {gateway.base_url} (model {gateway.model}; key "
                + ("set and masked" if gateway.api_key.strip() else "not set")
                + ")"
            )
        except Exception:  # noqa: BLE001
            lines.append("model gateway: configuration could not be read")
        url = omni_public_url()
        route_state = "unreachable"
        route_detail = ""
        try:
            response = self._http_get(f"{url}/api/health", timeout=4.0)
            status_code = int(getattr(response, "status_code", 0))
            payload: Any = None
            json_method = getattr(response, "json", None)
            if callable(json_method):
                try:
                    payload = json_method()
                except Exception:  # noqa: BLE001
                    payload = None
            if status_code == 200 and isinstance(payload, Mapping) and payload.get("status") == "ok":
                route_state = "ok"
                route_detail = "health endpoint /api/health answered ok"
            else:
                route_state = "unhealthy"
                payload_status = (
                    payload.get("status") if isinstance(payload, Mapping) else None
                )
                route_detail = f"health endpoint returned HTTP {status_code}"
                if payload_status:
                    route_detail += f" with status {payload_status}"
        except Exception:  # noqa: BLE001
            route_state = "unreachable"
            route_detail = "health endpoint could not be reached (waking up or offline)"
        checked = self._now().astimezone(timezone.utc).isoformat(timespec="seconds")
        lines.append(
            f"nexus-route: {route_state} at {url} — {route_detail}; checked {checked}"
        )
        return self._outcome(
            "\n".join(lines),
            detail="health checked",
            result_count=2,
            query="health",
        )

    # ---------------------------------------------------- read: own knowledge

    def _search_terms(self, query: str) -> list[str]:
        words = memory_tokens(query)
        useful = sorted(word for word in words if word not in _STOPWORDS)
        if useful:
            return useful[:12]
        if words:
            return sorted(words)[:12]
        return [query.casefold()] if query else []

    @staticmethod
    def _snippet(text: str, terms: list[str], width: int = 260) -> str:
        cleaned = " ".join(str(text or "").split())
        if not cleaned:
            return ""
        folded = cleaned.casefold()
        position = -1
        for term in terms:
            found = folded.find(term)
            if found >= 0 and (position < 0 or found < position):
                position = found
        if position < 0:
            position = 0
        start = max(0, position - 80)
        end = min(len(cleaned), start + width)
        piece = cleaned[start:end]
        if start > 0:
            piece = "…" + piece
        if end < len(cleaned):
            piece = piece + "…"
        return piece

    def _tool_search_my_knowledge(self, args: dict[str, Any]) -> OwnerToolOutcome:
        query = _one_line(_text(args, "query"), 300)
        if not query:
            raise ValueError("Give a topic or search words.")
        terms = self._search_terms(query)
        sections: list[str] = []
        total = 0

        memories = MemoryStore(self.database_path).search(
            query, limit=5, user_id=self.user_id
        )
        total += len(memories)
        if memories:
            sections.append(
                "Memories:\n"
                + "\n".join(f"- {_one_line(row['fact'], 400)}" for row in memories)
            )

        notes = PersonalStore(self.database_path).list_notes(self.user_id)
        matched_notes: list[tuple[int, dict[str, Any]]] = []
        for note in notes:
            haystack = f"{note.get('title', '')} {note.get('body', '')}".casefold()
            score = sum(1 for term in terms if term in haystack)
            if score:
                matched_notes.append((score, note))
        matched_notes.sort(key=lambda item: item[0], reverse=True)
        matched_notes = matched_notes[:5]
        total += len(matched_notes)
        if matched_notes:
            sections.append(
                "Personal notes:\n"
                + "\n".join(
                    f"- {_one_line(note.get('title'), 120)}: "
                    f"{self._snippet(note.get('body', ''), terms)}"
                    for _, note in matched_notes
                )
            )

        with closing(connect(self.database_path)) as connection:
            research_rows = connection.execute(
                "SELECT id, question, answer, created_at FROM research_notes"
                " WHERE user_id = ? ORDER BY updated_at DESC, id DESC LIMIT 100",
                (self.user_id,),
            ).fetchall()
        matched_research: list[tuple[int, Any]] = []
        for row in research_rows:
            haystack = f"{row['question']} {row['answer']}".casefold()
            score = sum(1 for term in terms if term in haystack)
            if score:
                matched_research.append((score, row))
        matched_research.sort(key=lambda item: item[0], reverse=True)
        matched_research = matched_research[:4]
        total += len(matched_research)
        if matched_research:
            sections.append(
                "Research notes:\n"
                + "\n".join(
                    f"- {_one_line(row['question'], 140)}: "
                    f"{self._snippet(row['answer'], terms)}"
                    for _, row in matched_research
                )
            )

        try:
            # Seed the bundled vision/status documents for this account, then
            # read only this account's rows (including custom documents).
            knowledge_store_for(self.database_path).list_documents(self.user_id)
            with closing(connect(self.database_path)) as connection:
                knowledge_rows = connection.execute(
                    "SELECT slug, title, content FROM knowledge_entries"
                    " WHERE user_id = ? ORDER BY updated_at DESC, slug ASC LIMIT 100",
                    (self.user_id,),
                ).fetchall()
            doc_matches: list[tuple[int, str, str, str]] = []
            for full in knowledge_rows:
                slug = str(full["slug"] or "")
                title = str(full["title"] or slug)
                content = str(full["content"] or "")
                haystack = f"{title} {content}".casefold()
                score = sum(1 for term in terms if term in haystack)
                if score:
                    doc_matches.append((score, slug, title, content))
            doc_matches.sort(key=lambda item: item[0], reverse=True)
            doc_matches = doc_matches[:4]
            total += len(doc_matches)
            if doc_matches:
                sections.append(
                    "Master documents:\n"
                    + "\n".join(
                        f"- {title} ({slug}): {self._snippet(content, terms)}"
                        for _, slug, title, content in doc_matches
                    )
                )
        except Exception:  # noqa: BLE001 - knowledge failure must not block other matches
            logger.warning("Knowledge documents could not be searched.")

        if not sections:
            return self._outcome(
                f"Nothing in this account's saved knowledge matched “{query}”. "
                "Try fewer or different words.",
                detail="no knowledge matches",
                result_count=0,
                query=query,
            )
        return self._outcome(
            f"Saved knowledge for this account matching “{query}”:\n\n"
            + "\n\n".join(sections),
            detail=f"{total} knowledge match(es)",
            result_count=total,
            query=query,
        )

    # -------------------------------------------------- read: fix proposals

    def _tool_list_fix_proposals(self, args: dict[str, Any]) -> OwnerToolOutcome:
        status = (_text(args, "status") or "all").lower()
        if status not in (*PROPOSAL_STATUSES, "all"):
            raise ValueError("Choose status: all, pending, approved or rejected.")
        proposals = self.store.list_proposals(
            self.user_id, status=status, limit=20
        )
        lines = [f"Fix proposals for this owner ({len(proposals)} shown; status {status}):"]
        if not proposals:
            lines.append("- No fix proposals yet.")
        for item in proposals:
            lines.append(
                f"- [{item['status']}] {item['id']} — {item['title']} "
                f"(risk {item['risk']}, created {item['created_at']})\n"
                f"  Reason: {_one_line(item['reason'], 400)}\n"
                f"  Exact change: {_one_line(item['exact_change'], 500)}"
            )
            if item["status"] != "pending":
                lines.append(
                    f"  Decision: {item['status']} at {item['decided_at']}; "
                    f"note: {_one_line(item['decision_note'], 200) or 'none'}. "
                    "Approval does not run the change; it is an instruction for a "
                    "developer or Code chat."
                )
        return self._outcome(
            "\n".join(lines),
            detail=f"{len(proposals)} proposal(s)",
            result_count=len(proposals),
            query=f"proposals {status}",
        )

    # --------------------------------------------------------- action: notes

    def _tool_write_internal_note(self, args: dict[str, Any]) -> OwnerToolOutcome:
        title = _text(args, "title")
        body = _text(args, "body")
        note = PersonalStore(self.database_path).create_note(
            title=title, body=body, user_id=self.user_id
        )
        after = {
            "note_id": note["id"],
            "title": note["title"],
            "body": note["body"],
            "created_at": note["created_at"],
        }
        audit_id = self._write_audit(
            "write_internal_note",
            target=note["id"],
            summary=f"Wrote internal note: {note['title']}",
            before=None,
            after=after,
        )
        return self._outcome(
            f"Internal note saved in Personal notes: “{note['title']}” (id {note['id']}). "
            f"Audit row {audit_id} recorded.",
            detail="internal note created",
            result_count=1,
            query=note["title"],
        )

    def _tool_record_fix_suggestion(self, args: dict[str, Any]) -> OwnerToolOutcome:
        title = _text(args, "title")
        suggestion = _text(args, "suggestion")
        reason = _text(args, "reason")
        if not title:
            raise ValueError("Give the fix suggestion a title.")
        if len(title) > 180:
            raise ValueError("Keep the fix suggestion title under 180 characters.")
        if not suggestion:
            raise ValueError("Give the fix suggestion some text.")
        body = suggestion + (f"\n\nReason: {reason}" if reason else "")
        note_title = f"Fix suggestion: {title}"[:200]
        note = PersonalStore(self.database_path).create_note(
            title=note_title, body=body, user_id=self.user_id
        )
        after = {
            "note_id": note["id"],
            "title": title,
            "suggestion": suggestion,
            "reason": reason,
        }
        audit_id = self._write_audit(
            "record_fix_suggestion",
            target=note["id"],
            summary=f"Recorded fix suggestion: {title}",
            before=None,
            after=after,
        )
        return self._outcome(
            f"Fix suggestion recorded in Personal notes as “{note['title']}” "
            f"(id {note['id']}). Audit row {audit_id} recorded. No code or settings changed.",
            detail="fix suggestion recorded",
            result_count=1,
            query=title,
        )

    # ----------------------------------------------------- action: reminders

    def _tool_schedule_reminder(self, args: dict[str, Any]) -> OwnerToolOutcome:
        text = _text(args, "text")
        if not text:
            raise ValueError("Give the reminder some text.")
        if len(text) > 500:
            raise ValueError("Keep the reminder under 500 characters.")
        minutes = _int_arg(args, "due_in_minutes")
        if minutes < 1 or minutes > MAX_REMINDER_MINUTES:
            raise ValueError(
                f"Choose due_in_minutes between 1 and {MAX_REMINDER_MINUTES}."
            )
        if not self.conversation_id:
            raise ValueError("A reminder needs an open chat conversation.")
        owner = UserStore(self.database_path).get_user(self.user_id)
        zone = self.timezone_name or (owner.timezone if owner else "UTC") or "UTC"
        now = self._now()
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        due = now.astimezone(timezone.utc) + timedelta(minutes=minutes)
        reminder = ReminderStore(self.database_path).add(
            self.conversation_id,
            text,
            due,
            zone,
            user_id=self.user_id,
        )
        after = {
            "reminder_id": int(reminder["id"]),
            "text": reminder["text"],
            "due_at": reminder["due_at"],
            "timezone": reminder["timezone"],
            "conversation_id": self.conversation_id,
        }
        audit_id = self._write_audit(
            "schedule_reminder",
            target=f"reminder:{reminder['id']}",
            summary=f"Scheduled reminder: {text}",
            before=None,
            after=after,
        )
        return self._outcome(
            f"Reminder saved for {reminder['due_at']} (in {minutes} minutes, "
            f"timezone {zone}): “{reminder['text']}”. Audit row {audit_id} recorded.",
            detail="reminder scheduled",
            result_count=1,
            query=text,
        )

    # -------------------------------------------------- action: account cfg

    def _tool_update_account_config(self, args: dict[str, Any]) -> OwnerToolOutcome:
        raw_key = _text(args, "key").lower()
        key = {"name": "display_name"}.get(raw_key, raw_key)
        if key not in ALLOWED_CONFIG_KEYS:
            raise ValueError(
                "Only display_name, timezone and personality can be changed with this "
                "tool. Use propose_fix for risky or other settings."
            )
        raw_value = args.get("value")
        if not isinstance(raw_value, str):
            raise ValueError("value must be a string.")
        value = raw_value.strip()
        users = UserStore(self.database_path)
        before_snapshot = self._account_snapshot()
        before_value = before_snapshot.get(key, "")
        try:
            if key == "display_name":
                updated = users.set_name(self.user_id, value)
            elif key == "timezone":
                updated = users.set_timezone(self.user_id, value)
            else:
                updated = users.set_personality(self.user_id, raw_value)
        except Exception as exc:  # noqa: BLE001
            message = self.scrub_secrets(str(exc)) or "The setting was not changed."
            audit_id = self._write_audit(
                "update_account_config",
                target=key,
                summary=f"Rejected {key} change: {message}",
                before={key: before_value},
                after={"error": message},
                status="error",
            )
            return self._outcome(
                f"Account config was not changed: {message} Audit row {audit_id} recorded.",
                ok=False,
                detail="config not changed",
                status="error",
                query=key,
            )
        after_value = {
            "display_name": updated.name or "",
            "timezone": updated.timezone,
            "personality": updated.personality,
        }[key]
        audit_id = self._write_audit(
            "update_account_config",
            target=key,
            summary=f"Changed {key}",
            before={key: before_value},
            after={key: after_value},
        )
        column = "name" if key == "display_name" else key
        try:
            write_undo(
                self.user_id,
                self.database_path,
                entity_type="user_setting",
                entity_id=column,
                action=f"Changed the {key.replace('_', ' ')} setting",
                old_state={"value": before_value},
                new_state={"value": after_value},
                where="Account settings",
            )
        except Exception:  # noqa: BLE001 - the setting was saved; keep the reply
            logging.getLogger(__name__).warning(
                "Could not write the undo row for %s", column, exc_info=True
            )
        return self._outcome(
            f"Updated {key}. Before: {_one_line(before_value, 500) or '(empty)'}; "
            f"after: {_one_line(after_value, 500) or '(empty)'}. "
            f"Audit row {audit_id} recorded.",
            detail=f"{key} updated",
            result_count=1,
            query=key,
        )

    # ------------------------------------------------------- action: jobs

    def _tool_queue_job(self, args: dict[str, Any]) -> OwnerToolOutcome:
        kind = _text(args, "kind").lower()
        title = _text(args, "title")
        job = self.store.create_job(self.user_id, kind=kind, title=title)
        after = {
            "id": job["id"],
            "kind": job["kind"],
            "title": job["title"],
            "status": job["status"],
            "created_at": job["created_at"],
        }
        audit_id = self._write_audit(
            "queue_job",
            target=job["id"],
            summary=f"Queued job: {job['title']}",
            before=None,
            after=after,
        )
        return self._outcome(
            f"Queued safe job {job['id']} ({job['kind']}): “{job['title']}”. "
            f"Status: queued. Audit row {audit_id} recorded.",
            detail="job queued",
            result_count=1,
            query=f"{job['kind']} {job['title']}",
        )

    def _tool_retry_failed_job(self, args: dict[str, Any]) -> OwnerToolOutcome:
        job_id = _text(args, "job_id")
        if not job_id:
            raise ValueError("Give the failed job_id to retry.")
        before = self.store.get_job(job_id, self.user_id)
        if before is None:
            message = "No failed job with that id belongs to this account."
            audit_id = self._write_audit(
                "retry_failed_job",
                target=job_id,
                summary=message,
                before=None,
                after={"error": message},
                status="error",
            )
            return self._outcome(
                f"{message} Audit row {audit_id} recorded.",
                ok=False,
                detail="job not found",
                status="error",
                query=job_id,
            )
        if before["status"] != "failed":
            message = (
                f"Job {job_id} is {before['status']}, not failed. "
                "Only failed jobs can be retried."
            )
            audit_id = self._write_audit(
                "retry_failed_job",
                target=job_id,
                summary=message,
                before={"status": before["status"], "attempts": before["attempts"]},
                after={"status": before["status"], "attempts": before["attempts"]},
                status="error",
            )
            return self._outcome(
                f"{message} Audit row {audit_id} recorded.",
                ok=False,
                detail="job is not failed",
                status="error",
                query=job_id,
            )
        before_snapshot = {
            "status": "failed",
            "attempts": before["attempts"],
            "last_error": before["last_error"],
        }
        after = self.store.retry_job(job_id, self.user_id)
        after_snapshot = {
            "status": after["status"],
            "attempts": after["attempts"],
        }
        audit_id = self._write_audit(
            "retry_failed_job",
            target=job_id,
            summary=f"Queued failed job {job_id} for retry",
            before=before_snapshot,
            after=after_snapshot,
        )
        return self._outcome(
            f"Failed job {job_id} ({after['kind']}) is queued for retry. "
            f"Previous error: {_one_line(before['last_error'], 250) or 'none'}. "
            f"Audit row {audit_id} recorded.",
            detail="failed job retried",
            result_count=1,
            query=job_id,
        )

    # ---------------------------------------------------- action: proposals

    def _tool_propose_fix(self, args: dict[str, Any]) -> OwnerToolOutcome:
        title = _text(args, "title")
        reason = _text(args, "reason")
        exact_change = _text(args, "exact_change")
        risk = _text(args, "risk").lower()
        proposal = self.store.create_proposal(
            self.user_id,
            title=title,
            reason=reason,
            exact_change=exact_change,
            risk=risk,
        )
        after = {
            "id": proposal["id"],
            "title": proposal["title"],
            "reason": proposal["reason"],
            "exact_change": proposal["exact_change"],
            "risk": proposal["risk"],
            "status": proposal["status"],
            "created_at": proposal["created_at"],
        }
        audit_id = self._write_audit(
            "propose_fix",
            target=proposal["id"],
            summary=f"Proposed fix: {title} (risk {risk})",
            before=None,
            after=after,
        )
        return self._outcome(
            f"Fix proposal {proposal['id']} created with status pending and risk {risk}. "
            "It was NOT executed. "
            f"Title: {title}. {reason}. Exact change: {exact_change}. "
            "The owner can approve or reject it in Settings, Fix proposals. "
            f"Audit row {audit_id} recorded.",
            detail="fix proposal created",
            result_count=1,
            query=_one_line(title, 120),
        )
