import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react'
import CostGuardPrompt from './CostGuardPrompt'
import JobsPanel from './JobsPanel'
import {
  ApiError,
  ackResearcherAlert,
  approveAllResearcherLeads,
  approveResearcherLead,
  buildResearcherDraft,
  getResearcherOverview,
  refreshResearcherLeadContacts,
  removeResearcherLead,
  runResearcherSearch,
  startResearcherOutreach,
  updateResearcherLeadEmail,
  type ResearcherLead,
  type ResearcherLeadStatus,
  type ResearcherOverview,
  type ResearcherQuota,
} from '../lib/api'

type Props = {
  basePath: string
  onChanged?: () => void
  onAlerts?: (count: number) => void
}

const STATUS_LABELS: Record<ResearcherLeadStatus, string> = {
  review: 'Needs review',
  approved: 'Approved',
  queued: 'Queued',
  contact_ready: 'Ready to contact',
  sending: 'Sending',
  sent: 'Sent',
  replied: 'Replied',
  interested: 'Interested',
  not_interested: 'Not interested',
  draft_started: 'Draft started',
  failed: 'Send failed',
  skipped: 'Skipped',
  removed: 'Removed',
}

const STATUS_ORDER: Record<ResearcherLeadStatus, number> = {
  review: 0,
  approved: 1,
  queued: 2,
  contact_ready: 3,
  failed: 4,
  skipped: 5,
  interested: 6,
  replied: 7,
  sent: 8,
  draft_started: 9,
  not_interested: 10,
  sending: 11,
  removed: 12,
}

const WEBSITE_LABELS: Record<string, string> = {
  none: 'No website',
  old: 'Old website',
  needs_work: 'Needs work',
  found: 'Website found online',
}

function leadEmails(lead: ResearcherLead): string[] {
  const list = lead.emails?.length ? lead.emails : lead.email ? [lead.email] : []
  return Array.from(new Set(list.filter(Boolean)))
}

function leadPhones(lead: ResearcherLead): string[] {
  const list = lead.phones?.length ? lead.phones : lead.phone ? [lead.phone] : []
  return Array.from(new Set(list.filter(Boolean)))
}

function message(cause: unknown, fallback: string): string {
  return cause instanceof ApiError ? cause.message : fallback
}

function when(value: string | null | undefined): string {
  if (!value) return ''
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return value
  return parsed.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function emptyQuota(): ResearcherQuota {
  return {
    limits: { first_hour: 3, first_day: 5, first_week: 10, per_day: 100 },
    window: 'first_hour',
    limit: 3,
    used: 0,
    remaining: 3,
    limit_reached: false,
    next_available_at: null,
    note: 'AgentMail limits: 3 different recipients in the first hour, 5 in the first day, 10 in the first week, then 100 a day.',
    queued: 0,
  }
}

function alertLabel(value: string): string {
  if (value === 'interested') return 'Interested reply'
  if (value === 'needs_decision') return 'Needs a decision'
  return 'Reply needs you'
}

function replyLabel(value: string): string {
  switch (value) {
    case 'interested':
      return 'Interested'
    case 'needs_decision':
      return 'Needs a decision'
    case 'not_interested':
      return 'Not interested'
    case 'unsubscribe':
      return 'Unsubscribe request'
    case 'question':
      return 'Question answered'
    default:
      return 'Reply received'
  }
}

export default function ResearcherPanel({ basePath, onChanged, onAlerts }: Props) {
  const [overview, setOverview] = useState<ResearcherOverview | null>(null)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  const [costQuestion, setCostQuestion] = useState<string | null>(null)
  const [query, setQuery] = useState('')
  const [limit, setLimit] = useState(5)
  const [running, setRunning] = useState(false)
  const [approvingAll, setApprovingAll] = useState(false)
  const [outreachBusy, setOutreachBusy] = useState(false)
  const [busyLeadId, setBusyLeadId] = useState<string | null>(null)
  const [contactBusyId, setContactBusyId] = useState<string | null>(null)
  const [emailDrafts, setEmailDrafts] = useState<Record<string, string>>({})

  const load = useCallback(async () => {
    try {
      const next = await getResearcherOverview()
      setOverview(next)
      setLoadError(null)
    } catch (cause) {
      const text = message(cause, 'Could not read Researcher leads.')
      // Older test servers and older backends do not have this route yet.
      if (text === 'Not found') {
        setOverview(null)
        setLoadError(null)
      } else {
        setLoadError(text)
      }
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  useEffect(() => {
    onAlerts?.(overview?.alerts.length ?? 0)
  }, [overview, onAlerts])

  const leads = overview?.leads ?? []
  const quota = overview?.quota ?? emptyQuota()
  const alerts = overview?.alerts ?? []
  const activeLeads = useMemo(
    () =>
      leads
        .filter((lead) => lead.status !== 'removed')
        .sort((a, b) => {
          const order = STATUS_ORDER[a.status] - STATUS_ORDER[b.status]
          return order !== 0 ? order : b.created_at.localeCompare(a.created_at)
        }),
    [leads],
  )
  const reviewLeads = activeLeads.filter((lead) => lead.status === 'review')
  const approvedLeads = activeLeads.filter(
    (lead) => lead.status === 'approved' || lead.status === 'queued',
  )

  function clearMessages() {
    setNotice(null)
    setActionError(null)
  }

  function replaceLead(updated: ResearcherLead) {
    setOverview((current) => {
      if (!current) return current
      const nextLeads = current.leads.map((lead) =>
        lead.id === updated.id ? updated : lead,
      )
      return {
        ...current,
        leads: nextLeads,
        alerts: nextLeads.filter((lead) => lead.reply_alert),
      }
    })
  }

  function applyOverview(next: ResearcherOverview) {
    setOverview(next)
  }

  async function runSearch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    clearMessages()
    const cleaned = query.trim()
    if (!cleaned) {
      setActionError("Write what to search, for example 'bakeries in Toronto'.")
      return
    }
    setRunning(true)
    try {
      const result = await runResearcherSearch(cleaned, limit)
      setNotice(
        result.created > 0
          ? `Found ${result.weak_found} business${result.weak_found === 1 ? '' : 'es'} with no website or a weak one. Added ${result.created} new lead${result.created === 1 ? '' : 's'} to the review queue.`
          : result.existing > 0
            ? `Found ${result.weak_found} business${result.weak_found === 1 ? '' : 'es'}. They are already in your leads.`
            : `Searched ${result.found} public listing${result.found === 1 ? '' : 's'}, but none had a missing or weak website.`,
      )
      await load()
      onChanged?.()
    } catch (cause) {
      setActionError(message(cause, 'Could not search public business data right now.'))
    } finally {
      setRunning(false)
    }
  }

  async function persistEmailDraft(lead: ResearcherLead): Promise<ResearcherLead | null> {
    const draft = emailDrafts[lead.id]
    if (draft === undefined) return lead
    const cleaned = draft.trim().toLowerCase()
    if (cleaned === lead.email.trim().toLowerCase()) {
      setEmailDrafts((current) => {
        const next = { ...current }
        delete next[lead.id]
        return next
      })
      return lead
    }
    try {
      const updated = await updateResearcherLeadEmail(lead.id, cleaned)
      replaceLead(updated)
      setEmailDrafts((current) => {
        const next = { ...current }
        delete next[lead.id]
        return next
      })
      return updated
    } catch (cause) {
      setActionError(message(cause, 'Could not save that email address.'))
      return null
    }
  }

  async function saveEmailOnBlur(lead: ResearcherLead) {
    const draft = emailDrafts[lead.id]
    if (draft === undefined) return
    if (draft.trim().toLowerCase() === lead.email.trim().toLowerCase()) return
    await persistEmailDraft(lead)
  }

  async function approveAll() {
    clearMessages()
    if (reviewLeads.length === 0) return
    setApprovingAll(true)
    try {
      const next = await approveAllResearcherLeads()
      applyOverview(next)
      setNotice(
        `Approved ${next.approved} lead${next.approved === 1 ? '' : 's'}. Choose Start outreach when you are ready to send.`,
      )
    } catch (cause) {
      setActionError(message(cause, 'Could not approve the leads.'))
    } finally {
      setApprovingAll(false)
    }
  }

  async function approveLead(lead: ResearcherLead) {
    clearMessages()
    setBusyLeadId(lead.id)
    try {
      const saved = await persistEmailDraft(lead)
      if (!saved) return
      const updated = await approveResearcherLead(lead.id)
      replaceLead(updated)
      setNotice(`${updated.name} is approved for outreach.`)
    } catch (cause) {
      setActionError(message(cause, 'Could not approve that lead.'))
    } finally {
      setBusyLeadId(null)
    }
  }

  async function removeLead(lead: ResearcherLead) {
    clearMessages()
    if (
      typeof window !== 'undefined' &&
      !window.confirm(`Remove ${lead.name} from the outreach queue?`)
    ) {
      return
    }
    setBusyLeadId(lead.id)
    try {
      const updated = await removeResearcherLead(lead.id)
      replaceLead(updated)
      setNotice(`Removed ${lead.name} from the outreach queue.`)
      onChanged?.()
    } catch (cause) {
      setActionError(message(cause, 'Could not remove that lead.'))
    } finally {
      setBusyLeadId(null)
    }
  }

  async function startOutreach(approveCost: boolean = false) {
    clearMessages()
    if (approvedLeads.length === 0) {
      setActionError('Approve at least one lead first, then choose Start outreach.')
      return
    }
    setOutreachBusy(true)
    setCostQuestion(null)
    try {
      for (const lead of approvedLeads) {
        const saved = await persistEmailDraft(lead)
        if (!saved) return
      }
      const result = await startResearcherOutreach(undefined, approveCost)
      setOverview((current) => {
        if (!current) return current
        return {
          ...current,
          leads: result.leads,
          alerts: result.leads.filter((lead) => lead.reply_alert),
          quota: result.quota,
          counts: result.leads.reduce<Record<string, number>>((counts, lead) => {
            counts[lead.status] = (counts[lead.status] ?? 0) + 1
            counts.total = (counts.total ?? 0) + 1
            return counts
          }, {}),
        }
      })
      setNotice(result.cost?.line ? `${result.note} ${result.cost.line}.` : result.note)
      if (result.failed > 0) {
        setActionError(
          `${result.failed} email${result.failed === 1 ? '' : 's'} failed. Check the error on each lead.`,
        )
      }
      onChanged?.()
    } catch (cause) {
      if (!approveCost && cause instanceof ApiError && cause.code === 'cost_guard') {
        setActionError(null)
        setCostQuestion(cause.message)
        return
      }
      setActionError(message(cause, 'Could not start outreach right now.'))
    } finally {
      setOutreachBusy(false)
    }
  }

  async function buildLead(lead: ResearcherLead) {
    clearMessages()
    setBusyLeadId(lead.id)
    try {
      const result = await buildResearcherDraft(lead.id)
      replaceLead(result.lead)
      setNotice(
        result.created
          ? `Builder draft created for ${lead.name}. Open it in Websites to build, review and publish.`
          : `Draft for ${lead.name} is already in Websites.`,
      )
      onChanged?.()
    } catch (cause) {
      setActionError(message(cause, 'Could not start a Builder draft for that lead.'))
    } finally {
      setBusyLeadId(null)
    }
  }

  async function dismissAlert(lead: ResearcherLead) {
    clearMessages()
    setBusyLeadId(lead.id)
    try {
      const updated = await ackResearcherAlert(lead.id)
      replaceLead(updated)
    } catch (cause) {
      setActionError(message(cause, 'Could not dismiss that alert.'))
    } finally {
      setBusyLeadId(null)
    }
  }

  async function copyLeadMessage(lead: ResearcherLead) {
    clearMessages()
    const subject = (lead.suggested_email_subject || '').trim()
    const body = (lead.suggested_email_body || '').trim()
    if (!subject && !body) {
      setActionError('No suggested message is ready for this lead yet.')
      return
    }
    const text = [subject ? `Subject: ${subject}` : '', body].filter(Boolean).join('\n\n')
    try {
      if (!navigator.clipboard?.writeText) {
        throw new Error('Clipboard is not available.')
      }
      await navigator.clipboard.writeText(text)
      setNotice(
        `Message for ${lead.name} copied. Paste it into the contact form, email or message box.`,
      )
    } catch {
      setActionError(
        'Clipboard is not available here. Open “Suggested email”, select the text and copy it.',
      )
    }
  }

  async function findContacts(lead: ResearcherLead) {
    clearMessages()
    setContactBusyId(lead.id)
    try {
      const updated = await refreshResearcherLeadContacts(lead.id)
      replaceLead(updated)
      const emails = leadEmails(updated)
      const formUrl = updated.contact_form_url || updated.contact_page_url
      const phones = leadPhones(updated)
      const socials = Object.keys(updated.socials ?? {})
      if (emails.length > 0) {
        setNotice(`Found ${emails.length} email address${emails.length === 1 ? '' : 'es'} for ${updated.name}.`)
      } else if (formUrl) {
        setNotice(`No public email found for ${updated.name}. A contact form is ready on the lead card.`)
      } else if (phones.length > 0) {
        setNotice(`No public email found for ${updated.name}. Phone: ${phones[0]}.`)
      } else if (socials.length > 0) {
        setNotice(`No public email found for ${updated.name}. Use the social page on the lead card.`)
      } else {
        setNotice(`Searched public sources for ${updated.name}. No contact route was found yet.`)
      }
      onChanged?.()
    } catch (cause) {
      setActionError(message(cause, 'Could not search contact details for that lead.'))
    } finally {
      setContactBusyId(null)
    }
  }

  return (
    <section
      aria-labelledby="business-researcher-title"
      className="panel biz-panel biz-researcher"
      id="business-researcher"
    >
      <div className="panel-head biz-panel-head">
        <div>
          <h2 className="panel-title" id="business-researcher-title">
            Researcher
          </h2>
          <p className="panel-note">
            Find local businesses with no website or a weak one from public map
            data. Nexus builds a public-fact profile, emails approved leads from
            tzhhmsites@agentmail.to, answers simple replies, and hands interested
            businesses to Builder.
          </p>
        </div>
        <div className="biz-quote-head-actions">
          <button
            className="button button-quiet biz-small-button"
            onClick={() => void load()}
            type="button"
          >
            Refresh
          </button>
          {activeLeads.length > 0 && (
            <span className="panel-tag">
              {activeLeads.length} {activeLeads.length === 1 ? 'lead' : 'leads'}
            </span>
          )}
        </div>
      </div>

      <form className="biz-researcher-search" onSubmit={runSearch}>
        <label className="field" htmlFor="researcher-query">
          <span>Place or niche</span>
          <input
            id="researcher-query"
            maxLength={200}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="bakeries in Toronto"
            value={query}
          />
        </label>
        <label className="field biz-researcher-limit" htmlFor="researcher-limit">
          <span>Max leads</span>
          <select
            id="researcher-limit"
            onChange={(event) => setLimit(Number(event.target.value))}
            value={limit}
          >
            <option value={3}>3</option>
            <option value={5}>5</option>
            <option value={10}>10</option>
          </select>
        </label>
        <button className="button button-primary" disabled={running} type="submit">
          {running ? 'Searching…' : 'Find businesses'}
        </button>
      </form>

      {loadError && (
        <p className="form-note form-note-error" role="alert">
          {loadError}
        </p>
      )}
      {notice && (
        <p className="biz-notice" role="status">
          {notice}
        </p>
      )}
      {costQuestion && (
        <CostGuardPrompt
          busy={outreachBusy}
          message={costQuestion}
          onCancel={() => setCostQuestion(null)}
          onRunAnyway={() => {
            setCostQuestion(null)
            void startOutreach(true)
          }}
        />
      )}
      {actionError && (
        <p className="form-note form-note-error" role="alert">
          {actionError}
        </p>
      )}

      <div
        className={`biz-researcher-quota${quota.limit_reached ? ' is-limited' : ''}`}
        role={quota.limit_reached ? 'status' : undefined}
      >
        <p>{quota.note}</p>
        <p className="biz-researcher-quota-meta">
          Used {quota.used} of {quota.limit} in this window
          {quota.queued > 0 ? ` · ${quota.queued} queued for later` : ''}
        </p>
      </div>

      {alerts.length > 0 && (
        <div className="biz-researcher-alerts">
          <h3 className="biz-subhead">
            Replies that need you <span className="biz-count">{alerts.length}</span>
          </h3>
          {alerts.map((lead) => (
            <article
              aria-label={`Reply alert for ${lead.name}`}
              className="biz-researcher-alert"
              key={lead.id}
            >
              <div className="biz-researcher-alert-head">
                <strong>{lead.name}</strong>
                <span className="biz-badge biz-researcher-alert-badge">
                  {alertLabel(lead.reply_alert)}
                </span>
              </div>
              {lead.reply_body && <p className="biz-row-text">{lead.reply_body}</p>}
              <div className="biz-row-actions">
                {lead.built_site_id ? (
                  <a
                    className="biz-link-button"
                    href={`${basePath}/websites?site=${encodeURIComponent(lead.built_site_id)}`}
                  >
                    Open draft
                  </a>
                ) : (
                  <button
                    className="biz-link-button"
                    disabled={busyLeadId === lead.id}
                    onClick={() => void buildLead(lead)}
                    type="button"
                  >
                    {busyLeadId === lead.id ? 'Starting…' : 'Build it'}
                  </button>
                )}
                {lead.email_thread_id && (
                  <a
                    className="biz-link-button"
                    href={`${basePath}/email?thread=${encodeURIComponent(lead.email_thread_id)}`}
                  >
                    Open email thread
                  </a>
                )}
                <button
                  className="biz-link-button"
                  disabled={busyLeadId === lead.id}
                  onClick={() => void dismissAlert(lead)}
                  type="button"
                >
                  Dismiss
                </button>
              </div>
            </article>
          ))}
        </div>
      )}

      <div className="biz-researcher-queue-head">
        <div>
          <h3 className="biz-subhead">Review queue</h3>
          <p className="panel-note">
            Approve the businesses you want, remove the rest, then choose Start
            outreach. One email goes to each business. Extra leads wait in the
            queue when AgentMail's limit is reached.
          </p>
        </div>
        <div className="biz-row-actions">
          <button
            className="button button-quiet biz-small-button"
            disabled={reviewLeads.length === 0 || approvingAll}
            onClick={() => void approveAll()}
            type="button"
          >
            {approvingAll ? 'Approving…' : `Approve all${reviewLeads.length ? ` (${reviewLeads.length})` : ''}`}
          </button>
          <button
            className="button button-primary biz-small-button"
            disabled={outreachBusy || approvedLeads.length === 0}
            onClick={() => void startOutreach()}
            type="button"
          >
            {outreachBusy
              ? 'Starting outreach…'
              : `Start outreach${approvedLeads.length ? ` (${approvedLeads.length})` : ''}`}
          </button>
        </div>
      </div>

      {loading ? (
        <p className="empty-state">Reading Researcher leads…</p>
      ) : activeLeads.length === 0 ? (
        <p className="empty-state">
          No Researcher leads yet. Search for a niche and place above, for example
          “bakeries in Toronto”. Nexus only keeps businesses with no website or an
          observed weak website.
        </p>
      ) : (
        <ul className="biz-rows biz-researcher-list">
          {activeLeads.map((lead) => {
            const editable =
              lead.status === 'review' ||
              lead.status === 'approved' ||
              lead.status === 'queued' ||
              lead.status === 'contact_ready' ||
              lead.status === 'failed' ||
              lead.status === 'skipped'
            const emailValue = emailDrafts[lead.id] ?? lead.email
            const socialEntries = Object.entries(lead.socials ?? {})
            const sources = lead.sources ?? []
            const emails = leadEmails(lead)
            const phones = leadPhones(lead)
            const contactFormUrl = lead.contact_form_url || lead.contact_page_url
            const discoveredWebsites = (lead.discovered_websites ?? []).filter(
              (url) => url && url !== lead.website,
            )
            const firstSocialUrl = socialEntries[0]?.[1] ?? ''
            const hasContactRoute = Boolean(
              lead.email || contactFormUrl || phones.length > 0 || socialEntries.length > 0,
            )
            return (
              <li id={`lead-${lead.id}`} key={lead.id}>
                <article
                  aria-label={`Researcher lead ${lead.name}`}
                  className="biz-researcher-lead"
                >
                  <div className="biz-quote-head">
                    <div className="biz-row-main">
                      <h3 className="biz-row-title">{lead.name}</h3>
                      <p className="biz-row-meta">
                        {lead.category || 'Local business'}
                        {lead.address ? ` · ${lead.address}` : lead.place ? ` · ${lead.place}` : ''}
                        {lead.phone ? ` · ${lead.phone}` : ''}
                        {` · ${WEBSITE_LABELS[lead.website_status] ?? lead.website_status}`}
                      </p>
                    </div>
                    <span className={`biz-badge biz-researcher-status-${lead.status}`}>
                      {STATUS_LABELS[lead.status] ?? lead.status}
                    </span>
                  </div>

                  <dl className="biz-facts biz-researcher-facts">
                    <div>
                      <dt>Category</dt>
                      <dd>{lead.category || 'Not listed'}</dd>
                    </div>
                    <div>
                      <dt>Address / area</dt>
                      <dd>{lead.address || lead.place || 'Not listed'}</dd>
                    </div>
                    <div>
                      <dt>Email</dt>
                      <dd>
                        {emails.length === 0 ? (
                          'No public email found yet'
                        ) : (
                          emails.map((email) => (
                            <a
                              className="inline-link biz-researcher-email-link"
                              href={`mailto:${email}`}
                              key={email}
                            >
                              {email}
                            </a>
                          ))
                        )}
                      </dd>
                    </div>
                    <div>
                      <dt>Phone</dt>
                      <dd>
                        {phones.length === 0 ? (
                          'Not found yet'
                        ) : (
                          phones.map((phone) => (
                            <a
                              className="inline-link"
                              href={`tel:${phone.replace(/[^+\d]/g, '')}`}
                              key={phone}
                            >
                              {phone}
                            </a>
                          ))
                        )}
                      </dd>
                    </div>
                    <div>
                      <dt>Website</dt>
                      <dd>
                        {lead.website ? (
                          <a
                            className="inline-link"
                            href={lead.website}
                            rel="noreferrer"
                            target="_blank"
                          >
                            {lead.website}
                          </a>
                        ) : (
                          'No website listed'
                        )}
                        {discoveredWebsites.length > 0 && (
                          <span className="biz-researcher-extra-links">
                            {discoveredWebsites.map((url) => (
                              <a
                                className="inline-link"
                                href={url}
                                key={url}
                                rel="noreferrer"
                                target="_blank"
                              >
                                {url}
                              </a>
                            ))}
                          </span>
                        )}
                      </dd>
                    </div>
                    <div>
                      <dt>Contact form / page</dt>
                      <dd>
                        {contactFormUrl ? (
                          <a
                            className="inline-link"
                            href={contactFormUrl}
                            rel="noreferrer"
                            target="_blank"
                          >
                            {lead.contact_form_url ? 'Open contact form' : 'Open contact page'}
                          </a>
                        ) : (
                          'None found yet'
                        )}
                      </dd>
                    </div>
                    {lead.owner_name && (
                      <div>
                        <dt>Owner / contact name</dt>
                        <dd>{lead.owner_name}</dd>
                      </div>
                    )}
                    <div>
                      <dt>Social profiles</dt>
                      <dd>
                        {socialEntries.length === 0 ? (
                          'None listed'
                        ) : (
                          socialEntries.map(([platform, url]) => (
                            <a
                              className="inline-link biz-researcher-social"
                              href={url}
                              key={platform}
                              rel="noreferrer"
                              target="_blank"
                            >
                              {platform}
                            </a>
                          ))
                        )}
                      </dd>
                    </div>
                    <div className="biz-fact-wide">
                      <dt>What they offer</dt>
                      <dd>
                        {lead.offerings.length > 0
                          ? lead.offerings.join(' · ')
                          : 'Not listed in public data'}
                      </dd>
                    </div>
                    <div className="biz-fact-wide">
                      <dt>What is missing online</dt>
                      <dd>
                        {lead.missing_online.length > 0
                          ? lead.missing_online.join(' · ')
                          : 'Nothing observed'}
                      </dd>
                    </div>
                    <div className="biz-fact-wide">
                      <dt>Source links</dt>
                      <dd>
                        {sources.length === 0 ? (
                          'No source link'
                        ) : (
                          sources.map((source) => (
                            <a
                              className="inline-link biz-researcher-source"
                              href={source.url}
                              key={`${source.label}-${source.url}`}
                              rel="noreferrer"
                              target="_blank"
                            >
                              {source.label}
                            </a>
                          ))
                        )}
                      </dd>
                    </div>
                  </dl>

                  {editable && (
                    <label className="field biz-researcher-email" htmlFor={`lead-email-${lead.id}`}>
                      <span>Send to</span>
                      <input
                        id={`lead-email-${lead.id}`}
                        maxLength={254}
                        onBlur={() => void saveEmailOnBlur(lead)}
                        onChange={(event) =>
                          setEmailDrafts((current) => ({
                            ...current,
                            [lead.id]: event.target.value,
                          }))
                        }
                        placeholder="Add a public or test email address"
                        type="email"
                        value={emailValue}
                      />
                      <span className="biz-researcher-hint">
                        {lead.email
                          ? 'Public email from the listing. Edit it if you have a better contact.'
                          : contactFormUrl
                            ? 'No public email found. Use the contact form on this card, or add an email you found.'
                            : phones.length > 0
                              ? 'No public email found. Call the number on this card, or add an email you found.'
                              : socialEntries.length > 0
                                ? 'No public email found. Use the social page on this card, or add an email you found.'
                                : 'No public email found yet. Choose Find contact info to search again, or add an email you found.'}
                      </span>
                    </label>
                  )}

                  {emails.length > 0 && lead.status === 'contact_ready' && (
                    <p className="biz-researcher-hint">
                      No email was sent. Use Send to and Approve for email, or copy the message for the contact form or social page.
                    </p>
                  )}
                  {emails.length === 0 && !hasContactRoute && (
                    <p className="biz-researcher-hint">
                      No contact route found yet. Choose Find contact info to search public sources again, or add an email above.
                    </p>
                  )}

                  <details
                    className="biz-quote-reply biz-researcher-email-preview"
                    open={lead.status === 'review'}
                  >
                    <summary>Suggested email</summary>
                    <p className="biz-researcher-subject">
                      <strong>Subject:</strong> {lead.suggested_email_subject}
                    </p>
                    <p>{lead.suggested_email_body}</p>
                  </details>

                  {lead.reply_body && (
                    <div className="biz-researcher-reply">
                      <p className="biz-row-meta">
                        Reply received {when(lead.replied_at)}
                        {lead.reply_classification
                          ? ` · ${replyLabel(lead.reply_classification)}`
                          : ''}
                      </p>
                      <p className="biz-row-text">{lead.reply_body}</p>
                    </div>
                  )}

                  {lead.outreach_error && (
                    <p className="biz-researcher-error" role="alert">
                      {lead.outreach_error}
                    </p>
                  )}
                  {lead.draft_error && (
                    <p className="biz-researcher-error" role="alert">
                      {lead.draft_error}
                    </p>
                  )}

                  <div className="biz-row-actions biz-researcher-contact-actions">
                    {contactFormUrl && (
                      <a
                        className="biz-link-button"
                        href={contactFormUrl}
                        rel="noreferrer"
                        target="_blank"
                      >
                        {lead.contact_form_url ? 'Open contact form' : 'Open contact page'}
                      </a>
                    )}
                    {emails.length > 0 && (
                      <a
                        className="biz-link-button"
                        href={`mailto:${emails[0]}?subject=${encodeURIComponent(lead.suggested_email_subject || '')}`}
                      >
                        Open email draft
                      </a>
                    )}
                    {phones.length > 0 && (
                      <a
                        className="biz-link-button"
                        href={`tel:${phones[0].replace(/[^+\d]/g, '')}`}
                      >
                        Call {phones[0]}
                      </a>
                    )}
                    {!contactFormUrl && phones.length === 0 && firstSocialUrl && (
                      <a
                        className="biz-link-button"
                        href={firstSocialUrl}
                        rel="noreferrer"
                        target="_blank"
                      >
                        Open {socialEntries[0][0]}
                      </a>
                    )}
                    <button
                      className="biz-link-button"
                      onClick={() => void copyLeadMessage(lead)}
                      type="button"
                    >
                      Copy message
                    </button>
                    <button
                      className="biz-link-button"
                      disabled={contactBusyId === lead.id}
                      onClick={() => void findContacts(lead)}
                      type="button"
                    >
                      {contactBusyId === lead.id ? 'Searching contacts…' : 'Find contact info'}
                    </button>
                  </div>

                  <div className="biz-row-actions">
                    {lead.status === 'review' && (
                      <button
                        className="biz-link-button"
                        disabled={busyLeadId === lead.id}
                        onClick={() => void approveLead(lead)}
                        type="button"
                      >
                        {busyLeadId === lead.id ? 'Approving…' : 'Approve'}
                      </button>
                    )}
                    {lead.status === 'contact_ready' && lead.email && (
                      <button
                        className="biz-link-button"
                        disabled={busyLeadId === lead.id}
                        onClick={() => void approveLead(lead)}
                        type="button"
                      >
                        {busyLeadId === lead.id ? 'Saving…' : 'Approve for email'}
                      </button>
                    )}
                    {(lead.status === 'failed' || lead.status === 'skipped') && (
                      <button
                        className="biz-link-button"
                        disabled={busyLeadId === lead.id}
                        onClick={() => void approveLead(lead)}
                        type="button"
                      >
                        {busyLeadId === lead.id ? 'Saving…' : 'Approve again'}
                      </button>
                    )}
                    {lead.built_site_id ? (
                      <a
                        className="biz-link-button"
                        href={`${basePath}/websites?site=${encodeURIComponent(lead.built_site_id)}`}
                      >
                        Open draft
                      </a>
                    ) : (
                      <button
                        className="biz-link-button"
                        disabled={busyLeadId === lead.id}
                        onClick={() => void buildLead(lead)}
                        type="button"
                      >
                        {busyLeadId === lead.id ? 'Starting…' : 'Build it'}
                      </button>
                    )}
                    {lead.email_thread_id && (
                      <a
                        className="biz-link-button"
                        href={`${basePath}/email?thread=${encodeURIComponent(lead.email_thread_id)}`}
                      >
                        Open email thread
                      </a>
                    )}
                    {lead.company_id && (
                      <a className="biz-link-button" href="#business-companies">
                        View company
                      </a>
                    )}
                    {editable && (
                      <button
                        className="biz-link-button biz-danger"
                        disabled={busyLeadId === lead.id}
                        onClick={() => void removeLead(lead)}
                        type="button"
                      >
                        Remove
                      </button>
                    )}
                  </div>
                </article>
              </li>
            )
          })}
        </ul>
      )}

      <JobsPanel
        onChanged={() => {
          void load()
          onChanged?.()
        }}
        scope="researcher"
      />
    </section>
  )
}
