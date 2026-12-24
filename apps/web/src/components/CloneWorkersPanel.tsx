import { useCallback, useEffect, useState } from 'react'
import {
  ApiError,
  killCloneWorker,
  listCloneWorkers,
  saveCloneWorkerSettings,
  type CloneWorker,
  type CloneWorkerList,
  type CloneWorkerSettings,
} from '../lib/api'
import '../styles/39-jobs.css'

function message(cause: unknown, fallback: string): string {
  return cause instanceof ApiError ? cause.message : fallback
}

function duration(seconds: number): string {
  const total = Math.max(0, Math.floor(Number(seconds) || 0))
  const minutes = Math.floor(total / 60)
  const rest = total % 60
  if (minutes > 0) return `${minutes}m ${rest}s`
  return `${rest}s`
}

function RefreshIcon() {
  return (
    <svg aria-hidden="true" fill="none" height="15" viewBox="0 0 24 24" width="15">
      <path
        d="M20 11a8 8 0 1 0-2.3 5.7M20 5v6h-6"
        stroke="currentColor"
        strokeLinecap="round"
        strokeLinejoin="round"
        strokeWidth="2"
      />
    </svg>
  )
}

function KillIcon() {
  return (
    <svg aria-hidden="true" fill="none" height="15" viewBox="0 0 24 24" width="15">
      <path
        d="M6 6l12 12M18 6L6 18"
        stroke="currentColor"
        strokeLinecap="round"
        strokeLinejoin="round"
        strokeWidth="2"
      />
    </svg>
  )
}

/** Owner-only view of lean clone workers beside the Builder jobs list. */
export default function CloneWorkersPanel() {
  const [data, setData] = useState<CloneWorkerList | null>(null)
  const [unavailable, setUnavailable] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const [busy, setBusy] = useState<string | null>(null)

  const load = useCallback(async () => {
    try {
      const next = await listCloneWorkers()
      setData(next)
      setUnavailable(false)
      setError(null)
    } catch (cause) {
      const text = message(cause, 'Could not read clone workers.')
      if (/not found/i.test(text)) {
        // An older backend does not have the clone routes yet. Hide cleanly.
        setUnavailable(true)
        setData(null)
        setError(null)
      } else {
        setError(text)
      }
    }
  }, [])

  useEffect(() => {
    void load()
    const onFocus = () => void load()
    const onVisible = () => {
      if (document.visibilityState === 'visible') void load()
    }
    window.addEventListener('focus', onFocus)
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      window.removeEventListener('focus', onFocus)
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [load])

  async function save(next: CloneWorkerSettings) {
    if (saving) return
    setSaving(true)
    setError(null)
    setNotice(null)
    try {
      const settings = await saveCloneWorkerSettings(next.enabled, next.cap)
      setData((current) => (current ? { ...current, settings } : current))
      setNotice(
        settings.enabled
          ? `Clone workers are on. Up to ${settings.cap} clones can run at once.`
          : 'Clone workers are off.',
      )
    } catch (cause) {
      setError(message(cause, 'Could not save the clone worker settings.'))
    } finally {
      setSaving(false)
    }
  }

  async function kill(clone: CloneWorker) {
    if (busy) return
    setBusy(clone.id)
    setError(null)
    setNotice(null)
    try {
      await killCloneWorker(clone.id)
      setNotice('Clone killed. The job is paused and can be resumed.')
      await load()
    } catch (cause) {
      setError(message(cause, 'Could not kill that clone.'))
    } finally {
      setBusy(null)
    }
  }

  if (unavailable) return null

  const settings = data?.settings
  const active = data?.active ?? []
  const recent = data?.recent ?? []
  const enabled = settings?.enabled !== false
  const cap = settings?.cap ?? 3

  return (
    <section
      aria-labelledby="clone-workers-title"
      className="panel clone-workers-panel"
      id="clone-workers"
    >
      <div className="panel-head jobs-head">
        <div>
          <h2 className="panel-title" id="clone-workers-title">
            Clone workers
          </h2>
          <p className="panel-note">
            Lean copies of Nexus take one queued site build each. A clone has one job,
            a budget and a finish line, then deletes itself. Your main Nexus, settings,
            keys and memory stay untouched.
          </p>
        </div>
        <div className="jobs-head-actions">
          {data && (
            <span className="panel-tag">
              {data.active_count} active
            </span>
          )}
          <button
            className="button button-quiet jobs-small-button"
            onClick={() => void load()}
            type="button"
          >
            <RefreshIcon />
            <span>Refresh</span>
          </button>
        </div>
      </div>

      {settings && (
        <>
          <div className="clone-workers-settings">
            <div
              aria-label="Clone workers on or off"
              className="account-role-options lite-mode-options background-jobs-options clone-workers-toggle"
              role="group"
            >
              <button
                aria-label="Clone workers on"
                aria-pressed={enabled}
                className={`account-role-option${enabled ? ' is-selected' : ''}`}
                disabled={saving}
                onClick={() => void save({ enabled: true, cap })}
                type="button"
              >
                <strong>On</strong>
                <span>Use lean clones when several site builds are queued.</span>
              </button>
              <button
                aria-label="Clone workers off"
                aria-pressed={!enabled}
                className={`account-role-option${!enabled ? ' is-selected' : ''}`}
                disabled={saving}
                onClick={() => void save({ enabled: false, cap })}
                type="button"
              >
                <strong>Off</strong>
                <span>Only the main worker runs jobs. No clones start.</span>
              </button>
            </div>
            <label className="clone-workers-cap-label" htmlFor="clone-workers-cap">
              Clone cap
            </label>
            <select
              aria-label="Clone cap"
              className="clone-workers-cap"
              disabled={saving}
              id="clone-workers-cap"
              onChange={(event) =>
                void save({ enabled, cap: Number(event.target.value) })
              }
              value={cap}
            >
              {[1, 2, 3, 4, 5, 6].map((count) => (
                <option key={count} value={count}>
                  {count} {count === 1 ? 'clone' : 'clones'}
                </option>
              ))}
            </select>
          </div>
          <p className="account-help" role="status">
            {enabled
              ? `Clone workers are on. Up to ${cap} clones can run at once.`
              : 'Clone workers are off.'}
          </p>
        </>
      )}

      {!data && !error && <p className="empty-state">Reading clone workers…</p>}

      {data && (
        <>
          <h3 className="clone-workers-subtitle">Active clones</h3>
          {active.length === 0 ? (
            <p className="empty-state">No active clones.</p>
          ) : (
            <ul aria-label="Active clones" className="clone-workers-list">
              {active.map((clone) => (
                <li className="clone-worker-row" key={clone.id}>
                  <div className="clone-worker-line">
                    <span className="clone-worker-job">
                      {clone.job_name || 'Site build'}
                    </span>
                    <span className="clone-worker-state">{clone.state_label}</span>
                  </div>
                  <p className="clone-worker-meta">
                    <span>Account: {clone.account_label || clone.user_id}</span>
                    <span>Running: {duration(clone.elapsed_seconds)}</span>
                    <span>Budget used: {clone.budget_line}</span>
                  </p>
                  <p className="clone-worker-finish">Finish line: {clone.finish_line}</p>
                  <button
                    aria-label={`Kill clone for ${clone.job_name || 'site build'}`}
                    className="jobs-action jobs-action-danger"
                    disabled={busy === clone.id}
                    onClick={() => void kill(clone)}
                    type="button"
                  >
                    <KillIcon />
                    <span>{busy === clone.id ? 'Killing…' : 'Kill'}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}

          <h3 className="clone-workers-subtitle">Recent clones</h3>
          {recent.length === 0 ? (
            <p className="empty-state">No finished clones yet.</p>
          ) : (
            <ul aria-label="Recent clones" className="clone-workers-list">
              {recent.map((clone) => (
                <li className="clone-worker-row" key={clone.id}>
                  <div className="clone-worker-line">
                    <span className="clone-worker-job">
                      {clone.job_name || 'Site build'}
                    </span>
                    <span className="clone-worker-state">{clone.state_label}</span>
                  </div>
                  <p className="clone-worker-meta">
                    <span>Account: {clone.account_label || clone.user_id}</span>
                    <span>Budget used: {clone.budget_line}</span>
                  </p>
                  <p className="clone-worker-result">
                    {clone.result_line || 'No result line recorded.'}
                  </p>
                </li>
              ))}
            </ul>
          )}
        </>
      )}

      {notice && (
        <p className="jobs-notice" role="status">
          {notice}
        </p>
      )}
      {error && (
        <p className="jobs-error-banner" role="alert">
          {error}
        </p>
      )}
    </section>
  )
}
