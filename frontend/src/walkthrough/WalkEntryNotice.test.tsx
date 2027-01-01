/**
 * Acceptance A2 — a Walk entry that failed after it was made: the stage, the
 * reason, the resolver's own words, and the same entry offered again.
 */
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { WalkEntryNoticeBody } from './WalkRuntimeNotice'
import { WALK_FAILURE_TEXT, type WalkFailure } from './walkReadiness'

const failure = (over: Partial<WalkFailure> = {}): WalkFailure => ({
  entry: 4,
  context: 'STATIC_FINAL',
  stage: 'PHYSICS',
  reason: 'RAMP_MESH_INVALID',
  detail: null,
  ...over,
})

const render = (f: WalkFailure, canRetry = true, retryHint?: string) =>
  renderToStaticMarkup(
    <WalkEntryNoticeBody
      failure={f}
      canRetry={canRetry}
      retryHint={retryHint}
      onRetry={() => {}}
      onDismiss={() => {}}
    />,
  )

describe('the failed-entry notice', () => {
  it('names the step it stopped at and why', () => {
    const html = render(failure())
    expect(html).toContain('role="alert"')
    expect(html).toMatch(/data-testid="walk-failed"[^>]*data-reason="RAMP_MESH_INVALID"/)
    expect(html).toContain('data-stage="PHYSICS"')
    expect(html).toContain('data-entry="4"')
    expect(html).toContain('Walk could not be started')
    expect(html).toContain(WALK_FAILURE_TEXT.RAMP_MESH_INVALID)
    expect(html).toContain('It stopped at this step: Building the collision geometry')
    expect(html).toContain('The view is back where Walk was entered from.')
  })

  it("shows the resolver's own words when it has any", () => {
    const html = render(
      failure({
        context: 'TIMELINE_SNAPSHOT',
        reason: 'SNAPSHOT_INVALID',
        detail: 'RAMP development count mismatch: 2 developments for 3 segments',
      }),
    )
    expect(html).toContain('RAMP development count mismatch: 2 developments for 3 segments')
    expect(html).toContain('The view is back in 4D, at the day Walk was entered from.')
  })

  it('an entry that was ready and lost its mine was closed, not "not started"', () => {
    const html = render(failure({ stage: null, reason: 'PREREQUISITE_LOST' }))
    expect(html).toContain('Walk was closed')
    expect(html).toContain('data-stage="READY"')
    expect(html).not.toContain('It stopped at this step')
  })

  it('offers the entry again and a way to close the notice — nothing reloads the page', () => {
    const html = render(failure())
    expect(html).toMatch(/<button[^>]*data-action="retry"[^>]*>Try Walk again/)
    expect(html).toMatch(/<button[^>]*data-action="dismiss"[^>]*>Dismiss/)
    expect(html).not.toContain('data-action="reload"')
    expect(html).not.toMatch(/<button[^>]*disabled=""[^>]*data-action="retry"/)
  })

  it('keeps the Walk gate: no retry from a view Walk cannot be entered from, with the reason', () => {
    const html = render(failure(), false, 'Generate a successful tunnel mesh first')
    expect(html).toMatch(
      /<button[^>]*disabled=""[^>]*title="Generate a successful tunnel mesh first"[^>]*data-action="retry"/,
    )
  })
})
