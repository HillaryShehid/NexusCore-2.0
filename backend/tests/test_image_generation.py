"""Keyless image generation: Pollinations primary, AI Horde fallback, chat tool."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.services import image_generation
from app.services.image_generation import (
    GeneratedImage,
    ImageGenerationError,
    generate_image,
)
from app.services.image_store import ImageStore
from app.services.tool_run_store import ToolRunStore
from app.services.web_tools import TOOL_SCHEMAS, WebToolbox

FIXED_NOW = datetime(2026, 12, 18, 1, 30, tzinfo=timezone.utc)
JPEG_BYTES = b"\xff\xd8\xff\xe0fake-jpeg-payload"


class FakeResponse:
    def __init__(
        self,
        *,
        status_code: int = 200,
        content: bytes = b"",
        headers: dict[str, str] | None = None,
        json_data=None,
    ) -> None:
        self.status_code = status_code
        self.content = content
        self.headers = headers or {}
        self._json = json_data

    def json(self):
        return self._json


def test_generate_image_uses_pollinations_first_and_returns_bytes(monkeypatch) -> None:
    captured: dict = {}

    def fake_get(url, **kwargs):
        captured["url"] = url
        captured["params"] = kwargs.get("params")
        return FakeResponse(
            content=JPEG_BYTES,
            headers={"content-type": "image/jpeg"},
        )

    monkeypatch.setattr(image_generation.httpx, "get", fake_get)
    result = generate_image("Rustic sourdough loaf", 1024, 768, seed=42)
    assert result.provider == "pollinations"
    assert result.mime_type == "image/jpeg"
    assert result.content == JPEG_BYTES
    assert result.width == 1024 and result.height == 768
    assert "image.pollinations.ai/prompt/" in captured["url"]
    assert captured["params"]["nologo"] == "true"
    assert captured["params"]["seed"] == 42
    assert "Rustic" in captured["url"] or "Rustic" in captured["url"].replace("%20", " ")


def test_generate_image_falls_back_to_ai_horde_when_pollinations_fails(monkeypatch) -> None:
    def fake_get(url, **kwargs):
        if "image.pollinations.ai" in url:
            return FakeResponse(status_code=503)
        if "/generate/check/" in url:
            return FakeResponse(json_data={"finished": True})
        if "/generate/status/" in url:
            return FakeResponse(
                json_data={"generations": [{"img": "https://horde.example/out.webp"}]}
            )
        if url == "https://horde.example/out.webp":
            return FakeResponse(
                content=b"RIFFfake-webp",
                headers={"content-type": "image/webp"},
            )
        raise AssertionError(f"Unexpected GET {url}")

    def fake_post(url, **kwargs):
        assert "aihorde.net" in url
        return FakeResponse(status_code=202, json_data={"id": "job-1"})

    monkeypatch.setattr(image_generation.httpx, "get", fake_get)
    monkeypatch.setattr(image_generation.httpx, "post", fake_post)
    result = generate_image("Pastries on a tray", 768, 512)
    assert result.provider == "ai_horde"
    assert result.mime_type == "image/webp"
    assert result.content == b"RIFFfake-webp"


def test_generate_image_fails_safely_when_both_services_fail(monkeypatch) -> None:
    def fake_get(url, **kwargs):
        return FakeResponse(status_code=502)

    monkeypatch.setattr(image_generation.httpx, "get", fake_get)
    monkeypatch.setattr(image_generation.httpx, "post", lambda url, **kwargs: FakeResponse(status_code=502))
    with pytest.raises(ImageGenerationError) as excinfo:
        generate_image("A loaf")
    assert "Could not generate an image" in str(excinfo.value)


def test_chat_generate_image_tool_saves_asset_and_returns_markdown(tmp_path, monkeypatch) -> None:
    names = {schema["function"]["name"] for schema in TOOL_SCHEMAS}
    assert "generate_image" in names

    monkeypatch.setattr(
        image_generation,
        "generate_image",
        lambda *args, **kwargs: GeneratedImage(
            content=JPEG_BYTES,
            mime_type="image/jpeg",
            provider="pollinations",
            prompt="A warm loaf on a wooden board",
            width=1024,
            height=768,
        ),
    )
    image_store = ImageStore(tmp_path / "chat.db")
    box = WebToolbox(
        user_id="local-owner",
        conversation_id="conv-image",
        run_store=ToolRunStore(tmp_path / "runs.db"),
        image_store=image_store,
        clock=lambda: FIXED_NOW,
    )
    result = box.execute("generate_image", {"prompt": "A warm loaf on a wooden board"})
    assert result.ok is True
    assert "/s/assets/" in result.content
    assert "![A warm loaf on a wooden board]" in result.content
    logs = box.run_store.recent("local-owner") if box.run_store else []
    assert logs and logs[0]["tool"] == "generate_image"
    with image_store.path.open("rb"):
        pass
    assets = image_store.list_for_site("__none__")
    assert assets == []


def test_chat_generate_image_tool_reports_plain_failure(tmp_path, monkeypatch) -> None:
    def fail(*args, **kwargs):
        raise ImageGenerationError("Pollinations did not answer in time.")

    monkeypatch.setattr(image_generation, "generate_image", fail)
    box = WebToolbox(
        user_id="local-owner",
        conversation_id="conv-image-fail",
        run_store=ToolRunStore(tmp_path / "runs.db"),
        image_store=ImageStore(tmp_path / "chat.db"),
        clock=lambda: FIXED_NOW,
    )
    result = box.execute("generate_image", {"prompt": "A loaf"})
    assert result.ok is False
    assert "Could not generate an image" in result.content
    assert "did not answer in time" in result.content
