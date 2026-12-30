/**
 * Phase 24D — the comparison of one run: what the selected case is against
 * the baseline, the plot, the table and the selected case in full.
 *
 * Pure presentation over backend values. A difference shown here is the
 * backend's stored `difference` (case − baseline) of THIS run — nothing is
 * subtracted in the browser, and the what-if's own deltas are another
 * meaning and are not shown as it. Sorting and filtering change which rows
 * are LISTED and in what order, never the run, its baseline or a number. A
 * case without a number says why in words; a Planning IRR that is not
 * defined is "Not defined" with its reason, never 0 %. Nothing here calls a
 * case the best, the winner or a recommendation.
 */
import { useLayoutEffect, useRef } from 'react'
import { tr } from '@/i18n/t'
import type { ExperimentDefinition } from '@/types/experiments'
import { detailShown, type CompareState, type PlotKind } from './compareState'
import {
  FACTOR_KEYS,
  FACTOR_LABEL,
  heatmapOf,
  listedRows,
  rowStateLabel,
  scatterOf,
  variedFactors,
  type Layout,
  type Metric,
  type Row,
  type SortKey,
  type StatusFilter,
} from './model'
import { Button, Drawer, Field, Identifier, Tag } from './parts'
import { HeatmapPlot, ScatterPlot } from './plots'
import {
  bytesText,
  daysText,
  factorCell,
  fmt0,
  fmt1,
  fmt2,
  gradientText,
  irrCell,
  irrPointsText,
  metricUnit,
  npvDeltaText,
  npvText,
  signedDaysText,
} from './readouts'

export interface CompareProps {
  definition: ExperimentDefinition
  rows: readonly Row[]
  currency: string | null
  /** the unit of the run's evaluation budget (shown with a budget refusal) */
  budgetUnit: string
  state: CompareState
  onChange: (patch: Partial<CompareState>) => void
  layout: Layout
}

const SELECT =
  'rounded border border-rock-600 bg-rock-900 px-1.5 py-1 text-[11.5px] text-chalk focus:border-lamp focus:outline-none'

function signedMillions(value: number | null | undefined): string {
  if (value === null || value === undefined) return '—'
  return `${value > 0 ? '+' : value < 0 ? '−' : '±'}${fmt2(Math.abs(value) / 1e6)}`
}

/** Move the keyboard back to the selected row after its detail was closed —
 * or, when a filter hides that row, to the button that opens the detail. */
function focusSelectedRow(): void {
  if (typeof document === 'undefined') return
  const target =
    document.querySelector<HTMLElement>(
      '[data-testid="experiment-row"][data-selected="true"] [data-testid="experiment-row-select"]',
    ) ?? document.querySelector<HTMLElement>('[data-testid="experiment-detail-open"]')
  target?.focus()
}

function SummaryCard(p: { label: string; value: string; unit: string; note: string; id: string }) {
  return (
    <div
      className="min-w-0 rounded-md border border-rock-700 bg-rock-900/60 px-3 py-2"
      data-testid="experiment-summary-card"
      data-card={p.id}
    >
      <p className="plate text-[10px] text-mute">{tr(p.label)}</p>
      <p className="mt-1 flex items-baseline gap-1.5">
        <span className="readout text-[19px] text-chalk">{p.value}</span>
        <span className="text-[10.5px] text-chalk-dim">{p.unit}</span>
      </p>
      <p className="mt-0.5 text-[11px] text-chalk-dim">{p.note}</p>
    </div>
  )
}

/** the selected case against the baseline — the three numbers a reader wants first */
export function Summary({ row, currency }: { row: Row | null; currency: string | null }) {
  const outcome = row?.outcome ?? null
  const difference = row?.difference ?? null
  const versus = (text: string): string =>
    row === null
      ? '—'
      : row.baseline
        ? tr('This is the baseline')
        : difference === null
          ? (row.reason ?? '—')
          : `${tr('vs baseline')} ${text}`
  return (
    <div className="grid grid-cols-1 gap-2 sm:grid-cols-3" data-testid="experiment-summary">
      <SummaryCard
        id="planningNpv"
        label="Planning NPV"
        value={outcome?.planningNpv == null ? '—' : fmt2(outcome.planningNpv / 1e6)}
        unit={metricUnit('planningNpv', currency)}
        note={versus(signedMillions(difference?.planningNpv))}
      />
      <SummaryCard
        id="mineDurationDays"
        label="Mine duration"
        value={outcome?.mineDurationDays == null ? '—' : fmt1(outcome.mineDurationDays)}
        unit={tr('days')}
        note={versus(signedDaysText(difference?.mineDurationDays))}
      />
      <SummaryCard
        id="firstProductionDay"
        label="First production"
        value={outcome?.firstProductionDay == null ? '—' : fmt1(outcome.firstProductionDay)}
        unit={tr('days')}
        note={versus(signedDaysText(difference?.firstProductionDay))}
      />
    </div>
  )
}

function PlotCard(p: CompareProps) {
  const grid = heatmapOf(p.definition, p.rows, p.state.metric, p.state.fixed)
  const plot: PlotKind = grid === null ? 'SCATTER' : p.state.plot
  const scatter = scatterOf(p.rows)
  const shownText = (value: number | null): string =>
    value === null ? '—' : p.state.metric === 'planningNpv' ? fmt2(value / 1e6) : fmt1(value)
  return (
    <section
      className="rounded-md border border-rock-700 bg-rock-900/40 p-3"
      data-testid="experiment-plot"
      data-plot={plot}
    >
      <header className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <h4 className="plate text-[11.5px] text-chalk">
          {plot === 'GRID' && grid !== null
            ? `${tr(FACTOR_LABEL[grid.rowKey])} × ${tr(FACTOR_LABEL[grid.columnKey])}`
            : tr('Mine duration against Planning NPV')}
        </h4>
        <div className="flex flex-wrap items-center gap-2">
          {grid !== null ? (
            <label className="flex items-center gap-1 text-[11px] text-chalk-dim">
              {tr('Plot')}
              <select
                className={SELECT}
                value={plot}
                onChange={(e) => p.onChange({ plot: e.target.value as PlotKind })}
                data-testid="experiment-plot-kind"
              >
                <option value="GRID">{tr('Grid')}</option>
                <option value="SCATTER">{tr('Scatter')}</option>
              </select>
            </label>
          ) : null}
          {plot === 'GRID' ? (
            <label className="flex items-center gap-1 text-[11px] text-chalk-dim">
              {tr('Value')}
              <select
                className={SELECT}
                value={p.state.metric}
                onChange={(e) => p.onChange({ metric: e.target.value as Metric })}
                data-testid="experiment-metric"
              >
                <option value="planningNpv">{tr('Planning NPV')}</option>
                <option value="mineDurationDays">{tr('Mine duration')}</option>
              </select>
            </label>
          ) : null}
        </div>
      </header>
      {plot === 'GRID' && grid !== null ? (
        <>
          {grid.fixed.length > 0 ? (
            <div className="mb-2 flex flex-wrap items-center gap-2" data-testid="experiment-slice">
              <span className="text-[11px] text-chalk-dim">
                {tr('A slice of the experiment at')}
              </span>
              {grid.fixed.map((axis, k) => (
                <label
                  key={axis.key}
                  className="flex items-center gap-1 text-[11px] text-chalk-dim"
                >
                  {tr(FACTOR_LABEL[axis.key])} ×
                  <select
                    className={SELECT}
                    value={axis.index}
                    onChange={(e) => {
                      const fixed = grid.fixed.map((held) => held.index)
                      fixed[k] = Number(e.target.value)
                      p.onChange({ fixed })
                    }}
                    data-testid={`experiment-slice-${String(k)}`}
                  >
                    {axis.values.map((value, index) => (
                      <option key={String(value)} value={index}>
                        {String(value)}
                      </option>
                    ))}
                  </select>
                </label>
              ))}
            </div>
          ) : null}
          <HeatmapPlot
            map={grid}
            metric={p.state.metric}
            currency={p.currency}
            selectedCaseId={p.state.selectedCaseId}
            onSelect={(caseId) => p.onChange({ selectedCaseId: caseId })}
          />
          <p className="mt-2 text-[10.5px] text-mute" data-testid="experiment-plot-legend">
            {tr(
              'Rows: {row}. Columns: {column}. A brighter cell is a larger value: {low} to {high} {unit}.',
              {
                row: tr(FACTOR_LABEL[grid.rowKey]),
                column: tr(FACTOR_LABEL[grid.columnKey]),
                low: shownText(grid.low),
                high: shownText(grid.high),
                unit: metricUnit(p.state.metric, p.currency),
              },
            )}
          </p>
        </>
      ) : scatter.points.length === 0 ? (
        <p
          className="py-6 text-center text-[11.5px] text-chalk-dim"
          data-testid="experiment-plot-empty"
        >
          {tr('No case of this run has both numbers, so there is nothing to plot.')}
        </p>
      ) : (
        <ScatterPlot
          scatter={scatter}
          currency={p.currency}
          selectedCaseId={p.state.selectedCaseId}
          onSelect={(caseId) => p.onChange({ selectedCaseId: caseId })}
        />
      )}
      {plot === 'SCATTER' && scatter.excluded.length > 0 && scatter.points.length > 0 ? (
        <p className="mt-2 text-[10.5px] text-mute" data-testid="experiment-plot-excluded">
          {tr('{n} case(s) are not plotted because they have no number:', {
            n: scatter.excluded.length,
          })}{' '}
          {scatter.excluded.map((e) => `${e.row.title} (${e.reason})`).join(' · ')}
        </p>
      ) : null}
    </section>
  )
}

const TH =
  'plate whitespace-nowrap bg-rock-800 px-2 py-1.5 text-left text-[10px] font-normal text-mute'
const TD = 'readout whitespace-nowrap px-2 py-1.5 text-[11.5px] text-chalk'

function ResultTable(p: CompareProps) {
  const design = p.definition.kind === 'LAYOUT_CANDIDATE'
  const factors = design ? [] : variedFactors(p.rows)
  const listed = listedRows(p.rows, p.state)
  const baseline = p.rows.find((row) => row.baseline) ?? null
  const changed = p.state.sort !== 'ORDER' || p.state.status !== 'ALL' || p.state.search !== ''
  return (
    <section
      className="rounded-md border border-rock-700 bg-rock-900/40"
      data-testid="experiment-results"
    >
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-rock-700 px-3 py-2">
        <h4 className="plate text-[11.5px] text-chalk">
          {tr('Results')}{' '}
          <span className="text-mute" data-testid="experiment-listed-count">
            {tr('{shown} of {all} listed', { shown: listed.length, all: p.rows.length })}
          </span>
        </h4>
        <div className="flex flex-wrap items-center gap-2">
          <input
            type="search"
            value={p.state.search}
            onChange={(e) => p.onChange({ search: e.target.value })}
            placeholder={tr('Find a case')}
            aria-label={tr('Find a case')}
            className={`${SELECT} w-[130px]`}
            data-testid="experiment-search"
          />
          <label className="flex items-center gap-1 text-[11px] text-chalk-dim">
            {tr('Show')}
            <select
              className={SELECT}
              value={p.state.status}
              onChange={(e) => p.onChange({ status: e.target.value as StatusFilter })}
              data-testid="experiment-filter"
            >
              <option value="ALL">{tr('All cases')}</option>
              <option value="WITH_NUMBERS">{tr('With numbers')}</option>
              <option value="WITHOUT_NUMBERS">{tr('Without numbers')}</option>
            </select>
          </label>
          <label className="flex items-center gap-1 text-[11px] text-chalk-dim">
            {tr('Order')}
            <select
              className={SELECT}
              value={p.state.sort}
              onChange={(e) => p.onChange({ sort: e.target.value as SortKey })}
              data-testid="experiment-sort"
            >
              <option value="ORDER">{tr('Experiment order')}</option>
              <option value="NPV_DESC">{tr('Planning NPV, highest first')}</option>
              <option value="DURATION_ASC">{tr('Mine duration, shortest first')}</option>
            </select>
          </label>
          <Button
            onClick={() => p.onChange({ sort: 'ORDER', status: 'ALL', search: '' })}
            disabled={!changed}
            testId="experiment-reset-view"
          >
            {tr('Experiment order, all cases')}
          </Button>
          <Button
            onClick={() => {
              if (baseline === null) return
              // the baseline is shown again if a filter hid it, then selected
              p.onChange({ selectedCaseId: baseline.caseId, status: 'ALL', search: '' })
            }}
            disabled={baseline === null}
            testId="experiment-goto-baseline"
          >
            {tr('Go to the baseline')}
          </Button>
        </div>
      </header>
      <div className="@container max-h-[560px] overflow-auto">
        <table className="w-full border-collapse" data-testid="experiment-table">
          <thead className="sticky top-0 z-[2]">
            <tr className="border-b border-rock-700">
              <th scope="col" className={`${TH} sticky left-0 z-[3]`}>
                {tr('Case')}
              </th>
              {design ? (
                <>
                  <th scope="col" className={TH}>
                    {tr('Rank')}
                  </th>
                  <th scope="col" className={TH}>
                    {tr('Family')}
                  </th>
                  <th scope="col" className={TH}>
                    {tr('Ramp gradient')}
                  </th>
                </>
              ) : (
                factors.map((key) => (
                  <th scope="col" key={key} className={TH}>
                    {tr(FACTOR_LABEL[key])} ×
                  </th>
                ))
              )}
              {[
                'State',
                'Planning NPV',
                'vs baseline',
                'Planning IRR',
                'Mine duration',
                'First production',
                'End day',
                'Reason',
              ].map((label) => (
                <th scope="col" key={label} className={TH}>
                  {tr(label)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {listed.map((row) => {
              const selected = row.caseId === p.state.selectedCaseId
              const numbered = row.outcome !== null && row.outcome.status === 'AVAILABLE'
              return (
                <tr
                  key={row.caseId}
                  data-testid="experiment-row"
                  data-case={row.caseId}
                  data-ordinal={row.ordinal}
                  data-selected={selected}
                  data-baseline={row.baseline}
                  data-execution={row.execution}
                  className={`border-b border-rock-700/60 ${
                    selected ? 'bg-rock-700/50 shadow-[inset_3px_0_0_0_var(--color-lamp)]' : ''
                  }`}
                >
                  <th
                    scope="row"
                    className={`sticky left-0 z-[1] px-2 py-1 text-left font-normal ${
                      selected ? 'bg-rock-700' : 'bg-rock-800'
                    }`}
                  >
                    <button
                      type="button"
                      onClick={() => p.onChange({ selectedCaseId: row.caseId })}
                      aria-pressed={selected}
                      // a width of its own: a long title may break anywhere, and a
                      // column that may break anywhere is otherwise squeezed to one
                      // letter a line by the columns that do not wrap. Never more
                      // than 45 % of the table's box: the column stays in place
                      // while the others are scrolled under it
                      className="flex w-[min(190px,45cqw)] flex-wrap items-center gap-1.5 rounded px-1 py-0.5 text-left text-[11.5px] text-chalk hover:text-lamp focus-visible:outline focus-visible:outline-2 focus-visible:outline-lamp"
                      data-testid="experiment-row-select"
                    >
                      <span className="readout text-mute">#{String(row.ordinal)}</span>
                      <span className="break-all">{row.title}</span>
                      {row.baseline ? <Tag tone="lamp">{tr('Baseline')}</Tag> : null}
                    </button>
                  </th>
                  {design ? (
                    <>
                      <td className={TD}>
                        {row.candidate?.rank == null ? '—' : `#${String(row.candidate.rank)}`}
                      </td>
                      <td className={TD}>{row.candidate?.family ?? '—'}</td>
                      <td className={TD}>{gradientText(row.candidate?.targetGradient)}</td>
                    </>
                  ) : (
                    factors.map((key) => (
                      <td key={key} className={TD}>
                        {factorCell(row.factors?.[key])}
                      </td>
                    ))
                  )}
                  <td className="whitespace-nowrap px-2 py-1.5 text-[11px] text-chalk-dim">
                    <span data-testid="experiment-row-state">{tr(rowStateLabel(row))}</span>
                  </td>
                  <td className={TD}>{npvText(row.outcome?.planningNpv, p.currency)}</td>
                  <td className={TD}>
                    {row.baseline ? '—' : npvDeltaText(row.difference?.planningNpv, p.currency)}
                  </td>
                  <td className={TD}>{numbered ? irrCell(row.outcome?.planningIrr) : '—'}</td>
                  <td className={TD}>{daysText(row.outcome?.mineDurationDays)}</td>
                  <td className={TD}>{daysText(row.outcome?.firstProductionDay)}</td>
                  <td className={TD}>{daysText(row.outcome?.endDay)}</td>
                  <td className="px-2 py-1.5 text-[11px] text-mute">
                    <span className="break-all" data-testid="experiment-row-reason">
                      {row.reason ?? ''}
                    </span>
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      {listed.length === 0 ? (
        <p className="px-3 py-4 text-[11.5px] text-chalk-dim" data-testid="experiment-table-empty">
          {tr('No case matches what is shown. The run still has {all} case(s).', {
            all: p.rows.length,
          })}
        </p>
      ) : null}
    </section>
  )
}

/** the selected case in full: identifiers, every outcome, why, and what it took */
export function SelectedDetail(p: {
  row: Row | null
  currency: string | null
  budgetUnit: string
}) {
  const { row, currency } = p
  if (row === null) {
    return (
      <p className="text-[11.5px] text-chalk-dim" data-testid="experiment-selected-detail">
        {tr('Select a case in the plot or the table.')}
      </p>
    )
  }
  const outcome = row.outcome
  const difference = row.difference
  const source = row.source
  const stages = 'stages' in source ? source.stages : null
  const provenance = 'provenance' in source ? source.provenance : null
  const error = source.error
  return (
    <div
      className="flex flex-col gap-3"
      data-testid="experiment-selected-detail"
      data-case={row.caseId}
    >
      <div className="flex flex-wrap items-center gap-1.5">
        <span className="readout text-[11.5px] text-mute">#{String(row.ordinal)}</span>
        <span className="break-all text-[12.5px] text-chalk">{row.title}</span>
        {row.baseline ? <Tag tone="lamp">{tr('Baseline')}</Tag> : null}
        <Tag>{tr(rowStateLabel(row))}</Tag>
      </div>
      {row.reason !== null ? (
        <p className="break-words text-[11px] text-warn" data-testid="experiment-selected-reason">
          {tr('Reason')}: {row.reason}
        </p>
      ) : null}
      {error !== null && error.needed !== null && error.limit !== null ? (
        <p className="text-[11px] text-chalk-dim" data-testid="experiment-selected-budget">
          {tr('Needed {needed}, the limit is {limit} ({scope}, unit {unit}).', {
            needed: fmt0(error.needed),
            limit: fmt0(error.limit),
            scope: tr(error.scope === 'RUN' ? 'for the whole run' : 'for one case'),
            unit: p.budgetUnit,
          })}
        </p>
      ) : null}
      <dl className="grid grid-cols-2 gap-x-3 gap-y-2">
        <Field label="Planning NPV">{npvText(outcome?.planningNpv, currency)}</Field>
        <Field label="Undiscounted net cashflow">
          {npvText(outcome?.undiscountedNetCashflow, currency)}
        </Field>
        <Field label="Mine duration">{daysText(outcome?.mineDurationDays)}</Field>
        <Field label="First production">{daysText(outcome?.firstProductionDay)}</Field>
        <Field label="End day">{daysText(outcome?.endDay)}</Field>
        <Field label="Planning IRR">
          <span data-testid="experiment-selected-irr">{irrCell(outcome?.planningIrr)}</span>
        </Field>
        <Field label="Schedule rebuilt for the evaluation">
          {outcome === null ? '—' : tr(outcome.scheduleRebuilt ? 'Rebuilt' : 'Not rebuilt')}
        </Field>
      </dl>
      {!row.baseline ? (
        <div>
          <p className="plate mb-1 text-[10px] text-mute">{tr('Difference from the baseline')}</p>
          {difference === null ? (
            <p
              className="text-[11px] text-chalk-dim"
              data-testid="experiment-selected-no-difference"
            >
              {tr('No difference is stored for this case.')}
            </p>
          ) : (
            <dl
              className="grid grid-cols-2 gap-x-3 gap-y-2"
              data-testid="experiment-selected-difference"
            >
              <Field label="Planning NPV">{npvDeltaText(difference.planningNpv, currency)}</Field>
              <Field label="Mine duration">{signedDaysText(difference.mineDurationDays)}</Field>
              <Field label="First production">
                {signedDaysText(difference.firstProductionDay)}
              </Field>
              <Field label="End day">{signedDaysText(difference.endDay)}</Field>
              <Field label="Planning IRR">{irrPointsText(difference.planningIrrAnnualRate)}</Field>
              {difference.reason !== null ? (
                <Field label="Reason">{difference.reason}</Field>
              ) : null}
            </dl>
          )}
        </div>
      ) : null}
      {row.candidate !== null ? (
        <dl className="grid grid-cols-2 gap-x-3 gap-y-2">
          <Field label="Rank">
            {row.candidate.rank === null ? '—' : `#${String(row.candidate.rank)}`}
          </Field>
          <Field label="Ramp gradient">{gradientText(row.candidate.targetGradient)}</Field>
          <Field label="Family">{row.candidate.family ?? '—'}</Field>
        </dl>
      ) : null}
      {row.factors !== null ? (
        <dl className="grid grid-cols-2 gap-x-3 gap-y-2" data-testid="experiment-selected-factors">
          {FACTOR_KEYS.filter((key) => row.factors !== null && row.factors[key] !== 1).map(
            (key) => (
              <Field key={key} label={FACTOR_LABEL[key]}>
                {factorCell(row.factors?.[key])}
              </Field>
            ),
          )}
        </dl>
      ) : null}
      {stages !== null && stages.length > 0 ? (
        <div>
          <p className="plate mb-1 text-[10px] text-mute">{tr('Design stages')}</p>
          <ol className="flex flex-col gap-0.5" data-testid="experiment-selected-stages">
            {stages.map((stage) => (
              <li
                key={stage.stage}
                className="flex justify-between gap-2 text-[11px] text-chalk-dim"
              >
                <span>
                  {stage.stage}
                  {stage.status === 'FAILED' ? ` · ${tr('Failed')}` : ''}
                </span>
                <span className="readout">{fmt2(stage.seconds)} s</span>
              </li>
            ))}
          </ol>
        </div>
      ) : null}
      {provenance !== null ? (
        <dl className="grid grid-cols-1 gap-y-2">
          <Field label="Private work space used">{bytesText(provenance.workBytes)}</Field>
          {provenance.evaluationContentId !== null ? (
            <Field label="Evaluated inputs">
              <Identifier value={provenance.evaluationContentId} label="Evaluated inputs" />
            </Field>
          ) : null}
        </dl>
      ) : null}
      <dl className="grid grid-cols-1 gap-y-2">
        {row.candidate !== null ? (
          <Field label="Candidate ID">
            <Identifier value={row.candidate.candidateId} label="Candidate ID" />
          </Field>
        ) : null}
        <Field label="Case ID">
          <Identifier value={row.caseId} label="Case ID" />
        </Field>
      </dl>
    </div>
  )
}

/** the comparison of one run */
export function CompareView(p: CompareProps) {
  const selected = p.rows.find((row) => row.caseId === p.state.selectedCaseId) ?? null
  const shown = detailShown(p.state, p.layout)
  const drawer = p.layout === 'NARROW'
  // The detail is closed by the person: the keyboard goes back to the row it
  // is the detail of — WITH the change that takes the detail away (a layout
  // effect: the row and the button that opens the detail are on the page by
  // then), never by a timer that would arrive after what they did next.
  const closedByPerson = useRef(false)
  const close = () => {
    closedByPerson.current = true
    p.onChange({ detail: 'CLOSED' })
  }
  useLayoutEffect(() => {
    if (shown || !closedByPerson.current) return
    closedByPerson.current = false
    focusSelectedRow()
  }, [shown])
  const detail = (
    <>
      <header className="mb-2 flex items-center justify-between gap-2">
        <h4 className="plate text-[11.5px] text-chalk">{tr('Selected case')}</h4>
        <Button onClick={close} testId="experiment-detail-close">
          {tr(drawer ? 'Close' : 'Hide')}
        </Button>
      </header>
      <SelectedDetail row={selected} currency={p.currency} budgetUnit={p.budgetUnit} />
    </>
  )
  return (
    <div
      className={
        shown && !drawer
          ? 'grid grid-cols-[minmax(0,1fr)_260px] items-start gap-3'
          : 'flex flex-col gap-3'
      }
      data-testid="experiment-compare"
      data-kind={p.definition.kind}
      data-detail={shown ? (drawer ? 'drawer' : 'column') : 'closed'}
    >
      <div className="flex min-w-0 flex-col gap-3">
        <Summary row={selected} currency={p.currency} />
        {!shown ? (
          <div className="flex justify-end">
            <Button onClick={() => p.onChange({ detail: 'OPEN' })} testId="experiment-detail-open">
              {tr('Selected case details')}
            </Button>
          </div>
        ) : null}
        <PlotCard {...p} />
        <ResultTable {...p} />
        <p className="text-[10.5px] leading-relaxed text-mute">
          {tr(
            'Planning indicators of a synthetic mine — a comparison under stated assumptions, never a forecast, a reserve or an investment figure. Every difference is the stored case − baseline.',
          )}
        </p>
      </div>
      {shown && !drawer ? (
        <aside
          className="sticky top-2 rounded-md border border-rock-700 bg-rock-900/60 p-3"
          aria-label={tr('Selected case')}
          data-testid="experiment-detail-column"
        >
          {detail}
        </aside>
      ) : null}
      {shown && drawer ? (
        <Drawer
          label={tr('Selected case')}
          side="right"
          onClose={close}
          testId="experiment-detail-drawer"
        >
          {detail}
        </Drawer>
      ) : null}
    </div>
  )
}
