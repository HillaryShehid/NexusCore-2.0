"""Study Mode: real model JSON, files, stuck points tied to Python lessons."""

from __future__ import annotations

import base64
import json

from fastapi.testclient import TestClient

from app.api.auth import AuthUser, get_current_user
from app.api.chat import get_gateway
from app.core.config import settings
from app.db import LOCAL_USER_ID
from app.main import create_app
from app.services.auth_store import UserStore
from app.services.model_gateway import ModelReply


def _study_json() -> str:
    return json.dumps(
        {
            "title": "Python loops",
            "steps": [
                {"title": "What a loop is", "explanation": "A loop repeats a block of code."},
                {"title": "for loop", "explanation": "A for loop walks through items in order."},
                {"title": "while loop", "explanation": "A while loop repeats until a condition is false."},
            ],
            "terms": [
                {"term": "iterable", "definition": "An object you can walk through item by item."},
                {"term": "condition", "definition": "An expression that is true or false."},
            ],
            "diagram": {
                "title": "Loop flow",
                "nodes": [{"label": "Start"}, {"label": "Check condition"}, {"label": "Run body"}],
                "edges": [["Start", "Check condition"], ["Check condition", "Run body"]],
            },
            "quiz": [
                {
                    "question": "Which loop repeats while a condition is true?",
                    "options": ["for", "while", "def", "import"],
                    "answer_index": 1,
                    "why": "A while loop checks its condition before each pass.",
                }
            ],
        }
    )


class FakeGateway:
    def __init__(self, text: str = "") -> None:
        self.text = text or _study_json()
        self.calls: list[dict] = []

    def reply(self, history, *, context=None, image=None, skip_examples=False):
        self.calls.append(
            {"history": list(history), "context": context, "image": image, "skip_examples": skip_examples}
        )
        return ModelReply(
            text=self.text,
            source="model",
            routing={"provider": "test-provider", "model": "test-model"},
        )


def _client(tmp_path, monkeypatch, gateway: FakeGateway):
    monkeypatch.setenv("NEXUS_BEST_SELF_GOALS", "0")
    monkeypatch.setenv("NEXUS_SWARM_SCHEDULER", "0")
    database = tmp_path / "study.db"
    app = create_app([], auth_required=False)
    app.state.setup_token = ""
    app.state.database_path = str(database)
    monkeypatch.setattr(settings, "database_path", str(database))
    UserStore(database)
    app.dependency_overrides[get_gateway] = lambda: gateway
    app.dependency_overrides[get_current_user] = lambda: AuthUser(
        id=LOCAL_USER_ID, display_name="Hilal Shahid", is_admin=True, local=True
    )
    return app, database


def test_study_session_explains_defines_diagrams_quizzes_and_saves_stuck(tmp_path, monkeypatch) -> None:
    gateway = FakeGateway()
    app, database = _client(tmp_path, monkeypatch, gateway)
    with TestClient(app) as client:
        created = client.post(
            "/api/study/sessions",
            json={"material": "Python loops repeat code.", "lesson_key": "Python Basics"},
        )
        assert created.status_code == 201, created.text
        session = created.json()
        assert session["title"] == "Python loops"
        assert session["lesson_key"] == "python-basics"
        assert len(session["steps"]) == 3
        assert session["terms"][0]["term"] == "iterable"
        assert session["diagram"]["edges"] == [["Start", "Check condition"], ["Check condition", "Run body"]]
        assert session["quiz"][0]["answer_index"] == 1
        assert session["model_source"] == "model"
        assert gateway.calls[0]["skip_examples"] is True
        assert "Study material (text)" in gateway.calls[0]["history"][0]["content"]

        stuck = client.post(
            f"/api/study/sessions/{session['id']}/stuck",
            json={"step_index": 1, "topic": "for vs while", "note": "I mixed up when each one stops."},
        )
        assert stuck.status_code == 200, stuck.text
        assert stuck.json()["stuck_open"] == 1
        stuck_id = stuck.json()["stuck"]["id"]

        # Asking again on the same open point does not create a duplicate row.
        again = client.post(
            f"/api/study/sessions/{session['id']}/stuck",
            json={"step_index": 1, "topic": "for vs while", "note": "Still unclear."},
        )
        assert again.json()["stuck"]["id"] == stuck_id

        detail = client.get(f"/api/study/sessions/{session['id']}").json()
        assert len(detail["stuck"]) == 1 and detail["stuck_open"] == 1
        assert detail["stuck"][0]["lesson_key"] == "python-basics"

        listed = client.get("/api/study/sessions").json()
        assert listed["count"] == 1
        assert listed["items"][0]["stuck_open"] == 1
        lessons = listed["lessons"]
        assert lessons[0]["lesson_key"] == "python-basics"
        assert lessons[0]["stuck_open"] == 1 and lessons[0]["sessions"] == 1

        # Another account cannot read this session or its stuck point.
        app.dependency_overrides[get_current_user] = lambda: AuthUser(
            id="other-friend", display_name="Friend", is_admin=False
        )
        assert client.get(f"/api/study/sessions/{session['id']}").status_code == 404
        resolved_other = client.patch(f"/api/study/stuck/{stuck_id}", json={"resolved": True})
        assert resolved_other.status_code == 404

        app.dependency_overrides[get_current_user] = lambda: AuthUser(
            id=LOCAL_USER_ID, display_name="Hilal Shahid", is_admin=True, local=True
        )
        resolved = client.patch(f"/api/study/stuck/{stuck_id}", json={"resolved": True})
        assert resolved.status_code == 200 and resolved.json()["stuck"]["resolved"] is True
        assert client.get("/api/study/sessions").json()["lessons"][0]["stuck_open"] == 0


def test_study_accepts_real_file_text_and_image_vision(tmp_path, monkeypatch) -> None:
    gateway = FakeGateway()
    app, _database = _client(tmp_path, monkeypatch, gateway)
    document = "data:text/plain;base64," + base64.b64encode(
        b"Functions group code under one name. def name(): starts a function."
    ).decode()
    image = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
    with TestClient(app) as client:
        file_session = client.post(
            "/api/study/sessions",
            json={"document": document, "document_name": "functions.txt", "lesson_key": "python-functions"},
        )
        assert file_session.status_code == 201, file_session.text
        assert file_session.json()["source_kind"] == "file"
        assert file_session.json()["source_name"] == "functions.txt"
        assert "Functions group code under one name." in gateway.calls[-1]["history"][0]["content"]

        image_session = client.post(
            "/api/study/sessions",
            json={"image": image, "image_name": "board.png", "lesson_key": "python-functions"},
        )
        assert image_session.status_code == 201, image_session.text
        assert image_session.json()["source_kind"] == "image"
        assert gateway.calls[-1]["image"] == image

        empty = client.post("/api/study/sessions", json={"material": "  "})
        assert empty.status_code == 422


def test_study_invalid_model_reply_is_reported_not_saved(tmp_path, monkeypatch) -> None:
    gateway = FakeGateway(text="not json at all")
    app, _database = _client(tmp_path, monkeypatch, gateway)
    with TestClient(app) as client:
        failed = client.post("/api/study/sessions", json={"material": "Python lists"})
        assert failed.status_code == 502
        assert "valid study plan" in failed.json()["detail"]
        assert client.get("/api/study/sessions").json()["count"] == 0
