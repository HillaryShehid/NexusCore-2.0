"""Storage for generated images.

Images are kept in the same SQLite/Turso database and served by the stable
public URL ``/s/assets/{id}``. HTML pages reference that URL and never carry a
giant base64 blob or a hotlink to the image service.
"""

from __future__ import annotations

import base64
import binascii
import secrets
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.core.config import settings
from app.db import connect, initialize

MAX_ASSET_BYTES = 2_000_000
ALLOWED_MIME = {"image/jpeg", "image/png", "image/webp"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _meta(row: Any) -> dict[str, Any]:
    data = dict(row)
    data.pop("data_base64", None)
    data["site_id"] = data.get("site_id") or None
    data["size_bytes"] = int(data.get("size_bytes") or 0)
    data["width"] = int(data.get("width") or 0)
    data["height"] = int(data.get("height") or 0)
    return data


class ImageStore:
    """SQLite or Turso storage for generated image assets."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        initialize(self.path)

    def save(
        self,
        *,
        user_id: str,
        prompt: str,
        content: bytes,
        mime_type: str,
        site_id: str | None = None,
        section: str = "",
        alt_text: str = "",
        width: int = 0,
        height: int = 0,
        provider: str = "",
    ) -> dict[str, Any]:
        data = content or b""
        if not data:
            raise ValueError("An image asset cannot be empty.")
        if len(data) > MAX_ASSET_BYTES:
            raise ValueError("That image is too large to store.")
        mime = (mime_type or "").strip().lower()
        if mime == "image/jpg":
            mime = "image/jpeg"
        if mime not in ALLOWED_MIME:
            raise ValueError("Only JPEG, PNG or WebP images can be stored.")
        asset_id = secrets.token_hex(16)
        created_at = _now()
        encoded = base64.b64encode(data).decode("ascii")
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO generated_images (id, user_id, site_id, section, prompt,"
                " alt_text, mime_type, width, height, size_bytes, provider,"
                " data_base64, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    asset_id,
                    user_id,
                    site_id,
                    (section or "")[:80],
                    (prompt or "")[:1000],
                    (alt_text or "")[:300],
                    mime,
                    int(width or 0),
                    int(height or 0),
                    len(data),
                    (provider or "")[:40],
                    encoded,
                    created_at,
                ),
            )
            connection.commit()
        return self.get_meta(asset_id) or {}

    def get_image(self, asset_id: str) -> dict[str, Any] | None:
        """Return the asset metadata plus decoded bytes for serving."""
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT id, user_id, site_id, section, prompt, alt_text, mime_type,"
                " width, height, size_bytes, provider, data_base64, created_at"
                " FROM generated_images WHERE id = ?",
                (asset_id,),
            ).fetchone()
        if row is None:
            return None
        data = _meta(row)
        try:
            data["content"] = base64.b64decode(str(row["data_base64"] or ""))
        except (binascii.Error, ValueError):
            return None
        return data

    def get_meta(self, asset_id: str) -> dict[str, Any] | None:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT id, user_id, site_id, section, prompt, alt_text, mime_type,"
                " width, height, size_bytes, provider, created_at"
                " FROM generated_images WHERE id = ?",
                (asset_id,),
            ).fetchone()
        return _meta(row) if row is not None else None

    def count_for_site(self, site_id: str) -> int:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT COUNT(*) AS total FROM generated_images WHERE site_id = ?",
                (site_id,),
            ).fetchone()
        return int(row["total"] or 0) if row is not None else 0

    def list_for_site(self, site_id: str) -> list[dict[str, Any]]:
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT id, user_id, site_id, section, prompt, alt_text, mime_type,"
                " width, height, size_bytes, provider, created_at"
                " FROM generated_images WHERE site_id = ? ORDER BY created_at ASC",
                (site_id,),
            ).fetchall()
        return [_meta(row) for row in rows]

    def delete_for_site(self, site_id: str) -> int:
        with closing(connect(self.path)) as connection:
            cursor = connection.execute(
                "DELETE FROM generated_images WHERE site_id = ?", (site_id,)
            )
            connection.commit()
            return int(cursor.rowcount or 0)


def default_image_store() -> ImageStore:
    return ImageStore(settings.database_path)
