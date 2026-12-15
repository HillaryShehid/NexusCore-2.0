import { useState } from 'react'
import {
  ApiError,
  applyOmniRouteUpdates,
  syncOmniRouteCatalog,
  type OmniRoutePendingUpdate,
  type RouterProviderCatalog,
} from '../lib/api'

type Props = {
  catalog: RouterProviderCatalog | null
  onReload: (quiet?: boolean) => Promise<void>
  onPoolChanged?: () => void | Promise<void>
}

const UPDATE_KIND_LABELS: Record<string, string> = {
  new_provider: 'New provider',
  key_url_changed: 'New key URL',
  free_tier_changed: 'Changed free tier',
  name_changed: 'Name changed',
}

function errorMessage(cause: unknown, fallback: string): string {
  return cause instanceof ApiError ? cause.message : fallback
}

function formatWhen(value: string | null | undefined): string {
  if (!value) return 'not checked yet'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString()
}

function updateDetail(item: OmniRoutePendingUpdate): string | null {
  if (item.kind === 'key_url_changed') {
    const current = item.current?.key_url ? String(item.current.key_url) : 'none'
    const next = item.candidate.key_url ? String(item.candidate.key_url) : ''
    return next ? `${current} → ${next}` : null
  }
  if (item.kind === 'free_tier_changed') {
    const current = item.current?.tier ? String(item.current.tier) : 'unknown'
    const next = item.candidate.tier ? String(item.candidate.tier) : ''
    return next ? `${current} → ${next}` : null
  }
  if (item.kind === 'name_changed') {
    const current = item.current?.name ? String(item.current.name) : 'unknown'
    const next = item.candidate.name ? String(item.candidate.name) : ''
    return next ? `${current} → ${next}` : null
  }
  if (item.kind === 'new_provider') {
    const tier = item.candidate.tier ? String(item.candidate.tier) : ''
    const url = item.candidate.key_url ? String(item.candidate.key_url) : ''
    return url ? `Key page: ${url}` : tier || null
  }
  return null
}

export default function RouterSyncPanel({ catalog, onReload, onPoolChanged }: Props) {
  const [busy, setBusy] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)

  const sync = catalog?.sync
  const canManage = catalog?.can_manage !== false
  const pending = sync?.pending ?? []
  const appliedCount = sync?.applied?.length ?? 0

  async function handleSync() {
    setActionError(null)
    setNotice(null)
    setBusy('sync')
    try {
      const result = await syncOmniRouteCatalog()
      setNotice(
        result.pending_count
          ? `OmniRoute checked: ${result.pending_count} update(s) need review.`
          : 'OmniRoute checked: no new changes to review.',
      )
      await onReload(true)
    } catch (cause) {
      setActionError(errorMessage(cause, 'Could not check OmniRoute for updates.'))
    } finally {
      setBusy(null)
    }
  }

  async function handleApply(ids?: string[]) {
    setActionError(null)
    setNotice(null)
    setBusy(ids?.length === 1 ? `apply:${ids[0]}` : 'apply-all')
    try {
      const result = await applyOmniRouteUpdates(ids)
      const appliedNow = result.applied_now?.length ?? 0
      setNotice(
        appliedNow
          ? `Applied ${appliedNow} update(s) to the catalog.`
          : 'No ready updates were applied.',
      )
      await onReload(true)
      await onPoolChanged?.()
    } catch (cause) {
      setActionError(errorMessage(cause, 'Could not apply those updates.'))
    } finally {
      setBusy(null)
    }
  }

  return (
    <section
      aria-labelledby="router-sync-title"
      className="router-section router-sync"
      id="router-sync"
    >
      <div className="router-section-head">
        <div>
          <p className="router-kicker">OmniRoute sync</p>
          <h2 className="router-section-title" id="router-sync-title">
            Catalog check
          </h2>
          <p className="router-section-lede">
            Compare the curated list with OmniRoute. Changes wait for review.
          </p>
        </div>
        {canManage && (
          <button
            className="router-secondary-button"
            disabled={busy === 'sync'}
            onClick={() => void handleSync()}
            type="button"
          >
            {busy === 'sync' ? 'Checking…' : 'Check OmniRoute for updates'}
          </button>
        )}
      </div>

      {!catalog ? (
        <p className="router-muted">Loading the catalog check…</p>
      ) : (
        <>
          <div className="router-sync-meta">
            <span>
              Last checked:{' '}
              <time dateTime={sync?.last_checked_at ?? undefined}>
                {formatWhen(sync?.last_checked_at)}
              </time>
            </span>
            {sync?.source_tag && <span>Release: {sync.source_tag}</span>}
            {sync?.source_commit && (
              <span title={sync.source_commit}>
                Pinned commit:{' '}
                <span className="router-mono">{sync.source_commit.slice(0, 12)}</span>
              </span>
            )}
          </div>

          {!canManage && (
            <p className="router-muted">
              Only the owner can check OmniRoute for updates or apply changes.
            </p>
          )}

          {sync?.errors && sync.errors.length > 0 && (
            <ul className="router-sync-errors">
              {sync.errors.map((item, index) => (
                <li key={`${item}-${index}`}>{item}</li>
              ))}
            </ul>
          )}

          {sync?.last_checked_at && pending.length === 0 && (
            <p className="router-inline-notice">
              No differences between the curated catalog and OmniRoute at this commit.
            </p>
          )}

          {pending.length > 0 && (
            <div className="router-sync-pending">
              <div className="router-sync-pending-head">
                <p>
                  {sync?.pending_count} change(s) to review · {sync?.applyable_count} ready to
                  apply
                </p>
                {canManage && (sync?.applyable_count ?? 0) > 0 && (
                  <button
                    className="router-secondary-button"
                    disabled={busy === 'apply-all'}
                    onClick={() => void handleApply()}
                    type="button"
                  >
                    {busy === 'apply-all' ? 'Applying…' : 'Apply all ready'}
                  </button>
                )}
              </div>
              <ul>
                {pending.map((item, index) => {
                  const detail = updateDetail(item)
                  const itemBusy = busy === `apply:${item.id}`
                  return (
                    <li key={`${item.id}-${item.kind}-${index}`}>
                      <div>
                        <div className="router-sync-item-head">
                          <span className="router-sync-kind">
                            {UPDATE_KIND_LABELS[item.kind] ?? item.kind}
                          </span>
                          <span>{item.name}</span>
                        </div>
                        <p>{item.summary}</p>
                        {detail && <p className="router-mono">{detail}</p>}
                      </div>
                      {item.applyable ? (
                        canManage ? (
                          <button
                            aria-label={`Apply update for ${item.name}`}
                            className="router-quiet-button"
                            disabled={itemBusy}
                            onClick={() => void handleApply([item.id])}
                            type="button"
                          >
                            {itemBusy ? 'Applying…' : 'Apply'}
                          </button>
                        ) : (
                          <span className="router-sync-tag">Owner review only</span>
                        )
                      ) : (
                        <span className="router-sync-tag">Needs manual review</span>
                      )}
                    </li>
                  )
                })}
              </ul>
            </div>
          )}

          {appliedCount > 0 && (
            <p className="router-muted">
              {appliedCount} reviewed change(s) are applied in the catalog overlay.
            </p>
          )}

          {actionError && <p className="router-inline-error">{actionError}</p>}
          {notice && <p className="router-inline-notice">{notice}</p>}

          <p className="router-sync-source">
            {catalog.notice}{' '}
            <a
              href={String(
                catalog.source.repo_url ?? 'https://github.com/cheaper-inference/OmniRoute',
              )}
              rel="noopener noreferrer"
              target="_blank"
            >
              OmniRoute on GitHub
            </a>
          </p>
        </>
      )}
    </section>
  )
}
