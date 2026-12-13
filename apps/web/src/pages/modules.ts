export type ModuleGroup = 'Operations' | 'Communication' | 'System'

export type ModuleDef = {
  label: string
  path: string
  icon: string
  group: ModuleGroup
  title: string
  purpose: string
  kpis: string[]
  columns: string[]
  tracks: string[]
  planned: string[]
  live?: boolean
}

/**
 * The full NexusCore surface from the POV. Every page exists and is reachable;
 * none has a data source yet, so every figure is a dash on purpose.
 */
export const modules: ModuleDef[] = [
  {
    label: 'Calls',
    path: '/calls',
    icon: '☎',
    group: 'Operations',
    title: 'Calls',
    live: true,
    purpose: 'Assign a caller, record what happened on the call, and set the next follow-up.',
    kpis: ['Calls today', 'Follow-ups due', 'Interested', 'No answer'],
    columns: ['Business', 'Caller', 'Outcome', 'Follow-up'],
    tracks: [
      'One record per call: caller, business, outcome, notes and next date',
      'A live note pad that can pause and resume while the call runs',
      'Automatic status change on the business profile after a call',
    ],
    planned: [
      'Call records and ownership',
      'Live call notes',
      'Follow-up reminders',
    ],
  },
  {
    label: 'Finder Queue',
    path: '/finder',
    icon: '◎',
    group: 'Operations',
    title: 'Finder queue',
    purpose: 'Review businesses the Researcher found, then approve, reject or assign them.',
    kpis: ['In queue', 'Approved', 'Rejected', 'Assigned'],
    columns: ['Business', 'Category', 'Website', 'Confidence'],
    tracks: [
      'Verified facts kept apart from assumptions',
      'Duplicate detection on name, phone and address',
      'Approve, reject and assign actions with an audit trail',
    ],
    planned: ['Queue review', 'Assignment', 'Duplicate checks'],
  },
  {
    label: 'Partners',
    path: '/partners',
    icon: '♧',
    group: 'Operations',
    title: 'Partners',
    purpose: 'Keep external partners, referrals and agreements in one place.',
    kpis: ['Partners', 'Active', 'Referrals', 'Agreements'],
    columns: ['Partner', 'Contact', 'Status', 'Since'],
    tracks: [
      'Partner contact details and relationship status',
      'Referral history and who introduced whom',
      'Agreements with dates and documents',
    ],
    planned: ['Partner records', 'Referral history', 'Agreement files'],
  },
  {
    label: 'Websites',
    path: '/websites',
    icon: '▣',
    group: 'Operations',
    title: 'Websites',
    purpose: 'Follow each website project from build to review, approval and deployment.',
    kpis: ['Building', 'In review', 'Ready', 'Live'],
    columns: ['Project', 'Customer', 'Stage', 'Preview'],
    tracks: [
      'Project stage: building, review, approval, deployed, maintenance',
      'Preview link and the history of what changed',
      'Deployment approval held by Hilal',
    ],
    planned: ['Project records', 'Preview and review', 'Deployment approval'],
  },
  {
    label: 'Payments',
    path: '/payments',
    icon: '$',
    group: 'Operations',
    title: 'Payments',
    purpose: 'Track invoices, payments received and outstanding balances against each business.',
    kpis: ['Revenue', 'Pending', 'Outstanding', 'Maintenance'],
    columns: ['Business', 'Invoice', 'Amount', 'Status'],
    tracks: [
      'Every payment tied to its business and website project',
      'Pending and outstanding balances',
      'Maintenance subscriptions and their renewal dates',
    ],
    planned: ['Invoices', 'Payment records', 'Revenue history'],
  },
  {
    label: 'Team',
    path: '/team',
    icon: '♙',
    group: 'Operations',
    title: 'Team',
    purpose: 'Accounts, roles and permissions for the five people who run this business.',
    kpis: ['Members', 'Active', 'Roles', 'Pending invites'],
    columns: ['Member', 'Role', 'Assigned', 'Last active'],
    tracks: [
      'One account per person with a role and permissions',
      'Assigned businesses and personal performance',
      'Owner-only visibility over the whole team',
    ],
    planned: ['Accounts and roles', 'Assignments', 'Activity history'],
  },
  {
    label: 'Messages',
    path: '/messages',
    icon: '✉',
    group: 'Communication',
    title: 'Messages',
    purpose: 'Customer conversations across email and social channels, with Nexus drafting replies.',
    kpis: ['Unread', 'Awaiting reply', 'Drafts', 'Closed'],
    columns: ['Customer', 'Channel', 'Last message', 'Status'],
    tracks: [
      'Each customer conversation with full history',
      'Nexus drafts a reply; a person sends it',
      'Channel connections: email first, then Instagram and Facebook',
    ],
    planned: ['Inbox', 'Draft replies', 'Channel connections'],
  },
  {
    label: 'Team Chat',
    path: '/team-chat',
    icon: '▤',
    group: 'Communication',
    title: 'Team chat',
    purpose: 'Internal discussion about businesses, projects and assignments.',
    kpis: ['Channels', 'Messages today', 'Mentions', 'Pinned'],
    columns: ['Channel', 'Last message', 'From', 'When'],
    tracks: [
      'Shared channels for assignments and updates',
      'Mentions and pinned decisions',
      'Separate from customer messages',
    ],
    planned: ['Channels', 'Mentions', 'Pinned notes'],
  },
  {
    label: 'Settings',
    path: '/settings',
    icon: '⚙',
    group: 'System',
    title: 'Settings',
    purpose: 'Business details, providers, permissions and the rules Nexus works under.',
    kpis: ['Providers', 'Permissions', 'Autonomy rules', 'Data'],
    columns: ['Setting', 'Value', 'Scope', 'Updated'],
    tracks: [
      'Business profile and currency',
      'Which model provider Nexus uses',
      'What Nexus may do alone and what needs approval',
    ],
    planned: ['Business profile', 'Approval rules', 'Provider settings'],
  },
  {
    label: 'Help',
    path: '/help',
    icon: '?',
    group: 'System',
    title: 'Help',
    purpose: 'What NexusCore does today, what it does not do yet, and how to use it.',
    kpis: ['Working now', 'Not connected', 'Built on', 'Version'],
    columns: ['Area', 'State', 'Detail', 'Owner'],
    tracks: [
      'An honest list of what works and what does not',
      'Short guides for each role',
      'Keyboard and screen-reader notes',
    ],
    planned: ['Status list', 'Role guides', 'Accessibility notes'],
  },
]

export const moduleGroups: { label: ModuleGroup; items: ModuleDef[] }[] = [
  {
    label: 'Operations',
    items: modules.filter((module) => module.group === 'Operations'),
  },
  {
    label: 'Communication',
    items: modules.filter((module) => module.group === 'Communication'),
  },
  {
    label: 'System',
    items: modules.filter((module) => module.group === 'System'),
  },
]

