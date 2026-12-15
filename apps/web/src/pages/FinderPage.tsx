import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import {
  ApiError,
  findAcrossWorkspace,
  type FinderResult,
} from '../lib/api'
import PageHeaderIcon from '../components/PageHeaderIcon'
import { supportsViewTransition } from '../lib/paths'
import { finderPage } from './destinations'

function FinderPage() {
  const [query, setQuery] = useState('')
  const [result, setResult] = useState<FinderResult | null>(null)
  const [searching, setSearching] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const cleaned = query.trim()
    if (!cleaned) return
    setSearching(true)
    setError(null)
    try {
      setResult(await findAcrossWorkspace(cleaned))
    } catch (cause) {
      setError(
        cause instanceof ApiError ? cause.message : 'Could not search your records.',
      )
    } finally {
      setSearching(false)
    }
  }

  const itemCount =
    result?.groups.reduce((total, group) => total + group.items.length, 0) ?? 0

  return (
    <section aria-labelledby="finder-title" className="section-page">
      <header className="section-hero">
        <PageHeaderIcon page={finderPage} />
        <p className="eyebrow">Personal</p>
        <div className="section-title-row">
          <h1 className="section-heading" id="finder-title">
            Finder
          </h1>
          <span className="status-pill">Live · your records</span>
        </div>
        <p className="section-lede">
          One box searches the conversations, notes, goals, app specs, research notes and
          payments saved to this account. Each result opens the page that holds it.
        </p>
      </header>

      <section className="panel" aria-labelledby="finder-search-title">
        <div className="panel-head">
          <h2 className="panel-title" id="finder-search-title">
            Search your workspace
          </h2>
          <span className="panel-tag">Private to this account</span>
        </div>
        <form className="form-grid" onSubmit={submit}>
          <label className="field field-wide" htmlFor="finder-query">
            <span>Search</span>
            <input
              id="finder-query"
              maxLength={200}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="A name, a word from a note, a client, a goal…"
              value={query}
            />
          </label>
          <div className="form-actions field-wide">
            <button
              className="button button-primary"
              disabled={searching || !query.trim()}
              type="submit"
            >
              {searching ? 'Searching…' : 'Search'}
            </button>
          </div>
        </form>
        {error && (
          <p className="form-note form-note-error" role="alert">
            {error}
          </p>
        )}
      </section>

      {!result ? (
        <section className="panel" aria-labelledby="finder-empty-title">
          <div className="panel-head">
            <h2 className="panel-title" id="finder-empty-title">
              Nothing searched yet
            </h2>
            <span className="panel-tag">0 results</span>
          </div>
          <p className="empty-state">
            Type a word above and choose Search. The result list will show the saved
            conversations and records that contain it. Nothing is guessed or fetched from
            outside your account.
          </p>
        </section>
      ) : itemCount === 0 ? (
        <section className="panel" aria-labelledby="finder-none-title">
          <div className="panel-head">
            <h2 className="panel-title" id="finder-none-title">
              No matches
            </h2>
            <span className="panel-tag">{result.query}</span>
          </div>
          <p className="empty-state">
            Nothing in your saved records contains “{result.query}”. Try a shorter word
            or the name on the record.
          </p>
        </section>
      ) : (
        <section className="panel" aria-labelledby="finder-results-title">
          <div className="panel-head">
            <h2 className="panel-title" id="finder-results-title">
              Results for “{result.query}”
            </h2>
            <span className="panel-tag">
              {itemCount} {itemCount === 1 ? 'result' : 'results'}
            </span>
          </div>
          <div aria-live="polite" className="thread-list">
            {result.groups.map((group) => (
              <section aria-labelledby={`finder-${group.type}`} key={group.type}>
                <div className="panel-head">
                  <h3 className="panel-title" id={`finder-${group.type}`}>
                    {group.label}
                  </h3>
                  <span className="panel-tag">{group.items.length}</span>
                </div>
                <div className="thread-list">
                  {group.items.map((item) => (
                    <Link
                      className="thread-row"
                      key={`${group.type}-${item.id}`}
                      to={item.path}
                      viewTransition={supportsViewTransition()}
                    >
                      <span className="thread-name">{item.title}</span>
                      <span className="thread-preview">{item.detail}</span>
                    </Link>
                  ))}
                </div>
              </section>
            ))}
          </div>
        </section>
      )}
    </section>
  )
}

export default FinderPage
