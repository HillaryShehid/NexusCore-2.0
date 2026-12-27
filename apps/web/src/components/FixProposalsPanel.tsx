import { useCallback, useEffect, useState } from 'react'
import {
  ApiError,
  approveFixProposal,
  listFixProposals,
  rejectFixProposal,
  type FixProposal,
} from '../lib/api'

function formatWhen(value: string | null): string {
  if (!value) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
  })
}

/** Owner-only list of risky changes proposed by Nexus. Connector tool approvals run that one tool call after approval; other proposals never execute. */
function FixProposalsPanel() {
  const [proposals, setProposals] = useState<FixProposal[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [busy, setBusy] = useState<string | null>(null)

  const load = useCallback(async () => {
    try {
      const rows = await listFixProposals()
      setProposals(rows)
      setError(null)
    } catch (cause) {
      setError(
        cause instanceof ApiError
          ? cause.message
          : 'Fix proposals could not be loaded.',
      )
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  async function decide(id: string, action: 'approve' | 'reject') {
    setBusy(`${action}:${id}`)
    setError(null)
    setNotice(null)
    try {
      const updated =
        action === 'approve'
          ? await approveFixProposal(id)
          : await rejectFixProposal(id)
      setProposals((current) =>
        current
          ? current.map((item) => (item.id === updated.id ? updated : item))
          : current,
      )
      setNotice(
        updated.status === 'approved'
          ? `“${updated.title}” approved. A connector tool approval runs that one tool call once. Other proposals are only an instruction for a developer or Code chat.`
          : `“${updated.title}” rejected. No change was made.`,
      )
    } catch (cause) {
      setError(
        cause instanceof ApiError
          ? cause.message
          : `The proposal could not be ${action === 'approve' ? 'approved' : 'rejected'}.`,
      )
    } finally {
      setBusy(null)
    }
  }

  return (
    <section
      aria-labelledby="fix-proposals-heading"
      className="panel admin-panel owner-proposals"
    >
      <div className="panel-head">
        <h2 className="panel-title" id="fix-proposals-heading">
          Fix proposals
        </h2>
        <span className="panel-tag">Owner only</span>
      </div>
      <p className="admin-lede">
        Risky changes Nexus proposes are listed here. A connector tool approval
        runs exactly that one tool call once, then logs it. Other approvals
        never run code, deploys, schema, key or data changes; they are an
        instruction for a developer or Code chat.
      </p>
      {notice && (
        <p className="owner-proposal-notice" role="status">
          {notice}
        </p>
      )}
      {error && (
        <p className="owner-proposal-error" role="alert">
          {error}
        </p>
      )}
      {proposals === null && !error && (
        <p className="admin-empty">Loading fix proposals…</p>
      )}
      {proposals?.length === 0 && (
        <p className="admin-empty">
          No fix proposals yet. Ask Nexus to look around the site and propose a
          fix when something risky needs a change.
        </p>
      )}
      {proposals && proposals.length > 0 && (
        <div className="owner-proposal-list">
          {proposals.map((proposal) => (
            <article
              className={`owner-proposal owner-proposal-${proposal.status}`}
              key={proposal.id}
            >
              <div className="owner-proposal-head">
                <div>
                  <h3 className="owner-proposal-title">{proposal.title}</h3>
                  <p className="admin-row-meta">
                    Created {formatWhen(proposal.created_at)}
                    {proposal.decided_at
                      ? ` · Decided ${formatWhen(proposal.decided_at)}`
                      : ''}
                  </p>
                </div>
                <div className="owner-proposal-badges">
                  <span className={`status-pill owner-risk-${proposal.risk}`}>
                    Risk: {proposal.risk}
                  </span>
                  <span className="status-pill status-pill-quiet">
                    {proposal.status}
                  </span>
                </div>
              </div>
              <dl className="owner-proposal-details">
                <div>
                  <dt>Reason</dt>
                  <dd>{proposal.reason}</dd>
                </div>
                <div>
                  <dt>Exact change</dt>
                  <dd>{proposal.exact_change}</dd>
                </div>
              </dl>
              {proposal.status === 'pending' ? (
                <div className="owner-proposal-actions">
                  <button
                    type="button"
                    className="button button-primary"
                    disabled={busy !== null}
                    onClick={() => void decide(proposal.id, 'approve')}
                  >
                    {busy === `approve:${proposal.id}`
                      ? 'Approving…'
                      : 'Approve'}
                  </button>
                  <button
                    type="button"
                    className="button button-quiet"
                    disabled={busy !== null}
                    onClick={() => void decide(proposal.id, 'reject')}
                  >
                    {busy === `reject:${proposal.id}`
                      ? 'Rejecting…'
                      : 'Reject'}
                  </button>
                </div>
              ) : (
                <p className="owner-proposal-decision">
                  {proposal.status === 'approved'
                    ? 'Approved. A connector tool call runs once; other proposals are an instruction for a developer or Code chat.'
                    : 'Rejected. No change was made.'}
                  {proposal.decision_note
                    ? ` Note: ${proposal.decision_note}`
                    : ''}
                </p>
              )}
            </article>
          ))}
        </div>
      )}
    </section>
  )
}

export default FixProposalsPanel
