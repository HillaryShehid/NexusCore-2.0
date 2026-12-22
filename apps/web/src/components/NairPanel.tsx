import Icon from './Icon'
import {
  NAIR_RECENT_LIMIT,
  formatNairLatency,
  useNairRecords,
  type NairRecord,
} from '../lib/nair'

function formatWhen(value: string): string {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function recordModel(record: NairRecord): string {
  if (record.model) return record.model
  if (record.provider === 'reminder') return 'Local reminder'
  if (record.provider === 'mock') return 'Local reply'
  return 'No model reply'
}

/**
 * Fuller NAIR view in the Router area: what NAIR is, and the short recent
 * request list kept on this browser. No polling and no animation.
 */
export default function NairPanel() {
  const records = useNairRecords()

  return (
    <section
      aria-labelledby="router-nair-title"
      className="router-section nair-section"
      id="router-nair"
    >
      <div className="router-section-head">
        <div>
          <p className="router-kicker">NAIR</p>
          <h2 className="router-section-title" id="router-nair-title">
            <span className="nair-heading-icon" aria-hidden="true">
              <Icon name="route" size={18} />
            </span>
            Nexus Adaptive Intelligence Routing
          </h2>
          <p className="router-section-lede">
            NAIR picks the model for each Nexus request. It uses your connected free
            models first and falls back in your saved order. Nexus stays free: no
            paywalls and no paid-only routes.
          </p>
        </div>
        <span className="nair-count">
          Last {NAIR_RECENT_LIMIT} requests
        </span>
      </div>

      <div className="nair-recent" data-testid="nair-recent">
        <h3>Recent requests</h3>
        {records.length === 0 ? (
          <p className="router-muted">
            No NAIR requests recorded yet. Ask Nexus something in chat and it will
            appear here with the model, result and time taken.
          </p>
        ) : (
          <ul className="nair-recent-list">
            {records.map((record) => (
              <li className="nair-recent-row" key={record.id}>
                <span
                  className={`nair-result ${record.ok ? 'is-ok' : 'is-bad'}`}
                >
                  {record.ok ? 'Worked' : 'Failed'}
                </span>
                <div className="nair-recent-main">
                  <strong>{recordModel(record)}</strong>
                  <span className="nair-recent-meta">
                    {record.provider_name || record.provider || 'Local'}
                    {record.task_label ? ` · ${record.task_label}` : ''}
                    {record.fallback_used ? ' · fallback' : ''}
                  </span>
                </div>
                <div className="nair-recent-side">
                  <span>{formatNairLatency(record.latency_ms)}</span>
                  <time dateTime={record.created_at}>{formatWhen(record.created_at)}</time>
                </div>
              </li>
            ))}
          </ul>
        )}
        <p className="nair-note">
          NAIR keeps a short record on this browser and trims the oldest rows.
        </p>
      </div>
    </section>
  )
}
