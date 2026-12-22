import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  ApiError,
  completeLinkAllOAuth,
  connectLinkAllKey,
  getLinkAllStatus,
  retryLinkAllProvider,
  skipLinkAllProvider,
  startLinkAllOAuth,
  type LinkAllStatus,
  type LinkAllStep,
  type LinkAllStepStatus,
} from '../lib/api'
import { litePollMs, useLiteMode } from '../lib/liteMode'
import BrandMark from './BrandMark'

type Props = {
  onPoolChanged?: () => void | Promise<void>
}

const STATUS_LABELS: Record<LinkAllStepStatus, string> = {
  linked: 'Linked',
  needs_key: 'Needs key',
  skipped: 'Skipped',
  error: 'Error',
}

const METHOD_LABELS: Record<LinkAllStep['method'], string> = {
  oauth: 'OAuth consent',
  key_page: 'Key page',
}

const OAUTH_STORAGE_KEY = 'nexus_link_all_oauth'

function errorMessage(cause: unknown, fallback: string): string {
  return cause instanceof ApiError ? cause.message : fallback
}

function firstOpenStep(status: LinkAllStatus | null): string | null {
  if (!status) return null
  return (
    status.steps.find((step) => step.status === 'needs_key' || step.status === 'error')?.id ??
    status.steps.find((step) => step.status !== 'linked')?.id ??
    status.steps[0]?.id ??
    null
  )
}

function nextOpenAfter(status: LinkAllStatus, currentId: string): string | null {
  const index = status.steps.findIndex((step) => step.id === currentId)
  if (index < 0) return firstOpenStep(status)
  const ordered = [...status.steps.slice(index + 1), ...status.steps.slice(0, index)]
  return (
    ordered.find((step) => step.status === 'needs_key' || step.status === 'error')?.id ??
    ordered.find((step) => step.status !== 'linked' && step.status !== 'skipped')?.id ??
    null
  )
}

/** One Link all button and the per-provider walk behind it. */
export default function RouterLinkAll({ onPoolChanged }: Props) {
  const lite = useLiteMode()
  const [status, setStatus] = useState<LinkAllStatus | null>(null)
  const [open, setOpen] = useState(false)
  const [currentId, setCurrentId] = useState<string | null>(null)
  const [keyInput, setKeyInput] = useState('')
  const [busy, setBusy] = useState<string | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  const [actionNotice, setActionNotice] = useState<string | null>(null)
  const onPoolChangedRef = useRef(onPoolChanged)
  onPoolChangedRef.current = onPoolChanged

  const load = useCallback(async (quiet = false) => {
    try {
      const next = await getLinkAllStatus()
      setStatus(next)
      setLoadError(null)
      setCurrentId((current) => {
        if (current && next.steps.some((step) => step.id === current)) return current
        return firstOpenStep(next)
      })
    } catch (cause) {
      if (!quiet) {
        setLoadError(errorMessage(cause, 'Could not read Link all progress.'))
      }
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  useEffect(() => {
    if (!open) return
    const timer = window.setInterval(() => {
      void load(true)
    }, litePollMs(5000))
    return () => window.clearInterval(timer)
  }, [open, load, lite.effective])

  useEffect(() => {
    const params = new URLSearchParams(window.location.search)
    const provider = params.get('link_all')
    if (!provider) return
    const linkStatus = params.get('link_status')
    const linkError = params.get('link_error')
    const oauthState = params.get('oauth_state')
    const oauthCode = params.get('oauth_code')
    setOpen(true)
    setCurrentId(provider)
    if (linkStatus === 'linked') {
      setActionNotice('That provider is linked and tested.')
      setActionError(null)
    } else if (linkStatus === 'error') {
      setActionError(linkError || 'That link step failed. Retry it below.')
      setActionNotice(null)
    }
    params.delete('link_all')
    params.delete('link_status')
    params.delete('link_error')
    params.delete('oauth_state')
    params.delete('oauth_code')
    const query = params.toString()
    window.history.replaceState(
      {},
      '',
      `${window.location.pathname}${query ? `?${query}` : ''}${window.location.hash}`,
    )
    if (!oauthState || !oauthCode) return
    let stored: { provider?: string; state?: string } | null = null
    try {
      stored = JSON.parse(
        window.sessionStorage.getItem(OAUTH_STORAGE_KEY) || 'null',
      ) as { provider?: string; state?: string } | null
    } catch {
      stored = null
    }
    try {
      window.sessionStorage.removeItem(OAUTH_STORAGE_KEY)
    } catch {
      // Storage can be blocked; the mismatch below shows a clear error.
    }
    if (!stored || stored.provider !== provider || stored.state !== oauthState) {
      setActionError(
        'That OAuth sign-in expired or is not valid. Start Link all again.',
      )
      setActionNotice(null)
      return
    }
    let cancelled = false
    setBusy(`oauth:${provider}`)
    void completeLinkAllOAuth(provider, oauthState, oauthCode)
      .then(async (next) => {
        if (cancelled) return
        setStatus(next)
        setActionNotice('That provider is linked and tested.')
        setActionError(null)
        const nextId = nextOpenAfter(next, provider)
        if (nextId) setCurrentId(nextId)
        await onPoolChangedRef.current?.()
      })
      .catch((cause) => {
        if (cancelled) return
        setActionError(
          errorMessage(cause, 'That link step failed. Retry it below.'),
        )
        setActionNotice(null)
        void load(true)
      })
      .finally(() => {
        if (!cancelled) setBusy(null)
      })
    return () => {
      cancelled = true
    }
  }, [load])

  const current = useMemo(() => {
    if (!status) return null
    return status.steps.find((step) => step.id === currentId) ?? status.steps[0] ?? null
  }, [status, currentId])

  const currentIndex = current && status
    ? status.steps.findIndex((step) => step.id === current.id)
    : -1
  const total = status?.total ?? 0
  const linked = status?.counts.linked ?? 0
  const percent = total > 0 ? Math.round((linked / total) * 100) : 0

  function toggleOpen() {
    if (open) {
      setOpen(false)
      return
    }
    setOpen(true)
    setActionError(null)
    setActionNotice(null)
    void load(false)
  }

  function selectStep(step: LinkAllStep) {
    setCurrentId(step.id)
    setKeyInput('')
    setActionError(null)
    setActionNotice(null)
  }

  function move(direction: -1 | 1) {
    if (!status || !current) return
    const nextIndex = currentIndex + direction
    if (nextIndex < 0 || nextIndex >= status.steps.length) return
    selectStep(status.steps[nextIndex])
  }

  async function startOAuth(step: LinkAllStep) {
    setBusy(`oauth:${step.id}`)
    setActionError(null)
    setActionNotice(null)
    try {
      const result = await startLinkAllOAuth(
        step.id,
        `${window.location.origin}/`,
      )
      try {
        window.sessionStorage.setItem(
          OAUTH_STORAGE_KEY,
          JSON.stringify({ provider: result.provider, state: result.state }),
        )
      } catch {
        setActionError(
          'Browser storage is blocked. Allow site data and try again.',
        )
        setBusy(null)
        return
      }
      window.location.assign(result.authorize_url)
    } catch (cause) {
      setActionError(errorMessage(cause, 'Could not start the OAuth consent flow.'))
      setBusy(null)
    }
  }

  async function saveKey(step: LinkAllStep) {
    if (!keyInput.trim()) {
      setActionError('Paste the key from the provider page first.')
      return
    }
    setBusy(`key:${step.id}`)
    setActionError(null)
    setActionNotice(null)
    try {
      const result = await connectLinkAllKey(step.id, keyInput)
      setStatus(result.link_all)
      setKeyInput('')
      await onPoolChanged?.()
      if (result.action.worked) {
        setActionNotice(`${step.name} linked. The key test worked.`)
        const nextId = nextOpenAfter(result.link_all, step.id)
        if (nextId) setCurrentId(nextId)
      } else {
        setActionError(
          result.action.error ||
            result.action.message ||
            `${step.name} failed the key test.`,
        )
      }
    } catch (cause) {
      setActionError(errorMessage(cause, `Could not save the ${step.name} key.`))
    } finally {
      setBusy(null)
    }
  }

  async function skip(step: LinkAllStep) {
    setBusy(`skip:${step.id}`)
    setActionError(null)
    setActionNotice(null)
    try {
      const next = await skipLinkAllProvider(step.id)
      setStatus(next)
      setActionNotice(`${step.name} skipped. You can retry it any time.`)
      const nextId = nextOpenAfter(next, step.id)
      if (nextId) setCurrentId(nextId)
    } catch (cause) {
      setActionError(errorMessage(cause, `Could not skip ${step.name}.`))
    } finally {
      setBusy(null)
    }
  }

  async function retry(step: LinkAllStep) {
    setBusy(`retry:${step.id}`)
    setActionError(null)
    setActionNotice(null)
    try {
      const next = await retryLinkAllProvider(step.id)
      setStatus(next)
      const updated = next.steps.find((item) => item.id === step.id)
      await onPoolChanged?.()
      if (updated?.status === 'linked') {
        setActionNotice(`${step.name} linked. The key test worked.`)
      } else if (updated?.status === 'error') {
        setActionError(updated.message || `${step.name} failed the test again.`)
      } else {
        setActionNotice(`${step.name} is ready for a key.`)
      }
    } catch (cause) {
      setActionError(errorMessage(cause, `Could not retry ${step.name}.`))
    } finally {
      setBusy(null)
    }
  }

  return (
    <section
      aria-labelledby="router-link-all-title"
      className="router-section router-link-all"
      id="router-link-all"
    >
      <div className="router-section-head router-link-all-head">
        <div>
          <p className="router-kicker">Link all</p>
          <h2 className="router-section-title" id="router-link-all-title">
            Link your free accounts in one pass
          </h2>
          <p className="router-section-lede">
            One button walks through OpenRouter consent and the free key pages.
            Nexus never asks for a provider email password.
          </p>
        </div>
        <div className="router-head-actions router-link-all-actions">
          {status && (
            <span className="router-count">
              {linked} of {total} linked
            </span>
          )}
          <button
            aria-expanded={open}
            className="router-primary-button router-link-all-button"
            onClick={toggleOpen}
            type="button"
          >
            Link all
          </button>
        </div>
      </div>

      {loadError && (
        <p className="router-inline-error" role="alert">
          {loadError}
        </p>
      )}

      {open && (
        <div className="link-all-wizard">
          <div className="link-all-wizard-head">
            <div>
              <p className="link-all-wizard-kicker">Progress</p>
              <p className="link-all-wizard-count">
                {linked} of {total} linked
                {status ? ` · ${status.counts.needs_key} need a key` : ''}
                {status?.counts.skipped ? ` · ${status.counts.skipped} skipped` : ''}
                {status?.counts.error ? ` · ${status.counts.error} failed` : ''}
              </p>
            </div>
            <div className="link-all-wizard-head-actions">
              <button
                className="router-quiet-button"
                onClick={() => void load(false)}
                type="button"
              >
                Refresh
              </button>
              <button
                className="router-quiet-button"
                onClick={() => setOpen(false)}
                type="button"
              >
                Close
              </button>
            </div>
          </div>

          <div
            aria-label="Link all progress"
            aria-valuemax={total || 1}
            aria-valuemin={0}
            aria-valuenow={linked}
            className="link-all-progress"
            role="progressbar"
          >
            <span style={{ width: `${percent}%` }} />
          </div>

          {actionNotice && (
            <p className="router-inline-notice" role="status">
              {actionNotice}
            </p>
          )}
          {actionError && (
            <p className="router-inline-error" role="alert">
              {actionError}
            </p>
          )}

          {!status ? (
            <p className="router-muted">Loading Link all steps…</p>
          ) : (
            <div className="link-all-layout">
              <ol aria-label="Link all providers" className="link-all-steps">
                {status.steps.map((step, index) => (
                  <li key={step.id}>
                    <button
                      aria-current={current?.id === step.id ? 'step' : undefined}
                      className={`link-all-step-button${
                        current?.id === step.id ? ' is-current' : ''
                      }`}
                      onClick={() => selectStep(step)}
                      type="button"
                    >
                      <span className="link-all-step-index">{index + 1}</span>
                      <span className="link-all-step-mark">
                        <BrandMark name={step.name} slug={step.id} size={16} />
                      </span>
                      <span className="link-all-step-copy">
                        <strong>{step.name}</strong>
                        <small>{METHOD_LABELS[step.method]}</small>
                      </span>
                      <span className={`link-all-status is-${step.status}`}>
                        {STATUS_LABELS[step.status]}
                      </span>
                    </button>
                  </li>
                ))}
              </ol>

              {current && (
                <article
                  aria-labelledby="link-all-current-title"
                  className="link-all-current"
                >
                  <div className="link-all-current-head">
                    <div className="link-all-current-title">
                      <span className="router-provider-mark">
                        <BrandMark name={current.name} slug={current.id} size={20} />
                      </span>
                      <div>
                        <p className="router-kicker">
                          Step {currentIndex + 1} of {total} ·{' '}
                          {METHOD_LABELS[current.method]}
                        </p>
                        <h3 id="link-all-current-title">{current.name}</h3>
                      </div>
                    </div>
                    <span className={`link-all-status is-${current.status}`}>
                      {STATUS_LABELS[current.status]}
                    </span>
                  </div>

                  <p className="link-all-current-message">{current.message}</p>
                  {current.masked_key && (
                    <p className="link-all-masked">
                      Saved key <code>{current.masked_key}</code>
                    </p>
                  )}

                  {current.method === 'oauth' ? (
                    <div className="link-all-current-actions">
                      {current.status !== 'linked' && (
                        <button
                          className="router-primary-button"
                          disabled={busy !== null}
                          onClick={() => void startOAuth(current)}
                          type="button"
                        >
                          {busy === `oauth:${current.id}`
                            ? 'Opening OpenRouter…'
                            : current.status === 'error'
                              ? 'Retry OAuth consent'
                              : 'Connect with OpenRouter'}
                        </button>
                      )}
                      {current.status === 'linked' && (
                        <button
                          className="router-secondary-button"
                          disabled={busy !== null}
                          onClick={() => void retry(current)}
                          type="button"
                        >
                          {busy === `retry:${current.id}` ? 'Testing…' : 'Test again'}
                        </button>
                      )}
                      {current.status === 'error' && (
                        <button
                          className="router-secondary-button"
                          disabled={busy !== null}
                          onClick={() => void retry(current)}
                          type="button"
                        >
                          {busy === `retry:${current.id}` ? 'Testing…' : 'Test saved key'}
                        </button>
                      )}
                      {current.status === 'skipped' && (
                        <button
                          className="router-secondary-button"
                          disabled={busy !== null}
                          onClick={() => void retry(current)}
                          type="button"
                        >
                          {busy === `retry:${current.id}` ? 'Retrying…' : 'Retry step'}
                        </button>
                      )}
                      {current.status === 'needs_key' && (
                        <button
                          className="router-quiet-button"
                          disabled={busy !== null}
                          onClick={() => void skip(current)}
                          type="button"
                        >
                          {busy === `skip:${current.id}` ? 'Skipping…' : 'Skip'}
                        </button>
                      )}
                    </div>
                  ) : (
                    <>
                      <div className="link-all-key-page">
                        <a
                          className="router-secondary-button link-all-key-link"
                          href={current.key_url}
                          rel="noopener noreferrer"
                          target="_blank"
                        >
                          Open {current.name} key page
                        </a>
                        <p className="router-muted">
                          Sign in on the provider page, create a free key, copy it,
                          then paste it here. Nexus tests it before marking the step
                          linked.
                        </p>
                      </div>
                      {current.status !== 'linked' && (
                        <div className="link-all-key-form">
                          <label htmlFor={`link-all-key-${current.id}`}>
                            <span>Paste the {current.name} key</span>
                            <input
                              autoComplete="off"
                              id={`link-all-key-${current.id}`}
                              onChange={(event) => setKeyInput(event.target.value)}
                              placeholder="Paste the key from the provider page"
                              type="password"
                              value={keyInput}
                            />
                          </label>
                          <div className="link-all-current-actions">
                            <button
                              className="router-primary-button"
                              disabled={busy !== null}
                              onClick={() => void saveKey(current)}
                              type="button"
                            >
                              {busy === `key:${current.id}`
                                ? 'Testing key…'
                                : 'Save and test'}
                            </button>
                            {current.status === 'error' && (
                              <button
                                className="router-secondary-button"
                                disabled={busy !== null}
                                onClick={() => void retry(current)}
                                type="button"
                              >
                                {busy === `retry:${current.id}`
                                  ? 'Testing…'
                                  : 'Retry saved key'}
                              </button>
                            )}
                            {current.status === 'skipped' && (
                              <button
                                className="router-secondary-button"
                                disabled={busy !== null}
                                onClick={() => void retry(current)}
                                type="button"
                              >
                                {busy === `retry:${current.id}`
                                  ? 'Retrying…'
                                  : 'Retry step'}
                              </button>
                            )}
                            {current.status === 'needs_key' && (
                              <button
                                className="router-quiet-button"
                                disabled={busy !== null}
                                onClick={() => void skip(current)}
                                type="button"
                              >
                                {busy === `skip:${current.id}` ? 'Skipping…' : 'Skip'}
                              </button>
                            )}
                          </div>
                        </div>
                      )}
                      {current.status === 'linked' && (
                        <div className="link-all-current-actions">
                          <button
                            className="router-secondary-button"
                            disabled={busy !== null}
                            onClick={() => void retry(current)}
                            type="button"
                          >
                            {busy === `retry:${current.id}` ? 'Testing…' : 'Test again'}
                          </button>
                        </div>
                      )}
                    </>
                  )}

                  <div className="link-all-nav">
                    <button
                      className="router-quiet-button"
                      disabled={currentIndex <= 0}
                      onClick={() => move(-1)}
                      type="button"
                    >
                      Back
                    </button>
                    <button
                      className="router-quiet-button"
                      disabled={currentIndex < 0 || currentIndex >= total - 1}
                      onClick={() => move(1)}
                      type="button"
                    >
                      Next step
                    </button>
                  </div>
                </article>
              )}
            </div>
          )}
        </div>
      )}
    </section>
  )
}
