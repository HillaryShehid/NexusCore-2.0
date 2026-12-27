"""Memory brain returns only real account rows and truthful counts."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.api.auth import AuthUser, get_current_user
from app.core.config import settings
from app.db import LOCAL_USER_ID, connect
from app.main import create_app
from app.services.auth_store import UserStore
from app.services.chat_store import ChatStore
from app.services.memory_store import MemoryStore
from app.services.personal_store import PersonalStore
from app.services.quote_intake import resolve_owner_user_id
from app.services.research_notes_store import ResearchNoteStore
from app.services.run_log import RunLessonStore


def test_memory_brain_reads_real_rows_and_scopes_by_account(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("NEXUS_BEST_SELF_GOALS", "0")
    monkeypatch.setenv("NEXUS_SWARM_SCHEDULER", "0")
    database = tmp_path / "brain.db"
    app = create_app([], auth_required=False)
    app.state.setup_token = ""
    app.state.database_path = str(database)
    monkeypatch.setattr(settings, "database_path", str(database))
    UserStore(database)
    owner = resolve_owner_user_id(database)
    other = "friend-account"

    chat = ChatStore(database)
    conversation_id = chat.create_conversation("Bakery launch", user_id=owner)
    chat.add_message(conversation_id, "user", "Build a bakery site", user_id=owner)
    chat.add_message(conversation_id, "assistant", "Plan ready.", user_id=owner)
    other_conversation = chat.create_conversation("Friend chat", user_id=other)
    chat.add_message(other_conversation, "user", "Private friend text", user_id=other)
    PersonalStore(database).create_note(title="Launch checklist", body="Check hours.", user_id=owner)
    ResearchNoteStore(database).add_note(
        owner, "What makes a bakery site useful?", "Hours and location.", []
    )
    RunLessonStore(database).remember(owner, "goal", "Check hours before launch.")
    muted = RunLessonStore(database).remember(owner, "goal", "Muted lesson.")
    RunLessonStore(database).set_lesson_muted(muted["id"], True)
    MemoryStore(database).remember("My next niche is bakeries.", user_id=owner)
    with connect(database) as connection:
        connection.execute(
            "INSERT INTO goals (id, user_id, title, created_at, updated_at)"
            " VALUES ('g1', ?, 'First client', '2026-01-01T00:00:00+00:00',"
            " '2026-01-01T00:00:00+00:00')",
            (owner,),
        )
        connection.execute(
            "INSERT INTO long_jobs (id, user_id, kind, name, status, created_at, updated_at)"
            " VALUES ('j1', ?, 'site_build', 'Bakery site job', 'running',"
            " '2026-01-02T00:00:00+00:00', '2026-01-02T00:00:00+00:00')",
            (owner,),
        )

    app.dependency_overrides[get_current_user] = lambda: AuthUser(
        id=LOCAL_USER_ID, display_name="Hilal Shahid", is_admin=True, local=True
    )
    with TestClient(app) as client:
        response = client.get("/api/memory-brain")
        assert response.status_code == 200, response.text
        data = response.json()

    assert data["counts"] == {
        "chats": 2,
        "jobs": 1,
        "lessons": 1,
        "files": 2,
        "goals": 1,
    }
    assert data["total_items"] == 7
    assert data["shown_items"] == 7
    assert data["truncated"] is False
    kinds = {item["kind"] for item in data["items"]}
    assert kinds == {"chats", "jobs", "lessons", "files", "goals"}
    texts = " ".join(
        f"{item['title']} {item['detail']}" for item in data["items"]
    )
    assert "Bakery launch" in texts
    assert "Bakery site job" in texts
    assert "Check hours before launch." in texts
    assert "Muted lesson." not in texts
    assert "Private friend text" not in texts
    assert all(item["dot_id"] and item["route"] for item in data["items"])

    # An account with no rows gets an empty cloud and zero counts, not demo data.
    app.dependency_overrides[get_current_user] = lambda: AuthUser(
        id="empty-account", display_name="New Friend", is_admin=False
    )
    with TestClient(app) as client:
        empty = client.get("/api/memory-brain").json()
    assert empty["items"] == []
    assert empty["total_items"] == 0
    assert all(value == 0 for value in empty["counts"].values())
