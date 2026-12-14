export type PageDef = {
  label: string
  path: string
  icon: string
  description: string
}

export const overviewPage: PageDef = {
  label: 'Overview',
  path: '/',
  icon: '◈',
  description: 'Real counts from calls, chats, reminders and the leaderboard.',
}

export const callsPage: PageDef = {
  label: 'Calls',
  path: '/calls',
  icon: '☎',
  description: 'Add a business, log a call and see the follow-ups that are due.',
}

export const messagesPage: PageDef = {
  label: 'Messages',
  path: '/messages',
  icon: '✉',
  description: 'Direct threads between two accounts, with unread counts.',
}

export const teamChatPage: PageDef = {
  label: 'Team Chat',
  path: '/team-chat',
  icon: '▤',
  description: 'Shared threads that every account can read and members can post to.',
}

export const leaderboardPage: PageDef = {
  label: 'Leaderboard',
  path: '/leaderboard',
  icon: '★',
  description: 'Stored activity per account, with Daily, Weekly, Monthly and All time.',
}

export const routerPage: PageDef = {
  label: 'NexusRoute',
  path: '/router',
  icon: '⚡',
  description: 'Provider keys, model routing and the custom FreeLLMAPI presets.',
}

export const settingsPage: PageDef = {
  label: 'Settings',
  path: '/settings',
  icon: '⚙',
  description: 'Your account name and the owner view.',
}

export const helpPage: PageDef = {
  label: 'Help',
  path: '/help',
  icon: '?',
  description: 'What this build does, what it does not do, and live system status.',
}

/** Overview and NexusRoute sit in the rail's Workspace group. */
export const workspacePages: PageDef[] = [overviewPage, routerPage]

/** The real pages in the rail groups. Nothing here is a placeholder. */
export const railGroups: { label: string; items: PageDef[] }[] = [
  { label: 'Operations', items: [callsPage, leaderboardPage] },
  { label: 'Communication', items: [messagesPage, teamChatPage] },
  { label: 'Intelligence', items: [] },
  { label: 'System', items: [settingsPage, helpPage] },
]

/** Every real destination. The phone bar shows the same pages. */
export const livePages: PageDef[] = [
  overviewPage,
  callsPage,
  messagesPage,
  teamChatPage,
  leaderboardPage,
  routerPage,
  settingsPage,
  helpPage,
]
