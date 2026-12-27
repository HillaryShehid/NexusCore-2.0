"""Design skill pack: prompt rules, motion/blocks and the fix loop."""

from __future__ import annotations

from app.services.design_skill import (
    BLOCKS_LIBRARY,
    MOTION_LIBRARY,
    design_skill_prompt,
    public_design_skill,
    run_screenshot_fix_loop,
)
from app.services.site_builder import build_prompt, review_prompt


def test_design_skill_is_attached_to_build_and_review_prompts() -> None:
    pack = design_skill_prompt()
    assert "BUILT-IN DESIGN SKILL PACK" in pack
    assert "#2dd4bf" in pack and "#8b5cf6" in pack
    assert "Rounded shapes everywhere" in pack
    assert "soft teal/violet glow" in pack
    assert "never forcing Nexus teal" in pack
    assert len(MOTION_LIBRARY) >= 5 and len(BLOCKS_LIBRARY) >= 5
    for motion in MOTION_LIBRARY:
        assert motion["name"] in pack and motion["css"][:20] in pack
    for block in BLOCKS_LIBRARY:
        assert block["name"] in pack and block["html"][:20] in pack

    site = build_prompt("A bakery site", "bakery", "editorial", kind="site")
    app = build_prompt("A quote calculator", None, "clean", kind="app")
    review = review_prompt("<!DOCTYPE html><html></html>", "A bakery site", "audit")
    assert "BUILT-IN DESIGN SKILL PACK" in site
    assert "BUILT-IN DESIGN SKILL PACK" in app
    assert "BUILT-IN DESIGN SKILL PACK" in review

    public = public_design_skill()
    assert public["brand"]["palette"]["teal"] == "#2dd4bf"
    assert len(public["motion"]) == len(MOTION_LIBRARY)
    assert len(public["blocks"]) == len(BLOCKS_LIBRARY)
    assert "available" in public["browser"]


def test_static_fix_loop_adds_safe_fixes_and_rechecks() -> None:
    html = "<!DOCTYPE html><html><head><title>Test</title></head><body><h1>Hello</h1></body></html>"
    report = run_screenshot_fix_loop(html)
    assert report["fixed_html"] != html
    assert "viewport" in report["fixes_applied"]
    assert "<meta name=\"viewport\"" in report["fixed_html"]
    assert ":focus-visible" in report["fixed_html"]
    assert "prefers-reduced-motion" in report["fixed_html"]
    assert "overflow-x:clip" in report["fixed_html"]
    # The static rules pass after the fix; no browser means no screenshot claim.
    assert report["remaining"] == []
    assert report["passed"] is True
    assert report["browser_available"] is False
    assert report["screenshots"] == []
    assert report["rounds"] == []
    assert "playwright" in report["browser_reason"].lower() or "chromium" in report["browser_reason"].lower()

    complete = (
        "<!DOCTYPE html><html><head><meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
        "<style>html,body{overflow-x:clip}:focus-visible{outline:2px solid teal}"
        "@media (prefers-reduced-motion:reduce){*{animation:none}}</style></head>"
        "<body><h1>Ready</h1></body></html>"
    )
    clean = run_screenshot_fix_loop(complete)
    assert clean["fixes_applied"] == []
    assert clean["fixed_html"] == complete
    assert clean["remaining"] == []
