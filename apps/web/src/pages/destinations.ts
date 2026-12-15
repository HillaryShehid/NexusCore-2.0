import type { IconName } from '../components/Icon'

export type PageDef = {
  label: string
  path: string
  icon: IconName
  description: string
}

export const overviewPage: PageDef = {
  label: 'Overview',
  path: '/',
  icon: 'overview',
  description: 'Real counts from calls, chats, reminders, threads and your records.',
}

export const callsPage: PageDef = {
  label: 'Calls',
  path: '/calls',
  icon: 'phone',
  description: 'Add a business, log a call and see the follow-ups that are due.',
}

export const messagesPage: PageDef = {
  label: 'Messages',
  path: '/messages',
  icon: 'message-circle',
  description: 'Direct threads between two accounts, with unread counts.',
}

export const emailPage: PageDef = {
  label: 'Email',
  path: '/email',
  icon: 'mail',
  description: 'Tell Nexus what to write, edit the draft, and send it only when you approve.',
}

export const teamChatPage: PageDef = {
  label: 'Team Chat',
  path: '/team-chat',
  icon: 'hash',
  description: 'Shared threads that every account can read and members can post to.',
}

export const teamPage: PageDef = {
  label: 'Team',
  path: '/team',
  icon: 'users',
  description: 'Shared thread members with their email, role and join date.',
}

export const leaderboardPage: PageDef = {
  label: 'Leaderboard',
  path: '/leaderboard',
  icon: 'trophy',
  description: 'Stored activity per account, with Daily, Weekly, Monthly and All time.',
}

export const routerPage: PageDef = {
  label: 'NexusRoute',
  path: '/router',
  icon: 'route',
  description: 'Provider keys, model routing and the custom FreeLLMAPI presets.',
}

export const builderPage: PageDef = {
  label: 'Builder',
  path: '/builder',
  icon: 'blocks',
  description: 'Turn a short prompt into a saved app spec with a plan and a status.',
}

export const researchPage: PageDef = {
  label: 'Research',
  path: '/research',
  icon: 'book-open',
  description: 'Ask a question, save the answer and the sources the model returned.',
}

export const websitesPage: PageDef = {
  label: 'Websites',
  path: '/websites',
  icon: 'globe',
  description: 'Keep a site list and run a real server-side reachability check.',
}

export const businessPage: PageDef = {
  label: 'Business',
  path: '/business',
  icon: 'briefcase',
  description: 'A ledger of revenue and cost entries, with a real monthly net.',
}

export const paymentsPage: PageDef = {
  label: 'Payments',
  path: '/payments',
  icon: 'credit-card',
  description: 'Money in and out, with a current-month total per currency.',
}

export const partnersPage: PageDef = {
  label: 'Partners',
  path: '/partners',
  icon: 'partners',
  description: 'Partner contacts, status and a dated log of interactions.',
}

export const personalPage: PageDef = {
  label: 'Personal',
  path: '/personal',
  icon: 'notebook',
  description: 'Your own notes and goals, kept per account.',
}

export const finderPage: PageDef = {
  label: 'Finder',
  path: '/finder',
  icon: 'search',
  description: 'One search over your conversations, notes, goals, specs and payments.',
}

export const settingsPage: PageDef = {
  label: 'Settings',
  path: '/settings',
  icon: 'settings',
  description: 'Your account name, Nexus personality and the owner view.',
}

export const helpPage: PageDef = {
  label: 'Help',
  path: '/help',
  icon: 'help',
  description: 'What this build does, what it does not do, and live system status.',
}

/** Overview and NexusRoute sit in the rail's Workspace group. */
export const workspacePages: PageDef[] = [overviewPage, routerPage]

/** The nine sections plus every page that already worked. */
export const railGroups: { label: string; items: PageDef[] }[] = [
  {
    label: 'Operations',
    items: [callsPage, messagesPage, emailPage, teamChatPage, teamPage, leaderboardPage],
  },
  { label: 'Build', items: [builderPage, researchPage, websitesPage, businessPage] },
  { label: 'Money', items: [paymentsPage, partnersPage] },
  { label: 'Personal', items: [personalPage, finderPage] },
  { label: 'System', items: [settingsPage, helpPage] },
]

/** Every real destination. The phone bar shows the same pages. */
export const livePages: PageDef[] = [
  overviewPage,
  routerPage,
  callsPage,
  messagesPage,
  emailPage,
  teamChatPage,
  teamPage,
  leaderboardPage,
  builderPage,
  researchPage,
  websitesPage,
  businessPage,
  paymentsPage,
  partnersPage,
  personalPage,
  finderPage,
  settingsPage,
  helpPage,
]
