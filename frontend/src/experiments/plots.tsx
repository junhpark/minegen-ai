/**
 * Phase 24D — the two plots of a comparison, hand-drawn (no chart library is
 * loaded for them): a two-axis what-if as a grid of cells, and a design
 * comparison as points of mine duration against Planning NPV.
 *
 * Both are pictures of the TABLE beside them: every mark is one row, a mark
 * is selected exactly as its row is, the baseline is marked by a fixed badge
 * (a selection is an outline — the two never look alike), and a row without
 * a number is never drawn as one. Every mark is a button a keyboard reaches.
 */
import { tr } from '@/i18n/t'
import { FACTOR_LABEL, type Heatmap, type Metric, type Scatter } from './model'
import { fmt1, fmt2, metricUnit, tickText } from './readouts'

/** a cell's value, with the decimals the grid's own range needs for two cells
 * that differ to read differently */
function metricText(metric: Metric, value: number | null, decimals: number): string {
  if (value === null) return '—'
  return tickText(metric === 'planningNpv' ? value / 1e6 : value, 10 ** -decimals)
}

/** decimals for a grid: two for a range of a unit or more, more for a narrower one */
function gridDecimals(metric: Metric, low: number | null, high: number | null): number {
  const scale = metric === 'planningNpv' ? 1e6 : 1
  const range = low === null || high === null ? 0 : (high - low) / scale
  const floor = metric === 'planningNpv' ? 2 : 1
  if (!(range > 0)) return floor
  return Math.min(6, Math.max(floor, Math.ceil(-Math.log10(range)) + 2))
}

export function HeatmapPlot(p: {
  map: Heatmap
  metric: Metric
  currency: string | null
  selectedCaseId: string | null
  onSelect: (caseId: string) => void
}) {
  const { map } = p
  const decimals = gridDecimals(p.metric, map.low, map.high)
  return (
    <div
      className="grid w-full max-w-[640px] gap-1 text-center"
      style={{
        gridTemplateColumns: `56px repeat(${String(map.columnValues.length)}, minmax(0, 1fr))`,
      }}
      role="group"
      aria-label={`${tr(FACTOR_LABEL[map.rowKey])} × ${tr(FACTOR_LABEL[map.columnKey])}`}
      data-testid="experiment-heatmap"
    >
      <span className="text-[10px] text-mute">×</span>
      {map.columnValues.map((value) => (
        <span key={`c-${String(value)}`} className="readout text-[11px] text-chalk-dim">
          {String(value)}
        </span>
      ))}
      {map.cells.map((cells, i) => [
        <span key={`r-${String(i)}`} className="readout self-center text-[11px] text-chalk-dim">
          {String(map.rowValues[i])}
        </span>,
        ...cells.map((cell, j) => {
          const selected = cell.row.caseId === p.selectedCaseId
          const lightness = cell.level === null ? 12 : 16 + 20 * cell.level
          return (
            <button
              key={cell.row.caseId}
              type="button"
              onClick={() => p.onSelect(cell.row.caseId)}
              aria-pressed={selected}
              data-testid="experiment-heat-cell"
              data-case={cell.row.caseId}
              data-ordinal={cell.row.ordinal}
              aria-label={`${tr(FACTOR_LABEL[map.rowKey])} ${String(map.rowValues[i])}, ${tr(
                FACTOR_LABEL[map.columnKey],
              )} ${String(map.columnValues[j])}: ${
                cell.value === null
                  ? tr('no number')
                  : `${metricText(p.metric, cell.value, decimals)} ${metricUnit(p.metric, p.currency)}`
              }`}
              className={`relative rounded px-1 py-2 text-[12px] text-chalk outline-offset-2 ${
                selected ? 'outline outline-2 outline-lamp' : ''
              }`}
              style={{
                background:
                  cell.level === null
                    ? 'var(--color-rock-800)'
                    : `hsl(185 39% ${String(lightness)}%)`,
              }}
            >
              <span className="readout block">{metricText(p.metric, cell.value, decimals)}</span>
              <span className="plate block text-[9.5px] text-chalk-dim">
                {cell.row.baseline ? tr('Baseline') : `#${String(cell.row.ordinal)}`}
              </span>
            </button>
          )
        }),
      ])}
    </div>
  )
}

const W = 720
const H = 250
const LEFT = 64
const RIGHT = 24
const TOP = 30
const BOTTOM = 40

export function ScatterPlot(p: {
  scatter: Scatter
  currency: string | null
  selectedCaseId: string | null
  onSelect: (caseId: string) => void
}) {
  const { x, y, points } = p.scatter
  const xStep = (x.ticks[1] ?? x.high) - (x.ticks[0] ?? x.low)
  const yStep = (y.ticks[1] ?? y.high) - (y.ticks[0] ?? y.low)
  const px = (value: number): number =>
    LEFT + ((value - x.low) / (x.high - x.low || 1)) * (W - LEFT - RIGHT)
  const py = (value: number): number =>
    H - BOTTOM - ((value - y.low) / (y.high - y.low || 1)) * (H - TOP - BOTTOM)
  return (
    <svg
      viewBox={`0 0 ${String(W)} ${String(H)}`}
      className="block w-full"
      role="group"
      aria-label={tr('Mine duration against Planning NPV')}
      data-testid="experiment-scatter"
    >
      {y.ticks.map((tick) => (
        <g key={`y-${String(tick)}`}>
          <path
            d={`M${String(LEFT)} ${String(py(tick))}H${String(W - RIGHT)}`}
            stroke="var(--color-rock-700)"
          />
          <text
            x={LEFT - 8}
            y={py(tick) + 4}
            textAnchor="end"
            fontSize="11"
            fill="var(--color-chalk-dim)"
          >
            {tickText(tick / 1e6, yStep / 1e6)}
          </text>
        </g>
      ))}
      {x.ticks.map((tick) => (
        <text
          key={`x-${String(tick)}`}
          x={px(tick)}
          y={H - BOTTOM + 16}
          textAnchor="middle"
          fontSize="11"
          fill="var(--color-chalk-dim)"
        >
          {tickText(tick, xStep)}
        </text>
      ))}
      <text
        x={(W + LEFT - RIGHT) / 2}
        y={H - 6}
        textAnchor="middle"
        fontSize="11"
        fill="var(--color-mute)"
      >
        {`${tr('Mine duration')} (d)`}
      </text>
      <text x={12} y={13} fontSize="11" fill="var(--color-mute)">
        {`${tr('Planning NPV')} (${metricUnit('planningNpv', p.currency)})`}
      </text>
      {points.map((point) => {
        const selected = point.row.caseId === p.selectedCaseId
        const label = `${point.row.title}${point.row.baseline ? ` · ${tr('Baseline')}` : ''}`
        return (
          <g
            key={point.row.caseId}
            role="button"
            tabIndex={0}
            aria-pressed={selected}
            aria-label={`${label}: ${fmt1(point.x)} d, ${fmt2(point.y / 1e6)} ${metricUnit(
              'planningNpv',
              p.currency,
            )}`}
            data-testid="experiment-scatter-point"
            data-case={point.row.caseId}
            className="cursor-pointer focus:outline-none"
            onClick={() => p.onSelect(point.row.caseId)}
            onKeyDown={(event) => {
              if (event.key === 'Enter' || event.key === ' ') {
                event.preventDefault()
                p.onSelect(point.row.caseId)
              }
            }}
          >
            {/* the selection: an outline, whatever the mark is */}
            <circle
              cx={px(point.x)}
              cy={py(point.y)}
              r={14}
              fill="none"
              stroke={selected ? 'var(--color-lamp)' : 'transparent'}
              strokeWidth={2}
            />
            {/* the baseline: a filled mark, fixed — a selection never changes it */}
            <circle
              cx={px(point.x)}
              cy={py(point.y)}
              r={6.5}
              stroke="var(--color-ore)"
              strokeWidth={2.5}
              fill={point.row.baseline ? 'var(--color-ore)' : 'var(--color-rock-800)'}
            />
            <text
              x={px(point.x) + (px(point.x) > W * 0.66 ? -18 : 18)}
              y={py(point.y) + 4}
              textAnchor={px(point.x) > W * 0.66 ? 'end' : 'start'}
              fontSize="12"
              fill="var(--color-chalk)"
            >
              {point.row.candidate !== null && point.row.candidate.rank !== null
                ? `#${String(point.row.candidate.rank)}${point.row.baseline ? ` · ${tr('Baseline')}` : ''}`
                : label}
            </text>
          </g>
        )
      })}
    </svg>
  )
}
