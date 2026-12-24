import { useCallback, useEffect, useState } from 'react'
import {
  ApiError,
  approveBrowserAction,
  getBrowserActionSettings,
  listBrowserActions,
  rejectBrowserAction,
  resumeBrowserAction,
  saveBrowserActionSettings,
  stopBrowserAction,
  type BrowserActionJob,
  type BrowserActionScreenshot,
  type BrowserActionSettings,
} from '../lib/api'
import { useLiteMode } from '../lib/liteMode'
import '../styles/39-jobs.css'

type Props = {
  isOwner?: boolean
}

function message(cause: unknown, fallback: string): string {
  return cause instanceof ApiError ? cause.message : fallback
}

function isMissingRoute(cause: unknown): boolean {
  return (
    cause instanceof ApiError &&
    (cause.code === 'not_found' || /not found/i.test(cause.message))
  )
}

function when(iso?: string | null): string {
  if (!iso) return 'Not yet'
  const value = new Date(iso)
  if (Number.isNaN(value.getTime())) return iso
  return value.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function host(url: string): string {
  try {
    return new URL(url).host
  } catch {
    return url
  }
}

function statusText(job: BrowserActionJob): string {
  if (job.status === 'awaiting_owner') {
    if (job.awaiting_kind === 'sign_in_needed') return 'Sign in needed'
    if (job.awaiting_kind === 'captcha_needed') return 'Captcha needs a person'
    if (job.awaiting_kind === 'sensitive_field') return 'Stopped: private field'
    return 'Waiting for your OK'
  }
  if (job.status === 'running') return 'Running'
  if (job.status === 'paused') return 'Paused'
  if (job.status === 'finished') return 'Finished'
  if (job.status === 'failed') return 'Stopped'
  return job.state_label || job.status
}

function statusClass(job: BrowserActionJob): string {
  if (job.status === 'awaiting_owner') {
    return job.awaiting_kind === 'final_step' ? 'is-waiting' : 'is-blocked'
  }
  return `is-${job.status}`
}

function RefreshIcon() {
  return (
    <svg aria-hidden="true" fill="none" height="15" viewBox="0 0 24 24" width="15">
      <path
        d="M20 11a8 8 0 1 0-2.3 5.7M20 5v6h-6"
        stroke="currentColor"
        strokeLinecap="round"
        strokeLinejoin="round"
        strokeWidth="2"
      />
    </svg>
  )
}

function CheckIcon() {
  return (
    <svg aria-hidden="true" fill="none" height="15" viewBox="0 0 24 24" width="15">
      <path
        d="M5 12.5l4.5 4.5L19 7"
        stroke="currentColor"
        strokeLinecap="round"
        strokeLinejoin="round"
        strokeWidth="2"
      />
    </svg>
  )
}

function XIcon() {
  return (
    <svg aria-hidden="true" fill="none" height="15" viewBox="0 0 24 24" width="15">
      <path
        d="M6 6l12 12M18 6L6 18"
        stroke="currentColor"
        strokeLinecap="round"
        strokeLinejoin="round"
        strokeWidth="2"
      />
    </svg>
  )
}

function StopIcon() {
  return (
    <svg aria-hidden="true" fill="none" height="15" viewBox="0 0 24 24" width="15">
      <rect
        height="12"
        rx="2"
        stroke="currentColor"
        strokeWidth="2"
        width="12"
        x="6"
        y="6"
      />
    </svg>
  )
}

function PlayIcon() {
  return (
    <svg aria-hidden="true" fill="none" height="15" viewBox="0 0 24 24" width="15">
      <path
        d="M8 5.5v13l10.5-6.5L8 5.5Z"
        stroke="currentColor"
        strokeLinecap="round"
        strokeLinejoin="round"
        strokeWidth="2"
      />
    </svg>
  )
}

function GlobeIcon() {
  return (
    <svg aria-hidden="true" fill="none" height="16" viewBox="0 0 24 24" width="16">
      <circle cx="12" cy="12" r="8.5" stroke="currentColor" strokeWidth="1.8" />
      <path
        d="M3.5 12h17M12 3.5c2.4 2.4 3.6 5.2 3.6 8.5s-1.2 6.1-3.6 8.5c-2.4-2.4-3.6-5.2-3.6-8.5S9.6 5.9 12 3.5Z"
        stroke="currentColor"
        strokeLinejoin="round"
        strokeWidth="1.6"
      />
    </svg>
  )
}

function ShieldIcon() {
  return (
    <svg aria-hidden="true" fill="none" height="15" viewBox="0 0 24 24" width="15">
      <path
        d="M12 3l7 3v6c0 4.2-2.8 7.4-7 9-4.2-1.6-7-4.8-7-9V6l7-3zM9 12l2 2 4-4"
        stroke="currentColor"
        strokeLinecap="round"
        strokeLinejoin="round"
        strokeWidth="1.8"
      />
    </svg>
  )
}

function Shot({
  shot,
  caption,
  lite,
}: {
  shot: BrowserActionScreenshot
  caption: string
  lite: boolean
}) {
  return (
    <figure className="browser-shot">
      {lite ? (
        <div className="browser-shot-lite" role="note">
          <strong>{caption}</strong>
          <span>Screenshot saved ({shot.label}). Images are hidden in lite mode.</span>
        </div>
      ) : (
        <a href={shot.url} rel="noreferrer" target="_blank">
          <img alt={caption} className="browser-shot-img" src={shot.url} />
        </a>
      )}
      <figcaption>{caption}</figcaption>
    </figure>
  )
}

/** Browser actions: hosted pages that stop before the final button. */
export default function BrowserActionsPanel({ isOwner = false }: Props) {
  const lite = useLiteMode()
  const liteMode = Boolean(lite.effective)
  const [jobs, setJobs] = useState<BrowserActionJob[] | null>(null)
  const [settings, setSettings] = useState<BrowserActionSettings | null>(null)
  const [enabledDraft, setEnabledDraft] = useState(true)
  const [maxDraft, setMaxDraft] = useState(1)
  const [sitesDraft, setSitesDraft] = useState('')
  const [busy, setBusy] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const [unavailable, setUnavailable] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  const load = useCallback(async () => {
    try {
      if (isOwner) {
        const [listed, nextSettings] = await Promise.all([
          listBrowserActions(),
          getBrowserActionSettings(),
        ])
        setJobs(listed.items)
        setSettings(nextSettings ?? listed.settings ?? null)
        if (nextSettings) {
          setEnabledDraft(nextSettings.enabled)
          setMaxDraft(nextSettings.max_browsers)
          setSitesDraft(nextSettings.allowed_sites.join(', '))
        }
      } else {
        const listed = await listBrowserActions()
        setJobs(listed.items)
        setSettings(null)
      }
      setUnavailable(false)
      setError(null)
    } catch (cause) {
      if (isMissingRoute(cause)) {
        // An older backend does not have these routes yet. Hide cleanly.
        setUnavailable(true)
        setJobs(null)
        setSettings(null)
        setError(null)
      } else {
        setError(message(cause, 'Could not read browser actions.'))
      }
    }
  }, [isOwner])

  useEffect(() => {
    void load()
    const onFocus = () => void load()
    const onVisible = () => {
      if (document.visibilityState === 'visible') void load()
    }
    window.addEventListener('focus', onFocus)
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      window.removeEventListener('focus', onFocus)
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [load])

  async function act(job: BrowserActionJob, action: 'approve' | 'reject' | 'stop' | 'resume') {
    if (busy) return
    setBusy(job.id)
    setError(null)
    setNotice(null)
    try {
      if (action === 'approve') await approveBrowserAction(job.id)
      else if (action === 'reject') await rejectBrowserAction(job.id)
      else if (action === 'stop') await stopBrowserAction(job.id)
      else await resumeBrowserAction(job.id)
      await load()
      setNotice(
        action === 'approve'
          ? 'Approved. The final step runs now, and nothing before it runs again.'
          : action === 'reject'
            ? 'Rejected. The job ended and a lesson was saved for the next try.'
            : action === 'stop'
              ? 'Stopped. Finished steps are kept.'
              : 'Resumed from the next unfinished step.',
      )
    } catch (cause) {
      if (isMissingRoute(cause)) {
        setUnavailable(true)
      } else {
        setError(message(cause, 'Could not change that browser action.'))
      }
    } finally {
      setBusy(null)
    }
  }

  async function saveSettings() {
    if (saving) return
    setSaving(true)
    setError(null)
    setNotice(null)
    try {
      const sites = sitesDraft
        .split(/[\n,]+/)
        .map((item) => item.trim())
        .filter(Boolean)
      const saved = await saveBrowserActionSettings({
        enabled: enabledDraft,
        max_browsers: maxDraft,
        allowed_sites: sites,
      })
      setSettings(saved)
      setEnabledDraft(saved.enabled)
      setMaxDraft(saved.max_browsers)
      setSitesDraft(saved.allowed_sites.join(', '))
      setNotice(
        saved.enabled
          ? `Browser actions are on. Up to ${saved.max_browsers} ${
              saved.max_browsers === 1 ? 'browser' : 'browsers'
            } can run at once.`
          : 'Browser actions are off. No new jobs start.',
      )
    } catch (cause) {
      if (isMissingRoute(cause)) {
        setUnavailable(true)
      } else {
        setError(message(cause, 'Could not save browser action settings.'))
      }
    } finally {
      setSaving(false)
    }
  }

  if (unavailable) return null

  const waitingJobs = (jobs ?? []).filter((job) => job.can_approve)
  const blockedJobs = (jobs ?? []).filter(
    (job) =>
      job.status === 'awaiting_owner' &&
      job.awaiting_kind &&
      job.awaiting_kind !== 'final_step',
  )

  return (
    <section
      aria-labelledby="browser-actions-title"
      className="panel browser-actions-panel"
      id="browser-actions"
    >
      <div className="panel-head jobs-head">
        <div>
          <h2 className="panel-title" id="browser-actions-title">
            Browser actions
          </h2>
          <p className="panel-note">
            Nexus opens a page in its own cloud browser, reads it, fills fields and
            stops before the final Submit, Send or Pay button. You look at what it
            filled, then approve or reject. It never types passwords, card numbers,
            CVV or 2FA codes. Every job passes the Money guard and your browser cap.
          </p>
        </div>
        <div className="jobs-head-actions">
          {jobs && (
            <span className="panel-tag">
              {jobs.length} {jobs.length === 1 ? 'job' : 'jobs'}
            </span>
          )}
          <button
            className="button button-quiet jobs-small-button"
            onClick={() => void load()}
            type="button"
          >
            <RefreshIcon />
            <span>Refresh</span>
          </button>
        </div>
      </div>

      {(waitingJobs.length > 0 || blockedJobs.length > 0) && (
        <div className="browser-wait-banner" role="status">
          <span aria-hidden="true" className="browser-wait-dot" />
          <div>
            {waitingJobs.length > 0 && (
              <strong>
                Waiting for your OK: {waitingJobs.length}{' '}
                {waitingJobs.length === 1 ? 'action stopped' : 'actions stopped'} before
                the final button.
              </strong>
            )}
            {blockedJobs.length > 0 && (
              <strong>
                {blockedJobs.length}{' '}
                {blockedJobs.length === 1 ? 'action needs' : 'actions need'} a person:
                sign in or solve the page first.
              </strong>
            )}
            <p>
              Nothing final runs until you approve. Reject ends the job and saves a
              lesson for the next try.
            </p>
          </div>
        </div>
      )}

      {isOwner && settings && (
        <div aria-label="Browser action settings" className="browser-settings">
          <div className="browser-settings-head">
            <h3>Browser settings</h3>
            <p>
              These settings apply to every account. The browser cap is per account.
            </p>
          </div>
          <div
            aria-label="Browser actions on or off"
            className="account-role-options lite-mode-options browser-settings-toggle"
            role="group"
          >
            <button
              aria-label="Browser actions on"
              aria-pressed={enabledDraft}
              className={`account-role-option${enabledDraft ? ' is-selected' : ''}`}
              disabled={saving}
              onClick={() => setEnabledDraft(true)}
              type="button"
            >
              <strong>On</strong>
              <span>Nexus can start hosted browser actions for an account.</span>
            </button>
            <button
              aria-label="Browser actions off"
              aria-pressed={!enabledDraft}
              className={`account-role-option${!enabledDraft ? ' is-selected' : ''}`}
              disabled={saving}
              onClick={() => setEnabledDraft(false)}
              type="button"
            >
              <strong>Off</strong>
              <span>No new browser actions start.</span>
            </button>
          </div>
          <div className="browser-settings-row">
            <label htmlFor="browser-max-browsers">Max browsers per account</label>
            <select
              aria-label="Max browsers"
              disabled={saving}
              id="browser-max-browsers"
              onChange={(event) => setMaxDraft(Number(event.target.value))}
              value={maxDraft}
            >
              {[1, 2, 3].map((count) => (
                <option key={count} value={count}>
                  {count} {count === 1 ? 'browser' : 'browsers'}
                </option>
              ))}
            </select>
          </div>
          <div className="browser-settings-row browser-settings-sites">
            <label htmlFor="browser-allowed-sites">Allowed sites</label>
            <input
              aria-label="Allowed sites"
              disabled={saving}
              id="browser-allowed-sites"
              onChange={(event) => setSitesDraft(event.target.value)}
              placeholder="example.com, portal.example.gov (empty allows any https site)"
              type="text"
              value={sitesDraft}
            />
            <p className="browser-settings-hint">
              One site per line or comma. Subdomains are included. Leave empty to
              allow any http or https site.
            </p>
          </div>
          <div className="browser-settings-actions">
            <button
              className="button browser-approve"
              disabled={saving}
              onClick={() => void saveSettings()}
              type="button"
            >
              <ShieldIcon />
              <span>Save browser settings</span>
            </button>
          </div>
        </div>
      )}

      {!jobs && !error && <p className="empty-state">Reading browser actions…</p>}
      {jobs && jobs.length === 0 && (
        <p className="empty-state">
          No browser actions yet. A job appears here when an account starts one.
        </p>
      )}

      {jobs && jobs.length > 0 && (
        <ul aria-label="Browser actions" className="browser-list">
          {jobs.map((job) => {
            const isFinalWait =
              job.status === 'awaiting_owner' && job.awaiting_kind === 'final_step'
            const isBlocked =
              job.status === 'awaiting_owner' && job.awaiting_kind !== 'final_step'
            const shots = [
              job.before_screenshot,
              job.after_screenshot,
              ...job.screenshots,
            ].filter(
              (shot, index, rows): shot is BrowserActionScreenshot =>
                Boolean(shot) && rows.findIndex((row) => row?.id === shot?.id) === index,
            )
            return (
              <li
                className={`browser-row ${statusClass(job)}`}
                key={job.id}
              >
                <div className="browser-row-top">
                  <span className={`browser-status ${statusClass(job)}`}>
                    {statusText(job)}
                  </span>
                  {isOwner && job.account_label && (
                    <span className="browser-account">{job.account_label}</span>
                  )}
                  <span className="browser-kind">Cloud browser</span>
                </div>
                <h3 className="browser-title">
                  <GlobeIcon />
                  <span>{job.name || 'Browser action'}</span>
                </h3>
                {job.url && (
                  <p className="browser-url">
                    Page: <strong>{host(job.url)}</strong>
                    <span className="browser-url-full">{job.url}</span>
                  </p>
                )}
                {job.plain_summary && (
                  <p className="browser-summary">{job.plain_summary}</p>
                )}

                {isFinalWait && (
                  <div className="browser-wait-card">
                    <strong>Waiting for your OK.</strong>
                    <p>
                      Nexus stopped before the final button. Check the filled fields
                      and the screenshot, then approve to run that final button only,
                      or reject to end the job.
                    </p>
                    {job.final_button && (
                      <p className="browser-final-button">
                        Stopped at button: <strong>{job.final_button}</strong>
                      </p>
                    )}
                  </div>
                )}

                {isBlocked && (
                  <div className="browser-block-card">
                    <strong>
                      {job.awaiting_kind === 'sign_in_needed'
                        ? 'Sign in needed.'
                        : job.awaiting_kind === 'captcha_needed'
                          ? 'Captcha needs a person.'
                          : 'Stopped for safety.'}
                    </strong>
                    <p>
                      {job.awaiting_summary ||
                        'Nexus stopped on a page that needs a person. Nothing was typed into a private field.'}
                    </p>
                    <p>
                      Approve is off for this job. Sign in or solve the page, then
                      reject this job and start a new one.
                    </p>
                  </div>
                )}

                {job.status === 'failed' && job.error && (
                  <p className="browser-error-line">{job.error}</p>
                )}

                <div className="browser-facts">
                  <div className="browser-fact">
                    <h4>Filled fields</h4>
                    {job.filled_fields.length > 0 ? (
                      <ul aria-label={`Filled fields for ${job.name}`} className="browser-filled">
                        {job.filled_fields.map((field) => (
                          <li key={`${job.id}-${field.index}-${field.selector}`}>
                            <span className="browser-field-label">
                              {field.label || field.selector}
                            </span>
                            <span className="browser-field-value">
                              {field.secret ? 'Hidden secret' : field.value}
                            </span>
                          </li>
                        ))}
                      </ul>
                    ) : (
                      <p className="browser-fact-empty">No fields filled yet.</p>
                    )}
                  </div>
                  <div className="browser-fact">
                    <h4>Steps</h4>
                    <p className="browser-progress">
                      {job.steps_done} of {job.total_steps} steps done
                    </p>
                    <ol aria-label={`Steps for ${job.name}`} className="browser-steps">
                      {job.steps.map((step) => (
                        <li className={`browser-step is-${step.status}`} key={`${job.id}-${step.index}`}>
                          <span className="browser-step-title">{step.title}</span>
                          <span className="browser-step-state">{step.status}</span>
                        </li>
                      ))}
                    </ol>
                  </div>
                </div>

                {shots.length > 0 && (
                  <div className="browser-shots" aria-label="Screenshots">
                    {shots.map((shot) => (
                      <Shot
                        caption={
                          shot.label === 'Before final step'
                            ? 'Before the final step'
                            : shot.label === 'After final step'
                              ? 'After the final step'
                              : shot.label
                        }
                        key={`${job.id}-${shot.id}`}
                        lite={liteMode}
                        shot={shot}
                      />
                    ))}
                  </div>
                )}

                <div className="browser-row-meta">
                  <span>Updated {when(job.updated_at)}</span>
                  {job.finished_at && <span>Ended {when(job.finished_at)}</span>}
                  {job.secret_used && (
                    <span className="browser-secret-note">
                      Used an encrypted secret (never shown or screenshotted)
                    </span>
                  )}
                </div>

                {(job.can_approve || job.can_reject || job.can_stop || job.can_resume) && (
                  <div className="browser-actions">
                    {isOwner && job.can_approve && (
                      <button
                        aria-label={`Approve ${job.name}`}
                        className="button browser-approve"
                        disabled={busy === job.id}
                        onClick={() => void act(job, 'approve')}
                        type="button"
                      >
                        <CheckIcon />
                        <span>Approve final step</span>
                      </button>
                    )}
                    {isOwner && job.can_reject && (
                      <button
                        aria-label={`Reject ${job.name}`}
                        className="button button-quiet jobs-small-button"
                        disabled={busy === job.id}
                        onClick={() => void act(job, 'reject')}
                        type="button"
                      >
                        <XIcon />
                        <span>Reject</span>
                      </button>
                    )}
                    {job.can_stop && (
                      <button
                        aria-label={`Stop ${job.name}`}
                        className="button button-quiet jobs-small-button"
                        disabled={busy === job.id}
                        onClick={() => void act(job, 'stop')}
                        type="button"
                      >
                        <StopIcon />
                        <span>Stop</span>
                      </button>
                    )}
                    {job.can_resume && (
                      <button
                        aria-label={`Resume ${job.name}`}
                        className="button button-quiet jobs-small-button"
                        disabled={busy === job.id}
                        onClick={() => void act(job, 'resume')}
                        type="button"
                      >
                        <PlayIcon />
                        <span>Resume</span>
                      </button>
                    )}
                  </div>
                )}
              </li>
            )
          })}
        </ul>
      )}

      {notice && (
        <p className="account-help" role="status">
          {notice}
        </p>
      )}
      {error && (
        <p className="jobs-error-banner" role="alert">
          {error}
        </p>
      )}
    </section>
  )
}
