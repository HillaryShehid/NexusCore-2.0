# Nexus Master Plan — where it stands

Going through your master vision, section by section, against what is actually built and live today. Nothing already done gets rebuilt.

## Already built and live
- One brain, per-account memory — each account has its own chats saved in a real database, and Nexus remembers across sessions.
- Personality — the sharp-friend voice, serious when it is money, bad news or something broken.
- Voice — speech-to-speech in the chat, plus speech controls on the phone.
- Reminders and the phone ring — Nexus keeps the reminder and rings your phone with a push.
- NexusRoute — every request routed through Nexus, with your own keys, multiple keys in a pool, keyless fallback, FreeLLMAPI presets, and clickable model lists.
- The nine sections as real pages — Business, Builder, Research, Personal, Finder, Partners, Websites, Payments, Team. Each stores real records for that account; empty until filled.
- Calls — saved calls with who said it, when, what was decided.
- Messages and Team Chat — private threads and shared rooms with unread counts.
- Leaderboard — real counts from the database.
- Settings, Help, Owner view — per-account settings, an honest "known limits" page, and an owner-only view of every account.
- Sign-in that works on iPhone — no cookie dependency.
- Interactive tour — the guided walkthrough over the real app, starts by itself for a new account.
- No artificial paywalls — no message credits, no points.

## Half there
- Nexus Business — pages exist and hold leads, clients, payments and revenue, but nothing wakes Nexus every 15 minutes to look at them yet.
- Researcher — research notes exist and websites can be checked, but no evidence-based company profiler that separates fact from assumption.
- Builder — a Builder page and a website checker exist, but Nexus does not yet write, test and preview a whole site itself.
- Calling system — calls are stored, but no company-specific call sheet is generated for a caller.
- Deployment — Cloudflare builds the Nexus site itself; buying domains and deploying client sites is not wired.
- Voice — speech-to-speech works in the app; wake word, always-ready listening and private AirPod mode are not there.

## Not built yet
1. Email draft and approve — Nexus writes the email to a client, you read it, your ok sends it.
2. Autonomous 15-minute check — a scheduled pass that asks "what needs attention right now" across leads, follow-ups, payments and emails, and wakes Nexus sooner on important events.
3. Email reading and client conversation — Nexus reads client mail, answers when it knows, asks you when it doesn't, never invents an answer.
4. Researcher — company profile from public evidence: location, services, site, socials, reviews, contact, website opportunity, facts and assumptions kept apart.
5. Builder — takes the research, plans, designs, writes code, tests, fixes, previews, sends to you for approve or reject.
6. Temporary builder workers — short-lived helpers with limited scope, budgets and a finish line, results verified and workers ended. No self-replication.
7. Approve / reject with lessons — approved sites go to deploy; rejected ones are scrapped but the lesson is kept, not turned into a template.
8. Dynamic pricing — recommended price with estimated range and reasons, based on scope, not fixed packages.
9. Owner approvals — approve or reject from the app or by voice; high-risk actions ask for phone confirmation.
10. Voice assistant upgrades — wake word, directed-speech detection, private headphone mode, voice commands over the real app, voice approvals.
11. Phone as the security layer — approval requests landing on your phone with the detail you need, and 2FA for spending, domains and deploys.
12. Vision — optional, local-first camera awareness with face identity; never treated as full authentication.
13. Domains and deployment — check a domain, show the price, ask you, then buy and point Cloudflare at it. Never uncontrolled spending.
14. Learning loop — observe, act, verify, measure, keep what worked.

## Order it makes sense in
1. Email draft and approve
2. Autonomous 15-minute check
3. Researcher
4. Builder + preview + approve/reject
5. Dynamic pricing
6. Owner approvals on the phone
7. Voice upgrades
8. Domains and deployment
9. Vision and the learning loop

## Updates after this snapshot (current)
- NexusRoute full OmniRoute copy, Business data foundation, email draft/revision/approved send, websites builder (complete site build, revision and publish) and the 3D landing page landed after this snapshot on 2026-12-15.
- Where this snapshot still lists email draft/approve or writing, testing and previewing a whole site as not built, the current Nexus has the email draft/edit/approved-send flow and the website builder's build/revise/publish flow. Still not built: incoming email reading and client conversations, the full research-to-build Builder pipeline (planning, tests, fixes, preview, approve/reject with lessons), temporary workers, autonomous checks and the other items above.
