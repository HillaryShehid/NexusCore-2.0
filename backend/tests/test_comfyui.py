"""A2 ComfyUI: honest status, /prompt + /view call, Pollinations fallback, logging."""

from __future__ import annotations

import base64
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from app.db import initialize
from app.services import comfyui, image_generation
from app.services.image_generation import GeneratedImage
from app.services.music import MergedChatTools
from app.services.tool_run_store import ToolRunStore
from app.services.web_tools import WebToolbox

USER = "user-comfy"
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Wl2nWQAAAAASUVORK5CYII="
)


class _FakeComfy:
    def __init__(self) -> None:
        self.prompts: list[dict] = []
        self.auth: list[str] = []
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def _handler(self):
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                return

            def _json(self, payload: dict, status: int = 200) -> None:
                body = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path == "/system_stats":
                    self._json({"system": {"os": "linux", "comfyui_version": "test"}})
                elif self.path.startswith("/history/"):
                    prompt_id = self.path.rsplit("/", 1)[-1]
                    self._json(
                        {
                            prompt_id: {
                                "outputs": {
                                    "9": {
                                        "images": [
                                            {"filename": "nexus_0001.png", "subfolder": "", "type": "output"}
                                        ]
                                    }
                                }
                            }
                        }
                    )
                elif self.path.startswith("/view"):
                    self.send_response(200)
                    self.send_header("Content-Type", "image/png")
                    self.send_header("Content-Length", str(len(PNG)))
                    self.end_headers()
                    self.wfile.write(PNG)
                else:
                    self.send_response(404)
                    self.end_headers()

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                payload = json.loads(self.rfile.read(length) or b"{}")
                outer.auth.append(self.headers.get("Authorization") or "")
                if self.path == "/prompt":
                    outer.prompts.append(payload)
                    self._json({"prompt_id": "prompt-test-1"})
                else:
                    self.send_response(404)
                    self.end_headers()

        return Handler

    def start(self) -> "_FakeComfy":
        self.thread.start()
        return self

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture()
def fake_comfy():
    server = _FakeComfy().start()
    try:
        yield server
    finally:
        server.stop()


def _clear_env(monkeypatch):
    monkeypatch.delenv("COMFYUI_URL", raising=False)
    monkeypatch.delenv("COMFYUI_API_KEY", raising=False)


def _fallback_stub(monkeypatch, calls: list[tuple]):
    def fake_generate(prompt, width=1024, height=768, *, style=None, seed=None, timeout=None):
        calls.append((prompt, width, height))
        return GeneratedImage(
            content=PNG,
            mime_type="image/png",
            provider="Pollinations",
            prompt=prompt,
            width=width,
            height=height,
        )

    monkeypatch.setattr(image_generation, "generate_image", fake_generate)


def test_status_not_set(tmp_path, monkeypatch) -> None:
    _clear_env(monkeypatch)
    db = tmp_path / "nexus.db"
    initialize(db)
    status = comfyui.status(db, USER)
    assert status["state"] == "not_set"
    assert status["connected"] is False
    assert "GPU host" in status["gpu_note"]
    assert status["workflow"] == "comfy_workflow.json"
    workflow = comfyui.load_workflow()
    assert "3" in workflow and workflow["6"]["class_type"] == "CLIPTextEncode"


def test_workflow_template_is_filled(tmp_path, monkeypatch) -> None:
    _clear_env(monkeypatch)
    workflow = comfyui.build_prompt_workflow(
        "a calm bakery at sunrise", width=640, height=512, seed=42
    )
    assert workflow["6"]["inputs"]["text"] == "a calm bakery at sunrise"
    assert workflow["5"]["inputs"]["width"] == 640
    assert workflow["5"]["inputs"]["height"] == 512
    assert workflow["3"]["inputs"]["seed"] == 42
    assert "__PROMPT__" not in json.dumps(workflow)


def test_no_url_falls_back_to_pollinations_and_says_so(tmp_path, monkeypatch) -> None:
    _clear_env(monkeypatch)
    db = tmp_path / "nexus.db"
    initialize(db)
    calls: list[tuple] = []
    _fallback_stub(monkeypatch, calls)
    outcome = comfyui.generate(db, USER, "A teal storefront")
    assert outcome["fallback"] is True
    assert outcome["provider"].startswith("Pollinations")
    assert "Pollinations" in outcome["message"]
    assert "free fallback" in outcome["message"]
    assert calls == [("A teal storefront", 1024, 1024)]


def test_unreachable_url_falls_back_to_pollinations(tmp_path, monkeypatch) -> None:
    _clear_env(monkeypatch)
    db = tmp_path / "nexus.db"
    initialize(db)
    comfyui.save(db, USER, url="http://127.0.0.1:1", api_key="secret")
    status = comfyui.status(db, USER)
    assert status["state"] == "unreachable"
    assert status["connected"] is False
    calls: list[tuple] = []
    _fallback_stub(monkeypatch, calls)
    outcome = comfyui.generate(db, USER, "A warm shop sign")
    assert outcome["fallback"] is True
    assert "free fallback" in outcome["message"]
    assert calls and calls[0][0] == "A warm shop sign"


def test_fake_reachable_server_is_called(tmp_path, monkeypatch, fake_comfy) -> None:
    _clear_env(monkeypatch)
    db = tmp_path / "nexus.db"
    initialize(db)
    saved = comfyui.save(db, USER, url=fake_comfy.url, api_key="comfy-key")
    assert saved["state"] == "connected"
    assert saved["connected"] is True
    outcome = comfyui.generate(db, USER, "A Haven style card", width=512, height=512, seed=7)
    assert outcome["provider"] == "ComfyUI"
    assert outcome["fallback"] is False
    assert outcome["content"] == PNG
    assert outcome["prompt_id"] == "prompt-test-1"
    assert fake_comfy.prompts[-1]["prompt"]["6"]["inputs"]["text"] == "A Haven style card"
    assert fake_comfy.prompts[-1]["prompt"]["5"]["inputs"]["width"] == 512
    assert fake_comfy.auth[-1] == "Bearer comfy-key"


def test_tool_is_listed_logged_and_returns_image_url(tmp_path, monkeypatch, fake_comfy) -> None:
    _clear_env(monkeypatch)
    db = tmp_path / "nexus.db"
    initialize(db)
    comfyui.save(db, USER, url=fake_comfy.url)
    store = ToolRunStore(db)
    web = WebToolbox(
        user_id=USER,
        conversation_id="conv-comfy",
        run_store=store,
        connector_tools=MergedChatTools(comfyui.ComfyUIToolbox(str(db), USER)),
    )
    names = [item["function"]["name"] for item in web.schemas()]
    assert "comfy_image" in names
    result = web.execute("comfy_image", {"prompt": "A rounded Haven icon"})
    assert result.ok is True
    assert "Image produced by: ComfyUI." in result.content
    assert "/api/images/" in result.content or "image" in result.content.lower()
    runs = store.recent(USER)
    assert runs and runs[0]["tool"] == "comfy_image"
    assert runs[0]["status"] == "ok"
    assert "ComfyUI" in runs[0]["detail"]


def test_tool_fallback_is_logged_honestly(tmp_path, monkeypatch) -> None:
    _clear_env(monkeypatch)
    db = tmp_path / "nexus.db"
    initialize(db)
    calls: list[tuple] = []
    _fallback_stub(monkeypatch, calls)
    store = ToolRunStore(db)
    web = WebToolbox(
        user_id=USER,
        conversation_id="conv-comfy",
        run_store=store,
        connector_tools=MergedChatTools(comfyui.ComfyUIToolbox(str(db), USER)),
    )
    result = web.execute("comfy_image", {"prompt": "A fallback image"})
    assert result.ok is True
    assert "Image produced by: free fallback: Pollinations." in result.content
    assert "ComfyUI was not used" in result.content
    runs = store.recent(USER)
    assert runs and runs[0]["tool"] == "comfy_image"
    assert "Pollinations" in runs[0]["detail"]


def test_tool_respects_money_guard_block(tmp_path, monkeypatch) -> None:
    _clear_env(monkeypatch)

    class BlockingGuard:
        def start(self, **kwargs):
            return {"run": False, "question": "Money cap reached. Raise the cap or approve first."}

    db = tmp_path / "nexus.db"
    initialize(db)
    box = comfyui.ComfyUIToolbox(str(db), USER, money_guard=BlockingGuard())
    result = box.execute("comfy_image", {"prompt": "Blocked image"})
    assert result.ok is False
    assert result.status == "blocked"
    assert "Money cap reached" in result.content
