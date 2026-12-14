import { useEffect, useState, type FormEvent } from 'react'
import { ApiError } from '../lib/api'
import { useAuth } from '../lib/auth'

type SaveState = 'idle' | 'saving' | 'saved' | 'error'

/** The account name shown in the greeting and beside the avatar. */
function AccountPanel() {
  const { session, updateName } = useAuth()
  const current = session.user?.display_name ?? ''
  const [name, setName] = useState(current)
  const [state, setState] = useState<SaveState>('idle')
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    setName(current)
  }, [current])

  const trimmed = name.trim()
  const canSave = trimmed.length > 0 && trimmed !== current && state !== 'saving'

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!canSave) return
    setState('saving')
    setError(null)
    try {
      await updateName(trimmed)
      setState('saved')
    } catch (cause) {
      setState('error')
      setError(
        cause instanceof ApiError ? cause.message : 'The name could not be saved.',
      )
    }
  }

  const note =
    state === 'saved'
      ? 'Name saved.'
      : error ?? (session.user?.email ? `Signed in as ${session.user.email}.` : '')

  return (
    <section aria-labelledby="account-heading" className="panel account-panel">
      <div className="panel-head">
        <h2 className="panel-title" id="account-heading">
          Your account
        </h2>
        <span className="panel-tag">{session.local ? 'Local owner' : 'Signed in'}</span>
      </div>
      <p className="account-lede">
        This name appears in the greeting and beside your avatar. It is not your
        sign-in email.
      </p>
      <form className="account-form" onSubmit={submit}>
        <label className="account-field">
          <span>Display name</span>
          <input
            autoComplete="nickname"
            maxLength={60}
            onChange={(event) => {
              setName(event.target.value)
              setState('idle')
              setError(null)
            }}
            placeholder="Your name"
            type="text"
            value={name}
          />
        </label>
        <button
          className="button button-primary account-save"
          disabled={!canSave}
          type="submit"
        >
          {state === 'saving' ? 'Saving…' : 'Save name'}
        </button>
      </form>
      <p
        className={`account-status account-status-${state}`}
        role="status"
      >
        {note}
      </p>
    </section>
  )
}

export default AccountPanel
