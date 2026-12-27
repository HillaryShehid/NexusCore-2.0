import { useCallback, useEffect, useState, type FormEvent } from 'react'
import {
  ApiError,
  getBestSelfGoal,
  getBestSelfMode,
  listBestSelfGoals,
  resumeBestSelfGoal,
  setBestSelfMode,
  startBestSelfGoal,
  type BestSelfGoal,
} from '../lib/api'

function message(cause: unknown, fallback: string): string {
  return cause instanceof ApiError ? cause.message : fallback
}

function statusClass(status: string): string {
  if (status === 'done') return 'border-teal/35 bg-teal/10 text-teal-200'
  if (status === 'needs_approval') return 'border-amber-400/35 bg-amber-400/10 text-amber-200'
  if (status === 'failed') return 'border-rose-400/35 bg-rose-400/10 text-rose-200'
  if (status === 'running') return 'border-sky-400/35 bg-sky-400/10 text-sky-200'
  return 'border-line bg-white/[0.03] text-slate-300'
}

function statusLabel(status: string): string {
  if (status === 'needs_approval') return 'Needs your OK'
  if (status === 'done') return 'Done'
  if (status === 'failed') return 'Blocked'
  if (status === 'running') return 'Working'
  return 'Queued'
}

function roleLabel(role: string): string {
  if (role === 'researcher') return 'Researcher'
  if (role === 'decider') return 'Decider'
  if (role === 'executor') return 'Executor'
  if (role === 'check') return 'Check'
  return role
}

function BestSelfPanel() {
  const [enabled, setEnabled] = useState(false)
  const [modeBusy, setModeBusy] = useState(false)
  const [modeError, setModeError] = useState<string | null>(null)
  const [goals, setGoals] = useState<BestSelfGoal[]>([])
  const [loading, setLoading] = useState(true)
  const [goalText, setGoalText] = useState('')
  const [starting, setStarting] = useState(false)
  const [resumingId, setResumingId] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  const refreshGoals = useCallback(async () => {
    try {
      const listed = await listBestSelfGoals()
      setGoals(Array.isArray(listed.items) ? listed.items : [])
      setError(null)
    } catch (cause) {
      setError(message(cause, 'Could not load Best Self goals.'))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    let cancelled = false
    getBestSelfMode()
      .then((mode) => {
        if (!cancelled) setEnabled(Boolean(mode.enabled))
      })
      .catch((cause) => {
        if (!cancelled) setModeError(message(cause, 'Could not read Best Self mode.'))
      })
    void refreshGoals()
    return () => {
      cancelled = true
    }
  }, [refreshGoals])

  const active = goals.some((goal) => goal.status === 'queued' || goal.status === 'running')

  useEffect(() => {
    if (!active) return
    const timer = window.setInterval(() => {
      listBestSelfGoals()
        .then((listed) => {
          setGoals(Array.isArray(listed.items) ? listed.items : [])
          const stillActive = listed.items.some(
            (goal) => goal.status === 'queued' || goal.status === 'running',
          )
          if (!stillActive) {
            // One detail read per finished goal fills in steps and the decision record.
            void Promise.all(listed.items.slice(0, 5).map((goal) => getBestSelfGoal(goal.id)))
              .then((details) => setGoals(details))
              .catch(() => {
                // The list already shows the final status.
              })
          }
        })
        .catch(() => {
          // Keep the last good list while the backend wakes up.
        })
    }, 1800)
    return () => window.clearInterval(timer)
  }, [active])

  async function toggleMode() {
    setModeBusy(true)
    setModeError(null)
    try {
      const next = await setBestSelfMode(!enabled)
      setEnabled(Boolean(next.enabled))
    } catch (cause) {
      setModeError(message(cause, 'Could not change Best Self mode.'))
    } finally {
      setModeBusy(false)
    }
  }

  async function submitGoal(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError(null)
    setNotice(null)
    const goal = goalText.trim()
    if (goal.length < 3) {
      setError('Write the goal first.')
      return
    }
    setStarting(true)
    try {
      const created = await startBestSelfGoal({ goal })
      setGoalText('')
      setNotice(`Started: ${created.title}. It runs in the background and notifies you when done or blocked.`)
      await refreshGoals()
    } catch (cause) {
      setError(message(cause, 'Could not start that goal.'))
    } finally {
      setStarting(false)
    }
  }

  async function resume(goal: BestSelfGoal) {
    setResumingId(goal.id)
    setError(null)
    setNotice(null)
    try {
      const next = await resumeBestSelfGoal(goal.id)
      setNotice(`Resumed: ${next.title}.`)
      await refreshGoals()
    } catch (cause) {
      setError(message(cause, 'Could not resume that goal.'))
    } finally {
      setResumingId(null)
    }
  }

  const enabledClass = enabled
    ? 'border-teal/40 bg-teal/15 text-teal-100 shadow-[0_0_18px_rgba(45,212,191,0.18)]'
    : 'border-line bg-white/[0.02] text-slate-400'

  return (
    <section className="panel" aria-labelledby="best-self-title">
      <div className="panel-head">
        <div>
          <h2 className="panel-title" id="best-self-title">
            Best Self
          </h2>
          <p className="mt-1 text-xs text-slate-400">
            Nexus answers and plans as your best self from your real profile, memories and
            lessons. One goal runs Researcher → Decider → Executor → Check in the background.
            Risky actions wait as pending approvals, and the run continues on the safe steps.
          </p>
        </div>
        <button
          aria-pressed={enabled}
          className={`rounded-full border px-3 py-1.5 text-[11px] font-semibold transition ${enabledClass}`}
          disabled={modeBusy}
          onClick={() => void toggleMode()}
          type="button"
        >
          {enabled ? 'Best Self on' : 'Best Self off'}
        </button>
      </div>
      {modeError && (
        <p className="form-note form-note-error" role="alert">
          {modeError}
        </p>
      )}

      <form className="form-grid" onSubmit={submitGoal}>
        <label className="field field-wide" htmlFor="best-self-goal">
          <span>Goal for your best self</span>
          <textarea
            id="best-self-goal"
            maxLength={4000}
            onChange={(event) => setGoalText(event.target.value)}
            placeholder="Build a one-page site for a local bakery and draft the email to the owner."
            rows={3}
            value={goalText}
          />
        </label>
        <div className="form-actions">
          <button
            className="button button-primary"
            disabled={starting || goalText.trim().length < 3}
            type="submit"
          >
            {starting ? 'Starting…' : 'Go'}
          </button>
          <button
            className="button button-quiet"
            disabled={loading}
            onClick={() => void refreshGoals()}
            type="button"
          >
            Refresh
          </button>
        </div>
        {notice && <p className="form-note">{notice}</p>}
        {error && (
          <p className="form-note form-note-error" role="alert">
            {error}
          </p>
        )}
      </form>

      <div className="mt-4 space-y-3">
        {loading ? (
          <p className="empty-state">Loading Best Self goals…</p>
        ) : goals.length === 0 ? (
          <p className="empty-state">
            No Best Self goals yet. Type one goal and press Go. You do not need to check in.
          </p>
        ) : (
          goals.map((goal) => {
            const decision = goal.decision ?? goal.decisions?.[goal.decisions.length - 1] ?? null
            const running = goal.status === 'queued' || goal.status === 'running'
            const waiting = (goal.approval_ids?.length ?? 0) > 0
            return (
              <article
                className="rounded-2xl border border-teal/15 bg-white/[0.02] p-4"
                key={goal.id}
              >
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div>
                    <h3 className="text-sm font-semibold text-slate-100">{goal.title}</h3>
                    <p className="mt-1 text-xs leading-relaxed text-slate-400">{goal.goal}</p>
                  </div>
                  <span
                    className={`rounded-full border px-2.5 py-1 text-[10px] font-semibold uppercase tracking-[0.12em] ${statusClass(goal.status)}`}
                  >
                    {statusLabel(goal.status)}
                  </span>
                </div>

                {decision && (
                  <div className="mt-3 rounded-xl border border-teal/15 bg-teal/[0.05] px-3 py-2">
                    <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-teal/70">
                      Decision record
                    </p>
                    <p className="mt-1 text-xs font-medium text-slate-100">{decision.decision}</p>
                    {decision.reasoning && (
                      <p className="mt-1 text-xs text-slate-400">{decision.reasoning}</p>
                    )}
                  </div>
                )}

                {goal.steps?.length > 0 && (
                  <ol className="mt-3 space-y-1.5">
                    {goal.steps.map((step) => (
                      <li
                        className="flex flex-wrap items-baseline gap-x-2 gap-y-1 text-xs"
                        key={step.id}
                      >
                        <span className="w-20 shrink-0 font-semibold text-slate-300">
                          {roleLabel(step.role)}
                          {step.attempt && step.attempt > 1 ? ` #${step.attempt}` : ''}
                        </span>
                        <span className="text-slate-500">{step.status.replace('_', ' ')}</span>
                        <span className="min-w-0 flex-1 text-slate-300">
                          {step.summary || step.title || ''}
                        </span>
                        {step.error && (
                          <span className="w-full pl-[5.5rem] text-[11px] text-rose-300">
                            {step.error}
                          </span>
                        )}
                      </li>
                    ))}
                  </ol>
                )}

                {goal.outcome && (
                  <p className="mt-3 text-xs leading-relaxed text-slate-300">{goal.outcome}</p>
                )}
                {goal.error && (
                  <p className="mt-2 text-xs text-rose-300" role="alert">
                    {goal.error}
                  </p>
                )}
                {waiting && (
                  <p className="mt-2 text-[11px] text-amber-200/90">
                    {goal.approval_ids.length} approval
                    {goal.approval_ids.length === 1 ? '' : 's'} pending in your inbox. The run
                    did all safe steps and keeps the rest waiting.
                  </p>
                )}

                {!running && (
                  <div className="mt-3">
                    <button
                      className="button button-quiet"
                      disabled={resumingId === goal.id}
                      onClick={() => void resume(goal)}
                      type="button"
                    >
                      {resumingId === goal.id
                        ? 'Resuming…'
                        : goal.status === 'needs_approval'
                          ? 'Check approvals again'
                          : 'Resume run'}
                    </button>
                  </div>
                )}
              </article>
            )
          })
        )}
      </div>
    </section>
  )
}

export default BestSelfPanel
