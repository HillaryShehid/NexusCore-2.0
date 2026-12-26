import { useEffect, useState, type FormEvent } from 'react'
import { ApiError, getAdminMoney, saveAdminMoney, type AdminMoneyState } from '../lib/api'
import { amountToCents, formatUsd } from '../lib/money'

function dollarsInput(cents: number): string {
  return (Math.max(0, cents) / 100).toFixed(2)
}

/**
 * Owner card in Settings: monthly and per-job limits, this month's spend and
 * what is left, plus the last 10 jobs. Only estimates and reported usage
 * numbers are shown. No secrets, card numbers or provider bills.
 */
export default function OwnerMoneyCard() {
  const [state, setState] = useState<AdminMoneyState | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [monthlyInput, setMonthlyInput] = useState('')
  const [jobInput, setJobInput] = useState('')
  const [freeOnly, setFreeOnly] = useState(false)
  const [saving, setSaving] = useState(false)
  const [notice, setNotice] = useState<string | null>(null)

  useEffect(() => {
    let active = true
    setLoading(true)
    getAdminMoney()
      .then((next) => {
        if (!active) return
        setState(next)
        setMonthlyInput(dollarsInput(next.monthly_limit_cents))
        setJobInput(dollarsInput(next.job_limit_cents))
        setFreeOnly(next.free_only === true)
        setError(null)
      })
      .catch((caught) => {
        if (!active) return
        setError(
          caught instanceof ApiError
            ? caught.message
            : 'Money guard settings could not be read.',
        )
      })
      .finally(() => {
        if (active) setLoading(false)
      })
    return () => {
      active = false
    }
  }, [])

  async function saveLimits(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const monthly = amountToCents(monthlyInput)
    const job = amountToCents(jobInput)
    if (monthly === null || job === null) {
      setError('Enter both limits in dollars, for example 5.00 and 1.00.')
      return
    }
    if (monthly > 10000 || job > 10000) {
      setError('Keep each limit at $10,000 or less.')
      return
    }
    setError(null)
    setNotice(null)
    setSaving(true)
    try {
      const next = await saveAdminMoney({
        monthly_limit_cents: monthly,
        job_limit_cents: job,
        free_only: freeOnly,
      })
      setState(next)
      setMonthlyInput(dollarsInput(next.monthly_limit_cents))
      setJobInput(dollarsInput(next.job_limit_cents))
      setFreeOnly(next.free_only === true)
      setNotice(
        next.free_only
          ? 'Limits saved. Free-only guard is on: paid jobs are stopped before they run.'
          : 'Limits saved.',
      )
    } catch (caught) {
      setError(
        caught instanceof ApiError ? caught.message : 'Could not save the limits.',
      )
    } finally {
      setSaving(false)
    }
  }

  return (
    <section aria-labelledby="owner-money-heading" className="owner-money-card">
      <div className="owner-money-head">
        <div className="min-w-0">
          <h3 className="owner-money-title" id="owner-money-heading">
            Money guard
          </h3>
          <p className="owner-money-lede">
            Nexus estimates a job before it runs and asks first when it may cost
            more than your limit. Estimates use prices Nexus knows and message
            size. No model is called. No secrets, card numbers or provider bills
            are stored.
          </p>
        </div>
        <span className="owner-money-tag">Owner only</span>
      </div>

      {loading && <p className="owner-money-note">Loading money guard settings…</p>}

      {state && (
        <>
          <div className="owner-money-totals">
            <div className="owner-money-total">
              <span className="owner-money-total-label">Spent this month</span>
              <strong className="owner-money-total-value" data-testid="money-spent">
                {formatUsd(state.spent_cents)}
              </strong>
            </div>
            <div className="owner-money-total">
              <span className="owner-money-total-label">Left this month</span>
              <strong className="owner-money-total-value" data-testid="money-left">
                {formatUsd(state.left_cents)}
              </strong>
            </div>
            <div className="owner-money-total">
              <span className="owner-money-total-label">Month</span>
              <strong className="owner-money-total-value">{state.month}</strong>
            </div>
          </div>

          <form className="owner-money-form" onSubmit={saveLimits}>
            <label className="owner-money-field">
              <span>Monthly limit (USD)</span>
              <input
                inputMode="decimal"
                min="0"
                step="0.01"
                type="number"
                value={monthlyInput}
                onChange={(event) => setMonthlyInput(event.target.value)}
              />
            </label>
            <label className="owner-money-field">
              <span>Per-job limit (USD)</span>
              <input
                inputMode="decimal"
                min="0"
                step="0.01"
                type="number"
                value={jobInput}
                onChange={(event) => setJobInput(event.target.value)}
              />
            </label>
            <button className="owner-money-save" disabled={saving} type="submit">
              {saving ? 'Saving…' : 'Save limits'}
            </button>
          </form>

          <label className="owner-money-free-only">
            <input
              checked={freeOnly}
              onChange={(event) => {
                setFreeOnly(event.target.checked)
                setNotice(null)
              }}
              type="checkbox"
            />
            <span>
              <strong>Free-only guard</strong>
              <span>
                When on, any job estimated above $0.00 is stopped before it runs,
                even if approved. Free jobs still run. Turn this off to allow paid
                jobs with the limits above. Press Save limits to change it.
              </span>
            </span>
          </label>

          <div className="owner-money-section">
            <div className="owner-money-section-head">
              <h4 className="owner-money-subtitle">Last 10 jobs</h4>
              <span className="owner-money-help">Estimates and reported use</span>
            </div>
            {state.jobs.length === 0 ? (
              <p className="owner-money-help">
                No paid jobs this month. Free jobs never ask and never add to the
                total.
              </p>
            ) : (
              <ul className="owner-money-jobs">
                {state.jobs.map((job) => (
                  <li className="owner-money-job" key={job.id}>
                    <div className="owner-money-job-main">
                      <span className="owner-money-job-label">{job.label}</span>
                      <span className="owner-money-job-meta">
                        {job.service || job.kind} · {job.day}
                      </span>
                      {job.failed && (
                        <span className="owner-money-job-failed">
                          Failed, so this job cost nothing.
                        </span>
                      )}
                    </div>
                    <span className="owner-money-job-cost">
                      {job.failed ? '$0.00' : formatUsd(job.cost_cents)}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </>
      )}

      {notice && (
        <p className="owner-money-note" role="status">
          {notice}
        </p>
      )}
      {error && (
        <p className="owner-money-error" role="alert">
          {error}
        </p>
      )}
    </section>
  )
}
