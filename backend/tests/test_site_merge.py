"""Site work lock, pending hand edits, three-way merge and expiry."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone

from app.services.built_site_store import BuiltSiteStore
from app.services.site_merge import extract_blocks, merge_site_html, replace_block_text

BASE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Harbor Coffee</title>
<style>p{color:#111}</style></head>
<body>
<main>
<h1>Slow coffee</h1>
<p>Roasted every Tuesday.</p>
<h2>Our menu</h2>
<p>Filter and espresso.</p>
</main>
<script>const x = "<p>not a block</p>";</script>
</body></html>"""

HAND = BASE.replace("Roasted every Tuesday.", "Roasted every Friday by hand.").replace(
    "Filter and espresso.", "Filter, espresso and cocoa."
)
HAND_ONE = BASE.replace("Roasted every Tuesday.", "Roasted every Friday by hand.")
GENERATED = BASE.replace("Our menu", "This week's menu").replace(
    "Filter and espresso.", "Espresso, pour-over and beans."
)
CONFLICT_HAND = BASE.replace("Filter and espresso.", "Hand-written menu text.")
CONFLICT_BASE_MENU = BASE


def make_store(tmp_path) -> BuiltSiteStore:
    return BuiltSiteStore(tmp_path / "sites.db")


def make_site(store: BuiltSiteStore) -> dict:
    return store.create(
        prompt="A coffee shop site",
        title="Harbor Coffee",
        html=BASE,
        model="test-model",
        provider="test-provider",
    )


def test_blocks_match_editor_ids_and_skip_scripts() -> None:
    blocks = extract_blocks(BASE)
    assert [block.id for block in blocks] == ["h1-0", "p-1", "h2-2", "p-3"]
    # p index runs over all p tags; the script text is not a block.
    assert blocks[0].text == "Slow coffee"
    assert blocks[1].text == "Roasted every Tuesday."
    assert all("not a block" not in block.text for block in blocks)


def test_merge_keeps_hand_edit_and_applies_generated_change() -> None:
    result = merge_site_html(BASE, HAND_ONE, GENERATED)
    assert "Roasted every Friday by hand." in result["html"]
    assert "This week's menu" in result["html"]
    assert "Espresso, pour-over and beans." in result["html"]
    assert result["conflicts"] == []
    reasons = {item["block_id"]: item["reason"] for item in result["merged"]}
    assert reasons["h2-2"] == "generated change applied"
    assert "p-1" in reasons


def test_conflict_defaults_to_hand_and_lists_both_versions() -> None:
    result = merge_site_html(BASE, CONFLICT_HAND, GENERATED)
    assert "Hand-written menu text." in result["html"]
    assert "Espresso, pour-over and beans." not in result["html"]
    assert len(result["conflicts"]) == 1
    conflict = result["conflicts"][0]
    assert conflict["hand"] == "Hand-written menu text."
    assert conflict["generated"] == "Espresso, pour-over and beans."
    assert conflict["chosen"] == "hand"


def test_replace_block_text_changes_only_one_block() -> None:
    updated = replace_block_text(BASE, "p-1", "New paragraph text.")
    assert "New paragraph text." in updated
    assert "Roasted every Tuesday." not in updated
    assert "Filter and espresso." in updated
    assert replace_block_text(BASE, "missing-0", "x") == BASE


def test_lock_pending_merge_and_conflict_choice(tmp_path) -> None:
    store = make_store(tmp_path)
    site = make_site(store)
    lock = store.acquire_lock(site["id"], "local-owner", kind="revise", actor="Hila")
    assert lock["lock"]["active"] is True
    assert lock["lock"]["actor"] == "Hila"

    locked = store.get(site["id"], "local-owner")
    assert locked["lock"] is not None
    assert locked["lock"]["kind"] == "revise"
    assert locked["lock"]["expires_at"]

    # A hand edit during the lock is saved as pending, not on the live copy.
    pending = store.save_html(site["id"], "local-owner", CONFLICT_HAND)
    assert pending["html"].strip() == BASE.strip()
    assert pending["pending_edit"]["html"] == CONFLICT_HAND
    assert pending["lock"]["active"] is True

    merged = store.save_generated(
        site["id"],
        "local-owner",
        lock["job_id"],
        html=GENERATED,
        provider="test-provider",
        model="test-model",
    )
    assert merged["lock"] is None
    assert merged["pending_edit"] is None
    assert "Hand-written menu text." in merged["html"]
    assert "This week's menu" in merged["html"]
    assert merged["merge"] is not None
    assert merged["merge"]["conflicts"][0]["block_id"] == "p-3"
    assert merged["merge"]["conflicts"][0]["chosen"] == "hand"
    assert any(item["reason"].startswith("generated") for item in merged["merge"]["merged"])

    chosen = store.choose_conflict(site["id"], "local-owner", "p-3", "generated")
    assert "Espresso, pour-over and beans." in chosen["html"]
    assert chosen["merge"]["conflicts"][0]["chosen"] == "generated"

    dismissed = store.dismiss_merge(site["id"], "local-owner")
    assert dismissed["merge"] is None


def test_lock_expires_on_its_own_and_keeps_pending_hand_edit(tmp_path) -> None:
    store = make_store(tmp_path)
    site = make_site(store)
    lock = store.acquire_lock(site["id"], "local-owner", kind="revise", actor="Hila")
    store.save_html(site["id"], "local-owner", CONFLICT_HAND)

    past = (datetime.now(timezone.utc) - timedelta(minutes=2)).isoformat(timespec="seconds")
    with closing(sqlite3.connect(store.path)) as connection:
        connection.execute(
            "UPDATE built_site_work SET expires_at = ? WHERE site_id = ?",
            (past, site["id"]),
        )
        connection.commit()

    opened = store.get(site["id"], "local-owner")
    assert opened["lock"] is None
    assert opened["pending_edit"] is None
    assert "Hand-written menu text." in opened["html"]

    # A late generated result still merges against the original base and
    # never silently overwrites the hand edit.
    late = store.save_generated(
        site["id"],
        "local-owner",
        lock["job_id"],
        html=GENERATED,
        provider="test-provider",
        model="test-model",
    )
    assert "Hand-written menu text." in late["html"]
    assert "This week's menu" in late["html"]
    assert late["merge"]["conflicts"][0]["chosen"] == "hand"


def test_failed_job_releases_lock_and_keeps_pending_edit(tmp_path) -> None:
    store = make_store(tmp_path)
    site = make_site(store)
    lock = store.acquire_lock(site["id"], "local-owner", kind="review", actor="Hila")
    store.save_html(site["id"], "local-owner", CONFLICT_HAND)
    store.release_lock(site["id"], "local-owner", lock["job_id"])

    released = store.get(site["id"], "local-owner")
    assert released["lock"] is None
    assert released["pending_edit"] is None
    assert "Hand-written menu text." in released["html"]

    # A second lock can be taken right away.
    again = store.acquire_lock(site["id"], "local-owner", kind="revise", actor="Hila")
    assert again["lock"]["active"] is True


def test_second_lock_is_refused_while_one_is_active(tmp_path) -> None:
    store = make_store(tmp_path)
    site = make_site(store)
    store.acquire_lock(site["id"], "local-owner", kind="revise", actor="Hila")
    try:
        store.acquire_lock(site["id"], "local-owner", kind="revise", actor="Hila")
    except ValueError as exc:
        assert "already running" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("A second lock should be refused")
