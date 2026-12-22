import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react'
import { Link, useLocation } from 'react-router-dom'
import Icon from '../components/Icon'
import PageHeaderIcon from '../components/PageHeaderIcon'
import CallSheetsPanel from '../components/CallSheetsPanel'
import ResearcherPanel from '../components/ResearcherPanel'
import { useDisplayName } from '../lib/auth'
import {
  ApiError,
  acceptBusinessQuotePrice,
  createBusinessCall,
  createBusinessCompany,
  createBusinessPayment,
  createBusinessTeamMember,
  deleteBusinessCall,
  deleteBusinessCompany,
  deleteBusinessPayment,
  deleteBusinessTeamMember,
  getBusinessDashboard,
  listBusinessCalls,
  listBusinessCompanies,
  listBusinessPayments,
  listBusinessQuotes,
  listBusinessTeam,
  retryBusinessQuote,
  suggestBusinessQuotePrice,
  updateBusinessCompany,
  updateBusinessPayment,
  type BusinessCall,
  type BusinessCallInput,
  type BusinessCallOutcome,
  type BusinessChecklist,
  type BusinessCompany,
  type BusinessCompanyInput,
  type BusinessCompanyStatus,
  type BusinessDashboard,
  type BusinessPayment,
  type BusinessPaymentStatus,
  type BusinessQuote,
  type BusinessQuoteStatus,
  type BusinessTeamMember,
  type BusinessWebsiteStatus,
} from '../lib/api'
import { amountToCents, formatCents } from '../lib/money'
import { useHashScroll } from '../lib/useHashScroll'
import { businessPage } from './destinations'

type StatusFilter = 'all' | BusinessCompanyStatus

type CompanyFormState = {
  company_name: string
  location: string
  services: string
  website_status: BusinessWebsiteStatus
  social_google: string
  social_instagram: string
  social_facebook: string
  phone: string
  email: string
  source: string
  status: BusinessCompanyStatus
  assigned_to: string
  notes: string
}

type CallFormState = {
  company_id: string
  caller_id: string
  called_at: string
  outcome: BusinessCallOutcome | ''
  next_follow_up: string
  notes: string
  checklist: BusinessChecklist
}

type PaymentFormState = {
  company_id: string
  project_name: string
  amount: string
  status: BusinessPaymentStatus
  payment_date: string
  note: string
}

type TeamFormState = {
  name: string
  email: string
}

const STATUS_OPTIONS: { value: BusinessCompanyStatus; label: string }[] = [
  { value: 'new', label: 'New' },
  { value: 'interested', label: 'Interested' },
  { value: 'call_booked', label: 'Call booked' },
  { value: 'sold', label: 'Sold' },
  { value: 'lost', label: 'Lost' },
]

const WEBSITE_OPTIONS: { value: BusinessWebsiteStatus; label: string }[] = [
  { value: 'none', label: 'No website' },
  { value: 'old', label: 'Old website' },
  { value: 'needs_work', label: 'Needs work' },
]

const OUTCOME_OPTIONS: { value: BusinessCallOutcome; label: string }[] = [
  { value: 'no_answer', label: 'No answer' },
  { value: 'decision_maker_reached', label: 'Decision maker reached' },
  { value: 'interested', label: 'Interested' },
  { value: 'not_interested', label: 'Not interested' },
  { value: 'follow_up', label: 'Follow-up' },
  { value: 'sold', label: 'Sold' },
]

const PAYMENT_STATUS_OPTIONS: { value: BusinessPaymentStatus; label: string }[] = [
  { value: 'expected', label: 'Expected' },
  { value: 'invoiced', label: 'Invoiced' },
  { value: 'paid', label: 'Paid' },
]

const QUOTE_STATUS_OPTIONS: { value: BusinessQuoteStatus; label: string }[] = [
  { value: 'new', label: 'New' },
  { value: 'replied', label: 'Replied' },
  { value: 'draft_started', label: 'Draft started' },
]

const CHECKLIST_FIELDS: { key: keyof BusinessChecklist; label: string }[] = [
  { key: 'contacted', label: 'Contacted' },
  { key: 'decision_maker_reached', label: 'Decision maker reached' },
  { key: 'interested', label: 'Interested' },
  { key: 'price_discussed', label: 'Price discussed' },
  { key: 'follow_up_required', label: 'Follow-up required' },
  { key: 'sold', label: 'Sold' },
]

const EMPTY_CHECKLIST: BusinessChecklist = {
  contacted: false,
  decision_maker_reached: false,
  interested: false,
  price_discussed: false,
  follow_up_required: false,
  sold: false,
}

function labelOf<T extends string>(
  options: { value: T; label: string }[],
  value: T,
): string {
  return options.find((option) => option.value === value)?.label ?? value
}

function emptyCompanyForm(): CompanyFormState {
  return {
    company_name: '',
    location: '',
    services: '',
    website_status: 'none',
    social_google: '',
    social_instagram: '',
    social_facebook: '',
    phone: '',
    email: '',
    source: '',
    status: 'new',
    assigned_to: '',
    notes: '',
  }
}

function localToday(): string {
  const now = new Date()
  const month = String(now.getMonth() + 1).padStart(2, '0')
  const day = String(now.getDate()).padStart(2, '0')
  return `${now.getFullYear()}-${month}-${day}`
}

function localDateTime(): string {
  const now = new Date()
  const month = String(now.getMonth() + 1).padStart(2, '0')
  const day = String(now.getDate()).padStart(2, '0')
  const hours = String(now.getHours()).padStart(2, '0')
  const minutes = String(now.getMinutes()).padStart(2, '0')
  return `${now.getFullYear()}-${month}-${day}T${hours}:${minutes}`
}

function emptyCallForm(): CallFormState {
  return {
    company_id: '',
    caller_id: '',
    called_at: localDateTime(),
    outcome: '',
    next_follow_up: '',
    notes: '',
    checklist: { ...EMPTY_CHECKLIST },
  }
}

function emptyPaymentForm(): PaymentFormState {
  return {
    company_id: '',
    project_name: '',
    amount: '',
    status: 'expected',
    payment_date: localToday(),
    note: '',
  }
}

function monthLabel(month: string): string {
  const [year, number] = month.split('-').map(Number)
  if (!year || !number) return month
  return new Date(year, number - 1, 1).toLocaleDateString(undefined, {
    month: 'long',
    year: 'numeric',
  })
}

function formatDate(value: string | null | undefined): string {
  if (!value) return '—'
  const raw = value.slice(0, 10)
  const [year, month, day] = raw.split('-').map(Number)
  if (!year || !month || !day) return raw
  return new Date(year, month - 1, day).toLocaleDateString(undefined, {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
  })
}

function formatDateTime(value: string | null | undefined): string {
  if (!value) return '—'
  const raw = value.replace(' ', 'T')
  if (/(?:Z|[+-]\d{2}:?\d{2})$/i.test(raw)) {
    const parsed = new Date(raw)
    if (!Number.isNaN(parsed.getTime())) {
      return parsed.toLocaleString(undefined, {
        month: 'short',
        day: 'numeric',
        year: 'numeric',
        hour: 'numeric',
        minute: '2-digit',
      })
    }
  }
  const [dayPart, timePart] = raw.split('T')
  const dateLabel = formatDate(dayPart)
  if (!timePart) return dateLabel
  return `${dateLabel} · ${timePart.slice(0, 5)}`
}

function dueLabel(dueDate: string, today: string, overdue = false, daysOverdue = 0): string {
  if (overdue || dueDate < today) {
    const days = daysOverdue > 0 ? daysOverdue : 1
    return `Overdue by ${days} ${days === 1 ? 'day' : 'days'}`
  }
  if (dueDate === today) return 'Due today'
  return `Due ${formatDate(dueDate)}`
}

function errorMessage(cause: unknown, fallback: string): string {
  return cause instanceof ApiError ? cause.message : fallback
}

function quoteNeedsRetry(quote: BusinessQuote): boolean {
  if (
    quote.notification_status === 'failed' ||
    quote.reply_status === 'failed' ||
    quote.draft_status === 'failed' ||
    quote.price_status === 'failed'
  ) {
    return true
  }
  const pending =
    quote.notification_status === 'pending' ||
    quote.reply_status === 'pending' ||
    quote.draft_status === 'pending'
  if (!pending) return false
  const created = Date.parse(quote.created_at)
  return Number.isFinite(created) && Date.now() - created > 2 * 60 * 1000
}

function scrollToForm(id: string): void {
  document.getElementById(id)?.scrollIntoView?.({ behavior: 'smooth', block: 'start' })
}

type QuotePriceDraft = { amount: string; note: string }

function priceCentsToInput(cents: number | null | undefined): string {
  if (cents == null) return ''
  return (cents / 100).toFixed(2)
}

function defaultPriceDraft(quote: BusinessQuote): QuotePriceDraft {
  return {
    amount: priceCentsToInput(quote.accepted_price_cents ?? quote.price_recommended_cents),
    note: quote.accepted_price_note ?? '',
  }
}

function priceLabel(confidence: string): string {
  if (confidence === 'high') return 'High'
  if (confidence === 'medium') return 'Medium'
  if (confidence === 'low') return 'Low'
  return 'Not rated'
}

function QuotePriceBlock({
  quote,
  draft,
  saving,
  suggesting,
  onDraftChange,
  onAccept,
  onSuggest,
}: {
  quote: BusinessQuote
  draft: QuotePriceDraft
  saving: boolean
  suggesting: boolean
  onDraftChange: (changes: Partial<QuotePriceDraft>) => void
  onAccept: () => void
  onSuggest: () => void
}) {
  const currency = quote.price_currency || 'CAD'
  const hasSuggestion =
    quote.price_status === 'ready' && quote.price_recommended_cents != null
  const accepted = quote.accepted_price_cents != null
  return (
    <section
      aria-label={`Price for ${quote.business_name}`}
      className={`biz-price${accepted ? ' is-accepted' : ''}`}
    >
      <div className="biz-price-head">
        <div>
          <h4 className="biz-subhead">Price suggestion</h4>
          <p className="biz-price-source">
            Dynamic from the scope in this request. No fixed packages.
          </p>
        </div>
        <span className={`biz-badge biz-price-badge-${quote.price_status}`}>
          {accepted ? 'Accepted' : hasSuggestion ? 'Suggested' : quote.price_status === 'failed' ? 'Needs a price' : 'Working on it'}
        </span>
      </div>

      {hasSuggestion ? (
        <>
          <div className="biz-price-main">
            <div>
              <p className="biz-price-label">Recommended</p>
              <p className="biz-price-amount">
                {formatCents(quote.price_recommended_cents ?? 0, currency)}
              </p>
            </div>
            <div>
              <p className="biz-price-label">Range</p>
              <p className="biz-price-range">
                {quote.price_low_cents != null && quote.price_high_cents != null
                  ? `${formatCents(quote.price_low_cents, currency)} – ${formatCents(quote.price_high_cents, currency)}`
                  : 'Not available'}
              </p>
            </div>
            <div>
              <p className="biz-price-label">Confidence</p>
              <p className={`biz-price-confidence is-${quote.price_confidence || 'unknown'}`}>
                {priceLabel(quote.price_confidence)}
              </p>
            </div>
          </div>
          {quote.price_reasons.length > 0 && (
            <div className="biz-price-reasons">
              <p className="biz-price-label">Why this range</p>
              <ul>
                {quote.price_reasons.map((reason, index) => (
                  <li key={`${quote.id}-reason-${index}`}>{reason}</li>
                ))}
              </ul>
            </div>
          )}
          {quote.price_confidence_note && (
            <p className="biz-price-confidence-note">{quote.price_confidence_note}</p>
          )}
        </>
      ) : quote.price_status === 'failed' ? (
        <div className="biz-price-missing" role="status">
          <p>
            Nexus could not suggest a price right now. Add a price by hand below,
            or try the suggestion again.
          </p>
          <button
            className="biz-link-button"
            disabled={suggesting}
            onClick={onSuggest}
            type="button"
          >
            {suggesting ? 'Trying again…' : 'Try price again'}
          </button>
        </div>
      ) : (
        <p className="biz-price-pending" role="status">
          Nexus is reading the scope and suggesting a price…
        </p>
      )}

      {accepted && (
        <p className="biz-price-accepted" role="status">
          Accepted price: {formatCents(quote.accepted_price_cents ?? 0, currency)}
          {quote.accepted_price_note ? ` · ${quote.accepted_price_note}` : ''}
        </p>
      )}

      <form
        aria-label={`Set price for ${quote.business_name}`}
        className="biz-price-form"
        onSubmit={(event) => {
          event.preventDefault()
          onAccept()
        }}
      >
        <label htmlFor={`quote-price-amount-${quote.id}`}>
          <span>{accepted ? 'Edit price (CAD)' : 'Accept or edit price (CAD)'}</span>
          <input
            id={`quote-price-amount-${quote.id}`}
            inputMode="decimal"
            onChange={(event) => onDraftChange({ amount: event.target.value })}
            placeholder="e.g. 3400"
            value={draft.amount}
          />
        </label>
        <label
          className="biz-price-note-field"
          htmlFor={`quote-price-note-${quote.id}`}
        >
          <span>Price note</span>
          <input
            id={`quote-price-note-${quote.id}`}
            maxLength={2000}
            onChange={(event) => onDraftChange({ note: event.target.value })}
            placeholder="What the price includes or leaves out"
            value={draft.note}
          />
        </label>
        <button className="button biz-price-save" disabled={saving} type="submit">
          {saving ? 'Saving…' : accepted ? 'Save price' : 'Accept price'}
        </button>
      </form>
    </section>
  )
}

function BusinessPage() {
  const displayName = useDisplayName('Owner')
  const { pathname } = useLocation()
  const basePath = pathname === '/demo' || pathname.startsWith('/demo/') ? '/demo' : ''
  const today = localToday()

  const [companies, setCompanies] = useState<BusinessCompany[]>([])
  const [calls, setCalls] = useState<BusinessCall[]>([])
  const [payments, setPayments] = useState<BusinessPayment[]>([])
  const [quotes, setQuotes] = useState<BusinessQuote[]>([])
  const [team, setTeam] = useState<BusinessTeamMember[]>([])
  const [dashboard, setDashboard] = useState<BusinessDashboard | null>(null)
  const [loading, setLoading] = useState(true)
  useHashScroll(!loading)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  const [retryingQuoteId, setRetryingQuoteId] = useState<string | null>(null)
  const [priceDrafts, setPriceDrafts] = useState<Record<string, QuotePriceDraft>>({})
  const [savingPriceQuoteId, setSavingPriceQuoteId] = useState<string | null>(null)
  const [suggestingPriceQuoteId, setSuggestingPriceQuoteId] = useState<string | null>(null)
  const [researcherAlerts, setResearcherAlerts] = useState(0)

  const [statusFilter, setStatusFilter] = useState<StatusFilter>('all')

  const [companyForm, setCompanyForm] = useState<CompanyFormState>(emptyCompanyForm)
  const [editingCompanyId, setEditingCompanyId] = useState<string | null>(null)
  const [savingCompany, setSavingCompany] = useState(false)

  const [callForm, setCallForm] = useState<CallFormState>(emptyCallForm)
  const [savingCall, setSavingCall] = useState(false)

  const [paymentForm, setPaymentForm] = useState<PaymentFormState>(emptyPaymentForm)
  const [savingPayment, setSavingPayment] = useState(false)

  const [teamForm, setTeamForm] = useState<TeamFormState>({ name: '', email: '' })
  const [savingTeam, setSavingTeam] = useState(false)

  const refresh = useCallback(async () => {
    const date = localToday()
    try {
      const [nextCompanies, nextCalls, nextPayments, nextQuotes, nextTeam, nextDashboard] =
        await Promise.all([
          listBusinessCompanies(date),
          listBusinessCalls(),
          listBusinessPayments(),
          listBusinessQuotes(),
          listBusinessTeam(date),
          getBusinessDashboard(date),
        ])
      setCompanies(nextCompanies)
      setCalls(nextCalls)
      setPayments(nextPayments)
      setQuotes(nextQuotes)
      setTeam(nextTeam)
      setDashboard(nextDashboard)
      setLoadError(null)
    } catch (cause) {
      setCompanies([])
      setCalls([])
      setPayments([])
      setQuotes([])
      setTeam([])
      setDashboard(null)
      setLoadError(
        errorMessage(cause, 'Could not read your business records. Check your connection and try again.'),
      )
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void refresh()
  }, [refresh])

  useEffect(() => {
    const onFocus = () => void refresh()
    window.addEventListener('focus', onFocus)
    return () => window.removeEventListener('focus', onFocus)
  }, [refresh])

  const pipeline = dashboard?.pipeline ?? {
    new: 0,
    interested: 0,
    call_booked: 0,
    sold: 0,
    lost: 0,
    total: 0,
  }
  const revenue = dashboard?.revenue ?? null
  const dueFollowUps = dashboard?.due_follow_ups ?? []
  const newLeads = dashboard?.new_leads_no_call ?? []
  const unpaidPayments = dashboard?.unpaid_payments ?? []
  const newQuotes = quotes.filter((quote) => quote.status === 'new')
  const attentionCount =
    dueFollowUps.length + newLeads.length + unpaidPayments.length + newQuotes.length
  const hasRecords =
    companies.length > 0 ||
    calls.length > 0 ||
    payments.length > 0 ||
    quotes.length > 0 ||
    team.length > 0 ||
    pipeline.total > 0

  const filteredCompanies = useMemo(
    () =>
      statusFilter === 'all'
        ? companies
        : companies.filter((company) => company.status === statusFilter),
    [companies, statusFilter],
  )

  function clearMessages() {
    setNotice(null)
    setActionError(null)
  }

  async function retryQuote(quoteId: string) {
    clearMessages()
    setRetryingQuoteId(quoteId)
    try {
      const updated = await retryBusinessQuote(quoteId)
      setQuotes((current) =>
        current.map((quote) => (quote.id === quoteId ? updated : quote)),
      )
      setNotice('Nexus is retrying the remaining quote steps.')
    } catch (cause) {
      setActionError(errorMessage(cause, 'Could not retry this quote. Try again.'))
    } finally {
      setRetryingQuoteId(null)
    }
  }

  function updatePriceDraft(quote: BusinessQuote, changes: Partial<QuotePriceDraft>) {
    setPriceDrafts((current) => ({
      ...current,
      [quote.id]: { ...(current[quote.id] ?? defaultPriceDraft(quote)), ...changes },
    }))
  }

  async function acceptQuotePrice(quote: BusinessQuote) {
    clearMessages()
    const draft = priceDrafts[quote.id] ?? defaultPriceDraft(quote)
    const cents = amountToCents(draft.amount)
    if (cents === null) {
      setActionError('Write a price of zero or more, for example 3400.')
      return
    }
    setSavingPriceQuoteId(quote.id)
    try {
      const updated = await acceptBusinessQuotePrice(quote.id, {
        amount_cents: cents,
        note: draft.note.trim(),
      })
      setQuotes((current) =>
        current.map((item) => (item.id === quote.id ? updated : item)),
      )
      setPriceDrafts((current) => {
        const next = { ...current }
        delete next[quote.id]
        return next
      })
      setNotice(`Saved the price for ${quote.business_name}.`)
      await refresh()
    } catch (cause) {
      setActionError(errorMessage(cause, 'Could not save that price. Try again.'))
    } finally {
      setSavingPriceQuoteId(null)
    }
  }

  async function retryQuotePrice(quote: BusinessQuote) {
    clearMessages()
    setSuggestingPriceQuoteId(quote.id)
    try {
      const updated = await suggestBusinessQuotePrice(quote.id)
      setQuotes((current) =>
        current.map((item) => (item.id === quote.id ? updated : item)),
      )
      setNotice(
        updated.price_status === 'ready'
          ? 'Nexus suggested a price from the scope.'
          : 'Nexus could not suggest a price. Add a price by hand.',
      )
    } catch (cause) {
      setActionError(errorMessage(cause, 'Could not suggest a price. Try again.'))
    } finally {
      setSuggestingPriceQuoteId(null)
    }
  }

  function startLogCall(companyId: string) {
    clearMessages()
    setCallForm((previous) => ({ ...previous, company_id: companyId }))
    scrollToForm('business-call-form')
  }

  function startEditCompany(company: BusinessCompany) {
    clearMessages()
    setEditingCompanyId(company.id)
    setCompanyForm({
      company_name: company.company_name,
      location: company.location,
      services: company.services,
      website_status: company.website_status,
      social_google: company.social_google,
      social_instagram: company.social_instagram,
      social_facebook: company.social_facebook,
      phone: company.phone,
      email: company.email,
      source: company.source,
      status: company.status,
      assigned_to: company.assigned_to ?? '',
      notes: company.notes,
    })
    scrollToForm('business-company-form')
  }

  function resetCompanyForm() {
    setEditingCompanyId(null)
    setCompanyForm(emptyCompanyForm())
  }

  async function submitCompany(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    clearMessages()
    if (!companyForm.company_name.trim()) {
      setActionError('Write the company name first.')
      return
    }
    const payload: BusinessCompanyInput = {
      company_name: companyForm.company_name.trim(),
      location: companyForm.location.trim(),
      services: companyForm.services.trim(),
      website_status: companyForm.website_status,
      social_google: companyForm.social_google.trim(),
      social_instagram: companyForm.social_instagram.trim(),
      social_facebook: companyForm.social_facebook.trim(),
      phone: companyForm.phone.trim(),
      email: companyForm.email.trim(),
      source: companyForm.source.trim(),
      status: companyForm.status,
      assigned_to: companyForm.assigned_to || null,
      notes: companyForm.notes.trim(),
    }
    setSavingCompany(true)
    try {
      if (editingCompanyId) {
        const updated = await updateBusinessCompany(editingCompanyId, payload)
        setNotice(`Updated ${updated.company_name}.`)
      } else {
        const created = await createBusinessCompany(payload)
        setNotice(`Added ${created.company_name}.`)
      }
      resetCompanyForm()
      await refresh()
    } catch (cause) {
      setActionError(errorMessage(cause, 'Could not save that company.'))
    } finally {
      setSavingCompany(false)
    }
  }

  async function removeCompany(company: BusinessCompany) {
    clearMessages()
    if (typeof window !== 'undefined' && !window.confirm(`Remove ${company.company_name} and its records?`)) {
      return
    }
    try {
      await deleteBusinessCompany(company.id)
      if (editingCompanyId === company.id) resetCompanyForm()
      setCallForm((previous) =>
        previous.company_id === company.id ? { ...previous, company_id: '' } : previous,
      )
      setPaymentForm((previous) =>
        previous.company_id === company.id ? { ...previous, company_id: '' } : previous,
      )
      setNotice(`Removed ${company.company_name}.`)
      await refresh()
    } catch (cause) {
      setActionError(errorMessage(cause, 'Could not remove that company.'))
    }
  }

  function updateChecklist(key: keyof BusinessChecklist, checked: boolean) {
    setCallForm((previous) => ({
      ...previous,
      checklist: { ...previous.checklist, [key]: checked },
    }))
  }

  async function submitCall(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    clearMessages()
    if (!callForm.company_id) {
      setActionError('Choose the company for this call.')
      return
    }
    if (!callForm.outcome) {
      setActionError('Choose the call outcome.')
      return
    }
    const checklist: BusinessChecklist = {
      ...callForm.checklist,
      sold: callForm.outcome === 'sold' ? true : callForm.checklist.sold,
    }
    if (
      !checklist.sold &&
      (callForm.outcome === 'follow_up' || checklist.follow_up_required) &&
      !callForm.next_follow_up
    ) {
      setActionError('Add a next follow-up date for this call.')
      return
    }
    const payload: BusinessCallInput = {
      company_id: callForm.company_id,
      outcome: callForm.outcome,
      notes: callForm.notes.trim(),
      next_follow_up: callForm.outcome === 'sold' ? null : callForm.next_follow_up || null,
      checklist,
      called_at: callForm.called_at || undefined,
    }
    if (callForm.caller_id) {
      payload.caller_id = callForm.caller_id
    } else {
      payload.caller_id = null
      payload.caller_name = displayName || 'Owner'
    }
    setSavingCall(true)
    try {
      const created = await createBusinessCall(payload)
      setNotice(`Call logged for ${created.company_name}.`)
      setCallForm(emptyCallForm())
      await refresh()
    } catch (cause) {
      setActionError(errorMessage(cause, 'Could not save that call.'))
    } finally {
      setSavingCall(false)
    }
  }

  async function removeCall(call: BusinessCall) {
    clearMessages()
    if (typeof window !== 'undefined' && !window.confirm(`Remove the call for ${call.company_name}?`)) {
      return
    }
    try {
      await deleteBusinessCall(call.id)
      setNotice(`Removed the call for ${call.company_name}.`)
      await refresh()
    } catch (cause) {
      setActionError(errorMessage(cause, 'Could not remove that call.'))
    }
  }

  async function submitPayment(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    clearMessages()
    if (companies.length === 0) {
      setActionError('Add a company before recording a payment.')
      return
    }
    if (!paymentForm.company_id) {
      setActionError('Choose the company for this payment.')
      return
    }
    if (!paymentForm.project_name.trim()) {
      setActionError('Write the project name for this payment.')
      return
    }
    const cents = amountToCents(paymentForm.amount)
    if (cents === null) {
      setActionError('Write an amount of zero or more, for example 1500.00.')
      return
    }
    if (!paymentForm.payment_date) {
      setActionError('Choose the payment date.')
      return
    }
    setSavingPayment(true)
    try {
      const created = await createBusinessPayment({
        company_id: paymentForm.company_id,
        project_name: paymentForm.project_name.trim(),
        amount_cents: cents,
        status: paymentForm.status,
        payment_date: paymentForm.payment_date,
        note: paymentForm.note.trim(),
      })
      setNotice(`Recorded payment for ${created.company_name}.`)
      setPaymentForm((previous) => ({
        ...emptyPaymentForm(),
        company_id: previous.company_id,
      }))
      await refresh()
    } catch (cause) {
      setActionError(errorMessage(cause, 'Could not record that payment.'))
    } finally {
      setSavingPayment(false)
    }
  }

  async function setPaymentStatus(
    payment: BusinessPayment,
    status: BusinessPaymentStatus,
    useToday = false,
  ) {
    clearMessages()
    try {
      const changes: { status: BusinessPaymentStatus; payment_date?: string } = { status }
      if (status === 'paid' && useToday) {
        changes.payment_date = localToday()
      }
      await updateBusinessPayment(payment.id, changes)
      setNotice(`Marked ${payment.project_name} as ${labelOf(PAYMENT_STATUS_OPTIONS, status).toLowerCase()}.`)
      await refresh()
    } catch (cause) {
      setActionError(errorMessage(cause, 'Could not update that payment.'))
    }
  }

  async function setPaymentDate(payment: BusinessPayment, date: string) {
    if (!date || date === payment.payment_date) return
    clearMessages()
    try {
      await updateBusinessPayment(payment.id, { payment_date: date })
      setNotice(`Updated the date for ${payment.project_name}.`)
      await refresh()
    } catch (cause) {
      setActionError(errorMessage(cause, 'Could not update that payment date.'))
    }
  }

  async function removePayment(payment: BusinessPayment) {
    clearMessages()
    if (typeof window !== 'undefined' && !window.confirm(`Remove the payment for ${payment.project_name}?`)) {
      return
    }
    try {
      await deleteBusinessPayment(payment.id)
      setNotice(`Removed the payment for ${payment.project_name}.`)
      await refresh()
    } catch (cause) {
      setActionError(errorMessage(cause, 'Could not remove that payment.'))
    }
  }

  async function submitTeamMember(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    clearMessages()
    const name = teamForm.name.trim()
    const email = teamForm.email.trim()
    if (!name) {
      setActionError('Write the team member’s name.')
      return
    }
    if (!email || !email.includes('@')) {
      setActionError('Write an email address like name@example.com.')
      return
    }
    setSavingTeam(true)
    try {
      const created = await createBusinessTeamMember({ name, email })
      setNotice(`Added ${created.name} to the team.`)
      setTeamForm({ name: '', email: '' })
      await refresh()
    } catch (cause) {
      setActionError(errorMessage(cause, 'Could not add that team member.'))
    } finally {
      setSavingTeam(false)
    }
  }

  async function removeTeamMember(member: BusinessTeamMember) {
    clearMessages()
    if (typeof window !== 'undefined' && !window.confirm(`Remove ${member.name} from the team?`)) {
      return
    }
    try {
      await deleteBusinessTeamMember(member.id)
      setCallForm((previous) =>
        previous.caller_id === member.id ? { ...previous, caller_id: '' } : previous,
      )
      setNotice(`Removed ${member.name} from the team.`)
      await refresh()
    } catch (cause) {
      setActionError(errorMessage(cause, 'Could not remove that team member.'))
    }
  }

  return (
    <section aria-labelledby="business-title" className="section-page business-page">
      <header className="section-hero">
        <PageHeaderIcon page={businessPage} />
        <p className="eyebrow">Business</p>
        <div className="section-title-row">
          <h1 className="section-heading" id="business-title">
            Business
          </h1>
          <span className="status-pill">Live · your records</span>
        </div>
        <p className="section-lede">
          Track companies, calls, follow-ups and payments in one place. Every number on this
          page is counted from the records you add. Nothing is seeded or estimated.
        </p>
        <div aria-label="Business shortcuts" className="biz-actions">
          <a className="biz-action" href="#business-researcher">
            <Icon name="search" size={16} />
            <span>
              Researcher
              {researcherAlerts > 0
                ? ` · ${researcherAlerts} reply alert${researcherAlerts === 1 ? '' : 's'}`
                : ''}
            </span>
          </a>
          <a className="biz-action" href="#business-quotes">
            <Icon name="mail" size={16} />
            <span>Quote requests</span>
          </a>
          <a className="biz-action" href="#business-call-sheets">
            <Icon name="phone" size={16} />
            <span>Call sheets</span>
          </a>
          <a className="biz-action" href="#business-company-form">
            <Icon name="briefcase" size={16} />
            <span>Add a company</span>
          </a>
          <a className="biz-action" href="#business-call-form">
            <Icon name="phone" size={16} />
            <span>Log a call</span>
          </a>
          <a className="biz-action" href="#business-payment-form">
            <Icon name="credit-card" size={16} />
            <span>Record a payment</span>
          </a>
          <a className="biz-action" href="#business-team-form">
            <Icon name="users" size={16} />
            <span>Add a team member</span>
          </a>
        </div>
      </header>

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
      {researcherAlerts > 0 && (
        <p className="form-note biz-notice" role="status">
          <a href="#business-researcher">
            {researcherAlerts} Researcher repl{researcherAlerts === 1 ? 'y' : 'ies'} need
            {researcherAlerts === 1 ? 's' : ''} your attention.
          </a>
        </p>
      )}

      {loading ? (
        <p className="empty-state">Loading your business records…</p>
      ) : (
        <>
          <section aria-labelledby="business-attention-title" className="panel biz-attention">
            <div className="panel-head">
              <div>
                <h2 className="panel-title" id="business-attention-title">
                  Needs attention
                </h2>
                <p className="panel-note">
                  Follow-ups due today or overdue, new leads with no call, and unpaid payments.
                </p>
              </div>
              {attentionCount > 0 && <span className="panel-tag">{attentionCount} open</span>}
            </div>

            {!hasRecords ? (
              <div className="biz-onboard">
                <p className="empty-state">
                  Start with one company. Add its contact details, add a team member if someone
                  else makes calls, then log the first call with a follow-up date.
                </p>
                <div className="biz-onboard-actions">
                  <a className="button button-primary" href="#business-company-form">
                    Add your first company
                  </a>
                  <a className="button button-quiet" href="#business-team-form">
                    Add a team member
                  </a>
                </div>
              </div>
            ) : attentionCount === 0 ? (
              <p className="empty-state">
                You are caught up. No follow-up is due, every new lead has a call, and no
                payment is unpaid.
              </p>
            ) : (
              <div className="biz-attention-grid">
                <div className="biz-attention-block">
                  <h3 className="biz-subhead">
                    Follow-ups due <span className="biz-count">{dueFollowUps.length}</span>
                  </h3>
                  {dueFollowUps.length === 0 ? (
                    <p className="biz-muted">No follow-ups are due today or overdue.</p>
                  ) : (
                    <ul className="biz-rows">
                      {dueFollowUps.map((item) => (
                        <li
                          className={`biz-row${item.overdue ? ' biz-row-alert' : ''}`}
                          key={`${item.company_id}-${item.due_date}`}
                        >
                          <div className="biz-row-main">
                            <p className="biz-row-title">{item.company_name}</p>
                            <p className="biz-row-meta">Caller: {item.caller_name}</p>
                            <p className={`biz-row-meta biz-due${item.overdue ? ' is-overdue' : ''}`}>
                              {dueLabel(item.due_date, today, item.overdue, item.days_overdue)}
                            </p>
                          </div>
                          <button
                            aria-label={`Log a call for ${item.company_name}`}
                            className="button button-quiet biz-small-button"
                            onClick={() => startLogCall(item.company_id)}
                            type="button"
                          >
                            Log call
                          </button>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>

                <div className="biz-attention-block">
                  <h3 className="biz-subhead">
                    New leads with no call <span className="biz-count">{newLeads.length}</span>
                  </h3>
                  {newLeads.length === 0 ? (
                    <p className="biz-muted">Every new lead has at least one call.</p>
                  ) : (
                    <ul className="biz-rows">
                      {newLeads.map((lead) => (
                        <li className="biz-row" key={lead.id}>
                          <div className="biz-row-main">
                            <p className="biz-row-title">{lead.company_name}</p>
                            <p className="biz-row-meta">
                              {lead.location || 'No location added'} ·{' '}
                              {lead.assigned_to_name ? `Owner: ${lead.assigned_to_name}` : 'Unassigned'}
                            </p>
                          </div>
                          <button
                            aria-label={`Log the first call for ${lead.company_name}`}
                            className="button button-quiet biz-small-button"
                            onClick={() => startLogCall(lead.id)}
                            type="button"
                          >
                            Log call
                          </button>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>

                <div className="biz-attention-block">
                  <h3 className="biz-subhead">
                    New quote requests <span className="biz-count">{newQuotes.length}</span>
                  </h3>
                  {newQuotes.length === 0 ? (
                    <p className="biz-muted">No new quote requests are waiting.</p>
                  ) : (
                    <ul className="biz-rows">
                      {newQuotes.map((quote) => (
                        <li className="biz-row" key={quote.id}>
                          <div className="biz-row-main">
                            <p className="biz-row-title">{quote.business_name}</p>
                            <p className="biz-row-meta">
                              {quote.name} · {quote.email}
                            </p>
                          </div>
                          <a className="button button-quiet biz-small-button" href="#business-quotes">
                            View quote
                          </a>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>

                <div className="biz-attention-block">
                  <h3 className="biz-subhead">
                    Unpaid payments <span className="biz-count">{unpaidPayments.length}</span>
                  </h3>
                  {unpaidPayments.length === 0 ? (
                    <p className="biz-muted">No payments are waiting to be paid.</p>
                  ) : (
                    <ul className="biz-rows">
                      {unpaidPayments.map((payment) => (
                        <li className="biz-row" key={payment.id}>
                          <div className="biz-row-main">
                            <p className="biz-row-title">
                              {payment.project_name} · {formatCents(payment.amount_cents)}
                            </p>
                            <p className="biz-row-meta">
                              {payment.company_name} ·{' '}
                              {labelOf(PAYMENT_STATUS_OPTIONS, payment.status)} ·{' '}
                              {formatDate(payment.payment_date)}
                            </p>
                          </div>
                          <button
                            aria-label={`Mark ${payment.project_name} as paid`}
                            className="button button-quiet biz-small-button"
                            onClick={() => void setPaymentStatus(payment, 'paid', true)}
                            type="button"
                          >
                            Mark paid
                          </button>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              </div>
            )}
          </section>

          <CallSheetsPanel onChanged={() => void refresh()} />

          <ResearcherPanel
            basePath={basePath}
            onChanged={() => void refresh()}
            onAlerts={setResearcherAlerts}
          />

          <section
            aria-labelledby="business-quotes-title"
            className="panel biz-panel"
            id="business-quotes"
          >
            <div className="panel-head biz-panel-head">
              <div>
                <h2 className="panel-title" id="business-quotes-title">
                  Quote requests
                </h2>
                <p className="panel-note">
                  Quotes from the tzhhmsites site. Nexus saves each one, emails the
                  studio, replies to the customer and starts a built-site draft.
                </p>
              </div>
              <div className="biz-quote-head-actions">
                <button
                  className="button button-quiet biz-small-button"
                  onClick={() => void refresh()}
                  type="button"
                >
                  Refresh
                </button>
                {quotes.length > 0 && (
                  <span className="panel-tag">
                    {quotes.length} {quotes.length === 1 ? 'quote' : 'quotes'}
                  </span>
                )}
              </div>
            </div>

            {quotes.length === 0 ? (
              <p className="empty-state">
                No quote requests yet. New quotes from the tzhhmsites site will appear
                here automatically with what Nexus did.
              </p>
            ) : (
              <ul className="biz-rows biz-quote-list">
                {quotes.map((quote) => (
                  <li key={quote.id}>
                    <article
                      aria-label={`Quote from ${quote.name} at ${quote.business_name}`}
                      className="biz-quote"
                      id={`quote-${quote.id}`}
                    >
                      <div className="biz-quote-head">
                        <div className="biz-row-main">
                          <h3 className="biz-row-title">{quote.business_name}</h3>
                          <p className="biz-row-meta">
                            {quote.name} · {quote.email}
                            {quote.phone ? ` · ${quote.phone}` : ''} ·{' '}
                            {formatDateTime(quote.created_at)}
                          </p>
                        </div>
                        <span className={`biz-badge biz-quote-status-${quote.status}`}>
                          {labelOf(QUOTE_STATUS_OPTIONS, quote.status)}
                        </span>
                      </div>

                      <p className="biz-row-text">{quote.need}</p>

                      <QuotePriceBlock
                        draft={priceDrafts[quote.id] ?? defaultPriceDraft(quote)}
                        onAccept={() => void acceptQuotePrice(quote)}
                        onDraftChange={(changes) => updatePriceDraft(quote, changes)}
                        onSuggest={() => void retryQuotePrice(quote)}
                        quote={quote}
                        saving={savingPriceQuoteId === quote.id}
                        suggesting={suggestingPriceQuoteId === quote.id}
                      />

                      <dl className="biz-facts biz-quote-facts">
                        <div>
                          <dt>Budget</dt>
                          <dd>{quote.budget || 'Not provided'}</dd>
                        </div>
                        <div>
                          <dt>Source</dt>
                          <dd>{quote.source || 'tzhhmsites quote form'}</dd>
                        </div>
                        <div>
                          <dt>Notification</dt>
                          <dd>
                            {quote.notification_status === 'sent'
                              ? 'Sent to tzhhmsites@agentmail.to'
                              : quote.notification_status === 'failed'
                                ? `Failed: ${quote.notification_error || 'Unknown error'}`
                                : 'Pending'}
                          </dd>
                        </div>
                        <div>
                          <dt>Customer reply</dt>
                          <dd>
                            {quote.reply_status === 'sent'
                              ? 'Sent'
                              : quote.reply_status === 'failed'
                                ? `Failed: ${quote.reply_error || 'Unknown error'}`
                                : 'Pending'}
                          </dd>
                        </div>
                        <div>
                          <dt>Built-site draft</dt>
                          <dd>
                            {quote.draft_status === 'started'
                              ? 'Started'
                              : quote.draft_status === 'failed'
                                ? `Failed: ${quote.draft_error || 'Unknown error'}`
                                : 'Pending'}
                          </dd>
                        </div>
                      </dl>

                      {quote.reply_body && (
                        <details className="biz-quote-reply">
                          <summary>View reply sent</summary>
                          <p>{quote.reply_body}</p>
                        </details>
                      )}

                      {quote.activity.length > 0 && (
                        <div className="biz-quote-activity">
                          <h4 className="biz-subhead">What Nexus did</h4>
                          <ol className="biz-quote-log">
                            {quote.activity.map((item, index) => (
                              <li
                                className={`biz-quote-log-item${item.status === 'failed' ? ' is-failed' : ''}`}
                                key={`${item.at}-${index}`}
                              >
                                <span className="biz-quote-log-time">
                                  {formatDateTime(item.at)}
                                </span>
                                <span className="biz-quote-log-action">{item.action}</span>
                                {item.detail && (
                                  <span className="biz-quote-log-detail">{item.detail}</span>
                                )}
                              </li>
                            ))}
                          </ol>
                        </div>
                      )}

                      <div className="biz-row-actions">
                        {quote.built_site_id && (
                          <Link
                            className="biz-link-button"
                            to={`${basePath}/websites?site=${encodeURIComponent(quote.built_site_id)}`}
                          >
                            {quote.built_site_draft === false ? 'Open site' : 'Open draft'}
                          </Link>
                        )}
                        {quote.company_id && (
                          <a className="biz-link-button" href="#business-companies">
                            View company
                          </a>
                        )}
                        {quoteNeedsRetry(quote) && (
                          <button
                            className="biz-link-button"
                            disabled={retryingQuoteId === quote.id}
                            onClick={() => void retryQuote(quote.id)}
                            type="button"
                          >
                            {retryingQuoteId === quote.id
                              ? 'Retrying…'
                              : 'Retry Nexus steps'}
                          </button>
                        )}
                      </div>
                    </article>
                  </li>
                ))}
              </ul>
            )}
          </section>

          <div className="biz-summary-grid">
            <section aria-labelledby="business-pipeline-title" className="panel">
              <div className="panel-head">
                <h2 className="panel-title" id="business-pipeline-title">
                  Pipeline
                </h2>
                <span className="panel-tag">
                  {pipeline.total} {pipeline.total === 1 ? 'company' : 'companies'}
                </span>
              </div>
              <div aria-label="Pipeline counts by status" className="biz-pipeline" role="group">
                {STATUS_OPTIONS.map((option) => (
                  <button
                    aria-pressed={statusFilter === option.value}
                    className={`biz-stage${statusFilter === option.value ? ' is-active' : ''}`}
                    key={option.value}
                    onClick={() => {
                      setStatusFilter((previous) =>
                        previous === option.value ? 'all' : option.value,
                      )
                      scrollToForm('business-companies')
                    }}
                    type="button"
                  >
                    <span className="biz-stage-value">{pipeline[option.value]}</span>
                    <span className="biz-stage-label">{option.label}</span>
                  </button>
                ))}
              </div>
              <p className="panel-note">Select a stage to filter the company list.</p>
            </section>

            <section aria-labelledby="business-revenue-title" className="panel">
              <div className="panel-head">
                <h2 className="panel-title" id="business-revenue-title">
                  Revenue
                </h2>
                <span className="panel-tag">{revenue ? monthLabel(revenue.month) : 'This month'}</span>
              </div>
              {revenue ? (
                <>
                  <dl className="biz-money">
                    <div>
                      <dt>This month</dt>
                      <dd>{formatCents(revenue.this_month_cents)}</dd>
                    </div>
                    <div>
                      <dt>{monthLabel(revenue.last_month)}</dt>
                      <dd>{formatCents(revenue.last_month_cents)}</dd>
                    </div>
                    <div className="biz-money-unpaid">
                      <dt>Unpaid total</dt>
                      <dd>{formatCents(revenue.unpaid_cents)}</dd>
                    </div>
                  </dl>
                  <p className="panel-note">
                    Expected {formatCents(revenue.expected_cents)} · Invoiced{' '}
                    {formatCents(revenue.invoiced_cents)}. Paid payments count in the month of
                    their payment date.
                  </p>
                </>
              ) : (
                <p className="empty-state">Revenue is unavailable until your records load.</p>
              )}
            </section>
          </div>

          <section
            aria-labelledby="business-companies-title"
            className="panel biz-panel"
            id="business-companies"
          >
            <div className="panel-head biz-panel-head">
              <div>
                <h2 className="panel-title" id="business-companies-title">
                  Companies
                </h2>
                <p className="panel-note">
                  One record per company, with its public contact details, website status,
                  owner and notes.
                </p>
              </div>
              <label className="biz-inline-field" htmlFor="business-status-filter">
                <span>Show</span>
                <select
                  id="business-status-filter"
                  onChange={(event) => setStatusFilter(event.target.value as StatusFilter)}
                  value={statusFilter}
                >
                  <option value="all">All statuses</option>
                  {STATUS_OPTIONS.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </select>
              </label>
            </div>

            {companies.length === 0 ? (
              <p className="empty-state">
                No companies yet. Add the first company with the form below. A name is enough
                to start; you can fill in the rest later.
              </p>
            ) : filteredCompanies.length === 0 ? (
              <p className="empty-state">
                No companies have this status. Choose “All statuses” to see every company.
              </p>
            ) : (
              <ul className="biz-rows biz-company-list">
                {filteredCompanies.map((company) => (
                  <li key={company.id}>
                    <article aria-label={company.company_name} className="biz-company">
                      <div className="biz-company-head">
                        <div className="biz-row-main">
                          <h3 className="biz-row-title">{company.company_name}</h3>
                          <p className="biz-row-meta">
                            {[company.location, company.services].filter(Boolean).join(' · ') ||
                              'No location or services added'}
                          </p>
                        </div>
                        <span className={`biz-badge biz-status-${company.status}`}>
                          {labelOf(STATUS_OPTIONS, company.status)}
                        </span>
                      </div>

                      <dl className="biz-facts">
                        <div>
                          <dt>Website</dt>
                          <dd>{labelOf(WEBSITE_OPTIONS, company.website_status)}</dd>
                        </div>
                        {company.accepted_price_cents != null && (
                          <div>
                            <dt>Agreed price</dt>
                            <dd>
                              {formatCents(
                                company.accepted_price_cents,
                                company.accepted_price_currency || 'CAD',
                              )}
                              {company.accepted_price_note
                                ? ` · ${company.accepted_price_note}`
                                : ''}
                            </dd>
                          </div>
                        )}
                        <div>
                          <dt>Owner</dt>
                          <dd>{company.assigned_to_name ?? 'Unassigned'}</dd>
                        </div>
                        <div>
                          <dt>Contact</dt>
                          <dd>
                            {[company.phone, company.email].filter(Boolean).join(' · ') ||
                              'None added'}
                          </dd>
                        </div>
                        <div>
                          <dt>Next follow-up</dt>
                          <dd>
                            {company.next_follow_up ? (
                              <span className={company.follow_up_overdue ? 'biz-due is-overdue' : ''}>
                                {formatDate(company.next_follow_up)}
                                {company.follow_up_overdue ? ' · overdue' : ''}
                              </span>
                            ) : (
                              'None'
                            )}
                          </dd>
                        </div>
                      </dl>

                      <details className="biz-details">
                        <summary>More details</summary>
                        <dl className="biz-facts biz-facts-more">
                          <div>
                            <dt>Source</dt>
                            <dd>{company.source || 'Not recorded'}</dd>
                          </div>
                          <div>
                            <dt>Google</dt>
                            <dd>{company.social_google || 'Not added'}</dd>
                          </div>
                          <div>
                            <dt>Instagram</dt>
                            <dd>{company.social_instagram || 'Not added'}</dd>
                          </div>
                          <div>
                            <dt>Facebook</dt>
                            <dd>{company.social_facebook || 'Not added'}</dd>
                          </div>
                          <div>
                            <dt>Services</dt>
                            <dd>{company.services || 'Not recorded'}</dd>
                          </div>
                          <div>
                            <dt>Calls</dt>
                            <dd>
                              {company.call_count}
                              {company.last_called_at
                                ? ` · last ${formatDateTime(company.last_called_at)}`
                                : ''}
                            </dd>
                          </div>
                          <div>
                            <dt>Added</dt>
                            <dd>{formatDate(company.created_at)}</dd>
                          </div>
                          <div>
                            <dt>Last touched</dt>
                            <dd>{formatDateTime(company.last_touched_at)}</dd>
                          </div>
                          <div className="biz-fact-wide">
                            <dt>Notes</dt>
                            <dd>{company.notes || 'No notes yet'}</dd>
                          </div>
                        </dl>
                      </details>

                      <div className="biz-row-actions">
                        <button
                          aria-label={`Log a call for ${company.company_name}`}
                          className="biz-link-button"
                          onClick={() => startLogCall(company.id)}
                          type="button"
                        >
                          Log call
                        </button>
                        <button
                          aria-label={`Edit ${company.company_name}`}
                          className="biz-link-button"
                          onClick={() => startEditCompany(company)}
                          type="button"
                        >
                          Edit
                        </button>
                        <button
                          aria-label={`Remove ${company.company_name}`}
                          className="biz-link-button biz-danger"
                          onClick={() => void removeCompany(company)}
                          type="button"
                        >
                          Remove
                        </button>
                      </div>
                    </article>
                  </li>
                ))}
              </ul>
            )}

            <form
              aria-labelledby="business-company-form-title"
              className="biz-form biz-form-block"
              id="business-company-form"
              onSubmit={submitCompany}
            >
              <div className="biz-form-head">
                <h3 className="biz-subhead" id="business-company-form-title">
                  {editingCompanyId ? 'Edit company' : 'Add a company'}
                </h3>
                {editingCompanyId && (
                  <button className="button button-quiet" onClick={resetCompanyForm} type="button">
                    Cancel edit
                  </button>
                )}
              </div>
              <div className="form-grid biz-form-grid">
                <label className="field" htmlFor="company-name">
                  <span>Company name</span>
                  <input
                    id="company-name"
                    maxLength={160}
                    onChange={(event) =>
                      setCompanyForm((previous) => ({
                        ...previous,
                        company_name: event.target.value,
                      }))
                    }
                    placeholder="Northwind Bakery"
                    required
                    value={companyForm.company_name}
                  />
                </label>
                <label className="field" htmlFor="company-location">
                  <span>Location</span>
                  <input
                    id="company-location"
                    maxLength={200}
                    onChange={(event) =>
                      setCompanyForm((previous) => ({
                        ...previous,
                        location: event.target.value,
                      }))
                    }
                    placeholder="Halifax, NS"
                    value={companyForm.location}
                  />
                </label>
                <label className="field field-wide" htmlFor="company-services">
                  <span>Services</span>
                  <input
                    id="company-services"
                    maxLength={1000}
                    onChange={(event) =>
                      setCompanyForm((previous) => ({
                        ...previous,
                        services: event.target.value,
                      }))
                    }
                    placeholder="Bread, pastries, custom cakes"
                    value={companyForm.services}
                  />
                </label>
                <label className="field" htmlFor="company-website">
                  <span>Website status</span>
                  <select
                    id="company-website"
                    onChange={(event) =>
                      setCompanyForm((previous) => ({
                        ...previous,
                        website_status: event.target.value as BusinessWebsiteStatus,
                      }))
                    }
                    value={companyForm.website_status}
                  >
                    {WEBSITE_OPTIONS.map((option) => (
                      <option key={option.value} value={option.value}>
                        {option.label}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="field" htmlFor="company-phone">
                  <span>Phone</span>
                  <input
                    id="company-phone"
                    maxLength={80}
                    onChange={(event) =>
                      setCompanyForm((previous) => ({
                        ...previous,
                        phone: event.target.value,
                      }))
                    }
                    placeholder="+1 902 555 0100"
                    value={companyForm.phone}
                  />
                </label>
                <label className="field" htmlFor="company-email">
                  <span>Email</span>
                  <input
                    id="company-email"
                    maxLength={200}
                    onChange={(event) =>
                      setCompanyForm((previous) => ({
                        ...previous,
                        email: event.target.value,
                      }))
                    }
                    placeholder="hello@example.com"
                    type="email"
                    value={companyForm.email}
                  />
                </label>
                <label className="field" htmlFor="company-source">
                  <span>Source</span>
                  <input
                    id="company-source"
                    maxLength={160}
                    onChange={(event) =>
                      setCompanyForm((previous) => ({
                        ...previous,
                        source: event.target.value,
                      }))
                    }
                    placeholder="Walk-in, referral, Google Maps"
                    value={companyForm.source}
                  />
                </label>
                <label className="field" htmlFor="company-status">
                  <span>Status</span>
                  <select
                    id="company-status"
                    onChange={(event) =>
                      setCompanyForm((previous) => ({
                        ...previous,
                        status: event.target.value as BusinessCompanyStatus,
                      }))
                    }
                    value={companyForm.status}
                  >
                    {STATUS_OPTIONS.map((option) => (
                      <option key={option.value} value={option.value}>
                        {option.label}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="field" htmlFor="company-assigned">
                  <span>Assigned owner</span>
                  <select
                    id="company-assigned"
                    onChange={(event) =>
                      setCompanyForm((previous) => ({
                        ...previous,
                        assigned_to: event.target.value,
                      }))
                    }
                    value={companyForm.assigned_to}
                  >
                    <option value="">Unassigned</option>
                    {team.map((member) => (
                      <option key={member.id} value={member.id}>
                        {member.name}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="field field-wide" htmlFor="company-notes">
                  <span>Notes</span>
                  <textarea
                    id="company-notes"
                    maxLength={10000}
                    onChange={(event) =>
                      setCompanyForm((previous) => ({
                        ...previous,
                        notes: event.target.value,
                      }))
                    }
                    placeholder="Best time to call, who makes the decision, anything useful."
                    rows={3}
                    value={companyForm.notes}
                  />
                </label>
              </div>

              <details className="biz-details biz-form-more">
                <summary>Social profiles</summary>
                <div className="form-grid biz-form-grid">
                  <label className="field" htmlFor="company-google">
                    <span>Google profile</span>
                    <input
                      id="company-google"
                      maxLength={500}
                      onChange={(event) =>
                        setCompanyForm((previous) => ({
                          ...previous,
                          social_google: event.target.value,
                        }))
                      }
                      placeholder="Link or handle"
                      value={companyForm.social_google}
                    />
                  </label>
                  <label className="field" htmlFor="company-instagram">
                    <span>Instagram</span>
                    <input
                      id="company-instagram"
                      maxLength={500}
                      onChange={(event) =>
                        setCompanyForm((previous) => ({
                          ...previous,
                          social_instagram: event.target.value,
                        }))
                      }
                      placeholder="Link or handle"
                      value={companyForm.social_instagram}
                    />
                  </label>
                  <label className="field" htmlFor="company-facebook">
                    <span>Facebook</span>
                    <input
                      id="company-facebook"
                      maxLength={500}
                      onChange={(event) =>
                        setCompanyForm((previous) => ({
                          ...previous,
                          social_facebook: event.target.value,
                        }))
                      }
                      placeholder="Link or handle"
                      value={companyForm.social_facebook}
                    />
                  </label>
                </div>
              </details>

              <div className="form-actions">
                <button className="button button-primary" disabled={savingCompany} type="submit">
                  {savingCompany ? 'Saving…' : editingCompanyId ? 'Save company' : 'Add company'}
                </button>
              </div>
            </form>
          </section>

          <section aria-labelledby="business-calls-title" className="panel biz-panel">
            <div className="panel-head">
              <div>
                <h2 className="panel-title" id="business-calls-title">
                  Calls
                </h2>
                <p className="panel-note">
                  Record who called, what happened and when the next follow-up is due.
                </p>
              </div>
              <span className="panel-tag">
                {calls.length} {calls.length === 1 ? 'call' : 'calls'} logged
              </span>
            </div>

            <div className="biz-split">
              <form
                aria-labelledby="business-call-form-title"
                className="biz-form"
                id="business-call-form"
                onSubmit={submitCall}
              >
                <h3 className="biz-subhead" id="business-call-form-title">
                  Log a call
                </h3>
                <div className="form-grid biz-form-grid">
                  <label className="field" htmlFor="call-company">
                    <span>Company</span>
                    <select
                      id="call-company"
                      onChange={(event) =>
                        setCallForm((previous) => ({
                          ...previous,
                          company_id: event.target.value,
                        }))
                      }
                      value={callForm.company_id}
                    >
                      <option value="">Choose a company</option>
                      {companies.map((company) => (
                        <option key={company.id} value={company.id}>
                          {company.company_name}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="field" htmlFor="call-caller">
                    <span>Caller</span>
                    <select
                      id="call-caller"
                      onChange={(event) =>
                        setCallForm((previous) => ({
                          ...previous,
                          caller_id: event.target.value,
                        }))
                      }
                      value={callForm.caller_id}
                    >
                      <option value="">Me ({displayName})</option>
                      {team.map((member) => (
                        <option key={member.id} value={member.id}>
                          {member.name}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="field" htmlFor="call-date">
                    <span>Date and time</span>
                    <input
                      id="call-date"
                      onChange={(event) =>
                        setCallForm((previous) => ({
                          ...previous,
                          called_at: event.target.value,
                        }))
                      }
                      type="datetime-local"
                      value={callForm.called_at}
                    />
                  </label>
                  <label className="field" htmlFor="call-outcome">
                    <span>Outcome</span>
                    <select
                      id="call-outcome"
                      onChange={(event) => {
                        const outcome = event.target.value as CallFormState['outcome']
                        setCallForm((previous) => ({
                          ...previous,
                          outcome,
                          next_follow_up: outcome === 'sold' ? '' : previous.next_follow_up,
                          checklist:
                            outcome === 'sold'
                              ? { ...previous.checklist, sold: true }
                              : previous.checklist,
                        }))
                      }}
                      value={callForm.outcome}
                    >
                      <option value="">Choose an outcome</option>
                      {OUTCOME_OPTIONS.map((option) => (
                        <option key={option.value} value={option.value}>
                          {option.label}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="field" htmlFor="call-follow-up">
                    <span>Next follow-up date</span>
                    <input
                      disabled={callForm.outcome === 'sold'}
                      id="call-follow-up"
                      onChange={(event) =>
                        setCallForm((previous) => ({
                          ...previous,
                          next_follow_up: event.target.value,
                        }))
                      }
                      type="date"
                      value={callForm.next_follow_up}
                    />
                  </label>
                  <label className="field field-wide" htmlFor="call-notes">
                    <span>Short notes</span>
                    <textarea
                      id="call-notes"
                      maxLength={4000}
                      onChange={(event) =>
                        setCallForm((previous) => ({
                          ...previous,
                          notes: event.target.value,
                        }))
                      }
                      placeholder="What was said, and what happens next."
                      rows={2}
                      value={callForm.notes}
                    />
                  </label>
                </div>

                <fieldset className="biz-checklist">
                  <legend>Call checklist</legend>
                  <div className="biz-check-grid">
                    {CHECKLIST_FIELDS.map((item) => (
                      <label className="biz-check" key={item.key}>
                        <input
                          checked={callForm.checklist[item.key]}
                          onChange={(event) => updateChecklist(item.key, event.target.checked)}
                          type="checkbox"
                        />
                        <span>{item.label}</span>
                      </label>
                    ))}
                  </div>
                </fieldset>

                <div className="form-actions">
                  <button
                    className="button button-primary"
                    disabled={savingCall || companies.length === 0}
                    type="submit"
                  >
                    {savingCall ? 'Saving…' : 'Log call'}
                  </button>
                  {companies.length === 0 && (
                    <p className="panel-note">Add a company first, then log a call for it.</p>
                  )}
                </div>
              </form>

              <div className="biz-list-block">
                <h3 className="biz-subhead">Recent calls</h3>
                {calls.length === 0 ? (
                  <p className="empty-state">
                    No calls logged yet. Choose a company in the form and record what happened.
                  </p>
                ) : (
                  <ul className="biz-rows biz-scroll-list">
                    {calls.map((call) => {
                      const checked = CHECKLIST_FIELDS.filter(
                        (item) => call.checklist[item.key],
                      ).map((item) => item.label)
                      return (
                        <li className="biz-row" key={call.id}>
                          <div className="biz-row-main">
                            <p className="biz-row-title">
                              {call.company_name}{' '}
                              <span className={`biz-badge biz-outcome-${call.outcome}`}>
                                {labelOf(OUTCOME_OPTIONS, call.outcome)}
                              </span>
                            </p>
                            <p className="biz-row-meta">
                              {call.caller_name} · {formatDateTime(call.called_at)}
                            </p>
                            {call.next_follow_up && (
                              <p className="biz-row-meta">
                                Follow-up {formatDate(call.next_follow_up)}
                              </p>
                            )}
                            {call.notes && <p className="biz-row-text">{call.notes}</p>}
                            {checked.length > 0 && (
                              <p className="biz-row-meta">Checked: {checked.join(' · ')}</p>
                            )}
                          </div>
                          <button
                            aria-label={`Remove call for ${call.company_name}`}
                            className="biz-link-button biz-danger"
                            onClick={() => void removeCall(call)}
                            type="button"
                          >
                            Remove
                          </button>
                        </li>
                      )
                    })}
                  </ul>
                )}
              </div>
            </div>
          </section>

          <section aria-labelledby="business-payments-title" className="panel biz-panel">
            <div className="panel-head">
              <div>
                <h2 className="panel-title" id="business-payments-title">
                  Payments
                </h2>
                <p className="panel-note">
                  Tie each payment to a company and a sold project. Revenue totals update
                  from these records.
                </p>
              </div>
              <span className="panel-tag">
                {payments.length} {payments.length === 1 ? 'payment' : 'payments'} recorded
              </span>
            </div>

            <div className="biz-split">
              <form
                aria-labelledby="business-payment-form-title"
                className="biz-form"
                id="business-payment-form"
                onSubmit={submitPayment}
              >
                <h3 className="biz-subhead" id="business-payment-form-title">
                  Record a payment
                </h3>
                <div className="form-grid biz-form-grid">
                  <label className="field" htmlFor="payment-company">
                    <span>Company</span>
                    <select
                      id="payment-company"
                      onChange={(event) =>
                        setPaymentForm((previous) => ({
                          ...previous,
                          company_id: event.target.value,
                        }))
                      }
                      value={paymentForm.company_id}
                    >
                      <option value="">Choose a company</option>
                      {companies.map((company) => (
                        <option key={company.id} value={company.id}>
                          {company.company_name}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="field" htmlFor="payment-project">
                    <span>Project</span>
                    <input
                      id="payment-project"
                      maxLength={200}
                      onChange={(event) =>
                        setPaymentForm((previous) => ({
                          ...previous,
                          project_name: event.target.value,
                        }))
                      }
                      placeholder="Site refresh"
                      value={paymentForm.project_name}
                    />
                  </label>
                  <label className="field" htmlFor="payment-amount">
                    <span>Amount</span>
                    <input
                      id="payment-amount"
                      inputMode="decimal"
                      min="0"
                      onChange={(event) =>
                        setPaymentForm((previous) => ({
                          ...previous,
                          amount: event.target.value,
                        }))
                      }
                      placeholder="1500.00"
                      step="0.01"
                      type="number"
                      value={paymentForm.amount}
                    />
                  </label>
                  <label className="field" htmlFor="payment-status">
                    <span>Status</span>
                    <select
                      id="payment-status"
                      onChange={(event) =>
                        setPaymentForm((previous) => ({
                          ...previous,
                          status: event.target.value as BusinessPaymentStatus,
                        }))
                      }
                      value={paymentForm.status}
                    >
                      {PAYMENT_STATUS_OPTIONS.map((option) => (
                        <option key={option.value} value={option.value}>
                          {option.label}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="field" htmlFor="payment-date">
                    <span>Date</span>
                    <input
                      id="payment-date"
                      onChange={(event) =>
                        setPaymentForm((previous) => ({
                          ...previous,
                          payment_date: event.target.value,
                        }))
                      }
                      type="date"
                      value={paymentForm.payment_date}
                    />
                  </label>
                  <label className="field" htmlFor="payment-note">
                    <span>Note (optional)</span>
                    <input
                      id="payment-note"
                      maxLength={2000}
                      onChange={(event) =>
                        setPaymentForm((previous) => ({
                          ...previous,
                          note: event.target.value,
                        }))
                      }
                      placeholder="Deposit received"
                      value={paymentForm.note}
                    />
                  </label>
                </div>
                <div className="form-actions">
                  <button
                    className="button button-primary"
                    disabled={savingPayment || companies.length === 0}
                    type="submit"
                  >
                    {savingPayment ? 'Saving…' : 'Record payment'}
                  </button>
                  {companies.length === 0 && (
                    <p className="panel-note">Add a company before recording a payment.</p>
                  )}
                </div>
              </form>

              <div className="biz-list-block">
                <h3 className="biz-subhead">Payment records</h3>
                {payments.length === 0 ? (
                  <p className="empty-state">
                    No payments recorded yet. Add a payment with its project, amount and
                    status to see revenue totals.
                  </p>
                ) : (
                  <ul className="biz-rows biz-scroll-list">
                    {payments.map((payment) => (
                      <li className="biz-row" key={payment.id}>
                        <div className="biz-row-main">
                          <p className="biz-row-title">
                            {payment.project_name}{' '}
                            <span className={`biz-badge biz-pay-${payment.status}`}>
                              {labelOf(PAYMENT_STATUS_OPTIONS, payment.status)}
                            </span>
                          </p>
                          <p className="biz-row-meta">
                            {payment.company_name} · {formatCents(payment.amount_cents)} ·{' '}
                            {formatDate(payment.payment_date)}
                          </p>
                          {payment.note && <p className="biz-row-text">{payment.note}</p>}
                        </div>
                        <div className="biz-row-actions">
                          <label className="visually-hidden" htmlFor={`payment-date-${payment.id}`}>
                            Payment date for {payment.project_name}
                          </label>
                          <input
                            className="biz-inline-date"
                            id={`payment-date-${payment.id}`}
                            onChange={(event) =>
                              void setPaymentDate(payment, event.target.value)
                            }
                            type="date"
                            value={payment.payment_date}
                          />
                          <label className="visually-hidden" htmlFor={`payment-status-${payment.id}`}>
                            Payment status for {payment.project_name}
                          </label>
                          <select
                            className="biz-inline-select"
                            id={`payment-status-${payment.id}`}
                            onChange={(event) =>
                              void setPaymentStatus(
                                payment,
                                event.target.value as BusinessPaymentStatus,
                              )
                            }
                            value={payment.status}
                          >
                            {PAYMENT_STATUS_OPTIONS.map((option) => (
                              <option key={option.value} value={option.value}>
                                {option.label}
                              </option>
                            ))}
                          </select>
                          {payment.status !== 'paid' && (
                            <button
                              aria-label={`Mark ${payment.project_name} as paid`}
                              className="biz-link-button"
                              onClick={() => void setPaymentStatus(payment, 'paid', true)}
                              type="button"
                            >
                              Mark paid
                            </button>
                          )}
                          <button
                            aria-label={`Remove payment for ${payment.project_name}`}
                            className="biz-link-button biz-danger"
                            onClick={() => void removePayment(payment)}
                            type="button"
                          >
                            Remove
                          </button>
                        </div>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </div>
          </section>

          <section aria-labelledby="business-team-title" className="panel biz-panel">
            <div className="panel-head">
              <div>
                <h2 className="panel-title" id="business-team-title">
                  Team
                </h2>
                <p className="panel-note">
                  Add the people who make calls. Each person shows their open follow-ups.
                </p>
              </div>
              <span className="panel-tag">
                {team.length} {team.length === 1 ? 'person' : 'people'}
              </span>
            </div>

            <div className="biz-split biz-split-team">
              <form
                aria-labelledby="business-team-form-title"
                className="biz-form"
                id="business-team-form"
                onSubmit={submitTeamMember}
              >
                <h3 className="biz-subhead" id="business-team-form-title">
                  Add a team member
                </h3>
                <div className="form-grid biz-form-grid">
                  <label className="field" htmlFor="team-name">
                    <span>Name</span>
                    <input
                      id="team-name"
                      maxLength={120}
                      onChange={(event) =>
                        setTeamForm((previous) => ({ ...previous, name: event.target.value }))
                      }
                      placeholder="Sam Rivera"
                      value={teamForm.name}
                    />
                  </label>
                  <label className="field" htmlFor="team-email">
                    <span>Email</span>
                    <input
                      id="team-email"
                      maxLength={200}
                      onChange={(event) =>
                        setTeamForm((previous) => ({ ...previous, email: event.target.value }))
                      }
                      placeholder="sam@example.com"
                      type="email"
                      value={teamForm.email}
                    />
                  </label>
                </div>
                <div className="form-actions">
                  <button className="button button-primary" disabled={savingTeam} type="submit">
                    {savingTeam ? 'Saving…' : 'Add team member'}
                  </button>
                </div>
              </form>

              <div className="biz-list-block">
                <h3 className="biz-subhead">People</h3>
                {team.length === 0 ? (
                  <p className="empty-state">
                    No team members yet. Add someone with their name and email so a call or
                    follow-up can be assigned to them.
                  </p>
                ) : (
                  <ul className="biz-rows">
                    {team.map((member) => (
                      <li className="biz-row" key={member.id}>
                        <div className="biz-row-main">
                          <p className="biz-row-title">{member.name}</p>
                          <p className="biz-row-meta">{member.email || 'No email added'}</p>
                          <p className="biz-row-meta">
                            {member.open_follow_up_count === 0
                              ? 'No open follow-ups'
                              : `${member.open_follow_up_count} open ${
                                  member.open_follow_up_count === 1 ? 'follow-up' : 'follow-ups'
                                }`}
                          </p>
                          {member.open_follow_ups.length > 0 && (
                            <ul
                              aria-label={`Open follow-ups for ${member.name}`}
                              className="biz-member-followups"
                            >
                              {member.open_follow_ups.map((item) => (
                                <li key={item.company_id}>
                                  <span>{item.company_name}</span>
                                  <span
                                    className={`biz-due${item.overdue ? ' is-overdue' : ''}`}
                                  >
                                    {dueLabel(item.due_date, today, item.overdue)}
                                  </span>
                                </li>
                              ))}
                            </ul>
                          )}
                        </div>
                        <button
                          aria-label={`Remove ${member.name} from the team`}
                          className="biz-link-button biz-danger"
                          onClick={() => void removeTeamMember(member)}
                          type="button"
                        >
                          Remove
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </div>
          </section>

          <p className="biz-foot-link panel-note">
            Keep manual revenue and cost entries in the{' '}
            <Link className="inline-link" to={`${basePath}/business/ledger`}>
              business ledger
            </Link>
            .
          </p>
        </>
      )}
    </section>
  )
}

export default BusinessPage
