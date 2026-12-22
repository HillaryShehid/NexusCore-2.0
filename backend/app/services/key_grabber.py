"""One-click free key grabbing with a clipboard watcher.

`grab_free_keys()` opens the five free key pages, then watches the clipboard for
five minutes. A copied value is accepted only when the whole string matches a
provider prefix exactly and the provider accepts it on a live check. Nothing is
saved before that check passes, and the key is never printed or logged.

Clipboard access uses the first backend that works: pyperclip, tkinter, then the
usual desktop commands. A headless machine reports that it has no clipboard
instead of pretending to watch.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import time
import webbrowser
from collections.abc import Callable
from typing import Any

import httpx

KEY_PORTALS: list[tuple[str, str, str]] = [
    ("gemini", "Google AI Studio", "https://aistudio.google.com/apikey"),
    ("groq", "Groq", "https://console.groq.com/keys"),
    ("cerebras", "Cerebras", "https://cloud.cerebras.ai/"),
    ("mistral", "Mistral", "https://console.mistral.ai/api-keys"),
    ("openrouter", "OpenRouter", "https://openrouter.ai/keys"),
]

# A whole copied string must match. Mistral keys have no prefix, so they are
# opened on the page but never guessed from the clipboard.
KEY_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("gemini", re.compile(r"^AIza[0-9A-Za-z_\-]{30,60}$")),
    ("gemini", re.compile(r"^AQ\.[0-9A-Za-z_\-.]{20,200}$")),
    ("groq", re.compile(r"^gsk_[0-9A-Za-z]{20,}$")),
    ("cerebras", re.compile(r"^csk-[0-9A-Za-z_\-]{20,}$")),
    ("openrouter", re.compile(r"^sk-or-v1-[0-9a-fA-F]{20,}$")),
]

PROBE_URLS = {
    "gemini": "https://generativelanguage.googleapis.com/v1beta/models",
    "groq": "https://api.groq.com/openai/v1/models",
    "cerebras": "https://api.cerebras.ai/v1/models",
    "openrouter": "https://openrouter.ai/api/v1/key",
}

Clipboard = Callable[[], tuple[str | None, str | None]]
Notifier = Callable[[str], None]


def detect_provider(value: str) -> str | None:
    text = (value or "").strip()
    if not text or len(text) > 200 or any(character.isspace() for character in text):
        return None
    for provider, pattern in KEY_PATTERNS:
        if pattern.match(text):
            return provider
    return None


def provider_name(provider: str) -> str:
    return {
        "gemini": "Google Gemini",
        "groq": "Groq",
        "cerebras": "Cerebras",
        "openrouter": "OpenRouter",
        "mistral": "Mistral",
    }.get(provider, provider.title())


def read_clipboard() -> tuple[str | None, str | None]:
    """Return (text, error). The first working backend wins."""
    try:
        import pyperclip  # type: ignore[import-not-found]

        return str(pyperclip.paste()), None
    except Exception:  # noqa: BLE001 - any clipboard failure moves to the next
        pass

    try:
        import tkinter

        root = tkinter.Tk()
        root.withdraw()
        try:
            return str(root.clipboard_get()), None
        finally:
            root.destroy()
    except Exception:  # noqa: BLE001 - no display or no Tk
        pass

    commands = [
        ["wl-paste", "--no-newline"],
        ["xclip", "-selection", "clipboard", "-o"],
        ["xsel", "--clipboard", "--output"],
        ["pbpaste"],
    ]
    for command in commands:
        if shutil.which(command[0]) is None:
            continue
        try:
            result = subprocess.run(command, capture_output=True, text=True, timeout=5)
        except (OSError, subprocess.SubprocessError):
            continue
        if result.returncode == 0:
            return result.stdout, None

    return None, (
        "No clipboard reader is available. Install pyperclip "
        "(python -m pip install pyperclip) or use a desktop session."
    )


def open_key_portals(opener: Callable[[str], bool] = webbrowser.open) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for provider, name, url in KEY_PORTALS:
        try:
            opened = bool(opener(url))
        except Exception:  # noqa: BLE001 - a missing browser is not a crash
            opened = False
        results.append(
            {
                "provider": provider,
                "name": name,
                "url": url,
                "opened": opened,
            }
        )
    return results


def probe_key(provider: str, api_key: str, timeout: float = 15.0) -> tuple[bool, str | None]:
    """Ask the provider whether the key works. Never returns the key."""
    url = PROBE_URLS.get(provider)
    if not url:
        return False, "That provider has no live check."
    headers = {"Authorization": f"Bearer {api_key}"}
    params = None
    if provider == "gemini":
        headers = {"x-goog-api-key": api_key}

    try:
        response = httpx.get(url, headers=headers, params=params, timeout=timeout)
    except httpx.TimeoutException:
        return False, f"{provider_name(provider)} did not answer in time."
    except httpx.HTTPError as exc:
        return False, f"Could not reach {provider_name(provider)} ({exc.__class__.__name__})."

    if response.status_code in (401, 403):
        return False, f"{provider_name(provider)} rejected the key."
    if response.status_code == 429:
        return False, f"{provider_name(provider)} is rate limiting. Try again later."
    if response.status_code >= 400:
        return False, f"{provider_name(provider)} returned {response.status_code}."
    return True, None


def watch_and_capture(
    router: Any,
    *,
    duration_seconds: float = 300,
    clipboard: Clipboard = read_clipboard,
    notify: Notifier = print,
    opener: Callable[[str], bool] = webbrowser.open,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    open_portals: bool = True,
    poll_seconds: float = 0.75,
) -> dict[str, Any]:
    """Open the key pages and save each verified key copied during the window."""
    duration_seconds = max(1.0, min(float(duration_seconds), 900.0))
    portals = open_key_portals(opener) if open_portals else []
    captured: list[dict[str, str]] = []
    skipped: list[str] = []
    errors: list[str] = []
    seen: set[str] = set()

    notify(
        f"Watching the clipboard for {int(duration_seconds // 60)} min. "
        "Open a page, copy a key, and Nexus saves it after a live check."
    )

    deadline = clock() + duration_seconds
    clipboard_error: str | None = None
    while clock() < deadline:
        sampled = clipboard()
        if isinstance(sampled, tuple):
            text, clipboard_error = sampled
        else:
            text, clipboard_error = sampled, None
        value = (text or "").strip()
        if value and value not in seen:
            seen.add(value)
            provider = detect_provider(value)
            if provider is not None:
                ok, reason = probe_key(provider, value)
                if ok:
                    try:
                        entry = router.add_key(
                            f"{provider_name(provider)} (grabbed)",
                            provider,
                            value,
                            record_undo=True,
                        )
                    except ValueError as exc:
                        skipped.append(str(exc))
                    else:
                        captured.append(
                            {
                                "provider": provider,
                                "name": provider_name(provider),
                                "masked_key": entry["masked_key"],
                            }
                        )
                        notify(
                            f"Captured & verified new {provider_name(provider)} key!"
                        )
                else:
                    errors.append(reason or "The provider rejected that key.")
        sleep(max(0.05, poll_seconds))

    if clipboard_error:
        errors.append(clipboard_error)
    if not any(key.get("opened") for key in portals) and portals:
        errors.append(
            "No browser opened on this machine. The key pages are listed above; "
            "the clipboard watcher still ran."
        )

    return {
        "portals": portals,
        "captured": captured,
        "skipped": skipped,
        "errors": errors,
        "seconds": int(duration_seconds),
    }
