import { useEffect, useState, type FormEvent } from 'react'
import {
  ApiError,
  createAppSpec,
  deleteAppSpec,
  listAppSpecs,
  updateAppSpec,
  type AppSpec,
  type AppSpecStatus,
} from '../lib/api'
import { useHashScroll } from '../lib/useHashScroll'
import PageHeaderIcon from '../components/PageHeaderIcon'
import { builderPage } from './destinations'

function message(cause: unknown, fallback: string): string {
  return cause instanceof ApiError ? cause.message : fallback
}

function when(value: string): string {
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return value
  return parsed.toLocaleDateString(undefined, {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
  })
}

function BuilderPage() {
  const [specs, setSpecs] = useState<AppSpec[]>([])
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)
  useHashScroll(!loading)
  const [prompt, setPrompt] = useState('')
  const [creating, setCreating] = useState(false)
  const [formError, setFormError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [busyId, setBusyId] = useState<string | null>(null)

  async function load() {
    try {
      setSpecs(await listAppSpecs())
      setLoadError(null)
    } catch (cause) {
      setLoadError(message(cause, 'Could not read your app specs.'))
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    void load()
  }, [])

  async function submitSpec(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setFormError(null)
    setNotice(null)
    if (!prompt.trim()) {
      setFormError('Write a short prompt for the app first.')
      return
    }
    setCreating(true)
    try {
      const created = await createAppSpec(prompt.trim())
      setSpecs((current) => [created, ...current])
      setPrompt('')
      setNotice(`Saved “${created.title}” as a draft.`)
    } catch (cause) {
      setFormError(message(cause, 'Could not generate that spec.'))
    } finally {
      setCreating(false)
    }
  }

  async function changeStatus(spec: AppSpec, status: AppSpecStatus) {
    setBusyId(spec.id)
    setLoadError(null)
    try {
      const updated = await updateAppSpec(spec.id, { status })
      setSpecs((current) => current.map((item) => (item.id === spec.id ? updated : item)))
    } catch (cause) {
      setLoadError(message(cause, 'Could not change that status.'))
    } finally {
      setBusyId(null)
    }
  }

  async function removeSpec(spec: AppSpec) {
    if (!window.confirm(`Delete “${spec.title}”? This cannot be undone.`)) return
    setBusyId(spec.id)
    setLoadError(null)
    try {
      await deleteAppSpec(spec.id)
      setSpecs((current) => current.filter((item) => item.id !== spec.id))
    } catch (cause) {
      setLoadError(message(cause, 'Could not delete that spec.'))
    } finally {
      setBusyId(null)
    }
  }

  const draftCount = specs.filter((spec) => spec.status === 'draft').length
  const readyCount = specs.filter((spec) => spec.status === 'ready').length
  const archivedCount = specs.filter((spec) => spec.status === 'archived').length

  return (
    <section aria-labelledby="builder-title" className="section-page">
      <header className="section-hero">
        <PageHeaderIcon page={builderPage} />
        <p className="eyebrow">Build</p>
        <div className="section-title-row">
          <h1 className="section-heading" id="builder-title">
            Builder
          </h1>
          <span className="status-pill">Live · saved per account</span>
        </div>
        <p className="section-lede">
          Describe an app in one short prompt. Builder saves a starter spec with pages,
          data and steps, so you can keep the idea and return to it.
        </p>
      </header>

      {loadError && (
        <p className="error-banner" role="alert">
          {loadError}
        </p>
      )}

      <section aria-label="Builder summary" className="stat-row">
        <article className="stat-card">
          <p className="stat-label">Saved specs</p>
          <p className="stat-value">{loading ? '—' : specs.length}</p>
          <p className="stat-foot">In your account</p>
        </article>
        <article className="stat-card">
          <p className="stat-label">Draft</p>
          <p className="stat-value">{loading ? '—' : draftCount}</p>
          <p className="stat-foot">Still being shaped</p>
        </article>
        <article className="stat-card">
          <p className="stat-label">Ready</p>
          <p className="stat-value">{loading ? '—' : readyCount}</p>
          <p className="stat-foot">Marked ready</p>
        </article>
        <article className="stat-card">
          <p className="stat-label">Archived</p>
          <p className="stat-value">{loading ? '—' : archivedCount}</p>
          <p className="stat-foot">Kept out of the way</p>
        </article>
      </section>

      <section className="panel" aria-labelledby="builder-new-title">
        <div className="panel-head">
          <h2 className="panel-title" id="builder-new-title">
            New app spec
          </h2>
          <span className="panel-tag">Saved to your account</span>
        </div>
        <form className="form-grid" onSubmit={submitSpec}>
          <label className="field field-wide" htmlFor="builder-prompt">
            <span>What should the app do?</span>
            <textarea
              id="builder-prompt"
              maxLength={2000}
              onChange={(event) => setPrompt(event.target.value)}
              placeholder="A booking app for a barber shop with services, times and deposits."
              rows={4}
              value={prompt}
            />
          </label>
          <div className="form-actions">
            <button className="button button-primary" disabled={creating} type="submit">
              {creating ? 'Generating…' : 'Generate spec'}
            </button>
          </div>
          {notice && <p className="form-note">{notice}</p>}
          {formError && (
            <p className="form-note form-note-error" role="alert">
              {formError}
            </p>
          )}
        </form>
      </section>

      <section className="panel" aria-labelledby="builder-list-title">
        <div className="panel-head">
          <h2 className="panel-title" id="builder-list-title">
            Saved specs
          </h2>
          <span className="panel-tag">Newest first</span>
        </div>
        {loading ? (
          <p className="empty-state">Reading your specs…</p>
        ) : specs.length === 0 ? (
          <p className="empty-state">
            No app specs yet. Write the app you want above and choose{' '}
            <strong>Generate spec</strong>.
          </p>
        ) : (
          <div className="panel-stack">
            {specs.map((spec) => (
              <article className="panel" id={`spec-${spec.id}`} key={spec.id}>
                <div className="panel-head">
                  <div>
                    <h3 className="panel-title">{spec.title}</h3>
                    <p className="panel-note">
                      Saved {when(spec.created_at)} · {spec.status}
                    </p>
                  </div>
                  <select
                    aria-label={`Status for ${spec.title}`}
                    className="row-action"
                    disabled={busyId === spec.id}
                    onChange={(event) =>
                      void changeStatus(spec, event.target.value as AppSpecStatus)
                    }
                    value={spec.status}
                  >
                    <option value="draft">Draft</option>
                    <option value="ready">Ready</option>
                    <option value="archived">Archived</option>
                  </select>
                </div>
                <p className="panel-note">{spec.prompt}</p>
                <div className="dash-grid">
                  <div>
                    <p className="stat-label">Pages</p>
                    <ul className="plain-list">
                      {spec.plan.pages.map((page) => (
                        <li key={page}>{page}</li>
                      ))}
                    </ul>
                  </div>
                  <div>
                    <p className="stat-label">Data</p>
                    <ul className="plain-list">
                      {spec.plan.data.map((item) => (
                        <li key={item}>{item}</li>
                      ))}
                    </ul>
                  </div>
                </div>
                <p className="stat-label">Steps</p>
                <ol className="plain-list">
                  {spec.plan.steps.map((step) => (
                    <li key={step}>{step}</li>
                  ))}
                </ol>
                <div className="form-actions">
                  <button
                    className="row-action"
                    disabled={busyId === spec.id}
                    onClick={() => void removeSpec(spec)}
                    type="button"
                  >
                    Delete
                  </button>
                </div>
              </article>
            ))}
          </div>
        )}
      </section>
    </section>
  )
}

export default BuilderPage
