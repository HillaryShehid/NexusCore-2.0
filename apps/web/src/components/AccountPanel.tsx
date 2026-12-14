import { useEffect, useState, type FormEvent } from 'react'
import { ApiError } from '../lib/api'
import { useAuth } from '../lib/auth'

type SaveState = 'idle' | 'saving' | 'saved' | 'error'

/** The account name and the optional custom Nexus personality. */
function AccountPanel() {
  const { session, updateName, updatePersonality } = useAuth()
  const current = session.user?.display_name ?? ''
  const currentPersonality = session.user?.personality ?? ''
  const [name, setName] = useState(current)
  const [state, setState] = useState<SaveState>('idle')
  const [error, setError] = useState<string | null>(null)
  const [personality, setPersonality] = useState(currentPersonality)
  const [personalityState, setPersonalityState] = useState<SaveState>('idle')
  const [personalityError, setPersonalityError] = useState<string | null>(null)

  useEffect(() => {
    setName(current)
  }, [current])

  useEffect(() => {
    setPersonality(currentPersonality)
  }, [currentPersonality])

  const trimmed = name.trim()
  const canSave = trimmed.length > 0 && trimmed !== current && state !== 'saving'

  const trimmedPersonality = personality.trim()
  const canSavePersonality =
    trimmedPersonality !== currentPersonality && personalityState !== 'saving'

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

  async function submitPersonality(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!canSavePersonality) return
    setPersonalityState('saving')
    setPersonalityError(null)
    try {
      await updatePersonality(trimmedPersonality)
      setPersonalityState('saved')
    } catch (cause) {
      setPersonalityState('error')
      setPersonalityError(
        cause instanceof ApiError
          ? cause.message
          : 'The personality could not be saved.',
      )
    }
  }

  const note =
    state === 'saved'
      ? 'Name saved.'
      : error ?? (session.user?.email ? `Signed in as ${session.user.email}.` : '')

  const personalityNote =
    personalityState === 'saved'
      ? 'Personality saved.'
      : personalityError ??
        (currentPersonality
          ? 'Your custom personality is active.'
          : 'Using the default Nexus personality.')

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

      <form className="account-form account-form-personality" onSubmit={submitPersonality}>
        <label className="account-field account-field-wide" htmlFor="account-personality">
          <span>Nexus personality</span>
          <textarea
            aria-describedby="account-personality-help"
            id="account-personality"
            maxLength={4000}
            onChange={(event) => {
              setPersonality(event.target.value)
              setPersonalityState('idle')
              setPersonalityError(null)
            }}
            placeholder="Leave empty to use the default Nexus personality."
            rows={4}
            value={personality}
          />
        </label>
        <button
          className="button button-primary account-save"
          disabled={!canSavePersonality}
          type="submit"
        >
          {personalityState === 'saving' ? 'Saving…' : 'Save personality'}
        </button>
      </form>
      <p className="account-help" id="account-personality-help">
        This replaces the default system prompt and its examples for your chats.
        Leave it empty to use the default.
      </p>
      <p
        className={`account-status account-status-${personalityState}`}
        role="status"
      >
        {personalityNote}
      </p>
    </section>
  )
}

export default AccountPanel
