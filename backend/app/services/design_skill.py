"""Built-in design skill pack for the Builder.

The Builder always attaches the brand rules, motion library and block library.
Before the owner sees a build, the design check opens a real headless Chromium
when Playwright is installed, screenshots the page at desktop and phone widths,
finds layout errors and applies safe fixes, then checks again. When the
browser is not installed, the check reports that plainly and still runs the
static rules plus the same safe CSS fixes.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any, Final

BRAND_RULES: Final[dict[str, Any]] = {
    "name": "Nexus Design Skill",
    "palette": {
        "teal": "#2dd4bf",
        "teal_deep": "#14b8a6",
        "violet": "#8b5cf6",
        "violet_soft": "#a78bfa",
        "ink": "#071018",
        "cream": "#f7f4ee",
        "muted": "#94a3b8",
    },
    "rules": [
        "Rounded shapes everywhere: cards and panels 20-32px, controls 12-16px, badges and buttons pill shaped.",
        "Lively, clean layouts: clear hierarchy, generous spacing, one strong idea per section, real photos or real content.",
        "Nexus surfaces use teal with small violet accents, soft teal/violet glow (low opacity, never neon), and calm ink neutrals.",
        "Client sites keep the client's own palette and accent. Apply the rounded, lively and soft-glow rules with that palette, never forcing Nexus teal onto a client site.",
        "Motion is soft and useful: gentle hover lifts, focus rings, small glows. No loud sci-fi, no glitch, no parallax, no fake numbers.",
        "Always show real numbers from the data. Never round up, invent or overstate a count.",
        "Write clear and complete CSS; include focus-visible styles and prefers-reduced-motion.",
    ],
}

MOTION_LIBRARY: Final[tuple[dict[str, str], ...]] = (
    {
        "id": "hover-lift",
        "name": "Soft hover lift",
        "css": ".lift{transition:transform .18s ease,box-shadow .18s ease}.lift:hover{transform:translateY(-4px);box-shadow:0 18px 40px rgba(15,23,42,.12)}",
    },
    {
        "id": "soft-glow",
        "name": "Soft teal glow",
        "css": ".glow{transition:box-shadow .2s ease,border-color .2s ease}.glow:hover{box-shadow:0 0 0 1px rgba(45,212,191,.35),0 0 28px rgba(45,212,191,.18)}",
    },
    {
        "id": "press",
        "name": "Button press",
        "css": ".press{transition:transform .12s ease}.press:active{transform:scale(.97)}",
    },
    {
        "id": "arrow-nudge",
        "name": "Arrow nudge",
        "css": ".nudge span{display:inline-block;transition:transform .18s ease}.nudge:hover span{transform:translateX(4px)}",
    },
    {
        "id": "photo-zoom",
        "name": "Photo zoom",
        "css": ".photo{overflow:hidden;border-radius:28px}.photo img{transition:transform .35s ease}.photo:hover img{transform:scale(1.035)}",
    },
    {
        "id": "underline-slide",
        "name": "Link underline slide",
        "css": ".link-slide{background:linear-gradient(currentColor,currentColor) left bottom/0 2px no-repeat;transition:background-size .2s ease}.link-slide:hover{background-size:100% 2px}",
    },
    {
        "id": "reduced-motion",
        "name": "Reduced motion guard",
        "css": "@media (prefers-reduced-motion:reduce){*,*::before,*::after{transition:none!important;animation:none!important;scroll-behavior:auto!important}}",
    },
)

BLOCKS_LIBRARY: Final[tuple[dict[str, str], ...]] = (
    {
        "id": "split-hero",
        "name": "Split hero with pill label",
        "html": (
            '<header class="hero"><div class="hero-copy"><span class="pill">Local and independent</span>'
            '<h1>Clear headline with one promise</h1><p>One sentence that says who it is for and why it matters.</p>'
            '<a class="btn" href="#contact">Book a visit</a></div>'
            '<figure class="photo"><img src="REAL_PHOTO" alt="Describe the real photo"></figure></header>'
        ),
    },
    {
        "id": "bento-services",
        "name": "Rounded bento service cards",
        "html": (
            '<section class="bento"><article class="bento-card wide"><h2>Signature service</h2>'
            '<p>What it is, who it helps and the real starting price.</p></article>'
            '<article class="bento-card"><h3>Fast option</h3><p>Short proof with a real detail.</p></article>'
            '<article class="bento-card"><h3>Visit us</h3><p>Real hours, phone and address.</p></article></section>'
        ),
    },
    {
        "id": "photo-mosaic",
        "name": "Asymmetric photo mosaic",
        "html": (
            '<section class="mosaic"><figure class="photo tall"><img src="REAL_PHOTO" alt="Real subject"></figure>'
            '<figure class="photo"><img src="REAL_PHOTO" alt="Real detail"></figure>'
            '<figure class="photo"><img src="REAL_PHOTO" alt="Real place"></figure></section>'
        ),
    },
    {
        "id": "stat-band",
        "name": "Honest stat band",
        "html": (
            '<section class="stat-band"><div><strong>7</strong><span>years open</span></div>'
            '<div><strong>120</strong><span>orders each week</span></div>'
            '<div><strong>4.8</strong><span>average rating</span></div></section>'
        ),
    },
    {
        "id": "quote-card",
        "name": "Tinted quote card",
        "html": (
            '<section class="quote-card"><blockquote>One specific sentence from a real customer.</blockquote>'
            '<p><strong>Customer name</strong> · real role</p></section>'
        ),
    },
    {
        "id": "process-steps",
        "name": "Numbered process steps",
        "html": (
            '<ol class="steps"><li><span>1</span><div><h3>Tell us what you need</h3><p>Real next action.</p></div></li>'
            '<li><span>2</span><div><h3>We confirm the plan</h3><p>Real timing or price note.</p></div></li>'
            '<li><span>3</span><div><h3>Pick up or visit</h3><p>Real location detail.</p></div></li></ol>'
        ),
    },
    {
        "id": "faq-accordion",
        "name": "Accessible FAQ rows",
        "html": (
            '<section class="faq"><details><summary>Question a real visitor asks</summary>'
            '<p>Direct answer with real facts.</p></details>'
            '<details><summary>Second real question</summary><p>Direct answer.</p></details></section>'
        ),
    },
    {
        "id": "cta-footer",
        "name": "Closing call to action",
        "html": (
            '<footer class="cta"><h2>One clear closing line</h2>'
            '<a class="btn" href="tel:+10000000000">Call to book</a>'
            '<p>Address · hours · small print</p></footer>'
        ),
    },
)


def design_skill_prompt() -> str:
    """Compact skill pack attached to every build and review prompt."""
    motions = "\n".join(
        f"- {item['name']}: {item['css']}" for item in MOTION_LIBRARY
    )
    blocks = "\n".join(
        f"- {item['name']}: {item['html']}" for item in BLOCKS_LIBRARY
    )
    rules = "\n".join(f"- {line}" for line in BRAND_RULES["rules"])
    palette = BRAND_RULES["palette"]
    return (
        "BUILT-IN DESIGN SKILL PACK (always applies)\n"
        f"Brand palette: teal {palette['teal']}, deep teal {palette['teal_deep']}, "
        f"violet {palette['violet']}, soft violet {palette['violet_soft']}, "
        f"ink {palette['ink']}, cream {palette['cream']}.\n"
        f"Brand rules:\n{rules}\n\n"
        f"Motion library (copy the CSS that fits the page; keep it gentle):\n{motions}\n\n"
        f"Ready-made design blocks (adapt copy, photos and classes; never copy placeholder text):\n{blocks}\n"
    )


def browser_status() -> dict[str, Any]:
    try:
        import playwright.sync_api  # noqa: F401
    except Exception:
        return {
            "available": False,
            "reason": "The Python package playwright is not installed on this server.",
        }
    return {"available": True, "reason": ""}


def _static_issues(html: str) -> list[dict[str, Any]]:
    text = html or ""
    lower = text.lower()
    issues: list[dict[str, Any]] = []
    if not re.search(r"<meta[^>]+name=[\"']viewport[\"']", lower):
        issues.append(
            {
                "id": "viewport",
                "message": "Missing the responsive viewport meta tag.",
                "fixable": True,
            }
        )
    if ":focus-visible" not in lower:
        issues.append(
            {
                "id": "focus",
                "message": "Missing visible :focus-visible styles.",
                "fixable": True,
            }
        )
    if "prefers-reduced-motion" not in lower:
        issues.append(
            {
                "id": "reduced_motion",
                "message": "Missing the prefers-reduced-motion guard.",
                "fixable": True,
            }
        )
    if "overflow-x: clip" not in lower and "overflow-x:clip" not in lower:
        issues.append(
            {
                "id": "overflow_css",
                "message": "Missing overflow-x: clip on the page wrapper.",
                "fixable": True,
            }
        )
    return issues


def _inject(html: str, extra: str) -> str:
    if not extra.strip():
        return html
    if re.search(r"</head>", html, re.IGNORECASE):
        return re.sub(
            r"</head>",
            lambda match: extra + "\n" + match.group(0),
            html,
            count=1,
            flags=re.IGNORECASE,
        )
    return extra + "\n" + html


def _auto_fix(html: str, issues: list[dict[str, Any]]) -> tuple[str, list[str]]:
    ids = {str(item.get("id")) for item in issues if item.get("fixable")}
    if not ids:
        return html, []
    pieces: list[str] = []
    applied: list[str] = []
    if "viewport" in ids:
        pieces.append(
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
        )
        applied.append("viewport")
    css: list[str] = []
    if ids & {"overflow_css", "overflow"}:
        css.append("html,body{overflow-x:clip!important;max-width:100%!important;}")
        css.append("*,*::before,*::after{box-sizing:border-box;}")
        css.append("img,svg,video{max-width:100%;}")
        applied.append("overflow")
    if "focus" in ids:
        css.append(
            ":focus-visible{outline:3px solid #2dd4bf;outline-offset:3px;border-radius:8px;}"
        )
        applied.append("focus")
    if "reduced_motion" in ids:
        css.append(
            "@media (prefers-reduced-motion:reduce){*,*::before,*::after{transition:none!important;animation:none!important;scroll-behavior:auto!important;}}"
        )
        applied.append("reduced_motion")
    if css:
        pieces.append(
            '<style data-design-skill-fix="true">\n' + "\n".join(css) + "\n</style>"
        )
    return _inject(html, "\n".join(pieces)), applied


_METRICS_JS = """
() => {
  const vw = window.innerWidth;
  const doc = document.documentElement;
  const offenders = [];
  for (const el of document.querySelectorAll('body *')) {
    const style = getComputedStyle(el);
    if (style.display === 'none' || style.visibility === 'hidden') continue;
    const rect = el.getBoundingClientRect();
    if (rect.width === 0 || rect.height === 0) continue;
    if (rect.right > vw + 2 || rect.left < -2) {
      const name = el.tagName.toLowerCase() + (el.id ? '#' + el.id : '');
      offenders.push(name + ':' + Math.round(rect.left) + '..' + Math.round(rect.right));
      if (offenders.length >= 6) break;
    }
  }
  const tinyText = [];
  for (const el of document.querySelectorAll('p,li,span,a,button,small,label,div')) {
    if (el.children.length > 0) continue;
    if (!(el.textContent || '').trim()) continue;
    if (parseFloat(getComputedStyle(el).fontSize) < 11) {
      tinyText.push(el.tagName.toLowerCase());
      if (tinyText.length >= 4) break;
    }
  }
  const smallTargets = [];
  for (const el of document.querySelectorAll('button,a[href],input,select,textarea')) {
    const rect = el.getBoundingClientRect();
    if (rect.width === 0 || rect.height === 0) continue;
    if (rect.width < 36 || rect.height < 36) {
      smallTargets.push(el.tagName.toLowerCase());
      if (smallTargets.length >= 4) break;
    }
  }
  return {
    scrollWidth: Math.max(doc.scrollWidth, document.body ? document.body.scrollWidth : 0),
    viewport: vw,
    offenders,
    tinyText,
    smallTargets,
  };
}
"""


def _inspect_page(browser: Any, html: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Open the page in headless Chromium, screenshot it and measure errors."""
    issues: list[dict[str, Any]] = []
    screenshots: list[dict[str, Any]] = []
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    page = context.new_page()
    console_errors: list[str] = []

    def on_console(message: Any) -> None:
        if getattr(message, "type", "") == "error":
            console_errors.append(str(getattr(message, "text", ""))[:200])

    def on_error(error: Any) -> None:
        console_errors.append(str(error)[:200])

    page.on("console", on_console)
    page.on("pageerror", on_error)
    page.set_content(html, wait_until="load")
    page.wait_for_timeout(180)
    if console_errors:
        issues.append(
            {
                "id": "console",
                "message": f"{len(console_errors)} browser console error(s): {console_errors[0]}",
                "fixable": False,
            }
        )
    for name, width, height in (("desktop", 1440, 900), ("mobile", 390, 844)):
        page.set_viewport_size({"width": width, "height": height})
        page.wait_for_timeout(120)
        metrics = page.evaluate(_METRICS_JS)
        shot = page.screenshot(full_page=False, type="png")
        screenshots.append(
            {
                "viewport": name,
                "width": width,
                "height": height,
                "bytes": len(shot),
                "sha256": hashlib.sha256(shot).hexdigest()[:16],
            }
        )
        if int(metrics.get("scrollWidth") or 0) > int(metrics.get("viewport") or width) + 2:
            offenders = list(metrics.get("offenders") or [])
            issues.append(
                {
                    "id": f"overflow_{name}",
                    "message": (
                        f"Sideways overflow at {width}px: page is {metrics.get('scrollWidth')}px wide."
                        + (f" Offenders: {', '.join(offenders)}." if offenders else "")
                    ),
                    "fixable": True,
                    "viewport": name,
                }
            )
        if metrics.get("tinyText"):
            issues.append(
                {
                    "id": f"tiny_text_{name}",
                    "message": f"Text below 11px at {width}px ({', '.join(metrics['tinyText'])}).",
                    "fixable": False,
                    "viewport": name,
                }
            )
        if metrics.get("smallTargets"):
            issues.append(
                {
                    "id": f"small_targets_{name}",
                    "message": f"Tap targets under 36px at {width}px ({', '.join(metrics['smallTargets'])}).",
                    "fixable": False,
                    "viewport": name,
                }
            )
    context.close()
    return issues, screenshots


def run_screenshot_fix_loop(html: str, *, max_rounds: int = 2) -> dict[str, Any]:
    """Screenshot, find visual errors, apply safe fixes and check again."""
    original = html or ""
    fixed = original
    initial = _static_issues(fixed)
    status = browser_status()
    if not status["available"]:
        candidate, applied = _auto_fix(fixed, initial)
        remaining = _static_issues(candidate)
        return {
            "browser_available": False,
            "browser_reason": status["reason"],
            "initial_issues": initial,
            "rounds": [],
            "fixes_applied": applied,
            "remaining": remaining,
            "fixed_html": candidate,
            "passed": not remaining,
            "screenshots": [],
        }

    from playwright.sync_api import sync_playwright  # type: ignore

    rounds: list[dict[str, Any]] = []
    screenshots: list[dict[str, Any]] = []
    applied_all: list[str] = []
    remaining: list[dict[str, Any]] = []
    try:
        with sync_playwright() as runtime:
            browser = runtime.chromium.launch(
                headless=True, args=["--no-sandbox", "--disable-dev-shm-usage"]
            )
            try:
                for round_number in range(1, max(1, max_rounds) + 1):
                    browser_issues, shots = _inspect_page(browser, fixed)
                    screenshots.extend(shots)
                    issues = _static_issues(fixed) + browser_issues
                    rounds.append(
                        {"round": round_number, "issues": issues, "screenshots": shots}
                    )
                    remaining = issues
                    candidate, applied = _auto_fix(fixed, issues)
                    if not applied or candidate == fixed:
                        break
                    applied_all.extend(applied)
                    fixed = candidate
                else:
                    # The last round applied fixes: verify them before returning.
                    browser_issues, shots = _inspect_page(browser, fixed)
                    screenshots.extend(shots)
                    remaining = _static_issues(fixed) + browser_issues
                    rounds.append(
                        {
                            "round": len(rounds) + 1,
                            "verify": True,
                            "issues": remaining,
                            "screenshots": shots,
                        }
                    )
            finally:
                browser.close()
    except Exception as exc:  # noqa: BLE001 - keep the build alive and report honestly
        return {
            "browser_available": False,
            "browser_reason": f"Headless Chromium could not start: {str(exc)[:240]}",
            "initial_issues": initial,
            "rounds": rounds,
            "fixes_applied": applied_all,
            "remaining": remaining or initial,
            "fixed_html": fixed,
            "passed": False,
            "screenshots": screenshots,
        }

    return {
        "browser_available": True,
        "browser_reason": "",
        "initial_issues": initial,
        "rounds": rounds,
        "fixes_applied": sorted(set(applied_all)),
        "remaining": remaining,
        "fixed_html": fixed,
        "passed": not remaining,
        "screenshots": screenshots,
    }


def public_design_skill() -> dict[str, Any]:
    return {
        "brand": BRAND_RULES,
        "motion": list(MOTION_LIBRARY),
        "blocks": list(BLOCKS_LIBRARY),
        "browser": browser_status(),
    }


__all__ = [
    "BLOCKS_LIBRARY",
    "BRAND_RULES",
    "MOTION_LIBRARY",
    "browser_status",
    "design_skill_prompt",
    "public_design_skill",
    "run_screenshot_fix_loop",
]
