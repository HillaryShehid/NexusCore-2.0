"""The backend must start from a clean pip install of only the repository files.

A fresh host installs the package with ``pip install .``. Files under ``app``
that are not Python modules reach the install only through package-data
patterns in ``pyproject.toml``. A missing pattern breaks ``import app.main``
before uvicorn can bind, so this test stages the files a wheel would contain
and imports the app from a different working folder.
"""

from __future__ import annotations

import fnmatch
import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
APP_ROOT = BACKEND_ROOT / "app"


def _package_data_patterns() -> dict[str, list[str]]:
    with (BACKEND_ROOT / "pyproject.toml").open("rb") as handle:
        project = tomllib.load(handle)
    section = project.get("tool", {}).get("setuptools", {}).get("package-data", {})
    return {
        str(package): [str(pattern) for pattern in patterns]
        for package, patterns in section.items()
    }


def _is_data_file(path: Path) -> bool:
    if path.suffix in {".py", ".pyc", ".pyo"}:
        return False
    return "__pycache__" not in path.parts


def _package_name(directory: Path) -> str:
    relative = directory.relative_to(BACKEND_ROOT)
    return ".".join(relative.parts)


def test_every_app_data_file_is_covered_by_package_data() -> None:
    patterns = _package_data_patterns()
    missing: list[str] = []
    for path in sorted(APP_ROOT.rglob("*")):
        if not path.is_file() or not _is_data_file(path):
            continue
        relative = path.relative_to(APP_ROOT)
        # Package data is listed per directory of the package. Check the
        # nearest directory that has a package-data entry.
        matched = False
        for directory in (path.parent, *path.parents):
            if directory == APP_ROOT.parent:
                break
            key = _package_name(directory)
            if key not in patterns:
                continue
            if any(fnmatch.fnmatch(path.name, item) for item in patterns[key]):
                matched = True
            break
        if not matched:
            missing.append(str(relative))
    assert missing == [], f"Add package-data for these app files: {missing}"


def _stage_installed_app(target: Path) -> None:
    """Copy app files the way the built wheel would contain them."""
    patterns = _package_data_patterns()
    shutil.copytree(
        APP_ROOT,
        target / "app",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"),
    )
    for path in sorted((target / "app").rglob("*")):
        if not path.is_file() or path.suffix == ".py":
            continue
        directory = APP_ROOT / path.relative_to(target / "app").parent
        key = _package_name(directory)
        allowed = patterns.get(key, [])
        if not any(fnmatch.fnmatch(path.name, item) for item in allowed):
            path.unlink()


def test_fresh_install_imports_app_main_from_another_folder(tmp_path: Path) -> None:
    site = tmp_path / "site"
    site.mkdir()
    _stage_installed_app(site)
    workdir = tmp_path / "elsewhere"
    workdir.mkdir()

    env = {
        "PATH": os.environ.get("PATH", ""),
        "PYTHONPATH": str(site),
        "PYTHONDONTWRITEBYTECODE": "1",
        "NEXUS_SECRET_KEY": "fresh-host-test-secret-value-2026",
        "NEXUSCORE_DATABASE_PATH": str(tmp_path / "data" / "nexus.db"),
        "NEXUSCORE_CATALOG_PATH": str(tmp_path / "data" / "free_catalog.json"),
        "NEXUS_EMAIL_SCHEDULER": "0",
        "NEXUS_SALE_WATCH_SCHEDULER": "0",
        "NEXUS_LONG_JOB_WORKER": "0",
    }
    result = subprocess.run(
        [sys.executable, "-c", "import app.main; print('IMPORT_OK')"],
        cwd=workdir,
        env=env,
        capture_output=True,
        text=True,
        timeout=90,
    )
    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert "IMPORT_OK" in result.stdout
