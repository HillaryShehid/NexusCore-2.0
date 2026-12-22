"""Nexus knows who he is, and can read the full master plans on demand."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.auth import get_user_store
from app.api.built_sites import get_built_site_store
from app.api.chat import get_memory_store, get_store
from app.api.knowledge import get_knowledge_store
from app.api.research import get_research_note_store
from app.main import create_app
from app.personality import (
    CORE_RULES,
    DEFAULT_PERSONALITY,
    IDENTITY_PURPOSE,
)
from app.services.auth_store import UserStore
from app.services.built_site_store import BuiltSiteStore
from app.services.chat_store import ChatStore
from app.services.clock import clock_context
from app.services.knowledge_store import (
    KNOWLEDGE_DIR,
    KnowledgeStore,
    STATUS_SLUG,
    VISION_SLUG,
    select_sections,
    split_sections,
)
from app.services.memory_store import MemoryStore
from app.services.model_gateway import ModelGateway
from app.services.nexus_router import get_key_pool
from app.services.research_notes_store import ResearchNoteStore
from app.services.tool_run_store import ToolRunStore
from app.services.web_tools import TOOL_SCHEMAS, WebToolbox

FIXED_NOW = datetime(2026, 12, 15, 20, 5, tzinfo=timezone.utc)


class RecordingPool:
    def __init__(self, replies: list[str]) -> None:
        self.replies = list(replies)
        self.calls: list[dict] = []

    def has_keys(self) -> bool:
        return True

    def chat(self, messages, compress=True, tools=None):
        self.calls.append(
            {
                "messages": [dict(message) for message in messages],
                "compress": compress,
                "tools": tools,
            }
        )
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        return {"reply": reply, "provider": "test", "model": "test-model"}


def system_contents(call: dict) -> list[str]:
    return [
        str(message.get("content") or "")
        for message in call["messages"]
        if message.get("role") == "system"
    ]


def test_identity_block_is_short_and_keeps_existing_voice_rules() -> None:
    assert "Who you are and why you exist" in DEFAULT_PERSONALITY
    assert IDENTITY_PURPOSE in DEFAULT_PERSONALITY
    assert "You talk like a sharp friend" in DEFAULT_PERSONALITY
    assert "Money, health, safety, a broken thing, bad news" in DEFAULT_PERSONALITY
    assert "Never sell. No hype, no pitch voice." in DEFAULT_PERSONALITY
    assert len(IDENTITY_PURPOSE) < 2200
    for phrase in (
        "one shared brain with specialized roles",
        "Hilal Shahid owns you",
        "web-design business",
        "central operating system",
        "Built today:",
        "Not built yet:",
        "Never claim a missing ability",
        "read_my_vision",
    ):
        assert phrase in IDENTITY_PURPOSE
    for missing in (
        "incoming client email",
        "autonomous 15-minute business checks",
        "full research-to-build Builder pipeline",
        "phone 2FA",
        "camera vision",
    ):
        assert missing in IDENTITY_PURPOSE


def test_custom_voice_still_receives_the_identity_block() -> None:
    pool = RecordingPool(["ok"])
    gateway = ModelGateway(
        base_url="",
        api_key="",
        model="",
        key_router=pool,  # type: ignore[arg-type]
        system_prompt="You are Nova. You are terse.",
        clock_context=clock_context(FIXED_NOW, "America/Toronto"),
    )
    gateway.reply([{"role": "user", "content": "Hi"}], skip_examples=True)

    contents = system_contents(pool.calls[0])
    assert contents[0] == "You are Nova. You are terse."
    assert contents[1] == CORE_RULES
    assert contents[2] == IDENTITY_PURPOSE


@pytest.mark.anyio
async def test_normal_chat_sends_identity_block_and_offers_vision_tool(tmp_path) -> None:
    app = create_app([], auth_required=False)
    database = tmp_path / "identity-chat.db"
    app.state.database_path = str(database)
    app.state.auth_required = False
    users = UserStore(database)
    pool = RecordingPool(["I am Nexus."])
    app.dependency_overrides[get_store] = lambda: ChatStore(database)
    app.dependency_overrides[get_memory_store] = lambda: MemoryStore(database)
    app.dependency_overrides[get_user_store] = lambda: users
    app.dependency_overrides[get_key_pool] = lambda: pool
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.post(
                "/api/chat", json={"message": "Who are you and why do you exist?"}
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200, response.text
    first_call = pool.calls[0]
    contents = system_contents(first_call)
    assert any(IDENTITY_PURPOSE in content for content in contents)
    assert any("Who you are and why you exist" in content for content in contents)
    offered = {
        item["function"]["name"]
        for item in (first_call["tools"] or [])
        if isinstance(item, dict) and isinstance(item.get("function"), dict)
    }
    assert "read_my_vision" in offered
    assert any("read_my_vision" in content for content in contents)


@pytest.mark.anyio
async def test_research_and_builder_instances_receive_identity_block(tmp_path) -> None:
    app = create_app([], auth_required=False)
    database = tmp_path / "identity-specialized.db"
    app.state.database_path = str(database)
    app.state.auth_required = False
    users = UserStore(database)
    from tests.guide_fixture import decorate_with_guide

    html = decorate_with_guide(
        "<!DOCTYPE html><html lang=\"en\"><head><meta charset=\"utf-8\"><title>Test Site</title></head>"
        "<body><h1>Test Site</h1></body></html>"
    )
    pool = RecordingPool(
        [
            "A short research answer. https://example.com/source",
            html,
        ]
    )
    app.dependency_overrides[get_user_store] = lambda: users
    app.dependency_overrides[get_key_pool] = lambda: pool
    app.dependency_overrides[get_research_note_store] = lambda: ResearchNoteStore(database)
    app.dependency_overrides[get_built_site_store] = lambda: BuiltSiteStore(database)
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            research = await client.post(
                "/api/research/notes",
                json={"question": "What does this company do?"},
            )
            builder = await client.post(
                "/api/built-sites",
                json={"prompt": "Build a one-page site for a coffee shop"},
            )
    finally:
        app.dependency_overrides.clear()

    assert research.status_code == 201, research.text
    assert builder.status_code == 201, builder.text
    assert len(pool.calls) == 2
    for call in pool.calls:
        contents = system_contents(call)
        assert any(IDENTITY_PURPOSE in content for content in contents)
        assert any("Hilal Shahid owns you" in content for content in contents)

    # A custom voice still carries the identity block on a specialized role.
    users.set_personality("local-owner", "You are Nova. You are terse.")
    pool_custom = RecordingPool(["Custom voice research answer."])
    app.dependency_overrides[get_user_store] = lambda: users
    app.dependency_overrides[get_key_pool] = lambda: pool_custom
    app.dependency_overrides[get_research_note_store] = lambda: ResearchNoteStore(database)
    app.dependency_overrides[get_built_site_store] = lambda: BuiltSiteStore(database)
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            custom = await client.post(
                "/api/research/notes",
                json={"question": "What is your purpose?"},
            )
    finally:
        app.dependency_overrides.clear()

    assert custom.status_code == 201, custom.text
    custom_contents = system_contents(pool_custom.calls[0])
    assert custom_contents[0].startswith("You are Nova. You are terse.")
    assert IDENTITY_PURPOSE in custom_contents[0]


def test_knowledge_store_keeps_documents_per_account(tmp_path) -> None:
    database = tmp_path / "knowledge.db"
    store = KnowledgeStore(database)
    first = store.get_document("account-a", VISION_SLUG)
    second = store.get_document("account-b", STATUS_SLUG)
    assert first["title"] == "Nexus Master Vision"
    assert second["title"] == "Nexus Master Plan Status"
    assert "Core philosophy" in first["content"]
    assert "Order it makes sense in" in second["content"]

    with closing(sqlite3.connect(database)) as connection:
        rows = connection.execute(
            "SELECT user_id, slug FROM knowledge_entries ORDER BY user_id, slug"
        ).fetchall()
    assert rows == [
        ("account-a", STATUS_SLUG),
        ("account-a", VISION_SLUG),
        ("account-b", STATUS_SLUG),
        ("account-b", VISION_SLUG),
    ]


def test_knowledge_documents_keep_every_vision_section() -> None:
    source = (KNOWLEDGE_DIR / "nexus_master_vision.md").read_text(encoding="utf-8").strip()
    headings = [heading for heading, _ in split_sections(source)]
    for number in range(1, 26):
        assert any(heading.startswith(f"{number}. ") for heading in headings), number
    assert "Core philosophy" in headings

    for query in ("3", "section 3", "Section 3: Nexus Business", "What is Nexus Business?"):
        business = select_sections(source, query)
        assert len(business) == 1, query
        assert "Nexus Business" in business[0][1], query
        assert "Calling system" not in business[0][1], query
    by_title = select_sections(source, "temporary clones")
    assert len(by_title) == 1
    assert "Builder temporary clones" in by_title[0][1]
    philosophy = select_sections(source, "Core philosophy")
    assert any("intelligent operating system for the company" in body for _, body in philosophy)
    purpose = select_sections(source, "purpose")
    assert any("What Nexus is" in heading for heading, _ in purpose)
    assert any("Core philosophy" in heading for heading, _ in purpose)
    assert select_sections(source, "nonexistent-topic") == []


@pytest.mark.anyio
async def test_knowledge_api_returns_full_vision_and_status_for_owner(tmp_path) -> None:
    app = create_app([], auth_required=False)
    database = tmp_path / "knowledge-api.db"
    app.state.database_path = str(database)
    app.state.auth_required = False
    store = KnowledgeStore(database)
    app.dependency_overrides[get_knowledge_store] = lambda: store
    app.dependency_overrides[get_user_store] = lambda: UserStore(database)
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            listing = await client.get("/api/knowledge")
            vision = await client.get("/api/knowledge/vision")
            status = await client.get("/api/knowledge/status")
            missing = await client.get("/api/knowledge/nope")
    finally:
        app.dependency_overrides.clear()

    assert listing.status_code == 200, listing.text
    assert [item["slug"] for item in listing.json()] == [VISION_SLUG, STATUS_SLUG]
    assert vision.status_code == 200, vision.text
    vision_body = vision.json()
    expected_vision = (
        KNOWLEDGE_DIR / "nexus_master_vision.md"
    ).read_text(encoding="utf-8").strip()
    assert vision_body["content"] == expected_vision
    assert "## 25. Long-term vision" in vision_body["content"]
    assert "Goal: intelligent operating system for the company." in vision_body["content"]
    assert status.status_code == 200, status.text
    status_body = status.json()
    assert "Not built yet" in status_body["content"]
    assert "after this snapshot" in status_body["content"]
    assert "Updates after this snapshot" in status_body["content"]
    assert vision.headers.get("cache-control") == "no-store"
    assert missing.status_code == 404


@pytest.mark.anyio
async def test_knowledge_is_authenticated_and_seeded_for_each_account(tmp_path) -> None:
    app = create_app([], auth_required=True)
    app.state.setup_token = ""
    database = tmp_path / "knowledge-hoste.db"
    app.state.database_path = str(database)
    store = KnowledgeStore(database)
    users = UserStore(database)
    app.dependency_overrides[get_knowledge_store] = lambda: store
    app.dependency_overrides[get_user_store] = lambda: users
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as anonymous:
            denied = await anonymous.get("/api/knowledge/vision")

        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as first:
            created_first = await first.post(
                "/api/auth/signup",
                json={"email": "owner@example.com", "password": "a-good-password"},
            )
            first_doc = await first.get("/api/knowledge/vision")

        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as second:
            created_second = await second.post(
                "/api/auth/signup",
                json={"email": "second@example.com", "password": "a-good-password"},
            )
            second_doc = await second.get("/api/knowledge/vision")
    finally:
        app.dependency_overrides.clear()

    assert denied.status_code == 401
    assert created_first.status_code == 201, created_first.text
    assert created_second.status_code == 201, created_second.text
    assert first_doc.status_code == 200, first_doc.text
    assert second_doc.status_code == 200, second_doc.text
    assert "Core philosophy" in first_doc.json()["content"]
    assert "Core philosophy" in second_doc.json()["content"]
    with closing(sqlite3.connect(database)) as connection:
        rows = connection.execute(
            "SELECT user_id, COUNT(*) FROM knowledge_entries GROUP BY user_id"
        ).fetchall()
    assert len(rows) == 2
    assert all(count == 2 for _, count in rows)


def test_read_my_vision_tool_returns_full_document_and_sections(tmp_path) -> None:
    database = tmp_path / "vision-tool.db"
    knowledge = KnowledgeStore(database)
    runs = ToolRunStore(database)
    def make_box() -> WebToolbox:
        # Each request has its own per-reply context budget.
        return WebToolbox(
            user_id="local-owner",
            conversation_id="vision-conv",
            run_store=runs,
            knowledge_store=knowledge,
            clock=lambda: FIXED_NOW,
        )

    full = make_box().execute("read_my_vision", {})
    expected_vision = (
        KNOWLEDGE_DIR / "nexus_master_vision.md"
    ).read_text(encoding="utf-8").strip()
    assert full.ok is True
    assert expected_vision in full.content
    assert "Goal: intelligent operating system for the company." in full.content
    assert "truncated" not in full.detail

    section = make_box().execute("read_my_vision", {"document": "vision", "section": "3"})
    assert section.ok is True
    assert "## 3. Nexus Business" in section.content
    assert "## 4. Calling system" not in section.content
    assert "15-minute autonomous check" in section.content

    status = make_box().execute(
        "read_my_vision", {"document": "status", "section": "Not built yet"}
    )
    assert status.ok is True
    assert "Not built yet" in status.content
    assert "Email draft and approve" in status.content
    assert "Learning loop" in status.content

    missing = make_box().execute(
        "read_my_vision", {"document": "vision", "section": "nonexistent-topic"}
    )
    assert missing.ok is False
    assert "Available sections" in missing.content
    assert "1. What Nexus is" in missing.content

    logs = runs.recent("local-owner")
    assert len(logs) == 4
    assert all(row["tool"] == "read_my_vision" for row in logs)
    assert any(row["query"] == "vision 3" for row in logs)
    assert all(len(row["query"]) <= 300 for row in logs)


def test_model_can_call_read_my_vision_inside_the_tool_loop(tmp_path) -> None:
    database = tmp_path / "vision-loop.db"
    knowledge = KnowledgeStore(database)
    runs = ToolRunStore(database)
    box = WebToolbox(
        user_id="local-owner",
        conversation_id="vision-loop-conv",
        run_store=runs,
        knowledge_store=knowledge,
        clock=lambda: FIXED_NOW,
    )

    class ScriptedPool:
        def __init__(self) -> None:
            self.script = [
                {
                    "reply": "",
                    "tool_calls": [
                        {
                            "id": "vision_1",
                            "type": "function",
                            "function": {
                                "name": "read_my_vision",
                                "arguments": json.dumps({"section": "1"}),
                            },
                        }
                    ],
                },
                {"reply": "I am Nexus, one shared brain with specialized roles."},
            ]
            self.calls: list[dict] = []

        def has_keys(self) -> bool:
            return True

        def chat(self, messages, compress=True, tools=None):
            self.calls.append(
                {"messages": [dict(message) for message in messages], "tools": tools}
            )
            return self.script.pop(0)

    pool = ScriptedPool()
    gateway = ModelGateway(
        base_url="",
        api_key="",
        model="",
        key_router=pool,  # type: ignore[arg-type]
        clock_context=clock_context(FIXED_NOW, "America/Toronto"),
    )
    reply = gateway.reply_with_tools(
        [{"role": "user", "content": "What is your purpose?"}], toolbox=box
    )
    assert reply.source == "model"
    assert "one shared brain" in reply.text
    second_messages = pool.calls[1]["messages"]
    tool_messages = [message for message in second_messages if message.get("role") == "tool"]
    assert len(tool_messages) == 1
    assert "## 1. What Nexus is" in tool_messages[0]["content"]
    assert "one shared brain" in tool_messages[0]["content"]
    assert runs.recent("local-owner")[0]["tool"] == "read_my_vision"


def test_vision_tool_is_offered_in_the_tool_schemas() -> None:
    names = {
        item["function"]["name"]
        for item in TOOL_SCHEMAS
        if isinstance(item.get("function"), dict)
    }
    assert names == {"web_search", "read_url", "read_my_vision", "generate_image"}
