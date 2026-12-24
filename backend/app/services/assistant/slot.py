"""The swappable model slot for the Nexus assistant.

Every assistant model call goes through one small interface: ``chat``, ``embed``
and ``name``. Today NexusRoute answers through the existing gateway and key
pool. A trained local model can be dropped into the same slot later by pointing
the Local slot at its path. Nothing in the assistant calls a provider directly.
"""

from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from app.db import connect, initialize

SLOT_NEXUSROUTE = "nexusroute"
SLOT_LOCAL = "local"
SLOT_VALUES = (SLOT_NEXUSROUTE, SLOT_LOCAL)

SETTING_SLOT = "assistant_model_slot"
SETTING_LOCAL_PATH = "assistant_local_model_path"
SETTING_MEMBER_KEYS = "assistant_allow_member_keys"

NO_LOCAL_MODEL = "No local model installed. Add a local model path in settings, or switch to NexusRoute."


class SlotError(RuntimeError):
    """The active model slot could not answer."""


@dataclass
class SlotReply:
    """One slot reply: plain text, optional tool calls, and small metadata."""

    text: str
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    source: str = "model"
    routing: dict[str, Any] | None = None
    usage: list[dict[str, Any]] = field(default_factory=list)
    finish_reason: str | None = None


class ModelSlot(ABC):
    """One small socket a model plugs into."""

    @property
    @abstractmethod
    def name(self) -> str:
        """The plain name shown to people, such as NexusRoute."""

    @abstractmethod
    def chat(
        self,
        messages: Sequence[Mapping[str, Any]],
        tools: Sequence[Mapping[str, Any]] | None = None,
    ) -> SlotReply:
        """Answer the talk, or return tool calls, or both."""

    @abstractmethod
    def embed(self, text: str) -> list[float] | None:
        """Return a vector when the slot can, otherwise None."""

    def run_task(self, task: str, prompt: str) -> SlotReply:
        """Answer one small local task prompt. Slots that do not do tasks refuse."""
        raise SlotError(f"This model slot does not handle the small task: {task}")


def _normalize_tool_calls(raw: Any) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        return []
    calls: list[dict[str, Any]] = []
    for item in raw[:8]:
        if not isinstance(item, dict):
            continue
        function = item.get("function") if isinstance(item.get("function"), dict) else {}
        name = str(function.get("name") or item.get("name") or "").strip()
        if not name:
            continue
        arguments = function.get("arguments", item.get("arguments", {}))
        if isinstance(arguments, str):
            try:
                arguments = json.loads(arguments) if arguments.strip() else {}
            except ValueError:
                arguments = {}
        if not isinstance(arguments, dict):
            arguments = {}
        calls.append({"name": name, "arguments": arguments})
    return calls


def _parse_reply(
    text: str,
    *,
    source: str = "model",
    routing: dict[str, Any] | None = None,
    usage: list[dict[str, Any]] | None = None,
) -> SlotReply:
    """Read a JSON tool decision from a reply when the model sends one."""
    raw = str(text or "").strip()
    if not raw:
        return SlotReply(text="", source=source, routing=routing, usage=usage or [])
    candidate = raw
    fenced = re.search(r"```(?:json)?\s*(.*?)\s*```", raw, re.DOTALL | re.IGNORECASE)
    if fenced:
        candidate = fenced.group(1).strip()
    elif not candidate.startswith("{"):
        start = candidate.find("{")
        end = candidate.rfind("}")
        if start >= 0 and end > start:
            candidate = candidate[start : end + 1]
    parsed: Any = None
    if candidate.startswith("{"):
        try:
            parsed = json.loads(candidate)
        except ValueError:
            parsed = None
    if isinstance(parsed, dict):
        calls = _normalize_tool_calls(parsed.get("tool_calls"))
        reply_text = parsed.get("reply")
        if reply_text is None:
            reply_text = parsed.get("text", "")
        if calls:
            return SlotReply(
                text=str(reply_text or "").strip(),
                tool_calls=calls,
                source=source,
                routing=routing,
                usage=usage or [],
            )
        if isinstance(reply_text, str) and reply_text.strip():
            return SlotReply(
                text=reply_text.strip(),
                source=source,
                routing=routing,
                usage=usage or [],
            )
    return SlotReply(text=raw, source=source, routing=routing, usage=usage or [])


def _tool_prompt(tools: Sequence[Mapping[str, Any]] | None) -> str:
    rows = list(tools or [])
    if not rows:
        return "No tools are available for this turn. Answer in plain words."
    lines = []
    for tool in rows:
        if not isinstance(tool, Mapping):
            continue
        name = str(tool.get("name") or "").strip()
        if not name:
            continue
        description = str(tool.get("description") or "").strip()
        parameters = json.dumps(tool.get("parameters") or {}, ensure_ascii=False)
        lines.append(f"- {name}: {description} Arguments: {parameters}")
    if not lines:
        return "No tools are available for this turn. Answer in plain words."
    return (
        "Tools you may call for this person:\n"
        + "\n".join(lines)
        + "\n\nDecide one of two things. To answer only, reply in plain words. "
        "To answer and start work, reply with ONLY this JSON shape:\n"
        '{"reply":"one short line for the person","tool_calls":[{"name":"tool_name","arguments":{}}]}\n'
        "Use only tools that exist. Never say work started unless a tool call did it. "
        "No emoji."
    )


class NexusRouteSlot(ModelSlot):
    """Use the existing NexusRoute gateway and key pool."""

    key = SLOT_NEXUSROUTE

    def __init__(
        self,
        gateway: Any = None,
        *,
        gateway_factory: Callable[[], Any] | None = None,
        max_tokens: int = 700,
    ) -> None:
        self.gateway = gateway
        self.gateway_factory = gateway_factory
        self.max_tokens = max_tokens

    @property
    def name(self) -> str:
        return "NexusRoute"

    def _resolve_gateway(self) -> Any:
        if self.gateway is None and self.gateway_factory is not None:
            self.gateway = self.gateway_factory()
        if self.gateway is None:
            raise SlotError(
                "No model route is available. Add a provider in NexusRoute, then try again."
            )
        return self.gateway

    def chat(
        self,
        messages: Sequence[Mapping[str, Any]],
        tools: Sequence[Mapping[str, Any]] | None = None,
    ) -> SlotReply:
        gateway = self._resolve_gateway()
        system_parts: list[str] = []
        history: list[dict[str, str]] = []
        for item in messages or []:
            if not isinstance(item, Mapping):
                continue
            role = str(item.get("role") or "").strip().lower()
            content = str(item.get("content") or "").strip()
            if not content:
                continue
            if role == "system":
                system_parts.append(content)
            elif role in {"user", "assistant"}:
                history.append({"role": role, "content": content})
        if not history:
            history = [{"role": "user", "content": "Say hello."}]
        system_parts.append(_tool_prompt(tools))
        context = "\n\n".join(part for part in system_parts if part)
        try:
            reply = gateway.reply(
                history,
                context=context,
                max_tokens=self.max_tokens,
            )
        except Exception as exc:  # noqa: BLE001 - keep a plain slot error
            raise SlotError(str(exc) or "The model route could not answer.") from exc
        text = str(getattr(reply, "text", "") or "")
        return _parse_reply(
            text,
            source=str(getattr(reply, "source", "") or "model"),
            routing=dict(getattr(reply, "routing", None) or {}) or None,
            usage=list(getattr(reply, "usage", None) or []),
        )

    def embed(self, text: str) -> list[float] | None:
        return None

    def run_task(self, task: str, prompt: str) -> SlotReply:
        """Run one small task prompt through the borrowed NexusRoute path."""
        from app.services.local_ai.tasks import TASK_INSTRUCTIONS, TASKS

        key = str(task or "").strip().lower()
        if key not in TASKS:
            raise SlotError(f"Unknown local task: {task}")
        gateway = self._resolve_gateway()
        instruction = TASK_INSTRUCTIONS[key]
        try:
            reply = gateway.reply(
                [{"role": "user", "content": str(prompt or "")}],
                context=instruction,
                max_tokens=24,
            )
        except Exception as exc:  # noqa: BLE001 - keep a plain slot error
            raise SlotError(str(exc) or "The borrowed model route could not answer.") from exc
        return SlotReply(
            text=str(getattr(reply, "text", "") or ""),
            source=str(getattr(reply, "source", "") or "model"),
            routing=dict(getattr(reply, "routing", None) or {}) or None,
            usage=list(getattr(reply, "usage", None) or []),
        )


class LocalSlot(ModelSlot):
    """Local model slot for the four small tasks only.

    It loads a promoted GGUF file through ``llama-cpp-python`` when the runtime
    is installed and a model path is set. It never answers open chat. A runtime
    error falls back to NexusRoute when a fallback slot is supplied, and writes
    one plain run-log row.
    """

    key = SLOT_LOCAL

    def __init__(
        self,
        model_path: str | Path | None = None,
        *,
        runner: Callable[..., Any] | None = None,
        task_runner: Callable[..., Any] | None = None,
        fallback: "ModelSlot | None" = None,
        database_path: str | Path | None = None,
        user_id: str = "local-owner",
        n_ctx: int = 2048,
    ) -> None:
        self.model_path = str(model_path or "").strip()
        self.runner = runner
        self.task_runner = task_runner
        self.fallback = fallback
        self.database_path = Path(database_path) if database_path else None
        self.user_id = user_id or "local-owner"
        self.n_ctx = max(256, int(n_ctx or 2048))
        self._llama: Any = None

    @property
    def name(self) -> str:
        return "local model"

    def _gguf_file(self) -> Path | None:
        if not self.model_path:
            return None
        path = Path(self.model_path).expanduser()
        try:
            if path.is_file():
                return path
            if path.is_dir():
                files = sorted(item for item in path.iterdir() if item.is_file())
                ggufs = [item for item in files if item.suffix.lower() == ".gguf"]
                if ggufs:
                    return ggufs[0]
                return files[0] if files else None
        except OSError:
            return None
        return None

    @property
    def runtime_available(self) -> bool:
        try:
            import llama_cpp  # noqa: F401
        except Exception:  # noqa: BLE001 - missing runtime is a plain state
            return False
        return True

    @property
    def installed(self) -> bool:
        if self._gguf_file() is None:
            return False
        if callable(self.task_runner) or callable(self.runner):
            return True
        return self.runtime_available

    def _load_llama(self) -> Any:
        if self._llama is not None:
            return self._llama
        target = self._gguf_file()
        if target is None:
            raise SlotError(NO_LOCAL_MODEL)
        try:
            import llama_cpp

            self._llama = llama_cpp.Llama(
                model_path=str(target),
                n_ctx=self.n_ctx,
                verbose=False,
            )
        except Exception as exc:  # noqa: BLE001 - runtime failure is plain
            raise SlotError(str(exc) or "The local model runtime could not load the model.") from exc
        return self._llama

    def chat(
        self,
        messages: Sequence[Mapping[str, Any]],
        tools: Sequence[Mapping[str, Any]] | None = None,
    ) -> SlotReply:
        if not self.installed:
            return SlotReply(text=NO_LOCAL_MODEL, source="local")
        # The local model is trained for small tasks only. It never answers
        # open chat; NexusRoute keeps that job.
        return SlotReply(
            text=(
                "The local model only handles the four small tasks. "
                "Switch to NexusRoute for open chat."
            ),
            source="local",
        )

    def _log_fallback(self, task: str, error: str, *, fallback_ok: bool) -> None:
        if self.database_path is None:
            return
        try:
            from app.services.run_log import RunLogStore, sanitize

            clean_error = sanitize(error, 240) or "The local model failed."
            clean_task = sanitize(task, 40)
            steps = [
                {
                    "index": 0,
                    "key": "local",
                    "title": f"Local model: {clean_task}",
                    "status": "failed",
                    "summary": "Local model failed; NexusRoute fallback was used.",
                    "error": clean_error,
                },
                {
                    "index": 1,
                    "key": "fallback",
                    "title": "NexusRoute fallback",
                    "status": "done" if fallback_ok else "failed",
                    "summary": "NexusRoute answered the task." if fallback_ok else "NexusRoute fallback also failed.",
                    "error": "" if fallback_ok else clean_error,
                },
            ]
            RunLogStore(self.database_path).record_run(
                self.user_id,
                "local_ai",
                outcome="succeeded" if fallback_ok else "failed",
                job_ref=clean_task,
                title=f"Local model fallback: {clean_task}",
                steps=steps,
                error=clean_error,
                summary=(
                    f"Local model failed for {clean_task}; NexusRoute answered."
                    if fallback_ok
                    else f"Local model and NexusRoute fallback both failed for {clean_task}."
                ),
                lesson="",
            )
        except Exception:  # noqa: BLE001 - logging must not block the fallback
            pass

    def _run_task_once(self, task: str, prompt: str) -> SlotReply:
        from app.services.local_ai.tasks import TASK_INSTRUCTIONS

        if callable(self.task_runner):
            answer = self.task_runner(task, prompt)
            if isinstance(answer, SlotReply):
                return answer
            return SlotReply(text=str(answer or ""), source="local")
        if callable(self.runner):
            messages = [
                {"role": "system", "content": TASK_INSTRUCTIONS[task]},
                {"role": "user", "content": str(prompt or "")},
            ]
            answer = self.runner(messages, None)
            if isinstance(answer, SlotReply):
                return answer
            return _parse_reply(str(answer or ""), source="local")
        model = self._load_llama()
        messages = [
            {"role": "system", "content": TASK_INSTRUCTIONS[task]},
            {"role": "user", "content": str(prompt or "")},
        ]
        if hasattr(model, "create_chat_completion"):
            response = model.create_chat_completion(
                messages=messages,
                max_tokens=8,
                temperature=0.0,
            )
            choices = response.get("choices") if isinstance(response, dict) else None
            first = choices[0] if isinstance(choices, list) and choices else {}
            message = first.get("message") if isinstance(first, dict) else None
            text = str((message or {}).get("content") or "") if isinstance(message, dict) else ""
        else:
            text = str(
                model(
                    f"{TASK_INSTRUCTIONS[task]}\n\n{prompt}",
                    max_tokens=8,
                    temperature=0.0,
                )
                or ""
            )
        return SlotReply(
            text=text,
            source="local",
            routing={"provider": "local", "model": self._gguf_file().name if self._gguf_file() else "local"},
        )

    def run_task(self, task: str, prompt: str) -> SlotReply:
        from app.services.local_ai.tasks import TASKS

        key = str(task or "").strip().lower()
        if key not in TASKS:
            raise SlotError(
                "The local model only handles route_pick, lesson_pick, judge_fail and paste_sort."
            )
        if not self.installed:
            return SlotReply(text=NO_LOCAL_MODEL, source="local")
        try:
            return self._run_task_once(key, prompt)
        except Exception as exc:  # noqa: BLE001 - fallback keeps work moving
            clean = str(exc) or "The local model could not answer."
            if self.fallback is None:
                if isinstance(exc, SlotError):
                    raise
                raise SlotError(clean) from exc
            try:
                reply = self.fallback.run_task(key, prompt)
            except Exception:
                self._log_fallback(key, clean, fallback_ok=False)
                raise
            self._log_fallback(key, clean, fallback_ok=True)
            return reply

    def embed(self, text: str) -> list[float] | None:
        return None


def _setting(path: Path, name: str, default: str = "") -> str:
    try:
        with closing(connect(path)) as connection:
            row = connection.execute(
                "SELECT value FROM app_settings WHERE name = ?", (name,)
            ).fetchone()
    except Exception:  # noqa: BLE001 - uninitialised database uses defaults
        return default
    if row is None:
        return default
    return str(row["value"])


def _write_setting(path: Path, name: str, value: str, stamp: str) -> None:
    with closing(connect(path)) as connection:
        connection.execute(
            "INSERT INTO app_settings (name, value, updated_at) VALUES (?, ?, ?)"
            " ON CONFLICT(name) DO UPDATE SET"
            " value = excluded.value, updated_at = excluded.updated_at",
            (name, value, stamp),
        )
        connection.commit()


def _bool_value(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    text = str(value if value is not None else "").strip().lower()
    if text in {"1", "true", "on", "yes"}:
        return True
    if text in {"0", "false", "off", "no"}:
        return False
    return default


def read_assistant_settings(path: str | Path) -> dict[str, Any]:
    database = Path(path)
    initialize(database)
    slot = _setting(database, SETTING_SLOT, SLOT_NEXUSROUTE).strip().lower()
    if slot not in SLOT_VALUES:
        slot = SLOT_NEXUSROUTE
    local_path = _setting(database, SETTING_LOCAL_PATH, "").strip()
    allow_members = _bool_value(_setting(database, SETTING_MEMBER_KEYS, "0"), False)
    return {
        "slot": slot,
        "local_model_path": local_path,
        "allow_member_keys": allow_members,
    }


def write_assistant_settings(
    path: str | Path,
    *,
    slot: str | None = None,
    local_model_path: str | None = None,
    allow_member_keys: bool | None = None,
) -> dict[str, Any]:
    from datetime import datetime, timezone

    database = Path(path)
    initialize(database)
    current = read_assistant_settings(database)
    next_slot = current["slot"] if slot is None else str(slot).strip().lower()
    if next_slot not in SLOT_VALUES:
        raise ValueError("Choose NexusRoute or local model for the assistant slot.")
    next_path = current["local_model_path"] if local_model_path is None else str(local_model_path).strip()
    if len(next_path) > 500:
        raise ValueError("Keep the local model path under 500 characters.")
    next_members = current["allow_member_keys"] if allow_member_keys is None else bool(allow_member_keys)
    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    _write_setting(database, SETTING_SLOT, next_slot, stamp)
    _write_setting(database, SETTING_LOCAL_PATH, next_path, stamp)
    _write_setting(database, SETTING_MEMBER_KEYS, "1" if next_members else "0", stamp)
    return read_assistant_settings(database)


def slot_info(path: str | Path) -> dict[str, Any]:
    settings = read_assistant_settings(path)
    slot = settings["slot"]
    local = LocalSlot(settings["local_model_path"])
    if slot == SLOT_LOCAL:
        label = "local model"
        indicator = "Thinking with local model"
        installed = local.installed
    else:
        label = "NexusRoute"
        indicator = "Thinking with NexusRoute"
        installed = True
    return {
        "active": slot,
        "slot": slot,
        "label": label,
        "indicator": indicator,
        "local_model_path": settings["local_model_path"],
        "local_available": installed if slot == SLOT_LOCAL else False,
        "local_model_installed": local.installed,
        "slots": [
            {"value": SLOT_NEXUSROUTE, "label": "NexusRoute", "ready": True},
            {
                "value": SLOT_LOCAL,
                "label": "local model",
                "ready": local.installed,
            },
        ],
        "allow_member_keys": settings["allow_member_keys"],
    }


def _default_gateway_factory(
    user_id: str,
    *,
    app: Any = None,
    account: Mapping[str, Any] | None = None,
) -> Any:
    from app.core.config import load_gateway_settings
    from app.db import LOCAL_USER_ID
    from app.personality import system_prompt
    from app.services.clock import clock_context, now_utc, resolve_timezone
    from app.services.model_gateway import ModelGateway

    config = load_gateway_settings()
    pool = None
    if app is not None:
        try:
            from app.services.nexus_router import pool_for_user_id

            pool = pool_for_user_id(app, user_id)
        except Exception:  # noqa: BLE001 - no pool still lets local .env answer
            pool = None
    local_owner = user_id == LOCAL_USER_ID and not bool(
        getattr(getattr(app, "state", None), "auth_required", False)
    )
    zone = resolve_timezone((account or {}).get("timezone"))
    return ModelGateway(
        base_url=config.base_url,
        api_key=config.api_key if local_owner else "",
        model=config.model,
        timeout_seconds=config.timeout_seconds,
        system_prompt=system_prompt((account or {}).get("personality")),
        key_router=pool,
        clock_context=clock_context(now_utc(), zone),
    )


def build_local_ai_task_slot(
    path: str | Path,
    user_id: str,
    *,
    app: Any = None,
    account: Mapping[str, Any] | None = None,
    gateway: Any = None,
) -> LocalSlot:
    """Build the task-only LocalSlot with NexusRoute as its quiet fallback."""
    from app.services.local_ai.store import read_config

    settings = read_assistant_settings(path)
    config = read_config(path)
    local_path = str(config.get("model_path") or settings.get("local_model_path") or "").strip()
    if gateway is not None:
        fallback = NexusRouteSlot(gateway)
    else:
        fallback = NexusRouteSlot(
            gateway_factory=lambda: _default_gateway_factory(
                user_id, app=app, account=account
            )
        )
    return LocalSlot(
        local_path,
        fallback=fallback,
        database_path=path,
        user_id=user_id,
    )


def build_slot_for_user(
    path: str | Path,
    user_id: str,
    *,
    app: Any = None,
    account: Mapping[str, Any] | None = None,
    slot: str | None = None,
    gateway: Any = None,
) -> ModelSlot:
    settings = read_assistant_settings(path)
    chosen = (slot or settings["slot"]).strip().lower()
    if chosen == SLOT_LOCAL:
        return LocalSlot(settings["local_model_path"])
    if gateway is not None:
        return NexusRouteSlot(gateway)
    return NexusRouteSlot(
        gateway_factory=lambda: _default_gateway_factory(
            user_id, app=app, account=account
        )
    )


__all__ = [
    "LocalSlot",
    "ModelSlot",
    "NO_LOCAL_MODEL",
    "NexusRouteSlot",
    "SLOT_LOCAL",
    "SLOT_NEXUSROUTE",
    "SLOT_VALUES",
    "SlotError",
    "SlotReply",
    "build_local_ai_task_slot",
    "build_slot_for_user",
    "read_assistant_settings",
    "slot_info",
    "write_assistant_settings",
]
