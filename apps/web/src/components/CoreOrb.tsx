import type { OrbState } from '../lib/orbState'

function CoreOrb({
  className = '',
  state = 'idle',
}: {
  className?: string
  state?: OrbState
}) {
  return (
    <div
      aria-hidden="true"
      className={`core-orb ${className}`.trim()}
      data-state={state}
    >
      <div className="core-orb-body">
        <span className="core-orb-ring core-orb-ring-a" />
        <span className="core-orb-ring core-orb-ring-b" />
        <span className="core-orb-ring core-orb-ring-c" />
        <span className="core-orb-halo" />
        <span className="core-orb-nucleus" />
        <span className="core-orb-particle core-orb-particle-a" />
        <span className="core-orb-particle core-orb-particle-b" />
        <span className="core-orb-particle core-orb-particle-c" />
      </div>
    </div>
  )
}

export default CoreOrb
