/**
 * Phase 24E (rule 239) — the plot of two objectives: the same hand-drawn
 * scatter as the comparison of a run (no chart library is loaded for it),
 * for any two objectives the backend answers.
 *
 * It is a picture of the TABLE beside it: every mark is one row. Both axes
 * run the way the stored numbers do — which way is better is written in the
 * axis title. A state is a SHAPE and a word as well as a colour (filled
 * disc: non-dominated; ring: dominated; square: not judged; cross: outside
 * the conditions); the baseline is a frame and the word; a selection is a
 * ring of its own — the three never look alike. No line joins two marks:
 * nothing between two cases was evaluated. Every case is a button a
 * keyboard reaches, also when several are at the same place.
 */
import { tr } from '@/i18n/t'
import type { ObjectiveAxis } from '@/types/experiments'
import {
  axisScale,
  MARK_LABEL,
  nextInStack,
  OBJECTIVE_LABEL,
  rowTitle,
  type ObjectiveMark,
  type ObjectivePoint,
  type ObjectiveScatter,
} from './objectives'
import { axisTitle, axisUnit, tickText } from './readouts'

const W = 720
const H = 300
const LEFT = 70
const RIGHT = 26
const TOP = 34
const BOTTOM = 46
/** how far from its place a mark answers a pointer — no further than its own
 * shape reaches, so that a neighbour is not answered for */
const HIT = 9

/** the shape of a state — the same in the plot, its legend and the table */
export function MarkShape(p: { mark: ObjectiveMark; cx: number; cy: number; r?: number }) {
  const r = p.r ?? 6.5
  if (p.mark === 'OUTSIDE' || p.mark === 'UNAVAILABLE') {
    const d = r * 0.8
    return (
      <path
        d={`M${String(p.cx - d)} ${String(p.cy - d)}L${String(p.cx + d)} ${String(p.cy + d)}M${String(
          p.cx - d,
        )} ${String(p.cy + d)}L${String(p.cx + d)} ${String(p.cy - d)}`}
        stroke="var(--color-mute)"
        strokeWidth={2}
        strokeDasharray={p.mark === 'UNAVAILABLE' ? '2 2' : undefined}
        fill="none"
      />
    )
  }
  if (p.mark === 'UNJUDGED') {
    return (
      <rect
        x={p.cx - r * 0.85}
        y={p.cy - r * 0.85}
        width={r * 1.7}
        height={r * 1.7}
        stroke="var(--color-chalk-dim)"
        strokeWidth={2}
        fill="var(--color-rock-800)"
      />
    )
  }
  return (
    <circle
      cx={p.cx}
      cy={p.cy}
      r={r}
      stroke={p.mark === 'NON_DOMINATED' ? 'var(--color-lamp)' : 'var(--color-ore)'}
      strokeWidth={2.5}
      fill={p.mark === 'NON_DOMINATED' ? 'var(--color-lamp)' : 'var(--color-rock-800)'}
    />
  )
}

/** a state as a small shape beside its name (the table and the legend) */
export function MarkBadge({ mark }: { mark: ObjectiveMark }) {
  return (
    <span className="inline-flex items-center gap-1.5 whitespace-nowrap" data-mark={mark}>
      <svg viewBox="0 0 16 16" width={13} height={13} aria-hidden="true" className="shrink-0">
        <MarkShape mark={mark} cx={8} cy={8} r={5.5} />
      </svg>
      {tr(MARK_LABEL[mark])}
    </span>
  )
}

function shortTitle(text: string): string {
  return text.length > 26 ? `${text.slice(0, 25)}…` : text
}

export function ObjectivesPlot(p: {
  scatter: ObjectiveScatter
  x: ObjectiveAxis
  y: ObjectiveAxis
  selectedCaseId: string | null
  onSelect: (caseId: string) => void
  /** the table that says the same in words */
  describedBy: string
}) {
  const { x, y, points } = p.scatter
  const xScale = axisScale(p.x.unitKind)
  const yScale = axisScale(p.y.unitKind)
  const xStep = (x.ticks[1] ?? x.high) - (x.ticks[0] ?? x.low)
  const yStep = (y.ticks[1] ?? y.high) - (y.ticks[0] ?? y.low)
  const px = (value: number): number =>
    LEFT + ((value - x.low) / (x.high - x.low || 1)) * (W - LEFT - RIGHT)
  const py = (value: number): number =>
    H - BOTTOM - ((value - y.low) / (y.high - y.low || 1)) * (H - TOP - BOTTOM)
  const valueText = (point: ObjectivePoint): string =>
    `${tickText(point.x / xScale, xStep / xScale / 100)} ${axisUnit(p.x)}, ${tickText(
      point.y / yScale,
      yStep / yScale / 100,
    )} ${axisUnit(p.y)}`
  // The points stay in the order of the run, whatever is selected: a point is
  // a button, and a button that moved to the end of the picture each time it
  // was chosen took its place in the Tab order with it. What shows the
  // selection is drawn LAST, in a layer that is no button and takes no pointer.
  const chosen = points.find((point) => point.row.caseId === p.selectedCaseId) ?? null
  return (
    <svg
      viewBox={`0 0 ${String(W)} ${String(H)}`}
      className="block w-full"
      role="group"
      aria-label={`${tr(OBJECTIVE_LABEL[p.x.key])} × ${tr(OBJECTIVE_LABEL[p.y.key])}`}
      aria-describedby={p.describedBy}
      data-testid="objectives-plot"
      data-x={p.x.key}
      data-y={p.y.key}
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
            data-testid="objectives-tick-y"
            data-value={tick / yScale}
          >
            {tickText(tick / yScale, yStep / yScale)}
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
          data-testid="objectives-tick-x"
          data-value={tick / xScale}
        >
          {tickText(tick / xScale, xStep / xScale)}
        </text>
      ))}
      {/* where an axis runs through zero: a value below it is drawn below it */}
      {y.zero ? (
        <path
          d={`M${String(LEFT)} ${String(py(0))}H${String(W - RIGHT)}`}
          stroke="var(--color-chalk-dim)"
          strokeDasharray="4 3"
          data-testid="objectives-plot-zero-y"
        />
      ) : null}
      {x.zero ? (
        <path
          d={`M${String(px(0))} ${String(TOP)}V${String(H - BOTTOM)}`}
          stroke="var(--color-chalk-dim)"
          strokeDasharray="4 3"
          data-testid="objectives-plot-zero-x"
        />
      ) : null}
      <text
        x={(W + LEFT - RIGHT) / 2}
        y={H - 8}
        textAnchor="middle"
        fontSize="11"
        fill="var(--color-mute)"
        data-testid="objectives-plot-x-title"
      >
        {axisTitle(p.x)}
      </text>
      <text
        x={12}
        y={14}
        fontSize="11"
        fill="var(--color-mute)"
        data-testid="objectives-plot-y-title"
      >
        {axisTitle(p.y)}
      </text>
      {points.map((point) => {
        const selected = point.row.caseId === p.selectedCaseId
        const cx = px(point.x)
        const cy = py(point.y)
        const title = rowTitle(point.row)
        const first = point.stack[0] === point.row.caseId
        const right = cx > W * 0.66
        const label = `#${String(point.row.ordinal)} ${title}${
          point.row.baseline ? ` · ${tr('Baseline')}` : ''
        } · ${tr(MARK_LABEL[point.mark])}: ${valueText(point)}${
          point.stack.length > 1
            ? ` · ${tr('{n} cases at this place', { n: point.stack.length })}`
            : ''
        }`
        return (
          <g
            key={point.row.caseId}
            role="button"
            tabIndex={0}
            aria-pressed={selected}
            aria-label={label}
            data-testid="objectives-point"
            data-case={point.row.caseId}
            data-ordinal={point.row.ordinal}
            data-mark={point.mark}
            data-stack={point.stack.length}
            data-selected={selected}
            className="cursor-pointer focus:outline-none focus-visible:[&>circle:first-of-type]:stroke-chalk"
            // a click on a place where several cases are selects the next of them
            onClick={() => p.onSelect(nextInStack(point.stack, p.selectedCaseId))}
            onKeyDown={(event) => {
              if (event.key === 'Enter' || event.key === ' ') {
                event.preventDefault()
                p.onSelect(point.row.caseId)
              }
            }}
          >
            <title>{label}</title>
            {/* where the keyboard is: a ring, shown only while the point has
                the focus. It is wider than the mark, so it takes no click: a
                ring that is not even shown must not answer for the case
                beside it */}
            <circle
              cx={cx}
              cy={cy}
              r={14}
              fill="none"
              stroke="transparent"
              strokeWidth={2}
              pointerEvents="none"
            />
            {/* what a pointer hits: the place of the mark, whatever its shape */}
            <circle cx={cx} cy={cy} r={HIT} fill="transparent" data-testid="objectives-point-hit" />
            {/* the baseline: a frame — never the selection, never a state */}
            {point.row.baseline ? (
              <rect
                x={cx - 10}
                y={cy - 10}
                width={20}
                height={20}
                fill="none"
                stroke="var(--color-chalk)"
                strokeDasharray="3 2"
                pointerEvents="none"
                data-testid="objectives-point-baseline"
              />
            ) : null}
            <MarkShape mark={point.mark} cx={cx} cy={cy} />
            {first && point.stack.length > 1 ? (
              <text
                x={cx + 9}
                y={cy - 9}
                fontSize="11"
                fill="var(--color-chalk)"
                pointerEvents="none"
                data-testid="objectives-point-stack"
              >
                ×{String(point.stack.length)}
              </text>
            ) : null}
            {!selected && point.row.baseline && first ? (
              <text
                x={cx + (right ? -18 : 18)}
                y={cy + 18}
                textAnchor={right ? 'end' : 'start'}
                fontSize="12"
                fill="var(--color-chalk)"
                pointerEvents="none"
              >
                {tr('Baseline')}
              </text>
            ) : null}
          </g>
        )
      })}
      {chosen !== null ? (
        <g
          aria-hidden="true"
          pointerEvents="none"
          data-testid="objectives-selection"
          data-case={chosen.row.caseId}
        >
          {/* the selection: a ring and the name, over every mark — the mark
              itself is drawn again so that a neighbour does not cover it */}
          <circle
            cx={px(chosen.x)}
            cy={py(chosen.y)}
            r={14}
            fill="none"
            stroke="var(--color-lamp)"
            strokeWidth={2}
          />
          <MarkShape mark={chosen.mark} cx={px(chosen.x)} cy={py(chosen.y)} />
          <text
            x={px(chosen.x) + (px(chosen.x) > W * 0.66 ? -18 : 18)}
            y={py(chosen.y) + 4}
            textAnchor={px(chosen.x) > W * 0.66 ? 'end' : 'start'}
            fontSize="12"
            fill="var(--color-chalk)"
          >
            {`#${String(chosen.row.ordinal)} ${shortTitle(rowTitle(chosen.row))}`}
          </text>
        </g>
      ) : null}
    </svg>
  )
}

/** what each shape means, for the states this answer has */
export function PlotLegend({ marks, baseline }: { marks: ObjectiveMark[]; baseline: boolean }) {
  return (
    <ul
      className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-[10.5px] text-chalk-dim"
      data-testid="objectives-legend"
    >
      {marks.map((mark) => (
        <li key={mark}>
          <MarkBadge mark={mark} />
        </li>
      ))}
      {baseline ? (
        <li className="inline-flex items-center gap-1.5">
          <svg viewBox="0 0 16 16" width={13} height={13} aria-hidden="true">
            <rect
              x={2}
              y={2}
              width={12}
              height={12}
              fill="none"
              stroke="var(--color-chalk)"
              strokeDasharray="3 2"
            />
          </svg>
          {tr('Baseline')}
        </li>
      ) : null}
      <li className="inline-flex items-center gap-1.5">
        <svg viewBox="0 0 16 16" width={13} height={13} aria-hidden="true">
          <circle cx={8} cy={8} r={6.5} fill="none" stroke="var(--color-lamp)" strokeWidth={2} />
        </svg>
        {tr('Selected case')}
      </li>
    </ul>
  )
}
