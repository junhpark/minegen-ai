/**
 * Acceptance A2 — the 4D day belongs to ONE timeline artifact: the control
 * that shows it mounting again (back from Walk, back from 3D) keeps the day;
 * another artifact starts at its first day.
 */
import { beforeEach, describe, expect, it } from 'vitest'
import { useTimelineStore } from './timelineStore'

const timeline = () => useTimelineStore.getState()

beforeEach(() => timeline().reset())

describe('the 4D day cursor and its timeline artifact', () => {
  it('a first hydration starts at the first day of the range', () => {
    timeline().hydrate('rev-1', 12, 900)
    expect(timeline()).toMatchObject({
      startDay: 12,
      endDay: 900,
      currentDay: 12,
      rangeKey: 'rev-1',
    })
  })

  it('the same artifact hydrated again keeps the day', () => {
    timeline().hydrate('rev-1', 0, 900)
    timeline().setCurrentDay(420.5)
    // the timeline control unmounted (Walk, 3D) and mounted again
    timeline().hydrate('rev-1', 0, 900)
    expect(timeline().currentDay).toBe(420.5)
  })

  it('another artifact starts at its own first day', () => {
    timeline().hydrate('rev-1', 0, 900)
    timeline().setCurrentDay(420.5)
    timeline().hydrate('rev-2', 0, 900)
    expect(timeline()).toMatchObject({ currentDay: 0, rangeKey: 'rev-2' })
    // the same identity with another range is another schedule too
    timeline().setCurrentDay(100)
    timeline().hydrate('rev-2', 0, 50)
    expect(timeline()).toMatchObject({ currentDay: 0, endDay: 50 })
  })

  it('a range set without an artifact forgets the artifact', () => {
    timeline().hydrate('rev-1', 0, 900)
    timeline().setCurrentDay(420.5)
    timeline().setRange(0, 0)
    expect(timeline()).toMatchObject({ currentDay: 0, endDay: 0, rangeKey: null })
    timeline().hydrate('rev-1', 0, 900)
    expect(timeline().currentDay).toBe(0)
  })

  it('a scenario change forgets the artifact: the same revision later starts anew', () => {
    timeline().hydrate('rev-1', 0, 900)
    timeline().setCurrentDay(420.5)
    timeline().play()
    timeline().reset()
    expect(timeline()).toMatchObject({ currentDay: 0, endDay: 0, playing: false, rangeKey: null })
    timeline().hydrate('rev-1', 0, 900)
    expect(timeline().currentDay).toBe(0)
  })
})
