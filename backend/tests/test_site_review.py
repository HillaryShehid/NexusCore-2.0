"""Owner site review: approve publishes, reject saves lessons, builder uses 3."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.auth import get_user_store
from app.api.built_sites import get_built_site_store
from app.api.chat import get_gateway
from app.db import LOCAL_USER_ID
from app.main import create_app
from app.services.auth_store import UserStore
from app.services.built_site_store import BuiltSiteStore
from app.services.business_foundation_store import BusinessFoundationStore
from app.services.launch_checklist import enforce_launch_checklist, evaluate_build
from app.services.site_guide import evaluate_guide
from app.services.site_review import SiteLessonStore
from tests.guide_fixture import GUIDE_SITE_HTML

pytestmark = pytest.mark.anyio

GOOD_HTML = GUIDE_SITE_HTML
NO_GUIDE_HTML = (
    GOOD_HTML.replace("<canvas", "<div data-no-canvas")
    .replace("</canvas>", "</div>")
    .replace("THREE.WebGLRenderer", "NoRenderer")
)


class FakeGateway:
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
        from app.services.model_gateway import ModelReply

        self.calls.append(
            {
                "history": [dict(item) for item in history],
                "context": context,
                "image": image,
                "max_tokens": max_tokens,
            }
        )
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        return ModelReply(
            text=str(reply),
            source="model",
            routing={"provider": "test-provider", "model": "test-model"},
        )


def make_app(tmp_path: Path, gateway: FakeGateway | None = None):
    app = create_app([], auth_required=False)
    app.state.setup_token = ""
    database = tmp_path / "site-review.db"
    app.state.database_path = str(database)
    store = BuiltSiteStore(database)
    users = UserStore(database)
    app.dependency_overrides[get_built_site_store] = lambda: store
    app.dependency_overrides[get_user_store] = lambda: users
    if gateway is not None:
        app.dependency_overrides[get_gateway] = lambda: gateway
    return app, store, database


async def test_unapproved_site_cannot_publish_and_owner_approve_publishes(tmp_path) -> None:
    gateway = FakeGateway([GOOD_HTML])
    app, store, _database = make_app(tmp_path, gateway)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        created = (await client.post("/api/built-sites", json={"prompt": "A coffee site"})).json()
        site_id = created["id"]
        assert created["owner_approved"] is False
        assert created["published"] is False

        blocked = await client.post(f"/api/built-sites/{site_id}/publish")
        assert blocked.status_code == 409
        assert blocked.json()["detail"] == (
            "Waiting for your OK. The owner must approve this site before it can publish."
        )
        assert store.get(site_id, LOCAL_USER_ID)["published"] is False

        review = await client.get(f"/api/admin/site-reviews/{site_id}")
        assert review.status_code == 200, review.text
        body = review.json()
        assert body["title"] == created["title"]
        assert body["customer"] == "No customer linked"
        assert body["guide_passed"] is True
        assert body["guide_missing"] == []
        assert body["owner_approved"] is False

        approved = await client.post(f"/api/admin/site-reviews/{site_id}/approve")
        assert approved.status_code == 200, approved.text
        published = approved.json()
        assert published["owner_approved"] is True
        assert published["published"] is True
        assert published["slug"]
        assert published["published_at"] is not None

        public = await client.get(f"/s/{published['slug']}")
        assert public.status_code == 200


async def test_guide_gate_still_blocks_publish_after_owner_approves(tmp_path) -> None:
    app, store, _database = make_app(tmp_path)
    guarded_html = enforce_launch_checklist(NO_GUIDE_HTML, kind="site")
    assert evaluate_build(guarded_html)["launch_ready"] is True
    assert evaluate_guide(guarded_html)["passed"] is False
    site = store.create(
        prompt="A coffee site",
        title="Bad guide site",
        html=guarded_html,
        status="ready",
        user_id=LOCAL_USER_ID,
    )
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        review = await client.get(f"/api/admin/site-reviews/{site['id']}")
        assert review.status_code == 200, review.text
        assert review.json()["guide_passed"] is False
        assert review.json()["guide_missing"]

        approved = await client.post(f"/api/admin/site-reviews/{site['id']}/approve")
        assert approved.status_code == 409, approved.text
        detail = approved.json()["detail"]
        assert "live 3D guide check" in detail
        assert approved.status_code != 200

        saved = store.get(site["id"], LOCAL_USER_ID)
        assert saved["owner_approved"] is True
        assert saved["published"] is False
        assert saved["slug"] is None


async def test_reject_keeps_site_unpublished_and_saves_every_lesson(tmp_path) -> None:
    app, store, database = make_app(tmp_path)
    guarded_html = enforce_launch_checklist(NO_GUIDE_HTML, kind="site")
    site = store.create(
        prompt="A coffee site",
        title="Harbor draft",
        html=guarded_html,
        preset="restaurant",
        status="ready",
        user_id=LOCAL_USER_ID,
    )
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        review = (await client.get(f"/api/admin/site-reviews/{site['id']}")).json()
        assert review["guide_passed"] is False
        assert review["guide_missing"]

        empty = await client.post(
            f"/api/admin/site-reviews/{site['id']}/reject",
            json={"lesson": "   "},
        )
        assert empty.status_code == 422

        first = await client.post(
            f"/api/admin/site-reviews/{site['id']}/reject",
            json={"lesson": "Do not hide the real product behind a dark hero."},
        )
        assert first.status_code == 200, first.text
        first_body = first.json()
        assert first_body["site"]["published"] is False
        assert first_body["site"]["owner_approved"] is False
        lesson_one = first_body["lesson"]
        assert lesson_one["site_name"] == "Harbor draft"
        assert lesson_one["lesson"] == "Do not hide the real product behind a dark hero."
        assert lesson_one["guide_passed"] is False
        assert lesson_one["guide_missing"] == review["guide_missing"]
        assert lesson_one["day"] == date.today().isoformat()

        second = await client.post(
            f"/api/admin/site-reviews/{site['id']}/reject",
            json={"lesson": "The hero must show the real product in 3D."},
        )
        assert second.status_code == 200, second.text
        lesson_two = second.json()["lesson"]
        assert lesson_two["id"] != lesson_one["id"]

        listed = await client.get("/api/admin/site-lessons")
        assert listed.status_code == 200
        rows = listed.json()
        assert [row["id"] for row in rows] == [lesson_two["id"], lesson_one["id"]]
        assert rows[1]["lesson"] == "Do not hide the real product behind a dark hero."
        assert len(SiteLessonStore(database).list_lessons(LOCAL_USER_ID)) == 2

        removed = await client.delete(f"/api/admin/site-lessons/{lesson_one['id']}")
        assert removed.status_code == 204
        rows = (await client.get("/api/admin/site-lessons")).json()
        assert [row["id"] for row in rows] == [lesson_two["id"]]
        missing = await client.delete(f"/api/admin/site-lessons/{lesson_one['id']}")
        assert missing.status_code == 404


async def test_next_build_for_same_customer_gets_the_lesson_in_its_prompt(tmp_path) -> None:
    gateway = FakeGateway([GOOD_HTML, GOOD_HTML])
    app, _store, database = make_app(tmp_path, gateway)
    quote = BusinessFoundationStore(database).create_quote(
        LOCAL_USER_ID,
        {
            "name": "Hana Sato",
            "email": "hana@example.com",
            "business_name": "Willow & Stone Coffee",
            "need": "A warm 3D coffee site.",
        },
    )
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        first = (
            await client.post(
                "/api/built-sites",
                json={
                    "prompt": "A coffee site for Willow & Stone",
                    "preset": "restaurant",
                    "source_quote_id": quote["id"],
                },
            )
        ).json()
        review = (await client.get(f"/api/admin/site-reviews/{first['id']}")).json()
        assert review["customer"] == "Willow & Stone Coffee"
        assert review["guide_passed"] is True

        rejected = await client.post(
            f"/api/admin/site-reviews/{first['id']}/reject",
            json={
                "lesson": "do not use stock photos of empty offices. The hero must show the real product in 3D."
            },
        )
        assert rejected.status_code == 200, rejected.text

        second = await client.post(
            "/api/built-sites",
            json={
                "prompt": "A second coffee site for Willow & Stone",
                "preset": "restaurant",
                "source_quote_id": quote["id"],
            },
        )
        assert second.status_code == 201, second.text
        prompt_text = gateway.calls[-1]["history"][-1]["content"]
        assert "Lessons from rejected sites" in prompt_text
        assert "- do not use stock photos of empty offices. The hero must show the real product in 3D." in prompt_text


async def test_only_the_three_newest_matching_lessons_reach_the_prompt(tmp_path) -> None:
    gateway = FakeGateway([GOOD_HTML])
    app, _store, database = make_app(tmp_path, gateway)
    lesson_store = SiteLessonStore(database)
    site = {"id": "old-site", "title": "Old coffee site"}
    for index in range(1, 5):
        lesson_store.add_lesson(
            LOCAL_USER_ID,
            site={**site, "id": f"old-{index}"},
            customer="Willow & Stone Coffee",
            customer_key="willow & stone coffee",
            site_type="restaurant",
            site_type_key="restaurant",
            guide={"passed": False, "missing": ["Missing real 3D product."]},
            lesson=f"Lesson number {index}: avoid mistake {index}.",
            day=f"2026-12-1{index}",
        )
    # A lesson for another customer and type must not enter this prompt.
    lesson_store.add_lesson(
        LOCAL_USER_ID,
        site={"id": "other", "title": "Other"},
        customer="Other Customer",
        customer_key="other customer",
        site_type="agency",
        site_type_key="agency",
        guide={"passed": False, "missing": []},
        lesson="This unrelated agency lesson must stay out.",
    )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        built = await client.post(
            "/api/built-sites",
            json={"prompt": "Another coffee site", "preset": "restaurant"},
        )
        assert built.status_code == 201, built.text
        prompt_text = gateway.calls[-1]["history"][-1]["content"]
        assert "Lesson number 4" in prompt_text
        assert "Lesson number 3" in prompt_text
        assert "Lesson number 2" in prompt_text
        assert "Lesson number 1" not in prompt_text
        assert "This unrelated agency lesson must stay out." not in prompt_text
        assert prompt_text.count("\n- Lesson number") == 3


async def test_site_review_and_lessons_are_owner_only(tmp_path) -> None:
    gateway = FakeGateway([GOOD_HTML])
    app = create_app([], auth_required=True)
    app.state.setup_token = "setup-code"
    database = tmp_path / "owner-only.db"
    app.state.database_path = str(database)
    store = BuiltSiteStore(database)
    users = UserStore(database)
    app.dependency_overrides[get_built_site_store] = lambda: store
    app.dependency_overrides[get_user_store] = lambda: users
    app.dependency_overrides[get_gateway] = lambda: gateway

    async with (
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as owner,
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as jane,
    ):
        owner_signup = await owner.post(
            "/api/auth/signup",
            json={
                "email": "owner@example.com",
                "password": "a-good-password",
                "setup_token": "setup-code",
            },
        )
        assert owner_signup.status_code == 201, owner_signup.text
        owner_token = owner_signup.json()["token"]
        jane_signup = await jane.post(
            "/api/auth/signup",
            json={
                "email": "jane@example.com",
                "password": "a-good-password",
                "setup_token": "setup-code",
            },
        )
        assert jane_signup.status_code == 201, jane_signup.text
        jane_token = jane_signup.json()["token"]
        owner_headers = {"Authorization": f"Bearer {owner_token}"}
        jane_headers = {"Authorization": f"Bearer {jane_token}"}

        created = await owner.post(
            "/api/built-sites",
            headers=owner_headers,
            json={"prompt": "A coffee site"},
        )
        assert created.status_code == 201, created.text
        site_id = created.json()["id"]

        assert (
            await jane.get(f"/api/admin/site-reviews/{site_id}", headers=jane_headers)
        ).status_code == 403
        assert (
            await jane.post(
                f"/api/admin/site-reviews/{site_id}/approve", headers=jane_headers
            )
        ).status_code == 403
        assert (
            await jane.post(
                f"/api/admin/site-reviews/{site_id}/reject",
                headers=jane_headers,
                json={"lesson": "Not mine."},
            )
        ).status_code == 403
        assert (
            await jane.get("/api/admin/site-lessons", headers=jane_headers)
        ).status_code == 403
        assert (
            await jane.delete("/api/admin/site-lessons/1", headers=jane_headers)
        ).status_code == 403

        owner_review = await owner.get(
            f"/api/admin/site-reviews/{site_id}", headers=owner_headers
        )
        assert owner_review.status_code == 200, owner_review.text
