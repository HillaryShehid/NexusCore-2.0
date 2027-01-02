import { useContext, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { AuthContext } from '../lib/auth'
import { litePollMs, useLiteMode } from '../lib/liteMode'
import { startVisiblePolling } from '../lib/polling'
import { ingestOrbAutonomyActivity, markOrbNoticesSeen } from '../lib/orbState'
import { useMorningBriefHistory } from '../lib/morningBrief'
import {
  ApiError,
  getNexusActivity,
  markNexusActivitySeen,
  undoNexusChange,
  type NexusActivity,
  type NexusNotice,
  type NexusPass,
  type NexusUndo,
} from '../lib/api'

const CHECK_LABELS: Record<string, string> = {
  quotes: 'Quotes',
  researcher_leads: 'Leads',
  leads_no_outreach: 'Waiting outreach',
  follow_ups: 'Follow-ups',
  emails: 'Emails',
  drafts: 'Drafts',
  built_sites: 'Sites',
  payments: 'Payments',
  errors: 'Errors',
}

function when(value: string): string {
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return value
  return parsed.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function priorityLabel(notice: NexusNotice): string {
  if (notice.priority === 'urgent') return 'Urgent'
  if (notice.kind === 'money' || notice.kind === 'site' || notice.kind === 'job') {
    return 'Important'
  }
  return notice.priority === 'low' ? 'For later' : 'Notice'
}

function PassBody({
  pass,
  latestUndo,
  onUndo,
  undoBusy,
}: {
  pass: NexusPass
  latestUndo?: NexusUndo | null
  onUndo?: (record: NexusUndo) => void
  undoBusy?: string | null
}) {
  const entries = Object.entries(pass.checked ?? {})
  const hasCounts = entries.some(([, count]) => count > 0)
  const checks = hasCounts ? entries.filter(([, count]) => count > 0) : entries
  const quiet = pass.did.length === 0 && pass.needs.length === 0
  return (
    <div className="nx-activity-pass-body">
      {checks.length > 0 && (
        <div className="nx-activity-checks" aria-label="What Nexus checked">
          {checks.map(([key, count]) => (
            <span className="nx-activity-chip" key={key}>
              {CHECK_LABELS[key] ?? key} <strong>{count}</strong>
            </span>
          ))}
        </div>
      )}
      {pass.did.length > 0 && (
        <div className="nx-activity-group">
          <p className="nx-activity-sublabel">What Nexus did</p>
          <ul>
            {pass.did.map((item, index) => (
              <li key={`${pass.id}-did-${index}`}>{item}</li>
            ))}
          </ul>
        </div>
      )}
      {pass.did.length > 0 && latestUndo && onUndo && (
        <div className="nx-undo-confirm">
          <span>{latestUndo.description}</span>
          <button
            className="nx-undo-button"
            type="button"
            disabled={undoBusy === latestUndo.id}
            onClick={() => onUndo(latestUndo)}
          >
            {undoBusy === latestUndo.id ? 'Undoing...' : 'Undo'}
          </button>
        </div>
      )}
      {pass.needs.length > 0 && (
        <div className="nx-activity-group nx-activity-group-needs">
          <p className="nx-activity-sublabel">Needs you</p>
          <ul>
            {pass.needs.map((item, index) => (
              <li key={`${pass.id}-need-${index}`}>{item}</li>
            ))}
          </ul>
        </div>
      )}
      {quiet && (
        <p className="nx-activity-quiet">
          {pass.notified > 0
            ? `Sent ${pass.notified} owner notice${pass.notified === 1 ? '' : 's'}.`
            : 'Quiet pass. Nothing needed you.'}
        </p>
      )}
    </div>
  )
}

function NexusActivityPanel() {
  const lite = useLiteMode()
  const auth = useContext(AuthContext)
  const owner =
    !auth?.session.user ||
    Boolean(auth.session.user.is_admin || auth.session.user.local)
  const markedSeen = useRef(false)
  const briefHistory = useMorningBriefHistory()
  const latestBrief = briefHistory[0] ?? null
  const [data, setData] = useState<NexusActivity | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const [reload, setReload] = useState(0)
  const [undoBusy, setUndoBusy] = useState<string | null>(null)
  const [undoMessage, setUndoMessage] = useState<string | null>(null)
  const [undoError, setUndoError] = useState<string | null>(null)

  async function handleUndo(record: NexusUndo) {
    if (undoBusy) return
    setUndoBusy(record.id)
    setUndoMessage(null)
    setUndoError(null)
    try {
      const result = await undoNexusChange(record.id)
      setUndoMessage(result.message || 'Nexus took that change back.')
      setReload((value) => value + 1)
    } catch (cause) {
      setUndoError(
        cause instanceof ApiError
          ? cause.message
          : 'Nexus could not undo that change. Nothing was changed.',
      )
    } finally {
      setUndoBusy(null)
    }
  }

  useEffect(() => {
    if (!owner) {
      setLoading(false)
      return
    }
    let active = true
    let inFlight = false
    const load = async () => {
      if (inFlight) return
      inFlight = true
      try {
        const next = await getNexusActivity()
        if (!active) return
        setData(next)
        setError(null)
        ingestOrbAutonomyActivity(next)
        if (!markedSeen.current) {
          markedSeen.current = true
          void markNexusActivitySeen()
            .then(() => markOrbNoticesSeen())
            .catch(() => undefined)
        }
      } catch (cause) {
        if (!active) return
        setError(
          cause instanceof ApiError
            ? cause.message
            : 'Could not read the Nexus activity log.',
        )
      } finally {
        inFlight = false
        if (active) setLoading(false)
      }
    }
    void load()
    const stop = startVisiblePolling(load, litePollMs(15_000))
    return () => {
      active = false
      stop()
    }
  }, [owner, reload, lite.effective])

  if (!owner) return null

  const passes = data?.passes ?? []
  const notices = data?.notices ?? []
  const undo = data?.undo ?? []
  const undoWindow = data?.undo_window_days ?? 30
  const latestUndo = undo[0] ?? null
  const latest = passes[0]

  return (
    <article
      className="nx-tile nx-tile-span-12 nx-nexus-activity"
      id="nexus-activity"
    >
      <div className="nx-tile-top">
        <div>
          <p className="nx-tile-label">Nexus activity</p>
          <h2 className="nx-tile-title">Nexus on its own</h2>
        </div>
        <div className="nx-activity-head-actions">
          <span className="nx-tile-tag">Every 15 minutes</span>
          <button
            className="nx-activity-refresh"
            type="button"
            onClick={() => setReload((value) => value + 1)}
          >
            Refresh
          </button>
        </div>
      </div>
      <p className="nx-activity-lede">
        Nexus checks quotes, leads, follow-ups, email, jobs, money and errors on its
        own. A pass stays quiet unless something needs you.
      </p>

      {error && <p className="nx-activity-error">{error}</p>}

      {loading && !data ? (
        <p className="nx-activity-empty">Reading Nexus activity...</p>
      ) : (
        <>
          {latestBrief && (
            <section
              aria-label="Morning brief notice"
              className="nx-activity-brief"
              data-testid="activity-morning-brief"
            >
              <p className="nx-activity-sublabel">Morning brief</p>
              <div className="nx-activity-notice nx-activity-notice-low">
                <div className="nx-activity-notice-top">
                  <strong>Morning brief — {latestBrief.dateLabel}</strong>
                  <span className="nx-activity-notice-tag">Daily</span>
                </div>
                <pre className="nx-activity-brief-text">{latestBrief.text}</pre>
              </div>
            </section>
          )}

          {notices.length > 0 && (
            <section className="nx-activity-notices" aria-label="Owner notices">
              <p className="nx-activity-sublabel">Owner notices</p>
              <ul className="nx-activity-notice-list">
                {notices.slice(0, 5).map((notice) => (
                  <li
                    className={`nx-activity-notice nx-activity-notice-${notice.priority}`}
                    key={notice.id}
                  >
                    <div className="nx-activity-notice-top">
                      <strong>{notice.title}</strong>
                      <span className="nx-activity-notice-tag">
                        {priorityLabel(notice)}
                      </span>
                    </div>
                    {notice.body && <p>{notice.body}</p>}
                    <div className="nx-activity-notice-foot">
                      <time dateTime={notice.created_at}>{when(notice.created_at)}</time>
                      {notice.action_url && notice.action_label && (
                        <Link className="nx-activity-link" to={notice.action_url}>
                          {notice.action_label}
                        </Link>
                      )}
                    </div>
                  </li>
                ))}
              </ul>
            </section>
          )}

          <section className="nx-activity-log" aria-label="Pass log">
            <div className="nx-activity-log-head">
              <p className="nx-activity-sublabel">Pass log</p>
              {latest && (
                <span className="nx-activity-last">
                  Last pass {when(latest.finished_at)}
                </span>
              )}
            </div>
            {passes.length === 0 ? (
              <p className="nx-activity-empty">
                No pass has run yet. Nexus will check every 15 minutes and list what
                it did here.
              </p>
            ) : (
              <ol className="nx-activity-pass-list">
                {passes.slice(0, 6).map((pass, index) =>
                  index === 0 ? (
                    <li
                      className={`nx-activity-pass nx-activity-pass-latest${
                        pass.status === 'error' ? ' is-error' : ''
                      }`}
                      key={pass.id}
                    >
                      <div className="nx-activity-pass-head">
                        <time dateTime={pass.finished_at}>
                          {when(pass.finished_at)}
                        </time>
                        <span className="nx-activity-pass-summary">{pass.summary}</span>
                      </div>
                      <PassBody
                        pass={pass}
                        latestUndo={latestUndo}
                        onUndo={(record) => void handleUndo(record)}
                        undoBusy={undoBusy}
                      />
                    </li>
                  ) : (
                    <li className="nx-activity-pass" key={pass.id}>
                      <details>
                        <summary>
                          <time dateTime={pass.finished_at}>
                            {when(pass.finished_at)}
                          </time>
                          <span className="nx-activity-pass-summary">{pass.summary}</span>
                        </summary>
                        <PassBody pass={pass} />
                      </details>
                    </li>
                  ),
                )}
              </ol>
            )}
          </section>

          <section
            className="nx-undo-panel"
            aria-label="Undo"
            data-testid="nexus-undo-panel"
          >
            <div className="nx-activity-log-head">
              <p className="nx-activity-sublabel">Undo</p>
              <span className="nx-activity-last">Stays for {undoWindow} days</span>
            </div>
            <p className="nx-undo-note">
              Undo records stay for {undoWindow} days, then they drop out. Each
              change can be taken back once.
            </p>
            {undoMessage && (
              <p className="nx-undo-message" role="status">
                {undoMessage}
              </p>
            )}
            {undoError && (
              <p className="nx-undo-error" role="alert">
                {undoError}
              </p>
            )}
            {undo.length === 0 ? (
              <p className="nx-activity-empty">
                No Nexus changes to take back right now.
              </p>
            ) : (
              <ul className="nx-undo-list">
                {undo.slice(0, 6).map((record) => (
                  <li className="nx-undo-row" key={record.id}>
                    <div className="nx-undo-copy">
                      <p className="nx-undo-desc">{record.description}</p>
                      <p className="nx-undo-meta">
                        {record.action} · {record.where} ·{' '}
                        <time dateTime={record.created_at}>
                          {when(record.created_at)}
                        </time>
                      </p>
                    </div>
                    <button
                      className="nx-undo-button"
                      type="button"
                      disabled={Boolean(undoBusy)}
                      onClick={() => void handleUndo(record)}
                    >
                      {undoBusy === record.id ? 'Undoing...' : 'Undo'}
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </>
      )}
    </article>
  )
}

export default NexusActivityPanel
