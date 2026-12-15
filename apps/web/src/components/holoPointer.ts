const BOOST_DECAY_PER_SECOND = 0.9

export type PointerReaction = {
  readonly target: { x: number; y: number }
  readonly boost: number
  decay(delta: number): void
  dispose(): void
}

/**
 * The original HoloCore pointer response: moving over the orb tilts the scene
 * toward the pointer, and pressing it gives the nucleus a short pulse.
 */
export function createPointerReaction(mount: HTMLElement): PointerReaction {
  const target = { x: 0, y: 0 }
  let boost = 0

  const handlePointerMove = (event: PointerEvent) => {
    const rect = mount.getBoundingClientRect()
    if (rect.width === 0 || rect.height === 0) return
    target.x = ((event.clientX - rect.left) / rect.width - 0.5) * 2
    target.y = ((event.clientY - rect.top) / rect.height - 0.5) * 2
  }
  const handlePointerLeave = () => {
    target.x = 0
    target.y = 0
  }
  const handlePointerDown = () => {
    boost = 1
  }

  mount.addEventListener('pointermove', handlePointerMove)
  mount.addEventListener('pointerleave', handlePointerLeave)
  mount.addEventListener('pointerdown', handlePointerDown)

  return {
    target,
    get boost() {
      return boost
    },
    decay(delta: number) {
      boost = Math.max(0, boost - delta * BOOST_DECAY_PER_SECOND)
    },
    dispose() {
      mount.removeEventListener('pointermove', handlePointerMove)
      mount.removeEventListener('pointerleave', handlePointerLeave)
      mount.removeEventListener('pointerdown', handlePointerDown)
    },
  }
}
