import { useCallback, useEffect, useState, type FormEvent } from 'react'
import {
  ApiError,
  checkWebsite,
  createWebsite,
  deleteWebsite,
  listWebsites,
  updateWebsite,
  type Website,
} from '../lib/api'
import PageHeaderIcon from '../components/PageHeaderIcon'
import { websitesPage } from './destinations'

function when(value: string | null): string {
  if (!value) return 'Never checked'
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return value
  return parsed.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function statusLabel(site: Website): string {
  if (site.status === 'not_checked') return 'Not checked yet'
  if (site.status === 'up') {
    return site.status_code ? `Up · HTTP ${site.status_code}` : 'Up'
  }
  return site.status_code ? `Down · HTTP ${site.status_code}` : 'Down'
}

function message(cause: unknown, fallback: string): string {
  return cause instanceof ApiError ? cause.message : fallback
}

function WebsitesPage() {
  const [websites, setWebsites] = useState<Website[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [name, setName] = useState('')
  const [url, setUrl] = useState('')
  const [editingId, setEditingId] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const [checkingId, setCheckingId] = useState<string | null>(null)

  const refresh = useCallback(async () => {
    try {
      setWebsites(await listWebsites())
      setError(null)
    } catch (cause) {
      setError(message(cause, 'Could not read your websites.'))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void refresh()
  }, [refresh])

  function resetForm() {
    setName('')
    setUrl('')
    setEditingId(null)
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError(null)
    setNotice(null)
    if (!name.trim() || !url.trim()) {
      setError('Give the website a name and a full http(s) URL.')
      return
    }
    setSaving(true)
    try {
      if (editingId) {
        await updateWebsite(editingId, { name: name.trim(), url: url.trim() })
        setNotice('Website updated.')
      } else {
        await createWebsite({ name: name.trim(), url: url.trim() })
        setNotice('Website added. It is not checked yet.')
      }
      resetForm()
      await refresh()
    } catch (cause) {
      setError(message(cause, 'Could not save that website.'))
    } finally {
      setSaving(false)
    }
  }

  function edit(site: Website) {
    setEditingId(site.id)
    setName(site.name)
    setUrl(site.url)
    setError(null)
    setNotice(null)
  }

  async function remove(site: Website) {
    setError(null)
    setNotice(null)
    try {
      await deleteWebsite(site.id)
      if (editingId === site.id) resetForm()
      setNotice(`Removed ${site.name}.`)
      await refresh()
    } catch (cause) {
      setError(message(cause, 'Could not remove that website.'))
    }
  }

  async function check(site: Website) {
    setError(null)
    setNotice(null)
    setCheckingId(site.id)
    try {
      const checked = await checkWebsite(site.id)
      setWebsites((current) =>
        current.map((item) => (item.id === checked.id ? checked : item)),
      )
      setNotice(
        checked.status === 'up'
          ? `${checked.name} answered.`
          : `${checked.name} did not answer.`,
      )
    } catch (cause) {
      setError(message(cause, 'Could not run the check.'))
    } finally {
      setCheckingId(null)
    }
  }

  const up = websites.filter((site) => site.status === 'up').length
  const down = websites.filter((site) => site.status === 'down').length
  const unchecked = websites.filter((site) => site.status === 'not_checked').length

  return (
    <section aria-labelledby="websites-title" className="section-page">
      <header className="section-hero">
        <PageHeaderIcon page={websitesPage} />
        <p className="eyebrow">Build</p>
        <div className="section-title-row">
          <h1 className="section-heading" id="websites-title">
            Websites
          </h1>
          <span className="status-pill">Live · server checks</span>
        </div>
        <p className="section-lede">
          Keep the sites you watch in one list. A check runs on the server, follows
          redirects and records the HTTP answer and the time. A site says “not checked
          yet” until that check actually runs.
        </p>
      </header>

      {error && (
        <p className="error-banner" role="alert">
          {error}
        </p>
      )}

      <section aria-label="Website summary" className="stat-row">
        <article className="stat-card">
          <p className="stat-label">Sites</p>
          <p className="stat-value">{loading ? '—' : websites.length}</p>
          <p className="stat-foot">Saved to this account</p>
        </article>
        <article className="stat-card">
          <p className="stat-label">Up</p>
          <p className="stat-value">{loading ? '—' : up}</p>
          <p className="stat-foot">From completed checks</p>
        </article>
        <article className="stat-card">
          <p className="stat-label">Down</p>
          <p className="stat-value">{loading ? '—' : down}</p>
          <p className="stat-foot">From completed checks</p>
        </article>
        <article className="stat-card">
          <p className="stat-label">Not checked</p>
          <p className="stat-value">{loading ? '—' : unchecked}</p>
          <p className="stat-foot">No result yet</p>
        </article>
      </section>

      <section className="panel" aria-labelledby="website-form-title">
        <div className="panel-head">
          <h2 className="panel-title" id="website-form-title">
            {editingId ? 'Edit website' : 'Add a website'}
          </h2>
          <span className="panel-tag">Own sites only</span>
        </div>
        <form className="form-grid" onSubmit={submit}>
          <label className="field" htmlFor="website-name">
            <span>Name</span>
            <input
              id="website-name"
              maxLength={120}
              onChange={(event) => setName(event.target.value)}
              placeholder="Example Studio"
              value={name}
            />
          </label>
          <label className="field" htmlFor="website-url">
            <span>URL</span>
            <input
              id="website-url"
              maxLength={500}
              onChange={(event) => setUrl(event.target.value)}
              placeholder="https://example.com"
              type="url"
              value={url}
            />
          </label>
          <div className="form-actions field-wide">
            <button className="button button-primary" disabled={saving} type="submit">
              {saving
                ? 'Saving…'
                : editingId
                  ? 'Save changes'
                  : 'Add website'}
            </button>
            {editingId && (
              <button className="button button-quiet" onClick={resetForm} type="button">
                Cancel
              </button>
            )}
          </div>
          {notice && <p className="form-note field-wide">{notice}</p>}
        </form>
      </section>

      <section className="panel" aria-labelledby="website-list-title">
        <div className="panel-head">
          <h2 className="panel-title" id="website-list-title">
            Your sites
          </h2>
          <span className="panel-tag">{websites.length} stored</span>
        </div>
        {loading ? (
          <p className="empty-state">Reading your sites…</p>
        ) : websites.length === 0 ? (
          <p className="empty-state">
            No websites yet. Add the first site in the form above, then choose “Check
            now” to record a real result.
          </p>
        ) : (
          <table className="data-table">
            <caption className="visually-hidden">Websites saved to your account</caption>
            <thead>
              <tr>
                <th scope="col">Site</th>
                <th scope="col">Status</th>
                <th scope="col">Last checked</th>
                <th scope="col">Actions</th>
              </tr>
            </thead>
            <tbody>
              {websites.map((site) => (
                <tr id={`website-${site.id}`} key={site.id}>
                  <th scope="row">
                    <a className="inline-link" href={site.url} rel="noreferrer" target="_blank">
                      {site.name}
                    </a>
                    <span className="thread-meta"> {site.url}</span>
                  </th>
                  <td>
                    <span className="status-pill">{statusLabel(site)}</span>
                    {site.last_error && (
                      <span className="thread-meta"> {site.last_error}</span>
                    )}
                  </td>
                  <td>{when(site.last_checked_at)}</td>
                  <td>
                    <button
                      className="row-action"
                      disabled={checkingId === site.id}
                      onClick={() => void check(site)}
                      type="button"
                    >
                      {checkingId === site.id ? 'Checking…' : 'Check now'}
                    </button>{' '}
                    <button className="row-action" onClick={() => edit(site)} type="button">
                      Edit
                    </button>{' '}
                    <button className="row-action" onClick={() => void remove(site)} type="button">
                      Delete
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <p className="panel-note">
          A failed check is recorded as down with the error. No site is marked up from
          the URL alone.
        </p>
      </section>
    </section>
  )
}

export default WebsitesPage
