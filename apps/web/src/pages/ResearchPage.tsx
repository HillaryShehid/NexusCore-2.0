import { useEffect, useState, type FormEvent } from 'react'
import {
  ApiError,
  askResearchNote,
  deleteResearchNote,
  listResearchNotes,
  type ResearchNote,
} from '../lib/api'
import { useHashScroll } from '../lib/useHashScroll'
import PageHeaderIcon from '../components/PageHeaderIcon'
import { researchPage } from './destinations'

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

function ResearchPage() {
  const [notes, setNotes] = useState<ResearchNote[]>([])
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)
  useHashScroll(!loading)
  const [question, setQuestion] = useState('')
  const [asking, setAsking] = useState(false)
  const [askError, setAskError] = useState<string | null>(null)
  const [search, setSearch] = useState('')
  const [appliedSearch, setAppliedSearch] = useState('')
  const [busyId, setBusyId] = useState<string | null>(null)

  async function load(query: string) {
    try {
      setNotes(await listResearchNotes(query))
      setLoadError(null)
    } catch (cause) {
      setLoadError(message(cause, 'Could not read your research notes.'))
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    setLoading(true)
    void load(appliedSearch)
  }, [appliedSearch])

  async function ask(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setAskError(null)
    if (!question.trim()) {
      setAskError('Write a question first.')
      return
    }
    setAsking(true)
    try {
      const note = await askResearchNote(question.trim())
      setQuestion('')
      if (appliedSearch) {
        await load(appliedSearch)
      } else {
        setNotes((current) => [note, ...current])
      }
    } catch (cause) {
      setAskError(message(cause, 'Could not get an answer. Nothing was saved.'))
    } finally {
      setAsking(false)
    }
  }

  async function remove(note: ResearchNote) {
    if (!window.confirm(`Delete “${note.question}”? This cannot be undone.`)) return
    setBusyId(note.id)
    setLoadError(null)
    try {
      await deleteResearchNote(note.id)
      setNotes((current) => current.filter((item) => item.id !== note.id))
    } catch (cause) {
      setLoadError(message(cause, 'Could not delete that research note.'))
    } finally {
      setBusyId(null)
    }
  }

  function submitSearch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setLoading(true)
    setAppliedSearch(search.trim())
  }

  const sourceCount = notes.reduce((total, note) => total + note.sources.length, 0)
  const latest = notes[0]?.created_at

  return (
    <section aria-labelledby="research-title" className="section-page">
      <header className="section-hero">
        <PageHeaderIcon page={researchPage} />
        <p className="eyebrow">Build</p>
        <div className="section-title-row">
          <h1 className="section-heading" id="research-title">
            Research
          </h1>
          <span className="status-pill">Live · answers saved per account</span>
        </div>
        <p className="section-lede">
          Ask a question. Nexus answers through the connected model, and the note keeps
          only the source URLs that appear in that answer. No source is added by the app.
        </p>
      </header>

      {loadError && (
        <p className="error-banner" role="alert">
          {loadError}
        </p>
      )}

      <section aria-label="Research summary" className="stat-row">
        <article className="stat-card">
          <p className="stat-label">Saved notes</p>
          <p className="stat-value">{loading ? '—' : notes.length}</p>
          <p className="stat-foot">In your account</p>
        </article>
        <article className="stat-card">
          <p className="stat-label">Sources</p>
          <p className="stat-value">{loading ? '—' : sourceCount}</p>
          <p className="stat-foot">Links the model returned</p>
        </article>
        <article className="stat-card">
          <p className="stat-label">Latest note</p>
          <p className="stat-value">{loading || !latest ? '—' : when(latest)}</p>
          <p className="stat-foot">Newest saved answer</p>
        </article>
        <article className="stat-card">
          <p className="stat-label">Search</p>
          <p className="stat-value">{appliedSearch ? 'On' : 'Off'}</p>
          <p className="stat-foot">
            {appliedSearch ? `Matching “${appliedSearch}”` : 'Showing every note'}
          </p>
        </article>
      </section>

      <section className="panel" aria-labelledby="research-ask-title">
        <div className="panel-head">
          <h2 className="panel-title" id="research-ask-title">
            Ask a question
          </h2>
          <span className="panel-tag">Saved only when the model answers</span>
        </div>
        <form className="form-grid" onSubmit={ask}>
          <label className="field field-wide" htmlFor="research-question">
            <span>Question</span>
            <textarea
              id="research-question"
              maxLength={1000}
              onChange={(event) => setQuestion(event.target.value)}
              placeholder="What does the latest release note say about the launch?"
              rows={3}
              value={question}
            />
          </label>
          <div className="form-actions">
            <button className="button button-primary" disabled={asking} type="submit">
              {asking ? 'Asking…' : 'Ask and save'}
            </button>
          </div>
          {askError && (
            <p className="form-note form-note-error" role="alert">
              {askError}
            </p>
          )}
        </form>
      </section>

      <section className="panel" aria-labelledby="research-list-title">
        <div className="panel-head">
          <h2 className="panel-title" id="research-list-title">
            Saved research
          </h2>
          <span className="panel-tag">Newest first</span>
        </div>
        <form className="form-grid" onSubmit={submitSearch}>
          <label className="field field-wide" htmlFor="research-search">
            <span>Search saved notes</span>
            <input
              id="research-search"
              maxLength={200}
              onChange={(event) => setSearch(event.target.value)}
              placeholder="Search the question or the answer"
              value={search}
            />
          </label>
          <div className="form-actions">
            <button className="button button-quiet" type="submit">
              Search
            </button>
          </div>
        </form>

        {loading ? (
          <p className="empty-state">Reading your research notes…</p>
        ) : notes.length === 0 ? (
          <p className="empty-state">
            {appliedSearch
              ? `No saved notes match “${appliedSearch}”. Try a shorter search.`
              : 'No research notes yet. Ask a question above and choose Ask and save.'}
          </p>
        ) : (
          <div className="dash-grid">
            {notes.map((note) => (
              <article className="panel" id={`research-${note.id}`} key={note.id}>
                <div className="panel-head">
                  <h3 className="panel-title">{note.question}</h3>
                  <span className="panel-tag">{when(note.created_at)}</span>
                </div>
                <p className="plain-list">{note.answer}</p>
                {note.sources.length === 0 ? (
                  <p className="panel-note">The model returned no source URL.</p>
                ) : (
                  <>
                    <ul className="plain-list">
                      {note.sources.map((source) => (
                        <li key={source.url}>
                          <a
                            className="inline-link"
                            href={source.url}
                            rel="noreferrer"
                            target="_blank"
                          >
                            {source.title}
                          </a>
                        </li>
                      ))}
                    </ul>
                    <p className="panel-note">
                      These are the links the model wrote. Nexus does not fetch or verify
                      them.
                    </p>
                  </>
                )}
                <div className="form-actions">
                  <button
                    className="row-action"
                    disabled={busyId === note.id}
                    onClick={() => void remove(note)}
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

export default ResearchPage
