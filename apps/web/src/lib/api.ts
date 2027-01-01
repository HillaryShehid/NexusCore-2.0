import { RAILWAY_BACKEND_URL } from './backendConfig'
import { isLiteModeEffective } from './liteMode'
import {
  reportOrbBackendReachable,
  reportOrbBackendUnreachable,
} from './orbState'
import type { NairRouting } from './nair'
import { readStored, setStorageScope, writeStored } from './storage'

export type ChatRole = 'user' | 'assistant'
export type ChatSource = 'mock' | 'model' | 'reminder' | 'local'

export type ChatMessage = {
  id: number
  role: ChatRole
  content: string
  source: string | null
  unread?: boolean
  paste_id?: string | null
  document?: ChatDocumentInfo | null
  reminder_due_at?: string | null
  created_at: string
  /** NAIR routing result, when this reply came from a real model call. */
  nair?: NairRouting | null
}

export type Conversation = {
  id: string
  title: string
  created_at: string
  updated_at: string
  messages: ChatMessage[]
}

export type ConversationSummary = {
  id: string
  title: string
  created_at: string
  updated_at: string
  message_count: number
}

export type Reminder = {
  id: number
  conversation_id: string
  text: string
  due_at: string
  timezone: string
  created_at: string
}

export type ChatCompression = {
  level?: string | null
  mode?: string | null
  before_tokens?: number
  after_tokens?: number
  saved_tokens?: number
  saved_percent?: number
  applied?: boolean
  fallback?: boolean
}

export type ChatReply = {
  conversation_id: string
  reply: string
  source: ChatSource
  created_at: string
  user_message_id?: number | null
  assistant_message_id?: number | null
  user_content?: string | null
  user_paste_id?: string | null
  paste_warning?: string | null
  document?: ChatDocumentInfo | null
  reminder?: Reminder | null
  routing?: NairRouting | null
  compression?: ChatCompression | null
  cost?: MoneyCost | null
}

export type ChatDocumentInfo = {
  id?: string | null
  name: string
  kind: string
  size_bytes: number
  status: 'ready' | 'failed' | string
  error: string
  count?: number | null
  count_unit?: string
  pages?: number | null
  rows?: number | null
}

export type MoneyCost = {
  kind: string
  label: string
  outcome: string
  free: boolean
  estimate_cents: number
  actual_cents: number | null
  cost_cents: number
  line: string | null
  question: string | null
  job_id: number | null
  monthly_limit_cents: number
  job_limit_cents: number
  remaining_cents: number
  service: string
}

export type MoneyJob = {
  id: number
  kind: string
  label: string
  estimate_cents: number
  actual_cents: number | null
  cost_cents: number
  service: string
  status: string
  failed: boolean
  error: string
  day: string
  started_at: string
  finished_at: string
  created_at: string
}

export type AdminMoneyState = {
  month: string
  monthly_limit_cents: number
  job_limit_cents: number
  spent_cents: number
  left_cents: number
  free_only?: boolean
  jobs: MoneyJob[]
}

export type MoneyLimitsInput = {
  monthly_limit_cents?: number
  job_limit_cents?: number
  free_only?: boolean
}

export type RecoveryStatus = { has_code: boolean }
export type RecoveryCode = { code: string; message: string }

export type BackupRestoreResult = {
  account_id: string
  restored_at: string
  replaced_existing: boolean
  counts: Record<string, number>
  message: string
}

export type WatchKind = 'page' | 'repo' | 'mailbox'
export type WatchInterval = '15m' | '1h' | 'daily'

export type WatchItem = {
  id: number
  kind: WatchKind
  name: string
  value: string
  interval: WatchInterval
  enabled: boolean
  paused: boolean
  baseline_set: boolean
  last_checked_at: string
  last_changed_at: string
  last_change_text: string
  last_error: string
  failure_count: number
  created_at: string
  updated_at: string
}

export type WatchInput = {
  kind: WatchKind
  value: string
  name?: string
  interval: WatchInterval
}

export type Memory = {
  id: number
  fact: string
  created_at: string
  updated_at: string
}

export type MemorySettings = {
  personal_enabled: boolean
  global_enabled: boolean
  enabled: boolean
}

export type MemoryPersonCount = {
  id: string
  label: string
  memories: number
}

export type AdminMemoryState = {
  enabled: boolean
  people: MemoryPersonCount[]
}

export type Greeting = {
  text: string
  reason: string
}

export type PushConfig = {
  enabled: boolean
  public_key: string | null
}

export type PushSubscriptionPayload = {
  endpoint: string
  keys: { p256dh: string; auth: string }
}

export type RoutingMode = 'task' | 'priority' | 'cheapest' | 'round_robin' | 'fast' | 'smart'
export type KeyStatus = 'active' | 'cooldown' | 'invalid' | 'untested'

export type RouterKey = {
  id: string
  label: string
  provider: string
  provider_name: string
  masked_key: string
  status: KeyStatus
  cooldown_remaining: number
  requests: number
  tokens: number
  last_latency_ms: number
  last_error: string | null
  read_only: boolean
  custom?: boolean
  base_url?: string | null
  models?: string[]
  model_count?: number
  models_known?: boolean
  models_source?: string | null
  models_error?: string | null
  selected_model?: string
  primary?: boolean
  verified?: boolean
  unreachable_reason?: string | null
  usage?: RouterProviderUsage | null
}

export type RouterProvider = {
  id: string
  name: string
  custom?: boolean
  models?: string[]
}

export type CallOutcome =
  | 'connected'
  | 'no_answer'
  | 'callback'
  | 'interested'
  | 'not_interested'

export type Business = {
  id: string
  name: string
  phone: string | null
  category: string | null
  website: string | null
  status: string
  created_at: string
  updated_at: string
  call_count: number
  last_call_at: string | null
  last_outcome: string | null
}

export type CallRecord = {
  id: number
  business_id: string
  business_name: string
  caller: string
  outcome: CallOutcome
  notes: string | null
  follow_up: string | null
  created_at: string
}

export type FollowUp = {
  business_id: string
  business_name: string
  caller: string
  outcome: CallOutcome
  follow_up: string
}

export type CallSummary = {
  calls_today: number
  follow_ups_due: number
  interested: number
  no_answer: number
  total_calls: number
  total_businesses: number
}

export type TourStatus = 'not_started' | 'in_progress' | 'done'
export type AccountRole = 'builder' | 'caller' | 'both'

export type AuthUser = {
  id: string
  email: string | null
  display_name: string
  picture?: string
  personality?: string
  local: boolean
  is_admin: boolean
  tour_status?: TourStatus
  tour_step?: number
  timezone?: string
  role?: AccountRole | ''
  role_prompted?: boolean
}

export type ClockInfo = {
  now: string
  timezone: string
  date_line: string
}

export type ToolRun = {
  id: number
  conversation_id: string | null
  tool: string
  query: string
  status: string
  detail: string
  result_count: number
  duration_ms: number
  created_at: string
}

export type AdminAccount = {
  id: string
  name: string
  email: string | null
  created_at: string
  conversations: number
  messages: number
  reminders: number
  memories: number
}

export type BackendDeployState = {
  saved: boolean
  hint: string | null
  saved_at: string | null
  last_asked_at: string | null
  cooldown_remaining_seconds: number
}

export type BackendRedeployResult = {
  ok: boolean
  message: string
}

export type AdminConversation = {
  id: string
  title: string
  created_at: string
  message_count: number
}

export type AdminMessage = {
  id: number
  role: ChatRole
  content: string
  created_at: string
}

export type FixProposalRisk = 'low' | 'medium' | 'high'
export type FixProposalStatus = 'pending' | 'approved' | 'rejected'

export type FixProposal = {
  id: string
  title: string
  reason: string
  exact_change: string
  risk: FixProposalRisk
  status: FixProposalStatus
  decision_note: string
  decided_by: string | null
  decided_at: string | null
  created_at: string
  updated_at: string
  execution_mode?: 'manual'
}

export type AuthSession = {
  auth_required: boolean
  local: boolean
  setup_required: boolean
  user: AuthUser | null
  token?: string | null
}

export type ThreadKind = 'direct' | 'shared'

export type ThreadMember = {
  id: string
  display_name: string
  email?: string | null
  role?: 'owner' | 'member'
  joined_at?: string
}

export type ThreadMessage = {
  id: number
  author_id: string
  author_name: string
  body: string
  created_at: string
}

export type ThreadSummary = {
  id: string
  name: string
  kind: ThreadKind
  created_by: string
  created_at: string
  updated_at: string
  members: ThreadMember[]
  message_count: number
  unread_count: number
  is_member: boolean
  last_message: ThreadMessage | null
}

export type ThreadDetail = ThreadSummary & {
  messages: ThreadMessage[]
}

export type LeaderboardPeriod = 'daily' | 'weekly' | 'monthly' | 'all'

export type LeaderboardRow = {
  user_id: string
  display_name: string
  chat_messages: number
  team_messages: number
  chats: number
  reminders: number
  total: number
}

export type LeaderboardTotals = {
  chat_messages: number
  team_messages: number
  chats: number
  reminders: number
  total: number
  accounts: number
}

export type LeaderboardData = {
  period: LeaderboardPeriod
  window_label: string
  window_start: string | null
  window_end: string
  rows: LeaderboardRow[]
  totals: LeaderboardTotals
}

export type HealthStatus = {
  status: 'ok' | 'degraded'
  database: {
    backend: 'local' | 'turso'
    connected: boolean
    detail?: string
  }
  accounts: number | null
}

export type ModelStatus = {
  model_connected: boolean
  source: 'key_pool' | 'gateway' | 'none'
  gateway_configured: boolean
  active_keys: number
  total_keys: number
  last_provider: string | null
}

export type RouterKeylessTier = {
  provider: string
  name: string
  model: string
  model_count?: number
  models_known?: boolean
}

export type RouterCatalogSummary = {
  synced_at: string | null
  openrouter_free: number
  providers: number
}

export type RouterGrabCapturedKey = {
  provider: string
  name: string
  masked_key: string
}

export type RouterGrabState = {
  started: boolean
  finished: boolean
  seconds: number
  captured: number
  captured_keys?: RouterGrabCapturedKey[]
  errors: string[]
  portals_opened?: boolean | null
}

export type RoutingStrategyOption = {
  id: RoutingMode
  label: string
  detail: string
}

export type RoutingTaskPick = {
  id: string
  label: string
  detail: string
  provider: string | null
  provider_name: string | null
  model: string | null
  summary: string
}

export type RouterProviderHealth = {
  state: string
  label: string
  detail: string | null
  cooldown_remaining: number
  successes: number
  failures: number
  timeouts: number
  rate_limits: number
  consecutive_failures: number
  last_success_at: string | null
  last_failure_at: string | null
  last_timeout_at: string | null
  last_rate_limit_at: string | null
  last_error: string | null
  last_latency_ms: number
}

export type RoutingOverview = {
  strategy: string
  strategy_label: string
  strategies: RoutingStrategyOption[]
  tasks: RoutingTaskPick[]
  provider_health: Record<string, RouterProviderHealth>
}

export type RouterFreeLimits = {
  requests_per_minute: number | null
  requests_per_day: number | null
  tokens_per_day: number | null
}

export type RouterUsageLimitLine = {
  kind: string
  label: string
  used: number
  limit: number
  percent: number | null
}

export type RouterProviderUsage = {
  day: string | null
  requests: number
  requests_last_minute: number
  tokens_in: number
  tokens_out: number
  tokens_total: number
  limits: RouterFreeLimits
  published: boolean
  limit_lines: RouterUsageLimitLine[]
  limit_percent: number
  near_limit: boolean
  headline: string
}

export type CompressionModeSummary = {
  requests: number
  tokens_before: number
  tokens_after: number
  saved_tokens: number
  saved_percent: number
}

export type CompressionSummary = {
  week_start: string | null
  week_end: string | null
  requests: number
  tokens_before: number
  tokens_after: number
  saved_tokens: number
  saved_percent: number
  sentence: string
  modes: Record<string, CompressionModeSummary>
}

export type ModelCheckStatus = 'answered' | 'failed' | 'not_tested'

export type ModelScoreboardSummary = {
  models_total: number
  models_answered: number
  models_failed: number
  models_not_tested: number
}

export type ModelScoreboardProvider = {
  id: string
  name: string
}

export type ModelScoreboardModel = {
  provider: string
  provider_name: string
  model: string
  status: ModelCheckStatus
  reason: string | null
  latency_ms: number
  checked_at: string
  answered_count: number
  checks_count: number
  recent: ModelCheckStatus[]
  trend: 'up' | 'down' | 'steady'
}

export type ModelCheckJob = {
  running: boolean
  blocked?: boolean
  cooldown_remaining?: number
  provider: string | null
  done: number
  total: number
  current: string
  started_at: string
  finished_at: string | null
  error: string | null
  summary: ModelScoreboardSummary | null
  run_id?: string | null
}

export type ModelCheckKeyRow = {
  key_id: string
  key_label: string
  provider: string
  provider_name: string
  key_kind: 'key' | 'keyless'
  status: string
  models_unknown: boolean
  models_error: string | null
  models_listed: string[]
  answered: string[]
  failed: { model: string; reason: string | null }[]
  skipped: { model: string; reason: string | null }[]
}

export type ModelScoreboard = {
  generated_at: string | null
  run_id?: string | null
  summary: ModelScoreboardSummary
  keys_saved?: number
  keys_active?: number
  keys_answered?: number
  keyless_routes_total?: number
  keyless_routes_answered?: number
  models_unknown?: number
  providers: ModelScoreboardProvider[]
  keys?: ModelCheckKeyRow[]
  models: ModelScoreboardModel[]
  job: ModelCheckJob | null
}

export type RouterStats = {
  mode: RoutingMode
  routing?: RoutingOverview | null
  usage_day?: string | null
  compression?: CompressionSummary | null
  last_provider: string | null
  total_keys: number
  active_keys: number
  total_models?: number
  unknown_model_keys?: number
  total_requests: number
  total_tokens: number
  keys: RouterKey[]
  providers: RouterProvider[]
  custom_providers?: RouterKey[]
  keyless?: RouterKeylessTier[]
  catalog?: RouterCatalogSummary | null
  grab?: RouterGrabState | null
  model_check?: ModelScoreboard | null
}

export type RouterModelRow = {
  id: string
  name: string
  provider: string
  provider_name: string
  free: boolean
  context_length: number | null
  vision: boolean
  note: string | null
}

export type RouterKeylessModels = {
  provider: string
  provider_name: string
  state: 'ready' | 'off'
  models: RouterModelRow[]
}

export type RouterOpenRouterModels = {
  count: number
  synced_at: string | null
  source: string | null
  models: RouterModelRow[]
}

export type RouterGrabPortal = {
  provider: string
  name: string
  url: string
  automatic: boolean
}

export type RouterGrabLastResult = {
  finished: boolean
  seconds: number
  captured: number
  captured_keys: RouterGrabCapturedKey[]
  portals_opened: boolean | null
  errors: string[]
}

export type RouterGrabberModels = {
  state: 'idle' | 'watching' | 'finished'
  watching_for: RouterGrabPortal[]
  last_result: RouterGrabLastResult | null
}

export type RouterModelLists = {
  keyless: RouterKeylessModels
  openrouter: RouterOpenRouterModels | null
  grab: RouterGrabberModels
}

export type KeyGrabStart = { started: boolean; seconds: number; message: string }

export type RouterTestResult = {
  reply: string
  provider: string
  provider_name: string
  key_label: string
  model: string
  mode: string
  latency_ms: number
  tokens: number
  model_count?: number
}

export type CatalogProviderState = 'connected' | 'not_connected' | 'testing' | 'error'
export type CatalogProviderTier = 'keyless' | 'free' | 'paid'

export type RouterCatalogProviderKey = {
  id: string
  label: string
  provider: string
  provider_name: string
  masked_key: string
  status: KeyStatus
  cooldown_remaining: number
  requests: number
  tokens: number
  last_latency_ms: number
  last_error: string | null
}

export type RouterCatalogProvider = {
  id: string
  name: string
  tier: CatalogProviderTier
  tier_label: string
  keyless: boolean
  key_url: string | null
  good_for: string
  models: string[]
  model_count?: number
  live_model_count?: number
  custom_models?: string[]
  base_url?: string
  base_url_editable?: boolean
  base_url_note?: string
  allow_custom_models?: boolean
  free_note: string
  state: CatalogProviderState
  working: boolean
  masked_key: string | null
  connected_keys: number
  keys?: RouterCatalogProviderKey[]
  last_error: string | null
  source: string
  limits?: RouterFreeLimits
  usage?: RouterProviderUsage | null
  health?: RouterProviderHealth | null
}

export type RouterApiKey = {
  id: string
  name: string
  masked_key: string
  rate_limit_per_minute: number
  requests: number
  created_at: string
  last_used_at: string | null
}

export type RouterApiKeyCreated = RouterApiKey & { key: string }

export type RouterRequestLogRow = {
  id: number
  request_id: string
  created_at: string
  source: string
  task: string
  provider: string
  provider_name: string
  model: string
  tokens_in: number
  tokens_out: number
  latency_ms: number
  compressed_percent: number
  status: 'success' | 'error'
  fallback_step: number
  error: string | null
  stream: boolean
}

export type RouterRequestProviderStats = {
  provider: string
  provider_name: string
  requests: number
  success_rate: number
  avg_latency_ms: number
  tokens_in: number
  tokens_out: number
}

export type RouterRequestStats = {
  requests: number
  successes: number
  errors: number
  success_rate: number
  avg_latency_ms: number
  tokens_in: number
  tokens_out: number
  compression_requests: number
  tokens_before: number
  tokens_saved: number
  compression_percent: number
  providers: RouterRequestProviderStats[]
}

export type RouterRequests = {
  items: RouterRequestLogRow[]
  total: number
  limit: number
  filters: {
    providers: Array<{ id: string; name: string }>
    statuses: string[]
  }
  stats: RouterRequestStats
}

export type RouterComboStep = {
  provider: string
  provider_name?: string
  model: string
  connected?: boolean
  available?: boolean
}

export type RouterTaskCombo = {
  id: string
  label: string
  detail: string
  customized: boolean
  chain: RouterComboStep[]
  default_chain: RouterComboStep[]
}

export type RouterCombos = {
  tasks: RouterTaskCombo[]
  options: RouterComboStep[]
}

export type RouterCatalogGroup = {
  id: CatalogProviderTier
  title: string
  providers: RouterCatalogProvider[]
}

export type OmniRoutePendingUpdate = {
  id: string
  name: string
  kind: string
  summary: string
  current: Record<string, unknown> | null
  candidate: Record<string, unknown>
  applyable: boolean
}

export type OmniRouteSyncState = {
  last_checked_at: string | null
  source_commit: string | null
  source_tag: string | null
  source_release_name: string | null
  source_repo: string
  source_repo_url: string
  pending: OmniRoutePendingUpdate[]
  pending_count: number
  applyable_count: number
  applied: Array<Record<string, unknown>>
  applied_count: number
  applied_now?: Array<Record<string, unknown>>
  skipped?: Array<Record<string, unknown>>
  errors: string[]
  files: string[]
  docs: Record<string, unknown>
}

export type RouterProviderCatalog = {
  groups: RouterCatalogGroup[]
  providers: RouterCatalogProvider[]
  counts: Record<string, number>
  routing?: RoutingOverview
  usage_day?: string | null
  compression?: CompressionSummary | null
  sync: OmniRouteSyncState
  nexusroute?: {
    pulled_at: string | null
    combos: Array<{ id: string; name: string; models: string[]; strategy: string }>
    imported: number
  }
  notice: string
  rule: string
  source: Record<string, unknown>
  can_manage?: boolean
}

export type RouterCatalogAction = {
  provider_id: string
  provider: RouterCatalogProvider
  worked: boolean
  error: string | null
  reply: string | null
  model: string | null
  model_count?: number
  live_model_count?: number
  latency_ms: number
  tokens: number
  message: string
}

export type LinkAllStepStatus = 'linked' | 'needs_key' | 'skipped' | 'error'
export type LinkAllMethod = 'oauth' | 'key_page'

export type LinkAllStep = {
  id: string
  name: string
  method: LinkAllMethod
  status: LinkAllStepStatus
  key_url: string
  description: string
  message: string
  masked_key: string | null
  connected_keys: number
  last_error: string | null
}

export type LinkAllCounts = {
  linked: number
  needs_key: number
  skipped: number
  error: number
}

export type LinkAllOAuthInfo = {
  ready: boolean
  callback_path?: string
  callback_url?: string
  note?: string
}

export type LinkAllStatus = {
  steps: LinkAllStep[]
  counts: LinkAllCounts
  total: number
  oauth: Record<string, LinkAllOAuthInfo>
}

export type LinkAllKeyResult = {
  action: RouterCatalogAction
  link_all: LinkAllStatus
}

export type RouterCatalogModelResult = {
  provider_id: string
  provider: RouterCatalogProvider
  model: string
  model_count: number
  message: string
}

export type RouterPickerModel = {
  id: string
  provider: string
  provider_name: string
  label: string
  free: boolean
  keyless: boolean
}

export type RouterPickerProvider = {
  id: string
  name: string
  keyless: boolean
  connected: boolean
  model_count: number
  models: RouterPickerModel[]
}

export type RouterPicker = {
  providers: RouterPickerProvider[]
  models: RouterPickerModel[]
  total_models: number
}

export type RouterCatalogRemove = {
  provider_id: string
  provider: RouterCatalogProvider
  removed_keys: number
  disabled_keyless: boolean
  message: string
}

export type LedgerKind = 'revenue' | 'cost'

export type LedgerEntry = {
  id: string
  entry_date: string
  label: string
  amount_cents: number
  kind: LedgerKind
  note: string | null
  created_at: string
  updated_at: string
}

export type LedgerMonth = {
  month: string
  revenue_cents: number
  cost_cents: number
  net_cents: number
  entry_count: number
}

export type LedgerSummary = {
  current_month: string
  current: LedgerMonth
  months: LedgerMonth[]
}

export type LedgerEntryInput = {
  entry_date: string
  label: string
  amount_cents: number
  kind: LedgerKind
  note?: string | null
}

export type PaymentDirection = 'in' | 'out'
export type PaymentStatus = 'pending' | 'paid' | 'failed'

export type PaymentEntry = {
  id: string
  entry_date: string
  counterparty: string
  direction: PaymentDirection
  amount_cents: number
  currency: string
  status: PaymentStatus
  created_at: string
  updated_at: string
}

export type PaymentMonthTotal = {
  currency: string
  in_cents: number
  out_cents: number
  net_cents: number
  count: number
}

export type PaymentSummary = {
  current_month: string
  totals: PaymentMonthTotal[]
}

export type PaymentInput = {
  entry_date: string
  counterparty: string
  direction: PaymentDirection
  amount_cents: number
  currency: string
  status: PaymentStatus
}

export type AppSpecPlan = {
  pages: string[]
  data: string[]
  steps: string[]
}

export type AppSpecStatus = 'draft' | 'ready' | 'archived'

export type AppSpec = {
  id: string
  title: string
  prompt: string
  plan: AppSpecPlan
  status: AppSpecStatus
  created_at: string
  updated_at: string
}

export type ResearchSource = { title: string; url: string }

export type ResearchNote = {
  id: string
  question: string
  answer: string
  sources: ResearchSource[]
  created_at: string
  updated_at: string
}

export type PersonalNote = {
  id: string
  title: string
  body: string
  created_at: string
  updated_at: string
}

export type Goal = {
  id: string
  title: string
  target_date: string | null
  done: boolean
  created_at: string
  updated_at: string
}

export type PartnerStatus = 'active' | 'paused' | 'ended'

export type Partner = {
  id: string
  name: string
  role: string
  contact: string
  status: PartnerStatus
  stage?: string
  email?: string
  city?: string
  lead_id?: string | null
  last_contact_at?: string | null
  sent_summary?: string
  built_site_id?: string | null
  built_site_url?: string
  interaction_count: number
  last_interaction_on: string | null
  created_at: string
  updated_at: string
}

export type PipelineSettings = {
  paused: boolean
  sending_paused: boolean
  daily_send_cap: number
}

export type PipelineJob = {
  id: string
  job_type: string
  title: string
  status: string
  summary: string
  detail: Record<string, unknown>
  lead_id: string | null
  error: string
  created_at: string
  finished_at: string
}

export type PartnerInteraction = {
  id: string
  partner_id: string
  occurred_on: string
  summary: string
  created_at: string
}

export type PartnerDetail = Partner & { interactions: PartnerInteraction[] }

export type PartnerInput = {
  name: string
  role: string
  contact: string
  status: PartnerStatus
}

export type WebsiteStatus = 'not_checked' | 'up' | 'down'

export type Website = {
  id: string
  name: string
  url: string
  status: WebsiteStatus
  status_code: number | null
  last_checked_at: string | null
  last_error: string | null
  created_at: string
  updated_at: string
}

export type FinderResultType =
  | 'conversation'
  | 'note'
  | 'goal'
  | 'spec'
  | 'research'
  | 'payment'

export type FinderItem = {
  id: string
  title: string
  detail: string
  path: string
}

export type FinderGroup = {
  type: FinderResultType
  label: string
  items: FinderItem[]
}

export type FinderResult = {
  query: string
  groups: FinderGroup[]
}

// Dev and tests stay same-origin so the Vite proxy works. A production build
// always carries VITE_API_BASE_URL (validated in vite.config.ts to Railway or
// the Tailscale link, or empty for a same-origin build behind Caddy). If the
// value is somehow missing from a build, fall back to Railway, never Render.
export function apiBaseUrl(): string {
  const value = import.meta.env.VITE_API_BASE_URL
  const trimmed =
    typeof value === 'string' ? value.trim().replace(/\/+$/, '') : ''
  if (trimmed === 'same-origin' || trimmed === '/') return ''
  if (trimmed) return trimmed
  if (
    import.meta.env.PROD &&
    import.meta.env.VITE_API_BASE_SAME_ORIGIN !== 'true'
  ) {
    return RAILWAY_BACKEND_URL
  }
  return ''
}

export function apiUrl(path: string): string {
  return `${apiBaseUrl()}${path}`
}

const OAUTH_TOKEN_HASH_KEY = 'nexus_oauth_token'

/** Read the session token handed back from Google sign-in and clean the URL. */
export function consumeOAuthHandoff(): void {
  if (typeof window === 'undefined') return
  const raw = window.location.hash.replace(/^#/, '')
  if (!raw || !raw.includes(OAUTH_TOKEN_HASH_KEY)) return
  const params = new URLSearchParams(raw)
  const token = params.get(OAUTH_TOKEN_HASH_KEY)
  if (token) storeAuthToken(token)
  params.delete(OAUTH_TOKEN_HASH_KEY)
  const rest = params.toString()
  window.history.replaceState(
    window.history.state,
    '',
    `${window.location.pathname}${window.location.search}${rest ? `#${rest}` : ''}`,
  )
}

/** The backend Google sign-in start URL, returning to this site afterward. */
export function googleSignInUrl(returnTo?: string): string {
  const origin =
    returnTo ?? (typeof window !== 'undefined' ? window.location.origin : '')
  const base = apiUrl('/api/auth/google/start')
  return origin ? `${base}?return_to=${encodeURIComponent(origin)}` : base
}

export class ApiError extends Error {
  retryAfter?: number
  conversationId?: string
  code?: string
  cost?: MoneyCost | null

  constructor(
    message: string,
    details: {
      retryAfter?: number
      conversationId?: string
      code?: string
      cost?: MoneyCost | null
    } = {},
  ) {
    super(message)
    this.name = 'ApiError'
    this.retryAfter = details.retryAfter
    this.conversationId = details.conversationId
    this.code = details.code
    this.cost = details.cost ?? null
  }
}

type ErrorDetails = {
  message: string
  retryAfter?: number
  conversationId?: string
  code?: string
  cost?: MoneyCost | null
}

async function readError(response: Response): Promise<ErrorDetails> {
  try {
    const body: unknown = await response.json()
    const detail = (body as { detail?: unknown })?.detail
    if (typeof detail === 'string') {
      return { message: detail }
    }
    if (detail !== null && typeof detail === 'object' && !Array.isArray(detail)) {
      const value = detail as {
        message?: unknown
        retry_after?: unknown
        conversation_id?: unknown
        code?: unknown
        cost?: unknown
      }
      return {
        message:
          typeof value.message === 'string' ? value.message : 'The request was rejected.',
        retryAfter: typeof value.retry_after === 'number' ? value.retry_after : undefined,
        conversationId:
          typeof value.conversation_id === 'string' ? value.conversation_id : undefined,
        code: typeof value.code === 'string' ? value.code : undefined,
        cost:
          value.cost !== null && typeof value.cost === 'object' && !Array.isArray(value.cost)
            ? (value.cost as MoneyCost)
            : null,
      }
    }
    if (Array.isArray(detail) && detail.length > 0) {
      const first = detail[0] as { msg?: string }
      return { message: first.msg ?? 'The request was rejected.' }
    }
  } catch {
    // The error body was not JSON; fall through to the status message.
  }
  return {
    message: `The backend returned ${response.status} ${response.statusText}.`.trim(),
  }
}

// A free host sleeps when idle and wakes on the next request. The first
// request can fail with a gateway error or a network error while it wakes.
// Retry briefly before showing an error to the user.
const COLD_START_RETRY_STATUSES = new Set([502, 503, 504])
export const COLD_START_RETRY_BASE_MS = 1200
export const COLD_START_RETRY_CAP_MS = 8000
export const LITE_RETRY_BASE_MS = 800
export const LITE_RETRY_CAP_MS = 4000
export const COLD_START_MAX_RETRIES = 3
export const LITE_MAX_RETRIES = 1

/** Exponential backoff with a hard cap so a 502 or timeout never spins. */
export function retryBackoffMs(
  attempt: number,
  options: { lite?: boolean; baseMs?: number; capMs?: number } = {},
): number {
  const lite = options.lite ?? isLiteModeEffective()
  const base = options.baseMs ?? (lite ? LITE_RETRY_BASE_MS : COLD_START_RETRY_BASE_MS)
  const cap = options.capMs ?? (lite ? LITE_RETRY_CAP_MS : COLD_START_RETRY_CAP_MS)
  const safeAttempt = Math.max(0, Math.floor(attempt))
  return Math.min(cap, Math.round(base * 2 ** safeAttempt))
}

function coldStartWait(ms: number): Promise<void> {
  if (ms <= 0 || import.meta.env.MODE === 'test') return Promise.resolve()
  return new Promise((resolve) => setTimeout(resolve, ms))
}

const AUTH_TOKEN_KEY = 'nexuscore.auth_token'

/** The bearer token is the primary session path; the cookie is a fallback. */
export function readAuthToken(): string | null {
  return readStored(AUTH_TOKEN_KEY)
}

export function clearAuthToken(): void {
  writeStored(AUTH_TOKEN_KEY, null)
}

function storeAuthToken(token: string): void {
  writeStored(AUTH_TOKEN_KEY, token)
}

type RequestOptions = {
  // A wrong password must not erase a token that is already signed in.
  keepTokenOn401?: boolean
  // Abort one attempt after this many milliseconds.
  timeoutMs?: number
  // Total automatic retries for this call. When set, the cold-start policy
  // is replaced by this count and retryDelayMs.
  retries?: number
  retryDelayMs?: number
}

/** The public /demo route swaps this transport in behind request(). */
export const DEMO_PATH = '/demo'

export type DemoTransport = <T>(path: string, init?: RequestInit) => Promise<T>

let demoTransport: DemoTransport | null = null

export function setDemoTransport(transport: DemoTransport | null): void {
  demoTransport = transport
}

export function isDemoMode(): boolean {
  return demoTransport !== null
}

/** True on /demo and any path under it, even before the demo chunk loads. */
export function isDemoPath(pathname?: string): boolean {
  const path =
    pathname ?? (typeof window !== 'undefined' ? window.location.pathname : '')
  return path === DEMO_PATH || path.startsWith(`${DEMO_PATH}/`)
}

/** Leave the demo transport and its storage namespace behind. */
export function leaveDemoMode(): void {
  demoTransport = null
  setStorageScope(null)
}

async function request<T>(
  path: string,
  init?: RequestInit,
  options: RequestOptions = {},
): Promise<T> {
  // Demo mode answers every API path in memory and never falls through to fetch.
  if (demoTransport) {
    return demoTransport<T>(path, init)
  }

  const headers = new Headers(init?.headers)
  const token = readAuthToken()
  if (token && !headers.has('Authorization')) {
    headers.set('Authorization', `Bearer ${token}`)
  }

  const lite = isLiteModeEffective()
  const customRetry = options.retries !== undefined
  const maxAttempts = customRetry
    ? Math.max(1, options.retries ?? 0) + 1
    : (lite ? LITE_MAX_RETRIES : COLD_START_MAX_RETRIES) + 1
  const wakingMessage = 'Nexus is waking up. Wait a few seconds and try again.'
  let response: Response | null = null
  for (let attempt = 0; attempt < maxAttempts; attempt += 1) {
    const timeoutMs = options.timeoutMs
    const controller =
      timeoutMs && typeof AbortController !== 'undefined'
        ? new AbortController()
        : null
    let timer: ReturnType<typeof setTimeout> | undefined
    if (controller) {
      timer = setTimeout(() => controller.abort(), timeoutMs)
    }
    try {
      const candidate = await fetch(apiUrl(path), {
        credentials: 'include',
        ...init,
        headers,
        ...(controller ? { signal: controller.signal } : {}),
      })
      if (COLD_START_RETRY_STATUSES.has(candidate.status)) {
        if (attempt === maxAttempts - 1) {
          reportOrbBackendUnreachable(wakingMessage)
          throw new ApiError(wakingMessage)
        }
      } else {
        // Any real HTTP answer means the backend is reachable.
        reportOrbBackendReachable()
        response = candidate
        break
      }
    } catch (cause) {
      if (cause instanceof ApiError) {
        throw cause
      }
      // A caller's own abort (no timeout set) passes straight through.
      if (cause instanceof Error && cause.name === 'AbortError' && !controller) {
        throw cause
      }
      if (attempt === maxAttempts - 1) {
        const failure = customRetry
          ? wakingMessage
          : 'Cannot reach the Nexus backend. Check the backend address and that it is running. On a free host, the service may be waking up; try again in a few seconds.'
        reportOrbBackendUnreachable(failure)
        throw new ApiError(failure)
      }
    } finally {
      if (timer !== undefined) clearTimeout(timer)
    }
    await coldStartWait(
      customRetry
        ? retryBackoffMs(attempt, {
            lite: false,
            baseMs: options.retryDelayMs ?? 300,
            capMs: COLD_START_RETRY_CAP_MS,
          })
        : retryBackoffMs(attempt, { lite }),
    )
  }
  if (!response) {
    throw new ApiError(
      'Cannot reach the Nexus backend. Check the backend address and that it is running.',
    )
  }

  if (response.status === 401 && typeof window !== 'undefined') {
    // The token expired or was refused. AuthGate reopens the sign-in screen.
    resetConversationCache()
    if (!options.keepTokenOn401) {
      clearAuthToken()
    }
    window.dispatchEvent(new Event('nexus:unauthorized'))
  }

  if (!response.ok) {
    const details = await readError(response)
    throw new ApiError(details.message, details)
  }

  // 204 No Content (for example deleting a memory) has no body to parse.
  if (response.status === 204) {
    return undefined as T
  }

  try {
    return (await response.json()) as T
  } catch {
    // A split deployment pointed at the wrong host can return an HTML page
    // with status 200. Do not let a raw parse error reach the user.
    throw new ApiError(
      'Cannot reach the Nexus backend. Check the backend address and that it is running.',
    )
  }
}

export function browserTimezone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'
  } catch {
    return 'UTC'
  }
}

// The session check never hangs the page: one short attempt, one automatic
// retry, then an inline "waking up" note with a Retry button.
const SESSION_TIMEOUT_MS = 7000
const SESSION_RETRY_DELAY_MS = 300

export async function getAuthSession(): Promise<AuthSession> {
  consumeOAuthHandoff()
  if (isDemoMode()) {
    return request<AuthSession>('/api/auth/session')
  }
  const session = await request<AuthSession>('/api/auth/session', undefined, {
    timeoutMs: SESSION_TIMEOUT_MS,
    retries: 1,
    retryDelayMs: SESSION_RETRY_DELAY_MS,
  })
  if (session.token) {
    storeAuthToken(session.token)
  } else if (readAuthToken()) {
    // The header was refused, so let the cookie have a chance on the retry.
    clearAuthToken()
  }
  return session
}

// Chat reads are cached for a few seconds so returning to a chat just opened
// is instant. Sending a message invalidates the list and that chat at once.
const CONVERSATION_CACHE_TTL_MS = 10_000
const conversationCache = new Map<string, { savedAt: number; value: Conversation }>()
const conversationInflight = new Map<string, Promise<Conversation>>()
const conversationGeneration = new Map<string, number>()
let conversationListCache: { savedAt: number; value: ConversationSummary[] } | null = null
let conversationListInflight: Promise<ConversationSummary[]> | null = null
let conversationListGeneration = 0

function invalidateConversationCache(conversationId?: string | null) {
  if (conversationId) {
    const key = encodeURIComponent(conversationId)
    conversationCache.delete(key)
    conversationInflight.delete(key)
    conversationGeneration.set(key, (conversationGeneration.get(key) ?? 0) + 1)
  }
  conversationListCache = null
  conversationListInflight = null
  conversationListGeneration += 1
}

export function resetConversationCache(): void {
  conversationCache.clear()
  conversationInflight.clear()
  conversationGeneration.clear()
  conversationListCache = null
  conversationListInflight = null
  conversationListGeneration += 1
}

export function listConversations(): Promise<ConversationSummary[]> {
  if (isDemoMode()) {
    return request<ConversationSummary[]>('/api/conversations')
  }
  if (
    conversationListCache &&
    Date.now() - conversationListCache.savedAt < CONVERSATION_CACHE_TTL_MS
  ) {
    return Promise.resolve(conversationListCache.value)
  }
  if (conversationListInflight) {
    return conversationListInflight
  }
  const generation = conversationListGeneration
  const pending = request<ConversationSummary[]>('/api/conversations')
    .then((value) => {
      if (generation === conversationListGeneration) {
        conversationListCache = { savedAt: Date.now(), value }
      }
      return value
    })
    .finally(() => {
      if (conversationListInflight === pending) {
        conversationListInflight = null
      }
    })
  conversationListInflight = pending
  return pending
}

export function getHealth(): Promise<HealthStatus> {
  return request<HealthStatus>('/api/health')
}

export function listThreads(kind?: ThreadKind): Promise<ThreadSummary[]> {
  const query = kind ? `?kind=${kind}` : ''
  return request<ThreadSummary[]>(`/api/threads${query}`)
}

export function createThread(input: {
  name: string
  kind: ThreadKind
  member_emails: string[]
}): Promise<ThreadSummary> {
  return request<ThreadSummary>('/api/threads', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(input),
  })
}

export function getThread(threadId: string): Promise<ThreadDetail> {
  return request<ThreadDetail>(`/api/threads/${encodeURIComponent(threadId)}`)
}

export function sendThreadMessage(
  threadId: string,
  body: string,
): Promise<ThreadMessage> {
  return request<ThreadMessage>(
    `/api/threads/${encodeURIComponent(threadId)}/messages`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ body }),
    },
  )
}

export function inviteThreadMember(
  threadId: string,
  email: string,
): Promise<ThreadMember> {
  return request<ThreadMember>(
    `/api/threads/${encodeURIComponent(threadId)}/members`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email }),
    },
  )
}

export function markThreadRead(threadId: string): Promise<void> {
  return request<void>(`/api/threads/${encodeURIComponent(threadId)}/read`, {
    method: 'POST',
  })
}

export function getLeaderboard(
  period: LeaderboardPeriod = 'all',
  offsetMinutes = new Date().getTimezoneOffset(),
): Promise<LeaderboardData> {
  return request<LeaderboardData>(
    `/api/leaderboard?period=${period}&offset_minutes=${offsetMinutes}`,
  )
}

export function listAdminAccounts(): Promise<AdminAccount[]> {
  return request<AdminAccount[]>('/api/admin/accounts')
}

export function listAdminConversations(
  userId: string,
): Promise<AdminConversation[]> {
  return request<AdminConversation[]>(
    `/api/admin/accounts/${encodeURIComponent(userId)}/conversations`,
  )
}

export function listAdminMessages(
  conversationId: string,
): Promise<AdminMessage[]> {
  return request<AdminMessage[]>(
    `/api/admin/conversations/${encodeURIComponent(conversationId)}/messages`,
  )
}

export function getBackendDeployState(): Promise<BackendDeployState> {
  return request<BackendDeployState>('/api/admin/backend-deploy', undefined, {
    retries: 1,
  })
}

/** The hook travels only in the JSON body; it is never a URL or stored in the browser. */
export function saveBackendDeployHook(
  hookUrl: string,
): Promise<BackendDeployState> {
  return request<BackendDeployState>(
    '/api/admin/backend-deploy/hook',
    {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ hook_url: hookUrl }),
    },
    { retries: 0 },
  )
}

export function clearBackendDeployHook(): Promise<BackendDeployState> {
  return request<BackendDeployState>(
    '/api/admin/backend-deploy/hook',
    { method: 'DELETE' },
    { retries: 0 },
  )
}

export function triggerBackendRedeploy(): Promise<BackendRedeployResult> {
  return request<BackendRedeployResult>(
    '/api/admin/backend-deploy/trigger',
    { method: 'POST' },
    { retries: 0, timeoutMs: 15000 },
  )
}

export function listFixProposals(
  status?: FixProposalStatus,
): Promise<FixProposal[]> {
  const query = status ? `?status=${encodeURIComponent(status)}` : ''
  return request<FixProposal[]>(`/api/fix-proposals${query}`)
}

export function approveFixProposal(
  proposalId: string,
  note = '',
): Promise<FixProposal> {
  return request<FixProposal>(
    `/api/fix-proposals/${encodeURIComponent(proposalId)}/approve`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ note }),
    },
  )
}

export function rejectFixProposal(
  proposalId: string,
  note = '',
): Promise<FixProposal> {
  return request<FixProposal>(
    `/api/fix-proposals/${encodeURIComponent(proposalId)}/reject`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ note }),
    },
  )
}

export async function signUp(
  email: string,
  password: string,
  setupToken?: string,
  role?: AccountRole | null,
): Promise<AuthSession> {
  const body = JSON.stringify({
    email,
    password,
    setup_token: setupToken?.trim() || null,
    role: role ?? null,
  })
  if (isDemoMode()) {
    return request<AuthSession>('/api/auth/signup', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body,
    })
  }
  const session = await request<AuthSession>(
    '/api/auth/signup',
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body,
    },
    { keepTokenOn401: true },
  )
  if (session.token) {
    storeAuthToken(session.token)
  }
  return session
}

export async function signIn(email: string, password: string): Promise<AuthSession> {
  if (isDemoMode()) {
    return request<AuthSession>('/api/auth/signin', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email, password }),
    })
  }
  const session = await request<AuthSession>(
    '/api/auth/signin',
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email, password }),
    },
    { keepTokenOn401: true },
  )
  if (session.token) {
    storeAuthToken(session.token)
  }
  return session
}

export async function signOut(): Promise<{ ok: boolean }> {
  if (isDemoMode()) {
    return request<{ ok: boolean }>('/api/auth/signout', { method: 'POST' })
  }
  try {
    return await request<{ ok: boolean }>('/api/auth/signout', { method: 'POST' })
  } finally {
    // A local sign-out must finish even when the network request fails.
    clearAuthToken()
  }
}

export function getRecoveryStatus(): Promise<RecoveryStatus> {
  return request<RecoveryStatus>('/api/auth/recovery-code')
}

export function createRecoveryCode(): Promise<RecoveryCode> {
  return request<RecoveryCode>('/api/auth/recovery-code', { method: 'POST' })
}

export function recoverAccount(
  email: string,
  code: string,
  newPassword: string,
): Promise<{ ok: boolean }> {
  return request<{ ok: boolean }>(
    '/api/auth/recover',
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email, code, new_password: newPassword }),
    },
    { keepTokenOn401: true },
  )
}

export function exportAccountBackup(): Promise<Record<string, unknown>> {
  return request<Record<string, unknown>>('/api/backup/export')
}

export function restoreAccountBackup(
  backup: Record<string, unknown>,
): Promise<BackupRestoreResult> {
  return request<BackupRestoreResult>('/api/backup/restore', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(backup),
  })
}

export function updateAccountName(name: string): Promise<AuthUser> {
  return request<AuthUser>('/api/auth/me', {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name }),
  })
}

export function updateAccountPersonality(personality: string): Promise<AuthUser> {
  return request<AuthUser>('/api/auth/me', {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ personality }),
  })
}

export function updateAccountTimezone(timezone: string): Promise<AuthUser> {
  return request<AuthUser>('/api/auth/me', {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ timezone }),
  })
}

export function updateAccountRole(role: AccountRole): Promise<AuthUser> {
  return request<AuthUser>('/api/auth/me', {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ role }),
  })
}

export function dismissRolePrompt(): Promise<AuthUser> {
  return request<AuthUser>('/api/auth/me', {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ role_prompted: true }),
  })
}

export function listToolRuns(): Promise<ToolRun[]> {
  return request<ToolRun[]>('/api/tool-runs')
}

export function getServerClock(): Promise<ClockInfo> {
  return request<ClockInfo>('/api/clock')
}

export function saveTourProgress(
  status: TourStatus,
  step: number,
): Promise<AuthUser> {
  return request<AuthUser>('/api/auth/tour', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ status, step }),
  })
}

export async function sendChat(
  message: string,
  conversationId?: string | null,
  image?: string | null,
  timezone: string = browserTimezone(),
  approveCost: boolean = false,
  document?: { data: string; name: string; mime?: string | null } | null,
): Promise<ChatReply> {
  const reply = await request<ChatReply>('/api/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      message,
      conversation_id: conversationId ?? null,
      image: image ?? null,
      document: document?.data ?? null,
      document_name: document?.name ?? null,
      document_mime: document?.mime ?? null,
      timezone,
      ...(approveCost ? { approve_cost: true } : {}),
    }),
  })
  // The new message is already on screen; the next list/detail read must see it.
  invalidateConversationCache(reply.conversation_id)
  return reply
}

export function listReminders(): Promise<Reminder[]> {
  return request<Reminder[]>('/api/reminders')
}

export function cancelReminder(reminderId: number): Promise<void> {
  return request<void>(`/api/reminders/${reminderId}`, { method: 'DELETE' })
}

export function markConversationRead(conversationId: string): Promise<void> {
  return request<void>(`/api/conversations/${encodeURIComponent(conversationId)}/read`, {
    method: 'POST',
  })
}

export function getConversation(
  conversationId: string,
  options: { fresh?: boolean } = {},
): Promise<Conversation> {
  if (isDemoMode()) {
    return request<Conversation>(
      `/api/conversations/${encodeURIComponent(conversationId)}`,
    )
  }
  const key = encodeURIComponent(conversationId)
  if (!options.fresh) {
    const cached = conversationCache.get(key)
    if (cached && Date.now() - cached.savedAt < CONVERSATION_CACHE_TTL_MS) {
      return Promise.resolve(cached.value)
    }
    const inflight = conversationInflight.get(key)
    if (inflight) return inflight
  }
  const generation = conversationGeneration.get(key) ?? 0
  const pending = request<Conversation>(`/api/conversations/${key}`)
    .then((value) => {
      if ((conversationGeneration.get(key) ?? 0) === generation) {
        conversationCache.set(key, { savedAt: Date.now(), value })
      }
      return value
    })
    .finally(() => {
      if (conversationInflight.get(key) === pending) {
        conversationInflight.delete(key)
      }
    })
  conversationInflight.set(key, pending)
  return pending
}

export function listMemories(): Promise<Memory[]> {
  return request<Memory[]>('/api/memories')
}

export function deleteMemory(memoryId: number): Promise<void> {
  return request<void>(`/api/memories/${memoryId}`, { method: 'DELETE' })
}

export function clearMemories(): Promise<void> {
  return request<void>('/api/memories', { method: 'DELETE' })
}

export function getMemorySettings(): Promise<MemorySettings> {
  return request<MemorySettings>('/api/memory/settings')
}

export function saveMemorySettings(enabled: boolean): Promise<MemorySettings> {
  return request<MemorySettings>('/api/memory/settings', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ enabled }),
  })
}

export function getAdminMemory(): Promise<AdminMemoryState> {
  return request<AdminMemoryState>('/api/admin/memory')
}

export function saveAdminMemory(enabled: boolean): Promise<AdminMemoryState> {
  return request<AdminMemoryState>('/api/admin/memory', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ enabled }),
  })
}

export function getAdminMoney(): Promise<AdminMoneyState> {
  return request<AdminMoneyState>('/api/admin/money')
}

export function saveAdminMoney(input: MoneyLimitsInput): Promise<AdminMoneyState> {
  return request<AdminMoneyState>('/api/admin/money', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(input),
  })
}

export function getAdminWatches(): Promise<WatchItem[]> {
  return request<WatchItem[]>('/api/admin/watches')
}

export function addAdminWatch(input: WatchInput): Promise<WatchItem> {
  return request<WatchItem>('/api/admin/watches', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(input),
  })
}

export function setAdminWatchEnabled(id: number, enabled: boolean): Promise<WatchItem> {
  return request<WatchItem>(`/api/admin/watches/${id}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ enabled }),
  })
}

export function removeAdminWatch(id: number): Promise<void> {
  return request<void>(`/api/admin/watches/${id}`, { method: 'DELETE' })
}

export function getGreeting(): Promise<Greeting> {
  return request<Greeting>('/api/greeting')
}

export function getPushConfig(): Promise<PushConfig> {
  return request<PushConfig>('/api/push/public-key')
}

export function savePushSubscription(
  payload: PushSubscriptionPayload,
): Promise<void> {
  return request<void>('/api/push/subscribe', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
}

export function deletePushSubscription(endpoint: string): Promise<void> {
  return request<void>('/api/push/subscribe', {
    method: 'DELETE',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ endpoint }),
  })
}

export function listBusinesses(): Promise<Business[]> {
  return request<Business[]>('/api/businesses')
}

export function addBusiness(input: {
  name: string
  phone?: string
  category?: string
  website?: string
}): Promise<Business> {
  return request<Business>('/api/businesses', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(input),
  })
}

export function listCalls(): Promise<CallRecord[]> {
  return request<CallRecord[]>('/api/calls')
}

export function logCall(input: {
  business_id: string
  caller: string
  outcome: CallOutcome
  notes?: string
  follow_up?: string
}): Promise<CallRecord> {
  return request<CallRecord>('/api/calls', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(input),
  })
}

export function getCallSummary(
  offsetMinutes = new Date().getTimezoneOffset(),
): Promise<CallSummary> {
  return request<CallSummary>(`/api/calls/summary?offset_minutes=${offsetMinutes}`)
}

export function listFollowUps(today: string): Promise<FollowUp[]> {
  return request<FollowUp[]>(`/api/calls/follow-ups?today=${encodeURIComponent(today)}`)
}

export function deleteCall(callId: number): Promise<void> {
  return request<void>(`/api/calls/${callId}`, { method: 'DELETE' })
}

function jsonPost<T>(path: string, body: unknown): Promise<T> {
  return request<T>(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
}

function jsonPatch<T>(path: string, body: unknown): Promise<T> {
  return request<T>(path, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
}

export type BusinessCompanyStatus = 'new' | 'interested' | 'call_booked' | 'sold' | 'lost'
export type BusinessWebsiteStatus = 'none' | 'old' | 'needs_work'
export type BusinessCallOutcome =
  | 'no_answer'
  | 'decision_maker_reached'
  | 'interested'
  | 'not_interested'
  | 'follow_up'
  | 'sold'
export type BusinessPaymentStatus = 'expected' | 'invoiced' | 'paid'

export type BusinessChecklist = {
  contacted: boolean
  decision_maker_reached: boolean
  interested: boolean
  price_discussed: boolean
  follow_up_required: boolean
  sold: boolean
}

export type BusinessCompany = {
  id: string
  company_name: string
  location: string
  services: string
  website_status: BusinessWebsiteStatus
  social_google: string
  social_instagram: string
  social_facebook: string
  phone: string
  email: string
  source: string
  status: BusinessCompanyStatus
  assigned_to: string | null
  assigned_to_name: string | null
  notes: string
  research_profile: Record<string, unknown>
  accepted_price_cents?: number | null
  accepted_price_note?: string
  accepted_price_currency?: string
  accepted_price_at?: string | null
  call_sheet_outcome?: string
  call_sheet_note?: string
  call_sheet_day?: string
  next_call_date?: string | null
  do_not_call?: boolean
  do_not_call_at?: string | null
  do_not_call_reason?: string
  created_at: string
  last_touched_at: string
  call_count: number
  last_called_at: string | null
  next_follow_up: string | null
  follow_up_overdue: boolean
}

export type BusinessCompanyInput = {
  company_name: string
  location?: string
  services?: string
  website_status?: BusinessWebsiteStatus
  social_google?: string
  social_instagram?: string
  social_facebook?: string
  phone?: string
  email?: string
  source?: string
  status?: BusinessCompanyStatus
  assigned_to?: string | null
  notes?: string
  research_profile?: Record<string, unknown>
}

export type BusinessCall = {
  id: string
  company_id: string
  company_name: string
  company_status: BusinessCompanyStatus | null
  caller_id: string | null
  caller_name: string
  called_at: string
  outcome: BusinessCallOutcome
  notes: string
  next_follow_up: string | null
  checklist: BusinessChecklist
  created_at: string
}

export type BusinessCallInput = {
  company_id: string
  caller_id?: string | null
  caller_name?: string
  called_at?: string
  outcome: BusinessCallOutcome
  notes?: string
  next_follow_up?: string | null
  checklist: BusinessChecklist
}

export type BusinessFollowUp = {
  company_id: string
  company_name: string
  company_status: BusinessCompanyStatus
  caller_id: string | null
  caller_name: string
  last_caller_name: string
  outcome: BusinessCallOutcome
  due_date: string
  overdue: boolean
  days_overdue: number
}

export type BusinessPayment = {
  id: string
  company_id: string
  company_name: string
  project_name: string
  amount_cents: number
  status: BusinessPaymentStatus
  payment_date: string
  note: string
  created_at: string
  updated_at: string
}

export type BusinessPaymentInput = {
  company_id: string
  project_name: string
  amount_cents: number
  status: BusinessPaymentStatus
  payment_date: string
  note?: string
}

export type BusinessTeamFollowUp = {
  company_id: string
  company_name: string
  due_date: string
  overdue: boolean
  outcome: BusinessCallOutcome
}

export type BusinessTeamMember = {
  id: string
  name: string
  email: string
  created_at: string
  updated_at: string
  open_follow_up_count: number
  open_follow_ups: BusinessTeamFollowUp[]
}

export type BusinessRevenue = {
  month: string
  last_month: string
  this_month_cents: number
  last_month_cents: number
  unpaid_cents: number
  expected_cents: number
  invoiced_cents: number
}

export type BusinessPipeline = {
  new: number
  interested: number
  call_booked: number
  sold: number
  lost: number
  total: number
}

export type BusinessLead = {
  id: string
  company_name: string
  location: string
  status: BusinessCompanyStatus
  assigned_to: string | null
  assigned_to_name: string | null
  created_at: string
  last_touched_at: string
}

export type BusinessDashboard = {
  today: string
  month: string
  due_follow_ups: BusinessFollowUp[]
  overdue_follow_up_count: number
  new_leads_no_call: BusinessLead[]
  unpaid_payments: BusinessPayment[]
  pipeline: BusinessPipeline
  revenue: BusinessRevenue
  team: BusinessTeamMember[]
}

export type BusinessQuoteStatus = 'new' | 'replied' | 'draft_started'
export type BusinessQuoteNotificationStatus = 'pending' | 'sent' | 'failed'
export type BusinessQuoteReplyStatus = 'pending' | 'sent' | 'failed'
export type BusinessQuoteDraftStatus = 'pending' | 'started' | 'failed'

export type BusinessQuoteActivity = {
  at: string
  action: string
  detail: string
  status: 'ok' | 'failed' | 'info'
}

export type BusinessQuote = {
  id: string
  company_id: string | null
  company_name: string
  name: string
  email: string
  business_name: string
  need: string
  budget: string
  phone: string
  status: BusinessQuoteStatus
  notification_status: BusinessQuoteNotificationStatus
  notification_error: string
  notification_message_id: string
  reply_status: BusinessQuoteReplyStatus
  reply_error: string
  reply_body: string
  reply_message_id: string
  draft_status: BusinessQuoteDraftStatus
  draft_error: string
  built_site_id: string | null
  built_site_draft?: boolean
  source: string
  price_status: 'pending' | 'ready' | 'failed'
  price_recommended_cents: number | null
  price_low_cents: number | null
  price_high_cents: number | null
  price_currency: string
  price_reasons: string[]
  price_confidence: string
  price_confidence_note: string
  price_scope: Record<string, unknown>
  price_error: string
  price_source: string
  price_suggested_at: string | null
  accepted_price_cents: number | null
  accepted_price_note: string
  accepted_price_at: string | null
  activity: BusinessQuoteActivity[]
  created_at: string
  updated_at: string
}

function businessTodayQuery(today?: string): string {
  return today ? `?today=${encodeURIComponent(today)}` : ''
}

export type BusinessCallSheetOutcome = 'interested' | 'not_now' | 'do_not_call'

export type BusinessCallSheetListItem = {
  company_id: string
  company_name: string
  last_contact_day: string
  next_step: string
  source: string
  status: BusinessCompanyStatus
  priority: number
  next_call_date: string
}

export type BusinessHiddenCallSheet = {
  company_id: string
  company_name: string
  reason: string
  marked_at: string
}

export type BusinessCallSheetList = {
  items: BusinessCallSheetListItem[]
  hidden: BusinessHiddenCallSheet[]
}

export type BusinessCallSheet = {
  company_id: string
  company_name: string
  contact_name: string
  phone: string
  source: string
  status: BusinessCompanyStatus
  site_built: boolean
  site_status: string
  site_title: string
  site_url: string
  price_quoted: string
  price_quoted_cents: number | null
  last_message: string
  last_message_day: string
  last_contact_day: string
  next_step: string
  next_call_date: string
  call_sheet_outcome: string
  call_sheet_note: string
  talking_points: string[]
}

export type BusinessCallSheetOutcomeInput = {
  outcome: BusinessCallSheetOutcome
  note: string
  next_date?: string | null
}

export type BusinessCallSheetOutcomeResult = {
  do_not_call: boolean
  hidden_reason: string
  sheet: BusinessCallSheet | null
}

export function listBusinessCallSheets(): Promise<BusinessCallSheetList> {
  return request<BusinessCallSheetList>('/api/business/call-sheets')
}

export function getBusinessCallSheet(companyId: string): Promise<BusinessCallSheet> {
  return request<BusinessCallSheet>(
    `/api/business/call-sheets/${encodeURIComponent(companyId)}`,
  )
}

export function saveBusinessCallSheetOutcome(
  companyId: string,
  input: BusinessCallSheetOutcomeInput,
): Promise<BusinessCallSheetOutcomeResult> {
  return jsonPost<BusinessCallSheetOutcomeResult>(
    `/api/business/call-sheets/${encodeURIComponent(companyId)}/outcome`,
    input,
  )
}

export function listBusinessTeam(today?: string): Promise<BusinessTeamMember[]> {
  return request<BusinessTeamMember[]>(`/api/business/team${businessTodayQuery(today)}`)
}

export function createBusinessTeamMember(input: {
  name: string
  email?: string
}): Promise<BusinessTeamMember> {
  return jsonPost<BusinessTeamMember>('/api/business/team', input)
}

export function updateBusinessTeamMember(
  memberId: string,
  input: { name?: string; email?: string },
): Promise<BusinessTeamMember> {
  return jsonPatch<BusinessTeamMember>(
    `/api/business/team/${encodeURIComponent(memberId)}`,
    input,
  )
}

export function deleteBusinessTeamMember(memberId: string): Promise<void> {
  return request<void>(`/api/business/team/${encodeURIComponent(memberId)}`, {
    method: 'DELETE',
  })
}

export function listBusinessCompanies(today?: string): Promise<BusinessCompany[]> {
  return request<BusinessCompany[]>(`/api/business/companies${businessTodayQuery(today)}`)
}

export function createBusinessCompany(input: BusinessCompanyInput): Promise<BusinessCompany> {
  return jsonPost<BusinessCompany>('/api/business/companies', input)
}

export function updateBusinessCompany(
  companyId: string,
  input: Partial<BusinessCompanyInput>,
): Promise<BusinessCompany> {
  return jsonPatch<BusinessCompany>(
    `/api/business/companies/${encodeURIComponent(companyId)}`,
    input,
  )
}

export function deleteBusinessCompany(companyId: string): Promise<void> {
  return request<void>(`/api/business/companies/${encodeURIComponent(companyId)}`, {
    method: 'DELETE',
  })
}

export function listBusinessCalls(companyId?: string): Promise<BusinessCall[]> {
  const query = companyId ? `?company_id=${encodeURIComponent(companyId)}` : ''
  return request<BusinessCall[]>(`/api/business/calls${query}`)
}

export function createBusinessCall(input: BusinessCallInput): Promise<BusinessCall> {
  return jsonPost<BusinessCall>('/api/business/calls', input)
}

export function deleteBusinessCall(callId: string): Promise<void> {
  return request<void>(`/api/business/calls/${encodeURIComponent(callId)}`, {
    method: 'DELETE',
  })
}

export function listBusinessFollowUps(
  today?: string,
  scope: 'open' | 'due' = 'open',
): Promise<BusinessFollowUp[]> {
  const params = new URLSearchParams()
  if (today) params.set('today', today)
  params.set('scope', scope)
  return request<BusinessFollowUp[]>(`/api/business/follow-ups?${params.toString()}`)
}

export function listBusinessPayments(filters?: {
  companyId?: string
  status?: BusinessPaymentStatus
}): Promise<BusinessPayment[]> {
  const params = new URLSearchParams()
  if (filters?.companyId) params.set('company_id', filters.companyId)
  if (filters?.status) params.set('status', filters.status)
  const query = params.toString()
  return request<BusinessPayment[]>(`/api/business/payments${query ? `?${query}` : ''}`)
}

export function createBusinessPayment(input: BusinessPaymentInput): Promise<BusinessPayment> {
  return jsonPost<BusinessPayment>('/api/business/payments', input)
}

export function updateBusinessPayment(
  paymentId: string,
  input: Partial<BusinessPaymentInput>,
): Promise<BusinessPayment> {
  return jsonPatch<BusinessPayment>(
    `/api/business/payments/${encodeURIComponent(paymentId)}`,
    input,
  )
}

export function deleteBusinessPayment(paymentId: string): Promise<void> {
  return request<void>(`/api/business/payments/${encodeURIComponent(paymentId)}`, {
    method: 'DELETE',
  })
}

export function getBusinessRevenue(month?: string): Promise<BusinessRevenue> {
  const query = month ? `?month=${encodeURIComponent(month)}` : ''
  return request<BusinessRevenue>(`/api/business/revenue${query}`)
}

export function getBusinessDashboard(today?: string): Promise<BusinessDashboard> {
  return request<BusinessDashboard>(`/api/business/dashboard${businessTodayQuery(today)}`)
}

export function listBusinessQuotes(limit = 100): Promise<BusinessQuote[]> {
  return request<BusinessQuote[]>(`/api/business/quotes?limit=${encodeURIComponent(String(limit))}`)
}

export function getBusinessQuote(quoteId: string): Promise<BusinessQuote> {
  return request<BusinessQuote>(`/api/business/quotes/${encodeURIComponent(quoteId)}`)
}

export function retryBusinessQuote(quoteId: string): Promise<BusinessQuote> {
  return request<BusinessQuote>(
    `/api/business/quotes/${encodeURIComponent(quoteId)}/retry`,
    { method: 'POST' },
  )
}

export function suggestBusinessQuotePrice(quoteId: string): Promise<BusinessQuote> {
  return request<BusinessQuote>(
    `/api/business/quotes/${encodeURIComponent(quoteId)}/price`,
    { method: 'POST' },
  )
}

export function acceptBusinessQuotePrice(
  quoteId: string,
  input: { amount_cents: number; note?: string },
): Promise<BusinessQuote> {
  return jsonPatch<BusinessQuote>(
    `/api/business/quotes/${encodeURIComponent(quoteId)}/price`,
    input,
  )
}

export type ResearcherLeadStatus =
  | 'review'
  | 'approved'
  | 'queued'
  | 'contact_ready'
  | 'sending'
  | 'sent'
  | 'replied'
  | 'interested'
  | 'not_interested'
  | 'draft_started'
  | 'failed'
  | 'skipped'
  | 'removed'

export type ResearcherSourceLink = {
  label: string
  url: string
}

export type ResearcherLead = {
  id: string
  company_id: string | null
  query: string
  niche: string
  place: string
  name: string
  category: string
  address: string
  phone: string
  email: string
  emails: string[]
  phones: string[]
  website: string
  discovered_websites: string[]
  website_status: BusinessWebsiteStatus | 'found'
  socials: Record<string, string>
  contact_form_url: string
  contact_page_url: string
  contact_links: ResearcherSourceLink[]
  owner_name: string
  best_contact_method: 'email' | 'contact_form' | 'phone' | 'social' | 'website' | 'none'
  offerings: string[]
  missing_online: string[]
  sources: ResearcherSourceLink[]
  profile: Record<string, unknown>
  source: string
  source_url: string
  score: number
  status: ResearcherLeadStatus
  suggested_email: string
  suggested_email_subject: string
  suggested_email_body: string
  email_thread_id: string | null
  sent_message_id: string | null
  sent_at: string | null
  outreach_error: string
  replied_at: string | null
  reply_body: string
  reply_classification: string
  reply_alert: string
  built_site_id: string | null
  draft_status: 'none' | 'started' | 'built' | 'failed'
  draft_error: string
  created_at: string
  updated_at: string
}

export type ResearcherQuota = {
  limits: Record<string, number>
  window: string
  limit: number
  used: number
  remaining: number
  limit_reached: boolean
  next_available_at: string | null
  note: string
  queued: number
}

export type ResearcherOverview = {
  leads: ResearcherLead[]
  alerts: ResearcherLead[]
  counts: Record<string, number>
  quota: ResearcherQuota
}

export type ResearcherRunResult = {
  query: string
  city: string
  niche: string
  found: number
  weak_found: number
  created: number
  existing: number
  leads: ResearcherLead[]
  quota: ResearcherQuota
}

export type ResearcherOutreachResult = {
  sent: number
  queued: number
  failed: number
  skipped: number
  manual?: number
  note: string
  quota: ResearcherQuota
  leads: ResearcherLead[]
  cost?: MoneyCost | null
}

export type ResearcherBuildResult = {
  lead: ResearcherLead
  site: BuiltSite
  created: boolean
}

export function getResearcherOverview(): Promise<ResearcherOverview> {
  return request<ResearcherOverview>('/api/business/researcher/leads')
}

export function runResearcherSearch(
  query: string,
  limit = 5,
): Promise<ResearcherRunResult> {
  return jsonPost<ResearcherRunResult>('/api/business/researcher/runs', { query, limit })
}

export function approveAllResearcherLeads(): Promise<ResearcherOverview & { approved: number }> {
  return request<ResearcherOverview & { approved: number }>(
    '/api/business/researcher/leads/approve-all',
    { method: 'POST' },
  )
}

export function approveResearcherLead(leadId: string): Promise<ResearcherLead> {
  return request<ResearcherLead>(
    `/api/business/researcher/leads/${encodeURIComponent(leadId)}/approve`,
    { method: 'POST' },
  )
}

export function removeResearcherLead(leadId: string): Promise<ResearcherLead> {
  return request<ResearcherLead>(
    `/api/business/researcher/leads/${encodeURIComponent(leadId)}/remove`,
    { method: 'POST' },
  )
}

export function updateResearcherLeadEmail(
  leadId: string,
  email: string,
): Promise<ResearcherLead> {
  return jsonPatch<ResearcherLead>(
    `/api/business/researcher/leads/${encodeURIComponent(leadId)}`,
    { email },
  )
}

export function startResearcherOutreach(
  leadIds?: string[],
  approveCost: boolean = false,
): Promise<ResearcherOutreachResult> {
  return jsonPost<ResearcherOutreachResult>('/api/business/researcher/outreach', {
    ...(leadIds ? { lead_ids: leadIds } : {}),
    ...(approveCost ? { approve_cost: true } : {}),
  })
}

export function refreshResearcherLeadContacts(
  leadId: string,
): Promise<ResearcherLead> {
  return request<ResearcherLead>(
    `/api/business/researcher/leads/${encodeURIComponent(leadId)}/contacts`,
    { method: 'POST' },
  )
}

export function buildResearcherDraft(leadId: string): Promise<ResearcherBuildResult> {
  return request<ResearcherBuildResult>(
    `/api/business/researcher/leads/${encodeURIComponent(leadId)}/build`,
    { method: 'POST' },
  )
}

export function ackResearcherAlert(leadId: string): Promise<ResearcherLead> {
  return request<ResearcherLead>(
    `/api/business/researcher/leads/${encodeURIComponent(leadId)}/ack`,
    { method: 'POST' },
  )
}

export function listLedgerEntries(): Promise<LedgerEntry[]> {
  return request<LedgerEntry[]>('/api/business/entries')
}

export function createLedgerEntry(input: LedgerEntryInput): Promise<LedgerEntry> {
  return jsonPost<LedgerEntry>('/api/business/entries', input)
}

export function updateLedgerEntry(
  entryId: string,
  input: Partial<LedgerEntryInput>,
): Promise<LedgerEntry> {
  return jsonPatch<LedgerEntry>(
    `/api/business/entries/${encodeURIComponent(entryId)}`,
    input,
  )
}

export function deleteLedgerEntry(entryId: string): Promise<void> {
  return request<void>(`/api/business/entries/${encodeURIComponent(entryId)}`, {
    method: 'DELETE',
  })
}

export function getLedgerSummary(month?: string): Promise<LedgerSummary> {
  const query = month ? `?month=${encodeURIComponent(month)}` : ''
  return request<LedgerSummary>(`/api/business/summary${query}`)
}

export function listPayments(): Promise<PaymentEntry[]> {
  return request<PaymentEntry[]>('/api/payments')
}

export function createPayment(input: PaymentInput): Promise<PaymentEntry> {
  return jsonPost<PaymentEntry>('/api/payments', input)
}

export function updatePayment(
  paymentId: string,
  input: Partial<PaymentInput>,
): Promise<PaymentEntry> {
  return jsonPatch<PaymentEntry>(
    `/api/payments/${encodeURIComponent(paymentId)}`,
    input,
  )
}

export function deletePayment(paymentId: string): Promise<void> {
  return request<void>(`/api/payments/${encodeURIComponent(paymentId)}`, {
    method: 'DELETE',
  })
}

export function getPaymentSummary(month?: string): Promise<PaymentSummary> {
  const query = month ? `?month=${encodeURIComponent(month)}` : ''
  return request<PaymentSummary>(`/api/payments/summary${query}`)
}

export function listAppSpecs(): Promise<AppSpec[]> {
  return request<AppSpec[]>('/api/builder/specs')
}

export function createAppSpec(prompt: string): Promise<AppSpec> {
  return jsonPost<AppSpec>('/api/builder/specs', { prompt })
}

export function updateAppSpec(
  specId: string,
  input: { title?: string; status?: AppSpecStatus },
): Promise<AppSpec> {
  return jsonPatch<AppSpec>(`/api/builder/specs/${encodeURIComponent(specId)}`, input)
}

export function deleteAppSpec(specId: string): Promise<void> {
  return request<void>(`/api/builder/specs/${encodeURIComponent(specId)}`, {
    method: 'DELETE',
  })
}

export function listResearchNotes(query = ''): Promise<ResearchNote[]> {
  const suffix = query.trim() ? `?q=${encodeURIComponent(query.trim())}` : ''
  return request<ResearchNote[]>(`/api/research/notes${suffix}`)
}

export function askResearchNote(question: string): Promise<ResearchNote> {
  return jsonPost<ResearchNote>('/api/research/notes', { question })
}

export function deleteResearchNote(noteId: string): Promise<void> {
  return request<void>(`/api/research/notes/${encodeURIComponent(noteId)}`, {
    method: 'DELETE',
  })
}

export function listPersonalNotes(): Promise<PersonalNote[]> {
  return request<PersonalNote[]>('/api/personal/notes')
}

export function createPersonalNote(input: {
  title: string
  body: string
}): Promise<PersonalNote> {
  return jsonPost<PersonalNote>('/api/personal/notes', input)
}

export function updatePersonalNote(
  noteId: string,
  input: { title?: string; body?: string },
): Promise<PersonalNote> {
  return jsonPatch<PersonalNote>(
    `/api/personal/notes/${encodeURIComponent(noteId)}`,
    input,
  )
}

export function deletePersonalNote(noteId: string): Promise<void> {
  return request<void>(`/api/personal/notes/${encodeURIComponent(noteId)}`, {
    method: 'DELETE',
  })
}

export function listGoals(): Promise<Goal[]> {
  return request<Goal[]>('/api/personal/goals')
}

export function createGoal(input: {
  title: string
  target_date?: string | null
}): Promise<Goal> {
  return jsonPost<Goal>('/api/personal/goals', input)
}

export type MemoryBrainItem = {
  dot_id: string
  kind: 'chats' | 'jobs' | 'lessons' | 'files' | 'goals'
  id: string
  title: string
  detail: string
  status: string
  created_at: string
  route: string
}

export type MemoryBrain = {
  items: MemoryBrainItem[]
  counts: Record<'chats' | 'jobs' | 'lessons' | 'files' | 'goals', number>
  shown: Record<'chats' | 'jobs' | 'lessons' | 'files' | 'goals', number>
  total_items: number
  shown_items: number
  truncated: boolean
}

export function getMemoryBrain(): Promise<MemoryBrain> {
  return request<MemoryBrain>('/api/memory-brain')
}

export type DesignSkillMotion = { id: string; name: string; css: string }
export type DesignSkillBlock = { id: string; name: string; html: string }
export type DesignSkillPack = {
  brand: {
    name: string
    palette: Record<string, string>
    rules: string[]
  }
  motion: DesignSkillMotion[]
  blocks: DesignSkillBlock[]
  browser: { available: boolean; reason: string }
}

export type DesignSkillIssue = { id: string; message: string; fixable?: boolean }
export type DesignSkillCheck = {
  browser_available: boolean
  browser_reason: string
  initial_issues: DesignSkillIssue[]
  rounds: { round: number; verify?: boolean; issues: DesignSkillIssue[] }[]
  fixes_applied: string[]
  remaining: DesignSkillIssue[]
  passed: boolean
  screenshots: { viewport: string; width: number; height: number; bytes: number; sha256: string }[]
  changed: boolean
  fixed_html: string | null
  site_id: string
}

export function getDesignSkill(): Promise<DesignSkillPack> {
  return request<DesignSkillPack>('/api/design-skill')
}

export function checkDesignSkill(input: {
  site_id?: string
  html?: string
}): Promise<DesignSkillCheck> {
  return jsonPost<DesignSkillCheck>('/api/design-skill/check', input)
}

export type StudyStep = { title: string; explanation: string }
export type StudyTerm = { term: string; definition: string }
export type StudyDiagram = {
  title: string
  nodes: { label: string; detail: string }[]
  edges: [string, string][]
}
export type StudyQuizQuestion = {
  question: string
  options: string[]
  answer_index: number
  why: string
}
export type StudyStuckPoint = {
  id: number
  session_id: string
  lesson_key: string
  step_index: number
  topic: string
  note: string
  resolved: boolean
  created_at: string
  updated_at: string
}
export type StudySessionSummary = {
  id: string
  title: string
  source_kind: string
  source_name: string
  material_preview: string
  lesson_key: string
  stuck_open: number
  created_at: string
  updated_at: string
}
export type StudySession = StudySessionSummary & {
  steps: StudyStep[]
  terms: StudyTerm[]
  diagram: StudyDiagram
  quiz: StudyQuizQuestion[]
  stuck: StudyStuckPoint[]
  model_source?: string
}
export type StudyLessonSummary = {
  lesson_key: string
  sessions: number
  stuck_total: number
  stuck_open: number
  last_at: string
}

export function listStudySessions(): Promise<{
  items: StudySessionSummary[]
  count: number
  lessons: StudyLessonSummary[]
}> {
  return request('/api/study/sessions')
}

export function getStudySession(id: string): Promise<StudySession> {
  return request<StudySession>(`/api/study/sessions/${encodeURIComponent(id)}`)
}

export function createStudySession(input: {
  material?: string
  image?: string
  image_name?: string
  document?: string
  document_name?: string
  lesson_key?: string
}): Promise<StudySession> {
  return jsonPost<StudySession>('/api/study/sessions', input)
}

export function addStudyStuck(
  sessionId: string,
  input: { step_index?: number; topic?: string; note?: string },
): Promise<{ stuck: StudyStuckPoint; stuck_open: number }> {
  return jsonPost(`/api/study/sessions/${encodeURIComponent(sessionId)}/stuck`, input)
}

export function resolveStudyStuck(
  stuckId: number,
  resolved: boolean,
): Promise<{ stuck: StudyStuckPoint }> {
  return request(`/api/study/stuck/${stuckId}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ resolved }),
  })
}

export type BrandKitPost = {
  title: string
  caption: string
  image_prompt: string
}
export type BrandKitMockup = {
  name: string
  prompt: string
  url: string
}
export type BrandKitSummary = {
  id: string
  one_liner: string
  name: string
  tagline: string
  logo_url: string
  site_id: string
  site_title: string
  created_at: string
  updated_at: string
}
export type BrandKit = BrandKitSummary & {
  handle_ideas: string[]
  colors: string[]
  logo_prompt: string
  post_ideas: BrandKitPost[]
  product_mockups: BrandKitMockup[]
  site_error: string
  image_errors: string[]
}

export function listBrandKits(): Promise<{ items: BrandKitSummary[]; count: number }> {
  return request('/api/brand-kits')
}

export function getBrandKit(id: string): Promise<BrandKit> {
  return request<BrandKit>(`/api/brand-kits/${encodeURIComponent(id)}`)
}

export function createBrandKit(oneLiner: string): Promise<BrandKit> {
  return jsonPost<BrandKit>('/api/brand-kits', { one_liner: oneLiner })
}

export type PluginStatus = { ready: boolean; detail: string; missing: string[] }
export type PluginInfo = {
  id: string
  label: string
  description: string
  abilities: string[]
  surface: string
  core: boolean
  default_enabled: boolean
  enabled: boolean
  status: PluginStatus
}
export type PhoneBotStatus = {
  linked_number: string
  conversation_id: string
  plugin_enabled: boolean
  sms: { connected: boolean; provider: string; message: string; missing: string[] }
  webhook_url: string
  cloud_only: boolean
  limits: string
}

export function listPlugins(): Promise<{ items: PluginInfo[]; count: number }> {
  return request('/api/plugins')
}

export function setPluginEnabled(pluginId: string, enabled: boolean): Promise<PluginInfo> {
  return request<PluginInfo>(`/api/plugins/${encodeURIComponent(pluginId)}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ enabled }),
  })
}

export function getPhoneBotStatus(): Promise<PhoneBotStatus> {
  return request('/api/phone-bot/status')
}

export function linkPhoneNumber(phoneNumber: string): Promise<PhoneBotStatus> {
  return request<PhoneBotStatus>('/api/phone-bot/link', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ phone_number: phoneNumber }),
  })
}

export function unlinkPhoneNumber(): Promise<PhoneBotStatus> {
  return request<PhoneBotStatus>('/api/phone-bot/link', { method: 'DELETE' })
}

export type ControlRoomProposal = {
  id: string
  title: string
  reason: string
  exact_change: string
  risk: string
  status: string
  decision_note: string
  created_at: string
  decided_at: string | null
}
export type ControlRoom = {
  generated_at: string
  date: string
  owner: { id: string; name: string }
  revenue: {
    date: string
    ledger_revenue_cents: number
    ledger_entries: number
    payments_in: { currency: string; amount_cents: number }[]
    error: string
  }
  visitors: { connected: boolean; page_opens_today: number | null; note: string }
  sites: {
    total: number
    up: number
    down: number
    not_checked: number
    items: { id: string; name: string; url: string; status: string; status_code: number | null; last_checked_at: string | null }[]
    error: string
  }
  backend: { status: string; database: { backend?: string; connected?: boolean }; build: string | null; route_count: number; error: string }
  swarm: { report: Record<string, unknown> | null; error: string }
  rollback_proposals: ControlRoomProposal[]
  rollback_note: string
}

export function getControlRoom(): Promise<ControlRoom> {
  return request('/api/control-room')
}

export function requestRollback(input: {
  target: 'worker' | 'railway'
  version: string
  reason: string
}): Promise<{ proposal: ControlRoomProposal; waits_for_approval: boolean }> {
  return jsonPost('/api/control-room/rollback-request', input)
}

export type OrganizerRule = {
  name: string
  destination: string
  extensions: string[]
  keywords: string[]
}
export type OrganizerConfig = {
  source_folder: string
  fallback_destination: string
  rules: OrganizerRule[]
  updated_at?: string
}
export type LocalRunnerJob = {
  id: string
  title: string
  kind: string
  status: string
  payload: Record<string, unknown>
  result: Record<string, unknown>
  error: string
  created_at: string
  updated_at: string
  started_at: string | null
  finished_at: string | null
}
export type LocalRunnerStatus = {
  paired: boolean
  online: boolean
  state: 'online' | 'offline' | 'not_paired' | string
  token_created_at: string
  last_seen_at: string
  job_counts: Record<string, number>
  organizer_runs: number
  organizer: OrganizerConfig
  limits: string
}

export function getLocalRunnerStatus(): Promise<LocalRunnerStatus> {
  return request('/api/local-runner/status')
}

export function createLocalRunnerToken(): Promise<{ token: string; created_at: string; shown_once: boolean }> {
  return jsonPost('/api/local-runner/token', {})
}

export function saveOrganizerConfig(input: {
  source_folder: string
  fallback_destination: string
  rules: { name: string; destination: string; extensions: string; keywords: string }[]
}): Promise<OrganizerConfig> {
  const payload = {
    source_folder: input.source_folder,
    fallback_destination: input.fallback_destination,
    rules: input.rules.map((rule) => ({
      name: rule.name,
      destination: rule.destination,
      extensions: rule.extensions.split(/[,\s]+/).filter(Boolean),
      keywords: rule.keywords.split(/[,\n]+/).map((item) => item.trim()).filter(Boolean),
    })),
  }
  return request('/api/local-runner/organizer', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
}

export function listLocalRunnerWorkflows(): Promise<{ items: LocalRunnerJob[]; count: number }> {
  return request('/api/local-runner/workflows')
}

export function createLocalRunnerWorkflow(input: {
  title: string
  kind: string
  payload: Record<string, unknown>
}): Promise<LocalRunnerJob> {
  return jsonPost('/api/local-runner/workflows', input)
}

export function listOrganizerRuns(): Promise<{
  items: { id: number; source_folder: string; result: Record<string, unknown>; created_at: string }[]
  count: number
}> {
  return request('/api/local-runner/organizer/runs')
}

export type BestSelfMode = {
  enabled: boolean
}

export type BestSelfDecision = {
  id?: string | number
  step_id?: number | null
  decision: string
  reasoning: string
  plan?: Record<string, unknown>[]
  source?: string
  created_at?: string
}

export type BestSelfStep = {
  id: number
  goal_id?: string
  step_index: number
  action_index?: number
  role: string
  status: string
  title?: string
  summary?: string
  attempt?: number
  input?: Record<string, unknown>
  output?: Record<string, unknown>
  error?: string
  created_at?: string
  finished_at?: string | null
}

export type BestSelfGoal = {
  id: string
  title: string
  goal: string
  status: string
  outcome: string
  error: string
  plan: Record<string, unknown>[]
  approval_ids: string[]
  steps: BestSelfStep[]
  decisions: BestSelfDecision[]
  decision: BestSelfDecision | null
  created_at: string
  updated_at: string
}

export function getBestSelfMode(): Promise<BestSelfMode> {
  return request<BestSelfMode>('/api/best-self/mode')
}

export function setBestSelfMode(enabled: boolean): Promise<BestSelfMode> {
  return request<BestSelfMode>('/api/best-self/mode', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ enabled }),
  })
}

export function listBestSelfGoals(): Promise<{ items: BestSelfGoal[]; count: number }> {
  return request<{ items: BestSelfGoal[]; count: number }>('/api/best-self/goals')
}

export function getBestSelfGoal(id: string): Promise<BestSelfGoal> {
  return request<BestSelfGoal>(`/api/best-self/goals/${encodeURIComponent(id)}`)
}

export function startBestSelfGoal(input: {
  goal: string
  title?: string | null
}): Promise<BestSelfGoal> {
  return jsonPost<BestSelfGoal>('/api/best-self/goals', input)
}

export function resumeBestSelfGoal(id: string): Promise<BestSelfGoal> {
  return jsonPost<BestSelfGoal>(`/api/best-self/goals/${encodeURIComponent(id)}/resume`, {})
}

export function updateGoal(
  goalId: string,
  input: { title?: string; target_date?: string | null; done?: boolean },
): Promise<Goal> {
  return jsonPatch<Goal>(`/api/personal/goals/${encodeURIComponent(goalId)}`, input)
}

export function deleteGoal(goalId: string): Promise<void> {
  return request<void>(`/api/personal/goals/${encodeURIComponent(goalId)}`, {
    method: 'DELETE',
  })
}

export function listPartners(): Promise<Partner[]> {
  return request<Partner[]>('/api/partners')
}

export function createPartner(input: PartnerInput): Promise<Partner> {
  return jsonPost<Partner>('/api/partners', input)
}

export function getPartner(partnerId: string): Promise<PartnerDetail> {
  return request<PartnerDetail>(`/api/partners/${encodeURIComponent(partnerId)}`)
}

export function updatePartner(
  partnerId: string,
  input: Partial<PartnerInput>,
): Promise<Partner> {
  return jsonPatch<Partner>(`/api/partners/${encodeURIComponent(partnerId)}`, input)
}

export function addPartnerInteraction(
  partnerId: string,
  input: { occurred_on: string; summary: string },
): Promise<PartnerInteraction> {
  return jsonPost<PartnerInteraction>(
    `/api/partners/${encodeURIComponent(partnerId)}/interactions`,
    input,
  )
}

export function deletePartner(partnerId: string): Promise<void> {
  return request<void>(`/api/partners/${encodeURIComponent(partnerId)}`, {
    method: 'DELETE',
  })
}

export function getPipelineOverview(): Promise<{
  settings: PipelineSettings
  jobs: PipelineJob[]
}> {
  return request<{ settings: PipelineSettings; jobs: PipelineJob[] }>(
    '/api/pipeline/overview',
  )
}

export function updatePipelineSettings(
  input: Partial<PipelineSettings>,
): Promise<{ settings: PipelineSettings }> {
  return jsonPatch<{ settings: PipelineSettings }>(
    '/api/pipeline/settings',
    input,
  )
}

export function runPipelineNow(): Promise<Record<string, unknown>> {
  return jsonPost<Record<string, unknown>>('/api/pipeline/run', {
    force_discovery: true,
  })
}

export type BuiltSiteStatus = 'ready' | 'failed'

export type SiteDnsRecord = {
  type: string
  name: string
  target: string
  proxied?: boolean | null
  note?: string
}

export type SiteDomainStatus =
  | 'none'
  | 'pending_dns'
  | 'live'
  | 'failed'
  | 'unpublished'

export type SiteDomainResult = {
  site_id: string
  domain: string | null
  status: SiteDomainStatus
  connected: boolean
  live_url: string | null
  worker_url: string | null
  zone_in_account: boolean
  dns_records: SiteDnsRecord[]
  nameservers: string[]
  instructions: string | null
  customer_message: string | null
  message: string | null
  error: string | null
  checked_at: string | null
  cost?: MoneyCost | null
}

export type DesignTasteViolation = {
  rule: string
  message: string
  location: string
}

export type DesignTasteResult = {
  checked?: boolean
  static_checked?: boolean
  screenshot_checked?: boolean
  browser_available?: boolean
  browser_reason?: string
  passed?: boolean
  needs_work?: boolean
  status?: string
  violation_count?: number
  violations?: DesignTasteViolation[]
}

export type SiteReview = {
  site_id: string
  title: string
  kind: string
  customer: string
  site_type: string
  guide_passed: boolean
  guide_applicable: boolean
  guide_missing: string[]
  design_taste?: DesignTasteResult
  owner_approved: boolean
  owner_approved_at: string | null
  published: boolean
  publish_status: string
  updated_at: string
}

export type SiteLesson = {
  id: number
  site_id: string
  site_name: string
  customer: string
  site_type: string
  guide_passed: boolean
  guide_missing: string[]
  lesson: string
  day: string
  created_at: string
}

export type SiteRejectResult = {
  site: BuiltSite
  lesson: SiteLesson
}

export type SiteWatch = {
  id: string
  site_id: string
  name: string
  url: string
  price_cents: number | null
  currency: string
  price_text: string
  on_sale: boolean
  source: string
  last_checked_at: string | null
  last_error: string | null
  created_at: string
  updated_at: string
}

export type SiteWatchChange = {
  id: number
  site_id: string
  watch_id: string
  product_name: string
  url: string
  change_type: string
  old_price_cents: number | null
  new_price_cents: number | null
  old_price_text: string
  new_price_text: string
  old_on_sale: boolean
  new_on_sale: boolean
  note: string
  status: 'applied' | 'failed' | string
  error: string | null
  created_at: string
}

export type SiteWatchCheckResult = {
  site: BuiltSite
  checked: number
  changed: number
  applied: number
  failed: number
  errors: string[]
  message: string
}

export type BuiltSiteSummary = {
  id: string
  title: string
  prompt: string
  status: BuiltSiteStatus
  error: string | null
  model: string
  provider: string
  kind?: 'site' | 'app' | string
  vibe?: string | null
  preset?: string | null
  reviewed?: boolean
  review_changed?: boolean
  published: boolean
  slug: string | null
  published_at: string | null
  publish_provider?: string
  worker_name?: string
  worker_url?: string
  publish_status?: string
  publish_error?: string | null
  last_published_at?: string | null
  custom_domain?: string
  domain_status?: string
  domain_zone_id?: string
  domain_zone_name?: string
  domain_worker_domain_id?: string
  domain_error?: string | null
  domain_checked_at?: string | null
  domain_connected_at?: string | null
  domain_dns_records?: SiteDnsRecord[]
  watch_count?: number
  sale_watch_last_checked_at?: string | null
  sale_watch_error?: string | null
  sale_watch_last_note?: string
  sale_watch_last_changed_at?: string | null
  draft?: boolean
  source_quote_id?: string | null
  source_lead_id?: string | null
  source_thread_id?: string | null
  launch_ready?: boolean
  launch_ready_at?: string | null
  owner_approved?: boolean
  owner_approved_at?: string | null
  checklist_checked_at?: string | null
  checklist_required_failed?: number
  checklist_recommended_failed?: number
  design_taste?: DesignTasteResult
  created_at: string
  updated_at: string
}

export type LaunchChecklistPoint = {
  id: number
  title: string
  why: string
  must_contain: string
  severity: 'required' | 'recommended'
  passed: boolean
  reason: string
  auto_fixable: boolean
}

export type LaunchChecklistResult = {
  points: LaunchChecklistPoint[]
  total: number
  passed: boolean
  launch_ready: boolean
  required_failed: number[]
  recommended_failed: number[]
  required_total: number
  recommended_total: number
  auto_fixable_ids: number[]
  checked_at?: string | null
}

export type SiteLock = {
  active: boolean
  kind: 'revise' | 'review' | 'rebuild' | string
  actor: string
  started_at: string | null
  expires_at: string | null
}

export type SitePendingEdit = {
  html: string
  saved_at: string | null
  actor: string
}

export type SiteMergeItem = {
  block_id: string
  label: string
  reason: string
  text: string
}

export type SiteMergeConflict = {
  block_id: string
  label: string
  hand: string
  generated: string
  chosen: 'hand' | 'generated'
}

export type SiteMerge = {
  kind: string
  actor: string
  created_at: string | null
  merged: SiteMergeItem[]
  conflicts: SiteMergeConflict[]
  note: string
}

export type BuiltSite = BuiltSiteSummary & {
  html: string
  checklist?: LaunchChecklistResult | null
  watches?: SiteWatch[]
  watch_changes?: SiteWatchChange[]
  cost?: MoneyCost | null
  lock?: SiteLock | null
  pending_edit?: SitePendingEdit | null
  merge?: SiteMerge | null
}

export function chooseSiteMergeConflict(
  siteId: string,
  input: { block_id: string; choice: 'hand' | 'generated' },
): Promise<BuiltSite> {
  return jsonPost<BuiltSite>(
    `/api/built-sites/${encodeURIComponent(siteId)}/merge/conflict`,
    input,
  )
}

export function dismissSiteMerge(siteId: string): Promise<BuiltSite> {
  return jsonPost<BuiltSite>(
    `/api/built-sites/${encodeURIComponent(siteId)}/merge/dismiss`,
    {},
  )
}

export async function getBuiltSiteChecklist(
  siteId: string,
): Promise<LaunchChecklistResult> {
  return request<LaunchChecklistResult>(
    `/api/built-sites/${encodeURIComponent(siteId)}/checklist`,
  )
}

export async function runBuiltSiteChecklist(
  siteId: string,
): Promise<LaunchChecklistResult> {
  return jsonPost<LaunchChecklistResult>(
    `/api/built-sites/${encodeURIComponent(siteId)}/checklist/run`,
    {},
  )
}

export type SiteChecklistFixResult = {
  site: BuiltSite
  checklist: LaunchChecklistResult
  fixed_ids: number[]
  remaining_required: number[]
  remaining_recommended: number[]
  risky_gaps: number[]
}

export async function fixBuiltSiteChecklist(
  siteId: string,
): Promise<SiteChecklistFixResult> {
  return jsonPost<SiteChecklistFixResult>(
    `/api/built-sites/${encodeURIComponent(siteId)}/checklist/fix`,
    {},
  )
}

export async function markBuiltSiteLaunchReady(
  siteId: string,
): Promise<BuiltSite> {
  return jsonPost<BuiltSite>(
    `/api/built-sites/${encodeURIComponent(siteId)}/launch-ready`,
    {},
  )
}

/** Full shareable URL for a published site, pointed at the backend. */
export function builtSitePublicUrl(slug: string): string {
  const path = apiUrl(`/s/${encodeURIComponent(slug)}`)
  if (/^https?:\/\//i.test(path)) return path
  if (typeof window === 'undefined') return path
  return new URL(path, window.location.origin).toString()
}

export function listBuiltSites(): Promise<BuiltSiteSummary[]> {
  return request<BuiltSiteSummary[]>('/api/built-sites')
}

export function getBuiltSite(siteId: string): Promise<BuiltSite> {
  return request<BuiltSite>(`/api/built-sites/${encodeURIComponent(siteId)}`)
}

export function buildBuiltSite(
  input: {
    prompt: string
    kind?: 'site' | 'app' | null
    preset?: string | null
    vibe?: string | null
    source_quote_id?: string | null
    source_lead_id?: string | null
    source_thread_id?: string | null
    model?: string | null
  },
  signal?: AbortSignal,
): Promise<BuiltSite> {
  return request<BuiltSite>('/api/built-sites', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(input),
    signal,
  })
}

export type SiteReviewResult = {
  site: BuiltSite
  reviewed: boolean
  changed: boolean
  notes: string[]
  issues: string[]
  used_vision: boolean
}

export function reviewBuiltSite(
  siteId: string,
  input: {
    audit?: Record<string, unknown> | null
    screenshot?: string | null
    model?: string | null
  },
  signal?: AbortSignal,
): Promise<SiteReviewResult> {
  return request<SiteReviewResult>(
    `/api/built-sites/${encodeURIComponent(siteId)}/review`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(input),
      signal,
    },
  )
}

export function saveBuiltSite(
  siteId: string,
  input: { html: string },
): Promise<BuiltSite> {
  return jsonPatch<BuiltSite>(`/api/built-sites/${encodeURIComponent(siteId)}`, input)
}

export function reviseBuiltSite(
  siteId: string,
  input:
    | { mode: 'different'; model?: string | null }
    | { mode: 'section'; section: string; model?: string | null }
    | { mode: 'followup'; instruction: string; model?: string | null },
): Promise<BuiltSite> {
  return jsonPost<BuiltSite>(
    `/api/built-sites/${encodeURIComponent(siteId)}/revise`,
    input,
  )
}

export type SiteImageAsset = {
  id: string
  url: string
  alt: string
  section: string
  prompt: string
  width: number
  height: number
  size_bytes: number
  provider: string
  mime_type: string
}

export type SiteImageResult = {
  asset: SiteImageAsset
  site: BuiltSite
  inserted: boolean
  count: number
  limit: number
}

export function generateBuiltSiteImage(
  siteId: string,
  input: {
    section: string
    prompt?: string
    alt?: string
    width?: number
    height?: number
    style?: string
    seed?: number
    insert?: boolean
  },
): Promise<SiteImageResult> {
  return jsonPost<SiteImageResult>(
    `/api/built-sites/${encodeURIComponent(siteId)}/images`,
    input,
  )
}

export function duplicateBuiltSite(siteId: string): Promise<BuiltSite> {
  return jsonPost<BuiltSite>(
    `/api/built-sites/${encodeURIComponent(siteId)}/duplicate`,
    {},
  )
}

export function deleteBuiltSite(siteId: string): Promise<void> {
  return request<void>(`/api/built-sites/${encodeURIComponent(siteId)}`, {
    method: 'DELETE',
  })
}

export function publishBuiltSite(
  siteId: string,
  approveCost: boolean = false,
): Promise<BuiltSite> {
  return jsonPost<BuiltSite>(
    `/api/built-sites/${encodeURIComponent(siteId)}/publish`,
    approveCost ? { approve_cost: true } : {},
  )
}

export function unpublishBuiltSite(siteId: string): Promise<BuiltSite> {
  return jsonPost<BuiltSite>(
    `/api/built-sites/${encodeURIComponent(siteId)}/unpublish`,
    {},
  )
}

export function updateBuiltSiteWorkerName(
  siteId: string,
  workerName: string,
): Promise<BuiltSite> {
  return jsonPatch<BuiltSite>(
    `/api/built-sites/${encodeURIComponent(siteId)}/worker-name`,
    { worker_name: workerName },
  )
}

export function connectBuiltSiteDomain(
  siteId: string,
  domain: string,
  approveCost: boolean = false,
): Promise<SiteDomainResult> {
  return jsonPost<SiteDomainResult>(
    `/api/built-sites/${encodeURIComponent(siteId)}/domain`,
    { domain, ...(approveCost ? { approve_cost: true } : {}) },
  )
}

export function disconnectBuiltSiteDomain(
  siteId: string,
): Promise<SiteDomainResult> {
  return request<SiteDomainResult>(
    `/api/built-sites/${encodeURIComponent(siteId)}/domain`,
    { method: 'DELETE' },
  )
}

export function getBuiltSiteDomainStatus(
  siteId: string,
): Promise<SiteDomainResult> {
  return request<SiteDomainResult>(
    `/api/built-sites/${encodeURIComponent(siteId)}/domain/status`,
  )
}

export function addBuiltSiteWatch(
  siteId: string,
  input: { name?: string; url: string },
): Promise<BuiltSite> {
  return jsonPost<BuiltSite>(
    `/api/built-sites/${encodeURIComponent(siteId)}/watches`,
    input,
  )
}

export function updateBuiltSiteWatch(
  siteId: string,
  watchId: string,
  input: { name?: string; url: string },
): Promise<BuiltSite> {
  return jsonPatch<BuiltSite>(
    `/api/built-sites/${encodeURIComponent(siteId)}/watches/${encodeURIComponent(watchId)}`,
    input,
  )
}

export function deleteBuiltSiteWatch(
  siteId: string,
  watchId: string,
): Promise<BuiltSite> {
  return request<BuiltSite>(
    `/api/built-sites/${encodeURIComponent(siteId)}/watches/${encodeURIComponent(watchId)}`,
    { method: 'DELETE' },
  )
}

export function checkBuiltSiteWatches(
  siteId: string,
): Promise<SiteWatchCheckResult> {
  return jsonPost<SiteWatchCheckResult>(
    `/api/built-sites/${encodeURIComponent(siteId)}/watches/check`,
    {},
  )
}

export function getSiteReview(siteId: string): Promise<SiteReview> {
  return request<SiteReview>(
    `/api/admin/site-reviews/${encodeURIComponent(siteId)}`,
  )
}

export function approveSiteReview(
  siteId: string,
  approveCost: boolean = false,
): Promise<BuiltSite> {
  return jsonPost<BuiltSite>(
    `/api/admin/site-reviews/${encodeURIComponent(siteId)}/approve`,
    approveCost ? { approve_cost: true } : {},
  )
}

export function rejectSiteReview(
  siteId: string,
  lesson: string,
): Promise<SiteRejectResult> {
  return jsonPost<SiteRejectResult>(
    `/api/admin/site-reviews/${encodeURIComponent(siteId)}/reject`,
    { lesson },
  )
}

export function listSiteLessons(): Promise<SiteLesson[]> {
  return request<SiteLesson[]>('/api/admin/site-lessons')
}

export function deleteSiteLesson(lessonId: number): Promise<void> {
  return request<void>(`/api/admin/site-lessons/${lessonId}`, { method: 'DELETE' })
}

export function listWebsites(): Promise<Website[]> {
  return request<Website[]>('/api/websites')
}

export function createWebsite(input: {
  name: string
  url: string
}): Promise<Website> {
  return jsonPost<Website>('/api/websites', input)
}

export function updateWebsite(
  websiteId: string,
  input: { name?: string; url?: string },
): Promise<Website> {
  return jsonPatch<Website>(`/api/websites/${encodeURIComponent(websiteId)}`, input)
}

export function deleteWebsite(websiteId: string): Promise<void> {
  return request<void>(`/api/websites/${encodeURIComponent(websiteId)}`, {
    method: 'DELETE',
  })
}

export function checkWebsite(websiteId: string): Promise<Website> {
  return jsonPost<Website>(
    `/api/websites/${encodeURIComponent(websiteId)}/check`,
    {},
  )
}

export function findAcrossWorkspace(query: string): Promise<FinderResult> {
  return request<FinderResult>(`/api/finder?q=${encodeURIComponent(query.trim())}`)
}

export function removeThreadMember(
  threadId: string,
  memberId: string,
): Promise<void> {
  return request<void>(
    `/api/threads/${encodeURIComponent(threadId)}/members/${encodeURIComponent(memberId)}`,
    { method: 'DELETE' },
  )
}

export function getModelStatus(): Promise<ModelStatus> {
  return request<ModelStatus>('/api/status')
}

export function getRouterStats(): Promise<RouterStats> {
  return request<RouterStats>('/api/router/stats')
}

export function runModelCheck(provider?: string | null): Promise<ModelScoreboard> {
  return request<ModelScoreboard>('/api/router/model-check/run', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ provider: provider || null }),
  })
}

export function getRouterModelLists(): Promise<RouterModelLists> {
  return request<RouterModelLists>('/api/router/models')
}

export function addRouterKey(
  label: string,
  provider: string,
  apiKey: string,
  baseUrl?: string,
  model?: string,
): Promise<RouterKey> {
  return request<RouterKey>('/api/router/keys', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      label,
      provider,
      api_key: apiKey,
      base_url: baseUrl?.trim() || null,
      model: model?.trim() || null,
    }),
  })
}

export function deleteRouterKey(keyId: string): Promise<void> {
  return request<void>(`/api/router/keys/${encodeURIComponent(keyId)}`, { method: 'DELETE' })
}

export type CustomProviderInput = {
  name: string
  base_url: string
  api_key: string
  models: string[]
  primary: boolean
}

export function addCustomProvider(input: CustomProviderInput): Promise<RouterKey> {
  return request<RouterKey>('/api/router/custom-providers', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(input),
  })
}

export function deleteCustomProvider(providerId: string): Promise<void> {
  return request<void>(`/api/router/custom-providers/${encodeURIComponent(providerId)}`, {
    method: 'DELETE',
  })
}

export function testCustomProvider(
  providerId: string,
  model?: string,
): Promise<RouterTestResult> {
  return request<RouterTestResult>(
    `/api/router/custom-providers/${encodeURIComponent(providerId)}/test`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ model: model?.trim() || null }),
    },
  )
}

export function refreshCustomProvider(providerId: string): Promise<RouterKey> {
  return request<RouterKey>(
    `/api/router/custom-providers/${encodeURIComponent(providerId)}/refresh`,
    { method: 'POST' },
  )
}

export function addCustomProviderModel(
  providerId: string,
  model: string,
): Promise<RouterKey> {
  return request<RouterKey>(
    `/api/router/custom-providers/${encodeURIComponent(providerId)}/models`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ model }),
    },
  )
}

export function setCustomProviderModel(
  providerId: string,
  model: string,
): Promise<RouterKey> {
  return request<RouterKey>(
    `/api/router/custom-providers/${encodeURIComponent(providerId)}/model`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ model }),
    },
  )
}

export function setCustomProviderPrimary(
  providerId: string,
  primary: boolean,
): Promise<RouterKey> {
  return request<RouterKey>(
    `/api/router/custom-providers/${encodeURIComponent(providerId)}/primary`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ primary }),
    },
  )
}

export function grabFreeKeys(seconds = 300): Promise<KeyGrabStart> {
  return request<KeyGrabStart>('/api/router/grab', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ seconds }),
  })
}

export function setRouterMode(mode: RoutingMode): Promise<{ mode: RoutingMode }> {
  return request<{ mode: RoutingMode }>('/api/router/mode', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ mode }),
  })
}

export function testRouter(mode?: RoutingMode): Promise<RouterTestResult> {
  return request<RouterTestResult>('/api/router/test', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ mode: mode ?? null }),
  })
}

export function getRouterCatalog(): Promise<RouterProviderCatalog> {
  return request<RouterProviderCatalog>('/api/router/catalog')
}

export function resetRouterProviderUsage(
  providerId: string,
): Promise<RouterProviderUsage> {
  return request<RouterProviderUsage>(
    `/api/router/usage/${encodeURIComponent(providerId)}/reset`,
    { method: 'POST' },
  )
}

export function connectRouterProvider(
  providerId: string,
  apiKey: string,
  label?: string,
  model?: string,
  baseUrl?: string,
): Promise<RouterCatalogAction> {
  return request<RouterCatalogAction>(
    `/api/router/catalog/providers/${encodeURIComponent(providerId)}/connect`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        api_key: apiKey.trim(),
        label: label?.trim() || null,
        model: model?.trim() || null,
        base_url: baseUrl?.trim() || null,
      }),
    },
  )
}

export function addRouterCatalogModel(
  providerId: string,
  model: string,
): Promise<RouterCatalogModelResult> {
  return request<RouterCatalogModelResult>(
    `/api/router/catalog/providers/${encodeURIComponent(providerId)}/models`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ model: model.trim() }),
    },
  )
}

export function getRouterPicker(): Promise<RouterPicker> {
  return request<RouterPicker>('/api/router/picker')
}

export function testRouterProvider(
  providerId: string,
  model?: string,
): Promise<RouterCatalogAction> {
  return request<RouterCatalogAction>(
    `/api/router/catalog/providers/${encodeURIComponent(providerId)}/test`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ model: model?.trim() || null }),
    },
  )
}

export function enableRouterProvider(providerId: string): Promise<RouterCatalogAction> {
  return request<RouterCatalogAction>(
    `/api/router/catalog/providers/${encodeURIComponent(providerId)}/enable`,
    { method: 'POST' },
  )
}

export function getLinkAllStatus(): Promise<LinkAllStatus> {
  return request<LinkAllStatus>('/api/router/link-all')
}

export function startLinkAllOAuth(
  providerId: string,
  returnUrl: string,
): Promise<{ provider: string; authorize_url: string; state: string }> {
  return request<{ provider: string; authorize_url: string; state: string }>(
    `/api/router/link-all/oauth/${encodeURIComponent(providerId)}/start`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ return_url: returnUrl }),
    },
  )
}

export function completeLinkAllOAuth(
  providerId: string,
  state: string,
  code: string,
): Promise<LinkAllStatus> {
  return request<LinkAllStatus>(
    `/api/router/link-all/oauth/${encodeURIComponent(providerId)}/complete`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ state, code }),
    },
  )
}

export function skipLinkAllProvider(providerId: string): Promise<LinkAllStatus> {
  return request<LinkAllStatus>(
    `/api/router/link-all/${encodeURIComponent(providerId)}/skip`,
    { method: 'POST' },
  )
}

export function retryLinkAllProvider(providerId: string): Promise<LinkAllStatus> {
  return request<LinkAllStatus>(
    `/api/router/link-all/${encodeURIComponent(providerId)}/retry`,
    { method: 'POST' },
  )
}

export function connectLinkAllKey(
  providerId: string,
  apiKey: string,
  label?: string,
): Promise<LinkAllKeyResult> {
  return request<LinkAllKeyResult>(
    `/api/router/link-all/${encodeURIComponent(providerId)}/key`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        api_key: apiKey.trim(),
        label: label?.trim() || null,
      }),
    },
  )
}

export function removeRouterProvider(providerId: string): Promise<RouterCatalogRemove> {
  return request<RouterCatalogRemove>(
    `/api/router/catalog/providers/${encodeURIComponent(providerId)}`,
    { method: 'DELETE' },
  )
}

export function deleteRouterProviderKey(
  providerId: string,
  keyId: string,
): Promise<RouterCatalogRemove> {
  return request<RouterCatalogRemove>(
    `/api/router/catalog/providers/${encodeURIComponent(providerId)}/keys/${encodeURIComponent(keyId)}`,
    { method: 'DELETE' },
  )
}

export function getRouterApiKeys(): Promise<RouterApiKey[]> {
  return request<RouterApiKey[]>('/api/router/api-keys')
}

export function createRouterApiKey(
  name: string,
  rateLimitPerMinute = 60,
): Promise<RouterApiKeyCreated> {
  return request<RouterApiKeyCreated>('/api/router/api-keys', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name, rate_limit_per_minute: rateLimitPerMinute }),
  })
}

export function revokeRouterApiKey(keyId: string): Promise<void> {
  return request<void>(`/api/router/api-keys/${encodeURIComponent(keyId)}`, {
    method: 'DELETE',
  })
}

export function getRouterRequests(params: {
  provider?: string
  status?: string
  limit?: number
} = {}): Promise<RouterRequests> {
  const query = new URLSearchParams()
  if (params.provider && params.provider !== 'all') {
    query.set('provider', params.provider)
  }
  if (params.status && params.status !== 'all') {
    query.set('status', params.status)
  }
  if (params.limit) {
    query.set('limit', String(params.limit))
  }
  const suffix = query.toString() ? `?${query.toString()}` : ''
  return request<RouterRequests>(`/api/router/requests${suffix}`)
}

export function getRouterCombos(): Promise<RouterCombos> {
  return request<RouterCombos>('/api/router/combos')
}

export function saveRouterCombo(
  task: string,
  chain: Array<{ provider: string; model: string }>,
): Promise<RouterCombos> {
  return request<RouterCombos>(`/api/router/combos/${encodeURIComponent(task)}`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ chain }),
  })
}

export function resetRouterCombo(task: string): Promise<RouterCombos> {
  return request<RouterCombos>(`/api/router/combos/${encodeURIComponent(task)}`, {
    method: 'DELETE',
  })
}

export function syncOmniRouteCatalog(): Promise<OmniRouteSyncState> {
  return request<OmniRouteSyncState>('/api/router/catalog/omniroute/sync', {
    method: 'POST',
  })
}

export function applyOmniRouteUpdates(ids?: string[]): Promise<OmniRouteSyncState> {
  return request<OmniRouteSyncState>('/api/router/catalog/omniroute/apply', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ids: ids ?? null }),
  })
}

export type OmniRouteBridgeStatus = {
  configured: boolean
  url: string
  gateway_url: string
  connected: boolean
  auth_ok: boolean
  providers: number
  combos: number
  api_keys: number
  version: string | null
  error: string | null
}

export function getOmniRouteBridgeStatus(): Promise<OmniRouteBridgeStatus> {
  return request<OmniRouteBridgeStatus>('/api/router/omniroute/status')
}

export function launchOmniRouteConsole(next = '/dashboard'): Promise<{ url: string; expires_in: number }> {
  return request<{ url: string; expires_in: number }>('/api/router/omniroute/launch', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ next }),
  })
}

export type NexusRoutePull = {
  pulled: number
  keys_added: number
  combos: number
  skipped: number
  failed: number
  results: Array<{ source: string; status: string; detail: string }>
  pulled_at: string | null
}

export function pullNexusRouteProviders(): Promise<NexusRoutePull> {
  return request<NexusRoutePull>('/api/router/nexusroute/pull', {
    method: 'POST',
  })
}

export type EmailStatus = 'draft' | 'sent' | 'failed'

export type EmailItem = {
  id: string
  instruction: string
  to: string
  subject: string
  body: string
  status: EmailStatus
  revision: number
  error: string | null
  provider_message_id: string | null
  thread_id?: string | null
  provider?: string
  auto_sent?: boolean
  in_reply_to?: string | null
  company_id?: string | null
  company_name?: string | null
  created_at: string
  updated_at: string
  sent_at: string | null
}

export type EmailProvider = 'agentmail' | 'resend' | 'smtp'

export type EmailAccountSettings = {
  configured: boolean
  provider: EmailProvider
  from_email: string
  from_name: string
  masked_key: string
  updated_at: string | null
  host: string
  port: number
  username: string
  tls: boolean
  password_set: boolean
  masked_password: string
  shared?: boolean
  inbox_id?: string
  legacy_configured?: boolean
  legacy?: {
    provider: string
    from_email: string
    from_name: string
    masked_key: string
    updated_at: string | null
  } | null
  ramp_limits?: Record<string, number>
  last_sync_at?: string | null
  last_sync_error?: string | null
}

export type EmailConnectionTest = {
  ok: boolean
  message: string
}

export type EmailMessage = {
  id: string
  message_id: string
  thread_id: string
  direction: 'inbound' | 'outbound'
  from_email: string
  from_name: string
  to: string[]
  subject: string
  body: string
  preview: string
  timestamp: string
  in_reply_to: string | null
  auto_reply: boolean
  auto_reply_status: string
  auto_reply_error: string | null
  reply_email_id: string | null
  reply_message_id: string | null
  matched_company_id: string | null
  matched_company_name: string | null
  matched_user_id: string | null
  labels: string[]
  created_at: string | null
  updated_at: string | null
}

export type EmailThread = {
  thread_id: string
  subject: string
  counterparty_email: string
  counterparty_name: string
  matched_company_id: string | null
  matched_company_name: string | null
  matched_user_id: string | null
  last_message_at: string
  last_direction: string
  unread_count: number
  latest_auto_reply_status: string
  latest_auto_reply_error: string | null
  needs_attention: boolean
  messages: EmailMessage[]
  created_at: string | null
  updated_at: string | null
}

export type EmailSyncResult = {
  ok: boolean
  configured: boolean
  checked: number
  new_messages: number
  auto_replied: number
  errors: string[]
  last_checked_at: string | null
  message: string
}

export function listEmails(): Promise<EmailItem[]> {
  return request<EmailItem[]>('/api/email')
}

export function createEmailDraft(
  instruction: string,
  options: { send?: boolean } = {},
): Promise<EmailItem> {
  const body = options.send ? { instruction, send: true } : { instruction }
  return request<EmailItem>('/api/email/drafts', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
}

export function listEmailThreads(): Promise<EmailThread[]> {
  return request<EmailThread[]>('/api/email/threads')
}

export function getEmailThread(threadId: string): Promise<EmailThread> {
  return request<EmailThread>(`/api/email/threads/${encodeURIComponent(threadId)}`)
}

export function markEmailThreadRead(threadId: string): Promise<EmailThread> {
  return request<EmailThread>(
    `/api/email/threads/${encodeURIComponent(threadId)}/read`,
    { method: 'POST' },
  )
}

export function checkEmailNow(): Promise<EmailSyncResult> {
  return request<EmailSyncResult>('/api/email/check', { method: 'POST' })
}

export function replyToEmailMessage(messageId: string): Promise<EmailMessage> {
  return request<EmailMessage>(
    `/api/email/messages/${encodeURIComponent(messageId)}/reply`,
    { method: 'POST' },
  )
}

export function updateEmailDraft(
  emailId: string,
  input: { to?: string; subject?: string; body?: string },
): Promise<EmailItem> {
  return request<EmailItem>(`/api/email/${encodeURIComponent(emailId)}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(input),
  })
}

export function reviseEmailDraft(
  emailId: string,
  change: string,
): Promise<EmailItem> {
  return request<EmailItem>(`/api/email/${encodeURIComponent(emailId)}/revise`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ change, regenerate: false }),
  })
}

export function regenerateEmailDraft(emailId: string): Promise<EmailItem> {
  return request<EmailItem>(`/api/email/${encodeURIComponent(emailId)}/revise`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ change: null, regenerate: true }),
  })
}

export function sendEmailDraft(
  emailId: string,
  revision: number,
): Promise<EmailItem> {
  return request<EmailItem>(`/api/email/${encodeURIComponent(emailId)}/send`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ approved: true, revision }),
  })
}

export function getEmailSettings(): Promise<EmailAccountSettings> {
  return request<EmailAccountSettings>('/api/email/settings')
}

export function saveEmailSettings(input: {
  provider: EmailProvider
  api_key?: string | null
  from_email: string
  from_name: string
  host?: string
  port?: number
  username?: string
  password?: string | null
  tls?: boolean
}): Promise<EmailAccountSettings> {
  return request<EmailAccountSettings>('/api/email/settings', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(input),
  })
}

export function testEmailSmtpConnection(input: {
  host: string
  port: number
  username: string
  password?: string | null
  tls: boolean
}): Promise<EmailConnectionTest> {
  return request<EmailConnectionTest>('/api/email/settings/test', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(input),
  })
}

export function deleteEmailSettings(): Promise<void> {
  return request<void>('/api/email/settings', { method: 'DELETE' })
}

export type NexusPass = {
  id: number
  trigger: string
  status: 'ok' | 'error'
  started_at: string
  finished_at: string
  checked: Record<string, number>
  did: string[]
  needs: string[]
  notified: number
  summary: string
}

export type NexusNotice = {
  id: number
  kind: string
  priority: 'low' | 'normal' | 'urgent'
  title: string
  body: string
  action_url: string
  action_label: string
  push_status: string
  pushed_at: string | null
  seen_at: string | null
  created_at: string
}

export type NexusUndo = {
  id: string
  action: string
  description: string
  where: string
  entity_type: string
  entity_id?: string
  created_at: string
  expires_at: string
  status?: string
}

export type NexusUndoResult = {
  ok: boolean
  message: string
  undone_id: string
  description?: string
}

export type NexusActivity = {
  passes: NexusPass[]
  notices: NexusNotice[]
  timezone: string
  undo?: NexusUndo[]
  undo_window_days?: number
}

export function getNexusActivity(): Promise<NexusActivity> {
  return request<NexusActivity>('/api/autonomy/activity')
}

export function undoNexusChange(undoId: string): Promise<NexusUndoResult> {
  return request<NexusUndoResult>(`/api/undo/${encodeURIComponent(undoId)}`, {
    method: 'POST',
  })
}

export type Paste = {
  id: string
  title: string
  note: string
  body: string
  source: string
  character_count: number
  created_at: string
  updated_at: string
}

export function listPastes(query: string = ''): Promise<Paste[]> {
  const cleaned = query.trim()
  return request<Paste[]>(
    `/api/pastes${cleaned ? `?q=${encodeURIComponent(cleaned)}` : ''}`,
  )
}

export function getPaste(pasteId: string): Promise<Paste> {
  return request<Paste>(`/api/pastes/${encodeURIComponent(pasteId)}`)
}

export function createPaste(input: {
  body: string
  note?: string
  title?: string
}): Promise<Paste> {
  return request<Paste>('/api/pastes', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(input),
  })
}

export function updatePaste(
  pasteId: string,
  input: { title?: string; note?: string; body?: string },
): Promise<Paste> {
  return request<Paste>(`/api/pastes/${encodeURIComponent(pasteId)}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(input),
  })
}

export function deletePaste(pasteId: string): Promise<void> {
  return request<void>(`/api/pastes/${encodeURIComponent(pasteId)}`, {
    method: 'DELETE',
  })
}

export type LongJobStatus = 'running' | 'paused' | 'finished' | 'failed'
export type LongJobScope = 'builder' | 'researcher'

export type LongJobStep = {
  index: number
  key: string
  title: string
  status: 'pending' | 'done' | 'failed'
  result: unknown
  summary: string
  error: string
  attempts: number
  started_at: string | null
  finished_at: string | null
}

export type LongJob = {
  id: string
  user_id: string
  kind: string
  kind_label: string
  scope: LongJobScope
  name: string
  prompt: string
  customer: string
  status: LongJobStatus
  state_label: string
  progress_label: string
  steps_done: number
  total_steps: number
  failed_step: number | null
  error: string
  stop_requested: boolean
  steps: LongJobStep[]
  created_at: string | null
  updated_at: string | null
  finished_at: string | null
  /** Fields sent by the backend worker. Older backends leave them out. */
  last_step_at?: string | null
  next_attempt_at?: string | null
  lease_expires_at?: string | null
  worker_id?: string
  run_in_background?: boolean
  tab_closed_label?: string
}

export type LongJobSettings = {
  run_in_background: boolean
}

export type LongJobList = {
  items: LongJob[]
  count: number
  total: number
  all: boolean
}

export function listLongJobs(scope?: LongJobScope): Promise<LongJobList> {
  return request<LongJobList>(
    `/api/jobs${scope ? `?scope=${encodeURIComponent(scope)}` : ''}`,
  )
}

export function getLongJob(jobId: string): Promise<LongJob> {
  return request<LongJob>(`/api/jobs/${encodeURIComponent(jobId)}`)
}

export function resumeLongJob(jobId: string): Promise<LongJob> {
  return request<LongJob>(`/api/jobs/${encodeURIComponent(jobId)}/resume`, {
    method: 'POST',
  })
}

export function stopLongJob(jobId: string): Promise<LongJob> {
  return request<LongJob>(`/api/jobs/${encodeURIComponent(jobId)}/stop`, {
    method: 'POST',
  })
}

export function retryLongJobStep(
  jobId: string,
  stepIndex: number,
): Promise<LongJob> {
  return request<LongJob>(
    `/api/jobs/${encodeURIComponent(jobId)}/steps/${stepIndex}/retry`,
    { method: 'POST' },
  )
}

export function deleteLongJob(jobId: string): Promise<void> {
  return request<void>(`/api/jobs/${encodeURIComponent(jobId)}`, {
    method: 'DELETE',
  })
}

export function getLongJobSettings(): Promise<LongJobSettings> {
  return request<LongJobSettings>('/api/jobs/settings')
}

export function saveLongJobSettings(
  runInBackground: boolean,
): Promise<LongJobSettings> {
  return request<LongJobSettings>('/api/jobs/settings', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ run_in_background: runInBackground }),
  })
}

export type CloneWorkerSettings = {
  enabled: boolean
  cap: number
}

export type CloneWorkerStep = {
  index: number
  key: string
  status: string
  summary: string
  started_at: string | null
  finished_at: string | null
}

export type CloneWorker = {
  id: string
  user_id: string
  owner_id: string
  account_label: string
  job_id: string
  job_name: string
  scope: string
  status: 'created' | 'running' | 'finished' | 'failed' | 'deleted'
  outcome: string
  state_label: string
  active: boolean
  finish_line: string
  budget_cents: number
  budget_used_cents: number
  budget_line: string
  result_line: string
  worker_id: string
  lease_expires_at: string | null
  created_at: string | null
  started_at: string | null
  finished_at: string | null
  deleted_at: string | null
  updated_at: string | null
  elapsed_seconds: number
  steps?: CloneWorkerStep[]
}

export type CloneWorkerList = {
  items: CloneWorker[]
  active: CloneWorker[]
  recent: CloneWorker[]
  count: number
  active_count: number
  recent_count: number
  total: number
  all: boolean
  settings: CloneWorkerSettings
}

export function listCloneWorkers(): Promise<CloneWorkerList> {
  return request<CloneWorkerList>('/api/jobs/clones')
}

export function getCloneWorker(cloneId: string): Promise<CloneWorker> {
  return request<CloneWorker>(`/api/jobs/clones/${encodeURIComponent(cloneId)}`)
}

export function killCloneWorker(cloneId: string): Promise<CloneWorker> {
  return request<CloneWorker>(
    `/api/jobs/clones/${encodeURIComponent(cloneId)}/kill`,
    { method: 'POST' },
  )
}

export function getCloneWorkerSettings(): Promise<CloneWorkerSettings> {
  return request<CloneWorkerSettings>('/api/jobs/clones/settings')
}

export function saveCloneWorkerSettings(
  enabled: boolean,
  cap: number,
): Promise<CloneWorkerSettings> {
  return request<CloneWorkerSettings>('/api/jobs/clones/settings', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ enabled, cap }),
  })
}

export type RunOutcome = 'succeeded' | 'failed' | 'stopped' | 'blocked' | 'running'

export type RunStep = {
  index: number
  key: string
  title: string
  status: string
  summary: string
  error: string
}

export type RunRecord = {
  id: string
  run_id: string
  user_id: string
  account_label: string
  account: string
  kind: string
  kind_label: string
  job_ref: string
  title: string
  started_at: string
  ended_at: string
  duration_seconds: number
  outcome: RunOutcome | string
  outcome_label: string
  summary: string
  error: string
  error_line: string
  review: string
  lesson: string
  cost_estimate_cents: number | null
  cost_actual_cents: number | null
  cost_estimate: string
  is_clone: boolean
  clone: boolean
  clone_id: string
  steps: RunStep[]
}

export type RunList = {
  items: RunRecord[]
  count: number
  total: number
  all: boolean
  limit?: number
  offset?: number
}

export type RunCountRow = {
  kind?: string
  label?: string
  outcome?: string
  count: number
}

export type RunStatsWindow = {
  days: number
  since: string
  total: number
  by_kind: RunCountRow[]
  by_outcome: RunCountRow[]
  counts_by_kind: Record<string, number>
  counts_by_outcome: Record<string, number>
}

export type RunStats = RunStatsWindow & {
  generated_at: string
  windows: Record<string, RunStatsWindow>
  all: boolean
}

export type RunLesson = {
  id: number
  user_id: string
  account: string
  account_label?: string
  job_kind: string
  kind_label: string
  lesson: string
  source_run_id: string
  hit_count: number
  muted: boolean
  created_at: string
  updated_at: string
  last_used_at: string | null
}

export type RunLessonList = {
  items: RunLesson[]
  count: number
  total: number
  all: boolean
}

export function listRuns(params: {
  limit?: number
  offset?: number
  kind?: string
  outcome?: string
} = {}): Promise<RunList> {
  const query = new URLSearchParams()
  if (params.limit) query.set('limit', String(params.limit))
  if (params.offset) query.set('offset', String(params.offset))
  if (params.kind && params.kind !== 'all') query.set('kind', params.kind)
  if (params.outcome && params.outcome !== 'all') query.set('outcome', params.outcome)
  const suffix = query.toString() ? `?${query.toString()}` : ''
  return request<RunList>(`/api/runs${suffix}`)
}

export function getRun(runId: string): Promise<RunRecord> {
  return request<RunRecord>(`/api/runs/${encodeURIComponent(runId)}`)
}

export function getRunStats(days = 7): Promise<RunStats> {
  return request<RunStats>(`/api/runs/stats?days=${encodeURIComponent(String(days))}`)
}

export function listRunLessons(includeMuted = true): Promise<RunLessonList> {
  return request<RunLessonList>(
    `/api/runs/lessons?include_muted=${includeMuted ? 'true' : 'false'}`,
  )
}

export function setRunLessonMuted(
  lessonId: number,
  muted: boolean,
): Promise<RunLesson> {
  return request<RunLesson>(`/api/runs/lessons/${lessonId}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ muted }),
  })
}

export function deleteRunLesson(lessonId: number): Promise<void> {
  return request<void>(`/api/runs/lessons/${lessonId}`, { method: 'DELETE' })
}

export type ImprovementTrialResult = {
  verdict?: string
  target_met?: boolean
  reason?: string
  [key: string]: unknown
}

export type ImprovementTrial = {
  id: string
  proposal_id: string
  status: string
  approved?: boolean
  minimum_sample: number
  target_value: number
  observed_sample: number
  observed_successes: number
  observed_failures: number
  observed_metric: number | null
  baseline: {
    sample?: number
    successes?: number
    failures?: number
    success_rate?: number
    [key: string]: unknown
  }
  before: Record<string, unknown>
  after: Record<string, unknown>
  result: ImprovementTrialResult
  progress: string
  proven: boolean
  complete: boolean
  created_at: string
  updated_at: string
  evaluated_at?: string | null
  kept_at?: string | null
  reverted_at?: string | null
}

export type ImprovementProposal = {
  id: string
  user_id: string
  account: string
  account_label: string
  job_kind: string
  kind_label: string
  title: string
  what_changes: string
  why: string
  evidence: {
    pattern?: string
    run_ids?: string[]
    lessons?: string[]
    count?: number
    [key: string]: unknown
  }
  change_type: string
  change_key: string
  before: Record<string, unknown>
  after: Record<string, unknown>
  target: {
    metric: string
    value: number
    description: string
    minimum_sample: number
  }
  baseline: Record<string, unknown>
  trials: ImprovementTrial[]
  trial: ImprovementTrial | null
  status: string
  status_label: string
  core_change: boolean
  risk_level: string
  waiting_for_owner: boolean
  can_approve: boolean
  can_reject: boolean
  can_revert: boolean
  open: boolean
  created_at: string
  updated_at: string
  decided_at?: string | null
  kept_at?: string | null
  reverted_at?: string | null
}

export type ImprovementSettings = {
  enabled: boolean
}

export type ImprovementList = {
  items: ImprovementProposal[]
  count: number
  total: number
  all: boolean
  waiting_for_owner: number
  settings: ImprovementSettings
}

export function listImprovementProposals(params: {
  status?: string
  limit?: number
} = {}): Promise<ImprovementList> {
  const query = new URLSearchParams()
  if (params.status && params.status !== 'all') query.set('status', params.status)
  if (params.limit) query.set('limit', String(params.limit))
  const suffix = query.toString() ? `?${query.toString()}` : ''
  return request<ImprovementList>(`/api/improvements${suffix}`)
}

export function getImprovementProposal(id: string): Promise<ImprovementProposal> {
  return request<ImprovementProposal>(`/api/improvements/${encodeURIComponent(id)}`)
}

export function approveImprovementProposal(id: string): Promise<ImprovementProposal> {
  return request<ImprovementProposal>(
    `/api/improvements/${encodeURIComponent(id)}/approve`,
    { method: 'POST' },
  )
}

export function rejectImprovementProposal(id: string): Promise<ImprovementProposal> {
  return request<ImprovementProposal>(
    `/api/improvements/${encodeURIComponent(id)}/reject`,
    { method: 'POST' },
  )
}

export function revertImprovementProposal(id: string): Promise<ImprovementProposal> {
  return request<ImprovementProposal>(
    `/api/improvements/${encodeURIComponent(id)}/revert`,
    { method: 'POST' },
  )
}

export function getImprovementSettings(): Promise<ImprovementSettings> {
  return request<ImprovementSettings>('/api/improvements/settings')
}

export function saveImprovementSettings(
  enabled: boolean,
): Promise<ImprovementSettings> {
  return request<ImprovementSettings>('/api/improvements/settings', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ enabled }),
  })
}

export type BrowserActionScreenshot = {
  id: string
  label: string
  url: string
  taken_at: string
}

export type BrowserActionFilledField = {
  index: number
  selector: string
  label: string
  value: string
  secret: boolean
  secret_name?: string
}

export type BrowserActionStep = {
  index: number
  key: string
  title: string
  status: string
  result: unknown
  summary: string
  error: string
  attempts: number
  started_at: string | null
  finished_at: string | null
}

export type BrowserActionPlanStep = {
  action: string
  title?: string
  label?: string
  url?: string
  selector?: string
  text?: string
  value?: string
  secret_name?: string
  [key: string]: unknown
}

export type BrowserActionJob = {
  id: string
  user_id: string
  account_label?: string
  kind: string
  kind_label: string
  scope: string
  name: string
  status: string
  state_label: string
  progress_label: string
  steps_done: number
  total_steps: number
  error: string
  stop_requested?: boolean
  url: string
  page_title?: string
  plain_summary?: string
  plan: BrowserActionPlanStep[]
  filled_fields: BrowserActionFilledField[]
  final_step_index: number | null
  final_button: string
  awaiting_kind: string
  awaiting_summary: string
  screenshots: BrowserActionScreenshot[]
  before_screenshot: BrowserActionScreenshot | null
  after_screenshot: BrowserActionScreenshot | null
  can_approve: boolean
  can_reject: boolean
  can_stop: boolean
  can_resume: boolean
  secret_used?: boolean
  steps: BrowserActionStep[]
  created_at: string | null
  updated_at: string | null
  finished_at: string | null
  meta?: Record<string, unknown>
}

export type BrowserActionSettings = {
  enabled: boolean
  max_browsers: number
  allowed_sites: string[]
}

export type BrowserActionList = {
  items: BrowserActionJob[]
  count: number
  total: number
  all: boolean
  active_count: number
  settings?: BrowserActionSettings
}

export function listBrowserActions(): Promise<BrowserActionList> {
  return request<BrowserActionList>('/api/browser-actions')
}

export function getBrowserAction(jobId: string): Promise<BrowserActionJob> {
  return request<BrowserActionJob>(
    `/api/browser-actions/${encodeURIComponent(jobId)}`,
  )
}

export function startBrowserAction(payload: {
  name?: string
  url?: string
  actions: Record<string, unknown>[]
}): Promise<BrowserActionJob> {
  return request<BrowserActionJob>('/api/browser-actions', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
}

export function stopBrowserAction(jobId: string): Promise<BrowserActionJob> {
  return request<BrowserActionJob>(
    `/api/browser-actions/${encodeURIComponent(jobId)}/stop`,
    { method: 'POST' },
  )
}

export function resumeBrowserAction(jobId: string): Promise<BrowserActionJob> {
  return request<BrowserActionJob>(
    `/api/browser-actions/${encodeURIComponent(jobId)}/resume`,
    { method: 'POST' },
  )
}

export function approveBrowserAction(jobId: string): Promise<BrowserActionJob> {
  return request<BrowserActionJob>(
    `/api/browser-actions/${encodeURIComponent(jobId)}/approve`,
    { method: 'POST' },
  )
}

export function rejectBrowserAction(jobId: string): Promise<BrowserActionJob> {
  return request<BrowserActionJob>(
    `/api/browser-actions/${encodeURIComponent(jobId)}/reject`,
    { method: 'POST' },
  )
}

export function getBrowserActionSettings(): Promise<BrowserActionSettings> {
  return request<BrowserActionSettings>('/api/browser-actions/settings')
}

export function saveBrowserActionSettings(
  settings: BrowserActionSettings,
): Promise<BrowserActionSettings> {
  return request<BrowserActionSettings>('/api/browser-actions/settings', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(settings),
  })
}

export type AssistantToolLine = {
  tool: string
  ok: boolean
  status: string
  line: string
  scope?: string
}

export type AssistantSlotOption = {
  value: string
  label: string
  ready: boolean
}

export type AssistantSlotInfo = {
  active: string
  slot: string
  label: string
  indicator: string
  local_model_path: string
  local_available: boolean
  local_model_installed: boolean
  slots: AssistantSlotOption[]
  allow_member_keys?: boolean
}

export type AssistantSettings = AssistantSlotInfo & {
  slot: string
  local_model_path: string
  allow_member_keys: boolean
}

export type AssistantMessage = {
  id: number
  conversation_id?: string
  user_id?: string
  role: 'user' | 'assistant'
  content: string
  source?: string
  tool_lines?: AssistantToolLine[]
  tools_used?: string[]
  created_at: string
}

export type AssistantConversationSummary = {
  id: string
  user_id?: string
  title: string
  message_count: number
  last_line: string
  created_at: string
  updated_at: string
}

export type AssistantConversation = {
  id: string
  user_id?: string
  title: string
  created_at: string
  updated_at: string
  messages: AssistantMessage[]
}

export type AssistantReply = {
  conversation_id: string
  reply: string
  message: AssistantMessage
  tool_lines: AssistantToolLine[]
  tools_used: string[]
  slot: string
  slot_label: string
  source: string
  created_at: string
  key_id?: string
  key_name?: string
}

export type AssistantKey = {
  id: string
  user_id: string
  account_label?: string
  name: string
  prefix: string
  masked_key: string
  scopes: string[]
  requests_per_minute: number
  requests_per_day: number
  created_at: string
  last_used_at: string | null
  revoked_at: string | null
  revoked: boolean
  active: boolean
  secret?: string
  usage?: {
    total: number
    last_minute: number
    last_day: number
  }
}

export type AssistantKeyList = {
  items: AssistantKey[]
  count: number
  all: boolean
  allow_member_keys: boolean
}

export type AssistantKeyUsage = {
  key: AssistantKey
  total: number
  last_minute: number
  last_day: number
  recent: Array<{
    id: number
    key_id: string
    user_id: string
    scope: string
    outcome: string
    detail: string
    is_request: number
    created_at: string
  }>
}

export function getAssistantModels(): Promise<AssistantSlotInfo> {
  return request<AssistantSlotInfo>('/api/assistant/models')
}

export function listAssistantConversations(): Promise<{
  items: AssistantConversationSummary[]
  count: number
}> {
  return request('/api/assistant/conversations')
}

export function getAssistantConversation(
  conversationId: string,
): Promise<AssistantConversation> {
  return request(`/api/assistant/conversations/${encodeURIComponent(conversationId)}`)
}

export function sendAssistantMessage(
  message: string,
  conversationId?: string | null,
): Promise<AssistantReply> {
  const body = JSON.stringify({ message })
  const path = conversationId
    ? `/api/assistant/conversations/${encodeURIComponent(conversationId)}/messages`
    : '/api/assistant/message'
  return request<AssistantReply>(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body,
  })
}

export function getAssistantSettings(): Promise<AssistantSettings> {
  return request<AssistantSettings>('/api/assistant/settings')
}

export function saveAssistantSettings(
  input: Partial<Pick<AssistantSettings, 'slot' | 'local_model_path' | 'allow_member_keys'>>,
): Promise<AssistantSettings> {
  return request<AssistantSettings>('/api/assistant/settings', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(input),
  })
}

export function listAssistantKeys(): Promise<AssistantKeyList> {
  return request<AssistantKeyList>('/api/assistant/keys')
}

export function createAssistantKey(input: {
  name: string
  scopes: string[]
  requests_per_minute?: number
  requests_per_day?: number
}): Promise<AssistantKey> {
  return request<AssistantKey>('/api/assistant/keys', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(input),
  })
}

export function revokeAssistantKey(keyId: string): Promise<AssistantKey> {
  return request<AssistantKey>(
    `/api/assistant/keys/${encodeURIComponent(keyId)}/revoke`,
    { method: 'POST' },
  )
}

export function getAssistantKeyUsage(keyId: string): Promise<AssistantKeyUsage> {
  return request<AssistantKeyUsage>(
    `/api/assistant/keys/${encodeURIComponent(keyId)}/usage`,
  )
}

export type LocalAiTask = {
  task: string
  title: string
  description: string
  enabled: boolean
  active_slot: 'local' | 'nexusroute' | string
  active_label: string
  default_off: boolean
}

export type LocalAiTaskCounts = {
  train: number
  val: number
  test: number
  total: number
}

export type LocalAiDatasetTask = {
  task: string
  title: string
  counts: LocalAiTaskCounts
  total: number
  train?: number
  val?: number
  test?: number
}

export type LocalAiDatasetStats = {
  built: boolean
  built_at: string
  data_dir: string
  total_rows: number
  tasks: Record<string, LocalAiDatasetTask>
  counts: Record<string, LocalAiTaskCounts>
  split?: string
  message: string
}

export type LocalAiEvalTask = {
  task: string
  title: string
  total: number
  local_correct?: number
  local_accuracy: number
  local_cost_cents: number
  local_ms: number
  local_average_ms?: number
  borrowed_correct?: number
  borrowed_accuracy: number
  borrowed_cost_cents: number
  borrowed_ms: number
  borrowed_average_ms?: number
  passed: boolean
  reason: string
}

export type LocalAiEvalRun = {
  id: string
  user_id?: string
  created_at: string
  artifact_path: string
  dataset_built_at?: string
  data_dir?: string
  local_label: string
  borrowed_label: string
  local_accuracy: number
  borrowed_accuracy: number
  local_ms: number
  borrowed_ms: number
  local_cost_cents: number
  borrowed_cost_cents: number
  eligible: boolean
  eligible_tasks: string[]
  promoted_at?: string | null
  overall?: {
    total?: number
    cost_note?: string
    rule?: string
    [key: string]: unknown
  }
  tasks: LocalAiEvalTask[]
}

export type LocalAiSettings = {
  tasks: Record<string, boolean>
  switches: Record<string, boolean>
  task_list: LocalAiTask[]
  model_path: string
  artifact_path: string
  promoted_eval_id: string
  promoted_at: string
  updated_at?: string
  default_off: boolean
  has_artifact: boolean
  local_ready: boolean
  active_slot: string
  ok?: boolean
  message?: string
  latest_eval: LocalAiEvalRun | null
  dataset?: LocalAiDatasetStats
}

export type LocalAiTasksStatus = {
  tasks: LocalAiTask[]
  default_off: boolean
  enabled_count: number
  enabled_tasks: string[]
  promoted_eval_id: string
  promoted_at: string
  has_local_model: boolean
  local_ready: boolean
  dataset_built?: boolean
  dataset_total?: number
  latest_eval?: {
    id: string
    created_at: string
    local_accuracy: number
    borrowed_accuracy: number
    eligible: boolean
  } | null
  viewer_is_owner?: boolean
}

export type LocalAiPromoteResult = {
  ok: boolean
  message: string
  promoted_tasks: string[]
  eval: LocalAiEvalRun
  settings: LocalAiSettings
  run?: { id?: string; title?: string }
}

export type LocalAiRevertResult = {
  ok: boolean
  changed?: boolean
  message: string
  settings: LocalAiSettings
  run?: { id?: string; title?: string }
}

export function getLocalAiTasks(): Promise<LocalAiTasksStatus> {
  return request<LocalAiTasksStatus>('/api/local-ai/tasks')
}

export function getLocalAiDataset(): Promise<LocalAiDatasetStats> {
  return request<LocalAiDatasetStats>('/api/local-ai/dataset')
}

export function buildLocalAiDataset(): Promise<{
  ok: boolean
  message: string
  manifest: Record<string, unknown>
  stats: LocalAiDatasetStats
}> {
  return request('/api/local-ai/dataset/build', { method: 'POST' })
}

export function listLocalAiEvals(limit = 20): Promise<{
  items: LocalAiEvalRun[]
  count: number
}> {
  return request(`/api/local-ai/evals?limit=${encodeURIComponent(String(limit))}`)
}

export function getLocalAiEval(evalId: string): Promise<LocalAiEvalRun> {
  return request<LocalAiEvalRun>(`/api/local-ai/evals/${encodeURIComponent(evalId)}`)
}

export function getLocalAiSettings(): Promise<LocalAiSettings> {
  return request<LocalAiSettings>('/api/local-ai/settings')
}

export function saveLocalAiSettings(input: {
  tasks?: Record<string, boolean>
  model_path?: string
}): Promise<LocalAiSettings> {
  return request<LocalAiSettings>('/api/local-ai/settings', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(input),
  })
}

export function promoteLocalAi(evalId?: string | null): Promise<LocalAiPromoteResult> {
  return request<LocalAiPromoteResult>('/api/local-ai/promote', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(evalId ? { eval_id: evalId } : {}),
  })
}

export function revertLocalAi(): Promise<LocalAiRevertResult> {
  return request<LocalAiRevertResult>('/api/local-ai/revert', { method: 'POST' })
}

export function markNexusActivitySeen(): Promise<{ ok: boolean; seen: number }> {
  return request<{ ok: boolean; seen: number }>('/api/autonomy/activity/seen', {
    method: 'POST',
  })
}

// ------------------------------------------------------- monthly client add-ons
export type AddonSmsProvider = {
  connected: boolean
  provider: string
  message: string
  missing: string[]
}

export type AddonClient = {
  id: string
  user_id: string
  name: string
  site_id: string | null
  phone: string
  google_review_url: string
  missed_call_template: string
  booking_slots: string[]
  site_info: string
  widget_key: string
  created_at: string
  updated_at: string
}

export type AddonBooking = {
  id: string
  client_id: string
  user_id: string
  customer_name: string
  customer_phone: string
  customer_email: string
  service: string
  slot: string
  notes: string
  status: string
  created_at: string
}

export type AddonMissedCall = {
  id: string
  client_id: string | null
  user_id: string
  provider: string
  from_number: string
  to_number: string
  call_status: string
  message: string
  status: 'queued' | 'sent' | 'skipped' | 'failed'
  error: string
  provider_message_id: string
  created_at: string
  updated_at: string
}

export type AddonReviewRequest = {
  id: string
  client_id: string
  user_id: string
  customer_name: string
  customer_phone: string
  job_note: string
  message: string
  google_review_url: string
  status: 'queued' | 'sent' | 'skipped' | 'failed'
  error: string
  provider_message_id: string
  created_at: string
  updated_at: string
  sent_at: string | null
}

export type AddonSocialPost = {
  id: string
  client_id: string
  user_id: string
  batch_id: string
  post_date: string
  platform: string
  caption: string
  image_prompt: string
  image_asset_id: string
  image_url: string
  image_error: string
  status: 'draft' | 'scheduled' | 'skipped'
  created_at: string
  updated_at: string
}

export type ClientAddonsOverview = {
  provider: AddonSmsProvider
  clients: AddonClient[]
  bookings: AddonBooking[]
  missed_calls: AddonMissedCall[]
  review_requests: AddonReviewRequest[]
  social_posts: AddonSocialPost[]
}

export type AddonClientInput = {
  name?: string
  phone?: string
  google_review_url?: string
  missed_call_template?: string
  booking_slots?: string[] | string
  site_info?: string
  site_id?: string | null
}

export function getClientAddonsOverview(): Promise<ClientAddonsOverview> {
  return request<ClientAddonsOverview>('/api/client-addons/overview')
}

export function createAddonClient(input: AddonClientInput): Promise<AddonClient> {
  return jsonPost<AddonClient>('/api/client-addons/clients', input)
}

export function updateAddonClient(
  clientId: string,
  input: AddonClientInput,
): Promise<AddonClient> {
  return jsonPatch<AddonClient>(
    `/api/client-addons/clients/${encodeURIComponent(clientId)}`,
    input,
  )
}

export function deleteAddonClient(clientId: string): Promise<void> {
  return request<void>(`/api/client-addons/clients/${encodeURIComponent(clientId)}`, {
    method: 'DELETE',
  })
}

export function markAddonJobDone(
  clientId: string,
  input: { customer_name: string; customer_phone: string; job_note: string },
): Promise<AddonReviewRequest> {
  return jsonPost<AddonReviewRequest>(
    `/api/client-addons/clients/${encodeURIComponent(clientId)}/jobs-done`,
    input,
  )
}

export function generateSocialMonth(
  clientId: string,
  input: { start_date?: string; post_count?: number; focus?: string },
): Promise<{ batch_id: string; posts: AddonSocialPost[] }> {
  return jsonPost(
    `/api/client-addons/clients/${encodeURIComponent(clientId)}/social-posts/generate`,
    input,
  )
}

export function updateSocialPost(
  postId: string,
  input: { caption?: string; image_prompt?: string; post_date?: string },
): Promise<AddonSocialPost> {
  return jsonPatch<AddonSocialPost>(
    `/api/client-addons/social-posts/${encodeURIComponent(postId)}`,
    input,
  )
}

export function approveSocialPost(postId: string): Promise<AddonSocialPost> {
  return request<AddonSocialPost>(
    `/api/client-addons/social-posts/${encodeURIComponent(postId)}/approve`,
    { method: 'POST' },
  )
}

export function skipSocialPost(postId: string): Promise<AddonSocialPost> {
  return request<AddonSocialPost>(
    `/api/client-addons/social-posts/${encodeURIComponent(postId)}/skip`,
    { method: 'POST' },
  )
}

export function generateSocialPostImage(postId: string): Promise<AddonSocialPost> {
  return request<AddonSocialPost>(
    `/api/client-addons/social-posts/${encodeURIComponent(postId)}/image`,
    { method: 'POST' },
  )
}

export type AddonVoiceState = {
  connected: boolean
  provider: string
  label: string
  message: string
  required_env: string[]
  missing: string[]
  alternate?: { provider: string; required_env: string[] }
}

export type AddonVoiceSlotState = {
  provider: string
  label: string
  available: boolean
  env: string[]
  message: string
  fallback: string
}

export type AddonReceptionistSetting = {
  client_id: string
  client_name: string
  enabled: boolean
  greeting: string
  booking_rules: string
  voice_provider: string
  updated_at: string | null
}

export type AddonCallTranscriptLine = {
  role: 'caller' | 'receptionist' | string
  text: string
}

export type AddonCall = {
  id: string
  client_id: string
  client_name: string
  user_id: string
  provider: string
  call_sid: string
  caller_number: string
  to_number: string
  started_at: string
  ended_at: string | null
  outcome: 'in_progress' | 'booked' | 'info_given' | 'asked_for_human' | 'missed' | 'failed'
  status: 'in_progress' | 'completed'
  action_text: string
  transcript: AddonCallTranscriptLine[]
  error: string
  created_at: string
  updated_at: string
}

export type VoiceReceptionistOverview = {
  telephony: AddonVoiceState
  voice: AddonVoiceSlotState
  public_backend_url: string
  settings: AddonReceptionistSetting[]
  calls: AddonCall[]
}

export type AddonReceptionistInput = {
  enabled: boolean
  greeting?: string
  booking_rules?: string
  voice_provider?: string
}

export function getVoiceReceptionistOverview(): Promise<VoiceReceptionistOverview> {
  return request<VoiceReceptionistOverview>('/api/client-addons/voice')
}

export function saveReceptionistSetting(
  clientId: string,
  input: AddonReceptionistInput,
): Promise<AddonReceptionistSetting> {
  return request<AddonReceptionistSetting>(
    `/api/client-addons/voice/clients/${encodeURIComponent(clientId)}`,
    {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(input),
    },
  )
}

// ------------------------------------------------------------- reel editor
export type ReelTool = {
  ok: boolean
  label: string
  step: string
  version: string
  path: string
  reason: string
  install_hint: string
}

export type ReelToolsState = {
  tools: Record<string, ReelTool>
  renderer: 'hyperframes' | 'builtin' | 'none'
  render_note: string
  ready: Record<string, boolean>
  whisper_model: string
  library_dir: string
  python: string
}

export type ReelTemplate = { id: string; name: string; detail: string }

export type ReelStyle = {
  id: string
  brand: string
  brand_label: string
  name: string
  content: string
  is_default: boolean
  source: string
  updated_at: string
}

export type ReelUrls = Record<string, string>

export type ReelCandidate = {
  id: string
  start: number
  end: number
  duration: number
  score: number
  reasons: string[]
  title: string
  text: string
  preview_url?: string
}

export type ReelResult = {
  preview_video?: string
  preview_cover?: string
  preview_srt?: string
  video?: string
  cover?: string
  srt?: string
  html_file?: string
  urls?: ReelUrls
  duration?: number
  width?: number
  height?: number
  fps?: number
  size_bytes?: number
  loudness_lufs?: number | null
  renderer?: string
  renderer_note?: string
  captions_source?: string
  warnings?: string[]
  title?: string
  script?: string
  caption_count?: number
  word_count?: number
  source_duration?: number
  candidate_count?: number
  candidates?: ReelCandidate[]
  id?: string
  brand?: string
  series?: string
  template?: string
  created_at?: string
}

export type ReelJob = {
  id: string
  kind: 'reel' | 'clips' | 'clip' | string
  title: string
  source_type: string
  source?: string
  brand: string
  series: string
  template: string
  status: 'queued' | 'rendering' | 'candidates_ready' | 'preview_ready' | 'approved' | 'done' | 'failed' | string
  status_label?: string
  stage: string
  stage_label?: string
  progress: number
  error: string
  phase: string
  parent_id?: string
  clip_id?: string
  clip_label?: string
  created_at: string
  updated_at: string
  result: ReelResult
  candidates?: ReelCandidate[]
  local?: boolean
}

export type ReelLibrary = {
  dir: string
  exists: boolean
  entries: ReelJob[]
  runner: string
  instructions: string
}

export type ReelsOverview = {
  tools: ReelToolsState
  templates: ReelTemplate[]
  styles: ReelStyle[]
  voices: { id: string; name: string }[]
  jobs: ReelJob[]
  library: ReelLibrary
  notes: string[]
  job_count: number
}

export type ReelUpload = {
  id: string
  kind: string
  filename: string
  size_bytes: number
  duration: number | null
  note: string
}

export type ReelJobInput = {
  client_id?: string | null
  brand?: string
  series?: 'client_reel' | 'stream_clip'
  mode: 'reel' | 'clips'
  source_type?: 'topic' | 'script' | 'recording' | 'voice'
  topic?: string
  script?: string
  title?: string
  style_id?: string
  template?: string
  voice_name?: string
  upload_id?: string
  voice_upload_id?: string
  reference_ids?: string[]
}

export type ReelStyleInput = {
  brand: string
  name?: string
  content: string
  style_id?: string
}

export type ReelStyleDraft = {
  style: ReelStyle
  analyses: Record<string, unknown>[]
  notes: string[]
}

export function getReelsOverview(): Promise<ReelsOverview> {
  return request<ReelsOverview>('/api/client-addons/reels')
}

export function saveReelStyle(input: ReelStyleInput): Promise<ReelStyle> {
  return request<ReelStyle>('/api/client-addons/reels/styles', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(input),
  })
}

export function draftReelStyle(input: {
  brand: string
  name?: string
  client_name?: string
  reference_ids: string[]
}): Promise<ReelStyleDraft> {
  return request<ReelStyleDraft>('/api/client-addons/reels/styles/draft', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(input),
  })
}

export function uploadReelFile(file: File, kind: 'recording' | 'voice' | 'reference'): Promise<ReelUpload> {
  const form = new FormData()
  form.append('kind', kind)
  form.append('file', file, file.name)
  return request<ReelUpload>('/api/client-addons/reels/uploads', {
    method: 'POST',
    body: form,
  })
}

export function createReelJob(input: ReelJobInput): Promise<ReelJob> {
  return request<ReelJob>('/api/client-addons/reels/jobs', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(input),
  })
}

export function getReelJob(jobId: string): Promise<ReelJob> {
  return request<ReelJob>(`/api/client-addons/reels/jobs/${encodeURIComponent(jobId)}`)
}

export function approveReelPreview(jobId: string): Promise<ReelJob> {
  return request<ReelJob>(`/api/client-addons/reels/jobs/${encodeURIComponent(jobId)}/approve`, {
    method: 'POST',
  })
}

export function previewReelClip(jobId: string, clipId: string): Promise<ReelJob> {
  return request<ReelJob>(
    `/api/client-addons/reels/jobs/${encodeURIComponent(jobId)}/clips/${encodeURIComponent(clipId)}/preview`,
    { method: 'POST' },
  )
}

export function deleteReelJob(jobId: string): Promise<{ ok: boolean }> {
  return request<{ ok: boolean }>(`/api/client-addons/reels/jobs/${encodeURIComponent(jobId)}`, {
    method: 'DELETE',
  })
}

export function getReelRunnerSpec(jobId: string): Promise<Record<string, unknown>> {
  return request<Record<string, unknown>>(
    `/api/client-addons/reels/jobs/${encodeURIComponent(jobId)}/runner-spec`,
  )
}

/** Fetch a rendered reel file with the owner session (video needs the auth header). */
export async function fetchReelFile(url: string): Promise<Blob> {
  if (isDemoMode()) {
    throw new ApiError('Demo mode has no rendered file. The real render runs on the owner backend.')
  }
  const headers = new Headers()
  const token = readAuthToken()
  if (token) headers.set('Authorization', `Bearer ${token}`)
  const response = await fetch(apiUrl(url), { credentials: 'include', headers })
  if (!response.ok) {
    let detail = 'The rendered file could not be loaded.'
    try {
      const body = (await response.json()) as { detail?: string }
      if (body?.detail) detail = body.detail
    } catch {
      // Keep the plain fallback message.
    }
    throw new ApiError(detail)
  }
  return response.blob()
}

// ---------------------------------------------------------------------------
// Device connectors (MCP servers)
// ---------------------------------------------------------------------------

export type ConnectorTransport = 'stdio' | 'http' | 'sse'

export type ConnectorTool = {
  name: string
  description: string
  input_schema: Record<string, unknown>
  risky: boolean
  shell: boolean
  shell_enabled: boolean
}

export type ConnectorServer = {
  id: string
  user_id: string
  name: string
  transport: ConnectorTransport
  config: { command?: string; args?: string[]; url?: string; timeout_seconds?: number }
  enabled: boolean
  status: 'connected' | 'offline' | 'error' | string
  status_detail: string
  tools: ConnectorTool[]
  tool_count: number
  last_used_at: string | null
  created_at: string
  updated_at: string
}

export type ConnectorCall = {
  id: number
  server_id: string
  server_name: string
  tool_name: string
  input_summary: string
  status: string
  ok: boolean
  error: string
  duration_ms: number
  created_at: string
}

export type ConnectorRunResult = {
  ok?: boolean
  status?: string
  result?: string
  error?: string
  message?: string
  proposal_id?: string
  call_id?: number
  job_id?: string
}

export type ConnectorApproval = {
  id: string
  server_name: string
  tool_name: string
  arguments_json: string
  proposal_id: string
  status: string
  created_at: string
}

export function listConnectors(): Promise<{ servers: ConnectorServer[] }> {
  return request<{ servers: ConnectorServer[] }>('/api/connectors')
}

export function addConnector(payload: {
  name: string
  transport: ConnectorTransport
  config: Record<string, unknown>
}): Promise<{ server: ConnectorServer }> {
  return request<{ server: ConnectorServer }>('/api/connectors', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
}

export function updateConnector(
  serverId: string,
  patch: {
    name?: string
    transport?: ConnectorTransport
    config?: Record<string, unknown>
    enabled?: boolean
  },
): Promise<{ server: ConnectorServer }> {
  return request<{ server: ConnectorServer }>(`/api/connectors/${encodeURIComponent(serverId)}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(patch),
  })
}

export function deleteConnector(serverId: string): Promise<{ ok: boolean }> {
  return request<{ ok: boolean }>(`/api/connectors/${encodeURIComponent(serverId)}`, {
    method: 'DELETE',
  })
}

export function testConnector(
  serverId: string,
): Promise<{ status?: string; tool_count?: number; job_id?: string; message?: string; server?: ConnectorServer }> {
  return request(`/api/connectors/${encodeURIComponent(serverId)}/test`, { method: 'POST' })
}

export function runConnectorTool(
  serverId: string,
  tool: string,
  args: Record<string, unknown>,
): Promise<ConnectorRunResult> {
  return request<ConnectorRunResult>(`/api/connectors/${encodeURIComponent(serverId)}/run`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ tool, arguments: args }),
  })
}

export function setConnectorToolPolicy(
  serverId: string,
  toolName: string,
  policy: { risky?: boolean; shell_enabled?: boolean },
): Promise<{ tool: ConnectorTool }> {
  return request<{ tool: ConnectorTool }>(
    `/api/connectors/${encodeURIComponent(serverId)}/tools/${encodeURIComponent(toolName)}/policy`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(policy),
    },
  )
}

export function listConnectorCalls(): Promise<{ calls: ConnectorCall[] }> {
  return request<{ calls: ConnectorCall[] }>('/api/connectors/calls?limit=50')
}

export function listConnectorApprovals(): Promise<{ approvals: ConnectorApproval[] }> {
  return request<{ approvals: ConnectorApproval[] }>('/api/connectors/approvals')
}

// ---------------------------------------------------------------------------
// Service connections (Google sign-in, GitHub, Cloudflare, Turso)
// ---------------------------------------------------------------------------

export type ServiceConnection = {
  id: 'google' | 'github' | 'cloudflare' | 'turso' | string
  name: string
  configured: boolean
  status: 'ready' | 'needs_setup' | 'error' | string
  source: 'env' | 'file' | 'none' | string
  detail: string
  next_step: string
}

export type ServiceConnectionTest = {
  ok: boolean
  message: string
}

export function listServiceConnections(): Promise<{ connections: ServiceConnection[] }> {
  return request<{ connections: ServiceConnection[] }>('/api/connections')
}

export function testServiceConnection(connectionId: string): Promise<ServiceConnectionTest> {
  return request<ServiceConnectionTest>(
    `/api/connections/${encodeURIComponent(connectionId)}/test`,
    { method: 'POST' },
  )
}

// ---------------------------------------------------------------------------
// Home dashboard, control dials and Spotify music
// ---------------------------------------------------------------------------

export type HomeStat = {
  key?: string
  label: string
  value: number
  display: string
  delta: { value: number; percent: number; direction: 'up' | 'down' }
  delta_note?: string
  has_data: boolean
  spark?: { day: string; value: number }[]
}

export type HomeSummary = {
  greeting: string
  brief: string
  generated_at: string
  hero: HomeStat
  side: HomeStat[]
  how: { stat: string; value: number; line: string }[]
  activity: { date: string | null; description: string; outcome: string; status: string }[]
  agents_running: number
  pending_approvals: number
  conversations: { id: string; title: string; updated_at: string | null }[]
}

export type WorkLevel = {
  key: string
  label: string
  tool_calls: number
  agents: number
  retries: number
  reasoning: string
  model_tier: string
  note: string
}

export type Dials = {
  work_level: string
  work: WorkLevel
  work_levels: WorkLevel[]
  money_cap_cents: number
  money_cap_usd: number
  people_cap: number
  autonomy_enabled: boolean
  updated_at: string
}

export type AutonomyStatus = {
  enabled: boolean
  running: boolean
  state: 'on' | 'off' | string
  started_at: string
  last_result: { at: string; status: string; summary: string } | null
  current_job: {
    id: string
    job_type: string
    title: string
    status: string
    summary: string
    created_at: string
  } | null
  activity: {
    id: string
    job_type: string
    title: string
    status: string
    summary: string
    created_at: string
  }[]
  caps: {
    work_level: string
    work_label: string
    work_note: string
    money_cap_usd: number
    people_cap: number
    sent_today: number
    pipeline_daily_cap: number
  }
  checks: {
    email_ready: boolean
    gateway_ready: boolean
    pipeline_paused: boolean
    sending_paused: boolean
  }
  unavailable: string[]
  interval_seconds: number
  note: string
}

export function getAutonomyStatus(): Promise<AutonomyStatus> {
  return request<AutonomyStatus>('/api/autonomy/status')
}

export function setAutonomySwitch(enabled: boolean): Promise<AutonomyStatus> {
  return request<AutonomyStatus>('/api/autonomy/switch', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ enabled }),
  })
}

export type MusicTrack = {
  title: string
  artist: string
  album_art: string
  progress_ms: number
  duration_ms: number
  is_playing: boolean
  uri: string
  device?: string
  volume_percent?: number | null
}

export type MusicStatus = {
  configured: boolean
  connected: boolean
  display_name: string
  redirect_uri: string
  track: MusicTrack | null
  error: string
}

export function getHomeSummary(): Promise<HomeSummary> {
  return request<HomeSummary>('/api/home/summary')
}

export function getDials(): Promise<{ dials: Dials }> {
  return request<{ dials: Dials }>('/api/dials')
}

export function saveDials(patch: {
  work_level?: string
  money_cap_usd?: number
  people_cap?: number
  autonomy_enabled?: boolean
}): Promise<{ dials: Dials }> {
  return request<{ dials: Dials }>('/api/dials', {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(patch),
  })
}

export function getMusicStatus(): Promise<MusicStatus> {
  return request<MusicStatus>('/api/music/status')
}

export function getMusicLoginUrl(): Promise<{ configured: boolean; url: string; message?: string }> {
  return request<{ configured: boolean; url: string; message?: string }>('/api/music/login-url', {
    method: 'POST',
  })
}

export function controlMusic(input: {
  action: string
  query?: string
  volume?: number
}): Promise<{ ok: boolean; status: string; message?: string; error?: string; playback?: MusicStatus }> {
  return request('/api/music/control', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(input),
  })
}

export function disconnectMusic(): Promise<{ ok: boolean }> {
  return request<{ ok: boolean }>('/api/music/disconnect', { method: 'POST' })
}

export type GpuToolStatus = {
  tool: string
  label: string
  url: string
  key_set: boolean
  source: string
  state: 'connected' | 'not_set' | 'unreachable' | 'unchecked' | string
  connected: boolean
  reachable: boolean
  http_status: number | null
  checked_url: string
  message: string
  gpu_note: string
  fallback: string
  languages?: string
  workflow?: string
}

export function getOmniVoiceStatus(): Promise<GpuToolStatus> {
  return request<GpuToolStatus>('/api/tools/omni/voice/status')
}

export function saveOmniVoiceSettings(
  url: string,
  apiKey?: string,
): Promise<GpuToolStatus> {
  return request<GpuToolStatus>('/api/tools/omni/voice/settings', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(apiKey === undefined ? { url } : { url, api_key: apiKey }),
  })
}

export function checkOmniVoiceHealth(): Promise<GpuToolStatus> {
  return request<GpuToolStatus>('/api/tools/omni/voice/health', { method: 'POST' })
}

export function getComfyStatus(): Promise<GpuToolStatus> {
  return request<GpuToolStatus>('/api/tools/comfy/status')
}

export function saveComfySettings(
  url: string,
  apiKey?: string,
): Promise<GpuToolStatus> {
  return request<GpuToolStatus>('/api/tools/comfy/settings', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(apiKey === undefined ? { url } : { url, api_key: apiKey }),
  })
}

export function checkComfyHealth(): Promise<GpuToolStatus> {
  return request<GpuToolStatus>('/api/tools/comfy/health', { method: 'POST' })
}

export type UltronStatus = {
  wake_word: string
  wake_enabled: boolean
  pending_approvals: number
  gate: { enabled: boolean; description: string }
  screen_control: { available: boolean; note: string }
}

export type UltronApproval = {
  id: string
  tool: string
  arguments: string
  reason: string
  status: string
  created_at: string
  decided_at: string
  consumed_at: string
}

export function getUltronStatus(): Promise<UltronStatus> {
  return request<UltronStatus>('/api/ultron/status')
}

export function saveUltronSettings(input: {
  wake_word?: string
  wake_enabled?: boolean
}): Promise<{ ok: boolean; message: string; wake_word: string; wake_enabled: boolean }> {
  return request('/api/ultron/settings', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(input),
  })
}

export function listUltronApprovals(status = 'pending'): Promise<{
  items: UltronApproval[]
  count: number
  pending: number
}> {
  return request(`/api/ultron/approvals?status=${encodeURIComponent(status)}`)
}

export function approveUltronApproval(approvalId: string): Promise<{ ok: boolean; message: string; item: UltronApproval }> {
  return request(`/api/ultron/approvals/${encodeURIComponent(approvalId)}/approve`, { method: 'POST' })
}

export function rejectUltronApproval(approvalId: string): Promise<{ ok: boolean; message: string; item: UltronApproval }> {
  return request(`/api/ultron/approvals/${encodeURIComponent(approvalId)}/reject`, { method: 'POST' })
}

export type VisitsDay = { day: string; count: number }
export type SiteVisitsRow = {
  site_id: string
  title: string
  slug: string
  published: boolean
  worker_name: string
  worker_url: string
  publish_provider: string
  publish_status: string
  total: number
  days: VisitsDay[]
}
export type SiteVisitsSummary = {
  days: number
  start_day: string
  today: string
  total: number
  sites: SiteVisitsRow[]
  note: string
}

export function getSiteVisits(days = 30): Promise<SiteVisitsSummary> {
  return request<SiteVisitsSummary>(`/api/visits?days=${encodeURIComponent(String(days))}`)
}

export type Asset3DStatus = GpuToolStatus & {
  formats?: string[]
  pipeline?: string
}
export type GeneratedAsset3D = {
  id: string
  title: string
  prompt: string
  format: string
  mime_type: string
  bytes: number
  producer: string
  created_at: string
  download_url: string
}

export function getAsset3DStatus(): Promise<Asset3DStatus> {
  return request<Asset3DStatus>('/api/tools/asset3d/status')
}
export function saveAsset3DSettings(url: string, apiKey?: string): Promise<Asset3DStatus> {
  return request<Asset3DStatus>('/api/tools/asset3d/settings', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(apiKey === undefined ? { url } : { url, api_key: apiKey }),
  })
}
export function checkAsset3DHealth(): Promise<Asset3DStatus> {
  return request<Asset3DStatus>('/api/tools/asset3d/health', { method: 'POST' })
}
export function generateAsset3D(prompt: string, format = 'glb'): Promise<{
  ok: boolean
  state: string
  message: string
  producer?: string
  asset: GeneratedAsset3D | null
}> {
  return request('/api/tools/asset3d/generate', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ prompt, format }),
  })
}
export function listAsset3DAssets(): Promise<{ items: GeneratedAsset3D[]; count: number }> {
  return request('/api/tools/asset3d/assets')
}
