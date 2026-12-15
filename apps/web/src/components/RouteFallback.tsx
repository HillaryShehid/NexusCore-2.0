/**
 * Shown inside the page frame while a lazy route chunk loads. It uses the same
 * surface, radii and spacing as a section page, and holds enough height that
 * the footer and page below do not jump when the real page arrives.
 */
export default function RouteFallback() {
  return (
    <div aria-busy="true" aria-live="polite" className="nx-route-loading" role="status">
      <span className="visually-hidden">Loading page…</span>
      <div aria-hidden="true" className="nx-route-loading-hero">
        <span className="nx-route-loading-line nx-route-loading-eyebrow" />
        <span className="nx-route-loading-line nx-route-loading-title" />
        <span className="nx-route-loading-line nx-route-loading-lede" />
        <span className="nx-route-loading-line nx-route-loading-lede nx-route-loading-lede-short" />
      </div>
      <div aria-hidden="true" className="nx-route-loading-row">
        <span className="nx-route-loading-card" />
        <span className="nx-route-loading-card" />
        <span className="nx-route-loading-card" />
        <span className="nx-route-loading-card" />
      </div>
      <div aria-hidden="true" className="nx-route-loading-panel">
        <span className="nx-route-loading-line nx-route-loading-panel-title" />
        <span className="nx-route-loading-line nx-route-loading-panel-body" />
        <span className="nx-route-loading-line nx-route-loading-panel-body" />
      </div>
    </div>
  )
}
