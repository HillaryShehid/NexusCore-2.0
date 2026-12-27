import type { IconName } from '../components/Icon'

export type PageDef = {
  label: string
  path: string
  icon: IconName
  description: string
}

/** Chat is the home screen. Overview keeps its own page at /overview. */
export const chatPage: PageDef = {
  label: 'Chat',
  path: '/',
  icon: 'nexus',
  description: 'Talk to Nexus full width. The conversation is the home screen.',
}

export const assistantPage: PageDef = {
  label: 'Nexus assistant',
  path: '/assistant',
  icon: 'nexus',
  description: 'Talk with Nexus, see what it did, and manage keys for other apps.',
}

export const overviewPage: PageDef = {
  label: 'Overview',
  path: '/overview',
  icon: 'overview',
  description: 'A bento view of money, calls, follow-ups, models, activity and websites.',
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
  description: 'Describe a website, preview the real build, ask for changes and publish.',
}

export const pipelinePage: PageDef = {
  label: 'Pipeline',
  path: '/pipeline',
  icon: 'route',
  description: 'Auto discovery, outreach, replies, Partners and build handoff with a job log.',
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
  description: 'Describe a website, preview and edit it, then publish a shareable link.',
}

export const clientAddonsPage: PageDef = {
  label: 'Client add-ons',
  path: '/client-addons',
  icon: 'addons',
  description:
    'Missed-call text-back, chat bookings, review texts and social posts for local clients.',
}

export const businessPage: PageDef = {
  label: 'Business',
  path: '/business',
  icon: 'briefcase',
  description: 'Companies, calls, follow-ups and revenue in one place.',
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

export const pasteBinPage: PageDef = {
  label: 'Paste bin',
  path: '/paste-bin',
  icon: 'paste',
  description: 'Long text pastes with a title, note, search, copy and delete.',
}

export const finderPage: PageDef = {
  label: 'Finder',
  path: '/finder',
  icon: 'search',
  description: 'One search over your conversations, notes, goals, specs and payments.',
}

export const localRunnerPage: PageDef = {
  label: 'Local runner',
  path: '/local-runner',
  icon: 'server',
  description:
    'Pair your machine, queue real local workflows and make the auto-organizer file new files into folders you pick.',
}

export const controlRoomPage: PageDef = {
  label: 'Control room',
  path: '/control-room',
  icon: 'overview',
  description:
    "Today's real revenue, site health, backend health, swarm morning report and an owner-approved deploy rollback request.",
}

export const connectorsPage: PageDef = {
  label: 'Connectors',
  path: '/connectors',
  icon: 'server',
  description:
    'Add MCP servers on your PC or network, test their tools, control risky permissions and see every tool call.',
}

export const asset3DPage: PageDef = {
  label: '3D assets',
  path: '/3d',
  icon: 'blocks',
  description: 'Turn a text prompt into a GLB or GLTF asset through your own GPU server, with an honest state when it is offline.',
}

export const visitsPage: PageDef = {
  label: 'Visits',
  path: '/visits',
  icon: 'overview',
  description: 'Private first-party visitor counts per day for each published site, with no third-party script or cookie.',
}

export const toolsPage: PageDef = {
  label: 'Tools',
  path: '/tools',
  icon: 'blocks',
  description:
    'Self-hosted GPU tools: OmniVoice voice cloning and ComfyUI image generation, with honest connection checks.',
}

export const pluginsPage: PageDef = {
  label: 'Plugins',
  path: '/plugins',
  icon: 'addons',
  description:
    'Switch real Nexus skills on and off, and link your phone for the SMS phone bot.',
}

export const brandPage: PageDef = {
  label: 'Brand kit',
  path: '/brand',
  icon: 'blocks',
  description:
    'Turn one sentence into a name, logo, social handles, post ideas, product mockup images and a Builder site.',
}

export const studyPage: PageDef = {
  label: 'Study Mode',
  path: '/study',
  icon: 'book-open',
  description:
    'Paste text or attach a file. Get steps, terms, a diagram, a quiz and saved stuck points tied to Python lessons.',
}

export const memoryBrainPage: PageDef = {
  label: 'Memory brain',
  path: '/memory',
  icon: 'nexus',
  description:
    'Your real Nexus chats, jobs, lessons, files and goals as one interactive 3D dot cloud.',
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
export const workspacePages: PageDef[] = [assistantPage, overviewPage, routerPage]

/** Three plain rail sections. Every destination stays reachable. */
export const railGroups: { label: string; items: PageDef[] }[] = [
  {
    label: 'Daily',
    items: [overviewPage, visitsPage, memoryBrainPage, callsPage, messagesPage, emailPage],
  },
  {
    label: 'Business',
    items: [
      businessPage,
      clientAddonsPage,
      paymentsPage,
      partnersPage,
      builderPage,
      brandPage,
      websitesPage,
      researchPage,
      pipelinePage,
      teamChatPage,
      teamPage,
      leaderboardPage,
    ],
  },
  {
    label: 'Tools',
    items: [
      assistantPage,
      routerPage,
      studyPage,
      pluginsPage,
      toolsPage,
      asset3DPage,
      visitsPage,
      connectorsPage,
      localRunnerPage,
      controlRoomPage,
      personalPage,
      pasteBinPage,
      finderPage,
      settingsPage,
      helpPage,
    ],
  },
]

/** Every workspace page. Chat is the home screen, not a rail group page. */
export const livePages: PageDef[] = [
  assistantPage,
  overviewPage,
  routerPage,
  callsPage,
  messagesPage,
  emailPage,
  teamChatPage,
  teamPage,
  leaderboardPage,
  pipelinePage,
  builderPage,
  brandPage,
  researchPage,
  websitesPage,
  clientAddonsPage,
  businessPage,
  paymentsPage,
  partnersPage,
  personalPage,
  memoryBrainPage,
  studyPage,
  pluginsPage,
  toolsPage,
  asset3DPage,
  visitsPage,
  connectorsPage,
  localRunnerPage,
  controlRoomPage,
  pasteBinPage,
  finderPage,
  settingsPage,
  helpPage,
]

/** The five everyday destinations on the phone tab bar. */
export const mobilePages: PageDef[] = [
  chatPage,
  overviewPage,
  callsPage,
  messagesPage,
  emailPage,
]

/** Groups shown in the phone More sheet, without repeating the tab pages. */
export const moreGroups: { label: string; items: PageDef[] }[] = [
  {
    label: 'Business',
    items: [
      businessPage,
      clientAddonsPage,
      paymentsPage,
      partnersPage,
      builderPage,
      brandPage,
      websitesPage,
      researchPage,
      pipelinePage,
      teamChatPage,
      teamPage,
      leaderboardPage,
    ],
  },
  {
    label: 'Tools',
    items: [
      assistantPage,
      routerPage,
      memoryBrainPage,
      studyPage,
      pluginsPage,
      toolsPage,
      asset3DPage,
      visitsPage,
      connectorsPage,
      localRunnerPage,
      controlRoomPage,
      personalPage,
      pasteBinPage,
      finderPage,
      settingsPage,
      helpPage,
    ],
  },
]
