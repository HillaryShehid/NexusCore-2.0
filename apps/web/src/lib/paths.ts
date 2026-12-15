/** Prefix a workspace path with the active base, such as /demo. */
export function withBase(path: string, basePath = ''): string {
  if (!basePath) {
    return path
  }
  return path === '/' ? basePath : `${basePath}${path}`
}

/** True when the browser can run the View Transitions API. */
export function supportsViewTransition(): boolean {
  return typeof document !== 'undefined' && 'startViewTransition' in document
}
