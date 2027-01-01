import { describe, expect, it } from 'vitest'
import type { TimeseriesPayload, TimeseriesQuantities } from '@/types/analysis'
import { bucketSteps, dayTicks, dayToX, parseDayText, plotGeometry, stepAtDay } from './dayAxis'

const PLOT = plotGeometry({
  width: 300,
  height: 110,
  axisWidth: 44,
  axisHeight: 22,
  margin: { top: 4, right: 8, bottom: 0, left: 0 },
})

const q = (n: number, money: boolean): TimeseriesQuantities => ({
  developmentLengthM: n,
  developmentExcavationM3: n * 10,
  developmentTonnes: null,
  productionTonnes: n * 100,
  backfillM3: 0,
  cementedBackfillM3: 0,
  cost: money ? n * 5 : null,
  revenue: money ? n * 8 : null,
  netCashflow: money ? n * 3 : null,
})

/** three 30-day buckets over a schedule that ends on day 75 */
function series(endDay: number | null = 75, money = true): TimeseriesPayload {
  return {
    status: 'SUCCESS',
    sources: {
      scenarioRevision: 's',
      networkRevision: 'n',
      productionRevision: 'p',
      timelineRevision: 't',
      economicsRevision: 'e',
    },
    availability: 'AVAILABLE',
    reason: null,
    bucketDays: 30,
    bucketCount: 3,
    startDay: 0,
    endDay,
    developmentTonnes: { status: 'NOT_CONFIGURED', hostRockDensity: null, reason: null },
    retained: {
      availability: 'AVAILABLE',
      reason: null,
      pillarCount: 0,
      pillarVolumeM3: 0,
      pillarTonnesEquivalent: 0,
    },
    economics: {
      availability: 'AVAILABLE',
      reason: null,
      currencyCode: 'USD',
      economicsRevision: 'e',
    },
    totals: q(6, money),
    buckets: [0, 1, 2].map((i) => ({
      index: i,
      startDay: i * 30,
      endDay: (i + 1) * 30,
      bucket: q(i + 1, money),
      cumulative: q(i + 1, money),
      cumulativeCashflow: null,
    })),
    developmentRockVocabulary: 'Excavated development rock',
    allocation: 'LINEAR_OVER_TASK_WINDOW',
    disclaimer: '',
  }
}

describe('the plot area is the box the chart library is given', () => {
  it('is what is left after the two axes and the margins', () => {
    expect(PLOT).toEqual({ left: 44, right: 292, top: 4, bottom: 88 })
  })
})

describe('dayToX — a day is a position, not a category', () => {
  it('puts the first and the last day on the edges of the plot', () => {
    expect(dayToX(0, 0, 75, PLOT)).toBe(44)
    expect(dayToX(75, 0, 75, PLOT)).toBe(292)
  })

  it('is linear between them: a day between two buckets has its own place', () => {
    expect(dayToX(37.5, 0, 75, PLOT)).toBe(168)
    const boundary = dayToX(30, 0, 75, PLOT) as number
    const inside = dayToX(44, 0, 75, PLOT) as number
    const next = dayToX(60, 0, 75, PLOT) as number
    expect(boundary).toBeLessThan(inside)
    expect(inside).toBeLessThan(next)
    // two different days are two different positions, however close
    expect(dayToX(44.1, 0, 75, PLOT)).not.toBe(inside)
    expect((dayToX(29.9, 0, 75, PLOT) as number) < boundary).toBe(true)
    expect((dayToX(30.1, 0, 75, PLOT) as number) > boundary).toBe(true)
  })

  it('keeps a day outside the schedule at its nearest end', () => {
    expect(dayToX(-10, 0, 75, PLOT)).toBe(44)
    expect(dayToX(1e9, 0, 75, PLOT)).toBe(292)
  })

  it('follows a schedule that does not start at day 0 and another box', () => {
    expect(dayToX(150, 100, 200, PLOT)).toBe(168)
    const wide = plotGeometry({
      width: 600,
      height: 110,
      axisWidth: 44,
      axisHeight: 22,
      margin: { top: 4, right: 8, bottom: 0, left: 0 },
    })
    expect(dayToX(37.5, 0, 75, wide)).toBe(318)
  })

  it('has no position without a schedule length or a day', () => {
    expect(dayToX(5, 10, 10, PLOT)).toBeNull()
    expect(dayToX(Number.NaN, 0, 75, PLOT)).toBeNull()
  })
})

describe('bucketSteps — bucket totals over the days they really cover', () => {
  it('starts each bucket at its own first day and ends the last at the schedule end', () => {
    const steps = bucketSteps(series())
    expect(steps.map((s) => [s.day, s.endDay])).toEqual([
      [0, 30],
      [30, 60],
      // the third bucket of the grid runs to day 90; the schedule ends on day 75
      [60, 75],
      [75, 75],
    ])
    expect(steps.map((s) => s.productionTonnes)).toEqual([100, 200, 300, 300])
    // the closing point repeats the last bucket: its totals end where the schedule does
    expect(steps[3]).toEqual({ ...steps[2], day: 75, endDay: 75 })
  })

  it('a schedule that ends on a bucket boundary closes there, without a fourth bucket', () => {
    expect(bucketSteps(series(90)).map((s) => [s.day, s.endDay])).toEqual([
      [0, 30],
      [30, 60],
      [60, 90],
      [90, 90],
    ])
    // a bucket of the grid that starts at or after the end is not drawn
    expect(bucketSteps(series(60)).map((s) => s.day)).toEqual([0, 30, 60])
  })

  it('keeps absent money absent and has no step without buckets or an end', () => {
    expect(bucketSteps(series(75, false)).every((s) => s.cost === null && s.revenue === null)).toBe(
      true,
    )
    expect(bucketSteps(series(null))).toEqual([])
    expect(bucketSteps({ ...series(), buckets: [] })).toEqual([])
  })

  it('finds the bucket a day falls in — the closing point is not a bucket', () => {
    const steps = bucketSteps(series())
    expect(stepAtDay(steps, 0)?.day).toBe(0)
    expect(stepAtDay(steps, 29.9)?.day).toBe(0)
    expect(stepAtDay(steps, 30)?.day).toBe(30)
    expect(stepAtDay(steps, 74)?.endDay).toBe(75)
    expect(stepAtDay(steps, 75)).toMatchObject({ day: 60, endDay: 75 })
    expect(stepAtDay(steps, -1)).toBeNull()
    expect(stepAtDay([], 10)).toBeNull()
  })
})

describe('dayTicks — round days, both ends included', () => {
  it('includes the first and the last day and round days between them', () => {
    const ticks = dayTicks(0, 32833.14)
    expect(ticks[0]).toBe(0)
    expect(ticks[ticks.length - 1]).toBe(32833.14)
    expect(ticks.slice(1, -1)).toEqual([10000, 20000])
    for (let i = 1; i < ticks.length; i += 1) {
      expect(ticks[i] as number).toBeGreaterThan(ticks[i - 1] as number)
    }
  })

  it('leaves out a round day that would be written over an end', () => {
    // 1,000 is too close to the end at 1,095 to be labelled beside it
    expect(dayTicks(0, 1095)).toEqual([0, 500, 1095])
    expect(dayTicks(0, 60)).toEqual([0, 20, 40, 60])
    expect(dayTicks(5, 5)).toEqual([5])
  })
})

describe('parseDayText — a day typed by the user', () => {
  it('reads a plain decimal day, as typed or as the readout writes it', () => {
    expect(parseDayText('29.9')).toBe(29.9)
    expect(parseDayText(' 30 ')).toBe(30)
    expect(parseDayText('30.')).toBe(30)
    expect(parseDayText('.5')).toBe(0.5)
    expect(parseDayText('32,833.1')).toBe(32833.1)
    expect(parseDayText('0')).toBe(0)
  })

  it('is no day for anything else: nothing is guessed', () => {
    for (const bad of [
      '',
      '  ',
      '-5',
      '+5',
      '1e3',
      'day 30',
      '30 d',
      'NaN',
      'Infinity',
      '.',
      '3.4.5',
    ]) {
      expect(parseDayText(bad), bad).toBeNull()
    }
  })
})
