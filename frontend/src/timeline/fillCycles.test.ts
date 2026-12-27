/**
 * E1 (rule 232) — the 4D readout of the Cut & Fill fill cycles evaluates
 * backend contracts only: the hand calculation of the directive (one panel,
 * one lift, two cuts) — preparation 0–5, stoping / mucking 5–7 and 7–9, fill
 * 9–9.5 and 9.5–10, cure 10–17.
 */
import { describe, expect, it } from 'vitest'
import type { TimelinePayload, TimelineTask } from '@/types/scene'
import { fillCycleCountsAt } from './fillCycles'

const task = (id: string, startDay: number, endDay: number): TimelineTask => ({
  id,
  taskType: 'STOPING',
  targetKind: 'CUT',
  targetId: 'CUT:A',
  durationDays: endDay - startDay,
  startDay,
  endDay,
  dependencies: [],
  basis: { quantity: 1, quantityUnit: 't', rate: 1, rateUnit: 't/day' },
})

const unit = (unitId: string, active: number, mined: number, voided: number, filled: number) => ({
  unitId,
  initialState: 'PLANNED' as const,
  transitions: [
    { day: active, state: 'ACTIVE' as const },
    { day: mined, state: 'MINED' as const },
    { day: voided, state: 'VOID' as const },
    { day: filled, state: 'BACKFILLED' as const },
  ],
})

const TIMELINE: Pick<TimelinePayload, 'tasks' | 'production'> = {
  tasks: [task('TASK:PREP:CYCLE:1', 0, 5), task('TASK:CURE:CYCLE:1', 10, 17)],
  production: {
    method: 'CUT_AND_FILL',
    targetKind: 'CUT',
    units: [unit('CUT:A', 5, 6, 7, 9.5), unit('CUT:B', 7, 8, 9, 10)],
    fillCycleMode: 'PANEL_LIFT_V2',
    fillCycles: [
      {
        cycleId: 'CYCLE:1',
        blockId: 'BLOCK:1',
        panelId: 'PANEL:1',
        liftIndexInBlock: 0,
        cemented: false,
        cutIds: ['CUT:A', 'CUT:B'],
        prepTaskId: 'TASK:PREP:CYCLE:1',
        cureTaskId: 'TASK:CURE:CYCLE:1',
        releaseDay: 17,
      },
    ],
  },
}

describe('fillCycleCountsAt', () => {
  it('is null for a schedule without fill cycles (per-cut cycle, Longhole, Room & Pillar)', () => {
    expect(fillCycleCountsAt(null, 5)).toBeNull()
    expect(fillCycleCountsAt({ tasks: [], production: null }, 5)).toBeNull()
    expect(
      fillCycleCountsAt(
        { tasks: [], production: { method: 'CUT_AND_FILL', targetKind: 'CUT', units: [] } },
        5,
      ),
    ).toBeNull()
  })

  it('at day 9.75 the first cut is filled, the second is not: the cycle is open', () => {
    expect(fillCycleCountsAt(TIMELINE, 9.75)).toEqual({
      total: 1,
      notStarted: 0,
      open: 1,
      filledNotReleased: 0,
      released: 0,
    })
  })

  it('every cut filled but the cure not over: filled, NOT released', () => {
    for (const day of [10, 12, 16.99]) {
      expect(fillCycleCountsAt(TIMELINE, day)).toMatchObject({ filledNotReleased: 1, released: 0 })
    }
  })

  it('released exactly when the cure ends (releaseDay, exact boundary)', () => {
    expect(fillCycleCountsAt(TIMELINE, 17)).toMatchObject({ released: 1, filledNotReleased: 0 })
    expect(fillCycleCountsAt(TIMELINE, 400)).toMatchObject({ released: 1 })
  })

  it('a cycle is open from the start of its own preparation task', () => {
    expect(fillCycleCountsAt(TIMELINE, 0)).toMatchObject({ open: 1, notStarted: 0 })
    const later = {
      ...TIMELINE,
      tasks: [task('TASK:PREP:CYCLE:1', 3, 8), task('TASK:CURE:CYCLE:1', 13, 20)],
    }
    expect(fillCycleCountsAt(later, 2.99)).toMatchObject({ notStarted: 1, open: 0 })
    expect(fillCycleCountsAt(later, 3)).toMatchObject({ notStarted: 0, open: 1 })
  })

  it('a cycle whose preparation task is missing is never counted as started', () => {
    expect(fillCycleCountsAt({ ...TIMELINE, tasks: [] }, 9)).toMatchObject({ notStarted: 1 })
  })
})
