"""Focused tests for the owner's live 3D guide check."""

from __future__ import annotations

from app.services.site_guide import (
    GUIDE_REQUIRED_SECTIONS,
    LIVE_3D_GUIDE_PROMPT,
    evaluate_guide,
    guide_failure_message,
    guide_missing_reasons,
    guide_repair_prompt,
)
from tests.guide_fixture import GUIDE_SITE_HTML, decorate_with_guide

PLAIN_TEMPLATE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Old template site</title>
<style>body{margin:0;font-family:Arial,sans-serif;background:#fff;color:#111}.card{padding:24px}</style>
</head><body><main><h1>Old baked page</h1><p>This is a static template copy.</p>
<div class="card">Plain box</div></main></body></html>"""


def test_guide_prompt_is_loaded_from_the_stored_config() -> None:
    assert "LIVE 3D SITE GUIDE" in LIVE_3D_GUIDE_PROMPT
    assert "No video files" in LIVE_3D_GUIDE_PROMPT
    assert "STEP 09" in LIVE_3D_GUIDE_PROMPT
    assert GUIDE_REQUIRED_SECTIONS == (
        "hero",
        "close-up",
        "apart",
        "around",
        "rebuild",
        "outro",
    )


def test_passing_guide_site_has_no_missing_items() -> None:
    result = evaluate_guide(GUIDE_SITE_HTML)
    assert result["passed"] is True
    assert result["missing"] == []
    assert result["failed"] == 0
    assert result["total"] >= 20
    assert any(check["id"] == "3d_scene" and check["passed"] for check in result["checks"])
    assert any(check["id"] == "scroll_camera" and check["passed"] for check in result["checks"])
    assert any(check["id"] == "rounded_shapes" and check["passed"] for check in result["checks"])


def test_static_template_fails_with_plain_reasons() -> None:
    result = evaluate_guide(PLAIN_TEMPLATE)
    assert result["passed"] is False
    missing = result["missing"]
    assert len(missing) >= 10
    reasons = "\n".join(missing)
    assert "real 3D scene" in reasons
    assert "full-screen canvas at position: fixed" in reasons
    assert "scroll" in reasons.lower()
    assert "studio" in reasons.lower()
    assert "MeshPhysicalMaterial" in reasons
    assert "required page sections" in reasons.lower()
    assert "rounded" in reasons.lower()
    # Reasons are plain sentences, not patterns or exceptions.
    for line in missing:
        assert line.endswith("."), line
        assert "regex" not in line.lower()
        assert "Traceback" not in line


def test_model_or_video_and_sharp_corners_fail() -> None:
    with_video = GUIDE_SITE_HTML.replace(
        "</body>", '<video src="hero.mp4" autoplay></video></body>'
    ).replace(
        ".guide-card{padding:32px 28px;border-radius:28px;",
        ".guide-card{padding:32px 28px;border-radius:2px;",
    )
    result = evaluate_guide(with_video)
    reasons = "\n".join(result["missing"])
    assert "Remove video files and downloaded models" in reasons
    assert "sharp corners" in reasons.lower()


def test_deduplicated_plain_failure_message_lists_every_gap() -> None:
    missing = guide_missing_reasons(PLAIN_TEMPLATE)
    message = guide_failure_message(missing)
    assert message.startswith("The site did not pass the live 3D guide check:")
    for line in missing:
        assert f"- {line}" in message
    assert guide_failure_message([]) == "The site did not pass the live 3D guide check."


def test_repair_prompt_keeps_the_build_and_names_the_missing_items() -> None:
    prompt = guide_repair_prompt(
        PLAIN_TEMPLATE,
        "A brass pour-over kettle site",
        ["Add a real 3D scene built in code with three.js or WebGL on a <canvas>."],
        mode="build",
        vibe="award",
    )
    assert "failed the live 3D guide check" in prompt
    assert "A brass pour-over kettle site" in prompt
    assert "Add a real 3D scene built in code" in prompt
    assert "Current HTML:" in prompt
    assert "Do not remove the 3D scene" in prompt


def test_decorated_legacy_fixture_passes_guide_check() -> None:
    assert evaluate_guide(decorate_with_guide(PLAIN_TEMPLATE))["passed"] is True
