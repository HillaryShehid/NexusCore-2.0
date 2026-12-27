import { useCallback, useEffect, useState, type FormEvent } from 'react'
import {
  ApiError,
  approveFixProposal,
  getControlRoom,
  rejectFixProposal,
  requestRollback,
  type ControlRoom,
} from '../lib/api'
import PageHeaderIcon from '../components/PageHeaderIcon'
import { controlRoomPage } from './destinations'

function money(cents: number, currency = 'USD'): string {
  try {
    return new Intl.NumberFormat(undefined, { style: 'currency', currency }).format(cents / 100)
  } catch {
    return `${(cents / 100).toFixed(2)} ${currency}`
  }
}

function when(value: string | null | undefined): string {
  if (!value) return 'never'
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return value
  return parsed.toLocaleString(undefined, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' })
}

function message(cause: unknown, fallback: string): string {
  return cause instanceof ApiError ? cause.message : fallback
}

function statusClass(value: string): string {
  if (value === 'ok' || value === 'up' || value === 'approved' || value === 'done') {
    return 'border-teal/35 bg-teal/10 text-teal-200'
  }
  if (value === 'down' || value === 'degraded' || value === 'failed' || value === 'rejected') {
    return 'border-rose-400/35 bg-rose-400/10 text-rose-200'
  }
  return 'border-amber-400/35 bg-amber-400/10 text-amber-200'
}

function ControlRoomPage() {
  const [room, setRoom] = useState<ControlRoom | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [target, setTarget] = useState<'worker' | 'railway'>('worker')
  const [version, setVersion] = useState('')
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)

  const refresh = useCallback(async () => {
    setLoading(true)
    try {
      setRoom(await getControlRoom())
      setError(null)
    } catch (cause) {
      setError(message(cause, 'Could not load the morning control room.'))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void refresh()
  }, [refresh])

  async function submitRollback(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    setNotice(null)
    try {
      const created = await requestRollback({
        target,
        version: version.trim(),
        reason: reason.trim() || `${target} deploy failed.`,
      })
      setVersion('')
      setReason('')
      setNotice(`Rollback request created as ${created.proposal.id}. It waits for your approval. Nothing ran yet.`)
      await refresh()
    } catch (cause) {
      setError(message(cause, 'Could not create the rollback request.'))
    } finally {
      setBusy(false)
    }
  }

  async function decide(proposalId: string, action: 'approve' | 'reject') {
    setBusy(true)
    setError(null)
    setNotice(null)
    try {
      if (action === 'approve') {
        await approveFixProposal(proposalId, 'Owner approved the rollback steps in the control room.')
        setNotice('Rollback approved. Follow the listed manual steps; nothing deploys by itself.')
      } else {
        await rejectFixProposal(proposalId, 'Owner rejected the rollback request.')
        setNotice('Rollback request rejected.')
      }
      await refresh()
    } catch (cause) {
      setError(message(cause, 'Could not save that decision.'))
    } finally {
      setBusy(false)
    }
  }

  const swarmReport = room?.swarm.report as
    | { report_date?: string; summary?: string; created_at?: string; [key: string]: unknown }
    | null
    | undefined

  return (
    <section aria-labelledby="control-room-title" className="section-page">
      <header className="section-hero">
        <PageHeaderIcon page={controlRoomPage} />
        <p className="eyebrow">Owner · Morning</p>
        <div className="section-title-row">
          <h1 className="section-heading" id="control-room-title">
            Morning control room
          </h1>
          <span className="status-pill">{room ? `As of ${when(room.generated_at)}` : 'Loading'}</span>
        </div>
        <p className="section-lede">
          One page for today: real revenue, site health, backend health and the swarm morning
          report. Anything that is not connected says so plainly.
        </p>
      </header>

      {error && (
        <p className="error-banner" role="alert">
          {error}
        </p>
      )}
      {notice && <p className="form-note mb-3">{notice}</p>}
      <div className="mb-4 flex flex-wrap gap-2">
        <button className="button button-quiet" disabled={loading} onClick={() => void refresh()} type="button">
          {loading ? 'Refreshing…' : 'Refresh numbers'}
        </button>
      </div>

      {room && (
        <>
          <div className="grid gap-4 lg:grid-cols-3">
            <article className="panel" aria-labelledby="room-revenue-title">
              <div className="panel-head">
                <h2 className="panel-title" id="room-revenue-title">
                  Revenue today
                </h2>
                <span className="panel-tag">{room.date}</span>
              </div>
              <p className="text-3xl font-semibold text-slate-50">
                {money(room.revenue.ledger_revenue_cents)}
              </p>
              <p className="mt-1 text-xs text-slate-400">
                From {room.revenue.ledger_entries} ledger revenue entry(ies) dated today (UTC).
              </p>
              {room.revenue.payments_in.length > 0 && (
                <p className="mt-2 text-xs text-slate-300">
                  Payments in today:{' '}
                  {room.revenue.payments_in.map((item) => money(item.amount_cents, item.currency)).join(', ')}
                </p>
              )}
              {room.revenue.error && <p className="mt-2 text-xs text-rose-300">{room.revenue.error}</p>}
            </article>

            <article className="panel" aria-labelledby="room-visitors-title">
              <div className="panel-head">
                <h2 className="panel-title" id="room-visitors-title">
                  Visitors today
                </h2>
                <span className={`rounded-full border px-2 py-0.5 text-[10px] ${statusClass('not_checked')}`}>
                  not connected
                </span>
              </div>
              <p className="text-3xl font-semibold text-slate-500">—</p>
              <p className="mt-2 text-xs leading-relaxed text-slate-400">{room.visitors.note}</p>
            </article>

            <article className="panel" aria-labelledby="room-backend-title">
              <div className="panel-head">
                <h2 className="panel-title" id="room-backend-title">
                  Backend health
                </h2>
                <span className={`rounded-full border px-2 py-0.5 text-[10px] ${statusClass(room.backend.status)}`}>
                  {room.backend.status}
                </span>
              </div>
              <p className="text-xs text-slate-300">
                Database: {room.backend.database.backend ?? 'unknown'} ·{' '}
                {room.backend.database.connected ? 'connected' : 'not connected'}
              </p>
              <p className="mt-1 text-xs text-slate-400">
                Build: <code>{room.backend.build ?? 'unknown'}</code>
              </p>
              <p className="mt-1 text-xs text-slate-400">Routes: {room.backend.route_count}</p>
              {room.backend.error && <p className="mt-2 text-xs text-rose-300">{room.backend.error}</p>}
            </article>
          </div>

          <div className="mt-4 grid gap-4 lg:grid-cols-2">
            <article className="panel" aria-labelledby="room-sites-title">
              <div className="panel-head">
                <h2 className="panel-title" id="room-sites-title">
                  Site health
                </h2>
                <span className="panel-tag">
                  {room.sites.up} up · {room.sites.down} down · {room.sites.not_checked} unchecked
                </span>
              </div>
              {room.sites.error && <p className="mb-2 text-xs text-rose-300">{room.sites.error}</p>}
              {room.sites.items.length === 0 ? (
                <p className="empty-state">No checked sites yet. Add sites in Websites to track their health.</p>
              ) : (
                <ul className="space-y-2">
                  {room.sites.items.map((site) => (
                    <li
                      className="flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-white/10 bg-white/[0.02] p-3"
                      key={site.id}
                    >
                      <div className="min-w-0">
                        <p className="truncate text-xs font-semibold text-slate-100">{site.name}</p>
                        <p className="truncate text-[11px] text-slate-500">{site.url}</p>
                        <p className="text-[11px] text-slate-500">Checked {when(site.last_checked_at)}</p>
                      </div>
                      <span className={`rounded-full border px-2 py-0.5 text-[10px] ${statusClass(site.status)}`}>
                        {site.status}
                        {site.status_code ? ` · ${site.status_code}` : ''}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </article>

            <article className="panel" aria-labelledby="room-swarm-title">
              <div className="panel-head">
                <h2 className="panel-title" id="room-swarm-title">
                  Swarm morning report
                </h2>
                <span className="panel-tag">{swarmReport ? swarmReport.report_date || 'latest' : 'none yet'}</span>
              </div>
              {room.swarm.error && <p className="mb-2 text-xs text-rose-300">{room.swarm.error}</p>}
              {swarmReport ? (
                <div className="space-y-2 text-xs leading-relaxed text-slate-300">
                  <p className="whitespace-pre-wrap">{swarmReport.summary || 'The report has no summary text.'}</p>
                  <p className="text-[11px] text-slate-500">
                    {swarmReport.created_at ? `Saved ${when(String(swarmReport.created_at))}` : ''}
                  </p>
                </div>
              ) : (
                <p className="empty-state">
                  No swarm morning report has been saved yet. Run a sweep in the Swarm panel; it will
                  appear here when a real report exists.
                </p>
              )}
            </article>
          </div>

          <article className="panel mt-4" aria-labelledby="room-rollback-title">
            <div className="panel-head">
              <h2 className="panel-title" id="room-rollback-title">
                Deploy rollback (waits for your OK)
              </h2>
              <span className="panel-tag">No auto rollback</span>
            </div>
            <p className="mb-3 text-xs leading-relaxed text-slate-400">{room.rollback_note}</p>
            <form className="form-grid" onSubmit={submitRollback}>
              <div className="grid gap-3 sm:grid-cols-[160px_1fr]">
                <label className="field" htmlFor="rollback-target">
                  <span>Failed deploy</span>
                  <select
                    id="rollback-target"
                    onChange={(event) => setTarget(event.target.value as 'worker' | 'railway')}
                    value={target}
                  >
                    <option value="worker">Cloudflare Worker</option>
                    <option value="railway">Railway backend</option>
                  </select>
                </label>
                <label className="field" htmlFor="rollback-version">
                  <span>Last good version or deployment id (optional)</span>
                  <input
                    id="rollback-version"
                    onChange={(event) => setVersion(event.target.value)}
                    placeholder={target === 'worker' ? 'Worker version id' : 'Railway deployment id'}
                    value={version}
                  />
                </label>
              </div>
              <label className="field" htmlFor="rollback-reason">
                <span>What failed?</span>
                <input
                  id="rollback-reason"
                  onChange={(event) => setReason(event.target.value)}
                  placeholder="New Worker build shows a blank page."
                  value={reason}
                />
              </label>
              <div className="form-actions">
                <button className="button button-primary" disabled={busy} type="submit">
                  {busy ? 'Saving…' : 'Request rollback'}
                </button>
              </div>
              <p className="form-note">
                This only creates a pending request. Approve it below to record your OK, then run
                the listed steps. Cloudflare and Railway tokens are not stored on this server.
              </p>
            </form>

            {room.rollback_proposals.length > 0 && (
              <ul className="mt-4 space-y-2">
                {room.rollback_proposals.map((proposal) => (
                  <li className="rounded-2xl border border-white/10 bg-white/[0.02] p-3" key={proposal.id}>
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <p className="text-xs font-semibold text-slate-100">{proposal.title}</p>
                      <span className={`rounded-full border px-2 py-0.5 text-[10px] ${statusClass(proposal.status)}`}>
                        {proposal.status}
                      </span>
                    </div>
                    <p className="mt-1 text-[11px] text-slate-400">{proposal.reason}</p>
                    <pre className="mt-2 whitespace-pre-wrap rounded-xl border border-white/10 bg-black/25 p-2.5 text-[11px] leading-relaxed text-slate-300">
                      {proposal.exact_change}
                    </pre>
                    <p className="mt-1 text-[11px] text-slate-500">
                      Requested {when(proposal.created_at)}
                      {proposal.decided_at ? ` · decided ${when(proposal.decided_at)}` : ''}
                    </p>
                    {proposal.status === 'pending' && (
                      <div className="mt-2 flex flex-wrap gap-2">
                        <button
                          className="button button-primary"
                          disabled={busy}
                          onClick={() => void decide(proposal.id, 'approve')}
                          type="button"
                        >
                          Approve rollback
                        </button>
                        <button
                          className="button button-quiet"
                          disabled={busy}
                          onClick={() => void decide(proposal.id, 'reject')}
                          type="button"
                        >
                          Reject
                        </button>
                      </div>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </article>
        </>
      )}
    </section>
  )
}

export default ControlRoomPage
