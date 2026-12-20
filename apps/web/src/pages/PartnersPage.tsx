import { useCallback, useEffect, useState, type FormEvent } from 'react'
import {
  ApiError,
  addPartnerInteraction,
  createPartner,
  deletePartner,
  getPartner,
  listPartners,
  updatePartner,
  type Partner,
  type PartnerDetail,
  type PartnerStatus,
} from '../lib/api'
import PageHeaderIcon from '../components/PageHeaderIcon'
import { partnersPage } from './destinations'

const STATUS_LABELS: Record<PartnerStatus, string> = {
  active: 'Active',
  paused: 'Paused',
  ended: 'Ended',
}

function message(cause: unknown, fallback: string): string {
  return cause instanceof ApiError ? cause.message : fallback
}

function stageLabel(stage?: string): string {
  if (stage === 'interested') return 'Interested'
  if (stage === 'customer') return 'Customer'
  return '—'
}

function localToday(): string {
  const now = new Date()
  const month = String(now.getMonth() + 1).padStart(2, '0')
  const day = String(now.getDate()).padStart(2, '0')
  return `${now.getFullYear()}-${month}-${day}`
}

function when(value: string | null): string {
  if (!value) return 'No date'
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return value
  return parsed.toLocaleDateString(undefined, {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
  })
}

function PartnersPage() {
  const [partners, setPartners] = useState<Partner[]>([])
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [detail, setDetail] = useState<PartnerDetail | null>(null)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)

  const [editingId, setEditingId] = useState<string | null>(null)
  const [name, setName] = useState('')
  const [role, setRole] = useState('')
  const [contact, setContact] = useState('')
  const [status, setStatus] = useState<PartnerStatus>('active')
  const [savingPartner, setSavingPartner] = useState(false)
  const [partnerError, setPartnerError] = useState<string | null>(null)
  const [partnerNotice, setPartnerNotice] = useState<string | null>(null)

  const [interactionDate, setInteractionDate] = useState(localToday())
  const [interactionSummary, setInteractionSummary] = useState('')
  const [loggingInteraction, setLoggingInteraction] = useState(false)
  const [interactionError, setInteractionError] = useState<string | null>(null)
  const [interactionNotice, setInteractionNotice] = useState<string | null>(null)

  const refresh = useCallback(async (selectId?: string) => {
    try {
      const rows = await listPartners()
      setPartners(rows)
      setLoadError(null)
      setSelectedId((current) => {
        if (selectId && rows.some((partner) => partner.id === selectId)) return selectId
        if (current && rows.some((partner) => partner.id === current)) return current
        return rows[0]?.id ?? null
      })
    } catch (cause) {
      setLoadError(message(cause, 'Could not read your partners.'))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void refresh()
  }, [refresh])

  useEffect(() => {
    if (!selectedId) {
      setDetail(null)
      return
    }
    let cancelled = false
    void (async () => {
      try {
        const next = await getPartner(selectedId)
        if (!cancelled) {
          setDetail(next)
          setLoadError(null)
        }
      } catch (cause) {
        if (!cancelled) setLoadError(message(cause, 'Could not open that partner.'))
      }
    })()
    return () => {
      cancelled = true
    }
  }, [selectedId])

  function resetForm() {
    setEditingId(null)
    setName('')
    setRole('')
    setContact('')
    setStatus('active')
  }

  function startEdit(partner: Partner) {
    setEditingId(partner.id)
    setName(partner.name)
    setRole(partner.role)
    setContact(partner.contact)
    setStatus(partner.status)
    setPartnerError(null)
    setPartnerNotice(null)
  }

  async function submitPartner(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setPartnerError(null)
    setPartnerNotice(null)
    if (!name.trim() || !role.trim() || !contact.trim()) {
      setPartnerError('A partner needs a name, a role and a contact.')
      return
    }

    setSavingPartner(true)
    try {
      if (editingId) {
        const updated = await updatePartner(editingId, {
          name: name.trim(),
          role: role.trim(),
          contact: contact.trim(),
          status,
        })
        setPartnerNotice(`Saved ${updated.name}.`)
        resetForm()
        await refresh(updated.id)
      } else {
        const created = await createPartner({
          name: name.trim(),
          role: role.trim(),
          contact: contact.trim(),
          status,
        })
        setPartnerNotice(`Added ${created.name}.`)
        resetForm()
        await refresh(created.id)
      }
    } catch (cause) {
      setPartnerError(message(cause, 'Could not save that partner.'))
    } finally {
      setSavingPartner(false)
    }
  }

  async function removePartner(partner: Partner) {
    setPartnerError(null)
    setPartnerNotice(null)
    try {
      await deletePartner(partner.id)
      if (selectedId === partner.id) setSelectedId(null)
      setPartnerNotice(`Removed ${partner.name}.`)
      await refresh()
    } catch (cause) {
      setPartnerError(message(cause, 'Could not remove that partner.'))
    }
  }

  async function submitInteraction(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!detail) return
    setInteractionError(null)
    setInteractionNotice(null)
    if (!interactionSummary.trim()) {
      setInteractionError('Write what happened first.')
      return
    }

    setLoggingInteraction(true)
    try {
      await addPartnerInteraction(detail.id, {
        occurred_on: interactionDate,
        summary: interactionSummary.trim(),
      })
      setInteractionSummary('')
      setInteractionNotice('Interaction saved to the log.')
      await refresh(detail.id)
      setDetail(await getPartner(detail.id))
    } catch (cause) {
      setInteractionError(message(cause, 'Could not save that interaction.'))
    } finally {
      setLoggingInteraction(false)
    }
  }

  const active = partners.filter((partner) => partner.status === 'active').length
  const interactions = partners.reduce(
    (total, partner) => total + partner.interaction_count,
    0,
  )

  return (
    <section aria-labelledby="partners-title" className="section-page">
      <header className="section-hero">
        <PageHeaderIcon page={partnersPage} />
        <p className="eyebrow">Money</p>
        <div className="section-title-row">
          <h1 className="section-heading" id="partners-title">
            Partners
          </h1>
          <span className="status-pill">Live · stored per account</span>
        </div>
        <p className="section-lede">
          The people and companies you work with, their status, and a dated log of what
          was said. Only this account can read the list.
        </p>
      </header>

      {loadError && (
        <p className="error-banner" role="alert">
          {loadError}
        </p>
      )}

      <section aria-label="Partner summary" className="stat-row">
        <article className="stat-card">
          <p className="stat-label">Partners</p>
          <p className="stat-value">{loading ? '—' : partners.length}</p>
          <p className="stat-foot">Rows on this account</p>
        </article>
        <article className="stat-card">
          <p className="stat-label">Active</p>
          <p className="stat-value">{loading ? '—' : active}</p>
          <p className="stat-foot">Marked active</p>
        </article>
        <article className="stat-card">
          <p className="stat-label">Interactions</p>
          <p className="stat-value">{loading ? '—' : interactions}</p>
          <p className="stat-foot">Entries in the logs</p>
        </article>
        <article className="stat-card">
          <p className="stat-label">Selected</p>
          <p className="stat-value">{detail ? detail.interactions.length : '—'}</p>
          <p className="stat-foot">Log entries for this partner</p>
        </article>
      </section>

      <section className="panel" aria-labelledby="partner-form-title">
        <div className="panel-head">
          <h2 className="panel-title" id="partner-form-title">
            {editingId ? 'Edit partner' : 'Add a partner'}
          </h2>
          <span className="panel-tag">{editingId ? 'Changes the saved row' : 'Saved immediately'}</span>
        </div>
        <form className="form-grid" onSubmit={submitPartner}>
          <label className="field" htmlFor="partner-name">
            <span>Partner name</span>
            <input
              id="partner-name"
              maxLength={120}
              onChange={(event) => setName(event.target.value)}
              placeholder="North Star Studio"
              value={name}
            />
          </label>
          <label className="field" htmlFor="partner-role">
            <span>Partner role</span>
            <input
              id="partner-role"
              maxLength={80}
              onChange={(event) => setRole(event.target.value)}
              placeholder="Design partner"
              value={role}
            />
          </label>
          <label className="field" htmlFor="partner-contact">
            <span>Partner contact</span>
            <input
              id="partner-contact"
              maxLength={200}
              onChange={(event) => setContact(event.target.value)}
              placeholder="hello@example.com"
              value={contact}
            />
          </label>
          <label className="field" htmlFor="partner-status">
            <span>Partner status</span>
            <select
              id="partner-status"
              onChange={(event) => setStatus(event.target.value as PartnerStatus)}
              value={status}
            >
              {Object.entries(STATUS_LABELS).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          <div className="form-actions">
            <button className="button button-primary" disabled={savingPartner} type="submit">
              {savingPartner
                ? 'Saving…'
                : editingId
                  ? 'Save partner'
                  : 'Add partner'}
            </button>
            {editingId && (
              <button className="button button-quiet" onClick={resetForm} type="button">
                Cancel
              </button>
            )}
          </div>
          {partnerNotice && <p className="form-note">{partnerNotice}</p>}
          {partnerError && (
            <p className="form-note form-note-error" role="alert">
              {partnerError}
            </p>
          )}
        </form>
      </section>

      <section className="panel" aria-labelledby="partner-list-title">
        <div className="panel-head">
          <h2 className="panel-title" id="partner-list-title">
            Partner list
          </h2>
          <span className="panel-tag">{partners.length} stored</span>
        </div>
        {loading ? (
          <p className="empty-state">Loading partners…</p>
        ) : partners.length === 0 ? (
          <p className="empty-state">
            No partners yet. Add the first person or company in the form above.
          </p>
        ) : (
          <table className="data-table">
            <caption className="visually-hidden">Your partners</caption>
            <thead>
              <tr>
                <th scope="col">Name</th>
                <th scope="col">Role</th>
                <th scope="col">Contact</th>
                <th scope="col">Status</th>
                <th scope="col">Stage</th>
                <th scope="col">Last contact</th>
                <th scope="col">What was sent</th>
                <th scope="col">Built site</th>
                <th scope="col">Log</th>
                <th scope="col">Actions</th>
              </tr>
            </thead>
            <tbody>
              {partners.map((partner) => (
                <tr key={partner.id}>
                  <th scope="row">{partner.name}</th>
                  <td>{partner.role}</td>
                  <td>{partner.contact}</td>
                  <td>{STATUS_LABELS[partner.status]}</td>
                  <td>{stageLabel(partner.stage)}</td>
                  <td>{when(partner.last_contact_at ?? null)}</td>
                  <td>{partner.sent_summary || '—'}</td>
                  <td>
                    {partner.built_site_url ? (
                      <a
                        className="row-action"
                        href={partner.built_site_url}
                        rel="noreferrer"
                      >
                        Open built site
                      </a>
                    ) : (
                      '—'
                    )}
                  </td>
                  <td>{partner.interaction_count}</td>
                  <td>
                    <div className="form-actions">
                      <button
                        aria-label={`Open ${partner.name}`}
                        className="row-action"
                        onClick={() => setSelectedId(partner.id)}
                        type="button"
                      >
                        Open
                      </button>
                      <button
                        aria-label={`Edit partner ${partner.name}`}
                        className="row-action"
                        onClick={() => startEdit(partner)}
                        type="button"
                      >
                        Edit
                      </button>
                      <button
                        aria-label={`Remove partner ${partner.name}`}
                        className="row-action"
                        onClick={() => void removePartner(partner)}
                        type="button"
                      >
                        Remove
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      <section className="panel" aria-labelledby="partner-detail-title">
        {!detail ? (
          <>
            <div className="panel-head">
              <h2 className="panel-title" id="partner-detail-title">
                Partner log
              </h2>
              <span className="panel-tag">Choose a partner</span>
            </div>
            <p className="empty-state">
              {partners.length === 0
                ? 'The interaction log will appear here after you add a partner.'
                : 'Choose Open on a partner to read and add interactions.'}
            </p>
          </>
        ) : (
          <>
            <div className="panel-head">
              <div>
                <h2 className="panel-title" id="partner-detail-title">
                  {detail.name}
                </h2>
                <p className="thread-members">
                  {detail.role} · {detail.contact} · {STATUS_LABELS[detail.status]}
                </p>
                <p className="thread-members">
                  Stage: {stageLabel(detail.stage)}
                  {detail.last_contact_at
                    ? ` · Last contact ${when(detail.last_contact_at)}`
                    : ''}
                </p>
                {detail.sent_summary && (
                  <p className="thread-members">What was sent: {detail.sent_summary}</p>
                )}
                {detail.built_site_url && (
                  <p className="thread-members">
                    Built site:{' '}
                    <a href={detail.built_site_url} rel="noreferrer">
                      Open built site
                    </a>
                  </p>
                )}
              </div>
              <span className="panel-tag">
                {detail.interactions.length}{' '}
                {detail.interactions.length === 1 ? 'interaction' : 'interactions'}
              </span>
            </div>

            <form className="form-grid" onSubmit={submitInteraction}>
              <label className="field" htmlFor="interaction-date">
                <span>Interaction date</span>
                <input
                  id="interaction-date"
                  onChange={(event) => setInteractionDate(event.target.value)}
                  type="date"
                  value={interactionDate}
                />
              </label>
              <label className="field field-wide" htmlFor="interaction-summary">
                <span>Interaction summary</span>
                <textarea
                  id="interaction-summary"
                  maxLength={2000}
                  onChange={(event) => setInteractionSummary(event.target.value)}
                  placeholder="What was agreed or discussed?"
                  rows={3}
                  value={interactionSummary}
                />
              </label>
              <div className="form-actions">
                <button
                  className="button button-primary"
                  disabled={loggingInteraction}
                  type="submit"
                >
                  {loggingInteraction ? 'Saving…' : 'Log interaction'}
                </button>
                <button
                  className="button button-quiet"
                  onClick={() => startEdit(detail)}
                  type="button"
                >
                  Edit partner
                </button>
              </div>
              {interactionNotice && <p className="form-note">{interactionNotice}</p>}
              {interactionError && (
                <p className="form-note form-note-error" role="alert">
                  {interactionError}
                </p>
              )}
            </form>

            {detail.interactions.length === 0 ? (
              <p className="empty-state">
                No interactions logged yet. Add the first one in the form above.
              </p>
            ) : (
              <table className="data-table">
                <caption className="visually-hidden">Interactions with {detail.name}</caption>
                <thead>
                  <tr>
                    <th scope="col">Date</th>
                    <th scope="col">Summary</th>
                    <th scope="col">Logged</th>
                  </tr>
                </thead>
                <tbody>
                  {detail.interactions.map((interaction) => (
                    <tr key={interaction.id}>
                      <th scope="row">{when(interaction.occurred_on)}</th>
                      <td>{interaction.summary}</td>
                      <td>{when(interaction.created_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </>
        )}
      </section>
    </section>
  )
}

export default PartnersPage
