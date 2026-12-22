import { useCallback, useEffect, useState } from 'react'
import CallSheetView from './CallSheetView'
import { ApiError, listBusinessCallSheets } from '../lib/api'
import type { BusinessCallSheetListItem, BusinessHiddenCallSheet } from '../lib/api'

type Props = {
  onChanged?: () => void
}

function errorText(cause: unknown, fallback: string): string {
  return cause instanceof ApiError ? cause.message : fallback
}

export default function CallSheetsPanel({ onChanged }: Props) {
  const [items, setItems] = useState<BusinessCallSheetListItem[]>([])
  const [hidden, setHidden] = useState<BusinessHiddenCallSheet[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [hiddenNotice, setHiddenNotice] = useState<string | null>(null)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const data = await listBusinessCallSheets()
      setItems(data.items)
      setHidden(data.hidden)
    } catch (cause) {
      setItems([])
      setHidden([])
      setError(errorText(cause, 'Could not read your call sheets. Check your connection and try again.'))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  return (
    <section
      aria-labelledby="business-call-sheets-title"
      className="panel biz-panel cs-panel"
      id="business-call-sheets"
    >
      {selectedId ? (
        <CallSheetView
          companyId={selectedId}
          onBack={() => {
            setSelectedId(null)
            void load()
          }}
          onChanged={() => {
            onChanged?.()
          }}
          onHidden={(reason) => {
            setHiddenNotice(`Do not call again saved. ${reason}`)
            setSelectedId(null)
            void load()
          }}
        />
      ) : (
        <>
          <div className="panel-head biz-panel-head">
            <div>
              <h2 className="panel-title" id="business-call-sheets-title">
                Call sheets
              </h2>
              <p className="panel-note">
                One short sheet per company, made from your records. Interested companies
                come first, then the ones waiting on your call.
              </p>
            </div>
            <div className="biz-quote-head-actions">
              <button
                className="button button-quiet biz-small-button"
                onClick={() => void load()}
                type="button"
              >
                Refresh
              </button>
              {items.length > 0 && (
                <span className="panel-tag">
                  {items.length} {items.length === 1 ? 'sheet' : 'sheets'}
                </span>
              )}
            </div>
          </div>

          {hiddenNotice && (
            <p aria-live="polite" className="form-note biz-notice" role="status">
              {hiddenNotice}
            </p>
          )}
          {error && (
            <p className="error-banner" role="alert">
              {error}
            </p>
          )}

          {loading ? (
            <p className="empty-state">Loading call sheets…</p>
          ) : items.length === 0 ? (
            <p className="empty-state">
              No companies need a call sheet yet. Add a company or record a lead first.
            </p>
          ) : (
            <ul aria-label="Call sheet companies" className="cs-list">
              {items.map((item) => (
                <li key={item.company_id}>
                  <button
                    aria-label={`Open call sheet for ${item.company_name}. ${item.next_step}`}
                    className="cs-list-row"
                    onClick={() => {
                      setHiddenNotice(null)
                      setSelectedId(item.company_id)
                    }}
                    type="button"
                  >
                    <span className="cs-list-name">{item.company_name}</span>
                    <span className="cs-list-day">
                      {item.last_contact_day || 'No contact yet'}
                    </span>
                    <span className="cs-list-step">{item.next_step}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}

          {hidden.length > 0 && (
            <p className="cs-hidden-line">
              Hidden from call sheets:{' '}
              {hidden.map((item) => `${item.company_name} — ${item.reason}`).join(' · ')}
            </p>
          )}
        </>
      )}
    </section>
  )
}
