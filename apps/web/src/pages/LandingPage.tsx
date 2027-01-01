import { useRef } from 'react'
import { Link } from 'react-router-dom'
import BrandMark from '../components/BrandMark'
import ThemeToggle from '../components/ThemeToggle'
import LandingOrb from '../landing/LandingOrb'
import { useLivelySurfaces } from '../lib/lively'
import '../styles/19-landing.css'
import '../styles/48-lively-landing.css'

type Chapter = {
  id: 'chat' | 'router' | 'business' | 'websites'
  index: string
  label: string
  title: string
  body: string
  points: string[]
}

const CHAPTERS: Chapter[] = [
  {
    id: 'chat',
    index: '01',
    label: 'Chat',
    title: 'Talk to Nexus. Keep the thread.',
    body: 'Ask in plain words. Nexus remembers the conversation, keeps your reminders and saves only the facts you choose. No new tab and no lost context.',
    points: [
      'Keeps the thread and your reminders',
      'Saves only the facts you choose',
      'No new tab and no lost context',
    ],
  },
  {
    id: 'router',
    index: '02',
    label: 'NexusRoute',
    title: 'NexusRoute picks the model.',
    body: 'One request goes to the model that fits the task. NexusRoute handles key limits and failover, and shows which route answered.',
    points: [
      'Picks the model that fits the task',
      'Handles key limits and failover',
      'Shows which route answered',
    ],
  },
  {
    id: 'business',
    index: '03',
    label: 'Business',
    title: 'Calls, follow-ups and money, together.',
    body: 'Log a call, see who is due and check payments beside the records they came from. Every number is counted from your own records.',
    points: [
      'Calls and follow-ups in one list',
      'Payments beside the records they came from',
      'Every number counted from your own records',
    ],
  },
  {
    id: 'websites',
    index: '04',
    label: 'Websites',
    title: 'From a prompt to a live page.',
    body: 'Describe the site you need, keep the spec and track the sites you run. Everything sits next to the work that made it.',
    points: [
      'Describe the site you need',
      'Keep the spec next to the build',
      'Track every site you run',
    ],
  },
]

const ROUTE_ROWS = [
  { name: 'OpenRouter', state: 'Key limit', tone: '' },
  { name: 'Groq', state: 'Answered', tone: 'is-answered' },
  { name: 'Gemini', state: 'Next', tone: '' },
  { name: 'Ollama', state: 'Local', tone: '' },
]

function ChapterVisual({ id }: { id: Chapter['id'] }) {
  if (id === 'chat') {
    return (
      <div aria-hidden="true" className="nx-landing-visual nx-landing-visual-chat">
        <div className="nx-landing-visual-head">
          <span>Chat</span>
          <span className="nx-landing-visual-tag">Remembered</span>
        </div>
        <div className="nx-landing-chat-thread">
          <p className="nx-landing-bubble nx-landing-bubble-user">
            Remind me to call Sara at 4.
          </p>
          <p className="nx-landing-bubble nx-landing-bubble-bot">
            Saved. I will remind you at 16:00 and keep the thread here.
          </p>
        </div>
        <div className="nx-landing-chips">
          <span className="nx-landing-chip">Reminder · 16:00</span>
          <span className="nx-landing-chip">Memory saved</span>
          <span className="nx-landing-chip">One thread</span>
        </div>
      </div>
    )
  }

  if (id === 'router') {
    return (
      <div aria-hidden="true" className="nx-landing-visual nx-landing-visual-router">
        <div className="nx-landing-visual-head">
          <span>NexusRoute</span>
          <span className="nx-landing-visual-tag">Answered</span>
        </div>
        <div className="nx-landing-route-steps">
          <span>Request</span>
          <b>→</b>
          <span>NexusRoute</span>
          <b>→</b>
          <span>Best model</span>
        </div>
        <ul className="nx-landing-route-rows">
          {ROUTE_ROWS.map((row) => (
            <li key={row.name}>
              <BrandMark name={row.name} size={17} />
              <span className="nx-landing-route-name">{row.name}</span>
              <span className={`nx-landing-route-state ${row.tone}`.trim()}>
                {row.state}
              </span>
            </li>
          ))}
        </ul>
      </div>
    )
  }

  if (id === 'business') {
    return (
      <div aria-hidden="true" className="nx-landing-visual nx-landing-visual-business">
        <div className="nx-landing-visual-head">
          <span>Business</span>
          <span className="nx-landing-visual-tag">From your records</span>
        </div>
        <div className="nx-landing-stats">
          <div className="nx-landing-stat">
            <strong>3</strong>
            <span>Calls this week</span>
          </div>
          <div className="nx-landing-stat">
            <strong>1</strong>
            <span>Payment due</span>
          </div>
        </div>
        <ul className="nx-landing-ledger">
          <li>
            <span className="nx-landing-ledger-title">Call with Sara</span>
            <span className="nx-landing-ledger-meta">Follow-up Friday</span>
          </li>
          <li>
            <span className="nx-landing-ledger-title">Invoice #1042</span>
            <span className="nx-landing-ledger-meta is-paid">Paid</span>
          </li>
          <li>
            <span className="nx-landing-ledger-title">Invoice #1043</span>
            <span className="nx-landing-ledger-meta">Due in 5 days</span>
          </li>
        </ul>
      </div>
    )
  }

  return (
    <div aria-hidden="true" className="nx-landing-visual nx-landing-visual-websites">
      <div className="nx-landing-visual-head">
        <span>Websites</span>
        <span className="nx-landing-visual-tag">Live</span>
      </div>
      <div className="nx-landing-browser-bar">
        <span className="nx-landing-browser-dots">
          <span />
          <span />
          <span />
        </span>
        <span className="nx-landing-browser-url">your-site.example</span>
      </div>
      <div className="nx-landing-page-preview">
        <strong>Bakery landing page</strong>
        <p>Fresh bread, daily. Order before noon.</p>
        <div className="nx-landing-wire">
          <span />
          <span />
          <span />
        </div>
        <div className="nx-landing-page-blocks">
          <span />
          <span />
          <span />
        </div>
      </div>
    </div>
  )
}

export default function LandingPage() {
  const heroRef = useRef<HTMLElement>(null)
  useLivelySurfaces()

  return (
    <div className="nx-landing">
      <a className="nx-skip-link" href="#main">
        Skip to content
      </a>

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
        <ThemeToggle className="nx-landing-theme" />
      </header>

      <main className="nx-landing-main" id="main" tabIndex={-1}>
        <section className="nx-landing-hero" id="top" ref={heroRef}>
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
            <div className="nx-wake-slot" id="nx-wake-slot" />
            <ul aria-label="How NexusCore runs" className="nx-landing-facts">
              <li>Everything runs in the browser</li>
              <li>NexusRoute picks the model</li>
              <li>No install</li>
            </ul>
          </div>
          <LandingOrb heroRef={heroRef} />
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
              <article className="nx-landing-card">
                <p className="nx-landing-card-index">
                  <span>{chapter.index}</span>
                  {chapter.label}
                </p>
                <h2>{chapter.title}</h2>
                <p className="nx-landing-card-body">{chapter.body}</p>
                <ul className="nx-landing-points">
                  {chapter.points.map((point) => (
                    <li key={point}>{point}</li>
                  ))}
                </ul>
              </article>
              <ChapterVisual id={chapter.id} />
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
