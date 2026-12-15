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
  createLedgerEntry,
  deleteLedgerEntry,
  getLedgerSummary,
  listLedgerEntries,
  updateLedgerEntry,
  type LedgerEntry,
  type LedgerKind,
  type LedgerSummary,
} from '../lib/api'
import { amountToCents, formatCents } from '../lib/money'
import PageHeaderIcon from '../components/PageHeaderIcon'
import { businessPage } from './destinations'
import Reveal from '../components/Reveal'

const ChartPanel = lazy(() => import('../components/charts/ChartPanel'))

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

function shortMonthLabel(month: string): string {
  const [year, number] = month.split('-').map(Number)
  if (!year || !number) return month
  return new Date(year, number - 1, 1).toLocaleDateString(undefined, {
    month: 'short',
  })
}

function message(cause: unknown, fallback: string): string {
  return cause instanceof ApiError ? cause.message : fallback
}

function BusinessPage() {
  const [entries, setEntries] = useState<LedgerEntry[]>([])
  const [summary, setSummary] = useState<LedgerSummary | null>(null)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)

  const [entryDate, setEntryDate] = useState(localToday)
  const [label, setLabel] = useState('')
  const [amount, setAmount] = useState('')
  const [kind, setKind] = useState<LedgerKind>('revenue')
  const [note, setNote] = useState('')
  const [editingId, setEditingId] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const [formError, setFormError] = useState<string | null>(null)
  const [formNotice, setFormNotice] = useState<string | null>(null)
  const [deletingId, setDeletingId] = useState<string | null>(null)

  const refresh = useCallback(async () => {
    try {
      const [nextEntries, nextSummary] = await Promise.all([
        listLedgerEntries(),
        getLedgerSummary(),
      ])
      setEntries(nextEntries)
      setSummary(nextSummary)
      setLoadError(null)
    } catch (cause) {
      // A failed read must not leave old totals on the page.
      setEntries([])
      setSummary(null)
      setLoadError(message(cause, 'Could not read the ledger.'))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void refresh()
  }, [refresh])

  function resetForm() {
    setEntryDate(localToday())
    setLabel('')
    setAmount('')
    setKind('revenue')
    setNote('')
    setEditingId(null)
    setFormError(null)
  }

  function startEdit(entry: LedgerEntry) {
    setEditingId(entry.id)
    setEntryDate(entry.entry_date)
    setLabel(entry.label)
    setAmount((entry.amount_cents / 100).toFixed(2))
    setKind(entry.kind)
    setNote(entry.note ?? '')
    setFormError(null)
    setFormNotice(null)
    document.getElementById('business-entry-form')?.scrollIntoView?.({ block: 'start' })
  }

  async function submitEntry(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setFormError(null)
    setFormNotice(null)
    if (!label.trim()) {
      setFormError('Give the entry a label first.')
      return
    }
    if (!entryDate) {
      setFormError('Choose the entry date.')
      return
    }
    const cents = amountToCents(amount)
    if (cents === null) {
      setFormError('Write an amount of zero or more.')
      return
    }

    setSaving(true)
    try {
      if (editingId) {
        const updated = await updateLedgerEntry(editingId, {
          entry_date: entryDate,
          label: label.trim(),
          amount_cents: cents,
          kind,
          note: note.trim() || null,
        })
        setFormNotice(`Updated ${updated.label}.`)
      } else {
        const created = await createLedgerEntry({
          entry_date: entryDate,
          label: label.trim(),
          amount_cents: cents,
          kind,
          note: note.trim() || null,
        })
        setFormNotice(`Added ${created.label}.`)
      }
      resetForm()
      await refresh()
    } catch (cause) {
      setFormError(message(cause, 'Could not save that entry.'))
    } finally {
      setSaving(false)
    }
  }

  async function removeEntry(entry: LedgerEntry) {
    setFormError(null)
    setFormNotice(null)
    setDeletingId(entry.id)
    try {
      await deleteLedgerEntry(entry.id)
      if (editingId === entry.id) resetForm()
      setFormNotice(`Removed ${entry.label}.`)
      await refresh()
    } catch (cause) {
      setFormError(message(cause, 'Could not remove that entry.'))
    } finally {
      setDeletingId(null)
    }
  }

  const current = summary?.current
  const previousMonths = summary?.months.slice(1) ?? []
  const chartRows =
    summary?.months.map((month) => ({
      label: shortMonthLabel(month.month),
      tableLabel: monthLabel(month.month),
      revenue: month.revenue_cents / 100,
      cost: month.cost_cents / 100,
    })) ?? []

  return (
    <section aria-labelledby="business-title" className="section-page">
      <header className="section-hero">
        <PageHeaderIcon page={businessPage} />
        <p className="eyebrow">Build</p>
        <div className="section-title-row">
          <h1 className="section-heading" id="business-title">
            Business
          </h1>
          <span className="status-pill">Live · your ledger</span>
        </div>
        <p className="section-lede">
          Record what the business earned and what it cost. Every figure on this page is
          the sum of the entries below. Nothing is estimated.
        </p>
      </header>

      {loadError && (
        <p className="error-banner" role="alert">
          {loadError}
        </p>
      )}

      <section aria-label="Business summary" className="stat-row">
        <article className="stat-card">
          <p className="stat-label">Revenue this month</p>
          <p className="stat-value">
            {current ? formatCents(current.revenue_cents) : '—'}
          </p>
          <p className="stat-foot">{summary ? monthLabel(summary.current_month) : 'Reading'}</p>
        </article>
        <article className="stat-card">
          <p className="stat-label">Cost this month</p>
          <p className="stat-value">{current ? formatCents(current.cost_cents) : '—'}</p>
          <p className="stat-foot">From cost entries only</p>
        </article>
        <article className="stat-card">
          <p className="stat-label">Net this month</p>
          <p className="stat-value">{current ? formatCents(current.net_cents) : '—'}</p>
          <p className="stat-foot">Revenue minus cost</p>
        </article>
        <article className="stat-card">
          <p className="stat-label">Entries</p>
          <p className="stat-value">{current ? current.entry_count : '—'}</p>
          <p className="stat-foot">Stored for this month</p>
        </article>
      </section>

      <Reveal>
        <Suspense fallback={<p className="empty-state">Loading chart…</p>}>
          <ChartPanel
            data={chartRows}
            description="Revenue and cost from the stored ledger entries. Empty months show zero."
            emptyMessage={
              loadError
                ? 'The ledger could not be read.'
                : loading
                  ? 'Reading the ledger…'
                  : 'No ledger entries yet. Add one to start the chart.'
            }
            formatValue={(value) => formatCents(Math.round(value * 100))}
            series={[
              {
                key: 'revenue',
                label: 'Revenue',
                color: 'var(--chart-line-primary)',
              },
              { key: 'cost', label: 'Cost', color: 'var(--chart-line-secondary)' },
            ]}
            title="Revenue and cost, last three months"
            valueHeading="Month"
          />
        </Suspense>
      </Reveal>

      {loading ? (
        <p className="empty-state">Loading the ledger…</p>
      ) : entries.length === 0 ? (
        <section className="panel" aria-labelledby="business-empty">
          <h2 className="panel-title" id="business-empty">
            No ledger entries yet
          </h2>
          <p className="empty-state">
            This page holds your monthly revenue and cost entries.{' '}
            <a className="inline-link" href="#business-entry-form">
              Add the first entry
            </a>{' '}
            to start the monthly totals.
          </p>
        </section>
      ) : (
        <div className="panel-stack">
          <section className="panel" aria-labelledby="business-entries">
            <div className="panel-head">
              <h2 className="panel-title" id="business-entries">
                Entries
              </h2>
              <span className="panel-tag">{entries.length} stored</span>
            </div>
            <div className="leaderboard-table-scroll">
              <table className="data-table">
                <caption className="visually-hidden">
                  Stored revenue and cost entries, newest date first
                </caption>
                <thead>
                  <tr>
                    <th scope="col">Date</th>
                    <th scope="col">Label</th>
                    <th scope="col">Type</th>
                    <th scope="col">Amount</th>
                    <th scope="col">Note</th>
                    <th scope="col">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {entries.map((entry) => (
                    <tr id={`ledger-${entry.id}`} key={entry.id}>
                      <td>{entry.entry_date}</td>
                      <th scope="row">{entry.label}</th>
                      <td>{entry.kind === 'revenue' ? 'Revenue' : 'Cost'}</td>
                      <td>
                        {entry.kind === 'cost' ? '−' : ''}
                        {formatCents(entry.amount_cents)}
                      </td>
                      <td>{entry.note || '—'}</td>
                      <td>
                        <button
                          className="row-action"
                          onClick={() => startEdit(entry)}
                          type="button"
                        >
                          Edit {entry.label}
                        </button>{' '}
                        <button
                          className="row-action"
                          disabled={deletingId === entry.id}
                          onClick={() => void removeEntry(entry)}
                          type="button"
                        >
                          {deletingId === entry.id ? 'Removing…' : `Remove ${entry.label}`}
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          <section className="panel" aria-labelledby="business-months">
            <div className="panel-head">
              <h2 className="panel-title" id="business-months">
                Last three months
              </h2>
              <span className="panel-tag">From these entries</span>
            </div>
            <table className="data-table">
              <caption className="visually-hidden">
                Monthly revenue, cost and net for the last three months
              </caption>
              <thead>
                <tr>
                  <th scope="col">Month</th>
                  <th scope="col">Revenue</th>
                  <th scope="col">Cost</th>
                  <th scope="col">Net</th>
                </tr>
              </thead>
              <tbody>
                {previousMonths.map((month) => (
                  <tr key={month.month}>
                    <th scope="row">{monthLabel(month.month)}</th>
                    <td>{formatCents(month.revenue_cents)}</td>
                    <td>{formatCents(month.cost_cents)}</td>
                    <td>{formatCents(month.net_cents)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="panel-note">
              The current month is in the summary above. Empty months show zero because
              no entries fall in them.
            </p>
          </section>
        </div>
      )}

      <section className="panel" aria-labelledby="business-form-title">
        <div className="panel-head">
          <h2 className="panel-title" id="business-form-title">
            {editingId ? 'Edit entry' : 'Add an entry'}
          </h2>
          <span className="panel-tag">Saved to your account</span>
        </div>
        <form
          className="form-grid"
          id="business-entry-form"
          onSubmit={submitEntry}
        >
          <label className="field" htmlFor="entry-date">
            <span>Date</span>
            <input
              id="entry-date"
              onChange={(event) => setEntryDate(event.target.value)}
              type="date"
              value={entryDate}
            />
          </label>
          <label className="field" htmlFor="entry-label">
            <span>Label</span>
            <input
              id="entry-label"
              maxLength={120}
              onChange={(event) => setLabel(event.target.value)}
              placeholder="Website deposit"
              value={label}
            />
          </label>
          <label className="field" htmlFor="entry-amount">
            <span>Amount</span>
            <input
              id="entry-amount"
              inputMode="decimal"
              min="0"
              onChange={(event) => setAmount(event.target.value)}
              placeholder="1500.00"
              step="0.01"
              type="number"
              value={amount}
            />
          </label>
          <label className="field" htmlFor="entry-kind">
            <span>Type</span>
            <select
              id="entry-kind"
              onChange={(event) => setKind(event.target.value as LedgerKind)}
              value={kind}
            >
              <option value="revenue">Revenue</option>
              <option value="cost">Cost</option>
            </select>
          </label>
          <label className="field field-wide" htmlFor="entry-note">
            <span>Note (optional)</span>
            <input
              id="entry-note"
              maxLength={1000}
              onChange={(event) => setNote(event.target.value)}
              placeholder="Deposit for the new site"
              value={note}
            />
          </label>
          <div className="form-actions">
            <button className="button button-primary" disabled={saving} type="submit">
              {saving ? 'Saving…' : editingId ? 'Save entry' : 'Add entry'}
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

export default BusinessPage
