import { useEffect, useState } from 'react'
import {
  ApiError,
  deleteSiteLesson,
  listSiteLessons,
  type SiteLesson,
} from '../lib/api'

type SiteLessonsListProps = {
  refreshKey?: number
}

function oneLine(value: string): string {
  return value.replace(/\s+/g, ' ').trim()
}

/**
 * Owner Lessons list in the Builder area. Each rejection shows its day, site
 * name and the owner's words on one line; tap the line for the full words and
 * the Delete button.
 */
export default function SiteLessonsList({ refreshKey = 0 }: SiteLessonsListProps) {
  const [lessons, setLessons] = useState<SiteLesson[] | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [busyId, setBusyId] = useState<number | null>(null)

  useEffect(() => {
    let active = true
    setLoading(true)
    listSiteLessons()
      .then((rows) => {
        if (!active) return
        setLessons(Array.isArray(rows) ? rows : [])
        setError(null)
      })
      .catch((caught) => {
        if (!active) return
        setError(
          caught instanceof ApiError
            ? caught.message
            : 'Lessons could not be read.',
        )
      })
      .finally(() => {
        if (active) setLoading(false)
      })
    return () => {
      active = false
    }
  }, [refreshKey])

  async function remove(lesson: SiteLesson) {
    setError(null)
    setBusyId(lesson.id)
    try {
      await deleteSiteLesson(lesson.id)
      setLessons((current) => (current ?? []).filter((item) => item.id !== lesson.id))
    } catch (caught) {
      setError(
        caught instanceof ApiError ? caught.message : 'Could not delete the lesson.',
      )
    } finally {
      setBusyId(null)
    }
  }

  return (
    <section aria-labelledby="wb-lessons-title" className="panel wb-lessons-panel">
      <div className="wb-lessons-head">
        <div className="wb-lessons-title-wrap">
          <svg
            aria-hidden="true"
            className="wb-lessons-icon"
            fill="none"
            height="18"
            stroke="currentColor"
            strokeLinecap="round"
            strokeLinejoin="round"
            strokeWidth="1.7"
            viewBox="0 0 24 24"
            width="18"
          >
            <path d="M5 4.5h9.5A2.5 2.5 0 0 1 17 7v12.5H7A2 2 0 0 1 5 17.5v-13Z" />
            <path d="M8.5 8.5h5M8.5 12h5M8.5 15.5h3" />
          </svg>
          <h2 className="panel-title" id="wb-lessons-title">
            Lessons
          </h2>
        </div>
        <span className="wb-lessons-help">Newest 3 guide the next build</span>
      </div>

      {loading && lessons === null && (
        <p className="wb-hint">Loading lessons…</p>
      )}
      {lessons && lessons.length === 0 && (
        <p className="wb-hint">
          No rejected sites yet. Rejected sites teach the next build.
        </p>
      )}
      {lessons && lessons.length > 0 && (
        <ul className="wb-lessons-list">
          {lessons.map((lesson) => {
            const line = oneLine(lesson.lesson)
            const busy = busyId === lesson.id
            return (
              <li key={lesson.id}>
                <details className="wb-lesson">
                  <summary>
                    <span className="wb-lesson-day">{lesson.day}</span>
                    <span className="wb-lesson-site">{lesson.site_name}</span>
                    <span className="wb-lesson-line">{line}</span>
                  </summary>
                  <div className="wb-lesson-detail">
                    <p>{lesson.lesson}</p>
                    <button
                      aria-label={`Delete lesson for ${lesson.site_name}`}
                      className="wb-btn wb-btn-quiet wb-btn-danger"
                      disabled={busy}
                      onClick={() => void remove(lesson)}
                      type="button"
                    >
                      {busy ? 'Deleting…' : 'Delete'}
                    </button>
                  </div>
                </details>
              </li>
            )
          })}
        </ul>
      )}
      {error && (
        <p className="wb-inline-error" role="alert">
          {error}
        </p>
      )}
    </section>
  )
}
