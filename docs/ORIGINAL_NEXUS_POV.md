NexusCore --- Original Vision & Historical Product POV
Document purpose: Preserve the user's original NexusCore vision and
its evolution so future contributors and coding agents can make
decisions against the intended product---not accidentally reduce it to a
conventional CRM or a chatbot with a dashboard.

Project: NexusCore 2.0
Canonical repository: HillaryShehid/NexusCore-2.0
Status: Historical product reference; reconcile implementation
details against the current docs/BLUEPRINT.md before coding.
1. The central idea
NexusCore is intended to become a private operating environment for
running a business and coordinating intelligent work. It began from the
practical needs of True North Web, a business selling websites to
local businesses, and grew into a broader platform.

The central philosophy is:
One intelligence. Many specialized roles.

Nexus is the coordinating intelligence. NexusCore is the environment in
which business operations, specialized roles, projects, people, tools,
memory, approvals and communication come together.

This is not meant to be an ordinary CRM with an AI chat box attached.
Nor is it meant to be a collection of disconnected pages. The experience
should feel like an intelligent operating system: the user can inspect
what is happening, ask Nexus to do work, delegate work to specialized
roles, review results, and approve consequential actions.

The desired experience takes inspiration from capable fictional
assistants and command systems such as JARVIS and FRIDAY. Those are
experience inspirations---not permission to pretend capabilities exist
before they are implemented.
2. How the vision evolved
Origin: True North Web operations
The initial practical problem was running a small web-design business:
find local companies that could benefit from a website, research them,
contact them, track conversations, win projects, build websites, collect
payment, deploy, and maintain the sites.

The first NexusCore idea was an internal business operating system/CRM
for this end-to-end workflow---not initially just a public website
builder.

Over time, the idea expanded to include an in-house website-building
capability, closer to the simplicity of Base44 but aiming for strong
custom results without artificial project limits, forced branding or
unnecessary stoppages.
Broader platform
The vision expanded beyond one business into a private AI and
business-operations platform. Nexus should support business work and
personal work, with natural conversation, memory, planning, reminders,
tool use, research, verification and proactive assistance. It should be
genuinely useful---not merely a character-like text bot.
Clean rebuild
For NexusCore 2.0, the decision was to rebuild cleanly rather than
continue or copy the old repository's implementation. The old blueprint
and product vision should be retained; the old code should not be
treated as the new foundation. The existing repository is the new
implementation target.
3. Product architecture and roles
Nexus --- central intelligence
Nexus should coordinate the system rather than be one more isolated
workspace. Its eventual responsibilities include:
- Understand the user's request and relevant business/project context.
- Decide which specialized role or tool should handle work.
- Break larger goals into tasks and coordinate their progress.
- Maintain useful, verified memory and activity history.
- Research, plan, execute permitted work, verify results and report
  honestly.
- Surface blockers, errors, risks, decisions and approvals.
- Be proactive when authorized, while respecting schedules,
  permissions and user control.
Nexus must distinguish facts, assumptions, proposed actions and
completed actions. It must never claim that an integration, action,
call, deployment or result happened when it did not.
Business role
Business handles the operating workflow: prospect discovery, business
records, calls, follow-ups, partners, sales stages, payments, website
projects and maintenance.
Builder role
Builder handles client website projects. It should research the prospect
and business, understand the client's needs, plan and create a suitable
website, test it, present a preview and wait for approval before
production deployment.
Researcher role
Researcher gathers external information and produces structured,
evidence-based research. Research should identify sources, distinguish
evidence from inference, and communicate uncertainty.
Personal role
Personal supports the user's private workspace: personal conversations,
planning, reminders, learning/homework, files and personal context.
Personal data and conversations must not automatically become shared
business data.

These are specialized responsibilities coordinated by Nexus---not
necessarily separate unrelated products or separate copies of the entire
application.
4. Business workflow: from discovery to maintenance
The intended business pipeline includes these stages:

FOUND → ASSIGNED → CALLED → FOLLOW-UP / DECLINED / INTERESTED → SOLD → PAYMENT → WEBSITE → DEPLOYED → MAINTENANCE

The interface should make it easy to understand where each prospect or
client stands, what happened, who owns the next action and what needs
attention.
Prospect discovery and Finder Queue
- Continuously discover relevant local businesses and potential
  website clients.
- The intended discovery system can run scheduled batches around the
  clock when hosted and enabled; it must also support discovery being
  turned ON or OFF.
- Rotate through categories and geographic areas rather than
  repeatedly searching the same small set.
- Deduplicate records using a stable business identifier such as
  Google Place ID where available.
- Show a useful company overview, contact information, website
  presence and research evidence.
- Prioritize prospects using opportunity, evidence and
  uncertainty---not unsupported claims.
- Keep newly found prospects in a Finder Queue for review/assignment
  and calling.
Calls and follow-ups
- Track whether a prospect has been called and the outcome.
- Support caller workflows with live typed notes and a call-recording
  concept; recording must respect applicable consent and legal
  requirements before implementation.
- A caller should be able to pause or manage note-taking while reading
  a prepared script.
- Record outcomes and next follow-up actions clearly.
- The previously discussed sample pipeline counts were illustrative
  dashboard examples, not live business data: NEW 42, CALLED 18,
  FOLLOW UP 7, INTERESTED 4, SOLD 3, PAYMENT PENDING 1.
Declined and succession handling
- If a business declines, its active prospect listing can be removed
  from the working queue or marked declined according to the retention
  policy.
- If a business is retained for later relationship management, it
  should move into a separate area previously described as
  Succession.
- Succession should retain relevant history and support updates
  involving partners, rather than treating the business as a fresh
  lead each time.
- The exact naming and lifecycle rules should be confirmed against the
  current blueprint before implementation; preserve the concept and do
  not silently discard it.
Sales, payments and maintenance
- Track interested and sold prospects, project value, payment state
  and outstanding actions.
- Support website project progress, deployment state and ongoing
  maintenance.
- The system should make it clear what has been paid, what is pending
  and what work remains.
- Example pricing discussed for website packages: CAD $2,500
  Standard and CAD $5,000 Premium. These are historical
  examples, not hard-coded universal prices; pricing should be
  configurable.
- A recurring maintenance target around CAD $50/month was
  discussed as an example, not a mandatory fixed price.
5. Builder: website creation and delivery
Builder should eventually be capable of producing high-quality, tailored
client websites rather than merely generating generic templates.
Trigger and workflow
The intended trigger is when a prospect reaches INTERESTED or
SOLD. Builder should then be able to begin the website workflow,
subject to the project's permissions and configured rules.

Expected sequence:
1. Research the business and its market, services, location and
   audience.
2. Gather verified content and identify missing information.
3. Plan the site's structure and user journeys.
4. Build a custom, responsive website.
5. Prefer meaningful multi-page sites where the business needs them; do
   not pad a site with pointless pages or default everything to one
   page.
6. Check mobile and desktop layouts, accessibility, performance, SEO
   basics, links, forms and core functionality.
7. Present a preview for human review.
8. Apply feedback and fix defects.
9. Obtain explicit Hilal approval before production deployment.
10. Record deployment details and transition the project into
    maintenance.
Autonomy and quality
- Builder should do substantial work autonomously, but report blockers
  and ask for help when genuinely stuck.
- Manual intervention should be needed mainly for approvals, missing
  client decisions, difficult blockers or failures.
- The system should learn from rejected previews and bugs by retaining
  generalized, verified lessons---not by silently changing its own
  production rules.
- Temporary bounded workers may be used for parallel tasks, with clear
  limits, ownership and verification. A historical idea was a maximum
  of three temporary workers per category.
- Website quality should be judged on the actual business need,
  usability, responsiveness, accessibility, performance, SEO and
  working functionality---not just visual polish.
- Deployment is a consequential action and must remain behind explicit
  approval.
6. Team and collaboration
The platform is intended to support a small team with role-based access
and shared business operations.

Historical True North Web team names and role notes: - Hilal ---
founder/admin and technical lead. - Hamza --- website/technical
work; not a caller. - Talha --- split between calling and
building. - Zachariah --- caller/worker. - Mustafa ---
caller/worker.

These assignments are historical context and should be configurable
rather than hard-coded into application logic.

The product should support: - Team members and roles/permissions. -
Assignment and ownership of prospects and tasks. - Team communication
and messages. - Leaderboards or performance views where appropriate. -
Activity history and accountability. - Shared business knowledge without
exposing private personal conversations.

Potential navigation areas discussed include Home/Overview, Businesses,
Calls, Finder Queue, Partners, Websites, Payments, Team, Leaderboard,
Messages, Team Chat, Nexus and Settings/Help. The precise navigation
should be designed around actual workflows rather than blindly
reproducing a list.
7. Memory, privacy, permissions and trust
The intended memory model has at least two boundaries:
Shared business knowledge
Business records, approved research, client/project information, team
decisions and operational lessons can be shared according to
permissions.
Private personal context
Personal conversations, private notes and personal memory belong to the
individual and must not automatically be visible to the team or used as
shared business context.

The system should have: - Authentication and individual accounts. -
Role- and resource-based permissions. - Clear separation of shared
business data and private personal data. - Activity logs for important
actions and decisions. - Approval gates for sensitive or consequential
actions. - Verified structured memory rather than blindly saving every
generated statement. - Clear controls for what Nexus can read, change,
send, publish or deploy.

Nexus should be honest about what it knows, what it has verified, what
it inferred and what it cannot access.
8. The user experience: intelligent command environment
Command centre
The main screen should communicate the state of the business and the
work Nexus is coordinating. It should prioritize useful operational
information such as:
- Current business activity and pipeline.
- Tasks, projects and website builds in progress.
- Team workload and recent activity.
- Revenue/payment status where real data exists.
- Alerts, errors, client replies and blockers.
- Pending approvals and decisions.
- Recent Nexus actions and daily summaries.
It must not display invented metrics or pretend that planned modules are
already operational.
Persistent Nexus presence
The original experience includes a persistent assistant presence,
represented by a distinctive neural orb. It should be available across
the application rather than confined to a dedicated chat page.

The orb concept discussed included a premium green/arctic-teal/cyan
appearance with roughly 16 rings/layers, subtle movement and glow. The
orb should provide a way to open a floating conversation/command panel.
The panel should eventually understand the current page and relevant
context.
Conversation and voice
- Natural conversation should be available without making the user
  navigate away from their work.
- Voice and a wake phrase such as "Hey Nexus" were part of the
  longer-term vision.
- A warm, slightly lower British male voice was discussed as a
  preference.
- Voice, wake-word, phone/vision integration and local privacy were
  longer-term concepts, not assumptions about current capability.
- Notifications should prioritize meaningful events: approvals,
  errors, client replies, website previews and daily summaries.
Visual direction
- Premium dark command-centre aesthetic.
- Deep charcoal base with arctic teal and cyan accents.
- Distinctive neural-orb identity.
- Clear hierarchy, compact operational information and responsive
  layouts.
- Avoid generic CRM styling and decorative controls that do nothing.
- Every visible control should either perform a real action or clearly
  communicate that it is not yet available.
9. Integrations and technical direction
OmniRoute
OmniRoute is intended as the model gateway/routing layer. The
longer-term purpose includes provider/model selection, routing, usage
separation, timeouts and fallback behavior. It should help Nexus use
available models without tying the entire product to one provider.

The user has a strict $0 budget and wants free-first options. Do
not assume paid API credits, subscriptions or hosting. Do not claim free
provider capacity is unlimited or reliable without verification.

OmniRoute integration should happen after the core application and chat
architecture are stable enough to support it. The gateway must be
hosted/reachable when the user's personal computer is off; a workflow
that depends on the user's laptop staying powered on does not satisfy
the intended always-available experience.
Risphai
Risphai is a separate existing project associated with request
understanding/prompt intelligence. It should remain a separate project
until inspected. If integrated later, use a clean optional adapter and
preserve both projects. Do not merge or copy its code blindly.
External models and future owned intelligence
The historical direction was to use an external model/provider initially
and potentially develop or operate more of the intelligence
independently later. The architecture should avoid unnecessary lock-in,
while being realistic about cost and capability.
Hosting and persistence
The long-term system requires a hosted backend, authentication,
persistent shared business data and private per-user context. A local
development database can be used initially, but a local-only application
is not the final goal. SQLite was selected as an initial development
choice, with PostgreSQL considered for a hosted multi-user stage.

Codespaces is a development environment, not proof of always-on
production hosting. Any always-on discovery, proactive monitoring or
scheduled automation requires a suitable hosted runtime and explicit
operational controls.
10. Autonomy, scheduling and operational reliability
The vision includes Nexus checking progress proactively, historically
discussed as roughly every 15 minutes for certain monitoring workflows,
as well as event-triggered wakeups. This is a design target to configure
per workflow---not a blanket instruction to poll everything constantly.

Autonomous behavior should: - Have a defined purpose, scope, schedule
and stop condition. - Use bounded retries and timeouts. - Log what it
did and why. - Verify outcomes before reporting success. - Escalate
failures and uncertainty. - Respect user permissions and approval
gates. - Avoid duplicate work through idempotency and deduplication. -
Allow users to pause or disable automation. - Never send messages, make
purchases, publish or deploy without the required authorization.

Reliability, observability, auditability and user trust matter more than
appearing autonomous.
11. Development principles and constraints
- Rebuild NexusCore 2.0 cleanly; preserve the old vision, not old
  implementation code.
- The user is not a programmer and needs a simple, understandable
  workflow.
- Prefer a Base44-like ease of use with the ability to produce serious
  custom results.
- The user has no development budget; use free/open-source options
  where feasible and disclose real limits.
- The user's laptop is weak; prefer cloud-hosted model inference over
  local inference.
- Avoid services that require the user's personal computer to remain
  online for the product to function.
- Do not introduce paid services without explicit approval.
- Do not make major architecture changes, destructive changes,
  production deployments or significant security-sensitive changes
  without asking first.
- Work incrementally, test changes, preserve working functionality and
  explain what is actually complete.
- Keep secrets out of source control and use environment
  configuration.
- Do not fabricate integrations, business data, research, activity or
  successful actions.
12. Historical implementation stack for NexusCore 2.0
The selected initial development stack was: - Frontend: React +
TypeScript + Vite. - Styling: Tailwind CSS. - Backend: Python +
FastAPI. - Initial database: SQLite, with PostgreSQL considered for
hosted multi-user operation. - Frontend tests: Vitest. - Backend tests:
Pytest. - Development: GitHub Codespaces and Copilot. - Model gateway:
OmniRoute, deferred until the foundation and chat flow are ready.

This is the chosen starting stack, not a reason to reject a future
justified change. Major changes require approval.
13. Suggested phased roadmap
This roadmap preserves the intended dependencies. It is not permission
to implement every phase at once.
Phase 1 --- Reliable application foundation
- Working application shell and navigation.
- Consistent design system and responsive layouts.
- Authentication and initial data model planning.
- Clear status for implemented versus planned features.
- Tests and error handling.
Phase 2 --- Nexus interaction foundation
- Persistent Nexus presence/orb.
- Floating conversation interface.
- Backend conversation/message API.
- Conversation persistence and loading.
- Honest, useful error states.
- Initially test with a clearly labeled mock response if no provider
  is connected.
Phase 3 --- Model gateway
- Integrate OmniRoute through a clean provider abstraction.
- Configure timeouts, bounded fallback and usage accounting.
- Verify a real end-to-end response.
- Keep provider credentials secure and use only genuinely available
  free options unless paid use is approved.
Phase 4 --- Business data and operations
- Authentication, team and permissions.
- Business records and Finder Queue.
- Discovery scheduling, deduplication and controls.
- Calls, notes, outcomes, follow-ups and succession.
- Partners, sales pipeline, payments and maintenance.
Phase 5 --- Researcher
- Evidence-based web research.
- Structured company dossiers.
- Source tracking, uncertainty and handoff to Business/Builder.
Phase 6 --- Builder
- Website project workflow.
- Research, planning, meaningful multi-page generation and editing.
- Responsive/accessibility/performance/functionality checks.
- Preview, feedback and approval-controlled deployment.
Phase 7 --- Team and Personal
- Shared team workspace and communication.
- Private personal workspace and memory boundaries.
- Individual Nexus context and permissions.
Phase 8 --- Proactive coordination
- Scheduled and event-driven monitoring.
- Task delegation and bounded workers.
- Notifications, daily logs, approval queue and verified learning.
- Voice and further integrations when reliable and affordable.
14. Current implementation reality (update this as the project changes)
At the time this historical reference was assembled, NexusCore 2.0 had a
running React/Vite frontend and FastAPI backend in Codespaces. The
frontend had route navigation for: - Overview / - Business
/business - Builder /builder - Research /research - Personal
/personal

The dashboard and section pages were primarily a visual/navigation
foundation. Navigation tests and a production build had passed in the
reported Copilot run. No real AI provider, OmniRoute or Risphai
integration was connected. The business workflows, website
generation/deployment, connected research, persistent personal memory,
proactive coordination and most other capabilities remained planned.

This section is time-sensitive. Update it from the actual repository
and tests; do not treat this snapshot as current forever.
15. Instructions to future coding agents
Before implementing a feature: 1. Read AGENTS.md, docs/BLUEPRINT.md
and this document. 2. Explain how the proposed change supports the
original product vision. 3. Inspect the actual code and identify what is
implemented versus planned. 4. Preserve the clean-rebuild decision and
working functionality. 5. Propose a small, testable implementation plan.
6. Ask before major architecture changes, destructive changes, paid
services, production deployment or significant security-sensitive
changes. 7. Implement only the approved scope. 8. Run relevant tests and
production builds. 9. Report exactly what works, what remains
incomplete, and any limitations.

North-star test: Does this make NexusCore a more reliable, useful
and trustworthy intelligent operating environment---or does it merely
add another decorative dashboard page?
