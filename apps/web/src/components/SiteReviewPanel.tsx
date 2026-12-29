import { useEffect, useState } from 'react'
import CostGuardPrompt from './CostGuardPrompt'
import {
  ApiError,
  approveSiteReview,
  getSiteReview,
  rejectSiteReview,
  type BuiltSite,
  type SiteRejectResult,
  type SiteReview,
} from '../lib/api'

type SiteReviewPanelProps = {
  site: BuiltSite
  owner: boolean
  onApproved?: (site: BuiltSite) => void
  onRejected?: (result: SiteRejectResult) => void
}

function errorText(caught: unknown, fallback: string): string {
  return caught instanceof ApiError ? caught.message : fallback
}

/**
 * The owner review step for a built site: site name, customer, live preview
 * link, the live 3D guide result, and owner-only Approve and Reject buttons.
 * Approve publishes the site. Reject opens a short box with the missing guide
 * items as starting text and saves the owner's words as a lesson.
 */
export default function SiteReviewPanel({
  site,
  owner,
  onApproved,
  onRejected,
}: SiteReviewPanelProps) {
  const [review, setReview] = useState<SiteReview | null>(null)
  const [loading, setLoading] = useState(owner && site.status === 'ready')
  const [error, setError] = useState<string | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [busy, setBusy] = useState<'approve' | 'reject' | null>(null)
  const [rejecting, setRejecting] = useState(false)
  const [lessonText, setLessonText] = useState('')
  const [costMessage, setCostMessage] = useState<string | null>(null)
  const [previewUrl, setPreviewUrl] = useState('')

  useEffect(() => {
    if (typeof URL === 'undefined' || typeof URL.createObjectURL !== 'function') {
      setPreviewUrl('')
      return
    }
    const blob = new Blob([site.html], { type: 'text/html' })
    const url = URL.createObjectURL(blob)
    setPreviewUrl(url)
    return () => {
      if (typeof URL.revokeObjectURL === 'function') URL.revokeObjectURL(url)
    }
  }, [site.html])

  useEffect(() => {
    if (!owner || site.status !== 'ready') {
      setReview(null)
      setLoading(false)
      return
    }
    let active = true
    setLoading(true)
    getSiteReview(site.id)
      .then((next) => {
        if (!active) return
        setReview(next)
        setError(null)
      })
      .catch((caught) => {
        if (!active) return
        setError(errorText(caught, 'The review step could not be read.'))
      })
      .finally(() => {
        if (active) setLoading(false)
      })
    return () => {
      active = false
    }
  }, [owner, site.id, site.status, site.updated_at, site.owner_approved])

  async function approve(approveCost: boolean = false) {
    setBusy('approve')
    setActionError(null)
    setNotice(null)
    setCostMessage(null)
    try {
      const updated = await approveSiteReview(site.id, approveCost)
      setReview((current) =>
        current
          ? {
              ...current,
              owner_approved: true,
              owner_approved_at: updated.owner_approved_at ?? current.owner_approved_at,
              published: updated.published,
              publish_status: updated.publish_status ?? current.publish_status,
            }
          : current,
      )
      setNotice(updated.published ? 'Approved and published.' : 'Approved.')
      onApproved?.(updated)
    } catch (caught) {
      if (
        !approveCost &&
        caught instanceof ApiError &&
        caught.code === 'cost_guard'
      ) {
        setCostMessage(caught.message)
        return
      }
      setActionError(errorText(caught, 'Could not approve this site.'))
      if (owner) {
        try {
          setReview(await getSiteReview(site.id))
        } catch {
          // Keep the current review on screen; the action error is enough.
        }
      }
    } finally {
      setBusy(null)
    }
  }

  function openReject() {
    setActionError(null)
    setNotice(null)
    setLessonText((review?.guide_missing ?? []).join('\n'))
    setRejecting(true)
  }

  async function reject() {
    const cleaned = lessonText.trim()
    if (!cleaned) {
      setActionError('Write what was wrong before rejecting the site.')
      return
    }
    setBusy('reject')
    setActionError(null)
    setNotice(null)
    try {
      const result = await rejectSiteReview(site.id, cleaned)
      setReview((current) =>
        current
          ? { ...current, owner_approved: false, owner_approved_at: null }
          : current,
      )
      setRejecting(false)
      setLessonText('')
      setNotice('Rejected. Lesson saved.')
      onRejected?.(result)
    } catch (caught) {
      setActionError(errorText(caught, 'Could not save the rejection.'))
    } finally {
      setBusy(null)
    }
  }

  const approved = Boolean(review?.owner_approved ?? site.owner_approved)
  const published = Boolean(review?.published ?? site.published)
  const canApprove = owner && site.status === 'ready' && !published
  const canReject = owner && site.status === 'ready' && !published

  return (
    <section aria-labelledby="wb-review-step-title" className="wb-review-step">
      <div className="wb-review-step-head">
        <div className="wb-review-step-title-wrap">
          <svg
            aria-hidden="true"
            className="wb-review-step-icon"
            fill="none"
            height="18"
            stroke="currentColor"
            strokeLinecap="round"
            strokeLinejoin="round"
            strokeWidth="1.7"
            viewBox="0 0 24 24"
            width="18"
          >
            <path d="M12 3 4.5 6v5.2c0 4.5 3 8.4 7.5 9.8 4.5-1.4 7.5-5.3 7.5-9.8V6L12 3Z" />
            <path d="m8.8 12.2 2.2 2.2 4.2-4.5" />
          </svg>
          <h3 id="wb-review-step-title">Owner review</h3>
        </div>
        <span className={`wb-review-pill${published ? ' is-live' : approved ? ' is-approved' : ''}`}>
          {published ? 'Published' : approved ? 'Approved' : 'Waiting for your OK'}
        </span>
      </div>

      {!owner ? (
        <p className="wb-waiting" role="status">
          Waiting for your OK. The owner reviews every site before it can publish.
        </p>
      ) : (
        <>
          <dl className="wb-review-facts">
            <div>
              <dt>Site</dt>
              <dd>{review?.title ?? site.title}</dd>
            </div>
            <div>
              <dt>Customer</dt>
              <dd>{loading ? 'Checking…' : review?.customer ?? 'No customer linked'}</dd>
            </div>
            <div>
              <dt>Live preview</dt>
              <dd>
                {previewUrl ? (
                  <a href={previewUrl} rel="noreferrer" target="_blank">
                    Open live preview
                  </a>
                ) : (
                  'Preview is above'
                )}
              </dd>
            </div>
            <div>
              <dt>Live 3D guide check</dt>
              <dd>
                {loading && <span>Checking the guide…</span>}
                {!loading && review && review.guide_applicable === false && (
                  <span>Not needed for apps.</span>
                )}
                {!loading && review && review.guide_applicable !== false && review.guide_passed && (
                  <span className="wb-guide-pass">Pass</span>
                )}
                {!loading && review && review.guide_applicable !== false && !review.guide_passed && (
                  <div className="wb-guide-missing">
                    <span>
                      Missing {review.guide_missing.length} item
                      {review.guide_missing.length === 1 ? '' : 's'}:
                    </span>
                    <ul>
                      {review.guide_missing.map((item) => (
                        <li key={item}>{item}</li>
                      ))}
                    </ul>
                  </div>
                )}
                {!loading && !review && error && <span>{error}</span>}
              </dd>
            </div>
            <div>
              <dt>Design taste check</dt>
              <dd>
                {loading && <span>Checking design taste…</span>}
                {!loading && !review?.design_taste && <span>Not checked yet.</span>}
                {!loading && review?.design_taste && (
                  <p className="wb-hint">Rule file: docs/DESIGN_TASTE.md</p>
                )}
                {!loading && review?.design_taste && review.design_taste.passed !== false && (
                  <span className="wb-guide-pass">Clean</span>
                )}
                {!loading && review?.design_taste && review.design_taste.passed === false && (
                  <div className="wb-guide-missing">
                    <span>
                      Needs work: {review.design_taste.violations?.length ?? 0} violation
                      {(review.design_taste.violations?.length ?? 0) === 1 ? '' : 's'}:
                    </span>
                    <ul>
                      {(review.design_taste.violations ?? []).map((violation, index) => (
                        <li key={`${violation.rule}-${index}`}>
                          {violation.rule} at {violation.location}: {violation.message}
                        </li>
                      ))}
                    </ul>
                    {review.design_taste.browser_available === false && (
                      <p className="wb-hint">{review.design_taste.browser_reason}</p>
                    )}
                  </div>
                )}
              </dd>
            </div>
          </dl>

          {error && !review && (
            <p className="wb-inline-error" role="alert">
              {error}
            </p>
          )}
          {actionError && (
            <p className="wb-inline-error" role="alert">
              {actionError}
            </p>
          )}
          {notice && (
            <p className="wb-notice" role="status">
              {notice}
            </p>
          )}

          {costMessage && (
            <CostGuardPrompt
              busy={busy === 'approve'}
              message={costMessage}
              onCancel={() => setCostMessage(null)}
              onRunAnyway={() => {
                setCostMessage(null)
                void approve(true)
              }}
            />
          )}

          {(canApprove || canReject) && (
            <div className="wb-review-actions">
              {canApprove && (
                <button
                  className="wb-btn wb-btn-primary wb-approve-site"
                  disabled={busy !== null || approved}
                  onClick={() => void approve(false)}
                  type="button"
                >
                  {busy === 'approve' ? 'Approving…' : approved ? 'Approved' : 'Approve'}
                </button>
              )}
              {canReject && (
                <button
                  className="wb-btn wb-btn-quiet wb-reject-site"
                  disabled={busy !== null}
                  onClick={openReject}
                  type="button"
                >
                  Reject
                </button>
              )}
            </div>
          )}

          {rejecting && (
            <form
              className="wb-reject-form"
              onSubmit={(event) => {
                event.preventDefault()
                void reject()
              }}
            >
              <label htmlFor="wb-reject-lesson">
                <span>What was wrong?</span>
                <textarea
                  id="wb-reject-lesson"
                  maxLength={2000}
                  onChange={(event) => setLessonText(event.target.value)}
                  placeholder="Tell Nexus what to do better next time."
                  rows={4}
                  value={lessonText}
                />
              </label>
              <p className="wb-hint">
                The missing guide items are filled in above. Edit them or add your own
                words. Nexus uses the newest 3 lessons for this customer or site type on
                the next build.
              </p>
              <div className="wb-reject-actions">
                <button
                  className="wb-btn wb-btn-primary"
                  disabled={busy !== null || !lessonText.trim()}
                  type="submit"
                >
                  {busy === 'reject' ? 'Saving…' : 'Save rejection'}
                </button>
                <button
                  className="wb-btn wb-btn-quiet"
                  disabled={busy !== null}
                  onClick={() => {
                    setRejecting(false)
                    setActionError(null)
                  }}
                  type="button"
                >
                  Cancel
                </button>
              </div>
            </form>
          )}
        </>
      )}
    </section>
  )
}
