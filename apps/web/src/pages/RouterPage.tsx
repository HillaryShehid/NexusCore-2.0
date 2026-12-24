import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react'
import {
  ApiError,
  addCustomProvider,
  addCustomProviderModel,
  addRouterKey,
  deleteCustomProvider,
  deleteRouterKey,
  getRouterCatalog,
  getRouterModelLists,
  getRouterStats,
  grabFreeKeys,
  refreshCustomProvider,
  runModelCheck,
  resetRouterProviderUsage,
  setCustomProviderModel,
  setCustomProviderPrimary,
  setRouterMode,
  testCustomProvider,
  testRouter,
  type KeyStatus,
  type RouterKey,
  type RouterModelLists,
  type RouterProvider,
  type RouterProviderCatalog as RouterProviderCatalogData,
  type RouterStats,
  type RouterTestResult,
  type RoutingMode,
  type RoutingStrategyOption,
} from '../lib/api'
import AddKeyDialog from '../components/AddKeyDialog'
import AddKeyFields from '../components/AddKeyFields'
import BrandMark from '../components/BrandMark'
import FreeProvidersPanel from '../components/FreeProvidersPanel'
import Icon, { type IconName } from '../components/Icon'
import ModelListDialog, { type ModelListKind } from '../components/ModelListDialog'
import ModelScoreboard from '../components/ModelScoreboard'
import NairPanel from '../components/NairPanel'
import RouterEndpointPanel from '../components/RouterEndpointPanel'
import RouterLinkAll from '../components/RouterLinkAll'
import RouterOmniRoutePanel from '../components/RouterOmniRoutePanel'
import RouterProviderCatalog from '../components/RouterProviderCatalog'
import RouterRequestsPanel from '../components/RouterRequestsPanel'
import RouterSyncPanel from '../components/RouterSyncPanel'
import RouterTaskCombos from '../components/RouterTaskCombos'
import { prefersReducedMotion } from '../lib/motion'
import { SHIPPED_MODEL_SCOREBOARD, formatCheckedAt } from '../lib/modelScoreboard'
import { litePollMs, useLiteMode } from '../lib/liteMode'
import {
  FREE_PROVIDERS,
  PROVIDER_KEY_PAGES,
  type FreeProviderEntry,
} from '../lib/providerLinks'

const REFRESH_MS = 5000

const FREELMMAPI_HOSTED_URL = 'https://freellmapi.co/v1'
const FREELMMAPI_LOCAL_URL = 'http://localhost:3001/v1'
const FREELMMAPI_DESKTOP_URL = 'http://localhost:31415/v1'

const CUSTOM_PRESETS = [
  {
    id: 'hosted' as const,
    label: 'FreeLLMAPI (hosted URL)',
    name: 'FreeLLMAPI',
    baseUrl: FREELMMAPI_HOSTED_URL,
    keyHint: 'Paste your FreeLLMAPI instance key.',
  },
  {
    id: 'local' as const,
    label: 'FreeLLMAPI (self-hosted)',
    name: 'FreeLLMAPI (self-hosted)',
    baseUrl: FREELMMAPI_LOCAL_URL,
    keyHint: 'Use the key from your self-hosted FreeLLMAPI instance.',
  },
  {
    id: 'desktop' as const,
    label: 'FreeLLMAPI (desktop app)',
    name: 'FreeLLMAPI (desktop app)',
    baseUrl: FREELMMAPI_DESKTOP_URL,
    keyHint: 'Use the key from the FreeLLMAPI desktop app.',
  },
]

const FALLBACK_PROVIDERS: RouterProvider[] = [
  { id: 'groq', name: 'Groq' },
  { id: 'cerebras', name: 'Cerebras' },
  { id: 'gemini', name: 'Google Gemini' },
  { id: 'mistral', name: 'Mistral' },
  { id: 'openrouter', name: 'OpenRouter' },
]

const STRATEGY_OPTIONS: RoutingStrategyOption[] = [
  {
    id: 'task',
    label: 'Task-aware',
    detail: 'Best connected model for the task, with automatic fallback.',
  },
  { id: 'priority', label: 'Priority', detail: 'Uses the provider priority order first.' },
  {
    id: 'cheapest',
    label: 'Cheapest first',
    detail: 'Tries free providers and keyless fallback before paid ones.',
  },
  { id: 'round_robin', label: 'Round robin', detail: 'Spreads requests across providers in turn.' },
]

const ROUTER_SECTIONS: Array<{ id: string; label: string; icon: IconName }> = [
  { id: 'router-overview', label: 'Overview', icon: 'overview' },
  { id: 'router-nair', label: 'NAIR', icon: 'route' },
  { id: 'router-omniroute', label: 'NexusRoute console', icon: 'server' },
  { id: 'router-endpoint', label: 'Endpoint', icon: 'globe' },
  { id: 'router-providers', label: 'Providers', icon: 'server' },
  { id: 'router-requests', label: 'Requests', icon: 'hash' },
  { id: 'router-key-pool', label: 'Key pool', icon: 'credit-card' },
  { id: 'router-models', label: 'Models by task', icon: 'route' },
  { id: 'router-quotas', label: 'Quotas', icon: 'trophy' },
  { id: 'router-compression', label: 'Compression', icon: 'blocks' },
  { id: 'router-sync', label: 'NexusRoute sync', icon: 'globe' },
]

const statusStyles: Record<KeyStatus, string> = {
  active: 'border-teal/30 bg-teal/10 text-teal',
  cooldown: 'border-amber-400/30 bg-amber-400/10 text-amber-300',
  invalid: 'border-rose-400/30 bg-rose-400/10 text-rose-300',
  untested: 'border-slate-400/30 bg-slate-400/10 text-slate-300',
}

function StatCard({ label, value, detail }: { label: string; value: string; detail?: string }) {
  return (
    <article className="router-stat-card">
      <p>{label}</p>
      <strong>{value}</strong>
      {detail && <span>{detail}</span>}
    </article>
  )
}

function statusLabel(key: RouterStats['keys'][number]): string {
  if (key.status === 'cooldown') {
    return `Cooldown ${key.cooldown_remaining}s`
  }
  if (key.status === 'invalid') {
    return 'Invalid'
  }
  if (key.status === 'untested') {
    return 'Not tested'
  }
  return 'Active'
}

function modelCountLabel(count: number | undefined | null, known?: boolean): string {
  if (known === false || typeof count !== 'number') return 'models unknown'
  return `${count} ${count === 1 ? 'model' : 'models'}`
}

function modelsFromInput(value: string): string[] {
  const models: string[] = []
  for (const raw of value.split(',')) {
    const model = raw.trim()
    if (model && !models.includes(model)) {
      models.push(model)
    }
  }
  return models
}

export default function RouterPage() {
  const lite = useLiteMode()
  const [stats, setStats] = useState<RouterStats | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [catalog, setCatalog] = useState<RouterProviderCatalogData | null>(null)
  const [catalogError, setCatalogError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  const [activeSection, setActiveSection] = useState('router-providers')
  const [resettingQuota, setResettingQuota] = useState<string | null>(null)

  const [label, setLabel] = useState('')
  const [provider, setProvider] = useState('groq')
  const [apiKey, setApiKey] = useState('')
  const [baseUrl, setBaseUrl] = useState('')
  const [model, setModel] = useState('')
  const [adding, setAdding] = useState(false)
  const [testing, setTesting] = useState(false)
  const [grabbing, setGrabbing] = useState(false)
  const [testResult, setTestResult] = useState<RouterTestResult | null>(null)
  const [testError, setTestError] = useState<string | null>(null)
  const [checkingModels, setCheckingModels] = useState(false)
  const [modelCheckError, setModelCheckError] = useState<string | null>(null)
  const [modelListKind, setModelListKind] = useState<ModelListKind | null>(null)
  const [modelLists, setModelLists] = useState<RouterModelLists | null>(null)
  const [modelListLoading, setModelListLoading] = useState(false)
  const [modelListError, setModelListError] = useState<string | null>(null)
  const closeModelList = useCallback(() => setModelListKind(null), [])

  const apiKeyRef = useRef<HTMLInputElement | null>(null)
  const [addKeyOpen, setAddKeyOpen] = useState(false)
  const [addKeyProviderLabel, setAddKeyProviderLabel] = useState<string | null>(null)
  const [addKeyCustomHint, setAddKeyCustomHint] = useState<string | undefined>(undefined)
  const [providerQuery, setProviderQuery] = useState('')
  const closeAddKeyDialog = useCallback(() => setAddKeyOpen(false), [])

  const [customName, setCustomName] = useState('')
  const [customBaseUrl, setCustomBaseUrl] = useState('')
  const [customApiKey, setCustomApiKey] = useState('')
  const [customModels, setCustomModels] = useState('')
  const [customPrimary, setCustomPrimary] = useState(false)
  const [customPreset, setCustomPreset] = useState<'hosted' | 'local' | 'desktop' | null>(null)
  const [savingCustom, setSavingCustom] = useState(false)
  const [testingCustom, setTestingCustom] = useState<string | null>(null)
  const [refreshingCustom, setRefreshingCustom] = useState<string | null>(null)
  const [addingCustomModel, setAddingCustomModel] = useState<string | null>(null)
  const [resettingUsage, setResettingUsage] = useState<string | null>(null)
  const [customNotice, setCustomNotice] = useState<string | null>(null)
  const [customError, setCustomError] = useState<string | null>(null)
  const [customModelChoice, setCustomModelChoice] = useState<Record<string, string>>({})
  const [customAllModels, setCustomAllModels] = useState<Record<string, boolean>>({})
  const [customNewModel, setCustomNewModel] = useState<Record<string, string>>({})
  const [customTestResults, setCustomTestResults] = useState<
    Record<string, RouterTestResult | string>
  >({})

  const message = (cause: unknown, fallback: string) =>
    cause instanceof ApiError ? cause.message : fallback

  const refresh = useCallback(async () => {
    try {
      setStats(await getRouterStats())
      setLoadError(null)
    } catch (cause) {
      setLoadError(message(cause, 'Could not read the key pool. Is the backend running?'))
    }
  }, [])

  const loadCatalog = useCallback(async (quiet = false) => {
    try {
      setCatalog(await getRouterCatalog())
      setCatalogError(null)
    } catch (cause) {
      if (!quiet) {
        setCatalogError(
          message(cause, 'Could not load the provider catalog. Is the backend running?'),
        )
      }
    }
  }, [])

  useEffect(() => {
    void refresh()
    void loadCatalog()
    const timer = window.setInterval(() => {
      void refresh()
      void loadCatalog(true)
    }, litePollMs(REFRESH_MS))
    return () => window.clearInterval(timer)
  }, [refresh, loadCatalog, lite.effective])

  function jumpToSection(id: string) {
    setActiveSection(id)
    document.getElementById(id)?.scrollIntoView?.({
      behavior: prefersReducedMotion() ? 'auto' : 'smooth',
      block: 'start',
    })
  }

  async function changeMode(mode: RoutingMode) {
    if (!stats || stats.mode === mode) {
      return
    }
    setActionError(null)
    try {
      await setRouterMode(mode)
      await refresh()
    } catch (cause) {
      setActionError(message(cause, 'Could not save the routing strategy.'))
    }
  }

  async function submitKey(event: FormEvent<HTMLFormElement>): Promise<boolean> {
    event.preventDefault()
    setActionError(null)
    setNotice(null)
    if (!apiKey.trim()) {
      setActionError('Paste the provider key first.')
      return false
    }

    setAdding(true)
    try {
      const created = await addRouterKey(
        label.trim(),
        provider,
        apiKey.trim(),
        baseUrl,
        model,
      )
      setLabel('')
      setApiKey('')
      setBaseUrl('')
      setModel('')
      setNotice(`Added ${created.label} (${created.provider_name}) as ${created.masked_key}.`)
      await refresh()
      return true
    } catch (cause) {
      setActionError(message(cause, 'Could not add that key.'))
      return false
    } finally {
      setAdding(false)
    }
  }

  async function submitDialogKey(event: FormEvent<HTMLFormElement>) {
    const added = await submitKey(event)
    if (added) {
      closeAddKeyDialog()
    }
  }

  function changeDialogProvider(next: string) {
    setProvider(next)
    setBaseUrl(PROVIDER_KEY_PAGES[next]?.baseUrl ?? '')
    setModel('')
    setAddKeyProviderLabel(null)
    setAddKeyCustomHint(undefined)
  }

  function openAddKeyForProvider(entry: FreeProviderEntry) {
    setProvider(entry.provider)
    setBaseUrl(entry.baseUrl)
    setModel('')
    setApiKey('')
    setLabel(entry.provider === 'custom' ? entry.name : '')
    setActionError(null)
    setNotice(null)
    setTestError(null)
    setTestResult(null)
    setAddKeyProviderLabel(entry.dialogProviderLabel ?? null)
    setAddKeyCustomHint(entry.dialogHint)
    setAddKeyOpen(true)
  }

  function jumpToFreeProviders() {
    document.getElementById('free-providers')?.scrollIntoView?.({
      behavior: prefersReducedMotion() ? 'auto' : 'smooth',
      block: 'start',
    })
    document.getElementById('free-provider-search')?.focus({ preventScroll: true })
  }

  async function removeKey(id: string) {
    setActionError(null)
    setNotice(null)
    try {
      await deleteRouterKey(id)
      await refresh()
    } catch (cause) {
      setActionError(message(cause, 'Could not remove that key.'))
    }
  }

  async function resetQuotaUsage(providerId: string, providerName: string) {
    setActionError(null)
    setNotice(null)
    setResettingQuota(providerId)
    try {
      await resetRouterProviderUsage(providerId)
      setNotice(`Reset today's counter for ${providerName}.`)
      await loadCatalog(true)
    } catch (cause) {
      setActionError(message(cause, 'Could not reset that counter.'))
    } finally {
      setResettingQuota(null)
    }
  }

  function applyCustomPreset(id: 'hosted' | 'local' | 'desktop') {
    const preset = CUSTOM_PRESETS.find((item) => item.id === id)
    if (!preset) return
    setCustomPreset(id)
    setCustomName(preset.name)
    setCustomBaseUrl(preset.baseUrl)
    setCustomModels('')
    setCustomApiKey('')
    setCustomPrimary(false)
    setCustomError(null)
    setCustomNotice(null)
  }

  async function submitCustomProvider(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setCustomError(null)
    setCustomNotice(null)
    const models = modelsFromInput(customModels)
    if (!customName.trim() || !customBaseUrl.trim() || !customApiKey.trim()) {
      setCustomError('Add a name, base URL and key for the custom provider.')
      return
    }

    setSavingCustom(true)
    try {
      const created = await addCustomProvider({
        name: customName.trim(),
        base_url: customBaseUrl.trim(),
        api_key: customApiKey.trim(),
        models,
        primary: customPrimary,
      })
      setCustomName('')
      setCustomBaseUrl('')
      setCustomApiKey('')
      setCustomModels('')
      setCustomPrimary(false)
      setCustomPreset(null)
      const count = created.model_count ?? created.models?.length ?? 0
      setCustomNotice(
        created.unreachable_reason
          ? `Saved ${created.label}. ${created.unreachable_reason}`
          : created.models_error
            ? `Saved ${created.label}, but the model list could not be fetched: ${created.models_error}`
            : `Saved ${created.label} with ${count} model${count === 1 ? '' : 's'}. It is not tested yet; use Test before Nexus routes to it.`,
      )
      await refresh()
    } catch (cause) {
      setCustomError(message(cause, 'Could not save that custom provider.'))
    } finally {
      setSavingCustom(false)
    }
  }

  async function removeCustomProvider(provider: RouterKey) {
    setCustomError(null)
    setCustomNotice(null)
    try {
      await deleteCustomProvider(provider.id)
      setCustomNotice(`Removed ${provider.label}.`)
      await refresh()
    } catch (cause) {
      setCustomError(message(cause, 'Could not remove that custom provider.'))
    }
  }

  async function runCustomTest(provider: RouterKey) {
    setCustomError(null)
    setCustomNotice(null)
    setTestingCustom(provider.id)
    setCustomTestResults((current) => {
      const next = { ...current }
      delete next[provider.id]
      return next
    })
    try {
      const selected =
        customModelChoice[provider.id] ??
        provider.selected_model ??
        provider.models?.[0] ??
        ''
      const result = await testCustomProvider(provider.id, selected)
      setCustomTestResults((current) => ({ ...current, [provider.id]: result }))
      setCustomNotice(`${provider.label} works. Nexus can now use it in the pool.`)
      await refresh()
    } catch (cause) {
      setCustomTestResults((current) => ({
        ...current,
        [provider.id]: message(cause, 'The custom provider test failed.'),
      }))
      await refresh()
    } finally {
      setTestingCustom(null)
    }
  }

  async function changeCustomPrimary(provider: RouterKey, primary: boolean) {
    setCustomError(null)
    setCustomNotice(null)
    try {
      await setCustomProviderPrimary(provider.id, primary)
      setCustomNotice(
        primary
          ? `${provider.label} is now tried first.`
          : `${provider.label} is no longer primary.`,
      )
      await refresh()
    } catch (cause) {
      setCustomError(message(cause, 'Could not change the primary provider.'))
    }
  }

  async function resetCustomUsage(provider: RouterKey) {
    setCustomError(null)
    setCustomNotice(null)
    setResettingUsage(provider.provider)
    try {
      await resetRouterProviderUsage(provider.provider)
      setCustomNotice(`Reset today's counter for ${provider.label}.`)
      await refresh()
    } catch (cause) {
      setCustomError(message(cause, 'Could not reset that counter.'))
    } finally {
      setResettingUsage(null)
    }
  }

  async function changeCustomModel(provider: RouterKey, model: string) {
    setCustomModelChoice((current) => ({ ...current, [provider.id]: model }))
    setCustomError(null)
    setCustomNotice(null)
    try {
      await setCustomProviderModel(provider.id, model)
      setCustomNotice(`${model} is now the first model for ${provider.label}.`)
      await refresh()
    } catch (cause) {
      setCustomError(message(cause, 'Could not change the custom model.'))
    }
  }

  async function refreshCustomModels(provider: RouterKey) {
    setCustomError(null)
    setCustomNotice(null)
    setRefreshingCustom(provider.id)
    try {
      const updated = await refreshCustomProvider(provider.id)
      const count = updated.model_count ?? updated.models?.length ?? 0
      setCustomNotice(`${provider.label} now lists ${count} model${count === 1 ? '' : 's'}.`)
      await refresh()
    } catch (cause) {
      setCustomError(message(cause, 'Could not refresh the model list.'))
      await refresh()
    } finally {
      setRefreshingCustom(null)
    }
  }

  async function addCustomModelId(provider: RouterKey) {
    const modelId = (customNewModel[provider.id] ?? '').trim()
    if (!modelId) {
      setCustomError('Type a model id first, for example gpt-6.2-astra.')
      return
    }
    setCustomError(null)
    setCustomNotice(null)
    setAddingCustomModel(provider.id)
    try {
      const updated = await addCustomProviderModel(provider.id, modelId)
      setCustomNewModel((current) => ({ ...current, [provider.id]: '' }))
      setCustomNotice(`Added ${modelId} to ${provider.label}.`)
      setCustomModelChoice((current) => ({ ...current, [provider.id]: modelId }))
      await setCustomProviderModel(provider.id, modelId)
      await refresh()
      return updated
    } catch (cause) {
      setCustomError(message(cause, 'Could not add that model id.'))
      return null
    } finally {
      setAddingCustomModel(null)
    }
  }

  async function grabKeys() {
    setActionError(null)
    setNotice(null)
    setGrabbing(true)
    try {
      const started = await grabFreeKeys()
      setNotice(started.message)
    } catch (cause) {
      setActionError(message(cause, 'Could not start the key grabber.'))
    } finally {
      setGrabbing(false)
    }
  }

  async function runTest() {
    setTesting(true)
    setTestError(null)
    setTestResult(null)
    try {
      setTestResult(await testRouter(stats?.mode))
      await refresh()
    } catch (cause) {
      setTestError(message(cause, 'The test request failed.'))
    } finally {
      setTesting(false)
    }
  }

  async function runModelCheckNow(providerId: string | null) {
    if (!stats?.model_check) return
    if (checkingModels || stats.model_check.job?.running) return
    setModelCheckError(null)
    setCheckingModels(true)
    try {
      const next = await runModelCheck(providerId)
      setStats((current) => (current ? { ...current, model_check: next } : current))
      if (next.job?.blocked) {
        setModelCheckError(
          `Cooldown is active. Try again in ${next.job.cooldown_remaining ?? 0}s.`,
        )
      } else if (!next.job?.running) {
        await refresh()
      }
    } catch {
      // Keep this fixed and plain; a missing route or raw status never shows.
      setModelCheckError('The model check could not start. Try again.')
    } finally {
      setCheckingModels(false)
    }
  }

  async function openModelList(kind: ModelListKind) {
    setModelListKind(kind)
    setModelListLoading(true)
    setModelListError(null)
    try {
      setModelLists(await getRouterModelLists())
    } catch (cause) {
      setModelListError(
        message(cause, 'Could not read the model lists. Is the backend running?'),
      )
    } finally {
      setModelListLoading(false)
    }
  }

  const keys = stats?.keys ?? []
  const keylessRows = stats?.keyless ?? []
  const liveScoreboard = stats?.model_check ?? null
  const usingFallback = liveScoreboard === null
  const hasRealRun = Boolean(liveScoreboard?.run_id)
  const liveCheck = liveScoreboard?.summary
  const reportKeys = liveScoreboard?.keys ?? []
  const reportKeyRows = reportKeys.filter((row) => row.key_kind === 'key')
  const reportKeylessRows = reportKeys.filter((row) => row.key_kind === 'keyless')
  const reportByKey = new Map(reportKeys.map((row) => [row.key_id, row]))
  const reportKeylessByProvider = new Map(
    reportKeylessRows.map((row) => [row.provider, row]),
  )
  const reportKnownModels = reportKeyRows.reduce(
    (total, row) => total + (row.models_unknown ? 0 : row.models_listed.length),
    0,
  )
  const reportUnknownKeys = reportKeyRows.filter((row) => row.models_unknown).length
  const totalModels = hasRealRun ? reportKnownModels : (stats?.total_models ?? 0)
  const unknownModelKeys = hasRealRun
    ? reportUnknownKeys
    : (stats?.unknown_model_keys ?? 0)
  const keysSaved = hasRealRun
    ? (liveScoreboard?.keys_saved ?? reportKeyRows.length)
    : keys.length
  const keysActive = hasRealRun
    ? (liveScoreboard?.keys_active ?? 0)
    : (stats?.active_keys ?? 0)
  const modelCheck = {
    models_total: liveCheck?.models_total ?? 0,
    models_answered: liveCheck?.models_answered ?? 0,
    models_failed: liveCheck?.models_failed ?? 0,
    models_not_tested: liveCheck?.models_not_tested ?? 0,
    keys_saved: keysSaved,
    keys_active: keysActive,
    keys_answered: liveScoreboard?.keys_answered ?? 0,
    models_unknown: hasRealRun
      ? (liveScoreboard?.models_unknown ?? 0)
      : unknownModelKeys,
  }
  const totalModelsLabel =
    totalModels === 0 && unknownModelKeys > 0
      ? 'Models unknown'
      : modelCountLabel(totalModels, true)
  const poolBreakdown = [
    ...keys.map((key) => {
      const reportRow = reportByKey.get(key.id)
      return {
        id: `key-${key.id}`,
        provider: key.provider,
        providerName: key.provider_name,
        keyHint: key.masked_key,
        status: key.status === 'active' ? 'active' : statusLabel(key).toLowerCase(),
        models: reportRow
          ? reportRow.models_unknown
            ? 'models unknown'
            : modelCountLabel(reportRow.models_listed.length, true)
          : modelCountLabel(key.model_count, key.models_known),
        keyless: false,
      }
    }),
    ...keylessRows.map((row) => {
      const reportRow = reportKeylessByProvider.get(row.provider)
      return {
        id: `keyless-${row.provider}`,
        provider: row.provider,
        providerName: row.name,
        keyHint: 'No key needed',
        status: 'active',
        models: reportRow
          ? reportRow.models_unknown
            ? 'models unknown'
            : modelCountLabel(reportRow.models_listed.length, true)
          : modelCountLabel(row.model_count, row.models_known),
        keyless: true,
      }
    }),
  ]
  const providers = stats?.providers?.length ? stats.providers : FALLBACK_PROVIDERS
  const customProviders = stats?.custom_providers?.length
    ? stats.custom_providers
    : keys.filter((key) => key.custom)
  const builtInProviders = providers.filter((item) => !item.custom)
  const measured = keys.filter((key) => key.last_latency_ms > 0)
  const averageLatency = measured.length
    ? Math.round(measured.reduce((total, key) => total + key.last_latency_ms, 0) / measured.length)
    : null
  const lastProviderName = stats?.last_provider
    ? providers.find((item) => item.id === stats.last_provider)?.name ?? stats.last_provider
    : null
  const providerOptions =
    provider === 'custom' && !builtInProviders.some((item) => item.id === 'custom')
      ? [...builtInProviders, { id: 'custom', name: 'Custom endpoint' }]
      : builtInProviders
  const dialogProviders = providerOptions.map((item) =>
    item.id === 'custom' && addKeyProviderLabel
      ? { ...item, name: addKeyProviderLabel }
      : item,
  )
  const providerSearch = providerQuery.trim().toLowerCase()
  const filteredFreeProviders = providerSearch
    ? FREE_PROVIDERS.filter((entry) =>
        [
          entry.name,
          entry.description,
          entry.id,
          entry.noSignupNote ?? '',
          entry.keyUrl ? 'key signup' : 'local no signup page',
        ]
          .join(' ')
          .toLowerCase()
          .includes(providerSearch),
      )
    : FREE_PROVIDERS
  const strategyOptions = stats?.routing?.strategies ?? STRATEGY_OPTIONS
  const currentStrategyLabel =
    strategyOptions.find((item) => item.id === stats?.mode)?.label ??
    stats?.routing?.strategy_label ??
    'Task-aware'
  const connectedProviders =
    catalog?.providers.filter((item) => item.state === 'connected').length ?? 0
  const catalogTasks = catalog?.routing?.tasks ?? []
  const taskLabels = Object.fromEntries(catalogTasks.map((task) => [task.id, task.label]))
  const comboRefreshSignal = `${keys.length}:${keys.filter((item) => item.status === 'active').length}`
  const quotaProviders = catalog?.providers.filter((item) => item.usage) ?? []

  return (
    <section aria-labelledby="router-title" className="section-page router-page">
      <header className="router-page-head">
        <p className="eyebrow">02 — Router</p>
        <h1 className="router-page-title" id="router-title">
          NexusRoute
        </h1>
        <p className="router-page-lede">Pick a provider. Nexus handles the rest.</p>
      </header>

      {loadError && (
        <p className="router-inline-error" role="alert">
          {loadError}
        </p>
      )}

      <div className="router-shell">
        <nav aria-label="NexusRoute sections" className="router-sidebar">
          {ROUTER_SECTIONS.map((section) => (
            <button
              aria-current={activeSection === section.id ? 'page' : undefined}
              className={activeSection === section.id ? 'is-active' : undefined}
              key={section.id}
              onClick={() => jumpToSection(section.id)}
              type="button"
            >
              <Icon name={section.icon} size={16} />
              <span>{section.label}</span>
            </button>
          ))}
        </nav>

        <div className="router-content">
          <RouterOmniRoutePanel />

          <RouterEndpointPanel />

          <NairPanel />

          <RouterLinkAll
            onPoolChanged={async () => {
              await refresh()
              await loadCatalog(true)
            }}
          />

          <RouterProviderCatalog
            catalog={catalog}
            loadError={catalogError}
            onPoolChanged={refresh}
            onReload={loadCatalog}
          />

          <section
            aria-labelledby="router-overview-title"
            className="router-section router-overview"
            id="router-overview"
          >
            <div className="router-section-head">
              <div>
                <p className="router-kicker">Overview</p>
                <h2 className="router-section-title" id="router-overview-title">
                  At a glance
                </h2>
                <p className="router-section-lede">
                  One pool, one strategy, every provider.
                </p>
              </div>
            </div>
            <div className="router-overview-grid">
              <article>
                <span>Providers connected</span>
                <strong>{connectedProviders}</strong>
                <small>of {catalog?.providers.length ?? '—'}</small>
              </article>
              <article>
                <span>Keys in pool</span>
                <strong>{stats ? `${keysSaved} ${keysSaved === 1 ? 'key' : 'keys'}` : '—'}</strong>
                <small>{stats ? `${keysActive} active` : 'Loading'}</small>
              </article>
              <article>
                <span>Models these keys give</span>
                <strong>{stats ? totalModelsLabel : '—'}</strong>
                <small>
                  {stats
                    ? unknownModelKeys > 0
                      ? `${unknownModelKeys} unknown`
                      : 'Counted from pool model lists'
                    : 'Loading'}
                </small>
              </article>
              <article>
                <span>Current strategy</span>
                <strong>{currentStrategyLabel}</strong>
                <small>Saved in the pool</small>
              </article>
              <article>
                <span>Last used</span>
                <strong>{lastProviderName ?? '—'}</strong>
                <small>{stats?.last_provider ? 'Most recent request' : 'No request yet'}</small>
              </article>
            </div>
          </section>

          <section
            aria-labelledby="router-key-pool-title"
            className="router-section router-key-pool"
            id="router-key-pool"
          >
            <div className="router-section-head">
              <div>
                <p className="router-kicker">Key pool</p>
                <h2 className="router-section-title" id="router-key-pool-title">
                  Saved keys
                </h2>
                <p className="router-section-lede">
                  Keys for this account. Refreshes every 5s.
                </p>
              </div>
              <div className="router-head-actions">
                <button
                  className="router-secondary-button"
                  disabled={testing}
                  onClick={() => void runTest()}
                  type="button"
                >
                  {testing ? 'Testing…' : 'Test pool'}
                </button>
                <button
                  className="router-secondary-button"
                  disabled={grabbing}
                  onClick={() => void grabKeys()}
                  type="button"
                >
                  {grabbing ? 'Starting…' : 'Auto-grab keys'}
                </button>
              </div>
            </div>

            {testResult && (
              <div className="router-inline-notice">
                <p>
                  <strong>“{testResult.reply}”</strong> from {testResult.provider_name} ·{' '}
                  {testResult.model}
                </p>
                <p>
                  {testResult.latency_ms} ms · {testResult.tokens} tokens · key{' '}
                  {testResult.key_label}
                </p>
              </div>
            )}
            {testError && <p className="router-inline-error">{testError}</p>}
            {notice && <p className="router-inline-notice">{notice}</p>}
            {actionError && <p className="router-inline-error">{actionError}</p>}

            <div className="router-key-pool-top">
            <div className="router-pool-counts" data-testid="pool-counts">
              <div className="router-pool-count">
                <span>Keys saved</span>
                <strong>{keysSaved} {keysSaved === 1 ? 'key' : 'keys'}</strong>
              </div>
              <div className="router-pool-count">
                <span>Models these keys give</span>
                <strong>{totalModelsLabel}</strong>
              </div>
              <div className="router-pool-count">
                <span>Active keys</span>
                <strong>{stats ? `${keysActive} active` : '—'}</strong>
              </div>
              <div className="router-pool-count">
                <span>Models answered</span>
                <strong>{modelCheck.models_answered} answered</strong>
              </div>
              <div className="router-pool-count">
                <span>Models failed</span>
                <strong>{modelCheck.models_failed} failed</strong>
              </div>
              <div className="router-pool-count">
                <span>Models unknown</span>
                <strong>{modelCheck.models_unknown} unknown</strong>
              </div>
              {unknownModelKeys > 0 && (
                <p className="router-pool-unknown" data-testid="models-unknown-note">
                  Models unknown for {unknownModelKeys}{' '}
                  {unknownModelKeys === 1 ? 'entry' : 'entries'}.
                </p>
              )}
              {stats && keysActive === 0 && (
                <p className="router-pool-unknown" data-testid="no-active-keys">
                  No active keys saved. Only keyless routes can answer.
                </p>
              )}
              <p className="router-pool-note">One key can give many models.</p>
              <p className="router-pool-note" data-testid="model-check-summary">
                {liveScoreboard?.generated_at
                  ? `Last real model check: ${formatCheckedAt(liveScoreboard.generated_at)}. ${modelCheck.keys_saved} saved, ${modelCheck.keys_active} active; ${modelCheck.models_answered} answered, ${modelCheck.models_failed} failed, ${modelCheck.models_unknown} unknown.`
                  : 'No real model check saved yet. Run Check models now.'}
              </p>
            </div>
            <ModelScoreboard
              checking={checkingModels}
              error={usingFallback ? null : modelCheckError}
              fallback={usingFallback}
              onCheck={runModelCheckNow}
              scoreboard={liveScoreboard ?? SHIPPED_MODEL_SCOREBOARD}
            />
            </div>

            {poolBreakdown.length > 0 && (
              <div className="router-pool-breakdown" data-testid="pool-key-breakdown">
                <div className="router-pool-breakdown-head" aria-hidden="true">
                  <span>Provider</span>
                  <span>Key hint</span>
                  <span>Status</span>
                  <span>Models</span>
                </div>
                <ul>
                  {poolBreakdown.map((entry) => (
                    <li key={entry.id}>
                      <span className="router-pool-breakdown-name">
                        <BrandMark name={entry.providerName} slug={entry.provider} size={15} />
                        {entry.providerName}
                      </span>
                      <span className="router-pool-breakdown-key router-mono">
                        {entry.keyHint}
                      </span>
                      <span className="router-pool-breakdown-status">{entry.status}</span>
                      <span className="router-pool-breakdown-models">{entry.models}</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}

            <div className="router-pool-pills">
              <button
                className="router-quiet-button"
                onClick={jumpToFreeProviders}
                type="button"
              >
                Free providers found · {FREE_PROVIDERS.length}
              </button>
              {stats?.keyless?.length ? (
                <button
                  aria-haspopup="dialog"
                  className="router-quiet-button is-teal"
                  onClick={() => void openModelList('keyless')}
                  type="button"
                >
                  Keyless tier ready · {stats.keyless[0].name}
                </button>
              ) : null}
              {stats?.catalog ? (
                <button
                  aria-haspopup="dialog"
                  className="router-quiet-button"
                  onClick={() => void openModelList('openrouter')}
                  type="button"
                >
                  {stats.catalog.openrouter_free} free OpenRouter models found
                </button>
              ) : null}
              {stats?.grab ? (
                <button
                  aria-haspopup="dialog"
                  className="router-quiet-button is-warn"
                  onClick={() => void openModelList('grab')}
                  type="button"
                >
                  Key grabber: {stats.grab.finished ? `${stats.grab.captured} captured` : 'watching…'}
                </button>
              ) : null}
            </div>

            {keys.length === 0 ? (
              <p className="router-empty">
                The pool is empty. Nexus still answers through the keyless Pollinations tier,
                then the single gateway in <code>.env</code> until you add a key.
              </p>
            ) : (
              <div className="router-table-wrap">
                <table className="router-table">
                  <thead>
                    <tr>
                      <th>Owner</th>
                      <th>Provider</th>
                      <th>Key</th>
                      <th>Status</th>
                      <th className="is-right">Models</th>
                      <th className="is-right">Requests</th>
                      <th className="is-right">Tokens</th>
                      <th className="is-right">Latency</th>
                      <th className="is-right"> </th>
                    </tr>
                  </thead>
                  <tbody>
                    {keys.map((key) => (
                      <tr key={key.id}>
                        <td>{key.label}</td>
                        <td>
                          <span className="router-provider-chip">
                            <BrandMark name={key.provider_name} slug={key.provider} size={16} />
                            {key.provider_name}
                          </span>
                        </td>
                        <td className="router-mono">{key.masked_key}</td>
                        <td>
                          <span
                            className={`router-status-pill ${statusStyles[key.status]}`}
                            title={key.last_error ?? undefined}
                          >
                            {statusLabel(key)}
                          </span>
                        </td>
                        <td className="is-right">
                          {modelCountLabel(key.model_count, key.models_known)}
                        </td>
                        <td className="is-right">{key.requests.toLocaleString()}</td>
                        <td className="is-right">{key.tokens.toLocaleString()}</td>
                        <td className="is-right">
                          {key.last_latency_ms ? `${key.last_latency_ms} ms` : '—'}
                        </td>
                        <td className="is-right">
                          {key.read_only ? (
                            <span className="router-muted">From .env</span>
                          ) : (
                            <button
                              aria-label={`Delete ${key.label}`}
                              className="router-quiet-button"
                              onClick={() => void removeKey(key.id)}
                              type="button"
                            >
                              Delete
                            </button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            <FreeProvidersPanel
              onQueryChange={setProviderQuery}
              onUseProvider={openAddKeyForProvider}
              providers={filteredFreeProviders}
              query={providerQuery}
              totalCount={FREE_PROVIDERS.length}
            />

            <article aria-labelledby="router-custom-title" className="router-subsection">
              <div className="router-subsection-head">
                <div>
                  <h3 id="router-custom-title">Custom providers</h3>
                  <p>
                    Add a gateway that speaks the OpenAI chat-completions shape. A custom
                    provider is used only after its Test passes.
                  </p>
                </div>
                <span className="router-count">{customProviders.length} saved</span>
              </div>

              <div className="router-preset-row">
                <span>Quick presets</span>
                {CUSTOM_PRESETS.map((preset) => (
                  <button
                    className={`router-quiet-button${
                      customPreset === preset.id ? ' is-teal' : ''
                    }`}
                    key={preset.id}
                    onClick={() => applyCustomPreset(preset.id)}
                    type="button"
                  >
                    {preset.label}
                  </button>
                ))}
              </div>
              <p className="router-muted">
                FreeLLMAPI is self-hosted: freellmapi.co is the project site, not a hosted chat
                API. Paste your instance URL (for example a public tunnel to the desktop app on
                port 31415) and its key. Leave models blank to fetch every model from
                /v1/models.
              </p>

              <form className="router-custom-form" onSubmit={submitCustomProvider}>
                <label>
                  <span>Provider name</span>
                  <input
                    maxLength={60}
                    onChange={(event) => setCustomName(event.target.value)}
                    placeholder="My FreeLLMAPI"
                    value={customName}
                  />
                </label>
                <label>
                  <span>Custom base URL</span>
                  <input
                    onChange={(event) => setCustomBaseUrl(event.target.value)}
                    placeholder="http://localhost:3001/v1"
                    value={customBaseUrl}
                  />
                </label>
                <label>
                  <span>Custom provider key</span>
                  <input
                    autoComplete="off"
                    onChange={(event) => setCustomApiKey(event.target.value)}
                    placeholder={
                      customPreset === 'hosted'
                        ? 'Paste the sk_live key'
                        : customPreset === 'local'
                          ? 'Paste any key'
                          : 'Paste the key'
                    }
                    type="password"
                    value={customApiKey}
                  />
                </label>
                <label>
                  <span>Models (optional, comma-separated)</span>
                  <input
                    onChange={(event) => setCustomModels(event.target.value)}
                    placeholder="Leave blank to fetch all models from /v1/models"
                    value={customModels}
                  />
                </label>
                <label className="router-check">
                  <input
                    checked={customPrimary}
                    onChange={(event) => setCustomPrimary(event.target.checked)}
                    type="checkbox"
                  />
                  Use as primary. Nexus tries this custom provider first after its Test passes.
                </label>
                <div className="router-form-actions">
                  <button
                    className="router-primary-button"
                    disabled={savingCustom}
                    type="submit"
                  >
                    {savingCustom ? 'Saving…' : 'Add custom provider'}
                  </button>
                  <span className="router-muted">
                    {customPreset === 'local' || customPreset === 'desktop'
                      ? 'A localhost URL works only when Nexus runs on the same computer or through a public tunnel.'
                      : 'On Render, use a public URL or tunnel for a self-hosted FreeLLMAPI instance.'}
                  </span>
                </div>
              </form>

              {customError && <p className="router-inline-error">{customError}</p>}
              {customNotice && <p className="router-inline-notice">{customNotice}</p>}

              <div className="router-custom-list">
                {customProviders.length === 0 ? (
                  <p className="router-empty">
                    No custom providers yet. Save one above, then Test it before Nexus uses it.
                  </p>
                ) : (
                  customProviders.map((customProvider) => {
                    const result = customTestResults[customProvider.id]
                    const selectedModel =
                      customModelChoice[customProvider.id] ??
                      customProvider.selected_model ??
                      customProvider.models?.[0] ??
                      ''
                    return (
                      <article className="router-custom-card" key={customProvider.id}>
                        <div className="router-custom-head">
                          <div>
                            <div className="router-custom-title">
                              <BrandMark
                                name={customProvider.label}
                                slug={customProvider.provider}
                                size={16}
                              />
                              <h4>{customProvider.label}</h4>
                              {customProvider.primary && (
                                <span className="router-status-pill is-teal">Primary</span>
                              )}
                              <span
                                className={`router-status-pill ${statusStyles[customProvider.status]}`}
                              >
                                {statusLabel(customProvider)}
                              </span>
                            </div>
                            <p className="router-mono">{customProvider.base_url}</p>
                          </div>
                          <div className="router-custom-actions">
                            <button
                              className="router-quiet-button"
                              onClick={() =>
                                void changeCustomPrimary(customProvider, !customProvider.primary)
                              }
                              type="button"
                            >
                              {customProvider.primary ? 'Remove primary' : 'Make primary'}
                            </button>
                            <button
                              className="router-secondary-button"
                              disabled={testingCustom === customProvider.id}
                              onClick={() => void runCustomTest(customProvider)}
                              type="button"
                            >
                              {testingCustom === customProvider.id ? 'Testing…' : 'Test'}
                            </button>
                            <button
                              aria-label={`Delete custom ${customProvider.label}`}
                              className="router-quiet-button"
                              onClick={() => void removeCustomProvider(customProvider)}
                              type="button"
                            >
                              Delete
                            </button>
                          </div>
                        </div>

                        <div className="router-custom-meta">
                          <p>
                            Key{' '}
                            <span className="router-mono">{customProvider.masked_key}</span>
                            {' · '}
                            {customProvider.model_count ?? customProvider.models?.length ?? 0}{' '}
                            models
                          </p>
                          <label>
                            <span>Model picker</span>
                            <select
                              aria-label={`Model picker for ${customProvider.label}`}
                              onChange={(event) =>
                                void changeCustomModel(customProvider, event.target.value)
                              }
                              value={selectedModel}
                            >
                              {(customProvider.models ?? []).map((modelName) => (
                                <option key={modelName} value={modelName}>
                                  {modelName}
                                </option>
                              ))}
                            </select>
                          </label>
                        </div>

                        <div className="router-custom-actions">
                          <button
                            className="router-quiet-button"
                            disabled={refreshingCustom === customProvider.id}
                            onClick={() => void refreshCustomModels(customProvider)}
                            type="button"
                          >
                            {refreshingCustom === customProvider.id
                              ? 'Refreshing…'
                              : 'Refresh models'}
                          </button>
                          <button
                            aria-expanded={Boolean(customAllModels[customProvider.id])}
                            className="router-quiet-button"
                            onClick={() =>
                              setCustomAllModels((current) => ({
                                ...current,
                                [customProvider.id]: !current[customProvider.id],
                              }))
                            }
                            type="button"
                          >
                            {customAllModels[customProvider.id]
                              ? 'Hide all models'
                              : `Show all ${customProvider.model_count ?? customProvider.models?.length ?? 0} models`}
                          </button>
                        </div>

                        {customProvider.models_error && (
                          <p className="router-inline-error">{customProvider.models_error}</p>
                        )}

                        {customAllModels[customProvider.id] && (
                          <div
                            aria-label={`All models from ${customProvider.label}`}
                            className="router-model-chips router-custom-all-models"
                          >
                            {(customProvider.models ?? []).length ? (
                              (customProvider.models ?? []).map((modelName) => (
                                <code key={modelName}>{modelName}</code>
                              ))
                            ) : (
                              <span className="router-muted">No models listed yet.</span>
                            )}
                          </div>
                        )}

                        <div className="router-custom-add-model">
                          <label>
                            <span>Add a custom model id</span>
                            <input
                              aria-label={`Add custom model id for ${customProvider.label}`}
                              onChange={(event) =>
                                setCustomNewModel((current) => ({
                                  ...current,
                                  [customProvider.id]: event.target.value,
                                }))
                              }
                              placeholder="gpt-6.2-astra"
                              value={customNewModel[customProvider.id] ?? ''}
                            />
                          </label>
                          <button
                            className="router-secondary-button"
                            disabled={addingCustomModel === customProvider.id}
                            onClick={() => void addCustomModelId(customProvider)}
                            type="button"
                          >
                            {addingCustomModel === customProvider.id ? 'Adding…' : 'Add model'}
                          </button>
                        </div>

                        {customProvider.usage && (
                          <div className="router-detail-usage">
                            <div className="router-detail-usage-head">
                              <span
                                className={
                                  customProvider.usage.near_limit ? 'is-warn' : undefined
                                }
                              >
                                {customProvider.usage.headline}
                              </span>
                              <button
                                aria-label={`Reset today's usage for ${customProvider.label}`}
                                className="router-quiet-button"
                                disabled={resettingUsage === customProvider.provider}
                                onClick={() => void resetCustomUsage(customProvider)}
                                type="button"
                              >
                                {resettingUsage === customProvider.provider
                                  ? 'Resetting…'
                                  : 'Reset today'}
                              </button>
                            </div>
                            {customProvider.usage.published && (
                              <>
                                <div className="router-usage-bar" aria-hidden="true">
                                  <span
                                    className={
                                      customProvider.usage.near_limit ? 'is-warn' : undefined
                                    }
                                    style={{
                                      width: `${Math.min(
                                        100,
                                        Math.max(0, customProvider.usage.limit_percent),
                                      )}%`,
                                    }}
                                  />
                                </div>
                                <div className="router-usage-lines">
                                  {customProvider.usage.limit_lines.map((line) => (
                                    <span key={line.kind}>
                                      {line.label}: {line.used} / {line.limit}
                                      {line.percent === null
                                        ? ''
                                        : ` (${Math.round(line.percent)}%)`}
                                    </span>
                                  ))}
                                </div>
                              </>
                            )}
                            <p>
                              {customProvider.usage.requests.toLocaleString()} requests today ·{' '}
                              {customProvider.usage.tokens_total.toLocaleString()} tokens
                            </p>
                          </div>
                        )}

                        {customProvider.unreachable_reason && (
                          <p className="router-inline-error">
                            {customProvider.unreachable_reason}
                          </p>
                        )}
                        {customProvider.last_error && !customProvider.unreachable_reason && (
                          <p className="router-inline-error">{customProvider.last_error}</p>
                        )}
                        {result &&
                          (typeof result === 'string' ? (
                            <p className="router-inline-error">{result}</p>
                          ) : (
                            <p className="router-inline-notice">
                              <strong>“{result.reply}”</strong> from {result.provider_name} ·{' '}
                              {result.model} · {result.latency_ms} ms
                            </p>
                          ))}
                      </article>
                    )
                  })
                )}
              </div>
            </article>
          </section>

          <section
            aria-labelledby="router-models-title"
            className="router-section router-models"
            id="router-models"
          >
            <div className="router-section-head">
              <div>
                <p className="router-kicker">Models by task</p>
                <h2 className="router-section-title" id="router-models-title">
                  Task choices
                </h2>
                <p className="router-section-lede">
                  Nexus detects the task locally and picks a model. Change the strategy when
                  you want a different order.
                </p>
              </div>
            </div>

            <article className="router-subsection">
              <div className="router-subsection-head">
                <div>
                  <h3>Routing strategy</h3>
                  <p>
                    Current strategy: <strong>{currentStrategyLabel}</strong>. Saved in the
                    pool, so Nexus chat uses it too.
                  </p>
                </div>
              </div>
              <div aria-label="Routing strategy" className="router-strategy-grid" role="group">
                {strategyOptions.map((strategy) => {
                  const selected = stats?.mode === strategy.id
                  return (
                    <button
                      aria-pressed={selected}
                      className={selected ? 'is-active' : undefined}
                      key={strategy.id}
                      onClick={() => void changeMode(strategy.id)}
                      type="button"
                    >
                      <span>{strategy.label}</span>
                      <small>{strategy.detail}</small>
                    </button>
                  )
                })}
              </div>
            </article>

            <article className="router-subsection">
              <div className="router-subsection-head">
                <div>
                  <h3>Model choice by task</h3>
                  <p>
                    When a model fails, NexusRoute falls back to the next connected model and
                    then to the keyless default.
                  </p>
                </div>
              </div>
              {catalogTasks.length ? (
                <ul className="router-task-list">
                  {catalogTasks.map((task) => (
                    <li key={task.id}>
                      <span>
                        <strong>{task.label}</strong>
                        <small>{task.detail}</small>
                      </span>
                      <span>{task.summary}</span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="router-muted">Loading task choices…</p>
              )}
            </article>

            <RouterTaskCombos refreshSignal={comboRefreshSignal} />
          </section>

          <section
            aria-labelledby="router-quotas-title"
            className="router-section router-quotas"
            id="router-quotas"
          >
            <div className="router-section-head">
              <div>
                <p className="router-kicker">Quotas</p>
                <h2 className="router-section-title" id="router-quotas-title">
                  Usage today
                </h2>
                <p className="router-section-lede">Reported by the providers.</p>
              </div>
            </div>

            <div className="router-stat-grid">
              <StatCard
                detail={stats ? `${keys.length} in the pool` : undefined}
                label="Active keys"
                value={stats ? `${stats.active_keys} / ${stats.total_keys}` : '—'}
              />
              <StatCard
                detail="Since the pool was created"
                label="Requests handled"
                value={stats ? stats.total_requests.toLocaleString() : '—'}
              />
              <StatCard
                detail="Reported by the providers"
                label="Tokens processed"
                value={stats ? stats.total_tokens.toLocaleString() : '—'}
              />
              <StatCard
                detail={lastProviderName ? `Last used: ${lastProviderName}` : 'No request yet'}
                label="Average speed"
                value={averageLatency === null ? '—' : `${averageLatency} ms`}
              />
            </div>

            {quotaProviders.length > 0 && (
              <div className="router-quota-list">
                {quotaProviders.map((quotaProvider) => (
                  <div className="router-quota-row" key={quotaProvider.id}>
                    <span className="router-quota-name">
                      <BrandMark
                        name={quotaProvider.name}
                        slug={quotaProvider.id}
                        size={16}
                      />
                      {quotaProvider.name}
                    </span>
                    <span
                      className={
                        quotaProvider.usage?.near_limit ? 'router-quota-warn' : undefined
                      }
                    >
                      {quotaProvider.usage?.headline}
                    </span>
                    <span className="router-muted">
                      {quotaProvider.usage?.requests.toLocaleString()} requests ·{' '}
                      {quotaProvider.usage?.tokens_total.toLocaleString()} tokens
                    </span>
                    <button
                      aria-label={`Reset today's usage for ${quotaProvider.name}`}
                      className="router-quiet-button"
                      disabled={resettingQuota === quotaProvider.id}
                      onClick={() => void resetQuotaUsage(quotaProvider.id, quotaProvider.name)}
                      type="button"
                    >
                      {resettingQuota === quotaProvider.id ? 'Resetting…' : 'Reset today'}
                    </button>
                  </div>
                ))}
              </div>
            )}
          </section>

          <section
            aria-labelledby="router-compression-title"
            className="router-section router-compression"
            id="router-compression"
          >
            <div className="router-section-head">
              <div>
                <p className="router-kicker">Compression</p>
                <h2 className="router-section-title" id="router-compression-title">
                  Token savings
                </h2>
                <p className="router-section-lede">This week.</p>
              </div>
            </div>

            {stats ? (
              <article className="router-subsection">
                <div className="router-compression-head">
                  <div>
                    <p className="router-kicker">Token compression</p>
                    <h3>{stats.compression?.sentence ?? 'No token savings recorded yet'}</h3>
                    {stats.compression && stats.compression.tokens_before > 0 && (
                      <p className="router-muted">
                        {stats.compression.tokens_before.toLocaleString()} →{' '}
                        {stats.compression.tokens_after.toLocaleString()} estimated tokens
                        across {stats.compression.requests.toLocaleString()} requests
                      </p>
                    )}
                  </div>
                  {stats.compression && Object.keys(stats.compression.modes).length > 0 && (
                    <div className="router-compression-modes">
                      {Object.entries(stats.compression.modes).map(([mode, row]) => (
                        <span key={mode}>
                          <strong>{mode === 'strong' ? 'Strong mode' : 'Light mode'}</strong>:{' '}
                          {row.saved_percent}% saved · {row.requests} requests
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              </article>
            ) : (
              <p className="router-muted">Loading token savings…</p>
            )}
          </section>

          <RouterRequestsPanel taskLabels={taskLabels} />

          <RouterSyncPanel
            catalog={catalog}
            onPoolChanged={refresh}
            onReload={loadCatalog}
          />
        </div>
      </div>

      {modelListKind && (
        <ModelListDialog
          data={modelLists}
          error={modelListError}
          kind={modelListKind}
          liveGrab={stats?.grab ?? null}
          loading={modelListLoading}
          onClose={closeModelList}
        />
      )}

      {addKeyOpen && (
        <AddKeyDialog initialFocusRef={apiKeyRef} onClose={closeAddKeyDialog}>
          <form onSubmit={(event) => void submitDialogKey(event)}>
            <AddKeyFields
              apiKey={apiKey}
              apiKeyRef={apiKeyRef}
              baseUrl={baseUrl}
              className="space-y-3"
              customProviderHint={addKeyCustomHint}
              label={label}
              model={model}
              onApiKeyChange={setApiKey}
              onBaseUrlChange={setBaseUrl}
              onLabelChange={setLabel}
              onModelChange={setModel}
              onProviderChange={changeDialogProvider}
              provider={provider}
              providers={dialogProviders}
              showBaseUrl
              showModel={provider === 'custom'}
            />
            <div className="mt-4 flex flex-wrap gap-2">
              <button
                className="rounded-xl border border-teal/25 bg-teal/15 px-4 py-2 text-xs font-medium text-teal transition hover:bg-teal/20 disabled:opacity-50"
                disabled={adding}
                type="submit"
              >
                {adding ? 'Adding…' : 'Add to pool'}
              </button>
            </div>
            {actionError && <p className="mt-3 text-[11px] text-rose-300">{actionError}</p>}
            {notice && <p className="mt-3 text-[11px] text-teal">{notice}</p>}
          </form>
        </AddKeyDialog>
      )}
    </section>
  )
}
