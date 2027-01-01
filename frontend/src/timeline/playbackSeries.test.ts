import { describe, expect, it } from 'vitest'
import type { PlaybackPayload, PlaybackSeries, PlaybackSeriesSet } from '@/types/analysis'
import {
  changePointAt,
  curveOf,
  playbackAt,
  playbackMatches,
  playbackPricedWith,
  quantitiesAt,
  valueAt,
} from './playbackSeries'

/** a series the way the backend stores it: 100 over [10, 20], then 50 on day 30 */
const SERIES: PlaybackSeries = {
  days: [0, 10, 20, 30, 40],
  cumulative: [0, 0, 100, 150, 150],
  ratePerDay: [0, 10, 0, 0, 0],
}

const ZERO: PlaybackSeries = { days: [0, 40], cumulative: [0, 0], ratePerDay: [0, 0] }

function set(over: Partial<PlaybackSeriesSet> = {}): PlaybackSeriesSet {
  return {
    developmentLengthM: SERIES,
    developmentExcavationM3: ZERO,
    developmentTonnes: null,
    productionTonnes: ZERO,
    backfillM3: ZERO,
    cementedBackfillM3: ZERO,
    cost: null,
    revenue: null,
    netCashflow: null,
    ...over,
  }
}

function payload(over: Partial<PlaybackPayload> = {}): PlaybackPayload {
  return {
    status: 'SUCCESS',
    sources: {
      scenarioRevision: 's',
      networkRevision: 'n',
      productionRevision: 'p',
      timelineRevision: 't1',
      economicsRevision: null,
    },
    identity: 'abc',
    availability: 'AVAILABLE',
    reason: null,
    timelineSourceRevision: 'fingerprint-1',
    startDay: 0,
    endDay: 40,
    developmentTonnes: { status: 'NOT_CONFIGURED', hostRockDensity: null, reason: 'no density' },
    economics: {
      availability: 'NOT_CONFIGURED',
      reason: 'Planning economics is not configured.',
      currencyCode: null,
      economicsRevision: null,
    },
    series: set(),
    totals: null,
    semantics: 'CUMULATIVE_AT_DAY_EVENTS_OF_THE_DAY_INCLUDED',
    allocation: 'LINEAR_OVER_TASK_WINDOW',
    schedule: 'STORED_BASELINE',
    disclaimer: '',
    ...over,
  }
}

describe('valueAt — the line the backend stored after a change point', () => {
  it('reads a change point as its stored value, the events of the day included', () => {
    expect(valueAt(SERIES, 0)).toBe(0)
    expect(valueAt(SERIES, 10)).toBe(0)
    expect(valueAt(SERIES, 20)).toBe(100)
    // the amount of day 30 is whole ON day 30, and absent just before it
    expect(valueAt(SERIES, 30)).toBe(150)
    expect(valueAt(SERIES, 29.999)).toBe(100)
    expect(valueAt(SERIES, 40)).toBe(150)
  })

  it('is linear between change points', () => {
    expect(valueAt(SERIES, 12.5)).toBe(25)
    expect(valueAt(SERIES, 19)).toBe(90)
    expect(valueAt(SERIES, 25)).toBe(100)
  })

  it('reads a day outside the schedule as its nearest end: nothing is extrapolated', () => {
    expect(valueAt(SERIES, -5)).toBe(0)
    expect(valueAt(SERIES, 1e9)).toBe(150)
    expect(valueAt(SERIES, Number.NEGATIVE_INFINITY)).toBe(0)
    expect(valueAt(SERIES, Number.POSITIVE_INFINITY)).toBe(150)
  })

  it('answers nothing for a day that is not a number or a series without points', () => {
    expect(valueAt(SERIES, Number.NaN)).toBeNull()
    expect(valueAt({ days: [], cumulative: [], ratePerDay: [] }, 3)).toBeNull()
  })

  it('going back and forth reads the same value every time (no running state)', () => {
    const days = [40, 0, 12.5, 30, 12.5, 0, 40, 29.999, 12.5]
    const first = days.map((d) => valueAt(SERIES, d))
    const again = [...days].reverse().map((d) => valueAt(SERIES, d))
    expect(again.reverse()).toEqual(first)
    // the initial amount of day 0 is counted once however often day 0 is read
    const capital: PlaybackSeries = { days: [0, 40], cumulative: [500, 500], ratePerDay: [0, 0] }
    for (let i = 0; i < 5; i += 1) expect(valueAt(capital, 0)).toBe(500)
    expect(valueAt(capital, 40)).toBe(500)
  })
})

describe('changePointAt — a bisection', () => {
  it('finds the last change point at or before the day', () => {
    const days = [0, 10, 20, 30, 40]
    expect(changePointAt(days, -1)).toBe(0)
    expect(changePointAt(days, 0)).toBe(0)
    expect(changePointAt(days, 9.99)).toBe(0)
    expect(changePointAt(days, 10)).toBe(1)
    expect(changePointAt(days, 39.9)).toBe(3)
    expect(changePointAt(days, 40)).toBe(4)
    expect(changePointAt(days, 400)).toBe(4)
    expect(changePointAt([], 3)).toBe(0)
  })

  it('agrees with a linear scan on a long series and reads few elements', () => {
    const days = Array.from({ length: 50_001 }, (_, i) => i * 0.75)
    let reads = 0
    const counted = new Proxy(days, {
      get(target, key, receiver) {
        if (typeof key === 'string' && /^\d+$/.test(key)) reads += 1
        return Reflect.get(target, key, receiver) as unknown
      },
    })
    for (const day of [0.1, 7.4, 750, 12_345.6, 37_499.99, 37_500]) {
      reads = 0
      const found = changePointAt(counted, day)
      let expected = 0
      for (let i = 0; i < days.length; i += 1) if ((days[i] as number) <= day) expected = i
      expect(found).toBe(expected)
      expect(reads).toBeLessThan(40) // log2(50,001) ≈ 15.6 steps, not 50,001
    }
  })
})

describe('quantitiesAt / playbackAt — absent is null, never zero', () => {
  it('reads every series at the day and leaves an absent one null', () => {
    const at = quantitiesAt(set(), 12.5)
    expect(at.developmentLengthM).toBe(25)
    expect(at.productionTonnes).toBe(0)
    expect(at.developmentTonnes).toBeNull()
    expect(at.cost).toBeNull()
    expect(at.revenue).toBeNull()
    expect(at.netCashflow).toBeNull()
  })

  it('reads money when the backend sent it — the capital of day 0 on day 0', () => {
    const cost: PlaybackSeries = { days: [0, 40], cumulative: [500, 900], ratePerDay: [10, 0] }
    const revenue: PlaybackSeries = {
      days: [0, 20, 40],
      cumulative: [0, 0, 300],
      ratePerDay: [0, 15, 0],
    }
    const net: PlaybackSeries = {
      days: [0, 20, 40],
      cumulative: [-500, -700, -600],
      ratePerDay: [-10, 5, 0],
    }
    const at0 = quantitiesAt(set({ cost, revenue, netCashflow: net }), 0)
    expect([at0.cost, at0.revenue, at0.netCashflow]).toEqual([500, 0, -500])
    const at30 = quantitiesAt(set({ cost, revenue, netCashflow: net }), 30)
    expect([at30.cost, at30.revenue, at30.netCashflow]).toEqual([800, 150, -650])
  })

  it('answers nothing for a playback that is not available', () => {
    expect(playbackAt(payload(), 12.5)?.developmentLengthM).toBe(25)
    expect(playbackAt(payload({ availability: 'NOT_AVAILABLE', series: null }), 12.5)).toBeNull()
    expect(playbackAt(payload(), Number.NaN)).toBeNull()
  })

  it("belongs to the timeline the scene draws: the timeline document's own sourceRevision", () => {
    expect(playbackMatches(payload(), 'fingerprint-1')).toBe(true)
    expect(playbackMatches(payload(), 'fingerprint-2')).toBe(false)
    // the FILE revision of timeline.json is another thing and is not compared
    expect(playbackMatches(payload(), 't1')).toBe(false)
    expect(playbackMatches(payload(), null)).toBe(false)
    expect(playbackMatches(null, 'fingerprint-1')).toBe(false)
    expect(playbackMatches(payload({ timelineSourceRevision: null }), 'fingerprint-1')).toBe(false)
  })

  it('is priced with the assumptions on screen: the revision it read, or none on both sides', () => {
    const priced = payload()
    priced.sources = { ...priced.sources, economicsRevision: 'e1' }
    expect(playbackPricedWith(priced, 'e1')).toBe(true)
    // saved again since, saved for the first time since, or removed since
    expect(playbackPricedWith(priced, 'e2')).toBe(false)
    expect(playbackPricedWith(payload(), 'e1')).toBe(false)
    expect(playbackPricedWith(priced, null)).toBe(false)
    // no assumptions on screen and none read
    expect(playbackPricedWith(payload(), null)).toBe(true)
  })
})

describe('curveOf — points for drawing', () => {
  it('is the change points themselves while they are few', () => {
    expect(curveOf(SERIES, 100)).toEqual([
      { day: 0, value: 0 },
      { day: 10, value: 0 },
      { day: 20, value: 100 },
      { day: 30, value: 150 },
      { day: 40, value: 150 },
    ])
    expect(curveOf({ days: [], cumulative: [], ratePerDay: [] }, 10)).toEqual([])
  })

  it('samples a long series on its own function, both ends included', () => {
    const days = Array.from({ length: 1001 }, (_, i) => i)
    const long: PlaybackSeries = {
      days,
      cumulative: days.map((d) => 2 * d),
      ratePerDay: days.map((d) => (d === 1000 ? 0 : 2)),
    }
    const curve = curveOf(long, 11)
    expect(curve).toHaveLength(11)
    expect(curve[0]).toEqual({ day: 0, value: 0 })
    expect(curve[10]).toEqual({ day: 1000, value: 2000 })
    for (const point of curve) expect(point.value).toBeCloseTo(2 * point.day, 9)
  })
})
