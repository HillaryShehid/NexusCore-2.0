import { useEffect, useState } from 'react'
import { ApiError, getLinkAllStatus, type LinkAllStatus } from '../lib/api'

/** Settings view of the OAuth setup behind Link all. No secrets are needed. */
export default function LinkAllSettingsPanel() {
  const [status, setStatus] = useState<LinkAllStatus | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    getLinkAllStatus()
      .then((next) => {
        if (!cancelled) setStatus(next)
      })
      .catch((cause) => {
        if (!cancelled) {
          setError(
            cause instanceof ApiError
              ? cause.message
              : 'Could not read the Link all OAuth setup.',
          )
        }
      })
    return () => {
      cancelled = true
    }
  }, [])

  const oauth = status?.oauth?.openrouter

  return (
    <section aria-labelledby="link-all-settings-heading" className="panel link-all-settings">
      <div className="panel-head">
        <h2 className="panel-title" id="link-all-settings-heading">
          Link all OAuth
        </h2>
        <span className="panel-tag">No secret needed</span>
      </div>
      <p className="account-lede">
        Link all uses OpenRouter OAuth PKCE to create a free API key with consent.
        It needs no client id or client secret. Nexus never asks for a provider
        email password.
      </p>
      {error && (
        <p className="account-status account-status-error" role="alert">
          {error}
        </p>
      )}
      <dl className="link-all-settings-list">
        <div>
          <dt>OpenRouter OAuth</dt>
          <dd>
            {oauth?.ready
              ? 'Ready. Built in, no setup needed.'
              : status
                ? 'Not available in demo mode.'
                : 'Checking…'}
          </dd>
        </div>
        <div>
          <dt>Callback URL</dt>
          <dd>
            <code>
              {oauth?.callback_url ||
                (status ? 'Not available in demo mode.' : 'Loading…')}
            </code>
          </dd>
        </div>
        <div>
          <dt>Google Gemini</dt>
          <dd>
            Google AI Studio does not let apps create API keys through OAuth
            consent, so Gemini is a key-page step in Link all. No Google OAuth
            client id or secret is needed.
          </dd>
        </div>
        <div>
          <dt>Optional Render variables</dt>
          <dd>
            Set <code>NEXUS_PUBLIC_BACKEND_URL</code> only if the public backend
            origin differs from the request origin. Set{' '}
            <code>NEXUS_PUBLIC_WEB_URL</code> only if the web app origin differs
            from the default. The callback URL above is what OpenRouter returns
            to.
          </dd>
        </div>
      </dl>
    </section>
  )
}
