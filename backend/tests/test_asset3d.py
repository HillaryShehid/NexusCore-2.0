"""3D asset page: no URL, unreachable URL, and a fake reachable server."""

from __future__ import annotations

import base64
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from fastapi.testclient import TestClient

from app.api.auth import AuthUser, get_current_user
from app.core.config import settings
from app.db import LOCAL_USER_ID
from app.main import create_app
from app.services.auth_store import UserStore
from app.services import asset3d


def _setup(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_BEST_SELF_GOALS", "0")
    monkeypatch.setenv("NEXUS_SWARM_SCHEDULER", "0")
    monkeypatch.delenv("ASSET3D_URL", raising=False)
    monkeypatch.delenv("ASSET3D_API_KEY", raising=False)
    db = tmp_path / "asset3d.db"
    app = create_app([], auth_required=False)
    app.state.setup_token = ""
    app.state.database_path = str(db)
    monkeypatch.setattr(settings, "database_path", str(db))
    UserStore(db)
    app.dependency_overrides[get_current_user] = lambda: AuthUser(
        id=LOCAL_USER_ID, display_name="Hilal Shahid", is_admin=True, local=True
    )
    return app, db


def test_no_url_says_it_needs_gpu_host(tmp_path, monkeypatch) -> None:
    app, _db = _setup(tmp_path, monkeypatch)
    with TestClient(app) as client:
        status = client.get("/api/tools/asset3d/status").json()
        assert status["state"] == "not_set"
        assert "GPU host" in status["gpu_note"]
        result = client.post("/api/tools/asset3d/generate", json={"prompt": "a brass lamp"})
        assert result.status_code == 200
        body = result.json()
        assert body["ok"] is False
        assert body["state"] == "needs_gpu_host"
        assert "nothing was generated" in body["message"].lower()
        assert client.get("/api/tools/asset3d/assets").json()["count"] == 0


def test_unreachable_url_says_needs_gpu_host(tmp_path, monkeypatch) -> None:
    app, _db = _setup(tmp_path, monkeypatch)
    with TestClient(app) as client:
        saved = client.put(
            "/api/tools/asset3d/settings",
            json={"url": "http://127.0.0.1:9"},
        )
        assert saved.status_code == 200
        assert saved.json()["state"] == "unreachable"
        result = client.post("/api/tools/asset3d/generate", json={"prompt": "a brass lamp"}).json()
        assert result["ok"] is False
        assert result["state"] == "needs_gpu_host"
        assert "nothing was generated" in result["message"].lower()


def test_fake_reachable_server_returns_real_glb(tmp_path, monkeypatch) -> None:
    app, db = _setup(tmp_path, monkeypatch)
    fake_glb = b"glTF" + b"\x02\x00\x00\x00" + b"\x00" * 20
    received: list[dict] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/health":
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"ok":true}')
                return
            self.send_response(404)
            self.end_headers()

        def do_POST(self):
            length = int(self.headers.get("content-length") or 0)
            body = json.loads(self.rfile.read(length) or b"{}")
            received.append({"path": self.path, "body": body, "auth": self.headers.get("authorization", "")})
            if self.path == "/generate":
                payload = json.dumps({"glb_base64": base64.b64encode(fake_glb).decode("ascii")}).encode()
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
                return
            self.send_response(404)
            self.end_headers()

        def log_message(self, *_args):
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}"
        with TestClient(app) as client:
            saved = client.put(
                "/api/tools/asset3d/settings",
                json={"url": url, "api_key": "test-key"},
            ).json()
            assert saved["state"] == "connected"
            result = client.post(
                "/api/tools/asset3d/generate",
                json={"prompt": "a brass desk lamp", "format": "glb"},
            ).json()
            assert result["ok"] is True
            assert result["asset"]["format"] == "glb"
            assert result["asset"]["bytes"] == len(fake_glb)
            assert received and received[-1]["path"] == "/generate"
            assert received[-1]["body"]["prompt"] == "a brass desk lamp"
            assert received[-1]["auth"] == "Bearer test-key"
            listed = client.get("/api/tools/asset3d/assets").json()
            assert listed["count"] == 1
            asset_id = listed["items"][0]["id"]
            download = client.get(f"/api/tools/asset3d/assets/{asset_id}")
            assert download.status_code == 200
            assert download.content == fake_glb
        stored = asset3d.get_asset(db, LOCAL_USER_ID, asset_id)
        assert stored is not None and stored["content"] == fake_glb
    finally:
        server.shutdown()
        server.server_close()
