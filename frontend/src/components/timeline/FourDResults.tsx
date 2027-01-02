import { useQuery } from '@tanstack/react-query'
import { memo, useMemo } from 'react'
import { Area, AreaChart, CartesianGrid, Line, LineChart, Tooltip, XAxis, YAxis } from 'recharts'
import { api, ApiError } from '@/api/client'
import { cubic, fmt0, fmt1, money, tonnes } from '@/components/panels/analysisFormat'
import { Metrics } from '@/components/ui/MetricRow'
import { useScenarioStore } from '@/stores/scenarioStore'
import { useTimelineStore } from '@/stores/timelineStore'
import { bucketSteps, dayTicks, dayToX, stepAtDay, type BucketStep } from '@/timeline/dayAxis'
import { fillCycleCountsAt, type FillCycleCounts } from '@/timeline/fillCycles'
import {
  curveOf,
  playbackAt,
  playbackMatches,
  playbackPricedWith,
  type CurvePoint,
} from '@/timeline/playbackSeries'
import type { AnalysisSources, PlaybackPayload, TimeseriesPayload } from '@/types/analysis'
import {
  AXIS_HEIGHT,
  AXIS_WIDTH,
  CHART_HEIGHT,
  CHART_MARGIN,
  CHART_WIDTH,
  FOURD_PLOT,
} from './fourdChartLayout'
import { tr } from '@/i18n/t'

/**
 * Acceptance C2 — the 4D STATUS & RESULTS card, on the SAME day as the
 * geometry beside it.
 *
 * The figures are the backend playback (`GET …/analysis/playback`) read AT
 * `currentDay` — what has been developed, mined, filled, spent and earned by
 * that day, the events of the day included (the initial capital on day 0).
 * They used to be the running total at the end of the last COMPLETE 30-day
 * bucket: up to a bucket behind the geometry, and short of the mine totals on
 * the last day of a schedule that does not end on a bucket boundary. Reading
 * a day is a lookup (`timeline/playbackSeries.ts`): nothing is requested,
 * re-summed or re-priced while the day moves.
 *
 * The charts are the bucketed time series (`GET …/analysis/timeseries`) over
 * ONE numeric day axis, built once per payload. The current day is a line at
 * its own position — between two buckets as well as on a boundary — and the
 * days after it are dimmed; both are an overlay moved per frame, so the
 * charts themselves are not rebuilt while the schedule plays.
 *
 * Figures of another schedule than the one on screen are not shown: the
 * playback names the timeline it was computed from, and the charts are drawn
 * only from the same files as the figures.
 *
 * The planning economics are part of that identity. The revision of the saved
 * assumptions (the cache entry the Analysis editor replaces on a save) is in
 * the key of both reads, so amounts priced with the assumptions before a save
 * are not shown while the new ones are read, and an answer that arrives late
 * fills an entry nothing draws; a playback that names another revision than
 * the one on screen shows no figure.
 */
export function FourDResults() {
  const scene = useScenarioStore((s) => s.scene)
  const epoch = useScenarioStore((s) => s.epoch)
  const currentDay = useTimelineStore((s) => s.currentDay)
  const scenarioId = scene?.scenarioId ?? null
  const timelineRevision = scene?.timeline?.sourceRevision ?? null
  const ready = scene?.timeline?.status === 'SUCCESS'
  // the SAME cache entry the Analysis container reads and replaces on a save
  const config = useQuery({
    queryKey: ['economics-config', epoch, scenarioId],
    queryFn: () => api.getEconomicsConfig(scenarioId ?? ''),
    enabled: scenarioId !== null && ready,
    retry: false,
  })
  const economicsKnown = config.data !== undefined
  const revision = config.data?.revision ?? null
  const series = useQuery({
    queryKey: ['analysis-timeseries', epoch, scenarioId, timelineRevision, revision],
    queryFn: () => api.getTimeseries(scenarioId ?? ''),
    enabled: scenarioId !== null && ready && economicsKnown,
    retry: false,
  })
  // ONE read per schedule and set of assumptions: the day moves without another request
  const playback = useQuery({
    queryKey: ['analysis-playback', epoch, scenarioId, timelineRevision, revision],
    queryFn: () => api.getPlayback(scenarioId ?? ''),
    enabled: scenarioId !== null && ready && economicsKnown,
    retry: false,
  })
  const text = (err: unknown): string | null =>
    err instanceof ApiError
      ? `${err.code}: ${err.message}`
      : err instanceof Error
        ? err.message
        : null
  return (
    <section
      className="flex flex-col gap-2 border-b border-rock-700 px-4 py-3"
      data-testid="fourd-results"
    >
      <h3 className="plate text-[12px] text-chalk-dim">{tr('4D results')}</h3>
      <FourDResultsBody
        playback={playback.data ?? null}
        series={series.data ?? null}
        timelineRevision={timelineRevision}
        economicsRevision={revision}
        currentDay={currentDay}
        loading={(config.isPending || playback.isPending || series.isPending) && ready}
        error={text(config.error) ?? text(playback.error) ?? text(series.error)}
        fillCycles={ready ? fillCycleCountsAt(scene?.timeline, currentDay) : null}
      />
    </section>
  )
}

const sameSources = (a: AnalysisSources, b: AnalysisSources): boolean =>
  a.scenarioRevision === b.scenarioRevision &&
  a.networkRevision === b.networkRevision &&
  a.productionRevision === b.productionRevision &&
  a.timelineRevision === b.timelineRevision &&
  a.economicsRevision === b.economicsRevision

export interface FourDResultsBodyProps {
  playback: PlaybackPayload | null
  series: TimeseriesPayload | null
  /** `sourceRevision` of the timeline the scene draws */
  timelineRevision: string | null
  /** revision of the planning economics assumptions on screen (null: none saved) */
  economicsRevision: string | null
  currentDay: number
  loading: boolean
  error: string | null
  /** E1 (rule 232): the Cut & Fill PANEL_LIFT_V2 cycles on `currentDay`
   * (`timeline/fillCycles.ts`); null for every other schedule */
  fillCycles?: FillCycleCounts | null
}

export function FourDResultsBody({
  playback,
  series,
  timelineRevision,
  economicsRevision,
  currentDay,
  loading,
  error,
  fillCycles = null,
}: FourDResultsBodyProps) {
  if (error) {
    return (
      <p role="alert" className="text-[11px] text-danger">
        {error}
      </p>
    )
  }
  if (!playback) {
    return (
      <p className="text-[11px] text-mute">{loading ? tr('Reading the schedule figures…') : '—'}</p>
    )
  }
  if (!playbackMatches(playback, timelineRevision)) {
    // computed from another timeline than the one drawn: no figure of it is shown
    return (
      <p className="text-[11px] text-warn" data-testid="fourd-other-schedule">
        {tr(
          'These figures were computed for another schedule than the one on screen and are not shown. Reload the mine to read both from the same files.',
        )}
      </p>
    )
  }
  if (!playbackPricedWith(playback, economicsRevision)) {
    // priced with other assumptions than the ones on screen: no figure of it is shown
    return (
      <p className="text-[11px] text-warn" data-testid="fourd-other-economics">
        {tr(
          'These figures were priced with other planning economics assumptions than the ones on screen and are not shown. Reload the mine to read both from the same files.',
        )}
      </p>
    )
  }
  if (playback.availability !== 'AVAILABLE' || playback.series === null) {
    return <p className="text-[11px] text-mute">{playback.reason}</p>
  }
  const asOf = playbackAt(playback, currentDay)
  const code = playback.economics.currencyCode
  const totals = playback.totals
  const start = playback.startDay ?? 0
  const end = playback.endDay ?? 0
  // no money: said once, with the backend's reason — never a zero
  const noMoney =
    playback.series.cost === null
      ? (playback.economics.reason ?? tr('Planning economics is not available.'))
      : null
  const charts = series && sameSources(series.sources, playback.sources) ? series : null
  return (
    <>
      <div data-testid="fourd-as-of" data-day={currentDay}>
        <p className="plate mb-1 text-[11px] text-chalk-dim">
          {tr('Up to day {day} of {end}', { day: fmt1(currentDay), end: fmt1(end) })}
        </p>
        <Metrics
          rows={[
            {
              label: 'Development',
              value: asOf
                ? tr('{length} m · {volume} excavated development rock', {
                    length: fmt0(asOf.developmentLengthM),
                    volume: cubic(asOf.developmentExcavationM3),
                  })
                : null,
            },
            {
              label: 'Development tonnes',
              value:
                asOf && asOf.developmentTonnes !== null
                  ? tonnes(asOf.developmentTonnes)
                  : playback.developmentTonnes.status === 'NOT_CONFIGURED'
                    ? 'NOT_CONFIGURED (no host-rock density)'
                    : null,
            },
            { label: 'Production', value: asOf ? tonnes(asOf.productionTonnes) : null },
            {
              label: 'Backfill',
              value: asOf
                ? asOf.cementedBackfillM3 > 0
                  ? tr('{total} ({cemented} cemented)', {
                      total: cubic(asOf.backfillM3),
                      cemented: cubic(asOf.cementedBackfillM3),
                    })
                  : cubic(asOf.backfillM3)
                : null,
            },
            asOf && asOf.cost !== null ? { label: 'Cost', value: money(asOf.cost, code) } : null,
            asOf && asOf.revenue !== null
              ? { label: 'Revenue', value: money(asOf.revenue, code) }
              : null,
            asOf && asOf.netCashflow !== null
              ? { label: 'Net cashflow (undiscounted)', value: money(asOf.netCashflow, code) }
              : null,
            fillCycles
              ? {
                  label: 'Fill cycles',
                  value: (
                    <span data-testid="fourd-fill-cycles">
                      {tr(
                        '{released} released · {filled} filled, curing · {open} open · {waiting} not started',
                        {
                          released: fillCycles.released,
                          filled: fillCycles.filledNotReleased,
                          open: fillCycles.open,
                          waiting: fillCycles.notStarted,
                        },
                      )}
                    </span>
                  ),
                }
              : null,
          ]}
        />
        {noMoney ? (
          <p className="mt-1 text-[10px] text-mute" data-testid="fourd-no-money">
            {tr('Cost, revenue and net cashflow are not shown: {reason}', { reason: noMoney })}
          </p>
        ) : null}
        {fillCycles ? (
          <p className="mt-1 text-[10px] text-mute">
            {tr(
              'A cut can be shown as backfilled before its fill cycle is released: the cycle is released when its one cure ends.',
            )}
          </p>
        ) : null}
        <p className="mt-1 text-[10px] text-mute">
          {tr(
            'The amounts of the plan up to this day, the events of the day included; an amount is spread evenly over the task it belongs to. A plan, not an observation.',
          )}
        </p>
      </div>
      {totals ? (
        <div data-testid="fourd-whole-schedule">
          <p className="plate mb-1 text-[11px] text-chalk-dim">
            {tr('Whole schedule (does not move with the day)')}
          </p>
          <Metrics
            rows={[
              { label: 'Schedule end', value: tr('day {day}', { day: fmt1(end) }) },
              { label: 'Production', value: tonnes(totals.productionTonnes) },
              totals.netCashflow !== null
                ? { label: 'Net cashflow (undiscounted)', value: money(totals.netCashflow, code) }
                : null,
            ]}
          />
        </div>
      ) : null}
      {charts ? (
        <FourDCharts
          series={charts}
          playback={playback}
          start={start}
          end={end}
          currentDay={currentDay}
        />
      ) : (
        <p className="text-[10px] text-mute" data-testid="fourd-charts-withheld">
          {series
            ? tr(
                'The charts were computed from other files than the figures above and are not drawn.',
              )
            : loading
              ? tr('Reading the time series…')
              : ''}
        </p>
      )}
      <p className="text-[10px] text-mute">{playback.disclaimer}</p>
    </>
  )
}

// --------------------------------------------------------------------------- //
// the charts: ONE numeric day axis, built once per payload
// --------------------------------------------------------------------------- //
const CURVE_POINTS = 240
const TICK = { fontSize: 9, fill: '#8f99a3' }
/** value-axis labels that fit the axis: 16K, 1.5M, -600M (the exact figures
 * are in the tooltip and in the readout above) */
const COMPACT = new Intl.NumberFormat('en-US', { notation: 'compact', maximumFractionDigits: 1 })
const TOOLTIP_STYLE = { background: '#1f2328', border: '1px solid #3a3f46', fontSize: 10 }

function FourDCharts({
  series,
  playback,
  start,
  end,
  currentDay,
}: {
  series: TimeseriesPayload
  playback: PlaybackPayload
  start: number
  end: number
  currentDay: number
}) {
  const steps = useMemo(() => bucketSteps(series), [series])
  const net = playback.series?.netCashflow ?? null
  const curve = useMemo(() => (net ? curveOf(net, CURVE_POINTS) : []), [net])
  const ticks = useMemo(() => dayTicks(start, end), [start, end])
  const code = playback.economics.currencyCode
  const inProgress = stepAtDay(steps, currentDay)
  const priced = steps.some((s) => s.cost !== null)
  const bucket = fmt0(series.bucketDays)
  return (
    <div className="flex flex-col gap-2" data-testid="fourd-charts">
      <p className="text-[10px] leading-relaxed text-mute" data-testid="fourd-chart-note">
        {tr(
          'Charts: one day axis for all four. The vertical line is the current day; the days after it are dimmed. A bar is the whole amount planned in its {bucket}-day bucket — the bucket the day falls in (day {from} to {to}) is only partly elapsed, so read the amounts to the day above, not off the bar.',
          {
            bucket,
            from: inProgress ? fmt0(inProgress.day) : '—',
            to: inProgress ? fmt0(inProgress.endDay) : '—',
          },
        )}
      </p>
      <ChartFrame
        title={tr('Development excavation per {bucket}-day bucket (m³)', { bucket })}
        start={start}
        end={end}
        day={currentDay}
      >
        <BucketArea
          steps={steps}
          ticks={ticks}
          start={start}
          end={end}
          dataKey="developmentExcavationM3"
          fill="#8f99a3"
          unit="m³"
        />
      </ChartFrame>
      <ChartFrame
        title={tr('Production per {bucket}-day bucket (t)', { bucket })}
        start={start}
        end={end}
        day={currentDay}
      >
        <BucketArea
          steps={steps}
          ticks={ticks}
          start={start}
          end={end}
          dataKey="productionTonnes"
          fill="#f2c14e"
          unit="t"
        />
      </ChartFrame>
      {priced ? (
        <>
          <ChartFrame
            title={tr('Cost and revenue per {bucket}-day bucket ({currency})', {
              bucket,
              currency: code ?? '',
            })}
            start={start}
            end={end}
            day={currentDay}
          >
            <BucketMoney steps={steps} ticks={ticks} start={start} end={end} code={code} />
          </ChartFrame>
          <ChartFrame
            title={tr('Net cashflow, cumulative to each day ({currency})', {
              currency: code ?? '',
            })}
            start={start}
            end={end}
            day={currentDay}
          >
            <NetCurve curve={curve} ticks={ticks} start={start} end={end} code={code} />
          </ChartFrame>
        </>
      ) : (
        <p className="text-[10px] text-mute">
          {tr('Cost, revenue and cashflow charts need planning economics (Analysis › Economics).')}
        </p>
      )}
    </div>
  )
}

/**
 * One chart with the day cursor over it. The chart (`children`) is memoized
 * on its own data; only this frame's two overlay elements move with the day.
 */
function ChartFrame({
  title,
  start,
  end,
  day,
  children,
}: {
  title: string
  start: number
  end: number
  day: number
  children: React.ReactNode
}) {
  const x = dayToX(day, start, end, FOURD_PLOT)
  return (
    <figure className="readout" data-testid="fourd-chart">
      <figcaption className="text-[10px] text-mute">{title}</figcaption>
      <div className="relative" style={{ width: CHART_WIDTH, height: CHART_HEIGHT }}>
        {children}
        {x === null ? null : (
          <>
            <div
              aria-hidden="true"
              data-testid="fourd-future"
              className="pointer-events-none absolute bg-rock-900/60"
              style={{
                left: x,
                width: FOURD_PLOT.right - x,
                top: FOURD_PLOT.top,
                height: FOURD_PLOT.bottom - FOURD_PLOT.top,
              }}
            />
            <div
              aria-hidden="true"
              data-testid="fourd-day-line"
              data-day={day}
              className="pointer-events-none absolute border-l border-dashed border-lamp"
              style={{
                left: x,
                top: FOURD_PLOT.top,
                height: FOURD_PLOT.bottom - FOURD_PLOT.top,
              }}
            />
          </>
        )}
      </div>
    </figure>
  )
}

const COMMON = { width: CHART_WIDTH, height: CHART_HEIGHT, margin: CHART_MARGIN }

/**
 * The grid and the two axes of a chart, as an ARRAY of direct children. The
 * chart library finds its axes among the chart's own children and does not
 * look inside a fragment under this React (its `react-is` predates the
 * element type React 19 uses): axes handed over in a fragment are silently
 * not drawn — no axis, no grid, no plot offset.
 */
function axes(ticks: number[], start: number, end: number): React.ReactElement[] {
  return [
    <CartesianGrid key="grid" stroke="#3a3f46" strokeDasharray="2 4" />,
    <XAxis
      key="days"
      type="number"
      dataKey="day"
      domain={[start, end]}
      ticks={ticks}
      height={AXIS_HEIGHT}
      allowDataOverflow
      tick={TICK}
      tickLine={false}
      tickFormatter={(v: number) => fmt0(v)}
    />,
    <YAxis
      key="values"
      tick={TICK}
      tickLine={false}
      width={AXIS_WIDTH}
      tickFormatter={(v: number) => COMPACT.format(v)}
    />,
  ]
}

/** "day 30 to 60" — the bucket a tooltip row belongs to */
const bucketLabel = (_: unknown, rows: readonly { payload?: BucketStep }[]): string => {
  const step = rows[0]?.payload
  return step
    ? tr('Bucket: day {from} to {to}', { from: fmt0(step.day), to: fmt0(step.endDay) })
    : ''
}

const BucketArea = memo(function BucketArea({
  steps,
  ticks,
  start,
  end,
  dataKey,
  fill,
  unit,
}: {
  steps: BucketStep[]
  ticks: number[]
  start: number
  end: number
  dataKey: 'developmentExcavationM3' | 'productionTonnes'
  fill: string
  unit: string
}) {
  return (
    <AreaChart {...COMMON} data={steps}>
      {axes(ticks, start, end)}
      <Tooltip
        contentStyle={TOOLTIP_STYLE}
        labelFormatter={bucketLabel}
        formatter={(v: unknown) => [
          typeof v === 'number' ? `${fmt0(v)} ${unit}` : '—',
          tr('whole bucket'),
        ]}
      />
      <Area
        type="stepAfter"
        dataKey={dataKey}
        stroke={fill}
        fill={fill}
        fillOpacity={0.85}
        isAnimationActive={false}
      />
    </AreaChart>
  )
})

const BucketMoney = memo(function BucketMoney({
  steps,
  ticks,
  start,
  end,
  code,
}: {
  steps: BucketStep[]
  ticks: number[]
  start: number
  end: number
  code: string | null
}) {
  return (
    <LineChart {...COMMON} data={steps}>
      {axes(ticks, start, end)}
      <Tooltip
        contentStyle={TOOLTIP_STYLE}
        labelFormatter={bucketLabel}
        formatter={(v: unknown, name: unknown) => [
          typeof v === 'number' ? money(v, code) : '—',
          name === 'cost' ? tr('Cost, whole bucket') : tr('Revenue, whole bucket'),
        ]}
      />
      <Line
        type="stepAfter"
        dataKey="cost"
        stroke="#d9655a"
        dot={false}
        connectNulls={false}
        isAnimationActive={false}
      />
      <Line
        type="stepAfter"
        dataKey="revenue"
        stroke="#7fc97f"
        dot={false}
        connectNulls={false}
        isAnimationActive={false}
      />
    </LineChart>
  )
})

const NetCurve = memo(function NetCurve({
  curve,
  ticks,
  start,
  end,
  code,
}: {
  curve: CurvePoint[]
  ticks: number[]
  start: number
  end: number
  code: string | null
}) {
  return (
    <LineChart {...COMMON} data={curve}>
      {axes(ticks, start, end)}
      <Tooltip
        contentStyle={TOOLTIP_STYLE}
        labelFormatter={(v: unknown) =>
          typeof v === 'number' ? tr('day {day}', { day: fmt1(v) }) : ''
        }
        formatter={(v: unknown) => [
          typeof v === 'number' ? money(v, code) : '—',
          tr('Net cashflow to the day'),
        ]}
      />
      <Line type="linear" dataKey="value" stroke="#f2c14e" dot={false} isAnimationActive={false} />
    </LineChart>
  )
})
