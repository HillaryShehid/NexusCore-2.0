"""Focused tests for Nexus's shared undo log and exact inverse."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.db import LOCAL_USER_ID, connect
from app.services.auth_store import UserStore
from app.services.built_site_store import BuiltSiteStore
from app.services.nexus_router import NexusRouter
from app.services.owner_store import OwnerStore
from app.services.partner_store import PartnerStore
from app.services.pipeline_store import get_pipeline_settings, set_pipeline_settings
from app.services.undo_store import (
    UNDO_WINDOW_DAYS,
    UndoError,
    list_undo,
    record_undo,
    undo_action,
)

OWNER = LOCAL_USER_ID
HARBOR_V1 = (
    "<!DOCTYPE html><html><head><title>Harbor</title></head>"
    "<body><h1>Harbor shops</h1><p>First build.</p></body></html>"
)
HARBOR_V2 = (
    "<!DOCTYPE html><html><head><title>Harbor Market</title></head>"
    "<body><h1>Harbor market</h1><p>Second build.</p></body></html>"
)


def _db(path: Path) -> Path:
    UserStore(path)
    return path


def test_undo_restores_an_old_setting_value_once(tmp_path) -> None:
    database = _db(tmp_path / "setting.db")
    users = UserStore(database)
    users.set_timezone(OWNER, "America/Toronto")
    record = record_undo(
        OWNER,
        database,
        entity_type="user_setting",
        entity_id="timezone",
        action="Changed the timezone setting",
        old_state={"value": "America/Toronto"},
        new_state={"value": "Asia/Tokyo"},
        where="Account settings",
    )
    users.set_timezone(OWNER, "Asia/Tokyo")

    rows = list_undo(OWNER, database)
    assert rows[0]["id"] == record["id"]
    assert "timezone" in rows[0]["description"]
    assert rows[0]["expires_at"]

    result = undo_action(OWNER, database, record["id"])
    assert result["ok"] is True
    assert users.get_user(OWNER).timezone == "America/Toronto"  # type: ignore[union-attr]

    # A record is used once. A second undo refuses and changes nothing.
    with pytest.raises(UndoError, match="already used"):
        undo_action(OWNER, database, record["id"])
    assert users.get_user(OWNER).timezone == "America/Toronto"  # type: ignore[union-attr]
    assert list_undo(OWNER, database) == []


def test_undo_restores_an_old_app_setting_value(tmp_path) -> None:
    database = _db(tmp_path / "app-setting.db")
    with connect(database) as connection:
        connection.execute(
            "INSERT INTO app_settings (name, value, updated_at) VALUES (?, ?, ?)",
            ("pipeline_paused", "0", "2026-12-20T12:00:00+00:00"),
        )
        connection.commit()
    set_pipeline_settings(database, {"paused": True})
    assert get_pipeline_settings(database)["paused"] is True

    rows = list_undo(OWNER, database)
    assert rows
    assert rows[0]["entity_type"] == "app_setting"
    assert "pipeline pause" in rows[0]["description"]
    undo_action(OWNER, database, rows[0]["id"])
    assert get_pipeline_settings(database)["paused"] is False
    with connect(database) as connection:
        saved = connection.execute(
            "SELECT value FROM app_settings WHERE name = ?", ("pipeline_paused",)
        ).fetchone()
    assert saved["value"] == "0"


def test_undo_restores_the_previous_site_build_and_published_state(tmp_path) -> None:
    database = _db(tmp_path / "site.db")
    store = BuiltSiteStore(database)
    site = store.create(
        prompt="Harbor shop landing page",
        title="Harbor",
        html=HARBOR_V1,
        user_id=OWNER,
    )
    with connect(database) as connection:
        connection.execute(
            "UPDATE built_sites SET slug = ?, published = 1, published_at = ?,"
            " publish_status = 'live', worker_url = ? WHERE id = ?",
            (
                "harbor",
                "2026-12-20T12:00:00+00:00",
                "https://harbor.example",
                site["id"],
            ),
        )
        connection.commit()
    old_site = store.get(site["id"], OWNER)
    assert old_site is not None
    old_checklists = store.checklist_history(site["id"], OWNER)

    store.save_revision(site["id"], OWNER, html=HARBOR_V2, provider="groq", model="m1")
    new_site = store.get(site["id"], OWNER)
    assert new_site is not None
    assert new_site["html"] == HARBOR_V2
    assert new_site["title"] == "Harbor Market"

    rows = list_undo(OWNER, database)
    assert rows[0]["entity_type"] == "built_site"
    assert rows[0]["description"].startswith("Put back the earlier Harbor site build from")
    undo_action(OWNER, database, rows[0]["id"])

    restored = store.get(site["id"], OWNER)
    assert restored is not None
    assert restored["html"] == HARBOR_V1
    assert restored["title"] == "Harbor"
    assert restored["slug"] == "harbor"
    assert restored["published"] is True
    assert restored["published_at"] == "2026-12-20T12:00:00+00:00"
    assert restored["publish_status"] == "live"
    assert restored["worker_url"] == "https://harbor.example"
    assert len(store.checklist_history(site["id"], OWNER)) == len(old_checklists)


def test_undo_refuses_when_the_site_changed_again_and_leaves_data_unchanged(
    tmp_path,
) -> None:
    database = _db(tmp_path / "refuse.db")
    store = BuiltSiteStore(database)
    site = store.create(
        prompt="Harbor shop landing page",
        title="Harbor",
        html=HARBOR_V1,
        user_id=OWNER,
    )
    store.save_revision(site["id"], OWNER, html=HARBOR_V2)
    rows = list_undo(OWNER, database)
    assert rows
    # Simulate a later edit after the recorded build.
    later_html = HARBOR_V1.replace("First build.", "A newer edit.")
    with connect(database) as connection:
        connection.execute(
            "UPDATE built_sites SET html = ?, updated_at = ? WHERE id = ?",
            (later_html, "2026-12-22T11:59:00+00:00", site["id"]),
        )
        connection.commit()

    with pytest.raises(UndoError, match="changed again"):
        undo_action(OWNER, database, rows[0]["id"])

    current = store.get(site["id"], OWNER)
    assert current is not None
    assert current["html"] == later_html
    assert current["updated_at"] == "2026-12-22T11:59:00+00:00"
    # The refused record did not disappear or mark itself used.
    assert len(list_undo(OWNER, database)) == len(rows)


def test_old_undo_records_drop_out_after_the_window(tmp_path) -> None:
    database = _db(tmp_path / "expiry.db")
    users = UserStore(database)
    users.set_timezone(OWNER, "America/Toronto")
    old_time = datetime.now(timezone.utc) - timedelta(days=UNDO_WINDOW_DAYS + 1)
    record = record_undo(
        OWNER,
        database,
        entity_type="user_setting",
        entity_id="timezone",
        action="Changed the timezone setting",
        old_state={"value": "America/Toronto"},
        new_state={"value": "Asia/Tokyo"},
        created_at=old_time,
    )
    assert list_undo(OWNER, database) == []
    with connect(database) as connection:
        assert (
            connection.execute(
                "SELECT COUNT(*) AS total FROM nexus_undo WHERE id = ?",
                (record["id"],),
            ).fetchone()["total"]
            == 0
        )

    # Calling undo on an expired row also refuses and changes nothing.
    users.set_timezone(OWNER, "Asia/Tokyo")
    expired = record_undo(
        OWNER,
        database,
        entity_type="user_setting",
        entity_id="timezone",
        action="Changed the timezone setting",
        old_state={"value": "America/Toronto"},
        new_state={"value": "Asia/Tokyo"},
        created_at=old_time,
    )
    with pytest.raises(UndoError, match="expired"):
        undo_action(OWNER, database, expired["id"])
    assert users.get_user(OWNER).timezone == "Asia/Tokyo"  # type: ignore[union-attr]


def test_undo_restores_a_removed_partner_record_and_interactions(tmp_path) -> None:
    database = _db(tmp_path / "partner.db")
    partners = PartnerStore(database)
    partner = partners.create_partner(
        name="Willow & Stone",
        role="Website lead",
        contact="hana@willow.example",
        email="hana@willow.example",
        city="Portland",
        user_id=OWNER,
    )
    partners.add_interaction(
        partner["id"],
        occurred_on="2026-12-20",
        summary="Replied interested",
        user_id=OWNER,
    )
    partners.delete_partner(partner["id"], OWNER)
    assert partners.get_partner(partner["id"], OWNER) is None

    rows = list_undo(OWNER, database)
    assert rows[0]["entity_type"] == "partner"
    assert "Put back the removed partner record for Willow & Stone" == rows[0]["description"]
    undo_action(OWNER, database, rows[0]["id"])

    restored = partners.get_partner(partner["id"], OWNER)
    assert restored is not None
    assert restored["name"] == "Willow & Stone"
    assert restored["email"] == "hana@willow.example"
    assert any(item["summary"] == "Replied interested" for item in restored["interactions"])


def test_key_pool_undo_removes_nexus_added_entry_without_storing_any_key_part(
    tmp_path,
) -> None:
    database = _db(tmp_path / "pool.db")
    secret = "gsk_super_secret_abcdef123456"
    pool = NexusRouter(
        tmp_path / "keys.json",
        env={},
        database_path=database,
        user_id=OWNER,
    )
    entry = pool.add_key("Groq grabbed", "groq", secret, record_undo=True)
    assert len(pool.list_keys()) == 1

    with connect(database) as connection:
        row = connection.execute("SELECT * FROM nexus_undo").fetchone()
    stored_text = " ".join(
        str(row[key])
        for key in (
            "action",
            "description",
            "where_text",
            "old_value_json",
            "new_value_json",
        )
    )
    assert secret not in stored_text
    assert "api_key" not in stored_text
    assert "Groq grabbed" in stored_text

    result = undo_action(OWNER, database, row["id"], pool=pool)
    assert result["ok"] is True
    assert pool.list_keys() == []
    with pytest.raises(UndoError, match="already used"):
        undo_action(OWNER, database, row["id"], pool=pool)


def test_key_pool_and_generic_undo_records_never_keep_secret_fields(tmp_path) -> None:
    database = _db(tmp_path / "pool-sanitize.db")
    record = record_undo(
        OWNER,
        database,
        entity_type="key_pool",
        entity_id="key_1",
        action="Changed a key pool entry",
        old_state={
            "entry_id": "key_1",
            "provider": "groq",
            "label": "Work",
            "models": ["m1"],
            "api_key": "do_not_store_this_key",
            "masked_key": "gsk_****",
        },
        new_state={
            "entry_id": "key_1",
            "provider": "groq",
            "label": "Work",
            "models": ["m1", "m2"],
            "api_key": "another_secret_key_value",
        },
    )
    assert set(record["old_state"].keys()) == {"entry_id", "provider", "label", "models"}
    assert set(record["new_state"].keys()) == {"entry_id", "provider", "label", "models"}


def test_undo_restores_an_owner_job_state(tmp_path) -> None:
    database = _db(tmp_path / "job.db")
    jobs = OwnerStore(database)
    job = jobs.create_job(OWNER, kind="health_check", title="Check the sites")
    claimed = jobs.claim_jobs(limit=5)
    assert claimed and claimed[0]["status"] == "running"

    rows = list_undo(OWNER, database)
    assert rows[0]["entity_type"] == "owner_job"
    assert "owner job" in rows[0]["description"]
    undo_action(OWNER, database, rows[0]["id"])

    restored = jobs.get_job(job["id"], OWNER)
    assert restored is not None
    assert restored["status"] == "queued"
    assert restored["attempts"] == 0
    assert restored["started_at"] is None
