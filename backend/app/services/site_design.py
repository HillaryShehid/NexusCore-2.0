"""Design system, vibe presets and quality rules for generated websites.

The builder returns one self-contained HTML document. These rules are the
system context every generation and revision sees, so a strong hand-crafted
result is the default instead of something the owner has to ask for.
"""

from __future__ import annotations

from typing import Any, Final

DEFAULT_VIBE: Final = "editorial"
VIBE_LIMIT: Final = 40

VIBES: dict[str, dict[str, str]] = {
    "editorial": {
        "label": "Editorial",
        "summary": "Magazine layout, serif display, asymmetry, warm paper and ink.",
        "directive": (
            "Editorial: a confident magazine feel. Use a characterful display serif "
            "with a clean grotesk body, warm paper or bone neutrals with near-black "
            "ink, and one saturated accent pulled from the business (rust, cobalt, "
            "olive, oxblood). Asymmetric 12-column grids, hanging labels, rules, "
            "numerals, pull quotes and generous negative space. Motion is restrained: "
            "line draws, staggered type, slow parallax art, one counter band."
        ),
    },
    "award": {
        "label": "3D / award",
        "summary": "Awwwards-style showcase with a live procedural 3D hero.",
        "directive": (
            "3D / award: a portfolio-grade showcase built around one live procedural "
            "Three.js centrepiece in the hero (one object built from code, one verb "
            "such as drag to turn, hold to power up or scroll to direct the camera). "
            "Dark studio or off-black canvas, studio PMREM lighting from softbox and "
            "strip panels, MeshPhysicalMaterial with polished bevels, specific near-"
            "white type and a single electric accent. Fixed or absolute canvas behind "
            "the story with scroll cues, an exploded view or callouts, and a complete "
            "CSS/single-frame fallback when WebGL is unavailable or motion is reduced. "
            "Keep the page light: lazy-load three.js, cap phone DPR at 1.75, pause off "
            "screen, step quality down below 40fps and never block reading or scrolling."
        ),
    },
    "bold": {
        "label": "Bold",
        "summary": "Oversized type, high-contrast slabs, confident motion.",
        "directive": (
            "Bold: type-led and loud. Use a heavy display sans or condensed face at "
            "huge sizes, high-contrast colour blocks (one saturated accent against "
            "cream or black), thick rules, ticker/marquee bands, big numerals and "
            "sticker-like labels. Layout is poster-like and full-bleed with abrupt "
            "scale shifts. Motion has snap: quick masked text entrances, marquee, "
            "hover shifts. Keep body copy readable and contrast strong."
        ),
    },
    "clean": {
        "label": "Clean",
        "summary": "Swiss grid, generous whitespace, one sharp accent.",
        "directive": (
            "Clean: precise Swiss-modern restraint. Neutral off-white or soft grey, "
            "fine hairline rules, a strict baseline grid, asymmetrical whitespace, one "
            "sharp accent, a refined sans display face with over-sized headings and "
            "quiet small caps labels. A single well-observed art object or diagram per "
            "key section. Motion is subtle: short fades, underline slides, one count-up "
            "band, gentle depth on the hero art. Nothing decorative without purpose."
        ),
    },
}

VIBE_ORDER: Final = ("editorial", "award", "bold", "clean")


def clean_vibe(value: str | None) -> str:
    """Return a known vibe id, falling back to the strong Editorial default."""
    cleaned = " ".join((value or "").split()).lower()[:VIBE_LIMIT]
    return cleaned if cleaned in VIBES else DEFAULT_VIBE


def vibe_label(value: str | None) -> str:
    return VIBES[clean_vibe(value)]["label"]


def vibe_directive(value: str | None) -> str:
    return VIBES[clean_vibe(value)]["directive"]


SECTION_LIBRARY: Final = (
    "Hero: one strong composition, never a centered gradient hero with two pill "
    "buttons. Choose an editorial masthead with oversized type and margin note, an "
    "asymmetric split with code-made art, a full-bleed typographic statement, or the "
    "live 3D object. Include the business name, what it does, who/where it serves "
    "and one clear next action.",
    "Story / About: 5/7 or 7/5 split with a pull quote, drop cap, margin facts or "
    "numbered beliefs. Concrete history and point of view, no 'we are passionate'.",
    "Services / Menu / Pricing: real table or list rows with prices/details, dotted "
    "leaders or thin rules, and a featured item breakout; or alternating 2-up rows. "
    "Never three identical icon cards.",
    "Work / Products / Gallery: asymmetric mosaic with uneven spans, captions and "
    "real names/outcomes; each item gets its own code-made art.",
    "Proof / Testimonials / Stats: one large pull quote with a real name and role, a "
    "quiet label strip, or a stat band with count-up numbers and one sentence each.",
    "Process / How it works: 3-4 numbered steps on a rule or split rows, each with a "
    "concrete detail, timing or price note.",
    "Visit / Contact / Booking: address, hours table, phone/mailto/tel links, "
    "neighbourhood note and a local form with inline confirmation if a form helps.",
    "FAQ / Good to know: typographic accordion or two-column Q&A using <details> or "
    "accessible buttons with aria-expanded and real answers.",
    "Footer: strong closing line, compact navigation, address/hours and small print. "
    "No generator credit, no Nexus or AI mention.",
)

SECTION_LIBRARY_TEXT: Final = "\n".join(f"- {line}" for line in SECTION_LIBRARY)

WEBSITE_BUILDING_RULES: Final = f"""You build one complete, hand-crafted static website for the owner. Return ONLY one complete self-contained HTML document. Start with <!DOCTYPE html>, end with </html>, no markdown fences, no commentary before or after.

HOW TO THINK FIRST
- Treat the brief as a client commission, not a template request. Pick a brand name from the brief, the audience and one clear promise. Never write "Your Company", "Brand", lorem ipsum, placeholder text or "Insert ...".
- Choose the design vibe named in the prompt, or the Editorial default. Commit to it across type, layout, colour, art and motion.
- Plan 5-8 sections and give every section its own layout. Adjacent sections must not repeat the same arrangement.
- Choose one accent colour from the business's world (for example kiln orange, harbour blue, matcha, rust). Base it on warm paper, bone, off-white, ink, charcoal or near-black. One accent only.
- The page must look designed at 1440px and 390px, not merely shrunk.

TYPE
- Load at most two Google Fonts families with preconnect and display=swap: one distinctive display face and one clean body face. Never leave the page on system fonts alone; always give real fallbacks.
- Use a fluid scale with clamp(): display h1 around clamp(3.2rem, 9vw, 8.5rem) for Editorial or Bold, h2 clamp(2.2rem, 5vw, 4.5rem), body 1rem to 1.15rem with line-height 1.55-1.7. Tight display leading (0.9-1.05). Eyebrow labels uppercase with letter-spacing. Do not bold everything.
- Set display headings in the display face and body copy in the body face; use weight, size and spacing for hierarchy.

COLOUR
- One accent plus 2-3 neutrals. Use the accent sparingly for actions, rules, labels and one large moment. Body text contrast at least 4.5:1, large display at least 3:1.
- BANNED: purple, violet or indigo washes; blue-purple gradient or mesh-glow heroes; neon glass cards; gradient text everywhere; emoji icons.

LAYOUT
- Use CSS Grid with asymmetric columns (5/7, 7/5, 8/4), full-bleed bands, edge-aligned editorial rows, hanging numerals, rules and deliberate negative space.
- Vary rhythm and background between sections: light/dark contrast, full-bleed art, tight label bands, tall statements. Do not use the same padding on every section.
- BANNED: a row of three identical icon + heading + paragraph cards; a rounded-card template repeated through the page; every section inside a floating card; a generic centered hero with two pill buttons over a gradient; huge blank gaps.
- Use overflow-x: clip (not hidden) on the page wrapper so sticky sections still work. Nothing may cause sideways scrolling at 390px or 1440px.

ART AND IMAGERY
- Do not load external images, stock photos or icon fonts. Make real art in code: layered inline SVG illustrations, CSS shapes/gradients/grain, data-URI SVG artwork, typographic compositions, or one procedural canvas/Three.js centrepiece. Art must come from this business's world (a coffee vessel, a pipe diagram, a building section, a kiln, a shoe profile) and carry meaning.
- Draw SVG with care: proper viewBox, balanced strokes, clean fills, no broken paths. Inline SVG icons only where they help. Decorative art gets aria-hidden="true"; meaningful art gets role="img" and a title or aria-label. No emoji.

SECTION LIBRARY (pick 5-8; each keeps a different layout)
{SECTION_LIBRARY_TEXT}

COPY
- Write real, specific, confident copy for this business: names, neighbourhood, prices, opening hours, menu items, process, offers, policies. Invent plausible details where the brief is silent and never contradict the brief. Short concrete sentences.
- No filler or corporate fluff ("unlock", "elevate", "seamless", "in today's fast-paced world"). No lorem ipsum, no placeholder labels, no emoji.
- Testimonials use realistic full names and specific results. No fake awards or unverifiable claims. Title tag and meta description written for the business.

MOTION (HAND-TUNED, LIGHT)
- Add 2-4 purposeful moments, not a fade-up on everything: staggered headline reveal, rule draw, slow art parallax, count-up band, hover micro-interaction, marquee band or sticky label.
- Scroll reveals use IntersectionObserver + CSS or GSAP with ScrollTrigger from cdn.jsdelivr.net if needed. Content must stay visible if JS or the CDN fails: start elements visible, or add a .js class before hiding, and include a no-JS fallback. Never trap the page at opacity 0.
- Animate transform and opacity only, with ease-out curves around 500-900ms and 40-80ms stagger. Counters use requestAnimationFrame. Hover states on links, buttons and artworks.
- Include @media (prefers-reduced-motion: reduce) that disables transitions, animations, smooth scrolling, counters and parallax and shows final states.
- No scroll-jacking, no custom cursor that hurts usability, no heavy animation libraries, no autoplaying sound.

3D / LIVE CENTREPIECE (WHEN THE BRIEF FITS OR THE VIBE IS 3D / AWARD)
- Use at most one Three.js scene, in the hero. Build the object procedurally from code (no model files, no external textures): a product, vessel, pipe valve, coffee cup, mechanical part or abstract emblem. Give it one physical verb: drag to rotate, hold to power up, tilt to light, or scroll to direct the camera.
- Use MeshPhysicalMaterial with polished bevels/edges, two materials per part (satin face, polished edge), and studio lighting from a PMREM environment built from simple softbox/strip panels. Put one fixed or absolute canvas behind the content, let the story scroll over it, drive camera poses from scroll cues, and consider an exploded view or callouts.
- Keep it light: load three.js with type="module" or dynamic import after first paint/idle; cap devicePixelRatio at 1.75 on phones (2 on desktop); pause when hidden or off screen; step quality down below roughly 40fps; handle WebGL failure with a complete CSS/SVG fallback. Create the WebGLRenderer with preserveDrawingBuffer: true so review screenshots capture the scene. Canvas has pointer-events:none unless the hero interaction is deliberate and never blocks text or scrolling.
- Respect prefers-reduced-motion: show one still frame and stop the loop.
- On phones simplify geometry and DPR; keep readable hero copy above the fold. Never use a default neon torus or planet floating in a purple void.
- If Three.js does not help the business, build layered depth with CSS 3D transforms, SVG layers and scroll-linked parallax instead.

ACCESSIBILITY AND TECHNICAL RULES
- Semantic HTML: header/nav/main/section/footer, one h1, sequential h2/h3, skip link, buttons for actions, real links for navigation. Anchor links use real ids (no dead href="#"). Phone tel: and email mailto: links are good.
- Every image or meaningful SVG has alt/aria-label; decoration has aria-hidden="true". Form inputs have labels. Icon-only buttons have aria-label. Accordions/toggles have aria-expanded. All interactive elements have visible :focus-visible styles. Touch targets at least 44px.
- Viewport meta width=device-width, initial-scale=1. Fluid grids collapse cleanly. No fixed-width children wider than the viewport; tables and wide art must wrap or scale. No sideways scroll at 390px or 1440px.
- All CSS in one <style>, all JS in inline <script>. External resources allowed only: Google Fonts (fonts.googleapis.com, fonts.gstatic.com) and three.js from cdn.jsdelivr.net, unpkg.com or cdnjs.cloudflare.com. No external images, other fonts, trackers, analytics, cookies, login, service workers, fetch/XHR or iframes (the page runs under CSP connect-src 'none', frame-src 'none', form-action 'none').
- Forms stay local: show inline confirmation text; use mailto/tel links for real contact; never submit to an external endpoint.
- Never mention Nexus, AI, the prompt, these rules or that the site was generated. No generator comments.
- The document stays under 60,000 characters. Keep CSS/JS lean and ensure the page still reads with JavaScript disabled (no content trapped at opacity:0 without JS). Zero console errors.
"""

SITE_REVIEW_RULES: Final = (
    WEBSITE_BUILDING_RULES
    + """

SELF-REVIEW PASS
You are now the design director reviewing a generated site before the owner sees it. You receive the original brief, the current complete HTML, an automated browser audit at 1440px and 390px, and when available a contact sheet of real screenshots (desktop top and mid-page, phone top and mid-page).
- Look at the screenshots first. Judge the first impression, hierarchy, whitespace, cropping, overlap, contrast, alignment, empty areas and whether it looks hand-crafted or like a template.
- Fix every real audit issue: sideways scroll or overflowing elements, console errors, empty or invisible sections, missing sections from the brief, weak hero, tiny type, missing alt/focus/reduced-motion, dead anchors, filler copy, repeated card grids, purple wash or emoji.
- Keep what already works. Never remove required sections, real details or working scripts. Do not reduce content or shorten the page to hide problems.
- Return ONLY the complete corrected HTML document, under 60,000 characters, starting with <!DOCTYPE html> and ending with </html>. No markdown fences and no notes.
"""
)
