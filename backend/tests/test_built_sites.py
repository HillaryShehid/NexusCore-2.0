"""Websites builder: NexusRoute builds, saved errors, publish and public serving."""

from __future__ import annotations

import logging
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.auth import get_user_store
from app.api.built_sites import _review_issues, get_built_site_store
from app.api.chat import get_gateway
from app.main import create_app
from app.services import image_generation
from app.services.auth_store import UserStore
from app.services.built_site_store import BuiltSiteStore
from app.services.business_foundation_store import BusinessFoundationStore
from app.services.image_generation import GeneratedImage, ImageGenerationError
from app.services.image_store import ImageStore
from app.services.model_gateway import (
    ModelReply,
    ProviderBusyError,
    ProviderError,
)
from app.services.nexus_router import get_key_pool
from app.services.site_builder import (
    APP_BUILDING_RULES,
    APP_REVIEW_RULES,
    BUILD_MAX_TOKENS,
    DEFAULT_VIBE,
    INVALID_HTML_MESSAGE,
    NO_PROVIDER_MESSAGE,
    SITE_REVIEW_RULES,
    TRUNCATED_REPLY_MESSAGE,
    WEBSITE_BUILDING_RULES,
    award_bar_issues,
    build_prompt,
    clean_kind,
    clean_vibe,
    detect_kind,
    extract_html,
    html_quick_audit,
    nexus_teal_in_html,
    remove_nexus_teal,
    review_prompt,
    sanitize_site_html,
)

GOOD_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Harbor Coffee Roasters</title>
  <style>
    body { margin: 0; background: #f5efe5; color: #1f1a16; font-family: Georgia, serif; }
    header, section, footer { padding: 48px 8vw; }
    .hero { background: linear-gradient(135deg, #1f2b24, #6b4f3a); color: #fff8ee; }
  </style>
</head>
<body>
  <header class="site-head"><a href="#menu">Menu</a><a href="#contact">Visit</a></header>
  <main>
    <section class="hero" id="hero">
      <h1>Slow-roasted coffee from the harbor</h1>
      <p>Small batches, roasted every Tuesday and delivered across the city.</p>
    </section>
    <section id="menu">
      <h2>This week's menu</h2>
      <p>House filter, oat cortado, and a rotating single origin by the cup.</p>
    </section>
    <section id="contact">
      <h2>Visit the roastery</h2>
      <p>Open daily from 8am at 14 Harbor Lane. Bring a friend.</p>
    </section>
  </main>
  <footer><p>Harbor Coffee Roasters</p></footer>
  <script>document.querySelectorAll('a[href^="#"]').forEach(function (a) { a.addEventListener('click', function (e) { e.preventDefault(); document.querySelector(a.getAttribute('href')).scrollIntoView({ behavior: 'smooth' }); }); });</script>
</body>
</html>
"""

from tests.guide_fixture import GUIDE_SITE_HTML

GOOD_HTML = GUIDE_SITE_HTML

REVISED_SECTION_HTML = GOOD_HTML.replace(
    "<h2>This week's menu</h2>",
    "<h2>Fresh from the roaster</h2>",
).replace(
    "House filter, oat cortado, and a rotating single origin by the cup.",
    "Espresso, pour-over and whole beans roasted on site every week.",
)

DIFFERENT_HTML = GOOD_HTML.replace(
    "<title>Harbor Coffee Roasters</title>",
    "<title>Harbor Coffee Bar</title>",
).replace(
    "<h1>Slow-roasted coffee from the harbor</h1>",
    "<h1>Your neighborhood coffee bar</h1>",
)


class FakePool:
    """Stands in for the account's NexusRoute key pool."""

    def __init__(self, replies: list[str]) -> None:
        self.replies = list(replies)
        self.calls: list[list[dict]] = []
        self.max_tokens: list[int | None] = []

    def has_keys(self) -> bool:
        return True

    def chat(self, messages, mode=None, *, compress=True, stream=False, max_tokens=None):
        self.calls.append([dict(message) for message in messages])
        self.max_tokens.append(max_tokens)
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        return {
            "reply": reply,
            "provider": "groq",
            "provider_name": "Groq",
            "key_label": "Test key",
            "model": "test-model",
            "mode": "fast",
            "latency_ms": 1,
            "tokens": 1,
        }


class FakeGateway:
    """Returns ModelReply values or raises saved exceptions in order."""

    def __init__(self, replies: list[object]) -> None:
        self.replies = list(replies)
        self.calls: list[dict] = []

    def reply(
        self,
        history,
        *,
        context=None,
        image=None,
        skip_examples=False,
        compress_enabled=True,
        max_tokens=None,
        requested_model=None,
    ):
        self.calls.append(
            {
                "history": [dict(item) for item in history],
                "context": context,
                "skip_examples": skip_examples,
                "image": image,
                "max_tokens": max_tokens,
                "requested_model": requested_model,
            }
        )
        if not self.replies:
            raise AssertionError("No fake reply left for this call.")
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(reply, BaseException):
            raise reply
        if isinstance(reply, ModelReply):
            return reply
        return ModelReply(
            text=str(reply),
            source="model",
            routing={"provider": "test-provider", "model": "test-model"},
        )


def build_app(tmp_path: Path, *, hosted: bool = False, gateway=None, pool=None):
    app = create_app([], auth_required=hosted)
    app.state.setup_token = ""
    database = tmp_path / "built-sites.db"
    app.state.database_path = str(database)
    store = BuiltSiteStore(database)
    app.dependency_overrides[get_built_site_store] = lambda: store
    users = UserStore(database)
    app.dependency_overrides[get_user_store] = lambda: users
    if gateway is not None:
        app.dependency_overrides[get_gateway] = lambda: gateway
    if pool is not None:
        app.dependency_overrides[get_key_pool] = lambda: pool
    return app, store, users, database


def client_for(app) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def signup(client: AsyncClient, email: str) -> dict:
    response = await client.post(
        "/api/auth/signup",
        json={"email": email, "password": "a-good-password"},
    )
    assert response.status_code == 201, response.text
    return response.json()["user"]


def test_extract_html_strips_fences_and_requires_a_complete_document() -> None:
    wrapped = f"Here is the page:\n```html\n{GOOD_HTML}\n```\nEnjoy."
    extracted = extract_html(wrapped)
    assert extracted is not None
    assert extracted.startswith("<!DOCTYPE html>")
    assert extracted.rstrip().endswith("</html>")
    assert "Here is the page" not in extracted
    assert extract_html("not html at all") is None
    assert extract_html("<html><body>Missing close</body>") is None
    no_doctype = extract_html("<html><body><h1>Hello</h1></body></html>")
    assert no_doctype is not None and no_doctype.startswith("<!DOCTYPE html>")


@pytest.mark.anyio
async def test_build_uses_nexusroute_pool_and_saves_ready_site(tmp_path) -> None:
    pool = FakePool([GOOD_HTML])
    app, store, _, database = build_app(tmp_path, pool=pool)

    async with client_for(app) as client:
        response = await client.post(
            "/api/built-sites",
            json={
                "prompt": "A warm landing page for Harbor Coffee Roasters with menu and contact",
                "preset": "restaurant",
            },
        )
        assert response.status_code == 201, response.text
        site = response.json()
        assert site["status"] == "ready"
        assert site["title"] == "Harbor Coffee Roasters"
        assert site["provider"] == "groq"
        assert site["model"] == "test-model"
        assert site["vibe"] == "editorial"
        assert site["preset"] == "restaurant"
        assert site["published"] is False
        assert site["slug"] is None
        assert site["error"] is None
        assert "<h1>Slow-roasted coffee from the harbor</h1>" in site["html"]
        assert response.headers["cache-control"] == "no-store"

        listed = await client.get("/api/built-sites")
        detail = await client.get(f"/api/built-sites/{site['id']}")
        assert listed.status_code == 200
        rows = listed.json()
        assert len(rows) == 1
        assert "html" not in rows[0]
        assert rows[0]["id"] == site["id"]
        assert detail.status_code == 200
        assert detail.json()["html"] == site["html"]

    # The real ModelGateway used the NexusRoute pool and the builder rules.
    assert len(pool.calls) == 1
    messages = pool.calls[0]
    assert any(
        message["role"] == "system" and message["content"] == WEBSITE_BUILDING_RULES
        for message in messages
    )
    assert all(message["role"] != "assistant" for message in messages)
    user_text = messages[-1]["content"]
    assert "Harbor Coffee Roasters" in user_text
    assert "Optional starting point: restaurant" in user_text
    assert "Design vibe: Editorial" in user_text
    assert "Plan quietly before writing code" in user_text
    assert "live 3d guide" in user_text.lower()
    assert pool.max_tokens == [BUILD_MAX_TOKENS]

    with closing(sqlite3.connect(database)) as connection:
        columns = {row[1] for row in connection.execute("PRAGMA table_info(built_sites)")}
    assert {
        "id",
        "user_id",
        "title",
        "prompt",
        "html",
        "model",
        "provider",
        "vibe",
        "preset",
        "created_at",
        "updated_at",
    } <= columns
    assert store.get(site["id"], "local-owner")["html"] == site["html"]


@pytest.mark.anyio
async def test_build_passes_the_selected_coding_model_to_the_gateway(tmp_path) -> None:
    gateway = FakeGateway([GOOD_HTML])
    app, _, _, _ = build_app(tmp_path, gateway=gateway)

    async with client_for(app) as client:
        response = await client.post(
            "/api/built-sites",
            json={
                "prompt": "A landing page for a coffee shop",
                "model": "gpt-6.2-astra",
            },
        )
        assert response.status_code == 201, response.text
        assert response.json()["status"] == "ready"

    assert gateway.calls[0]["requested_model"] == "gpt-6.2-astra"


@pytest.mark.anyio
async def test_building_a_quote_draft_links_the_finished_site_to_the_quote(tmp_path) -> None:
    pool = FakePool([GOOD_HTML])
    app, store, _, database = build_app(tmp_path, pool=pool)
    business = BusinessFoundationStore(database)
    quote = business.create_quote(
        "local-owner",
        {
            "name": "Hilal Test",
            "email": "hilal@example.com",
            "business_name": "Harbor Test Bakery",
            "need": "A simple landing page for a Toronto bakery.",
            "budget": "$1,000–$2,500",
            "phone": "+1 416 555 0199",
        },
    )
    draft = store.create(
        prompt=quote["need"],
        title="Harbor Test Bakery — website draft",
        html="",
        status="failed",
        error="Draft from quote — open in Builder to finish.",
        draft=True,
        source_quote_id=quote["id"],
        user_id="local-owner",
    )
    business.update_quote_draft(
        "local-owner", quote["id"], status="started", built_site_id=draft["id"]
    )

    async with client_for(app) as client:
        response = await client.post(
            "/api/built-sites",
            json={"prompt": draft["prompt"], "source_quote_id": quote["id"]},
        )
        assert response.status_code == 201, response.text
        site = response.json()
        assert site["source_quote_id"] == quote["id"]

    updated = business.get_quote("local-owner", quote["id"])
    assert updated["built_site_id"] == site["id"]
    assert updated["built_site_draft"] is False
    assert updated["status"] == "draft_started"
    assert any(item["action"] == "Finished built-site draft" for item in updated["activity"])


@pytest.mark.anyio
async def test_failed_builds_are_saved_as_error_cards(tmp_path) -> None:
    no_model = FakeGateway([ModelReply(text="Placeholder.", source="mock")])
    app, _, _, _ = build_app(tmp_path, gateway=no_model)
    async with client_for(app) as client:
        response = await client.post(
            "/api/built-sites", json={"prompt": "A portfolio for a ceramic artist"}
        )
        assert response.status_code == 201, response.text
        failed = response.json()
        assert failed["status"] == "failed"
        assert failed["html"] == ""
        assert "no model configured" in failed["error"].lower()
        assert failed["published"] is False
        assert failed["slug"] is None

        listed = await client.get("/api/built-sites")
        assert listed.json()[0]["status"] == "failed"
        assert listed.json()[0]["error"] == failed["error"]
        publish = await client.post(f"/api/built-sites/{failed['id']}/publish")
        assert publish.status_code == 409

    provider_down = FakeGateway([ProviderError("All providers are cooling down.")])
    app2, _, _, _ = build_app(tmp_path / "provider", gateway=provider_down)
    async with client_for(app2) as client:
        response = await client.post(
            "/api/built-sites", json={"prompt": "A site for a design studio"}
        )
        assert response.status_code == 201
        failed = response.json()
        assert failed["status"] == "failed"
        assert failed["html"] == ""
        assert "cooling down" in failed["error"].lower()

    bad_html = FakeGateway(["I cannot write HTML today."])
    app3, _, _, _ = build_app(tmp_path / "bad", gateway=bad_html)
    async with client_for(app3) as client:
        response = await client.post(
            "/api/built-sites", json={"prompt": "A site for a neighborhood bakery"}
        )
        assert response.status_code == 201
        failed = response.json()
        assert failed["status"] == "failed"
        assert failed["html"] == ""
        assert failed["error"] == INVALID_HTML_MESSAGE

    # A new store reads the failed cards back with the same honest state.
    reopened = BuiltSiteStore(tmp_path / "provider" / "built-sites.db")
    rows = reopened.list("local-owner")
    assert len(rows) == 1
    assert rows[0]["status"] == "failed"
    assert "cooling down" in (rows[0]["error"] or "").lower()


@pytest.mark.anyio
async def test_truncated_reply_logs_finish_reason_and_saves_honest_error(
    tmp_path, caplog
) -> None:
    truncated = ModelReply(
        text='<!DOCTYPE html><html><head><style>body{',
        source="model",
        routing={"provider": "groq", "model": "openai/gpt-oss-120b"},
        finish_reason="length",
    )
    gateway = FakeGateway([truncated])
    app, _, _, _ = build_app(tmp_path, gateway=gateway)
    with caplog.at_level(logging.WARNING):
        async with client_for(app) as client:
            response = await client.post(
                "/api/built-sites",
                json={"prompt": "A landing page for Maple Bean in Toronto"},
            )
    assert response.status_code == 201, response.text
    failed = response.json()
    assert failed["status"] == "failed"
    assert failed["html"] == ""
    assert failed["provider"] == "groq"
    assert failed["model"] == "openai/gpt-oss-120b"
    assert failed["error"] == TRUNCATED_REPLY_MESSAGE
    assert gateway.calls[0]["max_tokens"] == BUILD_MAX_TOKENS
    messages = " ".join(record.getMessage() for record in caplog.records)
    assert "finish_reason=length" in messages
    assert "reply_len=" in messages


@pytest.mark.anyio
async def test_edit_revise_duplicate_and_delete(tmp_path) -> None:
    gateway = FakeGateway([GOOD_HTML, REVISED_SECTION_HTML, DIFFERENT_HTML])
    app, _, _, _ = build_app(tmp_path, gateway=gateway)

    async with client_for(app) as client:
        created = (
            await client.post(
                "/api/built-sites",
                json={"prompt": "A warm landing page for Harbor Coffee Roasters"},
            )
        ).json()
        site_id = created["id"]

        edited_html = created["html"].replace(
            "<h1>Slow-roasted coffee from the harbor</h1>",
            "<h1>Roasted by hand in Harbor</h1>",
        )
        edited = await client.patch(
            f"/api/built-sites/{site_id}", json={"html": edited_html}
        )
        assert edited.status_code == 200, edited.text
        assert "Roasted by hand in Harbor" in edited.json()["html"]
        assert edited.json()["updated_at"] >= created["updated_at"]

        no_section = await client.post(
            f"/api/built-sites/{site_id}/revise", json={"mode": "section"}
        )
        assert no_section.status_code == 422

        revised = await client.post(
            f"/api/built-sites/{site_id}/revise",
            json={"mode": "section", "section": "Menu"},
        )
        assert revised.status_code == 200, revised.text
        assert "Fresh from the roaster" in revised.json()["html"]
        assert revised.json()["provider"] == "test-provider"
        section_prompt = gateway.calls[1]["history"][-1]["content"]
        assert "Rewrite only the section identified by “Menu”" in section_prompt
        assert "Roasted by hand in Harbor" in section_prompt
        assert gateway.calls[1]["skip_examples"] is True
        assert gateway.calls[1]["context"] == WEBSITE_BUILDING_RULES
        assert gateway.calls[1]["max_tokens"] == BUILD_MAX_TOKENS

        different = await client.post(
            f"/api/built-sites/{site_id}/revise", json={"mode": "different"}
        )
        assert different.status_code == 200, different.text
        assert "Your neighborhood coffee bar" in different.json()["html"]
        assert different.json()["title"] == "Harbor Coffee Bar"
        assert "Make this site clearly different" in gateway.calls[2]["history"][-1]["content"]

        duplicate = await client.post(f"/api/built-sites/{site_id}/duplicate")
        assert duplicate.status_code == 201, duplicate.text
        copy = duplicate.json()
        assert copy["id"] != site_id
        assert copy["title"].endswith(" copy")
        assert copy["published"] is False
        assert copy["slug"] is None
        assert copy["html"] == different.json()["html"]

        deleted_copy = await client.delete(f"/api/built-sites/{copy['id']}")
        assert deleted_copy.status_code == 204
        assert (await client.get(f"/api/built-sites/{site_id}")).status_code == 200

        deleted = await client.delete(f"/api/built-sites/{site_id}")
        assert deleted.status_code == 204
        assert (await client.get(f"/api/built-sites/{site_id}")).status_code == 404
        assert (await client.get("/api/built-sites")).json() == []


@pytest.mark.anyio
async def test_revise_failure_keeps_the_current_site_and_clear_error(tmp_path) -> None:
    gateway = FakeGateway(
        [
            GOOD_HTML,
            ProviderBusyError("The free tier needs a short wait.", retry_after=12),
            ModelReply(text="Placeholder.", source="mock"),
        ]
    )
    app, _, _, _ = build_app(tmp_path, gateway=gateway)
    async with client_for(app) as client:
        created = (
            await client.post("/api/built-sites", json={"prompt": "A coffee site"})
        ).json()

        busy = await client.post(
            f"/api/built-sites/{created['id']}/revise", json={"mode": "different"}
        )
        assert busy.status_code == 429
        assert "short wait" in busy.json()["detail"].lower()
        unchanged = await client.get(f"/api/built-sites/{created['id']}")
        assert unchanged.json()["html"] == created["html"]

        mock = await client.post(
            f"/api/built-sites/{created['id']}/revise", json={"mode": "different"}
        )
        assert mock.status_code == 503
        assert mock.json()["detail"] == NO_PROVIDER_MESSAGE
        unchanged = await client.get(f"/api/built-sites/{created['id']}")
        assert unchanged.json()["html"] == created["html"]
        assert unchanged.json()["status"] == "ready"


@pytest.mark.anyio
async def test_publish_unpublish_and_public_serving(tmp_path) -> None:
    gateway = FakeGateway([GOOD_HTML])
    app, _, _, _ = build_app(tmp_path, gateway=gateway)
    async with client_for(app) as client:
        created = (
            await client.post("/api/built-sites", json={"prompt": "A coffee site"})
        ).json()
        site_id = created["id"]

        before = await client.get("/s/not-published")
        assert before.status_code == 404

        published = await client.post(f"/api/admin/site-reviews/{site_id}/approve")
        assert published.status_code == 200, published.text
        body = published.json()
        slug = body["slug"]
        assert body["published"] is True
        assert slug and slug.startswith("site-")
        assert body["published_at"] is not None

        again = await client.post(f"/api/built-sites/{site_id}/publish")
        assert again.json()["slug"] == slug

        public = await client.get(f"/s/{slug}")
        assert public.status_code == 200
        assert public.headers["content-type"].startswith("text/html")
        assert public.headers["x-content-type-options"] == "nosniff"
        csp = public.headers["content-security-policy"]
        assert "sandbox allow-scripts" in csp
        assert "default-src 'none'" in csp
        assert "form-action 'none'" in csp
        assert "allow-same-origin" not in csp
        assert public.headers["referrer-policy"] == "no-referrer"
        assert public.headers["cache-control"] == "no-store"
        assert "<h1>Slow-roasted coffee from the harbor</h1>" in public.text

        unpublished = await client.post(f"/api/built-sites/{site_id}/unpublish")
        assert unpublished.status_code == 200
        assert unpublished.json()["published"] is False
        assert unpublished.json()["published_at"] is None
        assert (await client.get(f"/s/{slug}")).status_code == 404

        # Publishing again reuses the same address and only serves ready rows.
        republished = await client.post(f"/api/built-sites/{site_id}/publish")
        assert republished.json()["slug"] == slug
        assert (await client.get(f"/s/{slug}")).status_code == 200


@pytest.mark.anyio
async def test_built_sites_and_public_serving_are_scoped_to_their_owner(tmp_path) -> None:
    gateway = FakeGateway([GOOD_HTML])
    app, _, _, _ = build_app(tmp_path, hosted=True, gateway=gateway)

    async with (
        client_for(app) as owner,
        client_for(app) as jane,
        client_for(app) as anon,
    ):
        await signup(owner, "owner@example.com")
        await signup(jane, "jane@example.com")

        created = await owner.post(
            "/api/built-sites", json={"prompt": "A coffee site for the harbor"}
        )
        assert created.status_code == 201, created.text
        site_id = created.json()["id"]
        assert created.json()["html"]

        assert (await jane.get("/api/built-sites")).json() == []
        for method, path in [
            ("GET", f"/api/built-sites/{site_id}"),
            ("PATCH", f"/api/built-sites/{site_id}"),
            ("POST", f"/api/built-sites/{site_id}/revise"),
            ("POST", f"/api/built-sites/{site_id}/duplicate"),
            ("POST", f"/api/built-sites/{site_id}/publish"),
            ("POST", f"/api/built-sites/{site_id}/unpublish"),
            ("DELETE", f"/api/built-sites/{site_id}"),
        ]:
            kwargs = {}
            if method == "PATCH":
                kwargs["json"] = {"html": GOOD_HTML}
            elif path.endswith("/revise"):
                kwargs["json"] = {"mode": "different"}
            response = await jane.request(method, path, **kwargs)
            assert response.status_code == 404, (method, path, response.text)

        assert (await anon.get("/api/built-sites")).status_code == 401
        assert (await anon.post(f"/api/built-sites/{site_id}/publish")).status_code == 401

        published = await owner.post(f"/api/admin/site-reviews/{site_id}/approve")
        assert published.status_code == 200, published.text
        slug = published.json()["slug"]
        # Public serving needs no account, including when the install requires sign-in.
        public = await anon.get(f"/s/{slug}")
        assert public.status_code == 200
        assert "<title>Harbor Coffee Roasters</title>" in public.text
        assert len(gateway.calls) == 1


@pytest.mark.anyio
async def test_build_uses_chosen_vibe_and_self_review_fixes_from_screenshots(tmp_path) -> None:
    polished_html = GOOD_HTML.replace(
        "<h1>Slow-roasted coffee from the harbor</h1>",
        "<h1>Roasted by hand, poured with care</h1>",
    )
    gateway = FakeGateway([GOOD_HTML, polished_html])
    app, _, _, _ = build_app(tmp_path, gateway=gateway)
    async with client_for(app) as client:
        created = (
            await client.post(
                "/api/built-sites",
                json={
                    "prompt": "A 3D launch page for a mechanical keyboard",
                    "preset": "product launch",
                    "vibe": "award",
                },
            )
        ).json()
        assert created["status"] == "ready"
        assert created["vibe"] == "award"
        assert created["preset"] == "product launch"
        build_text = gateway.calls[0]["history"][-1]["content"]
        assert "Design vibe: 3D / award" in build_text
        assert "live 3d guide" in build_text.lower()
        assert "Optional starting point: product launch" in build_text
        assert "replace it completely" in build_text.lower()
        assert gateway.calls[0]["context"] == WEBSITE_BUILDING_RULES
        assert gateway.calls[0]["max_tokens"] == BUILD_MAX_TOKENS

        screenshot = "data:image/jpeg;base64,ZmFrZS1jb250YWN0LXNoZWV0"
        response = await client.post(
            f"/api/built-sites/{created['id']}/review",
            json={
                "audit": {
                    "issues": ["Phone 390px: sideways scroll (520px wide vs 390px)."],
                    "desktop": {"width": 1440, "overflow": False},
                    "phone": {"width": 390, "overflow": True, "scrollWidth": 520},
                },
                "screenshot": screenshot,
            },
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["reviewed"] is True
        assert body["changed"] is True
        assert body["used_vision"] is True
        assert "Roasted by hand, poured with care" in body["site"]["html"]
        assert body["site"]["vibe"] == "award"
        assert body["site"]["reviewed"] is True
        assert body["site"]["review_changed"] is True
        assert "screenshots" in body["notes"][0].lower()
        assert any("sideways scroll" in issue for issue in body["issues"])

        review_call = gateway.calls[1]
        assert review_call["context"] == SITE_REVIEW_RULES
        assert review_call["image"] == screenshot
        assert review_call["max_tokens"] == BUILD_MAX_TOKENS
        review_text = review_call["history"][-1]["content"]
        assert "contact sheet" in review_text.lower()
        assert "sideways scroll" in review_text
        assert "Design vibe: 3D / award" in review_text
        assert "A 3D launch page for a mechanical keyboard" in review_text

        saved = await client.get(f"/api/built-sites/{created['id']}")
        assert saved.json()["html"] == body["site"]["html"]
        assert saved.json()["vibe"] == "award"
        assert saved.json()["reviewed"] is True
        assert saved.json()["review_changed"] is True


@pytest.mark.anyio
async def test_review_falls_back_to_text_when_vision_is_rejected(tmp_path) -> None:
    polished_html = GOOD_HTML.replace("Harbor Coffee Roasters</title>", "Harbor Coffee</title>")
    gateway = FakeGateway(
        [
            GOOD_HTML,
            ProviderError("This model does not accept images."),
            polished_html,
        ]
    )
    app, _, _, _ = build_app(tmp_path, gateway=gateway)
    async with client_for(app) as client:
        created = (
            await client.post("/api/built-sites", json={"prompt": "A coffee site"})
        ).json()
        response = await client.post(
            f"/api/built-sites/{created['id']}/review",
            json={
                "audit": {"issues": ["Phone 390px: tiny hero headline."]},
                "screenshot": "data:image/jpeg;base64,ZmFrZQ==",
            },
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["reviewed"] is True
        assert body["used_vision"] is False
        assert body["changed"] is True
        assert "Harbor Coffee</title>" in body["site"]["html"]
        assert "audit" in body["notes"][0].lower()
        assert gateway.calls[1]["image"] == "data:image/jpeg;base64,ZmFrZQ=="
        assert gateway.calls[2]["image"] is None
        assert gateway.calls[2]["max_tokens"] == BUILD_MAX_TOKENS
        assert "Screenshots are not attached" in gateway.calls[2]["history"][-1]["content"]


@pytest.mark.anyio
async def test_review_falls_back_on_busy_or_non_html_vision_reply(tmp_path) -> None:
    polished_html = GOOD_HTML.replace("Harbor Coffee Roasters</title>", "Harbor Coffee Bar</title>")
    for index, vision_reply in enumerate(
        [ProviderBusyError("Vision route is busy.", retry_after=12), "<html><body>partial page"]
    ):
        gateway = FakeGateway([GOOD_HTML, vision_reply, polished_html])
        app, _, _, _ = build_app(tmp_path / f"case-{index}", gateway=gateway)
        async with client_for(app) as client:
            created = (
                await client.post("/api/built-sites", json={"prompt": "A coffee site"})
            ).json()
            response = await client.post(
                f"/api/built-sites/{created['id']}/review",
                json={
                    "audit": {"issues": ["Phone 390px: weak hierarchy."]},
                    "screenshot": "data:image/jpeg;base64,ZmFrZQ==",
                },
            )
            assert response.status_code == 200, response.text
            body = response.json()
            assert body["reviewed"] is True
            assert body["used_vision"] is False
            assert body["changed"] is True
            assert "Harbor Coffee Bar</title>" in body["site"]["html"]
            assert gateway.calls[1]["image"] == "data:image/jpeg;base64,ZmFrZQ=="
            assert gateway.calls[2]["image"] is None


@pytest.mark.anyio
async def test_review_validates_input_and_rejects_failed_sites(tmp_path) -> None:
    gateway = FakeGateway([GOOD_HTML])
    app, _, _, _ = build_app(tmp_path, gateway=gateway)
    async with client_for(app) as client:
        created = (
            await client.post("/api/built-sites", json={"prompt": "A coffee site"})
        ).json()
        bad = await client.post(
            f"/api/built-sites/{created['id']}/review",
            json={"screenshot": "data:text/html;base64,PHNjcmlwdD4="},
        )
        assert bad.status_code == 422
        assert "data URL" in bad.json()["detail"]
        assert len(gateway.calls) == 1

    failed_app, _, _, _ = build_app(tmp_path / "failed", gateway=FakeGateway(["not html"]))
    async with client_for(failed_app) as client:
        failed = (
            await client.post("/api/built-sites", json={"prompt": "A coffee site"})
        ).json()
        response = await client.post(
            f"/api/built-sites/{failed['id']}/review", json={"audit": {}}
        )
        assert response.status_code == 409


def test_legacy_built_sites_table_gains_new_columns(tmp_path) -> None:
    database = tmp_path / "legacy.db"
    with closing(sqlite3.connect(database)) as connection:
        connection.execute(
            "CREATE TABLE built_sites ("
            "id TEXT PRIMARY KEY, user_id TEXT NOT NULL DEFAULT 'local-owner',"
            "title TEXT NOT NULL, prompt TEXT NOT NULL, html TEXT NOT NULL DEFAULT '',"
            "model TEXT NOT NULL DEFAULT '', provider TEXT NOT NULL DEFAULT '',"
            "status TEXT NOT NULL DEFAULT 'ready', error TEXT, slug TEXT UNIQUE,"
            "published INTEGER NOT NULL DEFAULT 0, published_at TEXT,"
            "created_at TEXT NOT NULL, updated_at TEXT NOT NULL)"
        )
        connection.commit()
    BuiltSiteStore(database)
    with closing(sqlite3.connect(database)) as connection:
        columns = {
            str(row[1]) for row in connection.execute("PRAGMA table_info(built_sites)")
        }
    assert {"kind", "vibe", "preset", "reviewed", "review_changed"} <= columns


def test_design_prompt_defaults_and_static_audit_find_template_slop() -> None:
    assert clean_vibe(None) == DEFAULT_VIBE == "editorial"
    assert clean_vibe("something-else") == "editorial"
    award = build_prompt("A live 3D product page", vibe="award")
    assert "Design vibe: 3D / award" in award
    assert "live 3d guide" in award.lower()
    assert "id=\"close-up\"" in award
    assert "Design vibe: Clean" in build_prompt("A quiet studio", vibe="clean")
    assert "Optional starting point: agency" in build_prompt("A studio", preset="agency")
    assert "never copy a template" in build_prompt("A studio", preset="agency").lower()

    import re as _re
    purple_slop = _re.sub(
        r"<link[^>]+fonts\.(?:googleapis|gstatic)\.com[^>]*>", "", GOOD_HTML
    ).replace(
        "</style>",
        ".hero { background: linear-gradient(135deg, #7c3aed, #a855f7); } "
        "body { font-family: system-ui, sans-serif; } </style>",
    ).replace(
        "Small batches, roasted every Tuesday and delivered across the city.",
        "Lorem ipsum dolor sit amet \U0001f680",
    ).replace(
        '<a href="#menu">Menu</a>', '<a href="#missing">Menu</a><img src="https://example.com/a.jpg">',
    )
    issues = html_quick_audit(purple_slop)
    assert any("Purple/indigo" in issue for issue in issues)
    assert any("Emoji" in issue for issue in issues)
    assert any("filler copy" in issue.lower() for issue in issues)
    assert any("system fonts" in issue for issue in issues)
    assert any("missing an alt" in issue for issue in issues)
    assert any("missing ids" in issue for issue in issues)
    assert any("External image" in issue for issue in issues)


@pytest.mark.anyio
async def test_followup_change_updates_the_real_site(tmp_path) -> None:
    gateway = FakeGateway([GOOD_HTML, DIFFERENT_HTML])
    app, _, _, _ = build_app(tmp_path, gateway=gateway)
    async with client_for(app) as client:
        created = (
            await client.post("/api/built-sites", json={"prompt": "A coffee site"})
        ).json()
        site_id = created["id"]

        missing = await client.post(
            f"/api/built-sites/{site_id}/revise",
            json={"mode": "followup", "instruction": "   "},
        )
        assert missing.status_code == 422

        changed = await client.post(
            f"/api/built-sites/{site_id}/revise",
            json={"mode": "followup", "instruction": "Make the hero bigger and change colors"},
        )
        assert changed.status_code == 200, changed.text
        body = changed.json()
        assert "Your neighborhood coffee bar" in body["html"]
        assert body["status"] == "ready"
        prompt_text = gateway.calls[1]["history"][-1]["content"]
        assert "Make the hero bigger and change colors" in prompt_text
        assert "Apply this change from the owner" in prompt_text
        assert "Slow-roasted coffee from the harbor" in prompt_text

        saved = await client.get(f"/api/built-sites/{site_id}")
        assert saved.json()["html"] == body["html"]


PLAIN_STARTER_HTML = """<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>FourCents - Custom Software</title>
<style>
body{margin:0;background:#fff;color:#111;font-family:Inter,Arial,sans-serif}
.wrap{max-width:1100px;margin:0 auto;padding:80px 24px}
h1{font-family:'Playfair Display',serif;font-size:72px;line-height:1}
.card{border:1px solid #111;border-radius:2px;padding:24px}
.pill{border-radius:2px;padding:8px 14px;border:1px solid #111}
</style></head>
<body>
<header><div class="wrap"><strong>FourCents</strong></div></header>
<section id="hero"><div class="wrap"><h1>Custom software for Toronto</h1><p>We design and build web apps, mobile apps and websites for growing teams in Toronto.</p><a class="pill" href="#contact">Start a project</a></div></section>
<section id="services"><div class="wrap"><h2>Services</h2><p>Web apps, mobile apps, product strategy and websites.</p><div class="card">Product engineering</div></div></section>
<section id="work"><div class="wrap"><h2>Selected work</h2><p>Recent projects for local companies and startups.</p><div class="card">Case study</div></div></section>
<section id="process"><div class="wrap"><h2>How we work</h2><p>Discover, design, build, launch and improve.</p><div class="card">Weekly delivery</div></div></section>
<section id="contact"><div class="wrap"><h2>Let's talk</h2><p>Tell us about your next product.</p><div class="card">hello@fourcents.ca</div></div></section>
<footer><div class="wrap"><p>FourCents, Toronto</p></div></footer>
</body></html>"""

RICH_SHOWCASE_HTML = """<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Harbor Clay Studio</title>
<style>
:root{--r-md:24px;--r-lg:32px;--r-pill:999px;--clay:#b85c38;--ink:#1d1713;--paper:#f6eee2}
body{margin:0;background:var(--paper);color:var(--ink);font-family:'DM Sans',Arial,sans-serif}
.hero-grid{display:grid;grid-template-columns:1.05fr .95fr;gap:48px;padding:120px 6vw 80px}
.hero-card{border-radius:var(--r-lg);background:linear-gradient(135deg,#f1d9c5,#e5a57c);padding:32px}
.btn{border-radius:var(--r-pill);background:var(--clay);color:#fff;padding:14px 24px;display:inline-flex}
.pill{border-radius:999px;background:#fff3e4;padding:8px 14px}
.visual{border-radius:28px 28px 28px 10px;overflow:hidden;background:radial-gradient(circle at 30% 30%,#f7cba4,#b85c38)}
.mosaic{display:grid;grid-template-columns:1.2fr .8fr;gap:24px;padding:80px 6vw}
.stat-band{border-radius:var(--r-md);background:var(--ink);color:#fff;padding:36px}
.contact-card{border-radius:var(--r-md);background:#fff;padding:40px}
@keyframes floaty{0%,100%{transform:translateY(0)}50%{transform:translateY(-10px)}}
.visual svg{display:block;width:100%;height:auto;animation:floaty 6s ease-in-out infinite}
@media (prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}
:focus-visible{outline:2px solid var(--clay);outline-offset:3px}
</style></head>
<body>
<section class="hero"><div class="hero-grid"><div><span class="pill">Leslieville, Toronto</span><h1>Clay with a little wildness.</h1><p>Small-batch tableware and weekend classes in a sunlit studio on Queen Street East.</p><a class="btn" href="#contact">Book a class</a></div><div class="visual"><svg role="img" aria-label="Hand-thrown clay bowl with wild glaze" viewBox="0 0 600 480"><defs><linearGradient id="g1" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#f6d7ba"/><stop offset="1" stop-color="#8e3f23"/></linearGradient></defs><rect width="600" height="480" fill="url(#g1)"/><circle cx="300" cy="250" r="170" fill="#f3e3d2"/><ellipse cx="300" cy="262" rx="118" ry="92" fill="#b85c38"/><path d="M190 250 Q300 330 410 250" stroke="#4a2415" stroke-width="10" fill="none"/><path d="M220 180 Q300 130 380 180" stroke="#fff4e7" stroke-width="8" fill="none"/></svg></div></div></section>
<section class="services"><div class="hero-card"><h2>Throw, glaze, fire.</h2><div class="bento"><article class="pill">Beginner wheel</article><article class="pill">Glaze lab</article></div></div></section>
<section class="work"><div class="mosaic"><figure class="visual"><svg role="img" aria-label="Glazed vase" viewBox="0 0 400 300"><rect width="400" height="300" fill="#d98b62"/><path d="M150 60 Q200 20 250 60 L270 240 Q200 280 130 240 Z" fill="#f4e7d8"/><circle cx="200" cy="150" r="30" fill="#70805a"/></svg></figure><div class="stat-band"><p class="pill">12 years</p><strong>4,800</strong><p>bowls made by hand in Leslieville.</p></div></div></section>
<section class="contact"><div class="contact-card"><h2>Come make something.</h2><p>Weekend classes and studio visits on Queen Street East.</p></div></section>
<script>document.querySelectorAll('details').forEach(function (item) { item.addEventListener('toggle', function () {}); });</script>
</body></html>"""


def test_static_audit_enforces_the_quality_bar_on_plain_sites() -> None:
    plain = "\n".join(html_quick_audit(PLAIN_STARTER_HTML)).lower()
    assert "almost no rounded corners" in plain
    assert "no real visual artwork" in plain
    assert "repeat the same layout" in plain
    assert "thin draft" in plain
    assert "glitch motion found" not in plain

    rich = "\n".join(html_quick_audit(RICH_SHOWCASE_HTML)).lower()
    assert "almost no rounded corners" not in rich
    assert "no real visual artwork" not in rich
    assert "repeat the same layout" not in rich
    assert "glitch motion found" not in rich
    assert "nexus brand teal found" not in rich


def test_design_prompts_require_the_live_3d_guide_site() -> None:
    rules = WEBSITE_BUILDING_RULES.lower()
    assert "live 3d site guide" in rules
    assert "no video files and no downloaded models" in rules
    assert "meshphysicalmaterial" in rules
    assert "pmrem" in rules
    assert "scroll" in rules and "camera" in rules
    assert "hero, close-up, apart, around, rebuild, outro" in rules
    assert "rounded shapes" in rules
    assert "no [data-reveal]" in rules
    assert "no template copy" in rules
    assert "never use nexus brand teal" in rules
    assert "art panel" in rules
    review_rules = SITE_REVIEW_RULES.lower()
    assert "live 3d guide review" in review_rules
    assert "no loud sci-fi" in review_rules
    assert "no glitch" in review_rules

    editorial = build_prompt("A studio site for a Toronto software team", vibe="editorial").lower()
    assert "quality bar" in editorial
    assert "rounded" in editorial
    assert "live 3d guide" in editorial
    assert "no placeholder copy" in editorial
    assert "no glitch/count-up" in editorial
    review = review_prompt(RICH_SHOWCASE_HTML, "A studio site", "Desktop audit", static_issues=[]).lower()
    assert "live 3d guide" in review
    assert "loud sci-fi" in review
    assert "second pass" not in review
    second = review_prompt(
        RICH_SHOWCASE_HTML,
        "A studio site",
        "Desktop audit",
        static_issues=["Page is only 4,000 characters; this is a thin draft."],
        second_pass=True,
    ).lower()
    assert "second pass" in second
    assert "thin draft" in second


def test_review_issues_keep_static_design_checks_first() -> None:
    audit = {"issues": [f"Browser issue {index}" for index in range(25)]}
    issues = _review_issues(audit, ["No real visual artwork found."])
    assert issues[0] == "No real visual artwork found."
    assert len(issues) == 18
    assert issues[1] == "Browser issue 0"


@pytest.mark.anyio
async def test_review_rework_pass_clears_award_bar_gaps(tmp_path) -> None:
    rich = GUIDE_SITE_HTML.replace(
        "<title>Harbor Coffee Roasters</title>", "<title>Harbor Clay Studio</title>"
    ).replace(
        "<h1>Slow-roasted coffee from the harbor</h1>", "<h1>Harbor Clay Studio</h1>"
    ).replace(
        "</style>", "/*" + " layout-refinement " * 700 + "*/</style>", 1
    )
    polished = rich.replace("<h1>Harbor Clay Studio</h1>", "<h1>Harbor Clay Studio, reworked</h1>")
    assert len(rich) > 12_000
    assert award_bar_issues(rich) == []
    assert award_bar_issues(PLAIN_STARTER_HTML)
    gateway = FakeGateway([rich, PLAIN_STARTER_HTML, polished])
    app, _, _, _ = build_app(tmp_path, gateway=gateway)
    async with client_for(app) as client:
        created = (
            await client.post(
                "/api/built-sites",
                json={"prompt": "A pottery studio site in Leslieville", "vibe": "editorial"},
            )
        ).json()
        response = await client.post(
            f"/api/built-sites/{created['id']}/review",
            json={"audit": {"issues": []}},
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["reviewed"] is True
        assert body["changed"] is True
        assert "Harbor Clay Studio" in body["site"]["html"]
        assert len(gateway.calls) == 3
        retry_call = gateway.calls[2]
        assert retry_call["context"] == SITE_REVIEW_RULES
        assert retry_call["image"] is None
        assert retry_call["max_tokens"] == BUILD_MAX_TOKENS
        retry_text = retry_call["history"][-1]["content"].lower()
        assert "second pass" in retry_text
        assert "thin draft" in retry_text
        assert any(
            "second award-bar pass" in note.lower() for note in body["notes"]
        )
        assert not any("still remain" in note.lower() for note in body["notes"])
        assert not any("still remain" in note.lower() for note in body["notes"])


APP_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Harbor Quote Calculator</title>
  <meta property="og:image" content="https://example.com/app-share.png">
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link href="https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;600;700&family=Schibsted+Grotesk:wght@600;700&display=swap" rel="stylesheet">
  <style>
    :root{--teal:#5ff0d3;--violet:#a78bfa;--ink:#0b1519;--panel:#122228;--text:#eefaf7;--muted:#9fb5b1;--r-md:20px;--r-lg:28px;--r-pill:999px}
    *{box-sizing:border-box}
    body{margin:0;background:radial-gradient(circle at 15% 0%,rgba(95,240,211,.12),transparent 40%),var(--ink);color:var(--text);font-family:'DM Sans',Arial,sans-serif}
    .app{display:grid;grid-template-columns:240px 1fr;min-height:100dvh}
    .sidebar{background:#0e1c21;border-right:1px solid rgba(255,255,255,.08);padding:24px;border-radius:0 var(--r-lg) var(--r-lg) 0}
    .brand{display:flex;align-items:center;gap:10px;font-family:'Schibsted Grotesk',Arial,sans-serif;font-weight:700}
    .nav button{display:flex;width:100%;gap:10px;align-items:center;padding:12px 14px;border:0;border-radius:16px;background:transparent;color:var(--muted);font:inherit;cursor:pointer}
    .nav button.active{background:rgba(95,240,211,.14);color:#e9fffb}
    .main{padding:28px;display:grid;gap:20px;min-width:0}
    .topbar{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap}
    .card{background:linear-gradient(160deg,#14272d,#0f1d22);border:1px solid rgba(255,255,255,.08);border-radius:var(--r-lg);padding:22px;animation:rise .28s ease-out both}
    .grid{display:grid;grid-template-columns:1.1fr .9fr;gap:20px}
    label{display:grid;gap:6px;font-size:13px;color:var(--muted)}
    input,select,textarea{width:100%;padding:12px 14px;border-radius:14px;border:1px solid rgba(255,255,255,.14);background:#0b171b;color:var(--text);font:inherit}
    .btn{border:0;border-radius:var(--r-pill);padding:12px 20px;background:var(--teal);color:#06231d;font-weight:700;cursor:pointer;min-height:44px}
    .btn.secondary{background:rgba(167,139,250,.16);color:#efe9ff;border:1px solid rgba(167,139,250,.4)}
    .total{font-family:'Schibsted Grotesk',Arial,sans-serif;font-size:44px;color:var(--teal)}
    .badge{display:inline-flex;padding:5px 10px;border-radius:var(--r-pill);background:rgba(167,139,250,.16);color:#efe9ff;font-size:12px}
    .row{display:flex;gap:10px;flex-wrap:wrap}
    .toast{border-radius:16px;padding:12px 14px;background:rgba(95,240,211,.12);color:#d9fff8}
    @keyframes rise{from{opacity:0;transform:translateY(8px)}to{opacity:1;transform:none}}
    :focus-visible{outline:3px solid var(--teal);outline-offset:3px}
    @media (max-width:760px){.app{grid-template-columns:1fr}.sidebar{border-radius:0}.grid{grid-template-columns:1fr}.main{padding:16px}}
    @media (prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}
    /*PAD*/
  </style>
</head>
<body>
  <div class="app">
    <aside class="sidebar">
      <div class="brand"><svg role="img" aria-label="Harbor logo" viewBox="0 0 24 24" width="24" height="24"><circle cx="12" cy="12" r="10" fill="#5ff0d3"/><path d="M7 13h10" stroke="#06231d" stroke-width="2"/></svg>Harbor Move</div>
      <nav class="nav" aria-label="Main">
        <button class="active" type="button" data-view="quote"><svg aria-hidden="true" viewBox="0 0 24 24" width="20" height="20"><path d="M4 6h16M4 12h16M4 18h10" stroke="currentColor" stroke-width="2"/></svg>Quote calculator</button>
        <button type="button" data-view="requests"><svg aria-hidden="true" viewBox="0 0 24 24" width="20" height="20"><path d="M5 5h14v14H5z" stroke="currentColor" stroke-width="2"/></svg>Requests</button>
      </nav>
    </aside>
    <main class="main">
      <header class="topbar"><div><p class="badge">Toronto moving quotes</p><h1>Instant quote calculator</h1></div><button class="btn secondary" id="reset" type="button">Reset</button></header>
      <section class="grid" aria-label="Quote calculator">
        <form class="card" id="quote-form">
          <h2>Move details</h2>
          <label for="home-size">Home size<select id="home-size"><option value="1">Studio</option><option value="2">One bedroom</option><option value="3">Two bedroom</option></select></label>
          <label for="distance">Distance (km)<input id="distance" type="number" min="1" value="12"></label>
          <label for="notes">Notes<textarea id="notes" rows="2">Fragile boxes</textarea></label>
          <div class="row"><button class="btn" type="submit">Save request</button><button class="btn secondary" id="clear" type="button">Clear</button></div>
        </form>
        <div class="card" aria-live="polite"><h2>Estimated total</h2><p class="total" id="total">$540</p><p id="summary">One bedroom · 12 km</p><div class="toast" id="toast" hidden>Request saved.</div></div>
      </section>
    </main>
  </div>
  <script>
    (function(){
      var state = { size: 2, distance: 12, requests: [] };
      var total = document.getElementById('total');
      var summary = document.getElementById('summary');
      var toast = document.getElementById('toast');
      function render(){
        var price = 120 + state.size * 140 + state.distance * 5;
        total.textContent = '$' + price;
        summary.textContent = (state.size === 1 ? 'Studio' : state.size === 2 ? 'One bedroom' : 'Two bedroom') + ' · ' + state.distance + ' km';
      }
      document.getElementById('home-size').addEventListener('change', function(e){ state.size = Number(e.target.value); render(); });
      document.getElementById('distance').addEventListener('input', function(e){ state.distance = Number(e.target.value) || 0; render(); });
      document.getElementById('quote-form').addEventListener('submit', function(e){ e.preventDefault(); state.requests.push({ size: state.size, distance: state.distance }); toast.hidden = false; toast.textContent = 'Request saved (' + state.requests.length + ').'; });
      document.getElementById('clear').addEventListener('click', function(){ document.getElementById('notes').value = ''; toast.hidden = true; });
      document.getElementById('reset').addEventListener('click', function(){ state.size = 2; state.distance = 12; document.getElementById('home-size').value = '2'; document.getElementById('distance').value = '12'; render(); });
      document.querySelectorAll('.nav button').forEach(function(btn){ btn.addEventListener('click', function(){ document.querySelectorAll('.nav button').forEach(function(b){ b.classList.remove('active'); }); btn.classList.add('active'); }); });
      render();
    })();
  </script>
</body>
</html>
""".replace("/*PAD*/", "/*" + " layout-polish " * 900 + "*/")


def test_app_kind_detection_prompts_and_static_audit() -> None:
    assert clean_kind("app") == "app"
    assert clean_kind("site") == "site"
    assert clean_kind(None) == "site"
    assert detect_kind("A quote calculator for a moving company") == "app"
    assert detect_kind("A booking form for a barber shop") == "app"
    assert detect_kind("A client portal for a law firm") == "app"
    assert detect_kind("A dashboard for weekly sales") == "app"
    assert detect_kind("A landing page with a contact form") == "site"
    assert detect_kind("A warm landing page for a coffee shop") == "site"

    app_prompt = build_prompt(
        "A quote calculator for movers", preset="quote calculator", kind="app"
    )
    assert "working single-page web app" in app_prompt
    assert "not a marketing landing page" in app_prompt
    assert "5ff0d3" in app_prompt
    assert "localStorage" in app_prompt
    assert "App preset: quote calculator" in app_prompt
    assert "App bar" in app_prompt
    assert "award bar" in APP_BUILDING_RULES.lower()
    assert "dead button" in APP_REVIEW_RULES.lower()
    assert "5ff0d3" in APP_BUILDING_RULES
    assert "violet" in APP_BUILDING_RULES.lower()
    assert html_quick_audit(APP_HTML, kind="app") == []
    assert award_bar_issues(APP_HTML, kind="app") == []

    thin = APP_HTML.replace("/*" + " layout-polish " * 900 + "*/", "")
    thin_issues = "\n".join(html_quick_audit(thin, kind="app")).lower()
    assert "thin draft" in thin_issues
    broken = (
        APP_HTML.replace("#5ff0d3", "#ff0000")
        .replace("95,240,211", "255,0,0")
        .replace("addEventListener", "noop")
        .replace("<svg", "<span")
        .replace("</svg>", "</span>")
    )
    broken_issues = "\n".join(html_quick_audit(broken, kind="app")).lower()
    assert "teal primary accent" in broken_issues
    assert "no event handlers" in broken_issues
    assert "no real svg icons" in broken_issues


@pytest.mark.anyio
async def test_app_build_review_publish_and_no_sale_watch(tmp_path) -> None:
    polished = APP_HTML.replace("Instant quote calculator", "Instant moving quote")
    gateway = FakeGateway([APP_HTML, GOOD_HTML, polished])
    app, _, _, _ = build_app(tmp_path, gateway=gateway)
    async with client_for(app) as client:
        created = (
            await client.post(
                "/api/built-sites",
                json={
                    "prompt": "A quote calculator app for a Toronto moving company",
                    "preset": "quote calculator",
                },
            )
        ).json()
        assert created["status"] == "ready"
        assert created["kind"] == "app"
        assert gateway.calls[0]["context"] == APP_BUILDING_RULES
        build_text = gateway.calls[0]["history"][-1]["content"]
        assert "working single-page web app" in build_text
        assert "App preset: quote calculator" in build_text

        # An explicit Site pick overrides app-sounding prompt words.
        site = (
            await client.post(
                "/api/built-sites",
                json={"prompt": "A dashboard for a bakery", "kind": "site"},
            )
        ).json()
        assert site["kind"] == "site"
        assert gateway.calls[1]["context"] == WEBSITE_BUILDING_RULES

        reviewed = await client.post(
            f"/api/built-sites/{created['id']}/review",
            json={
                "audit": {
                    "issues": [
                        "Phone 390px: dead button(s) did not change state — Save request."
                    ]
                }
            },
        )
        assert reviewed.status_code == 200, reviewed.text
        body = reviewed.json()
        assert body["reviewed"] is True
        assert body["changed"] is True
        assert body["site"]["kind"] == "app"
        assert "Instant moving quote" in body["site"]["html"]
        assert gateway.calls[2]["context"] == APP_REVIEW_RULES
        review_text = gateway.calls[2]["history"][-1]["content"].lower()
        assert "dead button" in review_text
        assert "single-page app" in review_text

        watch = await client.post(
            f"/api/built-sites/{created['id']}/watches",
            json={"url": "https://example.com/item"},
        )
        assert watch.status_code == 409
        assert "not apps" in watch.json()["detail"].lower()
        watch_check = await client.post(
            f"/api/built-sites/{created['id']}/watches/check"
        )
        assert watch_check.status_code == 409

        duplicate = await client.post(f"/api/built-sites/{created['id']}/duplicate")
        assert duplicate.status_code == 201
        assert duplicate.json()["kind"] == "app"

        published = await client.post(f"/api/admin/site-reviews/{created['id']}/approve")
        assert published.status_code == 200, published.text
        slug = published.json()["slug"]
        public = await client.get(f"/s/{slug}")
        assert public.status_code == 200
        assert "Instant moving quote" in public.text
        unpublished = await client.post(f"/api/built-sites/{created['id']}/unpublish")
        assert unpublished.status_code == 200
        assert unpublished.json()["published"] is False
        assert (await client.get(f"/s/{slug}")).status_code == 404


@pytest.mark.anyio
async def test_app_quote_build_marks_quote_with_built_app_activity(tmp_path) -> None:
    gateway = FakeGateway([APP_HTML])
    app, store, _, database = build_app(tmp_path, gateway=gateway)
    business = BusinessFoundationStore(database)
    quote = business.create_quote(
        "local-owner",
        {
            "name": "Hilal Test",
            "email": "hilal@example.com",
            "business_name": "Willow & Stone Salon",
            "need": "A booking app for a Toronto salon.",
            "budget": "$1,000–$2,500",
            "phone": "+1 416 555 0199",
        },
    )
    draft = store.create(
        prompt=quote["need"],
        title="Willow & Stone Salon — app draft",
        html="",
        status="failed",
        error="Draft from quote — open in Builder to finish.",
        draft=True,
        kind="app",
        source_quote_id=quote["id"],
        user_id="local-owner",
    )
    business.update_quote_draft(
        "local-owner", quote["id"], status="started", built_site_id=draft["id"]
    )

    async with client_for(app) as client:
        response = await client.post(
            "/api/built-sites",
            json={
                "prompt": draft["prompt"],
                "kind": "app",
                "source_quote_id": quote["id"],
            },
        )
        assert response.status_code == 201, response.text
        site = response.json()
        assert site["kind"] == "app"

    updated = business.get_quote("local-owner", quote["id"])
    assert updated["built_site_id"] == site["id"]
    assert any(item["action"] == "Finished built-app draft" for item in updated["activity"])
    assert any("(app " in item["detail"] for item in updated["activity"])


def test_nexus_teal_check_and_sanitizer_remove_teal_and_test_emails() -> None:
    teal_html = GOOD_HTML.replace(
        "</style>",
        ".hero { color: #5ff0d3; background: rgba(95, 240, 211, 0.35); }"
        ".hero a:hover { color: #77f7dd; } "
        ".grad { background: linear-gradient(90deg, #3ec8a5, #5ff0d3); } </style>",
    )
    issues = "\n".join(html_quick_audit(teal_html))
    assert "Nexus brand teal found" in issues
    assert nexus_teal_in_html(teal_html) is True
    cleaned = remove_nexus_teal(teal_html, "A Toronto bakery with bread and pastries")
    assert nexus_teal_in_html(cleaned) is False
    assert "#b5653d" in cleaned
    assert "#9a5231" in cleaned
    assert "rgba(181, 101, 61, 0.35)" in cleaned

    dirty = GOOD_HTML.replace(
        "<p>Open daily from 8am at 14 Harbor Lane. Bring a friend.</p>",
        '<p>Open daily at 14 Harbor Lane. Email aq-live-123@nexuscore.test.</p>'
        '<p>Email: <a href="mailto:aq-live-123@nexuscore.test">aq-live-123@nexuscore.test</a></p>'
        "<p>Email: aq@nexuscore.test</p>",
    )
    safe = sanitize_site_html(dirty, "coffee roastery")
    assert "nexuscore.test" not in safe
    assert "mailto:" not in safe
    assert "Test email address found" not in "\n".join(html_quick_audit(safe))


def test_site_audit_flags_placeholder_test_email_form_and_glitch_motion() -> None:
    bad = (
        GOOD_HTML.replace("</style>", ".g { color: #77f7dd; } </style>")
        .replace(
            "</section>",
            '<div>Art panel: hand-shaped loaf on a floured board</div>'
            "<form><button type=\"submit\">Send</button></form>"
            "<p>Contact aq-live-1797455735@nexuscore.test</p></section>",
            1,
        )
        .replace(
            "</body>",
            "<script>document.querySelector('form').addEventListener('submit', "
            "function (e) { e.preventDefault(); }); "
            "document.body.setAttribute('data-reveal', '1');"
            "</script></body>",
        )
    )
    issues = "\n".join(html_quick_audit(bad))
    assert "Nexus brand teal found" in issues
    assert "Placeholder art label found" in issues
    assert "Test email address found" in issues
    assert "Local-only form found" in issues
    assert "Glitch motion found" in issues
    prefixes = "\n".join(award_bar_issues(bad))
    assert "Nexus brand teal found" in prefixes
    assert "Glitch motion found" in prefixes


SLOT_HTML = GOOD_HTML.replace(
    "</style>",
    ".hero { color: #5ff0d3; } "
    ".site-photo { border-radius: 28px; overflow: hidden; min-height: 220px; } </style>",
).replace(
    '<section class="hero" id="hero">',
    '<section class="hero" id="hero">'
    '<figure class="site-photo" data-site-image data-image-section="hero" '
    'data-image-prompt="Sourdough loaf on a wooden board" '
    'data-image-alt="Sourdough loaf on a wooden board"></figure>',
)


def _fake_generated_image(*args, **kwargs) -> GeneratedImage:
    return GeneratedImage(
        content=b"\xff\xd8\xff\xe0fake-jpeg-bytes",
        mime_type="image/jpeg",
        provider="pollinations",
        prompt=str(kwargs.get("prompt") or (args[0] if args else "")),
        width=1024,
        height=768,
    )


@pytest.mark.anyio
async def test_build_removes_teal_fills_photo_slot_and_serves_asset(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(image_generation, "generate_image", _fake_generated_image)
    gateway = FakeGateway([SLOT_HTML])
    app, store, _, database = build_app(tmp_path, gateway=gateway)
    async with client_for(app) as client:
        response = await client.post(
            "/api/built-sites",
            json={"prompt": "A Toronto bakery site with sourdough and pastries"},
        )
        assert response.status_code == 201, response.text
        site = response.json()
        html = site["html"]
        assert "#5ff0d3" not in html
        assert "#b5653d" in html
        assert "data-site-image" not in html
        assert "/s/assets/" in html
        assert 'alt="Sourdough loaf on a wooden board"' in html
        assert "data:image/jpeg;base64," not in html

        assets = ImageStore(database).list_for_site(site["id"])
        assert len(assets) == 1
        asset_id = assets[0]["id"]
        fetched = await client.get(f"/s/assets/{asset_id}")
        assert fetched.status_code == 200
        assert fetched.headers["content-type"].startswith("image/jpeg")
        assert fetched.content == b"\xff\xd8\xff\xe0fake-jpeg-bytes"
        assert "immutable" in fetched.headers["cache-control"]
        assert (await client.get("/s/assets/not-a-real-id")).status_code == 404


@pytest.mark.anyio
async def test_build_image_slot_failure_falls_back_to_plain_shape(tmp_path, monkeypatch) -> None:
    def fail(*args, **kwargs):
        raise ImageGenerationError("image service down")

    monkeypatch.setattr(image_generation, "generate_image", fail)
    gateway = FakeGateway([SLOT_HTML])
    app, _, _, _ = build_app(tmp_path, gateway=gateway)
    async with client_for(app) as client:
        response = await client.post(
            "/api/built-sites",
            json={"prompt": "A Toronto bakery site"},
        )
        assert response.status_code == 201, response.text
        html = response.json()["html"]
        assert "data-site-image" not in html
        assert "/s/assets/" not in html
        assert "site-photo is-empty" in html
        assert "Art panel" not in html


@pytest.mark.anyio
async def test_generate_image_endpoint_caps_and_reports_safe_failure(tmp_path, monkeypatch) -> None:
    gateway = FakeGateway([GOOD_HTML])
    app, store, _, database = build_app(tmp_path, gateway=gateway)
    async with client_for(app) as client:
        created = (
            await client.post("/api/built-sites", json={"prompt": "A Toronto bakery site"})
        ).json()
        site_id = created["id"]

        monkeypatch.setattr(image_generation, "generate_image", _fake_generated_image)
        response = await client.post(
            f"/api/built-sites/{site_id}/images",
            json={"section": "hero", "alt": "Warm rye loaf on a board"},
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["inserted"] is True
        assert body["count"] == 1
        assert body["limit"] == 6
        assert body["asset"]["url"].endswith(f"/s/assets/{body['asset']['id']}")
        assert "site-photo" in body["site"]["html"]
        assert 'alt="Warm rye loaf on a board"' in body["site"]["html"]

        def fail(*args, **kwargs):
            raise ImageGenerationError("Pollinations did not answer in time.")

        monkeypatch.setattr(image_generation, "generate_image", fail)
        failed = await client.post(
            f"/api/built-sites/{site_id}/images", json={"section": "menu"}
        )
        assert failed.status_code == 502
        assert "did not answer" in failed.json()["detail"]

        image_store = ImageStore(database)
        while image_store.count_for_site(site_id) < 6:
            image_store.save(
                user_id="local-owner",
                prompt="extra",
                content=b"\xff\xd8\xff\xe0extra",
                mime_type="image/jpeg",
                site_id=site_id,
                width=1024,
                height=768,
                provider="pollinations",
            )
        capped = await client.post(
            f"/api/built-sites/{site_id}/images", json={"section": "story"}
        )
        assert capped.status_code == 409
        assert "6 generated images" in capped.json()["detail"]
