"""Reel editor: API scope, style.md, jobs, candidates, files and clip logic."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.auth import get_user_store
from app.api.reels import get_reel_store
from app.main import create_app
from app.services import reel_clips, reel_jobs, reel_media, reel_render, reel_style, reel_tools
from app.services.auth_store import UserStore
from app.services.reel_store import ReelStore


def fake_tools(*, ffmpeg=True, ffprobe=True, edge=True, whisper=True, hyperframes=False) -> dict:
    def item(ok: bool, label: str, reason: str) -> dict:
        return {
            "ok": ok,
            "label": label,
            "step": "",
            "version": "test" if ok else "",
            "path": "",
            "reason": "" if ok else reason,
            "install_hint": "",
        }

    tools = {
        "ffmpeg": item(ffmpeg, "FFmpeg", "FFmpeg is not installed on this server."),
        "ffprobe": item(ffprobe, "ffprobe", "ffprobe is not installed on this server."),
        "node": item(True, "Node.js", "Node.js is not installed on this server."),
        "edge_tts": item(edge, "edge-tts", "edge-tts is not installed on this server."),
        "whisper": item(whisper, "Whisper", "Whisper is not installed on this server."),
        "hyperframes": item(hyperframes, "HyperFrames", "HyperFrames CLI is not installed on this server."),
    }
    return {
        "tools": tools,
        "renderer": "hyperframes" if hyperframes else ("builtin" if ffmpeg and ffprobe else "none"),
        "render_note": "Test tool state.",
        "ready": {
            "reel_from_text": bool(ffmpeg and ffprobe and edge),
            "reel_from_voice": bool(ffmpeg and ffprobe and edge and whisper),
            "long_recording": bool(ffmpeg and ffprobe and whisper),
            "style_from_references": bool(ffprobe),
            "render": bool(ffmpeg and ffprobe),
        },
        "whisper_model": "tiny.en",
        "library_dir": "",
        "python": "python3",
    }


def build_app(tmp_path: Path):
    app = create_app([], auth_required=True)
    app.state.setup_token = "setup-code"
    app.state.keys_dir = str(tmp_path / "keys")
    database = tmp_path / f"reels-{len(list(tmp_path.glob('*.db')))}.db"
    app.state.database_path = str(database)
    store = ReelStore(database)
    users = UserStore(database)
    app.dependency_overrides[get_reel_store] = lambda: store
    app.dependency_overrides[get_user_store] = lambda: users
    return app, store


def client_for(app) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def signup(client: AsyncClient, email: str) -> dict:
    response = await client.post(
        "/api/auth/signup",
        json={"email": email, "password": "a-good-password", "setup_token": "setup-code"},
    )
    assert response.status_code == 201, response.text
    return {"Authorization": f"Bearer {response.json()['token']}"}


@pytest.fixture(autouse=True)
def isolated_reels(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_REEL_DIR", str(tmp_path / "reel-data"))
    monkeypatch.setenv("NEXUS_REEL_LIBRARY_DIR", str(tmp_path / "library"))
    monkeypatch.setenv("NEXUS_REELS_SYNC", "1")
    monkeypatch.setattr(reel_tools, "tool_state", lambda: fake_tools())
    reel_tools.ensure_dirs()


def fake_render(spec: dict, out_dir, *, preview: bool, progress=None):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    if preview:
        (out / "preview.mp4").write_bytes(b"fake-preview-video")
        (out / "preview.jpg").write_bytes(b"fake-preview-cover")
        (out / "preview.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nHello\n", encoding="utf-8")
        (out / "composition.html").write_text("<html></html>", encoding="utf-8")
        if progress:
            progress("done", 100, "done")
        return {
            "preview": True,
            "renderer": "builtin",
            "renderer_note": "test",
            "captions_source": "Whisper (tiny.en)",
            "warnings": [],
            "duration": 23.4,
            "width": 540,
            "height": 960,
            "fps": 15.0,
            "size_bytes": 18,
            "loudness_lufs": -14.2,
            "preview_file": "preview.mp4",
            "cover_file": "preview.jpg",
            "srt_file": "preview.srt",
            "html_file": "composition.html",
            "title": spec.get("title") or "Test reel",
            "script": spec.get("script") or "",
            "caption_count": 9,
            "word_count": 20,
        }
    (out / "reel.mp4").write_bytes(b"fake-final-video")
    (out / "captions.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nHello\n", encoding="utf-8")
    (out / "cover.jpg").write_bytes(b"fake-final-cover")
    if progress:
        progress("done", 100, "done")
    return {
        "preview": False,
        "renderer": "builtin",
        "renderer_note": "test",
        "captions_source": "Whisper (tiny.en)",
        "warnings": [],
        "duration": 23.4,
        "width": 1080,
        "height": 1920,
        "fps": 30.0,
        "size_bytes": 17,
        "loudness_lufs": -14.1,
        "preview_file": "reel.mp4",
        "cover_file": "cover.jpg",
        "srt_file": "captions.srt",
        "html_file": "composition.html",
        "title": spec.get("title") or "Test reel",
        "script": spec.get("script") or "",
        "caption_count": 9,
        "word_count": 20,
    }


@pytest.mark.anyio
async def test_reels_owner_scope_and_defaults(tmp_path) -> None:
    app, _ = build_app(tmp_path)
    async with client_for(app) as owner, client_for(app) as jane, client_for(app) as anon:
        owner_headers = await signup(owner, "owner@example.com")
        jane_headers = await signup(jane, "jane@example.com")
        assert (await anon.get("/api/client-addons/reels")).status_code == 401
        denied = await jane.get("/api/client-addons/reels", headers=jane_headers)
        assert denied.status_code == 403
        assert "owner" in denied.json()["detail"].lower()
        assert (await jane.post("/api/client-addons/reels/jobs", headers=jane_headers, json={"topic": "x"})).status_code == 403

        response = await owner.get("/api/client-addons/reels", headers=owner_headers)
        assert response.status_code == 200, response.text
        assert response.headers["cache-control"] == "no-store"
        body = response.json()
        assert body["templates"][0]["id"] == "clipper"
        assert "word-by-word" in body["templates"][0]["detail"]
        brands = {style["brand"] for style in body["styles"]}
        assert brands == {"hilal", "tzhhm"}
        assert all("colors:" in style["content"] and "caption:" in style["content"] for style in body["styles"])
        for name in ("ffmpeg", "ffprobe", "edge_tts", "whisper", "hyperframes"):
            assert name in body["tools"]["tools"]
            assert isinstance(body["tools"]["tools"][name]["ok"], bool)
        assert any("Instagram" in note for note in body["notes"])
        assert body["jobs"] == []
        assert body["library"]["runner"] == "scripts/reel_runner.py"


@pytest.mark.anyio
async def test_style_save_edit_and_draft_from_references(tmp_path, monkeypatch) -> None:
    app, store = build_app(tmp_path)
    monkeypatch.setattr(
        reel_media,
        "analyze_reference",
        lambda path: {
            "ok": True,
            "name": Path(path).name,
            "duration": 31.0,
            "fps": 30.0,
            "cuts_per_minute": 2.0,
            "accent_color": "#ffe14d",
            "caption_band": "center",
        },
    )
    async with client_for(app) as owner:
        headers = await signup(owner, "owner@example.com")
        store.ensure_default_styles()
        uploaded = []
        for index in range(3):
            response = await owner.post(
                "/api/client-addons/reels/uploads",
                headers=headers,
                data={"kind": "reference"},
                files={"file": (f"ref{index}.mp4", b"not-a-real-video", "video/mp4")},
            )
            assert response.status_code == 201, response.text
            uploaded.append(response.json()["id"])
        assert (await owner.post("/api/client-addons/reels/uploads", headers=headers, data={"kind": "reference"}, files={"file": ("notes.txt", b"x", "text/plain")})).status_code == 422
        assert (await owner.post("/api/client-addons/reels/uploads", headers=headers, data={"kind": "recording"}, files={"file": ("empty.mp4", b"", "video/mp4")})).status_code == 422

        draft = await owner.post(
            "/api/client-addons/reels/styles/draft",
            headers=headers,
            json={"brand": "hilal", "reference_ids": uploaded[:2], "name": "Hilal from refs"},
        )
        assert draft.status_code == 200, draft.text
        body = draft.json()
        assert body["style"]["name"] == "Hilal from refs"
        assert body["style"]["source"] == "draft"
        assert "accent: #ffe14d" in body["style"]["content"]
        assert len(body["analyses"]) == 2
        assert any("reference" in note for note in body["notes"])
        assert (await owner.post("/api/client-addons/reels/styles/draft", headers=headers, json={"brand": "hilal", "reference_ids": uploaded[:1]})).status_code == 422

        custom = "# style.md — TZHHM\nbrand: TZHHM clients\ncolors:\n  accent: #ffcc00\ncaption:\n  size: 110\n"
        created = await owner.post("/api/client-addons/reels/styles", headers=headers, json={"brand": "tzhhm", "name": "Local clients", "content": custom})
        assert created.status_code == 200, created.text
        style_id = created.json()["id"]
        updated = await owner.post(
            "/api/client-addons/reels/styles",
            headers=headers,
            json={"brand": "tzhhm", "name": "Local clients v2", "content": custom + "pacing:\n  cut_every: 2.0\n", "style_id": style_id},
        )
        assert updated.status_code == 200
        assert updated.json()["name"] == "Local clients v2"
        assert "cut_every: 2.0" in updated.json()["content"]
        assert (await owner.post("/api/client-addons/reels/styles", headers=headers, json={"brand": "nope", "name": "x", "content": "brand: x"})).status_code == 422

        # Editing a default creates a new row instead of overwriting the default.
        default_style = next(item for item in store.list_styles() if item["id"] == "default-hilal")
        edited = await owner.post(
            "/api/client-addons/reels/styles",
            headers=headers,
            json={"brand": "hilal", "name": "Hilal edited", "content": default_style["content"] + "\n# edited\n", "style_id": "default-hilal"},
        )
        assert edited.status_code == 200
        assert edited.json()["id"] != "default-hilal"
        assert store.get_style("default-hilal")["content"] == default_style["content"]


@pytest.mark.anyio
async def test_missing_tools_are_plain_503_and_no_job_is_faked(tmp_path, monkeypatch) -> None:
    app, _ = build_app(tmp_path)
    async with client_for(app) as owner:
        headers = await signup(owner, "owner@example.com")
        monkeypatch.setattr(reel_tools, "tool_state", lambda: fake_tools(edge=False))
        no_voice = await owner.post("/api/client-addons/reels/jobs", headers=headers, json={"mode": "reel", "source_type": "topic", "topic": "local websites"})
        assert no_voice.status_code == 503
        assert "edge-tts is not installed" in no_voice.json()["detail"]
        monkeypatch.setattr(reel_tools, "tool_state", lambda: fake_tools(whisper=False))
        no_clips = await owner.post("/api/client-addons/reels/jobs", headers=headers, json={"mode": "clips", "upload_id": "missing"})
        assert no_clips.status_code in (404, 503)
        no_voice_upload = await owner.post("/api/client-addons/reels/jobs", headers=headers, json={"mode": "reel", "source_type": "voice", "voice_upload_id": "missing"})
        assert no_voice_upload.status_code in (404, 503)
        monkeypatch.setattr(reel_tools, "tool_state", lambda: fake_tools(ffmpeg=False))
        no_ffmpeg = await owner.post("/api/client-addons/reels/jobs", headers=headers, json={"mode": "reel", "source_type": "topic", "topic": "local websites"})
        assert no_ffmpeg.status_code == 503
        assert "FFmpeg is not installed" in no_ffmpeg.json()["detail"]
        overview = await owner.get("/api/client-addons/reels", headers=headers)
        assert overview.json()["jobs"] == []


@pytest.mark.anyio
async def test_preview_approve_final_flow_and_file_urls(tmp_path, monkeypatch) -> None:
    app, _ = build_app(tmp_path)
    monkeypatch.setattr(reel_render, "render_reel", fake_render)
    async with client_for(app) as owner, client_for(app) as anon:
        headers = await signup(owner, "owner@example.com")
        created = await owner.post(
            "/api/client-addons/reels/jobs",
            headers=headers,
            json={
                "mode": "reel",
                "series": "stream_clip",
                "source_type": "topic",
                "topic": "Three tools that save time",
                "template": "clipper",
                "title": "Three tools",
            },
        )
        assert created.status_code == 201, created.text
        job = created.json()
        assert job["status"] == "preview_ready", job
        assert job["phase"] == "preview"
        assert job["result"]["urls"]["preview_video"].endswith("/files/preview.mp4")
        assert "style_md" not in job
        job_id = job["id"]

        assert (await anon.get(f"/api/client-addons/reels/jobs/{job_id}/files/preview.mp4")).status_code == 401
        file_response = await owner.get(job["result"]["urls"]["preview_video"], headers=headers)
        assert file_response.status_code == 200
        assert file_response.content == b"fake-preview-video"
        assert file_response.headers["content-type"].startswith("video/mp4")

        spec = await owner.get(f"/api/client-addons/reels/jobs/{job_id}/runner-spec", headers=headers)
        assert spec.status_code == 200
        assert spec.json()["style_md"].startswith("# style.md")
        assert spec.json()["topic"] == "Three tools that save time"

        approved = await owner.post(f"/api/client-addons/reels/jobs/{job_id}/approve", headers=headers)
        assert approved.status_code == 200, approved.text
        final = approved.json()
        assert final["status"] == "done"
        assert final["phase"] == "final"
        urls = final["result"]["urls"]
        assert urls["video"].endswith("/files/reel.mp4")
        assert urls["srt"].endswith("/files/captions.srt")
        assert urls["cover"].endswith("/files/cover.jpg")
        assert final["result"]["width"] == 1080 and final["result"]["height"] == 1920
        assert final["result"]["loudness_lufs"] == -14.1
        # Preview files remain available alongside the final render.
        assert final["result"]["urls"]["preview_video"].endswith("/files/preview.mp4")

        # Approving a finished job is refused, not repeated.
        again = await owner.post(f"/api/client-addons/reels/jobs/{job_id}/approve", headers=headers)
        assert again.status_code == 409

        assert (await owner.get(f"/api/client-addons/reels/jobs/{job_id}/files/../evil", headers=headers)).status_code == 404
        deleted = await owner.delete(f"/api/client-addons/reels/jobs/{job_id}", headers=headers)
        assert deleted.status_code == 200
        assert (await owner.get(f"/api/client-addons/reels/jobs/{job_id}", headers=headers)).status_code == 404


@pytest.mark.anyio
async def test_failed_render_is_reported_plainly(tmp_path, monkeypatch) -> None:
    app, _ = build_app(tmp_path)

    def broken_render(spec, out_dir, *, preview, progress=None):
        raise RuntimeError("edge-tts could not make the voice: no network")

    monkeypatch.setattr(reel_render, "render_reel", broken_render)
    async with client_for(app) as owner:
        headers = await signup(owner, "owner@example.com")
        created = await owner.post(
            "/api/client-addons/reels/jobs",
            headers=headers,
            json={"mode": "reel", "source_type": "script", "script": "Hello from Nexus."},
        )
        assert created.status_code == 201
        job = created.json()
        assert job["status"] == "failed"
        assert "edge-tts could not make the voice" in job["error"]
        assert "video" not in job["result"].get("urls", {})
        approved = await owner.post(f"/api/client-addons/reels/jobs/{job['id']}/approve", headers=headers)
        assert approved.status_code == 409


@pytest.mark.anyio
async def test_long_recording_candidates_and_clip_preview(tmp_path, monkeypatch) -> None:
    app, store = build_app(tmp_path)
    words = []
    text = (
        "Here is the simple truth about local websites. Most people make it harder than it needs to be. "
        "First start with one clear outcome. Second remove the step that slows you down. "
        "Why do most pages lose visitors? They hide the next step. "
        "Third check the result and repeat what works. That is how local websites become easy. "
        "Save this and try it today."
    ).split()
    start = 0.0
    for word in text:
        words.append({"start": round(start, 2), "end": round(start + 0.34, 2), "text": word})
        start += 0.4
    duration = round(start + 0.6, 2)

    monkeypatch.setattr(reel_media, "probe_media", lambda path: {"ok": True, "duration": duration, "has_video": True, "has_audio": True, "width": 1920, "height": 1080, "fps": 30.0, "size_bytes": 10})
    monkeypatch.setattr(reel_media, "extract_audio", lambda source, dest: Path(dest).write_bytes(b"wav"))
    monkeypatch.setattr(reel_render, "transcribe_whisper", lambda audio, model="": words)
    monkeypatch.setattr(reel_media, "audio_energy_windows", lambda path, duration, window=4.0: [])
    monkeypatch.setattr(reel_media, "cut_clip_preview", lambda source, start, end, dest, **kw: Path(dest).write_bytes(b"candidate-clip"))
    monkeypatch.setattr(reel_render, "render_reel", fake_render)

    async with client_for(app) as owner:
        headers = await signup(owner, "owner@example.com")
        upload = await owner.post(
            "/api/client-addons/reels/uploads",
            headers=headers,
            data={"kind": "recording"},
            files={"file": ("stream.mp4", b"fake-recording", "video/mp4")},
        )
        assert upload.status_code == 201, upload.text
        upload_id = upload.json()["id"]
        created = await owner.post(
            "/api/client-addons/reels/jobs",
            headers=headers,
            json={"mode": "clips", "series": "stream_clip", "upload_id": upload_id, "title": "Stream recording"},
        )
        assert created.status_code == 201, created.text
        job = created.json()
        assert job["status"] == "candidates_ready", job
        candidates = job["candidates"]
        assert len(candidates) >= 1
        for candidate in candidates:
            assert 20.0 <= candidate["duration"] <= 40.0
            assert candidate["start"] >= 0 and candidate["end"] <= duration + 0.01
            assert candidate["preview_url"].endswith(f"/files/candidate_{candidate['id']}.mp4")
            assert candidate["reasons"]
        first = candidates[0]
        preview = await owner.post(
            f"/api/client-addons/reels/jobs/{job['id']}/clips/{first['id']}/preview",
            headers=headers,
        )
        assert preview.status_code == 201, preview.text
        child = preview.json()
        assert child["parent_id"] == job["id"]
        assert child["kind"] == "clip"
        assert child["status"] == "preview_ready"
        assert child["result"]["urls"]["preview_video"].endswith("/files/preview.mp4")
        approved = await owner.post(f"/api/client-addons/reels/jobs/{child['id']}/approve", headers=headers)
        assert approved.status_code == 200
        assert approved.json()["status"] == "done"
        # The parent candidate list is still readable.
        overview = await owner.get("/api/client-addons/reels", headers=headers)
        ids = {item["id"] for item in overview.json()["jobs"]}
        assert job["id"] in ids and child["id"] in ids


@pytest.mark.anyio
async def test_local_runner_library_is_listed_only_when_real_files_exist(tmp_path) -> None:
    app, _ = build_app(tmp_path)
    library = Path(tmp_path / "library")
    library.mkdir(parents=True, exist_ok=True)
    (library / "sample.mp4").write_bytes(b"real-looking-bytes")
    (library / "sample.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nHi\n", encoding="utf-8")
    manifest = {
        "id": "local-abc",
        "title": "Local runner sample",
        "brand": "hilal",
        "series": "stream_clip",
        "template": "clipper",
        "created_at": "2026-12-26T10:00:00+00:00",
        "duration": 24.0,
        "width": 1080,
        "height": 1920,
        "fps": 30,
        "loudness_lufs": -14.2,
        "renderer": "builtin",
        "video": "sample.mp4",
        "srt": "sample.srt",
    }
    (library / "sample.result.json").write_text(json.dumps(manifest), encoding="utf-8")
    # A manifest that points at a missing video must not be listed as done.
    (library / "ghost.result.json").write_text(json.dumps({**manifest, "id": "ghost", "title": "Ghost", "video": "missing.mp4"}), encoding="utf-8")

    async with client_for(app) as owner:
        headers = await signup(owner, "owner@example.com")
        overview = await owner.get("/api/client-addons/reels", headers=headers)
        assert overview.status_code == 200
        entries = overview.json()["library"]["entries"]
        assert [entry["title"] for entry in entries] == ["Local runner sample"]
        entry = entries[0]
        assert entry["source"] == "local_runner"
        assert entry["status"] == "done"
        assert entry["result"]["urls"]["video"].endswith("/library/files/sample.mp4")
        video = await owner.get(entry["result"]["urls"]["video"], headers=headers)
        assert video.status_code == 200
        assert video.content == b"real-looking-bytes"
        srt = await owner.get(entry["result"]["urls"]["srt"], headers=headers)
        assert srt.status_code == 200
        assert "text/plain" in srt.headers["content-type"]
        assert (await owner.get("/api/client-addons/reels/library/files/..%2Fsecret.txt", headers=headers)).status_code == 404
        assert (await owner.get("/api/client-addons/reels/library/files/nope.mp4", headers=headers)).status_code == 404


# ------------------------------------------------------------ pure clip logic
def test_pick_clip_candidates_prefers_questions_punchlines_and_loud_windows() -> None:
    words: list[dict] = []
    sentences = [
        (0.0, "Today we talk about something calm and fairly even."),
        (8.0, "Nothing much really happens in this part of the stream."),
        (16.0, "Why do most people get the hook completely wrong?"),
        (24.0, "Here is the secret trick that changes the whole result!"),
        (32.0, "It is the one mistake nobody talks about."),
        (40.0, "We keep going with a simple story for a while."),
        (48.0, "Watch how fast this works when you start simple."),
        (56.0, "That was the whole point of the lesson today."),
    ]
    for sent_start, sentence in sentences:
        t = sent_start
        for word in sentence.split():
            words.append({"start": round(t, 2), "end": round(t + 0.42, 2), "text": word})
            t += 0.5
    duration = round(words[-1]["end"] + 1.0, 2)
    loudness = [
        {"start": 0, "end": 16, "lufs": -24.0},
        {"start": 16, "end": 40, "lufs": -16.0},
        {"start": 40, "end": 70, "lufs": -23.0},
    ]
    candidates = reel_clips.pick_clip_candidates(words, duration, loudness_windows=loudness, max_clips=3)
    assert candidates, "expected at least one candidate"
    assert len(candidates) <= 3
    for index, candidate in enumerate(candidates, start=1):
        assert candidate["id"] == f"clip-{index}"
        assert 20.0 <= candidate["duration"] <= 40.0
        assert candidate["start"] >= 0 and candidate["end"] <= duration
        assert candidate["score"] > 0
        assert candidate["reasons"]
    # Candidates do not overlap by more than 30 percent.
    for left, right in zip(candidates, candidates[1:]):
        assert left["end"] <= right["start"] + 0.01
    # The loud question/punchline window rises to the top and explains itself.
    best = max(candidates, key=lambda item: item["score"])
    joined = " ".join(best["reasons"]).lower()
    assert best["start"] <= 24.0 and best["end"] >= 40.0
    assert "question" in joined or "punch" in joined
    assert "louder" in joined
    # Deterministic result.
    assert reel_clips.pick_clip_candidates(words, duration, loudness_windows=loudness, max_clips=3) == candidates


def test_pick_clip_candidates_rejects_short_or_empty_recordings() -> None:
    words = [{"start": i * 0.4, "end": i * 0.4 + 0.3, "text": "word"} for i in range(20)]
    assert reel_clips.pick_clip_candidates(words, 8.0) == []
    assert reel_clips.pick_clip_candidates([], 60.0) == []
    assert reel_clips.pick_clip_candidates(words, 20.5, min_len=25.0) == []


def test_caption_grouping_srt_and_window_slicing() -> None:
    words = [
        {"start": 0.0, "end": 0.4, "text": "Nexus"},
        {"start": 0.4, "end": 0.8, "text": "makes"},
        {"start": 0.8, "end": 1.2, "text": "reels."},
        {"start": 1.2, "end": 1.6, "text": "Here"},
        {"start": 1.6, "end": 2.0, "text": "is"},
        {"start": 2.0, "end": 2.4, "text": "why."},
    ]
    cues = reel_clips.group_captions(words, max_words=3, max_chars=22)
    assert [cue["text"] for cue in cues] == ["Nexus makes reels.", "Here is why."]
    srt = reel_clips.build_srt(cues)
    assert "1\n00:00:00,000 --> 00:00:01,200\nNexus makes reels." in srt
    assert "2\n00:00:01,200 --> 00:00:02,400\nHere is why." in srt
    sliced = reel_clips.slice_words(words, 1.15, 2.5)
    assert [item["text"] for item in sliced] == ["Here", "is", "why."]
    assert sliced[0]["start"] == 0.05


def test_style_parse_round_trip_and_draft_defaults() -> None:
    md = reel_style.default_style_md("hilal")
    spec = reel_style.parse_style_md(md, "hilal")
    assert spec["brand"] == "Hilal"
    assert spec["colors"]["accent"] == "#ffe14d"
    assert spec["caption"]["size"] == 96
    assert spec["pacing"]["cut_every"] == 2.4
    assert spec["hook"]["rules"]
    custom = md.replace("size: 96", "size: 120").replace("accent: #ffe14d", "accent: #ff0055").replace("cut_every: 2.40", "cut_every: 1.80")
    parsed = reel_style.parse_style_md(custom, "hilal")
    assert parsed["caption"]["size"] == 120
    assert parsed["colors"]["accent"] == "#ff0055"
    assert parsed["pacing"]["cut_every"] == 1.8
    # Unsafe values fall back to defaults instead of raising.
    broken = reel_style.parse_style_md("caption:\n  size: huge\ncolors:\n  accent: not-a-colour\n", "hilal")
    assert broken["caption"]["size"] == 96
    assert broken["colors"]["accent"] == "#ffe14d"
    # Draft with no measured references is honest about the defaults.
    draft, notes = reel_style.draft_style_from_analyses("tzhhm", [{"ok": False, "error": "no ffprobe"}])
    assert "default" in draft.lower()
    assert any("No reference reel could be measured" in note for note in notes)
    good, notes = reel_style.draft_style_from_analyses(
        "hilal",
        [
            {"ok": True, "duration": 30, "fps": 30, "cuts_per_minute": 2.5, "accent_color": "#00ffcc", "caption_band": "bottom"},
            {"ok": True, "duration": 26, "fps": 30, "cuts_per_minute": 2.1, "accent_color": "#00ffcc", "caption_band": "bottom"},
        ],
    )
    assert "cut_every: 2.30" in good
    assert "accent: #00ffcc" in good
    assert "position: bottom" in good
    assert any("Average shot length" in note for note in notes)
