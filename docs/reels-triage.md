# Reel tools triage — Hilal's 97 reels

Source: `reels/use-now-and-worth-a-look.csv`. The attached CSV has **95 rows** (28 "Use now", 67 "Worth a look"), not 97 as the brief said. Every row in the CSV is in the table below. All reels are from Instagram account **@laeshaai (ESHA | AI)**. Most repos are comment-gated ("comment X for the repo").

## Method

- Read every reel caption from the public Instagram page (og:description).
- Found the source repos in two places: his public resource index at https://laeshaai.pages.dev/ (a JSON list of keyword, title, video link and repo links) and GitHub search / web search for named tools.
- Verified each repo on GitHub (README, LICENSE, size). Installed skill packs with the `skills` CLI (vercel-labs/skills) into `.agents/skills`, linked them in `.claude/skills`, and recorded them in `skills-lock.json`.
- Repos that are full apps, or too large, are a small reference `SKILL.md` under `.agents/skills/<name>/` with the repo link, license and when to use it. Large ones use a `fetch.sh` script to clone on demand into `~/.cache/nexus-skills/` instead of adding hundreds of MB to the repo.
- Nothing was invented: when no public repo could be verified, the row says "no public repo found".

## Security and license notes

- **Skills CLI audit:** `npx skills add` printed `[SKILLS_AUDIT_SKIPPED] Skipped security assessments ... GitHub did not confirm it is public, often because of a rate limit` for every repo. The GitHub API rate limit was hit on the shared IP and no GITHUB_TOKEN was used. So the skills.sh risk audit did **not** run. Re-run `npx skills update` with a GitHub token to get the audit.
- **Local static scan:** scanned all installed repos for `curl|sh`, `wget|sh`, `eval(`, base64 decode, private keys, `/etc/passwd`, `.ssh/`, and hard-coded API keys. No credential stealer, cracked key or hard-coded secret found. Environment-variable reads in `claude-seo` and `vercel-labs/skills` are normal tooling. No install hooks were executed.
- **gstack:** not vendored. Its repo is 97 MB and its installer registers shell hooks and browser tools. It is fetched on demand; review its install docs before running its installer.
- **supoclip:** SupoClip Noncommercial Source License 1.1 — skipped, blocks commercial use.
- **slavingia/skills:** no LICENSE file — skipped.
- **AGPL-3.0 repos** (Sellbird, MiroFish): kept as reference only, not copied into NexusCore.
- **No trading bots installed:** none of the CSV rows pointed to a trading bot; those in his resource index (Alpaca, TradingAgents, etc.) are not part of this list.

## Triage table

| # | Fit | Reel | What it is | Repo URL found | License | Status |
|---|-----|------|------------|----------------|---------|--------|
| 1 | Use now | [DhWjGvEzfOz](https://www.instagram.com/reel/DhWjGvEzfOz/) | Motion design repo (video editing motion graphics) | github.com/CK42BB/vox-explainer-skill<br>github.com/bangtutorial/bang-motion<br>github.com/cloveric/claude-drawing-skill | MIT (all three) | installed: `vox-explainer`, `bang-motion`; `claude-drawing-skill` installed as on-demand fetch stub (repo is 164 MB) |
| 2 | Use now | [DhWLAkmuCjC](https://www.instagram.com/reel/DhWLAkmuCjC/) | Sellbird cold email agents repo | github.com/ethanplusai/sellbird | AGPL-3.0 | reference: `sellbird-outreach` (full app, not vendored) |
| 3 | Use now | [DhOgK5Kg65z](https://www.instagram.com/reel/DhOgK5Kg65z/) | Sellbird cold email agents repo | github.com/ethanplusai/sellbird | AGPL-3.0 | reference: `sellbird-outreach` |
| 4 | Use now | [DhGfUHENDVs](https://www.instagram.com/reel/DhGfUHENDVs/) | Claude + CapCut full edit system: LUT animated captions Remotion motion graphics | none | n/a | no public repo found: DM prompt guide only |
| 5 | Use now | [Dg06dbxuJ4x](https://www.instagram.com/reel/Dg06dbxuJ4x/) | Instagram growth repo | none | n/a | no public repo found: DM-gated; not in his public resource index |
| 6 | Use now | [DgyFVDkM-sG](https://www.instagram.com/reel/DgyFVDkM-sG/) | Design unslop repo (fixes the AI slop look) | github.com/heydamir/unslop | CC-BY-4.0 | already installed: `unslop` (from main commit 885a33f4) |
| 7 | Use now | [DgoXCE8hsCN](https://www.instagram.com/reel/DgoXCE8hsCN/) | Clips repo (credit Luke Garvai) | github.com/FujiwaraChoki/supoclip | SupoClip Noncommercial Source License 1.1 | skipped: license forbids commercial use |
| 8 | Use now | [DggQtHRpFx1](https://www.instagram.com/reel/DggQtHRpFx1/) | Score a video before posting it | none | n/a | no public repo found: DM-gated; not in his public resource index |
| 9 | Use now | [Dgf0QbfJ_hI](https://www.instagram.com/reel/Dgf0QbfJ_hI/) | Fully automate video editing with Claude Code | none | n/a | no public repo found: DM tutorial only |
| 10 | Use now | [DgLcwr0hzJO](https://www.instagram.com/reel/DgLcwr0hzJO/) | Leads repo (credit Build With AI) | none verified | n/a | no public repo found: DM-gated leads repo; public index only lists other lead repos |
| 11 | Use now | [DgG1SAWkRH7](https://www.instagram.com/reel/DgG1SAWkRH7/) | Sales repo (credit Jack Roberts) | github.com/ethanplusai/sellbird | AGPL-3.0 | reference: `sellbird-outreach` |
| 12 | Use now | [Df3Roq1DPwh](https://www.instagram.com/reel/Df3Roq1DPwh/) | One Claude agent to get a startup real customers | none | n/a | no public repo found: demo video, no keyword or link |
| 13 | Use now | [Df27hF9CLVx](https://www.instagram.com/reel/Df27hF9CLVx/) | 11 Claude skills that judge a business idea before you build | github.com/Jakeschincariol/founder-skill | MIT | installed: 11 `founder-*` skills (matched by title, not exact shortcode) |
| 14 | Use now | [Dffue0zHAcE](https://www.instagram.com/reel/Dffue0zHAcE/) | Video editing with Claude tutorial | none | n/a | no public repo found: DM tutorial only |
| 15 | Use now | [DffgtTuCpNv](https://www.instagram.com/reel/DffgtTuCpNv/) | Leads repo | github.com/ScrapeGraphAI/Scrapegraph-ai | MIT | reference: `scrapegraph-leads` |
| 16 | Use now | [DfdZGisCh6D](https://www.instagram.com/reel/DfdZGisCh6D/) | Instagram repo | github.com/Jakeschincariol/instagram-agent-skill | MIT | installed: 13 `ig-*` skills |
| 17 | Use now | [DfXzPZfMARw](https://www.instagram.com/reel/DfXzPZfMARw/) | Premium video edit system with Claude Code not AI slop | github.com/heygen-com/hyperframes<br>github.com/openai/whisper<br>github.com/yt-dlp/yt-dlp | Apache-2.0 ; MIT ; Unlicense | reference: `hyperframes-reel-stack` (615 MB, on-demand fetch script) |
| 18 | Use now | [DfNimaIkaYQ](https://www.instagram.com/reel/DfNimaIkaYQ/) | Clips repo | github.com/FujiwaraChoki/supoclip | SupoClip Noncommercial Source License 1.1 | skipped: license forbids commercial use |
| 19 | Use now | [DfItlzugT4h](https://www.instagram.com/reel/DfItlzugT4h/) | Customers repo | github.com/slavingia/skills | none (no LICENSE file) | skipped: no license |
| 20 | Use now | [DdIIwhOtbWC](https://www.instagram.com/reel/DdIIwhOtbWC/) | Edit videos end to end with AI Fable vs GPT Astra | none | n/a | no public repo found: DM guide only |
| 21 | Use now | [DchMXiTtKeJ](https://www.instagram.com/reel/DchMXiTtKeJ/) | Claude transcribed video and cut every silence | github.com/heygen-com/hyperframes | Apache-2.0 | reference: `hyperframes-reel-stack` (video used HyperFrames + Premiere MCP) |
| 22 | Use now | [Dcez_BnNnK9](https://www.instagram.com/reel/Dcez_BnNnK9/) | Free GitHub skills teach Claude to cut caption and format a clip | none | n/a | no public repo found: skills not named in caption |
| 23 | Use now | [Db8xBOFMeSF](https://www.instagram.com/reel/Db8xBOFMeSF/) | OpenCut repo free open source editor | github.com/OpenCut-app/OpenCut | MIT | reference: `opencut-editor` (on-demand fetch script) |
| 24 | Use now | [DbzRf1-tvKW](https://www.instagram.com/reel/DbzRf1-tvKW/) | OmniRoute unlocked Claude for free almost unlimited usage | omniroute/ (already in repo) | see repo NOTICE | already in repo: `omniroute/` (NexusRoute = OmniRoute); no new install |
| 25 | Use now | [Dbt8iaqtEHx](https://www.instagram.com/reel/Dbt8iaqtEHx/) | Fix your slop bro UI link | github.com/heydamir/unslop | CC-BY-4.0 | already installed: `unslop` |
| 26 | Use now | [DbmIDOpNc4X](https://www.instagram.com/reel/DbmIDOpNc4X/) | Read whole conversation and pull out every decision rejection and reason | none | n/a | no public repo found: prompt only |
| 27 | Use now | [DaV60mIMQ26](https://www.instagram.com/reel/DaV60mIMQ26/) | Gstack: 23 tools that turn Claude Code into a full team | github.com/garrytan/gstack | MIT | installed: `gstack` as on-demand fetch stub (repo is 97 MB and adds shell hooks) |
| 28 | Use now | [DaN8Dw1MUg7](https://www.instagram.com/reel/DaN8Dw1MUg7/) | Content team with 4 AI agents in Claude | none | n/a | no public repo found: his own setup, no link |
| 29 | Worth a look | [DhOtzm7s_-L](https://www.instagram.com/reel/DhOtzm7s_-L/) | Start an AI Instagram page: full setup with Claude + HeyGen | none | n/a | no public repo found: prompt course only |
| 30 | Worth a look | [Dhdk7dPCYJM](https://www.instagram.com/reel/Dhdk7dPCYJM/) | Jarvis full prompt | none | n/a | no public repo found: prompt only |
| 31 | Worth a look | [DhbmnWiBfna](https://www.instagram.com/reel/DhbmnWiBfna/) | Facebook Marketplace selling bot repo | github.com/maverickmaltin/marketplace-skill | MIT | installed: 13 `mp-*` + `negotiator` skills |
| 32 | Worth a look | [DhbZAr0B1QG](https://www.instagram.com/reel/DhbZAr0B1QG/) | LinkedIn posting repo | github.com/Jakeschincariol/linkedin-agent-skill | MIT | installed: 11 `li-*` skills |
| 33 | Worth a look | [DhWXBbFxeVO](https://www.instagram.com/reel/DhWXBbFxeVO/) | Wan open-source AI video repo | github.com/Wan-Video/Wan2.2 | Apache-2.0 | reference: `wan-video` (model weights not included) |
| 34 | Worth a look | [DhRIT-4hBTx](https://www.instagram.com/reel/DhRIT-4hBTx/) | Leads repo | github.com/maverickmaltin/lead-finder | MIT | installed: `lead-finder` |
| 35 | Worth a look | [DhQ1l9lOKSE](https://www.instagram.com/reel/DhQ1l9lOKSE/) | TransClipper: ask Claude why a viral reel worked (ad) | none (paid ad for TransClipper) | n/a | skipped: ad, no public repo |
| 36 | Worth a look | [DhL6XAZhxAP](https://www.instagram.com/reel/DhL6XAZhxAP/) | CapCut plugin in ChatGPT workflow (ad) | none (CapCut ad) | n/a | skipped: ad, no public repo |
| 37 | Worth a look | [DhHQlqjgI8q](https://www.instagram.com/reel/DhHQlqjgI8q/) | 7 styles of 3D shorts with Antigravity prompts | github.com/artemnovitckii/claude-animation-skills | MIT | installed: 16 animation skills (`ps2`, `sims`, `roblox`, `vox`, ...) |
| 38 | Worth a look | [DhHEjBmBySN](https://www.instagram.com/reel/DhHEjBmBySN/) | Viral content repo | github.com/JuneYaooo/rea-video | Apache-2.0 | reference: `rea-video` |
| 39 | Worth a look | [DhG6U3bh8Kf](https://www.instagram.com/reel/DhG6U3bh8Kf/) | Leads repo | github.com/maverickmaltin/lead-finder | MIT | installed: `lead-finder` (matched by keyword and date, not exact shortcode) |
| 40 | Worth a look | [Dg8_GbohU9z](https://www.instagram.com/reel/Dg8_GbohU9z/) | SEO repo | github.com/AgriciDaniel/claude-seo | MIT | installed: `seo*` skills and agents |
| 41 | Worth a look | [Dg8HHH5PEY6](https://www.instagram.com/reel/Dg8HHH5PEY6/) | Floor plan to 3D house walkthrough workflow | none | n/a | no public repo found: prompt workflow only |
| 42 | Worth a look | [Dg3yFhZMd_1](https://www.instagram.com/reel/Dg3yFhZMd_1/) | Marketing repo | none | n/a | no public repo found: DM-gated; not in his public resource index |
| 43 | Worth a look | [Dg3nyAGgqrY](https://www.instagram.com/reel/Dg3nyAGgqrY/) | Animation repo | none verified | n/a | no public repo found: DM-gated "animate" repo; closest public match listed above under DhHQlqjgI8q |
| 44 | Worth a look | [Dg3degOJLyA](https://www.instagram.com/reel/Dg3degOJLyA/) | Floor plan 3D model repo | none | n/a | no public repo found: prompt guide only |
| 45 | Worth a look | [Dg3TL8YhcS3](https://www.instagram.com/reel/Dg3TL8YhcS3/) | Mirofish startup idea repo | github.com/666ghj/MiroFish | AGPL-3.0 | reference: `mirofish-idea-test` |
| 46 | Worth a look | [DgyofbxAKwe](https://www.instagram.com/reel/DgyofbxAKwe/) | Obsidian second brain repo | none | n/a | no public repo found: guide only |
| 47 | Worth a look | [DgwDsUixBvw](https://www.instagram.com/reel/DgwDsUixBvw/) | Sales videos repo | none | n/a | no public repo found: DM-gated; not in his public resource index |
| 48 | Worth a look | [DgoCbXahBgF](https://www.instagram.com/reel/DgoCbXahBgF/) | Style video edit skill (credit Jason Cooperson) | none | n/a | no public repo found: DM-gated; not in his public resource index |
| 49 | Worth a look | [DgliyIeTTyn](https://www.instagram.com/reel/DgliyIeTTyn/) | Meta ads skill (credit Champ McCorkle) | none | n/a | no public repo found: DM-gated; not in his public resource index |
| 50 | Worth a look | [DglaOmyCv8u](https://www.instagram.com/reel/DglaOmyCv8u/) | Harvey AI agents repo | github.com/ethanplusai/sellbird | AGPL-3.0 | reference: `sellbird-outreach` (Harvey was renamed Sellbird) |
| 51 | Worth a look | [DgjDJWWsHx_](https://www.instagram.com/reel/DgjDJWWsHx_/) | Director skill (credit Corbin Sylk) | none | n/a | no public repo found: his own prompt skill (resource page lists only whisper.cpp as a helper) |
| 52 | Worth a look | [DgiupgdBDAL](https://www.instagram.com/reel/DgiupgdBDAL/) | Test the trial reel (flop check) | github.com/vyralcontent/content-skills | MIT | installed: 7 `viral-*` skills |
| 53 | Worth a look | [DgbN573hW8z](https://www.instagram.com/reel/DgbN573hW8z/) | Cold calling skill | none | n/a | no public repo found: his own guide |
| 54 | Worth a look | [DgbMNJNq6h6](https://www.instagram.com/reel/DgbMNJNq6h6/) | Viral animated shorts with Claude start to finish | github.com/mromidev/claude-animated-shorts<br>github.com/heygen-com/hyperframes | MIT ; Apache-2.0 | installed: `cartoon-3d-short`; reference: `hyperframes-reel-stack` |
| 55 | Worth a look | [DgJWqTTFwPJ](https://www.instagram.com/reel/DgJWqTTFwPJ/) | API alternative that works (credit Nick Saraev) | none | n/a | no public repo found: his guide lists no repo |
| 56 | Worth a look | [DgGgxORjkcs](https://www.instagram.com/reel/DgGgxORjkcs/) | Build an AI agent from scratch | none | n/a | no public repo found: tutorial only |
| 57 | Worth a look | [Df6AuJQEgdF](https://www.instagram.com/reel/Df6AuJQEgdF/) | Animated 3D dashboards with Claude | none | n/a | no public repo found: demo, no link |
| 58 | Worth a look | [Df449hzjZe1](https://www.instagram.com/reel/Df449hzjZe1/) | Open-source Jarvis for Mac | github.com/open-jarvis/OpenJarvis | Apache-2.0 | reference: `openultron-jarvis` (matched by description; repo listing in his guide was empty) |
| 59 | Worth a look | [Dfya65_nChS](https://www.instagram.com/reel/Dfya65_nChS/) | Lead finder skill (22 sign ups) | github.com/maverickmaltin/lead-finder | MIT | installed: `lead-finder` (matched by keyword and title) |
| 60 | Worth a look | [DfyNMiWjfEm](https://www.instagram.com/reel/DfyNMiWjfEm/) | Claude skill that finds every other skill | github.com/vercel-labs/skills | MIT | installed: `find-skills` |
| 61 | Worth a look | [DfdNKIREQhQ](https://www.instagram.com/reel/DfdNKIREQhQ/) | Jarvis repo | none verified | n/a | no public repo found: his guide lists no repo; see `openultron-jarvis` for the public Jarvis projects |
| 62 | Worth a look | [DfdBDmNDfHL](https://www.instagram.com/reel/DfdBDmNDfHL/) | Clone repo open source | github.com/morluto/rea | MIT | reference: `claude-clone-rea` |
| 63 | Worth a look | [DfahcTkE6Sl](https://www.instagram.com/reel/DfahcTkE6Sl/) | Idea repo is it real or clickbait series | github.com/666ghj/MiroFish | AGPL-3.0 | reference: `mirofish-idea-test` |
| 64 | Worth a look | [DfYbmV5lNBW](https://www.instagram.com/reel/DfYbmV5lNBW/) | Customers repo | github.com/slavingia/skills | none (no LICENSE file) | skipped: no license |
| 65 | Worth a look | [DfI36XAiNjA](https://www.instagram.com/reel/DfI36XAiNjA/) | Idea repo | github.com/666ghj/MiroFish | AGPL-3.0 | reference: `mirofish-idea-test` |
| 66 | Worth a look | [DfIcacEEs58](https://www.instagram.com/reel/DfIcacEEs58/) | UI inspo boards | none | n/a | no public repo found: DM-gated boards |
| 67 | Worth a look | [DevQi3FjqBE](https://www.instagram.com/reel/DevQi3FjqBE/) | Claude skill searches 1M+ skills and installs the right one | github.com/vercel-labs/skills | MIT | installed: `find-skills` |
| 68 | Worth a look | [Dek0wwiiTX2](https://www.instagram.com/reel/Dek0wwiiTX2/) | Quarterly report to animated explainer in one prompt | none | n/a | no public repo found: demo, no link |
| 69 | Worth a look | [DeZqtTggMlT](https://www.instagram.com/reel/DeZqtTggMlT/) | Vibe code legal list before you get sued | none | n/a | no public repo found: DM checklist only |
| 70 | Worth a look | [DeVX_BvDZH-](https://www.instagram.com/reel/DeVX_BvDZH-/) | Edit system | none | n/a | no public repo found: DM system only |
| 71 | Worth a look | [DeSKNuJDh1j](https://www.instagram.com/reel/DeSKNuJDh1j/) | Git setup guide | github.com/musistudio/claude-code-router<br>github.com/mnfst/awesome-free-llm-apis | MIT ; CC0 | reference: `claude-code-router` (also links FreeLLMAPI) |
| 72 | Worth a look | [Dd4n22_jmM5](https://www.instagram.com/reel/Dd4n22_jmM5/) | Hey Claude I don't want my vibe coded app to get sued | none | n/a | no public repo found: prompt only |
| 73 | Worth a look | [Db4PXADtHGu](https://www.instagram.com/reel/Db4PXADtHGu/) | No caption check manually | none | n/a | no public repo found: no caption, no link |
| 74 | Worth a look | [DdHcokFvh9A](https://www.instagram.com/reel/DdHcokFvh9A/) | Can Claude actually watch videos | github.com/bradautomates/claude-video | MIT | reference: `claude-video-watch` |
| 75 | Worth a look | [DdCXHGOMAyN](https://www.instagram.com/reel/DdCXHGOMAyN/) | Give this to Claude so your app doesn't look vibecoded | none (prompt; see existing design skills) | n/a | already installed: use `design-taste-frontend`, `charles-unslop`, `unslop` |
| 76 | Worth a look | [Dc685tUByY4](https://www.instagram.com/reel/Dc685tUByY4/) | Cloning ManyChat for free (DM automation) | none | n/a | no public repo found: DM-gated; not in his public resource index |
| 77 | Worth a look | [Dc1v-tjt-BI](https://www.instagram.com/reel/Dc1v-tjt-BI/) | All my employees are agents I use them to run my business | none | n/a | no public repo found: no link |
| 78 | Worth a look | [DctuqbxOORz](https://www.instagram.com/reel/DctuqbxOORz/) | All my employees are agents | none | n/a | no public repo found: no link |
| 79 | Worth a look | [DckNRxVNix1](https://www.instagram.com/reel/DckNRxVNix1/) | Custom AI to post on LinkedIn automatically | none | n/a | no public repo found: custom build, no link |
| 80 | Worth a look | [DchkWRSNHG-](https://www.instagram.com/reel/DchkWRSNHG-/) | All my employees are AI agents | none | n/a | no public repo found: no link |
| 81 | Worth a look | [DchbkP9NH_0](https://www.instagram.com/reel/DchbkP9NH_0/) | Drop your website for a review I'll try to hack it | none | n/a | no public repo found: manual service post |
| 82 | Worth a look | [DcMAlFnNGea](https://www.instagram.com/reel/DcMAlFnNGea/) | Airbnb listing video without a drone or operator | none | n/a | no public repo found: prompt guide only |
| 83 | Worth a look | [Db9S53iMu9q](https://www.instagram.com/reel/Db9S53iMu9q/) | Built this in 3 prompts prompts and guide | none | n/a | no public repo found: prompt guide only |
| 84 | Worth a look | [Db88AlaM8ac](https://www.instagram.com/reel/Db88AlaM8ac/) | Stop editing videos manually use Claude | none | n/a | no public repo found: tutorial only |
| 85 | Worth a look | [Db1k8IRsXe9](https://www.instagram.com/reel/Db1k8IRsXe9/) | TouchDesigner live visuals guide with Claude | none | n/a | no public repo found: his own TouchDesigner guide |
| 86 | Worth a look | [Dby-DFXsOPT](https://www.instagram.com/reel/Dby-DFXsOPT/) | Legal things before launching your app | none | n/a | no public repo found: DM checklist only |
| 87 | Worth a look | [DbyyP6kMnrq](https://www.instagram.com/reel/DbyyP6kMnrq/) | TouchDesigner Hollow Purple particles with MediaPipe | none | n/a | no public repo found: his own TouchDesigner guide |
| 88 | Worth a look | [Dbv4NSCMWhe](https://www.instagram.com/reel/Dbv4NSCMWhe/) | TouchDesigner particles with MediaPipe full guide | none | n/a | no public repo found: his own TouchDesigner guide |
| 89 | Worth a look | [DblhQXxMiFT](https://www.instagram.com/reel/DblhQXxMiFT/) | Obsidian brain setup guide | none | n/a | no public repo found: guide only |
| 90 | Worth a look | [DbeXolxsO-0](https://www.instagram.com/reel/DbeXolxsO-0/) | Claude MCP full guide (credit lukebuildsai) | none | n/a | no public repo found: guide only |
| 91 | Worth a look | [DbMSWxosUtG](https://www.instagram.com/reel/DbMSWxosUtG/) | Docs I use before touching Claude Code | none | n/a | no public repo found: docs only |
| 92 | Worth a look | [DbG3dpQMAXL](https://www.instagram.com/reel/DbG3dpQMAXL/) | Build a startup in 2026 Meta ads | none | n/a | no public repo found: video only |
| 93 | Worth a look | [DatNRqaMqSM](https://www.instagram.com/reel/DatNRqaMqSM/) | Stranger almost spent my money the bug and 4 fixes | none | n/a | no public repo found: advice post (Supabase RLS) |
| 94 | Worth a look | [DabZq0tMfpq](https://www.instagram.com/reel/DabZq0tMfpq/) | Meta ads skills: /spy /bulkcreative /adscore | none | n/a | no public repo found: DM-gated; searched GitHub, no matching public skill set |
| 95 | Worth a look | [DaZBJ3TNASG](https://www.instagram.com/reel/DaZBJ3TNASG/) | How to get Claude free | none verified | n/a | no public repo found: DM link; see `claude-code-router` reference for free API options |
