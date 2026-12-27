"""Brand kits: one-line flow with real stores and injected model/image/site boundaries."""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from app.api.auth import AuthUser, get_current_user
from app.api.chat import get_gateway
from app.core.config import settings
from app.db import LOCAL_USER_ID
from app.main import create_app
from app.services import brand_kits
from app.services.auth_store import UserStore
from app.services.brand_kits import BrandKitStore, create_brand_kit
from app.services.built_site_store import BuiltSiteStore
from app.services.model_gateway import ModelReply


def _brand_json() -> str:
    return json.dumps(
        {
            "name": "Nightbyte",
            "tagline": "Streetwear for players who stay up late.",
            "handle_ideas": ["@nightbyte", "@nightbyte_hq", "@wearnightbyte"],
            "colors": ["#2dd4bf", "#8b5cf6", "#0b1020", "#f8fafc"],
            "logo_prompt": "Minimal crescent controller logo mark, teal and violet, plain background, no text",
            "post_ideas": [
                {
                    "title": "Late lobby fit check",
                    "caption": "Built for the 2am queue.",
                    "image_prompt": "Streetwear hoodie flat lay in teal and violet light",
                },
                {
                    "title": "Drop teaser",
                    "caption": "Friday drop. One run only.",
                    "image_prompt": "Close up of embroidered hoodie sleeve, no text",
                },
            ],
            "product_mockups": [
                {"name": "Oversized hoodie", "prompt": "Oversized black hoodie with teal stitching, studio photo, no text"},
                {"name": "Cap", "prompt": "Black cap with violet embroidery, studio photo, no text"},
            ],
            "site_prompt": "Build a bold streetwear site for gamers called Nightbyte with hoodies and caps.",
        }
    )


class FakeGateway:
    def __init__(self, text: str = "") -> None:
        self.text = text or _brand_json()
        self.calls: list[dict] = []

    def reply(self, history, *, context=None, skip_examples=False, **kwargs):
        self.calls.append({"history": list(history), "context": context, "skip_examples": skip_examples})
        return ModelReply(
            text=self.text,
            source="model",
            routing={"provider": "test-provider", "model": "test-model"},
        )


def _fake_image(prompt, *, path, user_id, section, width, height):
    return {"url": f"https://images.example/{section}.png", "prompt": prompt}


def _fake_site(path, user_id, prompt, *, gateway=None, base_url=""):
    store = BuiltSiteStore(path)
    site = store.create(
        prompt=prompt,
        title="Nightbyte",
        html="<!DOCTYPE html><html><body>Nightbyte site</body></html>",
        model="test-model",
        provider="test-provider",
        kind="site",
        vibe="bold",
        preset="",
        status="ready",
        user_id=user_id,
    )
    return site


def test_one_sentence_builds_full_brand_kit(tmp_path) -> None:
    path = tmp_path / "brands.db"
    UserStore(path)
    gateway = FakeGateway()
    seen_images: list[str] = []

    def image_gen(prompt, **kwargs):
        seen_images.append(kwargs["section"])
        return _fake_image(prompt, **kwargs)

    kit = create_brand_kit(
        path,
        LOCAL_USER_ID,
        "a streetwear brand for gamers",
        gateway=gateway,
        image_generator=image_gen,
        site_builder=_fake_site,
    )
    assert kit["one_liner"] == "a streetwear brand for gamers"
    assert kit["name"] == "Nightbyte"
    assert kit["handle_ideas"] == ["@nightbyte", "@nightbyte_hq", "@wearnightbyte"]
    assert kit["colors"] == ["#2dd4bf", "#8b5cf6", "#0b1020", "#f8fafc"]
    assert kit["logo_url"] == "https://images.example/brand-logo.png"
    assert [item["url"] for item in kit["product_mockups"]] == [
        "https://images.example/brand-mockup-1.png",
        "https://images.example/brand-mockup-2.png",
    ]
    assert kit["post_ideas"][0]["title"] == "Late lobby fit check"
    assert seen_images == ["brand-logo", "brand-mockup-1", "brand-mockup-2"]
    assert kit["site_id"] and kit["site_title"] == "Nightbyte"
    assert kit["site_error"] == ""
    assert kit["image_errors"] == []
    saved_site = BuiltSiteStore(path).get(kit["site_id"], LOCAL_USER_ID)
    assert saved_site is not None and "Nightbyte site" in saved_site["html"]
    # The model got the brand system prompt and returned one kit for this sentence.
    assert "brand designer" in gateway.calls[0]["context"]
    assert "a streetwear brand for gamers" in gateway.calls[0]["history"][0]["content"]

    listed = BrandKitStore(path).list_kits(LOCAL_USER_ID)
    assert len(listed) == 1 and listed[0]["name"] == "Nightbyte"
    assert BrandKitStore(path).get_kit(kit["id"], "other-account") is None


def test_image_and_site_failures_are_reported_not_faked(tmp_path) -> None:
    path = tmp_path / "brand-fail.db"
    UserStore(path)

    def bad_image(prompt, **kwargs):
        raise RuntimeError("image service offline")

    def bad_site(*args, **kwargs):
        raise RuntimeError("guide check failed")

    kit = create_brand_kit(
        path,
        LOCAL_USER_ID,
        "a coffee brand for students",
        gateway=FakeGateway(),
        image_generator=bad_image,
        site_builder=bad_site,
    )
    assert kit["logo_url"] == ""
    assert all(item["url"] == "" for item in kit["product_mockups"])
    assert len(kit["image_errors"]) == 3
    assert "image service offline" in kit["image_errors"][0]
    assert kit["site_id"] == ""
    assert kit["site_error"] == "guide check failed"
    assert kit["name"] == "Nightbyte"


def test_brand_kit_api_creates_lists_and_scopes(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("NEXUS_BEST_SELF_GOALS", "0")
    monkeypatch.setenv("NEXUS_SWARM_SCHEDULER", "0")
    database = tmp_path / "brand-api.db"
    app = create_app([], auth_required=False)
    app.state.setup_token = ""
    app.state.database_path = str(database)
    monkeypatch.setattr(settings, "database_path", str(database))
    UserStore(database)
    monkeypatch.setattr(brand_kits, "default_brand_image", _fake_image)
    monkeypatch.setattr(brand_kits, "build_brand_site", _fake_site)
    app.dependency_overrides[get_gateway] = lambda: FakeGateway()
    app.dependency_overrides[get_current_user] = lambda: AuthUser(
        id=LOCAL_USER_ID, display_name="Hilal Shahid", is_admin=True, local=True
    )
    with TestClient(app) as client:
        created = client.post(
            "/api/brand-kits", json={"one_liner": "a streetwear brand for gamers"}
        )
        assert created.status_code == 201, created.text
        kit = created.json()
        assert kit["name"] == "Nightbyte" and kit["site_id"]
        listed = client.get("/api/brand-kits").json()
        assert listed["count"] == 1
        detail = client.get(f"/api/brand-kits/{kit['id']}").json()
        assert detail["handle_ideas"][0] == "@nightbyte"

        app.dependency_overrides[get_current_user] = lambda: AuthUser(
            id="friend-account", display_name="Friend", is_admin=False
        )
        assert client.get(f"/api/brand-kits/{kit['id']}").status_code == 404
        assert client.get("/api/brand-kits").json()["count"] == 0
