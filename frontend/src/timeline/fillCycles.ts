import type { ProductionUnitTimeline, TimelinePayload } from '@/types/scene'
import { stateAt } from './evaluate'

/**
 * E1 (rule 232) — where the Cut & Fill fill cycles of a PANEL_LIFT_V2
 * schedule stand on a day. The frontend EVALUATES backend contracts only
 * (rule 86): a cycle's start is the start of its own preparation task, its
 * release is the backend `releaseDay` (the end of its cure) and a cut's
 * state is the rule-84 lookup over its own transitions. Nothing is grouped,
 * scheduled or inferred here — membership is the backend `cutIds`.
 *
 *   notStarted         the preparation has not begun
 *   open               preparation, stoping, mucking or filling in progress
 *   filledNotReleased  EVERY cut is BACKFILLED but the cure has not ended —
 *                      a cut can be filled before its cycle is released
 *   released           the cure has ended (day ≥ releaseDay)
 */
export interface FillCycleCounts {
  total: number
  notStarted: number
  open: number
  filledNotReleased: number
  released: number
}

export function fillCycleCountsAt(
  timeline: Pick<TimelinePayload, 'tasks' | 'production'> | null | undefined,
  day: number,
): FillCycleCounts | null {
  const cycles = timeline?.production?.fillCycles
  if (!timeline || !cycles) return null
  const startOf = new Map<string, number>()
  for (const t of timeline.tasks) startOf.set(t.id, t.startDay)
  const unitOf = new Map<string, ProductionUnitTimeline>()
  for (const u of timeline.production?.units ?? []) unitOf.set(u.unitId, u)
  const counts: FillCycleCounts = {
    total: cycles.length,
    notStarted: 0,
    open: 0,
    filledNotReleased: 0,
    released: 0,
  }
  for (const c of cycles) {
    const start = startOf.get(c.prepTaskId)
    if (day >= c.releaseDay) counts.released += 1
    else if (start === undefined || day < start) counts.notStarted += 1
    else if (
      c.cutIds.every((id) => {
        const u = unitOf.get(id)
        return u !== undefined && stateAt(u.initialState, u.transitions, day) === 'BACKFILLED'
      })
    )
      counts.filledNotReleased += 1
    else counts.open += 1
  }
  return counts
}
