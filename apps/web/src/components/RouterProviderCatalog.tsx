import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react'
import {
  ApiError,
  applyOmniRouteUpdates,
  connectRouterProvider,
  enableRouterProvider,
  getRouterCatalog,
  removeRouterProvider,
  resetRouterProviderUsage,
  syncOmniRouteCatalog,
  testRouterProvider,
  type CatalogProviderState,
  type OmniRoutePendingUpdate,
  type RouterCatalogProvider,
  type RouterProviderCatalog,
  type RouterProviderHealth,
  type RouterProviderUsage,
} from '../lib/api'
import BrandMark from './BrandMark'

type Props = {
  onPoolChanged?: () => void | Promise<void>
}

type Feedback = {
  worked: boolean
  message: string
  error?: string | null
  reply?: string | null
  model?: string | null
  latency_ms?: number
}

const STATE_LABELS: Record<CatalogProviderState, string> = {
  connected: 'Connected',
  not_connected: 'Not connected',
  testing: 'Testing',
  error: 'Error',
}

const STATE_STYLES: Record<CatalogProviderState, string> = {
  connected: 'border-teal/30 bg-teal/10 text-teal',
  not_connected: 'border-slate-400/25 bg-slate-400/10 text-slate-400',
  testing: 'border-amber-400/30 bg-amber-400/10 text-amber-300',
  error: 'border-rose-400/30 bg-rose-400/10 text-rose-300',
}

const TIER_STYLES: Record<string, string> = {
  keyless: 'border-teal/25 bg-teal/[0.08] text-teal',
  free: 'border-sky-400/25 bg-sky-400/[0.08] text-sky-300',
  paid: 'border-slate-400/25 bg-slate-400/[0.08] text-slate-300',
}

const HEALTH_STYLES: Record<string, string> = {
  healthy: 'border-teal/25 bg-teal/10 text-teal',
  cooling_down: 'border-amber-400/30 bg-amber-400/10 text-amber-300',
  no_models: 'border-slate-400/25 bg-slate-400/10 text-slate-400',
  trial: 'border-sky-400/25 bg-sky-400/10 text-sky-300',
}

const UPDATE_KIND_LABELS: Record<string, string> = {
  new_provider: 'New provider',
  key_url_changed: 'New key URL',
  free_tier_changed: 'Changed free tier',
  name_changed: 'Name changed',
}

function errorMessage(cause: unknown, fallback: string): string {
  return cause instanceof ApiError ? cause.message : fallback
}

function formatWhen(value: string | null | undefined): string {
  if (!value) return 'not checked yet'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString()
}

function StatePill({ state }: { state: CatalogProviderState }) {
  return (
    <span
      className={`inline-flex shrink-0 items-center rounded-full border px-2 py-0.5 text-[10px] ${STATE_STYLES[state]}`}
    >
      {STATE_LABELS[state]}
    </span>
  )
}

function HealthPill({ health }: { health: RouterProviderHealth }) {
  return (
    <span
      className={`inline-flex shrink-0 items-center rounded-full border px-2 py-0.5 text-[10px] ${
        HEALTH_STYLES[health.state] ?? 'border-slate-400/25 bg-slate-400/10 text-slate-400'
      }`}
      title={health.detail ?? undefined}
    >
      {health.label}
    </span>
  )
}

function ProviderUsageBlock({
  providerName,
  usage,
  canReset,
  resetting,
  onReset,
}: {
  providerName: string
  usage: RouterProviderUsage
  canReset: boolean
  resetting: boolean
  onReset: () => void
}) {
  const percent = Math.min(100, Math.max(0, usage.limit_percent))
  return (
    <div className="border-t border-line/60 px-3 py-2 text-[10px] leading-relaxed text-slate-500">
      <div className="flex items-center justify-between gap-2">
        <span className={usage.near_limit ? 'font-medium text-amber-300' : 'text-slate-400'}>
          {usage.headline}
        </span>
        {canReset && (
          <button
            aria-label={`Reset today's usage for ${providerName}`}
            className="shrink-0 rounded-md border border-line px-1.5 py-0.5 text-[9px] text-slate-400 transition hover:border-teal/25 hover:text-slate-200 disabled:opacity-50"
            disabled={resetting}
            onClick={onReset}
            type="button"
          >
            {resetting ? 'Resetting…' : 'Reset today'}
          </button>
        )}
      </div>
      {usage.published && (
        <>
          <div className="mt-1 h-1 overflow-hidden rounded-full bg-ink/70">
            <div
              className={`h-full rounded-full ${usage.near_limit ? 'bg-amber-400' : 'bg-teal'}`}
              style={{ width: `${percent}%` }}
            />
          </div>
          <div className="mt-1 flex flex-wrap gap-x-2 gap-y-0.5 text-[9px] text-slate-500">
            {usage.limit_lines.map((line) => (
              <span key={line.kind}>
                {line.label}: {line.used} / {line.limit}
                {line.percent === null ? '' : ` (${Math.round(line.percent)}%)`}
              </span>
            ))}
          </div>
        </>
      )}
      <p className="mt-1 text-[9px] text-slate-500">
        {usage.requests.toLocaleString()} requests today · {usage.tokens_total.toLocaleString()}{' '}
        tokens
      </p>
    </div>
  )
}

function updateDetail(item: OmniRoutePendingUpdate): string | null {
  if (item.kind === 'key_url_changed') {
    const current = item.current?.key_url ? String(item.current.key_url) : 'none'
    const next = item.candidate.key_url ? String(item.candidate.key_url) : ''
    return next ? `${current} → ${next}` : null
  }
  if (item.kind === 'free_tier_changed') {
    const current = item.current?.tier ? String(item.current.tier) : 'unknown'
    const next = item.candidate.tier ? String(item.candidate.tier) : ''
    return next ? `${current} → ${next}` : null
  }
  if (item.kind === 'name_changed') {
    const current = item.current?.name ? String(item.current.name) : 'unknown'
    const next = item.candidate.name ? String(item.candidate.name) : ''
    return next ? `${current} → ${next}` : null
  }
  if (item.kind === 'new_provider') {
    const tier = item.candidate.tier ? String(item.candidate.tier) : ''
    const url = item.candidate.key_url ? String(item.candidate.key_url) : ''
    return url ? `Key page: ${url}` : tier || null
  }
  return null
}

export default function RouterProviderCatalog({ onPoolChanged }: Props) {
  const [catalog, setCatalog] = useState<RouterProviderCatalog | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [keyInput, setKeyInput] = useState('')
  const [busy, setBusy] = useState<string | null>(null)
  const [feedback, setFeedback] = useState<Record<string, Feedback>>({})
  const [actionError, setActionError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  const loadCatalog = useCallback(async (quiet = false) => {
    try {
      const data = await getRouterCatalog()
      setCatalog(data)
      setLoadError(null)
    } catch (cause) {
      if (!quiet) {
        setLoadError(
          errorMessage(cause, 'Could not load the provider catalog. Is the backend running?'),
        )
      }
    }
  }, [])

  useEffect(() => {
    void loadCatalog()
    const timer = window.setInterval(() => {
      void loadCatalog(true)
    }, 5000)
    return () => window.clearInterval(timer)
  }, [loadCatalog])

  const selected = useMemo(
    () => catalog?.providers.find((provider) => provider.id === selectedId) ?? null,
    [catalog, selectedId],
  )

  function selectProvider(provider: RouterCatalogProvider) {
    setSelectedId(provider.id)
    setKeyInput('')
    setActionError(null)
    setNotice(null)
  }

  function stateFor(provider: RouterCatalogProvider): CatalogProviderState {
    if (busy && busy.startsWith(`${provider.id}:`)) {
      return 'testing'
    }
    return provider.state
  }

  async function refreshAfterAction() {
    await loadCatalog(true)
    await onPoolChanged?.()
  }

  function setProviderFeedback(providerId: string, next: Feedback) {
    setFeedback((current) => ({ ...current, [providerId]: next }))
  }

  async function handleConnect(provider: RouterCatalogProvider, event?: FormEvent<HTMLFormElement>) {
    event?.preventDefault()
    setActionError(null)
    setNotice(null)
    if (!keyInput.trim()) {
      setProviderFeedback(provider.id, {
        worked: false,
        message: 'Paste the provider key first.',
        error: 'Paste the provider key first.',
      })
      return
    }
    setBusy(`${provider.id}:connect`)
    try {
      const result = await connectRouterProvider(provider.id, keyInput)
      setKeyInput('')
      setProviderFeedback(provider.id, {
        worked: result.worked,
        message: result.message,
        error: result.error,
        reply: result.reply,
        model: result.model,
        latency_ms: result.latency_ms,
      })
      await refreshAfterAction()
    } catch (cause) {
      const message = errorMessage(cause, 'Could not connect that provider.')
      setProviderFeedback(provider.id, { worked: false, message, error: message })
    } finally {
      setBusy(null)
    }
  }

  async function handleTest(provider: RouterCatalogProvider) {
    setActionError(null)
    setNotice(null)
    setBusy(`${provider.id}:test`)
    try {
      const result = await testRouterProvider(provider.id)
      setProviderFeedback(provider.id, {
        worked: result.worked,
        message: result.message,
        error: result.error,
        reply: result.reply,
        model: result.model,
        latency_ms: result.latency_ms,
      })
      await refreshAfterAction()
    } catch (cause) {
      const message = errorMessage(cause, 'Could not test that provider.')
      setProviderFeedback(provider.id, { worked: false, message, error: message })
    } finally {
      setBusy(null)
    }
  }

  async function handleEnable(provider: RouterCatalogProvider) {
    setActionError(null)
    setNotice(null)
    setBusy(`${provider.id}:enable`)
    try {
      const result = await enableRouterProvider(provider.id)
      setProviderFeedback(provider.id, {
        worked: result.worked,
        message: result.message,
        error: result.error,
      })
      await refreshAfterAction()
    } catch (cause) {
      const message = errorMessage(cause, 'Could not enable that provider.')
      setProviderFeedback(provider.id, { worked: false, message, error: message })
    } finally {
      setBusy(null)
    }
  }

  async function handleRemove(provider: RouterCatalogProvider) {
    setActionError(null)
    setNotice(null)
    setBusy(`${provider.id}:remove`)
    try {
      const result = await removeRouterProvider(provider.id)
      setProviderFeedback(provider.id, {
        worked: true,
        message: result.message,
      })
      await refreshAfterAction()
    } catch (cause) {
      const message = errorMessage(cause, 'Could not remove that provider.')
      setProviderFeedback(provider.id, { worked: false, message, error: message })
    } finally {
      setBusy(null)
    }
  }

  async function handleSync() {
    setActionError(null)
    setNotice(null)
    setBusy('sync')
    try {
      const result = await syncOmniRouteCatalog()
      setNotice(
        result.pending_count
          ? `OmniRoute checked: ${result.pending_count} update(s) need review.`
          : 'OmniRoute checked: no new changes to review.',
      )
      await loadCatalog(true)
    } catch (cause) {
      setActionError(errorMessage(cause, 'Could not check OmniRoute for updates.'))
    } finally {
      setBusy(null)
    }
  }

  async function handleApply(ids?: string[]) {
    setActionError(null)
    setNotice(null)
    setBusy(ids?.length === 1 ? `apply:${ids[0]}` : 'apply-all')
    try {
      const result = await applyOmniRouteUpdates(ids)
      const appliedCount = result.applied_now?.length ?? 0
      setNotice(
        appliedCount
          ? `Applied ${appliedCount} update(s) to the catalog.`
          : 'No ready updates were applied.',
      )
      await loadCatalog(true)
      await onPoolChanged?.()
    } catch (cause) {
      setActionError(errorMessage(cause, 'Could not apply those updates.'))
    } finally {
      setBusy(null)
    }
  }

  async function handleResetUsage(provider: RouterCatalogProvider) {
    setActionError(null)
    setNotice(null)
    setBusy(`usage:${provider.id}`)
    try {
      const usage = await resetRouterProviderUsage(provider.id)
      setCatalog((current) =>
        current
          ? {
              ...current,
              providers: current.providers.map((item) =>
                item.id === provider.id ? { ...item, usage } : item,
              ),
              groups: current.groups.map((group) => ({
                ...group,
                providers: group.providers.map((item) =>
                  item.id === provider.id ? { ...item, usage } : item,
                ),
              })),
            }
          : current,
      )
      setNotice(`Reset today's counter for ${provider.name}.`)
      await onPoolChanged?.()
    } catch (cause) {
      setActionError(errorMessage(cause, 'Could not reset that counter.'))
    } finally {
      setBusy(null)
    }
  }

  if (!catalog) {
    if (!loadError) {
      return (
        <article className="router-catalog-loading mt-6 rounded-2xl border border-line bg-panel p-5">
          <h2 className="text-sm font-medium text-slate-200">Provider catalog</h2>
          <p className="mt-2 text-xs text-slate-500" key="catalog-loading">
            Loading providers…
          </p>
        </article>
      )
    }
    return (
      <article className="mt-6 rounded-2xl border border-line bg-panel p-5">
        <h2 className="text-sm font-medium text-slate-200">Provider catalog</h2>
        <p className="mt-2 text-xs text-rose-200">{loadError}</p>
        <button
          className="mt-3 rounded-lg border border-line bg-ink/60 px-3 py-1.5 text-xs text-slate-300 transition hover:border-teal/25"
          onClick={() => void loadCatalog()}
          type="button"
        >
          Try again
        </button>
      </article>
    )
  }

  const sync = catalog.sync
  const selectedState = selected ? stateFor(selected) : null
  const selectedFeedback = selected ? feedback[selected.id] : undefined
  const selectedBusy = selected && busy ? busy.startsWith(`${selected.id}:`) : false
  const pending = sync.pending ?? []
  const appliedCount = sync.applied?.length ?? 0
  const canManage = catalog.can_manage !== false

  return (
    <article
      aria-labelledby="provider-catalog-title"
      className="mt-6 rounded-2xl border border-line bg-panel p-5"
      id="provider-catalog"
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-sm font-medium text-slate-200" id="provider-catalog-title">
            Provider catalog
          </h2>
          <p className="mt-1 max-w-2xl text-xs leading-relaxed text-slate-500">
            Pick a provider, open its real key page, paste the key once, and let NexusRoute use
            it. Keyless providers turn on with one click and need no key.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <span className="rounded-md border border-line bg-ink/50 px-2 py-1 text-[10px] text-slate-500">
            {catalog.counts.total ?? catalog.providers.length} providers
          </span>
          {canManage && (
            <button
              className="rounded-lg border border-teal/25 bg-teal/10 px-3 py-1.5 text-[11px] font-medium text-teal transition hover:bg-teal/15 disabled:opacity-50"
              disabled={busy === 'sync'}
              onClick={() => void handleSync()}
              type="button"
            >
              {busy === 'sync' ? 'Checking OmniRoute…' : 'Check OmniRoute for updates'}
            </button>
          )}
        </div>
      </div>

      <p className="mt-2 text-[10px] leading-relaxed text-slate-600" key="catalog-rule">{catalog.rule}</p>

      {actionError && (
        <p className="mt-3 rounded-xl border border-rose-400/25 bg-rose-400/[0.07] px-3 py-2 text-[11px] text-rose-200">
          {actionError}
        </p>
      )}
      {notice && <p className="mt-3 text-[11px] text-teal">{notice}</p>}

      {catalog.routing && catalog.routing.tasks.length > 0 && (
        <section
          aria-labelledby="routing-tasks-title"
          className="mt-5 rounded-xl border border-line bg-ink/35 p-4"
        >
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h3 className="text-sm font-medium text-slate-200" id="routing-tasks-title">
              Model choice by task
            </h3>
            <p className="text-[11px] text-slate-400">
              Current strategy:{' '}
              <span className="text-slate-200">{catalog.routing.strategy_label}</span>
            </p>
          </div>
          <p className="mt-1 max-w-2xl text-xs leading-relaxed text-slate-500">
            The task is detected on each request without a model call. When a model fails,
            NexusRoute falls back to the next connected model and then to the keyless default.
          </p>
          <ul className="mt-3 grid gap-2 sm:grid-cols-2">
            {catalog.routing.tasks.map((task) => (
              <li
                className="flex items-start justify-between gap-3 rounded-lg border border-line bg-panel/60 px-3 py-2"
                key={task.id}
              >
                <span className="min-w-0">
                  <span className="block text-xs font-medium text-slate-200">{task.label}</span>
                  <span className="mt-0.5 block text-[10px] leading-relaxed text-slate-500">
                    {task.detail}
                  </span>
                </span>
                <span className="max-w-[48%] shrink-0 text-right text-[11px] leading-relaxed text-slate-300">
                  {task.summary}
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}

      <div className="mt-5 grid gap-4 xl:grid-cols-[minmax(0,1.1fr)_minmax(0,0.9fr)]">
        <div className="space-y-5">
          {catalog.groups.map((group) => (
            <section aria-labelledby={`catalog-group-${group.id}`} key={group.id}>
              <div className="flex items-center justify-between gap-2">
                <h3
                  className="text-[11px] font-semibold uppercase tracking-[0.12em] text-slate-400"
                  id={`catalog-group-${group.id}`}
                >
                  {group.title}
                </h3>
                <span className="text-[10px] text-slate-600">{group.providers.length}</span>
              </div>
              <ul className="mt-2 grid gap-2 sm:grid-cols-2">
                {group.providers.map((provider) => {
                  const providerState = stateFor(provider)
                  const isSelected = selectedId === provider.id
                  return (
                    <li
                      className={`rounded-xl border transition ${
                        isSelected
                          ? 'border-teal/35 bg-teal/[0.06]'
                          : 'border-line bg-ink/35 hover:border-teal/25 hover:bg-ink/55'
                      }`}
                      key={provider.id}
                    >
                      <button
                        aria-pressed={isSelected}
                        className="flex w-full items-center gap-2.5 px-3 py-2.5 text-left"
                        onClick={() => selectProvider(provider)}
                        type="button"
                      >
                        <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-line bg-ink/60 text-slate-300">
                          <BrandMark name={provider.name} slug={provider.id} size={18} />
                        </span>
                        <span className="min-w-0 flex-1">
                          <span className="block truncate text-xs font-medium text-slate-200">
                            {provider.name}
                          </span>
                          <span
                            className={`mt-1 inline-flex rounded-full border px-1.5 py-0.5 text-[9px] uppercase tracking-[0.08em] ${
                              TIER_STYLES[provider.tier] ?? TIER_STYLES.paid
                            }`}
                          >
                            {provider.tier_label}
                          </span>
                        </span>
                        <span className="flex shrink-0 flex-col items-end gap-1">
                          <StatePill state={providerState} />
                          {provider.state === 'connected' && provider.health && (
                            <HealthPill health={provider.health} />
                          )}
                        </span>
                      </button>
                      {provider.usage && (
                        <ProviderUsageBlock
                          canReset={
                            provider.state === 'connected' ||
                            provider.usage.requests > 0 ||
                            provider.usage.tokens_total > 0 ||
                            provider.usage.requests_last_minute > 0
                          }
                          onReset={() => void handleResetUsage(provider)}
                          providerName={provider.name}
                          resetting={busy === `usage:${provider.id}`}
                          usage={provider.usage}
                        />
                      )}
                    </li>
                  )
                })}
              </ul>
            </section>
          ))}
        </div>

        <aside
          aria-label={selected ? `${selected.name} provider panel` : 'Provider details'}
          className="self-start rounded-xl border border-line bg-ink/35 p-4 xl:sticky xl:top-4"
        >
          {!selected ? (
            <p className="rounded-lg border border-dashed border-line px-4 py-8 text-center text-xs leading-relaxed text-slate-500">
              Select a provider to see what it is good for, its models and the connect button.
            </p>
          ) : (
            <div>
              <div className="flex items-start justify-between gap-2">
                <div className="flex min-w-0 items-center gap-2">
                  <BrandMark name={selected.name} slug={selected.id} size={20} />
                  <h3 className="truncate text-sm font-medium text-slate-100">{selected.name}</h3>
                </div>
                <div className="flex items-center gap-1.5">
                  <StatePill state={selectedState ?? selected.state} />
                  <button
                    aria-label="Close provider panel"
                    className="rounded-md border border-line px-2 py-0.5 text-[10px] text-slate-500 transition hover:text-slate-300"
                    onClick={() => setSelectedId(null)}
                    type="button"
                  >
                    Close
                  </button>
                </div>
              </div>

              <p className="mt-3 text-xs leading-relaxed text-slate-300">{selected.good_for}</p>
              <p className="mt-1 text-[11px] leading-relaxed text-slate-500">{selected.free_note}</p>
              {selected.state === 'connected' && selected.health && (
                <p className="mt-2 text-[11px] leading-relaxed text-slate-400">
                  {selected.health.label}
                  {selected.health.detail ? ` · ${selected.health.detail}` : ''}
                </p>
              )}

              <div className="mt-4">
                <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">
                  Models
                </p>
                <div className="mt-1.5 flex flex-wrap gap-1.5">
                  {selected.models.length ? (
                    selected.models.map((modelName) => (
                      <code
                        className="rounded-md border border-line bg-ink/70 px-2 py-0.5 text-[10px] text-slate-300"
                        key={modelName}
                      >
                        {modelName}
                      </code>
                    ))
                  ) : (
                    <span className="text-[11px] text-slate-500">No models listed yet.</span>
                  )}
                </div>
              </div>

              {selected.keyless ? (
                <div className="mt-5">
                  <p className="text-[11px] leading-relaxed text-slate-500">
                    No API key and no account. Enable it once and NexusRoute can route chat
                    through it.
                  </p>
                  <div className="mt-3 flex flex-wrap gap-2">
                    {selectedState !== 'connected' && (
                      <button
                        className="rounded-xl border border-teal/25 bg-teal/15 px-3.5 py-2 text-xs font-medium text-teal transition hover:bg-teal/20 disabled:opacity-50"
                        disabled={selectedBusy}
                        onClick={() => void handleEnable(selected)}
                        type="button"
                      >
                        {selectedBusy ? 'Enabling…' : 'Enable'}
                      </button>
                    )}
                    {selectedState === 'connected' && (
                      <button
                        className="rounded-xl border border-line bg-ink/60 px-3.5 py-2 text-xs font-medium text-slate-300 transition hover:border-teal/25 disabled:opacity-50"
                        disabled={selectedBusy}
                        onClick={() => void handleTest(selected)}
                        type="button"
                      >
                        {selectedBusy ? 'Testing…' : 'Test'}
                      </button>
                    )}
                  </div>
                </div>
              ) : (
                <div className="mt-5 space-y-3">
                  {selected.key_url && (
                    <a
                      className="inline-flex items-center gap-1 rounded-lg border border-teal/25 bg-teal/10 px-3 py-1.5 text-xs font-medium text-teal transition hover:bg-teal/15"
                      href={selected.key_url}
                      rel="noopener noreferrer"
                      target="_blank"
                    >
                      Get a key
                    </a>
                  )}
                  <form onSubmit={(event) => void handleConnect(selected, event)}>
                    <label
                      className="block text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500"
                      htmlFor={`catalog-key-${selected.id}`}
                    >
                      API key
                    </label>
                    <div className="mt-1.5 flex flex-wrap gap-2">
                      <input
                        autoComplete="off"
                        className="min-w-0 flex-1 rounded-xl border border-line bg-ink/70 px-3 py-2 text-sm text-slate-200 outline-none placeholder:text-slate-600 focus:border-teal/40"
                        id={`catalog-key-${selected.id}`}
                        onChange={(event) => setKeyInput(event.target.value)}
                        placeholder="Paste the provider key"
                        type="password"
                        value={keyInput}
                      />
                      <button
                        className="rounded-xl border border-teal/25 bg-teal/15 px-3.5 py-2 text-xs font-medium text-teal transition hover:bg-teal/20 disabled:opacity-50"
                        disabled={selectedBusy}
                        type="submit"
                      >
                        {busy === `${selected.id}:connect` ? 'Testing…' : 'Connect & test'}
                      </button>
                    </div>
                  </form>
                  {selected.masked_key && (
                    <p className="text-[11px] text-slate-500">
                      Saved key{' '}
                      <span className="font-mono text-slate-400">{selected.masked_key}</span>
                    </p>
                  )}
                  {selected.state === 'error' && selected.last_error && !selectedFeedback && (
                    <p className="rounded-lg border border-rose-400/25 bg-rose-400/[0.07] px-3 py-2 text-[11px] text-rose-200">
                      Last test failed: {selected.last_error}
                    </p>
                  )}
                  {selectedState === 'connected' && (
                    <button
                      className="rounded-xl border border-line bg-ink/60 px-3.5 py-2 text-xs font-medium text-slate-300 transition hover:border-teal/25 disabled:opacity-50"
                      disabled={selectedBusy}
                      onClick={() => void handleTest(selected)}
                      type="button"
                    >
                      {busy === `${selected.id}:test` ? 'Testing…' : 'Test again'}
                    </button>
                  )}
                </div>
              )}

              {selectedFeedback && (
                <div
                  className={`mt-4 rounded-xl border px-3 py-2 text-[11px] leading-relaxed ${
                    selectedFeedback.worked
                      ? 'border-teal/20 bg-teal/[0.06] text-slate-300'
                      : 'border-rose-400/25 bg-rose-400/[0.07] text-rose-200'
                  }`}
                  role="status"
                >
                  <p>
                    <span
                      className={`font-medium ${selectedFeedback.worked ? 'text-teal' : 'text-rose-200'}`}
                    >
                      {selectedFeedback.worked ? 'Worked.' : 'Failed.'}
                    </span>{' '}
                    {selectedFeedback.worked
                      ? selectedFeedback.message
                      : selectedFeedback.error ?? selectedFeedback.message}
                  </p>
                  {selectedFeedback.worked && selectedFeedback.reply && (
                    <p className="mt-1 text-slate-400">
                      Reply “{selectedFeedback.reply}” from {selectedFeedback.model ?? 'the provider'}
                      {selectedFeedback.latency_ms ? ` · ${selectedFeedback.latency_ms} ms` : ''}
                    </p>
                  )}
                </div>
              )}

              {(selectedState === 'connected' || selected.masked_key) && (
                <button
                  className="mt-4 rounded-lg border border-line px-3 py-1.5 text-[11px] text-slate-400 transition hover:border-rose-400/40 hover:text-rose-300 disabled:opacity-50"
                  disabled={selectedBusy}
                  onClick={() => void handleRemove(selected)}
                  type="button"
                >
                  {busy === `${selected.id}:remove` ? 'Removing…' : 'Remove provider'}
                </button>
              )}
            </div>
          )}
        </aside>
      </div>

      <section
        aria-labelledby="omniroute-sync-title"
        className="mt-6 rounded-xl border border-line bg-ink/35 p-4"
      >
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h3 className="text-xs font-medium text-slate-200" id="omniroute-sync-title">
              OmniRoute catalog check
            </h3>
            <p className="mt-1 text-[11px] leading-relaxed text-slate-500">
              Compares OmniRoute&apos;s provider files and latest release with this curated
              catalog. Changes are flagged for review and never overwrite curated rows.
            </p>
            {!canManage && (
              <p className="mt-1 text-[10px] text-slate-500">
                Only the owner can check OmniRoute for updates or apply changes.
              </p>
            )}
          </div>
          {sync.last_checked_at ? (
            <div className="text-right text-[10px] leading-relaxed text-slate-500">
              <p>
                Last checked: <time dateTime={sync.last_checked_at}>{formatWhen(sync.last_checked_at)}</time>
              </p>
              {sync.source_tag && <p>Release: {sync.source_tag}</p>}
              {sync.source_commit && (
                <p title={sync.source_commit}>
                  Pinned commit: <span className="font-mono">{sync.source_commit.slice(0, 12)}</span>
                </p>
              )}
            </div>
          ) : (
            <p className="text-[10px] text-slate-600">Not checked yet.</p>
          )}
        </div>

        {sync.errors.length > 0 && (
          <ul className="mt-3 space-y-1 text-[10px] text-amber-200/90">
            {sync.errors.map((item, index) => (
              <li key={`${item}-${index}`}>{item}</li>
            ))}
          </ul>
        )}

        {sync.last_checked_at && pending.length === 0 && (
          <p className="mt-3 rounded-lg border border-teal/20 bg-teal/[0.05] px-3 py-2 text-[11px] text-teal">
            No differences between the curated catalog and OmniRoute at this commit.
          </p>
        )}

        {pending.length > 0 && (
          <div className="mt-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="text-[11px] text-slate-300">
                {sync.pending_count} change(s) to review · {sync.applyable_count} ready to apply
              </p>
              {canManage && sync.applyable_count > 0 && (
                <button
                  className="rounded-lg border border-teal/25 bg-teal/10 px-2.5 py-1 text-[10px] font-medium text-teal transition hover:bg-teal/15 disabled:opacity-50"
                  disabled={busy === 'apply-all'}
                  onClick={() => void handleApply()}
                  type="button"
                >
                  {busy === 'apply-all' ? 'Applying…' : 'Apply all ready'}
                </button>
              )}
            </div>
            <ul className="mt-2 max-h-72 space-y-2 overflow-y-auto pr-1">
              {pending.map((item, index) => {
                const detail = updateDetail(item)
                const itemBusy = busy === `apply:${item.id}`
                return (
                  <li
                    className="rounded-lg border border-line bg-panel/60 px-3 py-2"
                    key={`${item.id}-${item.kind}-${index}`}
                  >
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="rounded-full border border-amber-400/25 bg-amber-400/[0.08] px-2 py-0.5 text-[9px] uppercase tracking-[0.08em] text-amber-200">
                            {UPDATE_KIND_LABELS[item.kind] ?? item.kind}
                          </span>
                          <span className="text-[11px] font-medium text-slate-200">{item.name}</span>
                        </div>
                        <p className="mt-1 text-[10px] leading-relaxed text-slate-400">
                          {item.summary}
                        </p>
                        {detail && (
                          <p className="mt-0.5 break-all font-mono text-[10px] text-slate-500">
                            {detail}
                          </p>
                        )}
                      </div>
                      {item.applyable ? (
                        canManage ? (
                          <button
                            aria-label={`Apply update for ${item.name}`}
                            className="rounded-md border border-teal/25 bg-teal/10 px-2 py-1 text-[10px] text-teal transition hover:bg-teal/15 disabled:opacity-50"
                            disabled={itemBusy}
                            onClick={() => void handleApply([item.id])}
                            type="button"
                          >
                            {itemBusy ? 'Applying…' : 'Apply'}
                          </button>
                        ) : (
                          <span className="rounded-md border border-line px-2 py-1 text-[10px] text-slate-500">
                            Owner review only
                          </span>
                        )
                      ) : (
                        <span className="rounded-md border border-line px-2 py-1 text-[10px] text-slate-500">
                          Needs manual review
                        </span>
                      )}
                    </div>
                  </li>
                )
              })}
            </ul>
          </div>
        )}

        {appliedCount > 0 && (
          <p className="mt-3 text-[10px] text-slate-500">
            {appliedCount} reviewed change(s) are applied in the catalog overlay.
          </p>
        )}

        <p className="mt-3 text-[10px] leading-relaxed text-slate-600">
          {catalog.notice}{' '}
          <a
            className="text-slate-500 underline decoration-line underline-offset-2 hover:text-slate-300"
            href={String(
              catalog.source.repo_url ?? 'https://github.com/cheaper-inference/OmniRoute',
            )}
            rel="noopener noreferrer"
            target="_blank"
          >
            OmniRoute on GitHub
          </a>
        </p>
      </section>
    </article>
  )
}
