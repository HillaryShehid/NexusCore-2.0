import { useEffect } from 'react'
import { getNexusActivity, getPipelineOverview } from '../lib/api'
import { useAuth } from '../lib/auth'
import { litePollMs, useLiteMode } from '../lib/liteMode'
import { startVisiblePolling } from '../lib/polling'
import {
  ingestOrbAutonomyActivity,
  ingestOrbPipelineJobs,
} from '../lib/orbState'

/**
 * Reads the existing job, pass and notice endpoints for the owner so the orb
 * shows background work and owner notices on every page, not only Overview.
 * No new endpoint and no invented state.
 */
export default function OrbStateWatcher() {
  const { session } = useAuth()
  const lite = useLiteMode()
  const user = session.user
  const owner = Boolean(!session.auth_required || user?.is_admin || user?.local)

  useEffect(() => {
    if (!owner) return
    let active = true
    const refresh = async () => {
      const [activity, pipeline] = await Promise.allSettled([
        getNexusActivity(),
        getPipelineOverview(),
      ])
      if (!active) return
      if (activity.status === 'fulfilled') {
        ingestOrbAutonomyActivity(activity.value)
      }
      if (pipeline.status === 'fulfilled') {
        ingestOrbPipelineJobs(pipeline.value.jobs)
      }
    }
    void refresh()
    const stop = startVisiblePolling(refresh, litePollMs(15_000))
    return () => {
      active = false
      stop()
    }
  }, [owner, lite.effective])

  return null
}
