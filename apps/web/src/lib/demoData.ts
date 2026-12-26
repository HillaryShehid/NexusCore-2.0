// Bundled sample workspace for the public /demo route. Nothing in this file
// reads the network, storage or a real account. It is imported only by the
// lazy demo chunk, so the sign-in bundle never carries the sample rows.

import type {
  AddonBooking,
  AddonCall,
  AddonClient,
  AddonMissedCall,
  AddonReceptionistSetting,
  AddonReviewRequest,
  AddonSocialPost,
  AdminAccount,
  AdminConversation,
  AdminMessage,
  AppSpec,
  AuthUser,
  BuiltSite,
  Business,
  CallOutcome,
  CallRecord,
  ClientAddonsOverview,
  ReelsOverview,
  CallSummary,
  ChatMessage,
  Conversation,
  EmailAccountSettings,
  EmailItem,
  FixProposal,
  FollowUp,
  Goal,
  LedgerEntry,
  LedgerMonth,
  LedgerSummary,
  Memory,
  Partner,
  PartnerInteraction,
  PaymentEntry,
  PaymentMonthTotal,
  PaymentSummary,
  PersonalNote,
  Reminder,
  ResearchNote,
  RouterGrabState,
  RouterKey,
  RouterModelRow,
  RouterProvider,
  RoutingMode,
  ThreadDetail,
  ThreadMember,
  ThreadMessage,
  VoiceReceptionistOverview,
  Website,
} from './api'
import { DEMO_BUILT_SITE_HTML, demoBuiltSiteHtml } from './demoBuiltSite'

const MINUTE = 60 * 1000
const HOUR = 60 * MINUTE

function pad(value: number): string {
  return String(value).padStart(2, '0')
}

export function dateKeyOf(date: Date): string {
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
}

function dayAt(now: Date, deltaDays: number, hour = 10, minute = 0): Date {
  return new Date(now.getFullYear(), now.getMonth(), now.getDate() + deltaDays, hour, minute, 0, 0)
}

function isoDay(now: Date, deltaDays: number, hour = 10, minute = 0): string {
  return dayAt(now, deltaDays, hour, minute).toISOString()
}

function dateOffset(now: Date, deltaDays: number): string {
  return dateKeyOf(dayAt(now, deltaDays))
}

function isoTodayEarlier(now: Date, fraction: number): string {
  const start = new Date(now.getFullYear(), now.getMonth(), now.getDate(), 0, 0, 0, 0)
  const elapsed = Math.max(0, now.getTime() - start.getTime())
  return new Date(start.getTime() + elapsed * fraction).toISOString()
}

/** A date inside the current or a previous calendar month, never in the future. */
function monthDay(now: Date, monthOffset: number, day: number, hour = 10): string {
  const base = new Date(now.getFullYear(), now.getMonth() + monthOffset, 1, hour, 0, 0, 0)
  const lastDay = new Date(base.getFullYear(), base.getMonth() + 1, 0).getDate()
  let chosen = Math.min(day, lastDay)
  if (monthOffset === 0) {
    chosen = Math.min(chosen, now.getDate())
  }
  base.setDate(Math.max(1, chosen))
  return base.toISOString()
}

export function monthKey(date: Date): string {
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}`
}

export type DemoAdminExtras = {
  account: AdminAccount
  conversations: AdminConversation[]
  messages: Record<string, AdminMessage[]>
}

export type DemoState = {
  counter: number
  user: AuthUser
  conversations: Conversation[]
  reminders: Reminder[]
  memories: Memory[]
  threads: ThreadDetail[]
  businesses: Business[]
  calls: CallRecord[]
  ledger: LedgerEntry[]
  payments: PaymentEntry[]
  specs: AppSpec[]
  research: ResearchNote[]
  notes: PersonalNote[]
  goals: Goal[]
  partners: Partner[]
  interactions: PartnerInteraction[]
  websites: Website[]
  builtSites: BuiltSite[]
  emails: EmailItem[]
  emailSettings: EmailAccountSettings
  routerMode: RoutingMode
  keys: RouterKey[]
  customProviders: RouterKey[]
  grab: RouterGrabState
  adminExtras: DemoAdminExtras[]
  fixProposals: FixProposal[]
  clientAddons: ClientAddonsOverview
  clientAddonsVoice: VoiceReceptionistOverview
  clientReels: ReelsOverview
}

const MAYA: ThreadMember = {
  id: 'user-maya',
  display_name: 'Maya Chen',
  email: 'maya@example.com',
}
const JORDAN: ThreadMember = {
  id: 'user-jordan',
  display_name: 'Jordan Lee',
  email: 'jordan@example.com',
}
const PRIYA: ThreadMember = {
  id: 'user-priya',
  display_name: 'Priya Shah',
  email: 'priya@example.com',
}
const THEO: ThreadMember = {
  id: 'user-theo',
  display_name: 'Theo Martins',
  email: 'theo@example.com',
}
const AVA: ThreadMember = {
  id: 'user-ava',
  display_name: 'Ava Brooks',
  email: 'ava@example.com',
}
const SAM: ThreadMember = {
  id: 'user-sam',
  display_name: 'Sam Rivera',
  email: 'sam@example.com',
}

function member(
  person: ThreadMember,
  role: 'owner' | 'member',
  joinedAt: string,
): ThreadMember {
  return { ...person, role, joined_at: joinedAt }
}

function chatMessage(
  id: number,
  role: 'user' | 'assistant',
  content: string,
  createdAt: string,
  source: 'model' | 'reminder' = 'model',
): ChatMessage {
  return {
    id,
    role,
    content,
    source: role === 'user' ? null : source,
    unread: false,
    reminder_due_at: null,
    created_at: createdAt,
  }
}

function threadMessage(
  id: number,
  author: ThreadMember,
  body: string,
  createdAt: string,
): ThreadMessage {
  return {
    id,
    author_id: author.id,
    author_name: author.display_name,
    body,
    created_at: createdAt,
  }
}

function seedConversations(now: Date): Conversation[] {
  return [
    {
      id: 'conv-1',
      title: 'Wholesale pricing for the roastery',
      created_at: isoDay(now, -3, 9, 12),
      updated_at: isoDay(now, -1, 16, 40),
      messages: [
        chatMessage(
          1,
          'user',
          'Willow & Stone asked for a wholesale price on the 12 oz bags. Can you help me work out a margin that still leaves room for the roastery?',
          isoDay(now, -3, 9, 12),
        ),
        chatMessage(
          2,
          'assistant',
          'Start with your cost per bag: beans, bag, label and labour. A 2.2× markup on cost keeps a healthy margin; at a $4.10 cost that puts wholesale near $9.00 and retail near $17.00. Offer a 10% case discount above 48 bags.',
          isoDay(now, -3, 9, 13),
        ),
        chatMessage(
          3,
          'user',
          'That works. What should I put in the follow-up email?',
          isoDay(now, -2, 10, 5),
        ),
        chatMessage(
          4,
          'assistant',
          'Keep it short: thank them for the tasting, quote $9.00 per bag for orders of 24 or more, and suggest a Friday reply so you can book the first roast.',
          isoDay(now, -2, 10, 6),
        ),
        chatMessage(
          5,
          'user',
          'Remind me tomorrow at 9 to follow up with Willow & Stone.',
          isoDay(now, -1, 16, 38),
        ),
        chatMessage(
          6,
          'assistant',
          'I will remind you tomorrow at 9:00 to follow up with Willow & Stone about the wholesale quote.',
          isoDay(now, -1, 16, 40),
          'reminder',
        ),
      ],
    },
    {
      id: 'conv-2',
      title: 'Launch week checklist',
      created_at: isoDay(now, -6, 8, 30),
      updated_at: isoDay(now, -2, 15, 10),
      messages: [
        chatMessage(
          7,
          'user',
          'Help me plan launch week for the spring packaging refresh. What should go out each day?',
          isoDay(now, -6, 8, 30),
        ),
        chatMessage(
          8,
          'assistant',
          'Monday: final page copy and packaging photos. Tuesday: client preview and proof check. Wednesday: schedule the announcement email. Thursday: publish the page and update the wholesale sheet. Friday: follow up with the three warmest leads.',
          isoDay(now, -6, 8, 31),
        ),
        chatMessage(
          9,
          'user',
          'Move the client preview to Thursday afternoon. Print samples arrive Thursday morning.',
          isoDay(now, -4, 11, 20),
        ),
        chatMessage(
          10,
          'assistant',
          'Moved. The preview is Thursday at 4pm, with a Friday 10am feedback cut-off before the announcement goes out.',
          isoDay(now, -4, 11, 21),
        ),
        chatMessage(
          11,
          'user',
          'Great — add a reminder to review the checklist with Jordan next week.',
          isoDay(now, -2, 15, 10),
        ),
      ],
    },
    {
      id: 'conv-3',
      title: 'Follow-ups from the bike shop calls',
      created_at: isoDay(now, -1, 9, 15),
      updated_at: isoDay(now, -1, 9, 42),
      messages: [
        chatMessage(
          12,
          'user',
          'Summarise where things stand with Northside Bike Works after today’s calls.',
          isoDay(now, -1, 9, 15),
        ),
        chatMessage(
          13,
          'assistant',
          'Two calls, no answer yet. The owner was on a ride during the first call, and the shop line rang out today. Try again after 2pm and mention the spring event page.',
          isoDay(now, -1, 9, 16),
        ),
        chatMessage(
          14,
          'user',
          'Draft a short voicemail script for the next try.',
          isoDay(now, -1, 9, 40),
        ),
        chatMessage(
          15,
          'assistant',
          '“Hi, this is Maya from Cedar House Studio. I’m following up about a simple event page for your spring sale. I’ll try again after 2pm, or reply to my email and I’ll send a one-page outline.”',
          isoDay(now, -1, 9, 42),
        ),
      ],
    },
    {
      id: 'conv-4',
      title: 'Studio capacity plan',
      created_at: isoDay(now, -9, 13, 0),
      updated_at: isoDay(now, -5, 16, 25),
      messages: [
        chatMessage(
          16,
          'user',
          'I have two retainer slots open next month. How should I split the studio time?',
          isoDay(now, -9, 13, 0),
        ),
        chatMessage(
          17,
          'assistant',
          'Keep two days a week for retainers and two for project work. Reserve Friday afternoons for production and invoicing so client calls do not spill into the weekend.',
          isoDay(now, -9, 13, 1),
        ),
        chatMessage(
          18,
          'user',
          'Who should take the first discovery calls?',
          isoDay(now, -5, 16, 24),
        ),
        chatMessage(
          19,
          'assistant',
          'Jordan can take up to four discovery calls a week on Tuesdays and Thursdays. Send qualified leads to Priya for design scoping before they reach you.',
          isoDay(now, -5, 16, 25),
        ),
      ],
    },
  ].sort((a, b) => b.updated_at.localeCompare(a.updated_at))
}

function seedReminders(now: Date): Reminder[] {
  return [
    {
      id: 1,
      conversation_id: 'conv-1',
      text: 'Follow up with Willow & Stone about the wholesale quote',
      due_at: dayAt(now, 0, 17, 0).toISOString(),
      timezone: 'America/Toronto',
      created_at: isoDay(now, -1, 16, 40),
    },
    {
      id: 2,
      conversation_id: 'conv-2',
      text: 'Send the Q1 invoice to Harbor Light Dental',
      due_at: dayAt(now, 1, 9, 0).toISOString(),
      timezone: 'America/Toronto',
      created_at: isoDay(now, -2, 15, 12),
    },
    {
      id: 3,
      conversation_id: 'conv-3',
      text: 'Call Summit Outdoor about the spring order',
      due_at: dayAt(now, 2, 11, 30).toISOString(),
      timezone: 'America/Toronto',
      created_at: isoDay(now, -1, 9, 45),
    },
    {
      id: 4,
      conversation_id: 'conv-2',
      text: 'Review the launch checklist with Jordan',
      due_at: dayAt(now, 4, 15, 0).toISOString(),
      timezone: 'America/Toronto',
      created_at: isoDay(now, -2, 15, 15),
    },
  ]
}

function seedMemories(now: Date): Memory[] {
  const rows: [number, string, number][] = [
    [1, 'Maya runs Cedar House Studio, a small brand and web studio.', -62],
    [2, 'Willow & Stone Coffee is a wholesale coffee client.', -18],
    [3, 'Invoices go out in USD through Stripe.', -30],
    [4, 'Jordan Lee handles client calls on Tuesdays and Thursdays.', -14],
    [5, 'The preferred meeting time is 10:00 local time.', -7],
  ]
  return rows.map(([id, fact, days]) => ({
    id,
    fact,
    created_at: isoDay(now, days, 9, 0),
    updated_at: isoDay(now, days, 9, 0),
  }))
}

function seedThreads(now: Date): ThreadDetail[] {
  const launchMessages: ThreadMessage[] = [
    threadMessage(
      1,
      JORDAN,
      'Morning all — the spring launch page copy is in the shared doc.',
      isoDay(now, -2, 9, 30),
    ),
    threadMessage(
      2,
      PRIYA,
      'I tightened the hero section and added the new packaging shots.',
      isoDay(now, -2, 10, 15),
    ),
    threadMessage(
      3,
      MAYA,
      'Looks sharp. I will wire the contact form this afternoon.',
      isoDay(now, -2, 11, 0),
    ),
    threadMessage(
      4,
      THEO,
      'Print samples for the coffee bags arrive Thursday.',
      isoDay(now, -1, 9, 20),
    ),
    threadMessage(
      5,
      AVA,
      'The wholesale price sheet is ready for a final read.',
      isoDay(now, -1, 14, 5),
    ),
    threadMessage(
      6,
      JORDAN,
      'I will send the client preview at 4pm once Maya signs off.',
      isoDay(now, -1, 15, 30),
    ),
    threadMessage(
      7,
      MAYA,
      'Signed off on the layout. Go ahead.',
      isoDay(now, -1, 16, 10),
    ),
    threadMessage(
      8,
      PRIYA,
      'Preview link is live — feedback by Friday please.',
      isoDay(now, -1, 16, 45),
    ),
  ]

  const deliveryMessages: ThreadMessage[] = [
    threadMessage(
      9,
      JORDAN,
      'Harbor Light Dental approved the homepage refresh.',
      isoDay(now, -3, 10, 0),
    ),
    threadMessage(
      10,
      PRIYA,
      'Sending the revised style tile this morning.',
      isoDay(now, -3, 11, 10),
    ),
    threadMessage(
      11,
      SAM,
      'Bluebird Florist wants the shop page before Mother’s Day.',
      isoDay(now, -2, 9, 15),
    ),
    threadMessage(
      12,
      MAYA,
      'I can start their product grid on Monday.',
      isoDay(now, -2, 10, 0),
    ),
    threadMessage(
      13,
      JORDAN,
      'Adding it to the delivery board now.',
      isoDay(now, -1, 13, 20),
    ),
    threadMessage(
      14,
      SAM,
      'Thanks — will confirm the deposit when it lands.',
      isoDay(now, -1, 15, 0),
    ),
  ]

  const designMessages: ThreadMessage[] = [
    threadMessage(
      15,
      PRIYA,
      'The new type scale reads much better on mobile.',
      isoDay(now, -6, 11, 0),
    ),
    threadMessage(
      16,
      AVA,
      'Agreed. The stat cards feel calmer too.',
      isoDay(now, -6, 11, 25),
    ),
    threadMessage(
      17,
      MAYA,
      'I will keep the teal accent only for primary actions.',
      isoDay(now, -5, 9, 40),
    ),
    threadMessage(
      18,
      THEO,
      'Shared the updated spacing tokens with the team.',
      isoDay(now, -4, 16, 15),
    ),
  ]

  const opsMessages: ThreadMessage[] = [
    threadMessage(
      19,
      THEO,
      'Printer is back online. Test page looks clean.',
      isoDay(now, -2, 13, 0),
    ),
    threadMessage(
      20,
      JORDAN,
      'Booked the courier for Thursday afternoon.',
      isoDay(now, -1, 10, 30),
    ),
    threadMessage(
      21,
      SAM,
      'Coffee order for the studio arrives Friday.',
      isoDay(now, -1, 14, 45),
    ),
  ]

  const directJordan: ThreadMessage[] = [
    threadMessage(
      22,
      MAYA,
      'Hey Jordan — can you take the 10am check-in with Harbor Light on Thursday?',
      isoDay(now, -3, 9, 5),
    ),
    threadMessage(
      23,
      JORDAN,
      'Works for me. I will review their homepage notes before the call.',
      isoDay(now, -3, 9, 20),
    ),
    threadMessage(
      24,
      MAYA,
      'Thanks. The follow-up quote is in the shared doc.',
      isoDay(now, -3, 9, 40),
    ),
    threadMessage(
      25,
      JORDAN,
      'Got it. Want me to mention the spring promotion?',
      isoDay(now, -2, 14, 0),
    ),
    threadMessage(
      26,
      MAYA,
      'Yes — one line is enough.',
      isoDay(now, -1, 16, 50),
    ),
  ]

  const directPriya: ThreadMessage[] = [
    threadMessage(
      27,
      PRIYA,
      'Do you have the final packaging exports?',
      isoDay(now, -4, 11, 0),
    ),
    threadMessage(
      28,
      MAYA,
      'Yes, uploaded to the shared folder.',
      isoDay(now, -4, 11, 20),
    ),
    threadMessage(
      29,
      PRIYA,
      'Perfect. I will send them to print today.',
      isoDay(now, -4, 12, 5),
    ),
    threadMessage(
      30,
      MAYA,
      'Please share the proof when it arrives.',
      isoDay(now, -3, 9, 15),
    ),
  ]

  const directAva: ThreadMessage[] = [
    threadMessage(
      31,
      MAYA,
      'Can you mock up the spring email banner?',
      isoDay(now, -5, 10, 0),
    ),
    threadMessage(
      32,
      AVA,
      'On it — first draft by tomorrow lunch.',
      isoDay(now, -5, 10, 30),
    ),
    threadMessage(
      33,
      AVA,
      'Uploaded two options with different crops.',
      isoDay(now, -4, 13, 0),
    ),
  ]

  const thread = (
    id: string,
    name: string,
    kind: 'direct' | 'shared',
    createdBy: ThreadMember,
    members: ThreadMember[],
    messages: ThreadMessage[],
    unread: number,
    createdDaysAgo: number,
  ): ThreadDetail => ({
    id,
    name,
    kind,
    created_by: createdBy.id,
    created_at: isoDay(now, createdDaysAgo, 9, 0),
    updated_at: messages[messages.length - 1]?.created_at ?? isoDay(now, createdDaysAgo, 9, 0),
    members,
    message_count: messages.length,
    unread_count: unread,
    is_member: members.some((item) => item.id === MAYA.id),
    last_message: messages[messages.length - 1] ?? null,
    messages,
  })

  return [
    thread(
      'th-shared-launch',
      'Spring launch room',
      'shared',
      MAYA,
      [
        member(MAYA, 'owner', isoDay(now, -14)),
        member(JORDAN, 'member', isoDay(now, -14)),
        member(PRIYA, 'member', isoDay(now, -14)),
        member(THEO, 'member', isoDay(now, -12)),
        member(AVA, 'member', isoDay(now, -9)),
      ],
      launchMessages,
      2,
      -14,
    ),
    thread(
      'th-shared-deliveries',
      'Client deliveries',
      'shared',
      JORDAN,
      [
        member(JORDAN, 'owner', isoDay(now, -22)),
        member(MAYA, 'member', isoDay(now, -21)),
        member(PRIYA, 'member', isoDay(now, -18)),
        member(SAM, 'member', isoDay(now, -10)),
      ],
      deliveryMessages,
      0,
      -22,
    ),
    thread(
      'th-shared-design',
      'Design review notes',
      'shared',
      PRIYA,
      [
        member(PRIYA, 'owner', isoDay(now, -16)),
        member(MAYA, 'member', isoDay(now, -16)),
        member(AVA, 'member', isoDay(now, -14)),
        member(THEO, 'member', isoDay(now, -11)),
      ],
      designMessages,
      1,
      -16,
    ),
    thread(
      'th-shared-ops',
      'Studio ops',
      'shared',
      THEO,
      [
        member(THEO, 'owner', isoDay(now, -19)),
        member(JORDAN, 'member', isoDay(now, -19)),
        member(SAM, 'member', isoDay(now, -8)),
      ],
      opsMessages,
      0,
      -19,
    ),
    thread(
      'th-direct-jordan',
      'Maya & Jordan',
      'direct',
      MAYA,
      [member(MAYA, 'owner', isoDay(now, -20)), member(JORDAN, 'member', isoDay(now, -20))],
      directJordan,
      1,
      -20,
    ),
    thread(
      'th-direct-priya',
      'Maya & Priya',
      'direct',
      PRIYA,
      [member(PRIYA, 'owner', isoDay(now, -25)), member(MAYA, 'member', isoDay(now, -25))],
      directPriya,
      0,
      -25,
    ),
    thread(
      'th-direct-ava',
      'Maya & Ava',
      'direct',
      MAYA,
      [member(MAYA, 'owner', isoDay(now, -12)), member(AVA, 'member', isoDay(now, -12))],
      directAva,
      0,
      -12,
    ),
  ]
}

function seedBusinesses(now: Date): Business[] {
  const base: Array<{
    id: string
    name: string
    phone: string | null
    category: string | null
    website: string | null
    createdDaysAgo: number
  }> = [
    {
      id: 'biz-1',
      name: 'Willow & Stone Coffee',
      phone: '+1 503-555-0142',
      category: 'Coffee roastery',
      website: 'https://willowandstone.example',
      createdDaysAgo: 18,
    },
    {
      id: 'biz-2',
      name: 'Harbor Light Dental',
      phone: '+1 503-555-0187',
      category: 'Dental clinic',
      website: 'https://harborlightdental.example',
      createdDaysAgo: 17,
    },
    {
      id: 'biz-3',
      name: 'Northside Bike Works',
      phone: '+1 503-555-0119',
      category: 'Bike shop',
      website: 'https://northsidebikes.example',
      createdDaysAgo: 16,
    },
    {
      id: 'biz-4',
      name: 'Cedar House Studio',
      phone: '+1 503-555-0104',
      category: 'Design studio',
      website: 'https://cedarhouse.example',
      createdDaysAgo: 15,
    },
    {
      id: 'biz-5',
      name: 'Aster Yoga',
      phone: '+1 503-555-0163',
      category: 'Yoga studio',
      website: 'https://asteryoga.example',
      createdDaysAgo: 14,
    },
    {
      id: 'biz-6',
      name: 'Bluebird Florist',
      phone: '+1 503-555-0128',
      category: 'Florist',
      website: 'https://bluebirdflorist.example',
      createdDaysAgo: 13,
    },
    {
      id: 'biz-7',
      name: 'Elm Street Bakery',
      phone: '+1 503-555-0175',
      category: 'Bakery',
      website: 'https://elmstreetbakery.example',
      createdDaysAgo: 12,
    },
    {
      id: 'biz-8',
      name: 'Summit Outdoor Co.',
      phone: '+1 503-555-0191',
      category: 'Outdoor retail',
      website: 'https://summitoutdoor.example',
      createdDaysAgo: 11,
    },
    {
      id: 'biz-9',
      name: 'Maple Roofing',
      phone: '+1 503-555-0156',
      category: 'Roofing',
      website: null,
      createdDaysAgo: 8,
    },
    {
      id: 'biz-10',
      name: 'Juniper Barbers',
      phone: '+1 503-555-0134',
      category: 'Barber shop',
      website: null,
      createdDaysAgo: 6,
    },
    {
      id: 'biz-11',
      name: 'Copper Kettle Bistro',
      phone: '+1 503-555-0108',
      category: 'Restaurant',
      website: null,
      createdDaysAgo: 4,
    },
    {
      id: 'biz-12',
      name: 'Riverbend Books',
      phone: '+1 503-555-0199',
      category: 'Bookstore',
      website: 'https://riverbendbooks.example',
      createdDaysAgo: 2,
    },
  ]
  return base.map((row) => ({
    id: row.id,
    name: row.name,
    phone: row.phone,
    category: row.category,
    website: row.website,
    status: 'found',
    created_at: isoDay(now, -row.createdDaysAgo, 9, 0),
    updated_at: isoDay(now, -row.createdDaysAgo, 9, 0),
    call_count: 0,
    last_call_at: null,
    last_outcome: null,
  }))
}

function seedCalls(now: Date): CallRecord[] {
  const rows: Array<{
    id: number
    business_id: string
    business_name: string
    caller: string
    outcome: CallOutcome
    notes: string | null
    follow_up: string | null
    created_at: string
  }> = [
    {
      id: 21,
      business_id: 'biz-1',
      business_name: 'Willow & Stone Coffee',
      caller: 'Maya Chen',
      outcome: 'interested',
      notes: 'Asked for a wholesale quote on 12 oz bags; wants a Friday reply.',
      follow_up: dateOffset(now, 0),
      created_at: isoTodayEarlier(now, 0.8),
    },
    {
      id: 22,
      business_id: 'biz-7',
      business_name: 'Elm Street Bakery',
      caller: 'Maya Chen',
      outcome: 'connected',
      notes: 'Owner interested in a new ordering page after Easter.',
      follow_up: dateOffset(now, 3),
      created_at: isoTodayEarlier(now, 0.5),
    },
    {
      id: 23,
      business_id: 'biz-3',
      business_name: 'Northside Bike Works',
      caller: 'Jordan Lee',
      outcome: 'no_answer',
      notes: 'No answer — try the shop line after 2pm.',
      follow_up: dateOffset(now, 0),
      created_at: isoTodayEarlier(now, 0.22),
    },
    {
      id: 20,
      business_id: 'biz-2',
      business_name: 'Harbor Light Dental',
      caller: 'Maya Chen',
      outcome: 'interested',
      notes: 'Dr. Patel wants a homepage refresh and a booking link.',
      follow_up: dateOffset(now, -1),
      created_at: isoDay(now, -1, 15, 0),
    },
    {
      id: 19,
      business_id: 'biz-8',
      business_name: 'Summit Outdoor Co.',
      caller: 'Priya Shah',
      outcome: 'callback',
      notes: 'Buyer asked for a call back about the spring order.',
      follow_up: dateOffset(now, 0),
      created_at: isoDay(now, -1, 11, 0),
    },
    {
      id: 18,
      business_id: 'biz-4',
      business_name: 'Cedar House Studio',
      caller: 'Maya Chen',
      outcome: 'connected',
      notes: 'Internal studio check-in — retainer schedule confirmed.',
      follow_up: null,
      created_at: isoDay(now, -1, 9, 0),
    },
    {
      id: 17,
      business_id: 'biz-5',
      business_name: 'Aster Yoga',
      caller: 'Maya Chen',
      outcome: 'interested',
      notes: 'Wants a class schedule page and a newsletter signup.',
      follow_up: dateOffset(now, 5),
      created_at: isoDay(now, -3, 14, 0),
    },
    {
      id: 16,
      business_id: 'biz-6',
      business_name: 'Bluebird Florist',
      caller: 'Priya Shah',
      outcome: 'interested',
      notes: 'Asked about a product grid before Mother’s Day.',
      follow_up: dateOffset(now, 4),
      created_at: isoDay(now, -3, 11, 0),
    },
    {
      id: 15,
      business_id: 'biz-10',
      business_name: 'Juniper Barbers',
      caller: 'Maya Chen',
      outcome: 'not_interested',
      notes: 'Has a booking site already and is happy with it.',
      follow_up: null,
      created_at: isoDay(now, -4, 14, 0),
    },
    {
      id: 14,
      business_id: 'biz-9',
      business_name: 'Maple Roofing',
      caller: 'Jordan Lee',
      outcome: 'no_answer',
      notes: 'Left a voicemail with the office.',
      follow_up: dateOffset(now, -1),
      created_at: isoDay(now, -4, 10, 0),
    },
    {
      id: 13,
      business_id: 'biz-11',
      business_name: 'Copper Kettle Bistro',
      caller: 'Maya Chen',
      outcome: 'connected',
      notes: 'Owner asked for menu photography pricing.',
      follow_up: null,
      created_at: isoDay(now, -5, 15, 0),
    },
    {
      id: 12,
      business_id: 'biz-12',
      business_name: 'Riverbend Books',
      caller: 'Priya Shah',
      outcome: 'interested',
      notes: 'Wants an events page for author nights.',
      follow_up: dateOffset(now, 6),
      created_at: isoDay(now, -5, 11, 0),
    },
    {
      id: 11,
      business_id: 'biz-1',
      business_name: 'Willow & Stone Coffee',
      caller: 'Maya Chen',
      outcome: 'connected',
      notes: 'First call. Tasting booked for Tuesday.',
      follow_up: dateOffset(now, -2),
      created_at: isoDay(now, -8, 11, 0),
    },
    {
      id: 10,
      business_id: 'biz-2',
      business_name: 'Harbor Light Dental',
      caller: 'Maya Chen',
      outcome: 'connected',
      notes: 'Intro call with the office manager.',
      follow_up: dateOffset(now, -7),
      created_at: isoDay(now, -10, 11, 0),
    },
    {
      id: 9,
      business_id: 'biz-3',
      business_name: 'Northside Bike Works',
      caller: 'Jordan Lee',
      outcome: 'callback',
      notes: 'Owner was on a ride; call back next week.',
      follow_up: dateOffset(now, -5),
      created_at: isoDay(now, -9, 14, 0),
    },
    {
      id: 8,
      business_id: 'biz-8',
      business_name: 'Summit Outdoor Co.',
      caller: 'Priya Shah',
      outcome: 'connected',
      notes: 'Introduced the studio and sent the portfolio link.',
      follow_up: dateOffset(now, -5),
      created_at: isoDay(now, -9, 10, 0),
    },
    {
      id: 7,
      business_id: 'biz-5',
      business_name: 'Aster Yoga',
      caller: 'Maya Chen',
      outcome: 'connected',
      notes: 'Front desk shared the owner’s email.',
      follow_up: dateOffset(now, -4),
      created_at: isoDay(now, -8, 15, 0),
    },
    {
      id: 6,
      business_id: 'biz-6',
      business_name: 'Bluebird Florist',
      caller: 'Priya Shah',
      outcome: 'no_answer',
      notes: 'Shop closed for a delivery run.',
      follow_up: dateOffset(now, -3),
      created_at: isoDay(now, -7, 11, 0),
    },
    {
      id: 5,
      business_id: 'biz-4',
      business_name: 'Cedar House Studio',
      caller: 'Maya Chen',
      outcome: 'connected',
      notes: 'Quarterly planning call.',
      follow_up: null,
      created_at: isoDay(now, -7, 9, 0),
    },
    {
      id: 4,
      business_id: 'biz-9',
      business_name: 'Maple Roofing',
      caller: 'Jordan Lee',
      outcome: 'connected',
      notes: 'Office manager asked for an email.',
      follow_up: dateOffset(now, -4),
      created_at: isoDay(now, -8, 9, 0),
    },
    {
      id: 3,
      business_id: 'biz-10',
      business_name: 'Juniper Barbers',
      caller: 'Maya Chen',
      outcome: 'connected',
      notes: 'Owner has five chairs and a simple site.',
      follow_up: dateOffset(now, -2),
      created_at: isoDay(now, -6, 13, 0),
    },
    {
      id: 2,
      business_id: 'biz-11',
      business_name: 'Copper Kettle Bistro',
      caller: 'Maya Chen',
      outcome: 'no_answer',
      notes: 'Voicemail left.',
      follow_up: dateOffset(now, -1),
      created_at: isoDay(now, -5, 9, 0),
    },
    {
      id: 1,
      business_id: 'biz-12',
      business_name: 'Riverbend Books',
      caller: 'Priya Shah',
      outcome: 'connected',
      notes: 'Spoke with the events coordinator.',
      follow_up: dateOffset(now, -1),
      created_at: isoDay(now, -6, 9, 0),
    },
  ]
  return rows.sort((a, b) => b.created_at.localeCompare(a.created_at))
}

const OUTCOME_STATUS: Record<CallOutcome, string> = {
  connected: 'called',
  no_answer: 'follow_up',
  callback: 'follow_up',
  interested: 'interested',
  not_interested: 'declined',
}

export function recomputeBusinesses(businesses: Business[], calls: CallRecord[]): Business[] {
  return businesses.map((business) => {
    const own = calls
      .filter((call) => call.business_id === business.id)
      .sort((a, b) => b.created_at.localeCompare(a.created_at))
    const latest = own[0]
    return {
      ...business,
      call_count: own.length,
      last_call_at: latest?.created_at ?? null,
      last_outcome: latest?.outcome ?? null,
      status: latest ? OUTCOME_STATUS[latest.outcome] : 'found',
      updated_at: latest?.created_at ?? business.updated_at,
    }
  })
}

export function computeFollowUps(
  businesses: Business[],
  calls: CallRecord[],
  today: string,
): FollowUp[] {
  const rows: FollowUp[] = []
  for (const business of businesses) {
    const latest = calls
      .filter((call) => call.business_id === business.id)
      .sort((a, b) => b.created_at.localeCompare(a.created_at))[0]
    if (!latest?.follow_up || latest.follow_up > today || latest.outcome === 'not_interested') {
      continue
    }
    rows.push({
      business_id: business.id,
      business_name: business.name,
      caller: latest.caller,
      outcome: latest.outcome,
      follow_up: latest.follow_up,
    })
  }
  return rows.sort((a, b) => a.follow_up.localeCompare(b.follow_up))
}

export function computeCallSummary(
  businesses: Business[],
  calls: CallRecord[],
  today: string,
): CallSummary {
  const callsToday = calls.filter(
    (call) => dateKeyOf(new Date(call.created_at)) === today,
  )
  return {
    calls_today: callsToday.length,
    follow_ups_due: computeFollowUps(businesses, calls, today).length,
    interested: businesses.filter((business) => business.status === 'interested').length,
    no_answer: callsToday.filter((call) => call.outcome === 'no_answer').length,
    total_calls: calls.length,
    total_businesses: businesses.length,
  }
}

function seedLedger(now: Date): LedgerEntry[] {
  const rows: Array<{
    id: string
    monthOffset: number
    day: number
    label: string
    amount_cents: number
    kind: 'revenue' | 'cost'
    note: string | null
  }> = [
    { id: 'ledger-1', monthOffset: 0, day: 1, label: 'Studio rent', amount_cents: 85000, kind: 'cost', note: 'Monthly studio space' },
    { id: 'ledger-2', monthOffset: 0, day: 2, label: 'Willow & Stone — brand sprint', amount_cents: 420000, kind: 'revenue', note: 'Packaging and launch page' },
    { id: 'ledger-3', monthOffset: 0, day: 3, label: 'Adobe Creative Cloud', amount_cents: 5999, kind: 'cost', note: 'Design tools' },
    { id: 'ledger-4', monthOffset: 0, day: 6, label: 'Harbor Light Dental — website deposit', amount_cents: 180000, kind: 'revenue', note: '50% deposit' },
    { id: 'ledger-5', monthOffset: 0, day: 7, label: 'Contract illustrator — packaging', amount_cents: 65000, kind: 'cost', note: 'Coffee bag artwork' },
    { id: 'ledger-6', monthOffset: 0, day: 9, label: 'Figma & Notion', amount_cents: 3600, kind: 'cost', note: null },
    { id: 'ledger-7', monthOffset: 0, day: 10, label: 'Bluebird Florist — product grid', amount_cents: 95000, kind: 'revenue', note: 'Shop page build' },
    { id: 'ledger-8', monthOffset: 0, day: 11, label: 'Print samples — coffee bags', amount_cents: 18400, kind: 'cost', note: null },
    { id: 'ledger-9', monthOffset: 0, day: 13, label: 'Northside Bike Works — spring campaign', amount_cents: 140000, kind: 'revenue', note: null },
    { id: 'ledger-10', monthOffset: 0, day: 15, label: 'Aster Yoga — landing page', amount_cents: 120000, kind: 'revenue', note: 'Schedule and signup' },
    { id: 'ledger-11', monthOffset: -1, day: 1, label: 'Studio rent', amount_cents: 85000, kind: 'cost', note: null },
    { id: 'ledger-12', monthOffset: -1, day: 3, label: 'Summit Outdoor Co. — ecommerce refresh', amount_cents: 310000, kind: 'revenue', note: null },
    { id: 'ledger-13', monthOffset: -1, day: 5, label: 'Contract developer — launch support', amount_cents: 95000, kind: 'cost', note: null },
    { id: 'ledger-14', monthOffset: -1, day: 12, label: 'Cedar House Studio — retainer', amount_cents: 150000, kind: 'revenue', note: null },
    { id: 'ledger-15', monthOffset: -1, day: 14, label: 'Software & hosting', amount_cents: 14200, kind: 'cost', note: null },
    { id: 'ledger-16', monthOffset: -1, day: 18, label: 'Photography — product shoot', amount_cents: 48000, kind: 'cost', note: null },
    { id: 'ledger-17', monthOffset: -1, day: 20, label: 'Elm Street Bakery — ordering page', amount_cents: 85000, kind: 'revenue', note: null },
    { id: 'ledger-18', monthOffset: -1, day: 24, label: 'Willow & Stone — packaging design', amount_cents: 220000, kind: 'revenue', note: null },
    { id: 'ledger-19', monthOffset: -1, day: 27, label: 'Harbor Light Dental — brand audit', amount_cents: 90000, kind: 'revenue', note: null },
    { id: 'ledger-20', monthOffset: -2, day: 1, label: 'Studio rent', amount_cents: 85000, kind: 'cost', note: null },
    { id: 'ledger-21', monthOffset: -2, day: 4, label: 'Maple Roofing — landing page', amount_cents: 110000, kind: 'revenue', note: null },
    { id: 'ledger-22', monthOffset: -2, day: 10, label: 'Software & hosting', amount_cents: 13800, kind: 'cost', note: null },
    { id: 'ledger-23', monthOffset: -2, day: 11, label: 'Copper Kettle Bistro — menu design', amount_cents: 72000, kind: 'revenue', note: null },
    { id: 'ledger-24', monthOffset: -2, day: 16, label: 'Contract copywriter', amount_cents: 32000, kind: 'cost', note: null },
    { id: 'ledger-25', monthOffset: -2, day: 17, label: 'Riverbend Books — events page', amount_cents: 68000, kind: 'revenue', note: null },
    { id: 'ledger-26', monthOffset: -2, day: 23, label: 'Juniper Barbers — booking page', amount_cents: 54000, kind: 'revenue', note: null },
    { id: 'ledger-27', monthOffset: -2, day: 26, label: 'Aster Yoga — class schedule', amount_cents: 88000, kind: 'revenue', note: null },
    { id: 'ledger-28', monthOffset: -2, day: 28, label: 'Studio internet', amount_cents: 6500, kind: 'cost', note: null },
  ]
  return rows
    .map((row) => {
      const stamp = monthDay(now, row.monthOffset, row.day, 10)
      return {
        id: row.id,
        entry_date: dateKeyOf(new Date(stamp)),
        label: row.label,
        amount_cents: row.amount_cents,
        kind: row.kind,
        note: row.note,
        created_at: stamp,
        updated_at: stamp,
      }
    })
    .sort((a, b) => b.entry_date.localeCompare(a.entry_date))
}

function monthRange(now: Date): string[] {
  return [0, -1, -2].map((offset) =>
    monthKey(new Date(now.getFullYear(), now.getMonth() + offset, 1)),
  )
}

export function computeLedgerSummary(entries: LedgerEntry[], now: Date, month?: string): LedgerSummary {
  const monthKeys = monthRange(now)
  if (month && !monthKeys.includes(month)) {
    monthKeys[0] = month
  }
  const months: LedgerMonth[] = monthKeys.map((key) => {
    const inMonth = entries.filter((entry) => entry.entry_date.slice(0, 7) === key)
    const revenue = inMonth
      .filter((entry) => entry.kind === 'revenue')
      .reduce((total, entry) => total + entry.amount_cents, 0)
    const cost = inMonth
      .filter((entry) => entry.kind === 'cost')
      .reduce((total, entry) => total + entry.amount_cents, 0)
    return {
      month: key,
      revenue_cents: revenue,
      cost_cents: cost,
      net_cents: revenue - cost,
      entry_count: inMonth.length,
    }
  })
  const current = month ? months[0] : (months.find((item) => item.month === monthKey(now)) ?? months[0])
  const ordered = [current, ...months.filter((item) => item.month !== current.month)]
  return { current_month: current.month, current, months: ordered }
}

function seedPayments(now: Date): PaymentEntry[] {
  const rows: Array<{
    id: string
    monthOffset: number
    day: number
    counterparty: string
    direction: 'in' | 'out'
    amount_cents: number
    currency: string
    status: 'pending' | 'paid' | 'failed'
  }> = [
    { id: 'pay-1', monthOffset: 0, day: 1, counterparty: 'Studio rent — Cedar House', direction: 'out', amount_cents: 85000, currency: 'USD', status: 'paid' },
    { id: 'pay-2', monthOffset: 0, day: 2, counterparty: 'Willow & Stone Coffee', direction: 'in', amount_cents: 420000, currency: 'USD', status: 'paid' },
    { id: 'pay-3', monthOffset: 0, day: 3, counterparty: 'Adobe Creative Cloud', direction: 'out', amount_cents: 5999, currency: 'USD', status: 'paid' },
    { id: 'pay-4', monthOffset: 0, day: 4, counterparty: 'Atelier Nord — brand kit', direction: 'in', amount_cents: 65000, currency: 'EUR', status: 'paid' },
    { id: 'pay-5', monthOffset: 0, day: 5, counterparty: 'Courier — print delivery', direction: 'out', amount_cents: 22000, currency: 'USD', status: 'failed' },
    { id: 'pay-6', monthOffset: 0, day: 6, counterparty: 'Harbor Light Dental', direction: 'in', amount_cents: 180000, currency: 'USD', status: 'paid' },
    { id: 'pay-7', monthOffset: 0, day: 7, counterparty: 'Contract illustrator', direction: 'out', amount_cents: 65000, currency: 'USD', status: 'paid' },
    { id: 'pay-8', monthOffset: 0, day: 8, counterparty: 'Maple Roofing', direction: 'in', amount_cents: 90000, currency: 'USD', status: 'failed' },
    { id: 'pay-9', monthOffset: 0, day: 9, counterparty: 'Figma & Notion', direction: 'out', amount_cents: 3600, currency: 'USD', status: 'paid' },
    { id: 'pay-10', monthOffset: 0, day: 9, counterparty: 'Stock photography — EU', direction: 'out', amount_cents: 12000, currency: 'EUR', status: 'paid' },
    { id: 'pay-11', monthOffset: 0, day: 10, counterparty: 'Bluebird Florist', direction: 'in', amount_cents: 95000, currency: 'USD', status: 'paid' },
    { id: 'pay-12', monthOffset: 0, day: 11, counterparty: 'Print samples — coffee bags', direction: 'out', amount_cents: 18400, currency: 'USD', status: 'paid' },
    { id: 'pay-13', monthOffset: 0, day: 12, counterparty: 'Photography — product shoot', direction: 'out', amount_cents: 48000, currency: 'USD', status: 'pending' },
    { id: 'pay-14', monthOffset: 0, day: 13, counterparty: 'Northside Bike Works', direction: 'in', amount_cents: 140000, currency: 'USD', status: 'paid' },
    { id: 'pay-15', monthOffset: 0, day: 13, counterparty: 'Maison Verte — consultation', direction: 'in', amount_cents: 30000, currency: 'EUR', status: 'pending' },
    { id: 'pay-16', monthOffset: 0, day: 14, counterparty: 'Elm Street Bakery', direction: 'in', amount_cents: 85000, currency: 'USD', status: 'pending' },
    { id: 'pay-17', monthOffset: 0, day: 15, counterparty: 'Aster Yoga', direction: 'in', amount_cents: 120000, currency: 'USD', status: 'paid' },
    { id: 'pay-18', monthOffset: -1, day: 1, counterparty: 'Studio rent — Cedar House', direction: 'out', amount_cents: 85000, currency: 'USD', status: 'paid' },
    { id: 'pay-19', monthOffset: -1, day: 3, counterparty: 'Summit Outdoor Co.', direction: 'in', amount_cents: 310000, currency: 'USD', status: 'paid' },
    { id: 'pay-20', monthOffset: -1, day: 5, counterparty: 'Contract developer', direction: 'out', amount_cents: 95000, currency: 'USD', status: 'paid' },
    { id: 'pay-21', monthOffset: -1, day: 12, counterparty: 'Cedar House Studio retainer', direction: 'in', amount_cents: 150000, currency: 'USD', status: 'paid' },
    { id: 'pay-22', monthOffset: -1, day: 18, counterparty: 'Photography — product shoot', direction: 'out', amount_cents: 48000, currency: 'USD', status: 'paid' },
    { id: 'pay-23', monthOffset: -1, day: 26, counterparty: 'Aster Yoga', direction: 'in', amount_cents: 88000, currency: 'USD', status: 'paid' },
    { id: 'pay-24', monthOffset: -1, day: 27, counterparty: 'Harbor Light Dental', direction: 'in', amount_cents: 90000, currency: 'USD', status: 'paid' },
  ]
  return rows
    .map((row) => {
      const stamp = monthDay(now, row.monthOffset, row.day, 10)
      return {
        id: row.id,
        entry_date: dateKeyOf(new Date(stamp)),
        counterparty: row.counterparty,
        direction: row.direction,
        amount_cents: row.amount_cents,
        currency: row.currency,
        status: row.status,
        created_at: stamp,
        updated_at: stamp,
      }
    })
    .sort((a, b) => b.entry_date.localeCompare(a.entry_date))
}

export function computePaymentSummary(
  payments: PaymentEntry[],
  now: Date,
  month?: string,
): PaymentSummary {
  const currentMonth = month || monthKey(now)
  const paid = payments.filter(
    (payment) => payment.status === 'paid' && payment.entry_date.slice(0, 7) === currentMonth,
  )
  const byCurrency = new Map<string, PaymentMonthTotal>()
  for (const payment of paid) {
    const total = byCurrency.get(payment.currency) ?? {
      currency: payment.currency,
      in_cents: 0,
      out_cents: 0,
      net_cents: 0,
      count: 0,
    }
    if (payment.direction === 'in') {
      total.in_cents += payment.amount_cents
    } else {
      total.out_cents += payment.amount_cents
    }
    total.net_cents = total.in_cents - total.out_cents
    total.count += 1
    byCurrency.set(payment.currency, total)
  }
  const totals = [...byCurrency.values()].sort((a, b) => b.in_cents - a.in_cents)
  return { current_month: currentMonth, totals }
}

function seedSpecs(now: Date): AppSpec[] {
  return [
    {
      id: 'spec-1',
      title: 'Roastery wholesale portal',
      prompt:
        'A wholesale ordering portal for a coffee roastery with a price sheet, case discounts and order requests.',
      plan: {
        pages: ['Price sheet', 'Place an order', 'Order status', 'Admin orders'],
        data: ['Customers', 'Products', 'Order requests', 'Price tiers'],
        steps: [
          'Confirm the price tiers',
          'Build the order form',
          'Add order status emails',
          'Publish the portal',
        ],
      },
      status: 'ready',
      created_at: isoDay(now, -7, 10, 0),
      updated_at: isoDay(now, -2, 14, 0),
    },
    {
      id: 'spec-2',
      title: 'Client onboarding tracker',
      prompt:
        'A simple client onboarding tracker for a design studio with tasks, owners and due dates.',
      plan: {
        pages: ['Pipeline', 'Client record', 'Tasks', 'Weekly digest'],
        data: ['Clients', 'Tasks', 'Notes', 'Dates'],
        steps: [
          'List the onboarding stages',
          'Add task templates',
          'Assign owners',
          'Share the weekly digest',
        ],
      },
      status: 'draft',
      created_at: isoDay(now, -3, 11, 30),
      updated_at: isoDay(now, -1, 9, 15),
    },
    {
      id: 'spec-3',
      title: 'Studio booking app',
      prompt:
        'A booking app for a small yoga studio with class times, waitlists and drop-in payments.',
      plan: {
        pages: ['Schedule', 'Class detail', 'Checkout', 'Teacher view'],
        data: ['Classes', 'Bookings', 'Members', 'Payments'],
        steps: [
          'Define the class schedule',
          'Add booking and waitlist rules',
          'Connect drop-in payments',
          'Test the teacher view',
        ],
      },
      status: 'archived',
      created_at: isoDay(now, -15, 9, 45),
      updated_at: isoDay(now, -8, 16, 0),
    },
  ]
}

function seedResearch(now: Date): ResearchNote[] {
  return [
    {
      id: 'research-1',
      question: 'How should a small studio price wholesale coffee packaging?',
      answer:
        'Start from the true cost per bag and apply a 2× to 2.5× wholesale markup. Case discounts of 10% usually begin at 24 to 48 units, and retail partners expect a suggested retail price near double wholesale. Keep payment terms short for a first order, such as 50% up front.',
      sources: [
        {
          title: 'Shopify — How to price wholesale products',
          url: 'https://www.shopify.com/blog/wholesale-pricing',
        },
        {
          title: 'SCORE — Wholesale pricing basics',
          url: 'https://www.score.org/resource/article/wholesale-pricing',
        },
      ],
      created_at: isoDay(now, -2, 10, 20),
      updated_at: isoDay(now, -2, 10, 20),
    },
    {
      id: 'research-2',
      question: 'What makes a good client onboarding checklist?',
      answer:
        'A strong checklist names one owner for each step, sets a date for every item, and collects brand assets, logins and approvals before production starts. A short welcome note with the project timeline reduces early back-and-forth.',
      sources: [
        {
          title: 'HubSpot — Client onboarding checklist',
          url: 'https://blog.hubspot.com/service/client-onboarding',
        },
      ],
      created_at: isoDay(now, -5, 15, 5),
      updated_at: isoDay(now, -5, 15, 5),
    },
    {
      id: 'research-3',
      question: 'Which metrics matter most for a small creative studio?',
      answer:
        'Track utilization, average project value, proposal win rate and how quickly invoices are paid. Four numbers are enough to spot a capacity problem or a pricing problem without building a heavy dashboard.',
      sources: [
        {
          title: 'Gusto — Small business metrics to watch',
          url: 'https://gusto.com/resources/articles/business-finance/small-business-metrics',
        },
      ],
      created_at: isoDay(now, -9, 11, 40),
      updated_at: isoDay(now, -9, 11, 40),
    },
    {
      id: 'research-4',
      question: 'How do coffee bag case discounts usually work?',
      answer:
        'Most roasteries offer a modest discount at one case and a larger one at four cases or more. The discount is taken from the wholesale price, not the retail price, and is shown on the invoice as a separate line.',
      sources: [],
      created_at: isoDay(now, -12, 14, 10),
      updated_at: isoDay(now, -12, 14, 10),
    },
  ]
}

function seedPersonal(now: Date): { notes: PersonalNote[]; goals: Goal[] } {
  return {
    notes: [
      {
        id: 'note-1',
        title: 'Studio capacity plan',
        body: 'Two retainer slots open next month.\nJordan can take up to four discovery calls a week.\nHold Friday afternoons for production work.',
        created_at: isoDay(now, -6, 9, 0),
        updated_at: isoDay(now, -1, 15, 10),
      },
      {
        id: 'note-2',
        title: 'Willow & Stone wholesale notes',
        body: 'Cost per 12 oz bag is $4.10.\nQuote $9.00 per bag for orders of 24 or more.\nFollow up Friday morning.',
        created_at: isoDay(now, -5, 10, 0),
        updated_at: isoDay(now, -2, 10, 30),
      },
      {
        id: 'note-3',
        title: 'Launch week checklist',
        body: 'Hero copy — done\nPackaging photos — Thursday\nClient preview — Friday 4pm\nAnnouncement email — schedule Wednesday',
        created_at: isoDay(now, -4, 8, 30),
        updated_at: isoDay(now, -1, 9, 20),
      },
      {
        id: 'note-4',
        title: 'Pricing reminders',
        body: 'Deposits are 50% up front.\nCase discounts start at 48 bags.\nSend invoices through Stripe.',
        created_at: isoDay(now, -14, 11, 0),
        updated_at: isoDay(now, -7, 11, 0),
      },
      {
        id: 'note-5',
        title: 'Books to revisit',
        body: 'Designing Your Business\nThe Mom Test\nBuilding a StoryBrand',
        created_at: isoDay(now, -20, 16, 0),
        updated_at: isoDay(now, -12, 16, 0),
      },
    ],
    goals: [
      {
        id: 'goal-1',
        title: 'Ship the wholesale portal',
        target_date: dateOffset(now, 21),
        done: false,
        created_at: isoDay(now, -7, 10, 0),
        updated_at: isoDay(now, -7, 10, 0),
      },
      {
        id: 'goal-2',
        title: 'Send the spring launch preview',
        target_date: dateOffset(now, 3),
        done: false,
        created_at: isoDay(now, -6, 10, 0),
        updated_at: isoDay(now, -2, 10, 0),
      },
      {
        id: 'goal-3',
        title: 'Review Q1 pricing',
        target_date: dateOffset(now, -2),
        done: true,
        created_at: isoDay(now, -20, 10, 0),
        updated_at: isoDay(now, -2, 16, 0),
      },
      {
        id: 'goal-4',
        title: 'Book two new discovery calls a week',
        target_date: null,
        done: false,
        created_at: isoDay(now, -10, 10, 0),
        updated_at: isoDay(now, -10, 10, 0),
      },
      {
        id: 'goal-5',
        title: 'Update the studio portfolio',
        target_date: dateOffset(now, 14),
        done: false,
        created_at: isoDay(now, -12, 10, 0),
        updated_at: isoDay(now, -1, 11, 0),
      },
      {
        id: 'goal-6',
        title: 'Rebuild the pricing calculator',
        target_date: dateOffset(now, -10),
        done: true,
        created_at: isoDay(now, -30, 10, 0),
        updated_at: isoDay(now, -10, 14, 0),
      },
    ],
  }
}

function seedPartners(now: Date): { partners: Partner[]; interactions: PartnerInteraction[] } {
  const partners: Partner[] = [
    {
      id: 'partner-1',
      name: 'Willow & Stone Coffee',
      role: 'Wholesale client',
      contact: 'hana@willowandstone.example',
      status: 'active',
      interaction_count: 3,
      last_interaction_on: dateOffset(now, -1),
      created_at: isoDay(now, -18, 9, 0),
      updated_at: isoDay(now, -1, 12, 0),
    },
    {
      id: 'partner-2',
      name: 'Harbor Light Dental',
      role: 'Client',
      contact: 'office@harborlightdental.example',
      status: 'active',
      interaction_count: 2,
      last_interaction_on: dateOffset(now, -1),
      created_at: isoDay(now, -17, 9, 0),
      updated_at: isoDay(now, -1, 15, 0),
    },
    {
      id: 'partner-3',
      name: 'Northside Bike Works',
      role: 'Prospect',
      contact: 'shop@northsidebikes.example',
      status: 'paused',
      interaction_count: 1,
      last_interaction_on: dateOffset(now, -4),
      created_at: isoDay(now, -16, 9, 0),
      updated_at: isoDay(now, -4, 14, 0),
    },
    {
      id: 'partner-4',
      name: 'Aster Yoga',
      role: 'Referral partner',
      contact: 'mira@asteryoga.example',
      status: 'active',
      interaction_count: 3,
      last_interaction_on: dateOffset(now, -3),
      created_at: isoDay(now, -14, 9, 0),
      updated_at: isoDay(now, -3, 11, 0),
    },
    {
      id: 'partner-5',
      name: 'Summit Outdoor Co.',
      role: 'Prospect',
      contact: 'buyer@summitoutdoor.example',
      status: 'active',
      interaction_count: 2,
      last_interaction_on: dateOffset(now, -1),
      created_at: isoDay(now, -11, 9, 0),
      updated_at: isoDay(now, -1, 11, 0),
    },
  ]
  const rows: Array<[string, string, number]> = [
    ['partner-1', 'Intro call with Hana; she asked for a sample box.', -15],
    ['partner-1', 'Walked through wholesale pricing and lead times.', -8],
    ['partner-1', 'Tasted the spring blend and agreed on a 24-bag opening order.', -1],
    ['partner-2', 'Kickoff call with Dr. Patel and the office manager.', -10],
    ['partner-2', 'Approved the homepage refresh scope.', -1],
    ['partner-3', 'Owner is busy with the spring sale; follow up next week.', -4],
    ['partner-4', 'Met at the small business meetup.', -21],
    ['partner-4', 'Coffee chat about a class schedule page.', -12],
    ['partner-4', 'Mira offered to introduce two studio owners.', -3],
    ['partner-5', 'Sent the studio portfolio.', -9],
    ['partner-5', 'Buyer asked for a callback about the spring order.', -1],
  ]
  const interactions: PartnerInteraction[] = rows.map(([partnerId, summary, dayOffset], index) => ({
    id: `int-${index + 1}`,
    partner_id: partnerId,
    occurred_on: dateOffset(now, dayOffset),
    summary,
    created_at: isoDay(now, dayOffset, 13, 0),
  }))
  return { partners, interactions }
}

function seedWebsites(now: Date): Website[] {
  const rows: Array<{
    id: string
    name: string
    url: string
    status: Website['status']
    code: number | null
    checkedDaysAgo: number | null
    error: string | null
  }> = [
    { id: 'site-1', name: 'Willow & Stone Coffee', url: 'https://willowandstone.example', status: 'up', code: 200, checkedDaysAgo: 1, error: null },
    { id: 'site-2', name: 'Cedar House Studio', url: 'https://cedarhouse.example', status: 'up', code: 200, checkedDaysAgo: 1, error: null },
    { id: 'site-3', name: 'Harbor Light Dental', url: 'https://harborlightdental.example', status: 'up', code: 200, checkedDaysAgo: 2, error: null },
    { id: 'site-4', name: 'Northside Bike Works', url: 'https://northsidebikes.example', status: 'down', code: 503, checkedDaysAgo: 2, error: 'HTTP 503 Service Unavailable' },
    { id: 'site-5', name: 'Aster Yoga', url: 'https://asteryoga.example', status: 'not_checked', code: null, checkedDaysAgo: null, error: null },
    { id: 'site-6', name: 'Summit Outdoor Co.', url: 'https://summitoutdoor.example', status: 'up', code: 200, checkedDaysAgo: 3, error: null },
  ]
  return rows.map((row) => ({
    id: row.id,
    name: row.name,
    url: row.url,
    status: row.status,
    status_code: row.code,
    last_checked_at: row.checkedDaysAgo === null ? null : isoDay(now, -row.checkedDaysAgo, 8, 30),
    last_error: row.error,
    created_at: isoDay(now, -20, 9, 0),
    updated_at: isoDay(now, row.checkedDaysAgo === null ? -1 : -row.checkedDaysAgo, 8, 30),
  }))
}

function seedBuiltSites(now: Date): BuiltSite[] {
  return [
    {
      id: 'built-1',
      title: 'Willow & Stone Coffee',
      prompt:
        "A warm landing page for Willow & Stone Coffee with this week's coffee, wholesale pricing and visit details.",
      html: DEMO_BUILT_SITE_HTML,
      model: 'nexus-demo',
      provider: 'demo',
      status: 'ready',
      error: null,
      published: false,
      slug: null,
      published_at: null,
      created_at: isoDay(now, -3, 11, 20),
      updated_at: isoDay(now, -1, 15, 10),
    },
    {
      id: 'built-2',
      title: 'Cedar House Studio',
      prompt:
        'A calm personal portfolio for Cedar House Studio with selected work, services and a contact section.',
      html: demoBuiltSiteHtml(
        'A calm personal portfolio for Cedar House Studio with selected work, services and a contact section.',
        'personal portfolio',
      ),
      model: 'nexus-demo',
      provider: 'demo',
      status: 'ready',
      error: null,
      published: false,
      slug: null,
      published_at: null,
      created_at: isoDay(now, -5, 9, 40),
      updated_at: isoDay(now, -2, 13, 5),
    },
  ]
}

function seedEmails(now: Date): EmailItem[] {
  const rows: Array<{
    id: string
    instruction: string
    to: string
    subject: string
    body: string
    status: EmailItem['status']
    revision: number
    error: string | null
    ageHours: number
  }> = [
    {
      id: 'email-1',
      instruction: 'Write a follow-up to Willow & Stone with the wholesale quote and ask for a reply by Friday.',
      to: 'hana@willowandstone.example',
      subject: 'Your wholesale quote for 12 oz bags',
      body:
        'Hi Hana,\n\nThank you for tasting the spring blend with us. As discussed, the wholesale price for the 12 oz bags is $9.00 each for orders of 24 or more, with a 10% case discount from 48 bags.\n\nIf the quote works for you, reply by Friday and we can book the first roast for next week.\n\nBest,\nMaya\nCedar House Studio',
      status: 'draft',
      revision: 2,
      error: null,
      ageHours: 3,
    },
    {
      id: 'email-2',
      instruction: 'Draft a note to Harbor Light Dental about the homepage refresh timeline.',
      to: 'office@harborlightdental.example',
      subject: 'Homepage refresh — next steps',
      body:
        'Hi Dr. Patel,\n\nThank you for approving the homepage refresh. We will send the revised layout on Tuesday and the booking link will be ready to test on Thursday.\n\nPlease send any photos of the practice you would like us to use by Monday afternoon.\n\nWarm regards,\nMaya',
      status: 'draft',
      revision: 1,
      error: null,
      ageHours: 22,
    },
    {
      id: 'email-3',
      instruction: 'Ask Aster Yoga for their class schedule and a short note about the studio.',
      to: 'mira@asteryoga.example',
      subject: 'Class schedule page — quick question',
      body:
        'Hi Mira,\n\nI would love to build the class schedule page for Aster Yoga. Could you send the current timetable and a short paragraph about the studio?\n\nOnce I have those, I can share a first layout within a week.\n\nBest,\nMaya',
      status: 'draft',
      revision: 1,
      error: null,
      ageHours: 46,
    },
    {
      id: 'email-4',
      instruction: 'Confirm the tasting appointment with Willow & Stone.',
      to: 'hana@willowandstone.example',
      subject: 'Tasting confirmed for Tuesday',
      body:
        'Hi Hana,\n\nJust confirming our tasting on Tuesday at 10am at the studio. I will have the spring blend and the new 12 oz bag samples ready.\n\nSee you then,\nMaya',
      status: 'sent',
      revision: 2,
      error: null,
      ageHours: 24 * 9,
    },
    {
      id: 'email-5',
      instruction: 'Send Harbor Light Dental the portfolio and current availability.',
      to: 'office@harborlightdental.example',
      subject: 'Portfolio and availability',
      body:
        'Hi,\n\nThank you for reaching out. I have attached our studio portfolio and a short outline of how a homepage refresh would run. We have one project slot open this month.\n\nHappy to answer any questions,\nMaya',
      status: 'sent',
      revision: 2,
      error: null,
      ageHours: 24 * 8,
    },
    {
      id: 'email-6',
      instruction: 'Follow up with Summit Outdoor about the spring order timeline.',
      to: 'buyer@summitoutdoor.example',
      subject: 'Spring order timeline',
      body:
        'Hi,\n\nFollowing up on our call about the spring order. If we receive the product list by Friday, we can deliver the page before the end of the month.\n\nBest,\nMaya',
      status: 'sent',
      revision: 1,
      error: null,
      ageHours: 24 * 5,
    },
    {
      id: 'email-7',
      instruction: 'Thank Mira for the introduction to two studio owners.',
      to: 'mira@asteryoga.example',
      subject: 'Thanks for the intro',
      body:
        'Hi Mira,\n\nThank you for introducing me to the two studio owners. I will reach out to them this week and mention that you sent me.\n\nWarmly,\nMaya',
      status: 'sent',
      revision: 1,
      error: null,
      ageHours: 24 * 3,
    },
    {
      id: 'email-8',
      instruction: 'Send a quote to Northside Bike Works for the spring campaign.',
      to: 'shop@northsidebikes.example',
      subject: 'Quote for the spring campaign',
      body:
        'Hi,\n\nThank you for talking with us about the spring campaign. The quote for the event page and campaign assets is attached.\n\nBest,\nMaya',
      status: 'failed',
      revision: 1,
      error: 'Mailbox unavailable (sample failure). Nothing was sent.',
      ageHours: 24 * 2,
    },
  ]
  return rows.map((row) => {
    const stamp = new Date(now.getTime() - row.ageHours * HOUR).toISOString()
    return {
      id: row.id,
      instruction: row.instruction,
      to: row.to,
      subject: row.subject,
      body: row.body,
      status: row.status,
      revision: row.revision,
      error: row.error,
      provider_message_id: row.status === 'sent' ? `demo-msg-${row.id}` : null,
      created_at: stamp,
      updated_at: stamp,
      sent_at: row.status === 'sent' ? stamp : null,
    }
  })
}

function seedRouter(now: Date): {
  keys: RouterKey[]
  customProviders: RouterKey[]
  grab: RouterGrabState
  modelLists: { keyless: RouterModelRow[]; openrouter: RouterModelRow[] }
} {
  const keys: RouterKey[] = [
    {
      id: 'key-1',
      label: 'Groq production',
      provider: 'groq',
      provider_name: 'Groq',
      masked_key: 'gsk_••••••••4f7a',
      status: 'active',
      cooldown_remaining: 0,
      requests: 1840,
      tokens: 312450,
      last_latency_ms: 310,
      last_error: null,
      read_only: false,
    },
    {
      id: 'key-2',
      label: 'Cerebras main',
      provider: 'cerebras',
      provider_name: 'Cerebras',
      masked_key: 'csk-••••••••9b2c',
      status: 'active',
      cooldown_remaining: 0,
      requests: 1210,
      tokens: 268900,
      last_latency_ms: 280,
      last_error: null,
      read_only: false,
    },
    {
      id: 'key-3',
      label: 'Gemini studio',
      provider: 'gemini',
      provider_name: 'Google Gemini',
      masked_key: 'AIza••••••••M4qR',
      status: 'active',
      cooldown_remaining: 0,
      requests: 860,
      tokens: 421300,
      last_latency_ms: 540,
      last_error: null,
      read_only: false,
    },
    {
      id: 'key-4',
      label: 'Mistral writing',
      provider: 'mistral',
      provider_name: 'Mistral',
      masked_key: 'ms••••••••7tYp',
      status: 'active',
      cooldown_remaining: 0,
      requests: 540,
      tokens: 148200,
      last_latency_ms: 460,
      last_error: null,
      read_only: false,
    },
    {
      id: 'key-5',
      label: 'OpenRouter backup',
      provider: 'openrouter',
      provider_name: 'OpenRouter',
      masked_key: 'sk-or-v1-••••••••Q8z1',
      status: 'cooldown',
      cooldown_remaining: 42,
      requests: 320,
      tokens: 96800,
      last_latency_ms: 620,
      last_error: 'Rate limit reached. Key sleeps for 60 seconds.',
      read_only: false,
    },
    {
      id: 'key-6',
      label: 'Groq shared .env',
      provider: 'groq',
      provider_name: 'Groq',
      masked_key: 'gsk_••••••••0c3d',
      status: 'active',
      cooldown_remaining: 0,
      requests: 420,
      tokens: 71000,
      last_latency_ms: 335,
      last_error: null,
      read_only: true,
    },
  ]

  const customProviders: RouterKey[] = [
    {
      id: 'custom-1',
      label: 'FreeLLMAPI (hosted)',
      provider: 'custom',
      provider_name: 'Custom',
      masked_key: 'sk_live_••••••••3Hd9',
      status: 'active',
      cooldown_remaining: 0,
      requests: 210,
      tokens: 58200,
      last_latency_ms: 410,
      last_error: null,
      read_only: false,
      custom: true,
      base_url: 'https://freellmapi.co/v1',
      models: ['auto', 'auto:coding', 'gpt-6.2-astra', 'glm-5.3:free', 'qwen3-coder-free'],
      model_count: 5,
      models_source: 'live',
      models_error: null,
      selected_model: 'auto',
      primary: true,
      verified: true,
      unreachable_reason: null,
    },
    {
      id: 'custom-2',
      label: 'LM Studio (local)',
      provider: 'custom',
      provider_name: 'Custom',
      masked_key: 'lm-••••••••x2Qe',
      status: 'untested',
      cooldown_remaining: 0,
      requests: 0,
      tokens: 0,
      last_latency_ms: 0,
      last_error: null,
      read_only: false,
      custom: true,
      base_url: 'http://localhost:1234/v1',
      models: ['local-model', 'qwen2.5-coder'],
      selected_model: 'local-model',
      primary: false,
      verified: false,
      unreachable_reason: null,
    },
  ]

  const grab: RouterGrabState = {
    started: true,
    finished: true,
    seconds: 300,
    captured: 1,
    captured_keys: [
      { provider: 'cerebras', name: 'Cerebras', masked_key: 'csk-••••••••9b2c' },
    ],
    errors: [],
    portals_opened: true,
  }

  const keyless: RouterModelRow[] = [
    {
      id: 'openai',
      name: 'OpenAI GPT-OSS 20B',
      provider: 'pollinations',
      provider_name: 'Pollinations',
      free: true,
      context_length: 131072,
      vision: false,
      note: 'The keyless tier needs no account. Nexus can call Pollinations first when no pool key is ready.',
    },
    {
      id: 'openai-fast',
      name: 'OpenAI Fast',
      provider: 'pollinations',
      provider_name: 'Pollinations',
      free: true,
      context_length: 65536,
      vision: false,
      note: null,
    },
    {
      id: 'mistral',
      name: 'Mistral Small',
      provider: 'pollinations',
      provider_name: 'Pollinations',
      free: true,
      context_length: 32768,
      vision: false,
      note: null,
    },
    {
      id: 'qwen-coder',
      name: 'Qwen Coder',
      provider: 'pollinations',
      provider_name: 'Pollinations',
      free: true,
      context_length: 32768,
      vision: false,
      note: null,
    },
  ]

  const openrouter: RouterModelRow[] = [
    { id: 'meta-llama/llama-3.3-70b-instruct:free', name: 'Llama 3.3 70B Instruct', provider: 'openrouter', provider_name: 'OpenRouter', free: true, context_length: 131072, vision: false, note: null },
    { id: 'deepseek/deepseek-r1:free', name: 'DeepSeek R1', provider: 'openrouter', provider_name: 'OpenRouter', free: true, context_length: 65536, vision: false, note: null },
    { id: 'google/gemini-2.0-flash-exp:free', name: 'Gemini 2.0 Flash', provider: 'openrouter', provider_name: 'OpenRouter', free: true, context_length: 1048576, vision: true, note: null },
    { id: 'qwen/qwen-2.5-72b-instruct:free', name: 'Qwen 2.5 72B', provider: 'openrouter', provider_name: 'OpenRouter', free: true, context_length: 32768, vision: false, note: null },
    { id: 'mistralai/mistral-small-3.1-24b-instruct:free', name: 'Mistral Small 3.1', provider: 'openrouter', provider_name: 'OpenRouter', free: true, context_length: 128000, vision: false, note: null },
    { id: 'microsoft/phi-3-medium-128k-instruct:free', name: 'Phi-3 Medium', provider: 'openrouter', provider_name: 'OpenRouter', free: true, context_length: 128000, vision: false, note: null },
    { id: 'nvidia/llama-3.1-nemotron-70b-instruct:free', name: 'Nemotron 70B', provider: 'openrouter', provider_name: 'OpenRouter', free: true, context_length: 131072, vision: false, note: null },
    { id: 'openrouter/auto', name: 'Auto Router', provider: 'openrouter', provider_name: 'OpenRouter', free: false, context_length: null, vision: false, note: 'Paid fallback' },
  ]

  void now
  return { keys, customProviders, grab, modelLists: { keyless, openrouter } }
}

export const DEMO_ROUTER_PROVIDERS: RouterProvider[] = [
  { id: 'groq', name: 'Groq' },
  { id: 'cerebras', name: 'Cerebras' },
  { id: 'gemini', name: 'Google Gemini' },
  { id: 'mistral', name: 'Mistral' },
  { id: 'openrouter', name: 'OpenRouter' },
]

export const DEMO_MODEL_LISTS = seedRouter(new Date()).modelLists

function seedAdminExtras(now: Date): DemoAdminExtras[] {
  const jordanConversations: AdminConversation[] = [
    {
      id: 'admin-jordan-1',
      title: 'Pricing experiments for spring',
      created_at: isoDay(now, -4, 10, 0),
      message_count: 3,
    },
    {
      id: 'admin-jordan-2',
      title: 'Client call notes',
      created_at: isoDay(now, -9, 14, 0),
      message_count: 3,
    },
  ]
  const priyaConversations: AdminConversation[] = [
    {
      id: 'admin-priya-1',
      title: 'Brand refresh questions',
      created_at: isoDay(now, -6, 11, 0),
      message_count: 3,
    },
  ]
  return [
    {
      account: {
        id: 'user-jordan',
        name: 'Jordan Lee',
        email: 'jordan@example.com',
        created_at: isoDay(now, -160, 10, 0),
        conversations: jordanConversations.length,
        messages: 6,
        reminders: 4,
        memories: 3,
      },
      conversations: jordanConversations,
      messages: {
        'admin-jordan-1': [
          { id: 1, role: 'user', content: 'What should we test for the spring pricing experiment?', created_at: isoDay(now, -4, 10, 0) },
          { id: 2, role: 'assistant', content: 'Try a 10% case discount at 48 bags and compare orders against the flat wholesale price for two weeks.', created_at: isoDay(now, -4, 10, 1) },
          { id: 3, role: 'user', content: 'Good — I will add it to the delivery board.', created_at: isoDay(now, -4, 10, 5) },
        ],
        'admin-jordan-2': [
          { id: 4, role: 'user', content: 'Summarise the Harbor Light call.', created_at: isoDay(now, -9, 14, 0) },
          { id: 5, role: 'assistant', content: 'They want a homepage refresh and a booking link before the end of the month.', created_at: isoDay(now, -9, 14, 1) },
          { id: 6, role: 'user', content: 'Add a follow-up for Thursday.', created_at: isoDay(now, -9, 14, 5) },
        ],
      },
    },
    {
      account: {
        id: 'user-priya',
        name: 'Priya Shah',
        email: 'priya@example.com',
        created_at: isoDay(now, -150, 10, 0),
        conversations: priyaConversations.length,
        messages: 3,
        reminders: 2,
        memories: 2,
      },
      conversations: priyaConversations,
      messages: {
        'admin-priya-1': [
          { id: 7, role: 'user', content: 'What should the brand refresh cover first?', created_at: isoDay(now, -6, 11, 0) },
          { id: 8, role: 'assistant', content: 'Start with the logo lockups and the typography scale, then update the packaging templates.', created_at: isoDay(now, -6, 11, 1) },
          { id: 9, role: 'user', content: 'Perfect. I will send the exports to print.', created_at: isoDay(now, -6, 11, 10) },
        ],
      },
    },
    {
      account: {
        id: 'user-theo',
        name: 'Theo Martins',
        email: 'theo@example.com',
        created_at: isoDay(now, -140, 10, 0),
        conversations: 0,
        messages: 0,
        reminders: 1,
        memories: 1,
      },
      conversations: [],
      messages: {},
    },
    {
      account: {
        id: 'user-ava',
        name: 'Ava Brooks',
        email: 'ava@example.com',
        created_at: isoDay(now, -90, 10, 0),
        conversations: 0,
        messages: 0,
        reminders: 0,
        memories: 1,
      },
      conversations: [],
      messages: {},
    },
    {
      account: {
        id: 'user-sam',
        name: 'Sam Rivera',
        email: 'sam@example.com',
        created_at: isoDay(now, -35, 10, 0),
        conversations: 0,
        messages: 0,
        reminders: 0,
        memories: 0,
      },
      conversations: [],
      messages: {},
    },
  ]
}

function seedFixProposals(now: Date): FixProposal[] {
  return [
    {
      id: 'fix-demo-1',
      title: 'Switch the live chat model to gemini-2.5-flash',
      reason: 'The pinned pro model is retired and returns 404 from the provider.',
      exact_change:
        'In NexusRoute, change the live account key model from models/gemini-2.5-pro to models/gemini-2.5-flash, then run one health check.',
      risk: 'medium',
      status: 'pending',
      decision_note: '',
      decided_by: null,
      decided_at: null,
      created_at: isoDay(now, -1, 16, 20),
      updated_at: isoDay(now, -1, 16, 20),
      execution_mode: 'manual',
    },
    {
      id: 'fix-demo-2',
      title: 'Add an index for reminder lookups by account',
      reason: 'Reminder queries scan the table as the number of saved reminders grows.',
      exact_change:
        'Add CREATE INDEX IF NOT EXISTS idx_reminders_user_due ON reminders (user_id, fired_at, due_at) in a schema migration and deploy nexus-backend after tests pass.',
      risk: 'low',
      status: 'approved',
      decision_note: 'Approved for the next maintenance chat.',
      decided_by: 'user-maya',
      decided_at: isoDay(now, -3, 11, 0),
      created_at: isoDay(now, -4, 9, 15),
      updated_at: isoDay(now, -3, 11, 0),
      execution_mode: 'manual',
    },
  ]
}

function seedClientAddons(now: Date): ClientAddonsOverview {
  const stamp = isoDay(now, -6, 10, 0)
  const clients: AddonClient[] = [
    {
      id: 'addon-client-1',
      user_id: 'user-maya',
      name: 'Willow & Stone Coffee',
      site_id: null,
      phone: '+1 503-555-0142',
      google_review_url: 'https://g.page/r/willow-stone/review',
      missed_call_template:
        'Hi, this is {business}. Sorry we missed your call. Reply here and we will help you book a time.',
      booking_slots: ['Mon 10:00', 'Tue 14:00', 'Thu 11:00'],
      site_info:
        'Willow & Stone Coffee roasts small-batch coffee and serves pastries on Queen Street. Open daily 8am to 6pm.',
      widget_key: 'cx_demo_willow',
      created_at: stamp,
      updated_at: isoDay(now, -2, 9, 0),
    },
    {
      id: 'addon-client-2',
      user_id: 'user-maya',
      name: 'Harbor Light Dental',
      site_id: null,
      phone: '+1 503-555-0187',
      google_review_url: 'https://g.page/r/harbor-light/review',
      missed_call_template:
        'Hello from {business}. We missed your call and will text you back shortly.',
      booking_slots: ['Wed 09:30', 'Fri 15:00'],
      site_info:
        'Harbor Light Dental offers family check-ups and cleanings on Bayview Road. Open Monday to Friday 8am to 5pm.',
      widget_key: 'cx_demo_harbor',
      created_at: stamp,
      updated_at: isoDay(now, -3, 11, 0),
    },
    {
      id: 'addon-client-3',
      user_id: 'user-maya',
      name: 'Elm Street Bakery',
      site_id: null,
      phone: '+1 503-555-0175',
      google_review_url: '',
      missed_call_template:
        'Hi from {business}. Sorry we missed your call. Reply here and we will help.',
      booking_slots: [],
      site_info: 'Elm Street Bakery bakes bread and cakes on Elm Street.',
      widget_key: 'cx_demo_elm',
      created_at: stamp,
      updated_at: isoDay(now, -4, 9, 0),
    },
  ]
  const bookings: AddonBooking[] = [
    {
      id: 'addon-booking-1',
      client_id: 'addon-client-1',
      user_id: 'user-maya',
      customer_name: 'Sam Rivera',
      customer_phone: '+1 503-555-0111',
      customer_email: '',
      service: '',
      slot: 'Mon 10:00',
      notes: 'Would like a table for the wholesale tasting.',
      status: 'booked',
      created_at: isoDay(now, -1, 14, 20),
    },
  ]
  const missedCalls: AddonMissedCall[] = [
    {
      id: 'addon-missed-1',
      client_id: 'addon-client-1',
      user_id: 'user-maya',
      provider: 'twilio',
      from_number: '+1 503-555-0120',
      to_number: '+1 503-555-0142',
      call_status: 'no-answer',
      message:
        'Hi, this is Willow & Stone Coffee. Sorry we missed your call. Reply here and we will help you book a time.',
      status: 'queued',
      error: 'SMS is not connected yet. This text waits in the queue.',
      provider_message_id: '',
      created_at: isoDay(now, -1, 16, 5),
      updated_at: isoDay(now, -1, 16, 5),
    },
  ]
  const reviewRequests: AddonReviewRequest[] = [
    {
      id: 'addon-review-1',
      client_id: 'addon-client-1',
      user_id: 'user-maya',
      customer_name: 'Ava Brooks',
      customer_phone: '+1 503-555-0112',
      job_note: 'Site refresh finished.',
      message:
        'Hi Ava, thanks for choosing Willow & Stone Coffee! Would you leave us a quick Google review? https://g.page/r/willow-stone/review',
      google_review_url: 'https://g.page/r/willow-stone/review',
      status: 'queued',
      error: 'SMS is not connected yet. This text waits in the queue.',
      provider_message_id: '',
      created_at: isoDay(now, -1, 10, 0),
      updated_at: isoDay(now, -1, 10, 0),
      sent_at: null,
    },
    {
      id: 'addon-review-2',
      client_id: 'addon-client-3',
      user_id: 'user-maya',
      customer_name: 'Lee Park',
      customer_phone: '+1 503-555-0113',
      job_note: 'Menu page finished.',
      message: '',
      google_review_url: '',
      status: 'skipped',
      error: 'No Google review link is saved for this client.',
      provider_message_id: '',
      created_at: isoDay(now, -2, 12, 0),
      updated_at: isoDay(now, -2, 12, 0),
      sent_at: null,
    },
  ]
  const socialPosts: AddonSocialPost[] = [
    {
      id: 'addon-post-1',
      client_id: 'addon-client-1',
      user_id: 'user-maya',
      batch_id: 'addon-batch-1',
      post_date: dateOffset(now, 2),
      platform: 'Instagram',
      caption: 'Fresh roast is ready for the weekend. Come say hello on Queen Street.',
      image_prompt: 'Warm photo of freshly roasted coffee beans on a wooden counter',
      image_asset_id: '',
      image_url: '',
      image_error: '',
      status: 'scheduled',
      created_at: isoDay(now, -2, 9, 0),
      updated_at: isoDay(now, -2, 9, 10),
    },
    {
      id: 'addon-post-2',
      client_id: 'addon-client-1',
      user_id: 'user-maya',
      batch_id: 'addon-batch-1',
      post_date: dateOffset(now, 5),
      platform: 'Facebook',
      caption: 'A tray of pastries just came out of the oven. Pair one with a flat white.',
      image_prompt: 'Pastries on a wooden table in soft morning light',
      image_asset_id: '',
      image_url: '',
      image_error: '',
      status: 'draft',
      created_at: isoDay(now, -2, 9, 0),
      updated_at: isoDay(now, -2, 9, 10),
    },
    {
      id: 'addon-post-3',
      client_id: 'addon-client-1',
      user_id: 'user-maya',
      batch_id: 'addon-batch-1',
      post_date: dateOffset(now, 8),
      platform: 'Instagram',
      caption: 'A behind-the-counter look at the morning pour-over.',
      image_prompt: 'Barista pouring hot water over a pour-over cone',
      image_asset_id: '',
      image_url: '',
      image_error: '',
      status: 'draft',
      created_at: isoDay(now, -2, 9, 0),
      updated_at: isoDay(now, -2, 9, 10),
    },
  ]
  return {
    provider: {
      connected: false,
      provider: 'none',
      message:
        'SMS is not connected yet. Add TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN and TWILIO_FROM_NUMBER on the server. Until then, text-backs and review requests are queued, not sent.',
      missing: ['TWILIO_ACCOUNT_SID', 'TWILIO_AUTH_TOKEN', 'TWILIO_FROM_NUMBER'],
    },
    clients,
    bookings,
    missed_calls: missedCalls,
    review_requests: reviewRequests,
    social_posts: socialPosts,
  }
}

function seedClientAddonsVoice(now: Date): VoiceReceptionistOverview {
  const rules =
    'Book only the open slots from the bookings list. Hand off urgent calls, complaints and anything off-script to a person.'
  const settings: AddonReceptionistSetting[] = [
    {
      client_id: 'addon-client-1',
      client_name: 'Willow & Stone Coffee',
      enabled: true,
      greeting:
        'Thank you for calling Willow & Stone Coffee. How can I help you today? You can ask a question or book an appointment.',
      booking_rules: rules,
      voice_provider: '',
      updated_at: isoDay(now, -2, 9, 5),
    },
    {
      client_id: 'addon-client-2',
      client_name: 'Harbor Light Dental',
      enabled: true,
      greeting:
        'Thank you for calling Harbor Light Dental. How can I help you today? You can ask a question or book an appointment.',
      booking_rules: rules,
      voice_provider: '',
      updated_at: isoDay(now, -3, 11, 5),
    },
    {
      client_id: 'addon-client-3',
      client_name: 'Elm Street Bakery',
      enabled: false,
      greeting:
        'Thank you for calling Elm Street Bakery. How can I help you today? You can ask a question or book an appointment.',
      booking_rules: rules,
      voice_provider: '',
      updated_at: null,
    },
  ]
  const calls: AddonCall[] = [
    {
      id: 'addon-call-1',
      client_id: 'addon-client-1',
      client_name: 'Willow & Stone Coffee',
      user_id: 'user-maya',
      provider: 'twilio',
      call_sid: 'CA-demo-1',
      caller_number: '+1 503-555-0119',
      to_number: '+1 503-555-0142',
      started_at: isoDay(now, -1, 15, 40),
      ended_at: isoDay(now, -1, 15, 42),
      outcome: 'booked',
      status: 'completed',
      action_text: 'Booked Mon 10:00 for Sam Rivera at +1 503-555-0119.',
      transcript: [
        {
          role: 'receptionist',
          text: 'Thank you for calling Willow & Stone Coffee. How can I help you today? You can ask a question or book an appointment.',
        },
        { role: 'caller', text: 'I would like to book Monday at 10:00.' },
        {
          role: 'receptionist',
          text: 'I can book Mon 10:00 with Willow & Stone Coffee. What name should I put on the booking?',
        },
        { role: 'caller', text: 'Sam Rivera' },
        {
          role: 'receptionist',
          text: 'Thank you, Sam Rivera. Your appointment is booked for Mon 10:00. You are all set. Goodbye.',
        },
      ],
      error: '',
      created_at: isoDay(now, -1, 15, 40),
      updated_at: isoDay(now, -1, 15, 42),
    },
    {
      id: 'addon-call-2',
      client_id: 'addon-client-2',
      client_name: 'Harbor Light Dental',
      user_id: 'user-maya',
      provider: 'twilio',
      call_sid: 'CA-demo-2',
      caller_number: '+1 503-555-0128',
      to_number: '+1 503-555-0187',
      started_at: isoDay(now, -2, 11, 12),
      ended_at: isoDay(now, -2, 11, 13),
      outcome: 'asked_for_human',
      status: 'completed',
      action_text: 'Handed off an urgent call to a person.',
      transcript: [
        {
          role: 'receptionist',
          text: 'Thank you for calling Harbor Light Dental. How can I help you today? You can ask a question or book an appointment.',
        },
        { role: 'caller', text: 'I have a bad tooth ache and it is an emergency.' },
        {
          role: 'receptionist',
          text: 'This sounds urgent. I am handing this call to a person from Harbor Light Dental. They will call you back. Goodbye.',
        },
      ],
      error: '',
      created_at: isoDay(now, -2, 11, 12),
      updated_at: isoDay(now, -2, 11, 13),
    },
    {
      id: 'addon-call-3',
      client_id: 'addon-client-3',
      client_name: 'Elm Street Bakery',
      user_id: 'user-maya',
      provider: 'twilio',
      call_sid: 'CA-demo-3',
      caller_number: '+1 503-555-0133',
      to_number: '+1 503-555-0175',
      started_at: isoDay(now, -3, 9, 20),
      ended_at: isoDay(now, -3, 9, 22),
      outcome: 'info_given',
      status: 'completed',
      action_text: 'Answered from saved business info.',
      transcript: [
        {
          role: 'receptionist',
          text: 'Thank you for calling Elm Street Bakery. How can I help you today? You can ask a question or book an appointment.',
        },
        { role: 'caller', text: 'What do you bake?' },
        {
          role: 'receptionist',
          text: 'Here is what Elm Street Bakery says: Elm Street Bakery bakes bread and cakes on Elm Street.',
        },
      ],
      error: '',
      created_at: isoDay(now, -3, 9, 20),
      updated_at: isoDay(now, -3, 9, 22),
    },
  ]
  return {
    telephony: {
      connected: false,
      provider: '',
      label: 'Not connected yet',
      message:
        'Voice calls are not connected yet. Set TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_FROM_NUMBER and NEXUS_PUBLIC_BACKEND_URL on the server to connect Twilio Voice.',
      required_env: [
        'TWILIO_ACCOUNT_SID',
        'TWILIO_AUTH_TOKEN',
        'TWILIO_FROM_NUMBER',
        'NEXUS_PUBLIC_BACKEND_URL',
      ],
      missing: [
        'TWILIO_ACCOUNT_SID',
        'TWILIO_AUTH_TOKEN',
        'TWILIO_FROM_NUMBER',
        'NEXUS_PUBLIC_BACKEND_URL',
      ],
      alternate: {
        provider: 'telnyx',
        required_env: [
          'TELNYX_API_KEY',
          'TELNYX_CONNECTION_ID',
          'TELNYX_FROM_NUMBER',
          'NEXUS_PUBLIC_BACKEND_URL',
        ],
      },
    },
    voice: {
      provider: 'edge',
      label: 'edge-tts (free)',
      available: false,
      env: [],
      message:
        'The free edge-tts voice is the default, but the edge-tts package is not installed on this server yet. Calls use the phone provider\'s built-in voice until it is installed.',
      fallback: "The phone provider's built-in voice speaks replies on a call.",
    },
    public_backend_url: '',
    settings,
    calls,
  }
}

function seedClientReels(): ReelsOverview {
  const unavailable = (label: string, step: string) => ({
    ok: false,
    label,
    step,
    version: '',
    path: '',
    reason: 'Demo mode does not run server tools. The live owner page checks the real server.',
    install_hint: '',
  })
  const hilalStyle = [
    '# style.md — Hilal reels',
    '',
    'brand: Hilal',
    '',
    'fonts:',
    '  caption: Anton',
    '  ui: Inter',
    '  mono: JetBrains Mono',
    '',
    'colors:',
    '  primary: #5ff0d3',
    '  accent: #ffe14d',
    '  background: #04080a',
    '  panel: #10191c',
    '  caption: #ffffff',
    '',
    'caption:',
    '  size: 96',
    '  position: center',
    '  words_per_caption: 3',
    '  uppercase: true',
    '',
    'pacing:',
    '  cut_every: 2.40',
    '  zoom: 1.04',
    '',
    'hook:',
    '  max_seconds: 3',
    '  label_style: TOOL #3',
    '  rules:',
    '    - Open with the sharpest claim in the first two seconds.',
    '    - Keep one idea per sentence and cut every 2 to 3 seconds.',
  ].join('\n')
  const tzhhmStyle = hilalStyle
    .replace('# style.md — Hilal reels', '# style.md — TZHHM clients')
    .replace('brand: Hilal', 'brand: TZHHM clients')
    .replace('  accent: #ffe14d', '  accent: #5ff0d3')
    .replace('  primary: #5ff0d3', '  primary: #ffffff')
    .replace('  label_style: TOOL #3', '  label_style: TIP #1')
  return {
    tools: {
      tools: {
        ffmpeg: unavailable('FFmpeg', 'Cut, join, mix and loudness'),
        ffprobe: unavailable('ffprobe', 'Measure video and audio'),
        node: unavailable('Node.js', 'HyperFrames runtime (Node 22+)'),
        edge_tts: unavailable('edge-tts', 'Free voice from the script'),
        whisper: unavailable('Whisper', 'Word-by-word captions from speech'),
        hyperframes: unavailable('HyperFrames', 'HTML animation render'),
      },
      renderer: 'none',
      render_note:
        'Demo mode does not render video. The live owner page checks the real server tools and renders real files.',
      ready: {
        reel_from_text: false,
        reel_from_voice: false,
        long_recording: false,
        style_from_references: false,
        render: false,
      },
      whisper_model: 'tiny.en',
      library_dir: 'Demo mode has no server folder.',
      python: 'python3',
    },
    templates: [
      {
        id: 'clipper',
        name: 'Clipper',
        detail:
          'Default. Avatar at the bottom, big word-by-word captions, yellow active word, top chip label, mock dashboard proof card and timer.',
      },
      {
        id: 'clean',
        name: 'Clean',
        detail: 'Same layout with a calmer zoom and a smaller chip.',
      },
    ],
    styles: [
      {
        id: 'default-hilal',
        brand: 'hilal',
        brand_label: 'Hilal',
        name: 'Hilal reels',
        content: hilalStyle,
        is_default: true,
        source: 'default',
        updated_at: isoDay(new Date(), -5, 10, 0),
      },
      {
        id: 'default-tzhhm',
        brand: 'tzhhm',
        brand_label: 'TZHHM clients',
        name: 'TZHHM clients',
        content: tzhhmStyle,
        is_default: true,
        source: 'default',
        updated_at: isoDay(new Date(), -5, 10, 0),
      },
    ],
    voices: [
      { id: 'en-US-GuyNeural', name: 'Guy (US, male)' },
      { id: 'en-US-AriaNeural', name: 'Aria (US, female)' },
      { id: 'en-US-JennyNeural', name: 'Jenny (US, female)' },
      { id: 'en-GB-RyanNeural', name: 'Ryan (UK, male)' },
      { id: 'en-AU-NatashaNeural', name: 'Natasha (AU, female)' },
    ],
    jobs: [],
    library: {
      dir: 'Demo mode has no server folder.',
      exists: false,
      entries: [],
      runner: 'scripts/reel_runner.py',
      instructions:
        'On a machine with FFmpeg, Node 22+, edge-tts and faster-whisper: python scripts/reel_runner.py --spec runner-spec.json --out <library folder>.',
    },
    notes: [
      'Nothing is posted to Instagram or any social network from this page.',
      'A preview is rendered first. Only an approved preview starts the final 1080x1920 render.',
    ],
    job_count: 0,
  }
}

export function createDemoState(now: Date = new Date()): DemoState {
  const calls = seedCalls(now)
  const businesses = recomputeBusinesses(seedBusinesses(now), calls)
  const personal = seedPersonal(now)
  const partners = seedPartners(now)
  const router = seedRouter(now)
  return {
    counter: 1,
    user: {
      id: 'user-maya',
      email: 'maya@example.com',
      display_name: 'Maya Chen',
      personality: '',
      local: true,
      is_admin: true,
      tour_status: 'done',
      tour_step: 8,
      timezone: 'America/Toronto',
      role: 'both',
      role_prompted: true,
    },
    conversations: seedConversations(now),
    reminders: seedReminders(now),
    memories: seedMemories(now),
    threads: seedThreads(now),
    businesses,
    calls,
    ledger: seedLedger(now),
    payments: seedPayments(now),
    specs: seedSpecs(now),
    research: seedResearch(now),
    notes: personal.notes,
    goals: personal.goals,
    partners: partners.partners,
    interactions: partners.interactions,
    websites: seedWebsites(now),
    builtSites: seedBuiltSites(now),
    emails: seedEmails(now),
    emailSettings: {
      configured: true,
      provider: 'resend',
      from_email: 'maya@cedarhouse.example',
      from_name: 'Maya at Cedar House Studio',
      masked_key: 're_••••••••7Kq2',
      updated_at: isoDay(now, -12, 10, 0),
      host: '',
      port: 465,
      username: '',
      tls: true,
      password_set: false,
      masked_password: '',
    },
    routerMode: 'task',
    keys: router.keys,
    customProviders: router.customProviders,
    grab: router.grab,
    adminExtras: seedAdminExtras(now),
    fixProposals: seedFixProposals(now),
    clientAddons: seedClientAddons(now),
    clientAddonsVoice: seedClientAddonsVoice(now),
    clientReels: seedClientReels(),
  }
}

export const DEMO_TEAM_PEOPLE = [MAYA, JORDAN, PRIYA, THEO, AVA, SAM]

export function demoTeamPerson(id: string): ThreadMember | undefined {
  return DEMO_TEAM_PEOPLE.find((person) => person.id === id)
}

export function maskDemoKey(key: string, prefixOverride?: string): string {
  const trimmed = key.trim()
  const prefix =
    prefixOverride ??
    (trimmed.includes('_')
      ? trimmed.slice(0, trimmed.indexOf('_') + 1)
      : trimmed.includes('-')
        ? trimmed.slice(0, trimmed.indexOf('-') + 1)
        : trimmed.slice(0, 3))
  const tail = trimmed.slice(-4).padStart(4, '•')
  return `${prefix}••••••••${tail}`
}

export { MINUTE }
