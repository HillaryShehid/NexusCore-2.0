import { useEffect, useMemo, useState, type FormEvent } from 'react'
import { ApiError, listToolRuns, type ToolRun } from '../lib/api'
import { useAuth } from '../lib/auth'

type SaveState = 'idle' | 'saving' | 'saved' | 'error'

const COMMON_TIMEZONES = [
  'America/Toronto',
  'America/New_York',
  'America/Chicago',
  'America/Denver',
  'America/Edmonton',
  'America/Los_Angeles',
  'America/Vancouver',
  'Europe/London',
  'Europe/Paris',
  'Asia/Kolkata',
  'Asia/Tokyo',
  'Australia/Sydney',
  'UTC',
]

function timezoneOptions(current: string): string[] {
  const options = new Set(COMMON_TIMEZONES)
  if (current) options.add(current)
  try {
    const supported = Intl.supportedValuesOf('timeZone')
    for (const zone of supported) options.add(zone)
  } catch {
    // Older browsers keep the common list above.
  }
  return [...options].sort((a, b) => a.localeCompare(b))
}

function timezonePreview(timezone: string): string {
  if (!timezone.trim()) return ''
  try {
    return new Intl.DateTimeFormat(undefined, {
      dateStyle: 'full',
      timeStyle: 'short',
      timeZone: timezone.trim(),
    }).format(new Date())
  } catch {
    return ''
  }
}

function runTime(value: string): string {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
  })
}

/** The account name, timezone, custom personality and recent web tool calls. */
function AccountPanel() {
  const { session, updateName, updatePersonality, updateTimezone } = useAuth()
  const current = session.user?.display_name ?? ''
  const currentPersonality = session.user?.personality ?? ''
  const currentTimezone = session.user?.timezone ?? 'America/Toronto'
  const [name, setName] = useState(current)
  const [state, setState] = useState<SaveState>('idle')
  const [error, setError] = useState<string | null>(null)
  const [personality, setPersonality] = useState(currentPersonality)
  const [personalityState, setPersonalityState] = useState<SaveState>('idle')
  const [personalityError, setPersonalityError] = useState<string | null>(null)
  const [timezone, setTimezone] = useState(currentTimezone)
  const [timezoneState, setTimezoneState] = useState<SaveState>('idle')
  const [timezoneError, setTimezoneError] = useState<string | null>(null)
  const [toolRuns, setToolRuns] = useState<ToolRun[]>([])

  useEffect(() => {
    setName(current)
  }, [current])

  useEffect(() => {
    setPersonality(currentPersonality)
  }, [currentPersonality])

  useEffect(() => {
    setTimezone(currentTimezone)
  }, [currentTimezone])

  useEffect(() => {
    let cancelled = false
    listToolRuns()
      .then((runs) => {
        if (!cancelled) setToolRuns(runs)
      })
      .catch(() => {
        // The log is informational; a failed fetch must not break settings.
      })
    return () => {
      cancelled = true
    }
  }, [])

  const zones = useMemo(() => timezoneOptions(currentTimezone), [currentTimezone])
  const trimmed = name.trim()
  const canSave = trimmed.length > 0 && trimmed !== current && state !== 'saving'

  const trimmedPersonality = personality.trim()
  const canSavePersonality =
    trimmedPersonality !== currentPersonality && personalityState !== 'saving'

  const trimmedTimezone = timezone.trim()
  const preview = timezonePreview(trimmedTimezone)
  const canSaveTimezone =
    trimmedTimezone.length > 0 &&
    trimmedTimezone !== currentTimezone &&
    timezoneState !== 'saving'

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

  async function submitTimezone(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!canSaveTimezone) return
    if (!preview) {
      setTimezoneState('error')
      setTimezoneError('Enter an IANA timezone name like America/Toronto.')
      return
    }
    setTimezoneState('saving')
    setTimezoneError(null)
    try {
      await updateTimezone(trimmedTimezone)
      setTimezoneState('saved')
    } catch (cause) {
      setTimezoneState('error')
      setTimezoneError(
        cause instanceof ApiError
          ? cause.message
          : 'The timezone could not be saved.',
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

  const timezoneNote =
    timezoneState === 'saved'
      ? 'Timezone saved.'
      : timezoneError ??
        (preview
          ? `Current time there: ${preview}.`
          : 'Enter an IANA timezone name like America/Toronto.')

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

      <form
        className="account-form account-form-personality"
        onSubmit={submitTimezone}
      >
        <label className="account-field" htmlFor="account-timezone">
          <span>Timezone</span>
          <input
            autoComplete="off"
            id="account-timezone"
            list="account-timezone-list"
            maxLength={64}
            onChange={(event) => {
              setTimezone(event.target.value)
              setTimezoneState('idle')
              setTimezoneError(null)
            }}
            placeholder="America/Toronto"
            type="text"
            value={timezone}
          />
        </label>
        <datalist id="account-timezone-list">
          {zones.map((zone) => (
            <option key={zone} value={zone} />
          ))}
        </datalist>
        <button
          className="button button-primary account-save"
          disabled={!canSaveTimezone}
          type="submit"
        >
          {timezoneState === 'saving' ? 'Saving…' : 'Save timezone'}
        </button>
      </form>
      <p className="account-help">
        Nexus uses this timezone for the real clock, relative dates like today and
        next Friday, and reminder times.
      </p>
      <p
        className={`account-status account-status-${timezoneState}`}
        role="status"
      >
        {timezoneNote}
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

      <div className="account-tools">
        <h3 className="panel-title">Recent web tool calls</h3>
        <p className="account-help">
          Each search or page read is logged here with its status. Page text is
          never stored in the log.
        </p>
        {toolRuns.length === 0 ? (
          <p className="account-help">No web tool calls yet.</p>
        ) : (
          <ul className="account-tool-list">
            {toolRuns.map((run) => (
              <li className="account-tool-row" key={run.id}>
                <div className="account-tool-head">
                  <span className="account-tool-name">{run.tool}</span>
                  <span className="account-tool-status">{run.status}</span>
                  <span className="account-tool-time">{runTime(run.created_at)}</span>
                </div>
                {run.query && <p className="account-tool-query">{run.query}</p>}
                <p className="account-tool-detail">
                  {run.detail || `${run.result_count} result${run.result_count === 1 ? '' : 's'}`}
                  {run.duration_ms ? ` · ${run.duration_ms} ms` : ''}
                </p>
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  )
}

export default AccountPanel
