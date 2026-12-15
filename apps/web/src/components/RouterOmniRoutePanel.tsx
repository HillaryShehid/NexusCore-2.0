import { useCallback, useEffect, useState } from 'react'
import {
  ApiError,
  getOmniRouteBridgeStatus,
  launchOmniRouteConsole,
  migrateProvidersToOmniRoute,
  type OmniRouteBridgeStatus,
  type OmniRouteMigration,
  type OmniRouteMigrationResult,
} from '../lib/api'
import Icon from './Icon'

function errorMessage(cause: unknown, fallback: string): string {
  return cause instanceof ApiError ? cause.message : fallback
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

const RESULT_LABELS: Record<OmniRouteMigrationResult['status'], string> = {
  migrated: 'Added',
  skipped: 'Already there',
  failed: 'Could not add',
}

export default function RouterOmniRoutePanel() {
  const [status, setStatus] = useState<OmniRouteBridgeStatus | null>(null)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [opening, setOpening] = useState(false)
  const [migrating, setMigrating] = useState(false)
  const [copied, setCopied] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)
  const [migration, setMigration] = useState<OmniRouteMigration | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  const loadStatus = useCallback(async (quiet = false) => {
    try {
      setStatus(await getOmniRouteBridgeStatus())
      setLoadError(null)
    } catch (cause) {
      if (!quiet) {
        setLoadError(errorMessage(cause, 'Could not read the NexusRoute console status.'))
      }
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void loadStatus()
  }, [loadStatus])

  async function openConsole() {
    setActionError(null)
    setNotice(null)
    setOpening(true)
    try {
      const { url } = await launchOmniRouteConsole('/dashboard')
      window.location.assign(url)
    } catch (cause) {
      setActionError(errorMessage(cause, 'Could not open the NexusRoute console.'))
      setOpening(false)
    }
  }

  async function importProviders() {
    setActionError(null)
    setNotice(null)
    setMigrating(true)
    try {
      const result = await migrateProvidersToOmniRoute()
      setMigration(result)
      if (result.migrated > 0) {
        setNotice(`Copied ${result.migrated} ${result.migrated === 1 ? 'provider' : 'providers'} into NexusRoute.`)
      } else if (result.skipped > 0 && result.failed === 0) {
        setNotice('Your providers are already in NexusRoute.')
      } else if (result.failed > 0) {
        setNotice('Some providers could not be copied. Check the list below.')
      } else {
        setNotice('No providers were found in the pool yet.')
      }
      await loadStatus(true)
    } catch (cause) {
      setActionError(errorMessage(cause, 'Could not copy the providers into NexusRoute.'))
    } finally {
      setMigrating(false)
    }
  }

  async function copyGateway() {
    if (!status?.gateway_url) return
    const ok = await copyText(status.gateway_url)
    if (!ok) {
      setActionError('Copy failed. Select the URL and copy it manually.')
      return
    }
    setCopied(true)
    window.setTimeout(() => setCopied(false), 1800)
  }

  const reachable = Boolean(status?.connected)
  const configured = Boolean(status?.configured)
  const linked = Boolean(configured && reachable && status?.auth_ok)

  return (
    <section
      aria-labelledby="router-omniroute-title"
      className="router-section router-omniroute"
      id="router-omniroute"
    >
      <div className="router-section-head">
        <div>
          <p className="router-kicker">Hosted OmniRoute engine</p>
          <h2 className="router-section-title" id="router-omniroute-title">
            NexusRoute console
          </h2>
          <p className="router-section-lede">
            Every OmniRoute control runs here: providers and keys, combos and fallback order,
            routing mode, quotas, compression, request logs, stats and settings. The console opens
            with your Nexus login.
          </p>
        </div>
        <div className="router-head-actions">
          <button
            className="router-quiet-button"
            disabled={loading}
            onClick={() => void loadStatus()}
            type="button"
          >
            {loading ? 'Checking…' : 'Refresh'}
          </button>
        </div>
      </div>

      <div className="router-omni-grid">
        <article className="router-omni-card router-omni-main">
          <div className="router-omni-status-row">
            <span
              className={`router-status-pill ${
                reachable
                  ? 'border-teal/30 bg-teal/10 text-teal'
                  : 'border-slate-400/30 bg-slate-400/10 text-slate-300'
              }`}
            >
              {loading ? 'Checking service' : reachable ? 'Service online' : 'Service offline'}
            </span>
            <span
              className={`router-status-pill ${
                linked
                  ? 'border-teal/30 bg-teal/10 text-teal'
                  : 'border-slate-400/30 bg-slate-400/10 text-slate-300'
              }`}
            >
              {linked ? 'Nexus login linked' : 'Login link pending'}
            </span>
            {status?.version && <span className="router-count">v{status.version}</span>}
          </div>

          <div className="router-omni-stats">
            <div>
              <span>Providers</span>
              <strong>{status ? status.providers : '—'}</strong>
            </div>
            <div>
              <span>Combos</span>
              <strong>{status ? status.combos : '—'}</strong>
            </div>
            <div>
              <span>Gateway keys</span>
              <strong>{status ? status.api_keys : '—'}</strong>
            </div>
          </div>

          {loadError && <p className="router-inline-error">{loadError}</p>}
          {!loading && status?.error && !reachable && (
            <p className="router-muted">
              {status.error} The hosted service can take up to a minute to wake on a free plan.
            </p>
          )}
          {!loading && status?.error && reachable && !linked && (
            <p className="router-muted">{status.error}</p>
          )}
          {!loading && status && !configured && (
            <p className="router-muted">
              Add the hosted service URL and the shared sign-in secret to the Nexus backend to
              turn on the console link.
            </p>
          )}
          {actionError && <p className="router-inline-error">{actionError}</p>}
          {notice && <p className="router-inline-notice">{notice}</p>}

          <div className="router-omni-actions">
            <button
              className="router-primary-button"
              disabled={opening || loading || !status?.configured}
              onClick={() => void openConsole()}
              type="button"
            >
              <Icon name="arrow-right" size={15} />
              {opening ? 'Opening…' : 'Open OmniRoute console'}
            </button>
            <button
              className="router-quiet-button"
              disabled={migrating || !status?.configured}
              onClick={() => void importProviders()}
              type="button"
            >
              {migrating ? 'Copying providers…' : 'Copy my providers in'}
            </button>
          </div>

          {migration && migration.results.length > 0 && (
            <ul className="router-omni-results" aria-label="Provider copy results">
              {migration.results.map((item, index) => (
                <li key={`${item.source}-${index}`}>
                  <span>{item.source}</span>
                  <span className={`is-${item.status}`}>{RESULT_LABELS[item.status]}</span>
                  <small>{item.detail}</small>
                </li>
              ))}
            </ul>
          )}
        </article>

        <article className="router-omni-card">
          <div className="router-endpoint-head">
            <h3>OmniRoute gateway</h3>
            <button
              className="router-quiet-button"
              disabled={!status?.gateway_url}
              onClick={() => void copyGateway()}
              type="button"
            >
              {copied ? 'Copied' : 'Copy URL'}
            </button>
          </div>
          <code className="router-endpoint-url">
            {status?.gateway_url ?? 'https://nexus-route.onrender.com/v1'}
          </code>
          <p className="router-muted">
            Point OpenAI-compatible apps at this base URL. Create and manage gateway keys inside
            the OmniRoute console. The native NexusRoute endpoint above also keeps working.
          </p>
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
              <dt>Routing</dt>
              <dd>Combos, fallbacks and quotas from OmniRoute</dd>
            </div>
          </dl>
        </article>
      </div>
    </section>
  )
}
