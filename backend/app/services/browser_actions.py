"""Hosted browser actions: a small server-side browser worker for the owner.

A hosted action is a durable long job of kind ``hosted_action``. Each action in
the plan is stored as a long-job step as soon as it finishes, so a stop keeps
what was done and a resume skips the finished steps. The runner uses Playwright
when it is installed; tests and other callers can pass a small fake driver with
the same methods.

Safety rules live here, not in the browser:
- a final submit / send / pay style step never runs without the owner's OK;
- password, card number, CVV and 2FA fields are refused;
- login and captcha pages stop the job with "Sign in needed" and a screenshot;
- secrets resolve from the encrypted secret store and are never logged;
- every job passes the Money guard and the per-account browser cap.
"""

from __future__ import annotations

import base64
import json
import logging
import re
import threading
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse
from uuid import uuid4

from app.db import connect, initialize
from app.services.image_store import ImageStore
from app.services.key_vault import EncryptedKeyCodec
from app.services.long_jobs import (
    LEASE_SECONDS,
    LongJobStore,
    StepPausedError,
    active_job_ids,
    plain_error,
)
from app.services.money_guard import MoneyGuard, estimate_job, format_usd

logger = logging.getLogger("nexuscore.browser_actions")

KIND = "hosted_action"
SETTING_ENABLED = "browser_actions_enabled"
SETTING_MAX = "browser_actions_max"
SETTING_ALLOWED = "browser_actions_allowed_sites"
DEFAULT_MAX_BROWSERS = 1
MIN_BROWSERS = 1
MAX_BROWSERS = 3
MAX_PLAN_STEPS = 40
MAX_ALLOWED_SITES = 30
SECRET_PREFIX = "browser_action_secret:"
SCREENSHOT_SECTION = "browser-action"
BROWSER_TIMEOUT_MS = 15000
STATE_ARTIFACT = "browser_state"
PLAN_ARTIFACT = "browser_plan"

FINAL_WORDS = (
    "submit",
    "send",
    "pay",
    "buy",
    "place order",
    "confirm",
    "book",
    "delete",
    "subscribe",
    "publish",
)
_FINAL_PATTERNS = [
    re.compile(r"(?i)(?:^|[^a-z0-9])" + re.escape(word) + r"(?:$|[^a-z0-9])")
    for word in FINAL_WORDS
]
_SENSITIVE_PATTERNS = (
    "password",
    "passwd",
    "pwd",
    "card number",
    "cardnumber",
    "card_number",
    "credit card",
    "cc-number",
    "ccnum",
    "cc_num",
    "cvv",
    "cvc",
    "cid",
    "security code",
    "2fa",
    "mfa",
    "otp",
    "one-time code",
    "one time code",
    "verification code",
    "auth code",
    "two-factor",
    "two factor",
)
_CAPTCHA_PATTERNS = (
    "captcha",
    "recaptcha",
    "hcaptcha",
    "turnstile",
    "verify you are human",
    "are you human",
    "i am not a robot",
    "security check",
    "checking your browser",
    "cf-chl",
)
_LOGIN_URL_PARTS = ("/login", "/signin", "/sign-in", "/sign_in", "/auth/login")
_LOGIN_TEXT = (
    "forgot password",
    "reset password",
    "sign in to your account",
    "log in to your account",
    "enter your password",
    "continue with google",
    "continue with email",
)

_ACTION_ALIASES = {
    "open": "open",
    "open_url": "open",
    "goto": "open",
    "navigate": "open",
    "read": "read",
    "read_page": "read",
    "read_text": "read",
    "find": "find",
    "find_element": "find",
    "locate": "find",
    "type": "type",
    "type_text": "type",
    "fill": "type",
    "click": "click",
    "press": "click",
    "wait": "wait",
    "wait_for": "wait",
    "wait_for_text": "wait",
    "screenshot": "screenshot",
    "close": "close",
}


class BrowserActionError(ValueError):
    """A plain reason a browser action cannot start or continue."""


class BrowserActionConflict(BrowserActionError):
    """The request conflicts with the current state, such as the browser cap."""


class BrowserActionBlocked(BrowserActionError):
    """The Money guard did not allow the browser job to start."""

    def __init__(self, decision: dict[str, Any]) -> None:
        self.decision = decision
        super().__init__(
            str(
                decision.get("question")
                or decision.get("line")
                or "The money guard did not allow this browser job."
            )
        )


class BrowserBlockedError(RuntimeError):
    """A login, captcha or other block page stopped the browser job."""

    def __init__(self, kind: str, summary: str) -> None:
        self.kind = kind
        self.summary = summary
        super().__init__(summary)


class BrowserSensitivityError(ValueError):
    """The step tries to type into a field Nexus must never fill."""


def _stamp(now: str | datetime | None = None) -> str:
    if isinstance(now, str) and now.strip():
        return now.strip()
    value = now if isinstance(now, datetime) else datetime.now(timezone.utc)
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat(timespec="seconds")


def _one_line(value: Any, limit: int = 160) -> str:
    text = " ".join(str(value or "").split())
    return text[:limit]


def _loads(text: Any, fallback: Any) -> Any:
    try:
        value = json.loads(str(text or ""))
    except (TypeError, ValueError):
        return fallback
    return value if isinstance(value, type(fallback)) else fallback


def _host_of(url: Any) -> str:
    try:
        parsed = urlparse(str(url or "").strip())
    except ValueError:
        return ""
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return ""
    return parsed.hostname.lower() if parsed.hostname else ""


def _clean_site(value: Any) -> str:
    raw = _one_line(value, 120).lower()
    if not raw:
        return ""
    if "://" in raw:
        raw = _host_of(raw)
    raw = raw.lstrip("*.").strip("/").split("/", 1)[0].strip(".")
    if not raw or any(ch in raw for ch in " \t\r\n\"'<>"):
        return ""
    return raw[:120]


def _word_match(text: str, patterns: tuple[re.Pattern[str], ...]) -> bool:
    for pattern in patterns:
        if pattern.search(text):
            return True
    return False


def is_stop_step(step: dict[str, Any]) -> bool:
    """True when a step targets a final submit, send, pay or similar action."""
    action = str(step.get("action") or "").strip().lower()
    if action in {"open", "read", "screenshot", "close", "type"}:
        return False
    fields = [
        step.get("text"),
        step.get("label"),
        step.get("name"),
        step.get("title"),
        step.get("selector"),
        step.get("element"),
        step.get("button"),
    ]
    combined = " ".join(_one_line(item, 240) for item in fields if item)
    if not combined:
        return False
    return _word_match(combined.lower(), _FINAL_PATTERNS)


def is_sensitive_step(step: dict[str, Any]) -> bool:
    """True when a typing step targets a password, card, CVV or 2FA field."""
    if str(step.get("action") or "").strip().lower() != "type":
        return False
    fields = [
        step.get("selector"),
        step.get("label"),
        step.get("name"),
        step.get("field"),
        step.get("autocomplete"),
        step.get("input_type"),
        step.get("type"),
    ]
    combined = " ".join(_one_line(item, 200) for item in fields if item).lower()
    if "type=password" in combined.replace(" ", "") or "input[type=\"password\"" in combined:
        return True
    return any(word in combined for word in _SENSITIVE_PATTERNS)


def detect_blocked_page(info: dict[str, Any]) -> tuple[str, str] | None:
    """Return (kind, plain summary) for a login or captcha page."""
    url = str(info.get("url") or "").lower()
    title = str(info.get("title") or "").lower()
    text = " ".join(str(info.get("text") or "").split()[:1200]).lower()
    combined = f"{url} {title} {text}"
    if any(marker in combined for marker in _CAPTCHA_PATTERNS):
        return (
            "captcha_needed",
            "A captcha needs a person. Sign in needed or solve the captcha, then try again.",
        )
    path = urlparse(url).path if url.startswith("http") else url
    if any(part in path for part in _LOGIN_URL_PARTS):
        return (
            "sign_in_needed",
            "Sign in needed. Nexus stopped on a login page and did not type a password.",
        )
    if any(phrase in text for phrase in _LOGIN_TEXT):
        return (
            "sign_in_needed",
            "Sign in needed. Nexus stopped on a login page and did not type a password.",
        )
    if "password" in text and any(
        phrase in text for phrase in ("sign in", "signin", "log in", "login")
    ):
        return (
            "sign_in_needed",
            "Sign in needed. Nexus stopped on a login page and did not type a password.",
        )
    return None


def _step_title(step: dict[str, Any]) -> str:
    action = str(step.get("action") or "")
    label = _one_line(
        step.get("label")
        or step.get("name")
        or step.get("text")
        or step.get("selector")
        or "",
        60,
    )
    if action == "open":
        host = _host_of(step.get("url")) or "page"
        return f"Open {host}"[:120]
    if action == "read":
        return "Read page text"
    if action == "find":
        return f"Find {label}" if label else "Find element"
    if action == "type":
        return f"Fill {label}" if label else "Fill field"
    if action == "click":
        return f"Click {label}" if label else "Click element"
    if action == "wait":
        return f"Wait for {label}" if label else "Wait for page"
    if action == "screenshot":
        return f"Screenshot {label}" if label else "Take screenshot"
    if action == "close":
        return "Close browser"
    return "Browser step"


def _final_button_label(step: dict[str, Any]) -> str:
    return _one_line(
        step.get("text")
        or step.get("label")
        or step.get("name")
        or step.get("title")
        or step.get("button")
        or step.get("selector")
        or "the final button",
        100,
    )


def normalize_plan(actions: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int | None]:
    """Validate and normalize actions; return the plan and final step index."""
    if not isinstance(actions, list) or not actions:
        raise BrowserActionError("Add at least one browser step.")
    if len(actions) > MAX_PLAN_STEPS:
        raise BrowserActionError(
            f"A browser action can have at most {MAX_PLAN_STEPS} steps."
        )
    plan: list[dict[str, Any]] = []
    for raw in actions:
        if not isinstance(raw, dict):
            raise BrowserActionError("Each browser step must be an object.")
        action = _ACTION_ALIASES.get(
            str(raw.get("action") or "").strip().lower().replace(" ", "_")
        )
        if not action:
            raise BrowserActionError(
                "Use open, read, find, type, click, wait, screenshot or close."
            )
        step: dict[str, Any] = {"action": action}
        for key in (
            "url",
            "selector",
            "text",
            "label",
            "name",
            "field",
            "value",
            "secret_name",
            "secret_ref",
            "autocomplete",
            "input_type",
            "type",
            "timeout_ms",
            "optional",
        ):
            if key in raw and raw[key] is not None:
                step[key] = raw[key]
        step["action"] = action
        if action == "open":
            url = str(step.get("url") or "").strip()
            if not _host_of(url):
                raise BrowserActionError("Open needs a full http or https address.")
            step["url"] = url
            step["label"] = step.get("label") or _host_of(url)
        if action == "type":
            selector = _one_line(step.get("selector"), 240)
            if not selector:
                raise BrowserActionError("Type needs a field selector.")
            secret_name = _one_line(
                step.get("secret_name") or step.get("secret_ref"), 120
            )
            if secret_name:
                step["secret_name"] = secret_name
                step.pop("value", None)
                step["secret"] = True
            elif step.get("secret") is True and not step.get("value"):
                raise BrowserActionError(
                    "A secret field needs secret_name from the encrypted secret store."
                )
            elif step.get("value") is None:
                raise BrowserActionError("Type needs a value or a secret_name.")
            step["value"] = _one_line(step.get("value"), 500)
            step["label"] = step.get("label") or step.get("name") or selector
        if action in {"click", "find"}:
            if not (step.get("selector") or step.get("text") or step.get("name")):
                raise BrowserActionError(f"{action.title()} needs a selector or text.")
            if not step.get("label"):
                step["label"] = (
                    step.get("text")
                    or step.get("name")
                    or step.get("selector")
                )
        if action == "wait":
            if not (step.get("selector") or step.get("text")):
                raise BrowserActionError("Wait needs a selector or text.")
        if action == "screenshot":
            step["label"] = _one_line(step.get("label") or "screenshot", 80)
        step["title"] = _step_title(step)
        plan.append(step)

    final_index: int | None = None
    for index, step in enumerate(plan):
        if is_stop_step(step):
            final_index = index
            break
    if final_index is not None:
        after = plan[final_index + 1 :]
        if any(step.get("action") != "close" for step in after):
            raise BrowserActionError(
                "The final step must be last. Move the submit, send or pay step "
                "to the end of the plan."
            )
        if after:
            # The runner closes the browser itself, so a trailing close is not
            # a second step after the owner approval.
            plan = plan[: final_index + 1]
    return plan, final_index


# ------------------------------------------------------------------ secrets
class BrowserSecretStore:
    """Small encrypted secret store using the existing key vault codec."""

    def __init__(self, path: str | Path, secret: str = "") -> None:
        self.path = Path(path)
        initialize(self.path)
        self._secret = secret

    def _codec(self) -> EncryptedKeyCodec:
        secret = self._secret
        if not secret:
            from app.core.secret_key import resolve_secret_key

            secret, _source = resolve_secret_key()
        codec = EncryptedKeyCodec(secret)
        if not getattr(codec, "encrypted", False):
            raise BrowserActionError("Browser action secrets must be encrypted.")
        return codec

    @staticmethod
    def _row_name(user_id: str, name: str) -> str:
        clean = _one_line(name, 120).lower()
        if not clean:
            raise BrowserActionError("Give the secret a name.")
        return f"{SECRET_PREFIX}{_one_line(user_id, 80)}:{clean}"

    def save(self, user_id: str, name: str, value: str) -> None:
        cleaned = str(value or "")
        if not cleaned:
            raise BrowserActionError("A secret value cannot be empty.")
        row_name = self._row_name(user_id, name)
        codec = self._codec()
        sealed = base64.b64encode(
            codec.encode({"value": cleaned})
        ).decode("ascii")
        stamp = _stamp()
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO app_settings (name, value, updated_at)"
                " VALUES (?, ?, ?)"
                " ON CONFLICT(name) DO UPDATE SET"
                " value = excluded.value, updated_at = excluded.updated_at",
                (row_name, sealed, stamp),
            )
            connection.commit()

    def resolve(self, user_id: str, name: str) -> str:
        row_name = self._row_name(user_id, name)
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT value FROM app_settings WHERE name = ?", (row_name,)
            ).fetchone()
        if row is None or not str(row["value"] or "").strip():
            raise BrowserActionError(
                "The saved secret is missing. Save it in the encrypted secret store first."
            )
        try:
            raw = base64.b64decode(str(row["value"]).encode("ascii"))
            data = self._codec().decode(raw)
            value = str(data.get("value") or "")
        except Exception as exc:  # noqa: BLE001 - never echo a secret
            raise BrowserActionError(
                "The saved secret could not be read with the current server key."
            ) from exc
        if not value:
            raise BrowserActionError("The saved secret is empty.")
        return value


# ------------------------------------------------------------------ browser
class PlaywrightSession:
    """Real headless Chromium session backed by Playwright (lazy import)."""

    def __init__(self, *, timeout_ms: int = BROWSER_TIMEOUT_MS) -> None:
        try:
            from playwright.sync_api import sync_playwright  # type: ignore
        except ImportError as exc:  # pragma: no cover - depends on the server
            raise BrowserActionError(
                "The headless browser is not installed on this server. "
                "Install the optional browser extra to run hosted actions."
            ) from exc
        self.timeout_ms = max(1000, int(timeout_ms or BROWSER_TIMEOUT_MS))
        self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.launch(headless=True)
        self._page = self._browser.new_page()
        self._page.set_default_timeout(self.timeout_ms)
        self._closed = False

    def open(self, url: str) -> None:
        self._page.goto(url, wait_until="domcontentloaded", timeout=self.timeout_ms)

    def page_info(self) -> dict[str, Any]:
        text = ""
        try:
            text = self._page.inner_text("body", timeout=self.timeout_ms)
        except Exception:  # noqa: BLE001 - a page can have no body text yet
            text = ""
        return {
            "url": str(self._page.url or ""),
            "title": str(self._page.title() or ""),
            "text": str(text or "")[:6000],
        }

    def read_text(self) -> str:
        return str(self.page_info().get("text") or "")

    def find(self, selector: str = "", text: str = "") -> dict[str, Any]:
        locator = self._locator(selector, text)
        locator.wait_for(state="visible", timeout=self.timeout_ms)
        return {
            "selector": selector,
            "text": _one_line(locator.inner_text(timeout=self.timeout_ms), 160),
            "name": _one_line(locator.get_attribute("name"), 100),
            "tag": str(locator.evaluate("el => el.tagName.toLowerCase()") or ""),
            "type": _one_line(locator.get_attribute("type"), 40),
        }

    def _locator(self, selector: str = "", text: str = "") -> Any:
        if selector:
            return self._page.locator(selector).first
        return self._page.get_by_text(text, exact=False).first

    def type(self, selector: str = "", value: str = "", *_: Any, **__: Any) -> None:
        locator = self._page.locator(selector).first
        locator.wait_for(state="visible", timeout=self.timeout_ms)
        locator.fill(value)

    def click(
        self,
        selector: str = "",
        text: str = "",
        *_: Any,
        **__: Any,
    ) -> None:
        locator = self._locator(selector, text)
        locator.wait_for(state="visible", timeout=self.timeout_ms)
        locator.click(timeout=self.timeout_ms)

    def wait_for(
        self,
        selector: str = "",
        text: str = "",
        timeout_ms: int | None = None,
    ) -> None:
        timeout = max(1000, int(timeout_ms or self.timeout_ms))
        if selector:
            self._page.locator(selector).first.wait_for(
                state="visible", timeout=timeout
            )
        else:
            self._page.get_by_text(text, exact=False).first.wait_for(
                state="visible", timeout=timeout
            )

    def screenshot(self) -> bytes:
        # Mask every text field in screenshots so a saved secret never shows.
        try:
            return bytes(
                self._page.screenshot(
                    full_page=True,
                    mask=[self._page.locator("input, textarea")],
                )
            )
        except Exception:  # noqa: BLE001 - older Playwright has no mask option
            return bytes(self._page.screenshot(full_page=True))

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self._browser.close()
        finally:
            try:
                self._pw.stop()
            except Exception:  # noqa: BLE001
                pass


# ------------------------------------------------------------------- service
class BrowserActionStore:
    """Settings, jobs, decisions and the browser runner for hosted actions."""

    def __init__(self, path: str | Path, *, secret: str = "") -> None:
        self.path = Path(path)
        initialize(self.path)
        self.jobs = LongJobStore(self.path)
        self._secret = secret

    # ------------------------------------------------------------- settings
    def settings(self) -> dict[str, Any]:
        names = (SETTING_ENABLED, SETTING_MAX, SETTING_ALLOWED)
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT name, value FROM app_settings WHERE name IN (?, ?, ?)",
                names,
            ).fetchall()
        values = {str(row["name"]): str(row["value"] or "").strip() for row in rows}
        enabled = values.get(SETTING_ENABLED, "1").lower() not in {
            "0",
            "false",
            "off",
            "no",
        }
        try:
            cap = int(values.get(SETTING_MAX, str(DEFAULT_MAX_BROWSERS)))
        except ValueError:
            cap = DEFAULT_MAX_BROWSERS
        cap = max(MIN_BROWSERS, min(MAX_BROWSERS, cap))
        allowed_raw = values.get(SETTING_ALLOWED, "[]")
        try:
            allowed_parsed = json.loads(allowed_raw)
        except ValueError:
            allowed_parsed = []
        allowed: list[str] = []
        if isinstance(allowed_parsed, list):
            for item in allowed_parsed:
                clean = _clean_site(item)
                if clean and clean not in allowed:
                    allowed.append(clean)
        return {
            "enabled": enabled,
            "max_browsers": cap,
            "allowed_sites": allowed[:MAX_ALLOWED_SITES],
        }

    def set_settings(
        self,
        *,
        enabled: bool | None = None,
        max_browsers: int | None = None,
        allowed_sites: list[str] | None = None,
    ) -> dict[str, Any]:
        updates: list[tuple[str, str]] = []
        if enabled is not None:
            updates.append((SETTING_ENABLED, "1" if enabled else "0"))
        if max_browsers is not None:
            try:
                cap = int(max_browsers)
            except (TypeError, ValueError) as exc:
                raise BrowserActionError(
                    f"Max browsers must be a whole number from {MIN_BROWSERS} to {MAX_BROWSERS}."
                ) from exc
            if cap < MIN_BROWSERS or cap > MAX_BROWSERS:
                raise BrowserActionError(
                    f"Max browsers must be from {MIN_BROWSERS} to {MAX_BROWSERS}."
                )
            updates.append((SETTING_MAX, str(cap)))
        if allowed_sites is not None:
            cleaned: list[str] = []
            for item in allowed_sites:
                site = _clean_site(item)
                if site and site not in cleaned:
                    cleaned.append(site)
            updates.append((SETTING_ALLOWED, json.dumps(cleaned[:MAX_ALLOWED_SITES])))
        stamp = _stamp()
        with closing(connect(self.path)) as connection:
            for name, value in updates:
                connection.execute(
                    "INSERT INTO app_settings (name, value, updated_at)"
                    " VALUES (?, ?, ?)"
                    " ON CONFLICT(name) DO UPDATE SET"
                    " value = excluded.value, updated_at = excluded.updated_at",
                    (name, value, stamp),
                )
            connection.commit()
        return self.settings()

    def site_allowed(self, url: Any) -> bool:
        host = _host_of(url)
        if not host:
            return False
        allowed = self.settings()["allowed_sites"]
        if not allowed:
            return True
        return any(host == site or host.endswith("." + site) for site in allowed)

    # -------------------------------------------------------------- helpers
    def _state(self, job_id: str, user_id: str) -> dict[str, Any]:
        raw = self.jobs.get_artifact(job_id, user_id, STATE_ARTIFACT)
        state = _loads(raw, {})
        state.setdefault("url", "")
        state.setdefault("filled_fields", [])
        state.setdefault("screenshots", [])
        state.setdefault("used_secret", False)
        return state

    def _plan(self, job_id: str, user_id: str) -> list[dict[str, Any]]:
        raw = self.jobs.get_artifact(job_id, user_id, PLAN_ARTIFACT)
        plan = _loads(raw, [])
        return [item for item in plan if isinstance(item, dict)]

    def _save_state(self, job_id: str, user_id: str, state: dict[str, Any]) -> None:
        clean = {
            **state,
            "filled_fields": list(state.get("filled_fields") or [])[:20],
            "screenshots": list(state.get("screenshots") or [])[:12],
        }
        self.jobs.set_artifact(
            job_id, user_id, STATE_ARTIFACT, json.dumps(clean, ensure_ascii=False)
        )
        final_index = state.get("final_step_index")
        self.jobs.update_meta(
            job_id,
            user_id,
            {
                "browser_action": True,
                "url": _one_line(state.get("url"), 240),
                "final_step_index": final_index,
                "final_button": _one_line(state.get("final_button"), 100),
                "filled_count": len(clean["filled_fields"]),
                "screenshot_count": len(clean["screenshots"]),
                "awaiting_kind": _one_line(state.get("awaiting_kind"), 40),
                "awaiting_summary": _one_line(state.get("awaiting_summary"), 220),
                "plain_summary": _one_line(state.get("plain_summary"), 220),
                "money_job_id": state.get("money_job_id"),
                "estimate_cents": state.get("estimate_cents"),
                "approved_final": bool(state.get("approved_final")),
            },
        )

    def _detail(self, job: dict[str, Any] | None) -> dict[str, Any] | None:
        if job is None:
            return None
        job_id = str(job.get("id") or "")
        user_id = str(job.get("user_id") or "")
        plan = self._plan(job_id, user_id)
        state = self._state(job_id, user_id)
        meta = job.get("meta") or {}
        status = str(job.get("status") or "")
        awaiting_kind = str(
            job.get("awaiting_kind") or meta.get("awaiting_kind") or ""
        )
        if status == "paused" and awaiting_kind:
            status = "awaiting_owner"
        screenshots = list(state.get("screenshots") or [])
        filled_fields = list(state.get("filled_fields") or [])
        final_index = (
            state.get("final_step_index")
            if state.get("final_step_index") is not None
            else meta.get("final_step_index")
        )
        final_button = str(
            state.get("final_button") or meta.get("final_button") or ""
        )
        awaiting_summary = str(
            state.get("awaiting_summary") or meta.get("awaiting_summary") or ""
        )
        can_approve = status == "awaiting_owner" and awaiting_kind == "final_step"
        can_reject = status == "awaiting_owner"
        can_stop = status in {"running", "paused", "awaiting_owner"}
        can_resume = status == "paused"
        return {
            **job,
            "kind": KIND,
            "kind_label": "Browser action",
            "status": status,
            "state_label": (
                "Waiting for your OK"
                if status == "awaiting_owner"
                else str(job.get("state_label") or status.title())
            ),
            "url": _one_line(state.get("url") or meta.get("url"), 300),
            "page_title": _one_line(state.get("page_title"), 160),
            "plan": plan,
            "filled_fields": filled_fields,
            "final_step_index": final_index,
            "final_button": final_button,
            "awaiting_kind": awaiting_kind,
            "awaiting_summary": awaiting_summary,
            "plain_summary": str(
                state.get("plain_summary") or meta.get("plain_summary") or ""
            ),
            "screenshots": screenshots,
            "before_screenshot": next(
                (
                    row
                    for row in screenshots
                    if row.get("label") in {"Before final step", "Blocked page"}
                ),
                screenshots[0] if screenshots else None,
            ),
            "after_screenshot": next(
                (row for row in screenshots if row.get("label") == "After final step"),
                None,
            ),
            "can_approve": can_approve,
            "can_reject": can_reject,
            "can_stop": can_stop,
            "can_resume": can_resume,
            "account_label": str(
                meta.get("account_label") or job.get("user_id") or ""
            ),
            "money_job_id": state.get("money_job_id") or meta.get("money_job_id"),
            "secret_used": bool(state.get("used_secret")),
        }

    def get_job(
        self,
        job_id: str,
        user_id: str,
        *,
        include_all: bool = False,
    ) -> dict[str, Any] | None:
        job = self.jobs.get_job(
            job_id, user_id, include_all=include_all
        )
        if job is None or str(job.get("kind") or "") != KIND:
            return None
        return self._detail(job)

    def list_jobs(
        self,
        user_id: str,
        *,
        include_all: bool = False,
    ) -> dict[str, Any]:
        self.jobs.recover_stalled(active_job_ids())
        jobs = [
            job
            for job in self.jobs.list_jobs(
                user_id, scope="builder", include_all=include_all
            )
            if str(job.get("kind") or "") == KIND
        ]
        items = [self._detail(job) for job in jobs]
        return {
            "items": [item for item in items if item is not None],
            "count": len(items),
            "total": len(items),
            "all": bool(include_all),
            "active_count": self.jobs.count_active_jobs(
                user_id, kind=KIND, include_all=include_all
            ),
        }

    # --------------------------------------------------------------- start
    def _account_label(self, user_id: str) -> str:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT name, email FROM users WHERE id = ?", (user_id,)
            ).fetchone()
        if row is None:
            return user_id
        return _one_line(row["name"] or row["email"] or user_id, 80)

    def _secure_actions(
        self, user_id: str, actions: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """Move raw secret inputs into the encrypted store before saving plan."""
        prepared: list[dict[str, Any]] = []
        store = BrowserSecretStore(self.path, self._secret)
        for raw in actions:
            if not isinstance(raw, dict):
                prepared.append(raw)  # normalize_plan gives the plain error
                continue
            step = dict(raw)
            action = _ACTION_ALIASES.get(
                str(step.get("action") or "").strip().lower().replace(" ", "_")
            )
            if action == "type":
                name = _one_line(
                    step.get("secret_name") or step.get("secret_ref"), 120
                )
                secret_flag = step.get("secret")
                if not name and isinstance(secret_flag, str) and secret_flag.strip():
                    name = secret_flag.strip()
                if not name and secret_flag is True and step.get("value") is not None:
                    name = f"job-{uuid.uuid4().hex[:10]}"
                    store.save(user_id, name, str(step.get("value") or ""))
                if name:
                    step.pop("value", None)
                    step["secret_name"] = name
                    step["secret"] = True
            prepared.append(step)
        return prepared

    def create_job(
        self,
        user_id: str,
        name: str,
        actions: list[dict[str, Any]],
        *,
        url: str = "",
        start: bool = True,
        driver_factory: Callable[[], Any] | None = None,
    ) -> dict[str, Any]:
        settings = self.settings()
        if not settings["enabled"]:
            raise BrowserActionConflict(
                "Browser actions are off. Ask the owner to turn them on first."
            )
        prepared = self._secure_actions(user_id, actions)
        plan, final_index = normalize_plan(prepared)
        # A private field is never filled, so its raw value must not live in
        # the saved plan or in the job detail either.
        for step in plan:
            if is_sensitive_step(step):
                step.pop("value", None)
                step["value"] = "[hidden private value]"
        open_urls = [
            str(step.get("url") or "")
            for step in plan
            if step.get("action") == "open"
        ]
        if not open_urls and url:
            open_urls = [url]
        if not open_urls:
            raise BrowserActionError("Add an open step with the page address.")
        for address in open_urls:
            if not self.site_allowed(address):
                raise BrowserActionConflict(
                    f"{_host_of(address) or 'That site'} is not on the allowed sites list."
                )
        active = self.jobs.count_active_jobs(user_id, kind=KIND)
        if active >= int(settings["max_browsers"]):
            raise BrowserActionConflict(
                f"This account already has the most browser actions running "
                f"({settings['max_browsers']}). Wait for one to finish."
            )
        title = _one_line(name, 140) or f"Browser action on {_host_of(open_urls[0])}"
        estimate = max(1, int(estimate_job("hosted_browser", max(1, len(plan)))))
        guard = MoneyGuard(self.path)
        decision = guard.start(
            user_id=user_id,
            kind="hosted_browser",
            label=f"Browser action: {title}",
            estimate_cents=estimate,
            service="Hosted browser",
        )
        if not decision.get("run"):
            # The Money guard already wrote the blocked run entry.
            raise BrowserActionBlocked(decision)
        money_job_id = decision.get("job_id")
        steps = [
            {
                "key": f"step_{index}:{step.get('action')}",
                "title": str(step.get("title") or f"Step {index + 1}"),
            }
            for index, step in enumerate(plan)
        ]
        final_step = plan[final_index] if final_index is not None else None
        final_button = _final_button_label(final_step) if final_step else ""
        meta = {
            "browser_action": True,
            "url": open_urls[0],
            "final_step_index": final_index,
            "final_button": final_button,
            "money_job_id": money_job_id,
            "estimate_cents": estimate,
            "allowed_sites": settings["allowed_sites"],
            "plain_summary": (
                f"{len(plan)} steps on {_host_of(open_urls[0])}. "
                + (
                    f"Stops before: {final_button}."
                    if final_step
                    else "No final submission step found."
                )
            ),
        }
        job = self.jobs.create_job(
            user_id,
            KIND,
            title,
            steps=steps,
            meta=meta,
        )
        job_id = str(job["id"])
        self.jobs.set_artifact(
            job_id, user_id, PLAN_ARTIFACT, json.dumps(plan, ensure_ascii=False)
        )
        state = {
            "url": open_urls[0],
            "final_step_index": final_index,
            "final_button": final_button,
            "filled_fields": [],
            "screenshots": [],
            "used_secret": False,
            "money_job_id": money_job_id,
            "estimate_cents": estimate,
            "plain_summary": meta["plain_summary"],
        }
        self._save_state(job_id, user_id, state)
        if start:
            start_browser_action_thread(
                job_id, user_id, self.path, driver_factory=driver_factory
            )
        return self._detail(self.jobs.get_job(job_id, user_id)) or job

    # --------------------------------------------------------------- stop
    def stop_job(
        self,
        job_id: str,
        user_id: str,
        *,
        include_all: bool = False,
    ) -> dict[str, Any] | None:
        job = self.jobs.get_job(job_id, user_id, include_all=include_all)
        if job is None or str(job.get("kind") or "") != KIND:
            return None
        if job.get("status") == "awaiting_owner":
            _close_live_session(job_id)
        updated = self.jobs.request_stop(job_id, user_id, include_all=include_all)
        if updated is not None and updated.get("status") == "paused":
            owner_id = str(updated.get("user_id") or user_id)
            self._finish_money(owner_id, job_id, status="failed", error="Stopped.")
            self._record_run_log(
                updated,
                outcome="stopped",
                error="Stopped by the owner. Saved steps are kept.",
                review=(
                    "Stopped by the owner. Finished steps are kept and can be "
                    "resumed from the next unfinished step."
                ),
                remember_lesson=False,
            )
        return self._detail(updated)

    def resume_job(
        self,
        job_id: str,
        user_id: str,
        *,
        include_all: bool = False,
        start: bool = True,
        driver_factory: Callable[[], Any] | None = None,
    ) -> dict[str, Any] | None:
        job = self.jobs.get_job(job_id, user_id, include_all=include_all)
        if job is None or str(job.get("kind") or "") != KIND:
            return None
        if job.get("status") == "awaiting_owner":
            if job.get("awaiting_kind") == "final_step":
                raise BrowserActionConflict(
                    "This job is waiting for your OK. Approve or reject the final step."
                )
            raise BrowserActionConflict(
                "This job stopped on a blocked page. Sign in or reject it first."
            )
        if job.get("status") == "finished":
            return self._detail(job)
        settings = self.settings()
        if not settings["enabled"]:
            raise BrowserActionConflict("Browser actions are off.")
        active = self.jobs.count_active_jobs(
            str(job["user_id"]), kind=KIND, include_all=False
        )
        if active >= int(settings["max_browsers"]):
            raise BrowserActionConflict(
                f"This account already has the most browser actions running "
                f"({settings['max_browsers']})."
            )
        updated = self.jobs.resume_job(job_id, user_id, include_all=include_all)
        if updated is None:
            return None
        # A resumed job runs under a fresh money-guard job.
        owner_id = str(updated.get("user_id") or user_id)
        estimate = int((updated.get("meta") or {}).get("estimate_cents") or 1)
        guard = MoneyGuard(self.path)
        decision = guard.start(
            user_id=owner_id,
            kind="hosted_browser",
            label=f"Browser action resume: {updated.get('name') or 'Browser action'}",
            estimate_cents=estimate,
            service="Hosted browser",
        )
        if not decision.get("run"):
            self.jobs.request_stop(job_id, user_id, include_all=True)
            raise BrowserActionBlocked(decision)
        state = self._state(job_id, owner_id)
        state["money_job_id"] = decision.get("job_id")
        state["approved_final"] = False
        self._save_state(job_id, owner_id, state)
        if start:
            start_browser_action_thread(
                job_id,
                owner_id,
                self.path,
                driver_factory=driver_factory,
            )
        return self._detail(self.jobs.get_job(job_id, owner_id)) or updated

    # ------------------------------------------------------------- approve
    def approve_job(
        self,
        job_id: str,
        owner_id: str,
        *,
        inline: bool = False,
        driver_factory: Callable[[], Any] | None = None,
    ) -> dict[str, Any]:
        job = self.jobs.get_job(job_id, owner_id, include_all=True)
        if job is None or str(job.get("kind") or "") != KIND:
            raise LookupError("That browser action is not in the workspace.")
        if job.get("status") != "awaiting_owner":
            raise BrowserActionConflict("This job is not waiting for your OK.")
        if job.get("awaiting_kind") != "final_step":
            raise BrowserActionConflict(
                "This job is blocked on a page that needs sign in or a person. "
                "It cannot be approved."
            )
        owner_user = str(job.get("user_id") or owner_id)
        # Clear the wait and flag the final step for this one approved run.
        resumed = self.jobs.resume_job(job_id, owner_id, include_all=True)
        if resumed is None:  # pragma: no cover - the row was just read
            raise LookupError("That browser action is not in the workspace.")
        state = self._state(job_id, owner_user)
        state["approved_final"] = True
        self._save_state(job_id, owner_user, state)
        if inline:
            return run_browser_job(
                job_id,
                owner_user,
                self.path,
                driver_factory=driver_factory,
            ) or self._detail(self.jobs.get_job(job_id, owner_user)) or resumed
        start_browser_action_thread(
            job_id, owner_user, self.path, driver_factory=driver_factory
        )
        return self._detail(self.jobs.get_job(job_id, owner_user)) or resumed

    # -------------------------------------------------------------- reject
    def reject_job(
        self,
        job_id: str,
        owner_id: str,
    ) -> dict[str, Any]:
        job = self.jobs.get_job(job_id, owner_id, include_all=True)
        if job is None or str(job.get("kind") or "") != KIND:
            raise LookupError("That browser action is not in the workspace.")
        if job.get("status") in {"finished", "failed"}:
            raise BrowserActionConflict("This browser action already ended.")
        owner_user = str(job.get("user_id") or owner_id)
        _close_live_session(job_id)
        awaiting_kind = str(job.get("awaiting_kind") or "")
        state = self._state(job_id, owner_user)
        awaiting_kind = awaiting_kind or str(state.get("awaiting_kind") or "")
        host = _host_of(state.get("url")) or "the page"
        if awaiting_kind == "final_step":
            error = (
                f"Owner rejected the final step: {state.get('final_button') or 'final button'} "
                f"on {host}."
            )
            lesson = (
                f"Owner rejected the final step on {host}. Do not repeat the same "
                "final step without checking the page and the filled fields first."
            )
        elif awaiting_kind == "sign_in_needed":
            error = "Owner rejected the job: sign in is needed on the page."
            lesson = (
                f"Sign in to {host} before starting a browser action, or choose a "
                "page that does not need a login."
            )
        elif awaiting_kind == "captcha_needed":
            error = "Owner rejected the job: the page needs a captcha."
            lesson = (
                f"Avoid the captcha page on {host}. Solve it first or use another "
                "page for the next browser action."
            )
        elif awaiting_kind == "sensitive_field":
            error = "Owner rejected the job: it tried to fill a private field."
            lesson = (
                "Do not try to fill passwords, card numbers, CVV or 2FA codes. "
                "Sign in yourself or choose fields that are not private."
            )
        else:
            error = "Owner rejected the browser action."
            lesson = (
                f"Owner rejected the browser action on {host}. Check the plan and "
                "the page before trying again."
            )
        self._finish_money(owner_user, job_id, status="failed", error=error)
        # Mark the next pending step as stopped by the owner, then end the job.
        next_pending = next(
            (
                step
                for step in list(job.get("steps") or [])
                if step.get("status") != "done"
            ),
            None,
        )
        if next_pending is not None:
            try:
                self.jobs.mark_step_failed(
                    job_id,
                    owner_user,
                    index=int(next_pending.get("index") or 0),
                    error=error,
                )
            except Exception:  # noqa: BLE001 - ending the job is what matters
                pass
        ended = self.jobs.set_job_outcome(
            job_id, owner_id, status="failed", error=error, include_all=True
        )
        if ended is not None:
            self._record_run_log(
                ended,
                outcome="blocked",
                error=error,
                review=(
                    f"Owner rejected the browser action on {host}. "
                    f"{state.get('final_button') or 'The final step'} did not run."
                ),
                lesson=lesson,
                remember_lesson=True,
            )
        return self._detail(ended or self.jobs.get_job(job_id, owner_id, include_all=True)) or job

    # ----------------------------------------------------------- run log
    def _finish_money(
        self,
        user_id: str,
        job_id: str,
        *,
        status: str = "succeeded",
        error: str = "",
    ) -> None:
        try:
            state = self._state(job_id, user_id)
            money_job_id = state.get("money_job_id")
            if not money_job_id:
                return
            estimate = int(state.get("estimate_cents") or 0)
            guard = MoneyGuard(self.path)
            guard.finish(
                int(money_job_id),
                actual_cents=estimate if status == "succeeded" else 0,
                status=status,
                service="Hosted browser",
                error=error,
            )
        except Exception:  # noqa: BLE001 - money logging must not undo a job
            logger.exception("Could not finish the money guard row for %s.", job_id)

    def _record_run_log(
        self,
        job: dict[str, Any],
        *,
        outcome: str,
        error: str = "",
        review: str = "",
        lesson: str | None = None,
        remember_lesson: bool = True,
    ) -> None:
        try:
            from app.services.run_log import RunLogStore

            job_id = str(job.get("id") or "")
            user_id = str(job.get("user_id") or "")
            state = self._state(job_id, user_id)
            steps = [
                {
                    "index": int(step.get("index") or 0),
                    "key": str(step.get("key") or ""),
                    "title": str(step.get("title") or ""),
                    "status": str(step.get("status") or "pending"),
                    "summary": str(step.get("summary") or ""),
                    "error": str(step.get("error") or ""),
                }
                for step in list(job.get("steps") or [])
            ]
            estimate = state.get("estimate_cents")
            record = RunLogStore(self.path).record_run(
                user_id,
                KIND,
                outcome=outcome,
                job_ref=job_id,
                title=str(job.get("name") or "Browser action"),
                steps=steps,
                error=error,
                summary=review or error,
                review=review or None,
                lesson=lesson if remember_lesson else "",
                lesson_kind=KIND,
                cost_estimate_cents=int(estimate) if estimate is not None else None,
                cost_actual_cents=(
                    int(estimate) if outcome == "succeeded" and estimate is not None else 0
                ),
                review_model="",
            )
            if record is None:  # pragma: no cover - just a safety guard
                logger.warning("Run log entry was not saved for browser job %s.", job_id)
        except Exception:  # noqa: BLE001 - logging must not undo a job
            logger.exception("Could not write the run log for browser job %s.", job.get("id"))

    def _save_screenshot(
        self,
        user_id: str,
        job_id: str,
        label: str,
        content: bytes,
    ) -> dict[str, Any] | None:
        try:
            asset = ImageStore(self.path).save(
                user_id=user_id,
                prompt="Hosted browser action screenshot",
                content=bytes(content or b""),
                mime_type="image/png",
                section=f"{SCREENSHOT_SECTION}:{job_id}"[:80],
                alt_text=_one_line(label, 200),
                provider="browser",
            )
            return {
                "id": str(asset.get("id") or ""),
                "label": _one_line(label, 80),
                "url": f"/s/assets/{asset.get('id')}",
                "taken_at": _stamp(),
            }
        except Exception as exc:  # noqa: BLE001 - a screenshot fault stops the page
            logger.warning("Could not save a browser screenshot: %s", type(exc).__name__)
            return None

    # ------------------------------------------------------------- runner
    def _restore(
        self,
        session: Any,
        user_id: str,
        state: dict[str, Any],
    ) -> None:
        """Reopen the saved page and refill saved fields for a later step."""
        url = str(state.get("url") or "")
        if not url:
            return
        session.open(url)
        info = session.page_info()
        blocked = detect_blocked_page(info)
        if blocked is not None:
            raise BrowserBlockedError(*blocked)
        for field in list(state.get("filled_fields") or []):
            selector = str(field.get("selector") or "")
            if not selector:
                continue
            if field.get("secret"):
                value = BrowserSecretStore(self.path, self._secret).resolve(
                    user_id, str(field.get("secret_name") or "")
                )
                session.type(selector, value, label=str(field.get("label") or ""))
            else:
                session.type(
                    selector,
                    str(field.get("value") or ""),
                    label=str(field.get("label") or ""),
                )

    def _capture(
        self,
        user_id: str,
        job_id: str,
        state: dict[str, Any],
        session: Any,
        label: str,
    ) -> dict[str, Any] | None:
        if session is None:
            return None
        try:
            content = session.screenshot()
        except Exception:  # noqa: BLE001 - capture is a best effort
            return None
        entry = self._save_screenshot(user_id, job_id, label, content)
        if entry is not None:
            state.setdefault("screenshots", []).append(entry)
        return entry

    def _execute_step(
        self,
        step: dict[str, Any],
        *,
        user_id: str,
        job_id: str,
        state: dict[str, Any],
        session: Any,
    ) -> dict[str, Any]:
        action = str(step.get("action") or "")
        if action == "open":
            url = str(step.get("url") or "")
            if not self.site_allowed(url):
                raise BrowserActionError(
                    f"{_host_of(url) or 'That site'} is not on the allowed sites list."
                )
            session.open(url)
            info = session.page_info()
            state["url"] = str(info.get("url") or url)
            state["page_title"] = _one_line(info.get("title"), 160)
            blocked = detect_blocked_page(info)
            if blocked is not None:
                raise BrowserBlockedError(*blocked)
            return {
                "result": {
                    "url": state["url"],
                    "title": state["page_title"],
                    "chars": len(str(info.get("text") or "")),
                },
                "summary": f"Opened {state['page_title'] or _host_of(state['url'])}.",
            }
        if action == "read":
            info = session.page_info()
            state["url"] = str(info.get("url") or state.get("url") or "")
            state["page_title"] = _one_line(info.get("title"), 160)
            blocked = detect_blocked_page(info)
            if blocked is not None:
                raise BrowserBlockedError(*blocked)
            chars = len(str(info.get("text") or ""))
            return {
                "result": {"chars": chars},
                "summary": f"Read page text ({chars} chars).",
            }
        if action == "find":
            element = session.find(
                selector=str(step.get("selector") or ""),
                text=str(step.get("text") or ""),
            )
            info = session.page_info()
            blocked = detect_blocked_page(info)
            if blocked is not None:
                raise BrowserBlockedError(*blocked)
            return {
                "result": {
                    "found": True,
                    "name": _one_line((element or {}).get("name"), 80),
                    "tag": _one_line((element or {}).get("tag"), 40),
                    "label": _one_line((element or {}).get("text"), 100),
                },
                "summary": f"Found {step.get('label') or 'the element'}.",
            }
        if action == "type":
            secret = bool(step.get("secret") or step.get("secret_name"))
            value = (
                BrowserSecretStore(self.path, self._secret).resolve(
                    user_id, str(step.get("secret_name") or "")
                )
                if secret
                else str(step.get("value") or "")
            )
            label = _one_line(
                step.get("label") or step.get("name") or step.get("selector"), 80
            )
            session.type(
                str(step.get("selector") or ""), value, label=label
            )
            state["used_secret"] = bool(state.get("used_secret")) or secret
            state.setdefault("filled_fields", []).append(
                {
                    "index": len(state.get("filled_fields") or []),
                    "selector": _one_line(step.get("selector"), 240),
                    "label": label,
                    "value": "[hidden secret]" if secret else _one_line(value, 80),
                    "secret": secret,
                    "secret_name": _one_line(step.get("secret_name"), 120),
                }
            )
            info = session.page_info()
            blocked = detect_blocked_page(info)
            if blocked is not None:
                raise BrowserBlockedError(*blocked)
            return {
                "result": {
                    "filled": True,
                    "field": label,
                    "secret": secret,
                },
                "summary": (
                    f"Filled {label} from the encrypted secret store."
                    if secret
                    else f"Filled {label}."
                ),
            }
        if action == "click":
            label = _one_line(
                step.get("label") or step.get("text") or step.get("selector"), 80
            )
            session.click(
                selector=str(step.get("selector") or ""),
                text=str(step.get("text") or ""),
            )
            info = session.page_info()
            state["url"] = str(info.get("url") or state.get("url") or "")
            state["page_title"] = _one_line(info.get("title"), 160)
            blocked = detect_blocked_page(info)
            if blocked is not None:
                raise BrowserBlockedError(*blocked)
            return {
                "result": {"clicked": True, "label": label, "url": state["url"]},
                "summary": f"Clicked {label}.",
            }
        if action == "wait":
            session.wait_for(
                selector=str(step.get("selector") or ""),
                text=str(step.get("text") or ""),
                timeout_ms=int(step.get("timeout_ms") or BROWSER_TIMEOUT_MS),
            )
            info = session.page_info()
            blocked = detect_blocked_page(info)
            if blocked is not None:
                raise BrowserBlockedError(*blocked)
            return {
                "result": {"waited": True},
                "summary": f"Waited for {step.get('label') or step.get('selector') or step.get('text')}.",
            }
        if action == "screenshot":
            label = _one_line(step.get("label") or "Page screenshot", 80)
            entry = self._capture(user_id, job_id, state, session, label)
            return {
                "result": {
                    "screenshot": entry.get("url") if entry else "",
                    "label": label,
                },
                "summary": "Saved a screenshot." if entry else "Screenshot was not saved.",
            }
        if action == "close":
            session.close()
            return {"result": {"closed": True}, "summary": "Closed the browser."}
        raise BrowserActionError(f"Unsupported browser action: {action}")


# Module-level seam for tests and future background wiring.
_SESSION_FACTORY: Callable[[], Any] | None = None
_LIVE_SESSIONS: dict[str, Any] = {}
_LIVE_LOCK = threading.Lock()


def _new_session(driver_factory: Callable[[], Any] | None = None) -> Any:
    factory = driver_factory or _SESSION_FACTORY
    if factory is not None:
        return factory()
    return PlaywrightSession()


def _take_live_session(job_id: str) -> Any | None:
    with _LIVE_LOCK:
        return _LIVE_SESSIONS.pop(str(job_id), None)


def _keep_live_session(job_id: str, session: Any) -> None:
    with _LIVE_LOCK:
        old = _LIVE_SESSIONS.pop(str(job_id), None)
        _LIVE_SESSIONS[str(job_id)] = session
    if old is not None and old is not session:
        try:
            old.close()
        except Exception:  # noqa: BLE001
            pass


def _close_live_session(job_id: str) -> None:
    with _LIVE_LOCK:
        session = _LIVE_SESSIONS.pop(str(job_id), None)
    if session is not None:
        try:
            session.close()
        except Exception:  # noqa: BLE001
            pass


def run_browser_job(
    job_id: str,
    user_id: str,
    database_path: str | Path,
    *,
    worker_id: str | None = None,
    lease_token: str | None = None,
    driver_factory: Callable[[], Any] | None = None,
) -> dict[str, Any] | None:
    """Run unfinished browser steps under a long-job lease.

    Finished steps are skipped. A final submit/send/pay step stops the job as
    awaiting_owner. A login, captcha or private field stops it with a plain
    reason and a screenshot. Every ending writes one run-log row.
    """
    path = Path(database_path)
    store = BrowserActionStore(path)
    jobs = store.jobs
    token = lease_token or ""
    if not token:
        worker = worker_id or f"browser-{uuid4().hex[:10]}"
        claimed = jobs.claim_job(
            job_id,
            worker_id=worker,
            lease_seconds=LEASE_SECONDS,
            require_background=False,
        )
        if claimed is None:
            return store.get_job(job_id, user_id, include_all=True)
        token = str(claimed.get("_lease_token") or "")
    job = jobs.get_job(job_id, user_id)
    if job is None:
        jobs.release_lease(job_id, token)
        return None
    plan = store._plan(job_id, user_id)
    state = store._state(job_id, user_id)
    session: Any = _take_live_session(job_id)
    session_closed = False
    keep_session = False
    log: dict[str, Any] | None = None
    try:
        while True:
            job = jobs.get_job(job_id, user_id)
            if job is None:
                return None
            if job.get("status") != "running" or job.get("stop_requested"):
                if job.get("status") == "paused" and not job.get("awaiting_kind"):
                    log = {
                        "outcome": "stopped",
                        "error": "Stopped by the owner. Saved steps are kept.",
                        "review": "Stopped by the owner. Finished steps are kept.",
                        "remember_lesson": False,
                    }
                break
            next_step = next(
                (step for step in job["steps"] if step["status"] != "done"), None
            )
            if next_step is None:
                jobs.finish_job(job_id, user_id)
                store._finish_money(user_id, job_id, status="succeeded")
                final_job = jobs.get_job(job_id, user_id)
                log = {
                    "outcome": "succeeded",
                    "error": "",
                    "review": (
                        f"Finished the browser action on "
                        f"{_host_of(state.get('url')) or 'the page'}."
                    ),
                    "lesson": (
                        "A clear browser plan with a stop before the final step "
                        "finishes cleanly."
                    ),
                    "remember_lesson": True,
                }
                job = final_job or job
                break
            index = int(next_step["index"])
            plan_step = plan[index] if index < len(plan) else {}
            if not plan_step:
                jobs.mark_step_failed(
                    job_id,
                    user_id,
                    index=index,
                    error="The saved browser plan is missing this step.",
                )
                jobs.pause_job(
                    job_id,
                    user_id,
                    error="The saved browser plan is missing this step.",
                )
                store._finish_money(
                    user_id, job_id, status="failed", error="The saved browser plan is missing."
                )
                log = {
                    "outcome": "failed",
                    "error": "The saved browser plan is missing this step.",
                    "review": "The browser action stopped because its saved plan is missing.",
                    "lesson": "Start the browser action again so the full plan is saved.",
                    "remember_lesson": True,
                }
                break
            final_index = state.get("final_step_index")
            is_final = final_index is not None and index == int(final_index)
            approved_final = bool(state.get("approved_final"))
            if store.is_stop_step_for(plan_step) and not (is_final and approved_final):
                # Capture the page as it is before the final button and wait.
                if session is None and state.get("url"):
                    try:
                        session = _new_session(driver_factory)
                        store._restore(session, user_id, state)
                    except BrowserBlockedError as blocked:
                        store._capture(
                            user_id, job_id, state, session, "Blocked page"
                        )
                        state["awaiting_kind"] = blocked.kind
                        state["awaiting_summary"] = blocked.summary
                        state["plain_summary"] = blocked.summary
                        store._save_state(job_id, user_id, state)
                        jobs.mark_awaiting_owner(
                            job_id,
                            user_id,
                            kind=blocked.kind,
                            error=blocked.summary,
                        )
                        store._finish_money(
                            user_id, job_id, status="failed", error=blocked.summary
                        )
                        store._record_run_log(
                            jobs.get_job(job_id, user_id) or job,
                            outcome="blocked",
                            error=blocked.summary,
                            review=(
                                f"Blocked on {_host_of(state.get('url')) or 'the page'}: "
                                f"{blocked.summary}"
                            ),
                            lesson=store._block_lesson(blocked.kind, state.get("url")),
                            remember_lesson=True,
                        )
                        log = None
                        return store.get_job(job_id, user_id, include_all=True)
                    except Exception:  # noqa: BLE001 - still pause for the owner
                        session = None
                store._capture(
                    user_id, job_id, state, session, "Before final step"
                )
                label = store._final_button(plan_step, state)
                state["final_button"] = label
                state["awaiting_kind"] = "final_step"
                summary = (
                    f"Waiting for your OK on {_host_of(state.get('url')) or 'the page'}. "
                    f"Filled {len(state.get('filled_fields') or [])} "
                    f"{'field' if len(state.get('filled_fields') or []) == 1 else 'fields'}. "
                    f"The next button says: {label}."
                )
                state["awaiting_summary"] = summary
                state["plain_summary"] = summary
                store._save_state(job_id, user_id, state)
                jobs.mark_awaiting_owner(
                    job_id,
                    user_id,
                    kind="final_step",
                    error=summary,
                )
                # The run log entry is written when the job really ends:
                # success after approval, or blocked after an owner reject.
                keep_session = session is not None
                log = None
                return store.get_job(job_id, user_id, include_all=True)
            if store.is_sensitive_step_for(plan_step):
                if session is None and state.get("url"):
                    try:
                        session = _new_session(driver_factory)
                        store._restore(session, user_id, state)
                    except Exception:  # noqa: BLE001 - still keep the safety stop
                        pass
                store._capture(
                    user_id, job_id, state, session, "Blocked page"
                )
                summary = (
                    "Nexus will not type into a password, card number, CVV or 2FA "
                    "field. Fill that field yourself, then reject this job and start "
                    "again from the next page."
                )
                state["awaiting_kind"] = "sensitive_field"
                state["awaiting_summary"] = summary
                state["plain_summary"] = summary
                store._save_state(job_id, user_id, state)
                jobs.mark_awaiting_owner(
                    job_id, user_id, kind="sensitive_field", error=summary
                )
                store._finish_money(
                    user_id, job_id, status="failed", error=summary
                )
                store._record_run_log(
                    jobs.get_job(job_id, user_id) or job,
                    outcome="blocked",
                    error=summary,
                    review=(
                        f"Blocked on {_host_of(state.get('url')) or 'the page'}: "
                        "the step tried to fill a private field."
                    ),
                    lesson=store._block_lesson("sensitive_field", state.get("url")),
                    remember_lesson=True,
                )
                log = None
                return store.get_job(job_id, user_id, include_all=True)

            # Execute the step on a live session. mark_step_started needs the
            # internal step id, so a small direct helper marks it started.
            _mark_started(jobs, job_id, user_id, index)
            try:
                if session_closed:
                    session = None
                    session_closed = False
                if session is None:
                    session = _new_session(driver_factory)
                    if state.get("url") and plan_step.get("action") != "open":
                        store._restore(session, user_id, state)
                outcome = store._execute_step(
                    plan_step,
                    user_id=user_id,
                    job_id=job_id,
                    state=state,
                    session=session,
                )
                if plan_step.get("action") == "close":
                    session_closed = True
                    session = None
                if is_final and approved_final and session is not None:
                    store._capture(
                        user_id, job_id, state, session, "After final step"
                    )
                jobs.mark_step_done(
                    job_id,
                    user_id,
                    index=index,
                    result=outcome.get("result"),
                    summary=str(outcome.get("summary") or ""),
                )
                state["plain_summary"] = str(outcome.get("summary") or "")
                store._save_state(job_id, user_id, state)
                if is_final and approved_final:
                    state["approved_final"] = False
                    store._save_state(job_id, user_id, state)
            except BrowserBlockedError as blocked:
                store._capture(
                    user_id, job_id, state, session, "Blocked page"
                )
                state["awaiting_kind"] = blocked.kind
                state["awaiting_summary"] = blocked.summary
                state["plain_summary"] = blocked.summary
                store._save_state(job_id, user_id, state)
                jobs.mark_awaiting_owner(
                    job_id, user_id, kind=blocked.kind, error=blocked.summary
                )
                store._finish_money(
                    user_id, job_id, status="failed", error=blocked.summary
                )
                store._record_run_log(
                    jobs.get_job(job_id, user_id, include_all=True) or job,
                    outcome="blocked",
                    error=blocked.summary,
                    review=(
                        f"Blocked on {_host_of(state.get('url')) or 'the page'}: "
                        f"{blocked.summary}"
                    ),
                    lesson=store._block_lesson(blocked.kind, state.get("url")),
                    remember_lesson=True,
                )
                log = None
                return store.get_job(job_id, user_id, include_all=True)
            except Exception as exc:  # noqa: BLE001 - keep a plain reason
                plain = plain_error(exc)
                jobs.mark_step_failed(
                    job_id, user_id, index=index, error=plain
                )
                jobs.pause_job(job_id, user_id, error=plain)
                store._finish_money(user_id, job_id, status="failed", error=plain)
                store._record_run_log(
                    jobs.get_job(job_id, user_id, include_all=True) or job,
                    outcome="failed",
                    error=plain,
                    review=(
                        f"The browser action stopped on "
                        f"{_host_of(state.get('url')) or 'the page'}: {plain}"
                    ),
                    lesson=(
                        f"Read the failed browser step on "
                        f"{_host_of(state.get('url')) or 'the page'}, fix the cause, "
                        "then resume from the saved step."
                    ),
                    remember_lesson=True,
                )
                log = None
                return store.get_job(job_id, user_id, include_all=True)
        if log is not None:
            final = jobs.get_job(job_id, user_id, include_all=True) or job
            store._record_run_log(final, **log)
        return store.get_job(job_id, user_id, include_all=True)
    finally:
        if session is not None and not session_closed:
            if keep_session:
                _keep_live_session(job_id, session)
                session = None
            else:
                try:
                    session.close()
                except Exception:  # noqa: BLE001
                    pass
                session = None
        jobs.release_lease(job_id, token)


def _mark_started(jobs: LongJobStore, job_id: str, user_id: str, index: int) -> None:
    """Mark one long-job step started using the existing step row lookup."""
    from contextlib import closing as _closing

    from app.db import connect as _connect

    timestamp = _stamp()
    with _closing(_connect(jobs.path)) as connection:
        row = connection.execute(
            "SELECT id FROM long_job_steps WHERE job_id = ? AND user_id = ?"
            " AND step_index = ?",
            (job_id, user_id, int(index)),
        ).fetchone()
        if row is not None:
            connection.execute(
                "UPDATE long_job_steps SET started_at = COALESCE(started_at, ?),"
                " updated_at = ? WHERE id = ?",
                (timestamp, timestamp, int(row["id"])),
            )
            connection.execute(
                "UPDATE long_jobs SET last_step_at = ?, updated_at = ?"
                " WHERE id = ? AND user_id = ?",
                (timestamp, timestamp, job_id, user_id),
            )
            connection.commit()


# Small helper methods added to the store class after definition for clarity.
def _is_stop_step_for(self: BrowserActionStore, step: dict[str, Any]) -> bool:
    return is_stop_step(step)


def _is_sensitive_step_for(self: BrowserActionStore, step: dict[str, Any]) -> bool:
    return is_sensitive_step(step)


def _final_button(self: BrowserActionStore, step: dict[str, Any], state: dict[str, Any]) -> str:
    return _final_button_label(step) or _one_line(state.get("final_button"), 100) or "final button"


def _block_lesson(self: BrowserActionStore, kind: str, url: Any) -> str:
    host = _host_of(url) or "the page"
    if kind == "sign_in_needed":
        return (
            f"Sign in to {host} before starting a browser action, or choose a page "
            "that does not need a login."
        )
    if kind == "captcha_needed":
        return (
            f"The page on {host} asked for a captcha. Solve it before starting, "
            "or use another page for the next browser action."
        )
    if kind == "sensitive_field":
        return (
            "Do not try to fill passwords, card numbers, CVV or 2FA codes. "
            "Sign in yourself or choose fields that are not private."
        )
    return f"Read the blocked page on {host} before trying the same browser action again."


BrowserActionStore.is_stop_step_for = _is_stop_step_for  # type: ignore[attr-defined]
BrowserActionStore.is_sensitive_step_for = _is_sensitive_step_for  # type: ignore[attr-defined]
BrowserActionStore._final_button = _final_button  # type: ignore[attr-defined]
BrowserActionStore._block_lesson = _block_lesson  # type: ignore[attr-defined]


def start_browser_action_thread(
    job_id: str,
    user_id: str,
    database_path: str | Path,
    *,
    driver_factory: Callable[[], Any] | None = None,
) -> threading.Thread:
    """Run one browser action in a background thread, never in the request."""

    def run() -> None:
        try:
            run_browser_job(
                job_id,
                user_id,
                database_path,
                driver_factory=driver_factory,
            )
        except Exception:  # noqa: BLE001 - the job stays saved for a retry
            logger.exception("Browser action %s failed outside a step.", job_id)

    thread = threading.Thread(
        target=run,
        daemon=True,
        name=f"nexus-browser-{job_id[:8]}",
    )
    thread.start()
    return thread


__all__ = [
    "BrowserActionBlocked",
    "BrowserActionConflict",
    "BrowserActionError",
    "BrowserActionStore",
    "BrowserBlockedError",
    "BrowserSecretStore",
    "BrowserSensitivityError",
    "PlaywrightSession",
    "detect_blocked_page",
    "is_sensitive_step",
    "is_stop_step",
    "normalize_plan",
    "run_browser_job",
    "start_browser_action_thread",
]
