"""Websites builder: NexusRoute builds, saved errors, publish and public serving."""

from __future__ import annotations

import logging
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.auth import get_user_store
from app.api.built_sites import get_built_site_store
from app.api.chat import get_gateway
from app.main import create_app
from app.services.auth_store import UserStore
from app.services.built_site_store import BuiltSiteStore
from app.services.model_gateway import (
    ModelReply,
    ProviderBusyError,
    ProviderError,
)
from app.services.nexus_router import get_key_pool
from app.services.site_builder import (
    BUILD_MAX_TOKENS,
    DEFAULT_VIBE,
    INVALID_HTML_MESSAGE,
    NO_PROVIDER_MESSAGE,
    SITE_REVIEW_RULES,
    TRUNCATED_REPLY_MESSAGE,
    WEBSITE_BUILDING_RULES,
    build_prompt,
    clean_vibe,
    extract_html,
    html_quick_audit,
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
    ):
        self.calls.append(
            {
                "history": [dict(item) for item in history],
                "context": context,
                "skip_examples": skip_examples,
                "image": image,
                "max_tokens": max_tokens,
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
    if hosted:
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
    assert "Style preset: restaurant" in user_text
    assert "Design vibe: Editorial" in user_text
    assert "Plan quietly before writing code" in user_text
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

        published = await client.post(f"/api/built-sites/{site_id}/publish")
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

        published = await owner.post(f"/api/built-sites/{site_id}/publish")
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
        assert "MeshPhysicalMaterial" in build_text
        assert "Style preset: product launch" in build_text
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
    assert {"vibe", "preset", "reviewed", "review_changed"} <= columns


def test_design_prompt_defaults_and_static_audit_find_template_slop() -> None:
    assert clean_vibe(None) == DEFAULT_VIBE == "editorial"
    assert clean_vibe("something-else") == "editorial"
    award = build_prompt("A live 3D product page", vibe="award")
    assert "Design vibe: 3D / award" in award
    assert "MeshPhysicalMaterial" in award
    assert "Design vibe: Clean" in build_prompt("A quiet studio", vibe="clean")
    assert "Style preset: agency" in build_prompt("A studio", preset="agency")

    purple_slop = GOOD_HTML.replace(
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
    assert any("prefers-reduced-motion" in issue for issue in issues)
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
