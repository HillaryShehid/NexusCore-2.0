import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { useDisplayName } from '../lib/auth'
import {
  ApiError,
  addBusiness,
  deleteCall,
  getCallSummary,
  listBusinesses,
  listCalls,
  listFollowUps,
  logCall,
  type Business,
  type CallOutcome,
  type CallRecord,
  type CallSummary,
  type FollowUp,
} from '../lib/api'
import PageHeaderIcon from '../components/PageHeaderIcon'
import { callsPage } from './destinations'

const OUTCOME_OPTIONS: { id: CallOutcome; label: string }[] = [
  { id: 'connected', label: 'Connected' },
  { id: 'no_answer', label: 'No answer' },
  { id: 'callback', label: 'Call back later' },
  { id: 'interested', label: 'Interested' },
  { id: 'not_interested', label: 'Not interested' },
]

const STATUS_LABELS: Record<string, string> = {
  found: 'Found',
  called: 'Called',
  follow_up: 'Follow-up',
  interested: 'Interested',
  declined: 'Declined',
}

function outcomeLabel(outcome: string): string {
  return OUTCOME_OPTIONS.find((option) => option.id === outcome)?.label ?? outcome
}

function localToday(): string {
  const now = new Date()
  const month = String(now.getMonth() + 1).padStart(2, '0')
  const day = String(now.getDate()).padStart(2, '0')
  return `${now.getFullYear()}-${month}-${day}`
}

function when(value: string | null): string {
  if (!value) return '—'
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return value
  return parsed.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function message(cause: unknown, fallback: string): string {
  return cause instanceof ApiError ? cause.message : fallback
}

function CallsPage() {
  const displayName = useDisplayName()
  const [summary, setSummary] = useState<CallSummary | null>(null)
  const [businesses, setBusinesses] = useState<Business[]>([])
  const [calls, setCalls] = useState<CallRecord[]>([])
  const [followUps, setFollowUps] = useState<FollowUp[]>([])
  const [deletingCall, setDeletingCall] = useState<number | null>(null)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)

  const [name, setName] = useState('')
  const [phone, setPhone] = useState('')
  const [category, setCategory] = useState('')
  const [addingBusiness, setAddingBusiness] = useState(false)
  const [businessError, setBusinessError] = useState<string | null>(null)
  const [businessNotice, setBusinessNotice] = useState<string | null>(null)

  const [businessId, setBusinessId] = useState('')
  const [caller, setCaller] = useState(displayName)
  const [outcome, setOutcome] = useState<CallOutcome>('connected')
  const [notes, setNotes] = useState('')
  const [followUp, setFollowUp] = useState('')
  const [loggingCall, setLoggingCall] = useState(false)
  const [callError, setCallError] = useState<string | null>(null)
  const [callNotice, setCallNotice] = useState<string | null>(null)

  const refresh = useCallback(async () => {
    try {
      const [nextSummary, nextBusinesses, nextCalls, nextFollowUps] = await Promise.all([
        getCallSummary(),
        listBusinesses(),
        listCalls(),
        listFollowUps(localToday()),
      ])
      setSummary(nextSummary)
      setBusinesses(nextBusinesses)
      setCalls(nextCalls)
      setFollowUps(nextFollowUps)
      setLoadError(null)
      setBusinessId((current) => {
        if (current && nextBusinesses.some((business) => business.id === current)) {
          return current
        }
        return nextBusinesses[0]?.id ?? ''
      })
    } catch (cause) {
      setLoadError(message(cause, 'Could not read the call records.'))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void refresh()
  }, [refresh])

  async function submitBusiness(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusinessError(null)
    setBusinessNotice(null)
    if (!name.trim()) {
      setBusinessError('Give the business a name first.')
      return
    }

    setAddingBusiness(true)
    try {
      const created = await addBusiness({
        name: name.trim(),
        phone: phone.trim() || undefined,
        category: category.trim() || undefined,
      })
      setName('')
      setPhone('')
      setCategory('')
      setBusinessNotice(`Added ${created.name}.`)
      await refresh()
    } catch (cause) {
      setBusinessError(message(cause, 'Could not add that business.'))
    } finally {
      setAddingBusiness(false)
    }
  }

  async function submitCall(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setCallError(null)
    setCallNotice(null)
    if (!businessId) {
      setCallError('Add a business first, then log a call against it.')
      return
    }
    if (!caller.trim()) {
      setCallError('Write who made the call.')
      return
    }

    setLoggingCall(true)
    try {
      const saved = await logCall({
        business_id: businessId,
        caller: caller.trim(),
        outcome,
        notes: notes.trim() || undefined,
        follow_up: followUp || undefined,
      })
      setNotes('')
      setFollowUp('')
      setCallNotice(`Saved the call with ${saved.business_name}: ${outcomeLabel(saved.outcome)}.`)
      await refresh()
    } catch (cause) {
      setCallError(message(cause, 'Could not save that call.'))
    } finally {
      setLoggingCall(false)
    }
  }

  async function removeCall(call: CallRecord) {
    setCallError(null)
    setCallNotice(null)
    setDeletingCall(call.id)
    try {
      await deleteCall(call.id)
      setCallNotice(`Removed the call with ${call.business_name}.`)
      await refresh()
    } catch (cause) {
      setCallError(message(cause, 'Could not remove that call.'))
    } finally {
      setDeletingCall(null)
    }
  }

  return (
    <section aria-labelledby="calls-title" className="section-page">
      <header className="section-hero">
        <PageHeaderIcon page={callsPage} />
        <p className="eyebrow">Operations</p>
        <div className="section-title-row">
          <h1 className="section-heading" id="calls-title">
            Calls
          </h1>
          <span className="status-pill">Live · stored in SQLite</span>
        </div>
        <p className="section-lede">
          Add a business, log the call, and the pipeline updates itself. These numbers come from
          the database, not from a mock.
        </p>
      </header>

      {loadError && (
        <p className="error-banner" role="alert">
          {loadError}
        </p>
      )}

      <section aria-label="Call summary" className="stat-row">
        <article className="stat-card">
          <p className="stat-label">Calls today</p>
          <p className="stat-value">{summary ? summary.calls_today : '—'}</p>
          <p className="stat-foot">{summary ? `${summary.total_calls} recorded in total` : 'Loading'}</p>
        </article>
        <article className="stat-card">
          <p className="stat-label">Follow-ups due</p>
          <p className="stat-value">{summary ? summary.follow_ups_due : '—'}</p>
          <p className="stat-foot">Date reached or passed</p>
        </article>
        <article className="stat-card">
          <p className="stat-label">Interested</p>
          <p className="stat-value">{summary ? summary.interested : '—'}</p>
          <p className="stat-foot">{summary ? `of ${summary.total_businesses} businesses` : 'Loading'}</p>
        </article>
        <article className="stat-card">
          <p className="stat-label">No answer today</p>
          <p className="stat-value">{summary ? summary.no_answer : '—'}</p>
          <p className="stat-foot">Try again later</p>
        </article>
      </section>

      <div className={`calls-form-wrap${loading ? ' is-loading' : ''}`}>
        {loading && <p className="empty-state calls-form-loading">Loading call records…</p>}
        <div className="dash-grid">
          <section className="panel" aria-labelledby="add-business">
            <div className="panel-head">
              <h2 className="panel-title" id="add-business">
                Add a business
              </h2>
              <span className="panel-tag">Saved immediately</span>
            </div>
            <form className="form-grid" onSubmit={submitBusiness}>
              <label className="field" htmlFor="business-name">
                <span>Business name</span>
                <input
                  id="business-name"
                  onChange={(event) => setName(event.target.value)}
                  placeholder="Maple Roofing"
                  value={name}
                />
              </label>
              <label className="field" htmlFor="business-phone">
                <span>Phone</span>
                <input
                  id="business-phone"
                  onChange={(event) => setPhone(event.target.value)}
                  placeholder="403-555-0100"
                  value={phone}
                />
              </label>
              <label className="field" htmlFor="business-category">
                <span>Category</span>
                <input
                  id="business-category"
                  onChange={(event) => setCategory(event.target.value)}
                  placeholder="Roofing"
                  value={category}
                />
              </label>
              <div className="form-actions">
                <button className="button button-primary" disabled={addingBusiness} type="submit">
                  {addingBusiness ? 'Adding…' : 'Add business'}
                </button>
              </div>
              {businessNotice && <p className="form-note">{businessNotice}</p>}
              {businessError && (
                <p className="form-note form-note-error" role="alert">
                  {businessError}
                </p>
              )}
            </form>
          </section>

          <section className="panel" aria-labelledby="log-call">
            <div className="panel-head">
              <h2 className="panel-title" id="log-call">
                Log a call
              </h2>
              <span className="panel-tag">Updates the business</span>
            </div>
            <form className="form-grid" onSubmit={submitCall}>
              <label className="field" htmlFor="call-business">
                <span>Business</span>
                <select
                  id="call-business"
                  onChange={(event) => setBusinessId(event.target.value)}
                  value={businessId}
                >
                  {businesses.length === 0 && <option value="">No businesses yet</option>}
                  {businesses.map((business) => (
                    <option key={business.id} value={business.id}>
                      {business.name}
                    </option>
                  ))}
                </select>
              </label>
              <label className="field" htmlFor="call-caller">
                <span>Caller</span>
                <input
                  id="call-caller"
                  onChange={(event) => setCaller(event.target.value)}
                  value={caller}
                />
              </label>
              <label className="field" htmlFor="call-outcome">
                <span>Outcome</span>
                <select
                  id="call-outcome"
                  onChange={(event) => setOutcome(event.target.value as CallOutcome)}
                  value={outcome}
                >
                  {OUTCOME_OPTIONS.map((option) => (
                    <option key={option.id} value={option.id}>
                      {option.label}
                    </option>
                  ))}
                </select>
              </label>
              <label className="field" htmlFor="call-follow-up">
                <span>Follow-up date</span>
                <input
                  id="call-follow-up"
                  onChange={(event) => setFollowUp(event.target.value)}
                  type="date"
                  value={followUp}
                />
              </label>
              <label className="field field-wide" htmlFor="call-notes">
                <span>Notes</span>
                <textarea
                  id="call-notes"
                  onChange={(event) => setNotes(event.target.value)}
                  placeholder="What did they say?"
                  rows={3}
                  value={notes}
                />
              </label>
              <div className="form-actions">
                <button className="button button-primary" disabled={loggingCall} type="submit">
                  {loggingCall ? 'Saving…' : 'Save call'}
                </button>
              </div>
              {callNotice && <p className="form-note">{callNotice}</p>}
              {callError && (
                <p className="form-note form-note-error" role="alert">
                  {callError}
                </p>
              )}
            </form>
          </section>
        </div>
      </div>

      <section className="panel" aria-labelledby="due-follow-ups">
        <div className="panel-head">
          <h2 className="panel-title" id="due-follow-ups">
            Follow-ups due
          </h2>
          <span className="panel-tag">{followUps.length} to call</span>
        </div>
        {followUps.length === 0 ? (
          <p className="empty-state">
            Nothing due today. A follow-up appears here on the date you set when logging a call.
          </p>
        ) : (
          <table className="data-table">
            <caption className="visually-hidden">Follow-ups due today</caption>
            <thead>
              <tr>
                <th scope="col">Business</th>
                <th scope="col">Due</th>
                <th scope="col">Caller</th>
                <th scope="col">Last outcome</th>
              </tr>
            </thead>
            <tbody>
              {followUps.map((followUp) => (
                <tr key={followUp.business_id}>
                  <th scope="row">{followUp.business_name}</th>
                  <td>{followUp.follow_up}</td>
                  <td>{followUp.caller}</td>
                  <td>{outcomeLabel(followUp.outcome)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      <section className="panel" aria-labelledby="business-list">
        <div className="panel-head">
          <h2 className="panel-title" id="business-list">
            Businesses
          </h2>
          <span className="panel-tag">{businesses.length} stored</span>
        </div>
        {businesses.length === 0 ? (
          <p className="empty-state">
            No businesses yet. Add the first one above, then log a call against it.
          </p>
        ) : (
          <table className="data-table">
            <caption className="visually-hidden">Businesses you have added</caption>
            <thead>
              <tr>
                <th scope="col">Business</th>
                <th scope="col">Phone</th>
                <th scope="col">Status</th>
                <th scope="col">Calls</th>
                <th scope="col">Last call</th>
              </tr>
            </thead>
            <tbody>
              {businesses.map((business) => (
                <tr key={business.id}>
                  <th scope="row">{business.name}</th>
                  <td>{business.phone ?? '—'}</td>
                  <td>{STATUS_LABELS[business.status] ?? business.status}</td>
                  <td>{business.call_count}</td>
                  <td>{when(business.last_call_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      <section className="panel" aria-labelledby="recent-calls">
        <div className="panel-head">
          <h2 className="panel-title" id="recent-calls">
            Recent calls
          </h2>
          <span className="panel-tag">{summary ? summary.total_calls : calls.length} recorded</span>
        </div>
        {calls.length === 0 ? (
          <p className="empty-state">
            No calls recorded yet. Every call you save appears here with its caller and outcome.
          </p>
        ) : (
          <table className="data-table">
            <caption className="visually-hidden">Recent calls</caption>
            <thead>
              <tr>
                <th scope="col">Business</th>
                <th scope="col">Caller</th>
                <th scope="col">Outcome</th>
                <th scope="col">Follow-up</th>
                <th scope="col">When</th>
                <th scope="col">Action</th>
              </tr>
            </thead>
            <tbody>
              {calls.map((call) => (
                <tr key={call.id}>
                  <th scope="row">{call.business_name}</th>
                  <td>{call.caller}</td>
                  <td>{outcomeLabel(call.outcome)}</td>
                  <td>{call.follow_up ?? '—'}</td>
                  <td>{when(call.created_at)}</td>
                  <td>
                    <button
                      aria-label={`Remove call with ${call.business_name}`}
                      className="row-action"
                      disabled={deletingCall === call.id}
                      onClick={() => void removeCall(call)}
                      type="button"
                    >
                      {deletingCall === call.id ? 'Removing…' : 'Remove'}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {summary !== null && summary.total_calls > calls.length && (
          <p className="panel-note">Showing the latest {calls.length} calls.</p>
        )}
      </section>
    </section>
  )
}

export default CallsPage
