import { useCallback, useEffect, useState, type FormEvent } from 'react'
import {
  ApiError,
  apiBaseUrl,
  createRouterApiKey,
  getRouterApiKeys,
  revokeRouterApiKey,
  type RouterApiKey,
  type RouterApiKeyCreated,
} from '../lib/api'

function errorMessage(cause: unknown, fallback: string): string {
  return cause instanceof ApiError ? cause.message : fallback
}

function endpointBase(): string {
  if (typeof window === 'undefined') return '/v1'
  const configured = apiBaseUrl()
  return `${configured || window.location.origin}/v1`
}

function formatWhen(value: string | null): string {
  if (!value) return 'Never used'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return `Last used ${value}`
  return `Last used ${date.toLocaleString()}`
}

async function copyText(value: string): Promise<boolean> {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(value)
      return true
    }
  } catch {
    // Fall through to the selection fallback below.
  }
  try {
    const area = document.createElement('textarea')
    area.value = value
    area.setAttribute('readonly', 'true')
    area.style.position = 'fixed'
    area.style.opacity = '0'
    document.body.appendChild(area)
    area.select()
    const copied = document.execCommand?.('copy') ?? false
    document.body.removeChild(area)
    return copied
  } catch {
    return false
  }
}

export default function RouterEndpointPanel() {
  const [keys, setKeys] = useState<RouterApiKey[]>([])
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [name, setName] = useState('')
  const [rateLimit, setRateLimit] = useState('60')
  const [creating, setCreating] = useState(false)
  const [formError, setFormError] = useState<string | null>(null)
  const [created, setCreated] = useState<RouterApiKeyCreated | null>(null)
  const [revoking, setRevoking] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [copied, setCopied] = useState<'endpoint' | 'key' | null>(null)
  const baseUrl = endpointBase()

  const loadKeys = useCallback(async (quiet = false) => {
    try {
      setKeys(await getRouterApiKeys())
      setLoadError(null)
    } catch (cause) {
      if (!quiet) {
        setLoadError(errorMessage(cause, 'Could not load NexusRoute keys.'))
      }
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void loadKeys()
  }, [loadKeys])

  async function copy(value: string, kind: 'endpoint' | 'key') {
    const ok = await copyText(value)
    if (ok) {
      setCopied(kind)
      window.setTimeout(() => setCopied((current) => (current === kind ? null : current)), 1800)
    } else {
      setFormError('Copy failed. Select the text and copy it manually.')
    }
  }

  async function handleCreate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setFormError(null)
    setNotice(null)
    if (!name.trim()) {
      setFormError('Give the key a name so you can recognize it later.')
      return
    }
    const limit = Number(rateLimit)
    if (!Number.isFinite(limit) || limit < 1 || limit > 600) {
      setFormError('Use a rate limit between 1 and 600 requests per minute.')
      return
    }
    setCreating(true)
    try {
      const row = await createRouterApiKey(name.trim(), Math.round(limit))
      setCreated(row)
      setName('')
      setRateLimit('60')
      await loadKeys(true)
    } catch (cause) {
      setFormError(errorMessage(cause, 'Could not create that key.'))
    } finally {
      setCreating(false)
    }
  }

  async function handleRevoke(key: RouterApiKey) {
    setFormError(null)
    setNotice(null)
    setRevoking(key.id)
    try {
      await revokeRouterApiKey(key.id)
      setCreated((current) => (current?.id === key.id ? null : current))
      setNotice(`Revoked ${key.name}. Apps using it will get an error now.`)
      await loadKeys(true)
    } catch (cause) {
      setFormError(errorMessage(cause, 'Could not revoke that key.'))
    } finally {
      setRevoking(null)
    }
  }

  return (
    <section
      aria-labelledby="router-endpoint-title"
      className="router-section router-endpoint"
      id="router-endpoint"
    >
      <div className="router-section-head">
        <div>
          <p className="router-kicker">OpenAI-compatible endpoint</p>
          <h2 className="router-section-title" id="router-endpoint-title">
            Use NexusRoute anywhere
          </h2>
          <p className="router-section-lede">
            Point any OpenAI-compatible app at this base URL with one NexusRoute key. Routing,
            fallback, compression, quotas and request logs all apply.
          </p>
        </div>
      </div>

      <div className="router-endpoint-grid">
        <article className="router-endpoint-card">
          <div className="router-endpoint-head">
            <h3>Base URL</h3>
            <button
              className="router-quiet-button"
              onClick={() => void copy(baseUrl, 'endpoint')}
              type="button"
            >
              {copied === 'endpoint' ? 'Copied' : 'Copy URL'}
            </button>
          </div>
          <code className="router-endpoint-url">{baseUrl}</code>
          <dl className="router-endpoint-routes">
            <div>
              <dt>Chat</dt>
              <dd>
                <code>POST /v1/chat/completions</code>
              </dd>
            </div>
            <div>
              <dt>Models</dt>
              <dd>
                <code>GET /v1/models</code>
              </dd>
            </div>
            <div>
              <dt>Model</dt>
              <dd>
                <code>auto</code> or any model id from the list
              </dd>
            </div>
          </dl>
          <pre className="router-endpoint-curl" aria-label="Example request">
{`curl ${baseUrl}/chat/completions \\
  -H "Authorization: Bearer nr_live_…" \\
  -H "Content-Type: application/json" \\
  -d '{"model":"auto","messages":[{"role":"user","content":"Hello"}]}'`}
          </pre>
          <p className="router-muted">
            Send your NexusRoute key as a Bearer token. Streaming uses standard server-sent events.
          </p>
        </article>

        <article className="router-endpoint-keys">
          <div className="router-endpoint-head">
            <h3>Endpoint keys</h3>
            <span className="router-count">{keys.length} saved</span>
          </div>

          <form className="router-endpoint-form" onSubmit={(event) => void handleCreate(event)}>
            <label>
              <span>Key name</span>
              <input
                maxLength={60}
                onChange={(event) => setName(event.target.value)}
                placeholder="Laptop tools"
                value={name}
              />
            </label>
            <label>
              <span>Requests per minute</span>
              <input
                inputMode="numeric"
                max={600}
                min={1}
                onChange={(event) => setRateLimit(event.target.value)}
                type="number"
                value={rateLimit}
              />
            </label>
            <button className="router-primary-button" disabled={creating} type="submit">
              {creating ? 'Creating…' : 'Create key'}
            </button>
          </form>

          {created && (
            <div className="router-endpoint-secret" role="status">
              <p>
                <strong>Copy this key now.</strong> It is shown once and cannot be recovered.
              </p>
              <div>
                <code>{created.key}</code>
                <button
                  className="router-quiet-button"
                  onClick={() => void copy(created.key, 'key')}
                  type="button"
                >
                  {copied === 'key' ? 'Copied' : 'Copy key'}
                </button>
                <button
                  className="router-quiet-button"
                  onClick={() => setCreated(null)}
                  type="button"
                >
                  Hide
                </button>
              </div>
            </div>
          )}

          {formError && <p className="router-inline-error">{formError}</p>}
          {notice && <p className="router-inline-notice">{notice}</p>}
          {loadError && <p className="router-muted">{loadError}</p>}

          {loading ? (
            <p className="router-muted">Loading keys…</p>
          ) : keys.length === 0 ? (
            <p className="router-muted">
              No NexusRoute keys yet. Create one to call <code>/v1</code> from another app.
            </p>
          ) : (
            <ul className="router-endpoint-key-list">
              {keys.map((key) => (
                <li key={key.id}>
                  <div className="router-endpoint-key-main">
                    <strong>{key.name}</strong>
                    <code className="router-mono">{key.masked_key}</code>
                  </div>
                  <span className="router-muted">
                    {key.rate_limit_per_minute}/min · {key.requests.toLocaleString()}{' '}
                    {key.requests === 1 ? 'request' : 'requests'} · {formatWhen(key.last_used_at)}
                  </span>
                  <button
                    aria-label={`Revoke ${key.name}`}
                    className="router-quiet-button"
                    disabled={revoking === key.id}
                    onClick={() => void handleRevoke(key)}
                    type="button"
                  >
                    {revoking === key.id ? 'Revoking…' : 'Revoke'}
                  </button>
                </li>
              ))}
            </ul>
          )}

          <p className="router-muted router-endpoint-foot">
            Only a hash is stored. Keys inherit this account's pool and routing strategy and can be
            revoked at any time.
          </p>
        </article>
      </div>
    </section>
  )
}
