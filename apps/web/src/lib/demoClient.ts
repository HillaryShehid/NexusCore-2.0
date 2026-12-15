// In-memory API for the public /demo route. It plugs into api.ts through
// setDemoTransport, so every page uses the same request() path and the same
// components as the real app. No handler calls fetch, reads a real token or
// reaches the backend; an unknown path throws instead of falling through.

import { ApiError, isDemoMode, setDemoTransport } from './api'
import type {
  AdminAccount,
  AdminConversation,
  AdminMessage,
  AppSpec,
  AuthSession,
  AuthUser,
  BuiltSite,
  BuiltSiteSummary,
  Business,
  CallRecord,
  ChatMessage,
  ChatReply,
  ChatSource,
  ClockInfo,
  Conversation,
  EmailItem,
  FinderGroup,
  FinderItem,
  FinderResult,
  Goal,
  LeaderboardData,
  LeaderboardPeriod,
  LeaderboardRow,
  LedgerEntry,
  Partner,
  PartnerDetail,
  PartnerInteraction,
  PaymentEntry,
  Reminder,
  ResearchNote,
  RouterApiKey,
  RouterComboStep,
  RouterCombos,
  RouterKey,
  RouterModelLists,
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
let installGuardAttached = false
let demoKeylessEnabled = new Set<string>(['pollinations'])
let demoCatalogLastChecked: string | null = null
const demoUsageReset = new Set<string>()
let demoEndpointKeys: RouterApiKey[] = seedDemoApiKeys()
let demoCustomCombos: Record<string, RouterComboStep[]> = {}
let demoRequests: RouterRequestLogRow[] = seedDemoRequests()

export function resetDemoState(): void {
  state = createDemoState()
  demoKeylessEnabled = new Set<string>(['pollinations'])
  demoCatalogLastChecked = null
  demoUsageReset.clear()
  demoEndpointKeys = seedDemoApiKeys()
  demoCustomCombos = {}
  demoRequests = seedDemoRequests()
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
      pick('Coding', 'OpenRouter · qwen/qwen3-coder:free'),
      pick('Website building', 'OpenRouter · qwen/qwen3-coder:free'),
      pick('Writing', 'Google Gemini · gemini-2.5-pro'),
      pick('Quick chat', 'Groq · llama-3.1-8b-instant'),
      pick('Research and long context', 'Google Gemini · gemini-2.5-pro'),
      pick('Reasoning and math', 'Google Gemini · gemini-2.5-pro'),
      pick('Vision', 'Google Gemini · gemini-2.5-flash'),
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
    id: 'groq',
    name: 'Groq',
    tier: 'free',
    tier_label: 'Free tier',
    keyless: false,
    key_url: 'https://console.groq.com/keys',
    good_for: 'Very fast open models and Whisper speech-to-text.',
    models: ['llama-3.3-70b-versatile', 'llama-3.1-8b-instant'],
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
    models: ['gpt-oss-120b', 'zai-glm-4.7'],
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
    models: ['gemini-2.5-flash', 'gemini-2.5-pro'],
    free_note: 'Free tier through Google AI Studio; daily and regional limits apply.',
    base_url: 'https://generativelanguage.googleapis.com/v1beta/openai',
  },
  {
    id: 'mistral',
    name: 'Mistral',
    tier: 'free',
    tier_label: 'Free tier',
    keyless: false,
    key_url: 'https://console.mistral.ai/api-keys',
    good_for: 'General chat, coding and vision with the Mistral API.',
    models: ['mistral-small-latest', 'mistral-large-latest'],
    free_note: 'Free Experiment tier: rate-limited access; limits can change.',
    base_url: 'https://api.mistral.ai/v1',
  },
  {
    id: 'openrouter',
    name: 'OpenRouter',
    tier: 'free',
    tier_label: 'Free tier',
    keyless: false,
    key_url: 'https://openrouter.ai/keys',
    good_for: 'One key for many models, including a rotating set of $0 :free models.',
    models: ['meta-llama/llama-3.3-70b-instruct:free', 'qwen/qwen3-coder:free'],
    free_note: 'Free models use the :free suffix with daily request limits.',
    base_url: 'https://openrouter.ai/api/v1',
  },
  {
    id: 'freellmapi',
    name: 'FreeLLMAPI',
    tier: 'free',
    tier_label: 'Free tier',
    keyless: false,
    key_url: 'https://freellmapi.ai/dashboard',
    good_for: 'Free access to GLM, Qwen and Kimi models through one OpenAI-compatible key.',
    models: ['glm-5.2', 'glm-5.1', 'glm-4.7', 'qwen3.8-max-preview', 'kimi-k3'],
    free_note: 'Free tier with one API key; per-minute and daily limits apply.',
    base_url: 'https://api.freellmapi.ai/v1',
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
    ['gemini', 'gemini-2.5-flash'],
    ['openrouter', 'meta-llama/llama-3.3-70b-instruct:free'],
  ],
  coding: [
    ['groq', 'llama-3.3-70b-versatile'],
    ['cerebras', 'gpt-oss-120b'],
    ['openrouter', 'qwen/qwen3-coder:free'],
  ],
  writing: [
    ['gemini', 'gemini-2.5-flash'],
    ['groq', 'llama-3.3-70b-versatile'],
    ['mistral', 'mistral-large-latest'],
  ],
  research: [
    ['gemini', 'gemini-2.5-flash'],
    ['openrouter', 'meta-llama/llama-3.3-70b-instruct:free'],
    ['mistral', 'mistral-large-latest'],
  ],
  reasoning: [
    ['gemini', 'gemini-2.5-pro'],
    ['groq', 'llama-3.3-70b-versatile'],
    ['openrouter', 'qwen/qwen3-coder:free'],
  ],
  vision: [
    ['gemini', 'gemini-2.5-flash'],
    ['mistral', 'mistral-small-latest'],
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

function demoCatalogProvider(seed: (typeof DEMO_CATALOG_PROVIDERS)[number]) {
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
  return {
    ...seed,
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
    source: 'curated',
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
    source_release_name: demoCatalogLastChecked ? 'OmniRoute v3.8.53' : null,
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
  const providers = DEMO_CATALOG_PROVIDERS.map(demoCatalogProvider)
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
    })
    const provider = demoCatalogProvider(seed)
    return {
      provider_id: seed.id,
      provider,
      worked: true,
      error: null,
      reply: 'OK',
      model: chosenModel,
      latency_ms: 240,
      tokens: 4,
      message: `Connected ${seed.name}. Test worked.`,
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

  const userMessage: ChatMessage = {
    id: userMessageId,
    role: 'user',
    content: text(payload.image) ? `${message}\n\n[image attached]` : message,
    source: null,
    created_at: createdAt,
  }
  const assistantMessage: ChatMessage = {
    id: assistantMessageId,
    role: 'assistant',
    content: reply,
    source: reminder ? 'reminder' : source,
    unread: false,
    reminder_due_at: reminder?.due_at ?? null,
    created_at: new Date(Date.now() + 5).toISOString(),
  }
  conversation.messages.push(userMessage, assistantMessage)
  conversation.updated_at = assistantMessage.created_at
  state.conversations.sort((a, b) => b.updated_at.localeCompare(a.updated_at))

  return {
    conversation_id: conversation.id,
    reply,
    source: assistantMessage.source as ChatSource,
    created_at: assistantMessage.created_at,
    user_message_id: userMessageId,
    assistant_message_id: assistantMessageId,
    reminder,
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

// ---------------------------------------------------------------- request router

function handle(method: string, parts: string[], query: URLSearchParams, payload: Payload): unknown {
  if (parts[0] !== 'api') {
    fail(`Demo mode does not handle ${method} /${parts.join('/')}. Nothing was sent to a server.`)
  }
  const resource = parts[1]
  const id = parts[2]
  const sub = parts[3]
  const subId = parts[4]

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
  }

  if (resource === 'health' && method === 'GET') {
    return {
      status: 'ok',
      database: { backend: 'local', connected: true, detail: 'Bundled sample data' },
      accounts: 6,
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

  if (resource === 'memories') {
    if (!id && method === 'GET') {
      return [...state.memories].sort((a, b) => a.id - b.id)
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

  if (resource === 'admin') {
    if (id === 'accounts' && !sub && method === 'GET') {
      return [mayaAdminAccount(), ...state.adminExtras.map((item) => item.account)]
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

  if (resource === 'business') {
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
      published: site.published,
      slug: site.slug,
      published_at: site.published_at,
      created_at: site.created_at,
      updated_at: site.updated_at,
    })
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
      const stamp = nowIso()
      const site: BuiltSite = {
        id: nextStringId('built'),
        title: demoBuiltSiteTitle(prompt, preset),
        prompt,
        html: demoBuiltSiteHtml(prompt, preset),
        model: 'nexus-demo',
        provider: 'demo',
        status: 'ready',
        error: null,
        published: false,
        slug: null,
        published_at: null,
        created_at: stamp,
        updated_at: stamp,
      }
      state.builtSites.unshift(site)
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
      if (sub && method === 'POST') {
        if (sub === 'duplicate') {
          const stamp = nowIso()
          const copy: BuiltSite = {
            ...clone(site),
            id: nextStringId('built'),
            title: `${site.title} copy`.slice(0, 120),
            published: false,
            slug: null,
            published_at: null,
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
          if (!site.slug) {
            site.slug = `site-demo-${state.builtSites.indexOf(site) + 1}`
          }
          site.published = true
          site.published_at = site.published_at ?? nowIso()
          site.updated_at = nowIso()
          return site
        }
        if (sub === 'unpublish') {
          site.published = false
          site.published_at = null
          site.updated_at = nowIso()
          return site
        }
        if (sub === 'revise') {
          if (site.status !== 'ready') {
            fail('This build failed. Build the site again instead.')
          }
          const mode = text(payload.mode)
          if (mode === 'different') {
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
        url: 'https://nexus-route.onrender.com',
        gateway_url: 'https://nexus-route.onrender.com/v1',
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
        url: 'https://nexus-route.onrender.com/api/auth/nexus-exchange?token=demo',
        expires_in: 300,
      }
    }
    if (id === 'omniroute' && sub === 'migrate' && method === 'POST') {
      return {
        migrated: 3,
        skipped: 0,
        failed: 0,
        results: [
          { source: 'OpenRouter free', status: 'migrated', detail: 'Added to NexusRoute' },
          { source: 'Pollinations (keyless)', status: 'migrated', detail: 'Added to NexusRoute' },
          { source: 'Google Gemini', status: 'migrated', detail: 'Added to NexusRoute' },
        ],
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
    if (id === 'models' && method === 'GET') {
      return routerModelLists()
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
      if (models.length === 0) {
        fail('Add at least one model name, separated by commas.')
      }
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
        models,
        selected_model: models[0],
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
        return testResultFor(provider.label, provider.label, 'custom', chosen, 360, 'Sample reply from the custom provider.')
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
    try {
      payload = asRecord(JSON.parse(String(init.body)))
    } catch {
      fail('The demo received a request it could not read.')
    }
  }
  const result = handle(method, parts, url.searchParams, payload)
  return clone(result) as T
}

export { demoRequest as demoTransport }
