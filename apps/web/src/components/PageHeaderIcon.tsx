import type { PageDef } from '../pages/destinations'
import Icon from './Icon'

/** The small muted icon above a page's eyebrow text. */
export default function PageHeaderIcon({ page }: { page: PageDef }) {
  return (
    <span aria-hidden="true" className="section-icon">
      <Icon name={page.icon} />
    </span>
  )
}
