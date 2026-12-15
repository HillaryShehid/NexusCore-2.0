import {
  lazy,
  Suspense,
  useCallback,
  useEffect,
  useState,
  type FormEvent,
} from 'react'
import {
  ApiError,
  createPayment,
  deletePayment,
  getPaymentSummary,
  listPayments,
  updatePayment,
  type PaymentDirection,
  type PaymentEntry,
  type PaymentStatus,
  type PaymentSummary,
} from '../lib/api'
import { amountToCents, formatCents } from '../lib/money'
import { useHashScroll } from '../lib/useHashScroll'
import PageHeaderIcon from '../components/PageHeaderIcon'
import { paymentsPage } from './destinations'
import Reveal from '../components/Reveal'

const ChartPanel = lazy(() => import('../components/charts/ChartPanel'))

const STATUS_LABELS: Record<PaymentStatus, string> = {
  pending: 'Pending',
  paid: 'Paid',
  failed: 'Failed',
}

function localToday(): string {
  const now = new Date()
  const month = String(now.getMonth() + 1).padStart(2, '0')
  const day = String(now.getDate()).padStart(2, '0')
  return `${now.getFullYear()}-${month}-${day}`
}

function monthLabel(month: string): string {
  const [year, number] = month.split('-').map(Number)
  if (!year || !number) return month
  return new Date(year, number - 1, 1).toLocaleDateString(undefined, {
    month: 'long',
    year: 'numeric',
  })
}

function message(cause: unknown, fallback: string): string {
  return cause instanceof ApiError ? cause.message : fallback
}

function PaymentsPage() {
  const [payments, setPayments] = useState<PaymentEntry[]>([])
  const [summary, setSummary] = useState<PaymentSummary | null>(null)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)
  useHashScroll(!loading)

  const [entryDate, setEntryDate] = useState(localToday)
  const [counterparty, setCounterparty] = useState('')
  const [direction, setDirection] = useState<PaymentDirection>('in')
  const [amount, setAmount] = useState('')
  const [currency, setCurrency] = useState('USD')
  const [status, setStatus] = useState<PaymentStatus>('pending')
  const [editingId, setEditingId] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const [formError, setFormError] = useState<string | null>(null)
  const [formNotice, setFormNotice] = useState<string | null>(null)
  const [deletingId, setDeletingId] = useState<string | null>(null)

  const refresh = useCallback(async () => {
    try {
      const [nextPayments, nextSummary] = await Promise.all([
        listPayments(),
        getPaymentSummary(),
      ])
      setPayments(nextPayments)
      setSummary(nextSummary)
      setLoadError(null)
    } catch (cause) {
      // A failed read must not leave old totals on the page.
      setPayments([])
      setSummary(null)
      setLoadError(message(cause, 'Could not read the payments.'))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void refresh()
  }, [refresh])

  function resetForm() {
    setEntryDate(localToday())
    setCounterparty('')
    setDirection('in')
    setAmount('')
    setCurrency('USD')
    setStatus('pending')
    setEditingId(null)
    setFormError(null)
  }

  function startEdit(payment: PaymentEntry) {
    setEditingId(payment.id)
    setEntryDate(payment.entry_date)
    setCounterparty(payment.counterparty)
    setDirection(payment.direction)
    setAmount((payment.amount_cents / 100).toFixed(2))
    setCurrency(payment.currency)
    setStatus(payment.status)
    setFormError(null)
    setFormNotice(null)
    document.getElementById('payment-form')?.scrollIntoView?.({ block: 'start' })
  }

  async function submitPayment(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setFormError(null)
    setFormNotice(null)
    if (!counterparty.trim()) {
      setFormError('Write the payer or payee first.')
      return
    }
    if (!/^[A-Za-z]{3}$/.test(currency.trim())) {
      setFormError('Use a three-letter currency code, for example USD.')
      return
    }
    const cents = amountToCents(amount)
    if (cents === null) {
      setFormError('Write an amount of zero or more.')
      return
    }

    const value = {
      entry_date: entryDate,
      counterparty: counterparty.trim(),
      direction,
      amount_cents: cents,
      currency: currency.trim().toUpperCase(),
      status,
    }
    setSaving(true)
    try {
      if (editingId) {
        const updated = await updatePayment(editingId, value)
        setFormNotice(`Updated the ${updated.counterparty} payment.`)
      } else {
        const created = await createPayment(value)
        setFormNotice(`Added the ${created.counterparty} payment.`)
      }
      resetForm()
      await refresh()
    } catch (cause) {
      setFormError(message(cause, 'Could not save that payment.'))
    } finally {
      setSaving(false)
    }
  }

  async function removePayment(payment: PaymentEntry) {
    setFormError(null)
    setFormNotice(null)
    setDeletingId(payment.id)
    try {
      await deletePayment(payment.id)
      if (editingId === payment.id) resetForm()
      setFormNotice(`Removed the ${payment.counterparty} payment.`)
      await refresh()
    } catch (cause) {
      setFormError(message(cause, 'Could not remove that payment.'))
    } finally {
      setDeletingId(null)
    }
  }

  const totals = summary?.totals ?? []
  const primary = totals[0]
  const monthCount = totals.reduce((total, item) => total + item.count, 0)
  const multipleCurrencies = totals.length > 1
  const chartRows = totals.map((total) => ({
    label: total.currency,
    in: total.in_cents / 100,
    out: total.out_cents / 100,
  }))

  return (
    <section aria-labelledby="payments-title" className="section-page">
      <header className="section-hero">
        <PageHeaderIcon page={paymentsPage} />
        <p className="eyebrow">Money</p>
        <div className="section-title-row">
          <h1 className="section-heading" id="payments-title">
            Payments
          </h1>
          <span className="status-pill">Live · your records</span>
        </div>
        <p className="section-lede">
          Money in and money out, kept apart from the Business ledger. Each total is the
          sum of your paid charges for the current month. Pending and failed charges stay
          in the list below.
        </p>
      </header>

      {loadError && (
        <p className="error-banner" role="alert">
          {loadError}
        </p>
      )}

      <section aria-label="Payment summary" className="stat-row">
        <article className="stat-card">
          <p className="stat-label">Paid charges this month</p>
          <p className="stat-value">{summary ? monthCount : '—'}</p>
          <p className="stat-foot">{summary ? monthLabel(summary.current_month) : 'Reading'}</p>
        </article>
        <article className="stat-card">
          <p className="stat-label">
            Money in{primary && multipleCurrencies ? ` (${primary.currency})` : ''}
          </p>
          <p className="stat-value">
            {primary ? formatCents(primary.in_cents, primary.currency) : summary ? formatCents(0) : '—'}
          </p>
          <p className="stat-foot">
            {multipleCurrencies
              ? `Paid only · one of ${totals.length} currencies`
              : 'Paid charges only'}
          </p>
        </article>
        <article className="stat-card">
          <p className="stat-label">
            Money out{primary && multipleCurrencies ? ` (${primary.currency})` : ''}
          </p>
          <p className="stat-value">
            {primary ? formatCents(primary.out_cents, primary.currency) : summary ? formatCents(0) : '—'}
          </p>
          <p className="stat-foot">
            {multipleCurrencies
              ? `Paid only · one of ${totals.length} currencies`
              : 'Paid charges only'}
          </p>
        </article>
        <article className="stat-card">
          <p className="stat-label">Net</p>
          <p className="stat-value">
            {primary ? formatCents(primary.net_cents, primary.currency) : summary ? formatCents(0) : '—'}
          </p>
          <p className="stat-foot">Paid in minus paid out</p>
        </article>
      </section>

      <Reveal>
        <Suspense fallback={<p className="empty-state">Loading chart…</p>}>
          <ChartPanel
            data={chartRows}
            description="Paid charges for the current month, grouped by currency. Currencies are never added together."
            emptyMessage={
              loadError
                ? 'The payments could not be read.'
                : loading
                  ? 'Reading the payments…'
                  : 'No paid charges this month yet.'
            }
            formatValue={(value, row) =>
              formatCents(Math.round(value * 100), String(row.label))
            }
            series={[
              { key: 'in', label: 'Money in', color: 'var(--chart-line-primary)' },
              {
                key: 'out',
                label: 'Money out',
                color: 'var(--chart-line-secondary)',
              },
            ]}
            title="Money in and out by currency"
            valueHeading="Currency"
          />
        </Suspense>
      </Reveal>

      {loading ? (
        <p className="empty-state">Loading the payments…</p>
      ) : payments.length === 0 ? (
        <section className="panel" aria-labelledby="payments-empty">
          <h2 className="panel-title" id="payments-empty">
            No payments yet
          </h2>
          <p className="empty-state">
            This page holds your incoming and outgoing charges, their currency and their
            status.{' '}
            <a className="inline-link" href="#payment-form">
              Add the first payment
            </a>{' '}
            to start the current-month total.
          </p>
        </section>
      ) : (
        <div className="panel-stack">
          <section className="panel" aria-labelledby="payments-list">
            <div className="panel-head">
              <h2 className="panel-title" id="payments-list">
                Charges
              </h2>
              <span className="panel-tag">{payments.length} stored</span>
            </div>
            <div className="leaderboard-table-scroll">
              <table className="data-table">
                <caption className="visually-hidden">
                  Stored payments, newest date first
                </caption>
                <thead>
                  <tr>
                    <th scope="col">Date</th>
                    <th scope="col">Payer or payee</th>
                    <th scope="col">Direction</th>
                    <th scope="col">Amount</th>
                    <th scope="col">Status</th>
                    <th scope="col">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {payments.map((payment) => (
                    <tr id={`payment-${payment.id}`} key={payment.id}>
                      <td>{payment.entry_date}</td>
                      <th scope="row">{payment.counterparty}</th>
                      <td>{payment.direction === 'in' ? 'In' : 'Out'}</td>
                      <td>{formatCents(payment.amount_cents, payment.currency)}</td>
                      <td>{STATUS_LABELS[payment.status]}</td>
                      <td>
                        <button
                          className="row-action"
                          onClick={() => startEdit(payment)}
                          type="button"
                        >
                          Edit {payment.counterparty}
                        </button>{' '}
                        <button
                          className="row-action"
                          disabled={deletingId === payment.id}
                          onClick={() => void removePayment(payment)}
                          type="button"
                        >
                          {deletingId === payment.id
                            ? 'Removing…'
                            : `Remove ${payment.counterparty}`}
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          <section className="panel" aria-labelledby="payment-totals">
            <div className="panel-head">
              <h2 className="panel-title" id="payment-totals">
                Current month by currency
              </h2>
              <span className="panel-tag">Paid charges only</span>
            </div>
            <table className="data-table">
              <caption className="visually-hidden">
                Current month payment totals grouped by currency
              </caption>
              <thead>
                <tr>
                  <th scope="col">Currency</th>
                  <th scope="col">In</th>
                  <th scope="col">Out</th>
                  <th scope="col">Net</th>
                </tr>
              </thead>
              <tbody>
                {totals.map((total) => (
                  <tr key={total.currency}>
                    <th scope="row">{total.currency}</th>
                    <td>{formatCents(total.in_cents, total.currency)}</td>
                    <td>{formatCents(total.out_cents, total.currency)}</td>
                    <td>{formatCents(total.net_cents, total.currency)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="panel-note">
              Only paid charges count in these totals; pending and failed charges stay in
              the charge list. Currencies are never added together. Each row is its own
              total.
            </p>
          </section>
        </div>
      )}

      <section className="panel" aria-labelledby="payment-form-title">
        <div className="panel-head">
          <h2 className="panel-title" id="payment-form-title">
            {editingId ? 'Edit payment' : 'Add a payment'}
          </h2>
          <span className="panel-tag">Saved to your account</span>
        </div>
        <form className="form-grid" id="payment-form" onSubmit={submitPayment}>
          <label className="field" htmlFor="payment-date">
            <span>Date</span>
            <input
              id="payment-date"
              onChange={(event) => setEntryDate(event.target.value)}
              type="date"
              value={entryDate}
            />
          </label>
          <label className="field" htmlFor="payment-counterparty">
            <span>Payer or payee</span>
            <input
              id="payment-counterparty"
              maxLength={160}
              onChange={(event) => setCounterparty(event.target.value)}
              placeholder="Maple Roofing"
              value={counterparty}
            />
          </label>
          <label className="field" htmlFor="payment-direction">
            <span>Direction</span>
            <select
              id="payment-direction"
              onChange={(event) => setDirection(event.target.value as PaymentDirection)}
              value={direction}
            >
              <option value="in">Money in</option>
              <option value="out">Money out</option>
            </select>
          </label>
          <label className="field" htmlFor="payment-amount">
            <span>Amount</span>
            <input
              id="payment-amount"
              inputMode="decimal"
              min="0"
              onChange={(event) => setAmount(event.target.value)}
              placeholder="900.00"
              step="0.01"
              type="number"
              value={amount}
            />
          </label>
          <label className="field" htmlFor="payment-currency">
            <span>Currency</span>
            <input
              id="payment-currency"
              maxLength={3}
              onChange={(event) => setCurrency(event.target.value.toUpperCase())}
              placeholder="USD"
              value={currency}
            />
          </label>
          <label className="field" htmlFor="payment-status">
            <span>Status</span>
            <select
              id="payment-status"
              onChange={(event) => setStatus(event.target.value as PaymentStatus)}
              value={status}
            >
              <option value="pending">Pending</option>
              <option value="paid">Paid</option>
              <option value="failed">Failed</option>
            </select>
          </label>
          <div className="form-actions">
            <button className="button button-primary" disabled={saving} type="submit">
              {saving ? 'Saving…' : editingId ? 'Save payment' : 'Add payment'}
            </button>
            {editingId && (
              <button className="button button-quiet" onClick={resetForm} type="button">
                Cancel edit
              </button>
            )}
          </div>
          {formNotice && <p className="form-note">{formNotice}</p>}
          {formError && (
            <p className="form-note form-note-error" role="alert">
              {formError}
            </p>
          )}
        </form>
      </section>
    </section>
  )
}

export default PaymentsPage
