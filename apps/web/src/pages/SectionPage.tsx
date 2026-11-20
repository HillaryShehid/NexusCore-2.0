export type SectionContent = {
  label: string
  path: string
  icon: string
  title: string
  purpose: string
  statusDetail: string
  plannedCapabilities: string[]
  cardTitle?: string
  cardDescription?: string
}

export const sections: SectionContent[] = [
  {
    label: 'Business',
    path: '/business',
    icon: '◇',
    title: 'Business workspace',
    purpose: 'A future home for prospect discovery, relationship tracking, and the business pipeline.',
    statusDetail: 'Business records and pipeline workflows are not implemented.',
    cardTitle: 'Business workspace',
    cardDescription: 'Prospects, pipeline, and follow-ups',
    plannedCapabilities: [
      'Verified prospect research and opportunity tracking',
      'Calling outcomes, follow-ups, and a succession list',
      'Partners, payments, and maintenance tracking',
    ],
  },
  {
    label: 'Builder',
    path: '/builder',
    icon: '⌘',
    title: 'Builder',
    purpose: 'A future workflow for researching a business and preparing a custom website for review.',
    statusDetail: 'Website generation, previews, testing, and deployment are not implemented.',
    cardTitle: 'Website builder',
    cardDescription: 'Research, previews, and approvals',
    plannedCapabilities: [
      'Business and brand research',
      'Custom website generation and quality checks',
      'Preview and approval before any deployment',
    ],
  },
  {
    label: 'Research',
    path: '/research',
    icon: '⌕',
    title: 'Research desk',
    purpose: 'A future workspace for gathering evidence, comparing information, and producing structured reports.',
    statusDetail: 'Research tools and external information sources are not connected.',
    cardTitle: 'Research desk',
    cardDescription: 'Evidence-led research and reports',
    plannedCapabilities: [
      'Evidence gathering with source attribution',
      'Comparisons and structured research reports',
      'Clear separation of verified facts and unknowns',
    ],
  },
  {
    label: 'Personal',
    path: '/personal',
    icon: '○',
    title: 'Personal workspace',
    purpose: 'A future private space for individual conversations, files, and personal assistance.',
    statusDetail: 'Accounts, private storage, conversations, and personal memory are not implemented.',
    plannedCapabilities: [
      'Private conversations and personal assistance',
      'Individual tasks and file organization',
      'Private memory with user-controlled access',
    ],
  },
]

function SectionPage({ section }: { section: SectionContent }) {
  return (
    <section aria-labelledby="section-title">
      <div className="page-panel rounded-[28px] border border-line px-6 py-8 sm:px-10 sm:py-10">
        <p className="text-[10px] font-semibold uppercase tracking-[0.2em] text-teal/80">
          {section.label} workspace
        </p>
        <div className="mt-4 flex flex-wrap items-start justify-between gap-4">
          <h1
            className="max-w-2xl text-3xl font-medium tracking-[-0.035em] text-white sm:text-4xl"
            id="section-title"
          >
            {section.title}
          </h1>
          <span className="page-status rounded-full border border-cyan/20 bg-cyan/[0.06] px-3 py-1.5 text-[9px] font-semibold uppercase tracking-[0.14em] text-cyan">
            UI implemented · workflows planned
          </span>
        </div>
        <p className="mt-4 max-w-2xl text-sm leading-7 text-slate-400">{section.purpose}</p>
        <div className="mt-7 flex items-start gap-3 rounded-xl border border-line bg-ink/50 px-4 py-3.5">
          <span className="mt-1 h-2 w-2 shrink-0 rounded-full bg-slate-500" />
          <div className="space-y-1 text-xs leading-relaxed text-slate-400">
            <p>
              <span className="font-medium text-slate-300">Implemented:</span> Responsive route,
              navigation, and workspace page.
            </p>
            <p>
              <span className="font-medium text-slate-300">Planned:</span> {section.statusDetail}
            </p>
          </div>
        </div>
      </div>

      <section aria-labelledby="planned-heading" className="mt-9">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <p className="text-[10px] font-semibold uppercase tracking-[0.2em] text-teal/80">
              Roadmap
            </p>
            <h2 className="mt-2 text-xl font-medium tracking-tight text-white" id="planned-heading">
              Planned capabilities
            </h2>
          </div>
          <span className="rounded-full border border-line px-2.5 py-1 text-[9px] font-medium uppercase tracking-[0.14em] text-slate-500">
            Not implemented
          </span>
        </div>
        <div className="mt-5 grid gap-3 md:grid-cols-2">
          {section.plannedCapabilities.map((capability, index) => (
            <article
              className="rounded-2xl border border-line bg-panel/55 p-5"
              key={capability}
            >
              <div className="flex items-center gap-3">
                <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-line bg-ink/70 text-xs text-cyan">
                  0{index + 1}
                </span>
                <p className="text-sm leading-relaxed text-slate-300">{capability}</p>
              </div>
            </article>
          ))}
        </div>
      </section>
    </section>
  )
}

export default SectionPage
