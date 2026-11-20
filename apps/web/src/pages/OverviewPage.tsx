import { Link } from 'react-router-dom'
import { sections } from './SectionPage'

const capabilities = sections.filter((section) => section.cardTitle)

function OverviewPage() {
  return (
    <>
      <section className="hero-panel relative overflow-hidden rounded-[28px] border border-line px-6 py-8 sm:px-10 sm:py-11 lg:px-12 lg:py-12">
        <div aria-hidden="true" className="hero-glow" />
        <div className="relative z-10 max-w-2xl">
          <div className="inline-flex items-center gap-2 rounded-full border border-teal/20 bg-teal/[0.06] px-3 py-1.5">
            <span className="h-1.5 w-1.5 rounded-full bg-teal" />
            <span className="text-[10px] font-semibold uppercase tracking-[0.18em] text-teal">
              The foundation is underway
            </span>
          </div>
          <h1 className="mt-6 max-w-xl text-[2.4rem] font-medium leading-[1.08] tracking-[-0.045em] text-white sm:text-5xl">
            One intelligence.
            <br />
            <span className="text-gradient">Many possibilities.</span>
          </h1>
          <p className="mt-5 max-w-lg text-sm leading-7 text-slate-400 sm:text-[15px]">
            A considered command center for the work ahead. NexusCore is starting with a dependable
            foundation before introducing AI and business workflows.
          </p>
          <div className="mt-8 flex flex-wrap items-center gap-3">
            <span className="inline-flex items-center gap-2 rounded-xl border border-line bg-ink/60 px-4 py-2.5 text-xs font-medium text-slate-300">
              <span className="h-1.5 w-1.5 rounded-full bg-cyan" />
              Phase 1 · Foundation
            </span>
            <span className="text-xs text-slate-500">No model provider connected</span>
          </div>
        </div>

        <div aria-hidden="true" className="neural-orb-wrap">
          <div className="neural-orb">
            <div className="orb-ring orb-ring-one" />
            <div className="orb-ring orb-ring-two" />
            <div className="orb-ring orb-ring-three" />
            <div className="orb-core" />
            <span className="orb-particle particle-one" />
            <span className="orb-particle particle-two" />
            <span className="orb-particle particle-three" />
            <span className="orb-particle particle-four" />
          </div>
        </div>
      </section>

      <section aria-labelledby="capabilities-heading" className="mt-10 sm:mt-12">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <p className="text-[10px] font-semibold uppercase tracking-[0.2em] text-teal/80">
              Built with intention
            </p>
            <h2 className="mt-2 text-xl font-medium tracking-tight text-white" id="capabilities-heading">
              A dependable core, first
            </h2>
          </div>
          <p className="text-xs text-slate-500">Capabilities shown are planned, not yet available</p>
        </div>
        <div className="mt-5 grid gap-3 md:grid-cols-3">
          {capabilities.map((capability, index) => (
            <Link
              className="capability-card group block rounded-2xl border border-line bg-panel/55 p-5 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal"
              key={capability.path}
              to={capability.path}
            >
              <article>
                <div className="flex items-center justify-between">
                  <span className="flex h-9 w-9 items-center justify-center rounded-xl border border-line bg-ink/70 text-sm text-cyan">
                    0{index + 1}
                  </span>
                  <span className="rounded-full border border-line px-2.5 py-1 text-[9px] font-medium uppercase tracking-[0.14em] text-slate-500">
                    Planned
                  </span>
                </div>
                <h3 className="mt-5 text-sm font-medium text-slate-200">{capability.cardTitle}</h3>
                <p className="mt-1.5 text-xs leading-relaxed text-slate-500">
                  {capability.cardDescription}
                </p>
              </article>
            </Link>
          ))}
        </div>
      </section>
    </>
  )
}

export default OverviewPage
