import { useCallback, useEffect, useState } from 'react'
import {
  ApiError,
  deleteRunLesson,
  getRun,
  getRunStats,
  listRunLessons,
  listRuns,
  setRunLessonMuted,
  type RunLesson,
  type RunRecord,
  type RunStats,
} from '../lib/api'
import '../styles/39-jobs.css'

const OUTCOMES = ['succeeded', 'failed', 'stopped', 'blocked'] as const

function message(cause: unknown, fallback: string): string {
  return cause instanceof ApiError ? cause.message : fallback
}

function isMissingRoute(cause: unknown): boolean {
  return (
    cause instanceof ApiError &&
    (cause.code === 'not_found' || /not found/i.test(cause.message))
  )
}

function when(iso: string): string {
  if (!iso) return 'Unknown time'
  const value = new Date(iso)
  if (Number.isNaN(value.getTime())) return iso
  return value.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function duration(seconds: number): string {
  const total = Math.max(0, Math.floor(Number(seconds) || 0))
  if (total < 60) return `${total}s`
  const minutes = Math.floor(total / 60)
  return `${minutes}m ${total % 60}s`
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

function ChevronIcon({ open }: { open: boolean }) {
  return (
    <svg aria-hidden="true" fill="none" height="15" viewBox="0 0 24 24" width="15">
      <path
        d={open ? 'M6 15l6-6 6 6' : 'M6 9l6 6 6-6'}
        stroke="currentColor"
        strokeLinecap="round"
        strokeLinejoin="round"
        strokeWidth="2"
      />
    </svg>
  )
}

function TrashIcon() {
  return (
    <svg aria-hidden="true" fill="none" height="15" viewBox="0 0 24 24" width="15">
      <path
        d="M4 7h16M9 7V4h6v3M7 7l1 13h8l1-13M10 11v6M14 11v6"
        stroke="currentColor"
        strokeLinecap="round"
        strokeLinejoin="round"
        strokeWidth="1.8"
      />
    </svg>
  )
}

function MuteIcon({ muted }: { muted: boolean }) {
  return (
    <svg aria-hidden="true" fill="none" height="15" viewBox="0 0 24 24" width="15">
      <path
        d={
          muted
            ? 'M4 9v6h4l5 4V5L8 9H4zM17 9l4 6M21 9l-4 6'
            : 'M4 9v6h4l5 4V5L8 9H4zM16 9a4 4 0 0 1 0 6M19 6a8 8 0 0 1 0 12'
        }
        stroke="currentColor"
        strokeLinecap="round"
        strokeLinejoin="round"
        strokeWidth="1.8"
      />
    </svg>
  )
}

/** Owner view of recent runs, plain reviews and reusable lessons. */
export default function RunsLessonsPanel() {
  const [runs, setRuns] = useState<RunRecord[] | null>(null)
  const [lessons, setLessons] = useState<RunLesson[] | null>(null)
  const [stats, setStats] = useState<RunStats | null>(null)
  const [range, setRange] = useState<'7' | '30'>('7')
  const [expanded, setExpanded] = useState<string | null>(null)
  const [details, setDetails] = useState<Record<string, RunRecord>>({})
  const [loadingDetail, setLoadingDetail] = useState<string | null>(null)
  const [busyLesson, setBusyLesson] = useState<number | null>(null)
  const [unavailable, setUnavailable] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  const load = useCallback(async () => {
    try {
      const [runList, lessonList, runStats] = await Promise.all([
        listRuns({ limit: 15 }),
        listRunLessons(),
        getRunStats(7),
      ])
      setRuns(runList.items)
      setLessons(lessonList.items)
      setStats(runStats)
      setUnavailable(false)
      setError(null)
    } catch (cause) {
      if (isMissingRoute(cause)) {
        // An older backend does not have the run routes yet. Hide cleanly.
        setUnavailable(true)
        setRuns(null)
        setLessons(null)
        setStats(null)
        setError(null)
      } else {
        setError(message(cause, 'Could not read the run log.'))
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

  async function toggleRun(run: RunRecord) {
    if (expanded === run.id) {
      setExpanded(null)
      return
    }
    setExpanded(run.id)
    if (details[run.id]) return
    setLoadingDetail(run.id)
    setError(null)
    try {
      const detail = await getRun(run.id)
      setDetails((current) => ({ ...current, [run.id]: detail }))
    } catch (cause) {
      if (isMissingRoute(cause)) {
        setUnavailable(true)
      } else {
        setError(message(cause, 'Could not read this run.'))
      }
    } finally {
      setLoadingDetail(null)
    }
  }

  async function muteLesson(lesson: RunLesson) {
    if (busyLesson !== null) return
    setBusyLesson(lesson.id)
    setError(null)
    setNotice(null)
    try {
      const updated = await setRunLessonMuted(lesson.id, !lesson.muted)
      setLessons((current) =>
        current
          ? current.map((row) => (row.id === updated.id ? updated : row))
          : current,
      )
      setNotice(updated.muted ? 'Lesson muted. It will not feed the next run.' : 'Lesson unmuted.')
    } catch (cause) {
      setError(message(cause, 'Could not change that lesson.'))
    } finally {
      setBusyLesson(null)
    }
  }

  async function removeLesson(lesson: RunLesson) {
    if (busyLesson !== null) return
    setBusyLesson(lesson.id)
    setError(null)
    setNotice(null)
    try {
      await deleteRunLesson(lesson.id)
      setLessons((current) =>
        current ? current.filter((row) => row.id !== lesson.id) : current,
      )
      setNotice('Lesson deleted.')
    } catch (cause) {
      setError(message(cause, 'Could not delete that lesson.'))
    } finally {
      setBusyLesson(null)
    }
  }

  if (unavailable) return null

  const activeWindow = stats
    ? stats.windows[range] ?? (range === '7' ? stats : stats.windows['7'])
    : null
  const outcomeCounts = activeWindow?.counts_by_outcome ?? {}
  const kindRows = activeWindow?.by_kind ?? []

  return (
    <section
      aria-labelledby="runs-lessons-title"
      className="panel runs-lessons-panel"
      id="runs-lessons"
    >
      <div className="panel-head jobs-head">
        <div>
          <h2 className="panel-title" id="runs-lessons-title">
            Runs and lessons
          </h2>
          <p className="panel-note">
            Nexus logs each job it runs, writes a short plain review and keeps a
            few lessons per job kind. Lessons go into the next matching run. They
            never change settings, keys or code.
          </p>
        </div>
        <div className="jobs-head-actions">
          {runs && <span className="panel-tag">{runs.length} recent</span>}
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

      {stats && activeWindow && (
        <div aria-label="Run stats" className="runs-stats" role="group">
          <div className="runs-stats-head">
            <div
              aria-label="Stats range"
              className="account-role-options lite-mode-options background-jobs-options runs-range"
              role="group"
            >
              <button
                aria-label="Last 7 days"
                aria-pressed={range === '7'}
                className={`account-role-option${range === '7' ? ' is-selected' : ''}`}
                onClick={() => setRange('7')}
                type="button"
              >
                <strong>7 days</strong>
              </button>
              <button
                aria-label="Last 30 days"
                aria-pressed={range === '30'}
                className={`account-role-option${range === '30' ? ' is-selected' : ''}`}
                onClick={() => setRange('30')}
                type="button"
              >
                <strong>30 days</strong>
              </button>
            </div>
            <p className="runs-stats-total" role="status">
              {activeWindow.total} {activeWindow.total === 1 ? 'run' : 'runs'} in the
              last {range} days
            </p>
          </div>
          <div className="runs-stats-chips">
            {OUTCOMES.map((outcome) => (
              <span className={`runs-stat-chip is-${outcome}`} key={outcome}>
                <strong>{outcomeCounts[outcome] ?? 0}</strong>
                <span>{outcome}</span>
              </span>
            ))}
          </div>
          {kindRows.length > 0 && (
            <p className="runs-stats-kinds">
              By kind:{' '}
              {kindRows
                .map((row) => `${row.label ?? row.kind ?? 'Job'} ${row.count}`)
                .join(' · ')}
            </p>
          )}
        </div>
      )}

      {!runs && !error && <p className="empty-state">Reading the run log…</p>}

      {runs && (
        <>
          <h3 className="runs-subtitle">Recent runs</h3>
          {runs.length === 0 ? (
            <p className="empty-state">No runs logged yet.</p>
          ) : (
            <ul aria-label="Recent runs" className="runs-list">
              {runs.map((run) => {
                const open = expanded === run.id
                const detail = details[run.id]
                return (
                  <li className={`runs-row${open ? ' is-open' : ''}`} key={run.id}>
                    <button
                      aria-expanded={open}
                      aria-label={`${open ? 'Hide' : 'Show'} steps for ${run.title || run.kind_label}`}
                      className="runs-row-head"
                      onClick={() => void toggleRun(run)}
                      type="button"
                    >
                      <span className="runs-row-chevron">
                        <ChevronIcon open={open} />
                      </span>
                      <span className="runs-row-main">
                        <span className="runs-row-line">
                          <span className={`runs-outcome is-${run.outcome}`}>
                            {run.outcome_label || run.outcome}
                          </span>
                          <span className="runs-kind">{run.kind_label}</span>
                          {run.is_clone && (
                            <span className="runs-clone-tag">Clone</span>
                          )}
                        </span>
                        <span className="runs-title">
                          {run.title || run.kind_label}
                        </span>
                        <span className="runs-meta">
                          {when(run.started_at)} · {run.account_label || run.account}
                          {run.cost_estimate ? ` · Est. ${run.cost_estimate}` : ''}
                        </span>
                        {run.review && (
                          <span className="runs-review-line">{run.review}</span>
                        )}
                      </span>
                    </button>
                    {open && (
                      <div className="runs-detail">
                        {loadingDetail === run.id && !detail && (
                          <p className="runs-detail-note">Reading steps…</p>
                        )}
                        {detail && (
                          <>
                            {detail.steps.length > 0 ? (
                              <ol aria-label="Run steps" className="runs-steps">
                                {detail.steps.map((step) => (
                                  <li
                                    className={`runs-step is-${step.status}`}
                                    key={`${detail.id}-${step.index}`}
                                  >
                                    <span className="runs-step-title">
                                      {step.title || step.key || `Step ${step.index + 1}`}
                                    </span>
                                    <span className="runs-step-body">
                                      {step.error ||
                                        step.summary ||
                                        step.status}
                                    </span>
                                  </li>
                                ))}
                              </ol>
                            ) : (
                              <p className="runs-detail-note">No saved step lines.</p>
                            )}
                            {detail.error && (
                              <p className="runs-error-line">
                                Error: {detail.error}
                              </p>
                            )}
                            <p className="runs-meta">
                              Job ref: {detail.job_ref || 'none'} ·{' '}
                              {detail.ended_at
                                ? `Ended ${when(detail.ended_at)}`
                                : 'Still running'}
                              {detail.duration_seconds
                                ? ` · ${duration(detail.duration_seconds)}`
                                : ''}
                              {detail.lesson ? ` · Lesson kept` : ''}
                            </p>
                          </>
                        )}
                      </div>
                    )}
                  </li>
                )
              })}
            </ul>
          )}

          <h3 className="runs-subtitle">Lessons</h3>
          {!lessons && <p className="empty-state">Reading lessons…</p>}
          {lessons && lessons.length === 0 && (
            <p className="empty-state">No lessons kept yet.</p>
          )}
          {lessons && lessons.length > 0 && (
            <ul aria-label="Run lessons" className="runs-lessons-list">
              {lessons.map((lesson) => (
                <li
                  className={`runs-lesson-row${lesson.muted ? ' is-muted' : ''}`}
                  key={lesson.id}
                >
                  <p className="runs-lesson-text">{lesson.lesson}</p>
                  <p className="runs-lesson-meta">
                    {lesson.kind_label} · {lesson.account || lesson.account_label} ·
                    Used {lesson.hit_count} {lesson.hit_count === 1 ? 'time' : 'times'}
                    {lesson.muted ? ' · Muted' : ''}
                  </p>
                  <div className="runs-lesson-actions">
                    <button
                      aria-label={`${lesson.muted ? 'Unmute' : 'Mute'} lesson ${lesson.id}`}
                      className="button button-quiet jobs-small-button"
                      disabled={busyLesson === lesson.id}
                      onClick={() => void muteLesson(lesson)}
                      type="button"
                    >
                      <MuteIcon muted={lesson.muted} />
                      <span>{lesson.muted ? 'Unmute' : 'Mute'}</span>
                    </button>
                    <button
                      aria-label={`Delete lesson ${lesson.id}`}
                      className="button button-quiet jobs-small-button runs-danger"
                      disabled={busyLesson === lesson.id}
                      onClick={() => void removeLesson(lesson)}
                      type="button"
                    >
                      <TrashIcon />
                      <span>Delete</span>
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </>
      )}

      {notice && (
        <p className="account-help" role="status">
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
