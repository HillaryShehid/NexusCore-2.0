import { Link } from 'react-router-dom'

function NotFoundPage() {
  return (
    <section className="not-found">
      <p className="eyebrow">Route not found</p>
      <h1 className="section-heading">This page isn’t here</h1>
      <p className="section-lede">
        The requested location does not match a NexusCore workspace.
      </p>
      <Link className="button button-primary" to="/overview">
        Return to Overview
      </Link>
    </section>
  )
}

export default NotFoundPage
