"""Legal launch checklist: data, checks, storage and Builder enforcement."""

from __future__ import annotations

import json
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
from app.services.launch_checklist import (
    CHECKLIST_ITEMS,
    CONTACT_EMAIL,
    evaluate_build,
    fix_safe_gaps,
)
from app.services.model_gateway import ModelReply
from tests.guide_fixture import decorate_with_guide

pytestmark = pytest.mark.anyio

PASS_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Harbor Coffee Roasters</title>
  <style>
    :focus-visible { outline: 3px solid #1f5f8b; outline-offset: 2px; }
    body { margin: 0; background: #fff8ee; color: #1f1a16; font-family: Georgia, serif; }
    .hero { background: #2f2a24; color: #fff8ee; padding: 32px 6vw; }
    header, section, footer { padding: 28px 6vw; }
  </style>
</head>
<body>
  <header>
    <nav aria-label="Main"><a href="#about">About</a> <a href="#beans">Beans</a> <a href="#contact">Contact</a></nav>
  </header>
  <main>
    <section class="hero" id="hero">
      <h1>Slow-roasted coffee from the harbor</h1>
      <p>Small batches roasted every Tuesday and delivered across the city.</p>
      <img src="beans.jpg" alt="Fresh roasted coffee beans in a bowl" width="1200" height="800">
    </section>
    <section id="about">
      <h2>About the roastery</h2>
      <p>We roast in small batches and sell direct to people in the neighbourhood.</p>
    </section>
    <section id="beans">
      <h2>Beans and prices</h2>
      <p>A bag of house blend costs $18 total, all fees included. Ask for a refund or cancel within 14 days of payment by emailing tzhhmsites@agentmail.to. Refunds are paid within 14 days.</p>
    </section>
    <section id="privacy" data-legal-page="privacy">
      <h2>Privacy Policy</h2>
      <p>This site is run by TZHHMsites, operated by Hilal Shahid. Contact us at tzhhmsites@agentmail.to.</p>
      <p>We collect only the details you send us, such as your name, email address and message, and we use them to reply and provide the service you asked for. We store data only as long as needed, protect it with access controls and retain it only for that purpose.</p>
      <p>We do not sell data. We share it only with service providers that host the site, send email or process payments when needed. This site uses no non-essential cookies or trackers.</p>
      <p>Email tzhhmsites@agentmail.to to ask for your account or personal data to be deleted or corrected. We reply within 30 days and confirm when the request is complete.</p>
      <p>This site is not directed to children under 13. Contact us if a child sent personal data and we will delete it.</p>
    </section>
    <section id="terms" data-legal-page="terms">
      <h2>Terms of Service</h2>
      <p>By using this site you agree to these terms and the Acceptable Use policy. You are responsible for what you send and must follow our rules. We may suspend or close accounts that break these rules.</p>
      <p>Where we take payment, the full price is shown before you pay. You may ask for a refund or cancel within 14 days of payment. You keep ownership of content you upload and give us permission to use it only to provide the service.</p>
      <p>To the extent the law allows, we are not liable for indirect losses. These terms are governed by the laws that apply where the business operates. Talk to us first about any dispute.</p>
    </section>
    <section id="acceptable-use" data-legal-page="acceptable-use">
      <h2>Acceptable Use</h2>
      <p>You must not use this site for anything illegal or harmful. You must not send spam, upload malware, harass anyone, collect personal data without permission or interfere with the site.</p>
    </section>
    <section id="ai-disclaimer">
      <h2>AI disclaimer</h2>
      <p>Some content may be created with AI. AI can be wrong. A person should check it before relying on it.</p>
    </section>
    <section id="credits">
      <h2>Credits and licences</h2>
      <p>Built with NexusRoute. NexusRoute includes OmniRoute code, Copyright (c) 2026 diegosouzapw, used under the MIT License. Fonts are used under the SIL Open Font License.</p>
    </section>
  </main>
  <footer id="contact">
    <p>Operated by TZHHMsites, run by Hilal Shahid. Contact: <a href="mailto:tzhhmsites@agentmail.to">tzhhmsites@agentmail.to</a>.</p>
    <nav aria-label="Legal"><a href="#privacy">Privacy</a> <a href="#terms">Terms</a> <a href="#acceptable-use">Acceptable Use</a> <a href="#credits">Credits</a></nav>
  </footer>
</body>
</html>
"""

PASS_HTML = decorate_with_guide(PASS_HTML)

FAIL_HTML = decorate_with_guide("""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Bad App</title>
  <style>
    body { background: #ffffff; color: #c8c8c8; font-family: Arial, sans-serif; }
  </style>
  <script async src="https://www.googletagmanager.com/gtag/js?id=G-TEST"></script>
</head>
<body>
  <header><a href="#privacy">Privacy</a></header>
  <main>
    <h1>Best in the world app</h1>
    <h3>Heading level skipped</h3>
    <p>Trusted by 10,000 happy customers. Award-winning. 100% secure. Our AI is 100% accurate.</p>
    <img src="hero.jpg">
    <div onclick="doThing()">Click me</div>
    <blockquote>“Best app ever!” — John Doe, Sample customer. 5 out of 5 stars.</blockquote>
    <p>Only 2 left! Hurry, offer ends in 10 minutes.</p>
    <form>
      <label for="email">Email</label><input id="email" type="email" name="email">
      <input type="date" name="date_of_birth" aria-label="Date of birth">
      <label><input type="checkbox" name="newsletter" checked> Send me newsletter and marketing offers</label>
      <button type="submit">Join the newsletter</button>
    </form>
    <section id="pricing"><h2>Tickets</h2><p>$30 ticket plus $5 service fee added at checkout.</p></section>
    <footer><p>HillaryShehid, tzhhmsites, hello@example.test</p></footer>
  </main>
</body>
</html>
""")

SIMPLE_SITE_HTML = """<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Simple Site</title>
<style>body { background: #fff8ee; color: #1f1a16; }</style></head>
<body><main><h1>Simple site</h1><p>Real copy for a small local business.</p></main></body>
</html>
"""
SIMPLE_SITE_HTML = decorate_with_guide(SIMPLE_SITE_HTML)

SIMPLE_APP_HTML = """<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Simple App</title>
<style>body { background: #0b1519; color: #eefaf7; } :focus-visible { outline: 3px solid #5ff0d3; }</style></head>
<body><main><h1>Simple app</h1><p>This app adds numbers.<label for="n">Number</label><input id="n" type="number"></main></body>
</html>
"""


class FakeGateway:
    def __init__(self, replies: list[str]) -> None:
        self.replies = list(replies)

    def reply(self, history, *, context=None, **kwargs):
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        return ModelReply(
            text=reply,
            source="model",
            routing={"provider": "test-provider", "model": "test-model"},
        )


def make_app(tmp_path: Path, gateway=None):
    app = create_app([], auth_required=False)
    app.state.setup_token = ""
    database = tmp_path / "checklist.db"
    app.state.database_path = str(database)
    store = BuiltSiteStore(database)
    users = UserStore(database)
    app.dependency_overrides[get_built_site_store] = lambda: store
    app.dependency_overrides[get_user_store] = lambda: users
    if gateway is not None:
        app.dependency_overrides[get_gateway] = lambda: gateway
    return app, store, database


async def build_site(client: AsyncClient, kind: str = "site") -> dict:
    response = await client.post(
        "/api/built-sites",
        json={"prompt": "A simple local business site", "kind": kind},
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_checklist_data_has_twenty_ordered_points() -> None:
    assert len(CHECKLIST_ITEMS) == 20
    assert [item["id"] for item in CHECKLIST_ITEMS] == list(range(1, 21))
    for item in CHECKLIST_ITEMS:
        assert item["title"]
        assert item["why"]
        assert item["must_contain"]
        assert item["severity"] in ("required", "recommended")
    required = [item["id"] for item in CHECKLIST_ITEMS if item["severity"] == "required"]
    recommended = [item["id"] for item in CHECKLIST_ITEMS if item["severity"] == "recommended"]
    assert required == [1, 3, 5, 7, 8, 9, 10, 11, 12, 13, 14, 15, 17, 18, 19, 20]
    assert recommended == [2, 4, 6, 16]


def test_passing_fixture_passes_every_point() -> None:
    result = evaluate_build(PASS_HTML)
    failed = [(point["id"], point["reason"]) for point in result["points"] if not point["passed"]]
    assert failed == []
    assert result["passed"] is True
    assert result["launch_ready"] is True
    assert result["total"] == 20
    assert result["required_total"] == 16
    assert result["recommended_total"] == 4


def test_failing_fixture_fails_required_and_recommended_points() -> None:
    result = evaluate_build(FAIL_HTML, kind="app")
    assert result["launch_ready"] is False
    assert result["passed"] is False
    for point_id in (1, 3, 5, 7, 8, 9, 10, 11, 12, 13, 14, 15, 17, 18, 19, 20):
        assert point_id in result["required_failed"], point_id
    for point_id in (2, 4, 6, 16):
        assert point_id in result["recommended_failed"], point_id
    for point in result["points"]:
        assert point["reason"].strip()


def test_safe_fixes_add_legal_baseline_and_keep_risky_gaps() -> None:
    simple = SIMPLE_SITE_HTML.replace("Simple site", "Simple site: best in the world")
    fixed, fixed_ids = fix_safe_gaps(simple)
    result = evaluate_build(fixed)
    assert fixed_ids
    assert 'id="privacy"' in fixed
    assert 'id="terms"' in fixed
    assert 'id="acceptable-use"' in fixed
    assert "Hilal Shahid" in fixed
    assert "TZHHMsites" in fixed
    assert CONTACT_EMAIL in fixed
    assert "AI can be wrong" in fixed
    assert "OmniRoute" in fixed and "MIT" in fixed
    # The unprovable claim is risky and stays for the owner.
    claim = next(point for point in result["points"] if point["id"] == 14)
    assert claim["passed"] is False
    assert result["launch_ready"] is False
    assert 14 not in result["auto_fixable_ids"]


def test_identity_normalized_by_safe_fix() -> None:
    html = SIMPLE_SITE_HTML.replace(
        "Real copy for a small local business.",
        "HillaryShehid at tzhhmsites, hello@example.test.",
    )
    fixed, _ids = fix_safe_gaps(html)
    assert "HillaryShehid" not in fixed
    assert "Hillary Shehid" not in fixed
    assert "hello@example.test" not in fixed
    assert "Hilal Shahid" in fixed
    assert "TZHHMsites" in fixed
    assert CONTACT_EMAIL in fixed
    identity = next(point for point in evaluate_build(fixed)["points"] if point["id"] == 15)
    assert identity["passed"] is True


async def test_checklist_is_saved_per_build_and_old_builds_show_it(tmp_path) -> None:
    app, store, database = make_app(tmp_path, gateway=FakeGateway([PASS_HTML]))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        first = store.create(prompt="Failing first build", html=FAIL_HTML, kind="site")
        assert first["launch_ready"] is False
        assert first["checklist"]["launch_ready"] is False
        history = store.checklist_history(first["id"], first["user_id"])
        assert len(history) == 1
        assert history[0]["launch_ready"] is False

        updated = store.save_html(first["id"], first["user_id"], PASS_HTML)
        assert updated["launch_ready"] is True
        history = store.checklist_history(first["id"], first["user_id"])
        assert len(history) == 2
        assert any(run["launch_ready"] is False for run in history)
        assert any(run["launch_ready"] is True for run in history)

        # A second build keeps its own saved result.
        second = await build_site(client)
        response = await client.get(f"/api/built-sites/{second['id']}/checklist")
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["launch_ready"] is True
        assert len(body["points"]) == 20
        assert body["checked_at"]

        old = store.create(prompt="Old build row", html=PASS_HTML, kind="site")
        with closing(sqlite3.connect(database)) as connection:
            connection.execute(
                "UPDATE built_sites SET checklist_json = '', checklist_checked_at = NULL,"
                " checklist_html_hash = '', launch_ready = 0 WHERE id = ?",
                (old["id"],),
            )
            connection.execute(
                "DELETE FROM built_site_checklists WHERE site_id = ?",
                (old["id"],),
            )
            connection.commit()
        detail = await client.get(f"/api/built-sites/{old['id']}")
        assert detail.status_code == 200
        assert detail.json()["checklist"]["launch_ready"] is True
        assert len(store.checklist_history(old["id"], old["user_id"])) == 1


async def test_builder_refuses_launch_ready_and_publish_when_required_fails(tmp_path) -> None:
    fail_build = FAIL_HTML.replace('<img src="hero.jpg">', '<img src="hero.jpg" alt="Hero">')
    # The first build gets one design taste fix round; the fix reply still fails
    # the launch checklist, then the second build receives the passing page.
    gateway = FakeGateway([fail_build, fail_build, PASS_HTML])
    app, store, _database = make_app(tmp_path, gateway=gateway)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        failing = await build_site(client)
        # Builder still adds the safe legal baseline, but risky gaps remain.
        assert 'id="privacy"' in failing["html"]
        assert failing["launch_ready"] is False
        assert failing["checklist"]["launch_ready"] is False
        assert failing["checklist"]["required_failed"]

        refused = await client.post(f"/api/built-sites/{failing['id']}/launch-ready")
        assert refused.status_code == 409, refused.text
        detail = refused.json()["detail"]
        assert detail["required_failed"]
        assert detail["failed_titles"]

        publish = await client.post(f"/api/built-sites/{failing['id']}/publish")
        assert publish.status_code == 409
        assert "launch checklist" in publish.json()["detail"].lower()

        passed = await build_site(client)
        assert passed["launch_ready"] is True
        assert passed["checklist"]["launch_ready"] is True
        marked = await client.post(f"/api/built-sites/{passed['id']}/launch-ready")
        assert marked.status_code == 200, marked.text
        assert marked.json()["launch_ready"] is True
        assert marked.json()["launch_ready_at"] is not None
        published = await client.post(f"/api/admin/site-reviews/{passed['id']}/approve")
        assert published.status_code == 200, published.text


async def test_builder_enforces_checklist_for_sites_and_apps(tmp_path) -> None:
    gateway = FakeGateway([SIMPLE_SITE_HTML, SIMPLE_APP_HTML])
    app, _store, _database = make_app(tmp_path, gateway=gateway)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        site = await build_site(client, kind="site")
        app_site = await build_site(client, kind="app")
    for built in (site, app_site):
        html = built["html"]
        assert built["status"] == "ready"
        assert 'id="privacy"' in html
        assert 'id="terms"' in html
        assert 'id="acceptable-use"' in html
        assert "TZHHMsites" in html
        assert "Hilal Shahid" in html
        assert CONTACT_EMAIL in html
        assert "AI can be wrong" in html
        assert "MIT" in html and "OmniRoute" in html
        assert built["checklist"] is not None
        assert built["checklist"]["launch_ready"] is True
        assert built["launch_ready"] is True
        assert built["checklist_checked_at"]


async def test_fix_endpoint_fixes_only_safe_gaps(tmp_path) -> None:
    app, store, _database = make_app(tmp_path)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        site = store.create(prompt="Needs legal pages", html=SIMPLE_SITE_HTML, kind="site")
        assert site["launch_ready"] is False
        fixed = await client.post(f"/api/built-sites/{site['id']}/checklist/fix")
        assert fixed.status_code == 200, fixed.text
        body = fixed.json()
        assert body["fixed_ids"]
        assert body["remaining_required"] == []
        assert body["site"]["launch_ready"] is True
        assert 'id="privacy"' in body["site"]["html"]
