import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { ApiError, getBusinessCallSheet, saveBusinessCallSheetOutcome } from '../lib/api'
import type {
  BusinessCallSheet,
  BusinessCallSheetOutcome,
} from '../lib/api'

type Props = {
  companyId: string
  onBack: () => void
  onChanged?: () => void
  onHidden?: (reason: string) => void
}

function errorText(cause: unknown, fallback: string): string {
  return cause instanceof ApiError ? cause.message : fallback
}

function PhoneIcon() {
  return (
    <svg aria-hidden="true" fill="none" height="16" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.7" viewBox="0 0 24 24" width="16">
      <path d="M21.5 16.6v2.8a2 2 0 0 1-2.18 2 18.6 18.6 0 0 1-8.1-2.88 18.2 18.2 0 0 1-5.62-5.62A18.6 18.6 0 0 1 2.72 4.86 2 2 0 0 1 4.72 2.7h2.8a2 2 0 0 1 2 1.72c.14 1.02.4 2.01.78 2.96a2 2 0 0 1-.45 2.11L8.66 10.7a15 15 0 0 0 5.64 5.64l1.21-1.19a2 2 0 0 1 2.11-.45c.95.38 1.94.64 2.96.78a2 2 0 0 1 1.72 2.02Z" />
    </svg>
  )
}

function CopyIcon() {
  return (
    <svg aria-hidden="true" fill="none" height="16" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.7" viewBox="0 0 24 24" width="16">
      <rect height="11" rx="2" width="9" x="8" y="8" />
      <path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2" />
    </svg>
  )
}

function BackIcon() {
  return (
    <svg aria-hidden="true" fill="none" height="16" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.7" viewBox="0 0 24 24" width="16">
      <path d="M19 12H5M11 18l-6-6 6-6" />
    </svg>
  )
}

export default function CallSheetView({ companyId, onBack, onChanged, onHidden }: Props) {
  const [sheet, setSheet] = useState<BusinessCallSheet | null>(null)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [outcome, setOutcome] = useState<BusinessCallSheetOutcome | ''>('')
  const [note, setNote] = useState('')
  const [nextDate, setNextDate] = useState('')
  const [saving, setSaving] = useState(false)
  const [copied, setCopied] = useState(false)

  const load = useCallback(async () => {
    setLoading(true)
    setLoadError(null)
    try {
      const next = await getBusinessCallSheet(companyId)
      setSheet(next)
    } catch (cause) {
      setSheet(null)
      setLoadError(errorText(cause, 'Could not read this call sheet. Try again.'))
    } finally {
      setLoading(false)
    }
  }, [companyId])

  useEffect(() => {
    void load()
  }, [load])

  async function copyNumber() {
    if (!sheet?.phone) return
    setActionError(null)
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(sheet.phone)
      } else {
        const area = document.createElement('textarea')
        area.value = sheet.phone
        area.setAttribute('readonly', '')
        area.style.position = 'fixed'
        area.style.opacity = '0'
        document.body.appendChild(area)
        area.select()
        document.execCommand('copy')
        document.body.removeChild(area)
      }
      setCopied(true)
    } catch {
      setActionError('Could not copy the number. Select it by hand instead.')
    }
  }

  async function submitOutcome(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setActionError(null)
    setNotice(null)
    if (!outcome) {
      setActionError('Choose Interested, Not now, or Do not call again.')
      return
    }
    setSaving(true)
    try {
      const result = await saveBusinessCallSheetOutcome(companyId, {
        outcome,
        note: note.trim(),
        next_date: outcome === 'do_not_call' ? null : nextDate || null,
      })
      if (result.do_not_call) {
        setSheet(null)
        setNotice('Do not call again saved. This company is hidden from call sheets.')
        onChanged?.()
        onHidden?.(result.hidden_reason)
        return
      }
      if (result.sheet) {
        setSheet(result.sheet)
        setOutcome('')
        setNote('')
        setNextDate('')
      }
      setNotice('Outcome saved. The company record and call sheet are updated.')
      onChanged?.()
    } catch (cause) {
      setActionError(errorText(cause, 'Could not save that outcome. Try again.'))
    } finally {
      setSaving(false)
    }
  }

  const phone = sheet?.phone ?? ''
  const telHref = phone ? `tel:${phone.replace(/[^\d+]/g, '')}` : ''
  const busy = loading || saving

  return (
    <div className="cs-sheet" aria-label={sheet ? `Call sheet for ${sheet.company_name}` : 'Call sheet'}>
      <div className="cs-sheet-head">
        <button className="cs-back" onClick={onBack} type="button">
          <BackIcon />
          <span>Call sheets</span>
        </button>
        {sheet && <span className="cs-source">{sheet.source}</span>}
      </div>

      {loading && <p className="empty-state">Loading the call sheet…</p>}

      {loadError && (
        <p className="error-banner" role="alert">
          {loadError}
        </p>
      )}
      {actionError && (
        <p className="error-banner" role="alert">
          {actionError}
        </p>
      )}
      {notice && (
        <p aria-live="polite" className="form-note biz-notice" role="status">
          {notice}
        </p>
      )}

      {sheet && !loading && (
        <>
          <h3 className="cs-company">{sheet.company_name}</h3>

          <div className="cs-call-row">
            {phone ? (
              <>
                <a
                  aria-label={`Call ${sheet.company_name} at ${phone}`}
                  className="cs-call-button"
                  href={telHref}
                >
                  <PhoneIcon />
                  <span>Call</span>
                </a>
                <button
                  className="cs-copy-button"
                  onClick={() => void copyNumber()}
                  type="button"
                >
                  <CopyIcon />
                  <span>{copied ? 'Copied' : 'Copy number'}</span>
                </button>
              </>
            ) : (
              <p className="cs-missing-phone">Ask for the number</p>
            )}
          </div>

          <dl className="cs-facts">
            <div>
              <dt>Contact</dt>
              <dd>{sheet.contact_name || 'Ask for the contact name'}</dd>
            </div>
            <div>
              <dt>Phone</dt>
              <dd>{phone || 'Ask for the number'}</dd>
            </div>
            <div>
              <dt>Source</dt>
              <dd>{sheet.source}</dd>
            </div>
            <div>
              <dt>Site</dt>
              <dd>{sheet.site_status}</dd>
            </div>
            <div>
              <dt>Price</dt>
              <dd>{sheet.price_quoted}</dd>
            </div>
            <div className="cs-fact-wide">
              <dt>Last message</dt>
              <dd>
                {sheet.last_message}
                {sheet.last_message_day ? ` · ${sheet.last_message_day}` : ''}
              </dd>
            </div>
            <div className="cs-fact-wide">
              <dt>Next step</dt>
              <dd className="cs-next-step">{sheet.next_step}</dd>
            </div>
          </dl>

          <section aria-labelledby="cs-before-title" className="cs-block">
            <h4 className="biz-subhead" id="cs-before-title">
              Before the call
            </h4>
            <ol className="cs-points">
              {sheet.talking_points.map((point, index) => (
                <li key={`${sheet.company_id}-point-${index}`}>{point}</li>
              ))}
            </ol>
          </section>

          <section aria-labelledby="cs-after-title" className="cs-block cs-after">
            <h4 className="biz-subhead" id="cs-after-title">
              After the call
            </h4>
            <form className="cs-outcome-form" onSubmit={submitOutcome}>
              <label className="field" htmlFor="cs-outcome">
                <span>Outcome</span>
                <select
                  id="cs-outcome"
                  onChange={(event) =>
                    setOutcome(event.target.value as BusinessCallSheetOutcome | '')
                  }
                  value={outcome}
                >
                  <option value="">Choose an outcome</option>
                  <option value="interested">Interested</option>
                  <option value="not_now">Not now</option>
                  <option value="do_not_call">Do not call again</option>
                </select>
              </label>
              <label className="field" htmlFor="cs-note">
                <span>One line about the call</span>
                <input
                  id="cs-note"
                  maxLength={500}
                  onChange={(event) => setNote(event.target.value)}
                  placeholder="What happened and what they asked for"
                  value={note}
                />
              </label>
              {outcome !== 'do_not_call' && (
                <label className="field" htmlFor="cs-next-date">
                  <span>Next date (optional)</span>
                  <input
                    id="cs-next-date"
                    onChange={(event) => setNextDate(event.target.value)}
                    type="date"
                    value={nextDate}
                  />
                </label>
              )}
              {outcome === 'do_not_call' && (
                <p className="cs-dnc-note">
                  This company will be hidden from call sheets. The reason shows in a small
                  line in the list.
                </p>
              )}
              <div className="cs-form-actions">
                <button className="button button-primary" disabled={busy} type="submit">
                  {saving ? 'Saving…' : 'Save outcome'}
                </button>
              </div>
            </form>
          </section>
        </>
      )}
    </div>
  )
}
