import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react'
import { createPortal } from 'react-dom'
import { useLocation, useNavigate } from 'react-router-dom'
import { listConversations, saveTourProgress, type TourStatus } from '../lib/api'
import { useAuth } from '../lib/auth'
import { animateTourCard, prefersReducedMotion } from '../lib/motion'

/**
 * The guided tour runs over the real app. Each step points at a stable
 * `data-tour` attribute, moves to its page, and dims the rest of the screen.
 * If the target is missing (a phone hides the rail, for example), the card
 * moves to the middle and the tour keeps going.
 */

export type TourStep = {
  page: string
  target?: string
  title: string
  body: (isAdmin: boolean) => string
}

export const TOUR_STEPS: TourStep[] = [
  {
    page: '/',
    target: '[data-tour="rail"]',
    title: 'Everything lives here',
    body: () =>
      'Chat is home now. The slim icon rail opens on hover and the one top bar jumps anywhere. On a phone the bottom tabs hold your five everyday pages, and More holds the rest.',
  },
  {
    page: '/',
    target: '[data-tour="chat-composer"]',
    title: 'Talk to Nexus',
    body: () =>
      'The chat box sits at the centre of the screen. Type, speak, or drop in a picture. It remembers what you tell it.',
  },
  {
    page: '/',
    target: '[data-tour="reminders"]',
    title: 'It rings your phone',
    body: () =>
      'Say “remind me at six.” Then open Reminders in the chat header. Your phone rings like a call, not a quiet ping.',
  },
  {
    page: '/router',
    target: '[data-tour="router-add-key"]',
    title: 'Bring your own brain',
    body: () =>
      'Add a free provider key or a custom gateway. When one key runs out, Nexus moves to the next.',
  },
  {
    page: '/messages',
    target: '[data-tour="messages"]',
    title: 'Two kinds of talking',
    body: () =>
      'Messages is one person. Team Chat is the shared room. Invite by email, and unread counts keep everyone honest.',
  },
  {
    page: '/leaderboard',
    target: '[data-tour="leaderboard"]',
    title: 'Real numbers',
    body: () =>
      'Chats, messages and reminders, counted from the database. Yes, it counts you. Yes, your friends can win.',
  },
  {
    page: '/settings',
    target: '[data-tour="settings"]',
    title: 'Your name, your rules',
    body: (isAdmin) =>
      isAdmin
        ? 'Change your name and Nexus personality here. Owner view reads every account and chat, and stays read only.'
        : 'Change your name and Nexus personality here. The links below point to keys, reminders and the rest.',
  },
  {
    page: '/help',
    target: '[data-tour="help"]',
    title: 'No fake features',
    body: () =>
      'Help shows what works and what does not. If it is not ready, it is not on the screen. That is the rule.',
  },
]

type TourContextValue = {
  startTour: () => void
}

const TourContext = createContext<TourContextValue | null>(null)

export function useTour(): TourContextValue {
  const value = useContext(TourContext)
  if (!value) {
    throw new Error('useTour must be used inside TourProvider.')
  }
  return value
}

type Mode = 'idle' | 'welcome' | 'step'

function visibleTarget(selector?: string): HTMLElement | null {
  if (!selector) {
    return null
  }
  const nodes = Array.from(document.querySelectorAll<HTMLElement>(selector))
  return nodes.find((node) => node.getClientRects().length > 0) ?? null
}

function clamp(value: number, low: number, high: number): number {
  return Math.min(Math.max(value, low), Math.max(low, high))
}

function cardPlacement(rect: DOMRect | null) {
  const width = Math.min(340, window.innerWidth - 24)
  if (window.innerWidth < 640) {
    if (!rect) {
      return {
        left: 12,
        width: window.innerWidth - 24,
        top: window.innerHeight / 2,
        transform: 'translateY(-50%)',
      }
    }
    // On a phone the card sits at the bottom, clear of the highlighted control.
    return {
      left: 12,
      width: window.innerWidth - 24,
      top: window.innerHeight - 16,
      transform: 'translateY(-100%)',
    }
  }
  if (!rect) {
    return {
      left: window.innerWidth / 2 - width / 2,
      width,
      top: window.innerHeight / 2,
      transform: 'translateY(-50%)',
    }
  }
  const estimatedHeight = 240
  const roomBelow = window.innerHeight - rect.bottom - 14
  const roomAbove = rect.top - 14
  const roomRight = window.innerWidth - rect.right - 16 - 12
  const roomLeft = rect.left - 16 - 12

  // A tall target (the rail, a whole form) gets no room above or below, so
  // the card sits beside it and stays clear of the spotlight.
  if (rect.height > window.innerHeight * 0.45 || (roomBelow < estimatedHeight && roomAbove < estimatedHeight)) {
    const left =
      roomRight >= width
        ? rect.right + 16
        : roomLeft >= width
          ? rect.left - width - 16
          : clamp(
              rect.left + rect.width / 2 - width / 2,
              12,
              window.innerWidth - width - 12,
            )
    const top = clamp(rect.top + 24, 12, window.innerHeight - estimatedHeight - 12)
    return { left, width, top, transform: 'none' }
  }

  const left = clamp(
    rect.left + rect.width / 2 - width / 2,
    12,
    window.innerWidth - width - 12,
  )
  const top =
    roomBelow >= estimatedHeight
      ? rect.bottom + 14
      : Math.max(12, rect.top - estimatedHeight - 14)
  return { left, width, top, transform: 'none' }
}

const PRIMARY_BUTTON =
  'rounded-xl border border-teal/25 bg-teal/15 px-4 py-2 text-xs font-medium text-teal transition hover:bg-teal/20'
const SECONDARY_BUTTON =
  'rounded-xl border border-line bg-ink/60 px-4 py-2 text-xs font-medium text-slate-300 transition hover:border-teal/25 disabled:opacity-40'

export function TourProvider({
  children,
  basePath = '',
}: {
  children: ReactNode
  basePath?: string
}) {
  const { session } = useAuth()
  const navigate = useNavigate()
  const { pathname } = useLocation()
  const [mode, setMode] = useState<Mode>('idle')
  const [step, setStep] = useState(1)
  const [rect, setRect] = useState<DOMRect | null>(null)
  const [viewportTick, setViewportTick] = useState(0)
  const cardRef = useRef<HTMLDivElement>(null)
  const cardInnerRef = useRef<HTMLDivElement>(null)
  const returnFocusRef = useRef<HTMLElement | null>(null)
  const autoStartedForRef = useRef<string | null>(null)

  const user = session.user
  const isAdmin = Boolean(user?.is_admin)
  const currentStep = TOUR_STEPS[clamp(step, 1, TOUR_STEPS.length) - 1]

  const rememberFocus = useCallback(() => {
    if (document.activeElement instanceof HTMLElement) {
      returnFocusRef.current = document.activeElement
    }
  }, [])

  const save = useCallback(
    (status: TourStatus, nextStep: number) => {
      // The tour keeps working when the account save fails.
      void saveTourProgress(status, nextStep).catch(() => undefined)
    },
    [],
  )

  const startTour = useCallback(() => {
    // From the welcome card, the remembered element is the page behind it.
    // The card's own Start button disappears when the tour ends.
    if (mode === 'idle') {
      rememberFocus()
    }
    setStep(1)
    setMode('step')
    save('in_progress', 1)
  }, [mode, rememberFocus, save])

  const openWelcome = useCallback(() => {
    rememberFocus()
    setMode('welcome')
  }, [rememberFocus])

  const endTour = useCallback(
    (nextStep: number) => {
      setMode('idle')
      save('done', clamp(nextStep, 1, TOUR_STEPS.length))
    },
    [save],
  )

  const next = useCallback(() => {
    if (mode === 'welcome') {
      setStep(1)
      setMode('step')
      save('in_progress', 1)
      return
    }
    if (step >= TOUR_STEPS.length) {
      endTour(TOUR_STEPS.length)
      return
    }
    const nextStep = step + 1
    setStep(nextStep)
    save('in_progress', nextStep)
  }, [endTour, mode, save, step])

  const back = useCallback(() => {
    if (mode === 'welcome' || step <= 1) {
      return
    }
    const nextStep = step - 1
    setStep(nextStep)
    save('in_progress', nextStep)
  }, [mode, save, step])

  const skip = useCallback(() => {
    endTour(step)
  }, [endTour, step])

  // A new account gets the welcome card once. An unfinished tour resumes at
  // its saved step. A done tour never comes back on its own.
  useEffect(() => {
    if (!user || autoStartedForRef.current === user.id) {
      return
    }
    const status = user.tour_status ?? 'not_started'
    if (status === 'in_progress') {
      autoStartedForRef.current = user.id
      rememberFocus()
      setStep(clamp(user.tour_step ?? 1, 1, TOUR_STEPS.length))
      setMode('step')
      return
    }
    if (status === 'done') {
      autoStartedForRef.current = user.id
      return
    }
    // Do not set the guard before the async answer: StrictMode runs this
    // effect twice in development, and the first run is cancelled.
    let cancelled = false
    listConversations()
      .then((rows) => {
        if (cancelled) {
          return
        }
        autoStartedForRef.current = user.id
        if (rows.length === 0) {
          openWelcome()
        }
      })
      .catch(() => {
        if (!cancelled) {
          autoStartedForRef.current = user.id
        }
      })
    return () => {
      cancelled = true
    }
  }, [openWelcome, rememberFocus, user])

  // Move to the page the step lives on, then find and measure its target.
  useEffect(() => {
    if (mode !== 'step') {
      setRect(null)
      return
    }
    // A step change must not keep the previous step's spotlight visible.
    setRect(null)
    const targetPath = basePath
      ? currentStep.page === '/'
        ? basePath
        : `${basePath}${currentStep.page}`
      : currentStep.page
    if (pathname !== targetPath) {
      // Replace the history entry: Back should leave the tour, not walk
      // through every stop again.
      navigate(targetPath, { replace: true })
      return
    }
    let cancelled = false
    let attempts = 0
    let timer = 0
    const measure = () => {
      if (cancelled) {
        return
      }
      const node = visibleTarget(currentStep.target)
      if (node) {
        node.scrollIntoView?.({ block: 'center', inline: 'nearest' })
        setRect(node.getBoundingClientRect())
        timer = window.setTimeout(() => {
          if (!cancelled) {
            setRect(node.getBoundingClientRect())
          }
        }, 80)
        return
      }
      attempts += 1
      if (attempts < 24) {
        timer = window.setTimeout(measure, 60)
      } else {
        // The layout does not show this control. Center the card, no spotlight.
        setRect(null)
      }
    }
    measure()

    const onViewport = () => {
      setViewportTick((tick) => tick + 1)
      const node = visibleTarget(currentStep.target)
      setRect(node ? node.getBoundingClientRect() : null)
    }
    window.addEventListener('resize', onViewport)
    window.addEventListener('scroll', onViewport, true)
    return () => {
      cancelled = true
      window.clearTimeout(timer)
      window.removeEventListener('resize', onViewport)
      window.removeEventListener('scroll', onViewport, true)
    }
  }, [basePath, currentStep, mode, navigate, pathname])

  // Keep the card usable while the tour is open, then put focus back.
  useEffect(() => {
    if (mode === 'idle') {
      const previous = returnFocusRef.current
      returnFocusRef.current = null
      if (previous?.isConnected) {
        previous.focus()
        return
      }
      // The tour moved to another page, so the trigger is gone. Put focus on
      // the current page heading instead of dropping it on the body.
      const heading = document.querySelector<HTMLElement>('main h1')
      if (heading) {
        heading.tabIndex = -1
        heading.focus()
        heading.addEventListener(
          'blur',
          () => heading.removeAttribute('tabindex'),
          { once: true },
        )
      }
      return
    }
    cardRef.current?.focus()
  }, [mode, step])

  // Move the card with GSAP when the step changes. Reduced motion keeps the
  // card still; the step still changes at once.
  useLayoutEffect(() => {
    // Animate an inner wrapper. The outer card carries the placement
    // transform (translateY(-50%) or -100%), so GSAP must not clear it.
    const card = cardInnerRef.current
    if (!card || mode === 'idle' || prefersReducedMotion()) {
      return
    }
    void animateTourCard(card).catch(() => undefined)
  }, [mode, step])

  useEffect(() => {
    if (mode === 'idle') {
      return
    }
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault()
        skip()
        return
      }
      if (event.key === 'ArrowRight') {
        event.preventDefault()
        next()
        return
      }
      if (event.key === 'ArrowLeft') {
        event.preventDefault()
        back()
        return
      }
      const target =
        event.target instanceof HTMLElement ? event.target : null
      const onControl = target?.closest('button, a, input, select, textarea')
      if (event.key === 'Enter' && !onControl) {
        event.preventDefault()
        next()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [back, mode, next, skip])

  const value = useMemo(() => ({ startTour }), [startTour])
  const placement = cardPlacement(rect)
  void viewportTick

  const panel = (
    <div className="pointer-events-none fixed inset-0 z-[70]" aria-live="polite">
      {rect ? (
        <div
          aria-hidden="true"
          className="pointer-events-none fixed rounded-xl border border-teal/70 shadow-[0_0_0_9999px_rgba(6,9,11,0.76)] transition-[top,left,width,height] duration-200 motion-reduce:transition-none"
          style={{
            top: rect.top - 7,
            left: rect.left - 7,
            width: rect.width + 14,
            height: rect.height + 14,
          }}
        />
      ) : (
        <div className="pointer-events-none fixed inset-0 bg-ink/75" aria-hidden="true" />
      )}

      <div
        aria-labelledby="tour-title"
        aria-modal="false"
        className="pointer-events-auto fixed rounded-2xl border border-line bg-card px-5 py-4 shadow-2xl outline-none"
        ref={cardRef}
        role="dialog"
        style={placement}
        tabIndex={-1}
      >
        <div ref={cardInnerRef}>
        {mode === 'welcome' ? (
          <>
            <p className="text-[10px] font-semibold uppercase tracking-[0.16em] text-teal/80">
              Nexus / quick tour
            </p>
            <h2 className="mt-2 text-sm font-medium text-slate-100" id="tour-title">
              Welcome to Nexus.
            </h2>
            <p className="mt-1 text-xs leading-relaxed text-slate-400">
              I can show you around the real screens in {TOUR_STEPS.length} quick
              stops. It takes less than a minute.
            </p>
            <div className="mt-4 flex flex-wrap items-center gap-2">
              <button className={PRIMARY_BUTTON} onClick={startTour} type="button">
                Start tour
              </button>
              <button
                className={SECONDARY_BUTTON}
                onClick={() => endTour(step)}
                type="button"
              >
                Not now
              </button>
            </div>
          </>
        ) : (
          <>
            <p className="text-[10px] font-semibold uppercase tracking-[0.16em] text-teal/80">
              Step {step} of {TOUR_STEPS.length}
            </p>
            <h2 className="mt-2 text-sm font-medium text-slate-100" id="tour-title">
              {currentStep.title}
            </h2>
            <p className="mt-1 text-xs leading-relaxed text-slate-400">
              {currentStep.body(isAdmin)}
            </p>
            <div className="mt-4 flex flex-wrap items-center gap-2">
              <button
                className={SECONDARY_BUTTON}
                disabled={step <= 1}
                onClick={back}
                type="button"
              >
                Back
              </button>
              <button className={PRIMARY_BUTTON} onClick={next} type="button">
                {step >= TOUR_STEPS.length ? 'Finish' : 'Next'}
              </button>
              <button
                className="ml-auto rounded-lg px-2 py-1 text-[11px] text-slate-500 underline decoration-slate-600 underline-offset-2 transition hover:text-slate-300"
                onClick={skip}
                type="button"
              >
                Skip tour
              </button>
            </div>
          </>
        )}
        </div>
      </div>
    </div>
  )

  return (
    <TourContext.Provider value={value}>
      {children}
      {mode !== 'idle' ? createPortal(panel, document.body) : null}
    </TourContext.Provider>
  )
}
