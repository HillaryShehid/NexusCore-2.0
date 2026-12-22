import { useCallback, useEffect, useState } from 'react'
import { ApiError, getRouterRequests, type RouterRequestLogRow, type RouterRequests } from '../lib/api'
import { litePollMs, useLiteMode } from '../lib/liteMode'

type Props = {
  taskLabels?: Record<string, string>
}

function errorMessage(cause: unknown, fallback: string): string {
  return cause instanceof ApiError ? cause.message : fallback
}

function formatWhen(value: string): string {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  })
}

function formatTask(task: string, labels?: Record<string, string>): string {
  if (!task) return 'Router'
  if (labels?.[task]) return labels[task]
  const words = task.replace(/_/g, ' ')
  return words.charAt(0).toUpperCase() + words.slice(1)
}

function formatPercent(value: number): string {
  return `${Math.round(value * 10) / 10}%`
}

function RequestRow({
  row,
  taskLabels,
}: {
  row: RouterRequestLogRow
  taskLabels?: Record<string, string>
}) {
  const success = row.status === 'success'
  return (
    <li className="router-request-row">
      <div className="router-request-top">
        <span className={`router-request-status ${success ? 'is-ok' : 'is-bad'}`}>
          {success ? 'Success' : 'Failed'}
        </span>
        <time dateTime={row.created_at}>{formatWhen(row.created_at)}</time>
        <span className="router-request-source">
          {row.source === 'api' ? 'v1 endpoint' : 'Nexus chat'}
        </span>
        {row.stream && <span className="router-request-source">Stream</span>}
      </div>
      <div className="router-request-route">
        <strong>{row.provider_name || row.provider || 'No provider'}</strong>
        {row.model && <code>{row.model}</code>}
      </div>
      <p className="router-request-meta">
        <span>{formatTask(row.task, taskLabels)}</span>
        <span>
          {row.tokens_in.toLocaleString()} in · {row.tokens_out.toLocaleString()} out
        </span>
        <span>{row.latency_ms.toLocaleString()} ms</span>
        <span>
          {row.compressed_percent > 0
            ? `${formatPercent(row.compressed_percent)} compressed`
            : 'Not compressed'}
        </span>
        <span>Step {Math.max(1, row.fallback_step)}</span>
      </p>
      {row.error && <p className="router-request-error">{row.error}</p>}
    </li>
  )
}

export default function RouterRequestsPanel({ taskLabels }: Props) {
  const lite = useLiteMode()
  const [data, setData] = useState<RouterRequests | null>(null)
  const [provider, setProvider] = useState('all')
  const [status, setStatus] = useState('all')
  const [loading, setLoading] = useState(true)
  const [refreshing, setRefreshing] = useState(false)
  const [loadError, setLoadError] = useState<string | null>(null)

  const load = useCallback(
    async (quiet = false) => {
      if (!quiet) {
        setRefreshing(true)
      }
      try {
        const next = await getRouterRequests({ provider, status, limit: 100 })
        setData(next)
        setLoadError(null)
      } catch (cause) {
        if (!quiet) {
          setLoadError(errorMessage(cause, 'Could not load request history.'))
        }
      } finally {
        setLoading(false)
        setRefreshing(false)
      }
    },
    [provider, status],
  )

  useEffect(() => {
    void load()
    const timer = window.setInterval(() => {
      void load(true)
    }, litePollMs(10000))
    return () => window.clearInterval(timer)
  }, [load, lite.effective])

  const stats = data?.stats
  const items = data?.items ?? []
  const providerFilters = data?.filters.providers ?? []
  const hasFilters = provider !== 'all' || status !== 'all'
  const providerOptions =
    provider !== 'all' && !providerFilters.some((item) => item.id === provider)
      ? [...providerFilters, { id: provider, name: provider }]
      : providerFilters

  return (
    <section
      aria-labelledby="router-requests-title"
      className="router-section router-requests"
      id="router-requests"
    >
      <div className="router-section-head">
        <div>
          <p className="router-kicker">Requests</p>
          <h2 className="router-section-title" id="router-requests-title">
            Request history
          </h2>
          <p className="router-section-lede">
            Every routed request from chat and the v1 endpoint. Newest first; the last 100 match
            your filters.
          </p>
        </div>
        <button
          className="router-secondary-button"
          disabled={refreshing}
          onClick={() => void load()}
          type="button"
        >
          {refreshing ? 'Refreshing…' : 'Refresh'}
        </button>
      </div>

      <div className="router-requests-stats" aria-label="All-time request statistics">
        <article className="router-stat-card">
          <p>Requests</p>
          <strong>{stats ? stats.requests.toLocaleString() : '—'}</strong>
          <span>
            {stats
              ? `${stats.successes.toLocaleString()} ok · ${stats.errors.toLocaleString()} failed`
              : 'Loading'}
          </span>
        </article>
        <article className="router-stat-card">
          <p>Success rate</p>
          <strong>{stats ? `${formatPercent(stats.success_rate)}` : '—'}</strong>
          <span>All time</span>
        </article>
        <article className="router-stat-card">
          <p>Average latency</p>
          <strong>{stats ? `${stats.avg_latency_ms.toLocaleString()} ms` : '—'}</strong>
          <span>All routed requests</span>
        </article>
        <article className="router-stat-card">
          <p>Tokens saved</p>
          <strong>{stats ? stats.tokens_saved.toLocaleString() : '—'}</strong>
          <span>
            {stats
              ? `${formatPercent(stats.compression_percent)} via compression`
              : 'Loading'}
          </span>
        </article>
      </div>

      {stats && stats.providers.length > 0 && (
        <div className="router-requests-providers">
          <h3>By provider</h3>
          <ul>
            {stats.providers.map((item) => (
              <li key={item.provider}>
                <div>
                  <strong>{item.provider_name || item.provider}</strong>
                  <span className="router-muted">
                    {item.requests.toLocaleString()} {item.requests === 1 ? 'request' : 'requests'}
                  </span>
                </div>
                <div className="router-requests-provider-stats">
                  <span>
                    <strong>{formatPercent(item.success_rate)}</strong> success
                  </span>
                  <span>
                    <strong>{item.avg_latency_ms.toLocaleString()} ms</strong> avg
                  </span>
                </div>
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className="router-requests-filters">
        <label>
          <span>Filter by provider</span>
          <select onChange={(event) => setProvider(event.target.value)} value={provider}>
            <option value="all">All providers</option>
            {providerOptions.map((item) => (
              <option key={item.id} value={item.id}>
                {item.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          <span>Filter by status</span>
          <select onChange={(event) => setStatus(event.target.value)} value={status}>
            <option value="all">All statuses</option>
            <option value="success">Success</option>
            <option value="error">Failed</option>
          </select>
        </label>
        <span className="router-muted router-requests-count">
          {data
            ? `Showing ${items.length.toLocaleString()} of ${data.total.toLocaleString()}`
            : 'Loading…'}
        </span>
      </div>

      {loadError && <p className="router-muted">{loadError}</p>}

      {loading ? (
        <p className="router-muted">Loading requests…</p>
      ) : items.length === 0 ? (
        <p className="router-empty">
          {hasFilters
            ? 'No requests match these filters.'
            : 'No requests yet. Chat or call /v1/chat/completions and they will show up here.'}
        </p>
      ) : (
        <ul className="router-request-list">
          {items.map((row) => (
            <RequestRow key={row.id} row={row} taskLabels={taskLabels} />
          ))}
        </ul>
      )}
    </section>
  )
}
