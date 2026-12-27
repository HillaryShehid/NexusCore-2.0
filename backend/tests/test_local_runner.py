"""Local runner: real organizer moves and paired workflow API."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from fastapi.testclient import TestClient

from app.api.auth import AuthUser, get_current_user
from app.core.config import settings
from app.db import LOCAL_USER_ID
from app.main import create_app
from app.services.auth_store import UserStore
from app.services.local_runner import apply_organizer_rules, normalize_organizer_config


def test_organizer_moves_real_files_into_picked_folders_and_handles_names(tmp_path) -> None:
    source = tmp_path / "Downloads"
    source.mkdir()
    (source / "invoice_march.pdf").write_text("invoice")
    (source / "receipt.png").write_text("image")
    (source / "random.zip").write_text("archive")
    (source / "notes.txt").write_text("notes")
    (source / ".hidden.pdf").write_text("hidden")
    nested = source / "subfolder"
    nested.mkdir()

    config = normalize_organizer_config(
        {
            "source_folder": str(source),
            "fallback_destination": str(tmp_path / "Other"),
            "rules": [
                {
                    "name": "Invoices",
                    "destination": str(tmp_path / "Finance" / "Invoices"),
                    "extensions": "pdf",
                    "keywords": "invoice, receipt",
                },
                {
                    "name": "Screenshots",
                    "destination": str(tmp_path / "Pictures"),
                    "extensions": [".png"],
                    "keywords": [],
                },
            ],
        }
    )
    assert config["rules"][0]["extensions"] == [".pdf"]

    dry = apply_organizer_rules(config, dry_run=True)
    assert dry["moved_count"] == 4 and dry["changed"] is False
    assert (source / "invoice_march.pdf").exists()

    first = apply_organizer_rules(config)
    assert first["moved_count"] == 4 and first["changed"] is True
    assert (tmp_path / "Finance" / "Invoices" / "invoice_march.pdf").exists()
    assert (tmp_path / "Pictures" / "receipt.png").exists()
    assert (tmp_path / "Other" / "random.zip").exists()
    assert (tmp_path / "Other" / "notes.txt").exists()
    assert (source / ".hidden.pdf").exists()
    assert nested.exists()
    assert not (source / "invoice_march.pdf").exists()

    # A new file with the same name is not overwritten.
    (source / "invoice_march.pdf").write_text("second invoice")
    second = apply_organizer_rules(config)
    assert second["moved_count"] == 1
    assert (tmp_path / "Finance" / "Invoices" / "invoice_march.pdf").read_text() == "invoice"
    assert (tmp_path / "Finance" / "Invoices" / "invoice_march (2).pdf").read_text() == "second invoice"

    # Missing folders give a plain error, never a crash.
    missing = apply_organizer_rules({**config, "source_folder": str(tmp_path / "Nope")})
    assert missing["moved_count"] == 0 and "does not exist" in missing["errors"][0]
    empty = apply_organizer_rules({"source_folder": str(source), "rules": []})
    assert empty["errors"]


def test_local_runner_pairing_workflow_api_and_script_help(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("NEXUS_BEST_SELF_GOALS", "0")
    monkeypatch.setenv("NEXUS_SWARM_SCHEDULER", "0")
    database = tmp_path / "runner.db"
    app = create_app([], auth_required=False)
    app.state.setup_token = ""
    app.state.database_path = str(database)
    monkeypatch.setattr(settings, "database_path", str(database))
    UserStore(database)
    app.dependency_overrides[get_current_user] = lambda: AuthUser(
        id=LOCAL_USER_ID, display_name="Hilal Shahid", is_admin=True, local=True
    )
    with TestClient(app) as client:
        status = client.get("/api/local-runner/status").json()
        assert status["paired"] is False
        assert "runs on your machine" in status["limits"]
        assert "llama-cpp-python" in status["limits"]

        token_response = client.post("/api/local-runner/token")
        assert token_response.status_code == 200
        token = token_response.json()["token"]
        assert token.startswith("nxr_") and token_response.json()["shown_once"] is True
        assert client.get("/api/local-runner/status").json()["paired"] is True

        saved = client.put(
            "/api/local-runner/organizer",
            json={
                "source_folder": str(tmp_path / "Downloads"),
                "rules": [
                    {
                        "name": "Docs",
                        "destination": str(tmp_path / "Docs"),
                        "extensions": ["pdf"],
                        "keywords": [],
                    }
                ],
            },
        )
        assert saved.status_code == 200 and saved.json()["rules"][0]["name"] == "Docs"

        created = client.post(
            "/api/local-runner/workflows",
            json={"title": "File new PDFs", "kind": "organize", "payload": {}},
        )
        assert created.status_code == 201, created.text
        job_id = created.json()["id"]
        assert created.json()["status"] == "queued"
        bad_kind = client.post(
            "/api/local-runner/workflows", json={"title": "Nope", "kind": "shell"}
        )
        assert bad_kind.status_code == 422
        bad_reel = client.post(
            "/api/local-runner/workflows", json={"title": "Reel", "kind": "reel"}
        )
        assert bad_reel.status_code == 422

        # Runner routes need the paired token.
        assert client.post("/api/local-runner/runner/claim").status_code == 401
        assert client.post(
            "/api/local-runner/runner/claim", headers={"X-Runner-Token": "wrong"}
        ).status_code == 401
        headers = {"X-Runner-Token": token}
        claimed = client.post("/api/local-runner/runner/claim", headers=headers).json()
        assert claimed["job"]["id"] == job_id and claimed["job"]["status"] == "running"
        assert claimed["organizer"]["rules"][0]["name"] == "Docs"
        assert client.post("/api/local-runner/runner/claim", headers=headers).json()["job"] is None

        completed = client.post(
            f"/api/local-runner/runner/jobs/{job_id}/complete",
            headers=headers,
            json={"status": "done", "result": {"moved_count": 2}, "error": ""},
        )
        assert completed.status_code == 200
        assert completed.json()["status"] == "done"
        assert completed.json()["result"] == {"moved_count": 2}

        report = client.post(
            "/api/local-runner/runner/organizer/report",
            headers=headers,
            json={"source_folder": "/tmp/Downloads", "result": {"moved_count": 1}},
        )
        assert report.status_code == 201
        runs = client.get("/api/local-runner/organizer/runs").json()
        assert runs["count"] == 1 and runs["items"][0]["result"]["moved_count"] == 1
        listed = client.get("/api/local-runner/workflows").json()
        assert listed["count"] == 1 and listed["items"][0]["status"] == "done"

    script = Path(__file__).resolve().parents[2] / "scripts" / "nexus_local_runner.py"
    help_run = subprocess.run(
        [sys.executable, str(script), "--help"], capture_output=True, text=True
    )
    assert help_run.returncode == 0
    assert "--organize-once" in help_run.stdout and "--watch" in help_run.stdout
    no_token = subprocess.run(
        [sys.executable, str(script)], capture_output=True, text=True, env={"PATH": "/usr/bin:/bin"}
    )
    assert no_token.returncode == 2 and "runner token" in no_token.stdout.lower()
