import { useEffect, useState, type FormEvent } from 'react'
import {
  ApiError,
  addAdminWatch,
  getAdminWatches,
  removeAdminWatch,
  setAdminWatchEnabled,
  type WatchInput,
  type WatchInterval,
  type WatchItem,
  type WatchKind,
} from '../lib/api'

const KIND_LABEL: Record<WatchKind, string> = {
  page: 'Page',
  repo: 'GitHub repo',
  mailbox: 'Mailbox',
}

const INTERVAL_LABEL: Record<WatchInterval, string> = {
  '15m': 'Every 15 minutes',
  '1h': 'Every hour',
  daily: 'Once a day',
}

const VALUE_PLACEHOLDER: Record<WatchKind, string> = {
  page: 'https://example.com/page',
  repo: 'HillaryShehid/NexusCore-2.0',
  mailbox: 'Connected AgentMail inbox (leave blank)',
}

function formatWhen(value: string): string {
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

function lastState(watch: WatchItem): string {
  if (watch.last_change_text) return watch.last_change_text
  if (watch.paused) return 'Paused after 3 failed checks.'
  if (watch.baseline_set) return 'No change yet.'
  return 'Waiting for the first check to set the baseline.'
}

/**
 * Owner card in Settings: watch a page, a GitHub repo or the connected mailbox.
 * Each row shows what is watched, how often, the last change and an on/off
 * switch, with a Remove button. A small form adds a new watch. Changes land
 * in owner notices only; this card never sends email or push.
 */
export default function OwnerWatchCard() {
  const [watches, setWatches] = useState<WatchItem[] | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [busyId, setBusyId] = useState<number | null>(null)
  const [kind, setKind] = useState<WatchKind>('page')
  const [name, setName] = useState('')
  const [value, setValue] = useState('')
  const [interval, setIntervalKey] = useState<WatchInterval>('1h')
  const [adding, setAdding] = useState(false)

  useEffect(() => {
    let active = true
    setLoading(true)
    getAdminWatches()
      .then((next) => {
        if (!active) return
        setWatches(Array.isArray(next) ? next : [])
        setError(null)
      })
      .catch((caught) => {
        if (!active) return
        setError(
          caught instanceof ApiError
            ? caught.message
            : 'Watch settings could not be read.',
        )
      })
      .finally(() => {
        if (active) setLoading(false)
      })
    return () => {
      active = false
    }
  }, [])

  async function addWatch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const cleanValue = value.trim()
    if (kind !== 'mailbox' && !cleanValue) {
      setError(
        kind === 'page'
          ? 'Enter a page URL.'
          : 'Enter a GitHub repo as owner/name.',
      )
      return
    }
    const input: WatchInput = {
      kind,
      value: cleanValue,
      name: name.trim(),
      interval,
    }
    setError(null)
    setNotice(null)
    setAdding(true)
    try {
      const created = await addAdminWatch(input)
      setWatches((current) => [
        created,
        ...(current ?? []).filter((item) => item.id !== created.id),
      ])
      setName('')
      setValue('')
      setNotice('Watch added. The first check sets the baseline.')
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : 'Could not add the watch.')
    } finally {
      setAdding(false)
    }
  }

  async function toggleWatch(watch: WatchItem) {
    const nextEnabled = !watch.enabled
    setError(null)
    setNotice(null)
    setBusyId(watch.id)
    try {
      const updated = await setAdminWatchEnabled(watch.id, nextEnabled)
      setWatches((current) =>
        (current ?? []).map((item) => (item.id === watch.id ? updated : item)),
      )
      setNotice(nextEnabled ? 'Watch turned on.' : 'Watch turned off.')
    } catch (caught) {
      setError(
        caught instanceof ApiError ? caught.message : 'Could not change the watch.',
      )
    } finally {
      setBusyId(null)
    }
  }

  async function removeWatch(watch: WatchItem) {
    setError(null)
    setNotice(null)
    setBusyId(watch.id)
    try {
      await removeAdminWatch(watch.id)
      setWatches((current) => (current ?? []).filter((item) => item.id !== watch.id))
      setNotice('Watch removed.')
    } catch (caught) {
      setError(
        caught instanceof ApiError ? caught.message : 'Could not remove the watch.',
      )
    } finally {
      setBusyId(null)
    }
  }

  return (
    <section aria-labelledby="owner-watch-heading" className="owner-watch-card">
      <div className="owner-watch-head">
        <div className="min-w-0">
          <h3 className="owner-watch-title" id="owner-watch-heading">
            <svg
              aria-hidden="true"
              className="owner-watch-icon"
              fill="none"
              height="18"
              stroke="currentColor"
              strokeLinecap="round"
              strokeLinejoin="round"
              strokeWidth="1.7"
              viewBox="0 0 24 24"
              width="18"
            >
              <path d="M2.5 12s3.5-6 9.5-6 9.5 6 9.5 6-3.5 6-9.5 6S2.5 12 2.5 12Z" />
              <circle cx="12" cy="12" r="2.6" />
            </svg>
            Watch mode
          </h3>
          <p className="owner-watch-lede">
            Nexus checks a page, a GitHub repo or the connected mailbox and writes
            one plain line into owner notices when something changes. Checks are
            free. The first look only sets a baseline.
          </p>
        </div>
        <span className="owner-watch-tag">Owner only</span>
      </div>

      {loading && <p className="owner-watch-note">Loading watches…</p>}

      {watches && (
        <div className="owner-watch-section">
          <div className="owner-watch-section-head">
            <h4 className="owner-watch-subtitle">Your watches</h4>
            <span className="owner-watch-help">
              One notice at most per check
            </span>
          </div>
          {watches.length === 0 ? (
            <p className="owner-watch-help">
              No watches yet. Add one below to watch a page, a GitHub repo or the
              connected mailbox.
            </p>
          ) : (
            <ul className="owner-watch-list">
              {watches.map((watch) => {
                const busy = busyId === watch.id
                const lastChecked = formatWhen(watch.last_checked_at)
                return (
                  <li className="owner-watch-row" key={watch.id}>
                    <div className="owner-watch-row-main">
                      <span className="owner-watch-name">{watch.name}</span>
                      <span className="owner-watch-meta">
                        {KIND_LABEL[watch.kind]} · {watch.value || 'Connected inbox'}
                        {' · '}
                        {INTERVAL_LABEL[watch.interval] ?? watch.interval}
                      </span>
                      <span
                        className="owner-watch-change"
                        data-testid={`watch-change-${watch.id}`}
                      >
                        Last change: {lastState(watch)}
                      </span>
                      {watch.failure_count > 0 && !watch.paused && (
                        <span className="owner-watch-warn">
                          {watch.failure_count} failed check
                          {watch.failure_count === 1 ? '' : 's'}
                          {watch.last_error ? `: ${watch.last_error}` : '.'}
                        </span>
                      )}
                      {lastChecked && (
                        <span className="owner-watch-meta">
                          Last checked {lastChecked}
                        </span>
                      )}
                    </div>
                    <div className="owner-watch-row-actions">
                      <button
                        aria-checked={watch.enabled}
                        aria-label={`${watch.name} watch`}
                        className={`owner-watch-switch ${watch.enabled ? 'owner-watch-switch-on' : ''}`}
                        disabled={busy}
                        onClick={() => toggleWatch(watch)}
                        role="switch"
                        type="button"
                      >
                        {watch.enabled ? 'On' : 'Off'}
                      </button>
                      <button
                        className="owner-watch-remove"
                        disabled={busy}
                        onClick={() => removeWatch(watch)}
                        type="button"
                      >
                        Remove
                      </button>
                    </div>
                  </li>
                )
              })}
            </ul>
          )}
        </div>
      )}

      <form className="owner-watch-form" onSubmit={addWatch}>
        <h4 className="owner-watch-subtitle owner-watch-form-title">Add a watch</h4>
        <label className="owner-watch-field">
          <span>Type</span>
          <select
            value={kind}
            onChange={(event) => setKind(event.target.value as WatchKind)}
          >
            <option value="page">Page</option>
            <option value="repo">GitHub repo</option>
            <option value="mailbox">Mailbox</option>
          </select>
        </label>
        <label className="owner-watch-field">
          <span>Friendly name (optional)</span>
          <input
            maxLength={120}
            placeholder="Harbor page"
            type="text"
            value={name}
            onChange={(event) => setName(event.target.value)}
          />
        </label>
        <label className="owner-watch-field">
          <span>Value</span>
          <input
            maxLength={2048}
            placeholder={VALUE_PLACEHOLDER[kind]}
            type="text"
            value={value}
            onChange={(event) => setValue(event.target.value)}
          />
        </label>
        <label className="owner-watch-field">
          <span>How often</span>
          <select
            value={interval}
            onChange={(event) =>
              setIntervalKey(event.target.value as WatchInterval)
            }
          >
            <option value="15m">Every 15 minutes</option>
            <option value="1h">Every hour</option>
            <option value="daily">Once a day</option>
          </select>
        </label>
        {kind === 'mailbox' && (
          <p className="owner-watch-help owner-watch-form-help">
            Mailbox watch uses the connected AgentMail inbox. Only the sender and
            subject line are reported. Bodies and attachments are never read.
          </p>
        )}
        <button className="owner-watch-add" disabled={adding} type="submit">
          {adding ? 'Adding…' : 'Add watch'}
        </button>
      </form>

      {notice && (
        <p className="owner-watch-note" role="status">
          {notice}
        </p>
      )}
      {error && (
        <p className="owner-watch-error" role="alert">
          {error}
        </p>
      )}
    </section>
  )
}
