import { useCallback, useEffect, useState } from 'react'
import { ApiError, getSiteVisits, type SiteVisitsSummary } from '../lib/api'
import PageHeaderIcon from '../components/PageHeaderIcon'
import { visitsPage } from './destinations'

function message(cause: unknown, fallback: string): string {
  return cause instanceof ApiError ? cause.message : fallback
}

function VisitsPage() {
  const [data, setData] = useState<SiteVisitsSummary | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const refresh = useCallback(async () => {
    setLoading(true)
    try {
      setData(await getSiteVisits(30))
      setError(null)
    } catch (cause) {
      setError(message(cause, 'Could not load visitor counts.'))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void refresh()
  }, [refresh])

  return (
    <section aria-labelledby="visits-title" className="section-page">
      <header className="section-hero">
        <PageHeaderIcon page={visitsPage} />
        <p className="eyebrow">Tools</p>
        <div className="section-title-row">
          <h1 className="section-heading" id="visits-title">
            Visits
          </h1>
          <span className="status-pill">Private · first-party counts</span>
        </div>
        <p className="section-lede">
          Page loads on your published Workers, counted by each site itself. No third-party
          tracking script, no cookie and no stored IP. This dashboard is visible only in your
          account.
        </p>
      </header>

      {data?.note && <p className="panel-note">{data.note}</p>}
      {error && (
        <p className="panel-note" role="alert">
          {error}
        </p>
      )}
      {loading ? (
        <p className="panel-note">Loading visitor counts…</p>
      ) : !data || data.sites.length === 0 ? (
        <section className="panel">
          <p className="panel-note">No sites yet. Publish a site and its Worker will count page loads here.</p>
        </section>
      ) : (
        <>
          <p className="panel-note">
            Last {data.days} days · {data.total} total page load{data.total === 1 ? '' : 's'} across{' '}
            {data.sites.length} site{data.sites.length === 1 ? '' : 's'}.
          </p>
          <div className="tools-grid">
            {data.sites.map((site) => {
              const activeDays = [...site.days].reverse().filter((day) => day.count > 0)
              return (
                <article className="panel tool-card" key={site.site_id}>
                  <div className="panel-head">
                    <div>
                      <h2 className="panel-title">{site.title || 'Untitled site'}</h2>
                      <p className="panel-note">
                        {site.published
                          ? site.worker_url || `/s/${site.slug}`
                          : 'Not published yet · no Worker is counting visits.'}
                      </p>
                    </div>
                    <span className="panel-tag">
                      {site.total} visit{site.total === 1 ? '' : 's'}
                    </span>
                  </div>
                  {activeDays.length === 0 ? (
                    <p className="panel-note">No page loads counted in the last {data.days} days.</p>
                  ) : (
                    <table className="visits-table">
                      <thead>
                        <tr>
                          <th scope="col">Day (UTC)</th>
                          <th scope="col">Visits</th>
                        </tr>
                      </thead>
                      <tbody>
                        {activeDays.map((day) => (
                          <tr key={day.day}>
                            <td>{day.day}</td>
                            <td>{day.count}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  )}
                </article>
              )
            })}
          </div>
        </>
      )}
    </section>
  )
}

export default VisitsPage
