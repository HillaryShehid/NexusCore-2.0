import { useSyncExternalStore } from 'react'
import { useNavigate } from 'react-router-dom'
import Icon from './Icon'
import {
  focusComposer,
  getNexusActivity,
  subscribeNexusActivity,
  type NexusActivityState,
} from '../lib/nexusBus'
import { withBase } from '../lib/paths'
import type { ModelStatus } from '../lib/api'
import { useModelStatus } from '../lib/useModelStatus'

function quickStatus(status: ModelStatus | null, failed: boolean): string {
  if (!status) return failed ? 'Route status unknown' : 'Checking the route…'
  if (status.source === 'key_pool') {
    return `Key pool · ${status.active_keys} active`
  }
  if (status.source === 'gateway') return 'Gateway route ready'
  return 'No model route yet'
}

const STATE_COPY: Record<NexusActivityState, string> = {
  idle: 'Idle',
  listening: 'Listening',
  thinking: 'Thinking',
  speaking: 'Speaking',
}

/** Detailed mini orb docked at the bottom; opens chat from every page. */
export default function NexusDock({
  basePath = '',
  chatHome = false,
}: {
  basePath?: string
  chatHome?: boolean
}) {
  const navigate = useNavigate()
  const { status, failed } = useModelStatus()
  const activity = useSyncExternalStore(
    subscribeNexusActivity,
    getNexusActivity,
    getNexusActivity,
  )
  const live = Boolean(status && status.model_connected)
  const stateLabel = STATE_COPY[activity.state]
  const detail = activity.note ?? quickStatus(status, failed)
  const dotTone = live || activity.state !== 'idle' ? 'dot-live' : 'dot-idle'

  const openChat = () => {
    if (chatHome) {
      focusComposer()
      return
    }
    navigate(withBase('/', basePath))
  }

  return (
    <button
      aria-label={`Open chat with Nexus — ${stateLabel}. ${detail}`}
      className="nx-dock"
      data-state={activity.state}
      data-testid="nexus-mini-orb"
      onClick={openChat}
      title={`${stateLabel}. ${detail}. Open chat with Nexus.`}
      type="button"
    >
      <span aria-hidden="true" className="nx-dock-orb">
        <span className="nx-dock-halo" />
        <span className="nx-dock-ring nx-dock-ring-a" />
        <span className="nx-dock-ring nx-dock-ring-b" />
        <span className="nx-dock-ring nx-dock-ring-c" />
        <span className="nx-dock-nucleus" />
        <span className="nx-dock-particle" />
      </span>
      <span className="nx-dock-copy">
        <span className="nx-dock-top">
          <span className="nx-dock-name">NEXUS</span>
          <span className="nx-dock-state">
            <span className={`dot ${dotTone}`} />
            {stateLabel}
          </span>
        </span>
        <span className="nx-dock-detail">{detail}</span>
      </span>
      <span aria-hidden="true" className="nx-dock-go">
        <Icon name="arrow-right" size={15} />
      </span>
    </button>
  )
}
