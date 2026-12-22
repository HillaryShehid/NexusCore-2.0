import { useCallback, useEffect, useState } from 'react'
import {
  ApiError,
  deleteLongJob,
  listLongJobs,
  resumeLongJob,
  retryLongJobStep,
  stopLongJob,
  type LongJob,
  type LongJobList,
  type LongJobScope,
} from '../lib/api'
import '../styles/39-jobs.css'

type Props = {
  scope: LongJobScope
  onChanged?: () => void
}

function message(cause: unknown, fallback: string): string {
  return cause instanceof ApiError ? cause.message : fallback
}

function stepTime(value: string): string {
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return value
  return parsed.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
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

function PlayIcon() {
  return (
    <svg aria-hidden="true" fill="none" height="15" viewBox="0 0 24 24" width="15">
      <path
        d="M8 5.5v13l10.5-6.5L8 5.5Z"
        stroke="currentColor"
        strokeLinecap="round"
        strokeLinejoin="round"
        strokeWidth="2"
      />
    </svg>
  )
}

function StopIcon() {
  return (
    <svg aria-hidden="true" fill="none" height="15" viewBox="0 0 24 24" width="15">
      <rect
        height="12"
        rx="2"
        stroke="currentColor"
        strokeWidth="2"
        width="12"
        x="6"
        y="6"
      />
    </svg>
  )
}

function TrashIcon() {
  return (
    <svg aria-hidden="true" fill="none" height="15" viewBox="0 0 24 24" width="15">
      <path
        d="M5 7h14M10 7V5h4v2m-7 0 1 12h8l1-12M10 11v5m4-5v5"
        stroke="currentColor"
        strokeLinecap="round"
        strokeLinejoin="round"
        strokeWidth="2"
      />
    </svg>
  )
}

function RetryIcon() {
  return (
    <svg aria-hidden="true" fill="none" height="15" viewBox="0 0 24 24" width="15">
      <path
        d="M4 12a8 8 0 0 1 13.7-5.6M20 4v5h-5M20 12a8 8 0 0 1-13.7 5.6M4 20v-5h5"
        stroke="currentColor"
        strokeLinecap="round"
        strokeLinejoin="round"
        strokeWidth="2"
      />
    </svg>
  )
}

export default function JobsPanel({ scope, onChanged }: Props) {
  const [data, setData] = useState<LongJobList | null>(null)
  const [loading, setLoading] = useState(true)
  const [unavailable, setUnavailable] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [busy, setBusy] = useState<string | null>(null)

  const load = useCallback(async () => {
    try {
      const next = await listLongJobs(scope)
      setData(next)
      setUnavailable(false)
      setError(null)
    } catch (cause) {
      const text = message(cause, 'Could not read jobs.')
      if (/not found/i.test(text)) {
        // An older backend does not have the jobs route yet.
        setUnavailable(true)
        setData(null)
        setError(null)
      } else {
        setError(text)
      }
    } finally {
      setLoading(false)
    }
  }, [scope])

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

  function replaceJob(next: LongJob) {
    setData((current) => {
      if (!current) return current
      return {
        ...current,
        items: current.items.map((item) => (item.id === next.id ? next : item)),
      }
    })
  }

  function clearNotes() {
    setNotice(null)
    setError(null)
  }

  async function runAction(job: LongJob, action: 'resume' | 'stop' | 'retry' | 'delete') {
    clearNotes()
    setBusy(`${action}:${job.id}`)
    try {
      if (action === 'resume') {
        const next = await resumeLongJob(job.id)
        replaceJob(next)
        setNotice('Resumed. It continues from the next step.')
      } else if (action === 'stop') {
        const next = await stopLongJob(job.id)
        replaceJob(next)
        setNotice('Stopped. The saved steps are kept.')
      } else if (action === 'retry') {
        const stepIndex =
          job.failed_step ?? job.steps.find((step) => step.status === 'failed')?.index ?? 0
        const next = await retryLongJobStep(job.id, stepIndex)
        replaceJob(next)
        setNotice('Retrying that step on its own.')
      } else {
        const confirmed =
          typeof window === 'undefined' ||
          window.confirm(`Delete the job "${job.name}"? Saved sites and sent emails stay.`)
        if (!confirmed) return
        await deleteLongJob(job.id)
        setData((current) => {
          if (!current) return current
          const items = current.items.filter((item) => item.id !== job.id)
          return {
            ...current,
            items,
            count: Math.max(0, current.count - 1),
            total: Math.max(0, current.total - 1),
          }
        })
        setNotice('Job deleted.')
      }
      onChanged?.()
    } catch (cause) {
      setError(message(cause, 'Could not update that job.'))
    } finally {
      setBusy(null)
    }
  }

  if (unavailable) return null

  const items = data?.items ?? []

  return (
    <section
      aria-labelledby={`jobs-${scope}-title`}
      className="panel jobs-panel"
      id={`jobs-${scope}`}
    >
      <div className="panel-head jobs-head">
        <div>
          <h2 className="panel-title" id={`jobs-${scope}-title`}>
            Jobs
          </h2>
          <p className="panel-note">
            Long work saves each step as it finishes. Resume continues from the next step.
          </p>
        </div>
        <div className="jobs-head-actions">
          {data && (
            <span className="panel-tag">
              {data.count} {data.count === 1 ? 'job' : 'jobs'}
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

      {loading && items.length === 0 ? (
        <p className="empty-state">Reading jobs…</p>
      ) : items.length === 0 ? (
        <p className="empty-state">No long jobs yet.</p>
      ) : (
        <ul className="jobs-list">
          {items.map((job) => {
            const isBusy = busy !== null && busy.endsWith(`:${job.id}`)
            const failedStep = job.steps.find((step) => step.status === 'failed')
            const hasFailedStep = job.failed_step !== null || failedStep !== undefined
            const failed = job.status === 'failed'
            const retryable = failed || (job.status === 'paused' && hasFailedStep)
            const reason = job.error || failedStep?.error || ''
            const hasLastStep = Object.prototype.hasOwnProperty.call(job, 'last_step_at')
            return (
              <li className={`jobs-row jobs-row-${job.status}`} key={job.id}>
                <div className="jobs-row-line">
                  <span className="jobs-kind">{job.kind_label}</span>
                  <span className="jobs-name">{job.name}</span>
                  <span className={`jobs-state jobs-state-${job.status}`}>
                    {job.state_label}
                  </span>
                  <span className="jobs-count">
                    {job.steps_done}/{job.total_steps} steps
                  </span>
                </div>
                <p className={`jobs-progress jobs-progress-${job.status}`}>
                  {job.progress_label}
                </p>
                {job.tab_closed_label && (
                  <p
                    className={`jobs-background${
                      job.status === 'running' ? ' jobs-background-live' : ''
                    }`}
                  >
                    <span aria-hidden="true" className="jobs-background-dot" />
                    {job.tab_closed_label}
                  </p>
                )}
                {hasLastStep && (
                  <p className="jobs-last-step">
                    Last step:{' '}
                    {job.last_step_at ? (
                      <time dateTime={job.last_step_at}>{stepTime(job.last_step_at)}</time>
                    ) : (
                      'not yet'
                    )}
                  </p>
                )}
                {reason && (job.status === 'failed' || job.status === 'paused') && (
                  <p className="jobs-error" role="alert">
                    {reason}
                  </p>
                )}
                <div className="jobs-row-actions">
                  {job.status === 'paused' && !hasFailedStep && (
                    <button
                      className="jobs-action jobs-action-primary"
                      disabled={isBusy}
                      onClick={() => void runAction(job, 'resume')}
                      type="button"
                    >
                      <PlayIcon />
                      <span>Resume</span>
                    </button>
                  )}
                  {retryable && (
                    <button
                      className="jobs-action jobs-action-primary"
                      disabled={isBusy}
                      onClick={() => void runAction(job, 'retry')}
                      type="button"
                    >
                      <RetryIcon />
                      <span>Retry step</span>
                    </button>
                  )}
                  {(job.status === 'running' || job.status === 'paused') && (
                    <button
                      className="jobs-action"
                      disabled={isBusy || job.stop_requested}
                      onClick={() => void runAction(job, 'stop')}
                      type="button"
                    >
                      <StopIcon />
                      <span>Stop</span>
                    </button>
                  )}
                  <button
                    className="jobs-action jobs-action-danger"
                    disabled={isBusy}
                    onClick={() => void runAction(job, 'delete')}
                    type="button"
                  >
                    <TrashIcon />
                    <span>Delete</span>
                  </button>
                </div>
                {job.customer && <p className="jobs-customer">{job.customer}</p>}
              </li>
            )
          })}
        </ul>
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
