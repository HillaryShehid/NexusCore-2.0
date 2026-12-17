import {
  lazy,
  Suspense,
  useCallback,
  useEffect,
  useRef,
} from 'react'
import { Link } from 'react-router-dom'
import BrandMark from '../components/BrandMark'
import { loadGsap, useReducedMotion } from '../lib/motion'
import type { NexusSceneHandle } from '../landing/nexusScene'
import '../styles/19-landing.css'

// The three.js scene is its own chunk. The landing markup and styles load
// first; three.js and the scene graph only arrive when this boundary renders.
const NexusHero = lazy(() => import('../landing/NexusHero'))

type Chapter = {
  id: 'chat' | 'router' | 'business' | 'websites'
  index: string
  label: string
  title: string
  body: string
}

const CHAPTERS: Chapter[] = [
  {
    id: 'chat',
    index: '01',
    label: 'Chat',
    title: 'Talk to Nexus. Keep the thread.',
    body: 'Ask in plain words. Nexus remembers the conversation, keeps your reminders and saves only the facts you choose. No new tab and no lost context.',
  },
  {
    id: 'router',
    index: '02',
    label: 'NexusRoute',
    title: 'NexusRoute picks the model.',
    body: 'One request goes to the model that fits the task. NexusRoute handles key limits and failover, and shows which route answered.',
  },
  {
    id: 'business',
    index: '03',
    label: 'Business',
    title: 'Calls, follow-ups and money, together.',
    body: 'Log a call, see who is due and check payments beside the records they came from. Every number is counted from your own records.',
  },
  {
    id: 'websites',
    index: '04',
    label: 'Websites',
    title: 'From a prompt to a live page.',
    body: 'Describe the site you need, keep the spec and track the sites you run. Everything sits next to the work that made it.',
  },
]

const ROUTE_PROVIDERS = ['OpenRouter', 'Groq', 'Gemini', 'Ollama']

function clamp(value: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, value))
}

/** CSS-only stand-in shown while the 3D chunk loads or when WebGL is missing. */
function HeroFallback() {
  return (
    <div
      aria-hidden="true"
      className="nx-landing-hero-fallback"
      data-hero="pending"
    >
      <span className="nx-landing-fallback-core" />
      <span className="nx-landing-fallback-ring nx-landing-fallback-ring-a" />
      <span className="nx-landing-fallback-ring nx-landing-fallback-ring-b" />
      <span className="nx-landing-fallback-bead" />
    </div>
  )
}

export default function LandingPage() {
  const rootRef = useRef<HTMLDivElement>(null)
  const heroRef = useRef<NexusSceneHandle | null>(null)
  const activeScene = useRef({ chapter: 0, progress: 0 })
  const reducedMotion = useReducedMotion()

  const applyScene = useCallback((chapter: number, progress: number) => {
    activeScene.current = { chapter, progress }
    heroRef.current?.setChapter(chapter, progress)
  }, [])

  const connectHero = useCallback((scene: NexusSceneHandle | null) => {
    heroRef.current = scene
    if (scene) {
      scene.setChapter(
        activeScene.current.chapter,
        activeScene.current.progress,
      )
    }
  }, [])

  // ScrollTrigger directs camera, lights and form. Sections stay pinned with
  // CSS sticky so no pin-spacer layout shift is needed; reduced motion skips
  // all GSAP work and shows a static hero with normally flowing sections.
  useEffect(() => {
    if (reducedMotion) return
    const root = rootRef.current
    if (!root) return
    // jsdom and a page with no scrollable content do not need ScrollTrigger.
    // This also keeps GSAP's global scroll listeners out of unrelated tests.
    if (document.documentElement.scrollHeight <= window.innerHeight + 1) return

    let cancelled = false
    const cleanups: (() => void)[] = []
    const chapters = Array.from(
      root.querySelectorAll<HTMLElement>('.nx-landing-chapter'),
    )
    const cards = Array.from(
      root.querySelectorAll<HTMLElement>('.nx-landing-reveal'),
    )

    const updateScene = () => {
      if (chapters.length === 0) return
      const center = window.innerHeight * 0.5
      let chapter = 0
      let progress = 0
      let found = false

      chapters.forEach((section, index) => {
        const rect = section.getBoundingClientRect()
        if (rect.top <= center && rect.bottom >= center) {
          found = true
          chapter = index + 1
          const scrollable = Math.max(1, rect.height - window.innerHeight)
          progress = clamp(-rect.top / scrollable, 0, 1)
        }
      })

      if (!found) {
        const first = chapters[0].getBoundingClientRect()
        const last = chapters[chapters.length - 1].getBoundingClientRect()
        if (center < first.top) {
          chapter = 0
          progress =
            clamp(
              window.scrollY / Math.max(1, window.innerHeight),
              0,
              1,
            ) * 0.2
        } else if (center > last.bottom) {
          chapter = chapters.length
          progress = 1
        }
      }

      applyScene(chapter, progress)
    }

    void loadGsap()
      .then(({ gsap, ScrollTrigger }) => {
        if (cancelled) return

        const master = ScrollTrigger.create({
          trigger: root,
          start: 'top top',
          end: 'bottom bottom',
          onUpdate: updateScene,
          onRefresh: updateScene,
        })
        cleanups.push(() => master.kill())
        updateScene()

        for (const card of cards) {
          const section = card.closest<HTMLElement>('.nx-landing-chapter')
          const tween = gsap.fromTo(
            card,
            { autoAlpha: 0, y: 30 },
            {
              autoAlpha: 1,
              y: 0,
              duration: 0.8,
              ease: 'power3.out',
              scrollTrigger: {
                trigger: section ?? card,
                start: 'top 72%',
                once: true,
              },
            },
          )
          cleanups.push(() => {
            tween.scrollTrigger?.kill()
            // A runtime reduced-motion change must not leave a card at the
            // fromTo start state (opacity 0, shifted down).
            tween.revert()
            tween.kill()
          })
        }

        ScrollTrigger.refresh()
      })
      .catch(() => undefined)

    const onResize = () => updateScene()
    window.addEventListener('resize', onResize, { passive: true })

    return () => {
      cancelled = true
      window.removeEventListener('resize', onResize)
      for (const cleanup of cleanups) cleanup()
    }
  }, [applyScene, reducedMotion])

  return (
    <div
      className="nx-landing"
      data-reduced-motion={reducedMotion ? 'true' : 'false'}
      ref={rootRef}
    >
      <a className="nx-skip-link" href="#main">
        Skip to content
      </a>
      <div aria-hidden="true" className="nx-landing-canvas">
        <Suspense fallback={<HeroFallback />}>
          <NexusHero onReady={connectHero} />
        </Suspense>
      </div>
      <div aria-hidden="true" className="nx-landing-scrim" />

      <header className="nx-landing-header">
        <Link
          aria-label="NexusCore home"
          className="nx-landing-brand brand"
          to="/"
        >
          <span aria-hidden="true" className="brand-mark">
            <span />
          </span>
          <span className="brand-text">
            <span className="brand-name">NexusCore</span>
            <span className="brand-sub">
              Intelligent Command Environment
            </span>
          </span>
        </Link>

        <nav aria-label="Landing sections" className="nx-landing-nav">
          <a href="#chat"><span>01</span>Chat</a>
          <a href="#router"><span>02</span>NexusRoute</a>
          <a href="#business"><span>03</span>Business</a>
          <a href="#websites"><span>04</span>Websites</a>
        </nav>
      </header>

      <main className="nx-landing-main" id="main" tabIndex={-1}>
        <section className="nx-landing-hero" id="top">
          <div className="nx-landing-hero-copy">
            <p className="nx-landing-eyebrow">
              <span aria-hidden="true" className="nx-landing-dot" />
              Your private AI workspace
            </p>
            <h1>
              Your work,
              <br />{' '}
              <span>in one place.</span>
            </h1>
            <div aria-hidden="true" className="nx-landing-hero-rule">
              <span>NexusCore / 2026</span>
              <span>Private operating environment</span>
            </div>
            <p className="nx-landing-lede">
              NexusCore brings chat, model routing, calls, payments and
              websites into one workspace that runs in your browser.
            </p>
            <div className="nx-landing-actions">
              <Link
                className="nx-landing-button nx-landing-button-primary"
                to="/demo"
              >
                Try the demo
                <svg
                  aria-hidden="true"
                  fill="none"
                  focusable="false"
                  height="16"
                  viewBox="0 0 24 24"
                  width="16"
                >
                  <path
                    d="M5 12h14M13 6l6 6-6 6"
                    stroke="currentColor"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    strokeWidth="1.8"
                  />
                </svg>
              </Link>
              <Link className="nx-landing-button" to="/login">
                Sign in
              </Link>
            </div>
            <ul aria-label="How NexusCore runs" className="nx-landing-facts">
              <li>Everything runs in the browser</li>
              <li>NexusRoute picks the model</li>
              <li>No install</li>
            </ul>
          </div>
          <div aria-hidden="true" className="nx-landing-index">
            <span>01 / Chat</span>
            <span>02 / NexusRoute</span>
            <span>03 / Business</span>
            <span>04 / Websites</span>
          </div>
          <p aria-hidden="true" className="nx-landing-scroll-cue">
            <span />
            Scroll to see it move
          </p>
        </section>

        {CHAPTERS.map((chapter) => (
          <section
            className="nx-landing-chapter"
            data-chapter={chapter.id}
            id={chapter.id}
            key={chapter.id}
          >
            <div className="nx-landing-chapter-stage">
              <span aria-hidden="true" className="nx-landing-chapter-ghost">
                {chapter.index}
              </span>
              <article className="nx-landing-card nx-landing-reveal">
                <p className="nx-landing-card-index">
                  <span>{chapter.index}</span>
                  {chapter.label}
                </p>
                <h2>{chapter.title}</h2>
                <p className="nx-landing-card-body">{chapter.body}</p>

                {chapter.id === 'router' && (
                  <ul
                    aria-label="Providers NexusRoute can use"
                    className="nx-landing-route-marks"
                  >
                    {ROUTE_PROVIDERS.map((provider) => (
                      <li key={provider}>
                        <BrandMark name={provider} size={17} />
                        <span>{provider}</span>
                      </li>
                    ))}
                  </ul>
                )}
              </article>
            </div>
          </section>
        ))}
      </main>

      <footer className="nx-landing-footer">
        <span aria-hidden="true" className="brand-mark">
          <span />
        </span>
        <p>
          Everything runs in the browser. NexusRoute picks the model. No
          install.
        </p>
        <p className="nx-landing-footer-meta">© 2026</p>
      </footer>
    </div>
  )
}
