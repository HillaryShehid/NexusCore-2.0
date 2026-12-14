"""Test-only environment.

Tests pin a fixed local encryption secret before any application module is
imported, so no test writes a generated key into the repository. It is never
used by a real deployment.
"""

import os

os.environ.setdefault(
    "NEXUS_SECRET_KEY",
    "nexus-test-only-secret-do-not-use-in-production-2026",
)
# Tests must never touch a developer's real Turso database.
os.environ["TURSO_DATABASE_URL"] = ""
os.environ["TURSO_AUTH_TOKEN"] = ""
os.environ.setdefault(
    "NEXUS_ALLOWED_ORIGINS",
    "http://localhost:3000,http://127.0.0.1:3000,"
    "http://localhost:5173,http://127.0.0.1:5173",
)
