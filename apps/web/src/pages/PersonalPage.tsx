import { useCallback, useEffect, useState, type FormEvent } from 'react'
import {
  ApiError,
  createGoal,
  createPersonalNote,
  deleteGoal,
  deletePersonalNote,
  listGoals,
  listPersonalNotes,
  updateGoal,
  updatePersonalNote,
  type Goal,
  type PersonalNote,
} from '../lib/api'
import { useHashScroll } from '../lib/useHashScroll'
import PageHeaderIcon from '../components/PageHeaderIcon'
import BestSelfPanel from '../components/BestSelfPanel'
import { personalPage } from './destinations'

function message(cause: unknown, fallback: string): string {
  return cause instanceof ApiError ? cause.message : fallback
}

function when(value: string | null): string {
  if (!value) return 'No date'
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return value
  return parsed.toLocaleDateString(undefined, {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
  })
}

function PersonalPage() {
  const [notes, setNotes] = useState<PersonalNote[]>([])
  const [goals, setGoals] = useState<Goal[]>([])
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)
  useHashScroll(!loading)

  const [noteTitle, setNoteTitle] = useState('')
  const [noteBody, setNoteBody] = useState('')
  const [addingNote, setAddingNote] = useState(false)
  const [noteNotice, setNoteNotice] = useState<string | null>(null)
  const [noteError, setNoteError] = useState<string | null>(null)

  const [goalTitle, setGoalTitle] = useState('')
  const [goalTarget, setGoalTarget] = useState('')
  const [addingGoal, setAddingGoal] = useState(false)
  const [goalNotice, setGoalNotice] = useState<string | null>(null)
  const [goalError, setGoalError] = useState<string | null>(null)

  const [editingNoteId, setEditingNoteId] = useState<string | null>(null)
  const [editNoteTitle, setEditNoteTitle] = useState('')
  const [editNoteBody, setEditNoteBody] = useState('')
  const [savingNote, setSavingNote] = useState(false)

  const [editingGoalId, setEditingGoalId] = useState<string | null>(null)
  const [editGoalTitle, setEditGoalTitle] = useState('')
  const [editGoalTarget, setEditGoalTarget] = useState('')
  const [savingGoal, setSavingGoal] = useState(false)

  const refresh = useCallback(async () => {
    try {
      const [nextNotes, nextGoals] = await Promise.all([listPersonalNotes(), listGoals()])
      setNotes(nextNotes)
      setGoals(nextGoals)
      setLoadError(null)
    } catch (cause) {
      setLoadError(message(cause, 'Could not read your notes and goals.'))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void refresh()
  }, [refresh])

  async function submitNote(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setNoteError(null)
    setNoteNotice(null)
    if (!noteTitle.trim()) {
      setNoteError('Give the note a title first.')
      return
    }
    setAddingNote(true)
    try {
      const created = await createPersonalNote({
        title: noteTitle.trim(),
        body: noteBody.trim(),
      })
      setNoteTitle('')
      setNoteBody('')
      setNoteNotice(`Saved ${created.title}.`)
      await refresh()
    } catch (cause) {
      setNoteError(message(cause, 'Could not save that note.'))
    } finally {
      setAddingNote(false)
    }
  }

  async function submitGoal(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setGoalError(null)
    setGoalNotice(null)
    if (!goalTitle.trim()) {
      setGoalError('Give the goal a title first.')
      return
    }
    setAddingGoal(true)
    try {
      const created = await createGoal({
        title: goalTitle.trim(),
        target_date: goalTarget || null,
      })
      setGoalTitle('')
      setGoalTarget('')
      setGoalNotice(`Added ${created.title}.`)
      await refresh()
    } catch (cause) {
      setGoalError(message(cause, 'Could not add that goal.'))
    } finally {
      setAddingGoal(false)
    }
  }

  function startNoteEdit(note: PersonalNote) {
    setEditingNoteId(note.id)
    setEditNoteTitle(note.title)
    setEditNoteBody(note.body)
    setNoteError(null)
    setNoteNotice(null)
  }

  async function saveNote(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!editingNoteId) return
    setNoteError(null)
    setNoteNotice(null)
    setSavingNote(true)
    try {
      const updated = await updatePersonalNote(editingNoteId, {
        title: editNoteTitle.trim(),
        body: editNoteBody.trim(),
      })
      setEditingNoteId(null)
      setNoteNotice(`Updated ${updated.title}.`)
      await refresh()
    } catch (cause) {
      setNoteError(message(cause, 'Could not update that note.'))
    } finally {
      setSavingNote(false)
    }
  }

  function startGoalEdit(goal: Goal) {
    setEditingGoalId(goal.id)
    setEditGoalTitle(goal.title)
    setEditGoalTarget(goal.target_date ?? '')
    setGoalError(null)
    setGoalNotice(null)
  }

  async function saveGoal(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!editingGoalId) return
    setGoalError(null)
    setGoalNotice(null)
    setSavingGoal(true)
    try {
      const updated = await updateGoal(editingGoalId, {
        title: editGoalTitle.trim(),
        target_date: editGoalTarget || null,
      })
      setEditingGoalId(null)
      setGoalNotice(`Updated ${updated.title}.`)
      await refresh()
    } catch (cause) {
      setGoalError(message(cause, 'Could not update that goal.'))
    } finally {
      setSavingGoal(false)
    }
  }

  async function toggleGoal(goal: Goal) {
    setGoalError(null)
    setGoalNotice(null)
    try {
      await updateGoal(goal.id, { done: !goal.done })
      await refresh()
    } catch (cause) {
      setGoalError(message(cause, 'Could not change that goal.'))
    }
  }

  async function removeNote(note: PersonalNote) {
    setNoteError(null)
    setNoteNotice(null)
    try {
      await deletePersonalNote(note.id)
      if (editingNoteId === note.id) setEditingNoteId(null)
      setNoteNotice(`Removed ${note.title}.`)
      await refresh()
    } catch (cause) {
      setNoteError(message(cause, 'Could not remove that note.'))
    }
  }

  async function removeGoal(goal: Goal) {
    setGoalError(null)
    setGoalNotice(null)
    try {
      await deleteGoal(goal.id)
      if (editingGoalId === goal.id) setEditingGoalId(null)
      setGoalNotice(`Removed ${goal.title}.`)
      await refresh()
    } catch (cause) {
      setGoalError(message(cause, 'Could not remove that goal.'))
    }
  }

  const done = goals.filter((goal) => goal.done).length

  return (
    <section aria-labelledby="personal-title" className="section-page">
      <header className="section-hero">
        <PageHeaderIcon page={personalPage} />
        <p className="eyebrow">Personal</p>
        <div className="section-title-row">
          <h1 className="section-heading" id="personal-title">
            Personal
          </h1>
          <span className="status-pill">Live · private to your account</span>
        </div>
        <p className="section-lede">
          Your own notes and goals. Only this account can read them. Counts below are
          counted from the rows you saved, never estimated.
        </p>
      </header>

      {loadError && (
        <p className="error-banner" role="alert">
          {loadError}
        </p>
      )}

      <section aria-label="Personal summary" className="stat-row">
        <article className="stat-card">
          <p className="stat-label">Notes</p>
          <p className="stat-value">{loading ? '—' : notes.length}</p>
          <p className="stat-foot">Saved by this account</p>
        </article>
        <article className="stat-card">
          <p className="stat-label">Goals</p>
          <p className="stat-value">{loading ? '—' : goals.length}</p>
          <p className="stat-foot">Every goal in the list</p>
        </article>
        <article className="stat-card">
          <p className="stat-label">Open</p>
          <p className="stat-value">{loading ? '—' : goals.length - done}</p>
          <p className="stat-foot">Not marked done</p>
        </article>
        <article className="stat-card">
          <p className="stat-label">Done</p>
          <p className="stat-value">{loading ? '—' : done}</p>
          <p className="stat-foot">Marked done by you</p>
        </article>
      </section>

      <BestSelfPanel />

      {loading ? (
        <p className="empty-state">Loading your notes and goals…</p>
      ) : (
        <>
          <div className="dash-grid">
            <section className="panel" aria-labelledby="new-note-panel">
              <div className="panel-head">
                <h2 className="panel-title" id="new-note-panel">
                  New note
                </h2>
                <span className="panel-tag">Plain text</span>
              </div>
              <form className="form-grid" onSubmit={submitNote}>
                <label className="field field-wide" htmlFor="new-note-title">
                  <span>New note title</span>
                  <input
                    id="new-note-title"
                    maxLength={200}
                    onChange={(event) => setNoteTitle(event.target.value)}
                    placeholder="Launch notes"
                    value={noteTitle}
                  />
                </label>
                <label className="field field-wide" htmlFor="new-note-body">
                  <span>New note body</span>
                  <textarea
                    id="new-note-body"
                    maxLength={10000}
                    onChange={(event) => setNoteBody(event.target.value)}
                    placeholder="Write anything you want to keep."
                    rows={4}
                    value={noteBody}
                  />
                </label>
                <div className="form-actions">
                  <button className="button button-primary" disabled={addingNote} type="submit">
                    {addingNote ? 'Saving…' : 'Add note'}
                  </button>
                </div>
                {noteNotice && <p className="form-note">{noteNotice}</p>}
                {noteError && (
                  <p className="form-note form-note-error" role="alert">
                    {noteError}
                  </p>
                )}
              </form>
            </section>

            <section className="panel" aria-labelledby="new-goal-panel">
              <div className="panel-head">
                <h2 className="panel-title" id="new-goal-panel">
                  New goal
                </h2>
                <span className="panel-tag">Target date is optional</span>
              </div>
              <form className="form-grid" onSubmit={submitGoal}>
                <label className="field field-wide" htmlFor="new-goal-title">
                  <span>New goal title</span>
                  <input
                    id="new-goal-title"
                    maxLength={200}
                    onChange={(event) => setGoalTitle(event.target.value)}
                    placeholder="Ship the new site"
                    value={goalTitle}
                  />
                </label>
                <label className="field field-wide" htmlFor="new-goal-target">
                  <span>Goal target date</span>
                  <input
                    id="new-goal-target"
                    onChange={(event) => setGoalTarget(event.target.value)}
                    type="date"
                    value={goalTarget}
                  />
                </label>
                <div className="form-actions">
                  <button className="button button-primary" disabled={addingGoal} type="submit">
                    {addingGoal ? 'Adding…' : 'Add goal'}
                  </button>
                </div>
                {goalNotice && <p className="form-note">{goalNotice}</p>}
                {goalError && (
                  <p className="form-note form-note-error" role="alert">
                    {goalError}
                  </p>
                )}
              </form>
            </section>
          </div>

          {editingNoteId && (
            <section className="panel" aria-labelledby="edit-note-panel">
              <div className="panel-head">
                <h2 className="panel-title" id="edit-note-panel">
                  Edit note
                </h2>
                <span className="panel-tag">Saved on this account</span>
              </div>
              <form className="form-grid" onSubmit={saveNote}>
                <label className="field field-wide" htmlFor="edit-note-title">
                  <span>Edit note title</span>
                  <input
                    id="edit-note-title"
                    maxLength={200}
                    onChange={(event) => setEditNoteTitle(event.target.value)}
                    value={editNoteTitle}
                  />
                </label>
                <label className="field field-wide" htmlFor="edit-note-body">
                  <span>Edit note body</span>
                  <textarea
                    id="edit-note-body"
                    maxLength={10000}
                    onChange={(event) => setEditNoteBody(event.target.value)}
                    rows={4}
                    value={editNoteBody}
                  />
                </label>
                <div className="form-actions">
                  <button className="button button-primary" disabled={savingNote} type="submit">
                    {savingNote ? 'Saving…' : 'Save note'}
                  </button>
                  <button
                    className="button button-quiet"
                    onClick={() => setEditingNoteId(null)}
                    type="button"
                  >
                    Cancel
                  </button>
                </div>
              </form>
            </section>
          )}

          {editingGoalId && (
            <section className="panel" aria-labelledby="edit-goal-panel">
              <div className="panel-head">
                <h2 className="panel-title" id="edit-goal-panel">
                  Edit goal
                </h2>
                <span className="panel-tag">Saved on this account</span>
              </div>
              <form className="form-grid" onSubmit={saveGoal}>
                <label className="field" htmlFor="edit-goal-title">
                  <span>Edit goal title</span>
                  <input
                    id="edit-goal-title"
                    maxLength={200}
                    onChange={(event) => setEditGoalTitle(event.target.value)}
                    value={editGoalTitle}
                  />
                </label>
                <label className="field" htmlFor="edit-goal-target">
                  <span>Edit goal target date</span>
                  <input
                    id="edit-goal-target"
                    onChange={(event) => setEditGoalTarget(event.target.value)}
                    type="date"
                    value={editGoalTarget}
                  />
                </label>
                <div className="form-actions">
                  <button className="button button-primary" disabled={savingGoal} type="submit">
                    {savingGoal ? 'Saving…' : 'Save goal'}
                  </button>
                  <button
                    className="button button-quiet"
                    onClick={() => setEditingGoalId(null)}
                    type="button"
                  >
                    Cancel
                  </button>
                </div>
              </form>
            </section>
          )}

          <section className="panel" aria-labelledby="notes-list-title">
            <div className="panel-head">
              <h2 className="panel-title" id="notes-list-title">
                Notes
              </h2>
              <span className="panel-tag">{notes.length} saved</span>
            </div>
            {notes.length === 0 ? (
              <p className="empty-state">
                No notes yet. Write your first note in the New note panel above.
              </p>
            ) : (
              <table className="data-table">
                <caption className="visually-hidden">Your saved notes</caption>
                <thead>
                  <tr>
                    <th scope="col">Title</th>
                    <th scope="col">Note</th>
                    <th scope="col">Updated</th>
                    <th scope="col">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {notes.map((note) => (
                    <tr id={`note-${note.id}`} key={note.id}>
                      <th scope="row">{note.title}</th>
                      <td>{note.body || 'No body text.'}</td>
                      <td>{when(note.updated_at)}</td>
                      <td>
                        <div className="form-actions">
                          <button
                            aria-label={`Edit ${note.title}`}
                            className="row-action"
                            onClick={() => startNoteEdit(note)}
                            type="button"
                          >
                            Edit
                          </button>
                          <button
                            aria-label={`Remove note ${note.title}`}
                            className="row-action"
                            onClick={() => void removeNote(note)}
                            type="button"
                          >
                            Remove
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </section>

          <section className="panel" aria-labelledby="goals-list-title">
            <div className="panel-head">
              <h2 className="panel-title" id="goals-list-title">
                Goals
              </h2>
              <span className="panel-tag">
                {done} of {goals.length} done
              </span>
            </div>
            {goals.length === 0 ? (
              <p className="empty-state">
                No goals yet. Add one above with an optional target date.
              </p>
            ) : (
              <table className="data-table">
                <caption className="visually-hidden">Your saved goals</caption>
                <thead>
                  <tr>
                    <th scope="col">Done</th>
                    <th scope="col">Goal</th>
                    <th scope="col">Target</th>
                    <th scope="col">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {goals.map((goal) => (
                    <tr id={`goal-${goal.id}`} key={goal.id}>
                      <td>
                        <input
                          aria-label={`Mark ${goal.title} ${goal.done ? 'not done' : 'done'}`}
                          checked={goal.done}
                          onChange={() => void toggleGoal(goal)}
                          type="checkbox"
                        />
                      </td>
                      <th scope="row">{goal.title}</th>
                      <td>{when(goal.target_date)}</td>
                      <td>
                        <div className="form-actions">
                          <button
                            aria-label={`Edit goal ${goal.title}`}
                            className="row-action"
                            onClick={() => startGoalEdit(goal)}
                            type="button"
                          >
                            Edit
                          </button>
                          <button
                            aria-label={`Remove goal ${goal.title}`}
                            className="row-action"
                            onClick={() => void removeGoal(goal)}
                            type="button"
                          >
                            Remove
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            {goalError && goals.length > 0 && (
              <p className="form-note form-note-error" role="alert">
                {goalError}
              </p>
            )}
          </section>
        </>
      )}
    </section>
  )
}

export default PersonalPage
