/**
 * Acceptance C2 — the day axis of the 4D charts (pure, no React): where a day
 * is on a chart whose X axis is the schedule's own days, and the bucket
 * totals laid out over the days they span. Presentation geometry only —
 * every amount is a backend value (`GET …/analysis/timeseries`).
 *
 * The four charts share ONE linear axis from the schedule's first to its last
 * day. The current-day line is therefore a position, not a category: it is
 * drawn between two buckets as well as on a bucket boundary, and a bucket
 * that ends with the schedule (the last, partial one) is as wide as the days
 * it really covers.
 */
import type { TimeseriesPayload } from '@/types/analysis'

/** the plot area of a chart inside its own box, in CSS pixels */
export interface PlotGeometry {
  /** left edge of the plot area (after the value axis) */
  left: number
  /** right edge of the plot area */
  right: number
  top: number
  bottom: number
}

/**
 * The plot area of a chart of `width × height` with the value axis
 * `axisWidth` wide on the left, the day axis `axisHeight` high at the bottom
 * and the given margins — the layout the chart library is given explicitly,
 * so the overlay and the chart agree by construction (and a browser test
 * holds the overlay against the axis ticks the library actually drew).
 */
export function plotGeometry(box: {
  width: number
  height: number
  axisWidth: number
  axisHeight: number
  margin: { top: number; right: number; bottom: number; left: number }
}): PlotGeometry {
  return {
    left: box.margin.left + box.axisWidth,
    right: box.width - box.margin.right,
    top: box.margin.top,
    bottom: box.height - box.margin.bottom - box.axisHeight,
  }
}

/**
 * The X position of `day` on an axis from `startDay` to `endDay` — linear,
 * and a day outside the schedule is at its nearest end (the cursor never
 * leaves the plot). `null` when the schedule has no length or the day is not
 * a number.
 */
export function dayToX(
  day: number,
  startDay: number,
  endDay: number,
  plot: Pick<PlotGeometry, 'left' | 'right'>,
): number | null {
  if (!(endDay > startDay) || Number.isNaN(day)) return null
  const clamped = Math.min(endDay, Math.max(startDay, day))
  return plot.left + ((clamped - startDay) / (endDay - startDay)) * (plot.right - plot.left)
}

/** one bucket's totals from the day it starts; `null` money is a gap */
export interface BucketStep {
  /** the day the bucket starts (the step holds until `endDay`) */
  day: number
  /** the day the bucket ends — the schedule's last day for the last bucket */
  endDay: number
  developmentExcavationM3: number | null
  productionTonnes: number | null
  cost: number | null
  revenue: number | null
}

/**
 * The bucket totals as a step function over real days: one point per bucket
 * at its START (the value holds to the next point) and one closing point at
 * the schedule's own last day, so the last bucket is as wide as the days it
 * covers — the time series' bucket grid can end after the schedule does.
 */
export function bucketSteps(payload: TimeseriesPayload): BucketStep[] {
  const end = payload.endDay
  if (payload.buckets.length === 0 || end === null) return []
  const steps: BucketStep[] = []
  for (const b of payload.buckets) {
    if (b.startDay >= end) break
    steps.push({
      day: b.startDay,
      endDay: Math.min(b.endDay, end),
      developmentExcavationM3: b.bucket.developmentExcavationM3,
      productionTonnes: b.bucket.productionTonnes,
      cost: b.bucket.cost,
      revenue: b.bucket.revenue,
    })
  }
  const last = steps[steps.length - 1]
  // the closing point: the last bucket's totals end where the schedule ends
  if (last) steps.push({ ...last, day: end, endDay: end })
  return steps
}

/** the bucket a day falls in (its index in `steps`), for the in-progress caption */
export function stepAtDay(steps: readonly BucketStep[], day: number): BucketStep | null {
  let found: BucketStep | null = null
  for (const step of steps) {
    if (step.day > day) break
    // the closing point (no length) is not a bucket
    if (step.endDay > step.day) found = step
  }
  return found
}

/**
 * Round tick days for an axis from `startDay` to `endDay`: both ends and the
 * multiples of a 1–2–5 step between them that keep clear of the ends.
 */
export function dayTicks(startDay: number, endDay: number, target = 4): number[] {
  if (!(endDay > startDay)) return [startDay]
  const span = endDay - startDay
  const raw = span / Math.max(1, target)
  const power = 10 ** Math.floor(Math.log10(raw))
  const step = [1, 2, 5, 10].map((m) => m * power).find((s) => s >= raw) ?? 10 * power
  const ticks = [startDay]
  for (let t = Math.ceil(startDay / step) * step; t < endDay; t += step) {
    // a tick too close to an end would be written over that end's label
    if (t - startDay > 0.35 * step && endDay - t > 0.35 * step) ticks.push(t)
  }
  ticks.push(endDay)
  return ticks
}

/**
 * A day typed by the user: a plain decimal number (no sign, no exponent),
 * else `null`. The store keeps it inside the schedule; nothing is rounded to
 * the slider's step, so a day between two slider positions can be reached.
 */
export function parseDayText(text: string): number | null {
  const trimmed = text.trim().replace(/,/g, '')
  if (!/^(\d+\.?\d*|\.\d+)$/.test(trimmed)) return null
  const value = Number(trimmed)
  return Number.isFinite(value) ? value : null
}
