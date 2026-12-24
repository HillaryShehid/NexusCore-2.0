import { useCallback, useEffect, useState } from 'react'
import {
  ApiError,
  approveImprovementProposal,
  getImprovementProposal,
  getImprovementSettings,
  listImprovementProposals,
  rejectImprovementProposal,
  revertImprovementProposal,
  saveImprovementSettings,
  type ImprovementProposal,
  type ImprovementTrial,
} from '../lib/api'
import '../styles/39-jobs.css'

function message(cause: unknown, fallback: string): string {
  return cause instanceof ApiError ? cause.message : fallback
}

function isMissingRoute(cause: unknown): boolean {
  return (
    cause instanceof ApiError &&
    (cause.code === 'not_found' || /not found/i.test(cause.message))
  )
}

function when(iso?: string | null): string {
  if (!iso) return 'Not yet'
  const value = new Date(iso)
  if (Number.isNaN(value.getTime())) return iso
  return value.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function percent(value: unknown): string {
  const number = Number(value)
  if (!Number.isFinite(number)) return '0%'
  return `${Math.round(number * 100)}%`
}

function pretty(value: Record<string, unknown>): string {
  try {
    return JSON.stringify(value ?? {}, null, 2)
  } catch {
    return String(value)
  }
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

function CheckIcon() {
  return (
    <svg aria-hidden="true" fill="none" height="15" viewBox="0 0 24 24" width="15">
      <path
        d="M5 12.5l4.5 4.5L19 7"
        stroke="currentColor"
        strokeLinecap="round"
        strokeLinejoin="round"
        strokeWidth="2"
      />
    </svg>
  )
}

function XIcon() {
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

function UndoIcon() {
  return (
    <svg aria-hidden="true" fill="none" height="15" viewBox="0 0 24 24" width="15">
      <path
        d="M9 7L4 12l5 5M4 12h9a6 6 0 0 1 6 6"
        stroke="currentColor"
        strokeLinecap="round"
        strokeLinejoin="round"
        strokeWidth="2"
      />
    </svg>
  )
}

function ShieldIcon() {
  return (
    <svg aria-hidden="true" fill="none" height="14" viewBox="0 0 24 24" width="14">
      <path
        d="M12 3l7 3v6c0 4.2-2.8 7.4-7 9-4.2-1.6-7-4.8-7-9V6l7-3zM9 12l2 2 4-4"
        stroke="currentColor"
        strokeLinecap="round"
        strokeLinejoin="round"
        strokeWidth="1.8"
      />
    </svg>
  )
}

function PowerIcon() {
  return (
    <svg aria-hidden="true" fill="none" height="15" viewBox="0 0 24 24" width="15">
      <path
        d="M12 3v8M7.2 6.2a8 8 0 1 0 9.6 0"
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

function TrialBlock({ trial }: { trial: ImprovementTrial }) {
  const result = trial.result ?? {}
  const baselineRate = trial.baseline?.success_rate
  return (
    <div className="improve-trial">
      <p className="improve-progress" role="status">
        Trial progress: {trial.progress}
        {trial.observed_sample > 0
          ? ` · ${trial.observed_successes} worked, ${trial.observed_failures} did not`
          : ''}
      </p>
      <div
        aria-label={`Trial progress for ${trial.id}`}
        aria-valuemax={trial.minimum_sample}
        aria-valuemin={0}
        aria-valuenow={Math.min(trial.observed_sample, trial.minimum_sample)}
        className="improve-bar"
        role="progressbar"
      >
        <span
          className="improve-bar-fill"
          style={{
            width: `${Math.min(
              100,
              Math.round(
                (Math.min(trial.observed_sample, trial.minimum_sample) /
                  Math.max(1, trial.minimum_sample)) *
                  100,
              ),
            )}%`,
          }}
        />
      </div>
      <p className="improve-trial-meta">
        Baseline: {percent(baselineRate)} from {Number(trial.baseline?.sample ?? 0)}{' '}
        earlier {Number(trial.baseline?.sample ?? 0) === 1 ? 'run' : 'runs'} · Target:{' '}
        {percent(trial.target_value)} · Now: {trial.observed_metric == null
          ? 'no runs yet'
          : percent(trial.observed_metric)}
        {trial.approved ? ' · Approved by you' : ''}
      </p>
      {result.reason && <p className="improve-trial-meta">{String(result.reason)}</p>}
      <p className="improve-trial-meta">
        {trial.status === 'kept'
          ? `Kept ${when(trial.kept_at ?? trial.evaluated_at)}`
          : trial.status === 'reverted'
            ? `Reverted automatically ${when(trial.reverted_at ?? trial.evaluated_at)}`
            : trial.status === 'running'
              ? 'Watching real runs now.'
              : trial.status}
      </p>
    </div>
  )
}

/** Owner view of the self-improvement loop: proposals, trials and exact reverts. */
export default function SelfImprovementPanel() {
  const [items, setItems] = useState<ImprovementProposal[] | null>(null)
  const [enabled, setEnabled] = useState(true)
  const [waiting, setWaiting] = useState(0)
  const [expanded, setExpanded] = useState<string | null>(null)
  const [details, setDetails] = useState<Record<string, ImprovementProposal>>({})
  const [busy, setBusy] = useState<string | null>(null)
  const [toggling, setToggling] = useState(false)
  const [unavailable, setUnavailable] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  const load = useCallback(async () => {
    try {
      const [listed, settings] = await Promise.all([
        listImprovementProposals({ limit: 50 }),
        getImprovementSettings(),
      ])
      setItems(listed.items)
      setWaiting(Number(listed.waiting_for_owner ?? 0))
      setEnabled(Boolean(settings.enabled ?? listed.settings?.enabled ?? true))
      setUnavailable(false)
      setError(null)
    } catch (cause) {
      if (isMissingRoute(cause)) {
        // An older backend does not have these routes yet. Hide cleanly.
        setUnavailable(true)
        setItems(null)
        setError(null)
      } else {
        setError(message(cause, 'Could not read self-improvement proposals.'))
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

  function replace(updated: ImprovementProposal) {
    setItems((current) =>
      current
        ? current.map((item) => (item.id === updated.id ? updated : item))
        : current,
    )
    setDetails((current) => ({ ...current, [updated.id]: updated }))
    setWaiting((current) => {
      const wasWaiting = Boolean(
        items?.find((item) => item.id === updated.id)?.waiting_for_owner,
      )
      if (wasWaiting && !updated.waiting_for_owner) return Math.max(0, current - 1)
      if (!wasWaiting && updated.waiting_for_owner) return current + 1
      return current
    })
  }

  async function toggleRun(proposal: ImprovementProposal) {
    if (expanded === proposal.id) {
      setExpanded(null)
      return
    }
    setExpanded(proposal.id)
    if (details[proposal.id]) return
    try {
      const detail = await getImprovementProposal(proposal.id)
      setDetails((current) => ({ ...current, [proposal.id]: detail }))
    } catch (cause) {
      if (isMissingRoute(cause)) {
        setUnavailable(true)
      } else {
        setError(message(cause, 'Could not read this proposal.'))
      }
    }
  }

  async function act(
    proposal: ImprovementProposal,
    action: 'approve' | 'reject' | 'revert',
  ) {
    if (busy) return
    setBusy(proposal.id)
    setError(null)
    setNotice(null)
    try {
      const updated =
        action === 'approve'
          ? await approveImprovementProposal(proposal.id)
          : action === 'reject'
            ? await rejectImprovementProposal(proposal.id)
            : await revertImprovementProposal(proposal.id)
      replace(updated)
      setNotice(
        action === 'approve'
          ? 'Approved. The change starts a small trial so real runs can prove it.'
          : action === 'reject'
            ? 'Rejected. Nothing changed.'
            : 'Reverted. The exact earlier state is back and the revert is in the run log.',
      )
    } catch (cause) {
      if (isMissingRoute(cause)) {
        setUnavailable(true)
      } else {
        setError(message(cause, 'Could not change that proposal.'))
      }
    } finally {
      setBusy(null)
    }
  }

  async function toggleLoop() {
    if (toggling) return
    setToggling(true)
    setError(null)
    setNotice(null)
    try {
      const saved = await saveImprovementSettings(!enabled)
      setEnabled(Boolean(saved.enabled))
      setNotice(
        saved.enabled
          ? 'Self-improvement is on. Nexus can propose and trial small safe changes.'
          : 'Self-improvement is off. No new proposals or trials run.',
      )
    } catch (cause) {
      if (isMissingRoute(cause)) {
        setUnavailable(true)
      } else {
        setError(message(cause, 'Could not change the self-improvement setting.'))
      }
    } finally {
      setToggling(false)
    }
  }

  if (unavailable) return null

  return (
    <section
      aria-labelledby="self-improvement-title"
      className="panel improve-panel"
      id="self-improvement"
    >
      <div className="panel-head jobs-head">
        <div>
          <h2 className="panel-title" id="self-improvement-title">
            Self-improvement
          </h2>
          <p className="panel-note">
            Nexus spots repeated failures, tries one small change on the next few
            real runs, and keeps it only when the target is proven. Core settings,
            keys, security, spending limits, published sites and its core prompt
            never change without your OK. Every kept change keeps its exact
            before and after values so you can revert it.
          </p>
        </div>
        <div className="jobs-head-actions">
          {items && <span className="panel-tag">{items.length} proposals</span>}
          <button
            aria-checked={enabled}
            aria-label="Self-improvement loop"
            className={`improve-toggle${enabled ? ' is-on' : ''}`}
            disabled={toggling}
            onClick={() => void toggleLoop()}
            role="switch"
            type="button"
          >
            <PowerIcon />
            <span>{enabled ? 'Loop on' : 'Loop off'}</span>
          </button>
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

      {waiting > 0 && (
        <div className="improve-waiting" role="status">
          <ShieldIcon />
          <div>
            <strong>
              Waiting for your OK: {waiting}{' '}
              {waiting === 1 ? 'change needs' : 'changes need'} your approval.
            </strong>
            <p>
              These touch a core or risky area. They will not run until you
              approve them. Rejecting leaves everything as it is.
            </p>
          </div>
        </div>
      )}

      {!enabled && (
        <p className="improve-off-note" role="status">
          The loop is off. Nexus will not make new proposals or move trials
          forward until you turn it back on.
        </p>
      )}

      {!items && !error && (
        <p className="empty-state">Reading self-improvement proposals…</p>
      )}

      {items && items.length === 0 && (
        <p className="empty-state">
          No proposals yet. Nexus reads the run log and proposes a change when it
          sees the same failure repeat.
        </p>
      )}

      {items && items.length > 0 && (
        <ul aria-label="Self-improvement proposals" className="improve-list">
          {items.map((proposal) => {
            const open = expanded === proposal.id
            const detail = details[proposal.id] ?? proposal
            const trial = detail.trial
            const isWaiting = proposal.waiting_for_owner
            return (
              <li
                className={`improve-row is-${proposal.status}${isWaiting ? ' is-waiting' : ''}`}
                key={proposal.id}
              >
                <div className="improve-row-top">
                  <span className={`improve-status is-${proposal.status}`}>
                    {proposal.status_label || proposal.status}
                  </span>
                  <span className="improve-kind">
                    {proposal.kind_label || proposal.job_kind}
                  </span>
                  {proposal.core_change && (
                    <span className="improve-core">
                      <ShieldIcon />
                      Core change
                    </span>
                  )}
                  <span className={`improve-risk is-${proposal.risk_level}`}>
                    {proposal.risk_level} risk
                  </span>
                </div>
                <h3 className="improve-title">{proposal.title}</h3>
                <p className="improve-change">{proposal.what_changes}</p>
                {isWaiting && (
                  <p className="improve-waiting-line">
                    <strong>Waiting for your OK.</strong> This cannot run until
                    you approve it.
                  </p>
                )}
                <p className="improve-why">
                  <strong>Why:</strong> {proposal.why}
                </p>
                {proposal.account_label && (
                  <p className="improve-meta">
                    Account: {proposal.account_label}
                    {proposal.evidence?.run_ids?.length
                      ? ` · ${proposal.evidence.run_ids.length} linked runs`
                      : ''}
                    {proposal.evidence?.lessons?.length
                      ? ` · ${proposal.evidence.lessons.length} ${
                          proposal.evidence.lessons.length === 1 ? 'lesson' : 'lessons'
                        }`
                      : ''}
                  </p>
                )}
                <p className="improve-target">
                  <strong>Measurable target:</strong>{' '}
                  {proposal.target.description} Keeps only after at least{' '}
                  {proposal.target.minimum_sample} real runs, never a single lucky
                  run.
                </p>
                {trial ? (
                  <TrialBlock trial={trial} />
                ) : isWaiting ? (
                  <p className="improve-progress">
                    Trial progress: not started. It starts only after you approve.
                  </p>
                ) : (
                  <p className="improve-progress">
                    Trial progress: not started yet.
                  </p>
                )}
                <div className="improve-actions">
                  {proposal.can_approve && (
                    <button
                      aria-label={`Approve ${proposal.title}`}
                      className="button improve-approve"
                      disabled={busy === proposal.id}
                      onClick={() => void act(proposal, 'approve')}
                      type="button"
                    >
                      <CheckIcon />
                      <span>Approve</span>
                    </button>
                  )}
                  {proposal.can_reject && (
                    <button
                      aria-label={`Reject ${proposal.title}`}
                      className="button button-quiet jobs-small-button"
                      disabled={busy === proposal.id}
                      onClick={() => void act(proposal, 'reject')}
                      type="button"
                    >
                      <XIcon />
                      <span>Reject</span>
                    </button>
                  )}
                  {proposal.can_revert && (
                    <button
                      aria-label={`Revert ${proposal.title}`}
                      className="button button-quiet jobs-small-button improve-revert"
                      disabled={busy === proposal.id}
                      onClick={() => void act(proposal, 'revert')}
                      type="button"
                    >
                      <UndoIcon />
                      <span>Revert</span>
                    </button>
                  )}
                  <button
                    aria-expanded={open}
                    aria-label={`${open ? 'Hide' : 'Show'} exact change for ${proposal.title}`}
                    className="button button-quiet jobs-small-button"
                    onClick={() => void toggleRun(proposal)}
                    type="button"
                  >
                    <ChevronIcon open={open} />
                    <span>{open ? 'Hide exact change' : 'Show exact change'}</span>
                  </button>
                </div>
                {open && (
                  <div className="improve-detail">
                    <div className="improve-diff">
                      <h4>Before</h4>
                      <pre>{pretty(detail.before)}</pre>
                    </div>
                    <div className="improve-diff">
                      <h4>After</h4>
                      <pre>{pretty(detail.after)}</pre>
                    </div>
                    {detail.trials.length > 0 && (
                      <div className="improve-detail-trials">
                        <h4>Trial results</h4>
                        {detail.trials.map((row) => (
                          <TrialBlock key={row.id} trial={row} />
                        ))}
                      </div>
                    )}
                  </div>
                )}
              </li>
            )
          })}
        </ul>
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
