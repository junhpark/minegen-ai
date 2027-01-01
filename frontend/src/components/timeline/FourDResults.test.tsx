/**
 * Acceptance C2 — the 4D results card reads the backend playback AT the
 * selected day (the events of the day included), keeps "up to this day" apart
 * from "the whole schedule", never shows an absent value as zero or a figure
 * of another schedule, and draws the day as a position on one numeric axis.
 */
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, describe, expect, it } from 'vitest'
import { useLocaleStore } from '@/i18n/locale'
import type {
  PlaybackPayload,
  PlaybackSeries,
  TimeseriesPayload,
  TimeseriesQuantities,
} from '@/types/analysis'
import { FourDResultsBody, type FourDResultsBodyProps } from './FourDResults'
import { FOURD_PLOT } from './fourdChartLayout'

afterEach(() => useLocaleStore.getState().setLocale('en'))

const SOURCES = {
  scenarioRevision: 's',
  networkRevision: 'n',
  productionRevision: 'p',
  timelineRevision: 't',
  economicsRevision: 'e',
}
const TIMELINE = 'fingerprint-1'
const END = 75

/** a straight line from `from` on day 0 to `to` on the last day */
const line = (from: number, to: number): PlaybackSeries => ({
  days: [0, END],
  cumulative: [from, to],
  ratePerDay: [(to - from) / END, 0],
})
/** nothing until day 30, then a straight line to `to` on the last day */
const late = (to: number): PlaybackSeries => ({
  days: [0, 30, END],
  cumulative: [0, 0, to],
  ratePerDay: [0, to / (END - 30), 0],
})

function playback(money = true, over: Partial<PlaybackPayload> = {}): PlaybackPayload {
  const totals: TimeseriesQuantities = {
    developmentLengthM: 750,
    developmentExcavationM3: 15000,
    developmentTonnes: null,
    productionTonnes: 9000,
    backfillM3: 450,
    cementedBackfillM3: 45,
    cost: money ? 2000 : null,
    revenue: money ? 900 : null,
    netCashflow: money ? -1100 : null,
  }
  return {
    status: 'SUCCESS',
    sources: { ...SOURCES, economicsRevision: money ? 'e' : null },
    identity: 'identity-1',
    availability: 'AVAILABLE',
    reason: null,
    timelineSourceRevision: TIMELINE,
    startDay: 0,
    endDay: END,
    developmentTonnes: { status: 'NOT_CONFIGURED', hostRockDensity: null, reason: 'no density' },
    economics: {
      availability: money ? 'AVAILABLE' : 'NOT_CONFIGURED',
      reason: money ? null : 'Planning economics is not configured.',
      currencyCode: money ? 'USD' : null,
      economicsRevision: money ? 'e' : null,
    },
    series: {
      developmentLengthM: line(0, 750),
      developmentExcavationM3: line(0, 15000),
      developmentTonnes: null,
      productionTonnes: late(9000),
      backfillM3: late(450),
      cementedBackfillM3: late(45),
      // 500 of initial capital on day 0, then 20 a day
      cost: money ? line(500, 2000) : null,
      revenue: money ? late(900) : null,
      netCashflow: money
        ? { days: [0, 30, END], cumulative: [-500, -1100, -1100], ratePerDay: [-20, 0, 0] }
        : null,
    },
    totals,
    semantics: 'CUMULATIVE_AT_DAY_EVENTS_OF_THE_DAY_INCLUDED',
    allocation: 'LINEAR_OVER_TASK_WINDOW',
    schedule: 'STORED_BASELINE',
    disclaimer:
      'Synthetic planning economics. Not a resource/reserve estimate or feasibility study.',
    ...over,
  }
}

function series(money = true, over: Partial<TimeseriesPayload> = {}): TimeseriesPayload {
  const q = (n: number): TimeseriesQuantities => ({
    developmentLengthM: n * 10,
    developmentExcavationM3: n * 200,
    developmentTonnes: null,
    productionTonnes: n * 1000,
    backfillM3: n * 50,
    cementedBackfillM3: n * 5,
    cost: money ? n * 500 : null,
    revenue: money ? n * 800 : null,
    netCashflow: money ? n * 300 : null,
  })
  return {
    status: 'SUCCESS',
    sources: { ...SOURCES, economicsRevision: money ? 'e' : null },
    availability: 'AVAILABLE',
    reason: null,
    bucketDays: 30,
    bucketCount: 3,
    startDay: 0,
    endDay: END,
    developmentTonnes: { status: 'NOT_CONFIGURED', hostRockDensity: null, reason: 'no density' },
    retained: {
      availability: 'AVAILABLE',
      reason: null,
      pillarCount: 0,
      pillarVolumeM3: 0,
      pillarTonnesEquivalent: 0,
    },
    economics: {
      availability: money ? 'AVAILABLE' : 'NOT_CONFIGURED',
      reason: money ? null : 'Planning economics is not configured.',
      currencyCode: money ? 'USD' : null,
      economicsRevision: money ? 'e' : null,
    },
    totals: q(3),
    buckets: [0, 1, 2].map((i) => ({
      index: i,
      startDay: i * 30,
      endDay: (i + 1) * 30,
      bucket: q(1),
      cumulative: q(i + 1),
      cumulativeCashflow: money ? (i + 1) * 300 : null,
    })),
    developmentRockVocabulary: 'Excavated development rock',
    allocation: 'LINEAR_OVER_TASK_WINDOW',
    disclaimer:
      'Synthetic planning economics. Not a resource/reserve estimate or feasibility study.',
    ...over,
  }
}

function render(day: number, over: Partial<FourDResultsBodyProps> = {}): string {
  // the assumptions on screen are the ones the playback was priced with,
  // unless a test says otherwise
  const shown = over.playback === undefined ? playback() : over.playback
  return renderToStaticMarkup(
    <FourDResultsBody
      playback={shown}
      series={series()}
      timelineRevision={TIMELINE}
      economicsRevision={shown?.sources.economicsRevision ?? null}
      currentDay={day}
      loading={false}
      error={null}
      {...over}
    />,
  )
}

const text = (html: string) => html.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ')
const block = (html: string, testid: string): string => {
  const start = html.indexOf(`data-testid="${testid}"`)
  if (start < 0) throw new Error(`no ${testid}`)
  return text(html.slice(start, html.indexOf('data-testid=', start + 20 + testid.length)))
}
/** the `left` of every day line (one per chart), in CSS pixels */
const lineLefts = (html: string): number[] =>
  [...html.matchAll(/data-testid="fourd-day-line"[^>]*style="left:([\d.]+)px/g)].map((m) =>
    Number(m[1]),
  )

describe('the figures — read at the selected day', () => {
  it('on day 0 the initial capital is already spent and nothing is earned', () => {
    const shown = text(render(0))
    expect(shown).toContain('Up to day 0 of 75')
    expect(shown).toContain('Cost USD 500')
    expect(shown).toContain('Revenue USD 0')
    expect(shown).toContain('Net cashflow (undiscounted) USD -500')
    expect(shown).toContain('Production 0 t')
    expect(shown).toContain('Development 0 m · 0 m³ excavated development rock')
  })

  it('a day inside a bucket is that day, not the end of the last complete bucket', () => {
    // day 45: half of the production window [30, 75] of 9,000 t has gone by
    const shown = text(render(45))
    expect(shown).toContain('Up to day 45 of 75')
    expect(shown).toContain('Development 450 m · 9,000 m³ excavated development rock')
    expect(shown).toContain('Production 3,000 t')
    expect(shown).toContain('Backfill 150 m³ (15 m³ cemented)')
    expect(shown).toContain('Cost USD 1,400')
    expect(shown).toContain('Revenue USD 300')
    expect(shown).toContain('Net cashflow (undiscounted) USD -1,100')
    // the running total of the time series at the end of bucket 0 is NOT what is shown
    expect(shown).not.toContain('Production 1,000 t')
    // two days that differ by a tenth show different figures
    expect(text(render(45.1))).toContain('Production 3,020 t')
  })

  it('on the last day the figures are the mine totals', () => {
    const shown = block(render(END), 'fourd-as-of')
    expect(shown).toContain('Production 9,000 t')
    expect(shown).toContain('Cost USD 2,000')
    expect(shown).toContain('Revenue USD 900')
    expect(shown).toContain('Net cashflow (undiscounted) USD -1,100')
    // a day past the end is the end; before the start, the start
    expect(block(render(500), 'fourd-as-of')).toContain('Production 9,000 t')
    expect(block(render(-3), 'fourd-as-of')).toContain('Cost USD 500')
  })

  it('reading back and forth counts the initial capital once', () => {
    const at0 = block(render(0), 'fourd-as-of')
    block(render(END), 'fourd-as-of')
    block(render(30), 'fourd-as-of')
    expect(block(render(0), 'fourd-as-of')).toBe(at0)
    expect(at0).toContain('Cost USD 500')
  })

  it('keeps "up to this day" apart from the whole schedule, which does not move', () => {
    const early = render(10)
    const late_ = render(60)
    expect(block(early, 'fourd-whole-schedule')).toBe(block(late_, 'fourd-whole-schedule'))
    expect(block(early, 'fourd-whole-schedule')).toContain(
      'Whole schedule (does not move with the day)',
    )
    expect(block(early, 'fourd-whole-schedule')).toContain('Production 9,000 t')
    expect(block(early, 'fourd-whole-schedule')).toContain('Net cashflow (undiscounted) USD -1,100')
    expect(block(early, 'fourd-as-of')).not.toBe(block(late_, 'fourd-as-of'))
    expect(text(early)).toContain('A plan, not an observation.')
    expect(text(early)).not.toContain('waste')
  })
})

describe('absent is said, never shown as zero', () => {
  it('without economics: no money row, the reason once, and two charts', () => {
    const html = render(45, { playback: playback(false), series: series(false) })
    const shown = text(html)
    expect(shown).not.toContain('USD')
    expect(shown).not.toContain('Cost 0')
    expect(shown).not.toContain('Revenue')
    expect(html).toContain('data-testid="fourd-no-money"')
    expect(shown).toContain(
      'Cost, revenue and net cashflow are not shown: Planning economics is not configured.',
    )
    expect(shown).toContain('Production 3,000 t')
    expect(html.match(/data-testid="fourd-chart"/g)).toHaveLength(2)
    expect(shown).toContain('need planning economics')
  })

  it('without a host-rock density the volume is shown and the tonnes are NOT_CONFIGURED', () => {
    const shown = text(render(45))
    expect(shown).toContain('9,000 m³ excavated development rock')
    expect(shown).toContain('Development tonnes NOT_CONFIGURED (no host-rock density)')
    const dense = playback(true)
    dense.developmentTonnes = { status: 'AVAILABLE', hostRockDensity: 2.5, reason: null }
    dense.series = { ...dense.series!, developmentTonnes: line(0, 37500) }
    expect(text(render(45, { playback: dense }))).toContain('Development tonnes 22,500 t')
  })

  it('a zero that IS the plan is shown as zero', () => {
    const none = playback(true)
    none.series = { ...none.series!, backfillM3: line(0, 0), cementedBackfillM3: line(0, 0) }
    expect(text(render(45, { playback: none }))).toContain('Backfill 0 m³')
  })
})

describe('figures of another schedule are not shown', () => {
  it('a playback computed from another timeline than the one drawn shows no number', () => {
    const html = render(45, { timelineRevision: 'fingerprint-2' })
    expect(html).toContain('data-testid="fourd-other-schedule"')
    expect(html).not.toContain('fourd-as-of')
    expect(html).not.toContain('3,000 t')
    expect(html).not.toContain('fourd-chart')
    expect(render(45, { timelineRevision: null })).toContain('fourd-other-schedule')
  })

  it('a playback priced with other assumptions than the ones on screen shows no number', () => {
    // the assumptions were saved again ('e2') and this answer is of the ones before ('e')
    const html = render(45, { economicsRevision: 'e2' })
    expect(html).toContain('data-testid="fourd-other-economics"')
    expect(html).not.toContain('fourd-as-of')
    expect(html).not.toContain('USD')
    expect(html).not.toContain('fourd-chart')
    // assumptions saved for the first time: the answer without money is not the mine's either
    const bare = render(45, { playback: playback(false), economicsRevision: 'e' })
    expect(bare).toContain('data-testid="fourd-other-economics"')
    expect(bare).not.toContain('fourd-no-money')
    // … and assumptions that are gone: amounts are not shown for a mine without them
    expect(render(45, { economicsRevision: null })).toContain('fourd-other-economics')
    // the same revision on both sides: the figures
    expect(render(45, { economicsRevision: 'e' })).toContain('fourd-as-of')
    expect(render(45, { playback: playback(false), economicsRevision: null })).toContain(
      'fourd-no-money',
    )
  })

  it('charts computed from other files than the figures are withheld, the figures stay', () => {
    const other = series(true, { sources: { ...SOURCES, economicsRevision: 'e2' } })
    const html = render(45, { series: other })
    expect(text(html)).toContain('Production 3,000 t')
    expect(html).toContain('data-testid="fourd-charts-withheld"')
    expect(html).not.toContain('data-testid="fourd-chart"')
  })

  it('an error, a read in flight and a missing schedule each say what they are', () => {
    expect(render(0, { error: 'READ_SNAPSHOT_CHANGED: moved' })).toContain(
      'READ_SNAPSHOT_CHANGED: moved',
    )
    expect(render(0, { playback: null, loading: true })).toContain('Reading the schedule figures…')
    const missing = playback(true, {
      availability: 'NOT_AVAILABLE',
      reason: 'SOURCE_NOT_AVAILABLE: requires schedule',
      series: null,
      totals: null,
    })
    const html = render(0, { playback: missing })
    expect(html).toContain('SOURCE_NOT_AVAILABLE: requires schedule')
    expect(html).not.toContain('fourd-as-of')
  })
})

describe('the charts — one day axis, the day is a position on it', () => {
  it('draws four charts with a day line each, all at the same position', () => {
    const html = render(45)
    expect(html.match(/data-testid="fourd-chart"/g)).toHaveLength(4)
    // every chart HAS its day axis and its value axis: axes handed to the
    // chart library inside a fragment are silently not drawn under React 19
    expect(html.match(/recharts-xAxis/g)?.length).toBeGreaterThanOrEqual(4)
    expect(html.match(/recharts-yAxis/g)?.length).toBeGreaterThanOrEqual(4)
    expect(html.match(/recharts-cartesian-grid"/g)).toHaveLength(4)
    const lefts = lineLefts(html)
    expect(lefts).toHaveLength(4)
    expect(new Set(lefts).size).toBe(1)
    // day 45 of 75 across the plot area
    expect(lefts[0]).toBeCloseTo(
      FOURD_PLOT.left + (45 / 75) * (FOURD_PLOT.right - FOURD_PLOT.left),
      6,
    )
    // the plot area is the chart box less its axes and margins
    expect(FOURD_PLOT).toEqual({ left: 44, right: 278, top: 4, bottom: 88 })
    expect(html).toContain('data-testid="fourd-day-line" data-day="45"')
  })

  it('moves with the day between two buckets as well as on a boundary', () => {
    const at = (day: number) => lineLefts(render(day))[0] as number
    expect(at(0)).toBe(FOURD_PLOT.left)
    expect(at(END)).toBe(FOURD_PLOT.right)
    expect(at(29.9)).toBeLessThan(at(30))
    expect(at(30)).toBeLessThan(at(30.1))
    expect(at(44)).toBeLessThan(at(45))
    // a day outside the schedule keeps the line on the plot
    expect(at(-20)).toBe(FOURD_PLOT.left)
    expect(at(400)).toBe(FOURD_PLOT.right)
  })

  it('dims the days after the current one, inside the plot area only', () => {
    const html = render(45)
    const veil =
      /data-testid="fourd-future"[^>]*style="left:([\d.]+)px;width:([\d.]+)px;top:(\d+)px;height:(\d+)px/.exec(
        html,
      )
    expect(veil).not.toBeNull()
    const [left, width, top, height] = (veil ?? []).slice(1).map(Number) as [
      number,
      number,
      number,
      number,
    ]
    expect(left).toBeCloseTo(lineLefts(html)[0] as number, 6)
    expect(left + width).toBeCloseTo(FOURD_PLOT.right, 6)
    expect(top).toBe(FOURD_PLOT.top)
    expect(top + height).toBe(FOURD_PLOT.bottom)
    // on the last day nothing is left to dim
    expect(render(END)).toMatch(/data-testid="fourd-future"[^>]*width:0(px)?;/)
  })

  it('says that a bar is a whole bucket and which bucket the day falls in', () => {
    const shown = text(render(45))
    expect(shown).toContain('Development excavation per 30-day bucket (m³)')
    expect(shown).toContain('Production per 30-day bucket (t)')
    expect(shown).toContain('Cost and revenue per 30-day bucket (USD)')
    expect(shown).toContain('Net cashflow, cumulative to each day (USD)')
    expect(shown).toContain('the bucket the day falls in (day 30 to 60) is only partly elapsed')
    // the last bucket of the grid is cut at the schedule's own last day
    expect(text(render(70))).toContain('(day 60 to 75)')
    expect(shown).toContain(playback().disclaimer)
  })
})

describe('the Cut & Fill fill cycles of the day (E1)', () => {
  it('are shown only for a PANEL_LIFT_V2 schedule', () => {
    const plain = render(45)
    expect(plain).not.toContain('fourd-fill-cycles')
    const html = render(45, {
      fillCycles: { total: 84, notStarted: 60, open: 3, filledNotReleased: 2, released: 19 },
    })
    expect(html).toContain('data-testid="fourd-fill-cycles"')
    expect(html).toContain('19 released · 2 filled, curing · 3 open · 60 not started')
    expect(html).toContain('before its fill cycle is released')
  })
})
