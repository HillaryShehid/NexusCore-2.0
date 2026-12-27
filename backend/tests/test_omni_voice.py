"""A1 OmniVoice: honest status, real server call, edge-tts fallback, logging."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from app.services import omnivoice, voice_tts
from app.services.music import MergedChatTools
from app.services.tool_run_store import ToolRunStore
from app.services.web_tools import WebToolbox
from app.db import initialize

USER = "user-omni"


class _FakeOmni:
    def __init__(self) -> None:
        self.calls: list[dict] = []
        self.auth: list[str] = []
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def _handler(self):
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):  # noqa: D401 - keep test output quiet
                return

            def do_GET(self):
                if self.path == "/health":
                    body = json.dumps({"ok": True}).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(404)
                    self.end_headers()

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                payload = json.loads(self.rfile.read(length) or b"{}")
                outer.calls.append(payload)
                outer.auth.append(self.headers.get("Authorization") or "")
                if self.path == "/synthesize":
                    audio = b"ID3-omni-audio"
                    self.send_response(200)
                    self.send_header("Content-Type", "audio/mpeg")
                    self.send_header("Content-Length", str(len(audio)))
                    self.end_headers()
                    self.wfile.write(audio)
                else:
                    self.send_response(404)
                    self.end_headers()

        return Handler

    def start(self) -> "_FakeOmni":
        self.thread.start()
        return self

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture()
def fake_omni():
    server = _FakeOmni().start()
    try:
        yield server
    finally:
        server.stop()


def _clear_env(monkeypatch):
    monkeypatch.delenv("OMNIVOICE_URL", raising=False)
    monkeypatch.delenv("OMNIVOICE_API_KEY", raising=False)


def _edge_stub(monkeypatch, calls: list[str]):
    def fake_edge(text: str, provider: str = "edge") -> tuple[bytes, str]:
        calls.append(text)
        return b"ID3-edge-audio", "audio/mpeg"

    monkeypatch.setattr(voice_tts, "synthesize_speech", fake_edge)


def test_status_not_set(tmp_path, monkeypatch) -> None:
    _clear_env(monkeypatch)
    db = tmp_path / "nexus.db"
    initialize(db)
    status = omnivoice.status(db, USER)
    assert status["state"] == "not_set"
    assert status["connected"] is False
    assert "GPU host" in status["gpu_note"]
    assert "edge-tts" in status["message"]


def test_no_url_falls_back_to_edge_and_says_so(tmp_path, monkeypatch) -> None:
    _clear_env(monkeypatch)
    db = tmp_path / "nexus.db"
    initialize(db)
    edge_calls: list[str] = []
    _edge_stub(monkeypatch, edge_calls)
    outcome = omnivoice.synthesize(db, USER, "Hello there")
    assert outcome["provider"] == "edge"
    assert outcome["audio"] == b"ID3-edge-audio"
    assert outcome["fallback"] is True
    assert "free edge-tts fallback" in outcome["message"]
    assert edge_calls == ["Hello there"]


def test_unreachable_url_falls_back_to_edge(tmp_path, monkeypatch) -> None:
    _clear_env(monkeypatch)
    db = tmp_path / "nexus.db"
    initialize(db)
    omnivoice.save(db, USER, url="http://127.0.0.1:1", api_key="secret")
    status = omnivoice.status(db, USER)
    assert status["state"] == "unreachable"
    assert status["connected"] is False
    edge_calls: list[str] = []
    _edge_stub(monkeypatch, edge_calls)
    outcome = omnivoice.synthesize(db, USER, "Fallback please")
    assert outcome["provider"] == "edge"
    assert outcome["fallback"] is True
    assert "free edge-tts fallback" in outcome["message"]
    assert edge_calls == ["Fallback please"]


def test_fake_reachable_server_is_called(tmp_path, monkeypatch, fake_omni) -> None:
    _clear_env(monkeypatch)
    db = tmp_path / "nexus.db"
    initialize(db)
    saved = omnivoice.save(db, USER, url=fake_omni.url, api_key="key-123")
    assert saved["state"] == "connected"
    assert saved["connected"] is True
    outcome = omnivoice.synthesize(db, USER, "Say this now", voice="hilal")
    assert outcome["provider"] == "omnivoice"
    assert outcome["used"] == "OmniVoice"
    assert outcome["audio"] == b"ID3-omni-audio"
    assert fake_omni.calls[-1]["text"] == "Say this now"
    assert fake_omni.calls[-1]["voice"] == "hilal"
    assert fake_omni.auth[-1] == "Bearer key-123"
    state = voice_tts.voice_state(path=db, user_id=USER, provider="omnivoice")
    assert state["state"] == "connected"
    assert state["available"] is True


def test_tool_is_listed_logged_and_returns_audio_url(tmp_path, monkeypatch, fake_omni) -> None:
    _clear_env(monkeypatch)
    db = tmp_path / "nexus.db"
    initialize(db)
    omnivoice.save(db, USER, url=fake_omni.url)
    store = ToolRunStore(db)
    box = OmnivoiceMerged = MergedChatTools(omnivoice.OmniVoiceToolbox(str(db), USER))
    web = WebToolbox(
        user_id=USER,
        conversation_id="conv-omni",
        run_store=store,
        connector_tools=box,
    )
    names = [item["function"]["name"] for item in web.schemas()]
    assert "voice_speak" in names
    assert "voice_clone" in names
    result = web.execute("voice_speak", {"text": "Log this voice call"})
    assert result.ok is True
    assert "Voice: OmniVoice." in result.content
    assert "/api/tools/omni/voice/audio/" in result.content
    assert "Log this voice call" in omnivoice.get_clip(db, USER, result.content.split("/audio/")[-1].split("\n")[0])["text"]
    runs = store.recent(USER)
    assert runs and runs[0]["tool"] == "voice_speak"
    assert runs[0]["status"] == "ok"
    assert "OmniVoice" in runs[0]["detail"]


def test_tool_fallback_is_logged_honestly(tmp_path, monkeypatch) -> None:
    _clear_env(monkeypatch)
    db = tmp_path / "nexus.db"
    initialize(db)
    edge_calls: list[str] = []
    _edge_stub(monkeypatch, edge_calls)
    store = ToolRunStore(db)
    web = WebToolbox(
        user_id=USER,
        conversation_id="conv-omni",
        run_store=store,
        connector_tools=MergedChatTools(omnivoice.OmniVoiceToolbox(str(db), USER)),
    )
    result = web.execute("voice_clone", {"text": "Clone me", "reference_audio": "https://example.com/a.wav"})
    assert result.ok is True
    assert "free edge-tts fallback" in result.content
    assert "cloning was not available" in result.content.lower()
    runs = store.recent(USER)
    assert runs and runs[0]["tool"] == "voice_clone"
    assert "fallback" in runs[0]["detail"].lower()


def test_tool_respects_money_guard_block(tmp_path, monkeypatch) -> None:
    _clear_env(monkeypatch)

    class BlockingGuard:
        def start(self, **kwargs):
            return {"run": False, "question": "Money cap reached. Raise the cap or approve first."}

    db = tmp_path / "nexus.db"
    initialize(db)
    box = omnivoice.OmniVoiceToolbox(str(db), USER, money_guard=BlockingGuard())
    result = box.execute("voice_speak", {"text": "Blocked"})
    assert result.ok is False
    assert result.status == "blocked"
    assert "Money cap reached" in result.content
