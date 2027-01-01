/**
 * Acceptance C1 — reading the backend playback (`GET …/analysis/playback`)
 * at a day. Pure LOOKUP, no engineering and no economics: every amount, every
 * allocation and every sum is the backend's (`analysis/playback.py`); this
 * file only finds the change point a day falls after and reads the line the
 * backend stored there.
 *
 *     value(t) = cumulative[i] + ratePerDay[i] · (t − days[i])
 *                i = the last index with days[i] <= t
 *
 * `cumulative[i]` already includes the events of `days[i]` (the initial
 * capital on day 0), and `ratePerDay` is 0 after the last day, so the first
 * and the last day read the stored values themselves. A day outside the
 * schedule is read as its nearest end: nothing is extrapolated.
 *
 * The mirror of `value_at` in `backend/src/minegen/analysis/playback.py` —
 * the same comparison, the same arithmetic in the same order, so both give
 * the same double for the same day.
 */
import type {
  PlaybackPayload,
  PlaybackSeries,
  PlaybackSeriesKey,
  PlaybackSeriesSet,
  TimeseriesQuantities,
} from '@/types/analysis'

/** the index of the last change point at or before `day` (0 before the first) */
export function changePointAt(days: readonly number[], day: number): number {
  let low = 0
  let high = days.length - 1
  if (high < 0 || !(day > (days[0] as number))) return 0
  if (day >= (days[high] as number)) return high
  while (high - low > 1) {
    const mid = (low + high) >> 1
    if ((days[mid] as number) <= day) low = mid
    else high = mid
  }
  return low
}

/** one series at `day`; `null` for a day that is not a number */
export function valueAt(series: PlaybackSeries, day: number): number | null {
  const { days, cumulative, ratePerDay } = series
  const last = days.length - 1
  if (last < 0 || Number.isNaN(day)) return null
  if (day <= (days[0] as number)) return cumulative[0] as number
  if (day >= (days[last] as number)) return cumulative[last] as number
  const i = changePointAt(days, day)
  return (cumulative[i] as number) + (ratePerDay[i] as number) * (day - (days[i] as number))
}

export const PLAYBACK_KEYS: readonly PlaybackSeriesKey[] = [
  'developmentLengthM',
  'developmentExcavationM3',
  'developmentTonnes',
  'productionTonnes',
  'backfillM3',
  'cementedBackfillM3',
  'cost',
  'revenue',
  'netCashflow',
]

/**
 * Every quantity at `day` — the shape of the time series' cumulative row. A
 * series the backend did not send (no host-rock density, no economics) is
 * `null`: absent, never zero.
 */
export function quantitiesAt(series: PlaybackSeriesSet, day: number): TimeseriesQuantities {
  const at = (key: PlaybackSeriesKey): number | null => {
    const one = series[key]
    return one === null ? null : valueAt(one, day)
  }
  return {
    developmentLengthM: at('developmentLengthM') ?? 0,
    developmentExcavationM3: at('developmentExcavationM3') ?? 0,
    developmentTonnes: at('developmentTonnes'),
    productionTonnes: at('productionTonnes') ?? 0,
    backfillM3: at('backfillM3') ?? 0,
    cementedBackfillM3: at('cementedBackfillM3') ?? 0,
    cost: at('cost'),
    revenue: at('revenue'),
    netCashflow: at('netCashflow'),
  }
}

/** the figures of an AVAILABLE playback at `day`, else `null` */
export function playbackAt(payload: PlaybackPayload, day: number): TimeseriesQuantities | null {
  if (payload.availability !== 'AVAILABLE' || payload.series === null) return null
  if (Number.isNaN(day)) return null
  return quantitiesAt(payload.series, day)
}

/**
 * Whether a playback describes the timeline on screen: the timeline document
 * the figures were computed from carries the `sourceRevision` the scene holds
 * for the timeline it draws. Figures of another schedule (a regeneration the
 * scene does not show yet, or one it already replaced) are not drawn beside
 * this geometry.
 */
export function playbackMatches(
  payload: PlaybackPayload | null,
  sceneTimelineRevision: string | null,
): payload is PlaybackPayload {
  return (
    payload !== null &&
    sceneTimelineRevision !== null &&
    payload.timelineSourceRevision === sceneTimelineRevision
  )
}

/**
 * Whether a playback was priced with the planning economics on screen: it
 * names the revision of the assumptions it read (`null`: none were saved).
 * Amounts priced with assumptions that were replaced since — an answer that
 * was still on its way when they were saved — are not this mine's amounts.
 */
export function playbackPricedWith(
  payload: PlaybackPayload,
  economicsRevision: string | null,
): boolean {
  return payload.sources.economicsRevision === economicsRevision
}

export interface CurvePoint {
  day: number
  value: number
}

/**
 * A series as points for a chart with a numeric day axis: its own change
 * points when they are few, else `limit` evenly spaced days (plus both ends)
 * read with `valueAt` — the curve is sampled for DRAWING only; every figure
 * shown as a number is read at its own day.
 */
export function curveOf(series: PlaybackSeries, limit: number): CurvePoint[] {
  const { days, cumulative } = series
  const last = days.length - 1
  if (last < 0) return []
  if (days.length <= limit) {
    return days.map((day, i) => ({ day, value: cumulative[i] as number }))
  }
  const first = days[0] as number
  const span = (days[last] as number) - first
  const points: CurvePoint[] = []
  const steps = Math.max(2, limit)
  for (let k = 0; k < steps; k += 1) {
    const day = k === steps - 1 ? (days[last] as number) : first + (span * k) / (steps - 1)
    points.push({ day, value: valueAt(series, day) as number })
  }
  return points
}
