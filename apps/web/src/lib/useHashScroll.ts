import { useEffect } from 'react'

/** Scroll to a Finder result after its page has loaded the record list. */
export function useHashScroll(ready: boolean): void {
  useEffect(() => {
    if (!ready) return
    const hash = window.location.hash
    if (!hash) return
    const id = decodeURIComponent(hash.slice(1))
    if (!id) return
    const target = document.getElementById(id)
    target?.scrollIntoView?.({ block: 'center' })
  }, [ready])
}
