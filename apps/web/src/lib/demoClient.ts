// In-memory API for the public /demo route. It plugs into api.ts through
// setDemoTransport, so every page uses the same request() path and the same
// components as the real app. No handler calls fetch, reads a real token or
// reaches the backend; an unknown path throws instead of falling through.

import { ApiError, isDemoMode, setDemoTransport } from './api'
import type {
  AddonClient,
  AddonReceptionistSetting,
  AddonReviewRequest,
  AddonSocialPost,
  AdminAccount,
  AdminConversation,
  AdminMessage,
  AppSpec,
  AuthSession,
  AuthUser,
  BuiltSite,
  BuiltSiteSummary,
  Business,
  BusinessCall,
  BusinessCallOutcome,
  BusinessCallSheet,
  BusinessCallSheetList,
  BusinessCallSheetListItem,
  BusinessCallSheetOutcome,
  BusinessChecklist,
  BusinessCompany,
  BusinessCompanyStatus,
  BusinessDashboard,
  BusinessFollowUp,
  BusinessPayment,
  BusinessPaymentStatus,
  BusinessQuote,
  BusinessRevenue,
  BusinessTeamMember,
  BusinessWebsiteStatus,
  CallRecord,
  ChatMessage,
  AssistantConversation,
  AssistantConversationSummary,
  AssistantKey,
  AssistantKeyUsage,
  AssistantMessage,
  AssistantReply,
  AssistantSettings,
  AssistantSlotInfo,
  AssistantToolLine,
  LocalAiDatasetStats,
  LocalAiEvalTask,
  LocalAiEvalRun,
  LocalAiSettings,
  LocalAiTask,
  LocalAiTaskCounts,
  BrowserActionJob,
  BrowserActionScreenshot,
  BrowserActionSettings,
  ChatReply,
  ChatSource,
  ClockInfo,
  Conversation,
  EmailItem,
  FinderGroup,
  FinderItem,
  FinderResult,
  Goal,
  ImprovementProposal,
  ImprovementTrial,
  LeaderboardData,
  LeaderboardPeriod,
  LeaderboardRow,
  LedgerEntry,
  CloneWorker,
  CloneWorkerList,
  CloneWorkerSettings,
  RunLesson,
  RunRecord,
  RunStats,
  RunStatsWindow,
  LongJob,
  LongJobList,
  LongJobSettings,
  Partner,
  PartnerDetail,
  PartnerInteraction,
  PaymentEntry,
  Reminder,
  ReelJob,
  ReelStyle,
  ResearchNote,
  RouterApiKey,
  RouterComboStep,
  RouterCombos,
  RouterKey,
  RouterModelLists,
  RouterPicker,
  RouterRequestLogRow,
  RouterRequestProviderStats,
  RouterRequests,
  RouterRequestStats,
  RouterStats,
  RoutingMode,
  RoutingOverview,
  RouterTestResult,
  ThreadDetail,
  ThreadMember,
  ThreadMessage,
  ThreadSummary,
  WatchItem,
  SiteLesson,
} from './api'
import { demoBuiltSiteHtml, demoBuiltSiteTitle } from './demoBuiltSite'
import { setStorageScope } from './storage'
import { resetModelStatus } from './useModelStatus'
import {
  DEMO_MODEL_LISTS,
  DEMO_ROUTER_PROVIDERS,
  computeCallSummary,
  computeFollowUps,
  computeLedgerSummary,
  computePaymentSummary,
  createDemoState,
  dateKeyOf,
  demoTeamPerson,
  maskDemoKey,
  recomputeBusinesses,
  type DemoState,
} from './demoData'

type Payload = Record<string, unknown>

let state: DemoState = createDemoState()
let demoFoundation: DemoBusinessFoundation = seedDemoBusinessFoundation()
let installGuardAttached = false
let demoKeylessEnabled = new Set<string>(['pollinations'])
let demoCatalogLastChecked: string | null = null
let demoNexusRoutePulled = false
const demoUsageReset = new Set<string>()
let demoEndpointKeys: RouterApiKey[] = seedDemoApiKeys()
let demoCustomCombos: Record<string, RouterComboStep[]> = {}
let demoRequests: RouterRequestLogRow[] = seedDemoRequests()
let demoLinkAllSkipped = new Set<string>()
const demoLinkAllErrors = new Map<string, string>()
let demoMemoryEnabled = true
let demoPersonalMemoryEnabled = true
let demoBackgroundJobsEnabled = true
let demoMoneyMonthlyLimitCents = 500
let demoMoneyJobLimitCents = 100
let demoMoneyFreeOnly = false
let demoWatches: WatchItem[] = []
let demoWatchSeq = 1
let demoLessons: SiteLesson[] = []
let demoLessonSeq = 1
let demoJobs: LongJob[] = seedDemoJobs()
let demoCloneWorkersEnabled = true
let demoCloneWorkersCap = 3
let demoClones: CloneWorker[] = seedDemoClones()
let demoRuns: RunRecord[] = seedDemoRuns()
let demoRunLessons: RunLesson[] = seedDemoRunLessons()
let demoImprovements: ImprovementProposal[] = seedDemoImprovements()
let demoImprovementLoopEnabled = true
let demoBrowserActions: BrowserActionJob[] = seedDemoBrowserActions()
let demoBrowserSettings: BrowserActionSettings = {
  enabled: true,
  max_browsers: 1,
  allowed_sites: [],
}
let demoAssistantConversations: AssistantConversation[] = seedDemoAssistantConversations()
let demoAssistantKeys: AssistantKey[] = seedDemoAssistantKeys()
let demoAssistantSettings: AssistantSettings = seedDemoAssistantSettings()
let demoLocalAiTasks: Record<string, boolean> = demoLocalAiDefaultTasks()
let demoLocalAiModelPath = '/demo/models/nexus-small-demo.gguf'
let demoLocalAiPromotedEvalId = ''
let demoLocalAiPromotedAt = ''
let demoLocalAiDataset: LocalAiDatasetStats = seedDemoLocalAiDataset()
let demoLocalAiEvals: LocalAiEvalRun[] = seedDemoLocalAiEvals()

export function resetDemoState(): void {
  state = createDemoState()
  demoFoundation = seedDemoBusinessFoundation()
  demoKeylessEnabled = new Set<string>(['pollinations'])
  demoCatalogLastChecked = null
  demoNexusRoutePulled = false
  demoUsageReset.clear()
  demoEndpointKeys = seedDemoApiKeys()
  demoCustomCombos = {}
  demoRequests = seedDemoRequests()
  demoLinkAllSkipped = new Set<string>()
  demoLinkAllErrors.clear()
  demoMemoryEnabled = true
  demoPersonalMemoryEnabled = true
  demoBackgroundJobsEnabled = true
  demoMoneyMonthlyLimitCents = 500
  demoMoneyJobLimitCents = 100
  demoMoneyFreeOnly = false
  demoWatches = []
  demoWatchSeq = 1
  demoLessons = []
  demoLessonSeq = 1
  demoJobs = seedDemoJobs()
  demoCloneWorkersEnabled = true
  demoCloneWorkersCap = 3
  demoClones = seedDemoClones()
  demoRuns = seedDemoRuns()
  demoRunLessons = seedDemoRunLessons()
  demoImprovements = seedDemoImprovements()
  demoImprovementLoopEnabled = true
  demoBrowserActions = seedDemoBrowserActions()
  demoBrowserSettings = { enabled: true, max_browsers: 1, allowed_sites: [] }
  demoAssistantConversations = seedDemoAssistantConversations()
  demoAssistantKeys = seedDemoAssistantKeys()
  demoAssistantSettings = seedDemoAssistantSettings()
  demoLocalAiTasks = demoLocalAiDefaultTasks()
  demoLocalAiModelPath = '/demo/models/nexus-small-demo.gguf'
  demoLocalAiPromotedEvalId = ''
  demoLocalAiPromotedAt = ''
  demoLocalAiDataset = seedDemoLocalAiDataset()
  demoLocalAiEvals = seedDemoLocalAiEvals()
}

function seedDemoApiKeys(): RouterApiKey[] {
  const now = Date.now()
  return [
    {
      id: 'nrk_demo_laptop',
      name: 'Laptop tools',
      masked_key: 'nr_live_7Kd2…9f3c',
      rate_limit_per_minute: 60,
      requests: 14,
      created_at: new Date(now - 6 * 86_400_000).toISOString(),
      last_used_at: new Date(now - 4 * 60_000).toISOString(),
    },
    {
      id: 'nrk_demo_automation',
      name: 'Automation',
      masked_key: 'nr_live_Qm81…2b7e',
      rate_limit_per_minute: 30,
      requests: 4,
      created_at: new Date(now - 2 * 86_400_000).toISOString(),
      last_used_at: null,
    },
  ]
}

function seedDemoRequests(): RouterRequestLogRow[] {
  const now = Date.now()
  const at = (minutes: number) => new Date(now - minutes * 60_000).toISOString()
  return [
    {
      id: 1048,
      request_id: 'chatcmpl-demo-1048',
      created_at: at(2),
      source: 'api',
      task: 'coding',
      provider: 'groq',
      provider_name: 'Groq',
      model: 'openai/gpt-oss-120b',
      tokens_in: 1840,
      tokens_out: 412,
      latency_ms: 640,
      compressed_percent: 31.5,
      status: 'success',
      fallback_step: 1,
      error: null,
      stream: true,
    },
    {
      id: 1047,
      request_id: 'chatcmpl-demo-1047',
      created_at: at(6),
      source: 'chat',
      task: 'quick_chat',
      provider: 'groq',
      provider_name: 'Groq',
      model: 'llama-3.1-8b-instant',
      tokens_in: 320,
      tokens_out: 96,
      latency_ms: 280,
      compressed_percent: 0,
      status: 'success',
      fallback_step: 1,
      error: null,
      stream: true,
    },
    {
      id: 1046,
      request_id: 'chatcmpl-demo-1046',
      created_at: at(11),
      source: 'api',
      task: 'writing',
      provider: 'gemini',
      provider_name: 'Google Gemini',
      model: 'gemini-2.5-flash',
      tokens_in: 2260,
      tokens_out: 580,
      latency_ms: 1120,
      compressed_percent: 22.4,
      status: 'success',
      fallback_step: 1,
      error: null,
      stream: false,
    },
    {
      id: 1045,
      request_id: 'chatcmpl-demo-1045',
      created_at: at(17),
      source: 'api',
      task: 'reasoning',
      provider: 'gemini',
      provider_name: 'Google Gemini',
      model: 'gemini-2.5-pro',
      tokens_in: 3120,
      tokens_out: 0,
      latency_ms: 940,
      compressed_percent: 18.2,
      status: 'error',
      fallback_step: 2,
      error: 'The key hit its daily limit. Tried the next model.',
      stream: false,
    },
    {
      id: 1044,
      request_id: 'chatcmpl-demo-1044',
      created_at: at(24),
      source: 'chat',
      task: 'quick_chat',
      provider: 'openrouter',
      provider_name: 'OpenRouter',
      model: 'meta-llama/llama-3.3-70b-instruct:free',
      tokens_in: 410,
      tokens_out: 128,
      latency_ms: 520,
      compressed_percent: 0,
      status: 'success',
      fallback_step: 2,
      error: null,
      stream: true,
    },
    {
      id: 1043,
      request_id: 'chatcmpl-demo-1043',
      created_at: at(33),
      source: 'api',
      task: 'vision',
      provider: 'gemini',
      provider_name: 'Google Gemini',
      model: 'gemini-2.5-flash',
      tokens_in: 5120,
      tokens_out: 310,
      latency_ms: 1480,
      compressed_percent: 27.8,
      status: 'success',
      fallback_step: 1,
      error: null,
      stream: false,
    },
  ]
}

export function getDemoUser(): AuthUser {
  return clone(state.user)
}

function attachInstallGuard(): void {
  if (installGuardAttached || typeof window === 'undefined') {
    return
  }
  installGuardAttached = true
  window.addEventListener(
    'beforeinstallprompt',
    (event) => {
      if (!isDemoMode()) {
        return
      }
      event.preventDefault()
      event.stopImmediatePropagation()
    },
    true,
  )
}

/** Turn on the demo transport with a fresh sample workspace. */
export function activateDemo(): void {
  if (!isDemoMode()) {
    resetModelStatus()
    resetDemoState()
    setStorageScope('demo')
    setDemoTransport(demoRequest)
  } else {
    setStorageScope('demo')
  }
  attachInstallGuard()
}

function clone<T>(value: T): T {
  if (value === undefined) {
    return value
  }
  return JSON.parse(JSON.stringify(value)) as T
}

function asRecord(value: unknown): Payload {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
    ? (value as Payload)
    : {}
}

function text(value: unknown, fallback = ''): string {
  return typeof value === 'string' ? value : fallback
}

function numberValue(value: unknown, fallback = 0): number {
  return typeof value === 'number' && Number.isFinite(value) ? value : fallback
}

function nowIso(): string {
  return new Date().toISOString()
}

function todayKey(): string {
  return dateKeyOf(new Date())
}

function maxNumericId(rows: Array<{ id: number }>): number {
  return rows.reduce((highest, row) => Math.max(highest, row.id), 0) + 1
}

function nextStringId(prefix: string): string {
  const id = `${prefix}-demo-${state.counter}`
  state.counter += 1
  return id
}

function fail(message: string): never {
  throw new ApiError(message)
}

function notFound(what = 'record'): never {
  fail(`That sample ${what} is not in the demo workspace.`)
}

function sessionFor(user: AuthUser): AuthSession {
  return {
    auth_required: false,
    local: true,
    setup_required: false,
    user: clone(user),
    token: null,
  }
}

function userView(): AuthUser {
  return clone(state.user)
}

function currentTimeZone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'
  } catch {
    return 'UTC'
  }
}

function demoClock(): ClockInfo {
  const now = new Date()
  const timezone = text(state.user.timezone) || currentTimeZone()
  try {
    const day = new Intl.DateTimeFormat('en-US', {
      weekday: 'long',
      month: 'long',
      day: 'numeric',
      year: 'numeric',
      timeZone: timezone,
    }).format(now)
    const time = new Intl.DateTimeFormat('en-US', {
      hour: 'numeric',
      minute: '2-digit',
      timeZone: timezone,
      timeZoneName: 'short',
    }).format(now)
    return {
      now: now.toISOString(),
      timezone,
      date_line: `${day} · ${time} · ${timezone}`,
    }
  } catch {
    return { now: now.toISOString(), timezone, date_line: now.toDateString() }
  }
}

// ---------------------------------------------------------------- threads

function threadMember(thread: ThreadDetail): boolean {
  return thread.members.some((member) => member.id === state.user.id)
}

function threadSummary(thread: ThreadDetail): ThreadSummary {
  const last = thread.messages[thread.messages.length - 1] ?? null
  return {
    id: thread.id,
    name: thread.name,
    kind: thread.kind,
    created_by: thread.created_by,
    created_at: thread.created_at,
    updated_at: thread.updated_at,
    members: clone(thread.members),
    message_count: thread.messages.length,
    unread_count: thread.unread_count,
    is_member: threadMember(thread),
    last_message: last ? clone(last) : null,
  }
}

function listThreads(kind?: string): ThreadSummary[] {
  return state.threads
    .filter((thread) => (kind === 'direct' || kind === 'shared' ? thread.kind === kind : true))
    .map(threadSummary)
    .sort((a, b) => b.updated_at.localeCompare(a.updated_at))
}

function findThread(threadId: string): ThreadDetail {
  const thread = state.threads.find((item) => item.id === threadId)
  if (!thread) {
    notFound('thread')
  }
  return thread
}

function threadDetailView(thread: ThreadDetail): ThreadDetail {
  return {
    ...threadSummary(thread),
    messages: clone(thread.messages),
  }
}

function displayNameFromEmail(email: string): string {
  const local = email.split('@')[0] ?? 'Teammate'
  const words = local.split(/[._-]+/).filter(Boolean)
  if (words.length === 0) {
    return 'Teammate'
  }
  return words
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1).toLowerCase())
    .join(' ')
}

// ---------------------------------------------------------------- calls

function sortedCalls(): CallRecord[] {
  return [...state.calls].sort((a, b) => b.created_at.localeCompare(a.created_at))
}

// ---------------------------------------------------------------- ledger and payments

function sortedLedger(): LedgerEntry[] {
  return [...state.ledger].sort(
    (a, b) =>
      b.entry_date.localeCompare(a.entry_date) ||
      b.created_at.localeCompare(a.created_at),
  )
}

function sortedPayments(): PaymentEntry[] {
  return [...state.payments].sort(
    (a, b) =>
      b.entry_date.localeCompare(a.entry_date) ||
      b.created_at.localeCompare(a.created_at),
  )
}

// ---------------------------------------------------------------- email helpers

function maskSecret(value: string, prefix: string): string {
  const trimmed = value.trim()
  const tail = trimmed.slice(-4).padStart(4, '•')
  if (prefix) {
    return `${prefix}••••••••${tail}`
  }
  return `••••••••${tail}`
}

function emailRecipient(instruction: string): string {
  const found = instruction.match(/[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}/i)
  if (found) {
    return found[0]
  }
  const lower = instruction.toLowerCase()
  const known: Array<[string, string]> = [
    ['willow', 'hana@willowandstone.example'],
    ['harbor light', 'office@harborlightdental.example'],
    ['northside', 'shop@northsidebikes.example'],
    ['aster', 'mira@asteryoga.example'],
    ['bluebird', 'hello@bluebirdflorist.example'],
    ['summit', 'buyer@summitoutdoor.example'],
    ['elm street', 'hello@elmstreetbakery.example'],
    ['riverbend', 'events@riverbendbooks.example'],
  ]
  for (const [needle, email] of known) {
    if (lower.includes(needle)) {
      return email
    }
  }
  return 'hello@example.com'
}

function subjectFromInstruction(instruction: string): string {
  const words = instruction.replace(/\s+/g, ' ').trim().split(' ')
  const base = words.slice(0, 8).join(' ').replace(/[.,:;!?]+$/, '')
  if (!base) {
    return 'New draft'
  }
  return base.charAt(0).toUpperCase() + base.slice(1)
}

function bodyFromInstruction(instruction: string): string {
  const cleaned = instruction.replace(/\s+/g, ' ').trim()
  return [
    'Hi,',
    '',
    cleaned.endsWith('.') ? cleaned : `${cleaned}.`,
    '',
    'I kept this short so it is easy to reply. Let me know what works for you and I will take it from there.',
    '',
    'Best,',
    'Maya',
    'Cedar House Studio',
  ].join('\n')
}

function findEmail(emailId: string): EmailItem {
  const email = state.emails.find((item) => item.id === emailId)
  if (!email) {
    notFound('email')
  }
  return email
}

// ---------------------------------------------------------------- router helpers

const DEMO_ROUTING_MODES: RoutingMode[] = [
  'task',
  'priority',
  'cheapest',
  'round_robin',
  'fast',
  'smart',
]

const DEMO_ROUTING_STRATEGIES = [
  {
    id: 'task' as RoutingMode,
    label: 'Task-aware',
    detail: 'Picks the best connected model for the task, then falls back automatically.',
  },
  { id: 'priority' as RoutingMode, label: 'Priority', detail: 'Uses the provider priority order first.' },
  { id: 'cheapest' as RoutingMode, label: 'Cheapest first', detail: 'Tries free and keyless providers before paid ones.' },
  { id: 'round_robin' as RoutingMode, label: 'Round robin', detail: 'Spreads requests across connected providers in turn.' },
]

function demoRoutingOverview(): RoutingOverview {
  const strategy = DEMO_ROUTING_STRATEGIES.find((item) => item.id === state.routerMode)
  const pick = (label: string, summary: string) => {
    const [providerName = '', model = ''] = summary.split(' · ')
    return {
      id: label.toLowerCase().replace(/[^a-z]+/g, '_'),
      label,
      detail: '',
      provider: providerName.toLowerCase().replace(/[^a-z]+/g, ''),
      provider_name: providerName,
      model: model || null,
      summary,
    }
  }
  return {
    strategy: state.routerMode,
    strategy_label: strategy?.label ?? 'Task-aware',
    strategies: DEMO_ROUTING_STRATEGIES.map((item) => ({ ...item })),
    tasks: [
      pick('Coding', 'OpenRouter · z-ai/glm-5.3:free'),
      pick('Website building', 'OpenRouter · z-ai/glm-5.3:free'),
      pick('Writing', 'Google Gemini · gemini-3.8-flash'),
      pick('Quick chat', 'Groq · llama-3.1-8b-instant'),
      pick('Research and long context', 'Google Gemini · gemini-3.8-flash'),
      pick('Reasoning and math', 'Google Gemini · gemini-3.8-flash'),
      pick('Vision', 'Google Gemini · gemini-3.8-flash'),
    ],
    provider_health: {},
  }
}

const DEMO_BASE_USAGE: Record<
  string,
  { requests: number; tokens_in: number; tokens_out: number; minute: number }
> = {
  openrouter: { requests: 42, tokens_in: 18400, tokens_out: 9600, minute: 2 },
  groq: { requests: 312, tokens_in: 48200, tokens_out: 24100, minute: 3 },
  nvidia: { requests: 5, tokens_in: 2100, tokens_out: 900, minute: 2 },
  pollinations: { requests: 12, tokens_in: 3200, tokens_out: 1800, minute: 1 },
}

function demoLimitsFor(providerId: string) {
  if (providerId === 'openrouter') {
    return { requests_per_minute: 20, requests_per_day: 50, tokens_per_day: null }
  }
  if (providerId === 'nvidia') {
    return { requests_per_minute: 40, requests_per_day: null, tokens_per_day: null }
  }
  return { requests_per_minute: null, requests_per_day: null, tokens_per_day: null }
}

function demoUsageFor(providerId: string) {
  const limits = demoLimitsFor(providerId)
  const base = demoUsageReset.has(providerId)
    ? { requests: 0, tokens_in: 0, tokens_out: 0, minute: 0 }
    : DEMO_BASE_USAGE[providerId] ?? { requests: 0, tokens_in: 0, tokens_out: 0, minute: 0 }
  const tokensTotal = base.tokens_in + base.tokens_out
  const percent = (used: number, limit: number | null) =>
    limit && limit > 0 ? Math.round(Math.min((used / limit) * 100, 999) * 10) / 10 : null
  const lines = []
  if (limits.requests_per_minute !== null) {
    lines.push({
      kind: 'requests_per_minute',
      label: 'Requests per minute',
      used: base.minute,
      limit: limits.requests_per_minute,
      percent: percent(base.minute, limits.requests_per_minute),
    })
  }
  if (limits.requests_per_day !== null) {
    lines.push({
      kind: 'requests_per_day',
      label: 'Requests per day',
      used: base.requests,
      limit: limits.requests_per_day,
      percent: percent(base.requests, limits.requests_per_day),
    })
  }
  if (limits.tokens_per_day !== null) {
    lines.push({
      kind: 'tokens_per_day',
      label: 'Tokens per day',
      used: tokensTotal,
      limit: limits.tokens_per_day,
      percent: percent(tokensTotal, limits.tokens_per_day),
    })
  }
  const highest = lines.reduce((top, line) => Math.max(top, line.percent ?? 0), 0)
  const headline =
    limits.requests_per_day !== null
      ? `${base.requests} / ${limits.requests_per_day} today`
      : limits.tokens_per_day !== null
        ? `${tokensTotal} / ${limits.tokens_per_day} tokens today`
        : limits.requests_per_minute !== null
          ? `${base.minute} / ${limits.requests_per_minute} requests per minute`
          : 'No published limit'
  return {
    day: todayKey(),
    requests: base.requests,
    requests_last_minute: base.minute,
    tokens_in: base.tokens_in,
    tokens_out: base.tokens_out,
    tokens_total: tokensTotal,
    limits,
    published: lines.length > 0,
    limit_lines: lines,
    limit_percent: highest,
    near_limit: lines.some((line) => (line.percent ?? 0) >= 95),
    headline,
  }
}

function demoCompressionSummary() {
  return {
    week_start: todayKey(),
    week_end: todayKey(),
    requests: 38,
    tokens_before: 184000,
    tokens_after: 108000,
    saved_tokens: 76000,
    saved_percent: 41,
    sentence: 'Saved 41% of tokens this week',
    modes: {
      light: {
        requests: 23,
        tokens_before: 42000,
        tokens_after: 32000,
        saved_tokens: 10000,
        saved_percent: 24,
      },
      strong: {
        requests: 15,
        tokens_before: 142000,
        tokens_after: 76000,
        saved_tokens: 66000,
        saved_percent: 46,
      },
    },
  }
}

function demoModelCheck(): NonNullable<RouterStats['model_check']> {
  const active = state.keys.filter((key) => key.status === 'active').length
  const keys = state.keys.map((key) => ({
    key_id: key.id,
    key_label: key.label,
    provider: key.provider,
    provider_name: key.provider_name,
    key_kind: 'key' as const,
    status: key.status,
    models_unknown: true,
    models_error: null,
    models_listed: [],
    answered: [],
    failed: [],
    skipped: [],
  }))
  return {
    generated_at: nowIso(),
    run_id: 'demo-run',
    summary: {
      models_total: 0,
      models_answered: 0,
      models_failed: 0,
      models_not_tested: 0,
    },
    keys_saved: keys.length,
    keys_active: active,
    keys_answered: 0,
    keyless_routes_total: 0,
    keyless_routes_answered: 0,
    models_unknown: keys.length,
    providers: [],
    keys,
    models: [],
    job: null,
  }
}

function routerStats(): RouterStats {
  const activeKeys = state.keys.filter((key) => key.status === 'active')
  const lastProvider = 'groq'
  const keyless = DEMO_MODEL_LISTS.keyless
  const openrouterFree = DEMO_MODEL_LISTS.openrouter.filter((model) => model.free)
  return {
    mode: state.routerMode,
    routing: demoRoutingOverview(),
    usage_day: todayKey(),
    compression: demoCompressionSummary(),
    last_provider: lastProvider,
    total_keys: state.keys.length,
    active_keys: activeKeys.length,
    total_requests: state.keys.reduce((total, key) => total + key.requests, 0),
    total_tokens: state.keys.reduce((total, key) => total + key.tokens, 0),
    keys: clone(state.keys),
    providers: clone(DEMO_ROUTER_PROVIDERS),
    custom_providers: clone(state.customProviders),
    keyless: keyless.length
      ? [{ provider: 'pollinations', name: 'Pollinations', model: keyless[0].id }]
      : [],
    catalog: {
      synced_at: new Date(Date.now() - 60 * 60 * 1000).toISOString(),
      openrouter_free: openrouterFree.length,
      providers: new Set(openrouterFree.map((model) => model.provider)).size || 5,
    },
    grab: clone(state.grab),
    model_check: demoModelCheck(),
  }
}

function testResultFor(
  providerName: string,
  keyLabel: string,
  provider: string,
  model: string,
  latency: number,
  reply: string,
): RouterTestResult {
  return {
    reply,
    provider,
    provider_name: providerName,
    key_label: keyLabel,
    model,
    mode: state.routerMode,
    latency_ms: latency,
    tokens: 24,
  }
}

const ROLE_MODEL: Record<string, string> = {
  groq: 'llama-3.3-70b-versatile',
  cerebras: 'llama-3.1-8b',
  gemini: 'gemini-2.0-flash',
  mistral: 'mistral-small-latest',
  openrouter: 'meta-llama/llama-3.3-70b-instruct:free',
}

function routerModelLists(): RouterModelLists {
  const keyless = DEMO_MODEL_LISTS.keyless
  const openrouterFree = DEMO_MODEL_LISTS.openrouter.filter((model) => model.free)
  const captured = state.grab.captured_keys ?? []
  return {
    keyless: {
      provider: 'pollinations',
      provider_name: 'Pollinations',
      state: 'ready',
      models: clone(keyless),
    },
    openrouter: {
      count: openrouterFree.length,
      synced_at: new Date(Date.now() - 60 * 60 * 1000).toISOString(),
      source: 'saved',
      models: clone(DEMO_MODEL_LISTS.openrouter),
    },
    grab: {
      state: state.grab.finished ? 'finished' : 'watching',
      watching_for: [
        { provider: 'groq', name: 'Groq', url: 'https://console.groq.com/keys', automatic: true },
        { provider: 'cerebras', name: 'Cerebras', url: 'https://cloud.cerebras.ai/', automatic: true },
        { provider: 'gemini', name: 'Google Gemini', url: 'https://aistudio.google.com/apikey', automatic: true },
        { provider: 'mistral', name: 'Mistral', url: 'https://console.mistral.ai/api-keys', automatic: false },
        { provider: 'openrouter', name: 'OpenRouter', url: 'https://openrouter.ai/keys', automatic: true },
      ],
      last_result: {
        finished: state.grab.finished,
        seconds: state.grab.seconds,
        captured: state.grab.captured,
        captured_keys: clone(captured),
        portals_opened: state.grab.portals_opened ?? null,
        errors: [...state.grab.errors],
      },
    },
  }
}

const DEMO_CATALOG_PROVIDERS = [
  {
    id: 'pollinations',
    name: 'Pollinations',
    tier: 'keyless',
    tier_label: 'Keyless',
    keyless: true,
    key_url: null,
    good_for: 'Instant free chat and image generation with no account.',
    models: ['openai'],
    free_note: 'Free, no key. One reply every 45 seconds per IP.',
    base_url: 'https://text.pollinations.ai/openai',
  },
  {
    id: 'aihorde',
    name: 'AI Horde',
    tier: 'keyless',
    tier_label: 'Keyless',
    keyless: true,
    key_url: null,
    good_for: 'Crowdsourced open models on a shared volunteer queue. Good for casual chat; replies can be slow.',
    models: ['koboldcpp/Apertus-v1.5-8B', 'Qwen/Qwen3.8-Flash-Next'],
    free_note: 'Free, no key. Shared queue; slower than keyed providers.',
    base_url: 'https://oai.aihorde.net/v1',
  },
  {
    id: 'kilo',
    name: 'Kilo Gateway',
    tier: 'keyless',
    tier_label: 'Keyless',
    keyless: true,
    key_url: null,
    good_for: 'Free keyless gateway with strong coding models and a free auto router.',
    models: ['kilo-auto/free', 'nvidia/nemotron-3-ultra-550b-a55b:free', 'nvidia/nemotron-3.5-lightning:free'],
    free_note: 'Free, no key. About 200 requests per hour per IP.',
    base_url: 'https://ai-gateway.kilo.ai/api/v1',
  },
  {
    id: 'ovh',
    name: 'OVHcloud AI Endpoints',
    tier: 'keyless',
    tier_label: 'Keyless',
    keyless: true,
    key_url: null,
    good_for: 'EU-hosted open coding models with no account or key.',
    models: ['Qwen3.5-397B-A17B', 'Qwen3.8-27B', 'DeepSeek-V4.1-Flash-1017'],
    free_note: 'Free, no key. 2 requests per minute per IP and model.',
    base_url: 'https://oai.endpoints.kepler.ai.cloud.ovh.net/v1',
  },
  {
    id: 'groq',
    name: 'Groq',
    tier: 'free',
    tier_label: 'Free tier',
    keyless: false,
    key_url: 'https://console.groq.com/keys',
    good_for: 'Very fast open models and Whisper speech-to-text.',
    models: ['openai/gpt-oss-120b', 'qwen/qwen3.8-27b', 'llama-3.3-70b-versatile', 'llama-3.1-8b-instant'],
    free_note: 'Free plan with per-model daily token limits.',
    base_url: 'https://api.groq.com/openai/v1',
  },
  {
    id: 'cerebras',
    name: 'Cerebras',
    tier: 'free',
    tier_label: 'Free tier',
    keyless: false,
    key_url: 'https://cloud.cerebras.ai/',
    good_for: 'Ultra-fast inference for open models with a free starting credit.',
    models: ['gpt-oss-120b', 'qwen-3.8-27b', 'inkling-2-small'],
    free_note: 'One-time $5 starting credit; sign in and open API Keys in the console.',
    base_url: 'https://api.cerebras.ai/v1',
  },
  {
    id: 'gemini',
    name: 'Google Gemini',
    tier: 'free',
    tier_label: 'Free tier',
    keyless: false,
    key_url: 'https://aistudio.google.com/apikey',
    good_for: 'Large-context chat, vision and video with a Google AI Studio key.',
    models: ['gemini-3.8-flash', 'gemini-3.5-flash-lite', 'gemini-4-hydrogen'],
    free_note: 'Free tier through Google AI Studio; daily and regional limits apply.',
    base_url: 'https://generativelanguage.googleapis.com/v1beta/openai',
  },
  {
    id: 'openrouter',
    name: 'OpenRouter',
    tier: 'free',
    tier_label: 'Free tier',
    keyless: false,
    key_url: 'https://openrouter.ai/keys',
    good_for: 'One key for many models, including a rotating set of $0 :free models.',
    models: ['z-ai/glm-5.3:free', 'nvidia/nemotron-3-ultra-550b-a55b:free', 'nvidia/nemotron-3.5-lightning:free'],
    free_note: 'Free models use the :free suffix with daily request limits.',
    base_url: 'https://openrouter.ai/api/v1',
  },
  {
    id: 'nvidia',
    name: 'NVIDIA NIM',
    tier: 'free',
    tier_label: 'Free tier',
    keyless: false,
    key_url: 'https://build.nvidia.com/settings/api-keys',
    good_for: 'Hosted open coding models on NVIDIA\'s developer API.',
    models: ['moonshotai/kimi-k3.1-pro', 'z-ai/glm-5.3-flash', 'nvidia/nemotron-3-ultra-550b-a55b'],
    free_note: 'Free developer access with about 40 requests per minute.',
    base_url: 'https://integrate.api.nvidia.com/v1',
  },
  {
    id: 'deepinfra',
    name: 'DeepInfra',
    tier: 'free',
    tier_label: 'Free tier',
    keyless: false,
    key_url: 'https://deepinfra.com/dash/keys',
    good_for: 'Hosted open coding models with OpenAI-compatible chat and reasoning.',
    models: ['Qwen/Qwen3-Coder-480B-A35B-Instruct-Turbo', 'deepseek-ai/DeepSeek-V4.1-Flash-1214', 'zai-org/GLM-5.3'],
    free_note: 'Free signup credits for API testing and model exploration.',
    base_url: 'https://api.deepinfra.com/v1/openai',
  },
  {
    id: 'zai',
    name: 'Z.ai (GLM)',
    tier: 'free',
    tier_label: 'Free tier',
    keyless: false,
    key_url: 'https://z.ai/manage-apikey/apikey-list',
    good_for: 'Free GLM Flash coding models with a standard Z.ai API key.',
    models: ['glm-4.7-flash', 'glm-4.5-flash', 'glm-4.6v-flash'],
    free_note: 'GLM Flash models are free; no card required.',
    base_url: 'https://api.z.ai/api/paas/v4',
  },
  {
    id: 'cloudflare',
    name: 'Cloudflare Workers AI',
    tier: 'free',
    tier_label: 'Free tier',
    keyless: false,
    key_url: 'https://dash.cloudflare.com/profile/api-tokens',
    good_for: 'Free daily Workers AI allowance with Qwen, GLM, GPT-OSS and DeepSeek.',
    models: ['@cf/qwen/qwen3.8-27b', '@cf/openai/gpt-oss-120b', '@cf/zai-org/glm-4.7-flash'],
    free_note: '10,000 Neurons per day free. Replace {account_id} in the base URL with your Cloudflare account ID.',
    base_url: 'https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/v1',
    base_url_editable: true,
    base_url_note: 'Replace {account_id} with your Cloudflare account ID.',
  },
  {
    id: 'sambanova',
    name: 'SambaNova',
    tier: 'free',
    tier_label: 'Free tier',
    keyless: false,
    key_url: 'https://cloud.sambanova.ai/apis',
    good_for: 'Fast GLM, MiniMax and other open models on SambaNova Cloud.',
    models: ['GLM-5.3', 'MiniMax-M3.1-Flash', 'gpt-oss-120b'],
    free_note: '$5 free credits on signup for 30 days; no card required.',
    base_url: 'https://api.sambanova.ai/v1',
  },
  {
    id: 'cohere',
    name: 'Cohere',
    tier: 'free',
    tier_label: 'Free tier',
    keyless: false,
    key_url: 'https://dashboard.cohere.com/api-keys',
    good_for: 'Command models for chat, reasoning and retrieval-friendly answers.',
    models: ['command-a-03-2025', 'north-mini-code', 'command-r7b-12-2024'],
    free_note: 'Free trial key: 1,000 API calls per month for testing.',
    base_url: 'https://api.cohere.com/compatibility/v1',
  },
  {
    id: 'freellmapi',
    name: 'FreeLLMAPI',
    tier: 'free',
    tier_label: 'Free tier',
    keyless: false,
    key_url: 'https://freellmapi.co/',
    good_for: 'One self-hosted key for hundreds of free models, including GPT Astra 6.2 and coding routers.',
    models: ['auto', 'auto:coding', 'gpt-6.2-astra', 'glm-5.3:free', 'qwen3-coder-free', 'deepseek-v4.1-flash', 'gemini-3.8-flash'],
    free_note: 'Self-hosted router: one key exposes all models from your instance. Edit the base URL to your instance.',
    base_url: 'https://freellmapi.co/v1',
    base_url_editable: true,
    base_url_note: 'FreeLLMAPI is self-hosted. freellmapi.co has no hosted chat API; paste your instance URL.',
    allow_custom_models: true,
  },
  {
    id: 'openai',
    name: 'OpenAI',
    tier: 'paid',
    tier_label: 'Paid',
    keyless: false,
    key_url: 'https://platform.openai.com/api-keys',
    good_for: "OpenAI's GPT models through the official API.",
    models: ['gpt-5.4-mini', 'gpt-5.4'],
    free_note: 'Paid API usage; prepaid credits or billing required.',
    base_url: 'https://api.openai.com/v1',
  },
  {
    id: 'xai',
    name: 'xAI (Grok)',
    tier: 'paid',
    tier_label: 'Paid',
    keyless: false,
    key_url: 'https://console.x.ai/team/default/api-keys',
    good_for: "Grok models through xAI's OpenAI-compatible API.",
    models: ['grok-4.3', 'grok-4.6'],
    free_note: 'Paid API usage; add credits to the xAI console.',
    base_url: 'https://api.x.ai/v1',
  },
  {
    id: 'mistral',
    name: 'Mistral',
    tier: 'paid',
    tier_label: 'Paid',
    keyless: false,
    key_url: 'https://console.mistral.ai/api-keys',
    good_for: 'General chat, coding and vision with the Mistral API.',
    models: ['mistral-small-latest', 'mistral-large-latest', 'devstral-2512'],
    free_note: "Paid API; Mistral's free API ended in November 2026.",
    base_url: 'https://api.mistral.ai/v1',
  },
]

const DEMO_TASK_DEFS: Array<{ id: string; label: string; detail: string }> = [
  { id: 'quick_chat', label: 'Quick chat', detail: 'Short everyday questions and fast replies.' },
  { id: 'coding', label: 'Coding', detail: 'Code writing, debugging and refactors.' },
  { id: 'writing', label: 'Writing', detail: 'Drafting, editing and polishing text.' },
  { id: 'research', label: 'Research', detail: 'Multi-step lookups and summaries.' },
  { id: 'reasoning', label: 'Reasoning', detail: 'Hard problems that need more thought.' },
  { id: 'vision', label: 'Vision', detail: 'Images, screenshots and visual questions.' },
]

const DEMO_TASK_DEFAULTS: Record<string, Array<[string, string]>> = {
  quick_chat: [
    ['groq', 'llama-3.1-8b-instant'],
    ['gemini', 'gemini-3.5-flash-lite'],
    ['cerebras', 'gpt-oss-120b'],
  ],
  coding: [
    ['freellmapi', 'auto:coding'],
    ['openrouter', 'z-ai/glm-5.3:free'],
    ['nvidia', 'moonshotai/kimi-k3.1-pro'],
    ['deepinfra', 'Qwen/Qwen3-Coder-480B-A35B-Instruct-Turbo'],
  ],
  writing: [
    ['gemini', 'gemini-3.8-flash'],
    ['freellmapi', 'auto'],
    ['openrouter', 'z-ai/glm-5.3:free'],
  ],
  research: [
    ['gemini', 'gemini-3.8-flash'],
    ['freellmapi', 'auto'],
    ['nvidia', 'moonshotai/kimi-k3.1-pro'],
  ],
  reasoning: [
    ['gemini', 'gemini-3.8-flash'],
    ['freellmapi', 'auto'],
    ['nvidia', 'moonshotai/kimi-k3.1-pro'],
  ],
  vision: [
    ['gemini', 'gemini-3.8-flash'],
    ['openrouter', 'nvidia/nemotron-3.5-super-vl:free'],
    ['nvidia', 'nvidia/nemotron-3.5-super-vl-120b-a12b'],
  ],
}

function demoProviderName(providerId: string): string {
  const catalog = DEMO_CATALOG_PROVIDERS.find((item) => item.id === providerId)
  if (catalog) return catalog.name
  const pool = DEMO_ROUTER_PROVIDERS.find((item) => item.id === providerId)
  return pool?.name ?? providerId
}

function demoComboConnected(providerId: string): boolean {
  return state.keys.some(
    (key) =>
      !key.custom &&
      key.provider === providerId &&
      key.status !== 'invalid' &&
      key.status !== 'untested',
  )
}

function demoComboStep(providerId: string, model: string): RouterComboStep {
  const connected = demoComboConnected(providerId)
  return {
    provider: providerId,
    provider_name: demoProviderName(providerId),
    model,
    connected,
    available: connected,
  }
}

function demoTaskCombos(): RouterCombos {
  const seen = new Set<string>()
  const options: RouterComboStep[] = []
  const addOption = (providerId: string, model: string) => {
    const key = `${providerId}\u0000${model}`
    if (seen.has(key)) return
    seen.add(key)
    options.push(demoComboStep(providerId, model))
  }
  Object.values(DEMO_TASK_DEFAULTS).forEach((chain) => {
    chain.forEach(([providerId, model]) => addOption(providerId, model))
  })
  DEMO_CATALOG_PROVIDERS.filter((item) => !item.keyless).forEach((item) => {
    item.models.forEach((model) => addOption(item.id, model))
  })
  options.sort((a, b) => {
    if (Boolean(a.available) !== Boolean(b.available)) return a.available ? -1 : 1
    return `${a.provider_name} ${a.model}`.localeCompare(`${b.provider_name} ${b.model}`)
  })
  const tasks = DEMO_TASK_DEFS.map((task) => {
    const defaults = DEMO_TASK_DEFAULTS[task.id] ?? []
    const custom = demoCustomCombos[task.id]
    const source: RouterComboStep[] =
      custom && custom.length
        ? custom
        : defaults.map(([provider, model]) => ({ provider, model }))
    return {
      ...task,
      customized: Boolean(custom && custom.length),
      chain: source.map((step) => demoComboStep(step.provider, step.model)),
      default_chain: defaults.map(([providerId, model]) => demoComboStep(providerId, model)),
    }
  })
  return { tasks, options }
}

function demoRequestsPayload(query: URLSearchParams): RouterRequests {
  const providerFilter = query.get('provider') || 'all'
  const statusFilter = query.get('status') || 'all'
  const requestedLimit = Number(query.get('limit') ?? 100)
  const limit = Math.min(100, Math.max(1, Number.isFinite(requestedLimit) ? Math.floor(requestedLimit) : 100))
  const filtered = demoRequests.filter((row) => {
    if (providerFilter !== 'all' && row.provider !== providerFilter) return false
    if (statusFilter !== 'all' && row.status !== statusFilter) return false
    return true
  })
  const sorted = [...filtered].sort((a, b) => b.created_at.localeCompare(a.created_at))
  const tokensIn = demoRequests.reduce((sum, row) => sum + row.tokens_in, 0)
  const tokensOut = demoRequests.reduce((sum, row) => sum + row.tokens_out, 0)
  const compressedRequests = demoRequests.filter((row) => row.compressed_percent > 0).length
  const tokensBefore = Math.round(
    demoRequests.reduce(
      (sum, row) => sum + (row.compressed_percent > 0 ? row.tokens_in / (1 - row.compressed_percent / 100) : row.tokens_in),
      0,
    ),
  )
  const tokensSaved = Math.max(0, tokensBefore - tokensIn)
  const providerMap = new Map<string, RouterRequestProviderStats>()
  for (const row of demoRequests) {
    const current = providerMap.get(row.provider) ?? {
      provider: row.provider,
      provider_name: row.provider_name,
      requests: 0,
      success_rate: 0,
      avg_latency_ms: 0,
      tokens_in: 0,
      tokens_out: 0,
    }
    current.requests += 1
    current.avg_latency_ms += row.latency_ms
    current.tokens_in += row.tokens_in
    current.tokens_out += row.tokens_out
    providerMap.set(row.provider, current)
  }
  const providers = [...providerMap.values()]
    .map((item) => {
      const rows = demoRequests.filter((row) => row.provider === item.provider)
      const successes = rows.filter((row) => row.status === 'success').length
      return {
        ...item,
        success_rate: rows.length ? Math.round((successes / rows.length) * 1000) / 10 : 0,
        avg_latency_ms: rows.length ? Math.round(item.avg_latency_ms / rows.length) : 0,
      }
    })
    .sort((a, b) => b.requests - a.requests)
  const successes = demoRequests.filter((row) => row.status === 'success').length
  const stats: RouterRequestStats = {
    requests: demoRequests.length,
    successes,
    errors: demoRequests.length - successes,
    success_rate: demoRequests.length
      ? Math.round((successes / demoRequests.length) * 1000) / 10
      : 0,
    avg_latency_ms: demoRequests.length
      ? Math.round(
          demoRequests.reduce((sum, row) => sum + row.latency_ms, 0) / demoRequests.length,
        )
      : 0,
    tokens_in: tokensIn,
    tokens_out: tokensOut,
    compression_requests: compressedRequests,
    tokens_before: tokensBefore,
    tokens_saved: tokensSaved,
    compression_percent: tokensBefore ? Math.round((tokensSaved / tokensBefore) * 1000) / 10 : 0,
    providers,
  }
  const filterProviders = [...new Map(demoRequests.map((row) => [row.provider, row.provider_name])).entries()]
    .map(([id, name]) => ({ id, name }))
    .sort((a, b) => a.name.localeCompare(b.name))
  return {
    items: sorted.slice(0, limit),
    total: sorted.length,
    limit,
    filters: { providers: filterProviders, statuses: ['success', 'error'] },
    stats,
  }
}

const DEMO_NEXUSROUTE_PROVIDERS = [
  {
    id: 'cloudflare-playground',
    name: 'Cloudflare AI Playground',
    tier: 'keyless' as const,
    tier_label: 'Keyless',
    keyless: true,
    key_url: null,
    good_for: 'Free Cloudflare Playground models (cfp/*) with no account or API key.',
    models: ['cfp/glm-5.2', 'cfp/kimi-k2.7-code', 'cfp/deepseek-v4-pro', 'cfp/gpt-oss-120b'],
    free_note: 'Free, no key. Anonymous browser session; rate limits apply per IP.',
    base_url: 'https://playground.ai.cloudflare.com',
    source: 'nexusroute',
  },
  {
    id: 'veoaifree-web',
    name: 'Veo AI Free',
    tier: 'keyless' as const,
    tier_label: 'Keyless',
    keyless: true,
    key_url: null,
    good_for: 'Free video generation with VEO 3.1 and Seedance.',
    models: ['veo-3.1', 'seedance'],
    free_note: 'Free, no key. Six requests per hour per IP.',
    base_url: 'https://veoaifree.com',
    source: 'nexusroute',
  },
  {
    id: 'bilibili-index-translate',
    name: 'Bilibili Index Translate',
    tier: 'keyless' as const,
    tier_label: 'Keyless',
    keyless: true,
    key_url: null,
    good_for: 'Free translation and language tasks from Bilibili Index.',
    models: ['bilibili-index-translate'],
    free_note: 'Free, no key. Shared public endpoint.',
    base_url: 'https://index-translate.bilibili.com',
    source: 'nexusroute',
  },
]

function demoCatalogProvider(
  seed: (typeof DEMO_CATALOG_PROVIDERS)[number] & { source?: string },
) {
  const matching = state.keys.filter(
    (key) => !key.custom && key.provider === seed.id,
  )
  let providerState: 'connected' | 'not_connected' | 'error' = 'not_connected'
  let maskedKey: string | null = null
  let lastError: string | null = null
  if (seed.keyless) {
    providerState = demoKeylessEnabled.has(seed.id) ? 'connected' : 'not_connected'
  } else if (matching.length) {
    const working = matching.find(
      (key) => key.status !== 'invalid' && key.status !== 'untested',
    )
    if (working) {
      providerState = 'connected'
      maskedKey = working.masked_key
    } else {
      providerState = 'error'
      maskedKey = matching[0].masked_key
      lastError = matching[0].last_error ?? 'The provider key did not work.'
    }
  }
  const customModels = matching.flatMap((key) => key.models ?? [])
  const models = Array.from(new Set([...seed.models, ...customModels]))
  return {
    ...seed,
    models,
    model_count: models.length,
    live_model_count: seed.id === 'freellmapi' && matching.length ? models.length : 0,
    custom_models: Array.from(new Set(customModels)),
    base_url_editable: Boolean((seed as { base_url_editable?: boolean }).base_url_editable),
    base_url_note: String((seed as { base_url_note?: string }).base_url_note ?? ''),
    allow_custom_models: Boolean((seed as { allow_custom_models?: boolean }).allow_custom_models),
    state: providerState,
    working: providerState === 'connected',
    masked_key: maskedKey,
    connected_keys: matching.length,
    keys: matching.map((key) => ({
      id: key.id,
      label: key.label,
      masked_key: key.masked_key,
      status: key.status,
      cooldown_remaining: key.cooldown_remaining,
      requests: key.requests,
      last_latency_ms: key.last_latency_ms,
      last_error: key.last_error,
    })),
    last_error: lastError,
    source: seed.source ?? 'curated',
    limits: demoLimitsFor(seed.id),
    usage: demoUsageFor(seed.id),
    health: {
      state: providerState === 'connected' ? 'healthy' : 'not_connected',
      label: providerState === 'connected' ? 'Healthy' : 'Not connected',
      detail: providerState === 'connected' ? 'Ready for requests.' : null,
      cooldown_remaining: 0,
      successes: 0,
      failures: 0,
      timeouts: 0,
      rate_limits: 0,
      consecutive_failures: 0,
      last_success_at: null,
      last_failure_at: null,
      last_timeout_at: null,
      last_rate_limit_at: null,
      last_error: null,
      last_latency_ms: 0,
    },
  }
}

function demoCatalogSyncState() {
  return {
    last_checked_at: demoCatalogLastChecked,
    source_commit: demoCatalogLastChecked
      ? '094a1aa1c0b2c54a4c4e3065948b3d4e9c1d0165'
      : null,
    source_tag: demoCatalogLastChecked ? 'v3.8.53' : null,
    source_release_name: demoCatalogLastChecked ? 'NexusRoute v3.8.53' : null,
    source_repo: 'cheaper-inference/OmniRoute',
    source_repo_url: 'https://github.com/cheaper-inference/OmniRoute',
    pending: [],
    pending_count: 0,
    applyable_count: 0,
    applied: [],
    applied_count: 0,
    errors: [],
    files: [],
    docs: {},
  }
}

function routerProviderCatalog() {
  const seeds = demoNexusRoutePulled
    ? [...DEMO_CATALOG_PROVIDERS, ...DEMO_NEXUSROUTE_PROVIDERS]
    : DEMO_CATALOG_PROVIDERS
  const providers = seeds.map(demoCatalogProvider)
  const groups = (['keyless', 'free', 'paid'] as const).map((tier) => ({
    id: tier,
    title:
      tier === 'keyless'
        ? 'Ready with one click (no key)'
        : tier === 'free'
          ? 'Free tier — add a key'
          : 'Paid — add a key',
    providers: providers.filter((provider) => provider.tier === tier),
  }))
  return {
    groups,
    providers,
    counts: {
      keyless: providers.filter((provider) => provider.tier === 'keyless').length,
      free: providers.filter((provider) => provider.tier === 'free').length,
      paid: providers.filter((provider) => provider.tier === 'paid').length,
      total: providers.length,
    },
    routing: demoRoutingOverview(),
    usage_day: todayKey(),
    compression: demoCompressionSummary(),
    sync: demoCatalogSyncState(),
    nexusroute: {
      pulled_at: demoNexusRoutePulled ? nowIso() : null,
      combos: demoNexusRoutePulled
        ? [{ id: 'combo_free', name: 'Free stack', models: ['cfp/glm-5.2', 'pollinations/openai'], strategy: 'fallback' }]
        : [],
      imported: demoNexusRoutePulled ? 4 : 0,
    },
    can_manage: true,
    notice:
      'Provider metadata derived from OmniRoute, Copyright (c) 2026 diegosouzapw, used under the MIT License.',
    rule:
      'Only providers that work from a hosted server with an API key or with no key are listed. Web-cookie, OAuth-subscription, local CLI and local-install providers are excluded.',
    source: {
      repo: 'cheaper-inference/OmniRoute',
      repo_url: 'https://github.com/cheaper-inference/OmniRoute',
      baseline_commit: '094a1aa1c0b2c54a4c4e3065948b3d4e9c1d0165',
      license: 'MIT',
      copyright: 'Copyright (c) 2026 diegosouzapw',
    },
  }
}

function demoPicker(): RouterPicker {
  const providers: RouterPicker['providers'] = []
  const flat: RouterPicker['models'] = []
  const add = (
    id: string,
    name: string,
    keyless: boolean,
    models: string[],
  ) => {
    const rows = models.map((model) => ({
      id: model,
      provider: id,
      provider_name: name,
      label: `${name} · ${model}`,
      free: true,
      keyless,
    }))
    providers.push({
      id,
      name,
      keyless,
      connected: true,
      model_count: rows.length,
      models: rows,
    })
    flat.push(...rows)
  }
  for (const seed of DEMO_CATALOG_PROVIDERS) {
    const provider = demoCatalogProvider(seed)
    if (!provider.working) continue
    add(seed.id, seed.name, seed.keyless, provider.models)
  }
  for (const custom of state.customProviders) {
    if (custom.status === 'invalid' || custom.status === 'untested') continue
    add(custom.provider, custom.label, false, custom.models ?? [])
  }
  return { providers, models: flat, total_models: flat.length }
}

const DEMO_LINK_ALL_SPECS = [
  { id: 'openrouter', name: 'OpenRouter', method: 'oauth', key_url: 'https://openrouter.ai/keys', description: 'Sign in with OpenRouter consent on the hosted app. Nexus creates a free API key and tests it.' },
  { id: 'gemini', name: 'Google Gemini', method: 'key_page', key_url: 'https://aistudio.google.com/apikey', description: 'Open Google AI Studio, create a free key, then paste it here.' },
  { id: 'groq', name: 'Groq', method: 'key_page', key_url: 'https://console.groq.com/keys', description: 'Open Groq Console, create a free key, then paste it here.' },
  { id: 'cerebras', name: 'Cerebras', method: 'key_page', key_url: 'https://cloud.cerebras.ai/', description: 'Open the Cerebras console, create a key, then paste it here.' },
  { id: 'mistral', name: 'Mistral', method: 'key_page', key_url: 'https://console.mistral.ai/api-keys', description: 'Open Mistral API keys, create a free key, then paste it here.' },
  { id: 'nvidia', name: 'NVIDIA NIM', method: 'key_page', key_url: 'https://build.nvidia.com/settings/api-keys', description: 'Open NVIDIA API keys, create a free developer key, then paste it here.' },
  { id: 'cohere', name: 'Cohere', method: 'key_page', key_url: 'https://dashboard.cohere.com/api-keys', description: 'Open Cohere API keys, create a trial key, then paste it here.' },
  { id: 'sambanova', name: 'SambaNova', method: 'key_page', key_url: 'https://cloud.sambanova.ai/apis', description: 'Open SambaNova API keys, create a key, then paste it here.' },
  { id: 'deepinfra', name: 'DeepInfra', method: 'key_page', key_url: 'https://deepinfra.com/dash/keys', description: 'Open DeepInfra keys, create a key, then paste it here.' },
  { id: 'zai', name: 'Z.ai (GLM)', method: 'key_page', key_url: 'https://z.ai/manage-apikey/apikey-list', description: 'Open Z.ai API keys, create a key, then paste it here.' },
] as const

function demoLinkAllStatus() {
  const steps = DEMO_LINK_ALL_SPECS.map((spec) => {
    const matches = state.keys.filter(
      (key) => !key.custom && key.provider === spec.id,
    )
    const error = demoLinkAllErrors.get(spec.id)
    const status = matches.length
      ? 'linked'
      : error
        ? 'error'
        : demoLinkAllSkipped.has(spec.id)
          ? 'skipped'
          : 'needs_key'
    const message = matches.length
      ? 'Linked and tested.'
      : error ||
        (status === 'skipped'
          ? 'Skipped. You can retry this step any time.'
          : spec.description)
    return {
      id: spec.id,
      name: spec.name,
      method: spec.method,
      status,
      key_url: spec.key_url,
      description: spec.description,
      message,
      masked_key: matches[0]?.masked_key ?? null,
      connected_keys: matches.length,
      last_error: status === 'error' ? message : null,
    }
  })
  const counts: Record<string, number> = { linked: 0, needs_key: 0, skipped: 0, error: 0 }
  for (const item of steps) counts[item.status] += 1
  return {
    steps,
    counts,
    total: steps.length,
    oauth: {
      openrouter: {
        ready: false,
        callback_path: '/api/router/link-all/oauth/openrouter/callback',
        callback_url: '',
        note: 'OAuth consent needs the hosted app. The demo uses the key-page steps.',
      },
    },
  }
}

function demoCatalogAction(
  providerId: string,
  action: string,
  method: string,
  payload: Payload,
) {
  const seed = DEMO_CATALOG_PROVIDERS.find((item) => item.id === providerId)
  if (!seed) {
    fail('That provider is not in the demo catalog.')
  }
  if (seed.keyless) {
    if (action === 'enable' && method === 'POST') {
      demoKeylessEnabled.add(seed.id)
      const provider = demoCatalogProvider(seed)
      return {
        provider_id: seed.id,
        provider,
        worked: true,
        error: null,
        reply: null,
        model: null,
        latency_ms: 0,
        tokens: 0,
        message: `${seed.name} is enabled. It needs no key and is ready for auto-routing.`,
      }
    }
  }
  if (action === 'connect') {
    const apiKey = text(payload.api_key).trim()
    if (apiKey.length < 8) {
      fail('That API key is too short or contains spaces.')
    }
    const chosenModel = text(payload.model).trim() || seed.models[0]
    const existing = state.keys.filter(
      (key) => !key.custom && key.provider === seed.id,
    ).length
    const customModels = text(payload.model).trim() ? [text(payload.model).trim()] : []
    state.keys.push({
      id: nextStringId('key'),
      label:
        text(payload.label).trim().slice(0, 60) ||
        (existing > 0 ? `${seed.name} key ${existing + 1}` : `${seed.name} key`),
      provider: seed.id,
      provider_name: seed.name,
      masked_key: maskDemoKey(apiKey),
      status: 'active',
      cooldown_remaining: 0,
      requests: 0,
      tokens: 0,
      last_latency_ms: 240,
      last_error: null,
      read_only: false,
      selected_model: chosenModel,
      models: customModels,
      model_count: seed.models.length + customModels.length,
    })
    const provider = demoCatalogProvider(seed)
    return {
      provider_id: seed.id,
      provider,
      worked: true,
      error: null,
      reply: 'OK',
      model: chosenModel,
      model_count: provider.model_count,
      live_model_count: provider.live_model_count,
      latency_ms: 240,
      tokens: 4,
      message: `Connected ${seed.name}. Test worked.`,
    }
  }
  if (action === 'models') {
    const modelId = text(payload.model).trim()
    if (!modelId) {
      fail('Type a model id first.')
    }
    const matching = state.keys.filter((key) => !key.custom && key.provider === seed.id)
    if (!matching.length) {
      fail(`Connect ${seed.name} first.`)
    }
    matching.forEach((key) => {
      key.models = Array.from(new Set([...(key.models ?? []), modelId]))
    })
    const provider = demoCatalogProvider(seed)
    return {
      provider_id: seed.id,
      provider,
      model: modelId,
      model_count: provider.model_count,
      message: `Added ${modelId} to ${seed.name}.`,
    }
  }
  if (action === 'test') {
    const provider = demoCatalogProvider(seed)
    if (provider.state !== 'connected') {
      fail(`No key is saved for ${seed.name}.`)
    }
    return {
      provider_id: seed.id,
      provider,
      worked: true,
      error: null,
      reply: 'OK',
      model: seed.models[0],
      model_count: provider.model_count,
      live_model_count: provider.live_model_count,
      latency_ms: 220,
      tokens: 4,
      message: `${seed.name} works. The key is in your pool.`,
    }
  }
  fail(`Demo mode does not handle ${action}.`)
}

// ---------------------------------------------------------------- leaderboard

type LeaderRowSeed = [
  userId: string,
  name: string,
  chatMessages: number,
  teamMessages: number,
  chats: number,
  reminders: number,
]

const LEADER_ROWS: Record<LeaderboardPeriod, LeaderRowSeed[]> = {
  daily: [
    ['user-maya', 'Maya Chen', 4, 2, 1, 1],
    ['user-jordan', 'Jordan Lee', 3, 2, 0, 1],
    ['user-priya', 'Priya Shah', 2, 1, 1, 0],
    ['user-theo', 'Theo Martins', 1, 2, 0, 0],
    ['user-ava', 'Ava Brooks', 1, 1, 0, 0],
    ['user-sam', 'Sam Rivera', 0, 0, 0, 0],
  ],
  weekly: [
    ['user-maya', 'Maya Chen', 11, 7, 2, 2],
    ['user-jordan', 'Jordan Lee', 8, 6, 1, 2],
    ['user-priya', 'Priya Shah', 6, 5, 1, 1],
    ['user-theo', 'Theo Martins', 4, 4, 1, 1],
    ['user-ava', 'Ava Brooks', 3, 3, 1, 1],
    ['user-sam', 'Sam Rivera', 2, 2, 0, 1],
  ],
  monthly: [
    ['user-maya', 'Maya Chen', 41, 22, 6, 8],
    ['user-jordan', 'Jordan Lee', 28, 24, 4, 6],
    ['user-priya', 'Priya Shah', 21, 17, 3, 5],
    ['user-theo', 'Theo Martins', 17, 14, 3, 4],
    ['user-ava', 'Ava Brooks', 12, 11, 2, 3],
    ['user-sam', 'Sam Rivera', 7, 6, 1, 2],
  ],
  all: [
    ['user-maya', 'Maya Chen', 88, 46, 14, 19],
    ['user-jordan', 'Jordan Lee', 61, 52, 9, 14],
    ['user-priya', 'Priya Shah', 47, 38, 7, 11],
    ['user-theo', 'Theo Martins', 39, 31, 6, 8],
    ['user-ava', 'Ava Brooks', 28, 24, 5, 6],
    ['user-sam', 'Sam Rivera', 17, 15, 3, 4],
  ],
}

function localDayKey(deltaDays: number): string {
  const now = new Date()
  return dateKeyOf(new Date(now.getFullYear(), now.getMonth(), now.getDate() + deltaDays, 12))
}

function leaderboard(period: LeaderboardPeriod): LeaderboardData {
  const seeds = LEADER_ROWS[period] ?? LEADER_ROWS.all
  const rows: LeaderboardRow[] = seeds
    .map(([userId, name, chatMessages, teamMessages, chats, reminders]) => ({
      user_id: userId,
      display_name: name,
      chat_messages: chatMessages,
      team_messages: teamMessages,
      chats,
      reminders,
      total: chatMessages + teamMessages + chats + reminders,
    }))
    .sort((a, b) => b.total - a.total || a.display_name.localeCompare(b.display_name))
  const totals = rows.reduce(
    (sum, row) => ({
      ...sum,
      chat_messages: sum.chat_messages + row.chat_messages,
      team_messages: sum.team_messages + row.team_messages,
      chats: sum.chats + row.chats,
      reminders: sum.reminders + row.reminders,
      total: sum.total + row.total,
    }),
    { chat_messages: 0, team_messages: 0, chats: 0, reminders: 0, total: 0, accounts: rows.length },
  )
  const windows: Record<LeaderboardPeriod, { label: string; start: string | null; end: string }> = {
    daily: { label: 'Today', start: localDayKey(0), end: localDayKey(0) },
    weekly: { label: 'Last 7 days', start: localDayKey(-6), end: localDayKey(0) },
    monthly: { label: 'Last 30 days', start: localDayKey(-29), end: localDayKey(0) },
    all: { label: 'All time', start: null, end: localDayKey(0) },
  }
  const window = windows[period] ?? windows.all
  return {
    period,
    window_label: window.label,
    window_start: window.start,
    window_end: window.end,
    rows,
    totals,
  }
}

// ---------------------------------------------------------------- admin

function mayaAdminAccount(): AdminAccount {
  const messageCount = state.conversations.reduce(
    (total, conversation) => total + conversation.messages.length,
    0,
  )
  return {
    id: state.user.id,
    name: state.user.display_name,
    email: state.user.email,
    created_at: new Date(Date.now() - 180 * 24 * 60 * 60 * 1000).toISOString(),
    conversations: state.conversations.length,
    messages: messageCount,
    reminders: state.reminders.length,
    memories: state.memories.length,
  }
}

function adminConversations(userId: string): AdminConversation[] {
  if (userId === state.user.id) {
    return state.conversations
      .map((conversation) => ({
        id: conversation.id,
        title: conversation.title,
        created_at: conversation.created_at,
        message_count: conversation.messages.length,
      }))
      .sort((a, b) => b.created_at.localeCompare(a.created_at))
  }
  const extra = state.adminExtras.find((item) => item.account.id === userId)
  if (!extra) {
    notFound('account')
  }
  return clone(extra.conversations)
}

function adminMessages(conversationId: string): AdminMessage[] {
  const own = state.conversations.find((conversation) => conversation.id === conversationId)
  if (own) {
    return own.messages.map((message) => ({
      id: message.id,
      role: message.role,
      content: message.content,
      created_at: message.created_at,
    }))
  }
  for (const extra of state.adminExtras) {
    const rows = extra.messages[conversationId]
    if (rows) {
      return clone(rows)
    }
  }
  notFound('conversation')
}

// ---------------------------------------------------------------- chat

function reminderDueFromMessage(message: string): Date {
  const now = new Date()
  const inMinutes = message.match(/in\s+(\d+)\s*(minute|min|hour|hr)/i)
  if (inMinutes) {
    const amount = Number(inMinutes[1])
    const unit = inMinutes[2].toLowerCase()
    const minutes = unit.startsWith('h') ? amount * 60 : amount
    return new Date(now.getTime() + minutes * 60 * 1000)
  }
  if (/tomorrow/i.test(message)) {
    return new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1, 9, 0, 0, 0)
  }
  return new Date(now.getTime() + 10 * 60 * 1000)
}

function reminderTextFromMessage(message: string): string {
  const cleaned = message
    .replace(/^.*?remind\s+me\s+/i, '')
    .replace(/^in\s+\d+\s*(?:minutes?|mins?|hours?|hrs?)\s+/i, '')
    .replace(/^(?:at|on)\s+[\w: ]+?\s+(?=to\s)/i, '')
    .replace(/^tomorrow(?:\s+at\s+[\w: ]+?)?\s+(?=to\s)/i, '')
    .replace(/^to\s+/i, '')
    .trim()
  return cleaned || 'follow up on my note'
}

function sampleReply(message: string): string {
  const lower = message.toLowerCase()
  if (lower.includes('willow')) {
    return 'Willow & Stone Coffee is waiting on your wholesale quote. The 12 oz bags are $9.00 each for 24 or more, with a 10% discount from 48 bags. Reply to Hana by Friday to book the first roast.'
  }
  if (lower.includes('quote') || lower.includes('price')) {
    return 'For a sample quote, start from the cost per bag and use a 2.2× markup. In your demo ledger, the wholesale price sheet and the spring launch checklist are the closest records.'
  }
  if (lower.includes('follow') || lower.includes('call')) {
    return 'Five sample follow-ups are due or overdue today. Harbor Light Dental and Willow & Stone Coffee are the warmest; Northside Bike Works and Maple Roofing need a second try.'
  }
  return `Here is a sample answer from the demo workspace: I can see your recent conversations, notes and records, but nothing leaves this page. Try asking about Willow & Stone, your pricing, or today’s follow-ups.`
}

function sendChat(payload: Payload): ChatReply {
  const message = text(payload.message).trim()
  if (!message) {
    fail('Write a message first.')
  }
  const requestedId = text(payload.conversation_id)
  const createdAt = nowIso()
  const userMessageId = maxNumericId(
    state.conversations.flatMap((conversation) => conversation.messages),
  )
  const assistantMessageId = userMessageId + 1
  const requestedTimezone = text(payload.timezone).trim()
  const timezone =
    requestedTimezone ||
    text(state.user.timezone) ||
    currentTimeZone()

  let conversation: Conversation | undefined
  if (requestedId) {
    conversation = state.conversations.find((item) => item.id === requestedId)
    if (!conversation) {
      notFound('conversation')
    }
  }
  if (!conversation) {
    const title = message.length > 46 ? `${message.slice(0, 46).trimEnd()}…` : message
    conversation = {
      id: nextStringId('conv'),
      title: title.charAt(0).toUpperCase() + title.slice(1),
      created_at: createdAt,
      updated_at: createdAt,
      messages: [],
    }
    state.conversations.push(conversation)
  }

  const turns = conversation.messages.filter((item) => item.role === 'user').length + 1
  const source: ChatSource = 'model'
  let reply = sampleReply(message)
  let reminder: Reminder | null = null
  if (!/^remind me\b/i.test(message) && turns === 1) {
    reply = `Welcome to the demo workspace. ${reply}`
  }

  if (/^remind me\b/i.test(message)) {
    const due = reminderDueFromMessage(message)
    reminder = {
      id: maxNumericId(state.reminders),
      conversation_id: conversation.id,
      text: reminderTextFromMessage(message),
      due_at: due.toISOString(),
      timezone,
      created_at: createdAt,
    }
    state.reminders.push(reminder)
    reply = `Done. I added a sample reminder: “${reminder.text}”. It stays in this demo — nothing will ring, speak or notify.`
  }

  const documentPayload = text(payload.document)
  const documentInfo = documentPayload
    ? {
        name: text(payload.document_name).trim() || 'document',
        kind: (text(payload.document_name).split('.').pop() ?? '').toLowerCase(),
        size_bytes: Math.max(
          0,
          Math.floor(((documentPayload.split(',')[1] ?? '').length * 3) / 4),
        ),
        status: 'failed',
        error: 'Demo mode cannot open files.',
      }
    : null
  let finalReply = reply
  let finalSource: ChatSource = source
  if (documentInfo) {
    finalReply = `I could not read ${documentInfo.name}: ${documentInfo.error} The file was not read. Sign in to use the real document reader for PDF, DOCX, TXT, MD, CSV and JSON.`
    finalSource = 'local'
  }
  const userContent = documentInfo
    ? `${message || 'Read this file and tell me what matters in it.'}\n\n[document attached]`
    : text(payload.image)
      ? `${message}\n\n[image attached]`
      : message
  const userMessage: ChatMessage = {
    id: userMessageId,
    role: 'user',
    content: userContent,
    source: null,
    document: documentInfo,
    created_at: createdAt,
  }
  const assistantMessage: ChatMessage = {
    id: assistantMessageId,
    role: 'assistant',
    content: finalReply,
    source: reminder ? 'reminder' : finalSource,
    unread: false,
    reminder_due_at: reminder?.due_at ?? null,
    created_at: new Date(Date.now() + 5).toISOString(),
  }
  conversation.messages.push(userMessage, assistantMessage)
  conversation.updated_at = assistantMessage.created_at
  state.conversations.sort((a, b) => b.updated_at.localeCompare(a.updated_at))

  const routing = reminder
    ? {
        task: 'quick_chat',
        task_label: 'Quick chat',
        provider: 'reminder',
        provider_name: 'Local reminder',
        model: null,
        attempts: 1,
        fallback_used: false,
        strategy: 'local',
      }
    : {
        task: 'quick_chat',
        task_label: 'Quick chat',
        provider: 'groq',
        provider_name: 'Groq',
        model: 'llama-3.1-8b-instant',
        attempts: 1,
        fallback_used: false,
        strategy: 'task',
      }

  return {
    conversation_id: conversation.id,
    reply: finalReply,
    source: assistantMessage.source as ChatSource,
    created_at: assistantMessage.created_at,
    user_message_id: userMessageId,
    assistant_message_id: assistantMessageId,
    document: documentInfo,
    reminder,
    routing: documentInfo ? null : routing,
  }
}

// ---------------------------------------------------------------- finder

function finderResult(query: string): FinderResult {
  const needle = query.trim().toLowerCase()
  const groups: FinderGroup[] = []

  if (needle) {
    const matches = (value: string | null | undefined): boolean =>
      Boolean(value && value.toLowerCase().includes(needle))
    const snippet = (value: string): string => {
      const flat = value.replace(/\s+/g, ' ').trim()
      const at = flat.toLowerCase().indexOf(needle)
      if (at < 0 || flat.length <= 120) {
        return flat.length > 120 ? `${flat.slice(0, 117)}…` : flat
      }
      const start = Math.max(0, at - 40)
      const end = Math.min(flat.length, at + needle.length + 70)
      return `${start > 0 ? '…' : ''}${flat.slice(start, end).trim()}${end < flat.length ? '…' : ''}`
    }

    const conversations: FinderItem[] = state.conversations
      .filter(
        (conversation) =>
          matches(conversation.title) ||
          conversation.messages.some((message) => matches(message.content)),
      )
      .map((conversation) => {
        const hit = conversation.messages.find((message) => matches(message.content))
        return {
          id: conversation.id,
          title: conversation.title,
          detail: hit ? snippet(hit.content) : snippet(conversation.title),
          path: `/conversations/${conversation.id}`,
        }
      })
    if (conversations.length) {
      groups.push({ type: 'conversation', label: 'Conversations', items: conversations })
    }

    const notes: FinderItem[] = state.notes
      .filter((note) => matches(note.title) || matches(note.body))
      .map((note) => ({
        id: note.id,
        title: note.title,
        detail: snippet(note.title.toLowerCase().includes(needle) ? note.body : note.body || note.title),
        path: `/personal#note-${note.id}`,
      }))
    if (notes.length) {
      groups.push({ type: 'note', label: 'Personal notes', items: notes })
    }

    const goals: FinderItem[] = state.goals
      .filter((goal) => matches(goal.title))
      .map((goal) => ({
        id: goal.id,
        title: goal.title,
        detail: goal.done ? 'Goal · done' : 'Goal · open',
        path: `/personal#goal-${goal.id}`,
      }))
    if (goals.length) {
      groups.push({ type: 'goal', label: 'Goals', items: goals })
    }

    const specs: FinderItem[] = state.specs
      .filter(
        (spec) =>
          matches(spec.title) || matches(spec.prompt) || spec.plan.pages.some(matches),
      )
      .map((spec) => ({
        id: spec.id,
        title: spec.title,
        detail: snippet(spec.prompt),
        path: `/builder#spec-${spec.id}`,
      }))
    if (specs.length) {
      groups.push({ type: 'spec', label: 'App specs', items: specs })
    }

    const research: FinderItem[] = state.research
      .filter((note) => matches(note.question) || matches(note.answer))
      .map((note) => ({
        id: note.id,
        title: note.question,
        detail: snippet(note.answer),
        path: `/research#research-${note.id}`,
      }))
    if (research.length) {
      groups.push({ type: 'research', label: 'Research notes', items: research })
    }

    const payments: FinderItem[] = state.payments
      .filter((payment) => matches(payment.counterparty))
      .map((payment) => ({
        id: payment.id,
        title: payment.counterparty,
        detail: `${payment.direction === 'in' ? 'Money in' : 'Money out'} · ${payment.currency} ${(
          payment.amount_cents / 100
        ).toFixed(2)} · ${payment.status}`,
        path: `/payments#payment-${payment.id}`,
      }))
    if (payments.length) {
      groups.push({ type: 'payment', label: 'Payments', items: payments })
    }
  }

  return { query: query.trim(), groups }
}

// ---------------------------------------------------------------- auth

function updateMe(payload: Payload): AuthUser {
  if (Object.prototype.hasOwnProperty.call(payload, 'name')) {
    const name = text(payload.name).trim()
    if (!name) {
      fail('A display name is required.')
    }
    state.user.display_name = name.slice(0, 60)
  }
  if (Object.prototype.hasOwnProperty.call(payload, 'personality')) {
    state.user.personality = text(payload.personality).slice(0, 4000)
  }
  if (Object.prototype.hasOwnProperty.call(payload, 'timezone')) {
    const timezone = text(payload.timezone).trim()
    try {
      new Intl.DateTimeFormat('en-US', { timeZone: timezone }).format(new Date())
    } catch {
      fail('Choose a valid timezone name like America/Toronto.')
    }
    state.user.timezone = timezone
  }
  if (Object.prototype.hasOwnProperty.call(payload, 'role')) {
    const role = text(payload.role).trim().toLowerCase()
    if (role !== 'builder' && role !== 'caller' && role !== 'both') {
      fail('Choose Builder, Caller, or Both.')
    }
    state.user.role = role
    state.user.role_prompted = true
  } else if (payload.role_prompted === true) {
    state.user.role_prompted = true
  }
  return userView()
}

function updateTour(payload: Payload): AuthUser {
  const status = text(payload.status)
  if (status === 'not_started' || status === 'in_progress' || status === 'done') {
    state.user.tour_status = status
  }
  state.user.tour_step = numberValue(payload.step, state.user.tour_step ?? 0)
  return userView()
}

// ------------------------------------------------------- business foundation

const BIZ_COMPANY_STATUSES: BusinessCompanyStatus[] = [
  'new',
  'interested',
  'call_booked',
  'sold',
  'lost',
]
const BIZ_WEBSITE_STATUSES: BusinessWebsiteStatus[] = ['none', 'old', 'needs_work']
const BIZ_OUTCOMES: BusinessCallOutcome[] = [
  'no_answer',
  'decision_maker_reached',
  'interested',
  'not_interested',
  'follow_up',
  'sold',
]
const BIZ_PAYMENT_STATUSES: BusinessPaymentStatus[] = ['expected', 'invoiced', 'paid']

type DemoFoundationTeam = {
  id: string
  name: string
  email: string
  created_at: string
  updated_at: string
}

type DemoBusinessFoundation = {
  team: DemoFoundationTeam[]
  companies: BusinessCompany[]
  calls: BusinessCall[]
  payments: BusinessPayment[]
  quotes: BusinessQuote[]
}

function seedDemoBusinessFoundation(): DemoBusinessFoundation {
  const now = new Date()
  const today = dateKeyOf(now)
  const dayOffset = (days: number) => {
    const next = new Date(now.getFullYear(), now.getMonth(), now.getDate() + days)
    return dateKeyOf(next)
  }
  const monthOffset = (months: number) => {
    const next = new Date(now.getFullYear(), now.getMonth() + months, 1)
    return dateKeyOf(next).slice(0, 7)
  }
  const stamp = now.toISOString()
  const twoDaysAgo = dayOffset(-2)
  const yesterday = dayOffset(-1)
  const currentMonth = monthOffset(0)
  const lastMonth = monthOffset(-1)
  const emptyChecklist: BusinessChecklist = {
    contacted: false,
    decision_maker_reached: false,
    interested: false,
    price_discussed: false,
    follow_up_required: false,
    sold: false,
  }
  const team: DemoFoundationTeam[] = [
    {
      id: 'biz-team-maya',
      name: 'Maya Chen',
      email: 'maya@example.com',
      created_at: stamp,
      updated_at: stamp,
    },
    {
      id: 'biz-team-jordan',
      name: 'Jordan Lee',
      email: 'jordan@example.com',
      created_at: stamp,
      updated_at: stamp,
    },
  ]
  const companies: BusinessCompany[] = [
    {
      id: 'biz-co-willow',
      company_name: 'Willow & Stone Coffee',
      location: 'Portland, OR',
      services: 'Coffee, wholesale beans, subscriptions',
      website_status: 'old',
      social_google: 'Willow & Stone Coffee on Google Maps',
      social_instagram: '@willowandstone',
      social_facebook: 'Willow & Stone Coffee',
      phone: '+1 503-555-0187',
      email: 'hana@willowandstone.example',
      source: 'Walk-in',
      status: 'interested',
      assigned_to: 'biz-team-jordan',
      assigned_to_name: 'Jordan Lee',
      notes: 'Hana wants the wholesale ordering page ready before the spring roast.',
      research_profile: {},
      created_at: stamp,
      last_touched_at: `${yesterday}T15:30:00.000Z`,
      call_count: 1,
      last_called_at: `${yesterday}T15:30`,
      next_follow_up: twoDaysAgo,
      follow_up_overdue: true,
    },
    {
      id: 'biz-co-harbor',
      company_name: 'Harbor Light Dental',
      location: 'Portland, OR',
      services: 'Family dentistry, cleanings, orthodontics',
      website_status: 'needs_work',
      social_google: 'Harbor Light Dental on Google Maps',
      social_instagram: '@harborlightdental',
      social_facebook: 'Harbor Light Dental',
      phone: '+1 503-555-0134',
      email: 'office@harborlightdental.example',
      source: 'Referral',
      status: 'call_booked',
      assigned_to: 'biz-team-maya',
      assigned_to_name: 'Maya Chen',
      notes: 'Office manager asked for a booking page quote by phone.',
      research_profile: {},
      created_at: stamp,
      last_touched_at: `${today}T09:15:00.000Z`,
      call_count: 1,
      last_called_at: `${today}T09:15`,
      next_follow_up: today,
      follow_up_overdue: false,
    },
    {
      id: 'biz-co-aster',
      company_name: 'Aster Yoga',
      location: 'Beaverton, OR',
      services: 'Studio classes, teacher training',
      website_status: 'none',
      social_google: 'Aster Yoga on Google Maps',
      social_instagram: '@asteryoga',
      social_facebook: '',
      phone: '+1 503-555-0162',
      email: 'hello@asteryoga.example',
      source: 'Google Maps',
      status: 'new',
      assigned_to: 'biz-team-maya',
      assigned_to_name: 'Maya Chen',
      notes: '',
      research_profile: {},
      created_at: stamp,
      last_touched_at: stamp,
      call_count: 0,
      last_called_at: null,
      next_follow_up: null,
      follow_up_overdue: false,
    },
  ]
  const calls: BusinessCall[] = [
    {
      id: 'biz-call-2',
      company_id: 'biz-co-harbor',
      company_name: 'Harbor Light Dental',
      company_status: 'call_booked',
      caller_id: 'biz-team-maya',
      caller_name: 'Maya Chen',
      called_at: `${today}T09:15`,
      outcome: 'interested',
      notes: 'Office manager wants a booking page quote by phone.',
      next_follow_up: today,
      checklist: {
        ...emptyChecklist,
        contacted: true,
        decision_maker_reached: true,
        interested: true,
        price_discussed: true,
        follow_up_required: true,
      },
      created_at: stamp,
    },
    {
      id: 'biz-call-1',
      company_id: 'biz-co-willow',
      company_name: 'Willow & Stone Coffee',
      company_status: 'interested',
      caller_id: 'biz-team-jordan',
      caller_name: 'Jordan Lee',
      called_at: `${yesterday}T15:30`,
      outcome: 'follow_up',
      notes: 'Hana wants the wholesale ordering page before the spring roast.',
      next_follow_up: twoDaysAgo,
      checklist: {
        ...emptyChecklist,
        contacted: true,
        decision_maker_reached: true,
        interested: true,
        follow_up_required: true,
      },
      created_at: stamp,
    },
  ]
  const payments: BusinessPayment[] = [
    {
      id: 'biz-pay-3',
      company_id: 'biz-co-aster',
      company_name: 'Aster Yoga',
      project_name: 'Spring landing page',
      amount_cents: 85000,
      status: 'expected',
      payment_date: today,
      note: 'Waiting on the signed quote.',
      created_at: stamp,
      updated_at: stamp,
    },
    {
      id: 'biz-pay-2',
      company_id: 'biz-co-harbor',
      company_name: 'Harbor Light Dental',
      project_name: 'Booking page',
      amount_cents: 140000,
      status: 'invoiced',
      payment_date: today,
      note: 'Invoice sent after the scope call.',
      created_at: stamp,
      updated_at: stamp,
    },
    {
      id: 'biz-pay-1',
      company_id: 'biz-co-willow',
      company_name: 'Willow & Stone Coffee',
      project_name: 'Wholesale ordering page',
      amount_cents: 240000,
      status: 'paid',
      payment_date: `${currentMonth}-05`,
      note: 'Paid in full.',
      created_at: stamp,
      updated_at: stamp,
    },
    {
      id: 'biz-pay-0',
      company_id: 'biz-co-willow',
      company_name: 'Willow & Stone Coffee',
      project_name: 'Care plan',
      amount_cents: 60000,
      status: 'paid',
      payment_date: `${lastMonth}-12`,
      note: 'Monthly care plan.',
      created_at: stamp,
      updated_at: stamp,
    },
  ]
  const quotes: BusinessQuote[] = [
    {
      id: 'biz-quote-1',
      company_id: 'biz-co-willow',
      company_name: 'Willow & Stone Coffee',
      name: 'Hana Sato',
      email: 'hana@willowandstone.example',
      business_name: 'Willow & Stone Coffee',
      need: 'A wholesale ordering page with a simple checkout for cafés and a spring roast launch.',
      budget: '$2,500–$5,000',
      phone: '+1 503-555-0187',
      status: 'draft_started',
      notification_status: 'sent',
      notification_error: '',
      notification_message_id: 'demo-msg-1',
      reply_status: 'sent',
      reply_error: '',
      reply_body: 'Hi Hana,\n\nThanks for reaching out to tzhhmsites about Willow & Stone Coffee.',
      reply_message_id: 'demo-msg-2',
      draft_status: 'started',
      draft_error: '',
      built_site_id: 'built-1',
      source: 'tzhhmsites quote form',
      price_status: 'ready',
      price_recommended_cents: 340000,
      price_low_cents: 280000,
      price_high_cents: 420000,
      price_currency: 'CAD',
      price_reasons: [
        'A wholesale ordering page needs product listings and order details.',
        'A simple checkout adds payment and confirmation work.',
        'The spring roast launch needs a clear call to action.',
      ],
      price_confidence: 'medium',
      price_confidence_note:
        'The scope is clear on ordering and checkout. Confirm the number of products before a firm quote.',
      price_scope: {
        kind: 'site',
        kind_label: 'Web app',
        pages: null,
        features: ['Payments', 'Forms'],
        urgency: '',
        vague: false,
      },
      price_error: '',
      price_source: 'demo model',
      price_suggested_at: stamp,
      accepted_price_cents: null,
      accepted_price_note: '',
      accepted_price_at: null,
      activity: [
        {
          at: stamp,
          action: 'Sent quote notification',
          detail: 'Email sent to tzhhmsites@agentmail.to (message demo-msg-1).',
          status: 'ok',
        },
        {
          at: stamp,
          action: 'Replied to customer',
          detail: 'Reply sent to hana@willowandstone.example (message demo-msg-2).',
          status: 'ok',
        },
        {
          at: stamp,
          action: 'Started built-site draft',
          detail: 'Created draft “Willow & Stone Coffee — website draft” in Websites (site built-1).',
          status: 'ok',
        },
      ],
      created_at: stamp,
      updated_at: stamp,
    },
  ]
  return { team, companies, calls, payments, quotes }
}

function demoBizFollowUps(today: string): BusinessFollowUp[] {
  const latest = new Map<string, BusinessCall>()
  for (const call of demoFoundation.calls) {
    const current = latest.get(call.company_id)
    if (
      !current ||
      call.called_at > current.called_at ||
      (call.called_at === current.called_at && call.created_at >= current.created_at)
    ) {
      latest.set(call.company_id, call)
    }
  }
  const items: BusinessFollowUp[] = []
  for (const call of latest.values()) {
    const company = demoFoundation.companies.find((item) => item.id === call.company_id)
    if (!company || !call.next_follow_up) continue
    if (company.status === 'sold' || company.status === 'lost') continue
    const callMember = call.caller_id
      ? demoFoundation.team.find((member) => member.id === call.caller_id)
      : undefined
    const rawCaller = callMember?.name || call.caller_name || 'Unassigned'
    const due = call.next_follow_up
    const overdue = due < today
    const daysOverdue = overdue
      ? Math.max(
          1,
          Math.round(
            (Date.parse(`${today}T00:00:00`) - Date.parse(`${due}T00:00:00`)) / 86_400_000,
          ),
        )
      : 0
    items.push({
      company_id: company.id,
      company_name: company.company_name,
      company_status: company.status,
      caller_id: call.caller_id ?? null,
      caller_name: rawCaller,
      last_caller_name: rawCaller,
      outcome: call.outcome,
      due_date: due,
      overdue,
      days_overdue: daysOverdue,
    })
  }
  return items.sort(
    (a, b) => a.due_date.localeCompare(b.due_date) || a.company_name.localeCompare(b.company_name),
  )
}

function demoBizTeam(today: string): BusinessTeamMember[] {
  const followUps = demoBizFollowUps(today)
  return [...demoFoundation.team]
    .sort((a, b) => a.name.localeCompare(b.name))
    .map((member) => {
      const open = followUps
        .filter((item) => item.caller_id === member.id)
        .map((item) => ({
          company_id: item.company_id,
          company_name: item.company_name,
          due_date: item.due_date,
          overdue: item.overdue,
          outcome: item.outcome,
        }))
      return {
        ...member,
        open_follow_up_count: open.length,
        open_follow_ups: open,
      }
    })
}

function demoBizCompany(company: BusinessCompany, today: string): BusinessCompany {
  const followUps = demoBizFollowUps(today)
  const next = followUps.find((item) => item.company_id === company.id)
  const calls = demoFoundation.calls.filter((call) => call.company_id === company.id)
  const lastCalledAt = calls.reduce<string | null>(
    (latest, call) => (!latest || call.called_at > latest ? call.called_at : latest),
    null,
  )
  const member = company.assigned_to
    ? demoFoundation.team.find((item) => item.id === company.assigned_to)
    : undefined
  return {
    ...company,
    assigned_to_name: member?.name ?? null,
    call_count: calls.length,
    last_called_at: lastCalledAt,
    next_follow_up: next?.due_date ?? null,
    follow_up_overdue: next?.overdue ?? false,
  }
}

function demoBizRevenue(month?: string): BusinessRevenue {
  const target = month || todayKey().slice(0, 7)
  let year = Number(target.slice(0, 4)) || new Date().getFullYear()
  let monthNumber = Number(target.slice(5, 7)) || 1
  monthNumber -= 1
  if (monthNumber === 0) {
    monthNumber = 12
    year -= 1
  }
  const lastMonth = `${year}-${String(monthNumber).padStart(2, '0')}`
  const paidIn = (prefix: string) =>
    demoFoundation.payments
      .filter((payment) => payment.status === 'paid' && payment.payment_date.startsWith(prefix))
      .reduce((total, payment) => total + payment.amount_cents, 0)
  const expected = demoFoundation.payments
    .filter((payment) => payment.status === 'expected')
    .reduce((total, payment) => total + payment.amount_cents, 0)
  const invoiced = demoFoundation.payments
    .filter((payment) => payment.status === 'invoiced')
    .reduce((total, payment) => total + payment.amount_cents, 0)
  return {
    month: target,
    last_month: lastMonth,
    this_month_cents: paidIn(target),
    last_month_cents: paidIn(lastMonth),
    unpaid_cents: expected + invoiced,
    expected_cents: expected,
    invoiced_cents: invoiced,
  }
}

function demoBizDashboard(today: string): BusinessDashboard {
  const pipeline = { new: 0, interested: 0, call_booked: 0, sold: 0, lost: 0, total: 0 }
  for (const company of demoFoundation.companies) {
    pipeline[company.status] += 1
    pipeline.total += 1
  }
  const followUps = demoBizFollowUps(today)
  const due = followUps.filter((item) => item.due_date <= today)
  return {
    today,
    month: today.slice(0, 7),
    due_follow_ups: due,
    overdue_follow_up_count: due.filter((item) => item.overdue).length,
    new_leads_no_call: demoFoundation.companies
      .filter(
        (company) =>
          company.status === 'new' &&
          !demoFoundation.calls.some((call) => call.company_id === company.id),
      )
      .map((company) => ({
        id: company.id,
        company_name: company.company_name,
        location: company.location,
        status: company.status,
        assigned_to: company.assigned_to,
        assigned_to_name:
          demoFoundation.team.find((member) => member.id === company.assigned_to)?.name ?? null,
        created_at: company.created_at,
        last_touched_at: company.last_touched_at,
      })),
    unpaid_payments: demoFoundation.payments
      .filter((payment) => payment.status === 'expected' || payment.status === 'invoiced')
      .sort((a, b) => a.payment_date.localeCompare(b.payment_date)),
    pipeline,
    revenue: demoBizRevenue(today.slice(0, 7)),
    team: demoBizTeam(today),
  }
}

function demoBizStatusAfterCall(
  current: BusinessCompanyStatus,
  outcome: BusinessCallOutcome,
  checklist: BusinessChecklist,
): BusinessCompanyStatus {
  if (current === 'sold') return 'sold'
  if (checklist.sold || outcome === 'sold') return 'sold'
  if (outcome === 'not_interested') return 'lost'
  if (
    (outcome === 'interested' || outcome === 'decision_maker_reached' || outcome === 'follow_up') &&
    (current === 'new' || current === 'lost')
  ) {
    return 'interested'
  }
  return current
}

function demoBizChecklist(value: unknown): BusinessChecklist {
  const raw = value && typeof value === 'object' ? (value as Payload) : {}
  return {
    contacted: Boolean(raw.contacted),
    decision_maker_reached: Boolean(raw.decision_maker_reached),
    interested: Boolean(raw.interested),
    price_discussed: Boolean(raw.price_discussed),
    follow_up_required: Boolean(raw.follow_up_required),
    sold: Boolean(raw.sold),
  }
}

function demoCallSheetFor(company: BusinessCompany): BusinessCallSheet {
  const calls = demoFoundation.calls
    .filter((call) => call.company_id === company.id)
    .sort((a, b) => b.called_at.localeCompare(a.called_at))
  const quotes = demoFoundation.quotes
    .filter((quote) => quote.company_id === company.id)
    .sort((a, b) => b.created_at.localeCompare(a.created_at))
  const quote = quotes[0]
  const payments = demoFoundation.payments.filter((item) => item.company_id === company.id)
  const phone = company.phone || quote?.phone || ''
  const contact = quote?.name || ''
  const source =
    company.status === 'sold' || payments.some((item) => item.status === 'paid')
      ? 'Past customer'
      : company.status === 'interested' || company.call_sheet_outcome === 'interested'
        ? 'Replied interested'
        : company.source.toLowerCase().includes('research')
          ? 'Found by research'
          : company.source || (quote ? quote.source || 'Quote form' : 'Source not recorded')
  const siteBuilt = quotes.some((item) => Boolean(item.built_site_id))
  const siteStatus = siteBuilt
    ? `Built, waiting to publish: ${company.company_name}`
    : 'Not built yet'
  const cents =
    company.accepted_price_cents ?? quote?.accepted_price_cents ?? null
  const currency = company.accepted_price_currency || quote?.price_currency || 'CAD'
  const money = (value: number) => `$${Math.floor(value / 100).toLocaleString('en-CA')} ${currency}`
  const priceQuoted =
    cents != null
      ? `Quoted ${money(cents)}`
      : quote?.price_recommended_cents != null
        ? `Not quoted yet; suggested ${money(quote.price_recommended_cents)}`
        : 'Not quoted yet'

  const candidates: Array<{ at: string; message: string }> = []
  for (const call of calls.slice(0, 5)) {
    const note = call.notes.trim()
    const label = call.outcome.replace(/_/g, ' ')
    candidates.push({
      at: call.called_at,
      message: note ? `Call note: ${note}` : `Call logged: ${label}.`,
    })
  }
  for (const item of quotes.slice(0, 5)) {
    for (const entry of item.activity) {
      candidates.push({
        at: entry.at,
        message: entry.detail ? `${entry.action}: ${entry.detail}` : entry.action,
      })
    }
    if (item.reply_body && item.reply_status === 'sent') {
      candidates.push({ at: item.updated_at, message: `Reply sent: ${item.reply_body}` })
    }
    if (item.need) {
      candidates.push({ at: item.created_at, message: `Quote request: ${item.need}` })
    }
  }
  const note = (company.call_sheet_note || '').trim()
  if (note) {
    candidates.push({ at: company.last_touched_at, message: `Last call: ${note}` })
  }
  candidates.sort((a, b) => Date.parse(b.at) - Date.parse(a.at))
  const latest = candidates[0]
  const lastMessage = latest ? latest.message.slice(0, 180) : 'No message yet'
  const lastDay = latest ? latest.at.slice(0, 10) : ''

  const nextDate =
    company.next_call_date ||
    (company.status === 'sold' || company.status === 'lost'
      ? ''
      : calls.find((call) => call.next_follow_up)?.next_follow_up || '')

  let nextStep = 'Call and ask what they need next.'
  if (nextDate) nextStep = `Call back on ${nextDate}.`
  else if (company.status === 'sold') nextStep = 'Past customer. Check in or ask for a referral.'
  else if (company.call_sheet_outcome === 'not_now') nextStep = 'They said not now. Try again later.'
  else if (siteBuilt) nextStep = 'Site is built. Ask for their text or feedback.'
  else if (quote && cents != null) nextStep = 'Confirm the deposit and start the build.'
  else if (source === 'Replied interested') nextStep = 'They are interested. Call and confirm the next step.'
  else if (quote) nextStep = 'Call about the quote and confirm what they need.'
  else if (!calls.length) nextStep = 'First call. Ask what they need.'

  const points: string[] = []
  if (source === 'Past customer') points.push('Past customer. Thank them and ask how the last site is working.')
  else if (source === 'Replied interested') points.push('They replied interested. Mention their reply and ask what matters most.')
  else if (source === 'Found by research') points.push('Found by research. Mention their website and ask if now is a good time.')
  else if (source !== 'Source not recorded') points.push(`Source: ${source}. Ask how they heard about TZHHMsites.`)
  else points.push('No source on record. Ask how they found TZHHMsites.')
  if (!phone) points.push('No phone on record. Ask for the number before you call.')
  if (!contact) points.push('No contact name on record. Ask who handles the website.')
  else if (phone) points.push(`Ask for ${contact} and confirm they handle the website.`)
  if (quote?.need) points.push(`They asked for: ${quote.need.slice(0, 110)}.`)
  else if (quote) points.push('Quote on record. Confirm what they need.')
  else points.push('No quote on record. Ask what they need and if they have a website.')
  if (cents != null) points.push(`You quoted ${money(cents)}. Confirm the deposit.`)
  else if (quote) points.push('No price quoted yet. Confirm the scope before you quote.')
  if (siteBuilt) points.push('The site is built and waiting for their text.')
  else if (quote) points.push('No site built yet. Confirm the pages they need.')
  if (nextDate) points.push(`Next call is set for ${nextDate}. Confirm it still works.`)
  else if (latest && lastDay) points.push(`Last message was ${lastDay}. Ask if anything changed.`)
  else points.push('No message yet. Ask if now is a good time to talk.')
  for (const extra of [
    'Confirm the best phone number and email for follow-up.',
    'Ask who decides on the website and the budget.',
  ]) {
    if (points.length >= 3) break
    points.push(extra)
  }

  return {
    company_id: company.id,
    company_name: company.company_name,
    contact_name: contact,
    phone,
    source,
    status: company.status,
    site_built: siteBuilt,
    site_status: siteStatus,
    site_title: siteBuilt ? company.company_name : '',
    site_url: '',
    price_quoted: priceQuoted,
    price_quoted_cents: cents,
    last_message: lastMessage,
    last_message_day: lastDay,
    last_contact_day: lastDay,
    next_step: nextStep,
    next_call_date: nextDate,
    call_sheet_outcome: company.call_sheet_outcome || '',
    call_sheet_note: company.call_sheet_note || '',
    talking_points: Array.from(new Set(points)).slice(0, 5),
  }
}

function demoCallSheets(): BusinessCallSheetList {
  const hidden: BusinessCallSheetList['hidden'] = []
  const sheets: BusinessCallSheet[] = []
  for (const company of demoFoundation.companies) {
    if (company.do_not_call) {
      hidden.push({
        company_id: company.id,
        company_name: company.company_name,
        reason: company.do_not_call_reason || 'Owner marked this company Do not call again.',
        marked_at: company.do_not_call_at || '',
      })
      continue
    }
    sheets.push(demoCallSheetFor(company))
  }
  sheets.sort(
    (a, b) =>
      (a.source === 'Replied interested' ? 0 : a.next_step.startsWith('First call') || a.status === 'new' ? 1 : 2) -
        (b.source === 'Replied interested' ? 0 : b.next_step.startsWith('First call') || b.status === 'new' ? 1 : 2) ||
      (a.next_call_date || '9999').localeCompare(b.next_call_date || '9999') ||
      b.last_contact_day.localeCompare(a.last_contact_day) ||
      a.company_name.localeCompare(b.company_name),
  )
  const items: BusinessCallSheetListItem[] = sheets.map((sheet) => ({
    company_id: sheet.company_id,
    company_name: sheet.company_name,
    last_contact_day: sheet.last_contact_day,
    next_step: sheet.next_step,
    source: sheet.source,
    status: sheet.status,
    priority: sheet.source === 'Replied interested' ? 0 : sheet.status === 'new' ? 1 : 2,
    next_call_date: sheet.next_call_date,
  }))
  return { items, hidden }
}

function demoJobStep(
  index: number,
  key: string,
  title: string,
  status: 'pending' | 'done' | 'failed',
  summary: string,
  stamp: string,
  error = '',
): LongJob['steps'][number] {
  return {
    index,
    key,
    title,
    status,
    result: status === 'done' ? { ok: true } : null,
    summary,
    error,
    attempts: status === 'pending' ? 0 : 1,
    started_at: status === 'pending' ? null : stamp,
    finished_at: status === 'pending' ? null : stamp,
  }
}

function seedDemoJobs(): LongJob[] {
  const stamp = nowIso()
  return [
    {
      id: 'job-demo-site',
      user_id: 'user-maya',
      kind: 'site_build',
      kind_label: 'Site build',
      scope: 'builder',
      name: 'Cedar House Bakery site',
      prompt: 'Build a warm bakery site with a menu and visit details.',
      customer: 'Cedar House Bakery',
      status: 'paused',
      state_label: 'Paused',
      progress_label: 'Paused after step 1 of 3',
      steps_done: 1,
      total_steps: 3,
      failed_step: null,
      error: '',
      stop_requested: false,
      steps: [
        demoJobStep(0, 'read', 'Read the brief', 'done', 'Brief ready.', stamp),
        demoJobStep(1, 'draft', 'Draft the first page', 'pending', '', stamp),
        demoJobStep(2, 'save', 'Save the finished site', 'pending', '', stamp),
      ],
      created_at: stamp,
      updated_at: stamp,
      finished_at: null,
      last_step_at: stamp,
      next_attempt_at: null,
      lease_expires_at: null,
      worker_id: '',
      run_in_background: demoBackgroundJobsEnabled,
      tab_closed_label: '',
    },
    {
      id: 'job-demo-outreach',
      user_id: 'user-maya',
      kind: 'outreach_batch',
      kind_label: 'Outreach batch',
      scope: 'researcher',
      name: 'Outreach batch (3 businesses)',
      prompt: '',
      customer: '3 businesses',
      status: 'finished',
      state_label: 'Finished',
      progress_label: 'Finished 3 of 3',
      steps_done: 3,
      total_steps: 3,
      failed_step: null,
      error: '',
      stop_requested: false,
      steps: [
        demoJobStep(0, 'outreach:1', 'Email Northwind Bakery', 'done', 'Sent outreach email.', stamp),
        demoJobStep(1, 'outreach:2', 'Email Willow & Stone', 'done', 'Sent outreach email.', stamp),
        demoJobStep(2, 'outreach:3', 'Email Cedar Dental', 'done', 'Sent outreach email.', stamp),
      ],
      created_at: stamp,
      updated_at: stamp,
      finished_at: stamp,
      last_step_at: stamp,
      next_attempt_at: null,
      lease_expires_at: null,
      worker_id: '',
      run_in_background: demoBackgroundJobsEnabled,
      tab_closed_label: '',
    },
    {
      id: 'job-demo-running',
      user_id: 'user-maya',
      kind: 'site_build',
      kind_label: 'Site build',
      scope: 'builder',
      name: 'Willow & Stone homepage refresh',
      prompt: 'Refresh the homepage with the new seasonal menu and hours.',
      customer: 'Willow & Stone Coffee',
      status: 'running',
      state_label: 'Running',
      progress_label: 'Running step 3 of 5',
      steps_done: 2,
      total_steps: 5,
      failed_step: null,
      error: '',
      stop_requested: false,
      steps: [
        demoJobStep(0, 'read', 'Read the brief', 'done', 'Brief ready.', stamp),
        demoJobStep(1, 'draft', 'Draft the first page', 'done', 'Page draft ready (18 KB).', stamp),
        demoJobStep(2, 'pages', 'Add contact and legal pages', 'pending', '', stamp),
        demoJobStep(3, 'guide', 'Run the guide check', 'pending', '', stamp),
        demoJobStep(4, 'save', 'Save the finished site', 'pending', '', stamp),
      ],
      created_at: stamp,
      updated_at: stamp,
      finished_at: null,
      last_step_at: stamp,
      next_attempt_at: null,
      lease_expires_at: new Date(Date.now() + 90_000).toISOString(),
      worker_id: 'demo-worker',
      run_in_background: demoBackgroundJobsEnabled,
      tab_closed_label: 'Running without the tab open',
    },
  ]
}

function seedDemoClones(): CloneWorker[] {
  const now = Date.now()
  const iso = (secondsAgo: number) => new Date(now - secondsAgo * 1000).toISOString()
  const finishLine =
    'Finish when this one job finishes or fails, the budget runs out, or the lease expires.'
  const activeAt = iso(125)
  return [
    {
      id: 'clone-demo-active',
      user_id: 'user-maya',
      owner_id: 'user-maya',
      account_label: 'Maya Chen',
      job_id: 'job-demo-running',
      job_name: 'Willow & Stone homepage refresh',
      scope: 'site_build:job-demo-running',
      status: 'running',
      outcome: '',
      state_label: 'Running',
      active: true,
      finish_line: finishLine,
      budget_cents: 100,
      budget_used_cents: 3,
      budget_line: '$0.03 of $1.00',
      result_line: '',
      worker_id: 'demo-clone-active',
      lease_expires_at: new Date(now + 90_000).toISOString(),
      created_at: activeAt,
      started_at: activeAt,
      finished_at: null,
      deleted_at: null,
      updated_at: iso(5),
      elapsed_seconds: 125,
    },
    {
      id: 'clone-demo-finished',
      user_id: 'user-maya',
      owner_id: 'user-maya',
      account_label: 'Maya Chen',
      job_id: 'job-demo-outreach',
      job_name: 'Outreach batch (3 businesses)',
      scope: 'site_build:job-demo-outreach',
      status: 'deleted',
      outcome: 'finished',
      state_label: 'Finished',
      active: false,
      finish_line: finishLine,
      budget_cents: 100,
      budget_used_cents: 2,
      budget_line: '$0.02 of $1.00',
      result_line: 'Finished 3 of 3 steps.',
      worker_id: 'demo-clone-2',
      lease_expires_at: null,
      created_at: iso(400),
      started_at: iso(400),
      finished_at: iso(320),
      deleted_at: iso(320),
      updated_at: iso(320),
      elapsed_seconds: 80,
    },
    {
      id: 'clone-demo-budget',
      user_id: 'user-maya',
      owner_id: 'user-maya',
      account_label: 'Maya Chen',
      job_id: 'job-demo-site',
      job_name: 'Cedar House Bakery site',
      scope: 'site_build:job-demo-site',
      status: 'deleted',
      outcome: 'budget',
      state_label: 'Budget reached',
      active: false,
      finish_line: finishLine,
      budget_cents: 100,
      budget_used_cents: 100,
      budget_line: '$1.00 of $1.00',
      result_line: 'Budget ran out after 2 of 5 steps. The job is paused.',
      worker_id: 'demo-clone-3',
      lease_expires_at: null,
      created_at: iso(900),
      started_at: iso(900),
      finished_at: iso(840),
      deleted_at: iso(840),
      updated_at: iso(840),
      elapsed_seconds: 60,
    },
  ]
}

function seedDemoRuns(): RunRecord[] {
  const now = Date.now()
  const iso = (daysAgo: number, minutesAgo = 0) =>
    new Date(now - daysAgo * 86_400_000 - minutesAgo * 60_000).toISOString()
  const step = (
    index: number,
    key: string,
    title: string,
    status: string,
    summary = '',
    error = '',
  ) => ({ index, key, title, status, summary, error })
  const base = {
    user_id: 'user-maya',
    account: 'Maya Chen',
    account_label: 'Maya Chen',
    cost_actual_cents: null,
    clone_id: '',
    clone: false,
    is_clone: false,
  }
  return [
    {
      ...base,
      id: 'run-demo-site-ok',
      run_id: 'run-demo-site-ok',
      kind: 'site_build',
      kind_label: 'Site build',
      job_ref: 'job-demo-site',
      title: 'Cedar House Bakery site',
      started_at: iso(0, 180),
      ended_at: iso(0, 138),
      duration_seconds: 42,
      outcome: 'succeeded',
      outcome_label: 'Succeeded',
      summary: 'The site build finished 5 steps and the guide check passed.',
      error: '',
      error_line: '',
      review:
        'The site build finished 5 steps and the guide check passed. Lesson: A clear brief and a saved draft help the next build pass the guide check.',
      lesson: 'A clear brief and a saved draft help the next build pass the guide check.',
      cost_estimate_cents: 1,
      cost_estimate: '$0.01',
      steps: [
        step(0, 'read', 'Read the brief', 'done', 'Brief ready.'),
        step(1, 'draft', 'Draft the first page', 'done', 'Page draft ready (18 KB).'),
        step(2, 'pages', 'Add contact and legal pages', 'done', 'Contact and legal pages added.'),
        step(3, 'guide', 'Run the guide check', 'done', 'Guide check passed.'),
        step(4, 'save', 'Save the finished site', 'done', 'Site saved.'),
      ],
    },
    {
      ...base,
      id: 'run-demo-site-fail',
      run_id: 'run-demo-site-fail',
      kind: 'site_build',
      kind_label: 'Site build',
      job_ref: 'job-demo-harbor',
      title: 'Harbor Coffee homepage',
      started_at: iso(1, 60),
      ended_at: iso(1, 57),
      duration_seconds: 46,
      outcome: 'failed',
      outcome_label: 'Failed',
      summary: 'Completed 2 of 5 steps before the guide check failed.',
      error: 'Guide check failed: missing real 3D product.',
      error_line: 'Guide check failed: missing real 3D product.',
      review:
        'Completed 2 of 5 steps. What went wrong: Guide check failed: missing real 3D product. Lesson: Run the guide check before saving and fix every missing point first.',
      lesson: 'Run the guide check before saving and fix every missing point first.',
      cost_estimate_cents: 1,
      cost_estimate: '$0.01',
      steps: [
        step(0, 'read', 'Read the brief', 'done', 'Brief ready.'),
        step(1, 'draft', 'Draft the first page', 'done', 'Page draft ready (16 KB).'),
        step(2, 'pages', 'Add contact and legal pages', 'pending', ''),
        step(3, 'guide', 'Run the guide check', 'failed', '', 'Guide check failed: missing real 3D product.'),
        step(4, 'save', 'Save the finished site', 'pending', ''),
      ],
    },
    {
      ...base,
      id: 'run-demo-email-blocked',
      run_id: 'run-demo-email-blocked',
      kind: 'email',
      kind_label: 'Outreach email',
      job_ref: 'AgentMail',
      title: 'Send 9 outreach emails',
      started_at: iso(3, 25),
      ended_at: iso(3, 25),
      duration_seconds: 0,
      outcome: 'blocked',
      outcome_label: 'Blocked',
      summary: 'Blocked before starting: the job limit is $0.05.',
      error: 'This job may cost about $0.09, and your limit is $0.05. Run it anyway?',
      error_line: 'This job may cost about $0.09, and your limit is $0.05. Run it anyway?',
      review:
        'Blocked before starting: This job may cost about $0.09, and your limit is $0.05. Run it anyway?. Lesson: Raise the limit only if the job is worth it, or split the work into smaller steps.',
      lesson:
        'Raise the limit only if the job is worth it, or split the work into smaller steps.',
      cost_estimate_cents: 9,
      cost_estimate: '$0.09',
      steps: [],
    },
    {
      ...base,
      id: 'run-demo-clone',
      run_id: 'run-demo-clone',
      kind: 'clone',
      kind_label: 'Clone run',
      job_ref: 'job-demo-running',
      title: 'Willow & Stone homepage refresh',
      started_at: iso(0, 125),
      ended_at: iso(0, 45),
      duration_seconds: 80,
      outcome: 'succeeded',
      outcome_label: 'Succeeded',
      summary: 'Clone run finished all 5 steps for clone run.',
      error: '',
      error_line: '',
      review:
        'Clone run finished all 5 steps for clone run. Lesson: A clear brief and a saved draft help the next build pass the guide check.',
      lesson: 'A clear brief and a saved draft help the next build pass the guide check.',
      cost_estimate_cents: 100,
      cost_estimate: '$1.00',
      is_clone: true,
      clone: true,
      clone_id: 'clone-demo-finished',
      steps: [
        step(0, 'read', 'Read the brief', 'done', 'Brief ready.'),
        step(1, 'draft', 'Draft the first page', 'done', 'Page draft ready (20 KB).'),
        step(2, 'guide', 'Run the guide check', 'done', 'Guide check passed.'),
        step(3, 'save', 'Save the finished site', 'done', 'Site saved.'),
      ],
    },
    {
      ...base,
      id: 'run-demo-research-old',
      run_id: 'run-demo-research-old',
      kind: 'research',
      kind_label: 'Research',
      job_ref: 'job-demo-research',
      title: 'Research: bakeries near Riverdale',
      started_at: iso(20, 30),
      ended_at: iso(20, 28),
      duration_seconds: 74,
      outcome: 'succeeded',
      outcome_label: 'Succeeded',
      summary: 'The research finished all 1 steps without a failed step.',
      error: '',
      error_line: '',
      review:
        'The research finished all 1 steps without a failed step. Lesson: A small, specific search area gives cleaner research leads.',
      lesson: 'A small, specific search area gives cleaner research leads.',
      cost_estimate_cents: 0,
      cost_estimate: '$0.00',
      steps: [
        step(0, 'research', 'Find and save matching leads', 'done', 'Found 4 weak websites and added 3 leads.'),
      ],
    },
  ]
}

function seedDemoRunLessons(): RunLesson[] {
  const now = Date.now()
  const iso = (daysAgo: number) => new Date(now - daysAgo * 86_400_000).toISOString()
  return [
    {
      id: 1,
      user_id: 'user-maya',
      account: 'Maya Chen',
      account_label: 'Maya Chen',
      job_kind: 'site_build',
      kind_label: 'Site build',
      lesson: 'A clear brief and a saved draft help the next build pass the guide check.',
      source_run_id: 'run-demo-site-ok',
      hit_count: 3,
      muted: false,
      created_at: iso(1),
      updated_at: iso(1),
      last_used_at: iso(0),
    },
    {
      id: 2,
      user_id: 'user-maya',
      account: 'Maya Chen',
      account_label: 'Maya Chen',
      job_kind: 'site_build',
      kind_label: 'Site build',
      lesson: 'Run the guide check before saving and fix every missing point first.',
      source_run_id: 'run-demo-site-fail',
      hit_count: 1,
      muted: false,
      created_at: iso(2),
      updated_at: iso(2),
      last_used_at: null,
    },
    {
      id: 3,
      user_id: 'user-maya',
      account: 'Maya Chen',
      account_label: 'Maya Chen',
      job_kind: 'email',
      kind_label: 'Outreach email',
      lesson: 'Check the sending account and keys before starting an outreach batch.',
      source_run_id: 'run-demo-email-blocked',
      hit_count: 1,
      muted: true,
      created_at: iso(4),
      updated_at: iso(3),
      last_used_at: null,
    },
    {
      id: 4,
      user_id: 'user-maya',
      account: 'Maya Chen',
      account_label: 'Maya Chen',
      job_kind: 'research',
      kind_label: 'Research',
      lesson: 'A small, specific search area gives cleaner research leads.',
      source_run_id: 'run-demo-research-old',
      hit_count: 1,
      muted: false,
      created_at: iso(20),
      updated_at: iso(20),
      last_used_at: null,
    },
  ]
}

function seedDemoImprovements(): ImprovementProposal[] {
  const now = Date.now()
  const iso = (daysAgo: number) => new Date(now - daysAgo * 86_400_000).toISOString()
  const guideTrial: ImprovementTrial = {
    id: 'tr-demo-guide',
    proposal_id: 'imp-demo-guide',
    status: 'running',
    approved: false,
    minimum_sample: 3,
    target_value: 2 / 3,
    observed_sample: 2,
    observed_successes: 2,
    observed_failures: 0,
    observed_metric: 1,
    baseline: { sample: 4, successes: 1, failures: 3, success_rate: 0.25 },
    before: { hint: '', active: false },
    after: { hint: 'Run the guide check before saving and fix every missing point first.' },
    result: {},
    progress: '2 of 3 runs checked',
    proven: false,
    complete: false,
    created_at: iso(1),
    updated_at: iso(0.1),
    evaluated_at: null,
    kept_at: null,
    reverted_at: null,
  }
  const keptTrial: ImprovementTrial = {
    id: 'tr-demo-keys',
    proposal_id: 'imp-demo-keys',
    status: 'kept',
    approved: false,
    minimum_sample: 3,
    target_value: 2 / 3,
    observed_sample: 3,
    observed_successes: 3,
    observed_failures: 0,
    observed_metric: 1,
    baseline: { sample: 3, successes: 1, failures: 2, success_rate: 0.33 },
    before: { hint: '', active: false },
    after: { hint: 'Check the sending account and keys before starting an outreach batch.' },
    result: {
      verdict: 'kept',
      target_met: true,
      reason: 'Proven on 3 real runs: 3 worked, beating the 33% baseline.',
    },
    progress: '3 of 3 runs checked',
    proven: true,
    complete: true,
    created_at: iso(5),
    updated_at: iso(0.2),
    evaluated_at: iso(0.2),
    kept_at: iso(0.2),
    reverted_at: null,
  }
  const revertedTrial: ImprovementTrial = {
    id: 'tr-demo-research',
    proposal_id: 'imp-demo-research',
    status: 'reverted',
    approved: false,
    minimum_sample: 3,
    target_value: 2 / 3,
    observed_sample: 3,
    observed_successes: 1,
    observed_failures: 2,
    observed_metric: 0.33,
    baseline: { sample: 3, successes: 2, failures: 1, success_rate: 0.67 },
    before: { hint: '', active: false },
    after: { hint: 'Use a smaller, more specific search area.' },
    result: {
      verdict: 'reverted',
      target_met: false,
      reason: 'Not proven: 1 of 3 runs worked, below the target of 67%. The change was reverted.',
    },
    progress: '3 of 3 runs checked',
    proven: false,
    complete: true,
    created_at: iso(8),
    updated_at: iso(0.5),
    evaluated_at: iso(0.5),
    kept_at: null,
    reverted_at: iso(0.5),
  }
  return [
    {
      id: 'imp-demo-limit',
      user_id: 'user-maya',
      account: 'Maya Chen',
      account_label: 'Maya Chen',
      job_kind: 'email',
      kind_label: 'Outreach email',
      title: 'Raise the job spending limit to $2.50',
      what_changes:
        'Change the job spending limit from $1.00 to $2.50 so an outreach job can finish all its steps.',
      why: 'Outreach stopped at the budget limit twice in the last 7 days. Linked run run-demo-email-blocked and one lesson show the limit hit in the middle of a batch.',
      evidence: {
        pattern: 'budget_stop',
        count: 2,
        run_ids: ['run-demo-email-blocked'],
        lessons: ['Check the sending account and keys before starting an outreach batch.'],
      },
      change_type: 'core_setting',
      change_key: 'money_guard_job_limit_cents',
      before: { setting: 'money_guard_job_limit_cents', exists: true, value: '100' },
      after: { setting: 'money_guard_job_limit_cents', value: '250' },
      target: {
        metric: 'success_rate',
        value: 2 / 3,
        description: 'At least 2 of the next 3 Outreach email runs must succeed.',
        minimum_sample: 3,
      },
      baseline: { sample: 2, successes: 0, failures: 2, success_rate: 0 },
      trials: [],
      trial: null,
      status: 'awaiting_owner',
      status_label: 'Waiting for your OK',
      core_change: true,
      risk_level: 'high',
      waiting_for_owner: true,
      can_approve: true,
      can_reject: true,
      can_revert: false,
      open: true,
      created_at: iso(0.2),
      updated_at: iso(0.2),
      decided_at: null,
      kept_at: null,
      reverted_at: null,
    },
    {
      id: 'imp-demo-guide',
      user_id: 'user-maya',
      account: 'Maya Chen',
      account_label: 'Maya Chen',
      job_kind: 'site_build',
      kind_label: 'Site build',
      title: 'Add a guide-check reminder to Site build runs',
      what_changes:
        'Add a short prompt hint that asks the builder to run the guide check and fix every missing point before saving.',
      why: 'The guide check failed in 4 of the last 6 Site build runs. Linked runs run-demo-site-fail and run-demo-site-ok share the same missing legal page.',
      evidence: {
        pattern: 'guide_missing',
        count: 4,
        run_ids: ['run-demo-site-fail', 'run-demo-site-ok'],
        lessons: ['Run the guide check before saving and fix every missing point first.'],
      },
      change_type: 'prompt_hint',
      change_key: 'hint:guide',
      before: { hint: '', active: false },
      after: { hint: 'Run the guide check before saving and fix every missing point first.' },
      target: {
        metric: 'success_rate',
        value: 2 / 3,
        description: 'At least 2 of the next 3 Site build runs must succeed.',
        minimum_sample: 3,
      },
      baseline: { sample: 4, successes: 1, failures: 3, success_rate: 0.25 },
      trials: [guideTrial],
      trial: guideTrial,
      status: 'trialling',
      status_label: 'On trial',
      core_change: false,
      risk_level: 'low',
      waiting_for_owner: false,
      can_approve: false,
      can_reject: false,
      can_revert: true,
      open: true,
      created_at: iso(1),
      updated_at: iso(0.1),
      decided_at: null,
      kept_at: null,
      reverted_at: null,
    },
    {
      id: 'imp-demo-keys',
      user_id: 'user-maya',
      account: 'Maya Chen',
      account_label: 'Maya Chen',
      job_kind: 'email',
      kind_label: 'Outreach email',
      title: 'Remind Outreach email to check keys first',
      what_changes:
        'Keep a short prompt hint that tells outreach to check the sending account and keys before starting.',
      why: 'Three outreach runs failed at the first step with the same missing-key error.',
      evidence: {
        pattern: 'step_failure',
        count: 3,
        run_ids: ['run-demo-email-blocked'],
        lessons: ['Check the sending account and keys before starting an outreach batch.'],
      },
      change_type: 'prompt_hint',
      change_key: 'hint:step:outreach',
      before: { hint: '', active: false },
      after: { hint: 'Check the sending account and keys before starting an outreach batch.' },
      target: {
        metric: 'success_rate',
        value: 2 / 3,
        description: 'At least 2 of the next 3 Outreach email runs must succeed.',
        minimum_sample: 3,
      },
      baseline: { sample: 3, successes: 1, failures: 2, success_rate: 0.33 },
      trials: [keptTrial],
      trial: keptTrial,
      status: 'kept',
      status_label: 'Kept',
      core_change: false,
      risk_level: 'low',
      waiting_for_owner: false,
      can_approve: false,
      can_reject: false,
      can_revert: true,
      open: false,
      created_at: iso(5),
      updated_at: iso(0.2),
      decided_at: null,
      kept_at: iso(0.2),
      reverted_at: null,
    },
    {
      id: 'imp-demo-research',
      user_id: 'user-maya',
      account: 'Maya Chen',
      account_label: 'Maya Chen',
      job_kind: 'research',
      kind_label: 'Research',
      title: 'Use a narrower search area for Research runs',
      what_changes: 'Add a prompt hint that asks research to use a smaller, more specific search area.',
      why: 'Research timed out with the same broad-query error twice in the last 10 days.',
      evidence: {
        pattern: 'step_failure',
        count: 2,
        run_ids: ['run-demo-research-old'],
        lessons: ['A small, specific search area gives cleaner research leads.'],
      },
      change_type: 'prompt_hint',
      change_key: 'hint:step:research',
      before: { hint: '', active: false },
      after: { hint: 'Use a smaller, more specific search area.' },
      target: {
        metric: 'success_rate',
        value: 2 / 3,
        description: 'At least 2 of the next 3 Research runs must succeed.',
        minimum_sample: 3,
      },
      baseline: { sample: 3, successes: 2, failures: 1, success_rate: 0.67 },
      trials: [revertedTrial],
      trial: revertedTrial,
      status: 'reverted',
      status_label: 'Reverted',
      core_change: false,
      risk_level: 'low',
      waiting_for_owner: false,
      can_approve: false,
      can_reject: false,
      can_revert: false,
      open: false,
      created_at: iso(8),
      updated_at: iso(0.5),
      decided_at: null,
      kept_at: null,
      reverted_at: iso(0.5),
    },
  ]
}

function handleDemoImprovements(
  method: string,
  id: string | undefined,
  sub: string | undefined,
  query: URLSearchParams,
  payload: Payload,
): unknown {
  if (id === 'settings') {
    if (method === 'GET') return { enabled: demoImprovementLoopEnabled }
    if (method === 'PUT') {
      demoImprovementLoopEnabled = payload.enabled !== false
      return { enabled: demoImprovementLoopEnabled }
    }
  }
  if (!id && method === 'GET') {
    const status = query.get('status')
    const limit = Math.max(1, Math.min(200, Number(query.get('limit') || 100)))
    const filtered = demoImprovements
      .filter((item) => !status || status === 'all' || item.status === status)
      .sort((a, b) => b.updated_at.localeCompare(a.updated_at))
    const items = filtered.slice(0, limit).map((item) => ({ ...item }))
    return {
      items,
      count: items.length,
      total: filtered.length,
      all: true,
      waiting_for_owner: items.filter((item) => item.waiting_for_owner).length,
      settings: { enabled: demoImprovementLoopEnabled },
    }
  }
  const proposal = id ? demoImprovements.find((item) => item.id === id) : undefined
  if (id && !sub && method === 'GET') {
    if (!proposal) notFound('proposal')
    return { ...proposal }
  }
  if (proposal && sub && method === 'POST') {
    const stamp = nowIso()
    if (sub === 'approve') {
      if (!proposal.can_approve) fail('This proposal is not waiting for approval.')
      const trial: ImprovementTrial = {
        id: `tr-demo-${Date.now()}`,
        proposal_id: proposal.id,
        status: 'running',
        approved: true,
        minimum_sample: proposal.target.minimum_sample,
        target_value: proposal.target.value,
        observed_sample: 0,
        observed_successes: 0,
        observed_failures: 0,
        observed_metric: null,
        baseline: { ...proposal.baseline },
        before: { ...proposal.before },
        after: { ...proposal.after },
        result: {},
        progress: `0 of ${proposal.target.minimum_sample} runs checked`,
        proven: false,
        complete: false,
        created_at: stamp,
        updated_at: stamp,
        evaluated_at: null,
        kept_at: null,
        reverted_at: null,
      }
      proposal.status = 'trialling'
      proposal.status_label = 'On trial'
      proposal.trials = [trial, ...proposal.trials]
      proposal.trial = trial
      proposal.waiting_for_owner = false
      proposal.can_approve = false
      proposal.can_reject = false
      proposal.can_revert = true
      proposal.open = true
      proposal.decided_at = stamp
      proposal.updated_at = stamp
      return { ...proposal }
    }
    if (sub === 'reject') {
      if (!proposal.can_reject) fail('This proposal cannot be rejected now.')
      proposal.status = 'rejected'
      proposal.status_label = 'Rejected'
      proposal.waiting_for_owner = false
      proposal.can_approve = false
      proposal.can_reject = false
      proposal.can_revert = false
      proposal.open = false
      proposal.decided_at = stamp
      proposal.updated_at = stamp
      return { ...proposal }
    }
    if (sub === 'revert') {
      if (!proposal.can_revert) fail('Only a kept or trialling change can be reverted.')
      proposal.status = 'reverted'
      proposal.status_label = 'Reverted'
      proposal.waiting_for_owner = false
      proposal.can_approve = false
      proposal.can_reject = false
      proposal.can_revert = false
      proposal.open = false
      proposal.reverted_at = stamp
      proposal.updated_at = stamp
      if (proposal.trial) {
        proposal.trial.status = 'reverted'
        proposal.trial.reverted_at = stamp
        proposal.trial.updated_at = stamp
        proposal.trial.result = {
          verdict: 'reverted',
          target_met: false,
          reason: 'Reverted by the owner. The exact earlier state is back and the revert is in the run log.',
        }
      }
      return { ...proposal }
    }
  }
  fail(
    `Demo mode does not include ${method} /improvements. Nothing was sent to a server.`,
  )
}

function demoLocalAiDefaultTasks(): Record<string, boolean> {
  return { route_pick: false, lesson_pick: false, judge_fail: false, paste_sort: false }
}

function seedDemoLocalAiDataset(): LocalAiDatasetStats {
  const now = new Date().toISOString()
  const counts: Record<string, LocalAiTaskCounts> = {
    route_pick: { train: 126, val: 27, test: 27, total: 180 },
    lesson_pick: { train: 70, val: 15, test: 15, total: 100 },
    judge_fail: { train: 56, val: 12, test: 12, total: 80 },
    paste_sort: { train: 42, val: 9, test: 9, total: 60 },
  }
  const titles: Record<string, string> = {
    route_pick: 'Route pick',
    lesson_pick: 'Lesson pick',
    judge_fail: 'Judge failure',
    paste_sort: 'Paste sort',
  }
  const tasks: Record<string, { task: string; title: string; counts: LocalAiTaskCounts; total: number }> = {}
  for (const key of Object.keys(counts)) {
    tasks[key] = { task: key, title: titles[key], counts: counts[key], total: counts[key].total }
  }
  return {
    built: true,
    built_at: now,
    data_dir: '/demo/data/local_ai',
    total_rows: 420,
    tasks,
    counts,
    split: 'train / val / test by time (oldest first)',
    message: 'Dataset is ready. Demo counts are fake.',
  }
}

function seedDemoLocalAiEvals(): LocalAiEvalRun[] {
  const now = Date.now()
  const iso = (hoursAgo: number) => new Date(now - hoursAgo * 3_600_000).toISOString()
  const rows: Array<{
    task: string
    title: string
    total: number
    local: number
    borrowed: number
    local_ms: number
    borrowed_ms: number
    borrowed_cost: number
    passed: boolean
    reason: string
  }> = [
    { task: 'route_pick', title: 'Route pick', total: 27, local: 24, borrowed: 21, local_ms: 210, borrowed_ms: 460, borrowed_cost: 27, passed: true, reason: 'Local accuracy is higher than NexusRoute.' },
    { task: 'lesson_pick', title: 'Lesson pick', total: 15, local: 11, borrowed: 10, local_ms: 160, borrowed_ms: 340, borrowed_cost: 15, passed: true, reason: 'Local accuracy is higher than NexusRoute.' },
    { task: 'judge_fail', title: 'Judge failure', total: 12, local: 10, borrowed: 10, local_ms: 95, borrowed_ms: 210, borrowed_cost: 12, passed: true, reason: 'Accuracy ties and local is clearly faster (at least 20% faster).' },
    { task: 'paste_sort', title: 'Paste sort', total: 9, local: 5, borrowed: 7, local_ms: 55, borrowed_ms: 170, borrowed_cost: 9, passed: false, reason: 'Local accuracy is lower than NexusRoute.' },
  ]
  const makeTasks = (multiplier: number): LocalAiEvalTask[] =>
    rows.map((row) => ({
      task: row.task,
      title: row.title,
      total: row.total,
      local_correct: Math.round(row.local * multiplier),
      local_accuracy: Math.round((row.local * multiplier) / row.total * 10000) / 10000,
      local_cost_cents: 0,
      local_ms: row.local_ms,
      borrowed_correct: row.borrowed,
      borrowed_accuracy: Math.round(row.borrowed / row.total * 10000) / 10000,
      borrowed_cost_cents: row.borrowed_cost,
      borrowed_ms: row.borrowed_ms,
      passed: multiplier === 1 ? row.passed : false,
      reason: multiplier === 1 ? row.reason : 'Local accuracy is lower than NexusRoute. Demo numbers are fake.',
    }))
  const goodTasks = makeTasks(1)
  const badTasks = makeTasks(0.5)
  const goodLocal = goodTasks.reduce((sum, row) => sum + (row.local_correct || 0), 0)
  const goodBorrowed = goodTasks.reduce((sum, row) => sum + (row.borrowed_correct || 0), 0)
  const total = goodTasks.reduce((sum, row) => sum + row.total, 0)
  return [
    {
      id: 'la-eval-demo-good',
      user_id: 'user-maya',
      created_at: iso(1),
      artifact_path: '/demo/models/nexus-small-demo.gguf',
      dataset_built_at: iso(2),
      data_dir: '/demo/data/local_ai',
      local_label: 'local model (demo)',
      borrowed_label: 'NexusRoute',
      local_accuracy: Math.round((goodLocal / total) * 10000) / 10000,
      borrowed_accuracy: Math.round((goodBorrowed / total) * 10000) / 10000,
      local_ms: 520,
      borrowed_ms: 1180,
      local_cost_cents: 0,
      borrowed_cost_cents: 63,
      eligible: true,
      eligible_tasks: ['route_pick', 'lesson_pick', 'judge_fail'],
      promoted_at: null,
      overall: {
        total,
        local_correct: goodLocal,
        borrowed_correct: goodBorrowed,
        cost_note: 'Demo numbers are fake. Local cost is always $0.00.',
        rule: 'Promote only when local beats NexusRoute on accuracy, or ties it and is at least 20% faster.',
      },
      tasks: goodTasks,
    },
    {
      id: 'la-eval-demo-old',
      user_id: 'user-maya',
      created_at: iso(26),
      artifact_path: '/demo/models/nexus-small-demo.gguf',
      dataset_built_at: iso(30),
      data_dir: '/demo/data/local_ai',
      local_label: 'local model (demo)',
      borrowed_label: 'NexusRoute',
      local_accuracy: 0.4,
      borrowed_accuracy: 0.76,
      local_ms: 640,
      borrowed_ms: 1210,
      local_cost_cents: 0,
      borrowed_cost_cents: 64,
      eligible: false,
      eligible_tasks: [],
      promoted_at: null,
      overall: {
        total,
        cost_note: 'Demo numbers are fake. Local cost is always $0.00.',
        rule: 'Promote only when local beats NexusRoute on accuracy, or ties it and is at least 20% faster.',
      },
      tasks: badTasks,
    },
  ]
}

function demoLocalAiTaskList(): LocalAiTask[] {
  const meta: Array<{ task: string; title: string; description: string }> = [
    { task: 'route_pick', title: 'Route pick', description: 'Pick which route or task kind a request belongs to.' },
    { task: 'lesson_pick', title: 'Lesson pick', description: 'Pick which past lesson fits a new build or job.' },
    { task: 'judge_fail', title: 'Judge failure', description: 'Sort a failed run into guide miss, step failure, budget stop or generic failure.' },
    { task: 'paste_sort', title: 'Paste sort', description: 'Sort pasted text into contact, invoice, link, task or note.' },
  ]
  return meta.map((row) => ({
    ...row,
    enabled: Boolean(demoLocalAiTasks[row.task]),
    active_slot: demoLocalAiTasks[row.task] ? 'local' : 'nexusroute',
    active_label: demoLocalAiTasks[row.task] ? 'local model' : 'NexusRoute',
    default_off: true,
  }))
}

function demoLocalAiSettingsPayload(): LocalAiSettings {
  const taskList = demoLocalAiTaskList()
  const enabled = taskList.some((row) => row.enabled)
  const hasModel = Boolean(demoLocalAiModelPath)
  return {
    tasks: { ...demoLocalAiTasks },
    switches: { ...demoLocalAiTasks },
    task_list: taskList,
    model_path: demoLocalAiModelPath,
    artifact_path: demoLocalAiModelPath,
    promoted_eval_id: demoLocalAiPromotedEvalId,
    promoted_at: demoLocalAiPromotedAt,
    updated_at: new Date().toISOString(),
    default_off: true,
    has_artifact: hasModel,
    local_ready: hasModel,
    active_slot: enabled ? 'local' : 'nexusroute',
    latest_eval: demoLocalAiEvals[0] || null,
    dataset: demoLocalAiDataset,
  }
}

function handleDemoLocalAi(method: string, id: string | undefined, sub: string | undefined, payload: Payload): unknown {
  if (id === 'tasks' && !sub && method === 'GET') {
    const list = demoLocalAiTaskList()
    return {
      tasks: list,
      default_off: true,
      enabled_count: list.filter((row) => row.enabled).length,
      enabled_tasks: list.filter((row) => row.enabled).map((row) => row.task),
      promoted_eval_id: demoLocalAiPromotedEvalId,
      promoted_at: demoLocalAiPromotedAt,
      has_local_model: Boolean(demoLocalAiModelPath),
      local_ready: Boolean(demoLocalAiModelPath),
      dataset_built: demoLocalAiDataset.built,
      dataset_total: demoLocalAiDataset.total_rows,
      latest_eval: demoLocalAiEvals[0]
        ? {
            id: demoLocalAiEvals[0].id,
            created_at: demoLocalAiEvals[0].created_at,
            local_accuracy: demoLocalAiEvals[0].local_accuracy,
            borrowed_accuracy: demoLocalAiEvals[0].borrowed_accuracy,
            eligible: demoLocalAiEvals[0].eligible,
          }
        : null,
      viewer_is_owner: true,
    }
  }
  if (id === 'dataset' && !sub && method === 'GET') {
    return demoLocalAiDataset
  }
  if (id === 'dataset' && sub === 'build' && method === 'POST') {
    demoLocalAiDataset = { ...seedDemoLocalAiDataset(), built_at: nowIso() }
    return {
      ok: true,
      message: `Built ${demoLocalAiDataset.total_rows} clean training rows across 4 tasks. Saved as JSONL under ${demoLocalAiDataset.data_dir}. Demo counts are fake.`,
      manifest: { tasks: demoLocalAiDataset.tasks, total_rows: demoLocalAiDataset.total_rows },
      stats: demoLocalAiDataset,
    }
  }
  if (id === 'settings' && !sub) {
    if (method === 'GET') return demoLocalAiSettingsPayload()
    if (method === 'PUT') {
      const tasks = payload.tasks
      if (tasks !== null && typeof tasks === 'object' && !Array.isArray(tasks)) {
        for (const [key, value] of Object.entries(tasks as Record<string, unknown>)) {
          if (key in demoLocalAiTasks) demoLocalAiTasks[key] = Boolean(value)
        }
      }
      if (typeof payload.model_path === 'string') demoLocalAiModelPath = payload.model_path.trim()
      return { ...demoLocalAiSettingsPayload(), ok: true, message: 'Local AI switches saved.' }
    }
  }
  if (id === 'evals' && !sub && method === 'GET') {
    return { items: demoLocalAiEvals, count: demoLocalAiEvals.length }
  }
  if (id === 'evals' && sub && method === 'GET') {
    const run = demoLocalAiEvals.find((row) => row.id === sub)
    if (!run) notFound('eval run')
    return run
  }
  if (id === 'promote' && !sub && method === 'POST') {
    const wanted = typeof payload.eval_id === 'string' ? payload.eval_id : ''
    const run = wanted ? demoLocalAiEvals.find((row) => row.id === wanted) : demoLocalAiEvals[0]
    if (!run) fail('No eval run found. Train a model, run the eval, then promote it.')
    if (!run.eligible || !run.eligible_tasks.length) {
      fail('This model did not beat NexusRoute on accuracy or tie it while clearly faster, so it was not promoted.')
    }
    if (!demoLocalAiModelPath) fail('No model artifact found. Set the model path first.')
    for (const task of run.eligible_tasks) demoLocalAiTasks[task] = true
    demoLocalAiPromotedEvalId = run.id
    demoLocalAiPromotedAt = nowIso()
    const updated = { ...run, promoted_at: demoLocalAiPromotedAt }
    demoLocalAiEvals = demoLocalAiEvals.map((row) => (row.id === run.id ? updated : row))
    return {
      ok: true,
      message: `Promoted local model. Local model now handles ${run.eligible_tasks.length} tasks in this demo.`,
      promoted_tasks: run.eligible_tasks,
      eval: updated,
      settings: demoLocalAiSettingsPayload(),
      run: { id: 'demo-run', title: 'Promote local model (demo)' },
    }
  }
  if (id === 'revert' && !sub && method === 'POST') {
    demoLocalAiTasks = demoLocalAiDefaultTasks()
    demoLocalAiPromotedEvalId = ''
    demoLocalAiPromotedAt = ''
    return {
      ok: true,
      changed: true,
      message: 'Reverted Local AI to NexusRoute. Every task uses NexusRoute now. Eval history is kept. Demo mode.',
      settings: demoLocalAiSettingsPayload(),
      run: { id: 'demo-run', title: 'Revert Local AI to NexusRoute (demo)' },
    }
  }
  fail(`Demo mode does not include ${method} /local-ai/${id || ''}. Nothing was sent to a server.`)
}

function seedDemoAssistantSettings(): AssistantSettings {
  return {
    active: 'nexusroute',
    slot: 'nexusroute',
    label: 'NexusRoute',
    indicator: 'Thinking with NexusRoute',
    local_model_path: '',
    local_available: false,
    local_model_installed: false,
    slots: [
      { value: 'nexusroute', label: 'NexusRoute', ready: true },
      { value: 'local', label: 'local model', ready: false },
    ],
    allow_member_keys: false,
  }
}

function seedDemoAssistantConversations(): AssistantConversation[] {
  const now = Date.now()
  const iso = (minutesAgo: number) => new Date(now - minutesAgo * 60_000).toISOString()
  return [
    {
      id: 'aconv-demo-maple',
      user_id: 'user-maya',
      title: 'Build a site for Maple Bean',
      created_at: iso(42),
      updated_at: iso(40),
      messages: [
        {
          id: 1,
          conversation_id: 'aconv-demo-maple',
          user_id: 'user-maya',
          role: 'user',
          content: 'Build a site for Maple Bean, a small bakery on Queen Street.',
          source: '',
          tool_lines: [],
          tools_used: [],
          created_at: iso(42),
        },
        {
          id: 2,
          conversation_id: 'aconv-demo-maple',
          user_id: 'user-maya',
          role: 'assistant',
          content:
            'Started a site build for Maple Bean. I will tell you when the first draft is ready.',
          source: 'model',
          tool_lines: [
            {
              tool: 'start_site_build',
              ok: true,
              status: 'ok',
              scope: 'sites',
              line: 'Started a site build for Maple Bean.',
            },
          ],
          tools_used: ['start_site_build'],
          created_at: iso(40),
        },
      ],
    },
    {
      id: 'aconv-demo-today',
      user_id: 'user-maya',
      title: 'What ran today?',
      created_at: iso(120),
      updated_at: iso(118),
      messages: [
        {
          id: 3,
          conversation_id: 'aconv-demo-today',
          user_id: 'user-maya',
          role: 'user',
          content: 'What ran today, and what is left in the Money guard?',
          source: '',
          tool_lines: [],
          tools_used: [],
          created_at: iso(120),
        },
        {
          id: 4,
          conversation_id: 'aconv-demo-today',
          user_id: 'user-maya',
          role: 'assistant',
          content:
            'Read the last 2 runs. The Maple Bean build is running, and one email draft waited for approval.',
          source: 'model',
          tool_lines: [
            {
              tool: 'read_run_log',
              ok: true,
              status: 'ok',
              scope: 'read',
              line: 'Read the last 2 runs from the run log.',
            },
            {
              tool: 'check_money_guard',
              ok: true,
              status: 'ok',
              scope: 'read',
              line: 'Money guard: $0.02 spent this month, $4.98 left. Job limit $1.00.',
            },
          ],
          tools_used: ['read_run_log', 'check_money_guard'],
          created_at: iso(118),
        },
      ],
    },
  ]
}

function seedDemoAssistantKeys(): AssistantKey[] {
  const now = Date.now()
  const iso = (daysAgo: number) => new Date(now - daysAgo * 86_400_000).toISOString()
  return [
    {
      id: 'nak_demo_old',
      user_id: 'user-maya',
      account_label: 'Maya Chen',
      name: 'Old booking app (fake demo key)',
      prefix: 'nxk_demo_fake_old',
      masked_key: 'nxk_demo_fake_old…',
      scopes: ['chat', 'jobs'],
      requests_per_minute: 30,
      requests_per_day: 500,
      created_at: iso(9),
      last_used_at: iso(4),
      revoked_at: iso(2),
      revoked: true,
      active: false,
      usage: { total: 3, last_minute: 0, last_day: 0 },
    },
    {
      id: 'nak_demo_script',
      user_id: 'user-maya',
      account_label: 'Maya Chen',
      name: 'Test script (fake demo key)',
      prefix: 'nxk_demo_fake_test',
      masked_key: 'nxk_demo_fake_test…',
      scopes: ['chat', 'read'],
      requests_per_minute: 10,
      requests_per_day: 100,
      created_at: iso(14),
      last_used_at: iso(11),
      revoked_at: iso(10),
      revoked: true,
      active: false,
      usage: { total: 1, last_minute: 0, last_day: 0 },
    },
  ]
}

function demoAssistantUsage(key: AssistantKey): AssistantKeyUsage {
  return {
    key,
    total: key.usage?.total ?? 0,
    last_minute: key.usage?.last_minute ?? 0,
    last_day: key.usage?.last_day ?? 0,
    recent: [],
  }
}

function demoAssistantReply(message: string, conversationId: string): {
  reply: string
  toolLines: AssistantToolLine[]
} {
  const lower = message.toLowerCase()
  if (lower.includes('site') || lower.includes('build')) {
    return {
      reply: 'Started a site build for Maple Bean. I will tell you when the first draft is ready.',
      toolLines: [
        {
          tool: 'start_site_build',
          ok: true,
          status: 'ok',
          scope: 'sites',
          line: 'Started a site build for Maple Bean.',
        },
      ],
    }
  }
  if (lower.includes('email') || lower.includes('draft') || lower.includes('send')) {
    return {
      reply:
        'Saved an email draft to sam@example.com. It waits for your approval before sending.',
      toolLines: [
        {
          tool: 'send_email',
          ok: true,
          status: 'waiting_owner',
          scope: 'email',
          line: 'Saved an email draft to sam@example.com. It waits for your approval before sending.',
        },
      ],
    }
  }
  if (lower.includes('browser') || lower.includes('form')) {
    return {
      reply:
        'Started a browser action for the renewal form and stopped before Submit for your OK.',
      toolLines: [
        {
          tool: 'run_browser_action',
          ok: true,
          status: 'ok',
          scope: 'jobs',
          line: 'Started a browser action for the renewal form and stopped for your OK.',
        },
      ],
    }
  }
  if (lower.includes('job') || lower.includes('run') || lower.includes('today') || lower.includes('status')) {
    return {
      reply:
        'Checked your latest jobs: the Maple Bean site build is running and the form waits for your OK.',
      toolLines: [
        {
          tool: 'check_job_status',
          ok: true,
          status: 'ok',
          scope: 'jobs',
          line: 'Checked job status: Maple Bean site build is running.',
        },
      ],
    }
  }
  if (lower.includes('money') || lower.includes('spend') || lower.includes('cost')) {
    return {
      reply: 'Money guard: $0.02 spent this month, $4.98 left. Job limit $1.00.',
      toolLines: [
        {
          tool: 'check_money_guard',
          ok: true,
          status: 'ok',
          scope: 'read',
          line: 'Money guard: $0.02 spent this month, $4.98 left. Job limit $1.00.',
        },
      ],
    }
  }
  return {
    reply: `I hear you. Nothing was started for that one in this demo talk (${conversationId.slice(0, 8)}).`,
    toolLines: [],
  }
}

function handleDemoAssistant(
  method: string,
  id: string | undefined,
  sub: string | undefined,
  subId: string | undefined,
  payload: Payload,
): unknown {
  const slotInfo = (): AssistantSlotInfo => ({ ...demoAssistantSettings, slots: demoAssistantSettings.slots.map((row) => ({ ...row })) })
  if (id === 'models' && !sub && method === 'GET') {
    return slotInfo()
  }
  if (id === 'settings' && !sub) {
    if (method === 'GET') return { ...demoAssistantSettings }
    if (method === 'PUT') {
      const nextSlot = payload.slot === 'local' ? 'local' : payload.slot === 'nexusroute' ? 'nexusroute' : demoAssistantSettings.slot
      const nextPath = payload.local_model_path !== undefined ? String(payload.local_model_path || '') : demoAssistantSettings.local_model_path
      const allow = payload.allow_member_keys !== undefined ? Boolean(payload.allow_member_keys) : demoAssistantSettings.allow_member_keys
      const localInstalled = Boolean(nextPath.trim())
      demoAssistantSettings = {
        ...demoAssistantSettings,
        active: nextSlot,
        slot: nextSlot,
        label: nextSlot === 'local' ? 'local model' : 'NexusRoute',
        indicator: nextSlot === 'local' ? 'Thinking with local model' : 'Thinking with NexusRoute',
        local_model_path: nextPath,
        local_available: nextSlot === 'local' ? localInstalled : false,
        local_model_installed: localInstalled,
        allow_member_keys: allow,
        slots: [
          { value: 'nexusroute', label: 'NexusRoute', ready: true },
          { value: 'local', label: 'local model', ready: localInstalled },
        ],
      }
      return { ...demoAssistantSettings }
    }
  }
  if (id === 'conversations' && !sub && method === 'GET') {
    const items: AssistantConversationSummary[] = demoAssistantConversations.map((conversation) => ({
      id: conversation.id,
      user_id: conversation.user_id,
      title: conversation.title,
      message_count: conversation.messages.length,
      last_line: conversation.messages[conversation.messages.length - 1]?.content || '',
      created_at: conversation.created_at,
      updated_at: conversation.updated_at,
    }))
    return { items, count: items.length }
  }
  if (id === 'conversations' && sub && !subId && method === 'GET') {
    const conversation = demoAssistantConversations.find((row) => row.id === sub)
    if (!conversation) notFound('conversation')
    return conversation
  }
  if (id === 'conversations' && sub && subId === 'messages' && method === 'POST') {
    const conversation = demoAssistantConversations.find((row) => row.id === sub)
    if (!conversation) notFound('conversation')
    return demoAssistantAnswer(conversation.id, String(payload.message || ''))
  }
  if (id === 'message' && sub && subId === 'assistant') {
    // not a real path; handled below
  }
  if (id === 'message' && method === 'POST') {
    const message = String(payload.message || '')
    const requested = payload.conversation_id ? String(payload.conversation_id) : ''
    const existing = demoAssistantConversations.find((row) => row.id === requested)
    const conversation = existing || {
      id: `aconv-demo-${Date.now()}`,
      user_id: 'user-maya',
      title: message.trim().slice(0, 60) || 'New talk',
      created_at: nowIso(),
      updated_at: nowIso(),
      messages: [],
    }
    if (!existing) demoAssistantConversations = [conversation, ...demoAssistantConversations]
    return demoAssistantAnswer(conversation.id, message)
  }
  if (id === 'keys' && !sub) {
    if (method === 'GET') {
      return {
        items: demoAssistantKeys.map((key) => ({ ...key, usage: { ...(key.usage || { total: 0, last_minute: 0, last_day: 0 }) } })),
        count: demoAssistantKeys.length,
        all: true,
        allow_member_keys: demoAssistantSettings.allow_member_keys,
      }
    }
    if (method === 'POST') {
      const name = String(payload.name || '').trim() || 'Demo key'
      const scopes = Array.isArray(payload.scopes) ? payload.scopes.map((item) => String(item)) : ['chat', 'read']
      const stamp = nowIso()
      const fakeSecret = `nxk_demo_fake_secret_${Math.random().toString(36).slice(2, 10)}`
      const key: AssistantKey = {
        id: `nak_demo_${Date.now()}`,
        user_id: 'user-maya',
        account_label: 'Maya Chen',
        name: `${name} (fake demo key)`,
        prefix: fakeSecret.slice(0, 18),
        masked_key: `${fakeSecret.slice(0, 18)}…`,
        scopes,
        requests_per_minute: Number(payload.requests_per_minute || 30),
        requests_per_day: Number(payload.requests_per_day || 500),
        created_at: stamp,
        last_used_at: null,
        revoked_at: stamp,
        revoked: true,
        active: false,
        usage: { total: 0, last_minute: 0, last_day: 0 },
        secret: fakeSecret,
      }
      demoAssistantKeys = [key, ...demoAssistantKeys]
      return { ...key, secret: fakeSecret }
    }
  }
  if (id === 'keys' && sub && subId === 'usage' && method === 'GET') {
    const key = demoAssistantKeys.find((row) => row.id === sub)
    if (!key) notFound('API key')
    return demoAssistantUsage(key)
  }
  if (id === 'keys' && sub && !subId && (method === 'DELETE' || method === 'POST')) {
    const key = demoAssistantKeys.find((row) => row.id === sub)
    if (!key) notFound('API key')
    if (method === 'POST') {
      // POST /keys/{id}/revoke arrives with subId === 'revoke'.
    }
    key.revoked = true
    key.active = false
    key.revoked_at = key.revoked_at || nowIso()
    return { ...key }
  }
  if (id === 'keys' && sub && subId === 'revoke' && method === 'POST') {
    const key = demoAssistantKeys.find((row) => row.id === sub)
    if (!key) notFound('API key')
    key.revoked = true
    key.active = false
    key.revoked_at = key.revoked_at || nowIso()
    return { ...key }
  }
  fail(`Demo mode does not include ${method} /assistant. Nothing was sent to a server.`)
}

function demoAssistantAnswer(conversationId: string, message: string): AssistantReply {
  const conversation = demoAssistantConversations.find((row) => row.id === conversationId)
  if (!conversation) notFound('conversation')
  const stamp = nowIso()
  const userMessage: AssistantMessage = {
    id: Date.now(),
    conversation_id: conversationId,
    user_id: 'user-maya',
    role: 'user',
    content: message,
    source: '',
    tool_lines: [],
    tools_used: [],
    created_at: stamp,
  }
  const decided = demoAssistantReply(message, conversationId)
  const assistantMessage: AssistantMessage = {
    id: Date.now() + 1,
    conversation_id: conversationId,
    user_id: 'user-maya',
    role: 'assistant',
    content: decided.reply,
    source: 'model',
    tool_lines: decided.toolLines,
    tools_used: decided.toolLines.map((line) => line.tool),
    created_at: stamp,
  }
  conversation.messages = [...conversation.messages, userMessage, assistantMessage]
  conversation.updated_at = stamp
  if (conversation.title === 'New talk' && message.trim()) {
    conversation.title = message.trim().slice(0, 60)
  }
  return {
    conversation_id: conversationId,
    reply: decided.reply,
    message: assistantMessage,
    tool_lines: decided.toolLines,
    tools_used: assistantMessage.tools_used || [],
    slot: demoAssistantSettings.slot,
    slot_label: demoAssistantSettings.label,
    source: 'model',
    created_at: stamp,
  }
}

function seedDemoBrowserActions(): BrowserActionJob[] {
  const now = Date.now()
  const iso = (daysAgo: number) => new Date(now - daysAgo * 86_400_000).toISOString()
  const shot = (id: string, label: string, tone: string, daysAgo: number): BrowserActionScreenshot => {
    const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="640" height="360" viewBox="0 0 640 360"><rect width="640" height="360" rx="18" fill="#062b29"/><circle cx="540" cy="60" r="120" fill="${tone}" opacity=".22"/><rect x="36" y="34" width="568" height="42" rx="12" fill="#0f3d3a"/><circle cx="62" cy="55" r="7" fill="#5ff0d3"/><rect x="36" y="98" width="330" height="18" rx="9" fill="#d9fffa" opacity=".85"/><rect x="36" y="132" width="250" height="12" rx="6" fill="#9bd8d1" opacity=".55"/><rect x="36" y="178" width="180" height="48" rx="12" fill="#0f3d3a" stroke="#5ff0d3" stroke-opacity=".45"/><rect x="52" y="194" width="148" height="16" rx="8" fill="#d9fffa" opacity=".65"/><rect x="36" y="242" width="180" height="48" rx="12" fill="#0f3d3a" stroke="#5ff0d3" stroke-opacity=".45"/><rect x="52" y="258" width="112" height="16" rx="8" fill="#d9fffa" opacity=".65"/><rect x="430" y="210" width="174" height="52" rx="14" fill="${tone}"/><text x="517" y="242" text-anchor="middle" font-family="system-ui,sans-serif" font-size="16" fill="#062b29">${label}</text></svg>`
    return {
      id,
      label,
      url: `data:image/svg+xml;utf8,${encodeURIComponent(svg)}`,
      taken_at: iso(daysAgo),
    }
  }
  const step = (
    index: number,
    key: string,
    title: string,
    status: string,
    summary = '',
    error = '',
  ) => ({
    index,
    key,
    title,
    status,
    result: null,
    summary,
    error,
    attempts: status === 'pending' ? 0 : 1,
    started_at: status === 'pending' ? null : iso(0.2),
    finished_at: status === 'done' ? iso(0.2) : null,
  })
  const field = (
    index: number,
    selector: string,
    label: string,
    value: string,
  ) => ({
    index,
    selector,
    label,
    value,
    secret: false,
    secret_name: '',
  })
  const base = {
    user_id: 'user-maya',
    account_label: 'Maya Chen',
    kind: 'hosted_action',
    kind_label: 'Browser action',
    scope: 'builder',
    error: '',
    page_title: '',
    meta: {},
  }
  const beforeSubmit = shot('ba-shot-before', 'Submit application', '#5ff0d3', 0.1)
  const blockedShot = shot('ba-shot-blocked', 'Sign in needed', '#b99cff', 0.4)
  const listingBefore = shot('ba-shot-list-before', 'Publish listing', '#5ff0d3', 2.1)
  const listingAfter = shot('ba-shot-list-after', 'Published', '#8fe9d8', 2.0)
  const boothShot = shot('ba-shot-booth', 'Confirm booking', '#b99cff', 3.2)
  return [
    {
      ...base,
      id: 'ba-demo-submit',
      name: 'Renew business licence form',
      status: 'awaiting_owner',
      state_label: 'Waiting for your OK',
      progress_label: 'Waiting for your OK at step 4 of 4',
      steps_done: 3,
      total_steps: 4,
      stop_requested: false,
      url: 'https://business.example.gov/renew',
      page_title: 'Business licence renewal',
      plain_summary:
        'Waiting for your OK on business.example.gov. Filled 3 fields. The next button says: Submit application.',
      plan: [
        { action: 'open', url: 'https://business.example.gov/renew', title: 'Open business.example.gov' },
        { action: 'type', selector: '#business', label: 'Business name', value: 'TZHHMsites' },
        { action: 'type', selector: '#email', label: 'Email', value: 'owner@tzhhmsites.ca' },
        { action: 'click', text: 'Submit application', label: 'Submit application', title: 'Click Submit application' },
      ],
      filled_fields: [
        field(0, '#business', 'Business name', 'TZHHMsites'),
        field(1, '#email', 'Email', 'owner@tzhhmsites.ca'),
        field(2, '#phone', 'Phone', '416-555-0142'),
      ],
      final_step_index: 3,
      final_button: 'Submit application',
      awaiting_kind: 'final_step',
      awaiting_summary:
        'Waiting for your OK on business.example.gov. Filled 3 fields. The next button says: Submit application.',
      screenshots: [beforeSubmit],
      before_screenshot: beforeSubmit,
      after_screenshot: null,
      can_approve: true,
      can_reject: true,
      can_stop: true,
      can_resume: false,
      secret_used: false,
      steps: [
        step(0, 'step_0:open', 'Open business.example.gov', 'done', 'Opened Business licence renewal.'),
        step(1, 'step_1:type', 'Fill Business name', 'done', 'Filled Business name.'),
        step(2, 'step_2:type', 'Fill Email', 'done', 'Filled Email.'),
        step(3, 'step_3:click', 'Click Submit application', 'pending'),
      ],
      created_at: iso(0.2),
      updated_at: iso(0.1),
      finished_at: null,
    },
    {
      ...base,
      id: 'ba-demo-signin',
      name: 'Check supplier invoice portal',
      status: 'awaiting_owner',
      state_label: 'Waiting for your OK',
      progress_label: 'Waiting for your OK at step 1 of 3',
      steps_done: 0,
      total_steps: 3,
      stop_requested: false,
      url: 'https://portal.example.com/login',
      page_title: 'Sign in to supplier portal',
      plain_summary:
        'Sign in needed. Nexus stopped on a login page and did not type a password.',
      plan: [
        { action: 'open', url: 'https://portal.example.com/login', title: 'Open portal.example.com' },
        { action: 'type', selector: '#invoice', label: 'Invoice number', value: 'INV-2048' },
        { action: 'click', text: 'Submit', label: 'Submit', title: 'Click Submit' },
      ],
      filled_fields: [],
      final_step_index: 2,
      final_button: 'Submit',
      awaiting_kind: 'sign_in_needed',
      awaiting_summary:
        'Sign in needed. Nexus stopped on a login page and did not type a password.',
      screenshots: [blockedShot],
      before_screenshot: blockedShot,
      after_screenshot: null,
      can_approve: false,
      can_reject: true,
      can_stop: true,
      can_resume: false,
      secret_used: false,
      steps: [
        step(0, 'step_0:open', 'Open portal.example.com', 'pending', '', 'Sign in needed.'),
        step(1, 'step_1:type', 'Fill Invoice number', 'pending'),
        step(2, 'step_2:click', 'Click Submit', 'pending'),
      ],
      created_at: iso(0.5),
      updated_at: iso(0.4),
      finished_at: null,
    },
    {
      ...base,
      id: 'ba-demo-finished',
      name: 'Update business directory listing',
      status: 'finished',
      state_label: 'Finished',
      progress_label: 'Finished 4 of 4',
      steps_done: 4,
      total_steps: 4,
      stop_requested: false,
      url: 'https://directory.example.com/edit',
      page_title: 'Directory listing editor',
      plain_summary:
        'Approved. The Publish listing button ran and the updated listing was saved.',
      plan: [
        { action: 'open', url: 'https://directory.example.com/edit', title: 'Open directory.example.com' },
        { action: 'type', selector: '#name', label: 'Name', value: 'TZHHMsites' },
        { action: 'type', selector: '#category', label: 'Category', value: 'Digital services' },
        { action: 'click', text: 'Publish listing', label: 'Publish listing', title: 'Click Publish listing' },
      ],
      filled_fields: [
        field(0, '#name', 'Name', 'TZHHMsites'),
        field(1, '#category', 'Category', 'Digital services'),
      ],
      final_step_index: 3,
      final_button: 'Publish listing',
      awaiting_kind: '',
      awaiting_summary: '',
      screenshots: [listingBefore, listingAfter],
      before_screenshot: listingBefore,
      after_screenshot: listingAfter,
      can_approve: false,
      can_reject: false,
      can_stop: false,
      can_resume: false,
      secret_used: false,
      steps: [
        step(0, 'step_0:open', 'Open directory.example.com', 'done', 'Opened Directory listing editor.'),
        step(1, 'step_1:type', 'Fill Name', 'done', 'Filled Name.'),
        step(2, 'step_2:type', 'Fill Category', 'done', 'Filled Category.'),
        step(3, 'step_3:click', 'Click Publish listing', 'done', 'Clicked Publish listing.'),
      ],
      created_at: iso(2.2),
      updated_at: iso(2.0),
      finished_at: iso(2.0),
    },
    {
      ...base,
      id: 'ba-demo-rejected',
      name: 'Book a trade show booth',
      status: 'failed',
      state_label: 'Failed',
      progress_label: 'Failed at step 3 of 3',
      steps_done: 2,
      total_steps: 3,
      stop_requested: false,
      url: 'https://events.example.com/booth',
      page_title: 'Trade show booth booking',
      plain_summary:
        'Owner rejected the final step. The job ended and a lesson was saved for the next try.',
      error: 'Owner rejected the final step: Confirm booking on events.example.com.',
      plan: [
        { action: 'open', url: 'https://events.example.com/booth', title: 'Open events.example.com' },
        { action: 'type', selector: '#company', label: 'Company', value: 'TZHHMsites' },
        { action: 'click', text: 'Confirm booking', label: 'Confirm booking', title: 'Click Confirm booking' },
      ],
      filled_fields: [field(0, '#company', 'Company', 'TZHHMsites')],
      final_step_index: 2,
      final_button: 'Confirm booking',
      awaiting_kind: '',
      awaiting_summary: '',
      screenshots: [boothShot],
      before_screenshot: boothShot,
      after_screenshot: null,
      can_approve: false,
      can_reject: false,
      can_stop: false,
      can_resume: false,
      secret_used: false,
      steps: [
        step(0, 'step_0:open', 'Open events.example.com', 'done', 'Opened Trade show booth booking.'),
        step(1, 'step_1:type', 'Fill Company', 'done', 'Filled Company.'),
        step(2, 'step_2:click', 'Click Confirm booking', 'failed', '', 'Owner rejected the final step.'),
      ],
      created_at: iso(3.3),
      updated_at: iso(3.2),
      finished_at: iso(3.2),
    },
    {
      ...base,
      id: 'ba-demo-running',
      name: 'Collect event details from listing',
      status: 'running',
      state_label: 'Running',
      progress_label: 'Running step 2 of 3',
      steps_done: 1,
      total_steps: 3,
      stop_requested: false,
      url: 'https://events.example.com',
      page_title: 'Events listing',
      plain_summary: 'Reading the event page and collecting the dates.',
      plan: [
        { action: 'open', url: 'https://events.example.com', title: 'Open events.example.com' },
        { action: 'read', title: 'Read page text' },
        { action: 'find', selector: '#dates', title: 'Find dates' },
      ],
      filled_fields: [],
      final_step_index: null,
      final_button: '',
      awaiting_kind: '',
      awaiting_summary: '',
      screenshots: [],
      before_screenshot: null,
      after_screenshot: null,
      can_approve: false,
      can_reject: false,
      can_stop: true,
      can_resume: false,
      secret_used: false,
      steps: [
        step(0, 'step_0:open', 'Open events.example.com', 'done', 'Opened Events listing.'),
        step(1, 'step_1:read', 'Read page text', 'pending'),
        step(2, 'step_2:find', 'Find dates', 'pending'),
      ],
      created_at: iso(0.05),
      updated_at: iso(0.02),
      finished_at: null,
    },
  ]
}

function handleDemoBrowserActions(
  method: string,
  id: string | undefined,
  sub: string | undefined,
  _query: URLSearchParams,
  payload: Payload,
): unknown {
  const settings = (): BrowserActionSettings => ({ ...demoBrowserSettings })
  if (id === 'settings') {
    if (method === 'GET') return settings()
    if (method === 'PUT') {
      demoBrowserSettings = {
        enabled: payload.enabled !== false,
        max_browsers: Math.max(1, Math.min(3, Number(payload.max_browsers || 1))),
        allowed_sites: Array.isArray(payload.allowed_sites)
          ? payload.allowed_sites.map((item) => String(item).trim()).filter(Boolean)
          : [],
      }
      return settings()
    }
  }
  if (!id && method === 'GET') {
    const items = demoBrowserActions.map((job) => ({ ...job }))
    return {
      items,
      count: items.length,
      total: items.length,
      all: true,
      active_count: items.filter((job) => job.status === 'running').length,
      settings: settings(),
    }
  }
  if (!id && method === 'POST') {
    if (!demoBrowserSettings.enabled) {
      fail('Browser actions are off. Ask the owner to turn them on first.')
    }
    const actions = Array.isArray(payload.actions) ? payload.actions : []
    if (!actions.length) fail('Add at least one browser step.')
    if (demoBrowserActions.filter((job) => job.status === 'running').length >= demoBrowserSettings.max_browsers) {
      fail('This account already has the most browser actions running.')
    }
    const now = nowIso()
    const last = (actions[actions.length - 1] || {}) as Record<string, unknown>
    const finalText = String(last.text || last.selector || last.label || '')
    const isFinal = /(submit|send|pay|buy|place order|confirm|book|delete|subscribe|publish)/i.test(finalText)
    const steps = actions.map((raw, index) => {
      const item = raw as Record<string, unknown>
      return {
        index,
        key: `step_${index}:${String(item.action || 'step')}`,
        title: String(item.title || item.label || item.action || `Step ${index + 1}`),
        status: isFinal && index === actions.length - 1 ? 'pending' : 'done',
        result: null,
        summary: '',
        error: '',
        attempts: isFinal && index === actions.length - 1 ? 0 : 1,
        started_at: now,
        finished_at: isFinal && index === actions.length - 1 ? null : now,
      }
    })
    const url = String(payload.url || actions.find((raw) => (raw as Record<string, unknown>).url)?.url || '')
    const filled = actions
      .filter((raw) => (raw as Record<string, unknown>).action === 'type')
      .map((raw, index) => {
        const item = raw as Record<string, unknown>
        return {
          index,
          selector: String(item.selector || ''),
          label: String(item.label || item.name || item.selector || 'Field'),
          value: item.secret ? '[hidden secret]' : String(item.value || ''),
          secret: Boolean(item.secret),
          secret_name: String(item.secret_name || ''),
        }
      })
    const job: BrowserActionJob = {
      id: `ba-demo-${Date.now()}`,
      user_id: 'user-maya',
      account_label: 'Maya Chen',
      kind: 'hosted_action',
      kind_label: 'Browser action',
      scope: 'builder',
      name: String(payload.name || 'Browser action'),
      status: isFinal ? 'awaiting_owner' : 'finished',
      state_label: isFinal ? 'Waiting for your OK' : 'Finished',
      progress_label: isFinal ? `Waiting for your OK at step ${actions.length} of ${actions.length}` : `Finished ${actions.length} of ${actions.length}`,
      steps_done: steps.filter((row) => row.status === 'done').length,
      total_steps: steps.length,
      error: '',
      stop_requested: false,
      url,
      page_title: '',
      plain_summary: isFinal ? `Waiting for your OK on ${url}. The next button says: ${finalText}.` : 'Browser action finished.',
      plan: actions as BrowserActionJob['plan'],
      filled_fields: filled,
      final_step_index: isFinal ? actions.length - 1 : null,
      final_button: isFinal ? finalText : '',
      awaiting_kind: isFinal ? 'final_step' : '',
      awaiting_summary: isFinal ? `Waiting for your OK on ${url}. The next button says: ${finalText}.` : '',
      screenshots: [],
      before_screenshot: null,
      after_screenshot: null,
      can_approve: isFinal,
      can_reject: isFinal,
      can_stop: isFinal,
      can_resume: false,
      secret_used: filled.some((row) => row.secret),
      steps,
      created_at: now,
      updated_at: now,
      finished_at: isFinal ? null : now,
      meta: {},
    }
    demoBrowserActions = [job, ...demoBrowserActions]
    return { ...job }
  }
  const job = id ? demoBrowserActions.find((item) => item.id === id) : undefined
  if (id && !sub && method === 'GET') {
    if (!job) notFound('browser action')
    return { ...job }
  }
  if (job && sub && method === 'POST') {
    const stamp = nowIso()
    if (sub === 'stop') {
      if (job.status === 'finished' || job.status === 'failed') fail('This browser action already ended.')
      job.status = 'paused'
      job.state_label = 'Paused'
      job.stop_requested = true
      job.awaiting_kind = ''
      job.can_approve = false
      job.can_reject = false
      job.can_stop = false
      job.can_resume = true
      job.updated_at = stamp
      return { ...job }
    }
    if (sub === 'resume') {
      if (job.status !== 'paused') fail('Only a paused browser action can resume.')
      job.status = 'running'
      job.state_label = 'Running'
      job.stop_requested = false
      job.can_resume = false
      job.can_stop = true
      job.updated_at = stamp
      return { ...job }
    }
    if (sub === 'approve') {
      if (!job.can_approve) fail('This browser action is not waiting for approval.')
      const finalStep = job.steps.find((row) => row.status === 'pending')
      if (finalStep) {
        finalStep.status = 'done'
        finalStep.summary = `Clicked ${job.final_button || 'the final button'}.`
        finalStep.finished_at = stamp
      }
      job.steps_done = job.steps.filter((row) => row.status === 'done').length
      job.status = 'finished'
      job.state_label = 'Finished'
      job.progress_label = `Finished ${job.steps_done} of ${job.total_steps}`
      job.awaiting_kind = ''
      job.awaiting_summary = ''
      job.plain_summary = `Approved. The ${job.final_button || 'final'} button ran and the form was sent.`
      job.can_approve = false
      job.can_reject = false
      job.can_stop = false
      job.can_resume = false
      const after: BrowserActionScreenshot = {
        id: `ba-shot-after-${Date.now()}`,
        label: 'After final step',
        url: job.before_screenshot?.url || '',
        taken_at: stamp,
      }
      job.after_screenshot = after
      job.screenshots = [...job.screenshots, after]
      job.updated_at = stamp
      job.finished_at = stamp
      return { ...job }
    }
    if (sub === 'reject') {
      if (!job.can_reject) fail('This browser action cannot be rejected now.')
      const next = job.steps.find((row) => row.status !== 'done')
      job.error = job.awaiting_kind === 'sign_in_needed'
        ? 'Owner rejected the job: sign in is needed on the page.'
        : 'Owner rejected the final step.'
      if (next) {
        next.status = 'failed'
        next.error = job.error
        next.finished_at = stamp
      }
      job.status = 'failed'
      job.state_label = 'Failed'
      job.progress_label = `Failed at step ${(next?.index ?? 0) + 1} of ${job.total_steps}`
      job.plain_summary = 'Owner rejected the final step. The job ended and a lesson was saved for the next try.'
      job.awaiting_kind = ''
      job.awaiting_summary = ''
      job.can_approve = false
      job.can_reject = false
      job.can_stop = false
      job.can_resume = false
      job.updated_at = stamp
      job.finished_at = stamp
      return { ...job }
    }
  }
  fail(`Demo mode does not include ${method} /browser-actions. Nothing was sent to a server.`)
}

function handleDemoRuns(
  method: string,
  id: string | undefined,
  sub: string | undefined,
  query: URLSearchParams,
  payload: Payload,
): unknown {
  const statsWindow = (span: number): RunStatsWindow => {
    const cutoff = Date.now() - (span - 1) * 86_400_000
    const rows = demoRuns.filter((run) => {
      const value = new Date(run.started_at).getTime()
      return Number.isFinite(value) && value >= cutoff
    })
    const countsByKind: Record<string, number> = {}
    const countsByOutcome: Record<string, number> = {}
    for (const run of rows) {
      countsByKind[run.kind] = (countsByKind[run.kind] ?? 0) + 1
      countsByOutcome[run.outcome] = (countsByOutcome[run.outcome] ?? 0) + 1
    }
    return {
      days: span,
      since: new Date(cutoff).toISOString().slice(0, 10),
      total: rows.length,
      by_kind: Object.entries(countsByKind).map(([kind, count]) => ({
        kind,
        label:
          demoRuns.find((run) => run.kind === kind)?.kind_label ?? kind,
        count,
      })),
      by_outcome: Object.entries(countsByOutcome).map(([outcome, count]) => ({
        outcome,
        label: outcome.slice(0, 1).toUpperCase() + outcome.slice(1),
        count,
      })),
      counts_by_kind: countsByKind,
      counts_by_outcome: countsByOutcome,
    }
  }
  if (!id && method === 'GET') {
    const kind = query.get('kind')
    const outcome = query.get('outcome')
    const limit = Math.max(1, Math.min(200, Number(query.get('limit') || 50)))
    const filtered = demoRuns
      .filter((run) => !kind || kind === 'all' || run.kind === kind)
      .filter((run) => !outcome || outcome === 'all' || run.outcome === outcome)
      .sort((a, b) => b.started_at.localeCompare(a.started_at))
    const items = filtered.slice(0, limit).map((run) => ({ ...run, steps: [] }))
    return {
      items,
      count: items.length,
      total: filtered.length,
      all: true,
      limit,
      offset: 0,
    }
  }
  if (id === 'stats' && !sub && method === 'GET') {
    const requested = Math.max(1, Math.min(90, Number(query.get('days') || 7)))
    const windows = { '7': statsWindow(7), '30': statsWindow(30) }
    const top = requested === 30 ? windows['30'] : windows['7']
    const stats: RunStats = {
      generated_at: nowIso(),
      ...top,
      days: requested,
      windows,
      all: true,
    }
    return stats
  }
  if (id === 'lessons') {
    if (!sub && method === 'GET') {
      const includeMuted = query.get('include_muted') !== 'false'
      const items = demoRunLessons
        .filter((lesson) => includeMuted || !lesson.muted)
        .map((lesson) => ({ ...lesson }))
      return { items, count: items.length, total: items.length, all: true }
    }
    if (sub && method === 'PATCH') {
      const lesson = demoRunLessons.find((item) => item.id === Number(sub))
      if (!lesson) notFound('lesson')
      lesson.muted = payload.muted !== false
      lesson.updated_at = nowIso()
      return { ...lesson }
    }
    if (sub && method === 'DELETE') {
      const before = demoRunLessons.length
      demoRunLessons = demoRunLessons.filter((item) => item.id !== Number(sub))
      if (demoRunLessons.length === before) notFound('lesson')
      return undefined
    }
  }
  if (id && !sub && method === 'GET') {
    const run = demoRuns.find((item) => item.id === id)
    if (!run) notFound('run')
    return { ...run }
  }
  fail(`Demo mode does not include ${method} /runs. Nothing was sent to a server.`)
}

function refreshDemoJobLabels(job: LongJob): void {
  if (job.status === 'finished') {
    job.state_label = 'Finished'
    job.progress_label = `Finished ${job.steps_done} of ${job.total_steps}`
    job.finished_at = job.finished_at || nowIso()
  } else if (job.status === 'failed') {
    job.state_label = 'Failed'
    const failedStep = job.steps.find((step) => step.status === 'failed')
    const number = failedStep ? failedStep.index + 1 : Math.min(job.steps_done + 1, job.total_steps)
    job.progress_label = `Failed at step ${number} of ${job.total_steps}`
    job.failed_step = failedStep ? failedStep.index : job.failed_step
  } else if (job.status === 'paused') {
    job.state_label = 'Paused'
    job.progress_label = `Paused after step ${job.steps_done} of ${job.total_steps}`
  } else {
    job.state_label = 'Running'
    job.progress_label = `Running step ${Math.min(job.steps_done + 1, job.total_steps)} of ${job.total_steps}`
  }
  job.updated_at = nowIso()
  job.last_step_at = job.updated_at
  job.next_attempt_at = job.next_attempt_at ?? null
  job.run_in_background = demoBackgroundJobsEnabled
  if (!demoBackgroundJobsEnabled) {
    job.tab_closed_label = ''
  } else if (job.status === 'running') {
    job.tab_closed_label = 'Running without the tab open'
  } else if (job.status === 'paused' && job.next_attempt_at) {
    job.tab_closed_label = 'Trying again without the tab open'
  } else {
    job.tab_closed_label = ''
  }
}

function handleDemoJobs(
  method: string,
  id: string | undefined,
  sub: string | undefined,
  subId: string | undefined,
  query: URLSearchParams,
  payload: Payload,
): unknown {
  if (id === 'clones') {
    const cloneSettings = (): CloneWorkerSettings => ({
      enabled: demoCloneWorkersEnabled,
      cap: demoCloneWorkersCap,
    })
    if (!sub && method === 'GET') {
      const active = demoClones
        .filter((item) => item.status === 'running' || item.status === 'created')
        .map((item) => clone(item))
      const recent = demoClones
        .filter((item) => item.status !== 'running' && item.status !== 'created')
        .map((item) => clone(item))
      const list: CloneWorkerList = {
        items: [...active, ...recent],
        active,
        recent,
        count: active.length,
        active_count: active.length,
        recent_count: recent.length,
        total: active.length + recent.length,
        all: false,
        settings: cloneSettings(),
      }
      return list
    }
    if (sub === 'settings' && !subId) {
      if (method === 'GET') return cloneSettings()
      if (method === 'PUT') {
        demoCloneWorkersEnabled = payload.enabled !== false
        const cap = Number(payload.cap)
        demoCloneWorkersCap = Number.isFinite(cap)
          ? Math.max(1, Math.min(6, Math.round(cap)))
          : demoCloneWorkersCap
        return cloneSettings()
      }
    }
    const found = sub ? demoClones.find((item) => item.id === sub) : undefined
    if (!found) notFound('clone')
    if (!subId && method === 'GET') return clone(found)
    if (subId === 'kill' && method === 'POST') {
      if (found.status === 'running' || found.status === 'created') {
        const stamp = nowIso()
        found.status = 'deleted'
        found.outcome = 'killed'
        found.state_label = 'Killed'
        found.active = false
        found.result_line = 'Killed by owner. The job is paused and can be resumed.'
        found.finished_at = stamp
        found.deleted_at = stamp
        found.updated_at = stamp
        found.lease_expires_at = null
        const job = demoJobs.find((item) => item.id === found.job_id)
        if (job) {
          job.status = 'paused'
          job.stop_requested = true
          job.next_attempt_at = null
          refreshDemoJobLabels(job)
        }
      }
      return clone(found)
    }
  }
  if (id === 'settings' && !sub) {
    const setting = (): LongJobSettings => ({
      run_in_background: demoBackgroundJobsEnabled,
    })
    if (method === 'GET') return setting()
    if (method === 'PUT') {
      demoBackgroundJobsEnabled = payload.run_in_background !== false
      for (const job of demoJobs) refreshDemoJobLabels(job)
      return setting()
    }
  }
  if (!id && method === 'GET') {
    const scope = query.get('scope')
    const items = demoJobs
      .filter((job) => !scope || job.scope === scope)
      .map((job) => clone(job))
    const list: LongJobList = {
      items,
      count: items.length,
      total: items.length,
      all: false,
    }
    return list
  }
  const job = id ? demoJobs.find((item) => item.id === id) : undefined
  if (!job) notFound('job')
  if (!sub && method === 'GET') return clone(job)
  if (sub === 'stop' && !subId && method === 'POST') {
    if (job.status !== 'finished') job.status = 'paused'
    job.stop_requested = false
    refreshDemoJobLabels(job)
    return clone(job)
  }
  if (sub === 'resume' && !subId && method === 'POST') {
    if (job.status !== 'finished') {
      job.status = 'running'
      job.error = ''
      job.stop_requested = false
      refreshDemoJobLabels(job)
    }
    return clone(job)
  }
  if (sub === 'steps' && subId !== undefined && method === 'POST') {
    const step = job.steps.find((item) => item.index === Number(subId))
    if (!step) notFound('job step')
    step.status = 'done'
    step.error = ''
    step.summary = 'Retried and finished.'
    step.finished_at = nowIso()
    job.steps_done = job.steps.filter((item) => item.status === 'done').length
    job.failed_step = null
    job.error = ''
    job.status = job.steps_done >= job.total_steps ? 'finished' : 'paused'
    refreshDemoJobLabels(job)
    return clone(job)
  }
  if (!sub && method === 'DELETE') {
    demoJobs = demoJobs.filter((item) => item.id !== id)
    return undefined
  }
  return { handled: false }
}

function handleDemoBusiness(
  method: string,
  id: string | undefined,
  sub: string | undefined,
  subId: string | undefined,
  query: URLSearchParams,
  payload: Payload,
): { handled: boolean; value?: unknown } {
  const done = (value?: unknown) => ({ handled: true, value })
  const has = (key: string) => Object.prototype.hasOwnProperty.call(payload, key)
  const today = query.get('today') || todayKey()

  if (id === 'researcher') {
    if (sub === 'leads' && !subId && method === 'GET') {
      return done({
        leads: [],
        alerts: [],
        counts: {},
        quota: {
          limits: { first_hour: 3, first_day: 5, first_week: 10, per_day: 100 },
          window: 'first_hour',
          limit: 3,
          used: 0,
          remaining: 3,
          limit_reached: false,
          next_available_at: null,
          note: 'AgentMail limits: 3 different recipients in the first hour, 5 in the first day, 10 in the first week, then 100 a day.',
          queued: 0,
        },
      })
    }
    return { handled: false }
  }

  if (id === 'call-sheets') {
    if (!sub && method === 'GET') {
      return done(demoCallSheets())
    }
    if (sub && !subId && method === 'GET') {
      const company = demoFoundation.companies.find((item) => item.id === sub)
      if (!company) notFound('company')
      if (company.do_not_call) {
        fail(`Do not call again. ${company.do_not_call_reason || 'Owner marked this company Do not call again.'}`)
      }
      return done(demoCallSheetFor(company))
    }
    if (sub && subId === 'outcome' && method === 'POST') {
      const company = demoFoundation.companies.find((item) => item.id === sub)
      if (!company) notFound('company')
      if (company.do_not_call) {
        fail(`Do not call again. ${company.do_not_call_reason || 'Owner marked this company Do not call again.'}`)
      }
      const outcome = text(payload.outcome) as BusinessCallSheetOutcome
      if (!['interested', 'not_now', 'do_not_call'].includes(outcome)) {
        fail('Choose Interested, Not now, or Do not call again.')
      }
      const cleanNote =
        text(payload.note).trim().slice(0, 500) ||
        (outcome === 'interested'
          ? 'Interested on the call.'
          : outcome === 'not_now'
            ? 'Not now.'
            : 'Owner marked this company Do not call again.')
      const nextDate =
        outcome === 'do_not_call' ? null : text(payload.next_date).trim().slice(0, 10) || null
      if (nextDate && !/^\d{4}-\d{2}-\d{2}$/.test(nextDate)) {
        fail('Next date must use YYYY-MM-DD.')
      }
      const stamp = nowIso()
      const callOutcome: BusinessCallOutcome = outcome === 'interested' ? 'interested' : 'not_interested'
      const callerName = state.user.display_name || 'Owner'
      const companyStatus = company.status === 'sold' ? 'sold' : outcome === 'interested' ? 'interested' : 'lost'
      const call: BusinessCall = {
        id: nextStringId('biz-call'),
        company_id: company.id,
        company_name: company.company_name,
        company_status: companyStatus,
        caller_id: null,
        caller_name: callerName,
        called_at: stamp.slice(0, 16),
        outcome: callOutcome,
        notes: cleanNote,
        next_follow_up: nextDate,
        checklist: {
          contacted: true,
          decision_maker_reached: outcome === 'interested',
          interested: outcome === 'interested',
          price_discussed: false,
          follow_up_required: Boolean(nextDate) && outcome === 'not_now',
          sold: false,
        },
        created_at: stamp,
      }
      demoFoundation.calls.push(call)
      company.status = companyStatus
      company.last_touched_at = stamp
      company.call_sheet_outcome = outcome
      company.call_sheet_note = cleanNote
      company.call_sheet_day = stamp.slice(0, 10)
      company.next_call_date = nextDate
      if (outcome === 'do_not_call') {
        company.do_not_call = true
        company.do_not_call_at = stamp
        company.do_not_call_reason = cleanNote
        return done({ do_not_call: true, hidden_reason: cleanNote, sheet: null })
      }
      return done({ do_not_call: false, hidden_reason: '', sheet: demoCallSheetFor(company) })
    }
  }

  if (id === 'quotes') {
    if (!sub && method === 'GET') {
      return done(
        [...demoFoundation.quotes].sort((a, b) => b.created_at.localeCompare(a.created_at)),
      )
    }
    if (sub && !subId && method === 'GET') {
      const quote = demoFoundation.quotes.find((item) => item.id === sub)
      if (!quote) notFound('quote')
      return done(quote)
    }
    if (sub && subId === 'retry' && method === 'POST') {
      const quote = demoFoundation.quotes.find((item) => item.id === sub)
      if (!quote) notFound('quote')
      return done(quote)
    }
    if (sub && subId === 'price' && method === 'POST') {
      const quote = demoFoundation.quotes.find((item) => item.id === sub)
      if (!quote) notFound('quote')
      quote.price_status = 'ready'
      quote.price_error = ''
      return done(quote)
    }
    if (sub && subId === 'price' && method === 'PATCH') {
      const quote = demoFoundation.quotes.find((item) => item.id === sub)
      if (!quote) notFound('quote')
      const cents = Number(payload.amount_cents)
      if (!Number.isFinite(cents) || cents < 0) fail('Write a price of zero or more.')
      const note = text(payload.note).trim().slice(0, 2000)
      const stamp = nowIso()
      quote.accepted_price_cents = Math.round(cents)
      quote.accepted_price_note = note
      quote.accepted_price_at = stamp
      quote.updated_at = stamp
      quote.activity.push({
        at: stamp,
        action: 'Accepted quote price',
        detail: `$${Math.floor(quote.accepted_price_cents / 100).toLocaleString('en-CA')} CAD${note ? `. Note: ${note}` : '.'}`,
        status: 'ok',
      })
      const company = demoFoundation.companies.find((item) => item.id === quote.company_id)
      if (company) {
        company.accepted_price_cents = quote.accepted_price_cents
        company.accepted_price_note = note
        company.accepted_price_currency = 'CAD'
        company.accepted_price_at = stamp
        company.last_touched_at = stamp
      }
      return done(quote)
    }
    return { handled: false }
  }

  if (id === 'team') {
    if (!sub && method === 'GET') {
      return done(demoBizTeam(today))
    }
    if (!sub && method === 'POST') {
      const name = text(payload.name).trim()
      const email = text(payload.email).trim()
      if (!name) fail('Write the team member’s name.')
      if (!email || !email.includes('@')) fail('Write an email like name@example.com.')
      if (demoFoundation.team.some((member) => member.name.toLowerCase() === name.toLowerCase())) {
        fail('That person is already on the team.')
      }
      const stamp = nowIso()
      const member: DemoFoundationTeam = {
        id: nextStringId('biz-team'),
        name: name.slice(0, 120),
        email: email.slice(0, 200),
        created_at: stamp,
        updated_at: stamp,
      }
      demoFoundation.team.push(member)
      return done(demoBizTeam(today).find((item) => item.id === member.id))
    }
    if (sub && !subId && method === 'PATCH') {
      const member = demoFoundation.team.find((item) => item.id === sub)
      if (!member) notFound('team member')
      if (has('name')) {
        const name = text(payload.name).trim()
        if (!name) fail('Write the team member’s name.')
        member.name = name.slice(0, 120)
      }
      if (has('email')) {
        member.email = text(payload.email).trim().slice(0, 200)
      }
      member.updated_at = nowIso()
      return done(demoBizTeam(today).find((item) => item.id === member.id))
    }
    if (sub && !subId && method === 'DELETE') {
      const index = demoFoundation.team.findIndex((item) => item.id === sub)
      if (index === -1) notFound('team member')
      demoFoundation.team.splice(index, 1)
      for (const company of demoFoundation.companies) {
        if (company.assigned_to === sub) company.assigned_to = null
      }
      for (const call of demoFoundation.calls) {
        if (call.caller_id === sub) call.caller_id = null
      }
      return done()
    }
    return { handled: false }
  }

  if (id === 'companies') {
    if (!sub && method === 'GET') {
      return done(demoFoundation.companies.map((company) => demoBizCompany(company, today)))
    }
    if (!sub && method === 'POST') {
      const name = text(payload.company_name).trim()
      if (!name) fail('Write the company name first.')
      if (
        demoFoundation.companies.some(
          (company) => company.company_name.toLowerCase() === name.toLowerCase(),
        )
      ) {
        fail('That company is already in the demo workspace.')
      }
      const assigned = text(payload.assigned_to).trim() || null
      if (assigned && !demoFoundation.team.some((member) => member.id === assigned)) {
        fail('Choose a team member for the assigned owner.')
      }
      const website = text(payload.website_status) as BusinessWebsiteStatus
      const status = text(payload.status) as BusinessCompanyStatus
      const stamp = nowIso()
      const company: BusinessCompany = {
        id: nextStringId('biz-co'),
        company_name: name.slice(0, 160),
        location: text(payload.location).trim().slice(0, 200),
        services: text(payload.services).trim().slice(0, 1000),
        website_status: BIZ_WEBSITE_STATUSES.includes(website) ? website : 'none',
        social_google: text(payload.social_google).trim().slice(0, 500),
        social_instagram: text(payload.social_instagram).trim().slice(0, 500),
        social_facebook: text(payload.social_facebook).trim().slice(0, 500),
        phone: text(payload.phone).trim().slice(0, 80),
        email: text(payload.email).trim().slice(0, 200),
        source: text(payload.source).trim().slice(0, 160),
        status: BIZ_COMPANY_STATUSES.includes(status) ? status : 'new',
        assigned_to: assigned,
        assigned_to_name: demoFoundation.team.find((member) => member.id === assigned)?.name ?? null,
        notes: text(payload.notes).trim().slice(0, 10000),
        research_profile:
          payload.research_profile && typeof payload.research_profile === 'object'
            ? (payload.research_profile as Record<string, unknown>)
            : {},
        created_at: stamp,
        last_touched_at: stamp,
        call_count: 0,
        last_called_at: null,
        next_follow_up: null,
        follow_up_overdue: false,
      }
      demoFoundation.companies.unshift(company)
      return done(demoBizCompany(company, today))
    }
    if (sub && !subId && method === 'GET') {
      const company = demoFoundation.companies.find((item) => item.id === sub)
      if (!company) notFound('company')
      return done(demoBizCompany(company, today))
    }
    if (sub && !subId && method === 'PATCH') {
      const company = demoFoundation.companies.find((item) => item.id === sub)
      if (!company) notFound('company')
      if (has('company_name')) {
        const name = text(payload.company_name).trim()
        if (!name) fail('Write the company name first.')
        if (
          demoFoundation.companies.some(
            (item) => item.id !== company.id && item.company_name.toLowerCase() === name.toLowerCase(),
          )
        ) {
          fail('That company is already in the demo workspace.')
        }
        company.company_name = name.slice(0, 160)
      }
      for (const field of [
        'location',
        'services',
        'social_google',
        'social_instagram',
        'social_facebook',
        'phone',
        'email',
        'source',
        'notes',
      ] as const) {
        if (has(field)) company[field] = text(payload[field]).trim()
      }
      if (has('website_status')) {
        const website = text(payload.website_status) as BusinessWebsiteStatus
        if (!BIZ_WEBSITE_STATUSES.includes(website)) fail('Choose a valid website status.')
        company.website_status = website
      }
      if (has('status')) {
        const status = text(payload.status) as BusinessCompanyStatus
        if (!BIZ_COMPANY_STATUSES.includes(status)) fail('Choose a valid company status.')
        company.status = status
      }
      if (has('assigned_to')) {
        const assigned = text(payload.assigned_to).trim() || null
        if (assigned && !demoFoundation.team.some((member) => member.id === assigned)) {
          fail('Choose a team member for the assigned owner.')
        }
        company.assigned_to = assigned
      }
      if (has('research_profile') && payload.research_profile && typeof payload.research_profile === 'object') {
        company.research_profile = payload.research_profile as Record<string, unknown>
      }
      company.last_touched_at = nowIso()
      return done(demoBizCompany(company, today))
    }
    if (sub && !subId && method === 'DELETE') {
      const index = demoFoundation.companies.findIndex((item) => item.id === sub)
      if (index === -1) notFound('company')
      demoFoundation.companies.splice(index, 1)
      demoFoundation.calls = demoFoundation.calls.filter((call) => call.company_id !== sub)
      demoFoundation.payments = demoFoundation.payments.filter((payment) => payment.company_id !== sub)
      return done()
    }
    return { handled: false }
  }

  if (id === 'calls') {
    if (!sub && method === 'GET') {
      const companyId = query.get('company_id')
      return done(
        [...demoFoundation.calls]
          .filter((call) => !companyId || call.company_id === companyId)
          .sort(
            (a, b) =>
              b.called_at.localeCompare(a.called_at) || b.created_at.localeCompare(a.created_at),
          ),
      )
    }
    if (!sub && method === 'POST') {
      const company = demoFoundation.companies.find(
        (item) => item.id === text(payload.company_id),
      )
      if (!company) fail('Choose the company for this call.')
      const outcome = text(payload.outcome) as BusinessCallOutcome
      if (!BIZ_OUTCOMES.includes(outcome)) fail('Choose the call outcome.')
      const hasChecklist =
        Boolean(payload.checklist) &&
        typeof payload.checklist === 'object' &&
        Object.keys(payload.checklist as object).length > 0
      const checklist = demoBizChecklist(payload.checklist)
      if (outcome === 'sold' || checklist.sold) {
        checklist.sold = true
        checklist.contacted = true
      } else if (!hasChecklist) {
        if (outcome === 'no_answer') checklist.contacted = true
        if (outcome === 'decision_maker_reached') {
          checklist.contacted = true
          checklist.decision_maker_reached = true
        }
        if (outcome === 'interested') {
          checklist.contacted = true
          checklist.decision_maker_reached = true
          checklist.interested = true
        }
        if (outcome === 'follow_up') {
          checklist.contacted = true
          checklist.follow_up_required = true
        }
      }
      const callerId = text(payload.caller_id).trim()
      const member = callerId
        ? demoFoundation.team.find((item) => item.id === callerId)
        : undefined
      const callerName =
        member?.name || text(payload.caller_name).trim().slice(0, 120) || 'Unassigned'
      let nextFollowUp = text(payload.next_follow_up).trim() || null
      if (outcome === 'sold' || checklist.sold) nextFollowUp = null
      if (
        !checklist.sold &&
        (outcome === 'follow_up' || checklist.follow_up_required) &&
        !nextFollowUp
      ) {
        fail('Add a next follow-up date when the call needs a follow-up.')
      }
      company.status = demoBizStatusAfterCall(company.status, outcome, checklist)
      company.last_touched_at = nowIso()
      const call: BusinessCall = {
        id: nextStringId('biz-call'),
        company_id: company.id,
        company_name: company.company_name,
        company_status: company.status,
        caller_id: member?.id ?? null,
        caller_name: callerName,
        called_at: text(payload.called_at).trim().replace(' ', 'T').slice(0, 16) || nowIso().slice(0, 16),
        outcome,
        notes: text(payload.notes).trim().slice(0, 4000),
        next_follow_up: nextFollowUp,
        checklist,
        created_at: nowIso(),
      }
      demoFoundation.calls.push(call)
      return done(call)
    }
    if (sub && !subId && method === 'DELETE') {
      const index = demoFoundation.calls.findIndex((call) => call.id === sub)
      if (index === -1) notFound('call')
      const [removed] = demoFoundation.calls.splice(index, 1)
      const company = demoFoundation.companies.find((item) => item.id === removed.company_id)
      if (company) company.last_touched_at = nowIso()
      return done()
    }
    return { handled: false }
  }

  if (id === 'follow-ups' && !sub && method === 'GET') {
    const scope = query.get('scope') || 'open'
    const items = demoBizFollowUps(today)
    return done(scope === 'due' ? items.filter((item) => item.due_date <= today) : items)
  }

  if (id === 'payments') {
    if (!sub && method === 'GET') {
      const companyId = query.get('company_id')
      const status = query.get('status')
      return done(
        [...demoFoundation.payments]
          .filter((payment) => !companyId || payment.company_id === companyId)
          .filter((payment) => !status || payment.status === status)
          .sort(
            (a, b) =>
              b.payment_date.localeCompare(a.payment_date) ||
              b.created_at.localeCompare(a.created_at),
          ),
      )
    }
    if (!sub && method === 'POST') {
      const company = demoFoundation.companies.find(
        (item) => item.id === text(payload.company_id),
      )
      if (!company) fail('Choose the company for this payment.')
      const project = text(payload.project_name).trim()
      if (!project) fail('Write the project name for this payment.')
      const status = text(payload.status) as BusinessPaymentStatus
      if (!BIZ_PAYMENT_STATUSES.includes(status)) fail('Choose a valid payment status.')
      const paymentDate = text(payload.payment_date).trim() || todayKey()
      const stamp = nowIso()
      const payment: BusinessPayment = {
        id: nextStringId('biz-pay'),
        company_id: company.id,
        company_name: company.company_name,
        project_name: project.slice(0, 200),
        amount_cents: Math.max(0, Math.round(numberValue(payload.amount_cents))),
        status,
        payment_date: paymentDate,
        note: text(payload.note).trim().slice(0, 2000),
        created_at: stamp,
        updated_at: stamp,
      }
      demoFoundation.payments.push(payment)
      company.last_touched_at = stamp
      return done(payment)
    }
    if (sub && !subId && method === 'PATCH') {
      const payment = demoFoundation.payments.find((item) => item.id === sub)
      if (!payment) notFound('payment')
      if (has('company_id')) {
        const company = demoFoundation.companies.find(
          (item) => item.id === text(payload.company_id),
        )
        if (!company) fail('Choose the company for this payment.')
        payment.company_id = company.id
        payment.company_name = company.company_name
      }
      if (has('project_name')) {
        const project = text(payload.project_name).trim()
        if (!project) fail('Write the project name for this payment.')
        payment.project_name = project.slice(0, 200)
      }
      if (has('amount_cents')) {
        payment.amount_cents = Math.max(0, Math.round(numberValue(payload.amount_cents)))
      }
      if (has('status')) {
        const status = text(payload.status) as BusinessPaymentStatus
        if (!BIZ_PAYMENT_STATUSES.includes(status)) fail('Choose a valid payment status.')
        payment.status = status
      }
      if (has('payment_date')) {
        payment.payment_date = text(payload.payment_date).trim() || payment.payment_date
      }
      if (has('note')) payment.note = text(payload.note).trim().slice(0, 2000)
      payment.updated_at = nowIso()
      return done(payment)
    }
    if (sub && !subId && method === 'DELETE') {
      const index = demoFoundation.payments.findIndex((item) => item.id === sub)
      if (index === -1) notFound('payment')
      demoFoundation.payments.splice(index, 1)
      return done()
    }
    return { handled: false }
  }

  if (id === 'revenue' && !sub && method === 'GET') {
    return done(demoBizRevenue(query.get('month') || undefined))
  }

  if (id === 'dashboard' && !sub && method === 'GET') {
    return done(demoBizDashboard(today))
  }

  return { handled: false }
}

// ---------------------------------------------------------------- request router

function handleDemoReels(method: string, rest: string[], payload: Payload): unknown {
  const reels = state.clientReels
  const head = rest[0] ?? ''
  if (!head && method === 'GET') return reels
  if (head === 'uploads' && method === 'POST') {
    return {
      id: nextStringId('demo-upload'),
      kind: String(payload.kind || 'recording'),
      filename: String(payload.filename || 'upload'),
      size_bytes: Number(payload.size_bytes || 0),
      duration: null,
      note: 'Demo mode does not read uploaded files. The live owner page measures real media.',
    }
  }
  if (head === 'styles') {
    if (rest[1] === 'draft' && method === 'POST') {
      fail('Demo mode does not measure reference reels. Use the live owner page to draft style.md from real reels.')
    }
    if (method === 'POST') {
      const brand = String(payload.brand || 'hilal')
      const styleId = String(payload.style_id || '')
      const existing = styleId ? reels.styles.find((item) => item.id === styleId) : undefined
      if (existing && !existing.is_default) {
        existing.brand = brand
        existing.brand_label = brand === 'tzhhm' ? 'TZHHM clients' : 'Hilal'
        existing.name = String(payload.name || existing.name)
        existing.content = String(payload.content || existing.content)
        existing.source = 'edited'
        existing.updated_at = nowIso()
        return existing
      }
      const style: ReelStyle = {
        id: nextStringId('demo-style'),
        brand,
        brand_label: brand === 'tzhhm' ? 'TZHHM clients' : 'Hilal',
        name: String(payload.name || 'Style draft'),
        content: String(payload.content || ''),
        is_default: false,
        source: 'manual',
        updated_at: nowIso(),
      }
      reels.styles.push(style)
      return style
    }
  }
  if (head === 'jobs') {
    if (!rest[1] && method === 'POST') {
      const stamp = nowIso()
      const mode = String(payload.mode || 'reel')
      const job: ReelJob = {
        id: nextStringId('demo-reel'),
        kind: mode === 'clips' ? 'clips' : 'reel',
        title: String(payload.title || payload.topic || payload.script || 'Demo reel').slice(0, 70),
        source_type: String(payload.source_type || 'topic'),
        brand: String(payload.brand || 'hilal'),
        series: String(payload.series || 'client_reel'),
        template: String(payload.template || 'clipper'),
        status: 'failed',
        status_label: 'Failed',
        stage: 'failed',
        stage_label: 'Failed',
        progress: 0,
        error:
          'Demo mode does not render video. Open the owner page on the live site to run the real renderer.',
        phase: mode === 'clips' ? 'candidates' : 'preview',
        created_at: stamp,
        updated_at: stamp,
        result: {},
        candidates: [],
      }
      reels.jobs.unshift(job)
      reels.job_count = reels.jobs.length + reels.library.entries.length
      return job
    }
    const jobId = rest[1]
    if (jobId && rest[2] === 'approve' && method === 'POST') {
      fail('Demo mode does not render video. Open the live owner page to approve and render a real preview.')
    }
    if (jobId && rest[2] === 'clips' && rest[4] === 'preview' && method === 'POST') {
      fail('Demo mode does not cut or preview recordings.')
    }
    if (jobId && rest[2] === 'runner-spec' && method === 'GET') {
      const job = reels.jobs.find((item) => item.id === jobId)
      return {
        spec_version: 1,
        job_id: jobId,
        title: job?.title || 'Demo reel',
        kind: job?.kind || 'reel',
        source_type: job?.source_type || 'topic',
        series: job?.series || 'client_reel',
        brand: job?.brand || 'hilal',
        topic: '',
        script: '',
        style_md: reels.styles[0]?.content || '',
        template: job?.template || 'clipper',
        voice_name: 'en-US-GuyNeural',
        source_note: 'Demo mode sample spec. Download from the live owner page for a real job.',
      }
    }
    if (jobId && method === 'DELETE') {
      reels.jobs = reels.jobs.filter((item) => item.id !== jobId)
      reels.job_count = reels.jobs.length + reels.library.entries.length
      return { ok: true }
    }
  }
  fail(`Demo mode does not include ${method} /client-addons/reels/${rest.join('/')}. Nothing was sent to a server.`)
}

const DEMO_WORK_LEVELS = [
  { key: 'ultra', label: 'Ultra lightweight', tool_calls: 1, agents: 1, retries: 0, reasoning: 'minimal', model_tier: 'fast', note: 'Fast free models first, one tool call, no retries, one agent.' },
  { key: 'light', label: 'Light', tool_calls: 2, agents: 1, retries: 0, reasoning: 'low', model_tier: 'fast', note: 'Free models first, two tool calls, no retries, one agent.' },
  { key: 'normal', label: 'Normal', tool_calls: 4, agents: 2, retries: 1, reasoning: 'medium', model_tier: 'balanced', note: 'Balanced model choice, four tool calls, one retry, up to two agents.' },
  { key: 'high', label: 'High', tool_calls: 6, agents: 3, retries: 2, reasoning: 'high', model_tier: 'strong', note: 'Strong models preferred, six tool calls, two retries, up to three agents.' },
  { key: 'max', label: 'Max', tool_calls: 8, agents: 4, retries: 3, reasoning: 'high', model_tier: 'strong', note: 'Strong models, eight tool calls, three retries, up to four agents.' },
]
let demoWorkLevel = 'normal'
let demoMoneyCapCents = 500
let demoPeopleCap = 20
let demoAutonomyEnabled = false
let demoBestSelfEnabled = false

function demoDialState() {
  const work = DEMO_WORK_LEVELS.find((item) => item.key === demoWorkLevel) ?? DEMO_WORK_LEVELS[2]
  return {
    work_level: work.key,
    work,
    work_levels: DEMO_WORK_LEVELS,
    money_cap_cents: demoMoneyCapCents,
    money_cap_usd: Math.round(demoMoneyCapCents) / 100,
    people_cap: demoPeopleCap,
    autonomy_enabled: demoAutonomyEnabled,
    updated_at: nowIso(),
  }
}

function demoAutonomyStatus() {
  const work = DEMO_WORK_LEVELS.find((item) => item.key === demoWorkLevel) ?? DEMO_WORK_LEVELS[2]
  return {
    enabled: demoAutonomyEnabled,
    running: false,
    state: demoAutonomyEnabled ? 'on' : 'off',
    started_at: '',
    last_result: null,
    current_job: null,
    activity: [],
    caps: {
      work_level: work.key,
      work_label: work.label,
      work_note: work.note,
      money_cap_usd: Math.round(demoMoneyCapCents) / 100,
      people_cap: demoPeopleCap,
      sent_today: 0,
      pipeline_daily_cap: demoPeopleCap,
    },
    checks: {
      email_ready: false,
      gateway_ready: false,
      pipeline_paused: false,
      sending_paused: false,
    },
    unavailable: [
      'Demo mode never runs autonomous work. Sign in as the owner to use the real switch.',
    ],
    interval_seconds: 900,
    note: 'The switch saves your choice and uses the dial caps shown here.',
  }
}

function demoHomeSummary() {
  const stamp = nowIso()
  const stat = (label: string, value: number, note: string) => ({
    key: label.toLowerCase().replace(/\s+/g, '_'),
    label,
    value,
    display: String(value),
    delta: { value: 0, percent: 0, direction: 'up' as const },
    delta_note: note,
    has_data: true,
    spark: [],
  })
  return {
    greeting: 'Good day, Maya',
    brief: `Willow & Stone Coffee is waiting on the wholesale quote, and ${state.reminders.length} sample reminders are lined up.`,
    generated_at: stamp,
    hero: stat('Nexus jobs done', 23, 'sample'),
    side: [
      stat('Sites built', state.builtSites.length, 'sample'),
      stat('Chats answered', state.conversations.length, 'sample'),
      stat('Reminders sent', state.reminders.length, 'sample'),
    ],
    how: [
      { stat: 'Fast and free', value: 18, line: 'Free keyless routes answered most requests.' },
      { stat: 'Balanced', value: 5, line: 'A connected key answered the rest.' },
    ],
    activity: [
      { date: stamp.slice(0, 10), description: 'Willow & Stone wholesale site draft saved', outcome: 'Saved', status: 'ok' },
    ],
    agents_running: 1,
    pending_approvals: 0,
    conversations: state.conversations.slice(0, 3).map((item) => ({
      id: item.id,
      title: item.title,
      updated_at: item.updated_at,
    })),
  }
}

const DEMO_DESIGN_SKILL = {
  brand: {
    name: 'Haven',
    palette: {
      background: '#1b1d19',
      surface: '#2c3028',
      text: '#ece7db',
      accent: '#3cc4b4',
      mint: '#7ee8d0',
      lime: '#d9f99d',
      peach: '#ffb27a',
    },
    rules: [
      'Rounded shapes and calm frosted panels.',
      'One accent action per screen, no loud gradient effects.',
      'Readable body text with clear spacing on phone and desktop.',
    ],
  },
  motion: [
    { id: 'soft-reveal', name: 'Soft reveal', css: 'opacity: 0 -> 1 with 12px rise' },
  ],
  blocks: [
    { id: 'hero', name: 'Hero with clear action', html: '<section><h1>Title</h1><p>One clear sentence.</p></section>' },
  ],
  browser: { available: false, reason: 'Sample data only in demo mode.' },
}

function handle(method: string, parts: string[], query: URLSearchParams, payload: Payload): unknown {
  if (parts[0] !== 'api') {
    fail(`Demo mode does not handle ${method} /${parts.join('/')}. Nothing was sent to a server.`)
  }
  const resource = parts[1]
  const id = parts[2]
  const sub = parts[3]
  const subId = parts[4]

  if (resource === 'home' && id === 'summary' && method === 'GET') {
    return demoHomeSummary()
  }

  if (resource === 'music' && id === 'status' && method === 'GET') {
    return {
      configured: false,
      connected: false,
      display_name: '',
      redirect_uri: 'http://localhost:3000/api/music/callback',
      track: null,
      error: '',
    }
  }

  if (resource === 'dials') {
    if (method === 'GET') return { dials: demoDialState() }
    if (method === 'PATCH') {
      if (typeof payload.work_level === 'string' && DEMO_WORK_LEVELS.some((item) => item.key === payload.work_level)) {
        demoWorkLevel = payload.work_level
      }
      if (typeof payload.money_cap_usd === 'number') {
        demoMoneyCapCents = Math.max(0, Math.min(100000, Math.round(payload.money_cap_usd * 100)))
      }
      if (typeof payload.people_cap === 'number') {
        demoPeopleCap = Math.max(0, Math.min(500, Math.round(payload.people_cap)))
      }
      if (typeof payload.autonomy_enabled === 'boolean') {
        demoAutonomyEnabled = payload.autonomy_enabled
      }
      return { dials: demoDialState() }
    }
  }

  if (resource === 'autonomy') {
    if (id === 'status' && method === 'GET') return demoAutonomyStatus()
    if (id === 'switch' && method === 'POST') {
      demoAutonomyEnabled = Boolean(payload.enabled)
      return demoAutonomyStatus()
    }
  }

  if (resource === 'local-runner') {
    if (id === 'status' && method === 'GET') {
      return {
        paired: false,
        online: false,
        state: 'not_paired',
        token_created_at: '',
        last_seen_at: '',
        job_counts: {},
        organizer_runs: 0,
        organizer: { enabled: false, source_dir: '', rules: [] },
        limits: 'Demo mode does not pair a real local runner. Sign in as the owner to use it.',
      }
    }
    if (id === 'workflows' && method === 'GET') return { items: [] }
  }

  if (resource === 'tools' && id === 'asset3d') {
    const id2 = parts[3]
    if (id2 === 'status' && method === 'GET') {
      return {
        tool: 'asset3d',
        label: '3D asset generator',
        url: '',
        key_set: false,
        source: 'none',
        state: 'not_set',
        connected: false,
        reachable: false,
        http_status: null,
        checked_url: '',
        message: 'No 3D server URL is set. It needs your machine or a GPU host.',
        gpu_note: '3D asset generation needs your machine or a GPU host.',
        fallback: '',
        formats: ['glb', 'gltf'],
      }
    }
    if (id2 === 'assets' && method === 'GET') return { items: [], count: 0 }
    if (id2 === 'settings' && method === 'PUT') {
      fail('Demo mode does not call a real 3D server.')
    }
    if (id2 === 'health' && method === 'POST') {
      return { state: 'not_set', connected: false, message: 'Needs your GPU host.', url: '', key_set: false, source: 'none', reachable: false, http_status: null, checked_url: '', tool: 'asset3d', label: '3D asset generator', gpu_note: 'Needs your machine or a GPU host.', fallback: '' }
    }
    if (id2 === 'generate' && method === 'POST') {
      return { ok: false, state: 'needs_gpu_host', message: '3D asset generation needs your machine or a GPU host. Demo mode generated nothing.', asset: null }
    }
  }

  if (resource === 'visits' && !id && method === 'GET') {
    return {
      days: 30,
      start_day: '2026-11-28',
      today: '2026-12-27',
      total: 0,
      sites: [],
      note: 'Sample data only in demo mode. No visitor counter is connected here.',
    }
  }

  if (resource === 'ultron') {
    if (id === 'status' && method === 'GET') {
      return {
        wake_word: 'ultron',
        wake_enabled: false,
        pending_approvals: 0,
        gate: {
          enabled: true,
          description: 'Risky actions wait for owner approval in the real app.',
        },
        screen_control: {
          available: false,
          note: 'Sample data only in demo mode.',
        },
      }
    }
    if (id === 'settings' && method === 'PUT') {
      return {
        ok: true,
        message: 'Ultron settings are sample data in demo mode.',
        wake_word: String(payload.wake_word ?? 'ultron').toLowerCase(),
        wake_enabled: Boolean(payload.wake_enabled),
      }
    }
    if (id === 'approvals' && !sub && method === 'GET') {
      return { items: [], count: 0, pending: 0 }
    }
  }

  if (resource === 'best-self') {
    if (id === 'mode' && method === 'GET') return { enabled: demoBestSelfEnabled }
    if (id === 'mode' && method === 'PUT') {
      demoBestSelfEnabled = payload.enabled === true
      return { enabled: demoBestSelfEnabled }
    }
    if (id === 'goals' && !sub && method === 'GET') return { items: [], count: 0 }
    if (id === 'goals' && sub && method === 'GET') notFound('best self goal')
  }

  if (resource === 'design-skill') {
    if (!id && method === 'GET') return DEMO_DESIGN_SKILL
    if (id === 'check' && method === 'POST') {
      return {
        browser_available: false,
        browser_reason: 'Sample data only in demo mode.',
        initial_issues: [],
        rounds: [],
        fixes_applied: [],
        remaining: [],
        passed: true,
        screenshots: [],
        changed: false,
        fixed_html: null,
        site_id: String(payload.site_id ?? ''),
      }
    }
  }

  if (resource === 'auth') {
    if (id === 'session' && method === 'GET') {
      return sessionFor(state.user)
    }
    if (id === 'signin' && method === 'POST') {
      return sessionFor(state.user)
    }
    if (id === 'signup' && method === 'POST') {
      return sessionFor(state.user)
    }
    if (id === 'signout' && method === 'POST') {
      return { ok: true }
    }
    if (id === 'me' && method === 'PATCH') {
      return updateMe(payload)
    }
    if (id === 'tour' && method === 'POST') {
      return updateTour(payload)
    }
    if (id === 'recovery-code' && method === 'GET') {
      return { has_code: false }
    }
    if (id === 'recovery-code' && method === 'POST') {
      fail('Demo mode does not create recovery codes or change passwords.')
    }
    if (id === 'recover' && method === 'POST') {
      fail('Demo mode has no real account to recover. Use the hosted sign-in page.')
    }
  }

  if (resource === 'backup') {
    fail(
      'Demo mode does not read or restore a real account backup. Sign in on the hosted app to use backup and restore.',
    )
  }

  if (resource === 'brand-kits') {
    if (method === 'GET' && !id) {
      return { items: [], count: 0 }
    }
    fail('Brand kits need the real backend, model and image pipeline. Sign in on the hosted app to use them.')
  }

  if (resource === 'study') {
    if (id === 'sessions' && method === 'GET') {
      return { items: [], count: 0, lessons: [] }
    }
    fail('Study Mode needs the real backend and a connected model. Sign in on the hosted app to use it.')
  }

  if (resource === 'memory-brain' && method === 'GET') {
    // The demo keeps no account database, so the cloud starts empty and honest.
    return {
      items: [],
      counts: { chats: 0, jobs: 0, lessons: 0, files: 0, goals: 0 },
      shown: { chats: 0, jobs: 0, lessons: 0, files: 0, goals: 0 },
      total_items: 0,
      shown_items: 0,
      truncated: false,
    }
  }

  if (resource === 'health' && method === 'GET') {
    return {
      status: 'ok',
      database: { backend: 'local', connected: true, detail: 'Bundled sample data' },
      accounts: 6,
    }
  }

  if (resource === 'autonomy' && id === 'activity' && sub === 'seen' && method === 'POST') {
    return { ok: true, seen: 0 }
  }

  if (resource === 'autonomy' && id === 'activity' && method === 'GET') {
    const finished = new Date(Date.now() - 4 * 60 * 1000).toISOString()
    const started = new Date(Date.now() - 4 * 60 * 1000 - 12000).toISOString()
    return {
      passes: [
        {
          id: 1,
          trigger: 'cron',
          status: 'ok',
          started_at: started,
          finished_at: finished,
          checked: {
            quotes: 3,
            researcher_leads: 12,
            follow_ups: 2,
            emails: 4,
            built_sites: 5,
            payments: 2,
            errors: 0,
          },
          did: ['Queued 1 approved outreach email for the next AgentMail window.'],
          needs: [],
          notified: 0,
          summary: 'Nexus checked everything. 1 action taken.',
        },
      ],
      notices: [],
      timezone: 'America/Toronto',
    }
  }

  if (resource === 'status' && method === 'GET') {
    const active = state.keys.filter((key) => key.status === 'active').length
    return {
      model_connected: active > 0,
      source: active > 0 ? 'key_pool' : 'none',
      gateway_configured: false,
      active_keys: active,
      total_keys: state.keys.length,
      last_provider: 'groq',
    }
  }

  if (resource === 'greeting' && method === 'GET') {
    const hour = new Date().getHours()
    const part = hour < 12 ? 'morning' : hour < 18 ? 'afternoon' : 'evening'
    const name = state.user.display_name.split(' ')[0] || state.user.display_name
    return {
      text: `Good ${part}, ${name}. Willow & Stone Coffee is waiting on the wholesale quote, and ${state.reminders.length} sample reminders are lined up.`,
      reason: 'sample',
    }
  }

  if (resource === 'conversations') {
    if (!id && method === 'GET') {
      return state.conversations
        .map((conversation) => ({
          id: conversation.id,
          title: conversation.title,
          created_at: conversation.created_at,
          updated_at: conversation.updated_at,
          message_count: conversation.messages.length,
        }))
        .sort((a, b) => b.updated_at.localeCompare(a.updated_at))
    }
    if (id && !sub && method === 'GET') {
      const conversation = state.conversations.find((item) => item.id === id)
      if (!conversation) {
        notFound('conversation')
      }
      return conversation
    }
    if (id && sub === 'read' && method === 'POST') {
      const conversation = state.conversations.find((item) => item.id === id)
      if (!conversation) {
        notFound('conversation')
      }
      conversation.messages = conversation.messages.map((message) => ({
        ...message,
        unread: false,
      }))
      return undefined
    }
  }

  if (resource === 'chat' && method === 'POST') {
    return sendChat(payload)
  }

  if (resource === 'clock' && method === 'GET') {
    return demoClock()
  }

  if (resource === 'tool-runs' && method === 'GET') {
    return []
  }

  if (resource === 'reminders') {
    if (!id && method === 'GET') {
      return [...state.reminders].sort((a, b) => a.due_at.localeCompare(b.due_at))
    }
    if (id && method === 'DELETE') {
      const reminderId = Number(id)
      const before = state.reminders.length
      state.reminders = state.reminders.filter((reminder) => reminder.id !== reminderId)
      if (state.reminders.length === before) {
        notFound('reminder')
      }
      return undefined
    }
  }

  if (resource === 'memory' && id === 'settings') {
    const settings = () => ({
      personal_enabled: demoPersonalMemoryEnabled,
      global_enabled: demoMemoryEnabled,
      enabled: demoMemoryEnabled && demoPersonalMemoryEnabled,
    })
    if (method === 'GET') {
      return settings()
    }
    if (method === 'PUT') {
      demoPersonalMemoryEnabled = payload.enabled !== false
      return settings()
    }
  }

  if (resource === 'memories') {
    if (!id && method === 'GET') {
      return [...state.memories].sort((a, b) => a.id - b.id)
    }
    if (!id && method === 'DELETE') {
      state.memories = []
      return undefined
    }
    if (id && method === 'DELETE') {
      const memoryId = Number(id)
      const before = state.memories.length
      state.memories = state.memories.filter((memory) => memory.id !== memoryId)
      if (state.memories.length === before) {
        notFound('memory')
      }
      return undefined
    }
  }

  if (resource === 'push') {
    if (id === 'public-key' && method === 'GET') {
      return { enabled: false, public_key: null }
    }
    if (id === 'subscribe' && (method === 'POST' || method === 'DELETE')) {
      return undefined
    }
  }

  if (resource === 'threads') {
    if (!id && method === 'GET') {
      return listThreads(query.get('kind') ?? undefined)
    }
    if (!id && method === 'POST') {
      const kind = text(payload.kind) === 'direct' ? 'direct' : 'shared'
      const name = text(payload.name).trim() || (kind === 'direct' ? 'Direct message' : 'Shared thread')
      const emails = Array.isArray(payload.member_emails)
        ? payload.member_emails.filter((value): value is string => typeof value === 'string')
        : []
      const invited = emails
        .map((email) => email.trim())
        .filter(Boolean)
      const createdAt = nowIso()
      const members: ThreadMember[] = [
        { ...demoTeamPerson('user-maya')!, role: 'owner', joined_at: createdAt },
      ]
      const teamPeople = [
        demoTeamPerson('user-jordan'),
        demoTeamPerson('user-priya'),
        demoTeamPerson('user-theo'),
        demoTeamPerson('user-ava'),
        demoTeamPerson('user-sam'),
      ]
      for (const email of invited) {
        const known = teamPeople.find(
          (person) => person?.email?.toLowerCase() === email.toLowerCase(),
        )
        if (known) {
          if (!members.some((item) => item.id === known.id)) {
            members.push({ ...known, role: 'member', joined_at: createdAt })
          }
        } else if (!members.some((item) => item.email?.toLowerCase() === email.toLowerCase())) {
          members.push({
            id: nextStringId('user'),
            display_name: displayNameFromEmail(email),
            email,
            role: 'member',
            joined_at: createdAt,
          })
        }
      }
      const thread: ThreadDetail = {
        id: nextStringId('th'),
        name: name.slice(0, 80),
        kind,
        created_by: state.user.id,
        created_at: createdAt,
        updated_at: createdAt,
        members,
        message_count: 0,
        unread_count: 0,
        is_member: true,
        last_message: null,
        messages: [],
      }
      state.threads.push(thread)
      return threadSummary(thread)
    }
    if (id && !sub && method === 'GET') {
      return threadDetailView(findThread(id))
    }
    if (id && sub === 'messages' && method === 'POST') {
      const thread = findThread(id)
      if (!threadMember(thread)) {
        fail('You are not a member of this thread, so you cannot post.')
      }
      const body = text(payload.body).trim()
      if (!body) {
        fail('Write a message first.')
      }
      const message: ThreadMessage = {
        id: maxNumericId(state.threads.flatMap((item) => item.messages)),
        author_id: state.user.id,
        author_name: state.user.display_name,
        body: body.slice(0, 4000),
        created_at: nowIso(),
      }
      thread.messages.push(message)
      thread.updated_at = message.created_at
      return message
    }
    if (id && sub === 'members' && !subId && method === 'POST') {
      const thread = findThread(id)
      const email = text(payload.email).trim()
      if (!email) {
        fail('Add an account email first.')
      }
      const existing = thread.members.find(
        (member) => member.email?.toLowerCase() === email.toLowerCase(),
      )
      if (existing) {
        return existing
      }
      if (thread.kind === 'direct' && thread.members.length >= 2) {
        fail('A direct thread holds two accounts. Start a shared thread for a group.')
      }
      const known = [
        demoTeamPerson('user-jordan'),
        demoTeamPerson('user-priya'),
        demoTeamPerson('user-theo'),
        demoTeamPerson('user-ava'),
        demoTeamPerson('user-sam'),
      ].find((person) => person?.email?.toLowerCase() === email.toLowerCase())
      const member: ThreadMember = known
        ? { ...known, role: 'member', joined_at: nowIso() }
        : {
            id: nextStringId('user'),
            display_name: displayNameFromEmail(email),
            email,
            role: 'member',
            joined_at: nowIso(),
          }
      thread.members.push(member)
      return member
    }
    if (id && sub === 'members' && subId && method === 'DELETE') {
      const thread = findThread(id)
      const target = thread.members.find((member) => member.id === subId)
      if (!target) {
        notFound('member')
      }
      if (target.role === 'owner') {
        fail('The thread creator cannot be removed.')
      }
      thread.members = thread.members.filter((member) => member.id !== subId)
      return undefined
    }
    if (id && sub === 'read' && method === 'POST') {
      const thread = findThread(id)
      thread.unread_count = 0
      return undefined
    }
  }

  if (resource === 'leaderboard' && method === 'GET') {
    const requested = query.get('period')
    const period: LeaderboardPeriod =
      requested === 'daily' || requested === 'weekly' || requested === 'monthly' || requested === 'all'
        ? requested
        : 'all'
    return leaderboard(period)
  }

  if (resource === 'fix-proposals') {
    if (!id && method === 'GET') {
      const filter = query.get('status')
      return state.fixProposals.filter((item) => !filter || item.status === filter)
    }
    if (id && (sub === 'approve' || sub === 'reject') && method === 'POST') {
      const proposal = state.fixProposals.find((item) => item.id === id)
      if (!proposal) notFound('fix proposal')
      if (proposal.status !== 'pending') {
        fail(`This proposal is already ${proposal.status}.`)
      }
      const stamp = nowIso()
      proposal.status = sub === 'approve' ? 'approved' : 'rejected'
      proposal.decision_note = text(payload.note).trim().slice(0, 1000)
      proposal.decided_by = state.user.id
      proposal.decided_at = stamp
      proposal.updated_at = stamp
      return proposal
    }
  }

  if (resource === 'admin') {
    if (id === 'accounts' && !sub && method === 'GET') {
      return [mayaAdminAccount(), ...state.adminExtras.map((item) => item.account)]
    }
    if (id === 'money' && !sub) {
      const moneyState = () => ({
        month: new Date().toISOString().slice(0, 7),
        monthly_limit_cents: demoMoneyMonthlyLimitCents,
        job_limit_cents: demoMoneyJobLimitCents,
        spent_cents: 0,
        left_cents: demoMoneyMonthlyLimitCents,
        free_only: demoMoneyFreeOnly,
        jobs: [],
      })
      if (method === 'GET') {
        return moneyState()
      }
      if (method === 'PUT') {
        if (typeof payload.monthly_limit_cents === 'number') {
          demoMoneyMonthlyLimitCents = Math.max(
            0,
            Math.round(payload.monthly_limit_cents),
          )
        }
        if (typeof payload.job_limit_cents === 'number') {
          demoMoneyJobLimitCents = Math.max(0, Math.round(payload.job_limit_cents))
        }
        if (typeof payload.free_only === 'boolean') {
          demoMoneyFreeOnly = payload.free_only
        }
        return moneyState()
      }
    }
    if (id === 'memory' && !sub) {
      const memoryState = () => ({
        enabled: demoMemoryEnabled,
        people: [mayaAdminAccount(), ...state.adminExtras.map((item) => item.account)].map(
          (account) => ({
            id: account.id,
            label: account.name,
            memories: account.memories,
          }),
        ),
      })
      if (method === 'GET') {
        return memoryState()
      }
      if (method === 'PUT') {
        demoMemoryEnabled = payload.enabled !== false
        return memoryState()
      }
    }
    if (id === 'site-reviews' && sub) {
      const site = state.builtSites.find((item) => item.id === sub)
      if (!site) notFound('built site')
      const action = parts[4] ?? ''
      const customer = (() => {
        const quoteId = site.source_quote_id ?? ''
        const quote = quoteId
          ? demoFoundation.quotes.find((item) => item.id === quoteId)
          : undefined
        if (!quote) return 'No customer linked'
        const name = String(quote.business_name || quote.name || '').trim()
        return name || 'No customer linked'
      })()
      const siteType = (() => {
        if ((site.kind ?? 'site') === 'app') return 'App'
        const preset = String(site.preset || '').trim().toLowerCase()
        if (preset) {
          return preset
            .replace(/[_-]+/g, ' ')
            .split(' ')
            .filter(Boolean)
            .map((word) => word.charAt(0).toUpperCase() + word.slice(1))
            .join(' ')
        }
        return 'Site'
      })()
      const review = () => ({
        site_id: site.id,
        title: site.title,
        kind: site.kind ?? 'site',
        customer,
        site_type: siteType,
        guide_passed: true,
        guide_applicable: (site.kind ?? 'site') === 'site',
        guide_missing: [] as string[],
        owner_approved: Boolean(site.owner_approved),
        owner_approved_at: site.owner_approved_at ?? null,
        published: site.published,
        publish_status: site.publish_status ?? '',
        updated_at: site.updated_at,
      })
      if (!action && method === 'GET') {
        return review()
      }
      if (action === 'approve' && method === 'POST') {
        if (site.status !== 'ready') {
          fail('Only a finished site can be approved.')
        }
        if (!(site.published && site.owner_approved)) {
          const stamp = nowIso()
          site.owner_approved = true
          site.owner_approved_at = stamp
          if (!site.slug) {
            site.slug = `site-demo-${state.builtSites.indexOf(site) + 1}`
          }
          if (!site.worker_name) {
            const base = site.title
              .toLowerCase()
              .replace(/[^a-z0-9]+/g, '-')
              .replace(/^-+|-+$/g, '')
              .slice(0, 48)
            site.worker_name =
              base.length >= 3
                ? base
                : `site-${site.id.replace(/[^a-z0-9]/g, '').slice(-8)}`
          }
          site.published = true
          site.published_at = site.published_at ?? stamp
          site.publish_provider = 'cloudflare_worker'
          site.worker_url = `https://${site.worker_name}.hilalinventions.workers.dev`
          site.publish_status = 'live'
          site.publish_error = null
          site.last_published_at = stamp
          site.updated_at = stamp
        }
        return site
      }
      if (action === 'reject' && method === 'POST') {
        if (site.published) {
          fail('Unpublish the site before rejecting it.')
        }
        const lessonText = text(payload.lesson).trim()
        if (!lessonText) {
          fail('Write what was wrong before rejecting the site.')
        }
        const stamp = nowIso()
        site.owner_approved = false
        site.owner_approved_at = null
        site.updated_at = stamp
        const lesson: SiteLesson = {
          id: demoLessonSeq++,
          site_id: site.id,
          site_name: site.title,
          customer: customer === 'No customer linked' ? '' : customer,
          site_type: siteType,
          guide_passed: true,
          guide_missing: [],
          lesson: lessonText,
          day: stamp.slice(0, 10),
          created_at: stamp,
        }
        demoLessons = [lesson, ...demoLessons]
        return { site, lesson }
      }
    }
    if (id === 'site-lessons') {
      if (!sub && method === 'GET') {
        return demoLessons
      }
      if (sub && method === 'DELETE') {
        const before = demoLessons.length
        demoLessons = demoLessons.filter((item) => String(item.id) !== sub)
        if (demoLessons.length === before) notFound('lesson')
        return undefined
      }
    }
    if (id === 'watches') {
      if (!sub && method === 'GET') {
        return demoWatches
      }
      if (!sub && method === 'POST') {
        const kind = text(payload.kind)
        const value = text(payload.value).trim()
        if (kind !== 'page' && kind !== 'repo' && kind !== 'mailbox') {
          fail('Choose a page, a GitHub repo, or a mailbox.')
        }
        if (kind !== 'mailbox' && !value) {
          fail(kind === 'page' ? 'Enter a page URL.' : 'Enter a GitHub repo as owner/name.')
        }
        const intervalRaw = text(payload.interval)
        const interval =
          intervalRaw === '15m' || intervalRaw === '1h' || intervalRaw === 'daily'
            ? intervalRaw
            : '1h'
        const fallbackName =
          kind === 'repo'
            ? value
            : kind === 'mailbox'
              ? 'AgentMail inbox'
              : value.replace(/^https?:\/\//i, '').replace(/^www\./i, '').replace(/\/$/, '')
        const stamp = nowIso()
        const created: WatchItem = {
          id: demoWatchSeq++,
          kind,
          name: (text(payload.name).trim() || fallbackName || 'Watch').slice(0, 120),
          value: kind === 'mailbox' ? 'tzhhmsites@agentmail.to' : value,
          interval,
          enabled: true,
          paused: false,
          baseline_set: false,
          last_checked_at: '',
          last_changed_at: '',
          last_change_text: '',
          last_error: '',
          failure_count: 0,
          created_at: stamp,
          updated_at: stamp,
        }
        demoWatches = [created, ...demoWatches]
        return created
      }
      if (sub) {
        const index = demoWatches.findIndex((item) => String(item.id) === sub)
        if (index < 0) notFound('watch')
        const current = demoWatches[index]
        if (method === 'PATCH') {
          const next: WatchItem = {
            ...current,
            enabled: payload.enabled !== false,
            paused: false,
            failure_count: 0,
            last_error: '',
            updated_at: nowIso(),
          }
          demoWatches[index] = next
          return next
        }
        if (method === 'DELETE') {
          demoWatches.splice(index, 1)
          return undefined
        }
      }
    }
    if (id === 'accounts' && sub && parts[4] === 'conversations' && method === 'GET') {
      return adminConversations(sub)
    }
    if (id === 'conversations' && sub && parts[4] === 'messages' && method === 'GET') {
      return adminMessages(sub)
    }
  }

  if (resource === 'businesses') {
    if (!id && method === 'GET') {
      return state.businesses
    }
    if (!id && method === 'POST') {
      const name = text(payload.name).trim()
      if (!name) {
        fail('Give the business a name first.')
      }
      const createdAt = nowIso()
      const business: Business = {
        id: nextStringId('biz'),
        name: name.slice(0, 120),
        phone: text(payload.phone).trim() || null,
        category: text(payload.category).trim() || null,
        website: text(payload.website).trim() || null,
        status: 'found',
        created_at: createdAt,
        updated_at: createdAt,
        call_count: 0,
        last_call_at: null,
        last_outcome: null,
      }
      state.businesses.unshift(business)
      return business
    }
  }

  if (resource === 'calls') {
    if (!id && method === 'GET') {
      return sortedCalls()
    }
    if (!id && method === 'POST') {
      const business = state.businesses.find((item) => item.id === text(payload.business_id))
      if (!business) {
        fail('Choose a business first.')
      }
      const caller = text(payload.caller).trim()
      if (!caller) {
        fail('Write who made the call.')
      }
      const outcomes = ['connected', 'no_answer', 'callback', 'interested', 'not_interested']
      const outcome = outcomes.includes(text(payload.outcome))
        ? (text(payload.outcome) as CallRecord['outcome'])
        : 'connected'
      const followUp = text(payload.follow_up).trim() || null
      const call: CallRecord = {
        id: maxNumericId(state.calls),
        business_id: business.id,
        business_name: business.name,
        caller: caller.slice(0, 80),
        outcome,
        notes: text(payload.notes).trim() || null,
        follow_up: followUp,
        created_at: nowIso(),
      }
      state.calls.push(call)
      state.businesses = recomputeBusinesses(state.businesses, state.calls)
      return call
    }
    if (id === 'summary' && !sub && method === 'GET') {
      return computeCallSummary(state.businesses, state.calls, todayKey())
    }
    if (id === 'follow-ups' && method === 'GET') {
      return computeFollowUps(
        state.businesses,
        state.calls,
        query.get('today') || todayKey(),
      )
    }
    if (id && !sub && method === 'DELETE') {
      const callId = Number(id)
      const before = state.calls.length
      state.calls = state.calls.filter((call) => call.id !== callId)
      if (state.calls.length === before) {
        notFound('call')
      }
      state.businesses = recomputeBusinesses(state.businesses, state.calls)
      return undefined
    }
  }

  if (resource === 'assistant') {
    return handleDemoAssistant(method, id, sub, subId, payload)
  }

  if (resource === 'local-ai') {
    return handleDemoLocalAi(method, id, sub, payload)
  }

  if (resource === 'browser-actions') {
    return handleDemoBrowserActions(method, id, sub, query, payload)
  }

  if (resource === 'improvements') {
    return handleDemoImprovements(method, id, sub, query, payload)
  }

  if (resource === 'runs') {
    return handleDemoRuns(method, id, sub, query, payload)
  }

  if (resource === 'jobs') {
    return handleDemoJobs(method, id, sub, subId, query, payload)
  }

  if (resource === 'business') {
    const foundation = handleDemoBusiness(method, id, sub, subId, query, payload)
    if (foundation.handled) return foundation.value
    if (id === 'entries') {
      if (!sub && method === 'GET') {
        return sortedLedger()
      }
      if (!sub && method === 'POST') {
        const label = text(payload.label).trim()
        if (!label) {
          fail('Give the entry a label first.')
        }
        const entryDate = text(payload.entry_date) || todayKey()
        const kind = text(payload.kind) === 'cost' ? 'cost' : 'revenue'
        const stamp = nowIso()
        const entry: LedgerEntry = {
          id: nextStringId('ledger'),
          entry_date: entryDate,
          label: label.slice(0, 120),
          amount_cents: Math.max(0, Math.round(numberValue(payload.amount_cents))),
          kind,
          note: text(payload.note).trim() || null,
          created_at: stamp,
          updated_at: stamp,
        }
        state.ledger.push(entry)
        return entry
      }
      if (sub && !subId && method === 'PATCH') {
        const entry = state.ledger.find((item) => item.id === sub)
        if (!entry) {
          notFound('ledger entry')
        }
        if (Object.prototype.hasOwnProperty.call(payload, 'entry_date')) {
          entry.entry_date = text(payload.entry_date) || entry.entry_date
        }
        if (Object.prototype.hasOwnProperty.call(payload, 'label')) {
          entry.label = text(payload.label).trim().slice(0, 120) || entry.label
        }
        if (Object.prototype.hasOwnProperty.call(payload, 'amount_cents')) {
          entry.amount_cents = Math.max(0, Math.round(numberValue(payload.amount_cents)))
        }
        if (Object.prototype.hasOwnProperty.call(payload, 'kind')) {
          entry.kind = text(payload.kind) === 'cost' ? 'cost' : 'revenue'
        }
        if (Object.prototype.hasOwnProperty.call(payload, 'note')) {
          entry.note = text(payload.note).trim() || null
        }
        entry.updated_at = nowIso()
        return entry
      }
      if (sub && !subId && method === 'DELETE') {
        const before = state.ledger.length
        state.ledger = state.ledger.filter((item) => item.id !== sub)
        if (state.ledger.length === before) {
          notFound('ledger entry')
        }
        return undefined
      }
    }
    if (id === 'summary' && !sub && method === 'GET') {
      return computeLedgerSummary(state.ledger, new Date(), query.get('month') || undefined)
    }
  }

  if (resource === 'payments') {
    if (!id && method === 'GET') {
      return sortedPayments()
    }
    if (!id && method === 'POST') {
      const counterparty = text(payload.counterparty).trim()
      if (!counterparty) {
        fail('Write the payer or payee first.')
      }
      const currency = text(payload.currency).trim().toUpperCase() || 'USD'
      if (!/^[A-Z]{3}$/.test(currency)) {
        fail('Use a three-letter currency code, for example USD.')
      }
      const stamp = nowIso()
      const payment: PaymentEntry = {
        id: nextStringId('pay'),
        entry_date: text(payload.entry_date) || todayKey(),
        counterparty: counterparty.slice(0, 160),
        direction: text(payload.direction) === 'out' ? 'out' : 'in',
        amount_cents: Math.max(0, Math.round(numberValue(payload.amount_cents))),
        currency,
        status:
          text(payload.status) === 'paid' || text(payload.status) === 'failed'
            ? (text(payload.status) as PaymentEntry['status'])
            : 'pending',
        created_at: stamp,
        updated_at: stamp,
      }
      state.payments.push(payment)
      return payment
    }
    if (id === 'summary' && !sub && method === 'GET') {
      return computePaymentSummary(state.payments, new Date(), query.get('month') || undefined)
    }
    if (id && !sub && method === 'PATCH') {
      const payment = state.payments.find((item) => item.id === id)
      if (!payment) {
        notFound('payment')
      }
      if (Object.prototype.hasOwnProperty.call(payload, 'entry_date')) {
        payment.entry_date = text(payload.entry_date) || payment.entry_date
      }
      if (Object.prototype.hasOwnProperty.call(payload, 'counterparty')) {
        payment.counterparty =
          text(payload.counterparty).trim().slice(0, 160) || payment.counterparty
      }
      if (Object.prototype.hasOwnProperty.call(payload, 'direction')) {
        payment.direction = text(payload.direction) === 'out' ? 'out' : 'in'
      }
      if (Object.prototype.hasOwnProperty.call(payload, 'amount_cents')) {
        payment.amount_cents = Math.max(0, Math.round(numberValue(payload.amount_cents)))
      }
      if (Object.prototype.hasOwnProperty.call(payload, 'currency')) {
        const currency = text(payload.currency).trim().toUpperCase()
        if (/^[A-Z]{3}$/.test(currency)) {
          payment.currency = currency
        }
      }
      if (Object.prototype.hasOwnProperty.call(payload, 'status')) {
        const status = text(payload.status)
        if (status === 'pending' || status === 'paid' || status === 'failed') {
          payment.status = status
        }
      }
      payment.updated_at = nowIso()
      return payment
    }
    if (id && !sub && method === 'DELETE') {
      const before = state.payments.length
      state.payments = state.payments.filter((item) => item.id !== id)
      if (state.payments.length === before) {
        notFound('payment')
      }
      return undefined
    }
  }

  if (resource === 'builder' && id === 'specs') {
    if (!sub && method === 'GET') {
      return [...state.specs].sort((a, b) => b.created_at.localeCompare(a.created_at))
    }
    if (!sub && method === 'POST') {
      const prompt = text(payload.prompt).trim()
      if (!prompt) {
        fail('Write a short prompt for the app first.')
      }
      const words = prompt.replace(/\s+/g, ' ').split(' ')
      const titleBase = words.slice(0, 6).join(' ').replace(/[.,:;!?]+$/, '')
      const title = (titleBase.charAt(0).toUpperCase() + titleBase.slice(1)).slice(0, 80)
      const stamp = nowIso()
      const spec: AppSpec = {
        id: nextStringId('spec'),
        title,
        prompt,
        plan: {
          pages: ['Overview', 'List', 'Detail', 'Settings'],
          data: ['Items', 'People', 'Dates', 'Notes'],
          steps: [
            'Confirm the core data shape',
            'Build the main list and detail views',
            'Add create and edit forms',
            'Review with the team',
          ],
        },
        status: 'draft',
        created_at: stamp,
        updated_at: stamp,
      }
      state.specs.unshift(spec)
      return spec
    }
    if (sub && !subId && method === 'PATCH') {
      const spec = state.specs.find((item) => item.id === sub)
      if (!spec) {
        notFound('app spec')
      }
      if (Object.prototype.hasOwnProperty.call(payload, 'title')) {
        spec.title = text(payload.title).trim().slice(0, 120) || spec.title
      }
      if (Object.prototype.hasOwnProperty.call(payload, 'status')) {
        const status = text(payload.status)
        if (status === 'draft' || status === 'ready' || status === 'archived') {
          spec.status = status
        }
      }
      spec.updated_at = nowIso()
      return spec
    }
    if (sub && !subId && method === 'DELETE') {
      const before = state.specs.length
      state.specs = state.specs.filter((item) => item.id !== sub)
      if (state.specs.length === before) {
        notFound('app spec')
      }
      return undefined
    }
  }

  if (resource === 'research' && id === 'notes') {
    if (!sub && method === 'GET') {
      const needle = (query.get('q') ?? '').trim().toLowerCase()
      return [...state.research]
        .filter(
          (note) =>
            !needle ||
            note.question.toLowerCase().includes(needle) ||
            note.answer.toLowerCase().includes(needle),
        )
        .sort((a, b) => b.created_at.localeCompare(a.created_at))
    }
    if (!sub && method === 'POST') {
      const question = text(payload.question).trim()
      if (!question) {
        fail('Write a question first.')
      }
      const stamp = nowIso()
      const note: ResearchNote = {
        id: nextStringId('research'),
        question: question.slice(0, 1000),
        answer: `Sample answer for the demo: ${question.replace(/\?+$/, '')} starts with a clear goal, a short list of constraints and a review date. In the demo workspace this note is stored only in memory.`,
        sources: [
          {
            title: 'SBA — Business guide',
            url: 'https://www.sba.gov/business-guide',
          },
        ],
        created_at: stamp,
        updated_at: stamp,
      }
      state.research.unshift(note)
      return note
    }
    if (sub && !subId && method === 'DELETE') {
      const before = state.research.length
      state.research = state.research.filter((item) => item.id !== sub)
      if (state.research.length === before) {
        notFound('research note')
      }
      return undefined
    }
  }

  if (resource === 'personal') {
    if (id === 'notes') {
      if (!sub && method === 'GET') {
        return [...state.notes].sort((a, b) => b.updated_at.localeCompare(a.updated_at))
      }
      if (!sub && method === 'POST') {
        const title = text(payload.title).trim()
        if (!title) {
          fail('Give the note a title first.')
        }
        const stamp = nowIso()
        const note = {
          id: nextStringId('note'),
          title: title.slice(0, 200),
          body: text(payload.body).trim().slice(0, 10000),
          created_at: stamp,
          updated_at: stamp,
        }
        state.notes.unshift(note)
        return note
      }
      if (sub && !subId && method === 'PATCH') {
        const note = state.notes.find((item) => item.id === sub)
        if (!note) {
          notFound('note')
        }
        if (Object.prototype.hasOwnProperty.call(payload, 'title')) {
          note.title = text(payload.title).trim().slice(0, 200) || note.title
        }
        if (Object.prototype.hasOwnProperty.call(payload, 'body')) {
          note.body = text(payload.body).trim().slice(0, 10000)
        }
        note.updated_at = nowIso()
        return note
      }
      if (sub && !subId && method === 'DELETE') {
        const before = state.notes.length
        state.notes = state.notes.filter((item) => item.id !== sub)
        if (state.notes.length === before) {
          notFound('note')
        }
        return undefined
      }
    }
    if (id === 'goals') {
      if (!sub && method === 'GET') {
        return [...state.goals].sort((a, b) => b.updated_at.localeCompare(a.updated_at))
      }
      if (!sub && method === 'POST') {
        const title = text(payload.title).trim()
        if (!title) {
          fail('Give the goal a title first.')
        }
        const stamp = nowIso()
        const goal: Goal = {
          id: nextStringId('goal'),
          title: title.slice(0, 200),
          target_date: text(payload.target_date).trim() || null,
          done: false,
          created_at: stamp,
          updated_at: stamp,
        }
        state.goals.unshift(goal)
        return goal
      }
      if (sub && !subId && method === 'PATCH') {
        const goal = state.goals.find((item) => item.id === sub)
        if (!goal) {
          notFound('goal')
        }
        if (Object.prototype.hasOwnProperty.call(payload, 'title')) {
          goal.title = text(payload.title).trim().slice(0, 200) || goal.title
        }
        if (Object.prototype.hasOwnProperty.call(payload, 'target_date')) {
          goal.target_date = text(payload.target_date).trim() || null
        }
        if (Object.prototype.hasOwnProperty.call(payload, 'done')) {
          goal.done = Boolean(payload.done)
        }
        goal.updated_at = nowIso()
        return goal
      }
      if (sub && !subId && method === 'DELETE') {
        const before = state.goals.length
        state.goals = state.goals.filter((item) => item.id !== sub)
        if (state.goals.length === before) {
          notFound('goal')
        }
        return undefined
      }
    }
  }

  if (resource === 'partners') {
    if (!id && method === 'GET') {
      return state.partners
        .map(partnerView)
        .sort((a, b) => b.updated_at.localeCompare(a.updated_at))
    }
    if (!id && method === 'POST') {
      const name = text(payload.name).trim()
      const role = text(payload.role).trim()
      const contact = text(payload.contact).trim()
      if (!name || !role || !contact) {
        fail('A partner needs a name, a role and a contact.')
      }
      const stamp = nowIso()
      const status = text(payload.status)
      const partner: Partner = {
        id: nextStringId('partner'),
        name: name.slice(0, 120),
        role: role.slice(0, 80),
        contact: contact.slice(0, 200),
        status: status === 'paused' || status === 'ended' ? status : 'active',
        interaction_count: 0,
        last_interaction_on: null,
        created_at: stamp,
        updated_at: stamp,
      }
      state.partners.push(partner)
      return partnerView(partner)
    }
    const partner = state.partners.find((item) => item.id === id)
    if (id && partner && !sub && method === 'GET') {
      const interactions = state.interactions
        .filter((item) => item.partner_id === partner.id)
        .sort(
          (a, b) =>
            b.occurred_on.localeCompare(a.occurred_on) ||
            b.created_at.localeCompare(a.created_at),
        )
      const detail: PartnerDetail = { ...partnerView(partner), interactions }
      return detail
    }
    if (id && !sub && method === 'PATCH') {
      if (!partner) {
        notFound('partner')
      }
      if (Object.prototype.hasOwnProperty.call(payload, 'name')) {
        partner.name = text(payload.name).trim().slice(0, 120) || partner.name
      }
      if (Object.prototype.hasOwnProperty.call(payload, 'role')) {
        partner.role = text(payload.role).trim().slice(0, 80) || partner.role
      }
      if (Object.prototype.hasOwnProperty.call(payload, 'contact')) {
        partner.contact = text(payload.contact).trim().slice(0, 200) || partner.contact
      }
      if (Object.prototype.hasOwnProperty.call(payload, 'status')) {
        const status = text(payload.status)
        if (status === 'active' || status === 'paused' || status === 'ended') {
          partner.status = status
        }
      }
      partner.updated_at = nowIso()
      return partnerView(partner)
    }
    if (id && !sub && method === 'DELETE') {
      const before = state.partners.length
      state.partners = state.partners.filter((item) => item.id !== id)
      if (state.partners.length === before) {
        notFound('partner')
      }
      state.interactions = state.interactions.filter((item) => item.partner_id !== id)
      return undefined
    }
    if (id && sub === 'interactions' && !subId && method === 'POST') {
      if (!partner) {
        notFound('partner')
      }
      const summary = text(payload.summary).trim()
      if (!summary) {
        fail('Write what happened first.')
      }
      const occurredOn = text(payload.occurred_on) || todayKey()
      const stamp = nowIso()
      const interaction: PartnerInteraction = {
        id: nextStringId('int'),
        partner_id: partner.id,
        occurred_on: occurredOn,
        summary: summary.slice(0, 2000),
        created_at: stamp,
      }
      state.interactions.push(interaction)
      partner.updated_at = stamp
      return interaction
    }
  }

  if (resource === 'built-sites') {
    const summary = (site: BuiltSite): BuiltSiteSummary => ({
      id: site.id,
      title: site.title,
      prompt: site.prompt,
      status: site.status,
      error: site.error,
      model: site.model,
      provider: site.provider,
      kind: site.kind ?? 'site',
      owner_approved: Boolean(site.owner_approved),
      owner_approved_at: site.owner_approved_at ?? null,
      published: site.published,
      slug: site.slug,
      published_at: site.published_at,
      publish_provider: site.publish_provider ?? '',
      worker_name: site.worker_name ?? '',
      worker_url: site.worker_url ?? '',
      publish_status: site.publish_status ?? '',
      publish_error: site.publish_error ?? null,
      last_published_at: site.last_published_at ?? null,
      custom_domain: site.custom_domain ?? '',
      domain_status: site.domain_status ?? '',
      domain_zone_id: site.domain_zone_id ?? '',
      domain_zone_name: site.domain_zone_name ?? '',
      domain_worker_domain_id: site.domain_worker_domain_id ?? '',
      domain_error: site.domain_error ?? null,
      domain_checked_at: site.domain_checked_at ?? null,
      domain_connected_at: site.domain_connected_at ?? null,
      domain_dns_records: site.domain_dns_records ?? [],
      watch_count: site.watches?.length ?? 0,
      sale_watch_last_checked_at: site.sale_watch_last_checked_at ?? null,
      sale_watch_error: site.sale_watch_error ?? null,
      sale_watch_last_note: site.sale_watch_last_note ?? '',
      sale_watch_last_changed_at: site.sale_watch_last_changed_at ?? null,
      draft: site.draft ?? false,
      source_quote_id: site.source_quote_id ?? null,
      created_at: site.created_at,
      updated_at: site.updated_at,
    })
    const workerNameFor = (title: string, id: string): string => {
      const base = title
        .toLowerCase()
        .replace(/[^a-z0-9]+/g, '-')
        .replace(/^-+|-+$/g, '')
        .slice(0, 48)
      return base.length >= 3 ? base : `site-${id.replace(/[^a-z0-9]/g, '').slice(-8)}`
    }
    const domainResult = (site: BuiltSite) => {
      const domain = site.custom_domain || ''
      const status = domain ? (site.domain_status || 'pending_dns') : 'none'
      const records = domain ? (site.domain_dns_records ?? []) : []
      const target = records[0]?.target ?? ''
      const pending = status === 'pending_dns' || status === 'failed'
      return {
        site_id: site.id,
        domain: domain || null,
        status,
        connected: status === 'live',
        live_url: status === 'live' && domain ? `https://${domain}` : null,
        worker_url: site.worker_url || null,
        zone_in_account: Boolean(site.domain_zone_id),
        dns_records: records,
        nameservers: [],
        instructions:
          pending && target
            ? `At the domain registrar, add a CNAME record: name ${domain}, target ${target}. If the domain uses Cloudflare nameservers, add the domain to this Cloudflare account and press Check again; Nexus will attach the Worker custom domain automatically.`
            : null,
        customer_message:
          pending && target
            ? `To connect ${domain} to your website, add this CNAME record at your domain registrar: ${domain} -> ${target}. Tell me when it is saved.`
            : null,
        message:
          status === 'live'
            ? 'Domain is connected.'
            : status === 'pending_dns'
              ? 'DNS is not pointing to your Worker yet. Add the record below, then press Check again.'
              : status === 'failed'
                ? site.domain_error || 'Cloudflare could not connect this domain yet.'
                : status === 'unpublished'
                  ? 'Publish the site again to bring this domain back online.'
                  : 'No custom domain is connected.',
        error: site.domain_error ?? null,
        checked_at: site.domain_checked_at ?? null,
      }
    }
    if (!id && method === 'GET') {
      return [...state.builtSites]
        .sort((a, b) => b.updated_at.localeCompare(a.updated_at))
        .map(summary)
    }
    if (!id && method === 'POST') {
      const prompt = text(payload.prompt).replace(/\s+/g, ' ').trim()
      if (!prompt) {
        fail('Describe the website you want first.')
      }
      const preset = text(payload.preset).trim()
      const sourceQuoteId = text(payload.source_quote_id).trim() || null
      const stamp = nowIso()
      const site: BuiltSite = {
        id: nextStringId('built'),
        title: demoBuiltSiteTitle(prompt, preset),
        prompt,
        html: demoBuiltSiteHtml(prompt, preset),
        model: 'nexus-demo',
        provider: 'demo',
        kind: payload.kind === 'app' ? 'app' : 'site',
        status: 'ready',
        error: null,
        source_quote_id: sourceQuoteId,
        published: false,
        slug: null,
        published_at: null,
        publish_provider: '',
        worker_name: '',
        worker_url: '',
        publish_status: '',
        publish_error: null,
        last_published_at: null,
        custom_domain: '',
        domain_status: '',
        domain_zone_id: '',
        domain_zone_name: '',
        domain_worker_domain_id: '',
        domain_error: null,
        domain_checked_at: null,
        domain_connected_at: null,
        domain_dns_records: [],
        created_at: stamp,
        updated_at: stamp,
      }
      state.builtSites.unshift(site)
      if (sourceQuoteId) {
        const quote = demoFoundation.quotes.find((item) => item.id === sourceQuoteId)
        if (quote) {
          quote.built_site_id = site.id
          quote.built_site_draft = false
          quote.updated_at = stamp
          quote.activity.push({
            at: stamp,
            action: 'Finished built-site draft',
            detail: `Built “${site.title}” from the quote draft (site ${site.id}).`,
            status: 'ok',
          })
        }
      }
      return site
    }
    if (id) {
      const site = state.builtSites.find((item) => item.id === id)
      if (!site) {
        notFound('built site')
      }
      if (!sub && method === 'GET') {
        return site
      }
      if (!sub && method === 'PATCH') {
        const html = text(payload.html)
        if (!html.trim()) {
          fail('The site must be a complete HTML document.')
        }
        site.html = html
        site.status = 'ready'
        site.error = null
        site.updated_at = nowIso()
        return site
      }
      if (!sub && method === 'DELETE') {
        const before = state.builtSites.length
        state.builtSites = state.builtSites.filter((item) => item.id !== id)
        if (state.builtSites.length === before) {
          notFound('built site')
        }
        return undefined
      }
      if (sub === 'images' && method === 'POST') {
        const section = text(payload.section).trim().toLowerCase() || 'hero'
        const art = encodeURIComponent(
          '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 600"><defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#e9d8c4"/><stop offset="1" stop-color="#b5653d"/></linearGradient></defs><rect width="800" height="600" fill="url(#g)"/><circle cx="570" cy="180" r="110" fill="#f7f0e4" opacity="0.65"/><path d="M0 470 Q200 360 400 470 T800 450 V600 H0 Z" fill="#8c4a2a" opacity="0.55"/></svg>',
        )
        const url = `data:image/svg+xml;charset=utf-8,${art}`
        const alt = text(payload.alt).trim() || `Photo for the ${section} section`
        const figure = `<figure class="site-photo" style="margin:0;border-radius:28px;overflow:hidden;background:#e9dfd2;"><img src="${url}" alt="${alt.replace(/"/g, '&quot;')}" loading="lazy" style="display:block;width:100%;height:100%;object-fit:cover;"></figure>`
        site.html = site.html.includes('</main>')
          ? site.html.replace('</main>', `${figure}</main>`)
          : `${site.html}${figure}`
        site.updated_at = nowIso()
        return {
          asset: {
            id: nextStringId('image'),
            url,
            alt,
            section,
            prompt: text(payload.prompt).trim() || `Demo image for ${section}`,
            width: 1024,
            height: 768,
            size_bytes: url.length,
            provider: 'demo',
            mime_type: 'image/svg+xml',
          },
          site,
          inserted: true,
          count: 1,
          limit: 6,
        }
      }
      if (sub === 'watches' && method === 'POST' && !subId) {
        const url = text(payload.url).trim()
        if (!/^https?:\/\/[^\s]+$/i.test(url)) {
          fail('Add a full http:// or https:// product URL.')
        }
        const stamp = nowIso()
        const watch = {
          id: nextStringId('watch'),
          site_id: site.id,
          name: text(payload.name).trim() || 'Watched product',
          url,
          price_cents: null,
          currency: '',
          price_text: '',
          on_sale: false,
          source: '',
          last_checked_at: null,
          last_error: null,
          created_at: stamp,
          updated_at: stamp,
        }
        site.watches = [...(site.watches ?? []), watch]
        site.updated_at = stamp
        return site
      }
      if (sub === 'watches' && subId === 'check' && method === 'POST') {
        const stamp = nowIso()
        const watches = site.watches ?? []
        for (const watch of watches) {
          if (watch.price_cents === null) {
            watch.price_cents = 2400
            watch.currency = 'USD'
            watch.price_text = '$24.00'
            watch.on_sale = false
            watch.source = 'demo'
          }
          watch.last_checked_at = stamp
          watch.last_error = null
          watch.updated_at = stamp
        }
        site.sale_watch_last_checked_at = stamp
        site.sale_watch_error = null
        site.updated_at = stamp
        return {
          site,
          checked: watches.length,
          changed: 0,
          applied: 0,
          failed: 0,
          errors: [],
          message: watches.length
            ? `Checked ${watches.length} product(s). No price changes.`
            : 'No products are watched yet.',
        }
      }
      if (sub === 'watches' && subId && method === 'PATCH') {
        const watch = (site.watches ?? []).find((item) => item.id === subId)
        if (!watch) {
          notFound('watched product')
        }
        const url = text(payload.url).trim()
        if (!/^https?:\/\/[^\s]+$/i.test(url)) {
          fail('Add a full http:// or https:// product URL.')
        }
        if (url !== watch.url) {
          watch.price_cents = null
          watch.currency = ''
          watch.price_text = ''
          watch.on_sale = false
          watch.last_checked_at = null
          watch.last_error = null
        }
        watch.name = text(payload.name).trim() || watch.name
        watch.url = url
        watch.updated_at = nowIso()
        site.updated_at = watch.updated_at
        return site
      }
      if (sub === 'watches' && subId && method === 'DELETE') {
        const before = (site.watches ?? []).length
        site.watches = (site.watches ?? []).filter((item) => item.id !== subId)
        if (site.watches.length === before) {
          notFound('watched product')
        }
        site.updated_at = nowIso()
        return site
      }
      if (sub && (method === 'POST' || sub === 'worker-name' || sub === 'domain')) {
        if (sub === 'duplicate') {
          const stamp = nowIso()
          const copy: BuiltSite = {
            ...clone(site),
            id: nextStringId('built'),
            title: `${site.title} copy`.slice(0, 120),
            owner_approved: false,
            owner_approved_at: null,
            published: false,
            slug: null,
            published_at: null,
            publish_provider: '',
            worker_name: '',
            worker_url: '',
            publish_status: '',
            publish_error: null,
            last_published_at: null,
            custom_domain: '',
            domain_status: '',
            domain_zone_id: '',
            domain_zone_name: '',
            domain_worker_domain_id: '',
            domain_error: null,
            domain_checked_at: null,
            domain_connected_at: null,
            domain_dns_records: [],
            created_at: stamp,
            updated_at: stamp,
          }
          state.builtSites.unshift(copy)
          return copy
        }
        if (sub === 'publish') {
          if (site.status !== 'ready') {
            fail('Only a finished site can be published.')
          }
          if (!site.owner_approved) {
            fail('Waiting for your OK. The owner must approve this site before it can publish.')
          }
          if (!site.slug) {
            site.slug = `site-demo-${state.builtSites.indexOf(site) + 1}`
          }
          if (!site.worker_name) {
            site.worker_name = workerNameFor(site.title, site.id)
          }
          site.published = true
          site.published_at = site.published_at ?? nowIso()
          site.publish_provider = 'cloudflare_worker'
          site.worker_url = `https://${site.worker_name}.hilalinventions.workers.dev`
          site.publish_status = 'live'
          site.publish_error = null
          site.last_published_at = nowIso()
          site.updated_at = nowIso()
          return site
        }
        if (sub === 'unpublish') {
          site.published = false
          site.published_at = null
          site.publish_status = 'unpublished'
          if (site.custom_domain) site.domain_status = 'unpublished'
          site.updated_at = nowIso()
          return site
        }
        if (sub === 'worker-name' && method === 'PATCH') {
          const name = text(payload.worker_name).trim().toLowerCase()
          if (!/^[a-z0-9](?:[a-z0-9-]{1,61}[a-z0-9])?$/.test(name)) {
            fail('Use 3 to 63 lowercase letters, numbers and hyphens.')
          }
          if (['nexus', 'nexuscore', 'nexuscore-2-0', 'nexuscore-2'].includes(name)) {
            fail('That worker name is reserved for Nexus.')
          }
          if (state.builtSites.some((item) => item.id !== site.id && item.worker_name === name)) {
            fail('That worker name is already used by another site. Choose another name.')
          }
          site.worker_name = name
          site.worker_url = `https://${name}.hilalinventions.workers.dev`
          if (site.custom_domain && site.domain_status === 'pending_dns') {
            site.domain_dns_records = [
              {
                type: 'CNAME',
                name: site.custom_domain,
                target: `${name}.hilalinventions.workers.dev`,
                proxied: null,
                note: "Add this at the customer's domain registrar. Use @ if the registrar asks for the root name.",
              },
            ]
          }
          site.updated_at = nowIso()
          return site
        }
        if (sub === 'domain' && method === 'POST') {
          if (!site.published || site.publish_status !== 'live' || !site.worker_name) {
            fail('Publish the site to Cloudflare Workers before connecting a domain.')
          }
          const domain = text(payload.domain).trim().toLowerCase().replace(/\.$/, '')
          if (!/^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$/.test(domain)) {
            fail('That domain name is not valid. Use letters, numbers and hyphens, like shopname.ca.')
          }
          if (domain === `${site.worker_name}.hilalinventions.workers.dev`) {
            fail("That is already the site's Worker address. Enter the customer's own domain.")
          }
          if (site.custom_domain && site.custom_domain !== domain) {
            fail('This site already has a custom domain. Remove it before connecting a different domain.')
          }
          if (state.builtSites.some((item) => item.id !== site.id && item.custom_domain === domain)) {
            fail('That domain is already connected to another site. Remove it there first.')
          }
          site.custom_domain = domain
          site.domain_status = 'pending_dns'
          site.domain_zone_id = ''
          site.domain_zone_name = ''
          site.domain_worker_domain_id = ''
          site.domain_error = null
          site.domain_checked_at = nowIso()
          site.domain_connected_at = null
          site.domain_dns_records = [
            {
              type: 'CNAME',
              name: domain,
              target: `${site.worker_name}.hilalinventions.workers.dev`,
              proxied: null,
              note: "Add this at the customer's domain registrar. Use @ if the registrar asks for the root name.",
            },
          ]
          site.updated_at = nowIso()
          return domainResult(site)
        }
        if (sub === 'domain' && subId === 'status' && method === 'GET') {
          if (site.custom_domain && site.domain_status === 'pending_dns') {
            site.domain_status = 'live'
            site.domain_connected_at = nowIso()
            site.domain_checked_at = nowIso()
            site.domain_dns_records = []
            site.updated_at = nowIso()
          }
          return domainResult(site)
        }
        if (sub === 'domain' && method === 'DELETE') {
          site.custom_domain = ''
          site.domain_status = ''
          site.domain_zone_id = ''
          site.domain_zone_name = ''
          site.domain_worker_domain_id = ''
          site.domain_error = null
          site.domain_checked_at = null
          site.domain_connected_at = null
          site.domain_dns_records = []
          site.updated_at = nowIso()
          return domainResult(site)
        }
        if (sub === 'revise') {
          if (site.status !== 'ready') {
            fail('This build failed. Build the site again instead.')
          }
          const mode = text(payload.mode)
          if (mode === 'followup') {
            const instruction = text(payload.instruction).trim()
            if (!instruction) {
              fail('Describe the change you want first.')
            }
            const lower = instruction.toLowerCase()
            const tweaks: string[] = []
            if (lower.includes('color') || lower.includes('colour') || lower.includes('palette')) {
              tweaks.push('body{background:#071a1c!important;color:#eef7f5!important}section{background:linear-gradient(135deg,#0b2b2c,#123f3d)!important;color:#eef7f5!important}h1,h2{color:#5ff0d3!important}')
            }
            if (lower.includes('hero') || lower.includes('bigger') || lower.includes('large')) {
              tweaks.push('h1{font-size:clamp(3.2rem,8vw,6.5rem)!important;line-height:0.95!important}')
            }
            if (lower.includes('dark')) {
              tweaks.push('body{background:#050b0d!important;color:#eef7f5!important}')
            }
            if (tweaks.length === 0) {
              const note = instruction
                .replace(/&/g, '&amp;')
                .replace(/</g, '&lt;')
                .replace(/>/g, '&gt;')
                .replace(/"/g, '&quot;')
              site.html = site.html.replace(
                /<body([^>]*)>/i,
                `<body$1><div data-followup-note style="margin:0;padding:14px 20px;background:#0b2b2c;color:#eef7f5;font:600 14px/1.4 system-ui,sans-serif;text-align:center;border-bottom:1px solid rgba(95,240,211,.35)">Demo change applied: ${note}</div>`,
              )
            } else {
              site.html = site.html.replace(
                '</head>',
                `<style data-followup>${tweaks.join('')}</style></head>`,
              )
            }
          } else if (mode === 'different') {
            site.html = demoBuiltSiteHtml(site.prompt, 'different direction')
          } else if (mode === 'section') {
            const section = text(payload.section).trim()
            if (!section) {
              fail('Choose a section to regenerate.')
            }
            const htmlSection = section
              .replace(/&/g, '&amp;')
              .replace(/</g, '&lt;')
              .replace(/>/g, '&gt;')
            let refreshed = false
            for (const candidate of [htmlSection, section]) {
              const escaped = candidate.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
              const pattern = new RegExp(
                `(<h[1-6][^>]*>)${escaped}(</h[1-6]>)`,
              )
              if (pattern.test(site.html)) {
                site.html = site.html.replace(
                  pattern,
                  `$1${candidate.replace(/\.$/, '')}: a fresh take.$2`,
                )
                refreshed = true
                break
              }
            }
            if (!refreshed) {
              site.html = site.html.replace(
                /<h2([^>]*)>([^<]+)<\/h2>/,
                '<h2$1>$2, refreshed</h2>',
              )
            }
          } else {
            fail('Choose a section or make the site different.')
          }
          site.updated_at = nowIso()
          return site
        }
      }
    }
  }

  if (resource === 'websites') {
    if (!id && method === 'GET') {
      return [...state.websites].sort((a, b) => b.created_at.localeCompare(a.created_at))
    }
    if (!id && method === 'POST') {
      const name = text(payload.name).trim()
      const rawUrl = text(payload.url).trim()
      if (!name || !rawUrl) {
        fail('Give the website a name and a full http(s) URL.')
      }
      const stamp = nowIso()
      const site = {
        id: nextStringId('site'),
        name: name.slice(0, 120),
        url: rawUrl.slice(0, 500),
        status: 'not_checked' as const,
        status_code: null,
        last_checked_at: null,
        last_error: null,
        created_at: stamp,
        updated_at: stamp,
      }
      state.websites.unshift(site)
      return site
    }
    const site = state.websites.find((item) => item.id === id)
    if (id && sub === 'check' && method === 'POST') {
      if (!site) {
        notFound('website')
      }
      const stamp = nowIso()
      site.status = 'up'
      site.status_code = 200
      site.last_checked_at = stamp
      site.last_error = null
      site.updated_at = stamp
      return site
    }
    if (id && !sub && method === 'PATCH') {
      if (!site) {
        notFound('website')
      }
      if (Object.prototype.hasOwnProperty.call(payload, 'name')) {
        site.name = text(payload.name).trim().slice(0, 120) || site.name
      }
      if (Object.prototype.hasOwnProperty.call(payload, 'url')) {
        site.url = text(payload.url).trim().slice(0, 500) || site.url
        site.status = 'not_checked'
        site.status_code = null
        site.last_checked_at = null
        site.last_error = null
      }
      site.updated_at = nowIso()
      return site
    }
    if (id && !sub && method === 'DELETE') {
      const before = state.websites.length
      state.websites = state.websites.filter((item) => item.id !== id)
      if (state.websites.length === before) {
        notFound('website')
      }
      return undefined
    }
  }

  if (resource === 'finder' && method === 'GET') {
    return finderResult(query.get('q') ?? '')
  }

  if (resource === 'router') {
    if (id === 'omniroute' && sub === 'status' && method === 'GET') {
      return {
        configured: true,
        url: 'https://nexus-route-production.up.railway.app',
        gateway_url: 'https://nexus-route-production.up.railway.app/v1',
        connected: true,
        auth_ok: true,
        providers: 3,
        combos: 1,
        api_keys: 1,
        version: '3.8.56',
        error: null,
      }
    }
    if (id === 'omniroute' && sub === 'launch' && method === 'POST') {
      return {
        url: 'https://nexus-route-production.up.railway.app/api/auth/nexus-exchange?token=demo',
        expires_in: 300,
      }
    }
    if (id === 'nexusroute' && sub === 'pull' && method === 'POST') {
      demoNexusRoutePulled = true
      ;['cloudflare-playground', 'veoaifree-web', 'bilibili-index-translate', 'aihorde'].forEach(
        (providerId) => demoKeylessEnabled.add(providerId),
      )
      return {
        pulled: 4,
        keys_added: 2,
        combos: 1,
        skipped: 0,
        failed: 0,
        pulled_at: nowIso(),
        results: [
          { source: 'Cloudflare AI Playground', status: 'migrated', detail: 'Pulled into Nexus' },
          { source: 'Veo AI Free', status: 'migrated', detail: 'Pulled into Nexus' },
          { source: 'Bilibili Index Translate', status: 'migrated', detail: 'Pulled into Nexus' },
          { source: 'AI Horde', status: 'migrated', detail: 'Pulled into Nexus' },
        ],
      }
    }
    if (id === 'omniroute' && sub === 'migrate' && method === 'POST') {
      fail('Pushing Nexus keys into NexusRoute is disabled. Use Pull from NexusRoute instead.')
    }
    if (id === 'link-all') {
      if (!sub && method === 'GET') {
        return demoLinkAllStatus()
      }
      const action = parts[4]
      if (sub === 'oauth' && action === 'openrouter' && parts[5] === 'start' && method === 'POST') {
        fail('OAuth consent needs the hosted app. In this demo, skip OpenRouter or paste a key on its key page.')
      }
      if (sub && action === 'skip' && method === 'POST') {
        if (!DEMO_LINK_ALL_SPECS.some((item) => item.id === sub)) {
          fail('That provider is not in Link all.')
        }
        demoLinkAllSkipped.add(sub)
        demoLinkAllErrors.delete(sub)
        return demoLinkAllStatus()
      }
      if (sub && action === 'retry' && method === 'POST') {
        if (!DEMO_LINK_ALL_SPECS.some((item) => item.id === sub)) {
          fail('That provider is not in Link all.')
        }
        demoLinkAllSkipped.delete(sub)
        demoLinkAllErrors.delete(sub)
        return demoLinkAllStatus()
      }
      if (sub && action === 'key' && method === 'POST') {
        if (!DEMO_LINK_ALL_SPECS.some((item) => item.id === sub)) {
          fail('That provider is not in Link all.')
        }
        const result = demoCatalogAction(sub, 'connect', method, payload)
        demoLinkAllSkipped.delete(sub)
        demoLinkAllErrors.delete(sub)
        return { action: result, link_all: demoLinkAllStatus() }
      }
    }
    if (id === 'api-keys' && !sub && method === 'GET') {
      return clone(demoEndpointKeys)
    }
    if (id === 'api-keys' && !sub && method === 'POST') {
      const name = text(payload.name).trim().slice(0, 60)
      if (!name) {
        fail('Give the key a short name first.')
      }
      const rawLimit = Number(payload.rate_limit_per_minute ?? 60)
      const limit = Number.isFinite(rawLimit) ? Math.floor(rawLimit) : 60
      if (limit < 1 || limit > 600) {
        fail('Requests per minute must be between 1 and 600.')
      }
      const suffix = Math.random().toString(16).slice(2, 6).padEnd(4, 'a')
      const rawKey = `nr_live_demo_${Math.random().toString(36).slice(2)}${suffix}`
      const row: RouterApiKey = {
        id: nextStringId('nrk'),
        name,
        masked_key: `nr_live_${rawKey.slice(-8, -4)}…${rawKey.slice(-4)}`,
        rate_limit_per_minute: limit,
        requests: 0,
        created_at: nowIso(),
        last_used_at: null,
      }
      demoEndpointKeys = [row, ...demoEndpointKeys]
      return { ...row, key: rawKey }
    }
    if (id === 'api-keys' && sub && !subId && method === 'DELETE') {
      const existing = demoEndpointKeys.find((item) => item.id === sub)
      if (!existing) {
        notFound('key')
      }
      demoEndpointKeys = demoEndpointKeys.filter((item) => item.id !== sub)
      return undefined
    }
    if (id === 'requests' && !sub && method === 'GET') {
      return demoRequestsPayload(query)
    }
    if (id === 'combos' && !sub && method === 'GET') {
      return demoTaskCombos()
    }
    if (id === 'combos' && sub && !subId && method === 'PUT') {
      const task = DEMO_TASK_DEFS.find((item) => item.id === sub)
      if (!task) {
        fail('That task is not in the router.')
      }
      const rawChain = Array.isArray(payload.chain) ? payload.chain : []
      const known = new Set<string>()
      const combos = demoTaskCombos()
      combos.options.forEach((option) => known.add(`${option.provider}\u0000${option.model}`))
      const chain: RouterComboStep[] = []
      for (const item of rawChain) {
        if (!item || typeof item !== 'object') {
          fail('Each fallback step needs a provider and model.')
        }
        const record = item as Payload
        const provider = text(record.provider).trim()
        const model = text(record.model).trim()
        const key = `${provider}\u0000${model}`
        if (!provider || !model || !known.has(key) || chain.some((step) => step.provider === provider && step.model === model)) {
          fail('Pick each model from the catalog list once.')
        }
        chain.push({ provider, model })
      }
      if (chain.length > 20) {
        fail('Keep the fallback chain to 20 models or fewer.')
      }
      if (chain.length === 0) {
        delete demoCustomCombos[sub]
      } else {
        demoCustomCombos[sub] = chain
      }
      return demoTaskCombos()
    }
    if (id === 'combos' && sub && !subId && method === 'DELETE') {
      if (!DEMO_TASK_DEFS.some((item) => item.id === sub)) {
        fail('That task is not in the router.')
      }
      delete demoCustomCombos[sub]
      return demoTaskCombos()
    }
    if (id === 'catalog' && !sub && method === 'GET') {
      return routerProviderCatalog()
    }
    if (id === 'catalog' && sub === 'omniroute' && method === 'POST') {
      if (subId === 'sync') {
        demoCatalogLastChecked = nowIso()
        return demoCatalogSyncState()
      }
      if (subId === 'apply') {
        return { ...demoCatalogSyncState(), applied_now: [], skipped: [] }
      }
    }
    if (id === 'catalog' && sub === 'providers' && subId) {
      const action = parts[5]
      if (action === 'keys' && parts[6] && method === 'DELETE') {
        const seed = DEMO_CATALOG_PROVIDERS.find((item) => item.id === subId)
        if (!seed) {
          fail('That provider is not in the demo catalog.')
        }
        const keyId = decodeURIComponent(parts[6])
        const existing = state.keys.find(
          (key) => !key.custom && key.provider === seed.id && key.id === keyId,
        )
        if (!existing) {
          notFound('key')
        }
        state.keys = state.keys.filter((key) => key.id !== existing.id)
        return {
          provider_id: seed.id,
          provider: demoCatalogProvider(seed),
          deleted_key_id: existing.id,
          message: `Deleted ${existing.label}. Other keys for ${seed.name} are unchanged.`,
        }
      }
      if (action && method === 'POST') {
        return demoCatalogAction(subId, action, method, payload)
      }
      if (!action && method === 'DELETE') {
        const seed = DEMO_CATALOG_PROVIDERS.find((item) => item.id === subId)
        if (!seed) {
          fail('That provider is not in the demo catalog.')
        }
        const before = state.keys.length
        state.keys = state.keys.filter(
          (key) => key.custom || key.provider !== seed.id,
        )
        const disabledKeyless = demoKeylessEnabled.delete(seed.id)
        return {
          provider_id: seed.id,
          provider: demoCatalogProvider(seed),
          removed_keys: before - state.keys.length,
          disabled_keyless: disabledKeyless,
          message: `Removed ${seed.name} from this account.`,
        }
      }
    }
    if (id === 'usage' && sub && subId === 'reset' && method === 'POST') {
      if (!DEMO_CATALOG_PROVIDERS.some((item) => item.id === sub)) {
        fail('That provider is not in the demo catalog.')
      }
      demoUsageReset.add(sub)
      return demoUsageFor(sub)
    }
    if (id === 'stats' && method === 'GET') {
      return routerStats()
    }
    if (id === 'model-check' && !sub && method === 'GET') {
      return demoModelCheck()
    }
    if (id === 'model-check' && sub === 'run' && method === 'POST') {
      return demoModelCheck()
    }
    if (id === 'models' && method === 'GET') {
      return routerModelLists()
    }
    if (id === 'picker' && method === 'GET') {
      return demoPicker()
    }
    if (id === 'keys' && !sub && method === 'POST') {
      const apiKey = text(payload.api_key).trim()
      if (!apiKey) {
        fail('Paste the provider key first.')
      }
      const providerId = text(payload.provider)
      const provider = DEMO_ROUTER_PROVIDERS.find((item) => item.id === providerId)
      const providerName = provider?.name ?? (providerId || 'Custom')
      const key: RouterKey = {
        id: nextStringId('key'),
        label: text(payload.label).trim().slice(0, 80) || `${providerName} key`,
        provider: provider?.id ?? providerId,
        provider_name: providerName,
        masked_key: maskDemoKey(apiKey),
        status: 'untested',
        cooldown_remaining: 0,
        requests: 0,
        tokens: 0,
        last_latency_ms: 0,
        last_error: null,
        read_only: false,
      }
      if (text(payload.base_url).trim()) {
        key.base_url = text(payload.base_url).trim()
      }
      if (text(payload.model).trim()) {
        key.selected_model = text(payload.model).trim()
      }
      state.keys.push(key)
      return key
    }
    if (id === 'keys' && sub && !subId && method === 'DELETE') {
      const key = state.keys.find((item) => item.id === sub)
      if (!key) {
        notFound('key')
      }
      if (key.read_only) {
        fail('Keys from .env are read only and cannot be removed in the demo.')
      }
      state.keys = state.keys.filter((item) => item.id !== sub)
      return undefined
    }
    if (id === 'custom-providers' && !sub && method === 'POST') {
      const name = text(payload.name).trim()
      const baseUrl = text(payload.base_url).trim()
      const apiKey = text(payload.api_key).trim()
      const models = Array.isArray(payload.models)
        ? payload.models
            .filter((value): value is string => typeof value === 'string')
            .map((value) => value.trim())
            .filter(Boolean)
        : []
      if (!name || !baseUrl || !apiKey) {
        fail('Add a name, base URL and key for the custom provider.')
      }
      const fetched = models.length
        ? models
        : ['auto', 'auto:coding', 'gpt-6.2-astra', 'glm-5.3:free', 'qwen3-coder-free']
      const primary = Boolean(payload.primary)
      if (primary) {
        state.customProviders.forEach((item) => {
          item.primary = false
        })
      }
      const provider: RouterKey = {
        id: nextStringId('custom'),
        label: name.slice(0, 60),
        provider: 'custom',
        provider_name: 'Custom',
        masked_key: maskDemoKey(apiKey),
        status: 'untested',
        cooldown_remaining: 0,
        requests: 0,
        tokens: 0,
        last_latency_ms: 0,
        last_error: null,
        read_only: false,
        custom: true,
        base_url: baseUrl,
        models: fetched,
        model_count: fetched.length,
        models_source: models.length ? 'manual' : 'live',
        models_error: null,
        selected_model: fetched[0],
        primary,
        verified: false,
        unreachable_reason: null,
      }
      state.customProviders.push(provider)
      return provider
    }
    if (id === 'custom-providers' && sub) {
      const provider = state.customProviders.find((item) => item.id === sub)
      if (subId === 'test' && method === 'POST') {
        if (!provider) {
          notFound('custom provider')
        }
        const chosen = text(payload.model).trim() || provider.selected_model || provider.models?.[0] || 'auto'
        provider.selected_model = chosen
        provider.status = 'active'
        provider.verified = true
        provider.last_latency_ms = 360
        provider.last_error = null
        provider.unreachable_reason = null
        return {
          ...testResultFor(provider.label, provider.label, 'custom', chosen, 360, 'Sample reply from the custom provider.'),
          model_count: provider.models?.length ?? 0,
        }
      }
      if (subId === 'refresh' && method === 'POST') {
        if (!provider) {
          notFound('custom provider')
        }
        provider.models = Array.from(
          new Set([
            ...(provider.models ?? []),
            'auto',
            'auto:coding',
            'gpt-6.2-astra',
            'glm-5.3:free',
            'qwen3-coder-free',
          ]),
        )
        provider.model_count = provider.models.length
        provider.models_source = 'live'
        provider.models_error = null
        return provider
      }
      if (subId === 'models' && method === 'POST') {
        if (!provider) {
          notFound('custom provider')
        }
        const modelId = text(payload.model).trim()
        if (!modelId) {
          fail('Type a model id first.')
        }
        provider.models = Array.from(new Set([...(provider.models ?? []), modelId]))
        provider.model_count = provider.models.length
        provider.selected_model = modelId
        return provider
      }
      if (!subId && method === 'DELETE') {
        const before = state.customProviders.length
        state.customProviders = state.customProviders.filter((item) => item.id !== sub)
        if (state.customProviders.length === before) {
          notFound('custom provider')
        }
        return undefined
      }
      if (subId === 'model' && method === 'POST') {
        if (!provider) {
          notFound('custom provider')
        }
        const chosen = text(payload.model).trim()
        if (!chosen) {
          fail('Choose a model first.')
        }
        if (!provider.models?.includes(chosen)) {
          provider.models = [...(provider.models ?? []), chosen]
        }
        provider.selected_model = chosen
        return provider
      }
      if (subId === 'primary' && method === 'POST') {
        if (!provider) {
          notFound('custom provider')
        }
        const primary = Boolean(payload.primary)
        if (primary) {
          state.customProviders.forEach((item) => {
            item.primary = false
          })
        }
        provider.primary = primary
        return provider
      }
    }
    if (id === 'grab' && !sub && method === 'POST') {
      const seconds = numberValue(payload.seconds, 300)
      return {
        started: true,
        seconds,
        message: 'Demo mode: key grabbing is off. No key page was opened and no key was saved.',
      }
    }
    if (id === 'mode' && !sub && method === 'POST') {
      const requested = text(payload.mode) as RoutingMode
      const mode: RoutingMode = DEMO_ROUTING_MODES.includes(requested) ? requested : 'task'
      state.routerMode = mode
      return { mode }
    }
    if (id === 'test' && !sub && method === 'POST') {
      const requested = text(payload.mode) as RoutingMode
      const mode: RoutingMode = DEMO_ROUTING_MODES.includes(requested)
        ? requested
        : state.routerMode
      const key = state.keys.find((item) => item.status === 'active') ?? state.keys[0]
      const custom = state.customProviders.find((item) => item.status === 'active')
      if (custom) {
        return {
          ...testResultFor(custom.label, custom.label, 'custom', custom.selected_model ?? 'auto', 360, 'Sample reply — the demo pool works.'),
          mode,
        }
      }
      if (!key) {
        fail('The demo key pool is empty.')
      }
      const providerName = key.provider_name
      const model = key.selected_model ?? ROLE_MODEL[key.provider] ?? 'demo-model'
      return {
        ...testResultFor(providerName, key.label, key.provider, model, key.last_latency_ms || 310, 'Sample reply — the demo pool works.'),
        mode,
      }
    }
  }

  if (resource === 'email') {
    if (id === 'settings' && !sub) {
      if (method === 'GET') {
        return state.emailSettings
      }
      if (method === 'DELETE') {
        state.emailSettings = {
          configured: false,
          provider: 'resend',
          from_email: '',
          from_name: '',
          masked_key: '',
          updated_at: null,
          host: '',
          port: 465,
          username: '',
          tls: true,
          password_set: false,
          masked_password: '',
        }
        return undefined
      }
      if (method === 'PUT') {
        const provider = text(payload.provider) === 'smtp' ? 'smtp' : 'resend'
        const fromEmail = text(payload.from_email).trim()
        const fromName = text(payload.from_name).trim()
        if (!fromEmail) {
          fail('Add a From address first.')
        }
        const stamp = nowIso()
        if (provider === 'resend') {
          const providedKey = text(payload.api_key).trim()
          const keptKey =
            state.emailSettings.provider === 'resend' && state.emailSettings.configured
              ? state.emailSettings.masked_key
              : ''
          const maskedKey = providedKey ? maskSecret(providedKey, 're_') : keptKey
          if (!maskedKey) {
            fail('Paste the Resend API key first.')
          }
          state.emailSettings = {
            configured: true,
            provider: 'resend',
            from_email: fromEmail,
            from_name: fromName,
            masked_key: maskedKey,
            updated_at: stamp,
            host: '',
            port: 465,
            username: '',
            tls: true,
            password_set: false,
            masked_password: '',
          }
        } else {
          const host = text(payload.host).trim()
          const port = Math.round(numberValue(payload.port, 465))
          const username = text(payload.username).trim()
          const providedPassword = text(payload.password).trim()
          const keepPassword =
            state.emailSettings.provider === 'smtp' &&
            state.emailSettings.password_set &&
            state.emailSettings.host === host &&
            state.emailSettings.username === username
          if (!host || !username || (!providedPassword && !keepPassword)) {
            fail('Fill in the SMTP host, port, username and password.')
          }
          const maskedPassword = providedPassword
            ? `••••••••${providedPassword.slice(-2)}`
            : state.emailSettings.masked_password
          state.emailSettings = {
            configured: true,
            provider: 'smtp',
            from_email: fromEmail,
            from_name: fromName,
            masked_key: '',
            updated_at: stamp,
            host,
            port,
            username,
            tls: Boolean(payload.tls),
            password_set: true,
            masked_password: maskedPassword,
          }
        }
        return state.emailSettings
      }
    }
    if (id === 'settings' && sub === 'test' && method === 'POST') {
      const host = text(payload.host).trim()
      const port = Math.round(numberValue(payload.port, 465))
      return {
        ok: true,
        message: `Demo mode: the SMTP check for ${host || 'the mail server'}:${port} passed locally. Nothing left this browser.`,
      }
    }
    if (id === 'threads' && !sub && method === 'GET') {
      return []
    }
    if (id === 'check' && !sub && method === 'POST') {
      return {
        ok: true,
        configured: true,
        checked: 0,
        new_messages: 0,
        auto_replied: 0,
        errors: [],
        last_checked_at: nowIso(),
        message: 'Demo mode: the sample inbox did not contact a real mailbox.',
      }
    }
    if (id === 'messages' && sub && subId === 'reply' && method === 'POST') {
      return {
        id: sub,
        message_id: sub,
        thread_id: sub,
        direction: 'inbound',
        from_email: 'client@example.com',
        from_name: 'Sample client',
        to: ['tzhhmsites@agentmail.to'],
        subject: 'Sample reply',
        body: '',
        preview: '',
        timestamp: nowIso(),
        in_reply_to: null,
        auto_reply: false,
        auto_reply_status: 'replied',
        auto_reply_error: null,
        reply_email_id: null,
        reply_message_id: null,
        matched_company_id: null,
        matched_company_name: null,
        matched_user_id: null,
        labels: [],
        created_at: nowIso(),
        updated_at: nowIso(),
      }
    }
    if (!id && method === 'GET') {
      return [...state.emails].sort((a, b) => b.updated_at.localeCompare(a.updated_at))
    }
    if (id === 'drafts' && method === 'POST') {
      const instruction = text(payload.instruction).trim()
      if (!instruction) {
        fail('Tell Nexus what to write first.')
      }
      const stamp = nowIso()
      const draft: EmailItem = {
        id: nextStringId('email'),
        instruction: instruction.slice(0, 2000),
        to: emailRecipient(instruction),
        subject: subjectFromInstruction(instruction),
        body: bodyFromInstruction(instruction),
        status: 'draft',
        revision: 1,
        error: null,
        provider_message_id: null,
        created_at: stamp,
        updated_at: stamp,
        sent_at: null,
      }
      if (payload.send === true) {
        if (!state.emailSettings.configured) {
          draft.status = 'failed'
          draft.error = 'No sending account is set up in this demo.'
        } else {
          draft.status = 'sent'
          draft.provider = 'agentmail'
          draft.auto_sent = true
          draft.provider_message_id = nextStringId('demo-msg')
          draft.thread_id = nextStringId('demo-thread')
          draft.sent_at = stamp
        }
      }
      state.emails.unshift(draft)
      return draft
    }
    if (id && sub === 'revise' && method === 'POST') {
      const email = state.emails.find((item) => item.id === id)
      if (!email) {
        notFound('email')
      }
      if (email.status === 'sent') {
        fail('A sent email cannot be changed.')
      }
      if (payload.regenerate === true) {
        email.body = `${bodyFromInstruction(email.instruction)}\n\nRegenerated sample draft ${email.revision + 1}.`
      } else {
        const change = text(payload.change).trim()
        if (!change) {
          fail('Tell Nexus what to change first.')
        }
        const split = email.body.lastIndexOf('\n\nBest')
        const head = split >= 0 ? email.body.slice(0, split) : email.body
        const tail = split >= 0 ? email.body.slice(split) : '\n\nBest,\nMaya'
        email.body = `${head}\n\nRevision: ${change}\n${tail}`
      }
      email.revision += 1
      email.updated_at = nowIso()
      return email
    }
    if (id && sub === 'send' && method === 'POST') {
      const email = state.emails.find((item) => item.id === id)
      if (!email) {
        notFound('email')
      }
      if (email.status === 'sent') {
        fail('This email was already sent.')
      }
      if (!state.emailSettings.configured) {
        fail('Sending is blocked because no sending account is set up.')
      }
      const emailTo = email.to.trim()
      const emailSubject = email.subject.trim()
      const emailBody = email.body.trim()
      if (!emailTo) {
        fail('Add a recipient in the To field before sending.')
      }
      if (!emailSubject) {
        fail('Add a subject before sending.')
      }
      if (!emailBody) {
        fail('Write a body before sending.')
      }
      const stamp = nowIso()
      email.status = 'sent'
      email.error = null
      email.revision += 1
      email.updated_at = stamp
      email.sent_at = stamp
      email.provider_message_id = nextStringId('demo-msg')
      return email
    }
    if (id && !sub && method === 'PATCH') {
      const email = findEmail(id)
      if (email.status === 'sent') {
        fail('A sent email cannot be changed. Copy the text to start a new draft.')
      }
      if (Object.prototype.hasOwnProperty.call(payload, 'to')) {
        email.to = text(payload.to).trim()
      }
      if (Object.prototype.hasOwnProperty.call(payload, 'subject')) {
        email.subject = text(payload.subject).trim()
      }
      if (Object.prototype.hasOwnProperty.call(payload, 'body')) {
        email.body = text(payload.body)
      }
      email.revision += 1
      email.updated_at = nowIso()
      return email
    }
  }

  if (resource === 'client-addons') {
    const addons = state.clientAddons
    const voice = state.clientAddonsVoice
    if (id === 'reels') {
      return handleDemoReels(method, parts.slice(3), payload)
    }
    if ((!id || id === 'overview') && method === 'GET') {
      return addons
    }
    if (id === 'voice') {
      if (!sub && method === 'GET') {
        return voice
      }
      if (sub === 'clients' && subId && method === 'PUT') {
        const client = addons.clients.find((item) => item.id === subId)
        if (!client) {
          notFound('client')
        }
        let setting = voice.settings.find((item) => item.client_id === client.id)
        if (!setting) {
          setting = {
            client_id: client.id,
            client_name: client.name,
            enabled: false,
            greeting: `Thank you for calling ${client.name}. How can I help you today? You can ask a question or book an appointment.`,
            booking_rules:
              'Book only the open slots from the bookings list. Hand off urgent calls, complaints and anything off-script to a person.',
            voice_provider: '',
            updated_at: null,
          }
          voice.settings.push(setting)
        }
        setting.enabled = Boolean(payload.enabled)
        if (Object.prototype.hasOwnProperty.call(payload, 'greeting')) {
          setting.greeting =
            text(payload.greeting).trim() ||
            `Thank you for calling ${client.name}. How can I help you today? You can ask a question or book an appointment.`
        }
        if (Object.prototype.hasOwnProperty.call(payload, 'booking_rules')) {
          setting.booking_rules =
            text(payload.booking_rules).trim() ||
            'Book only the open slots from the bookings list. Hand off urgent calls, complaints and anything off-script to a person.'
        }
        if (Object.prototype.hasOwnProperty.call(payload, 'voice_provider')) {
          setting.voice_provider = text(payload.voice_provider).trim()
        }
        setting.updated_at = nowIso()
        return setting
      }
    }
    if (id === 'clients') {
      const client = addons.clients.find((item) => item.id === sub)
      if (!sub && method === 'POST') {
        const name = text(payload.name).trim()
        if (!name) {
          fail('A client needs a business name.')
        }
        const stamp = nowIso()
        const rawSlots = payload.booking_slots
        const slots = Array.isArray(rawSlots)
          ? rawSlots.map((item) => text(item).trim()).filter(Boolean)
          : text(rawSlots)
              .split('\n')
              .map((item) => item.trim())
              .filter(Boolean)
        const created: AddonClient = {
          id: nextStringId('addon-client'),
          user_id: state.user.id,
          name,
          site_id: null,
          phone: text(payload.phone).trim(),
          google_review_url: text(payload.google_review_url).trim(),
          missed_call_template:
            text(payload.missed_call_template).trim() ||
            'Hi, this is {business}. Sorry we missed your call. Reply here and we will help you book a time.',
          booking_slots: slots,
          site_info: text(payload.site_info).trim(),
          widget_key: `cx_demo_${state.counter}`,
          created_at: stamp,
          updated_at: stamp,
        }
        addons.clients.unshift(created)
        const voiceSetting: AddonReceptionistSetting = {
          client_id: created.id,
          client_name: created.name,
          enabled: false,
          greeting: `Thank you for calling ${created.name}. How can I help you today? You can ask a question or book an appointment.`,
          booking_rules:
            'Book only the open slots from the bookings list. Hand off urgent calls, complaints and anything off-script to a person.',
          voice_provider: '',
          updated_at: null,
        }
        voice.settings.push(voiceSetting)
        return created
      }
      if (sub && client && !subId && method === 'PATCH') {
        if (Object.prototype.hasOwnProperty.call(payload, 'name')) {
          const value = text(payload.name).trim()
          if (value) client.name = value
        }
        if (Object.prototype.hasOwnProperty.call(payload, 'phone')) {
          client.phone = text(payload.phone).trim()
        }
        if (Object.prototype.hasOwnProperty.call(payload, 'google_review_url')) {
          client.google_review_url = text(payload.google_review_url).trim()
        }
        if (Object.prototype.hasOwnProperty.call(payload, 'missed_call_template')) {
          client.missed_call_template =
            text(payload.missed_call_template).trim() || client.missed_call_template
        }
        if (Object.prototype.hasOwnProperty.call(payload, 'booking_slots')) {
          const raw = payload.booking_slots
          client.booking_slots = Array.isArray(raw)
            ? raw.map((item) => text(item).trim()).filter(Boolean)
            : text(raw)
                .split('\n')
                .map((item) => item.trim())
                .filter(Boolean)
        }
        if (Object.prototype.hasOwnProperty.call(payload, 'site_info')) {
          client.site_info = text(payload.site_info).trim()
        }
        client.updated_at = nowIso()
        return client
      }
      if (sub && client && !subId && method === 'DELETE') {
        addons.clients = addons.clients.filter((item) => item.id !== client.id)
        addons.bookings = addons.bookings.filter((item) => item.client_id !== client.id)
        addons.review_requests = addons.review_requests.filter(
          (item) => item.client_id !== client.id,
        )
        addons.social_posts = addons.social_posts.filter(
          (item) => item.client_id !== client.id,
        )
        voice.settings = voice.settings.filter((item) => item.client_id !== client.id)
        voice.calls = voice.calls.filter((item) => item.client_id !== client.id)
        return undefined
      }
      if (sub && client && subId === 'jobs-done' && method === 'POST') {
        const stamp = nowIso()
        const reviewUrl = client.google_review_url.trim()
        const phone = text(payload.customer_phone).trim()
        const customer = text(payload.customer_name).trim()
        const first = customer.split(' ')[0] || 'there'
        let status: AddonReviewRequest['status'] = 'queued'
        let error = 'SMS is not connected yet. This text waits in the queue.'
        const message = reviewUrl
          ? `Hi ${first}, thanks for choosing ${client.name}! Would you leave us a quick Google review? ${reviewUrl}`
          : ''
        if (!reviewUrl) {
          status = 'skipped'
          error = 'No Google review link is saved for this client.'
        } else if (!phone) {
          status = 'skipped'
          error = 'No customer phone number was given.'
        }
        const row: AddonReviewRequest = {
          id: nextStringId('addon-review'),
          client_id: client.id,
          user_id: state.user.id,
          customer_name: customer,
          customer_phone: phone,
          job_note: text(payload.job_note).trim(),
          message,
          google_review_url: reviewUrl,
          status,
          error,
          provider_message_id: '',
          created_at: stamp,
          updated_at: stamp,
          sent_at: null,
        }
        addons.review_requests.unshift(row)
        return row
      }
      if (
        sub &&
        client &&
        subId === 'social-posts' &&
        parts[5] === 'generate' &&
        method === 'POST'
      ) {
        const count = Math.max(1, Math.min(31, Math.round(numberValue(payload.post_count, 4))))
        const start = text(payload.start_date).trim() || todayKey()
        const baseDate = new Date(`${start}T10:00:00`)
        if (Number.isNaN(baseDate.getTime())) {
          fail('Use YYYY-MM-DD for the start date.')
        }
        const stamp = nowIso()
        const batchId = nextStringId('addon-batch')
        const createdPosts: AddonSocialPost[] = []
        for (let index = 0; index < count; index += 1) {
          const day = new Date(baseDate.getTime() + index * 2 * 86_400_000)
          const post: AddonSocialPost = {
            id: nextStringId('addon-post'),
            client_id: client.id,
            user_id: state.user.id,
            batch_id: batchId,
            post_date: dateKeyOf(day),
            platform: index % 2 === 0 ? 'Instagram' : 'Facebook',
            caption: `${client.name}: sample post idea ${index + 1} for this month.`,
            image_prompt: `Warm photo that fits ${client.name}`,
            image_asset_id: '',
            image_url: '',
            image_error: '',
            status: 'draft',
            created_at: stamp,
            updated_at: stamp,
          }
          addons.social_posts.push(post)
          createdPosts.push(post)
        }
        return { batch_id: batchId, posts: createdPosts }
      }
    }
    if (id === 'social-posts' && sub) {
      const post = addons.social_posts.find((item) => item.id === sub)
      if (!post) {
        notFound('social post')
      }
      if (!subId && method === 'PATCH') {
        if (Object.prototype.hasOwnProperty.call(payload, 'caption')) {
          post.caption = text(payload.caption).trim() || post.caption
        }
        if (Object.prototype.hasOwnProperty.call(payload, 'image_prompt')) {
          post.image_prompt = text(payload.image_prompt).trim()
        }
        if (Object.prototype.hasOwnProperty.call(payload, 'post_date')) {
          post.post_date = text(payload.post_date).trim() || post.post_date
        }
        post.updated_at = nowIso()
        return post
      }
      if (subId === 'approve' && method === 'POST') {
        post.status = 'scheduled'
        post.updated_at = nowIso()
        return post
      }
      if (subId === 'skip' && method === 'POST') {
        post.status = 'skipped'
        post.updated_at = nowIso()
        return post
      }
      if (subId === 'image' && method === 'POST') {
        post.image_error = 'Demo mode does not call the real image service.'
        post.updated_at = nowIso()
        return post
      }
    }
  }

  fail(`Demo mode does not include ${method} /${parts.join('/')}. Nothing was sent to a server.`)
}

function partnerView(partner: Partner): Partner {
  const interactions = state.interactions
    .filter((item) => item.partner_id === partner.id)
    .sort((a, b) => b.occurred_on.localeCompare(a.occurred_on))
  return {
    ...partner,
    interaction_count: interactions.length,
    last_interaction_on: interactions[0]?.occurred_on ?? null,
  }
}

async function demoRequest<T>(path: string, init?: RequestInit): Promise<T> {
  const method = (init?.method ?? 'GET').toUpperCase()
  const url = new URL(path, 'http://demo.invalid')
  const parts = url.pathname
    .split('/')
    .filter(Boolean)
    .map((part) => {
      try {
        return decodeURIComponent(part)
      } catch {
        return part
      }
    })
  let payload: Payload = {}
  if (init?.body !== undefined && init?.body !== null) {
    if (typeof FormData !== 'undefined' && init.body instanceof FormData) {
      const file = init.body.get('file')
      const fileLike = file && typeof file === 'object' ? (file as File) : null
      payload = {
        kind: String(init.body.get('kind') ?? ''),
        filename: fileLike?.name ?? 'upload',
        size_bytes: fileLike?.size ?? 0,
      }
    } else {
      try {
        payload = asRecord(JSON.parse(String(init.body)))
      } catch {
        fail('The demo received a request it could not read.')
      }
    }
  }
  const result = handle(method, parts, url.searchParams, payload)
  return clone(result) as T
}

export { demoRequest as demoTransport }
