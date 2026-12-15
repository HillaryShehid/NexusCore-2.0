import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react'
import {
  ApiError,
  addCustomProvider,
  addRouterKey,
  deleteCustomProvider,
  deleteRouterKey,
  getRouterModelLists,
  getRouterStats,
  grabFreeKeys,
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
  type RouterStats,
  type RouterTestResult,
  type RoutingMode,
  type RoutingStrategyOption,
} from '../lib/api'
import BrandMark from '../components/BrandMark'
import PageHeaderIcon from '../components/PageHeaderIcon'
import ModelListDialog, { type ModelListKind } from '../components/ModelListDialog'
import AddKeyDialog from '../components/AddKeyDialog'
import AddKeyFields from '../components/AddKeyFields'
import FreeProvidersPanel from '../components/FreeProvidersPanel'
import RouterProviderCatalog from '../components/RouterProviderCatalog'
import { prefersReducedMotion } from '../lib/motion'
import { routerPage } from './destinations'
import {
  ADD_KEY_STEPS,
  FREE_PROVIDERS,
  PROVIDER_KEY_PAGES,
  type FreeProviderEntry,
} from '../lib/providerLinks'

const REFRESH_MS = 5000

const FREELMMAPI_HOSTED_URL = 'https://api.freellmapi.ai/v1'
const FREELMMAPI_LOCAL_URL = 'http://localhost:3001/v1'

const CUSTOM_PRESETS = [
  {
    id: 'hosted' as const,
    label: 'FreeLLMAPI (hosted)',
    name: 'FreeLLMAPI (hosted)',
    baseUrl: FREELMMAPI_HOSTED_URL,
    keyHint: 'Paste the key that starts with sk_live.',
  },
  {
    id: 'local' as const,
    label: 'FreeLLMAPI (local)',
    name: 'FreeLLMAPI (local)',
    baseUrl: FREELMMAPI_LOCAL_URL,
    keyHint: 'Use any key. This preset works only when the backend runs on your own computer.',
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
  { id: 'cheapest', label: 'Cheapest first', detail: 'Tries free providers and keyless fallback before paid ones.' },
  { id: 'round_robin', label: 'Round robin', detail: 'Spreads requests across providers in turn.' },
]

const statusStyles: Record<KeyStatus, string> = {
  active: 'border-teal/30 bg-teal/10 text-teal',
  cooldown: 'border-amber-400/30 bg-amber-400/10 text-amber-300',
  invalid: 'border-rose-400/30 bg-rose-400/10 text-rose-300',
  untested: 'border-slate-400/30 bg-slate-400/10 text-slate-300',
}

function StatCard({ label, value, detail }: { label: string; value: string; detail?: string }) {
  return (
    <article className="rounded-2xl border border-line bg-card p-4">
      <p className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">{label}</p>
      <p className="mt-2 text-2xl font-medium tracking-tight text-white">{value}</p>
      {detail && <p className="mt-1 truncate text-[11px] text-slate-500">{detail}</p>}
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
  const [stats, setStats] = useState<RouterStats | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)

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
  const [customPreset, setCustomPreset] = useState<'hosted' | 'local' | null>(null)
  const [savingCustom, setSavingCustom] = useState(false)
  const [testingCustom, setTestingCustom] = useState<string | null>(null)
  const [resettingUsage, setResettingUsage] = useState<string | null>(null)
  const [customNotice, setCustomNotice] = useState<string | null>(null)
  const [customError, setCustomError] = useState<string | null>(null)
  const [customModelChoice, setCustomModelChoice] = useState<Record<string, string>>({})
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

  useEffect(() => {
    void refresh()
    const timer = window.setInterval(() => {
      void refresh()
    }, REFRESH_MS)
    return () => window.clearInterval(timer)
  }, [refresh])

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

  function changeInlineProvider(next: string) {
    setProvider(next)
    setBaseUrl('')
    setModel('')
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

  function applyCustomPreset(id: 'hosted' | 'local') {
    const preset = CUSTOM_PRESETS.find((item) => item.id === id)
    if (!preset) return
    setCustomPreset(id)
    setCustomName(preset.name)
    setCustomBaseUrl(preset.baseUrl)
    setCustomModels('auto')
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
    if (!models.length) {
      setCustomError('Add at least one model name, separated by commas.')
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
      setCustomNotice(
        created.unreachable_reason
          ? `Saved ${created.label}. ${created.unreachable_reason}`
          : `Saved ${created.label}. It is not tested yet; use Test before Nexus routes to it.`,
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
      setCustomNotice(
        `${provider.label} works. Nexus can now use it in the pool.`,
      )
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

  return (
    <section aria-labelledby="router-title" className="section-page">
      <header className="section-hero">
        <PageHeaderIcon page={routerPage} />
        <p className="eyebrow">AI routing</p>
        <div className="section-title-row">
          <h1 className="section-heading" id="router-title">
            NexusRoute
          </h1>
          <span className="status-pill">Key pool · live</span>
        </div>
        <p className="section-lede">
          NexusRoute draws every message from the keys below. Task-aware is the default: it detects
          the task locally, picks the best connected model and falls back automatically. A
          rate-limited provider is skipped, and one that keeps failing cools down before a single
          trial request.
        </p>
      </header>

      {loadError && (
        <p className="mt-5 rounded-xl border border-rose-400/25 bg-rose-400/[0.07] px-4 py-3 text-xs text-rose-200">
          {loadError}
        </p>
      )}

      <RouterProviderCatalog onPoolChanged={refresh} />

      <div className="mt-6 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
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

      {stats && (
        <article className="mt-3 rounded-2xl border border-line bg-panel p-4">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <p className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">
                Token compression
              </p>
              <p className="mt-1.5 text-sm font-medium text-slate-200">
                {stats.compression?.sentence ?? 'No token savings recorded yet'}
              </p>
              {stats.compression && stats.compression.tokens_before > 0 && (
                <p className="mt-1 text-[11px] text-slate-500">
                  {stats.compression.tokens_before.toLocaleString()} →{' '}
                  {stats.compression.tokens_after.toLocaleString()} estimated tokens across{' '}
                  {stats.compression.requests.toLocaleString()} requests
                </p>
              )}
            </div>
            {stats.compression && Object.keys(stats.compression.modes).length > 0 && (
              <div className="flex flex-wrap gap-2">
                {Object.entries(stats.compression.modes).map(([mode, row]) => (
                  <span
                    className="rounded-lg border border-line bg-ink/50 px-2.5 py-1.5 text-[10px] text-slate-400"
                    key={mode}
                  >
                    <span className="font-medium text-slate-200">
                      {mode === 'strong' ? 'Strong mode' : 'Light mode'}
                    </span>
                    : {row.saved_percent}% saved · {row.requests} requests
                  </span>
                ))}
              </div>
            )}
          </div>
          <p className="mt-2 text-[10px] leading-relaxed text-slate-600">
            Token counts are estimated from text length. System instructions and the newest user
            message are never changed.
          </p>
        </article>
      )}

      <div className="mt-8 grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.15fr)]">
        <div className="space-y-4">
          <article className="rounded-2xl border border-line bg-panel p-5">
            <h2 className="text-sm font-medium text-slate-200">Routing strategy</h2>
            <p className="mt-1 text-xs text-slate-500">
              Current strategy:{' '}
              <span className="text-slate-300">{currentStrategyLabel}</span>. Saved in the pool,
              so Nexus chat uses it too.
            </p>
            <div
              aria-label="Routing strategy"
              className="mt-4 grid grid-cols-1 gap-1 rounded-xl border border-line bg-ink/60 p-1 sm:grid-cols-2"
              role="group"
            >
              {strategyOptions.map((strategy) => {
                const selected = stats?.mode === strategy.id
                return (
                  <button
                    aria-pressed={selected}
                    className={`rounded-lg px-3 py-2 text-left transition ${
                      selected
                        ? 'bg-teal/15 text-teal shadow-[inset_0_0_0_1px_rgb(76_224_193/25%)]'
                        : 'text-slate-400 hover:text-slate-200'
                    }`}
                    key={strategy.id}
                    onClick={() => void changeMode(strategy.id)}
                    type="button"
                  >
                    <span className="block text-xs font-medium">{strategy.label}</span>
                    <span className="mt-0.5 block text-[10px] text-slate-500">{strategy.detail}</span>
                  </button>
                )
              })}
            </div>
          </article>

          <form
            aria-hidden={addKeyOpen || undefined}
            className="rounded-2xl border border-line bg-panel p-5"
            data-tour="router-add-key"
            inert={addKeyOpen}
            onSubmit={(event) => void submitKey(event)}
          >
            <h2 className="text-sm font-medium text-slate-200">Add a key</h2>
            <p className="mt-1 text-xs text-slate-500">
              Free-tier keys only. The key is encrypted for this account and shown masked.
            </p>

            <div className="mt-4 rounded-xl border border-line bg-ink/35 px-4 py-3">
              <h3 className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">
                How to add a key
              </h3>
              <ol className="mt-2 list-decimal space-y-1 pl-4 text-[11px] leading-relaxed text-slate-500 marker:text-slate-600">
                {ADD_KEY_STEPS.map((step) => (
                  <li key={step}>{step}</li>
                ))}
              </ol>
            </div>

            <AddKeyFields
              apiKey={apiKey}
              baseUrl={baseUrl}
              className="mt-4 space-y-3"
              label={label}
              model={model}
              onApiKeyChange={setApiKey}
              onBaseUrlChange={setBaseUrl}
              onLabelChange={setLabel}
              onModelChange={setModel}
              onProviderChange={changeInlineProvider}
              provider={provider}
              providers={providerOptions}
              showBaseUrl={provider === 'custom'}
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
              <button
                className="rounded-xl border border-line bg-ink/60 px-4 py-2 text-xs font-medium text-slate-300 transition hover:border-teal/25 disabled:opacity-50"
                disabled={testing}
                onClick={() => void runTest()}
                type="button"
              >
                {testing ? 'Testing…' : 'Test pool'}
              </button>
              <button
                className="rounded-xl border border-line bg-ink/60 px-4 py-2 text-xs font-medium text-slate-300 transition hover:border-teal/25 disabled:opacity-50"
                disabled={grabbing}
                onClick={() => void grabKeys()}
                type="button"
              >
                {grabbing ? 'Starting…' : 'Auto-grab keys'}
              </button>
            </div>
            <p className="mt-2 text-[10px] leading-relaxed text-slate-600">
              Opens the five free key pages and watches your clipboard for five minutes. Each
              copied key is checked live before it is saved. This needs the backend on the same
              computer as your browser. Mistral keys have no prefix, so add those with the form.
            </p>

            {testResult && (
              <div className="mt-3 rounded-xl border border-teal/20 bg-teal/[0.06] px-3 py-2 text-[11px] text-slate-300">
                <p>
                  <span className="font-medium text-teal">“{testResult.reply}”</span> from{' '}
                  {testResult.provider_name} · {testResult.model}
                </p>
                <p className="mt-1 text-slate-500">
                  {testResult.latency_ms} ms · {testResult.tokens} tokens · key {testResult.key_label}
                </p>
              </div>
            )}
            {testError && (
              <p className="mt-3 rounded-xl border border-rose-400/25 bg-rose-400/[0.07] px-3 py-2 text-[11px] text-rose-200">
                {testError}
              </p>
            )}
            {notice && <p className="mt-3 text-[11px] text-teal">{notice}</p>}
            {actionError && <p className="mt-3 text-[11px] text-rose-300">{actionError}</p>}
          </form>
        </div>

        <article className="self-start rounded-2xl border border-line bg-panel p-5">
          <div className="flex items-center justify-between gap-3">
            <h2 className="text-sm font-medium text-slate-200">Key pool</h2>
            <span className="text-[10px] uppercase tracking-[0.14em] text-slate-600">
              Refreshes every 5s
            </span>
          </div>

          <div className="mt-2 flex flex-wrap gap-2 text-[10px] text-slate-500">
            <button
              className="rounded-md border border-line bg-ink/50 px-2 py-0.5 transition hover:border-teal/30 hover:text-slate-300"
              onClick={jumpToFreeProviders}
              type="button"
            >
              Free providers found · {FREE_PROVIDERS.length}
            </button>
            {stats?.keyless?.length ? (
              <button
                aria-haspopup="dialog"
                className="rounded-md border border-teal/20 bg-teal/[0.06] px-2 py-0.5 text-teal/80 transition hover:border-teal/40 hover:text-teal"
                onClick={() => void openModelList('keyless')}
                type="button"
              >
                Keyless tier ready · {stats.keyless[0].name}
              </button>
            ) : null}
            {stats?.catalog ? (
              <button
                aria-haspopup="dialog"
                className="rounded-md border border-line bg-ink/50 px-2 py-0.5 transition hover:border-teal/30 hover:text-slate-300"
                onClick={() => void openModelList('openrouter')}
                type="button"
              >
                {stats.catalog.openrouter_free} free OpenRouter models found
              </button>
            ) : null}
            {stats?.grab ? (
              <button
                aria-haspopup="dialog"
                className="rounded-md border border-amber-400/20 bg-amber-400/[0.06] px-2 py-0.5 text-amber-200/80 transition hover:border-amber-400/40 hover:text-amber-200"
                onClick={() => void openModelList('grab')}
                type="button"
              >
                Key grabber: {stats.grab.finished ? `${stats.grab.captured} captured` : 'watching…'}
              </button>
            ) : null}
          </div>

          {keys.length === 0 ? (
            <p className="mt-6 rounded-xl border border-dashed border-line px-4 py-8 text-center text-xs leading-relaxed text-slate-500">
              The pool is empty. Nexus still answers through the keyless Pollinations tier, then
              the single gateway in <code>.env</code> until you add a key.
            </p>
          ) : (
            <div className="mt-4 overflow-x-auto">
              <table className="w-full min-w-[620px] border-collapse text-left text-xs">
                <thead>
                  <tr className="text-[9px] uppercase tracking-[0.14em] text-slate-600">
                    <th className="pb-2 font-medium">Owner</th>
                    <th className="pb-2 font-medium">Provider</th>
                    <th className="pb-2 font-medium">Key</th>
                    <th className="pb-2 font-medium">Status</th>
                    <th className="pb-2 text-right font-medium">Requests</th>
                    <th className="pb-2 text-right font-medium">Tokens</th>
                    <th className="pb-2 text-right font-medium">Latency</th>
                    <th className="pb-2 text-right font-medium"> </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line/70">
                  {keys.map((key) => (
                    <tr key={key.id}>
                      <td className="py-2.5 pr-3 text-slate-300">{key.label}</td>
                      <td className="py-2.5 pr-3">
                        <span className="inline-flex items-center gap-1.5 whitespace-nowrap rounded-md border border-line bg-ink/60 px-2 py-0.5 text-[10px] text-slate-400">
                          <BrandMark name={key.provider_name} slug={key.provider} size={16} />
                          {key.provider_name}
                        </span>
                      </td>
                      <td className="py-2.5 pr-3 font-mono text-[11px] text-slate-500">
                        {key.masked_key}
                      </td>
                      <td className="py-2.5 pr-3">
                        <span
                          className={`inline-flex rounded-full border px-2 py-0.5 text-[10px] ${statusStyles[key.status]}`}
                          title={key.last_error ?? undefined}
                        >
                          {statusLabel(key)}
                        </span>
                      </td>
                      <td className="py-2.5 pr-3 text-right tabular-nums text-slate-400">
                        {key.requests.toLocaleString()}
                      </td>
                      <td className="py-2.5 pr-3 text-right tabular-nums text-slate-400">
                        {key.tokens.toLocaleString()}
                      </td>
                      <td className="py-2.5 pr-3 text-right tabular-nums text-slate-400">
                        {key.last_latency_ms ? `${key.last_latency_ms} ms` : '—'}
                      </td>
                      <td className="py-2.5 text-right">
                        {key.read_only ? (
                          <span className="text-[10px] text-slate-600">From .env</span>
                        ) : (
                          <button
                            aria-label={`Delete ${key.label}`}
                            className="rounded-md border border-line px-2 py-1 text-[10px] text-slate-500 transition hover:border-rose-400/40 hover:text-rose-300"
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
        </article>
      </div>

      <FreeProvidersPanel
        onQueryChange={setProviderQuery}
        onUseProvider={openAddKeyForProvider}
        providers={filteredFreeProviders}
        query={providerQuery}
        totalCount={FREE_PROVIDERS.length}
      />

      <article className="mt-8 rounded-2xl border border-line bg-panel p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="text-sm font-medium text-slate-200">Custom providers</h2>
            <p className="mt-1 max-w-2xl text-xs leading-relaxed text-slate-500">
              Add a gateway that speaks the OpenAI chat-completions shape: FreeLLMAPI,
              OmniRoute, LM Studio or Ollama. The key is encrypted for this account and
              never returned in full. A custom provider is used only after its Test passes.
            </p>
          </div>
          <span className="rounded-md border border-line bg-ink/50 px-2 py-1 text-[10px] text-slate-500">
            {customProviders.length} saved
          </span>
        </div>

        <div className="mt-5 flex flex-wrap items-center gap-2">
          <span className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">
            Quick presets
          </span>
          {CUSTOM_PRESETS.map((preset) => (
            <button
              className={`rounded-lg border px-3 py-1.5 text-[11px] transition ${
                customPreset === preset.id
                  ? 'border-teal/40 bg-teal/10 text-teal'
                  : 'border-line bg-ink/50 text-slate-400 hover:border-teal/25 hover:text-slate-200'
              }`}
              key={preset.id}
              onClick={() => applyCustomPreset(preset.id)}
              type="button"
            >
              {preset.label}
            </button>
          ))}
        </div>
        <p className="mt-2 text-[10px] leading-relaxed text-slate-600">
          FreeLLMAPI (hosted) needs a key that starts with sk_live. FreeLLMAPI (local) accepts any
          key and works only when the backend runs on your own computer. Both presets use the
          editable model name auto.
        </p>

        <form className="mt-4 grid gap-3 md:grid-cols-2" onSubmit={submitCustomProvider}>
          <label className="block">
            <span className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">
              Provider name
            </span>
            <input
              className="mt-1.5 w-full rounded-xl border border-line bg-ink/70 px-3 py-2 text-sm text-slate-200 outline-none placeholder:text-slate-600 focus:border-teal/40"
              maxLength={60}
              onChange={(event) => setCustomName(event.target.value)}
              placeholder="My FreeLLMAPI"
              value={customName}
            />
          </label>

          <label className="block">
            <span className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">
              Custom base URL
            </span>
            <input
              className="mt-1.5 w-full rounded-xl border border-line bg-ink/70 px-3 py-2 text-sm text-slate-200 outline-none placeholder:text-slate-600 focus:border-teal/40"
              onChange={(event) => setCustomBaseUrl(event.target.value)}
              placeholder="http://localhost:3001/v1"
              value={customBaseUrl}
            />
          </label>

          <label className="block">
            <span className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">
              Custom provider key
            </span>
            <input
              autoComplete="off"
              className="mt-1.5 w-full rounded-xl border border-line bg-ink/70 px-3 py-2 text-sm text-slate-200 outline-none placeholder:text-slate-600 focus:border-teal/40"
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

          <label className="block">
            <span className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">
              Models (comma-separated)
            </span>
            <input
              className="mt-1.5 w-full rounded-xl border border-line bg-ink/70 px-3 py-2 text-sm text-slate-200 outline-none placeholder:text-slate-600 focus:border-teal/40"
              onChange={(event) => setCustomModels(event.target.value)}
              placeholder="auto, model-a, model-b"
              value={customModels}
            />
          </label>

          <label className="flex items-center gap-2 text-xs text-slate-400 md:col-span-2">
            <input
              checked={customPrimary}
              className="accent-teal"
              onChange={(event) => setCustomPrimary(event.target.checked)}
              type="checkbox"
            />
            Use as primary. Nexus tries this custom provider first after its Test passes.
          </label>

          <div className="flex flex-wrap items-center gap-3 md:col-span-2">
            <button
              className="rounded-xl border border-teal/25 bg-teal/15 px-4 py-2 text-xs font-medium text-teal transition hover:bg-teal/20 disabled:opacity-50"
              disabled={savingCustom}
              type="submit"
            >
              {savingCustom ? 'Saving…' : 'Add custom provider'}
            </button>
            <span className="text-[10px] text-slate-600">
              {customPreset === 'local'
                ? 'FreeLLMAPI (local) works only when the backend runs on your own computer.'
                : 'A localhost URL works only when Nexus runs on the same computer.'}
            </span>
          </div>
        </form>

        {customError && (
          <p className="mt-3 rounded-xl border border-rose-400/25 bg-rose-400/[0.07] px-3 py-2 text-[11px] text-rose-200">
            {customError}
          </p>
        )}
        {customNotice && <p className="mt-3 text-[11px] text-teal">{customNotice}</p>}

        <div className="mt-5 space-y-3">
          {customProviders.length === 0 ? (
            <p className="rounded-xl border border-dashed border-line px-4 py-6 text-center text-xs text-slate-500">
              No custom providers yet. Save one above, then Test it before Nexus uses it.
            </p>
          ) : (
            customProviders.map((provider) => {
              const result = customTestResults[provider.id]
              const selectedModel =
                customModelChoice[provider.id] ??
                provider.selected_model ??
                provider.models?.[0] ??
                ''
              return (
                <article
                  className="rounded-xl border border-line bg-ink/35 p-4"
                  key={provider.id}
                >
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div>
                      <div className="flex flex-wrap items-center gap-2">
                        <BrandMark name={provider.label} slug={provider.provider} size={16} />
                        <h3 className="text-xs font-medium text-slate-200">
                          {provider.label}
                        </h3>
                        {provider.primary && (
                          <span className="rounded-full border border-teal/30 bg-teal/10 px-2 py-0.5 text-[9px] uppercase tracking-[0.1em] text-teal">
                            Primary
                          </span>
                        )}
                        <span
                          className={`inline-flex rounded-full border px-2 py-0.5 text-[10px] ${statusStyles[provider.status]}`}
                        >
                          {statusLabel(provider)}
                        </span>
                      </div>
                      <p className="mt-1 break-all font-mono text-[10px] text-slate-500">
                        {provider.base_url}
                      </p>
                    </div>
                    <div className="flex flex-wrap gap-2">
                      <button
                        className="rounded-md border border-line px-2 py-1 text-[10px] text-slate-400 transition hover:border-teal/30 hover:text-teal"
                        onClick={() => void changeCustomPrimary(provider, !provider.primary)}
                        type="button"
                      >
                        {provider.primary ? 'Remove primary' : 'Make primary'}
                      </button>
                      <button
                        className="rounded-md border border-teal/25 bg-teal/10 px-2 py-1 text-[10px] text-teal transition hover:bg-teal/15 disabled:opacity-50"
                        disabled={testingCustom === provider.id}
                        onClick={() => void runCustomTest(provider)}
                        type="button"
                      >
                        {testingCustom === provider.id ? 'Testing…' : 'Test'}
                      </button>
                      <button
                        aria-label={`Delete custom ${provider.label}`}
                        className="rounded-md border border-line px-2 py-1 text-[10px] text-slate-500 transition hover:border-rose-400/40 hover:text-rose-300"
                        onClick={() => void removeCustomProvider(provider)}
                        type="button"
                      >
                        Delete
                      </button>
                    </div>
                  </div>

                  <div className="mt-3 grid gap-2 text-[11px] text-slate-500 sm:grid-cols-2">
                    <p>
                      Key <span className="font-mono text-slate-400">{provider.masked_key}</span>
                    </p>
                    <label className="flex items-center gap-2">
                      <span className="shrink-0 text-[10px] uppercase tracking-[0.12em] text-slate-600">
                        Model picker
                      </span>
                      <select
                        aria-label={`Model picker for ${provider.label}`}
                        className="min-w-0 flex-1 rounded-lg border border-line bg-ink/70 px-2 py-1 text-[11px] text-slate-300 outline-none focus:border-teal/40"
                        onChange={(event) =>
                          void changeCustomModel(provider, event.target.value)
                        }
                        value={selectedModel}
                      >
                        {(provider.models ?? []).map((model) => (
                          <option key={model} value={model}>
                            {model}
                          </option>
                        ))}
                      </select>
                    </label>
                  </div>

                  {provider.usage && (
                    <div className="mt-3 rounded-lg border border-line bg-ink/50 px-3 py-2 text-[10px] leading-relaxed text-slate-500">
                      <div className="flex items-center justify-between gap-2">
                        <span
                          className={
                            provider.usage.near_limit
                              ? 'font-medium text-amber-300'
                              : 'text-slate-400'
                          }
                        >
                          {provider.usage.headline}
                        </span>
                        <button
                          aria-label={`Reset today's usage for ${provider.label}`}
                          className="shrink-0 rounded-md border border-line px-1.5 py-0.5 text-[9px] text-slate-400 transition hover:border-teal/25 hover:text-slate-200 disabled:opacity-50"
                          disabled={resettingUsage === provider.provider}
                          onClick={() => void resetCustomUsage(provider)}
                          type="button"
                        >
                          {resettingUsage === provider.provider ? 'Resetting…' : 'Reset today'}
                        </button>
                      </div>
                      {provider.usage.published && (
                        <>
                          <div className="mt-1 h-1 overflow-hidden rounded-full bg-ink/70">
                            <div
                              className={`h-full rounded-full ${
                                provider.usage.near_limit ? 'bg-amber-400' : 'bg-teal'
                              }`}
                              style={{
                                width: `${Math.min(100, Math.max(0, provider.usage.limit_percent))}%`,
                              }}
                            />
                          </div>
                          <div className="mt-1 flex flex-wrap gap-x-2 gap-y-0.5 text-[9px] text-slate-500">
                            {provider.usage.limit_lines.map((line) => (
                              <span key={line.kind}>
                                {line.label}: {line.used} / {line.limit}
                                {line.percent === null ? '' : ` (${Math.round(line.percent)}%)`}
                              </span>
                            ))}
                          </div>
                        </>
                      )}
                      <p className="mt-1 text-[9px] text-slate-500">
                        {provider.usage.requests.toLocaleString()} requests today ·{' '}
                        {provider.usage.tokens_total.toLocaleString()} tokens
                      </p>
                    </div>
                  )}

                  {provider.unreachable_reason && (
                    <p className="mt-2 rounded-lg border border-amber-400/20 bg-amber-400/[0.06] px-3 py-2 text-[11px] text-amber-200">
                      {provider.unreachable_reason}
                    </p>
                  )}
                  {provider.last_error && !provider.unreachable_reason && (
                    <p className="mt-2 text-[10px] leading-relaxed text-rose-300/90">
                      {provider.last_error}
                    </p>
                  )}
                  {result &&
                    (typeof result === 'string' ? (
                      <p className="mt-2 rounded-lg border border-rose-400/25 bg-rose-400/[0.07] px-3 py-2 text-[11px] text-rose-200">
                        {result}
                      </p>
                    ) : (
                      <p className="mt-2 rounded-lg border border-teal/20 bg-teal/[0.06] px-3 py-2 text-[11px] text-slate-300">
                        <span className="font-medium text-teal">“{result.reply}”</span> from{' '}
                        {result.provider_name} · {result.model} · {result.latency_ms} ms
                      </p>
                    ))}
                </article>
              )
            })
          )}
        </div>
      </article>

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
