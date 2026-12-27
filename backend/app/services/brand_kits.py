"""One sentence to a whole brand: name, logo, handles, posts, mockups and site."""

from __future__ import annotations

import json
import re
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

from app.db import connect, initialize

BRAND_SYSTEM_PROMPT = """You are a brand designer for Hilal. Turn one sentence into a
complete, original brand kit. Never use an existing real company name or trademark.
Return ONLY one JSON object (no markdown fences) with this shape:
{
 "name": "short original brand name",
 "tagline": "one clear line",
 "handle_ideas": ["@handle1", "@handle2", "@handle3", "@handle4"],
 "colors": ["#hex1", "#hex2", "#hex3", "#hex4"],
 "logo_prompt": "specific image prompt for a clean logo mark on a plain background, no text, no watermark",
 "post_ideas": [
   {"title": "post idea title", "caption": "short caption", "image_prompt": "specific image prompt"}
 ],
 "product_mockups": [
   {"name": "product name", "prompt": "specific product mockup photo prompt, no text, no watermark"}
 ],
 "site_prompt": "one complete website brief for this brand: what it sells, who it serves, pages or sections, tone and real details. Never invent awards, prices or contact facts."
}
Rules: 4-6 handle ideas (lowercase, letters, numbers, underscores only), 3-4 post ideas,
2-3 product mockups, 4 usable hex colours from the brand world. Make the name and
voice fit the one-liner."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _raw(value: Any, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def _parse_json_object(text: str) -> dict[str, Any] | None:
    cleaned = (text or "").strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except ValueError:
        pass
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start >= 0 and end > start:
        try:
            parsed = json.loads(cleaned[start : end + 1])
            if isinstance(parsed, dict):
                return parsed
        except ValueError:
            return None
    return None


def normalize_brand_plan(parsed: dict[str, Any], one_liner: str) -> dict[str, Any]:
    name = _raw(parsed.get("name"), 60)
    if not name:
        raise ValueError("The model returned no brand name.")
    tagline = _raw(parsed.get("tagline"), 140) or one_liner
    handles: list[str] = []
    for item in parsed.get("handle_ideas") or []:
        raw = _raw(item, 40).lower()
        cleaned = re.sub(r"[^a-z0-9_]", "", raw.lstrip("@"))
        if cleaned and cleaned not in {h.lstrip("@") for h in handles}:
            handles.append("@" + cleaned)
    colors: list[str] = []
    for item in parsed.get("colors") or []:
        value = str(item or "").strip()
        if re.fullmatch(r"#[0-9a-fA-F]{6}", value) and value.lower() not in colors:
            colors.append(value.lower())
    posts: list[dict[str, str]] = []
    for item in parsed.get("post_ideas") or []:
        if not isinstance(item, dict):
            continue
        title = _raw(item.get("title"), 120)
        caption = _raw(item.get("caption"), 300)
        prompt = _raw(item.get("image_prompt"), 500)
        if title and caption:
            posts.append({"title": title, "caption": caption, "image_prompt": prompt})
    mockups: list[dict[str, str]] = []
    for item in parsed.get("product_mockups") or []:
        if not isinstance(item, dict):
            continue
        mockup_name = _raw(item.get("name"), 100)
        prompt = _raw(item.get("prompt"), 500)
        if mockup_name and prompt:
            mockups.append({"name": mockup_name, "prompt": prompt})
    if not handles:
        base = re.sub(r"[^a-z0-9]", "", name.lower())[:20] or "brand"
        handles = [f"@{base}", f"@{base}hq", f"@{base}official"]
    site_prompt = _raw(parsed.get("site_prompt"), 1800) or (
        f"Build a complete brand website for {name}. {tagline}. {one_liner}."
    )
    return {
        "name": name,
        "tagline": tagline,
        "handle_ideas": handles[:6],
        "colors": colors[:5],
        "logo_prompt": _raw(parsed.get("logo_prompt"), 600)
        or f"Minimal logo mark for {name}, clean vector style, plain background, no text, no watermark",
        "post_ideas": posts[:6],
        "product_mockups": mockups[:3],
        "site_prompt": site_prompt,
    }


def default_brand_image(
    prompt: str,
    *,
    path: Path,
    user_id: str,
    section: str,
    width: int,
    height: int,
) -> dict[str, Any]:
    from app.services import image_generation
    from app.services.image_store import ImageStore

    generated = image_generation.generate_image(
        prompt,
        width,
        height,
        style="clean brand product photograph, soft studio light",
    )
    record = ImageStore(path).save(
        user_id=user_id,
        prompt=prompt,
        content=generated.content,
        mime_type=generated.mime_type,
        section=section,
        alt_text=prompt[:200],
        width=generated.width or width,
        height=generated.height or height,
        provider=generated.provider,
    )
    record["url"] = image_generation.asset_url(str(record["id"]))
    return record


def build_brand_site(
    path: str | Path,
    user_id: str,
    prompt: str,
    *,
    gateway: Any,
    base_url: str = "",
) -> dict[str, Any]:
    """Build and save one real site through the existing Builder code path."""
    from app.api.built_sites import _fill_site_image_slots, _public_base
    from app.services.built_site_store import BuiltSiteStore
    from app.services.image_store import ImageStore
    from app.services.site_builder import (
        build_prompt,
        extract_html,
        extract_title,
        fallback_title,
        sanitize_site_html,
    )
    from app.services.site_design import WEBSITE_BUILDING_RULES
    from app.services.launch_checklist import enforce_launch_checklist
    from app.services.site_guide import evaluate_guide

    reply = gateway.reply(
        [{"role": "user", "content": build_prompt(prompt, None, "bold", kind="site")}],
        context=WEBSITE_BUILDING_RULES,
        skip_examples=True,
    )
    html = extract_html(str(getattr(reply, "text", "") or ""))
    if html is None:
        raise RuntimeError("The Builder model did not return a complete HTML page.")
    html = enforce_launch_checklist(sanitize_site_html(html, prompt), kind="site")
    guide = evaluate_guide(html)
    if not guide.get("passed"):
        missing = "; ".join(str(item) for item in (guide.get("missing") or [])[:3])
        raise RuntimeError(
            "The Builder site did not pass the live 3D guide check"
            + (f": {missing}" if missing else ".")
        )
    store = BuiltSiteStore(path)
    site = store.create(
        prompt=prompt,
        title=extract_title(html, fallback_title(prompt, None, "site")),
        html=html,
        model=str(getattr(reply, "routing", {}).get("model") or "") if isinstance(getattr(reply, "routing", None), dict) else "",
        provider=str(getattr(reply, "routing", {}).get("provider") or "") if isinstance(getattr(reply, "routing", None), dict) else "",
        kind="site",
        vibe="bold",
        preset="",
        status="ready",
        user_id=user_id,
    )
    if "data-site-image" in site["html"]:
        try:
            filled = _fill_site_image_slots(
                site["html"], site, ImageStore(path), base_url or _public_base(None)
            )
            if filled.strip() != site["html"].strip():
                site = store.save_html(site["id"], user_id, filled)
        except Exception:
            pass
    return site


class BrandKitStore:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        initialize(self.path)

    @staticmethod
    def _kit(row: Any) -> dict[str, Any]:
        data = dict(row)
        data["handle_ideas"] = json.loads(data.pop("handle_ideas_json", "[]") or "[]")
        data["colors"] = json.loads(data.pop("colors_json", "[]") or "[]")
        data["post_ideas"] = json.loads(data.pop("post_ideas_json", "[]") or "[]")
        data["product_mockups"] = json.loads(data.pop("product_mockups_json", "[]") or "[]")
        data["image_errors"] = json.loads(data.pop("image_errors_json", "[]") or "[]")
        return data

    def create_kit(
        self,
        user_id: str,
        *,
        one_liner: str,
        plan: dict[str, Any],
        logo_url: str,
        mockups: list[dict[str, Any]],
        site_id: str,
        site_title: str,
        site_error: str,
        image_errors: list[str],
    ) -> dict[str, Any]:
        kit_id = uuid4().hex
        now = _now()
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO brand_kits (id, user_id, one_liner, name, tagline,"
                " handle_ideas_json, colors_json, logo_prompt, logo_url,"
                " post_ideas_json, product_mockups_json, site_id, site_title,"
                " site_error, image_errors_json, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    kit_id,
                    user_id,
                    _raw(one_liner, 300),
                    _raw(plan["name"], 80),
                    _raw(plan["tagline"], 180),
                    json.dumps(plan["handle_ideas"], ensure_ascii=False),
                    json.dumps(plan["colors"], ensure_ascii=False),
                    _raw(plan["logo_prompt"], 600),
                    _raw(logo_url, 500),
                    json.dumps(plan["post_ideas"], ensure_ascii=False),
                    json.dumps(mockups, ensure_ascii=False),
                    _raw(site_id, 120),
                    _raw(site_title, 160),
                    _raw(site_error, 500),
                    json.dumps(image_errors[:8], ensure_ascii=False),
                    now,
                    now,
                ),
            )
            connection.commit()
        return self.get_kit(kit_id, user_id) or {"id": kit_id}

    def get_kit(self, kit_id: str, user_id: str) -> dict[str, Any] | None:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT * FROM brand_kits WHERE id = ? AND user_id = ?",
                (kit_id, user_id),
            ).fetchone()
        return self._kit(row) if row is not None else None

    def list_kits(self, user_id: str, limit: int = 30) -> list[dict[str, Any]]:
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT id, user_id, one_liner, name, tagline, logo_url, site_id,"
                " site_title, created_at, updated_at FROM brand_kits"
                " WHERE user_id = ? ORDER BY created_at DESC LIMIT ?",
                (user_id, max(1, min(int(limit), 100))),
            ).fetchall()
        return [dict(row) for row in rows]


def create_brand_kit(
    path: str | Path,
    user_id: str,
    one_liner: str,
    *,
    gateway: Any,
    image_generator: Callable[..., dict[str, Any]] | None = None,
    site_builder: Callable[..., dict[str, Any]] | None = None,
    base_url: str = "",
) -> dict[str, Any]:
    """Run the full one-line brand flow with real model, images and Builder."""
    cleaned = _raw(one_liner, 300)
    if len(cleaned) < 3:
        raise ValueError("Write one sentence about the brand first.")
    reply = gateway.reply(
        [
            {
                "role": "user",
                "content": (
                    "One-sentence brand brief:\n"
                    f"{cleaned}\n\nReturn only the brand kit JSON."
                ),
            }
        ],
        context=BRAND_SYSTEM_PROMPT,
        skip_examples=True,
    )
    parsed = _parse_json_object(str(getattr(reply, "text", "") or ""))
    if parsed is None:
        raise ValueError("The model did not return a valid brand kit. Try again.")
    plan = normalize_brand_plan(parsed, cleaned)
    image_fn = image_generator or default_brand_image
    site_fn = site_builder or build_brand_site
    db_path = Path(path)
    image_errors: list[str] = []
    logo_url = ""
    try:
        logo = image_fn(
            plan["logo_prompt"],
            path=db_path,
            user_id=user_id,
            section="brand-logo",
            width=1024,
            height=1024,
        )
        logo_url = str(logo.get("url") or "")
    except Exception as exc:  # noqa: BLE001 - keep the kit and report the image error
        image_errors.append(f"Logo image: {_raw(exc, 180)}")
    mockups: list[dict[str, Any]] = []
    for index, mockup in enumerate(plan["product_mockups"][:3]):
        item = {"name": mockup["name"], "prompt": mockup["prompt"], "url": ""}
        try:
            image = image_fn(
                mockup["prompt"],
                path=db_path,
                user_id=user_id,
                section=f"brand-mockup-{index + 1}",
                width=1024,
                height=1024,
            )
            item["url"] = str(image.get("url") or "")
        except Exception as exc:  # noqa: BLE001
            image_errors.append(f"{mockup['name']} image: {_raw(exc, 180)}")
        mockups.append(item)
    site_id = ""
    site_title = ""
    site_error = ""
    try:
        site = site_fn(
            db_path,
            user_id,
            plan["site_prompt"],
            gateway=gateway,
            base_url=base_url,
        )
        site_id = str(site.get("id") or "")
        site_title = str(site.get("title") or "")
    except Exception as exc:  # noqa: BLE001 - report the site error with the kit
        site_error = _raw(exc, 500)
    return BrandKitStore(db_path).create_kit(
        user_id,
        one_liner=cleaned,
        plan=plan,
        logo_url=logo_url,
        mockups=mockups,
        site_id=site_id,
        site_title=site_title,
        site_error=site_error,
        image_errors=image_errors,
    )


__all__ = [
    "BRAND_SYSTEM_PROMPT",
    "BrandKitStore",
    "build_brand_site",
    "create_brand_kit",
    "default_brand_image",
    "normalize_brand_plan",
]
