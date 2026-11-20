import { Link } from 'react-router-dom'

function NotFoundPage() {
  return (
    <section className="page-panel rounded-[28px] border border-line px-6 py-10 sm:px-10">
      <p className="text-[10px] font-semibold uppercase tracking-[0.2em] text-cyan">
        Route not found
      </p>
      <h1 className="mt-4 text-3xl font-medium tracking-tight text-white">This page isn’t here</h1>
      <p className="mt-3 max-w-lg text-sm leading-7 text-slate-400">
        The requested location does not match a NexusCore workspace.
      </p>
      <Link
        className="mt-7 inline-flex rounded-xl border border-teal/20 bg-teal/[0.06] px-4 py-2.5 text-xs font-medium text-teal transition hover:bg-teal/10 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal"
        to="/"
      >
        Return to Overview
      </Link>
    </section>
  )
}

export default NotFoundPage
