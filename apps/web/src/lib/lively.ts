import { useEffect } from 'react'
import { useLiteMode } from './liteMode'
import { prefersReducedMotion } from './motion'

const REVEAL_SELECTOR =
  '.nx-tile, .nx-recent-panel, .section-hero, .panel, .nx-landing-chapter, .nx-landing-card, .auth-panel, .auth-intro'
const SPOT_SELECTOR =
  '.nx-tile, .panel, .nx-recent-panel, .section-hero, .auth-panel, .nx-landing-card, .nx-landing-visual'
const HERO_SELECTOR = '.nx-hero, .nx-landing-hero, .auth-screen'

/**
 * Small global layer for the lively pass: cards follow the pointer with a soft
 * light, hero art drifts a little with the pointer, and sections rise in as
 * they reach the viewport. Everything here is skipped in Lite mode and for
 * people who ask the system for reduced motion. It adds no layout.
 */
export function useLivelySurfaces(): void {
  const lite = useLiteMode()
  const calm = lite.effective

  useEffect(() => {
    if (typeof window === 'undefined' || typeof document === 'undefined') return
    const root = document.documentElement
    if (calm || prefersReducedMotion()) {
      root.classList.remove('nx-lively')
      return
    }

    root.classList.add('nx-lively')
    const seen = new Set<Element>()
    const revealNodes = new Set<Element>()
    let frame = 0
    let mutationFrame = 0
    let pointerEvent: PointerEvent | null = null

    // ---- pointer light + gentle hero parallax --------------------------------
    const applyPointer = () => {
      frame = 0
      const event = pointerEvent
      pointerEvent = null
      if (!event) return
      const target = event.target instanceof Element ? event.target : null
      if (!target) return

      const spot = target.closest(SPOT_SELECTOR)
      if (spot instanceof HTMLElement) {
        const rect = spot.getBoundingClientRect()
        if (rect.width > 0 && rect.height > 0) {
          spot.style.setProperty('--mx', `${(((event.clientX - rect.left) / rect.width) * 100).toFixed(1)}%`)
          spot.style.setProperty('--my', `${(((event.clientY - rect.top) / rect.height) * 100).toFixed(1)}%`)
        }
      }

      const hero = target.closest(HERO_SELECTOR)
      if (hero instanceof HTMLElement) {
        const rect = hero.getBoundingClientRect()
        if (rect.width > 0 && rect.height > 0) {
          const px = ((event.clientX - rect.left) / rect.width - 0.5) * 2
          const py = ((event.clientY - rect.top) / rect.height - 0.5) * 2
          hero.style.setProperty('--nx-px', Math.max(-1, Math.min(1, px)).toFixed(3))
          hero.style.setProperty('--nx-py', Math.max(-1, Math.min(1, py)).toFixed(3))
        }
      }
    }

    const onPointerMove = (event: PointerEvent) => {
      if (event.pointerType === 'touch') return
      pointerEvent = event
      if (!frame) frame = window.requestAnimationFrame(applyPointer)
    }

    const onPointerLeave = () => {
      document.querySelectorAll<HTMLElement>(HERO_SELECTOR).forEach((node) => {
        node.style.removeProperty('--nx-px')
        node.style.removeProperty('--nx-py')
      })
    }

    window.addEventListener('pointermove', onPointerMove, { passive: true })
    document.documentElement.addEventListener('pointerleave', onPointerLeave)

    // ---- section entrances ---------------------------------------------------
    const reveal = (node: Element) => {
      node.classList.add('nx-reveal')
      const parent = node.parentElement
      if (parent && node instanceof HTMLElement) {
        const siblings = Array.from(parent.children).filter((child) =>
          child.matches(REVEAL_SELECTOR),
        )
        const index = Math.max(0, siblings.indexOf(node))
        node.style.setProperty('--nx-delay', `${(index % 6) * 55}ms`)
      }
      revealNodes.add(node)
    }

    const observer =
      typeof IntersectionObserver === 'function'
        ? new IntersectionObserver(
            (entries) => {
              for (const entry of entries) {
                if (!entry.isIntersecting) continue
                entry.target.classList.add('is-revealed')
                observer?.unobserve(entry.target)
              }
            },
            { threshold: 0.06, rootMargin: '0px 0px -6% 0px' },
          )
        : null

    const register = (node: Element) => {
      if (seen.has(node)) return
      seen.add(node)
      if (!node.matches(REVEAL_SELECTOR)) return
      if (!observer) {
        node.classList.add('nx-reveal', 'is-revealed')
        revealNodes.add(node)
        return
      }
      reveal(node)
      observer.observe(node)
    }

    const scan = (scope: ParentNode) => {
      if (scope instanceof Element) register(scope)
      scope.querySelectorAll(REVEAL_SELECTOR).forEach(register)
    }

    scan(document)

    const mutationObserver =
      typeof MutationObserver === 'function'
        ? new MutationObserver((mutations) => {
            if (mutationFrame) return
            mutationFrame = window.requestAnimationFrame(() => {
              mutationFrame = 0
              for (const mutation of mutations) {
                mutation.addedNodes.forEach((node) => {
                  if (node instanceof Element) scan(node)
                })
              }
            })
          })
        : null
    mutationObserver?.observe(document.body, { childList: true, subtree: true })

    return () => {
      if (frame) window.cancelAnimationFrame(frame)
      if (mutationFrame) window.cancelAnimationFrame(mutationFrame)
      window.removeEventListener('pointermove', onPointerMove)
      document.documentElement.removeEventListener('pointerleave', onPointerLeave)
      observer?.disconnect()
      mutationObserver?.disconnect()
      root.classList.remove('nx-lively')
      revealNodes.forEach((node) => {
        node.classList.remove('nx-reveal', 'is-revealed')
        if (node instanceof HTMLElement) node.style.removeProperty('--nx-delay')
      })
      document.querySelectorAll<HTMLElement>(SPOT_SELECTOR).forEach((node) => {
        node.style.removeProperty('--mx')
        node.style.removeProperty('--my')
      })
    }
  }, [calm])
}
