import { describe, expect, it, vi } from 'vitest'
import { createPointerReaction } from './holoPointer'

function pointerEvent(type: string, init: MouseEventInit): Event {
  return typeof PointerEvent === 'function'
    ? new PointerEvent(type, init)
    : new MouseEvent(type, init)
}

describe('original HoloCore pointer reaction', () => {
  it('tilts toward pointer movement, resets on leave, and pulses on press', () => {
    const mount = document.createElement('div')
    vi.spyOn(mount, 'getBoundingClientRect').mockReturnValue({
      x: 10,
      y: 20,
      left: 10,
      top: 20,
      right: 210,
      bottom: 120,
      width: 200,
      height: 100,
      toJSON: () => ({}),
    })
    const reaction = createPointerReaction(mount)

    mount.dispatchEvent(
      pointerEvent('pointermove', { clientX: 160, clientY: 45, bubbles: true }),
    )
    expect(reaction.target.x).toBeCloseTo(0.5)
    expect(reaction.target.y).toBeCloseTo(-0.5)

    mount.dispatchEvent(pointerEvent('pointerleave', { bubbles: true }))
    expect(reaction.target).toEqual({ x: 0, y: 0 })

    mount.dispatchEvent(pointerEvent('pointerdown', { bubbles: true }))
    expect(reaction.boost).toBe(1)
    reaction.decay(0.5)
    expect(reaction.boost).toBeCloseTo(0.55)
    reaction.decay(2)
    expect(reaction.boost).toBe(0)

    reaction.dispose()
    mount.dispatchEvent(
      pointerEvent('pointermove', { clientX: 160, clientY: 45, bubbles: true }),
    )
    expect(reaction.target).toEqual({ x: 0, y: 0 })
  })
})
