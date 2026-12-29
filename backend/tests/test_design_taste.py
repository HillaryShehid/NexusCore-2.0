"""Design taste rule pack, prompt wiring, unslop checker and fix round."""

from __future__ import annotations

from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.built_sites import get_built_site_store
from app.api.chat import get_gateway
from app.main import create_app
from app.services.built_site_store import BuiltSiteStore
from app.services.design_taste import (
    ACCENT_RULES,
    CHECKLIST,
    DESIGN_TASTE,
    FREE_FONT_PICKS,
    LAYOUT_CSS_RULES,
    MOTION_RULES,
    PAID_FONT_MOODS,
    SKIP_FONTS,
    SLOP_TELLS,
    TYPOGRAPHY_RULES,
    UI_RULES,
    UNSLOP_METHOD,
    check_design_taste,
    design_taste_prompt,
    public_design_taste,
)
from app.services.model_gateway import ModelReply
from app.services.site_builder import build_prompt, review_prompt
from app.services.site_review import build_site_review

CLEAN_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Clean Studio</title>
<meta property="og:image" content="https://example.com/share.png">
<link href="https://fonts.googleapis.com/css2?family=Schibsted+Grotesk:wght@400;600&display=swap" rel="stylesheet">
<style>
body{margin:0;font-family:'Schibsted Grotesk',sans-serif}
h1{font-size:clamp(2rem,1rem + 5vw,4rem);text-wrap:balance}
.card{padding:24px;border-radius:28px;border:1px solid rgb(0 0 0 / 0.12);background:oklch(0.97 0.01 80)}
.card .inner{border-radius:4px;padding:8px}
.btn{transition:transform 150ms ease-out}
.btn:active{transform:scale(0.97)}
img{aspect-ratio:16/9}
.full{min-height:100dvh}
@keyframes rise{from{opacity:0;transform:scale(0.97)}to{opacity:1;transform:scale(1)}}
@media (prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}
:focus-visible{outline:2px solid currentColor}
</style>
</head>
<body>
<section class="full">
<h1>A calm headline</h1>
<div class="card"><div class="inner"><img src="data:image/jpeg;base64,AAAA" alt="Sample" width="640" height="360"></div></div>
<form onsubmit="event.preventDefault()"><label>Email<input name="email" type="email"></label><button type="submit">Send</button></form>
</section>
</body>
</html>"""

BAD_APP_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Bad App</title>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;600&display=swap" rel="stylesheet">
<style>
body{margin:0;font-family:Inter,Arial,sans-serif}
.app{min-height:100vh;padding:24px}
.panel{border-radius:28px;padding:24px;background:oklch(0.97 0.01 80)}
:focus-visible{outline:2px solid currentColor}
@media (prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}
</style>
</head>
<body>
<main class="app"><section class="panel"><h1>Quote calculator</h1>
<form onsubmit="event.preventDefault()"><label>Distance<input name="distance" type="number"></label><button type="submit">Save</button></form>
</section></main>
</body>
</html>"""

FIXED_APP_HTML = (
    BAD_APP_HTML.replace(
        "family=Inter:wght@400;600",
        "family=Schibsted+Grotesk:wght@400;600",
    )
    .replace("font-family:Inter,Arial,sans-serif", "font-family:'Schibsted Grotesk',sans-serif")
    .replace("min-height:100vh", "min-height:100dvh")
    .replace(
        "<title>Bad App</title>",
        '<title>Bad App</title>\n<meta property="og:image" content="https://example.com/share.png">',
    )
)


def _bad(mutate) -> str:
    changed = mutate(CLEAN_HTML)
    assert changed != CLEAN_HTML
    return changed


def test_rule_pack_loads_and_contains_the_key_rules() -> None:
    pack = public_design_taste()
    assert pack == DESIGN_TASTE
    assert len(LAYOUT_CSS_RULES) >= 8
    assert len(TYPOGRAPHY_RULES) >= 6
    assert len(MOTION_RULES) >= 7
    assert len(UI_RULES) == 10
    assert len(ACCENT_RULES) >= 4
    assert len(SLOP_TELLS) == 5
    assert len(UNSLOP_METHOD) == 3
    assert "show depth with lighter surfaces" in " ".join(LAYOUT_CSS_RULES).lower()
    assert "100dvh" in " ".join(LAYOUT_CSS_RULES)
    assert "inner radius = outer radius minus padding" in " ".join(LAYOUT_CSS_RULES)
    assert "oklch" in " ".join(LAYOUT_CSS_RULES).lower()
    assert "clamp(" in " ".join(TYPOGRAPHY_RULES)
    assert "text-wrap: balance" in " ".join(TYPOGRAPHY_RULES)
    assert "0.97" in " ".join(MOTION_RULES)
    assert "under 300ms" in " ".join(MOTION_RULES)
    assert "44px hit area" in " ".join(UI_RULES)
    assert "aspect-ratio" in " ".join(UI_RULES)
    assert "onSubmit" in " ".join(UI_RULES)
    assert "1200×630" in " ".join(UI_RULES)
    assert "Open Graph" in " ".join(CHECKLIST)
    for tell in ("glow", "gradient text", "sparkle pill", "emoji icons", "slogan headline"):
        assert tell in SLOP_TELLS
    assert "60/30/10" in " ".join(ACCENT_RULES)
    assert "reference" in " ".join(UNSLOP_METHOD).lower()


def test_fonts_are_honest_about_paid_names_and_free_picks_avoid_the_skip_list() -> None:
    fonts = DESIGN_TASTE["fonts"]
    assert "mood guide only" in fonts["paid_note"].lower()
    assert "never" in fonts["never_use"].lower()
    assert set(fonts["skip_list"]) == set(SKIP_FONTS)
    for skipped in (
        "Inter",
        "Roboto",
        "Arial",
        "Instrument Serif",
        "Fraunces",
        "Playfair Display",
        "Geist",
        "Space Grotesk",
        "Bricolage Grotesque",
        "Instrument Sans",
        "JetBrains Mono",
        "Space Mono",
    ):
        assert skipped in SKIP_FONTS
    assert set(FREE_FONT_PICKS) == set(PAID_FONT_MOODS)
    skipped_keys = {name.casefold() for name in SKIP_FONTS}
    for mood, picks in FREE_FONT_PICKS.items():
        assert 2 <= len(picks) <= 3, mood
        for pick in picks:
            assert pick["name"].casefold() not in skipped_keys, pick["name"]
            assert pick["why"].strip()
    prompt = design_taste_prompt()
    assert "Skip list - NEVER use any of these fonts" in prompt
    assert "paid names below are a mood guide only" in prompt
    assert "Schibsted Grotesk" in prompt
    assert "Never put a font from the skip list" in prompt


def test_rule_pack_and_checklist_are_in_every_build_and_review_prompt() -> None:
    site = build_prompt("A bakery site", "bakery", "editorial", kind="site")
    app = build_prompt("A quote calculator", None, "clean", kind="app")
    review = review_prompt("<!DOCTYPE html><html></html>", "A bakery site", "audit")
    for prompt in (site, app, review):
        assert "DESIGN TASTE RULE PACK" in prompt
        assert "Nested radius = outer radius minus padding." in prompt
        assert "No font from the skip list" in prompt
        assert "Open Graph image 1200×630" in prompt
        assert "100dvh, not 100vh" in prompt
        assert "60/30/10" in prompt
        assert "slop tells" in prompt.lower()
        assert "Schibsted Grotesk" in prompt


@pytest.mark.parametrize(
    ("rule", "mutate"),
    [
        (
            "skip_font",
            lambda html: _bad(
                lambda _: html.replace(
                    "font-family:'Schibsted Grotesk',sans-serif",
                    "font-family:'Inter',sans-serif",
                    1,
                )
            ),
        ),
        (
            "skip_font",
            lambda html: _bad(
                lambda _: html.replace("family=Schibsted+Grotesk", "family=Playfair+Display")
            ),
        ),
        (
            "slow_motion",
            lambda html: _bad(
                lambda _: html.replace("transition:transform 150ms", "transition:transform 600ms")
            ),
        ),
        (
            "layout_animation",
            lambda html: _bad(
                lambda _: html.replace(
                    "transition:transform 150ms ease-out",
                    "transition:left 150ms ease-out",
                )
            ),
        ),
        (
            "layout_animation",
            lambda html: _bad(
                lambda _: html.replace(
                    "@keyframes rise{from{opacity:0;transform:scale(0.97)}to{opacity:1;transform:scale(1)}}",
                    "@keyframes rise{from{top:0}to{top:12px}}",
                )
            ),
        ),
        (
            "hex_border",
            lambda html: _bad(
                lambda _: html.replace(
                    "border:1px solid rgb(0 0 0 / 0.12)",
                    "border:1px solid #cccccc",
                )
            ),
        ),
        (
            "nested_radius",
            lambda html: _bad(
                lambda _: html.replace(
                    ".card .inner{border-radius:4px;padding:8px}",
                    ".card .inner{border-radius:12px;padding:8px}",
                )
            ),
        ),
        (
            "image_aspect_ratio",
            lambda html: _bad(
                lambda _: html.replace("img{aspect-ratio:16/9}", "").replace(
                    '<img src="data:image/jpeg;base64,AAAA" alt="Sample" width="640" height="360">',
                    '<img src="data:image/jpeg;base64,AAAA" alt="Sample">',
                )
            ),
        ),
        (
            "form_no_onsubmit",
            lambda html: _bad(
                lambda _: html.replace(
                    '<form onsubmit="event.preventDefault()">', "<form>"
                )
            ),
        ),
        (
            "heading_no_clamp",
            lambda html: _bad(
                lambda _: html.replace(
                    "h1{font-size:clamp(2rem,1rem + 5vw,4rem);text-wrap:balance}",
                    "h1{font-size:48px;text-wrap:balance}",
                )
            ),
        ),
        (
            "uppercase_heading",
            lambda html: _bad(
                lambda _: html.replace(
                    "h1{font-size:clamp(2rem,1rem + 5vw,4rem);text-wrap:balance}",
                    "h1{font-size:clamp(2rem,1rem + 5vw,4rem);text-transform:uppercase}",
                )
            ),
        ),
        (
            "uppercase_heading",
            lambda html: _bad(
                lambda _: html.replace(
                    "<h1>A calm headline</h1>",
                    "<h1>WE BUILD MODERN WEBSITES FOR LOCAL BRANDS</h1>",
                )
            ),
        ),
        (
            "emoji_icon",
            lambda html: _bad(
                lambda _: html.replace(
                    "<h1>A calm headline</h1>", "<h1>A calm headline</h1><p>Fast ✦ shipping</p>"
                )
            ),
        ),
        (
            "vh_100",
            lambda html: _bad(
                lambda _: html.replace("min-height:100dvh", "min-height:100vh")
            ),
        ),
        (
            "missing_og_image",
            lambda html: _bad(
                lambda _: html.replace(
                    '<meta property="og:image" content="https://example.com/share.png">', ""
                )
            ),
        ),
        (
            "slop_stack",
            lambda html: _bad(
                lambda _: html.replace(
                    "</style>",
                    ".glow{box-shadow:0 0 40px rgba(0,0,0,.2)}"
                    ".grad{background:linear-gradient(90deg,#f00,#00f);"
                    "-webkit-background-clip:text;background-clip:text;color:transparent}"
                    "</style>",
                ).replace(
                    "<h1>A calm headline</h1>",
                    '<h1>A calm headline</h1><span class="pill">✦ New</span>',
                )
            ),
        ),
    ],
)
def test_each_checker_rule_fires_on_a_small_bad_sample(rule: str, mutate) -> None:
    report = check_design_taste(mutate(CLEAN_HTML), kind="site")
    assert report["passed"] is False
    assert report["needs_work"] is True
    assert report["screenshot_checked"] is False
    assert isinstance(report["browser_available"], bool)
    assert report["browser_reason"]
    assert rule in {item["rule"] for item in report["violations"]}
    for item in report["violations"]:
        assert set(item) == {"rule", "message", "location"}
        assert item["message"]
        assert item["location"]


def test_clean_sample_passes_and_single_slop_tell_is_not_a_stack() -> None:
    clean = check_design_taste(CLEAN_HTML, kind="site")
    assert clean["violations"] == []
    assert clean["passed"] is True
    assert clean["needs_work"] is False
    assert clean["screenshot_checked"] is False
    assert clean["browser_reason"]

    one_tell = CLEAN_HTML.replace(
        "</style>", ".glow{box-shadow:0 0 40px rgba(0,0,0,.2)}</style>"
    )
    report = check_design_taste(one_tell, kind="site")
    assert report["passed"] is True


class FakeGateway:
    def __init__(self, replies: list[str]) -> None:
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
        self.calls.append(
            {
                "history": [dict(item) for item in history],
                "context": context,
                "image": image,
                "max_tokens": max_tokens,
                "requested_model": requested_model,
            }
        )
        text = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        return ModelReply(
            text=text,
            source="model",
            routing={"provider": "test-provider", "model": "test-model"},
        )


def _app(tmp_path: Path, gateway: FakeGateway):
    app = create_app([], auth_required=False)
    app.state.setup_token = ""
    database = tmp_path / "taste.db"
    app.state.database_path = str(database)
    store = BuiltSiteStore(database)
    app.dependency_overrides[get_built_site_store] = lambda: store
    app.dependency_overrides[get_gateway] = lambda: gateway
    return app, store, database


@pytest.mark.anyio
async def test_fix_round_path_fixes_the_listed_violations(tmp_path) -> None:
    gateway = FakeGateway([BAD_APP_HTML, FIXED_APP_HTML])
    app, _store, _database = _app(tmp_path, gateway)
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/api/built-sites",
            json={"prompt": "A moving quote calculator app", "kind": "app"},
        )
        assert response.status_code == 201, response.text
        site = response.json()

    assert len(gateway.calls) == 2
    fix_prompt = gateway.calls[1]["history"][-1]["content"]
    assert "Fix the design taste violations" in fix_prompt
    assert "skip_font" in fix_prompt
    assert "missing_og_image" in fix_prompt
    assert "Fix the design taste violations" in fix_prompt
    assert "DESIGN TASTE RULE PACK" in fix_prompt
    assert site["status"] == "ready"
    taste = site["design_taste"]
    assert taste["passed"] is True
    assert taste["needs_work"] is False
    assert taste["status"] == "fixed"
    assert taste["fix_round"] is True
    assert taste["violations"] == []
    assert "Schibsted Grotesk" in site["html"]
    assert "og:image" in site["html"]


@pytest.mark.anyio
async def test_remaining_violations_mark_the_build_as_needing_work(tmp_path) -> None:
    gateway = FakeGateway([BAD_APP_HTML, BAD_APP_HTML])
    app, _store, database = _app(tmp_path, gateway)
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/api/built-sites",
            json={"prompt": "A moving quote calculator app", "kind": "app"},
        )
        assert response.status_code == 201, response.text
        site = response.json()
        detail = await client.get(f"/api/built-sites/{site['id']}")

    # Exactly one fix round, then the build reports the remaining violations.
    assert len(gateway.calls) == 2
    assert site["status"] == "ready"
    taste = site["design_taste"]
    assert taste["passed"] is False
    assert taste["needs_work"] is True
    assert taste["status"] == "needs_work"
    assert taste["fix_round"] is True
    rules = {item["rule"] for item in taste["violations"]}
    assert {"skip_font", "missing_og_image", "vh_100"} <= rules

    payload = detail.json()
    assert payload["design_taste"]["needs_work"] is True
    assert "skip_font" in {item["rule"] for item in payload["design_taste"]["violations"]}

    review = build_site_review(database, "local-owner", site)
    assert review["design_taste"]["needs_work"] is True
    assert "skip_font" in {
        item["rule"] for item in review["design_taste"]["violations"]
    }
