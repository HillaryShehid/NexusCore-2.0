import { useEffect, useRef, useState } from 'react'
import { useReducedMotion } from '../lib/motion'
import { createNexusScene, type NexusSceneHandle } from './nexusScene'

type Props = {
  /** Lets the landing page direct the scene with scroll progress. */
  onReady?: (scene: NexusSceneHandle | null) => void
}

function FallbackCore() {
  return (
    <>
      <span className="nx-landing-fallback-core" />
      <span className="nx-landing-fallback-ring nx-landing-fallback-ring-a" />
      <span className="nx-landing-fallback-ring nx-landing-fallback-ring-b" />
      <span className="nx-landing-fallback-bead" />
    </>
  )
}

/**
 * The lazy 3D chunk. It keeps the CSS core on screen until the first frame is
 * ready, draws a still studio-lit hero when the visitor asks for reduced
 * motion, and otherwise starts the live loop. If WebGL is missing, the CSS
 * core stays without errors.
 */
export default function NexusHero({ onReady }: Props) {
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const reducedMotion = useReducedMotion()
  const [ready, setReady] = useState(false)
  const [unavailable, setUnavailable] = useState(false)

  useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas) return

    let cancelled = false
    let attached = false
    let scene: NexusSceneHandle | null = null
    setReady(false)
    setUnavailable(false)

    // Let the copy paint first. WebGL setup and PMREM studio capture are a
    // single main-thread step; waiting one animation frame plus a task puts
    // it after the first paint, so the headline and buttons stay responsive
    // while the CSS core stands in.
    let timer = 0
    let frame = 0
    const init = () => {
      if (cancelled) return
      scene = createNexusScene(canvas, { reducedMotion })
      if (!scene) {
        setUnavailable(true)
        return
      }
      attached = true
      onReady?.(scene)
      if (reducedMotion) {
        scene.renderStatic()
      } else {
        scene.start()
      }
      setReady(true)
    }
    if (reducedMotion) {
      // A static hero needs no animation frame at all.
      timer = window.setTimeout(init, 32)
    } else if (typeof window.requestAnimationFrame === 'function') {
      frame = window.requestAnimationFrame(() => {
        timer = window.setTimeout(init, 0)
      })
    } else {
      timer = window.setTimeout(init, 32)
    }

    return () => {
      cancelled = true
      if (frame) window.cancelAnimationFrame(frame)
      window.clearTimeout(timer)
      if (attached) onReady?.(null)
      scene?.dispose()
    }
  }, [onReady, reducedMotion])

  if (unavailable) {
    return (
      <div
        aria-hidden="true"
        className="nx-landing-hero-fallback"
        data-hero="static"
      >
        <FallbackCore />
      </div>
    )
  }

  return (
    <>
      <canvas
        aria-hidden="true"
        className="nx-landing-hero-canvas"
        data-hero={reducedMotion ? 'static' : 'live'}
        data-ready={ready ? 'true' : 'false'}
        ref={canvasRef}
      />
      {!ready && (
        <div
          aria-hidden="true"
          className="nx-landing-hero-fallback"
          data-hero="pending"
        >
          <FallbackCore />
        </div>
      )}
    </>
  )
}
