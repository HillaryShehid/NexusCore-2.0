---
name: claude-drawing-skill
description: On-demand skill for procedural illustration: Claude draws in code in 83 styles with no image model. Use when a user wants illustrations, posters or art in code.
license: MIT
---
# Claude Drawing (installed on demand)

- Repo: https://github.com/cloveric/claude-drawing-skill
- License: MIT.
- What it is: a Claude Code skill plus a small painting library that draws illustrations procedurally in 83 styles (ink, watercolour, pixel, oil pastel and more). Featured in Hilal's "Motion design repo" reel (Dec 24).
- **Why it is not vendored:** the repo is about 164 MB, mostly example GIFs and assets. Fetch it on demand:

```bash
bash .agents/skills/claude-drawing-skill/fetch.sh
```

The script shallow-clones into ~/.cache/nexus-skills/claude-drawing-skill and prints the path. Then read the fetched SKILL.md.
- When to use: when a design or reel needs generated illustration without an image model. For UI work, load `design-taste-frontend` and `charles-unslop` first.
