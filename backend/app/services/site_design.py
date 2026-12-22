"""Design system, vibe presets and quality rules for generated websites.

The builder returns one self-contained HTML document. These rules are the
system context every generation and revision sees, so a calm, photo-led site is
the default instead of a template with glowing teal motion.
"""

from __future__ import annotations

from typing import Any, Final

from app.services.launch_checklist import BUILDER_LEGAL_RULES
from app.services.site_guide import LIVE_3D_GUIDE_PROMPT, LIVE_3D_GUIDE_REVIEW_PROMPT

DEFAULT_VIBE: Final = "editorial"
VIBE_LIMIT: Final = 40

VIBES: dict[str, dict[str, str]] = {
    "editorial": {
        "label": "Editorial",
        "summary": "Warm art-directed magazine energy: serif display, business accent, rounded shapes, real photos and calm pages.",
        "directive": (
            "Editorial, reimagined: warm, art-directed magazine energy, never plain "
            "squares or stacked text on a flat background. Use a characterful display "
            "serif with a clean grotesk body, warm paper/bone or rich ink neutrals, two "
            "deep supporting tones and one confident saturated accent pulled from the "
            "business world (rust, cobalt, olive, oxblood, clay, mustard). Build rounded "
            "editorial cards (22-32px), organic arched or pill photo frames, pill labels "
            "and buttons, asymmetric 12-column grids and oversized pull quotes. Use real "
            "generated photos in image slots and quiet typographic composition; never "
            "hand-drawn decorative SVG scenes. Motion stays calm: only gentle hover and "
            "focus transitions; no scroll reveals, count-ups or parallax. Every section "
            "gets its own composition; never a run of identical text blocks."
        ),
    },
    "award": {
        "label": "3D / award",
        "summary": "Showcase-level photo-led site with bold composition, rounded panels and calm motion.",
        "directive": (
            "Showcase: an art-directed, photo-led site built around strong composition "
            "and one clear visual idea. Rich off-black or deep warm canvas with one "
            "confident accent from the business, rounded glass/porcelain-style panels "
            "(24-36px), pill controls, oversized section numerals and large editorial "
            "photography in rounded frames. Use real generated photos in image slots; "
            "never hand-draw decorative SVG scenes of products, food, rooms or maps. "
            "Keep motion calm and useful: gentle hover and focus transitions only. No "
            "scroll reveals, count-ups, parallax, marquees or kinetic text. Provide a "
            "complete static fallback with no WebGL required. Never a default neon torus "
            "or planet floating in a purple void."
        ),
    },
    "bold": {
        "label": "Bold",
        "summary": "Poster-scale type, saturated colour blocks, rounded stickers and real photo moments.",
        "directive": (
            "Bold: type-led and loud, with rounded swagger. Use a heavy display sans "
            "or condensed face at huge sizes, high-contrast colour blocks (one "
            "saturated accent from the business plus a supporting pop against cream or "
            "near-black), oversized rounded cards and sticker-like pills, thick rules, "
            "big outlined numerals, soft rounded shapes and playful overlaps. Layouts are "
            "poster-like and full-bleed with abrupt scale shifts and stacked sections "
            "that change shape each time. Use real generated photos in image slots "
            "instead of cartoonish hand-drawn scenes. Motion stays calm: only gentle "
            "hover and focus transitions; no scroll reveals, count-ups, parallax or "
            "marquees. Keep body copy readable with strong contrast."
        ),
    },
    "clean": {
        "label": "Clean",
        "summary": "Soft Swiss modern: calm grid, rounded geometry, real photos and quiet hover states.",
        "directive": (
            "Clean: precise soft-Swiss modernism, not a sterile wireframe. Warm off-"
            "white, bone or soft grey canvas with deep charcoal text, generous "
            "whitespace, rounded cards and soft pills (never sharp 2px boxes), and "
            "one vivid accent used with discipline (for example cobalt, coral, leaf "
            "orange or olive). A refined sans display face with over-sized headings "
            "and quiet small-caps labels. Use real generated photos in rounded frames "
            "and clean geometric panels; skip hand-drawn decorative SVG scenes. Motion "
            "is quiet: only gentle hover and focus transitions, with no reveals, "
            "count-ups or parallax. Vary section layouts (split hero, offset grid, "
            "overlapping feature card, stat band) and keep the copy specific."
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
    "Hero: one bold, calm, art-directed composition with a large display headline, a clear "
    "promise, who/where it serves, one primary action and a real photo slot (generated "
    "photo) or a confident typographic and colour-block composition. Never plain text on "
    "white and never a crude hand-drawn SVG scene. Use an asymmetric split with a rounded "
    "photo frame, an editorial masthead with overlapping cards, or a poster collage.",
    "Story / About: a 5/7 or 7/5 split with a rounded feature photo or card, pull quote, drop cap, "
    "margin facts or numbered beliefs. Concrete history and point of view, no 'we are passionate'.",
    "Services / Menu / Pricing: real rows/table with prices and details plus one featured "
    "breakout card with a photo and a highlighted pill; or rounded bento cards of different sizes. "
    "Alternate with an offset two-up layout. Never a row of three identical icon cards and never a flat wall of rows.",
    "Work / Products / Gallery: asymmetric rounded mosaic with uneven spans, arched or "
    "pill-topped photo frames, captions with real names/outcomes and real generated photos; "
    "add gentle hover lift/zoom and an optional tag strip.",
    "Proof / Testimonials / Stats: a large pull quote in a rounded tinted card with a real "
    "name and role, a rounded label pill strip, or a full-bleed stat band with final numbers "
    "shown plainly (no count-up) and one sentence each.",
    "Process / How it works: 3-4 numbered steps on a clean connected rule with rounded "
    "node markers, alternating offsets, concrete timing or price notes and a simple icon or "
    "photo panel. No complicated decorative SVG diagrams.",
    "Visit / Contact / Booking: rounded contact card with the business's real phone, address, "
    "hours and email when a real non-test email exists. Use tel: and mailto: links. Do not add "
    "a form that sends nothing. No crude SVG map; use a clean directions/hours card or a real photo.",
    "FAQ / Good to know: rounded pill accordion or two-column Q&A with <details> or "
    "accessible buttons using aria-expanded, real answers and a small supporting visual.",
    "Footer: a strong closing line inside a rounded CTA card or dark band with a pill "
    "button, compact navigation, address/phone and small print. No generator credit and "
    "no Nexus or AI mention.",
)

SECTION_LIBRARY_TEXT: Final = "\n".join(f"- {line}" for line in SECTION_LIBRARY)

WEBSITE_BUILDING_RULES: Final = f"""You build one complete, hand-crafted static website for the owner. Return ONLY one complete self-contained HTML document. Start with <!DOCTYPE html>, end with </html>, no markdown fences, no commentary before or after.

THE QUALITY BAR (READ FIRST)
- Treat the brief as a paid local-business website, not a template request. It must feel art-directed, calm, trustworthy and photo-led on the first screen.
- Pick a brand name, audience, one clear promise and one strong visual concept. Never write "Your Company", "Brand", lorem ipsum, "Insert ...", "Art panel: ...", placeholder text or generic agency filler.
- Bland starter sites FAIL. No flat wall of text on white, no plain stacked sections, no all-sharp-corner boxes, no repeating plain h2 + paragraph blocks, no stock template look.
- Commit to the named vibe across type, colour, shape, photos and layout.
- The page must look designed at 1440px and 390px, not merely shrunk. Keep one full HTML document under 60,000 characters.

SCOPE AND MINIMUMS (FAIL IF MISSED)
- Deliver a full-length page, not a thin sketch: aim for 14,000-30,000 characters of real HTML, CSS and JS, at least 5 sections (5-8), and at least 4 different layout families. A 6,000-9,000 character page is a failed draft.
- VISUAL: use real generated photos through the image slots described below. Do not hand-code decorative SVG scenes of food, products, rooms, people, landscapes or maps. Simple inline SVG icons (arrows, phone, check, clock, social) are fine.
- Use at least 3 CSS gradient declarations across the page and at least 2 confident accent/supporting colours in addition to your neutrals. Give the hero a tinted/gradient or layered backdrop, not flat white.
- Always include a visible keyboard focus rule, for example `:focus-visible {{ outline: 3px solid var(--color-accent); outline-offset: 3px; border-radius: 8px; }}`.
- Write clear, complete CSS rules (not one-line minified soup) so the design reads rich and intentional.

COLOUR (CLIENT PALETTE ONLY)
- Build the palette from :root custom properties. Choose 2-3 neutrals (warm paper, bone, cream, clay, deep ink, charcoal, tinted off-white) plus ONE confident accent from this business's own world and one optional supporting tone. Match the business: a bakery can use warm rust #b5653d on cream and bone; a garden centre olive and cream; a law office navy and ivory; a coffee roaster brown and cream.
- NEVER use Nexus brand teal or its variants in a client site: BANNED #5ff0d3, #77f7dd, #3ec8a5, rgb(95, 240, 211), rgba(95, 240, 211, ...). Never default to teal, neon cyan, or a teal glow. Never use purple, violet or indigo washes; no blue-purple gradient orbs; no gradient text on every heading; no emoji.
- Body text contrast at least 4.5:1, large display text at least 3:1. Dark sections must set explicit warm light text colours (for example #f7f4ee), never let dark ink inherit onto a dark background. No neon glow shadows on buttons or cards.

ROUNDED SHAPE SYSTEM (MANDATORY)
- Build a real radius scale in :root and use it everywhere: --radius-sm: 14px; --radius-md: 20px; --radius-lg: 28px; --radius-xl: 36px; --radius-pill: 999px.
- Cards and panels: 20-32px radius. Photo frames: 24-36px (arched, pill or asymmetric corners like 32px 32px 32px 10px are welcome). Buttons: pill (999px) or 14-16px. Inputs: 12-16px. Badges, chips, labels and tags: pill (999px). Icon chips and avatars: 12-18px or 50%.
- Never use 0-4px radii on main cards, photo frames, buttons or panels. Sharp 90-degree boxes are banned.

TYPE
- Load at most two Google Fonts families with preconnect and display=swap: one distinctive display face and one clean body face. Never leave the page on system fonts alone; always give real fallbacks.
- Use a fluid scale with clamp(): display h1 around clamp(3rem, 8vw, 7rem), h2 clamp(2.2rem, 5vw, 4.2rem), body 1rem to 1.15rem with line-height 1.55-1.7. Tight display leading (0.95-1.08). Eyebrow labels uppercase with letter-spacing. Do not bold everything.

PHOTOS AND IMAGE SLOTS (MANDATORY FOR VISUAL SUBJECTS)
- The Builder generates real photos separately and fills empty image slots in the HTML. For sections that benefit from a photo (hero, story/about, menu/dishes or products, catering or gallery), include up to 4 slots exactly like this:
  `<figure class="site-photo" data-site-image data-image-section="hero" data-image-prompt="Rustic sourdough loaf on a floured wooden board in a warm bakery, natural window light" data-image-alt="Sourdough loaf on a floured wooden board"></figure>`
- Use these section names where they fit: hero, story, about, menu, dishes, catering, gallery. Prompts must be specific to this business, its products, setting and mood; include "no text, no watermark" in the prompt. Alt text must describe the real image. Start with 3-4 slots on a typical site (hero, menu or dishes, story or about, catering or gallery), never more than 4.
- Include this CSS so both filled and failed slots look finished:
  `.site-photo{{margin:0;border-radius:28px;overflow:hidden;background:#e9dfd2;min-height:220px;}} .site-photo img{{display:block;width:100%;height:100%;object-fit:cover;}} .site-photo.is-empty{{background:linear-gradient(135deg,#e9dfd2,#d8c7b3);min-height:220px;}}`
- The Builder replaces empty slots with real `<img>` tags using a stable stored asset URL. If generation fails, the slot becomes a clean plain colour shape or is removed; never show a text label like "Art panel: ...", "Image placeholder", a grey box caption or any unfinished placeholder label. Never hotlink external image sites or inline giant base64 images.
- If a section truly needs no photo, use typography, colour blocks, rules and simple icons. Do not draw crude decorative SVG scenes of food, loaves, rooms, people, objects or neighbourhood maps. Decorative SVG gets aria-hidden="true"; simple icons only.

HERO
- The hero is the showpiece and must fill a strong first viewport with a calm composed layout: oversized display type (2-4 lines), a short promise, location/audience detail, one primary rounded CTA (plus optional secondary text link) and a real visual (photo slot or confident typographic/colour composition). No text-only flat white hero.
- Add rounded chip/pill badges, overlapping cards or floating labels for depth. Never a neon blob, teal glow or hand-drawn still-life scene.

LAYOUT AND SECTION VARIETY
- Plan 5-8 sections and give every section its own layout family. Use at least 4 different arrangements across the page: asymmetric split hero, offset 5/7 or 7/5 grids, rounded bento tiles with uneven spans, overlapping card collage, full-bleed dark/tinted band, stat band, photo-led editorial spread, alternating reversed rows, rounded process path, pill accordion.
- No two adjacent sections may use the same arrangement. No repeating identical section skeleton. Every section must include at least one visual or designed element: photo, rounded media frame, layered colour panel, oversized numerals or overlapping cards.
- BANNED: a row of three identical icon + heading + paragraph cards; the same rounded-card template repeated through the page; huge blank gaps.
- Use overflow-x: clip (not hidden) on the page wrapper so sticky sections still work. Nothing may cause sideways scrolling at 390px or 1440px.

CALM MOTION (NO GLITCHES)
- The page must feel calm and stable while scrolling. Show all content and final numbers immediately in the HTML. NO [data-reveal] attributes, NO IntersectionObserver opacity/translate fades, NO staggered entrance animations, NO count-up numbers or requestAnimationFrame number animations, NO scroll parallax or scroll-linked transforms, NO marquees or ticker movement, NO pulsing/glowing blobs.
- Keep only gentle CSS hover and focus transitions on links, buttons, cards and photos: 150-220ms ease, small lift or colour change. No animation loops that draw attention.
- Include `@media (prefers-reduced-motion: reduce) {{ *, *::before, *::after {{ transition: none !important; animation: none !important; scroll-behavior: auto !important; }} }}`.
- Content must stay readable with JavaScript disabled. Keep JS minimal and used only for real controls (for example an accessible FAQ toggle); avoid scroll listeners.

CONTACT DETAILS AND FORMS (STRICT)
- Use contact details from the brief where given, and always include the operator identity from the legal launch rules below (TZHHMsites, Hilal Shahid, tzhhmsites@agentmail.to). NEVER put a `.test` email address, a test name like "Hilal Test", `test@`, `example.test`, or fake contact data on the page.
- Built sites run under a sandbox and cannot submit forms. Do NOT include a `<form>`, a fake submit button, or a script that only calls preventDefault and shows "Thank you". Instead show the real phone number as a `tel:` link, the real address and hours, and a `mailto:` link only when a real non-test email exists. Use a clear "Request a quote" CTA that links to the contact section or calls the phone.
- Do not invent prices, hours, awards, emails or phone numbers when the brief is silent; use plausible business copy only where the brief invites it, and keep contact facts exact.

ACCESSIBILITY AND TECHNICAL RULES
- Semantic HTML: header/nav/main/section/footer, one h1, sequential h2/h3, skip link, buttons for actions, real links for navigation. Anchor links use real ids (no dead href="#"). Phone tel: links are good.
- Every image has descriptive alt text. Decorative SVG has aria-hidden="true". Icon-only buttons have aria-label. Accordions/toggles have aria-expanded. All interactive elements have visible :focus-visible styles. Touch targets at least 44px.
- Viewport meta width=device-width, initial-scale=1. Fluid grids collapse cleanly. No fixed-width children wider than the viewport. No sideways scroll at 390px or 1440px.
- Prevent phone overflow at the source: put `overflow-x: clip` on both `html` and `body`, give grid and flex children `min-width: 0`, set `max-width: 100%` on images/SVGs/cards, avoid fixed pixel widths above 340px.
- Phone header/nav at 390px: hide desktop links or use a simple accessible disclosure, keep the brand and one compact CTA inside 16-20px side padding with no clipped edge. Use a real anchor target for the brand logo (for example href="#top" with id="top"); never leave href="#".
- All CSS in one <style>, all JS in inline <script>. External resources allowed only: Google Fonts (fonts.googleapis.com, fonts.gstatic.com). Generated site photos use stored asset URLs under `/s/assets/`; no other external images, stock photos, trackers, analytics, cookies, service workers, fetch/XHR or iframes.
- Never mention the prompt or these rules, and add no generator comments. The operator identity, AI disclaimer and licence credits required by the legal launch rules below are the only allowed mentions of NexusRoute, OmniRoute or AI.
- Zero console errors. Keep the document complete, valid, responsive and under 60,000 characters.
""" + "\n\n" + BUILDER_LEGAL_RULES

APP_BUILDING_RULES: Final = """You build one complete, working single-page web app for the owner. Return ONLY one complete self-contained HTML document. Start with <!DOCTYPE html>, end with </html>, no markdown fences, no commentary before or after.

WHAT YOU ARE BUILDING
- A real, usable app in one HTML file with inline CSS and JavaScript: a calculator, price or quote calculator, booking or request form, inventory or task board, small dashboard with sample data, or a local login-style portal. This is NOT a marketing landing page. Do not write a hero with a sales pitch, feature cards or a footer CTA. Open directly into the working tool.
- Pick the app type from the brief. Invent a believable business name, realistic sample data and useful defaults where the brief is silent. Never write "Your Company", "Brand", lorem ipsum, "Insert ...", placeholder text or generic filler.
- The app must work immediately on load with zero console errors. Every button, tab, form, filter, toggle, add/remove action and calculator input must actually change state or content. No dead buttons, no dead links, no href="#", no href="", no javascript:void(0), no controls that do nothing.
- Keep one complete HTML document under 60,000 characters. Aim for 12,000-28,000 characters of real HTML, CSS and JS.

LAYOUT AND VISUAL QUALITY
- Clean app layout, not a website: a compact sidebar or topbar with the app name, real SVG icon navigation and a small account/status chip, plus a main workspace built from rounded cards, panels, tables, lists, stat tiles or a board. Use a responsive grid. On phones (390px), hide the sidebar by default and show a sticky top bar with an icon-only menu button that has aria-label and aria-expanded. Put the phone media query after the base sidebar rule so it actually wins. Open the sidebar as a compact off-canvas overlay with a visible Close button and backdrop, and close it after any nav click. Never stack a full-height sidebar above the main content on a phone. Stack panels in one column.
- Quality bar (the same award bar as our sites): rounded shapes everywhere (cards 20-28px, controls 12-16px, pills 999px, icon chips 12-16px or circles), soft layered surfaces, subtle borders and shadows, generous spacing, clear type hierarchy. Never use sharp 0-4px main surfaces or a plain wireframe look.
- Colour: teal primary #5ff0d3 as the main accent (primary buttons, active nav, focus rings, key highlights, chart accents) with small violet accents (#a78bfa or #8b5cf6) used sparingly for secondary badges, chart series or a small gradient detail. Use a deep ink/charcoal or warm off-white neutral canvas with tinted panels. Do not flood the page with purple or violet. Body text contrast at least 4.5:1, large text at least 3:1.
- Load at most two Google Fonts families with preconnect and display=swap: one distinctive display face for headings/numbers and one clean body face. Never leave the app on system fonts alone.
- Use real inline SVG icons (stroke or filled paths, 20-24px, aria-hidden="true" for decorative icons, role="img" + aria-label for meaningful ones). No emoji anywhere in the UI. No icon fonts, no external images or stock photos. Build any illustration, chart or logo from inline SVG/CSS.
- Motion where it helps: short panel/row entrance fades, hover lifts, active tab indicator, animated number count-ups, toast slide-in, progress bar transitions. Include @media (prefers-reduced-motion: reduce) that disables animations and transitions. Never hide content at opacity 0.

WORKING APP BEHAVIOUR (MANDATORY)
- Use real state in JavaScript. Keep one state object or clear per-view state, render or update the DOM from it, and attach event listeners with addEventListener (or inline handlers) so every control works. Use event delegation where useful.
- Calculators: live recalculation on input/change and a working Calculate/Reset button, formatted currency or units, clear breakdown of the result, validation for empty or invalid values.
- Quote/price/booking/request forms: labelled fields, validation with inline error messages, a working submit button that shows a clear confirmation panel or summary with the entered details, and a reset or new-request action. Call event.preventDefault() on every form submit; never navigate or send data anywhere.
- Inventory/task boards: add, edit, complete/toggle, filter/search, move or delete items, with counts updating. Use realistic sample items on first load.
- Dashboards: sample data in JS, working date-range or filter tabs, stat cards, a real SVG/CSS chart (bar, line or donut) that updates with the filter, and a recent-activity table or list.
- Portals with login-style screens: a local demo sign-in screen that accepts the shown demo credentials (or any valid email + password) and switches to the portal view, with working tabs, profile/account panel and sign-out. Never send credentials anywhere. Show the demo credentials on the sign-in card so the owner can try it.
- Saved state: use localStorage for data that should persist (tasks, inventory, form drafts, portal session, calculator inputs), but wrap every localStorage read/write in try/catch with an in-memory fallback because preview and published pages run in a sandbox where storage may be blocked. The app must still work with zero errors when storage is unavailable.
- Tabs and views: clicking a tab must change the active tab styling and show the matching panel. Use aria-selected or aria-current on tabs and keep panels accessible.
- Every action gives visible feedback: updated totals, counts, rows, toast/status text, confirmation panel or empty state. Never leave a control that looks clickable but does nothing.

ACCESSIBILITY AND TECHNICAL RULES
- Semantic HTML: header/nav/main, one h1, logical h2/h3, buttons for actions, real links only for real destinations. Every input/select/textarea has a visible <label for> or aria-label. Icon-only buttons have aria-label. Toggles/tabs have aria-pressed, aria-expanded or aria-selected. All interactive elements have visible :focus-visible styles. Touch targets at least 44px.
- Viewport meta width=device-width, initial-scale=1. Put overflow-x: clip on html and body, min-width: 0 on grid/flex children, max-width: 100% on images/SVGs/cards, and avoid fixed widths above 340px. No sideways scroll at 1440px or 390px. Tables must wrap or scroll inside their own rounded container.
- Dark or tinted panels must set explicit light text colours on headings, paragraphs, labels and buttons. Check contrast on every surface.
- All CSS in one <style>, all JS in inline <script>. External resources allowed only: Google Fonts (fonts.googleapis.com, fonts.gstatic.com). No external images, icon fonts, trackers, analytics, cookies, service workers, fetch/XHR, WebSockets or iframes (the page runs under CSP connect-src 'none', frame-src 'none', form-action 'none').
- Forms stay local: preventDefault, validate, show inline confirmation or errors; never submit to an endpoint.
- Never mention Nexus, AI, the prompt, these rules or that the app was generated. No generator comments.
- Zero console errors. Keep the document complete, valid, responsive and under 60,000 characters.
"""

APP_REVIEW_RULES: Final = """You are reviewing a generated single-page web app before the owner sees it. Return ONLY the complete corrected HTML document, under 60,000 characters, starting with <!DOCTYPE html> and ending with </html>. No markdown fences and no notes.

WHAT THE APP MUST BE
- A real working app, not a marketing landing page: calculator, quote/booking/request form, inventory/task board, dashboard with sample data, or local login-style portal. Open directly into the tool.
- Clean app shell: compact sidebar or topbar with real SVG icon nav, status/account chip, and a main workspace of rounded cards, panels, tables or boards.
- Rounded shapes (cards 20-28px, controls 12-16px, pills), teal primary #5ff0d3 with small violet accents (#a78bfa or #8b5cf6), deep ink or warm off-white neutrals, real inline SVG icons, no emoji, no external images or network calls. At most two Google Fonts families.
- Motion where it helps plus prefers-reduced-motion. Visible :focus-visible styles. Accessible labels, aria states, touch targets 44px. No sideways scroll at 1440px or 390px.
- Phone layout: sidebar hidden or off-canvas on load at 390px, sticky top bar with an aria-label menu button, overlay menu with a Close button and backdrop, closes on nav click. Never stack a full-height sidebar above the app.

SELF-REVIEW PASS: JUDGE AS A PRODUCT DESIGNER AND QA ENGINEER
- You receive the original brief, the current complete HTML, an automated browser audit at 1440px and 390px (including control tests that clicked buttons, submitted forms and switched tabs), and when available a contact sheet of real screenshots.
- Look at the screenshots first. Judge layout, hierarchy, spacing, rounded shapes, teal/violet balance, contrast, alignment, empty areas, overflow and whether it looks like a polished product or a plain wireframe.
- Fix every real audit issue: dead buttons or dead forms that did not change state, dead links (no href="#", empty href or javascript:void(0)), console errors, sideways scroll, missing labels, low contrast, missing focus styles, missing reduced-motion fallback, emoji, filler copy, missing teal accent or missing SVG icons.
- Verify the app actually works: every button, tab, filter, toggle, calculator input and form submit must change state or content. If a control does nothing, wire it up or remove it. Forms must call preventDefault and show inline confirmation or errors. localStorage access must be wrapped in try/catch with an in-memory fallback.
- Check the phone layout carefully: on load at 390px the sidebar must be hidden or off-canvas, not stacked above the main workspace. The menu button must open and close it, have an aria-label and aria-expanded, and any nav click must close the overlay. Icon-only buttons must all have aria-label.
- Keep what already works. Never remove required features, sample data or working scripts. Do not shorten the app to hide problems.
- Return ONLY the complete corrected HTML document, under 60,000 characters, starting with <!DOCTYPE html> and ending with </html>. No markdown fences and no notes.
""" + "\n\n" + BUILDER_LEGAL_RULES

# The owner's live 3D guide is the active site spec and review spec. The older
# static/photo-led site rules above are kept only for reference and are not
# sent to the model. App rules are unchanged.
WEBSITE_BUILDING_RULES: Final = LIVE_3D_GUIDE_PROMPT + "\n\n" + BUILDER_LEGAL_RULES
SITE_REVIEW_RULES: Final = LIVE_3D_GUIDE_REVIEW_PROMPT + "\n\n" + BUILDER_LEGAL_RULES

_LEGACY_STATIC_SITE_REVIEW_RULES: Final = (
    WEBSITE_BUILDING_RULES
    + """

SELF-REVIEW PASS: JUDGE AS A CALM, PHOTO-LED DESIGN DIRECTOR
You are reviewing a generated local-business site before the owner sees it. You receive the original brief, the current complete HTML, an automated browser audit at 1440px and 390px, and the static checks. Look at the page as a real customer would.
- Check the first screen: is the layout composed, readable and calm? Does the hero have a real photo or a confident typographic/colour composition? Is the palette built from this business's world, with NO Nexus teal (#5ff0d3, #77f7dd, #3ec8a5, rgba(95,240,211,...)) and no neon glow? Are contrast and spacing right at 1440px and 390px? If the page looks bland, template-like or lacks a real photo or confident visual, rework the design substantially before returning it.
- Check for glitches: NO [data-reveal] fades, NO IntersectionObserver reveals, NO count-up numbers, NO scroll parallax, NO scroll listeners moving art, NO marquees. All numbers must be final in the HTML. Only gentle hover/focus transitions are allowed, plus a prefers-reduced-motion rule.
- Check the visuals: real photo slots must be filled with generated photos and descriptive alt text, or cleanly removed. Remove any text like "Art panel: ...", "placeholder", grey unfinished boxes, or crude hand-drawn SVG scenes (loaves, rooms, maps, people). Never replace real photos with cartoonish SVG; use a clean colour panel or simple icons instead. No crude SVG map with dots.
- Check contact and forms: remove any `.test` email, mailto to a test address, test person name, or fake contact data. There must be no `<form>` or fake submit that only shows "Thank you"; use real phone/address/hours with tel: links, and mailto only for a real non-test email.
- Check content: all sections from the brief are present with real specific copy, complete prices/menu/services, clear CTAs and no lorem or placeholder text. No dead anchors. Fix sideways scroll, overflow, clipped controls and low contrast at 390px.
- Keep what already works and preserve all real business facts. Return ONLY the complete corrected HTML document, under 60,000 characters, starting with <!DOCTYPE html> and ending with </html>. No markdown fences and no notes.
"""
)
