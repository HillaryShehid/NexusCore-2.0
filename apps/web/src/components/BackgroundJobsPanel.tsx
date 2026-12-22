import { useEffect, useState } from 'react'
import {
  ApiError,
  getLongJobSettings,
  saveLongJobSettings,
  type LongJobSettings,
} from '../lib/api'

/** Per-account switch for running long jobs without the browser tab. */
function BackgroundJobsPanel() {
  const [setting, setSetting] = useState<LongJobSettings | null>(null)
  const [unavailable, setUnavailable] = useState(false)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    getLongJobSettings()
      .then((next) => {
        if (!cancelled) {
          setSetting(next)
          setUnavailable(false)
        }
      })
      .catch((cause) => {
        if (cancelled) return
        const text = cause instanceof ApiError ? cause.message : 'Could not read the background jobs setting.'
        if (/not found/i.test(text)) {
          setUnavailable(true)
        } else {
          setError(text)
        }
      })
    return () => {
      cancelled = true
    }
  }, [])

  async function choose(enabled: boolean) {
    if (saving) return
    setError(null)
    setSaving(true)
    try {
      const next = await saveLongJobSettings(enabled)
      setSetting(next)
    } catch (cause) {
      setError(
        cause instanceof ApiError
          ? cause.message
          : 'Could not save the background jobs setting.',
      )
    } finally {
      setSaving(false)
    }
  }

  const on = setting?.run_in_background === true

  return (
    <section aria-labelledby="background-jobs-heading" className="panel background-jobs-panel">
      <div className="panel-head">
        <h2 className="panel-title" id="background-jobs-heading">
          Background jobs
        </h2>
        <span className="panel-tag">
          {unavailable ? 'Needs backend' : setting ? (on ? 'On' : 'Off') : 'Checking'}
        </span>
      </div>
      <p className="account-lede">
        Long jobs like site builds and outreach batches can keep running after you close
        the tab or your phone sleeps. The server takes one job at a time for your account,
        saves each step and retries a short outage with a wait.
      </p>
      {error && (
        <p className="account-status account-status-error" role="alert">
          {error}
        </p>
      )}
      {unavailable ? (
        <p className="account-help" role="status">
          This backend does not have the background jobs setting yet. Redeploy the backend
          to turn it on or off here.
        </p>
      ) : setting ? (
        <>
          <div
            aria-label="Run jobs in background"
            className="account-role-options lite-mode-options background-jobs-options"
            role="group"
          >
            <button
              aria-label="Run jobs in background on"
              aria-pressed={on}
              className={`account-role-option${on ? ' is-selected' : ''}`}
              disabled={saving}
              onClick={() => void choose(true)}
              type="button"
            >
              <strong>On</strong>
              <span>Long jobs keep running when the tab closes. This is the default.</span>
            </button>
            <button
              aria-label="Run jobs in background off"
              aria-pressed={!on}
              className={`account-role-option${!on ? ' is-selected' : ''}`}
              disabled={saving}
              onClick={() => void choose(false)}
              type="button"
            >
              <strong>Off</strong>
              <span>Long jobs wait and do not run in the background until you turn this on.</span>
            </button>
          </div>
          <p className="account-help" role="status">
            {on ? 'Background jobs are on.' : 'Background jobs are off.'}
          </p>
        </>
      ) : (
        <p className="account-help">Checking the background jobs setting…</p>
      )}
    </section>
  )
}

export default BackgroundJobsPanel
