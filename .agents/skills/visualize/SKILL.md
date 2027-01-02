---
name: visualize
description: >-
  Use Visualize when someone wants to see how something works, explore a what-if, compare
  changing inputs, or follow a process visually. Creates an interactive 3D model or a
  guided visual lesson for mechanisms, spatial relationships, algorithms, data flow and
  math. This is an on-demand wrapper for Aaryan1524/Visualize (MIT); the upstream repo is
  about 193 MB, so it is fetched into the cache instead of vendored in NexusCore.
license: MIT
metadata:
  source: Aaryan1524/Visualize
  upstream_skill: SKILL.md
---

# Visualize (interactive 3D explainers) — on-demand wrapper

Upstream: https://github.com/Aaryan1524/Visualize (MIT, Aaryan). Version 5.0.
The upstream skill needs `scripts/`, `src/`, `references/`, `domains/` and `docs/`.
Its repo is too large to vendor here (about 193 MB, mostly examples and gallery images).

## Step 1 — fetch the skill once (about 1 minute)

Run `bash .agents/skills/visualize/fetch.sh`. It clones the repo with depth 1 into
`~/.cache/nexuscore/visualize`. Reuse the cache when it already exists.

## Step 2 — read the real skill

Read `~/.cache/nexuscore/visualize/SKILL.md` and follow it. That file is the full
instruction set for topic routing, specs, evidence checks, Studio vs Interactive mode,
live follow-ups and review.

## Step 3 — set up and build

From the cache directory:

```bash
node ~/.cache/nexuscore/visualize/scripts/setup.mjs
node ~/.cache/nexuscore/visualize/scripts/inspect-lesson.mjs --topic "<question>"
```

Requirements: Node.js 24+ and Chrome or Chromium. Without Chrome the skill cannot
render or review lessons. Say so plainly instead of claiming a lesson was verified.

## Notes
- For a short interactive 3D explainer on a web page, Three.js code also works in the
  cloud without this wrapper; load `fuji-drift` and the taste skills too.
- Keep Hilal's design rules: teal main colour, small violet accents, soft glow.
