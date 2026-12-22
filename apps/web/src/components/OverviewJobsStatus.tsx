import { useContext, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { AuthContext } from '../lib/auth'
import { listLongJobs, type LongJobList } from '../lib/api'
import { litePollMs, useLiteMode } from '../lib/liteMode'

/** Small owner-only jobs line on Overview. Counts jobs across all accounts. */
export default function OverviewJobsStatus() {
  const auth = useContext(AuthContext)
  const owner = Boolean(auth?.session.user?.is_admin || auth?.session.user?.local)
  const lite = useLiteMode()
  const [data, setData] = useState<LongJobList | null>(null)

  useEffect(() => {
    if (!owner) return
    let cancelled = false
    const load = () => {
      listLongJobs()
        .then((next) => {
          if (!cancelled) setData(next)
        })
        .catch(() => {
          if (!cancelled) setData(null)
        })
    }
    load()
    const timer = window.setInterval(load, litePollMs(15000))
    const onFocus = () => load()
    window.addEventListener('focus', onFocus)
    return () => {
      cancelled = true
      window.clearInterval(timer)
      window.removeEventListener('focus', onFocus)
    }
  }, [owner, lite.effective])

  if (!owner || !data) return null
  const items = data.items ?? []
  const running = items.filter((job) => job.status === 'running').length
  const paused = items.filter((job) => job.status === 'paused').length
  const total = typeof data.total === 'number' ? data.total : items.length

  return (
    <p className="nx-jobs-status" data-testid="overview-jobs-status">
      <span className="nx-jobs-status-label">Jobs</span>
      <span>
        <strong>{running}</strong> running without the tab open
      </span>
      <span>
        <strong>{paused}</strong> paused
      </span>
      <span>
        <strong>{total}</strong> total
      </span>
      <Link to="/builder#jobs-builder">See jobs</Link>
    </p>
  )
}
