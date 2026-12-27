"""First-party visitor counts: Worker beacon, public hit and private summary."""

from __future__ import annotations

from contextlib import closing

from fastapi.testclient import TestClient

from app.api.auth import AuthUser, get_current_user
from app.core.config import settings
from app.db import LOCAL_USER_ID, connect
from app.main import create_app
from app.services import cloudflare_service
from app.services.auth_store import UserStore
from app.services.built_site_store import BuiltSiteStore


def _setup(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_BEST_SELF_GOALS", "0")
    monkeypatch.setenv("NEXUS_SWARM_SCHEDULER", "0")
    db = tmp_path / "visits.db"
    app = create_app([], auth_required=False)
    app.state.setup_token = ""
    app.state.database_path = str(db)
    monkeypatch.setattr(settings, "database_path", str(db))
    UserStore(db)
    app.dependency_overrides[get_current_user] = lambda: AuthUser(
        id=LOCAL_USER_ID, display_name="Hilal Shahid", is_admin=True, local=True
    )
    return app, db


def _published_site(db) -> dict:
    store = BuiltSiteStore(db)
    site = store.create(
        prompt="A coffee site for Harbor Coffee.",
        title="Harbor Coffee",
        html="<html><body><h1>Harbor Coffee</h1></body></html>",
        model="test-model",
        provider="test",
        status="ready",
        user_id=LOCAL_USER_ID,
    )
    with closing(connect(db)) as connection:
        connection.execute(
            "UPDATE built_sites SET published = 1, slug = 'harbor-coffee',"
            " worker_name = 'harbor-coffee', worker_url = 'https://harbor-coffee.hilalinventions.workers.dev',"
            " publish_provider = 'cloudflare_worker', publish_status = 'live' WHERE id = ?",
            (site["id"],),
        )
        connection.commit()
    return site


def test_worker_script_adds_first_party_counter_without_cookies() -> None:
    script = cloudflare_service.build_worker_script(
        "<html><body><h1>Hi</h1></body></html>",
        title="Hi",
        site_id="site-1",
        worker_name="hi-site",
    )
    assert "/__nexus_visit" in script
    assert '"site-1"' in script
    assert '"hi-site"' in script
    assert "document.cookie" not in script
    assert "localStorage" not in script
    assert "img-src data: blob: https: 'self'" in script
    assert "/api/public/visits" in script


def test_public_hits_are_counted_per_day_per_site_for_the_owner(tmp_path, monkeypatch) -> None:
    app, db = _setup(tmp_path, monkeypatch)
    site = _published_site(db)
    with TestClient(app) as client:
        first = client.post("/api/public/visits", json={"site_id": site["id"]})
        assert first.status_code == 200 and first.json()["recorded"] is True
        second = client.post("/api/public/visits", json={"worker_name": "harbor-coffee"})
        assert second.status_code == 200 and second.json()["recorded"] is True
        unknown = client.post("/api/public/visits", json={"site_id": "not-a-site"})
        assert unknown.status_code == 200 and unknown.json()["recorded"] is False

        summary = client.get("/api/visits?days=7").json()
        assert summary["days"] == 7
        assert summary["total"] == 2
        assert len(summary["sites"]) == 1
        row = summary["sites"][0]
        assert row["site_id"] == site["id"]
        assert row["title"] == "Harbor Coffee"
        assert row["total"] == 2
        assert len(row["days"]) == 7
        assert row["days"][-1]["count"] == 2
        assert "no cookie" in summary["note"].lower()
