# NexusCore 2.0 — Master Blueprint

## 1. Vision

NexusCore is an intelligent business operating system built around one central intelligence: Nexus.

**One intelligence. Many specialized roles.**

The goal is to create a capable, proactive AI ecosystem that can understand instructions, research, build, manage business operations, and assist individual users.

This is a clean rebuild. Use the previous NexusCore blueprint as product direction, but do not copy or depend on the old repository's implementation.

## 2. Core principles

- Reliability before complexity.
- Build real, working features rather than empty demonstrations.
- High coding autonomy: complete features independently.
- Ask Hilal before major architectural changes, destructive actions, or production deployment.
- Never claim a feature works until it has been tested.
- Prefer free and open-source infrastructure.
- Never require paid APIs without explicit approval.
- Keep the interface simple to operate but powerful underneath.
- Protect user data, credentials, and permissions.

## 3. Core architecture

### Nexus — Central intelligence
Responsible for:
- Understanding user requests.
- Coordinating specialized roles.
- Managing task execution and status.
- Maintaining context and memory.
- Selecting appropriate tools and models.
- Verifying results and reporting honestly.

### OmniRoute — Model gateway
Responsible for:
- Connecting to available AI models and providers.
- Routing requests to suitable models.
- Handling provider failures, timeouts, and fallbacks.
- Supporting different models for different tasks.

Use genuinely available free tiers wherever possible.

### Risphai — Request intelligence
An existing separate project intended to improve request understanding and prompt interpretation.

Preserve its separate source code. Inspect its actual capabilities before integration. Do not make NexusCore dependent on it during the initial foundation.

## 4. Specialized roles

### Business
Manages companies, prospects, calls, follow-ups, partners, payments, and the business pipeline.

### Builder
Researches businesses and creates custom professional websites. Tests websites and presents previews for approval before deployment.

### Researcher
Conducts internet research, gathers evidence, compares information, and creates structured research reports.

### Personal
Provides a private personal workspace for individual tasks, homework, files, conversations, and personal assistance.

## 5. Business pipeline

The intended workflow:

FOUND → ASSIGNED → CALLED → FOLLOW-UP / DECLINED / INTERESTED → SOLD → PAYMENT → WEBSITE → DEPLOYED → MAINTENANCE

The Business Finder should:
- Discover businesses with missing, outdated, or poor websites.
- Verify business details and contact information.
- Provide a company overview.
- Rank prospects using opportunity and available evidence.
- Track calling status and outcomes.
- Move retained opportunities into a separate succession list.
- Continue discovering new prospects.

Never invent business details or contact information.

## 6. Builder workflow

When a prospect becomes INTERESTED, the Builder should:
1. Research the business.
2. Understand its services, customers, and brand.
3. Plan a suitable website.
4. Build a complete custom website.
5. Test responsiveness, accessibility, performance, and functionality.
6. Present a preview to Hilal.
7. Wait for approval before deployment.

A SOLD prospect should also trigger this workflow.

The long-term goal is Base44-level simplicity with professional coding-agent quality and no unwanted watermarks.

## 7. Team and privacy

Support separate accounts for team members.

- Shared business information according to permissions.
- Private personal conversations and memory.
- Role-based access controls.
- Activity logs and task history.
- Approval controls for consequential actions.

## 8. Interface direction

Create a premium, modern dark command center.

Design direction:
- Deep charcoal backgrounds.
- Arctic teal and cyan accents.
- A distinctive neural sphere as a central visual element.
- Clear navigation and activity updates.
- Professional dashboards without unnecessary clutter.
- Responsive desktop-first interface.

The interface should feel like a capable operating system, not a generic CRM.

## 9. Long-term capabilities

Potential future capabilities:
- Autonomous research and task execution.
- Scheduled and event-driven workflows.
- Notifications and approval requests.
- Voice interaction and wake-word support.
- Daily activity logs and verified memory.
- Team messaging and collaboration.
- Website deployment and maintenance.
- Personal AI workspaces.

These are long-term goals, not requirements for the first release.

## 10. Development roadmap

### Phase 1 — Foundation
- Project structure.
- Frontend and backend.
- Health checks.
- Working chat interface.
- Message submission and responses.
- Error handling.
- Conversation persistence.
- Automated tests.

### Phase 2 — OmniRoute
- Integrate one available provider.
- Verify real model responses.
- Test timeouts, failures, and fallback behavior.
- Verify reliability after restart.

### Phase 3 — Risphai
- Inspect existing project.
- Understand its actual capabilities.
- Integrate through a clean adapter if useful.

### Phase 4 — Business
- Business Finder.
- Prospect management.
- Calling and follow-up tracking.
- Succession list.
- Partners and payments.

### Phase 5 — Builder
- Business research.
- Website generation.
- Testing and preview.
- Approval and deployment.

### Phase 6 — Team and Personal
- Accounts and roles.
- Shared business workspace.
- Private personal workspaces.
- Team collaboration.

### Phase 7 — Autonomy
- Automation.
- Notifications.
- Voice.
- Daily logs.
- Proactive task management.

## 11. First milestone: A working Nexus

Do not build the entire ecosystem immediately.

The first release must prove that:
- The application launches reliably.
- A user can send Nexus a message.
- Nexus can return a real AI response.
- Errors are displayed clearly.
- Conversation history persists after restarting.
- Tests pass.

Begin with a mock response if necessary to verify the frontend and backend independently. Then integrate OmniRoute.

## 12. Engineering rules

- Build incrementally.
- Keep code modular and maintainable.
- Write tests for important functionality.
- Document architecture and important decisions.
- Use environment variables for secrets.
- Never commit API keys or passwords.
- Never delete or overwrite important data without approval.
- Never deploy to production without Hilal's approval.
- Explain blockers clearly and propose practical solutions.

**Product owner:** Hilal

**Project:** NexusCore 2.0

**Guiding principle:** Build the foundation properly. Expand only when the existing system works.