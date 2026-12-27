"""Plugin catalog and per-account switches mapped to real Nexus abilities."""

from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import HTTPException

from app.db import connect, initialize

# Each plugin maps to a real existing Nexus feature. Switching one off blocks
# its API surface; it never fakes a capability that does not exist.
PLUGIN_DEFS: tuple[dict[str, Any], ...] = (
    {
        "id": "best_self",
        "label": "Best Self mode",
        "description": "Switch the chat persona and run background goals as your best self.",
        "abilities": ["Best Self chat prompt", "Best Self goal runner"],
        "surface": "/personal",
        "core": False,
        "default_enabled": True,
    },
    {
        "id": "study",
        "label": "Study Mode",
        "description": "Explain material, quiz, draw diagrams and save stuck points.",
        "abilities": ["Study sessions", "Stuck points by Python lesson"],
        "surface": "/study",
        "core": False,
        "default_enabled": True,
    },
    {
        "id": "brand_kits",
        "label": "Brand kit",
        "description": "One sentence makes a name, logo, handles, posts, mockups and a Builder site.",
        "abilities": ["Brand model plan", "Pollinations images", "Builder site"],
        "surface": "/brand",
        "core": False,
        "default_enabled": True,
    },
    {
        "id": "research",
        "label": "Research notes",
        "description": "Ask a question and save the real model answer with its sources.",
        "abilities": ["/api/research", "Research notes"],
        "surface": "/research",
        "core": False,
        "default_enabled": True,
    },
    {
        "id": "builder",
        "label": "Builder",
        "description": "Build and revise live sites and apps, with the design skill pack and guide check.",
        "abilities": ["Built sites", "Design skill pack", "Live 3D guide check"],
        "surface": "/builder",
        "core": False,
        "default_enabled": True,
    },
    {
        "id": "reels",
        "label": "Reels",
        "description": "Create reel jobs from a topic or script and track their stages.",
        "abilities": ["Reel jobs", "Reel uploads"],
        "surface": "/personal",
        "core": False,
        "default_enabled": True,
    },
    {
        "id": "image_generation",
        "label": "Image generation",
        "description": "Keyless image generation through Pollinations, then AI Horde.",
        "abilities": ["generate_image", "Stored image assets"],
        "surface": "/assistant",
        "core": False,
        "default_enabled": True,
    },
    {
        "id": "browser_actions",
        "label": "Browser actions",
        "description": "Run real headless browser steps on the server when Playwright Chromium is installed.",
        "abilities": ["Playwright session", "Browser action jobs"],
        "surface": "/assistant",
        "core": False,
        "default_enabled": True,
    },
    {
        "id": "phone_bot",
        "label": "Phone bot (SMS)",
        "description": "Text the linked phone number. Replies use the same memory and chat prompt through Twilio SMS.",
        "abilities": ["Inbound SMS webhook", "Same memory and persona", "Chat transcript saved"],
        "surface": "/plugins",
        "core": False,
        "default_enabled": True,
    },
    {
        "id": "memory",
        "label": "Memory",
        "description": "Store and recall real facts from your account across chat and tools.",
        "abilities": ["Memory store", "Chat recall"],
        "surface": "/",
        "core": True,
        "default_enabled": True,
    },
    {
        "id": "chat",
        "label": "Nexus chat",
        "description": "Core conversation surface. Always on.",
        "abilities": ["/api/chat", "Conversations"],
        "surface": "/",
        "core": True,
        "default_enabled": True,
    },
)

PLUGIN_BY_ID = {item["id"]: item for item in PLUGIN_DEFS}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class PluginStore:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        initialize(self.path)

    def overrides(self, user_id: str) -> dict[str, bool]:
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT plugin_id, enabled FROM plugin_settings WHERE user_id = ?",
                (user_id,),
            ).fetchall()
        return {str(row["plugin_id"]): bool(row["enabled"]) for row in rows}

    def is_enabled(self, user_id: str, plugin_id: str) -> bool:
        definition = PLUGIN_BY_ID.get(plugin_id)
        if definition is None:
            return False
        if definition["core"]:
            return True
        return self.overrides(user_id).get(plugin_id, bool(definition["default_enabled"]))

    def set_enabled(self, user_id: str, plugin_id: str, enabled: bool) -> dict[str, Any]:
        definition = PLUGIN_BY_ID.get(plugin_id)
        if definition is None:
            raise LookupError("Plugin not found.")
        if definition["core"]:
            raise ValueError("Core plugins cannot be switched off.")
        now = _now()
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO plugin_settings (user_id, plugin_id, enabled, updated_at)"
                " VALUES (?, ?, ?, ?)"
                " ON CONFLICT(user_id, plugin_id) DO UPDATE SET enabled = excluded.enabled,"
                " updated_at = excluded.updated_at",
                (user_id, plugin_id, 1 if enabled else 0, now),
            )
            connection.commit()
        return self.plugin_view(user_id, plugin_id)  # type: ignore[return-value]

    def _status(self, plugin_id: str) -> dict[str, Any]:
        if plugin_id == "phone_bot":
            from app.services import sms_provider

            state = sms_provider.provider_state()
            return {
                "ready": bool(state.get("connected")),
                "detail": str(state.get("message") or ""),
                "missing": list(state.get("missing") or []),
            }
        if plugin_id == "browser_actions":
            from app.services.design_skill import browser_status

            status = browser_status()
            return {
                "ready": bool(status.get("available")),
                "detail": (
                    "Headless Chromium is ready."
                    if status.get("available")
                    else str(status.get("reason") or "Playwright is not installed.")
                ),
                "missing": [] if status.get("available") else ["playwright + chromium"],
            }
        if plugin_id == "image_generation":
            return {
                "ready": True,
                "detail": "Pollinations is keyless; AI Horde is the fallback. No key needed.",
                "missing": [],
            }
        if plugin_id == "memory":
            return {"ready": True, "detail": "Stored per account in Turso/SQLite.", "missing": []}
        return {"ready": True, "detail": "Wired to the existing Nexus API.", "missing": []}

    def plugin_view(self, user_id: str, plugin_id: str) -> dict[str, Any] | None:
        definition = PLUGIN_BY_ID.get(plugin_id)
        if definition is None:
            return None
        overrides = self.overrides(user_id)
        enabled = True if definition["core"] else overrides.get(
            plugin_id, bool(definition["default_enabled"])
        )
        return {
            **definition,
            "enabled": bool(enabled),
            "status": self._status(plugin_id),
        }

    def list_plugins(self, user_id: str) -> list[dict[str, Any]]:
        return [
            self.plugin_view(user_id, str(item["id"])) or {} for item in PLUGIN_DEFS
        ]


def ensure_plugin_enabled(path: str | Path, user_id: str, plugin_id: str) -> None:
    if not PluginStore(path).is_enabled(user_id, plugin_id):
        label = PLUGIN_BY_ID.get(plugin_id, {}).get("label", plugin_id)
        raise HTTPException(
            status_code=403,
            detail=f"The {label} plugin is switched off. Turn it on in Plugins.",
        )


__all__ = [
    "PLUGIN_BY_ID",
    "PLUGIN_DEFS",
    "PluginStore",
    "ensure_plugin_enabled",
]
