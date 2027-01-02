---
name: gstack
description: On-demand router for gstack, Garry Tan's MIT-licensed set of 23+ Claude Code tools that turn an agent into a team (CEO, designer, eng manager, QA, release, security). Use when a user asks for gstack, a full agent team, or a plan/review/QA/ship workflow.
license: MIT
---
# gstack (installed on demand)

- Repo: https://github.com/garrytan/gstack
- License: MIT.
- What it is: slash-command skills for coding agents: /office-hours, /autoplan, /plan-ceo-review, /plan-eng-review, /plan-design-review, /review, /qa, /browse, /cso, /ship, /design-*, /guard and more.
- **Why it is not vendored:** the repo is about 97 MB and its installer also registers shell hooks and browser tools. It is too big for this repo, so it is fetched on demand:

```bash
bash .agents/skills/gstack/fetch.sh
```

The script shallow-clones into ~/.cache/nexus-skills/gstack and prints the path. Read its README `docs/install.md` and register only the skills you need. Never run the installer without checking the hooks it adds.
- When to use: for agent-team work (planning, CEO/design/eng reviews, QA in a real browser, security review, release). Inside NexusCore, pair it with the existing `charles-app-audit` and `design-taste-frontend` skills. Do not copy gstack code into NexusCore.
