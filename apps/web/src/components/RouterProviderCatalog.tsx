import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react'
import {
  ApiError,
  addRouterCatalogModel,
  connectRouterProvider,
  deleteRouterProviderKey,
  enableRouterProvider,
  getRouterCatalog,
  pullNexusRouteProviders,
  removeRouterProvider,
  resetRouterProviderUsage,
  testRouterProvider,
  type CatalogProviderState,
  type RouterCatalogProvider,
  type RouterCatalogProviderKey,
  type RouterProviderCatalog as RouterProviderCatalogData,
  type RouterProviderUsage,
} from '../lib/api'
import { litePollMs, useLiteMode } from '../lib/liteMode'
import BrandMark from './BrandMark'
import KeyPageLink from './KeyPageLink'

type Props = {
  /** Controlled catalog. Leave undefined to let this component load it. */
  catalog?: RouterProviderCatalogData | null
  loadError?: string | null
  onReload?: (quiet?: boolean) => Promise<void>
  onPoolChanged?: () => void | Promise<void>
}

type Feedback = {
  worked: boolean
  message: string
  error?: string | null
  reply?: string | null
  model?: string | null
  model_count?: number
  live_model_count?: number
  latency_ms?: number
}

const GROUP_TITLES: Record<string, string> = {
  keyless: 'Keyless (no key)',
  free: 'Free tier (add a key)',
  paid: 'Paid (add a key)',
}

const STATE_LABELS: Record<CatalogProviderState, string> = {
  connected: 'Connected',
  not_connected: 'Not connected',
  testing: 'Testing',
  error: 'Error',
}

const KEY_STATE_LABELS: Record<RouterCatalogProviderKey['status'], string> = {
  active: 'Ready',
  cooldown: 'Cooling down',
  invalid: 'Rejected',
  untested: 'Not tested',
}

const KEY_STATUS_STYLES: Record<RouterCatalogProviderKey['status'], string> = {
  active: 'border-teal/30 bg-teal/10 text-teal',
  cooldown: 'border-amber-400/30 bg-amber-400/10 text-amber-300',
  invalid: 'border-rose-400/30 bg-rose-400/10 text-rose-300',
  untested: 'border-slate-400/30 bg-slate-400/10 text-slate-300',
}

function errorMessage(cause: unknown, fallback: string): string {
  return cause instanceof ApiError ? cause.message : fallback
}

function stateTone(provider: RouterCatalogProvider, busy: string | null): string {
  if (busy?.startsWith(`${provider.id}:`)) return 'testing'
  if (provider.health?.state === 'cooling_down' || provider.health?.state === 'cooldown') {
    return 'cooldown'
  }
  if (provider.state === 'connected') return 'connected'
  if (provider.state === 'error') return 'error'
  return 'idle'
}

function stateText(provider: RouterCatalogProvider, busy: string | null): string {
  if (busy?.startsWith(`${provider.id}:`)) return 'Testing'
  if (provider.health?.state === 'cooling_down' || provider.health?.state === 'cooldown') {
    return 'Cooldown'
  }
  return STATE_LABELS[provider.state]
}

function limitRows(provider: RouterCatalogProvider): Array<[string, string]> {
  const limits = provider.limits
  if (!limits) return []
  const rows: Array<[string, string]> = []
  if (limits.requests_per_minute) {
    rows.push(['Requests per minute', limits.requests_per_minute.toLocaleString()])
  }
  if (limits.requests_per_day) {
    rows.push(['Requests per day', limits.requests_per_day.toLocaleString()])
  }
  if (limits.tokens_per_day) {
    rows.push(['Tokens per day', limits.tokens_per_day.toLocaleString()])
  }
  return rows
}

function UsageBlock({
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
    <div className="router-detail-usage">
      <div className="router-detail-usage-head">
        <span className={usage.near_limit ? 'is-warn' : undefined}>{usage.headline}</span>
        {canReset && (
          <button
            aria-label={`Reset today's usage for ${providerName}`}
            className="router-quiet-button"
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
          <div className="router-usage-bar" aria-hidden="true">
            <span
              className={usage.near_limit ? 'is-warn' : undefined}
              style={{ width: `${percent}%` }}
            />
          </div>
          <div className="router-usage-lines">
            {usage.limit_lines.map((line) => (
              <span key={line.kind}>
                {line.label}: {line.used} / {line.limit}
                {line.percent === null ? '' : ` (${Math.round(line.percent)}%)`}
              </span>
            ))}
          </div>
        </>
      )}
      <p>
        {usage.requests.toLocaleString()} requests today ·{' '}
        {usage.tokens_total.toLocaleString()} tokens
      </p>
    </div>
  )
}

export default function RouterProviderCatalog({
  catalog: controlledCatalog,
  loadError: controlledError,
  onReload,
  onPoolChanged,
}: Props = {}) {
  const lite = useLiteMode()
  const controlled = controlledCatalog !== undefined
  const [internalCatalog, setInternalCatalog] = useState<RouterProviderCatalogData | null>(null)
  const [internalError, setInternalError] = useState<string | null>(null)
  const [query, setQuery] = useState('')
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [keyInput, setKeyInput] = useState('')
  const [labelInput, setLabelInput] = useState('')
  const [baseUrlInput, setBaseUrlInput] = useState('')
  const [customModelInput, setCustomModelInput] = useState('')
  const [showAllModels, setShowAllModels] = useState(false)
  const [busy, setBusy] = useState<string | null>(null)
  const [feedback, setFeedback] = useState<Record<string, Feedback>>({})
  const [actionError, setActionError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [keyBusy, setKeyBusy] = useState<string | null>(null)
  const [pulling, setPulling] = useState(false)
  const [pullNotice, setPullNotice] = useState<string | null>(null)
  const [pullError, setPullError] = useState<string | null>(null)
  const [usageOverrides, setUsageOverrides] = useState<Record<string, RouterProviderUsage>>({})

  useEffect(() => {
    if (!selectedId) return
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setSelectedId(null)
        setKeyInput('')
        setLabelInput('')
      }
    }
    document.addEventListener('keydown', onKeyDown)
    return () => document.removeEventListener('keydown', onKeyDown)
  }, [selectedId])

  const catalog = controlled ? controlledCatalog : internalCatalog
  const loadError = controlled ? controlledError ?? null : internalError

  const loadCatalog = useCallback(async (quiet = false) => {
    try {
      setInternalCatalog(await getRouterCatalog())
      setInternalError(null)
    } catch (cause) {
      if (!quiet) {
        setInternalError(
          errorMessage(cause, 'Could not load the provider catalog. Is the backend running?'),
        )
      }
    }
  }, [])

  useEffect(() => {
    if (controlled) return
    void loadCatalog()
    const timer = window.setInterval(() => {
      void loadCatalog(true)
    }, litePollMs(5000))
    return () => window.clearInterval(timer)
  }, [controlled, loadCatalog, lite.effective])

  const selected = useMemo(
    () => catalog?.providers.find((provider) => provider.id === selectedId) ?? null,
    [catalog, selectedId],
  )

  const filteredProviders = useMemo(() => {
    const search = query.trim().toLowerCase()
    if (!catalog) return []
    if (!search) return catalog.providers
    return catalog.providers.filter((provider) =>
      [
        provider.name,
        provider.tier_label,
        provider.good_for,
        provider.free_note,
        provider.source === 'nexusroute' ? 'nexusroute' : '',
        ...provider.models,
      ]
        .join(' ')
        .toLowerCase()
        .includes(search),
    )
  }, [catalog, query])

  const groups = useMemo(() => {
    if (!catalog) return []
    const source = catalog.groups?.length
      ? catalog.groups
      : (['keyless', 'free', 'paid'] as const).map((tier) => ({
          id: tier,
          title: GROUP_TITLES[tier],
          providers: catalog.providers.filter((provider) => provider.tier === tier),
        }))
    return source
      .map((group) => ({
        ...group,
        title: GROUP_TITLES[group.id] ?? group.title,
        providers: group.providers.filter((provider) =>
          filteredProviders.some((item) => item.id === provider.id),
        ),
      }))
      .filter((group) => group.providers.length > 0)
  }, [catalog, filteredProviders])

  const total = catalog?.counts.total ?? catalog?.providers.length ?? 0

  function selectProvider(provider: RouterCatalogProvider) {
    setSelectedId(provider.id)
    setKeyInput('')
    setLabelInput('')
    setBaseUrlInput(provider.base_url ?? '')
    setCustomModelInput('')
    setShowAllModels(false)
    setActionError(null)
    setNotice(null)
  }

  function closeDetail() {
    setSelectedId(null)
    setKeyInput('')
    setLabelInput('')
    setBaseUrlInput('')
    setCustomModelInput('')
    setShowAllModels(false)
  }

  async function reload(quiet = true) {
    if (onReload) {
      await onReload(quiet)
    } else if (!controlled) {
      await loadCatalog(quiet)
    }
  }

  async function refreshAfterAction() {
    await reload(true)
    await onPoolChanged?.()
  }

  async function handlePullFromNexusRoute() {
    setPullError(null)
    setPullNotice(null)
    setPulling(true)
    try {
      const result = await pullNexusRouteProviders()
      setPullNotice(
        `Pulled ${result.pulled} ${result.pulled === 1 ? 'provider' : 'providers'}` +
          (result.keys_added ? ` and ${result.keys_added} ${result.keys_added === 1 ? 'key' : 'keys'}` : '') +
          (result.combos ? ` plus ${result.combos} ${result.combos === 1 ? 'combo' : 'combos'}` : '') +
          ' from NexusRoute.',
      )
      await reload(false)
      await onPoolChanged?.()
    } catch (cause) {
      setPullError(errorMessage(cause, 'Could not pull providers from NexusRoute.'))
    } finally {
      setPulling(false)
    }
  }

  function setProviderFeedback(providerId: string, next: Feedback) {
    setFeedback((current) => ({ ...current, [providerId]: next }))
  }

  async function handleConnect(
    provider: RouterCatalogProvider,
    event?: FormEvent<HTMLFormElement>,
  ) {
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
      const result = await connectRouterProvider(
        provider.id,
        keyInput,
        labelInput,
        customModelInput.trim() || undefined,
        provider.base_url_editable ? baseUrlInput.trim() || undefined : undefined,
      )
      setKeyInput('')
      setLabelInput('')
      setCustomModelInput('')
      setProviderFeedback(provider.id, {
        worked: result.worked,
        message: result.message,
        error: result.error,
        reply: result.reply,
        model: result.model,
        model_count: result.model_count,
        live_model_count: result.live_model_count,
        latency_ms: result.latency_ms,
      })
      await refreshAfterAction()
    } catch (cause) {
      const message = errorMessage(cause, 'Could not add that provider.')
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
        model_count: result.model_count,
        live_model_count: result.live_model_count,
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
      const message = errorMessage(cause, 'Could not connect that provider.')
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

  async function handleDeleteKey(
    provider: RouterCatalogProvider,
    key: RouterCatalogProviderKey,
  ) {
    setActionError(null)
    setNotice(null)
    setKeyBusy(key.id)
    try {
      const result = await deleteRouterProviderKey(provider.id, key.id)
      setProviderFeedback(provider.id, { worked: true, message: result.message })
      await refreshAfterAction()
    } catch (cause) {
      setActionError(errorMessage(cause, 'Could not delete that key.'))
    } finally {
      setKeyBusy(null)
    }
  }

  async function handleAddCatalogModel(provider: RouterCatalogProvider) {
    const modelId = customModelInput.trim()
    if (!modelId) {
      setProviderFeedback(provider.id, {
        worked: false,
        message: 'Type a model id first, for example gpt-6.2-astra.',
        error: 'Type a model id first, for example gpt-6.2-astra.',
      })
      return
    }
    setActionError(null)
    setNotice(null)
    setBusy(`${provider.id}:model`)
    try {
      const result = await addRouterCatalogModel(provider.id, modelId)
      setCustomModelInput('')
      setProviderFeedback(provider.id, {
        worked: true,
        message: result.message,
        model: result.model,
        model_count: result.model_count,
      })
      await refreshAfterAction()
    } catch (cause) {
      const message = errorMessage(cause, 'Could not add that model id.')
      setProviderFeedback(provider.id, { worked: false, message, error: message })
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
      setUsageOverrides((current) => ({ ...current, [provider.id]: usage }))
      setNotice(`Reset today's counter for ${provider.name}.`)
      await onPoolChanged?.()
    } catch (cause) {
      setActionError(errorMessage(cause, 'Could not reset that counter.'))
    } finally {
      setBusy(null)
    }
  }

  const selectedState = selected ? stateText(selected, busy) : null
  const selectedTone = selected ? stateTone(selected, busy) : 'idle'
  const selectedFeedback = selected ? feedback[selected.id] : undefined
  const selectedBusy = selected && busy ? busy.startsWith(`${selected.id}:`) : false
  const selectedUsage = selected
    ? usageOverrides[selected.id] ?? selected.usage ?? null
    : null

  return (
    <section
      aria-labelledby="router-providers-title"
      className="router-section router-providers"
      id="router-providers"
    >
      <div className="router-section-head">
        <div>
          <p className="router-kicker">Providers</p>
          <h2 className="router-section-title" id="router-providers-title">
            Pick a provider
          </h2>
          <p className="router-section-lede">
            Search the list, open a card, and add one key. Keyless providers need no key.
          </p>
        </div>
        <div className="router-head-actions">
          <span className="router-count">
            {filteredProviders.length} of {total}
          </span>
          <button
            className="router-primary-button router-pull-button"
            disabled={pulling}
            onClick={() => void handlePullFromNexusRoute()}
            type="button"
          >
            {pulling ? 'Pulling…' : 'Pull from NexusRoute'}
          </button>
        </div>
      </div>

      {pullError && (
        <p className="router-inline-error" role="alert">
          {pullError}
        </p>
      )}
      {pullNotice && (
        <p className="router-inline-notice" role="status">
          {pullNotice}
        </p>
      )}

      <label className="router-search">
        <span className="visually-hidden">Search providers</span>
        <input
          onChange={(event) => setQuery(event.target.value)}
          placeholder="Search providers"
          type="search"
          value={query}
        />
      </label>

      {loadError && (
        <div className="router-inline-error" role="alert">
          <p>{loadError}</p>
          <button className="router-quiet-button" onClick={() => void reload(false)} type="button">
            Try again
          </button>
        </div>
      )}

      {!catalog ? (
        <div className="router-providers-loading" role="status">
          <p>Loading providers…</p>
        </div>
      ) : (
        <div className="router-provider-layout">
          <div className="router-provider-groups">
            {groups.map((group) => (
              <section aria-labelledby={`router-group-${group.id}`} key={group.id}>
                <div className="router-group-head">
                  <h3 id={`router-group-${group.id}`}>{group.title}</h3>
                  <span>{group.providers.length}</span>
                </div>
                <ul className="router-provider-grid">
                  {group.providers.map((provider) => {
                    const tone = stateTone(provider, busy)
                    const isSelected = selectedId === provider.id
                    const cardFeedback = feedback[provider.id]
                    return (
                      <li
                        className={`router-provider-card${isSelected ? ' is-selected' : ''}`}
                        key={provider.id}
                      >
                        <button
                          aria-label={`Open ${provider.name} details`}
                          aria-pressed={isSelected}
                          className="router-provider-open"
                          onClick={() => selectProvider(provider)}
                          type="button"
                        />
                        <div className="router-provider-top">
                          <span className="router-provider-mark">
                            <BrandMark name={provider.name} slug={provider.id} size={18} />
                          </span>
                          <span
                            aria-hidden="true"
                            className={`router-status-dot is-${tone}`}
                          />
                          <span className="router-provider-state">
                            {stateText(provider, busy)}
                          </span>
                        </div>
                        <h4>
                          {provider.name}
                          {provider.source === 'nexusroute' && (
                            <span className="router-source-badge">From NexusRoute</span>
                          )}
                        </h4>
                        <p>{provider.good_for}</p>
                        {!isSelected && cardFeedback && (
                          <span
                            aria-live="polite"
                            className={`router-card-feedback${cardFeedback.worked ? ' is-ok' : ' is-error'}`}
                          >
                            {cardFeedback.message}
                          </span>
                        )}
                        <div className="router-provider-foot">
                          <span className="router-provider-tier">
                            {provider.tier_label}
                            {provider.model_count ? ` · ${provider.model_count} models` : ''}
                          </span>
                          <button
                            className="router-test-button"
                            disabled={busy === `${provider.id}:test`}
                            onClick={() => void handleTest(provider)}
                            type="button"
                          >
                            {busy === `${provider.id}:test` ? 'Testing…' : 'Test'}
                          </button>
                        </div>
                      </li>
                    )
                  })}
                </ul>
              </section>
            ))}
            {filteredProviders.length === 0 && (
              <p className="router-empty">
                No provider matches “{query.trim()}”. Clear the search to see all {total}.
              </p>
            )}
          </div>

          {selected && (
            <>
              <div
                aria-hidden="true"
                className="router-detail-backdrop"
                onClick={closeDetail}
              />
              <aside
                aria-label={`${selected.name} provider panel`}
                className="router-provider-detail"
              >
                <div className="router-detail-head">
                  <div className="router-detail-title">
                    <span className="router-provider-mark">
                      <BrandMark name={selected.name} slug={selected.id} size={20} />
                    </span>
                    <div>
                      <p className="router-kicker">
                        Provider{selected.source === 'nexusroute' ? ' · From NexusRoute' : ''}
                      </p>
                      <h3>{selected.name}</h3>
                    </div>
                  </div>
                  <button
                    aria-label="Close provider panel"
                    className="router-quiet-button"
                    onClick={closeDetail}
                    type="button"
                  >
                    Close
                  </button>
                </div>

                <div className="router-detail-status">
                  <span aria-hidden="true" className={`router-status-dot is-${selectedTone}`} />
                  <span>{selectedState}</span>
                  {selected.health?.label && selected.state === 'connected' && (
                    <span className="router-detail-health">{selected.health.label}</span>
                  )}
                </div>

                <p className="router-detail-good">{selected.good_for}</p>
                <p className="router-detail-note">{selected.free_note}</p>

                <div className="router-detail-block">
                  <h4>
                    Models{' '}
                    <span className="router-muted">
                      {selected.model_count ?? selected.models.length}
                      {selected.live_model_count
                        ? ` (${selected.live_model_count} live from this key)`
                        : ''}
                    </span>
                  </h4>
                  <div className="router-model-chips">
                    {selected.models.length ? (
                      (showAllModels ? selected.models : selected.models.slice(0, 12)).map(
                        (modelName) => <code key={modelName}>{modelName}</code>,
                      )
                    ) : (
                      <span className="router-muted">No models listed yet.</span>
                    )}
                  </div>
                  {selected.models.length > 12 && (
                    <button
                      aria-expanded={showAllModels}
                      className="router-quiet-button"
                      onClick={() => setShowAllModels((current) => !current)}
                      type="button"
                    >
                      {showAllModels
                        ? 'Show fewer models'
                        : `Show all ${selected.models.length} models`}
                    </button>
                  )}
                  {selected.allow_custom_models && (
                    <div className="router-custom-add-model">
                      <label>
                        <span>Add a custom model id</span>
                        <input
                          aria-label={`Add custom model id for ${selected.name}`}
                          onChange={(event) => setCustomModelInput(event.target.value)}
                          placeholder="gpt-6.2-astra"
                          value={customModelInput}
                        />
                      </label>
                      <button
                        className="router-secondary-button"
                        disabled={busy === `${selected.id}:model`}
                        onClick={() => void handleAddCatalogModel(selected)}
                        type="button"
                      >
                        {busy === `${selected.id}:model` ? 'Adding…' : 'Add model'}
                      </button>
                    </div>
                  )}
                </div>

                <div className="router-detail-block">
                  <h4>Known limits</h4>
                  {limitRows(selected).length ? (
                    <dl className="router-limit-list">
                      {limitRows(selected).map(([label, value]) => (
                        <div key={label}>
                          <dt>{label}</dt>
                          <dd>{value}</dd>
                        </div>
                      ))}
                    </dl>
                  ) : (
                    <p className="router-muted">No published limit.</p>
                  )}
                </div>

                {selectedUsage && (
                  <div className="router-detail-block">
                    <h4>Today</h4>
                    <UsageBlock
                      canReset={
                        selected.state === 'connected' ||
                        selectedUsage.requests > 0 ||
                        selectedUsage.tokens_total > 0 ||
                        selectedUsage.requests_last_minute > 0
                      }
                      onReset={() => void handleResetUsage(selected)}
                      providerName={selected.name}
                      resetting={busy === `usage:${selected.id}`}
                      usage={selectedUsage}
                    />
                  </div>
                )}

                {!selected.keyless && (selected.keys?.length ?? 0) > 0 && (
                  <div className="router-detail-block">
                    <h4>Keys for this provider</h4>
                    <ul className="router-detail-keys">
                      {(selected.keys ?? []).map((item) => (
                        <li key={item.id}>
                          <div>
                            <div className="router-detail-key-title">
                              <strong>{item.label}</strong>
                              <span
                                className={`router-status-pill ${KEY_STATUS_STYLES[item.status]}`}
                              >
                                {item.status === 'cooldown' && item.cooldown_remaining > 0
                                  ? `${KEY_STATE_LABELS[item.status]} ${item.cooldown_remaining}s`
                                  : KEY_STATE_LABELS[item.status]}
                              </span>
                            </div>
                            <code className="router-mono">{item.masked_key}</code>
                            <span className="router-muted">
                              {item.requests.toLocaleString()}{' '}
                              {item.requests === 1 ? 'request' : 'requests'}
                              {item.last_latency_ms > 0 ? ` · ${item.last_latency_ms} ms` : ''}
                            </span>
                            {item.last_error && (
                              <span className="router-detail-key-error">{item.last_error}</span>
                            )}
                          </div>
                          <button
                            aria-label={`Delete ${item.label} from ${selected.name}`}
                            className="router-quiet-button"
                            disabled={keyBusy === item.id}
                            onClick={() => void handleDeleteKey(selected, item)}
                            type="button"
                          >
                            {keyBusy === item.id ? 'Deleting…' : 'Delete'}
                          </button>
                        </li>
                      ))}
                    </ul>
                    <p className="router-muted">
                      Nexus rotates through these keys when one hits a rate limit or fails.
                      Add another key below any time.
                    </p>
                  </div>
                )}

                {selected.keyless ? (
                  <div className="router-connect">
                    <div className="router-connect-head">
                      <h4>Connect</h4>
                    </div>
                    <p className="router-muted">
                      No API key and no account. Connect once and Nexus can use it.
                    </p>
                    {selectedState !== 'Connected' ? (
                      <button
                        className="router-primary-button"
                        disabled={selectedBusy}
                        onClick={() => void handleEnable(selected)}
                        type="button"
                      >
                        {selectedBusy ? 'Connecting…' : 'Connect'}
                      </button>
                    ) : (
                      <button
                        className="router-secondary-button"
                        disabled={selectedBusy}
                        onClick={() => void handleTest(selected)}
                        type="button"
                      >
                        {selectedBusy ? 'Testing…' : 'Test'}
                      </button>
                    )}
                  </div>
                ) : (
                  <form className="router-connect" onSubmit={(event) => void handleConnect(selected, event)}>
                    <div className="router-connect-head">
                      <h4>Connect</h4>
                      {selected.key_url && (
                        <KeyPageLink href={selected.key_url}>Get a key</KeyPageLink>
                      )}
                    </div>
                    <label>
                      <span>Owner / label</span>
                      <input
                        maxLength={60}
                        onChange={(event) => setLabelInput(event.target.value)}
                        placeholder={`${selected.name} key`}
                        value={labelInput}
                      />
                    </label>
                    {selected.base_url_editable && (
                      <label>
                        <span>Base URL</span>
                        <input
                          onChange={(event) => setBaseUrlInput(event.target.value)}
                          placeholder="https://your-freellmapi.example/v1"
                          value={baseUrlInput}
                        />
                        {selected.base_url_note && (
                          <small className="router-muted">{selected.base_url_note}</small>
                        )}
                        {selectedState === 'Connected' && (
                          <small className="router-muted">
                            Paste the same key again with a new URL to move this connection.
                          </small>
                        )}
                      </label>
                    )}
                    <label>
                      <span>API key</span>
                      <input
                        autoComplete="off"
                        onChange={(event) => setKeyInput(event.target.value)}
                        placeholder="Paste the provider key"
                        type="password"
                        value={keyInput}
                      />
                    </label>
                    {selected.allow_custom_models && (
                      <label>
                        <span>Custom model id (optional)</span>
                        <input
                          onChange={(event) => setCustomModelInput(event.target.value)}
                          placeholder="gpt-6.2-astra"
                          value={customModelInput}
                        />
                      </label>
                    )}
                    <div className="router-connect-actions">
                      <button
                        className="router-primary-button"
                        disabled={selectedBusy}
                        type="submit"
                      >
                        {busy === `${selected.id}:connect` ? 'Adding…' : 'Add to pool'}
                      </button>
                      {selectedState === 'Connected' && (
                        <button
                          className="router-secondary-button"
                          disabled={selectedBusy}
                          onClick={() => void handleTest(selected)}
                          type="button"
                        >
                          {busy === `${selected.id}:test` ? 'Testing…' : 'Test again'}
                        </button>
                      )}
                    </div>
                    {selected.masked_key && (
                      <p className="router-muted">
                        Saved key <span className="router-mono">{selected.masked_key}</span>
                      </p>
                    )}
                    {selected.state === 'error' && selected.last_error && !selectedFeedback && (
                      <p className="router-inline-error">
                        Last test failed: {selected.last_error}
                      </p>
                    )}
                  </form>
                )}

                {selectedFeedback && (
                  <div
                    className={`router-feedback${selectedFeedback.worked ? ' is-good' : ' is-bad'}`}
                    role="status"
                  >
                    <p>
                      <strong>{selectedFeedback.worked ? 'Worked.' : 'Failed.'}</strong>{' '}
                      {selectedFeedback.worked
                        ? selectedFeedback.message
                        : selectedFeedback.error ?? selectedFeedback.message}
                    </p>
                    {selectedFeedback.worked && selectedFeedback.reply && (
                      <p>
                        Reply “{selectedFeedback.reply}” from{' '}
                        {selectedFeedback.model ?? 'the provider'}
                        {selectedFeedback.live_model_count
                          ? ` · ${selectedFeedback.live_model_count} live models from this key`
                          : selectedFeedback.model_count
                            ? ` · ${selectedFeedback.model_count} models`
                            : ''}
                        {selectedFeedback.latency_ms
                          ? ` · ${selectedFeedback.latency_ms} ms`
                          : ''}
                      </p>
                    )}
                  </div>
                )}

                {actionError && <p className="router-inline-error">{actionError}</p>}
                {notice && <p className="router-inline-notice">{notice}</p>}

                {(selectedState === 'Connected' || selected.masked_key) && (
                  <button
                    className="router-danger-button"
                    disabled={selectedBusy}
                    onClick={() => void handleRemove(selected)}
                    type="button"
                  >
                    {busy === `${selected.id}:remove` ? 'Removing…' : 'Remove provider'}
                  </button>
                )}
              </aside>
            </>
          )}
        </div>
      )}
    </section>
  )
}
