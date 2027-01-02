---
name: sellbird-outreach
description: Reference for Sellbird (formerly Harvey), an open-source cold email and outreach agent by ethanplusai. Use when planning an outreach engine, cold email sequences or an AI SDR agent.
license: AGPL-3.0
---
# Sellbird (outreach agent)

- Repo: https://github.com/ethanplusai/sellbird
- License: AGPL-3.0 (network copyleft; keep it as a separate service, do not copy its code into NexusCore).
- What it is: an open-source outreach platform that runs on Claude or another model. It finds businesses, finds contacts and writes cold emails. Featured in Hilal's reels "Sellbird cold email agents repo" and "Sales repo".
- Size: about 26 MB. It is a full app, so it is **not** vendored here.
- When to use: when building or describing NexusCore's outreach / lead engine, or when a user asks how to run an AI cold email agent. Read the repo README and its setup guide before running it. It needs model API keys and sending infrastructure (SMTP or mailbox).
- Do not run it against real addresses without the user's explicit approval and a warm-up plan.
