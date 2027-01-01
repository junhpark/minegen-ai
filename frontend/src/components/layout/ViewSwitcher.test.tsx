/**
 * Acceptance A2 — why Walk cannot be entered is text on the screen (a
 * disabled button's tooltip is not shown on a touch screen or to a keyboard),
 * and a 4D day that is too early offers the first day that can be walked.
 */
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { WalkBlockedNotice } from './ViewSwitcher'
import { READINESS_MESSAGES, TEMPORAL_READINESS_MESSAGES } from '@/walkthrough/readiness'

describe('the Walk-blocked notice', () => {
  it('says the reason as text, under the id the Walk button is described by', () => {
    const html = renderToStaticMarkup(
      <WalkBlockedNotice
        reason="TUNNEL_NOT_GENERATED"
        message={READINESS_MESSAGES.TUNNEL_NOT_GENERATED}
        walkableDay={null}
        onGoToDay={() => {}}
      />,
    )
    expect(html).toContain('id="walk-blocked-reason"')
    expect(html).toMatch(/data-testid="walk-blocked"[^>]*data-reason="TUNNEL_NOT_GENERATED"/)
    expect(html).toContain('Generate a successful tunnel mesh first')
    expect(html).not.toContain('data-action="go-to-walkable-day"')
  })

  it('offers the first walkable day of the schedule when the 4D day is too early', () => {
    const html = renderToStaticMarkup(
      <WalkBlockedNotice
        reason="NO_COMPLETED_SEGMENT"
        message={TEMPORAL_READINESS_MESSAGES.NO_COMPLETED_SEGMENT}
        walkableDay={394.826243}
        onGoToDay={() => {}}
      />,
    )
    expect(html).toContain('No completed decline segment is available at this day.')
    // the exact day is what is gone to; one decimal is what is read
    expect(html).toMatch(/data-action="go-to-walkable-day"[^>]*data-day="394.826243"/)
    expect(html).toContain('Go to day 394.8, the first day Walk can be entered')
  })
})
