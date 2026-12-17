#!/usr/bin/env python3
"""Deploy the public tzhhmsites site as the Cloudflare Worker `tzhhmsites`.

Run from the repo root or backend folder with a Cloudflare token in
CLOUDFLARE_API_TOKEN or secrets/cloudflare-workers-token.txt:

    python backend/scripts/deploy_tzhhmsites.py

The Worker serves sites/tzhhmsites/index.html and allows the quote form to
POST to the Nexus backend origin. The main nexuscore-2-0 Worker is untouched.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))

from app.services import cloudflare_service  # noqa: E402

WORKER_NAME = "tzhhmsites"
SITE_FILE = ROOT / "sites" / "tzhhmsites" / "index.html"
BACKEND_ORIGIN = "https://nexus-backend-rhaj.onrender.com"


def main() -> int:
    html = SITE_FILE.read_text(encoding="utf-8")
    result = cloudflare_service.deploy_site_worker(
        WORKER_NAME,
        html,
        title="tzhhmsites — Toronto web design studio",
        connect_src=[BACKEND_ORIGIN],
        form_action=[BACKEND_ORIGIN],
        allow_forms=True,
        allow_popups=True,
        allow_same_origin=True,
    )
    print(f"Published {result['worker_url']} (worker {result['worker_name']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
