"""Nexus assistant: model slot, memory, tools, API keys and saved talks."""

from app.services.assistant.slot import (
    LocalSlot,
    ModelSlot,
    NexusRouteSlot,
    SlotError,
    SlotReply,
    build_slot_for_user,
    read_assistant_settings,
    slot_info,
    write_assistant_settings,
)
from app.services.assistant.api_keys import AssistantApiKeyStore
from app.services.assistant.store import AssistantStore
from app.services.assistant.brain import AssistantService, TOOL_DEFINITIONS

__all__ = [
    "AssistantApiKeyStore",
    "AssistantService",
    "AssistantStore",
    "LocalSlot",
    "ModelSlot",
    "NexusRouteSlot",
    "SlotError",
    "SlotReply",
    "TOOL_DEFINITIONS",
    "build_slot_for_user",
    "read_assistant_settings",
    "slot_info",
    "write_assistant_settings",
]
