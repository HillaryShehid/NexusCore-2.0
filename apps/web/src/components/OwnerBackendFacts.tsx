import { useEffect } from 'react'
import { isDemoMode } from '../lib/api'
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

  useEffect(() => {
    if (!isDemoMode()) void refreshBackendVersion()
  }, [])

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
    </section>
  )
}
