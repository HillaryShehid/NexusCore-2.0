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
    cardTitle: 'Personal workspace',
    cardDescription: 'Private conversations and memory',
    plannedCapabilities: [
      'Private conversations and personal assistance',
      'Individual tasks and file organization',
      'Private memory with user-controlled access',
    ],
  },
]

function SectionPage({ section }: { section: SectionContent }) {
  return (
    <section aria-labelledby="section-title" className="section-page">
      <header className="section-hero">
        <span aria-hidden="true" className="section-watermark">
          {section.icon}
        </span>
        <p className="eyebrow">{section.label} workspace</p>
        <div className="section-title-row">
          <h1 className="section-heading" id="section-title">
            {section.title}
          </h1>
          <span className="status-pill">UI implemented · workflows planned</span>
        </div>
        <p className="section-lede">{section.purpose}</p>
      </header>

      <div className="state-grid">
        <article className="state-card">
          <p className="state-top">
            <span className="dot dot-live" />
            Core
          </p>
          <p className="state-text">
            <span className="state-label">Implemented:</span> Responsive route, navigation, and
            workspace page.
          </p>
        </article>
        <article className="state-card">
          <p className="state-top">
            <span className="dot dot-planned" />
            Role
          </p>
          <p className="state-text">
            <span className="state-label">Planned:</span> {section.statusDetail}
          </p>
        </article>
      </div>

      <section aria-labelledby="planned-heading" className="roadmap">
        <div className="section-head">
          <div>
            <p className="eyebrow">Roadmap</p>
            <h2 className="section-title" id="planned-heading">
              Planned capabilities
            </h2>
          </div>
          <span className="status-pill status-pill-quiet">Not implemented</span>
        </div>
        <ol className="roadmap-list">
          {section.plannedCapabilities.map((capability, index) => (
            <li key={capability}>
              <span className="roadmap-index">0{index + 1}</span>
              <p>{capability}</p>
            </li>
          ))}
        </ol>
      </section>
    </section>
  )
}

export default SectionPage
