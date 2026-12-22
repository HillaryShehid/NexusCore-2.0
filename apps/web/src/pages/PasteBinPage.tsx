import { useCallback, useEffect, useState, type FormEvent } from 'react'
import {
  ApiError,
  createPaste,
  deletePaste,
  listPastes,
  updatePaste,
  type Paste,
} from '../lib/api'
import PageHeaderIcon from '../components/PageHeaderIcon'
import { pasteBinPage } from './destinations'

const PREVIEW_LENGTH = 600

async function copyText(value: string): Promise<void> {
  if (!navigator.clipboard?.writeText) {
    throw new Error('Clipboard is not available.')
  }
  await navigator.clipboard.writeText(value)
}

function message(cause: unknown, fallback: string): string {
  return cause instanceof ApiError ? cause.message : fallback
}

function looksLikeSecretWarning(cause: unknown): string | null {
  if (cause instanceof ApiError && /key or password/i.test(cause.message)) {
    return cause.message
  }
  return null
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

function PasteBinPage() {
  const [pastes, setPastes] = useState<Paste[]>([])
  const [query, setQuery] = useState('')
  const [loading, setLoading] = useState(true)
  const [reload, setReload] = useState(0)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [warning, setWarning] = useState<string | null>(null)
  const [formError, setFormError] = useState<string | null>(null)

  const [body, setBody] = useState('')
  const [note, setNote] = useState('')
  const [saving, setSaving] = useState(false)

  const [focusedId] = useState<string | null>(() =>
    typeof window === 'undefined'
      ? null
      : new URLSearchParams(window.location.search).get('paste'),
  )
  const [expanded, setExpanded] = useState<Set<string>>(() => new Set())
  const [editingId, setEditingId] = useState<string | null>(null)
  const [editTitle, setEditTitle] = useState('')
  const [editNote, setEditNote] = useState('')
  const [savingEdit, setSavingEdit] = useState(false)
  const [confirmId, setConfirmId] = useState<string | null>(null)
  const [deletingId, setDeletingId] = useState<string | null>(null)
  const [copyId, setCopyId] = useState<string | null>(null)

  const refresh = useCallback(async (search: string) => {
    try {
      const next = await listPastes(search)
      setPastes(Array.isArray(next) ? next : [])
      setLoadError(null)
    } catch (cause) {
      setLoadError(message(cause, 'Could not read your pastes.'))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    let active = true
    const timer = window.setTimeout(() => {
      void refresh(query).then(() => {
        if (!active) return
      })
    }, 220)
    return () => {
      active = false
      window.clearTimeout(timer)
    }
  }, [query, reload, refresh])

  useEffect(() => {
    if (!focusedId || pastes.length === 0) return
    if (!pastes.some((item) => item.id === focusedId)) return
    setExpanded((current) => {
      if (current.has(focusedId)) return current
      const next = new Set(current)
      next.add(focusedId)
      return next
    })
    const node = document.getElementById(`paste-${focusedId}`)
    node?.scrollIntoView?.({ block: 'start', behavior: 'smooth' })
  }, [focusedId, pastes])

  async function submitPaste(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setFormError(null)
    setWarning(null)
    setNotice(null)
    if (!body.trim()) {
      setFormError('Paste some text first.')
      return
    }
    setSaving(true)
    try {
      const created = await createPaste({ body, note })
      setBody('')
      setNote('')
      setNotice(`Saved “${created.title}”.`)
      setExpanded((current) => new Set(current).add(created.id))
      setReload((value) => value + 1)
    } catch (cause) {
      const secret = looksLikeSecretWarning(cause)
      if (secret) setWarning(secret)
      else setFormError(message(cause, 'Could not save that paste.'))
    } finally {
      setSaving(false)
    }
  }

  function startEdit(paste: Paste) {
    setEditingId(paste.id)
    setEditTitle(paste.title)
    setEditNote(paste.note)
    setFormError(null)
    setWarning(null)
    setNotice(null)
  }

  async function saveEdit(event: FormEvent<HTMLFormElement>, pasteId: string) {
    event.preventDefault()
    setFormError(null)
    setWarning(null)
    setNotice(null)
    setSavingEdit(true)
    try {
      const updated = await updatePaste(pasteId, {
        title: editTitle.trim(),
        note: editNote,
      })
      setEditingId(null)
      setNotice(`Renamed to “${updated.title}”.`)
      setReload((value) => value + 1)
    } catch (cause) {
      const secret = looksLikeSecretWarning(cause)
      if (secret) setWarning(secret)
      else setFormError(message(cause, 'Could not rename that paste.'))
    } finally {
      setSavingEdit(false)
    }
  }

  async function copyPaste(paste: Paste) {
    setLoadError(null)
    setWarning(null)
    setNotice(null)
    try {
      await copyText(paste.body)
      setCopyId(paste.id)
      setNotice('Copied the paste text.')
    } catch {
      setLoadError('Could not copy. Select the text and copy it.')
    }
  }

  async function removePaste(paste: Paste) {
    setLoadError(null)
    setNotice(null)
    setDeletingId(paste.id)
    try {
      await deletePaste(paste.id)
      setConfirmId(null)
      if (editingId === paste.id) setEditingId(null)
      setNotice(`Deleted “${paste.title}”.`)
      setReload((value) => value + 1)
    } catch (cause) {
      setLoadError(message(cause, 'Could not delete that paste.'))
    } finally {
      setDeletingId(null)
    }
  }

  function toggleExpanded(pasteId: string) {
    setExpanded((current) => {
      const next = new Set(current)
      if (next.has(pasteId)) next.delete(pasteId)
      else next.add(pasteId)
      return next
    })
  }

  return (
    <section aria-labelledby="paste-bin-title" className="section-page paste-bin-page">
      <header className="section-hero">
        <PageHeaderIcon page={pasteBinPage} />
        <p className="eyebrow">Personal</p>
        <div className="section-title-row">
          <h1 className="section-heading" id="paste-bin-title">
            Paste bin
          </h1>
          <span className="status-pill">Live · private to your account</span>
        </div>
        <p className="section-lede">
          Keep a spec, guide, code or list where you can find it again. Long chat
          pastes save here by themselves. Plain text only.
        </p>
      </header>

      {loadError && (
        <p className="error-banner" role="alert">
          {loadError}
        </p>
      )}

      <div className="dash-grid">
        <section className="panel" aria-labelledby="new-paste-title">
          <div className="panel-head">
            <h2 className="panel-title" id="new-paste-title">
              New paste
            </h2>
            <span className="panel-tag">{body.length.toLocaleString()} characters</span>
          </div>
          <form className="form-grid" onSubmit={submitPaste}>
            <label className="field field-wide" htmlFor="new-paste-body">
              <span>Pasted text</span>
              <textarea
                id="new-paste-body"
                onChange={(event) => setBody(event.target.value)}
                placeholder="Paste a spec, guide, code or list here."
                rows={8}
                value={body}
              />
            </label>
            <p className="field-hint field-wide">
              The title is picked from the first line. You can rename it later.
            </p>
            <label className="field field-wide" htmlFor="new-paste-note">
              <span>Note (optional)</span>
              <input
                id="new-paste-note"
                maxLength={500}
                onChange={(event) => setNote(event.target.value)}
                placeholder="Why you kept it"
                value={note}
              />
            </label>
            <div className="form-actions">
              <button className="button button-primary" disabled={saving} type="submit">
                {saving ? 'Saving…' : 'Save paste'}
              </button>
            </div>
            {notice && (
              <p className="form-note field-wide" role="status">
                {notice}
              </p>
            )}
            {warning && (
              <p className="paste-warning field-wide" role="status">
                {warning}
              </p>
            )}
            {formError && (
              <p className="form-note form-note-error field-wide" role="alert">
                {formError}
              </p>
            )}
          </form>
        </section>

        <section className="panel" aria-labelledby="paste-list-title">
          <div className="panel-head">
            <h2 className="panel-title" id="paste-list-title">
              Saved pastes
            </h2>
            <span className="panel-tag">{loading ? 'Reading' : `${pastes.length} shown`}</span>
          </div>
          <label className="field field-wide paste-search" htmlFor="paste-search">
            <span>Search pastes</span>
            <input
              id="paste-search"
              onChange={(event) => setQuery(event.target.value)}
              placeholder="Search by words in the title or text"
              type="search"
              value={query}
            />
          </label>
          <p className="field-hint">
            Newest first. Search looks at titles, notes and the full text.
          </p>

          {loading ? (
            <p className="empty-state">Reading your pastes…</p>
          ) : pastes.length === 0 ? (
            <p className="empty-state">
              {query.trim()
                ? `No pastes match “${query.trim()}”. Try a different word.`
                : 'No pastes yet. Paste a spec, guide, code or list above, or send a long paste in chat.'}
            </p>
          ) : (
            <div className="paste-list">
              {pastes.map((paste) => {
                const isExpanded = expanded.has(paste.id)
                const canExpand = paste.body.length > PREVIEW_LENGTH
                const preview = canExpand
                  ? `${paste.body.slice(0, PREVIEW_LENGTH).trimEnd()}…`
                  : paste.body
                const isFocused = focusedId === paste.id
                return (
                  <article
                    className={`paste-card${isFocused ? ' is-focused' : ''}`}
                    id={`paste-${paste.id}`}
                    key={paste.id}
                  >
                    <div className="paste-card-head">
                      <div className="paste-card-title-wrap">
                        <h3 className="paste-title">{paste.title}</h3>
                        <p className="paste-meta">
                          {when(paste.created_at)} ·{' '}
                          {paste.character_count.toLocaleString()} characters
                          {paste.source === 'chat' ? ' · from chat' : ''}
                        </p>
                      </div>
                      <div className="paste-actions">
                        {canExpand && (
                          <button
                            aria-label={`${isExpanded ? 'Show less' : 'Show full text'} of ${paste.title}`}
                            className="paste-action paste-action-expand"
                            onClick={() => toggleExpanded(paste.id)}
                            type="button"
                          >
                            {isExpanded ? 'Show less' : 'Show full text'}
                          </button>
                        )}
                        <button
                          aria-label={`Copy ${paste.title}`}
                          className="paste-action"
                          onClick={() => void copyPaste(paste)}
                          type="button"
                        >
                          {copyId === paste.id ? 'Copied' : 'Copy'}
                        </button>
                        <button
                          aria-label={`Rename ${paste.title}`}
                          className="paste-action"
                          onClick={() => startEdit(paste)}
                          type="button"
                        >
                          Rename
                        </button>
                        <button
                          aria-label={`Delete ${paste.title}`}
                          className="paste-action paste-action-delete"
                          onClick={() => setConfirmId(paste.id)}
                          type="button"
                        >
                          Delete
                        </button>
                      </div>
                    </div>

                    {paste.note && <p className="paste-note">{paste.note}</p>}

                    {editingId === paste.id ? (
                      <form
                        className="form-grid paste-edit-form"
                        onSubmit={(event) => void saveEdit(event, paste.id)}
                      >
                        <label className="field" htmlFor={`paste-edit-title-${paste.id}`}>
                          <span>Paste title</span>
                          <input
                            id={`paste-edit-title-${paste.id}`}
                            maxLength={80}
                            onChange={(event) => setEditTitle(event.target.value)}
                            value={editTitle}
                          />
                        </label>
                        <label className="field" htmlFor={`paste-edit-note-${paste.id}`}>
                          <span>Paste note</span>
                          <input
                            id={`paste-edit-note-${paste.id}`}
                            maxLength={500}
                            onChange={(event) => setEditNote(event.target.value)}
                            value={editNote}
                          />
                        </label>
                        <div className="form-actions field-wide">
                          <button
                            className="button button-primary"
                            disabled={savingEdit}
                            type="submit"
                          >
                            {savingEdit ? 'Saving…' : 'Save changes'}
                          </button>
                          <button
                            className="button button-quiet"
                            onClick={() => setEditingId(null)}
                            type="button"
                          >
                            Cancel
                          </button>
                        </div>
                      </form>
                    ) : (
                      <pre className="paste-text">
                        {isExpanded ? paste.body : preview}
                      </pre>
                    )}

                    {confirmId === paste.id && (
                      <div
                        aria-label={`Confirm delete ${paste.title}`}
                        className="paste-confirm"
                        role="group"
                      >
                        <span>
                          Delete “{paste.title}”? This cannot be undone.
                        </span>
                        <div className="form-actions">
                          <button
                            className="button button-primary"
                            disabled={deletingId === paste.id}
                            onClick={() => void removePaste(paste)}
                            type="button"
                          >
                            {deletingId === paste.id ? 'Deleting…' : 'Delete paste'}
                          </button>
                          <button
                            className="button button-quiet"
                            onClick={() => setConfirmId(null)}
                            type="button"
                          >
                            Keep it
                          </button>
                        </div>
                      </div>
                    )}
                  </article>
                )
              })}
            </div>
          )}
        </section>
      </div>
    </section>
  )
}

export default PasteBinPage
