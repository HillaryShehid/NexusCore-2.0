# Nexus Design Taste

The rules Nexus Builder and Nexus's own UI follow. Sourced from the reels Hilal sent and the profiles we went through (charles.unemployed, arshan.adili, nuhushaik, ofuqlabs, miftahul_islam_efaz, griffinwooldridge1, holyscroll.site). Last updated 2026-12-29.

Read this before building or restyling any page. When two rules fight, the brand rules below win.

---

## 0. Nexus brand rules (always win)

- Clean but not minimal. Soft, restrained glow. No loud sci-fi effects.
- Liquid glass, Haven palette only: base #1b1a14 / #1b1d19, panel #1d3a35, teal #2aa797, glass #3cc4b4, mint #7ee8d0, text #d8d2c6, lime #d9f99d, orange #ffb27a. Font: Manrope.
- No purple wash. No Nexus teal #5ff0d3, no violet, no old #04080a base.
- Keep the layout. Change structure and feel, not the skeleton.
- Rounded shapes, playful touch, no sharp corners.

---
## 1. The 8-step premium website pass (miftahul_islam_efaz)

Order matters. Each step is a fix for one slop symptom.

1. **Visual hierarchy:** one big headline, one main button. If everything shouts, nothing does.
2. **12-column grid:** every section lines up to the same columns and gutters.
3. **Type scale:** three sizes only (display, heading, body). Cut the extra ones.
4. **One accent colour:** the accent goes on the one thing you want clicked or bought. Warm page = cool accent, cool page = warm accent. 60/30/10.
5. **WebGL hero:** one 3D object or scene that reacts to scroll is enough to feel premium. Real product render over stock art.
6. **Staggered reveal:** items enter one after another, from scale 0.97 + opacity 0. Never scale 0.
7. **Scroll-linked motion:** elements move with the scroll, not on a loop.
8. **Micro-interactions:** every click gives feedback before the user clicks again.

## 2. AI slop vs senior designer (griffinwooldridge1 teardown)

Slop tells in the "before" dashboard: purple background wash, gradient panels, coloured icon chips everywhere, emoji as icons, badges on everything, cards inside cards, cramped padding, no focal point.

The senior version: plain dark navy, one orange accent, the number is the hero (huge, tabular figures), tiny single-colour icons, consistent spacing scale (12 / 16 / 24 / 40), one typeface, quiet labels. Nothing competes.

Rule: before adding anything, remove one highlight. Let the data be the hero.

## 3. Removing AI Slop method (charles.unemployed)

1. Show the AI a reference: screenshot a site or two you like, ask to match or combine the styling.
2. Feed the teardown video to the AI and ask it to turn it into a rule.
3. Choose fonts and colours yourself: have the AI make 2-3 variants, then mix into a design system.

Slop tell list (one alone is fine, stacked together = slop): glow, gradient text, sparkle pill, emoji icons, slogan headline, purple wash, default template chrome, meaningless badges (NEW, HOT, LIVE), "No data found" empty states, spinner on a blank screen, fake timers.

Screens that must stay plain and one-job: sign-in (one screen, no tabs, no "Welcome back! 👋"), code verify (six digit boxes, clear "Wrong code", clear resend, calm success), pricing (price is biggest, highlight one plan, only what differs per card), paywall (no crown/sparkles, three features not twelve), landing (real device screens, headline says what it does, one main button + one quiet link).

## 4. Layout and CSS rules (charles)

- Nested rounded corners: inner radius = outer radius minus padding.
- Borders: alpha colour like rgb(0 0 0 / 0.12), so they blend on any background.
- Palettes in OKLCH so equal lightness looks equal; gradients with `in oklch` so they don't go grey in the middle.
- Icon stroke weight matches the weight of the text next to it.
- Carousel edges: mask linear-gradient(90deg, transparent, black 15% 85%, transparent).
- Icon swaps: blur the outgoing icon while it fades (filter: blur(4px)).
- Dark mode: show depth with lighter surfaces. Shadows barely show.
- Full-height sections: 100dvh, not 100vh (Safari).
- Product shots on white: mix-blend-mode: multiply.
- One icon family everywhere. No emoji as icons.
- No cards inside cards. No looping animations.
- Every image gets aspect-ratio so the page does not jump.

## 5. Typography

- Tab labels: reserve the bold width so selecting does not shift the layout.
- Labels and buttons: text-box-trim: trim-both; text-box-edge: cap alphabetic.
- Links: text-underline-offset: 0.2em.
- Headlines: clamp(2rem, 1rem + 5vw, 4rem) instead of jumping sizes at breakpoints.
- Acronyms in all-small-caps. Curly quotes always.
- File names truncate in the middle. Card titles clamp to two lines.
- Orphan words: text-wrap: balance.
- Fonts that look AI-made (skip): Inter, Roboto, Arial, Instrument Serif, Fraunces, Playfair Display, Geist, Space Grotesk, Bricolage Grotesque, Instrument Sans, JetBrains Mono, Space Mono.
- Fonts that don't: Swiss = ABC Diatype, TWK Lausanne, Switzer, Saans, Areal. Vintage = Editorial New, ABC Arizona, GT Super. Modern serif = Tiempos Fine, Reckless, Signifier, Canela. Friendly = Studio Feixen Sans, PP Mori, Aeonik, Degular. Techy = Söhne Mono, GT America Mono, IBM Plex Mono, Commit Mono. Most are paid; find free looks-alikes.
- Rolling numbers <= 0.5s, tabular figures, animate only the delta.

## 6. Motion

- Buttons: scale to 0.97 on :active, 150ms ease-out.
- Entrances: from scale 0.97 + opacity 0, never scale 0.
- Errors: shake the field (0, -10, 10, -6, 6, -3, 0px over 360ms) and turn it red.
- Steppers: slide the next step in from the direction you are going.
- Accordions: `:root { interpolate-size: allow-keywords }` so height: auto animates.
- Animate transform, never top or left. Turn off transitions while the theme swaps.
- Tooltips: delay only the first one. Draggable things hand off to a spring with the release velocity; carousels add resistance past either end.
- UI animations under 300ms. ease-out for entering, ease-in-out for moving. Stagger groups. Skip hover animation on things used all day. Hover styles inside @media (hover: hover).
- Respect prefers-reduced-motion.

### Micro-interaction checklist (ask for these by name)
3D tilt, number pop-in, text state swap, confetti burst, gooey pill reveal, icon swap, success check, avatar group hover, card stack hover, error shake, input clean dissolve, skeleton loader and reveal, text reveal, shimmer text, image shimmer, button pulse, progress shimmer, input clear glow, dropdown morph, learn more hover.

### Five website micro-interactions (ofuqlabs)
Theme switch with thumb toggle, skeleton loading, live form feedback (button disabled then enabled), selection stacking with counter, hold-to-confirm with fill progress for destructive or pricey actions.

### Glass menus (arshan.adili)
Frosted floating menu over blurred content, tab bar that bends where the thumb taps, stretchy highlight that stretches to the next tab.

## 7. Every-UI rules (arshan + nuhushaik)

- Disable submit while the request runs and change its label so a double click cannot send twice.
- Small icon buttons get a 44px hit area with a pseudo-element (44pt on touch).
- Set the theme in a blocking script in the head so the page never flashes wrong.
- Wrap inputs in a form with onSubmit so Enter submits.
- Anchor links: scroll-margin-top = header height.
- Validate on blur or submit, not every keystroke.
- Errors show what happened plus a retry button, never an endless spinner.
- Toasts pause their timer on hover and while the tab is hidden.
- Open Graph image 1200x630 on every shareable page.
- Form inputs 16px minimum so iOS does not zoom.
- Continue buttons stick to the keyboard. Side panels become full screens on mobile. Pickers are bottom sheets.
- Hover does not exist on mobile: use press-and-hold, swipe rows, peeking cards. Never break swipe back.
- Empty states say what to do first.
- One main button everywhere. Destructive actions use hold-to-confirm.
- Ask 1-2 clarifying questions before building when the request is unclear. Any autonomous loop asks for approval before it acts.

### UX laws to check against
Fitts (44pt targets), Hick (fewer choices), 60-30-10, Von Restorff (only the main button in the accent colour), Jakob, Doherty (400ms), Miller (7 items), 4.5:1 contrast, proximity, common region, peak-end.

## 8. Interruptions and edge cases (arshan.adili + 27 Dec list)

An app has to survive real use, not just the happy path. Here is the checklist:

**Interruptions (13):** call mid-checkout, battery dies mid-save, switch apps mid-upload, copying a 2FA code, screen locks mid-video, Face ID fails, low power mode, alarm while recording, control centre pulled down, banner over a button, headphones plugged in mid-video, iOS kills the app, coming back 3 days later.

**iOS updates that break vibe-coded apps (10):** permissions re-asked, buttons in corners (safe areas), font size changes (dynamic type), notifications bundled, old app blank screen, a setting moves, new privacy popup, old login breaks, layout stretches, animations stutter.

Rules: save draft state on every change so a kill or a lock does not lose work. Keep safe-area insets. Never hardcode font sizes or pixel layouts. Restore the exact screen the user was on when they come back. In-progress work (uploads, checkouts, recordings) resumes or clearly restarts.

## 9. Guided pickers instead of tables (wennyvisual size finder)

Static reference tables get ignored. Replace them with a guided picker (sliders, live preview, one click to pick), then remember the pick and show only what fits.

## 10. Before you ship a screen

- [ ] One headline, one main button, one accent colour.
- [ ] Everything lines up to one grid and one spacing scale.
- [ ] Three text sizes, tabular numbers, curly quotes.
- [ ] One icon family, no emoji icons, no cards in cards, no purple wash.
- [ ] Every click gives feedback in under 300ms; entrances from 0.97; reduced motion respected.
- [ ] Loading is a skeleton, errors say what happened and offer retry, empty states say what to do.
- [ ] Survives the 13 interruptions and the 10 update breaks.
- [ ] Haven palette, glass, Manrope. No loud sci-fi.
