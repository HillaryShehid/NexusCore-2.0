import { useEffect, useState, type FormEvent } from 'react'
import {
  ApiError,
  clearBackendDeployHook,
  getBackendDeployState,
  isDemoMode,
  saveBackendDeployHook,
  triggerBackendRedeploy,
  type BackendDeployState,
} from '../lib/api'
import {
  backendVersionLabel,
  refreshBackendVersion,
  useBackendVersion,
} from '../lib/backendVersion'

function formatWhen(value: string | null): string {
  if (!value) return 'Not checked yet'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString(undefined, {
    dateStyle: 'medium',
    timeStyle: 'medium',
  })
}

/** Calm facts row on the Owner page: no alarm, just what the backend reports. */
export default function OwnerBackendFacts() {
  const version = useBackendVersion()
  const info = version.info
  const [deployState, setDeployState] = useState<BackendDeployState | null>(null)
  const [deployUnavailable, setDeployUnavailable] = useState(false)
  const [hookInput, setHookInput] = useState('')
  const [hookError, setHookError] = useState<string | null>(null)
  const [savingHook, setSavingHook] = useState(false)
  const [clearingHook, setClearingHook] = useState(false)
  const [asking, setAsking] = useState(false)
  const [result, setResult] = useState<{ ok: boolean; message: string } | null>(
    null,
  )

  useEffect(() => {
    if (!isDemoMode()) void refreshBackendVersion()
  }, [])

  useEffect(() => {
    if (isDemoMode()) return
    let active = true
    getBackendDeployState()
      .then((state) => {
        if (!active) return
        if (!state || typeof state.saved !== 'boolean') {
          setDeployUnavailable(true)
          return
        }
        setDeployState(state)
        setDeployUnavailable(false)
      })
      .catch(() => {
        if (active) setDeployUnavailable(true)
      })
    return () => {
      active = false
    }
  }, [])

  async function handleSaveHook(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (savingHook) return
    const candidate = hookInput.trim()
    if (!candidate) {
      setHookError('Paste the deploy hook URL from the backend host.')
      return
    }
    setSavingHook(true)
    setHookError(null)
    setResult(null)
    try {
      const next = await saveBackendDeployHook(candidate)
      setDeployState(next)
      setHookInput('')
      setDeployUnavailable(false)
    } catch (cause) {
      setHookError(
        cause instanceof ApiError
          ? cause.message
          : 'The deploy hook could not be saved. Try again.',
      )
    } finally {
      setSavingHook(false)
    }
  }

  async function handleClearHook() {
    if (clearingHook) return
    setClearingHook(true)
    setHookError(null)
    setResult(null)
    try {
      const next = await clearBackendDeployHook()
      setDeployState(next)
      setHookInput('')
    } catch (cause) {
      setHookError(
        cause instanceof ApiError
          ? cause.message
          : 'The deploy hook could not be cleared. Try again.',
      )
    } finally {
      setClearingHook(false)
    }
  }

  async function handleRedeploy() {
    if (asking) return
    setAsking(true)
    setResult(null)
    try {
      const answer = await triggerBackendRedeploy()
      setResult({ ok: answer.ok, message: answer.message })
    } catch (cause) {
      setResult({
        ok: false,
        message:
          cause instanceof ApiError
            ? cause.message
            : 'The backend redeploy could not be asked for. Try again.',
      })
    } finally {
      setAsking(false)
    }
  }

  return (
    <section aria-label="Backend version facts" className="owner-backend-facts">
      <div className="owner-backend-facts-head">
        <h3 className="owner-backend-facts-title">Backend</h3>
        <button
          aria-label="Check backend version again"
          className="owner-backend-refresh"
          disabled={version.checking}
          onClick={() => void refreshBackendVersion()}
          type="button"
        >
          {version.checking ? 'Checking…' : 'Check again'}
        </button>
      </div>
      <dl className="owner-backend-grid">
        <div>
          <dt>Backend version</dt>
          <dd>{backendVersionLabel(info)}</dd>
        </div>
        <div>
          <dt>Route count</dt>
          <dd>{info ? `${info.route_count} routes` : 'Not known'}</dd>
        </div>
        <div>
          <dt>Process started</dt>
          <dd>{info ? formatWhen(info.started_at) : 'Not known'}</dd>
        </div>
        <div>
          <dt>Last checked</dt>
          <dd>{formatWhen(version.checkedAt)}</dd>
        </div>
      </dl>

      <div className="owner-backend-deploy">
        {deployUnavailable ? (
          <p className="owner-backend-deploy-help">
            Redeploy controls are not on this backend yet. They arrive with the
            next backend deploy.
          </p>
        ) : deployState === null ? null : deployState.saved ? (
          <>
            <p className="owner-backend-deploy-state">
              <span className="owner-backend-deploy-badge">Saved</span>
              <span>Deploy hook</span>
              {deployState.hint && (
                <span className="owner-backend-deploy-hint">
                  ends in {deployState.hint}
                </span>
              )}
            </p>
            <div className="owner-backend-deploy-actions">
              <button
                className="owner-backend-redeploy"
                disabled={asking || clearingHook}
                onClick={() => void handleRedeploy()}
                type="button"
              >
                Redo the backend
              </button>
              <button
                className="owner-backend-clear"
                disabled={asking || clearingHook}
                onClick={() => void handleClearHook()}
                type="button"
              >
                {clearingHook ? 'Clearing…' : 'Clear hook'}
              </button>
            </div>
            {asking && (
              <p className="owner-backend-deploy-progress" role="status">
                Asking the backend host to redeploy…
              </p>
            )}
            {result && (
              <p
                className={`owner-backend-deploy-result${result.ok ? '' : ' is-error'}`}
                role="status"
              >
                {result.message}
              </p>
            )}
            {hookError && (
              <p className="owner-backend-deploy-result is-error" role="alert">
                {hookError}
              </p>
            )}
          </>
        ) : (
          <form
            className="owner-backend-deploy-form"
            onSubmit={(event) => void handleSaveHook(event)}
          >
            <label className="owner-backend-deploy-field" htmlFor="owner-backend-hook">
              Deploy hook URL
              <input
                autoComplete="off"
                className="owner-backend-deploy-input"
                id="owner-backend-hook"
                name="backend-deploy-hook"
                onChange={(event) => setHookInput(event.target.value)}
                placeholder="https://…"
                spellCheck={false}
                type="password"
                value={hookInput}
              />
            </label>
            <p className="owner-backend-deploy-help">
              In Railway, open the backend service, then Settings → Deploy → Deploy
              Hook. Copy that URL and paste it here.
            </p>
            {hookError && (
              <p className="owner-backend-deploy-result is-error" role="alert">
                {hookError}
              </p>
            )}
            <div className="owner-backend-deploy-form-actions">
              <button
                className="owner-backend-deploy-save"
                disabled={savingHook}
                type="submit"
              >
                {savingHook ? 'Saving…' : 'Save'}
              </button>
            </div>
          </form>
        )}
      </div>
    </section>
  )
}
