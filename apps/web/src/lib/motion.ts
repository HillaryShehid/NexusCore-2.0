import { useEffect, useState } from 'react'

type GsapCore = typeof import('gsap')
type ScrollTriggerModule = typeof import('gsap/ScrollTrigger')

let loader: Promise<{
  gsap: GsapCore['gsap']
  ScrollTrigger: ScrollTriggerModule['ScrollTrigger']
}> | null = null

/** True when the person asked the system to reduce motion. */
export function prefersReducedMotion(): boolean {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') {
    return false
  }
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

/** React state for the same query, so a change applies without a reload. */
export function useReducedMotion(): boolean {
  const [reduced, setReduced] = useState(prefersReducedMotion)

  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') {
      return
    }
    const media = window.matchMedia('(prefers-reduced-motion: reduce)')
    const update = () => setReduced(media.matches)
    update()
    media.addEventListener?.('change', update)
    return () => media.removeEventListener?.('change', update)
  }, [])

  return reduced
}

/**
 * GSAP is a separate chunk. Nothing downloads it until a page transition,
 * a chart reveal or the tour asks for it.
 */
export function loadGsap() {
  if (!loader) {
    loader = Promise.all([import('gsap'), import('gsap/ScrollTrigger')]).then(
      ([core, scrollTrigger]) => {
        core.gsap.registerPlugin(scrollTrigger.ScrollTrigger)
        return {
          gsap: core.gsap,
          ScrollTrigger: scrollTrigger.ScrollTrigger,
        }
      },
    )
  }
  return loader
}

/**
 * A short fade for a new page. Opacity only, so layout does not move.
 * The Web Animations API keeps GSAP off the first-paint path; browsers
 * without it simply show the page at full opacity.
 */
export async function animatePageIn(element: HTMLElement): Promise<void> {
  if (typeof element.animate !== 'function') return
  const animation = element.animate([{ opacity: 0.7 }, { opacity: 1 }], {
    duration: 240,
    easing: 'cubic-bezier(0.215, 0.61, 0.355, 1)',
    fill: 'backwards',
  })
  await new Promise<void>((resolve) => {
    animation.onfinish = () => resolve()
    animation.oncancel = () => resolve()
  })
}

/** A short lift and fade for the tour card when the step changes. */
export async function animateTourCard(element: HTMLElement): Promise<void> {
  const { gsap } = await loadGsap()
  await gsap.fromTo(
    element,
    { opacity: 0.55, y: 10 },
    {
      opacity: 1,
      y: 0,
      duration: 0.3,
      ease: 'power2.out',
      clearProps: 'transform,opacity',
    },
  )
}

/** Reveal a chart section once, when it first enters the viewport. */
export async function revealOnScroll(element: HTMLElement): Promise<() => void> {
  const { gsap } = await loadGsap()
  const tween = gsap.to(element, {
    autoAlpha: 1,
    y: 0,
    duration: 0.38,
    ease: 'power2.out',
    scrollTrigger: {
      trigger: element,
      start: 'top 88%',
      once: true,
    },
  })

  return () => {
    tween.scrollTrigger?.kill()
    tween.kill()
  }
}
