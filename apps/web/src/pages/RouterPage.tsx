import { useCallback, useEffect, useState, type FormEvent } from 'react'
import {
  ApiError,
  addRouterKey,
  deleteRouterKey,
  getRouterStats,
  grabFreeKeys,
  setRouterMode,
  testRouter,
  type KeyStatus,
  type RouterStats,
  type RouterTestResult,
  type RoutingMode,
} from '../lib/api'

const REFRESH_MS = 5000

const FALLBACK_PROVIDERS = [
  { id: 'groq', name: 'Groq' },
  { id: 'cerebras', name: 'Cerebras' },
  { id: 'gemini', name: 'Google Gemini' },
  { id: 'mistral', name: 'Mistral' },
  { id: 'openrouter', name: 'OpenRouter' },
]

const MODES: { id: RoutingMode; title: string; detail: string }[] = [
  { id: 'fast', title: 'Fastest', detail: 'Groq and Cerebras first' },
  { id: 'smart', title: 'Smartest', detail: 'Gemini, Mistral and Qwen first' },
]

const statusStyles: Record<KeyStatus, string> = {
  active: 'border-teal/30 bg-teal/10 text-teal',
  cooldown: 'border-amber-400/30 bg-amber-400/10 text-amber-300',
  invalid: 'border-rose-400/30 bg-rose-400/10 text-rose-300',
}

function StatCard({ label, value, detail }: { label: string; value: string; detail?: string }) {
  return (
    <article className="rounded-2xl border border-line bg-panel/55 p-4">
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
  return 'Active'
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
      setActionError(message(cause, 'Could not save the routing mode.'))
    }
  }

  async function submitKey(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setActionError(null)
    setNotice(null)
    if (!apiKey.trim()) {
      setActionError('Paste the provider key first.')
      return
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
    } catch (cause) {
      setActionError(message(cause, 'Could not add that key.'))
    } finally {
      setAdding(false)
    }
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

  const keys = stats?.keys ?? []
  const providers = stats?.providers?.length ? stats.providers : FALLBACK_PROVIDERS
  const measured = keys.filter((key) => key.last_latency_ms > 0)
  const averageLatency = measured.length
    ? Math.round(measured.reduce((total, key) => total + key.last_latency_ms, 0) / measured.length)
    : null
  const lastProviderName = stats?.last_provider
    ? providers.find((item) => item.id === stats.last_provider)?.name ?? stats.last_provider
    : null

  return (
    <section aria-labelledby="router-title" className="section-page">
      <header className="section-hero">
        <span aria-hidden="true" className="section-watermark">
          ⚡
        </span>
        <p className="eyebrow">AI routing</p>
        <div className="section-title-row">
          <h1 className="section-heading" id="router-title">
            NexusRoute
          </h1>
          <span className="status-pill">Key pool · live</span>
        </div>
        <p className="section-lede">
          NexusRoute draws every message from the keys below. Fast mode favours Groq and Cerebras,
          smart mode
          favours Gemini, Mistral and OpenRouter. A rate-limited key sleeps for 60 seconds, and a
          rejected key is marked invalid so Nexus stops using it.
        </p>
      </header>

      {loadError && (
        <p className="mt-5 rounded-xl border border-rose-400/25 bg-rose-400/[0.07] px-4 py-3 text-xs text-rose-200">
          {loadError}
        </p>
      )}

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

      <div className="mt-8 grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.15fr)]">
        <div className="space-y-4">
          <article className="rounded-2xl border border-line bg-panel/55 p-5">
            <h2 className="text-sm font-medium text-slate-200">Routing mode</h2>
            <p className="mt-1 text-xs text-slate-500">
              The mode is saved in the pool, so Nexus chat uses it too.
            </p>
            <div
              aria-label="Routing mode"
              className="mt-4 grid grid-cols-2 gap-1 rounded-xl border border-line bg-ink/60 p-1"
              role="group"
            >
              {MODES.map((mode) => {
                const selected = stats?.mode === mode.id
                return (
                  <button
                    aria-pressed={selected}
                    className={`rounded-lg px-3 py-2 text-left transition ${
                      selected
                        ? 'bg-teal/15 text-teal shadow-[inset_0_0_0_1px_rgb(76_224_193/25%)]'
                        : 'text-slate-400 hover:text-slate-200'
                    }`}
                    key={mode.id}
                    onClick={() => void changeMode(mode.id)}
                    type="button"
                  >
                    <span className="block text-xs font-medium">{mode.title}</span>
                    <span className="mt-0.5 block text-[10px] text-slate-500">{mode.detail}</span>
                  </button>
                )
              })}
            </div>
          </article>

          <form className="rounded-2xl border border-line bg-panel/55 p-5" onSubmit={submitKey}>
            <h2 className="text-sm font-medium text-slate-200">Add a key</h2>
            <p className="mt-1 text-xs text-slate-500">
              Free-tier keys only. The key is encrypted for this account and shown masked.
            </p>

            <div className="mt-4 space-y-3">
              <label className="block">
                <span className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">
                  Owner / label
                </span>
                <input
                  className="mt-1.5 w-full rounded-xl border border-line bg-ink/70 px-3 py-2 text-sm text-slate-200 outline-none placeholder:text-slate-600 focus:border-teal/40"
                  maxLength={60}
                  onChange={(event) => setLabel(event.target.value)}
                  placeholder="My Groq key"
                  value={label}
                />
              </label>

              <label className="block">
                <span className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">
                  Provider
                </span>
                <select
                  className="mt-1.5 w-full rounded-xl border border-line bg-ink/70 px-3 py-2 text-sm text-slate-200 outline-none focus:border-teal/40"
                  onChange={(event) => setProvider(event.target.value)}
                  value={provider}
                >
                  {providers.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.name}
                    </option>
                  ))}
                </select>
              </label>

              {provider === 'custom' && (
                <>
                  <label className="block">
                    <span className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">
                      Base URL
                    </span>
                    <input
                      className="mt-1.5 w-full rounded-xl border border-line bg-ink/70 px-3 py-2 text-sm text-slate-200 outline-none placeholder:text-slate-600 focus:border-teal/40"
                      onChange={(event) => setBaseUrl(event.target.value)}
                      placeholder="http://127.0.0.1:11434/v1"
                      value={baseUrl}
                    />
                  </label>
                  <label className="block">
                    <span className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">
                      Model
                    </span>
                    <input
                      className="mt-1.5 w-full rounded-xl border border-line bg-ink/70 px-3 py-2 text-sm text-slate-200 outline-none placeholder:text-slate-600 focus:border-teal/40"
                      onChange={(event) => setModel(event.target.value)}
                      placeholder="llama3.1"
                      value={model}
                    />
                  </label>
                </>
              )}

              <label className="block">
                <span className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">
                  API key
                </span>
                <input
                  autoComplete="off"
                  className="mt-1.5 w-full rounded-xl border border-line bg-ink/70 px-3 py-2 text-sm text-slate-200 outline-none placeholder:text-slate-600 focus:border-teal/40"
                  onChange={(event) => setApiKey(event.target.value)}
                  placeholder="Paste the key"
                  type="password"
                  value={apiKey}
                />
              </label>
            </div>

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

        <article className="self-start rounded-2xl border border-line bg-panel/55 p-5">
          <div className="flex items-center justify-between gap-3">
            <h2 className="text-sm font-medium text-slate-200">Key pool</h2>
            <span className="text-[10px] uppercase tracking-[0.14em] text-slate-600">
              Refreshes every 5s
            </span>
          </div>

          <div className="mt-2 flex flex-wrap gap-2 text-[10px] text-slate-500">
            {stats?.keyless?.length ? (
              <span className="rounded-md border border-teal/20 bg-teal/[0.06] px-2 py-0.5 text-teal/80">
                Keyless tier ready · {stats.keyless[0].name}
              </span>
            ) : null}
            {stats?.catalog ? (
              <span className="rounded-md border border-line bg-ink/50 px-2 py-0.5">
                {stats.catalog.openrouter_free} free OpenRouter models found
              </span>
            ) : null}
            {stats?.grab ? (
              <span className="rounded-md border border-amber-400/20 bg-amber-400/[0.06] px-2 py-0.5 text-amber-200/80">
                Key grabber: {stats.grab.finished ? `${stats.grab.captured} captured` : 'watching…'}
              </span>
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
                        <span className="rounded-md border border-line bg-ink/60 px-2 py-0.5 text-[10px] text-slate-400">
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
    </section>
  )
}
