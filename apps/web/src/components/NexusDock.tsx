import { useNavigate } from 'react-router-dom'
import Icon from './Icon'
import { focusComposer } from '../lib/nexusBus'
import { useOrbState } from '../lib/orbState'
import { withBase } from '../lib/paths'
import { useModelStatus } from '../lib/useModelStatus'

/** Detailed mini orb docked at the bottom; opens chat from every page. */
export default function NexusDock({
  basePath = '',
  chatHome = false,
}: {
  basePath?: string
  chatHome?: boolean
}) {
  const navigate = useNavigate()
  const { status } = useModelStatus()
  const orb = useOrbState()
  const live = Boolean(status && status.model_connected)
  const stateLabel = orb.label
  const detail = orb.detail
  const dotTone = live || orb.state !== 'idle' ? 'dot-live' : 'dot-idle'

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
      data-state={orb.state}
      data-testid="nexus-mini-orb"
      onClick={openChat}
      title={`${stateLabel}. ${detail} Open chat with Nexus.`}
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
