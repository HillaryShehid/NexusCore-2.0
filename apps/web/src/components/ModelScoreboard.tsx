import { useMemo, useState } from 'react'
import type { ModelScoreboard as ModelScoreboardData, ModelScoreboardModel } from '../lib/api'
import { formatCheckedAt, sortModelRows, trendLabel, type ModelSortMode } from '../lib/modelScoreboard'
import Icon from './Icon'

type Props = {
  scoreboard: ModelScoreboardData | null
  fallback?: boolean
  checking?: boolean
  error?: string | null
  onCheck: (provider: string | null) => void | Promise<void>
}

const STATUS_LABEL: Record<ModelScoreboardModel['status'], string> = {
  answered: 'Answered',
  failed: 'Failed',
  not_tested: 'Not tested',
}

function trendIcon(trend: ModelScoreboardModel['trend']) {
  if (trend === 'up') return 'trend-up' as const
  if (trend === 'down') return 'trend-down' as const
  return 'trend-steady' as const
}

export default function ModelScoreboard({
  scoreboard,
  fallback = false,
  checking = false,
  error,
  onCheck,
}: Props) {
  const [sortMode, setSortMode] = useState<ModelSortMode>('provider')
  const [providerChoice, setProviderChoice] = useState('')
  const models = useMemo(
    () => sortModelRows(scoreboard?.models ?? [], sortMode),
    [scoreboard?.models, sortMode],
  )
  const summary = scoreboard?.summary ?? {
    models_total: 0,
    models_answered: 0,
    models_failed: 0,
    models_not_tested: 0,
  }
  const job = scoreboard?.job ?? null
  const keys = scoreboard?.keys ?? []
  const answeredNames = models
    .filter((item) => item.status === 'answered')
    .map((item) => item.model)
  const keysSaved = scoreboard?.keys_saved ?? 0
  const keysActive = scoreboard?.keys_active ?? 0
  const modelsUnknown = scoreboard?.models_unknown ?? 0
  const running = checking || Boolean(job?.running)
  const providerName =
    job?.provider && scoreboard?.providers
      ? scoreboard.providers.find((item) => item.id === job.provider)?.name ?? job.provider
      : 'all tested providers'

  return (
    <article
      aria-labelledby="router-scoreboard-title"
      className="router-model-scoreboard"
      data-testid="model-scoreboard"
    >
      <div className="router-score-head">
        <div>
          <p className="router-kicker">Model scoreboard</p>
          <h3 id="router-scoreboard-title">Real checks</h3>
          <p className="router-score-lede">
            One tiny request per model. A model counts as answered only after a real reply.
          </p>
        </div>
        <div className="router-score-check">
          <button
            aria-describedby={fallback ? 'router-score-backend-hint' : undefined}
            className="router-primary-button"
            disabled={fallback}
            onClick={() => void onCheck(providerChoice || null)}
            title={fallback ? 'Backend update needed' : undefined}
            type="button"
          >
            {running ? 'Checking…' : 'Check models now'}
          </button>
          {fallback && (
            <span className="router-score-backend-hint" id="router-score-backend-hint">
              Backend update needed
            </span>
          )}
        </div>
      </div>

      <div className="router-score-controls">
        <div aria-label="Sort models" className="router-score-sort" role="group">
          <button
            aria-pressed={sortMode === 'provider'}
            className={sortMode === 'provider' ? 'is-active' : undefined}
            onClick={() => setSortMode('provider')}
            type="button"
          >
            Provider
          </button>
          <button
            aria-pressed={sortMode === 'fastest'}
            className={sortMode === 'fastest' ? 'is-active' : undefined}
            onClick={() => setSortMode('fastest')}
            type="button"
          >
            Fastest
          </button>
          <button
            aria-pressed={sortMode === 'reliable'}
            className={sortMode === 'reliable' ? 'is-active' : undefined}
            onClick={() => setSortMode('reliable')}
            type="button"
          >
            Most reliable
          </button>
        </div>
        <label className="router-score-scope">
          <span>Check</span>
          <select
            aria-label="Provider to check"
            onChange={(event) => setProviderChoice(event.target.value)}
            value={providerChoice}
          >
            <option value="">All tested providers</option>
            {(scoreboard?.providers ?? []).map((provider) => (
              <option key={provider.id} value={provider.id}>
                {provider.name}
              </option>
            ))}
          </select>
        </label>
      </div>

      <p className="router-score-date" data-testid="model-scoreboard-date">
        Run date: {scoreboard?.generated_at ? formatCheckedAt(scoreboard.generated_at) : 'no run yet'}
      </p>

      <div className="router-score-totals" data-testid="model-scoreboard-totals">
        <span>
          <strong>{keysSaved}</strong> keys saved
        </span>
        <span>
          <strong>{keysActive}</strong> keys active
        </span>
        <span>
          <strong>{summary.models_answered}</strong> answered
        </span>
        <span>
          <strong>{summary.models_failed}</strong> failed
        </span>
        <span>
          <strong>{summary.models_not_tested}</strong> not tested
        </span>
        <span>
          <strong>{modelsUnknown}</strong> models unknown
        </span>
      </div>

      {fallback && (
        <p className="router-score-fallback" data-testid="model-scoreboard-fallback">
          No live model check yet. Live re-checks need the backend update.
        </p>
      )}
      {!fallback && scoreboard?.generated_at && keysActive === 0 && (
        <p className="router-score-note" data-testid="model-scoreboard-no-active">
          {keysSaved === 0
            ? 'No keys are saved in this pool. No keyed model was tested.'
            : 'No keys are active right now. Only keyless routes can answer.'}
        </p>
      )}
      <p className="router-score-answered" data-testid="model-scoreboard-answered">
        Answered by name:{' '}
        {answeredNames.length > 0 ? answeredNames.join(', ') : 'none in this run.'}
      </p>
      {running && (
        <p className="router-score-progress" role="status">
          Checking {providerName}… {job?.done ?? 0} of {job?.total ?? summary.models_total} models
          {job?.current ? ` · ${job.current}` : ''}
        </p>
      )}
      {error && <p className="router-inline-error">{error}</p>}

      {keys.length > 0 && (
        <div className="router-score-key-table" data-testid="model-check-key-table">
          <table>
            <thead>
              <tr>
                <th>Key label</th>
                <th>Provider</th>
                <th>Models listed</th>
                <th>Answered by id</th>
                <th>Failed and reason</th>
              </tr>
            </thead>
            <tbody>
              {keys.map((row) => (
                <tr key={`${row.key_kind}:${row.key_id || row.key_label}`}>
                  <td data-label="Key label">{row.key_label}</td>
                  <td data-label="Provider">{row.provider_name}</td>
                  <td data-label="Models listed">
                    {row.models_unknown
                      ? 'models unknown'
                      : row.models_listed.length > 0
                        ? row.models_listed.join(', ')
                        : '0 models'}
                  </td>
                  <td data-label="Answered by id">
                    {row.answered.length > 0 ? row.answered.join(', ') : 'none'}
                  </td>
                  <td data-label="Failed and reason">
                    {row.failed.length > 0
                      ? row.failed
                          .map((item) => `${item.model} — ${item.reason ?? 'failed'}`)
                          .join('; ')
                      : row.models_error
                        ? `not tested — ${row.models_error}`
                        : 'none'}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {models.length === 0 ? (
        <p className="router-empty">
          {fallback
            ? 'No live check is saved yet. Use Check models now after the backend update.'
            : 'No model answered in this run yet.'}
        </p>
      ) : (
        <ul className="router-score-list" data-testid="model-scoreboard-list">
          {models.map((item) => (
            <li className={`router-score-row is-${item.status}`} key={`${item.provider}:${item.model}`}>
              <div className="router-score-main">
                <div className="router-score-name">
                  <strong>{item.model}</strong>
                  <span>{item.provider_name}</span>
                </div>
                <div className="router-score-meta">
                  <span className={`router-score-state is-${item.status}`}>
                    {STATUS_LABEL[item.status]}
                  </span>
                  <span>
                    {item.status === 'answered' && item.latency_ms > 0
                      ? `${item.latency_ms} ms`
                      : '— ms'}
                  </span>
                  <span>Checked {formatCheckedAt(item.checked_at)}</span>
                </div>
                {item.status !== 'answered' && item.reason && (
                  <small className="router-score-reason" title={item.reason}>
                    {item.reason}
                  </small>
                )}
              </div>
              <div className="router-score-history">
                <div
                  aria-label={`${item.answered_count} of ${item.checks_count} recent checks answered`}
                  className="router-score-bar"
                  role="img"
                >
                  {[...item.recent].reverse().map((status, index) => (
                    <span className={`router-score-seg is-${status}`} key={index} />
                  ))}
                </div>
                <span className="router-score-history-text">
                  {item.answered_count}/{item.checks_count}
                </span>
                <span
                  aria-label={trendLabel(item.trend)}
                  className={`router-score-trend is-${item.trend}`}
                  title={trendLabel(item.trend)}
                >
                  <Icon name={trendIcon(item.trend)} size={14} />
                </span>
              </div>
            </li>
          ))}
        </ul>
      )}
    </article>
  )
}
